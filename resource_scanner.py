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
from roi_adapter import AnchorType, adapt_box_pixel

logger = logging.getLogger(__name__)
RESOURCE_ROIS = {
    "gold": (248, 6, 292, 24), "food": (122, 32, 165, 50),
    "oil": (180, 32, 215, 50), "steel": (215, 32, 265, 50),
    "mineral": (270, 32, 320, 50),
}
_worker_lock = threading.Lock()


def parse_resource_value(text: str):
    text = re.sub(r"\s+", "", str(text or ""))
    match = re.fullmatch(r"(\d+(?:[.,]\d+)*)([kKmM]?)", text)
    if not match:
        return None
    number, suffix = match.groups()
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
    if not _worker_lock.acquire(blocking=False):
        logger.warning("RESOURCE_SCAN_SKIPPED account_id=%s reason=worker_busy", account_id)
        return None
    done = threading.Event()
    result = []
    cancelled = threading.Event()

    def inspect():
        try:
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
            level = city_level
            if level is None:
                # Require an explicit level label; bare digits are not proof of a lock.
                level_text = read(((round(155*w/400), 6), (round(195*w/400), 25)), "LvLVl0123456789. ")
                found = re.fullmatch(r"[Ll][Vv][.]?\s*(\d{1,2})", level_text.strip())
                level = int(found.group(1)) if found else None
            values, statuses, raw = {}, {}, {}
            for name in RESOURCE_ROIS:
                if cancelled.is_set():
                    return
                if name in ("steel", "mineral") and level is not None and level < {"steel": 10, "mineral": 15}[name]:
                    values[name], statuses[name], raw[name] = None, "NOT_UNLOCKED", ""
                    continue
                box = resource_roi(name, w, h)
                # The canonical steel/mineral boxes include their HUD icons.
                # Segment the validated numeric region inside that box so the
                # OCR detector cannot merge the icon with the leading digit.
                if name in ("steel", "mineral"):
                    (_, y1), (x2, y2) = box
                    box = ((round({"steel": 238, "mineral": 290}[name] * w / 400), y1), (x2, y2))
                text = read(box)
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
