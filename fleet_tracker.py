"""
FleetTracker module for tracking active marching fleets on WORLD_MAP_READY.
(task_id: MONSTER-LOOP-DISPATCH-001 - Slice 2)

Features:
1. Detect visible march bars (up to 2 visible on top-left):
   - Bar 1: y in [100, 138], x in [100, 165] (speed_up_button template match)
   - Bar 2: y in [138, 175], x in [100, 165] (speed_up_button template match)
2. Detect dropdown expansion below Bar 2:
   - Yellow triangle ▼ in ROI y in [175, 205], x in [10, 75]
   - Detects yellow color count (>= 15) or dropdown_triangle template match
   - Reads more count (matches digit_1_more or defaults to 1)
3. Count active fleets = visible_bars + more_count
4. wait_for_fleet_return: polls screenshots until active fleets decreases
"""

import os
import re
import time
from enum import Enum
from typing import Tuple, Optional, Callable
import cv2
import numpy as np


MAX_MARCH_ROWS = 10
FIRST_ROW_MAX_TOP = 170       # the march list starts above this line
# "X Nhiều hơn ▼" is searched this far below the 2nd bar. After the list was opened and
# folded again the game leaves the label where the last bar had been, 35 px per hidden
# march (live 2026-12-25, Note10+).
MORE_ROW_SPAN = 45 + 35 * 5

# "Truyền thanh hệ thống" (system broadcast) scrolls over every phone at once,
# up to a minute. On the Note10+ it lies on top of the march list (y 105..167),
# on the S10+ just above it. Its ✕ box is always at the same x.
BROADCAST_X_ROI = (112, 175, 312, 350)  # y0, y1, x0, x1 where it covers the list
BROADCAST_X_MIN_SCORE = 0.50
LIST_HIDDEN_WAIT_S = 120.0


BROADCAST_MAX_SHOT_S = 2.0  # a screenshot slower than this is too old to tap on
HUD_STRIP_H = 55            # avatar + resource bar: same pixels as long as the map is on top


def _shoot(adapter):
    take = getattr(adapter, "capture_game_area", None) or getattr(adapter, "take_screenshot", None)
    return take() if callable(take) else None


def _same_page(before, after) -> bool:
    """The top bar did not change: no page opened and nothing darkened the map (real frames: <= 3, else >= 12)."""
    if after is None or getattr(after, "shape", None) != before.shape:
        return False
    a, b = (_strip_top_inset(f)[:HUD_STRIP_H].astype(np.int16) for f in (before, after))
    return a.shape == b.shape and float(np.abs(a - b).mean()) < 8.0


def _leave_opened_page(adapter, before) -> None:
    """The tap opened a page (advert, event): close it. ESC only while the map's own menu is not showing."""
    try:
        from daily_job import DailyJob, close_advert, on_home
    except ImportError as exc:
        print(f"[FleetTracker] Cannot check the page after the tap: {exc}")
        return
    job = DailyJob(adapter, sleep_fn=time.sleep)
    for _ in range(3):
        img, text = job._look()
        if text is None:
            time.sleep(1.0)
        elif on_home(text):
            return
        elif not close_advert(job, img):
            job._esc("dong trang mo nham khi tat truyen thanh")
        if _same_page(before, _shoot(adapter)):
            return
    print("[FleetTracker] The page opened by the tap is still there.")


def close_broadcast(adapter, screenshot) -> bool:
    """Get a system broadcast off the march list. True: something changed, look again. False: no broadcast.

    The broadcast can end between the picture and the tap; the tap would then open the event icon behind it.
    So the ✕ must still be on a fresh, quickly taken picture. When that picture is slow, wait instead: the
    broadcast goes away by itself within a minute.
    """
    if FleetTracker.find_broadcast_close(screenshot) is None:
        return False
    started = time.monotonic()
    fresh = _shoot(adapter)
    took = time.monotonic() - started
    if fresh is None:
        return False
    pos = FleetTracker.find_broadcast_close(fresh)
    if pos is None:
        print("[FleetTracker] The system broadcast ended by itself.")
        return True
    if took > BROADCAST_MAX_SHOT_S:
        print(f"[FleetTracker] Screenshot took {took:.1f}s: waiting for the system broadcast to end, no tap.")
        time.sleep(2.0)
        return True
    print(f"[FleetTracker] Closing the system broadcast over the march list at {pos}.")
    adapter.click(*pos)
    time.sleep(1.0)
    if not _same_page(fresh, _shoot(adapter)):
        time.sleep(1.0)                      # a passing effect, or a page that is still opening
        if not _same_page(fresh, _shoot(adapter)):
            print("[FleetTracker] The tap opened another page: closing it.")
            _leave_opened_page(adapter, fresh)
    return True


