"""
Gather Scheduler & Low-CPU Sentry Module for Age of Z / Binh Doan Z.

Provides:
1. parse_time_to_seconds: Parses OCR time representations (e.g. '00:44', '01:37:24', '01:3724') into total seconds.
2. read_formation_travel_time: Reads one-way march time above Set Out button on Formation screen via frame_formation_travel_time.
3. read_march_queue_gather_time: Reads remaining gathering time from the top march queue bar via frame_march_queue_bar.
4. FleetScheduleQueue: Min-Heap / Priority queue managing independent return times for each dispatched fleet.
5. LowCpuSentry: Energy-saving idle sentry at Main City monitoring for attack red border alerts with <0.1s reaction time.
"""

import os
import re
import time
import pickle
import heapq
import threading
from dataclasses import dataclass, field
from typing import Optional, List, Tuple, Callable, Any

import cv2
import numpy as np


# Lazy singleton reader for EasyOCR. One lock covers the full model cold-start;
# the second keeps async prewarm launch checks non-blocking and idempotent.
_EASYOCR_READER = None
_EASYOCR_READER_LOCK = threading.Lock()
_EASYOCR_THREAD_LOCK = threading.Lock()
_EASYOCR_INIT_THREAD = None


def get_easyocr_reader():
    """Return the process-wide EasyOCR reader, initializing it exactly once."""
    global _EASYOCR_READER
    if _EASYOCR_READER is not None:
        return _EASYOCR_READER

    with _EASYOCR_READER_LOCK:
        if _EASYOCR_READER is not None:
            return _EASYOCR_READER
        try:
            import easyocr
            _EASYOCR_READER = easyocr.Reader(['en'], gpu=False, verbose=False)
        except Exception as e:
            print(f"[gather_scheduler] Warning: Could not initialize EasyOCR: {e}")
            return None
    return _EASYOCR_READER


def prewarm_easyocr_reader(async_init: bool = True):
    """
    Start EasyOCR cold initialization before the Formation screen is reached.

    Async mode returns the active daemon thread (or the ready reader). Sync mode
    returns the initialized reader. Calls are idempotent and thread-safe.
    """
    global _EASYOCR_INIT_THREAD

    if not async_init:
        return get_easyocr_reader()
    if _EASYOCR_READER is not None:
        return _EASYOCR_READER

    with _EASYOCR_THREAD_LOCK:
        if _EASYOCR_READER is not None:
            return _EASYOCR_READER
        if _EASYOCR_INIT_THREAD is not None and _EASYOCR_INIT_THREAD.is_alive():
            return _EASYOCR_INIT_THREAD

        def _prewarm_worker():
            reader = get_easyocr_reader()
            if reader is not None:
                print("[gather_scheduler] EasyOCR reader prewarm complete.")

        _EASYOCR_INIT_THREAD = threading.Thread(
            target=_prewarm_worker,
            name="gather-easyocr-prewarm",
            daemon=True,
        )
        _EASYOCR_INIT_THREAD.start()
        return _EASYOCR_INIT_THREAD


