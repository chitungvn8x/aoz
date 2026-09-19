"""
Monster Task - State machine for monster search (Slice 1).

This module implements the Monster search flow:
WORLD_MAP_READY -> Resource Search -> Monster Report -> MONSTER_SEARCH_BASE
-> set level -> Go -> detect FOUND or decrease level -> retry

Slice 1 scope: search only, no attack/formation/set-out.

Usage:
    task = MonsterTask(adapter, configured_level=8)
    result = task.run()
"""

import cv2
import numpy as np
import pickle
import time
import os
from enum import Enum
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Tuple

# Reuse GatherFrame from gather_task
from gather_task import GatherFrame, GameState


class MonsterResult(Enum):
    """Terminal results for the Monster task."""
    FOUND = "FOUND"
    MONSTER_NOT_FOUND = "MONSTER_NOT_FOUND"
    TRANSITION_FAILED = "TRANSITION_FAILED"
    TIMEOUT = "TIMEOUT"
    UNKNOWN_STATE = "UNKNOWN_STATE"
    INVALID_LEVEL = "INVALID_LEVEL"
    MAIN_CITY_UNREACHABLE = "MAIN_CITY_UNREACHABLE"


class MonsterGameState(Enum):
    """Game states detected by the Monster task."""
    MAIN_CITY = "MAIN_CITY"
    WORLD_MAP_READY = "WORLD_MAP_READY"
    RESOURCE_SEARCH_BASE = "RESOURCE_SEARCH_BASE"
    MONSTER_SEARCH_BASE = "MONSTER_SEARCH_BASE"
    MONSTER_SEARCH_FOUND = "MONSTER_SEARCH_FOUND"
    UNKNOWN = "UNKNOWN"


@dataclass
class MonsterConfig:
    """Configuration for the Monster task."""
    configured_level: int  # 1-35
    screenshot_dir: Optional[str] = None


