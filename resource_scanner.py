"""Bounded, read-only inspection of the five top HUD resource fields.

The resource row is a list of equal slots: icon on the left, number on the right. Slots are filled in the
order food, oil, steel, mineral, uranium and a resource that is still locked takes NO slot, so the next one
moves into its place (uranium sits in the mineral slot on most farm accounts). A number therefore belongs to
the icon on its left, never to a fixed position.

The game font is rendered on a fixed grid, so numbers are compared glyph by glyph with
patterns/Resources/hud_digits.png. A number is reported only when every glyph is certain; otherwise the field
is UNKNOWN and the stored value stays.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Tuple

import cv2
import numpy as np

import roi_adapter

logger = logging.getLogger(__name__)
_worker_lock = threading.Lock()

RESOURCE_NAMES = ("gold", "food", "oil", "steel", "mineral")
_PATTERNS = Path(__file__).parent / "patterns"
_WIDTH = 400                                   # every distance below is measured on a 400 px wide frame

# Resource row: slots of 57 px. y is measured from the top of the icon templates.
_SLOT_ICONS = ("food", "oil", "steel", "mineral", "uranium")          # also the order of the slots
_SLOT, _ICON_X, _ICON_W, _ICON_H = 57, 112, 12, 14
_SEARCH_ROWS = 140                             # a camera cutout moves the bar down, never this far
_ICON_MIN, _ICON_NONE = .80, .70               # real icons score > .90, scenery < .70
_TEXT_X, _TEXT_W, _TEXT_Y, _TEXT_H = 122, 41, 2, 12
_GOLD_X, _GOLD_W, _GOLD_Y, _GOLD_H, _GOLD_CENTER = 244, 56, -27, 16, 28.3

# Font grid at 4x: gold is 4/3 of the size of the resource row, so it is enlarged 3x only.
_SCALE, _GOLD_SCALE = 4, 3
_GLYPHS = "0123456789.KM"
_GLYPH_W = {**dict.fromkeys("0123456789", 22), ".": 10, "K": 24, "M": 32}
_ADVANCE, _DOT_ADVANCE, _TEXT_START = 21.2, 11.0, 22
_WHOLE_MIN, _DIGIT_MIN, _SIGN_MIN, _MARGIN_MIN, _LAYOUT_MARGIN_MIN = .88, .88, .75, .055, .05
_PLAIN_WHOLE_MIN, _PLAIN_DIGIT_MIN = .91, .91  # no K/M at the end proves that the number is complete


class _Reading(NamedTuple):
    whole: float                               # correlation of the whole field with the number it should show
    text: str
    digit: float                               # weakest digit
    sign: float                                # weakest of dot and K/M; the layout already demands them
    margin: float                              # smallest lead of a glyph over the runner-up


_templates: Dict[str, Dict[str, np.ndarray]] = {}


def _load_templates() -> Dict[str, Dict[str, np.ndarray]]:
    if not _templates:
        digits = cv2.imread(str(_PATTERNS / "Resources" / "hud_digits.png"), cv2.IMREAD_GRAYSCALE)
        icons = cv2.imread(str(_PATTERNS / "Resources" / "hud_icons.png"))
        if digits is None or icons is None:
            raise FileNotFoundError("patterns/Resources/hud_digits.png, hud_icons.png")
        x, glyphs = 0, {}
        for ch in _GLYPHS:
            glyphs[ch] = digits[:, x:x + _GLYPH_W[ch]].astype(np.float32)
            x += _GLYPH_W[ch]
        icon_set = {n: icons[:, i * _ICON_W:(i + 1) * _ICON_W] for i, n in enumerate(_SLOT_ICONS)}
        _templates.update(glyphs=glyphs, icons=icon_set)
    return _templates


def parse_resource_value(text: str) -> Optional[int]:
    """Value of a complete HUD number. The game writes K/M with exactly one decimal; nothing is repaired."""
    match = re.fullmatch(r"(0|[1-9]\d*)(?:\.(\d)([KM]))?", str(text or ""))
    if not match:
        return None
    whole, decimal, suffix = match.groups()
    return int(Decimal(f"{whole}.{decimal or 0}") * {None: 1, "K": 1000, "M": 1000000}[suffix])


def _correlation(a: np.ndarray, b: np.ndarray) -> float:
    a, b = a - a.mean(), b - b.mean()
    return float((a * b).sum() / max(1e-6, float(np.sqrt((a * a).sum() * (b * b).sum()))))


def _match_text(field: np.ndarray, layouts: List[str], start) -> List[_Reading]:
    """Best reading of every layout ('000.0K' = three digits, dot, digit, K), most likely layout first."""
    glyphs = _load_templates()["glyphs"]
    height, memo, readings = glyphs["0"].shape[0], {}, []

    def score(x: int, choices: str):
        if (x, choices) not in memo:
            found = []
            for ch in choices:
                t = glyphs[ch]
                res = cv2.matchTemplate(field[:, x - 2:x + t.shape[1] + 2], t, cv2.TM_CCOEFF_NORMED)
                _, best, _, (dx, dy) = cv2.minMaxLoc(res)
                found.append((best, ch, x - 2 + dx, dy))
            memo[x, choices] = sorted(found, reverse=True)
        return memo[x, choices]

    for layout in layouts:
        x, text, digit, sign, margin, drawn = float(start(layout)), "", 1.0, 1.0, 1.0, np.zeros_like(field)
        for ch in layout:
            ranked = score(round(x), "0123456789" if ch == "0" else ch)
            best, glyph, gx, gy = ranked[0]
            t = glyphs[glyph]
            spot = drawn[gy:gy + height, gx:gx + t.shape[1]]
            np.maximum(spot, t[:, :spot.shape[1]], out=spot)
            text += glyph
            if ch == "0":
                digit, margin = min(digit, best), min(margin, best - ranked[1][0])
            else:
                sign = min(sign, best)
            x += _DOT_ADVANCE if ch == "." else _ADVANCE
        # The first pixels may hold the edge of a wide icon.
        readings.append(_Reading(_correlation(field[:, 10:], drawn[:, 10:]), text, digit, sign, margin))
    return sorted(readings, reverse=True)


# 4-6 plain digits never occur in a resource slot (1000 is "1.0K"); they only compete, so that a longer
# number cannot pass for a shorter one.
_ROW_LAYOUTS = ["0" * n + tail for n in (1, 2, 3) for tail in ("", ".0K", ".0M")] + ["0" * n for n in (4, 5, 6)]
_GOLD_LAYOUTS = ["0" * n for n in range(1, 8)]


def _certain(readings: List[_Reading]) -> Tuple[Optional[int], str]:
    best, second = readings[0], readings[1]
    plain = best.text.isdigit()
    if (best.whole < (_PLAIN_WHOLE_MIN if plain else _WHOLE_MIN)
            or best.digit < (_PLAIN_DIGIT_MIN if plain else _DIGIT_MIN)
            or best.sign < _SIGN_MIN or best.margin < _MARGIN_MIN
            or best.whole - second.whole < _LAYOUT_MARGIN_MIN):
        return None, best.text
    return parse_resource_value(best.text), best.text


def _enlarge(gray: np.ndarray, x: int, y: int, w: int, h: int, scale: int) -> Optional[np.ndarray]:
    if y < 0 or y + h > gray.shape[0] or x + w > gray.shape[1]:
        return None
    return cv2.resize(gray[y:y + h, x:x + w], None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC).astype(np.float32)


def _find_bar(top: np.ndarray) -> Optional[Tuple[int, List[Optional[str]], List[float]]]:
    """(row of the icons, icon of each slot, best icon score of each slot). None: food and oil are not both there."""
    icons = _load_templates()["icons"]

    def match(slot: int, name: str, y0: int, y1: int) -> Tuple[float, int]:
        x = _ICON_X + slot * _SLOT
        _, best, _, loc = cv2.minMaxLoc(cv2.matchTemplate(top[y0:y1, x - 2:x + _ICON_W + 2], icons[name], cv2.TM_CCOEFF_NORMED))
        return best, y0 + loc[1]

    food, y = match(0, "food", 0, top.shape[0])
    oil, y_oil = match(1, "oil", 0, top.shape[0])
    if min(food, oil) < _ICON_MIN or abs(y - y_oil) > 1:
        return None
    y0, y1 = max(0, y - 1), y + _ICON_H + 1
    names, scores = ["food", "oil"], [food, oil]
    for slot in range(2, len(_SLOT_ICONS)):
        best, name = max((match(slot, n, y0, y1)[0], n) for n in _SLOT_ICONS[2:])
        names.append(name if best >= _ICON_MIN else None)
        scores.append(best)
    return y, names, scores


def _nothing_in_slot(gray: np.ndarray, y: int, slot: int) -> bool:
    """No icon and no number, not even a covered one: nothing in the slot is half as bright as the oil number."""
    rows = slice(y, y + _ICON_H)
    oil = gray[rows, _TEXT_X + _SLOT:_TEXT_X + _SLOT + _TEXT_W]
    x = _ICON_X + slot * _SLOT
    area = gray[rows, x:min(_WIDTH, x + _SLOT - 3)]
    dark = float(np.median(oil))
    return float(area.max()) < dark + (float(oil.max()) - dark) * .5


def read_resource_bar(frame: np.ndarray) -> Optional[Dict[str, Tuple[Optional[int], str, str]]]:
    """{name: (value, status, text)} from one frame, or None when the resource bar is not on it."""
    h, w = frame.shape[:2]
    if w != _WIDTH:
        frame = cv2.resize(frame, (_WIDTH, round(h * _WIDTH / w)), interpolation=cv2.INTER_AREA)
    if frame.ndim != 3:
        return None
    top = frame[:_SEARCH_ROWS]
    bar = _find_bar(top)
    if bar is None:
        return None
    y, icons, scores = bar
    gray = cv2.cvtColor(top, cv2.COLOR_BGR2GRAY)
    result = {name: (None, "UNKNOWN", "") for name in RESOURCE_NAMES}

    field = _enlarge(gray, _GOLD_X, y + _GOLD_Y, _GOLD_W, _GOLD_H, _GOLD_SCALE)
    if field is not None:
        value, text = _certain(_match_text(
            field, _GOLD_LAYOUTS, lambda layout: _GOLD_CENTER * _GOLD_SCALE - len(layout) * _ADVANCE / 2))
        result["gold"] = (value, "VALID" if value is not None else "UNKNOWN", text)

    for slot, name in enumerate(icons):
        if name not in result:                 # empty slot or uranium
            continue
        field = _enlarge(gray, _TEXT_X + slot * _SLOT, y + _TEXT_Y, _TEXT_W, _TEXT_H, _SCALE)
        if field is None or icons.count(name) > 1:
            continue
        value, text = _certain(_match_text(field, _ROW_LAYOUTS, lambda layout: _TEXT_START))
        if value is not None and text.isdigit() and len(text) > 3:
            value = None
        result[name] = (value, "VALID" if value is not None else "UNKNOWN", text)

    slot = 2                                   # where the next resource has to be if it is unlocked
    for name in ("steel", "mineral"):
        if icons[slot] == name:
            slot += 1
            continue
        if name in icons:                      # out of order: do not trust this frame
            result[name] = (None, "UNKNOWN", result[name][2])
            continue
        later = _SLOT_ICONS[_SLOT_ICONS.index(name) + 1:]
        if icons[slot] in later or (not any(icons[slot:]) and all(
                scores[s] < _ICON_NONE and _nothing_in_slot(gray, y, s) for s in range(slot, len(icons) - 1))):
            result[name] = (None, "NOT_UNLOCKED", "")
        else:                                  # covered: this slot and the ones after it cannot be told apart
            break
    return result


def scan_resources(screenshot=None, *, account_id, profile_id, device_type="phone",
                   capture_fn=None, recovery=None, timeout_s=6.0):
    """Return None for unsafe entry or timeout; workers never persist or touch controls.

    One daemon worker at a time, so a stalled capture cannot accumulate jobs. Only the caller can commit a result.
    """
    started = time.monotonic()
    budget = max(0.0, min(timeout_s, 8.0))
    # Viewport insets are thread-local; hand the caller's to the worker thread.
    caller_insets = dict(getattr(roi_adapter._viewport_state, "insets", None) or {})
    if not _worker_lock.acquire(timeout=budget):       # another phone is scanning: a scan takes well under a second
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
            detector = recovery or EntryRecovery(pattern_dir=str(_PATTERNS))
            state, _ = detector.detect_state(frame)
            entry = getattr(state, "name", str(state))
            if entry == "WORLD_MAP_READY":
                entry = "WORLD_MAP"
            if entry not in ("MAIN_CITY", "WORLD_MAP") or cancelled.is_set():
                return
            fields = read_resource_bar(frame) or {name: (None, "UNKNOWN", "") for name in RESOURCE_NAMES}
            values = {name: field[0] for name, field in fields.items()}
            statuses = {name: field[1] for name, field in fields.items()}
            raw = {name: field[2] for name, field in fields.items()}
            unread = {name: raw[name] for name, status in statuses.items() if status == "UNKNOWN"}
            if unread:
                logger.info("RESOURCE_FIELDS_UNREAD account_id=%s profile_id=%s closest=%s", account_id, profile_id, unread)
            result.append({"city_resources": values, "field_status": statuses, "raw_ocr": raw,
                           "metadata": {"status": "PARTIAL" if unread else "FRESH",
                                        "scanned_at": datetime.now(timezone.utc).isoformat(),
                                        "entry_state": entry, "device_type": device_type.lower(),
                                        "account_id": account_id, "profile_id": profile_id}})
        except Exception as exc:
            logger.warning("RESOURCE_SCAN_FAILED account_id=%s profile_id=%s error=%s", account_id, profile_id, exc)
        finally:
            _worker_lock.release()
            done.set()

    threading.Thread(target=inspect, name="resource-inspection", daemon=True).start()
    if not done.wait(max(0, budget - (time.monotonic() - started))):
        cancelled.set()
        logger.warning("RESOURCE_SCAN_TIMEOUT account_id=%s profile_id=%s budget_s=%.1f", account_id, profile_id, timeout_s)
        return None
    return result[0] if result else None