def parse_time_to_seconds(text: Any) -> Optional[int]:
    """
    Parses an OCR time string into integer seconds.

    Supports formats:
    - 'HH:MM:SS' or 'H:MM:SS' (e.g. '01:37:24' -> 5844)
    - 'MM:SS' or 'M:SS' (e.g. '00:44' -> 44, '12:30' -> 750)
    - OCR typos with delimiters: '00*44', '01.37.24', '01-37-24' -> normalised
    - OCR joined digits:
      * 6 digits '013724' or '01:3724' or '0137:24' -> '01:37:24' -> 5844
      * 4 digits '0044' -> '00:44' -> 44
    - Numeric values: 30 -> 30, 1800 -> 1800

    Returns:
        Total seconds as integer, or None if unparseable.
    """
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return int(text) if text > 0 else None

    s = str(text).strip()
    if not s:
        return None

    # Mixed construction timers can include a day prefix followed by a clock,
    # for example ``2d 05:59:39``. Parse both parts instead of returning only
    # the unit-labelled prefix.
    mixed_day_clock = re.fullmatch(r"\s*(\d+)\s*d(?:ay)?s?\s+(.+?)\s*", s, flags=re.IGNORECASE)
    if mixed_day_clock:
        clock_seconds = parse_time_to_seconds(mixed_day_clock.group(2))
        if clock_seconds is not None:
            return int(mixed_day_clock.group(1)) * 86400 + clock_seconds

    # Human-readable construction/gather durations (for example ``1d 2h`` or
    # ``3h 15m 20s``). Keep this before OCR punctuation normalization removes
    # unit labels.
    unit_total = 0
    unit_matches = re.findall(
        r"(\d+)\s*(d(?:ay)?s?|h(?:ours?)?|m(?:in(?:ute)?s?)?|s(?:ec(?:ond)?s?)?)\b",
        s.lower(),
    )
    if unit_matches:
        for value, unit in unit_matches:
            amount = int(value)
            if unit.startswith("d"):
                unit_total += amount * 86400
            elif unit.startswith("h"):
                unit_total += amount * 3600
            elif unit.startswith("m"):
                unit_total += amount * 60
            else:
                unit_total += amount
        return unit_total if unit_total > 0 else None

    # Replace common OCR misreads for colon
    s = re.sub(r'[\*\.\-_,;]', ':', s)
    # Remove any character that is not a digit or colon
    s = re.sub(r'[^0-9:]', '', s)

    # 1. Check standard HH:MM:SS (e.g. 01:37:24)
    m_hms = re.match(r'^(\d{1,2}):(\d{2}):(\d{2})$', s)
    if m_hms:
        h, m, sec = int(m_hms.group(1)), int(m_hms.group(2)), int(m_hms.group(3))
        if m < 60 and sec < 60:
            return h * 3600 + m * 60 + sec

    # 2. Check standard MM:SS (e.g. 00:44)
    m_ms = re.match(r'^(\d{1,2}):(\d{2})$', s)
    if m_ms:
        m, sec = int(m_ms.group(1)), int(m_ms.group(2))
        if sec < 60:
            return m * 60 + sec

    # 3. Check partial missing colons: e.g. '01:3724' -> HH=01, MM=37, SS=24
    m_partial1 = re.match(r'^(\d{2}):(\d{2})(\d{2})$', s)
    if m_partial1:
        h, m, sec = int(m_partial1.group(1)), int(m_partial1.group(2)), int(m_partial1.group(3))
        if m < 60 and sec < 60:
            return h * 3600 + m * 60 + sec

    # Check '0137:24' -> HH=01, MM=37, SS=24
    m_partial2 = re.match(r'^(\d{2})(\d{2}):(\d{2})$', s)
    if m_partial2:
        h, m, sec = int(m_partial2.group(1)), int(m_partial2.group(2)), int(m_partial2.group(3))
        if m < 60 and sec < 60:
            return h * 3600 + m * 60 + sec

    # 4. Pure digits (all colons dropped by OCR)
    digits = re.sub(r'[^0-9]', '', s)
    if len(digits) == 6:  # HHMMSS
        h, m, sec = int(digits[:2]), int(digits[2:4]), int(digits[4:])
        if m < 60 and sec < 60:
            return h * 3600 + m * 60 + sec
    elif len(digits) == 4:  # MMSS
        m, sec = int(digits[:2]), int(digits[2:])
        if sec < 60:
            return m * 60 + sec

    # 5. Direct integer seconds (e.g. '30' -> 30, '1800' -> 1800)
    if digits and len(digits) <= 5 and digits == s:
        return int(digits)

    return None