class MonsterTask:
    """
    Monster search task (Slice 1).

    Flow:
    1. Ensure WORLD_MAP_READY
    2. Open Resource Search
    3. Select Monster Report
    4. Verify MONSTER_SEARCH_BASE (Auto-Kill landmark)
    5. Set configured_level via direct input
    6. Click Go
    7. Detect FOUND (yellow arrow) or decrease level and retry
    8. Stop at FOUND or MONSTER_NOT_FOUND
    """

    def __init__(self, adapter, config: MonsterConfig):
        self.adapter = adapter
        self.config = config
        self.screenshot_dir = config.screenshot_dir or "debug/monster"
        os.makedirs(self.screenshot_dir, exist_ok=True)

        # Validate level immediately
        if not (1 <= config.configured_level <= 35):
            raise ValueError(
                f"Invalid configured_level: {config.configured_level}. "
                f"Must be 1-35."
            )

        # Load frames
        self.frames = {}
        frame_names = ["world_map_ready", "resource_search", "main_city_map_menu"]
        for name in frame_names:
            try:
                self.frames[name] = GatherFrame(name)
            except FileNotFoundError as e:
                print(f"[MonsterTask] Warning: Could not load frame {name}: {e}")

        # Load monster-specific frames
        try:
            self.frames["monster_search_base"] = GatherFrame(
                "monster_search_base", pattern_dir="patterns/Monster"
            )
        except FileNotFoundError as e:
            print(f"[MonsterTask] Warning: Could not load monster_search_base: {e}")

        try:
            self.frames["monster_search_found"] = GatherFrame(
                "monster_search_found", pattern_dir="patterns/Monster"
            )
        except FileNotFoundError as e:
            print(f"[MonsterTask] Warning: Could not load monster_search_found: {e}")

        # Load castle for composite WORLD_MAP_READY
        try:
            self.castle_frame = GatherFrame("world_map_castle")
        except FileNotFoundError as e:
            print(f"[MonsterTask] Warning: Could not load castle frame: {e}")

        # State tracking
        self.configured_level = config.configured_level
        self.current_level = config.configured_level
        self.screenshot_count = 0
        self.last_world_state = None

        # Load Monster Report template for dynamic visual localization
        self.mr_template = None
        mr_template_path = os.path.join("patterns", "Monster", "monster_report_icon.png")
        if os.path.exists(mr_template_path):
            self.mr_template = cv2.imread(mr_template_path)
            if self.mr_template is not None:
                print(f"[MonsterTask] Loaded Monster Report template: {self.mr_template.shape[1]}x{self.mr_template.shape[0]}")

        # Icon row region (y1%, x1%, y2%, x2%) - where resource/Monster Report icons live
        self.icon_row_region = (0.775, 0.0, 0.845, 1.0)  # y1%, x1%, y2%, x2%
        self.mr_match_threshold = 0.15
        self.max_swipes = 2

    def _capture_screenshot(self):
        """Capture and convert screenshot from RGB to BGR."""
        screenshot = self.adapter.capture_game_area()
        # Adapter returns RGB, OpenCV expects BGR
        screenshot = cv2.cvtColor(screenshot, cv2.COLOR_RGB2BGR)
        self.screenshot_count += 1

        # Save debug screenshot
        if self.screenshot_dir:
            filename = f"monster_{self.screenshot_count:04d}.png"
            filepath = os.path.join(self.screenshot_dir, filename)
            cv2.imwrite(filepath, screenshot)

        return screenshot

    def _detect_msf_multimatch(self, screenshot, threshold=0.06,
                                cyan_thresh=0.18, y_min=180, y_max=350,
                                x_min=120, x_max=280):
        """Detect MONSTER_SEARCH_FOUND using full-image multi-match + cyan ratio.

        Instead of ROI-based matching (which produces false positives from blue
        buildings), this scans the full image for ALL template matches below
        threshold, then verifies each match location contains sufficient bright
        cyan pixels (the arrow's signature color).

        Returns:
            (detected, score) tuple matching GatherFrame.detect() interface.
        """
        frame = self.frames.get("monster_search_found")
        if frame is None:
            return False, 1.0

        h, w = screenshot.shape[:2]
        template = frame.ref_pattern
        th, tw = template.shape[:2]

        try:
            result = cv2.matchTemplate(screenshot, template, cv2.TM_SQDIFF_NORMED)
        except Exception:
            return False, 1.0

        hsv = cv2.cvtColor(screenshot, cv2.COLOR_BGR2HSV)
        locations = np.where(result <= threshold)

        best_score = 1.0
        found = False

        for y, x in zip(locations[0], locations[1]):
            score = float(result[y, x])
            match_cx = x + tw // 2
            match_cy = y + th // 2

            if match_cy < y_min or match_cy > y_max:
                continue
            if match_cx < x_min or match_cx > x_max:
                continue

            y1s = max(0, y)
            y2s = min(h, y + th)
            x1s = max(0, x)
            x2s = min(w, x + tw)
            patch_hsv = hsv[y1s:y2s, x1s:x2s]

            cyan_mask = cv2.inRange(
                patch_hsv, np.array([88, 100, 200]), np.array([100, 255, 255])
            )
            patch_pixels = patch_hsv.shape[0] * patch_hsv.shape[1]
            if patch_pixels == 0:
                continue
            cyan_ratio = cv2.countNonZero(cyan_mask) / patch_pixels

            if cyan_ratio > cyan_thresh and score < best_score:
                best_score = score
                found = True

        return found, best_score if found else 1.0

    def _detect_state(self, screenshot):
        """Detect current game state using priority chain."""
        h, w = screenshot.shape[:2]

        # 1. MONSTER_SEARCH_FOUND (cyan arrow) - highest priority
        #    Uses full-image multi-match + cyan ratio to avoid building FPs
        if "monster_search_found" in self.frames:
            detected, score = self._detect_msf_multimatch(screenshot)
            if detected:
                return MonsterGameState.MONSTER_SEARCH_FOUND, score

        # 2. MONSTER_SEARCH_BASE (Auto-Kill)
        if "monster_search_base" in self.frames:
            detected, score = self.frames["monster_search_base"].detect(screenshot)
            if detected:
                return MonsterGameState.MONSTER_SEARCH_BASE, score

        # 3. WORLD_MAP_READY (radar + castle composite)
        radar_detected = False
        castle_detected = False
        radar_score = 1.0
        castle_score = 1.0

        if "world_map_ready" in self.frames:
            radar_detected, radar_score = self.frames["world_map_ready"].detect(screenshot)

        if self.castle_frame:
            castle_detected, castle_score = self.castle_frame.detect(screenshot)

        if radar_detected and castle_detected:
            return MonsterGameState.WORLD_MAP_READY, min(radar_score, castle_score)

        # 4. RESOURCE_SEARCH_BASE (for navigation)
        if "resource_search" in self.frames:
            detected, score = self.frames["resource_search"].detect(screenshot)
            if detected:
                return MonsterGameState.RESOURCE_SEARCH_BASE, score

        # 5. MAIN_CITY (map menu)
        if "main_city_map_menu" in self.frames:
            detected, score = self.frames["main_city_map_menu"].detect(screenshot)
            if detected:
                return MonsterGameState.MAIN_CITY, score

        # Radar fallback (when camera is panned on World Map away from Castle)
        if radar_detected:
            return MonsterGameState.WORLD_MAP_READY, radar_score

        return MonsterGameState.UNKNOWN, 1.0

    def _wait_for_state(self, target_state, timeout=10.0, interval=0.3):
        """Wait for a specific state with polling."""
        start_time = time.time()
        while time.time() - start_time < timeout:
            screenshot = self._capture_screenshot()
            state, score = self._detect_state(screenshot)
            if state == target_state:
                return True, state
            time.sleep(interval)
        return False, state

    def _press_esc(self):
        """Press Escape key."""
        self.adapter.send_key("{ESC}")
        time.sleep(0.5)

    def _ensure_world_map(self):
        """Ensure we're on World Map Ready."""
        screenshot = self._capture_screenshot()
        state, score = self._detect_state(screenshot)

        if state == MonsterGameState.WORLD_MAP_READY:
            return True, state

        if state == MonsterGameState.MAIN_CITY:
            if "main_city_map_menu" in self.frames:
                self.frames["main_city_map_menu"].click_box("click", self.adapter, screenshot)
            else:
                self.adapter.click(20, 622)
            time.sleep(1.5)
            found, state = self._wait_for_state(MonsterGameState.WORLD_MAP_READY, timeout=6.0)
            return found, state

        # Try pressing ESC to go back / clear dialog
        for _ in range(3):
            self._press_esc()
            screenshot = self._capture_screenshot()
            state, score = self._detect_state(screenshot)
            if state == MonsterGameState.WORLD_MAP_READY:
                return True, state
            if state == MonsterGameState.MAIN_CITY:
                if "main_city_map_menu" in self.frames:
                    self.frames["main_city_map_menu"].click_box("click", self.adapter, screenshot)
                else:
                    self.adapter.click(20, 622)
                time.sleep(1.5)
                found, state = self._wait_for_state(MonsterGameState.WORLD_MAP_READY, timeout=6.0)
                return found, state

        return False, state

    def _open_resource_search(self):
        """Open Resource Search from World Map Ready.

        Returns (found, state) where state is either:
        - RESOURCE_SEARCH_BASE: generic Resource Search active
        - MONSTER_SEARCH_BASE: Monster Report already active (remembered tab)
        """
        screenshot = self._capture_screenshot()
        state, score = self._detect_state(screenshot)

        if state != MonsterGameState.WORLD_MAP_READY:
            return False, state

        # Click green radar (same as GatherTask)
        if "world_map_ready" in self.frames:
            self.frames["world_map_ready"].click_box("click", self.adapter, screenshot)
        time.sleep(1)

        # Wait for either Resource Search Base or Monster Search Base
        # (Monster Report tab may already be active from previous session)
        start_time = time.time()
        while time.time() - start_time < 5:
            screenshot = self._capture_screenshot()
            state, score = self._detect_state(screenshot)
            if state in (MonsterGameState.RESOURCE_SEARCH_BASE,
                         MonsterGameState.MONSTER_SEARCH_BASE):
                return True, state
            time.sleep(0.3)

        return False, state

    def _locate_monster_report(self, screenshot):
        """Locate Monster Report icon in the icon row using template matching.

        Returns: (found, score, center_x, center_y) or (False, 1.0, 0, 0)
        """
        if self.mr_template is None:
            return False, 1.0, 0, 0

        h, w = screenshot.shape[:2]

        # Extract icon row region (y1%, x1%, y2%, x2%)
        iy1 = int(self.icon_row_region[0] * h)
        ix1 = int(self.icon_row_region[1] * w)
        iy2 = int(self.icon_row_region[2] * h)
        ix2 = int(self.icon_row_region[3] * w)
        icon_row = screenshot[iy1:iy2, ix1:ix2]

        if icon_row.size == 0:
            return False, 1.0, 0, 0

        th, tw = self.mr_template.shape[:2]
        rh, rw = icon_row.shape[:2]
        if th > rh or tw > rw:
            return False, 1.0, 0, 0

        result = cv2.matchTemplate(icon_row, self.mr_template, cv2.TM_SQDIFF_NORMED)
        min_score = result.min()
        min_loc = np.unravel_index(result.argmin(), result.shape)

        # Convert to full screenshot coordinates
        match_x = min_loc[1] + ix1 + tw // 2
        match_y = min_loc[0] + iy1 + th // 2

        found = min_score <= self.mr_match_threshold
        return found, min_score, match_x, match_y

    def _select_monster_report(self):
        """Select Monster Report using dynamic visual localization.

        Locates Monster Report in the icon row via template matching.
        If not visible, swipes the icon row to reveal it.
        Bounded retry with max_swipes attempts.
        """
        if self.mr_template is None:
            print("[MonsterTask] ERROR: Monster Report template not loaded")
            return False

        th, tw = self.mr_template.shape[:2]

        for attempt in range(self.max_swipes + 1):
            screenshot = self._capture_screenshot()
            found, score, cx, cy = self._locate_monster_report(screenshot)

            box = ((cx - tw // 2, cy - th // 2), (cx + tw // 2, cy + th // 2))

            print(f"[MonsterTask] MR locate attempt {attempt + 1}:")
            print(f"  score={score:.4f}  box={box}  center=({cx},{cy})")
            print(f"  threshold={self.mr_match_threshold}  found={found}")

            if found:
                self.adapter.click(cx, cy)
                time.sleep(1)
                return True

            if attempt < self.max_swipes:
                h, w = screenshot.shape[:2]
                swipe_y = int(0.81 * h)
                swipe_x_start = int(0.85 * w)
                swipe_x_end = int(0.15 * w)
                print(f"  swipe #{attempt + 1}: ({swipe_x_start},{swipe_y}) -> ({swipe_x_end},{swipe_y})")
                self.adapter.swipe(swipe_x_start, swipe_y, swipe_x_end, swipe_y)
                time.sleep(0.8)

                verify = self._capture_screenshot()
                state, _ = self._detect_state(verify)
                if state != MonsterGameState.RESOURCE_SEARCH_BASE:
                    print(f"[MonsterTask] WARNING: state changed after swipe: {state.value}")
                    return False

        print("[MonsterTask] ERROR: Monster Report not found after max swipes")
        return False

    def _verify_monster_search_base(self):
        """Verify MONSTER_SEARCH_BASE using Auto-Kill landmark."""
        screenshot = self._capture_screenshot()
        state, score = self._detect_state(screenshot)

        if state == MonsterGameState.MONSTER_SEARCH_BASE:
            return True, score
        return False, score

    def _set_level(self, level):
        """Set monster level via Android ADB input.

        Uses Monster-specific level_input box from monster_search_base frame
        for the click target, then Android long-press / input text / ENTER.

        Sequence:
            1. Click level_input (frame-derived center)
            2. adapter.android_long_press(20, 618, 1800)
            3. adapter.android_input_text(str(level))
            4. adapter.android_keyevent(66)
            5. Verify return to MONSTER_SEARCH_BASE
            6. Update current_level
        """
        screenshot = self._capture_screenshot()
        h, w = screenshot.shape[:2]

        frame = self.frames.get("monster_search_base")
        if not frame or "level_input" not in frame.boxes:
            return False

        box = frame.boxes["level_input"]
        cx = int((box[0][0] + box[1][0]) / 2 * w)
        cy = int((box[0][1] + box[1][1]) / 2 * h)

        # 1. Click level_input field (frame-derived, not hard-coded)
        self.adapter.click(cx, cy)
        time.sleep(0.5)

        # 2. Long-press to select existing numeric value
        self.adapter.android_long_press(20, 618, 1800)
        time.sleep(0.5)

        # 3. Input configured level
        self.adapter.android_input_text(str(level))
        time.sleep(0.5)

        # 4. ENTER to confirm
        self.adapter.android_keyevent(66)
        time.sleep(1.0)

        # 5. Verify return to MONSTER_SEARCH_BASE
        verify_screenshot = self._capture_screenshot()
        state, _ = self._detect_state(verify_screenshot)
        if state != MonsterGameState.MONSTER_SEARCH_BASE:
            print(f"[MonsterTask] Level input did not return to MONSTER_SEARCH_BASE: {state.value}")
            return False

        # 6. Update current_level only after verified return
        self.current_level = level
        return True

    def _click_go(self):
        """Click Go button.

        Uses Monster-specific go box from monster_search_base frame.
        """
        screenshot = self._capture_screenshot()
        h, w = screenshot.shape[:2]

        frame = self.frames.get("monster_search_base")
        if frame and "go" in frame.boxes:
            box = frame.boxes["go"]
            cx = int((box[0][0] + box[1][0]) / 2 * w)
            cy = int((box[0][1] + box[1][1]) / 2 * h)
            self.adapter.click(cx, cy)
            return True
        return False

    def _click_level_decrease(self):
        """Click level decrease button.

        Uses Monster-specific level_decrease box from monster_search_base frame.
        """
        screenshot = self._capture_screenshot()
        h, w = screenshot.shape[:2]

        frame = self.frames.get("monster_search_base")
        if frame and "level_decrease" in frame.boxes:
            box = frame.boxes["level_decrease"]
            cx = int((box[0][0] + box[1][0]) / 2 * w)
            cy = int((box[0][1] + box[1][1]) / 2 * h)
            self.adapter.click(cx, cy)
            time.sleep(0.3)
            return True
        return False

    def _wait_for_clean_base(self, timeout=2.5, interval=0.10):
        """Wait for clean MONSTER_SEARCH_BASE (no FOUND overlay)."""
        start_time = time.time()
        while time.time() - start_time < timeout:
            screenshot = self._capture_screenshot()
            state, score = self._detect_state(screenshot)

            base_detected = (state == MonsterGameState.MONSTER_SEARCH_BASE)
            found_detected = (state == MonsterGameState.MONSTER_SEARCH_FOUND)

            if base_detected and not found_detected:
                return True
            time.sleep(interval)
        return False

    def _scan_level(self, max_timeout=5.0):
        """
        Scan current level: click Go and wait for result.

        Returns:
            (MonsterGameState, detail_score)
        """
        # Clean-base guard
        if not self._wait_for_clean_base():
            return MonsterGameState.TRANSITION_FAILED, 1.0

        # Click Go
        self._click_go()

        # Wait for result
        initial_wait = 0.4
        poll_interval = 0.15
        time.sleep(initial_wait)

        start_time = time.time()
        while time.time() - start_time < max_timeout:
            screenshot = self._capture_screenshot()
            state, score = self._detect_state(screenshot)

            if state == MonsterGameState.MONSTER_SEARCH_FOUND:
                return state, score

            # Check if we're still in search base (not found yet)
            if state == MonsterGameState.MONSTER_SEARCH_BASE:
                # Continue waiting
                pass

            time.sleep(poll_interval)

        # Timeout - check final state
        screenshot = self._capture_screenshot()
        state, score = self._detect_state(screenshot)

        if state == MonsterGameState.MONSTER_SEARCH_FOUND:
            return state, score
        elif state == MonsterGameState.MONSTER_SEARCH_BASE:
            # Still in search base = not found at this level
            return MonsterGameState.MONSTER_SEARCH_BASE, score
        else:
            return state, score

    def run(self) -> MonsterResult:
        """
        Run the complete Monster search task (Slice 1).

        Returns:
            MonsterResult indicating the outcome
        """
        print(f"[MonsterTask] Starting Monster search for level {self.configured_level}")

        # Validate level
        if not (1 <= self.config.configured_level <= 35):
            print(f"[MonsterTask] Invalid level: {self.config.configured_level}")
            self.last_world_state = None
            return MonsterResult.INVALID_LEVEL

        # Ensure we're on World Map Ready
        success, state = self._ensure_world_map()
        if not success:
            print(f"[MonsterTask] Failed to reach World Map Ready. State: {state}")
            self.last_world_state = state
            return MonsterResult.MAIN_CITY_UNREACHABLE

        # Open Resource Search
        found, state = self._open_resource_search()
        if not found:
            print(f"[MonsterTask] Failed to open Resource Search. State: {state}")
            self.last_world_state = state
            return MonsterResult.TRANSITION_FAILED

        # Handle remembered-tab branch:
        # MONSTER_SEARCH_BASE = Monster Report already active (skip selection)
        # RESOURCE_SEARCH_BASE = generic Resource Search active (select MR)
        if state == MonsterGameState.MONSTER_SEARCH_BASE:
            print(f"[MonsterTask] Monster Report already active (remembered tab)")
        elif state == MonsterGameState.RESOURCE_SEARCH_BASE:
            if not self._select_monster_report():
                print(f"[MonsterTask] Failed to select Monster Report")
                self.last_world_state = state
                return MonsterResult.TRANSITION_FAILED
        else:
            print(f"[MonsterTask] Unexpected state after Radar: {state.value}")
            self.last_world_state = state
            return MonsterResult.TRANSITION_FAILED

        # Verify MONSTER_SEARCH_BASE
        found, score = self._verify_monster_search_base()
        if not found:
            print(f"[MonsterTask] MONSTER_SEARCH_BASE not detected (score={score:.4f})")
            self.last_world_state = state
            return MonsterResult.TRANSITION_FAILED

        print(f"[MonsterTask] MONSTER_SEARCH_BASE detected (score={score:.4f})")

        # Set configured level
        if not self._set_level(self.configured_level):
            print(f"[MonsterTask] Failed to set level {self.configured_level}")
            self.last_world_state = MonsterGameState.MONSTER_SEARCH_BASE
            return MonsterResult.TRANSITION_FAILED

        print(f"[MonsterTask] Level set to {self.configured_level}")

        # Main search loop: decrease level until found or level 1 fails
        while True:
            print(f"[MonsterTask] Searching at level {self.current_level}")

            # Scan current level
            result_state, score = self._scan_level()

            if result_state == MonsterGameState.MONSTER_SEARCH_FOUND:
                print(f"[MonsterTask] FOUND at level {self.current_level} (score={score:.4f})")
                self.last_world_state = MonsterGameState.MONSTER_SEARCH_FOUND
                return MonsterResult.FOUND

            # Not found at this level
            print(f"[MonsterTask] Not found at level {self.current_level}")

            if self.current_level <= 1:
                print(f"[MonsterTask] Level 1 also failed")
                self.last_world_state = MonsterGameState.MONSTER_SEARCH_BASE
                return MonsterResult.MONSTER_NOT_FOUND

            # Decrease level
            self.current_level -= 1
            print(f"[MonsterTask] Decreasing to level {self.current_level}")

            if not self._click_level_decrease():
                print(f"[MonsterTask] Failed to decrease level")
                self.last_world_state = MonsterGameState.MONSTER_SEARCH_BASE
                return MonsterResult.TRANSITION_FAILED

            # Wait for clean base before next Go
            if not self._wait_for_clean_base():
                print(f"[MonsterTask] Clean base failed after level decrease")
                self.last_world_state = MonsterGameState.MONSTER_SEARCH_BASE
                return MonsterResult.TRANSITION_FAILED

        # Should not reach here
        self.last_world_state = MonsterGameState.UNKNOWN
        return MonsterResult.UNKNOWN_STATE