def count_when_visible(tracker, capture, first=None, check=None, timeout: float = LIST_HIDDEN_WAIT_S, adapter=None):
    """Count the marches; a system broadcast that covers the list is closed first.

    Returns (count, frame); count is None when the list stayed covered, when no
    frame came or when ``check(frame)`` says this is no longer the World Map.
    """
    frame = first if first is not None else capture()
    deadline = time.monotonic() + timeout
    while frame is not None and (check is None or check(frame)):
        count = tracker.count_active_fleets(frame)
        if count is not None:
            return count, frame
        if time.monotonic() >= deadline:
            break
        closed = adapter is not None and close_broadcast(adapter, frame)
        time.sleep(1.0 if closed else 2.0)
        frame = capture()
    return None, frame


def _strip_top_inset(screenshot: np.ndarray) -> np.ndarray:
    """Drop the black letterbox band at the top (e.g. S10+ camera cutout).

    March-bar ROIs below are measured on frames without a top band. The
    adapter records the measured band per thread (roi_adapter); devices
    without a band (Note10+ 822, LDPlayer 652) are returned unchanged.
    """
    try:
        from roi_adapter import get_viewport_insets
        top, _ = get_viewport_insets(screenshot.shape[0])
    except Exception:
        return screenshot
    return screenshot[top:] if 0 < top < screenshot.shape[0] // 4 else screenshot


def _top_inset(screenshot: np.ndarray) -> int:
    """Height of the top letterbox band removed by _strip_top_inset (0 if none)."""
    try:
        from roi_adapter import get_viewport_insets
        top, _ = get_viewport_insets(screenshot.shape[0])
    except Exception:
        return 0
    return int(top) if 0 < top < screenshot.shape[0] // 4 else 0


# Countdown on a march bar: "01:45:58" / "08:16"; OCR often turns ':' into '.' or ','.
_BAR_TIMER_RE = re.compile(r"(?<!\d)(\d{1,2})[:.,;*](\d{2})(?:[:.,;*](\d{2}))?(?!\d)")
# All three groups present, whatever OCR put between them ("09.38 28", "08.18-11", "09*.43.58").
# Must win over _BAR_TIMER_RE, which would take 9h38m28s for 9m38s.
_BAR_HMS_RE = re.compile(r"(?<!\d)(\d{1,2})[:.,;*'-]{1,2}\s?(\d{2})[\s:.,;*'-]{1,2}(\d{2})(?!\d)")
# Gathering bars read "Thu thập (Tiến hành)" (VN) / "Gathering" (EN). OCR is
# English-only, so match loosely: "Thu thap", "Thuuiap", "Thujtiap", ...
_GATHER_STATUS_RE = re.compile(r"\b\w?thu|\bt[il1]?u|gather|collect", re.IGNORECASE)


# Gather march states (VN): "Thu thập (Trên đường)" = travelling to the mine,
# "Thu thập (Tiến hành)" = gathering, "Thu thập (Quay về)" = returning home.
# Only "Tiến hành" carries the remaining gather time. English-only OCR reads it
# as "(Tien hanh)", "(ien hanh)", "(len hanh)", "(iei lianh)", "(ieihanh)":
# all contain "anh", which "Trên đường" and "Quay về" do not.
_IN_PROGRESS_STATUS_RE = re.compile(r"anh|gathering", re.IGNORECASE)
_NOT_GATHERING_STATUS_RE = re.compile(r"quay|return|duong|d[uư]ờng|tren|on the way|march", re.IGNORECASE)
_MORE_LABEL_RE = re.compile(r"nhi|h[o0]n\b|more", re.IGNORECASE)


def _is_gathering_status(text: str) -> bool:
    """True only for "Thu thập (Tiến hành)" (gathering at the mine)."""
    status = re.split(r"\d{1,2}[:.,;*]\d{2}", text or "", maxsplit=1)[0]
    return bool(
        _GATHER_STATUS_RE.search(status)
        and _IN_PROGRESS_STATUS_RE.search(status)
        and not _NOT_GATHERING_STATUS_RE.search(status)
    )


def _hms(h: int, mnt: int, s: int) -> Optional[int]:
    if mnt >= 60 or s >= 60:
        return None
    total = h * 3600 + mnt * 60 + s
    return total if total > 0 else None