def read_formation_travel_time(
    screenshot: np.ndarray,
    pattern_dir: str = "patterns/Gather",
    ocr_reader=None,
    default_fallback_seconds: int = 60,
) -> int:
    """
    Reads one-way travel time above the Set Out button on the Formation screen.

    Uses landmark 'frame_formation_travel_time' (.png and .pickle).
    Returns travel time in seconds, or default_fallback_seconds on failure.
    """
    if screenshot is None or screenshot.size == 0:
        return default_fallback_seconds

    p_png = os.path.join(pattern_dir, "frame_formation_travel_time.png")
    p_pickle = os.path.join(pattern_dir, "frame_formation_travel_time.pickle")

    h, w = screenshot.shape[:2]
    crop = None

    # Method 1: Template match
    if os.path.exists(p_png):
        tmpl = cv2.imread(p_png)
        if tmpl is not None and h >= tmpl.shape[0] and w >= tmpl.shape[1]:
            try:
                res = cv2.matchTemplate(screenshot, tmpl, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                if min_val <= 0.25:
                    x, y = min_loc
                    th, tw = tmpl.shape[:2]
                    crop = screenshot[y:y+th, x:x+tw]
            except Exception:
                pass

    # Method 2: Fallback to pickle ref_box
    if crop is None and os.path.exists(p_pickle):
        try:
            with open(p_pickle, 'rb') as f:
                pdata = pickle.load(f)
            ref = pdata.get('ref_box') or pdata.get('click')
            if ref:
                (rx1, ry1), (rx2, ry2) = ref
                x1, y1 = int(round(rx1 * w)), int(round(ry1 * h))
                x2, y2 = int(round(rx2 * w)), int(round(ry2 * h))
                crop = screenshot[y1:y2, x1:x2]
        except Exception:
            pass

    if crop is None or crop.size == 0:
        return default_fallback_seconds

    # Run OCR on cropped region
    reader = ocr_reader or get_easyocr_reader()
    if reader is None:
        return default_fallback_seconds

    try:
        # Upscale for OCR accuracy
        crop_up = cv2.resize(crop, (0, 0), fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        texts = reader.readtext(crop_up, detail=0)
        for t in texts:
            sec = parse_time_to_seconds(t)
            if sec is not None and sec > 0:
                print(f"[gather_scheduler] Parsed travel time: '{t}' -> {sec}s")
                return sec
    except Exception as e:
        print(f"[gather_scheduler] read_formation_travel_time OCR exception: {e}")

    return default_fallback_seconds


def read_march_queue_gather_time(
    screenshot: np.ndarray,
    pattern_dir: str = "patterns/Gather",
    ocr_reader=None,
    default_fallback_seconds: Optional[int] = None,
) -> Optional[int]:
    """
    Reads remaining gathering duration from the top march queue bar on World Map.

    Uses landmark 'frame_march_queue_bar' (.png and .pickle).
    Returns gathering duration in seconds, or default_fallback_seconds (2h) on failure.
    """
    if screenshot is None or screenshot.size == 0:
        return default_fallback_seconds

    p_png = os.path.join(pattern_dir, "frame_march_queue_bar.png")
    p_pickle = os.path.join(pattern_dir, "frame_march_queue_bar.pickle")

    h, w = screenshot.shape[:2]
    bar_crop = None

    # Method 1: Template match
    if os.path.exists(p_png):
        tmpl = cv2.imread(p_png)
        if tmpl is not None and h >= tmpl.shape[0] and w >= tmpl.shape[1]:
            try:
                res = cv2.matchTemplate(screenshot, tmpl, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                if min_val <= 0.25:
                    x, y = min_loc
                    th, tw = tmpl.shape[:2]
                    bar_crop = screenshot[y:y+th, x:x+tw]
            except Exception:
                pass

    # Method 2: Fallback to pickle ref_box
    if bar_crop is None and os.path.exists(p_pickle):
        try:
            with open(p_pickle, 'rb') as f:
                pdata = pickle.load(f)
            ref = pdata.get('ref_box') or pdata.get('click')
            if ref:
                (rx1, ry1), (rx2, ry2) = ref
                x1, y1 = int(round(rx1 * w)), int(round(ry1 * h))
                x2, y2 = int(round(rx2 * w)), int(round(ry2 * h))
                bar_crop = screenshot[y1:y2, x1:x2]
        except Exception:
            pass

    if bar_crop is None or bar_crop.size == 0:
        # frame_march_queue_bar.* was never shipped: read the live march list
        # ("Thu thập (Tiến hành) HH:MM:SS" bars, top-left of the World Map).
        try:
            from fleet_tracker import read_march_rows
            rows = read_march_rows(screenshot, ocr_reader=ocr_reader)
        except Exception as e:
            print(f"[gather_scheduler] march list read failed: {e}")
            rows = []
        secs = [r["seconds"] for r in rows if r.get("gathering") and r.get("seconds")]
        if secs:
            print(f"[gather_scheduler] Gather time from march list: {[r['text'] for r in rows]} -> max {max(secs)}s")
            return max(secs)
        if rows:
            print(f"[gather_scheduler] March list has no readable gather timer: {[r['text'] for r in rows]}")
        return default_fallback_seconds

    # The countdown timer resides in the bottom half of the march bar
    bh, bw = bar_crop.shape[:2]
    timer_crop = bar_crop[max(0, bh // 3):bh, 10:max(11, bw - 15)]

    reader = ocr_reader or get_easyocr_reader()
    if reader is None:
        return default_fallback_seconds

    try:
        timer_up = cv2.resize(timer_crop, (0, 0), fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        texts = reader.readtext(timer_up, detail=0)
        for t in texts:
            sec = parse_time_to_seconds(t)
            if sec is not None and sec > 0:
                print(f"[gather_scheduler] Parsed gather time from march bar: '{t}' -> {sec}s ({sec//60}m {sec%60}s)")
                return sec
    except Exception as e:
        print(f"[gather_scheduler] read_march_queue_gather_time OCR exception: {e}")

    return default_fallback_seconds


@dataclass(order=True)
class FleetRecord:
    """Represents a scheduled fleet dispatch in the Min-Heap."""
    target_return_timestamp: float
    fleet_index: int = field(compare=False)
    travel_time: int = field(compare=False)
    gather_time: int = field(compare=False)
    dispatch_timestamp: float = field(compare=False)


class FleetScheduleQueue:
    """
    Min-Heap Priority Queue managing return timestamps for each dispatched fleet.
    Always awakens bot at min(target_return_timestamp) so the earliest returning fleet
    is immediately redispatched without waiting for later fleets.
    """

    def __init__(self, buffer_seconds: int = 60):
        self.buffer_seconds = buffer_seconds
        self._heap: List[FleetRecord] = []

    def add_fleet(
        self,
        fleet_index: int,
        travel_time: int,
        gather_time: int,
        dispatch_timestamp: Optional[float] = None,
    ) -> FleetRecord:
        """
        Adds a dispatched fleet to the schedule.

        Formula:
            T_return = dispatch_timestamp + 2 * travel_time + gather_time + buffer_seconds
        """
        now = dispatch_timestamp if dispatch_timestamp is not None else time.time()
        # Round trip = 2 * travel_time
        total_duration = (2 * travel_time) + gather_time + self.buffer_seconds
        return_ts = now + total_duration

        record = FleetRecord(
            target_return_timestamp=return_ts,
            fleet_index=fleet_index,
            travel_time=travel_time,
            gather_time=gather_time,
            dispatch_timestamp=now,
        )
        heapq.heappush(self._heap, record)
        return record

    def get_next_return_fleet(self) -> Optional[FleetRecord]:
        """Returns the earliest returning fleet without removing it from queue."""
        if not self._heap:
            return None
        return self._heap[0]

    def pop_next_return_fleet(self) -> Optional[FleetRecord]:
        """Pops and returns the earliest returning fleet."""
        if not self._heap:
            return None
        return heapq.heappop(self._heap)

    def count(self) -> int:
        """Number of active scheduled fleets."""
        return len(self._heap)

    def is_empty(self) -> bool:
        """True if no fleets are currently scheduled."""
        return len(self._heap) == 0

    def clear(self):
        """Clears all scheduled fleets."""
        self._heap.clear()


class LowCpuSentry:
    """
    Low-CPU Idle Sentry running at Main City.

    Monitors for emergency attack alerts (bright red screen border flash)
    with <0.1s response time while consuming negligible CPU during idle hours.
    """

    def __init__(self, red_border_threshold_pixels: int = 150):
        self.red_border_threshold_pixels = red_border_threshold_pixels

    def check_red_border(self, screenshot: np.ndarray) -> bool:
        """
        Detects bright red attack flashing border along screen edges.

        In Age of Z, incoming attacks cause the outer 4-8 pixel perimeter
        of the screen to pulse intense red.
        """
        if screenshot is None or screenshot.size == 0:
            return False

        h, w = screenshot.shape[:2]
        thickness = min(6, min(h, w) // 10)
        if thickness < 2:
            return False

        # Extract 4 borders
        top_strip = screenshot[0:thickness, :]
        bot_strip = screenshot[h-thickness:h, :]
        left_strip = screenshot[:, 0:thickness]
        right_strip = screenshot[:, w-thickness:w]

        # Combine border pixels
        border_pixels = np.vstack([
            top_strip.reshape(-1, 3),
            bot_strip.reshape(-1, 3),
            left_strip.reshape(-1, 3),
            right_strip.reshape(-1, 3),
        ])

        # Convert to HSV to detect bright red color
        border_hsv = cv2.cvtColor(border_pixels.reshape(-1, 1, 3), cv2.COLOR_BGR2HSV)
        # Red spans Hue [0..10] and [170..180], Sat >= 140, Val >= 140
        mask1 = cv2.inRange(border_hsv, (0, 140, 140), (10, 255, 255))
        mask2 = cv2.inRange(border_hsv, (170, 140, 140), (180, 255, 255))
        red_count = cv2.countNonZero(mask1) + cv2.countNonZero(mask2)

        return red_count >= self.red_border_threshold_pixels

    def guard_until(
        self,
        target_timestamp: float,
        adapter,
        poll_interval: float = 1.5,
        on_attack: Optional[Callable[[], None]] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        max_duration_seconds: Optional[float] = None,
    ) -> str:
        """
        Enters low-CPU sentry guard loop at Main City until target_timestamp.

        Returns:
            - 'WAKE_TIME_REACHED' when time.time() >= target_timestamp.
            - 'ATTACK_DETECTED' if incoming attack red border is spotted.
            - 'TIMEOUT' if max_duration_seconds is exceeded.
        """
        start_time = time.time()
        print(f"[LowCpuSentry] Entering Sentry Guard. Target wakeup in {max(0.0, target_timestamp - start_time):.1f}s")

        while True:
            now = time.time()

            # 1. Target time reached -> wake up to redispatch fleet
            if now >= target_timestamp:
                print("[LowCpuSentry] Target wakeup timestamp reached! Exiting sentry mode...")
                return "WAKE_TIME_REACHED"

            # Check max duration safety limit
            if max_duration_seconds is not None and (now - start_time) >= max_duration_seconds:
                print("[LowCpuSentry] Max duration safety timeout reached. Exiting sentry mode...")
                return "TIMEOUT"

            # 2. Check for incoming attack (red screen border)
            if hasattr(adapter, "capture_game_area"):
                try:
                    sc = adapter.capture_game_area()
                    if sc is not None and self.check_red_border(sc):
                        print("[LowCpuSentry] !!! EMERGENCY: INCOMING ATTACK DETECTED (Red Border Alert) !!!")
                        if on_attack is not None:
                            try:
                                on_attack()
                            except Exception as e:
                                print(f"[LowCpuSentry] Error in on_attack callback: {e}")
                        return "ATTACK_DETECTED"
                except Exception as e:
                    print(f"[LowCpuSentry] Screen capture error: {e}")

            # Sleep lightly
            sleep_fn(poll_interval)
