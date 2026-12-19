"""Bounded, read-only inspection of the five top HUD resource fields."""
from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import cv2
import roi_adapter
from roi_adapter import AnchorType, adapt_box_pixel

logger = logging.getLogger(__name__)
# Numeric text only (icons excluded), 400x652 baseline, TOP anchored.
# Each field starts at a fixed slot (icons every ~57 px) and grows to the right,
# so a box spans from just after its icon to just before the next icon.
# Verified on S10+ (844) and Note10+ (822) HUD captures 2026-12-19.
RESOURCE_ROIS = {
    "gold": (248, 6, 300, 24), "food": (125, 32, 168, 50),
    "oil": (182, 32, 225, 50), "steel": (240, 32, 282, 50),
    "mineral": (297, 32, 339, 50),
}
_worker_lock = threading.Lock()


def parse_resource_value(text: str):
    text = re.sub(r"\s+", "", str(text or ""))
    match = re.fullmatch(r"(\d+(?:[.,]\d+)*)([kKmM]?)", text)
    if not match:
        return None
    number, suffix = match.groups()
    if suffix and number.isdigit() and len(number) >= 2:
        # The HUD always shows one decimal with K/M ("1.2M", "10.0M"); OCR
        # often drops the small dot, which would inflate the value 10x.
        number = f"{number[:-1]}.{number[-1]}"
    if suffix:
        number = number.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", number):
        number = number.replace(",", "").replace(".", "")
    elif not number.isdigit():
        return None
    try:
        value = Decimal(number) * {"": 1, "k": 1000, "m": 1000000}[suffix.lower()]
        return int(value) if value == value.to_integral_value() else None
    except InvalidOperation:
        return None


def resource_roi(name, width=400, height=822):
    x1, y1, x2, y2 = RESOURCE_ROIS[name]
    return adapt_box_pixel(((x1 / 400, y1 / 652), (x2 / 400, y2 / 652)),
                           width, height, anchor=AnchorType.TOP, rounded=True)


def scan_resources(screenshot=None, *, account_id, profile_id, device_type="phone",
                   capture_fn=None, recovery=None, reader=None, city_level=None,
                   timeout_s=6.0):
    """Return None for unsafe entry or timeout; workers never persist or touch controls.

    One daemon worker bounds cold OCR initialization and inference without accumulating
    jobs when a native OCR operation stalls. Only the caller can commit a result.
    """
    started = time.monotonic()
    # Viewport insets are thread-local; hand the caller's to the worker thread.
    caller_insets = dict(getattr(roi_adapter._viewport_state, "insets", None) or {})
    if not _worker_lock.acquire(blocking=False):
        logger.warning("RESOURCE_SCAN_SKIPPED account_id=%s reason=worker_busy", account_id)
        return None
    done = threading.Event()
    result = []
    cancelled = threading.Event()

    def inspect():
        try:
            for ins_h, (ins_top, ins_bottom) in caller_insets.items():
                roi_adapter.set_viewport_insets(ins_h, ins_top, ins_bottom)
            frame = screenshot if screenshot is not None else capture_fn() if callable(capture_fn) else None
            if frame is None or cancelled.is_set():
                return
            from entry_recovery import EntryRecovery
            detector = recovery or EntryRecovery(pattern_dir=str(Path(__file__).parent / "patterns"))
            state, _ = detector.detect_state(frame)
            entry = getattr(state, "name", str(state))
            if entry == "WORLD_MAP_READY":
                entry = "WORLD_MAP"
            if entry not in ("MAIN_CITY", "WORLD_MAP"):
                return
            if reader is None:
                from gather_scheduler import get_easyocr_reader
                ocr = get_easyocr_reader()
            else:
                ocr = reader
            if ocr is None or cancelled.is_set():
                return

            def read(box, allowlist="0123456789.,KMkm"):
                if cancelled.is_set():
                    return ""
                (x1, y1), (x2, y2) = box
                crop = frame[y1:y2, x1:x2]
                gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
                enlarged = cv2.resize(gray, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
                try:
                    return "".join(ocr.readtext(enlarged, detail=0, allowlist=allowlist, paragraph=False))
                except Exception as exc:
                    logger.warning("RESOURCE_FIELD_OCR_FAILED account_id=%s error=%s", account_id, exc)
                    return ""

            h, w = frame.shape[:2]
            # Only an explicit city level gates steel/mineral. The HUD "Lv." label
            # next to the badge is NOT the city level (reads Lv.0 on a city with
            # steel), so it must never be used to mark fields NOT_UNLOCKED.
            level = city_level
            values, statuses, raw = {}, {}, {}
            for name in RESOURCE_ROIS:
                if cancelled.is_set():
                    return
                if name in ("steel", "mineral") and level is not None and level < {"steel": 10, "mineral": 15}[name]:
                    values[name], statuses[name], raw[name] = None, "NOT_UNLOCKED", ""
                    continue
                text = read(resource_roi(name, w, h))
                value = parse_resource_value(text)
                status = "VALID" if value is not None else "UNKNOWN"
                values[name], statuses[name], raw[name] = value, status, text
            result.append({"city_resources": values, "field_status": statuses, "raw_ocr": raw,
                           "metadata": {"status": "PARTIAL" if "UNKNOWN" in statuses.values() else "FRESH",
                                        "scanned_at": datetime.now(timezone.utc).isoformat(),
                                        "entry_state": entry, "device_type": device_type.lower(),
                                        "account_id": account_id, "profile_id": profile_id}})
        except Exception as exc:
            logger.warning("RESOURCE_SCAN_FAILED account_id=%s profile_id=%s error=%s", account_id, profile_id, exc)
        finally:
            _worker_lock.release()
            done.set()

    threading.Thread(target=inspect, name="resource-inspection", daemon=True).start()
    if not done.wait(max(0, min(timeout_s, 8.0) - (time.monotonic() - started))):
        cancelled.set()
        logger.warning("RESOURCE_SCAN_TIMEOUT account_id=%s profile_id=%s budget_s=%.1f", account_id, profile_id, timeout_s)
        return None
    return result[0] if result else None
