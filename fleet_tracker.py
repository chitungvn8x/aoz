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
import time
from typing import Tuple, Optional
import cv2
import numpy as np


class FleetTracker:
    """Tracks active marching fleets on World Map."""

    def __init__(self, pattern_dir: str = "patterns/Monster"):
        self.pattern_dir = pattern_dir
        self.speed_up_template = None
        self.dropdown_triangle_template = None
        self.digit_1_more_template = None
        self.march_guns_template = None

        btn_path = os.path.join(pattern_dir, "speed_up_button.png")
        if os.path.exists(btn_path):
            self.speed_up_template = cv2.imread(btn_path)

        tri_path = os.path.join(pattern_dir, "dropdown_triangle.png")
        if os.path.exists(tri_path):
            self.dropdown_triangle_template = cv2.imread(tri_path)

        d1_path = os.path.join(pattern_dir, "digit_1_more.png")
        if os.path.exists(d1_path):
            self.digit_1_more_template = cv2.imread(d1_path)

        guns_path = os.path.join(pattern_dir, "march_guns_icon.png")
        if os.path.exists(guns_path):
            self.march_guns_template = cv2.imread(guns_path)

    def detect_visible_bars(self, screenshot: np.ndarray, threshold: float = 0.18) -> int:
        """Detect number of visible march bars (0, 1, or 2).

        Checks Bar 1 ([100:138, 100:165]) and Bar 2 ([138:175, 100:165])
        using speed_up_button template matching.
        """
        if screenshot is None or screenshot.size == 0 or self.speed_up_template is None:
            return 0

        h, w = screenshot.shape[:2]
        if h < 175 or w < 165:
            return 0

        bars = 0
        # Check Bar 1
        roi1 = screenshot[100:138, 100:165]
        if (roi1.shape[0] >= self.speed_up_template.shape[0] and
                roi1.shape[1] >= self.speed_up_template.shape[1]):
            res1 = cv2.matchTemplate(roi1, self.speed_up_template, cv2.TM_SQDIFF_NORMED)
            min_val1, _, _, _ = cv2.minMaxLoc(res1)
            if min_val1 <= threshold:
                bars += 1

        # Check Bar 2
        roi2 = screenshot[138:175, 100:165]
        if (roi2.shape[0] >= self.speed_up_template.shape[0] and
                roi2.shape[1] >= self.speed_up_template.shape[1]):
            res2 = cv2.matchTemplate(roi2, self.speed_up_template, cv2.TM_SQDIFF_NORMED)
            min_val2, _, _, _ = cv2.minMaxLoc(res2)
            if min_val2 <= threshold:
                bars += 1

        return bars

    def detect_more_fleets(self, screenshot: np.ndarray) -> int:
        """Detect additional active fleets hidden under dropdown below Bar 2.

        Checks ROI [175:205, 10:75].
        Uses HSV yellow color mask [20, 160, 160]..[35, 255, 255] and/or
        dropdown_triangle template matching.
        """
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

        has_triangle = yellow_count >= 15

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

        # If triangle is present, read the digit (default is at least 1)
        if self.digit_1_more_template is not None:
            if (roi_drop.shape[0] >= self.digit_1_more_template.shape[0] and
                    roi_drop.shape[1] >= self.digit_1_more_template.shape[1]):
                res_d1 = cv2.matchTemplate(roi_drop, self.digit_1_more_template, cv2.TM_SQDIFF_NORMED)
                min_d1, _, _, _ = cv2.minMaxLoc(res_d1)
                if min_d1 <= 0.15:
                    return 1

        return 1

    def count_active_fleets(self, screenshot: np.ndarray) -> int:
        """Count total active marching fleets (visible bars + dropdown more)."""
        visible = self.detect_visible_bars(screenshot)
        more = self.detect_more_fleets(screenshot)
        return visible + more

    def wait_for_fleet_return(
        self,
        adapter,
        initial_count: int,
        timeout: float = 180.0,
        poll_interval: float = 2.0,
        sleep_fn=time.sleep,
        convert_bgr: bool = False,
    ) -> Tuple[bool, int]:
        """Wait for at least one active fleet to return (count < initial_count).

        Args:
            adapter: Adapter providing capture_game_area()
            initial_count: Active fleets at start of wait
            timeout: Maximum wait time in seconds
            poll_interval: Interval between polling checks
            sleep_fn: Sleep function (injectable for unit tests)
            convert_bgr: If True, convert RGB to BGR before counting

        Returns:
            (True, current_count) if a fleet returned before timeout.
            (False, current_count) if timeout expired without fleet returning.
        """
        start_time = time.time()
        current_count = initial_count
        while True:
            try:
                sc = adapter.capture_game_area()
                if sc is not None and (convert_bgr or getattr(adapter, "convert_rgb_to_bgr", False)):
                    sc = cv2.cvtColor(sc, cv2.COLOR_RGB2BGR)

                current_count = self.count_active_fleets(sc)
                if current_count < initial_count:
                    return True, current_count
            except Exception as e:
                print(f"[FleetTracker] Warning during wait_for_fleet_return: {e}")

            elapsed = time.time() - start_time
            if elapsed >= timeout:
                break
            sleep_fn(poll_interval)

        return False, current_count

