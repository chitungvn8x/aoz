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
from typing import Optional, Tuple, Dict, Any, List

# Reuse GatherFrame from gather_task
from gather_task import GatherFrame, GameState

# Shared formation troop ratio utility
from formation_ratio import calculate_fleet_ratio, apply_formation_ratio

# Dedicated fleet tracking module
from fleet_tracker import FleetTracker

# Shared Entry State recovery and ads dismissal module
from entry_recovery import EntryRecovery, EntryState


class MonsterResult(Enum):
    """Terminal results for the Monster task."""
    SUCCESS = "SUCCESS"
    FOUND = "FOUND"
    MONSTER_NOT_FOUND = "MONSTER_NOT_FOUND"
    NO_TROOPS = "NO_TROOPS"
    TRANSITION_FAILED = "TRANSITION_FAILED"
    TIMEOUT = "TIMEOUT"
    UNKNOWN_STATE = "UNKNOWN_STATE"
    INVALID_LEVEL = "INVALID_LEVEL"
    MAIN_CITY_UNREACHABLE = "MAIN_CITY_UNREACHABLE"
    OUT_OF_MOBILITY = "OUT_OF_MOBILITY"
    QUEUE_FULL = "QUEUE_FULL"


class MonsterGameState(Enum):
    """Game states detected by the Monster task."""
    MAIN_CITY = "MAIN_CITY"
    WORLD_MAP_READY = "WORLD_MAP_READY"
    RESOURCE_SEARCH_BASE = "RESOURCE_SEARCH_BASE"
    MONSTER_SEARCH_BASE = "MONSTER_SEARCH_BASE"
    MONSTER_SEARCH_FOUND = "MONSTER_SEARCH_FOUND"
    MONSTER_ATTACK_MENU = "MONSTER_ATTACK_MENU"
    FORMATION_SCREEN = "FORMATION_SCREEN"
    MONSTER_MARCHING = "MONSTER_MARCHING"
    UNKNOWN = "UNKNOWN"
    QUEUE_FULL = "QUEUE_FULL"
    OUT_OF_MOBILITY = "OUT_OF_MOBILITY"


@dataclass
class MonsterConfig:
    """Configuration for the Monster task."""
    configured_level: int = 8  # 1-35
    screenshot_dir: Optional[str] = None
    search_only: bool = False
    march_timeout: float = 120.0
    poll_interval: float = 3.0
    max_dispatches: int = 1
    fleet_count: Optional[int] = None  # None/1=full troops; 2-10=split ratio 100/N%


@dataclass
class MonsterLoopResult:
    """Result returned by Monster multi-dispatch loop."""
    total_dispatches: int
    terminal_reason: MonsterResult


