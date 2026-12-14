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

        h, w = screenshot.shape[:2]
        if h < 175 or w < 175:
            return (FleetState.UNKNOWN, FleetState.UNKNOWN)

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

        h, w = screenshot.shape[:2]
        if h < 205 or w < 75:
            return 0

        roi_drop = screenshot[175:205, 10:75]

        # 1. Color check for yellow dropdown triangle
        hsv = cv2.cvtColor(roi_drop, cv2.COLOR_BGR2HSV)
        yellow_mask = cv2.inRange(hsv, np.array([20, 160, 160]), np.array([35, 255, 255]))
        yellow_count = cv2.countNonZero(yellow_mask)

        has_triangle = False
        if yellow_count >= 25:
            # Verify contour geometry to reject dispersed terrain sand/leaf noise
            contours, _ = cv2.findContours(yellow_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            for c in contours:
                area = cv2.contourArea(c)
                bx, by, bw, bh = cv2.boundingRect(c)
                # Dropdown triangle is located around x in [35, 62], y in [8, 25]
                # with compact area >= 12 and bounding box width 5..16, height 4..14
                if area >= 12 and 35 <= bx <= 62 and 8 <= by <= 25 and 5 <= bw <= 16 and 4 <= bh <= 14:
                    has_triangle = True
                    break

        # 2. Template check fallback / confirmation
        if not has_triangle and self.dropdown_triangle_template is not None:
            if (roi_drop.shape[0] >= self.dropdown_triangle_template.shape[0] and
                    roi_drop.shape[1] >= self.dropdown_triangle_template.shape[1]):
                res_tri = cv2.matchTemplate(roi_drop, self.dropdown_triangle_template, cv2.TM_SQDIFF_NORMED)
                min_tri, _, _, _ = cv2.minMaxLoc(res_tri)
                if min_tri <= 0.15:
                    has_triangle = True

        if not has_triangle:
            return 0

        # If triangle is present, read the digit (1..10) via OCR before template fallback
        ocr_count = self._read_more_fleets_ocr(roi_drop)
        if ocr_count is not None:
            return ocr_count

        # Fallback: match digit_1_more template or default to 1
        if self.digit_1_more_template is not None:
            if (roi_drop.shape[0] >= self.digit_1_more_template.shape[0] and
                    roi_drop.shape[1] >= self.digit_1_more_template.shape[1]):
                res_d1 = cv2.matchTemplate(roi_drop, self.digit_1_more_template, cv2.TM_SQDIFF_NORMED)
                min_d1, _, _, _ = cv2.minMaxLoc(res_d1)
                if min_d1 <= 0.15:
                    return 1

        return 1

    def _read_more_fleets_ocr(self, roi_drop: np.ndarray) -> Optional[int]:
        """Extract hidden fleet count (1..10) from dropdown ROI using EasyOCR."""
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
            upscaled = cv2.resize(roi_drop, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
            results = reader.readtext(upscaled, allowlist="0123456789", detail=0)
            if not results:
                return None
            for item in results:
                text = item[1] if isinstance(item, (tuple, list)) and len(item) >= 2 else str(item)
                for token in re.findall(r"\d+", text):
                    value = int(token)
                    if 1 <= value <= 10:
                        return value
        except Exception:
            return None
        return None

    def count_active_fleets(self, screenshot: np.ndarray) -> int:
        """Count total active marching fleets (visible bars + dropdown more)."""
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

        Returns:
            (True, current_count) if a fleet returned before timeout.
            (False, current_count) if timeout expired without fleet returning.
        """
        start_time = time.time()
        current_count = initial_count
        consecutive_returned = 0
        while True:
            if cancel_check is not None and cancel_check():
                print("[FleetTracker] Cancellation requested during wait_for_fleet_return. Aborting wait.")
                return False, current_count

            sleep_fn(poll_interval)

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
                    if not world_map_ready:
                        consecutive_returned = 0
                    else:
                        current_count = self.count_active_fleets(sc)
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
                    current_count = self.count_active_fleets(sc)
                    elapsed = time.time() - start_time
                    rem = max(0.0, timeout - elapsed)
                    print(f"[FleetTracker] 5.0s World Map cleanup scan: active={current_count} (standing still at WORLD_MAP_READY, elapsed: {elapsed:.1f}s, rem: {rem:.1f}s)")
                    if current_count == 0:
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

