"""
Reads how long a construction takes, for the wake time of the auto schedule.

Two places show it:
- the clock right above the green Upgrade button, before the upgrade starts;
- the "Doi ngu xay dung" panel ("Thoi gian con lai: 01:34:36"), opened by the
  hammer icon while the queue is busy.
Both use the shared EasyOCR reader. A value counts only when two readings at
different scales agree, because a dropped digit still looks like a valid time.
"""

import logging
import re
from collections import Counter
from typing import Optional

import cv2
import numpy as np

logger = logging.getLogger(__name__)

# "01:34:36", "12:00", "1d 20:14:24"; OCR turns ':' into '.', ',' or a space and '1d' into 'ld' / 'Id'.
_SEP = r"\s*[:.,;*'\s]\s*"
_CLOCK_RE = re.compile(
    r"(?:(?<!\w)(\d{1,2}|[Il|])\s*[dD]\s*)?(?<!\d)(?<!\d[:.,;])(\d{1,2})" + _SEP + r"(\d{2})(?:" + _SEP + r"(\d{2}))?(?!\d)")
_REMAINING_RE = re.compile(r"gian|con\s*[il1|]a[il1|]", re.IGNORECASE)
SCALES = (3, 4, 5)


def parse_clock(text: str) -> Optional[int]:
    """Seconds of the first clock in the text, None when there is none."""
    m = _CLOCK_RE.search(text or "")
    if not m:
        return None
    days, a, b, c = m.groups()
    day_s = (int(days) if days.isdigit() else 1) * 86400 if days else 0
    a, b = int(a), int(b)
    if c is None:
        return None if b > 59 or days else a * 60 + b
    if a > 23 or b > 59 or int(c) > 59:
        return None
    return day_s + a * 3600 + b * 60 + int(c)


def _agreed(readings) -> Optional[int]:
    counts = Counter(r for r in readings if r is not None)
    if not counts:
        return None
    value, seen = counts.most_common(1)[0]
    return value if seen >= 2 else None


def _texts(img: np.ndarray, box, reader):
    h, w = img.shape[:2]
    x0, y0, x1, y1 = (int(round(v)) for v in box)
    part = img[max(0, y0):min(h, y1), max(0, x0):min(w, x1)]
    if part.size == 0:
        return
    if reader is None:
        from gather_scheduler import get_easyocr_reader
        reader = get_easyocr_reader()
    if reader is None:
        return
    for scale in SCALES:
        big = cv2.resize(part, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        yield " ".join(str(t) for t in reader.readtext(big, detail=0))


def read_upgrade_clock(img: np.ndarray, button_x: float, button_y: float, reader=None) -> Optional[int]:
    """Build time above the Upgrade button whose centre is given in pixels. 0 = finishes at once."""
    try:
        u = img.shape[1] / 400.0
        texts = list(_texts(img, (button_x - 34 * u, button_y - 42 * u, button_x + 60 * u, button_y - 20 * u), reader))
        value = _agreed(parse_clock(t) for t in texts)
        logger.info("[BUILD_CLOCK] Above the Upgrade button: %s -> %s s", texts, value)
        return value
    except Exception as exc:
        logger.warning("[BUILD_CLOCK] Upgrade clock unreadable: %s", exc)
        return None


def read_travel_clock(img: np.ndarray, button_x: float, button_y: float, reader=None) -> Optional[int]:
    """One-way march time above the Set Out button whose centre is given in pixels."""
    try:
        u = img.shape[1] / 400.0
        # Starts right of the stopwatch drawing, which OCR takes for a digit.
        texts = list(_texts(img, (button_x - 34 * u, button_y - 38 * u, button_x + 57 * u, button_y - 18 * u), reader))
        value = _agreed(parse_clock(t) for t in texts) or None
        logger.info("[TRAVEL_CLOCK] Above the Set Out button: %s -> %s s", texts, value)
        return value
    except Exception as exc:
        logger.warning("[TRAVEL_CLOCK] March time unreadable: %s", exc)
        return None


def read_team_clock(img: np.ndarray, reader=None) -> Optional[int]:
    """Remaining time on the open "Doi ngu xay dung" panel, None when it is not shown."""
    try:
        h, w = img.shape[:2]
        texts = list(_texts(img, (.20 * w, .39 * h, .71 * w, .47 * h), reader))
        found = []
        for t in texts:
            label = _REMAINING_RE.search(t)
            found.append(parse_clock(t[label.end():]) if label else None)
        value = _agreed(found)
        logger.info("[BUILD_CLOCK] Construction team panel: %s -> %s s", texts, value)
        return value
    except Exception as exc:
        logger.warning("[BUILD_CLOCK] Construction team panel unreadable: %s", exc)
        return None