class MonsterTask:
    """
    Monster task - End-to-end happy path consolidation (Slice 5).

    Flow:
    1. Ensure WORLD_MAP_READY (from MAIN_CITY or unknown popup)
    2. Open Resource Search
    3. Select Monster Report
    4. Verify MONSTER_SEARCH_BASE (Auto-Kill landmark)
    5. Set configured_level via direct input
    6. Click Go
    7. Detect FOUND (cyan arrow) or decrease level and retry
    8. Click Monster entity -> open Monster Action Card
    9. Click Attack button -> open Formation screen
    10. Verify Formation screen & check NO_TROOPS_AVAILABLE guard
    11. Click Set Out button to dispatch march
    12. Monitor active march until round-trip completes and city recovers
    13. Return MonsterResult.SUCCESS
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

        # Load formation frame
        try:
            self.frames["gather_formation"] = GatherFrame("gather_formation")
        except FileNotFoundError as e:
            print(f"[MonsterTask] Warning: Could not load gather_formation frame: {e}")

        # Load no troops frame
        self.no_troops_frame = None
        try:
            self.no_troops_frame = GatherFrame("no_troops_available")
        except FileNotFoundError as e:
            print(f"[MonsterTask] Warning: Could not load no_troops_available frame: {e}")

        # Load queue full frame
        try:
            self.frames["queue_full"] = GatherFrame("queue_full")
        except FileNotFoundError as e:
            print(f"[MonsterTask] Warning: Could not load queue_full frame: {e}")

        # Load toast banner template (for out of mobility detection)
        self.toast_template = None
        toast_path = os.path.join("patterns", "Monster", "toast_exact.png")
        if not os.path.exists(toast_path):
            toast_path = os.path.join("patterns", "Monster", "toast_not_enough_mobility.png")
        if os.path.exists(toast_path):
            self.toast_template = cv2.imread(toast_path)
            if self.toast_template is not None:
                print(f"[MonsterTask] Loaded toast template: {self.toast_template.shape[1]}x{self.toast_template.shape[0]}")

        # Load wheel icon template
        self.wheel_template = None
        wheel_path = os.path.join("patterns", "Monster", "wheel_icon_exact.png")
        if os.path.exists(wheel_path):
            self.wheel_template = cv2.imread(wheel_path)
            if self.wheel_template is not None:
                print(f"[MonsterTask] Loaded wheel template: {self.wheel_template.shape[1]}x{self.wheel_template.shape[0]}")

        # Attack button template path
        self.attack_button_path = os.path.join("patterns", "Monster", "monster_attack_button.png")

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

        # Formation screen
        if "gather_formation" in self.frames and self.frames["gather_formation"] is not None:
            detected, score = self.frames["gather_formation"].detect(screenshot)
            if detected:
                return MonsterGameState.FORMATION_SCREEN, score

        # Monster Attack button (Action Card)
        atk_matched, atk_score, _ = self._detect_monster_attack_button(screenshot)
        if atk_matched:
            return MonsterGameState.MONSTER_ATTACK_MENU, atk_score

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
        """Ensure we're on World Map Ready using EntryRecovery."""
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

        # Delegate modal/ads recovery to EntryRecovery
        recovery = EntryRecovery(
            adapter=self.adapter,
            capture_fn=self._capture_screenshot,
            sleep_fn=time.sleep,
        )
        for name in ["world_map_ready", "world_map_castle", "main_city_map_menu"]:
            if name in self.frames and self.frames[name] is not None:
                recovery.frames[name] = self.frames[name]

        success, _ = recovery.ensure_entry_state(EntryState.WORLD_MAP_READY, max_attempts=4)
        screenshot = self._capture_screenshot()
        state, score = self._detect_state(screenshot)
        if success or state == MonsterGameState.WORLD_MAP_READY:
            return True, MonsterGameState.WORLD_MAP_READY

        return False, state

    def _detect_out_of_mobility(self, screenshot: np.ndarray) -> Tuple[bool, str]:
        """Detect out of mobility via toast banner or formation screen header reading.

        Returns:
            (detected: bool, reason: str)
            reasons: "toast", "mobility_under_10", "ok", "not_detected"
        """
        # Method A: Toast banner check
        if self.toast_template is not None:
            # Region y: [130, 270], x: [120, 280]
            roi_toast = screenshot[130:270, 120:280]
            if (roi_toast.shape[0] >= self.toast_template.shape[0] and
                    roi_toast.shape[1] >= self.toast_template.shape[1]):
                res = cv2.matchTemplate(roi_toast, self.toast_template, cv2.TM_SQDIFF_NORMED)
                min_val, _, _, _ = cv2.minMaxLoc(res)
                if min_val <= 0.15:
                    return True, "toast"

        # Method B: Formation screen mobility metric (< 10)
        # Region y: [64, 92], x: [260, 315]
        roi_header = screenshot[64:92, 260:315]
        if roi_header.size > 0:
            B = roi_header[:, :, 0]
            G = roi_header[:, :, 1]
            R = roi_header[:, :, 2]
            blue_mask = (B > 160) & (R < 100) & (G < 100)
            col_sums = np.sum(blue_mask, axis=0)
            if np.any(col_sums > 0):
                # Text formatted as <cost>/<remaining>, slash is around x=280..284
                # ROI starts at x=260, so x=285 is relative index 25
                indices_after_slash = np.where(col_sums[25:] > 0)[0]
                if len(indices_after_slash) > 0:
                    max_x_rel = indices_after_slash[-1] + 25
                    max_x = 260 + max_x_rel
                    if max_x < 293:
                        return True, "mobility_under_10"
                    else:
                        return False, "ok"
                return True, "mobility_under_10"

        return False, "not_detected"

    def _detect_queue_full(self, screenshot: np.ndarray) -> bool:
        """Detect Queue Full popup dialog using GatherFrame."""
        if "queue_full" in self.frames and self.frames["queue_full"] is not None:
            detected, _ = self.frames["queue_full"].detect(screenshot)
            return bool(detected)
        return False

    def _handle_queue_full(self) -> MonsterResult:
        """Handle Queue Full dialog by pressing ESC and recovering to WORLD_MAP_READY."""
        print("[MonsterTask] Handling QUEUE_FULL: pressing ESC")
        self._press_esc()
        recovered, state = self._wait_for_state(MonsterGameState.WORLD_MAP_READY, timeout=5.0)
        if not recovered:
            print("[MonsterTask] Not recovered to WORLD_MAP_READY after ESC. Clicking top-left safe corner (10, 10).")
            self.adapter.click(10, 10)
            time.sleep(0.5)
            recovered, state = self._wait_for_state(MonsterGameState.WORLD_MAP_READY, timeout=5.0)
            if not recovered:
                self._ensure_world_map()
        return MonsterResult.QUEUE_FULL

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

    def _detect_cyan_arrow_location(self, screenshot: np.ndarray) -> Tuple[bool, float, int, int]:
        """Find cyan arrow multi-match location and return (found, score, cx, cy)."""
        frame = self.frames.get("monster_search_found")
        if frame is None or getattr(frame, "ref_pattern", None) is None:
            return False, 1.0, 200, 265

        h, w = screenshot.shape[:2]
        template = frame.ref_pattern
        th, tw = template.shape[:2]

        try:
            result = cv2.matchTemplate(screenshot, template, cv2.TM_SQDIFF_NORMED)
        except Exception:
            return False, 1.0, 200, 265

        hsv = cv2.cvtColor(screenshot, cv2.COLOR_BGR2HSV)
        locations = np.where(result <= 0.06)

        best_score = 1.0
        best_cx, best_cy = 200, 265
        found = False

        for y, x in zip(locations[0], locations[1]):
            score = float(result[y, x])
            match_cx = x + tw // 2
            match_cy = y + th // 2

            if match_cy < 180 or match_cy > 350:
                continue
            if match_cx < 120 or match_cx > 280:
                continue

            y1s = max(0, y)
            y2s = min(h, y + th)
            x1s = max(0, x)
            x2s = min(w, x + tw)
            patch_hsv = hsv[y1s:y2s, x1s:x2s]

            cyan_mask = cv2.inRange(patch_hsv, np.array([88, 100, 200]), np.array([100, 255, 255]))
            patch_pixels = patch_hsv.shape[0] * patch_hsv.shape[1]
            if patch_pixels == 0:
                continue
            cyan_ratio = cv2.countNonZero(cyan_mask) / patch_pixels

            if cyan_ratio > 0.18 and score < best_score:
                best_score = score
                best_cx = match_cx
                best_cy = match_cy
                found = True

        return bool(found), float(best_score if found else 1.0), best_cx, best_cy

    def _calculate_monster_entity_point(self, arrow_cx: int, arrow_cy: int, offset_y: int = 45) -> Tuple[int, int]:
        """Calculate monster entity click target point from cyan arrow location."""
        target_x = max(10, min(arrow_cx, 390))
        max_y = getattr(self.adapter, "norm_height", 652) - 10 if hasattr(self, "adapter") else 642
        target_y = max(10, min(arrow_cy + offset_y, max_y))
        return int(target_x), int(target_y)

    def _detect_monster_attack_button(self, screenshot: np.ndarray, threshold: float = 0.15) -> Tuple[bool, float, Tuple[int, int]]:
        """Detect Monster Attack button on Monster Action Card."""
        if not hasattr(self, "attack_button_path") or not os.path.exists(self.attack_button_path):
            return False, 1.0, (200, 438)
        tmpl = cv2.imread(self.attack_button_path)
        if tmpl is None:
            return False, 1.0, (200, 438)
        if screenshot.shape[0] < tmpl.shape[0] or screenshot.shape[1] < tmpl.shape[1]:
            return False, 1.0, (200, 438)
        res = cv2.matchTemplate(screenshot, tmpl, cv2.TM_SQDIFF_NORMED)
        min_val, _, min_loc, _ = cv2.minMaxLoc(res)
        th, tw = tmpl.shape[:2]
        cx = min_loc[0] + tw // 2
        cy = min_loc[1] + th // 2
        h = screenshot.shape[0]
        delta_c = (h // 2 - 326) if h != 652 else 0
        max_cy = 450 + delta_c
        matched = (min_val <= threshold and cy <= max_cy)
        return bool(matched), float(min_val), (cx, cy)

    def _detect_formation_screen(self, screenshot: np.ndarray, threshold: float = 0.15) -> Tuple[bool, float, Optional[Tuple[int, int]]]:
        """Detect Formation screen and return (detected, score, set_out_center)."""
        frame = self.frames.get("gather_formation")
        if frame is None:
            return False, 1.0, (333, 623)
        detected, score = frame.detect(screenshot)
        set_out_center = (333, 623)
        if hasattr(frame, "boxes") and "set_out" in frame.boxes:
            box = frame.boxes["set_out"]
            h, w = screenshot.shape[:2]
            if h != 652:
                from roi_adapter import adapt_box_center, AnchorType
                cx, cy = adapt_box_center(box, w, h, anchor=AnchorType.BOTTOM)
            else:
                cx = int((box[0][0] + box[1][0]) / 2 * w)
                cy = int((box[0][1] + box[1][1]) / 2 * h)
            set_out_center = (cx, cy)
        return bool(detected and score <= threshold), float(score), set_out_center

    def _click_set_out(self, set_out_center: Tuple[int, int]) -> bool:
        """Click the Set Out button on Formation screen."""
        self.adapter.click(set_out_center[0], set_out_center[1])
        return True

    def _wait_for_march_completion(self, march_timeout: float = 120.0, poll_interval: float = 3.0) -> bool:
        """Poll active march until fleet returns to city or timeout expires."""
        start_time = time.time()
        while time.time() - start_time < march_timeout:
            elapsed = time.time() - start_time
            sc = self._capture_screenshot()
            st, _ = self._detect_state(sc)
            if elapsed > 15.0:
                if st == MonsterGameState.WORLD_MAP_READY:
                    radar_ok = True
                    if "world_map_ready" in self.frames and self.frames["world_map_ready"] is not None:
                        radar_ok, _ = self.frames["world_map_ready"].detect(sc)
                    if radar_ok and elapsed > 45.0:
                        print(f"[MonsterTask] March round-trip completed in {elapsed:.1f}s")
                        return True
            time.sleep(poll_interval)
        return False

    def _handle_attack_and_march(self, wait_march: bool = True) -> MonsterResult:
        """
        Execute full attack, formation verification, set out, and march monitoring to completion.
        """
        # 1. Settle delay after camera pan to monster
        time.sleep(1.0)
        screenshot = self._capture_screenshot()
        found_arrow, _, arrow_cx, arrow_cy = self._detect_cyan_arrow_location(screenshot)
        if not found_arrow:
            arrow_cx, arrow_cy = 200, 265

        # 2. Click monster entity
        monster_x, monster_y = self._calculate_monster_entity_point(arrow_cx, arrow_cy, offset_y=45)
        print(f"[MonsterTask] Clicking monster entity at ({monster_x}, {monster_y})")
        self.adapter.click(monster_x, monster_y)
        time.sleep(1.5)

        # 3. Detect Monster Action Card / Attack Button
        start_card = time.time()
        atk_matched = False
        atk_cx, atk_cy = 200, 438
        while time.time() - start_card < 2.5:
            sc = self._capture_screenshot()
            atk_matched, atk_score, (atk_cx, atk_cy) = self._detect_monster_attack_button(sc)
            if atk_matched:
                break
            time.sleep(0.3)

        if not atk_matched:
            alt_x, alt_y = self._calculate_monster_entity_point(arrow_cx, arrow_cy, offset_y=72)
            print(f"[MonsterTask] Card not detected. Retrying click at badge ({alt_x}, {alt_y})")
            self.adapter.click(alt_x, alt_y)
            time.sleep(1.5)
            start_card2 = time.time()
            while time.time() - start_card2 < 2.0:
                sc = self._capture_screenshot()
                atk_matched, atk_score, (atk_cx, atk_cy) = self._detect_monster_attack_button(sc)
                if atk_matched:
                    break
                time.sleep(0.3)

        if not atk_matched:
            print("[MonsterTask] MONSTER_ATTACK_BUTTON not detected. Aborting.")
            self._press_esc()
            self._ensure_world_map()
            return MonsterResult.TRANSITION_FAILED

        # 4. Click Attack Button
        print(f"[MonsterTask] Clicking Attack button at ({atk_cx}, {atk_cy})")
        self.adapter.click(atk_cx, atk_cy)

        # 5. Formation Screen Verification / Queue Full Check
        start_form = time.time()
        form_matched = False
        set_out_center = None
        sc = None
        while time.time() - start_form < 4.0:
            sc = self._capture_screenshot()
            if self._detect_queue_full(sc):
                print("[MonsterTask] QUEUE_FULL detected after Attack.")
                return self._handle_queue_full()
            form_matched, form_score, set_out_center = self._detect_formation_screen(sc)
            if form_matched:
                break
            time.sleep(0.3)

        if not form_matched or not set_out_center:
            if sc is not None and self._detect_queue_full(sc):
                print("[MonsterTask] QUEUE_FULL detected after Attack.")
                return self._handle_queue_full()
            print("[MonsterTask] Formation screen not detected. Aborting.")
            self._press_esc()
            self._ensure_world_map()
            return MonsterResult.TRANSITION_FAILED

        # 5b. Out of Mobility Check on Formation Screen
        oom_detected, oom_reason = self._detect_out_of_mobility(sc)
        if oom_detected:
            print(f"[MonsterTask] OUT_OF_MOBILITY detected ({oom_reason}). Aborting.")
            self._press_esc()
            self._ensure_world_map()
            return MonsterResult.OUT_OF_MOBILITY

        # 6. Check NO_TROOPS_AVAILABLE
        if self.no_troops_frame:
            sc = self._capture_screenshot()
            no_troops, _ = self.no_troops_frame.detect(sc)
            if no_troops:
                print("[MonsterTask] NO_TROOPS_AVAILABLE detected. Aborting.")
                self._press_esc()
                self._ensure_world_map()
                return MonsterResult.NO_TROOPS

        # 7. Apply formation troop ratio (if multi-fleet dispatch configured)
        fleet_count = getattr(self.config, 'fleet_count', None)
        if fleet_count is not None:
            current_index = getattr(self, 'current_fleet_index', 1)
            ratio_percent = calculate_fleet_ratio(
                fleet_count=fleet_count,
                current_fleet_index=current_index,
            )
            if ratio_percent is not None:
                print(f"[MonsterTask] Applying formation ratio {ratio_percent}% (fleet {current_index}/{fleet_count})")
                apply_formation_ratio(self.adapter, ratio_percent)
                time.sleep(0.5)
                proof_dir = getattr(self.config, 'screenshot_dir', None)
                if proof_dir:
                    try:
                        os.makedirs(proof_dir, exist_ok=True)
                        proof_path = os.path.join(proof_dir, f"proof_formation_ratio_{ratio_percent}.png")
                        cv2.imwrite(proof_path, self._capture_screenshot())
                        print(f"[MonsterTask] Saved ratio proof: {proof_path}")
                    except Exception as e:
                        print(f"[MonsterTask] Could not save proof screenshot: {e}")
            else:
                print(f"[MonsterTask] Fleet {current_index}/{fleet_count}: using 100% remaining troops")

        # 8. Click Set Out
        print(f"[MonsterTask] Clicking Set Out at {set_out_center}")
        self._click_set_out(set_out_center)

        # 8b. Verify Dispatch Transition & Queue Full / Out of Mobility Guards
        start_disp = time.time()
        dispatched = False
        while time.time() - start_disp < 10.0:
            sc = self._capture_screenshot()
            if self._detect_queue_full(sc):
                print("[MonsterTask] QUEUE_FULL detected after Set Out.")
                return self._handle_queue_full()
            oom_detected, oom_reason = self._detect_out_of_mobility(sc)
            if oom_detected:
                print(f"[MonsterTask] OUT_OF_MOBILITY detected after Set Out ({oom_reason}). Aborting.")
                self._press_esc()
                self._ensure_world_map()
                return MonsterResult.OUT_OF_MOBILITY

            st, _ = self._detect_state(sc)
            radar_m, _ = self.frames["world_map_ready"].detect(sc) if "world_map_ready" in self.frames else (False, 1.0)
            if st == MonsterGameState.WORLD_MAP_READY or radar_m:
                dispatched = True
                break
            time.sleep(0.5)

        if not dispatched:
            print("[MonsterTask] Dispatch transition failed. Formation still open?")
            self._press_esc()
            self._ensure_world_map()
            return MonsterResult.TRANSITION_FAILED

        if not wait_march:
            print("[MonsterTask] Fleet dispatched successfully. Returning immediately (wait_march=False).")
            self.last_world_state = MonsterGameState.WORLD_MAP_READY
            return MonsterResult.SUCCESS

        # 9. Wait for March Completion
        march_timeout = getattr(self.config, "march_timeout", 120.0)
        poll_interval = getattr(self.config, "poll_interval", 3.0)
        returned = self._wait_for_march_completion(march_timeout, poll_interval)
        if not returned:
            print("[MonsterTask] Warning: March round-trip wait reached timeout ceiling.")

        # 10. Final recovery verification
        self._ensure_world_map()
        sc_final = self._capture_screenshot()
        st_final, _ = self._detect_state(sc_final)
        if st_final == MonsterGameState.WORLD_MAP_READY or returned:
            print("[MonsterTask] Monster attack lifecycle completed successfully.")
            self.last_world_state = MonsterGameState.WORLD_MAP_READY
            return MonsterResult.SUCCESS
        else:
            return MonsterResult.TRANSITION_FAILED

    def run(self, wait_march: bool = True) -> MonsterResult:
        """
        Run the complete Monster attack task.

        Args:
            wait_march: If True, waits for march round-trip completion (standard run).
                        If False, returns SUCCESS as soon as fleet dispatch is verified.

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
                if getattr(self.config, "search_only", False):
                    return MonsterResult.FOUND
                return self._handle_attack_and_march(wait_march=wait_march)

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

    def run_dispatch(self) -> MonsterResult:
        """
        Execute single search -> attack -> formation -> set out -> dispatch verification.

        Returns MonsterResult.SUCCESS immediately when fleet has set out without waiting for march return.
        """
        return self.run(wait_march=False)

    def run_loop(self, max_dispatches: Optional[int] = None) -> MonsterLoopResult:
        """
        Coordinate the multi-dispatch monster attack loop.

        Runs repeated dispatches until:
        - max_dispatches reached (returns SUCCESS)
        - OUT_OF_MOBILITY encountered (stops immediately)
        - QUEUE_FULL or NO_TROOPS: waits for active fleet return via FleetTracker; if returned, resumes loop
        - Unrecoverable error (MONSTER_NOT_FOUND, TRANSITION_FAILED, etc.): stops and returns terminal reason
        """
        limit = max_dispatches if max_dispatches is not None else getattr(self.config, 'max_dispatches', None)
        fleet_count = getattr(self.config, 'fleet_count', None)
        tracker = getattr(self, 'fleet_tracker', None) or FleetTracker()
        dispatch_count = 0

        while True:
            if limit is not None and dispatch_count >= limit:
                return MonsterLoopResult(total_dispatches=dispatch_count, terminal_reason=MonsterResult.SUCCESS)

            if fleet_count is not None:
                self.current_fleet_index = (dispatch_count % fleet_count) + 1

            result = self.run_dispatch()

            if result == MonsterResult.OUT_OF_MOBILITY:
                print(f"[MonsterLoop] Out of mobility after {dispatch_count} dispatches.")
                return MonsterLoopResult(total_dispatches=dispatch_count, terminal_reason=result)

            elif result in (MonsterResult.QUEUE_FULL, MonsterResult.NO_TROOPS):
                print(f"[MonsterLoop] {result.value}: Checking active fleets...")
                sc = self._capture_screenshot()
                active = tracker.count_active_fleets(sc)
                if active > 0:
                    print(f"[MonsterLoop] Waiting for at least 1 of {active} active fleets to return...")
                    timeout = getattr(self.config, 'march_timeout', 180.0)
                    returned, remaining = tracker.wait_for_fleet_return(self.adapter, initial_count=active, timeout=timeout)
                    if returned:
                        print(f"[MonsterLoop] Fleet returned! Active fleets now {remaining}. Continuing loop.")
                        continue
                    else:
                        print("[MonsterLoop] Timeout waiting for fleet return.")
                        return MonsterLoopResult(total_dispatches=dispatch_count, terminal_reason=result)
                else:
                    print(f"[MonsterLoop] Zero active fleets and {result.value}. Ending loop.")
                    return MonsterLoopResult(total_dispatches=dispatch_count, terminal_reason=result)

            elif result == MonsterResult.SUCCESS:
                dispatch_count += 1
                print(f"[MonsterLoop] Dispatch #{dispatch_count} complete.")
                time.sleep(1.0)

            else:
                # Terminal error (MONSTER_NOT_FOUND, TRANSITION_FAILED, etc.)
                return MonsterLoopResult(total_dispatches=dispatch_count, terminal_reason=result)