def _parse_bar_timer(text: str) -> Optional[int]:
    m = _BAR_HMS_RE.search(text or "")
    if m:
        return _hms(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = _BAR_TIMER_RE.search(text or "")
    if m:
        a, b, c = m.group(1), m.group(2), m.group(3)
        if c is not None:
            return _hms(int(a), int(b), int(c))
        # "01.3241" / "0133.21": OCR dropped one separator of HH:MM:SS.
        tail = (text or "")[m.end():m.end() + 3]
        if not re.match(r"\d", tail):
            head = (text or "")[max(0, m.start() - 2):m.start()]
            if not re.search(r"\d", head):
                return _hms(0, int(a), int(b))
    for part in re.split(r"\|", text or ""):
        part = part.strip()
        if not part or re.search(r"[^\d.,:;*\s]", part):
            continue
        digits = re.sub(r"\D", "", part)
        if len(digits) == 6:
            return _hms(int(digits[:2]), int(digits[2:4]), int(digits[4:]))
        if len(digits) == 4:
            return _hms(0, int(digits[:2]), int(digits[2:]))
    return None


def read_march_rows(screenshot: np.ndarray, ocr_reader=None) -> list:
    """OCR every visible march bar on WORLD_MAP_READY (top-left march list).

    Rows are located by their green right-hand button (FleetTracker._find_bar_rows);
    the status + countdown text sits in the green bar left of that button.
    Returns [{"row": (top, bottom) in the frame given, "text": str,
              "seconds": int|None, "gathering": bool}, ...] top to bottom.
    """
    if screenshot is None or not isinstance(screenshot, np.ndarray) or screenshot.size == 0:
        return []
    top = _top_inset(screenshot)
    frame = screenshot[top:] if top else screenshot
    rows = FleetTracker._find_bar_rows(frame)
    if not rows:
        return []
    reader = ocr_reader
    if reader is None:
        try:
            from gather_scheduler import get_easyocr_reader
            reader = get_easyocr_reader()
        except Exception:
            reader = None
    if reader is None:
        return []

    w = frame.shape[1]
    x0, x1 = int(w * 0.075), int(w * 0.325)  # green status bar (30..130 on 400 px)
    out = []
    for y0, y1 in rows:
        roi = frame[y0:y1, x0:x1]
        text = ""
        try:
            up = cv2.resize(roi, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
            parts = reader.readtext(up, detail=0, paragraph=False)
            text = " | ".join(
                (p[1] if isinstance(p, (tuple, list)) and len(p) >= 2 else str(p)) for p in (parts or [])
            )
        except Exception:
            text = ""
        out.append({
            "row": (y0 + top, y1 + top),
            "text": text,
            "seconds": _parse_bar_timer(text),
            "gathering": _is_gathering_status(text),
        })
    return out


class FleetState(Enum):
    ACTIVE = "ACTIVE"
    RETURNING = "RETURNING"
    CONFIRMED_FREE = "CONFIRMED_FREE"
    UNKNOWN = "UNKNOWN"


class FleetTracker:
    """Tracks active marching fleets on World Map."""

    def __init__(self, pattern_dir: str = "patterns/Monster", ocr_reader=None):
        self.pattern_dir = pattern_dir
        self.ocr_reader = ocr_reader
        self.speed_up_template = None
        self.dropdown_triangle_template = None
        self.digit_1_more_template = None
        self.march_guns_template = None

        self.speed_up_templates = []
        for name in ("speed_up_button.png", "speed_up_button_vn.png"):
            p = os.path.join(pattern_dir, name)
            if os.path.exists(p):
                tmpl = cv2.imread(p)
                if tmpl is not None:
                    self.speed_up_templates.append(tmpl)
        self.speed_up_template = self.speed_up_templates[0] if self.speed_up_templates else None

        tri_path = os.path.join(pattern_dir, "dropdown_triangle.png")
        if os.path.exists(tri_path):
            self.dropdown_triangle_template = cv2.imread(tri_path)

        d1_path = os.path.join(pattern_dir, "digit_1_more.png")
        if os.path.exists(d1_path):
            self.digit_1_more_template = cv2.imread(d1_path)

        self.march_guns_templates = []
        for name in ("march_guns_icon.png", "march_guns_icon_vn.png"):
            p = os.path.join(pattern_dir, name)
            if os.path.exists(p):
                tmpl = cv2.imread(p)
                if tmpl is not None:
                    self.march_guns_templates.append(tmpl)
        self.march_guns_template = self.march_guns_templates[0] if self.march_guns_templates else None

        self.march_bar_template = None
        bar_path = os.path.join("patterns", "Gather", "frame_march_queue_bar.png")
        if os.path.exists(bar_path):
            self.march_bar_template = cv2.imread(bar_path)

    @staticmethod
    def _template_matches(roi: np.ndarray, templates, threshold: float) -> bool:
        for tmpl in templates:
            if tmpl is not None and roi.shape[0] >= tmpl.shape[0] and roi.shape[1] >= tmpl.shape[1]:
                result = cv2.matchTemplate(roi, tmpl, cv2.TM_SQDIFF_NORMED)
                min_value, _, _, _ = cv2.minMaxLoc(result)
                if min_value <= threshold:
                    return True
        return False

    @classmethod
    def _find_bar_rows(cls, screenshot: np.ndarray) -> list:
        """Locate march bars by the solid green button on their right side.

        Every visible march bar ends with a green button ("Speed Up"/"Tăng tốc"
        for marching fleets, "Quay về"/"Recall" for gathering ones). Their
        vertical position differs per device aspect ratio, so rows are found
        instead of assuming fixed ROIs. Returns [(top, bottom), ...] in the
        inset-stripped frame, top to bottom. Collapsed list: at most 2 rows
        (+ "X Nhiều hơn ▼"); expanded list (▲ under it): every march's row.
        """
        h, w = screenshot.shape[:2]
        if h < 300 or w < 200:
            return []
        y_lo, y_hi = 80, min(h, 80 + 45 * MAX_MARCH_ROWS + 10)
        hsv = cv2.cvtColor(screenshot[y_lo:y_hi, 125:195], cv2.COLOR_BGR2HSV)
        rows = cls._button_rows(hsv, y_lo)
        if len(rows) == 2:
            # Unfolding the list a second time leaves the rows below the 2nd one half transparent
            # (live 2026-12-25). Dark green alone could be grass: the ▲ must sit right under them.
            dim = cv2.inRange(hsv, np.array([35, 70, 30]), np.array([85, 255, 255]))
            dim = (dim > 0).sum(axis=1) >= 25
            pitch, height = rows[1][0] - rows[0][0], rows[1][1] - rows[1][0]
            faded = list(rows)
            while len(faded) < MAX_MARCH_ROWS:
                top = faded[-1][0] + pitch
                if dim[top - y_lo:top - y_lo + height].sum() < .45 * height:
                    break
                faded.append((top, top + height))
            y0 = faded[-1][1] + 2
            if len(faded) > 2 and cls._find_dropdown_triangle(
                    screenshot[y0:min(h, y0 + 45), 0:min(w, 130)], pointing_down=False) is not None:
                return faded
        return rows

    @staticmethod
    def _button_rows(hsv: np.ndarray, y_lo: int) -> list:
        """Rows of bright green buttons, one bar height apart."""
        green = cv2.inRange(hsv, np.array([35, 80, 80]), np.array([85, 255, 255]))
        filled = (green > 0).sum(axis=1) >= 25

        runs, start = [], None
        for y, on in enumerate(filled):
            if on and start is None:
                start = y
            elif not on and start is not None:
                runs.append([start, y])
                start = None
        if start is not None:
            runs.append([start, len(filled)])
        # Button labels split one button into stacked runs: merge small gaps.
        merged = []
        for r in runs:
            if merged and r[0] - merged[-1][1] <= 8:
                merged[-1][1] = r[1]
            else:
                merged.append(r)
        buttons = [(a + y_lo, b + y_lo) for a, b in merged if 18 <= b - a <= 40]
        # The list hangs under the top bar (first row at 108-158 on every frame seen); a green
        # patch further down is grass (Farm_Phone_05 2027-01-01: waited 10 min for a march at 336).
        buttons = buttons if buttons and buttons[0][0] <= FIRST_ROW_MAX_TOP else []
        if not buttons:
            return []
        rows = [buttons[0]]
        for top, bottom in buttons[1:]:
            if 28 <= top - rows[-1][0] <= 45 and len(rows) < MAX_MARCH_ROWS:
                rows.append((top, bottom))
            else:
                break
        return rows

    def detect_visible_states(
        self,
        screenshot: np.ndarray,
        threshold: float = 0.18,
        world_map_ready: bool = True,
    ) -> Tuple[FleetState, FleetState]:
        """Classify the two visible fleet slots without treating uncertainty as free."""
        if (
            not world_map_ready
            or screenshot is None
            or not isinstance(screenshot, np.ndarray)
            or screenshot.size == 0
            or screenshot.ndim < 2
        ):
            return (FleetState.UNKNOWN, FleetState.UNKNOWN)

        screenshot = _strip_top_inset(screenshot)
        h, w = screenshot.shape[:2]
        if h < 175 or w < 175:
            return (FleetState.UNKNOWN, FleetState.UNKNOWN)

        rows = self._find_bar_rows(screenshot)
        if rows:
            states = [FleetState.ACTIVE] * len(rows)
            states += [FleetState.CONFIRMED_FREE] * (2 - len(states))
            return tuple(states)

        # Legacy fixed-ROI detection (LDPlayer 400x652 layout).
        states = []
        for y0, y1 in ((100, 140), (138, 175)):
            speed_roi = screenshot[y0:y1, 100:175]
            guns_roi = screenshot[y0:y1, 0:55]
            if self._template_matches(speed_roi, self.speed_up_templates, threshold) or self._template_matches(
                guns_roi, self.march_guns_templates, threshold
            ):
                states.append(FleetState.ACTIVE)
                continue

            # A returning march can lose its active/speed-up landmark while the
            # queue-bar container remains.  Keep that slot occupied.
            bar_roi = screenshot[y0:y1, 0:175]
            if self._template_matches(bar_roi, (self.march_bar_template,), 0.22):
                states.append(FleetState.RETURNING)
            else:
                states.append(FleetState.CONFIRMED_FREE)

        return tuple(states)

    def detect_visible_bars(self, screenshot: np.ndarray, threshold: float = 0.18) -> int:
        """Detect number of visible march bars (0, 1, or 2).

        Checks Bar 1 ([100:140, 100:175] for speed up, [100:140, 0:55] for guns icon)
        and Bar 2 ([138:175, 100:175] for speed up, [138:175, 0:55] for guns icon).
        Supports EN and VN templates.
        """
        states = self.detect_visible_states(screenshot, threshold=threshold)
        return sum(state in (FleetState.ACTIVE, FleetState.RETURNING) for state in states)

    def observe_active_fleets(
        self, screenshot: np.ndarray, world_map_ready: bool
    ) -> Tuple[Optional[int], Tuple[FleetState, FleetState]]:
        """Return a conservative count; ``None`` means the fleet state is unknown."""
        states = self.detect_visible_states(screenshot, world_map_ready=world_map_ready)
        if FleetState.UNKNOWN in states:
            return None, states
        visible = sum(state in (FleetState.ACTIVE, FleetState.RETURNING) for state in states)
        more = self.detect_more_fleets(screenshot, visible_bars=visible) if visible >= 2 else 0
        return visible + more, states

    def detect_more_fleets(self, screenshot: np.ndarray, visible_bars: int = 2) -> int:
        """Detect additional active fleets hidden under dropdown below Bar 2.

        In Age of Z game UI, a dropdown can only exist when both visible bars
        (Bar 1 and Bar 2) are occupied (visible_bars >= 2).
        If visible_bars < 2, a dropdown is structurally impossible.

        Checks ROI [175:205, 10:75].
        Uses HSV yellow color mask [20, 160, 160]..[35, 255, 255] and geometric
        verification of the dropdown triangle to reject terrain noise.
        """
        if visible_bars < 2:
            return 0

        if screenshot is None or screenshot.size == 0:
            return 0

        screenshot = _strip_top_inset(screenshot)
        h, w = screenshot.shape[:2]
        if h < 205 or w < 75:
            return 0

        # The "X More" / "X Nhiều hơn ▼" row sits right under the last bar.
        # An expanded list shows every march with a ▲ there instead (no X).
        rows = self._find_bar_rows(screenshot)
        if len(rows) > 2:
            return 0
        if len(rows) >= 2:
            y0 = rows[-1][1] + 2
            region = screenshot[y0:min(h, y0 + MORE_ROW_SPAN), 0:min(w, 130)]
        else:
            y0 = 175
            region = screenshot[175:205, 0:75]

        tri = self._find_dropdown_triangle(region)
        tmpl = self.dropdown_triangle_template
        if (tmpl is not None and region.shape[0] >= tmpl.shape[0]
                and region.shape[1] >= tmpl.shape[1]):
            # The colour/shape test alone accepts edges of yellow mine tiles
            # (2026-12-20: +1 phantom fleet on frames with no "Nhiều hơn").
            # The real ▼ (cyan on VN builds; template re-cut 2026-12-21 from a
            # farm frame, the old one had R/B swapped) matches <= 0.012 on real
            # toggles and >= 0.27 elsewhere.
            res_tri = cv2.matchTemplate(region, tmpl, cv2.TM_SQDIFF_NORMED)
            min_tri, _, (tx, ty), _ = cv2.minMaxLoc(res_tri)
            limit = 0.15 if ty + tmpl.shape[0] <= 45 else 0.05       # lower down: map tiles, be strict
            tri = (tx, ty, tmpl.shape[1], tmpl.shape[0]) if min_tri <= limit else None
        if tri is None:
            return 0

        # Text "X More"/"X Nhiều hơn" is left of the triangle.
        tx, ty, tw, th = tri
        text_roi = region[max(0, ty - 10):ty + th + 10, 0:tx + 2]
        ocr_count = self._read_more_fleets_ocr(text_roi)
        if ocr_count is not None:
            return ocr_count

        # Fallback: digit_1 template, else assume at least one hidden march.
        if self.digit_1_more_template is not None:
            if (text_roi.shape[0] >= self.digit_1_more_template.shape[0] and
                    text_roi.shape[1] >= self.digit_1_more_template.shape[1]):
                res_d1 = cv2.matchTemplate(text_roi, self.digit_1_more_template, cv2.TM_SQDIFF_NORMED)
                min_d1, _, _, _ = cv2.minMaxLoc(res_d1)
                if min_d1 <= 0.15:
                    return 1

        return 1

    def find_list_toggle(self, screenshot: np.ndarray, expanded: bool = False) -> Optional[Tuple[int, int]]:
        """Tap point of the march-list toggle, in the coordinates of *screenshot*.

        expanded=False: the "X Nhiều hơn ▼" control under the 2 visible bars.
        expanded=True:  the "▲" control under the last row of the expanded list.
        Returns None when the control is not found.
        """
        if screenshot is None or not isinstance(screenshot, np.ndarray) or screenshot.size == 0:
            return None
        top = _top_inset(screenshot)
        frame = screenshot[top:] if top else screenshot
        h, w = frame.shape[:2]
        rows = self._find_bar_rows(frame)
        if len(rows) < 2 or (not expanded and len(rows) > 2):
            return None
        y0 = rows[-1][1] + 2
        region = frame[y0:min(h, y0 + 45), 0:min(w, 130)]
        tri = self._find_dropdown_triangle(region, pointing_down=not expanded)
        tmpl = self.dropdown_triangle_template
        if tri is None and not expanded and tmpl is not None:
            # Lower down: only the strict template match, see MORE_ROW_SPAN.
            region = frame[y0:min(h, y0 + MORE_ROW_SPAN), 0:min(w, 130)]
            if region.shape[0] >= tmpl.shape[0] and region.shape[1] >= tmpl.shape[1]:
                score, _, (mx, my), _ = cv2.minMaxLoc(cv2.matchTemplate(region, tmpl, cv2.TM_SQDIFF_NORMED))
                if score <= 0.05:
                    tri = (mx, my, tmpl.shape[1], tmpl.shape[0])
        if tri is None:
            return None
        tx, ty, tw, th = tri
        if not expanded:
            # Yellow mine tiles under the list can pass the triangle shape test;
            # tap only when the "X Nhiều hơn" label is really there.
            reader = self.ocr_reader
            if reader is None:
                try:
                    from gather_scheduler import get_easyocr_reader
                    reader = get_easyocr_reader()
                except Exception:
                    reader = None
            if reader is None:
                return None
            b0 = y0 + max(0, ty - 20)
            band = frame[b0:min(h, b0 + 40), 0:min(w, 130)]
            try:
                up = cv2.resize(band, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
                words = " ".join(
                    (p[1] if isinstance(p, (tuple, list)) and len(p) >= 2 else str(p))
                    for p in (reader.readtext(up, detail=0) or [])
                )
            except Exception:
                return None
            if not _MORE_LABEL_RE.search(words):
                return None
        return int(tx + tw // 2), int(y0 + ty + th // 2 + top)

    @staticmethod
    def _find_dropdown_triangle(region: np.ndarray, pointing_down: bool = True):
        """Find the small ▼ (yellow in EN, cyan in VN builds); (x, y, w, h) or None.

        pointing_down=False finds the ▲ shown under an expanded march list.
        """
        if region is None or region.size == 0:
            return None
        hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
        mask = cv2.bitwise_or(
            cv2.inRange(hsv, np.array([20, 160, 160]), np.array([35, 255, 255])),   # yellow
            cv2.inRange(hsv, np.array([80, 120, 150]), np.array([100, 255, 255])),  # cyan
        )
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        best = None
        for c in contours:
            area = cv2.contourArea(c)
            x, y, bw, bh = cv2.boundingRect(c)
            # Compact triangle, to the right of the "X" digit, wider than tall,
            # pointing DOWN (▼ = collapsed "X More"; ▲ = expanded list, no X).
            if area >= 12 and x >= 25 and 5 <= bw <= 16 and 4 <= bh <= 14 and bw >= bh:
                cmask = np.zeros(mask.shape, np.uint8)
                cv2.drawContours(cmask, [c], -1, 255, -1)
                widths = (cmask[y:y + bh, x:x + bw] > 0).sum(axis=1)
                third = max(1, bh // 3)
                top_wider = widths[:third].mean() > widths[-third:].mean()
                if top_wider != pointing_down:
                    continue
                if best is None or area > best[0]:
                    best = (area, (x, y, bw, bh))
        return best[1] if best else None

    def _read_more_fleets_ocr(self, roi_text: np.ndarray) -> Optional[int]:
        """Read X from "X More" / "X Nhiều hơn" (1..10) using EasyOCR.

        Reads the whole label and takes its leading number: a digits-only
        allowlist turns the letters into digits ("1Nhieu hon" -> "108460").
        """
        if roi_text is None or roi_text.size == 0:
            return None
        reader = self.ocr_reader
        if reader is None:
            try:
                from gather_scheduler import get_easyocr_reader
                reader = get_easyocr_reader()
            except Exception:
                reader = None
        if reader is None:
            return None

        try:
            upscaled = cv2.resize(roi_text, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
            results = reader.readtext(upscaled, detail=0, paragraph=False)
            for item in results or []:
                text = item[1] if isinstance(item, (tuple, list)) and len(item) >= 2 else str(item)
                text = text.strip()
                # OCR often reads a lone "1" as l/I/|.
                if text[:1] in ("l", "I", "|", "i") and not text[1:2].isdigit():
                    text = "1" + text[1:]
                m = re.match(r"\s*(\d{1,2})", text)
                if m and 1 <= int(m.group(1)) <= 10:
                    return int(m.group(1))
        except Exception:
            return None
        return None

    _broadcast_x = None

    @classmethod
    def find_broadcast_close(cls, screenshot: np.ndarray) -> Optional[Tuple[int, int]]:
        """Centre of the ✕ of a system broadcast lying over the march list, else None."""
        if screenshot is None or not isinstance(screenshot, np.ndarray) or screenshot.ndim != 3:
            return None
        if cls._broadcast_x is None:
            base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns", "Monster")
            loaded = [cv2.imread(os.path.join(base, f"broadcast_close_x_{n}.png"), 0) for n in ("note", "s10")]
            cls._broadcast_x = [t for t in loaded if t is not None]
        y0, y1, x0, x1 = BROADCAST_X_ROI
        roi = _strip_top_inset(screenshot)[y0:y1, x0:x1]
        if roi.shape[:2] != (y1 - y0, x1 - x0):
            return None
        roi = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        best, pos = BROADCAST_X_MIN_SCORE, None
        for t in cls._broadcast_x:
            _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(roi, t, cv2.TM_CCOEFF_NORMED))
            if score >= best:
                best = score
                pos = (x0 + x + t.shape[1] // 2, y0 + y + t.shape[0] // 2 + _top_inset(screenshot))
        return pos

    def count_active_fleets(self, screenshot: np.ndarray) -> Optional[int]:
        """Count total active marching fleets (visible bars + dropdown more).

        None = unknown: a system broadcast covers the list (it used to read as 0).
        """
        if self.find_broadcast_close(screenshot) is not None:
            print("[FleetTracker] System broadcast covers the march list; fleet count unknown.")
            return None
        visible = self.detect_visible_bars(screenshot)
        if visible < 2:
            return visible
        more = self.detect_more_fleets(screenshot, visible_bars=visible)
        return visible + more

    def wait_for_fleet_return(
        self,
        adapter,
        initial_count: int,
        timeout: float = 180.0,
        poll_interval: float = 5.0,
        sleep_fn=time.sleep,
        convert_bgr: bool = False,
        cancel_check: Optional[Callable[[], bool]] = None,
        world_map_check: Optional[Callable[[np.ndarray], bool]] = None,
        on_covered: Optional[Callable[[np.ndarray, float], None]] = None,
    ) -> Tuple[bool, int]:
        """Wait for at least one active fleet to return (count < initial_count).

        Args:
            adapter: Adapter providing capture_game_area()
            initial_count: Active fleets at start of wait
            timeout: Maximum wait time in seconds
            poll_interval: Interval between polling checks (default: 5.0s)
            sleep_fn: Sleep function (injectable for unit tests)
            convert_bgr: If True, convert RGB to BGR before counting
            cancel_check: Optional callable returning True if cooperative cancellation requested
            world_map_check: Optional screenshot validator. A false result is
                UNKNOWN and resets return confirmation.
            on_covered: Called with the screenshot and the seconds the map has
                been missing, each time world_map_check is false, to bring it back.

        Returns:
            (True, current_count) if a fleet returned before timeout.
            (False, current_count) if timeout expired without fleet returning.
        """
        start_time = time.time()
        current_count = initial_count
        consecutive_returned = 0
        closed = False  # broadcast just closed: look again soon
        covered_since = None
        while True:
            if cancel_check is not None and cancel_check():
                print("[FleetTracker] Cancellation requested during wait_for_fleet_return. Aborting wait.")
                return False, current_count

            # A drop in the count is confirmed quickly, not a full interval later.
            sleep_fn(min(1.0, poll_interval) if consecutive_returned or closed else poll_interval)
            closed = False

            if cancel_check is not None and cancel_check():
                print("[FleetTracker] Cancellation requested during wait_for_fleet_return. Aborting wait.")
                return False, current_count

            try:
                if hasattr(adapter, "capture_game_area"):
                    sc = adapter.capture_game_area()
                elif hasattr(adapter, "take_screenshot"):
                    sc = adapter.take_screenshot()
                else:
                    sc = None

                if sc is not None and (convert_bgr or getattr(adapter, "convert_rgb_to_bgr", False)):
                    sc = cv2.cvtColor(sc, cv2.COLOR_RGB2BGR)

                if sc is not None:
                    world_map_ready = world_map_check(sc) if world_map_check is not None else True
                    if world_map_ready:
                        covered_since = None
                    elif on_covered is not None:
                        covered_since = time.time() if covered_since is None else covered_since
                        on_covered(sc, time.time() - covered_since)
                    seen = self.count_active_fleets(sc) if world_map_ready else None
                    if seen is None:
                        consecutive_returned = 0
                        closed = world_map_ready and close_broadcast(adapter, sc)
                    else:
                        current_count = seen
                        elapsed = time.time() - start_time
                        rem = max(0.0, timeout - elapsed)
                        print(f"[FleetTracker] 5.0s World Map scan: active={current_count}/{initial_count} (standing still at WORLD_MAP_READY, elapsed: {elapsed:.1f}s, rem: {rem:.1f}s)")
                        if current_count < initial_count:
                            consecutive_returned += 1
                            if consecutive_returned >= 2:
                                print(f"[FleetTracker] Confirmed fleet returned! Active fleets: {current_count}")
                                return True, current_count
                        else:
                            consecutive_returned = 0
            except Exception as e:
                consecutive_returned = 0
                print(f"[FleetTracker] Warning during wait_for_fleet_return: {e}")

            elapsed = time.time() - start_time
            if elapsed >= timeout:
                break

        return False, current_count

    def wait_for_all_fleets_return(
        self,
        adapter,
        timeout: float = 300.0,
        poll_interval: float = 5.0,
        sleep_fn=time.sleep,
        convert_bgr: bool = False,
        cancel_check: Optional[Callable[[], bool]] = None,
    ) -> Tuple[bool, int]:
        """Wait until ALL active fleets return (count == 0).

        Args:
            adapter: Adapter providing capture_game_area() or take_screenshot()
            timeout: Maximum wait time in seconds (default: 300.0)
            poll_interval: Interval between polling checks (default: 5.0s)
            sleep_fn: Sleep function (injectable for unit tests)
            convert_bgr: If True, convert RGB to BGR before counting
            cancel_check: Optional callable returning True if cooperative cancellation requested

        Returns:
            (True, 0) if all fleets returned before timeout.
            (False, current_count) if timeout expired without all fleets returning.
        """
        start_time = time.time()
        current_count = -1
        consecutive_zero = 0
        while True:
            if cancel_check is not None and cancel_check():
                print("[FleetTracker] Cancellation requested during wait_for_all_fleets_return. Aborting wait.")
                return False, current_count

            sleep_fn(poll_interval)

            if cancel_check is not None and cancel_check():
                print("[FleetTracker] Cancellation requested during wait_for_all_fleets_return. Aborting wait.")
                return False, current_count

            try:
                if hasattr(adapter, "capture_game_area"):
                    sc = adapter.capture_game_area()
                elif hasattr(adapter, "take_screenshot"):
                    sc = adapter.take_screenshot()
                else:
                    sc = None

                if sc is not None and (convert_bgr or getattr(adapter, "convert_rgb_to_bgr", False)):
                    sc = cv2.cvtColor(sc, cv2.COLOR_RGB2BGR)

                if sc is not None:
                    seen = self.count_active_fleets(sc)
                    if seen is None:
                        close_broadcast(adapter, sc)
                    current_count = seen if seen is not None else current_count
                    elapsed = time.time() - start_time
                    rem = max(0.0, timeout - elapsed)
                    print(f"[FleetTracker] 5.0s World Map cleanup scan: active={current_count} (standing still at WORLD_MAP_READY, elapsed: {elapsed:.1f}s, rem: {rem:.1f}s)")
                    if seen == 0:
                        consecutive_zero += 1
                        if consecutive_zero >= 2:
                            print(f"[FleetTracker] Confirmed all fleets returned (F_out == 0).")
                            return True, 0
                    else:
                        consecutive_zero = 0
            except Exception as e:
                print(f"[FleetTracker] Warning during wait_for_all_fleets_return: {e}")

            elapsed = time.time() - start_time
            if elapsed >= timeout:
                break

        return False, current_count

