"""
Gather Resources Task - State machine for gathering resources.

This module implements the Gather task flow using validated Gather frames.
It accepts a configured resource type and performs the search/gather cycle
until completion (QUEUE_FULL or RESOURCE_NOT_FOUND).

Usage:
    task = GatherTask(adapter, resource_type="oil_field")
    result = task.run()
"""

import cv2
import pickle
import time
import os
from enum import Enum
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Tuple

# Shared formation troop ratio utility
from formation_ratio import calculate_fleet_ratio, apply_formation_ratio

# Shared Entry State recovery and ads dismissal module
from entry_recovery import EntryRecovery, EntryState


class GatherResult(Enum):
    """Terminal results for the Gather task."""
    QUEUE_FULL = "QUEUE_FULL"
    RESOURCE_NOT_FOUND = "RESOURCE_NOT_FOUND"
    TIMEOUT = "TIMEOUT"
    UNKNOWN_STATE = "UNKNOWN_STATE"
    TRANSITION_FAILED = "TRANSITION_FAILED"
    INVALID_RESOURCE_TYPE = "INVALID_RESOURCE_TYPE"
    MAIN_CITY_UNREACHABLE = "MAIN_CITY_UNREACHABLE"
    TEST_LIMIT_REACHED = "TEST_LIMIT_REACHED"
    NO_TROOPS_AVAILABLE = "NO_TROOPS_AVAILABLE"


class GameState(Enum):
    """Game states detected by the Gather task."""
    MAIN_CITY = "MAIN_CITY"
    WORLD_MAP_READY = "WORLD_MAP_READY"
    RESOURCE_SEARCH_BASE = "RESOURCE_SEARCH_BASE"
    RESOURCE_SEARCH_FAILED = "RESOURCE_SEARCH_FAILED"
    RESOURCE_ACTION_MENU = "RESOURCE_ACTION_MENU"
    QUEUE_FULL = "QUEUE_FULL"
    GATHER_FORMATION = "GATHER_FORMATION"
    NO_TROOPS_AVAILABLE = "NO_TROOPS_AVAILABLE"
    UNKNOWN = "UNKNOWN"


VALID_GATHER_RESOURCES = (
    "farmstead",
    "oil_field",
    "steel_mill",
    "mineral_mine",
    "gold_mine",
)


@dataclass
class GatherConfig:
    """Configuration for the Gather task."""
    resource_type: str  # one of VALID_GATHER_RESOURCES
    max_scan_passes: int = 2
    max_level: int = 6
    min_level: int = 1
    max_dispatches: int = 0  # 0 = unlimited; >0 = stop after N successful dispatches
    poll_interval: float = 0.5  # seconds between state checks
    transition_timeout: float = 10.0  # seconds to wait for transition
    screenshot_dir: Optional[str] = None  # directory for debug screenshots
    fleet_count: Optional[int] = None  # None/1=full troops; 2-10=split ratio 100/N%


class GatherFrame:
    """Represents a validated Gather frame for state detection."""

    def __init__(self, name: str, pattern_dir: str = "patterns/Gather"):
        self.name = name
        pattern_path = os.path.join(pattern_dir, f"frame_{name}.png")
        pickle_path = os.path.join(pattern_dir, f"frame_{name}.pickle")

        if not os.path.exists(pattern_path):
            raise FileNotFoundError(f"Pattern not found: {pattern_path}")
        if not os.path.exists(pickle_path):
            raise FileNotFoundError(f"Pickle not found: {pickle_path}")

        self.pattern = cv2.imread(pattern_path)
        with open(pickle_path, 'rb') as f:
            data = pickle.load(f)

        # Support both 'ref_box' and 'rectangles' formats
        if 'ref_box' in data:
            self.ref_box = data['ref_box']
            self.boxes = data
        elif 'rectangles' in data:
            self.boxes = data['rectangles']
            # Use the first box as ref_box if not specified
            if 'ref' in self.boxes:
                self.ref_box = self.boxes['ref']
            else:
                first_key = next(iter(self.boxes))
                self.ref_box = self.boxes[first_key]
        else:
            raise ValueError(f"No ref_box or rectangles in {pickle_path}")

        # Extract pattern from reference region
        self.ref_pattern = self._extract_pattern_from_ref()

    def _extract_pattern_from_ref(self) -> cv2.Mat:
        """Extract the reference pattern from the screenshot."""
        # For frames with ref_box, we use the pattern directly
        # The pattern PNG is already the cropped reference
        return self.pattern

    def detect(self, screenshot: cv2.Mat, threshold: float = 0.15) -> Tuple[bool, float]:
        """
        Detect if this frame is present in the screenshot.

        Args:
            screenshot: BGR screenshot (400x652)
            threshold: Match threshold (lower = stricter)

        Returns:
            (detected, score) where score is the template matching score
        """
        h, w = screenshot.shape[:2]

        # Extract ref region from screenshot
        ref_x1 = int(self.ref_box[0][0] * w)
        ref_y1 = int(self.ref_box[0][1] * h)
        ref_x2 = int(self.ref_box[1][0] * w)
        ref_y2 = int(self.ref_box[1][1] * h)

        # Ensure bounds are within image
        ref_x1 = max(0, min(ref_x1, w - 1))
        ref_y1 = max(0, min(ref_y1, h - 1))
        ref_x2 = max(ref_x1 + 1, min(ref_x2, w))
        ref_y2 = max(ref_y1 + 1, min(ref_y2, h))

        ref_region = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]

        if ref_region.size == 0:
            return False, 1.0

        # Template match
        try:
            result = cv2.matchTemplate(ref_region, self.ref_pattern, cv2.TM_SQDIFF_NORMED)
            min_score = result.min()
            return min_score <= threshold, min_score
        except Exception:
            return False, 1.0

    def click_box(self, box_name: str, adapter, screenshot: cv2.Mat) -> bool:
        """
        Click the center of a named box.

        Args:
            box_name: Name of the box to click
            adapter: Emulator adapter with click() method
            screenshot: Current screenshot for coordinate calculation

        Returns:
            True if click was performed
        """
        if box_name not in self.boxes:
            return False

        box = self.boxes[box_name]
        h, w = screenshot.shape[:2]
        cx = int((box[0][0] + box[1][0]) / 2 * w)
        cy = int((box[0][1] + box[1][1]) / 2 * h)
        adapter.click(cx, cy)
        return True


class GatherTask:
    """
    State machine for the Gather Resources task.

    Performs the complete gather cycle:
    1. Navigate to World Map (if needed)
    2. Open Resource Search
    3. Select resource type
    4. Reset level to maximum
    5. Scan levels (6 -> 1)
    6. Handle Search Failed (decrease level)
    7. Handle Resource Found (Gather click)
    8. Handle Queue Full (ESC + return)
    9. Handle Formation (Set Out)
    10. Repeat until completion
    """

    def __init__(self, adapter, config: GatherConfig):
        """
        Args:
            adapter: Emulator adapter (LDPlayerAdapter or BlueStacksAdapter)
            config: Gather task configuration
        """
        self.adapter = adapter
        self.config = config
        self.screenshot_dir = config.screenshot_dir or "debug/gather"

        # Create debug directory
        os.makedirs(self.screenshot_dir, exist_ok=True)

        # Load all Gather frames
        self.frames = {}
        frame_names = [
            "world_map_ready",
            "resource_search",
            "resource_action_menu",
            "resource_search_failed",
            "queue_full",
            "gather_formation",
        ]
        for name in frame_names:
            try:
                self.frames[name] = GatherFrame(name)
            except FileNotFoundError as e:
                print(f"[GatherTask] Warning: Could not load frame {name}: {e}")

        # Load Main City frame using map_menu landmark
        try:
            self.main_city_frame = GatherFrame("main_city_map_menu")
        except FileNotFoundError as e:
            print(f"[GatherTask] Warning: Could not load main_city frame: {e}")
            self.main_city_frame = None

        # Load castle landmark for composite WORLD_MAP_READY detection
        try:
            self.castle_frame = GatherFrame("world_map_castle")
        except FileNotFoundError as e:
            print(f"[GatherTask] Warning: Could not load castle frame: {e}")
            self.castle_frame = None

        # Load no-troops-available Recruit button landmark
        try:
            self.no_troops_frame = GatherFrame("no_troops_available")
        except FileNotFoundError as e:
            print(f"[GatherTask] Warning: Could not load no_troops_available frame: {e}")
            self.no_troops_frame = None

        # State tracking
        self.current_level = config.max_level
        self.scan_pass = 1
        self.screenshot_count = 0
        self.successful_dispatches = 0
        self._current_cycle = 0
        self.last_world_state = None  # Tracks final state after run() completes

    def _load_main_city_frame(self) -> GatherFrame:
        """Load the Main City frame from Navigator patterns."""
        # Create a minimal GatherFrame-like object for main_city
        pattern_path = "patterns/Navigator/frame_main_city.png"
        pickle_path = "patterns/Navigator/frame_main_city.pickle"

        if not os.path.exists(pattern_path) or not os.path.exists(pickle_path):
            return None

        pattern = cv2.imread(pattern_path)
        with open(pickle_path, 'rb') as f:
            data = pickle.load(f)

        boxes = data.get('rectangles', {})
        if 'event_menu' not in boxes:
            return None

        # Create a simple frame-like object
        class MainCityFrame:
            def __init__(self):
                self.name = "main_city"
                self.pattern = pattern
                self.boxes = boxes
                self.ref_box = boxes['event_menu']
                self.ref_pattern = self._extract_pattern()

            def _extract_pattern(self):
                h, w = self.pattern.shape[:2]
                ref_x1 = int(self.ref_box[0][0] * w)
                ref_y1 = int(self.ref_box[0][1] * h)
                ref_x2 = int(self.ref_box[1][0] * w)
                ref_y2 = int(self.ref_box[1][1] * h)
                return self.pattern[ref_y1:ref_y2, ref_x1:ref_x2]

            def detect(self, screenshot, threshold=0.15):
                h, w = screenshot.shape[:2]
                ref_x1 = int(self.ref_box[0][0] * w)
                ref_y1 = int(self.ref_box[0][1] * h)
                ref_x2 = int(self.ref_box[1][0] * w)
                ref_y2 = int(self.ref_box[1][1] * h)
                ref_region = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]
                if ref_region.size == 0:
                    return False, 1.0
                try:
                    result = cv2.matchTemplate(ref_region, self.ref_pattern, cv2.TM_SQDIFF_NORMED)
                    min_score = result.min()
                    return min_score <= threshold, min_score
                except Exception:
                    return False, 1.0

        return MainCityFrame()

    def _capture_screenshot(self) -> cv2.Mat:
        """Capture a BGR screenshot from the adapter."""
        rgb = self.adapter.capture_game_area()
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)

        # Save debug screenshot
        if self.screenshot_dir:
            self.screenshot_count += 1
            path = os.path.join(self.screenshot_dir, f"screenshot_{self.screenshot_count:04d}.png")
            cv2.imwrite(path, bgr)

        return bgr

    def _detect_state(self, screenshot: cv2.Mat) -> GameState:
        """
        Detect the current game state from a screenshot.

        Priority order:
        1. QUEUE_FULL (popup overlay)
        2. RESOURCE_ACTION_MENU (circular menu overlay)
        3. RESOURCE_SEARCH_FAILED (failure message overlay)
        4. NO_TROOPS_AVAILABLE (Recruit button on Formation screen)
        5. GATHER_FORMATION (Set Out button)
        6. RESOURCE_SEARCH_BASE (search panel)
        7. WORLD_MAP_READY (green radar)
        8. MAIN_CITY (map menu)
        """
        # Priority 1: Queue Full popup
        if "queue_full" in self.frames:
            detected, score = self.frames["queue_full"].detect(screenshot)
            if detected:
                return GameState.QUEUE_FULL

        # Priority 2: Resource Action Menu (circular menu with Gather button)
        if "resource_action_menu" in self.frames:
            detected, score = self.frames["resource_action_menu"].detect(screenshot)
            if detected:
                return GameState.RESOURCE_ACTION_MENU

        # Priority 3: Search Failed overlay
        if "resource_search_failed" in self.frames:
            detected, score = self.frames["resource_search_failed"].detect(screenshot)
            if detected:
                return GameState.RESOURCE_SEARCH_FAILED

        # Priority 4: No Troops Available (Recruit button on Formation screen)
        if self.no_troops_frame:
            detected, score = self.no_troops_frame.detect(screenshot)
            if detected:
                return GameState.NO_TROOPS_AVAILABLE

        # Priority 5: Gather Formation (Set Out button)
        if "gather_formation" in self.frames:
            detected, score = self.frames["gather_formation"].detect(screenshot)
            if detected:
                return GameState.GATHER_FORMATION

        # Priority 6: Resource Search Base (search panel)
        if "resource_search" in self.frames:
            detected, score = self.frames["resource_search"].detect(screenshot)
            if detected:
                return GameState.RESOURCE_SEARCH_BASE

        # Priority 7: World Map Ready (composite: radar AND castle)
        # Both landmarks must be present to confirm WORLD_MAP_READY.
        # This prevents false-positives where Main City's blue/green circle
        # matches the radar template.
        if "world_map_ready" in self.frames:
            radar_detected, radar_score = self.frames["world_map_ready"].detect(screenshot)
            if radar_detected:
                # Radar detected - now check castle to confirm it's truly World Map
                if self.castle_frame:
                    castle_detected, castle_score = self.castle_frame.detect(screenshot)
                    if castle_detected:
                        return GameState.WORLD_MAP_READY
                    # else: Radar present but castle absent - this is Main City, skip
                else:
                    # No castle frame loaded - fall back to radar only (legacy)
                    return GameState.WORLD_MAP_READY

        # Priority 7: Main City
        if self.main_city_frame:
            detected, score = self.main_city_frame.detect(screenshot)
            if detected:
                return GameState.MAIN_CITY

        return GameState.UNKNOWN

    def _wait_for_state(
        self,
        expected_state: GameState,
        timeout: float = None,
        interval: float = None,
        extra_check: Optional[GameState] = None,
    ) -> Tuple[bool, Optional[GameState]]:
        """
        Wait for a specific state to appear.

        Args:
            expected_state: State to wait for
            timeout: Maximum wait time in seconds
            interval: Polling interval in seconds
            extra_check: Additional state to check for (returns early if found)

        Returns:
            (found, actual_state)
        """
        timeout = timeout or self.config.transition_timeout
        interval = interval or self.config.poll_interval
        start_time = time.time()

        while time.time() - start_time < timeout:
            screenshot = self._capture_screenshot()
            state = self._detect_state(screenshot)

            if state == expected_state:
                return True, state

            if extra_check and state == extra_check:
                return False, state

            time.sleep(interval)

        # Final check
        screenshot = self._capture_screenshot()
        state = self._detect_state(screenshot)
        return state == expected_state, state

    def _press_esc(self):
        """Press ESC key."""
        self.adapter.send_key("{ESC}")
        time.sleep(0.5)

    def _wait_for_clean_resource_search_base(self, timeout=2.5, interval=0.10) -> bool:
        """
        Wait until RESOURCE_SEARCH_BASE is stable and clean.

        A clean base means:
        - RESOURCE_SEARCH_BASE detected
        - RESOURCE_SEARCH_FAILED NOT detected
        - RESOURCE_ACTION_MENU NOT detected

        Args:
            timeout: Maximum wait time in seconds
            interval: Polling interval in seconds

        Returns:
            True if clean base verified, False if timeout
        """
        print(f"[CLEAN BASE] waiting")
        start_time = time.time()
        poll_count = 0

        while time.time() - start_time < timeout:
            screenshot = self._capture_screenshot()
            elapsed = time.time() - start_time
            poll_count += 1

            # Check base
            base_detected, base_score = (False, 1.0)
            sf_detected, sf_score = (False, 1.0)
            am_detected, am_score = (False, 1.0)

            if "resource_search" in self.frames:
                base_detected, base_score = self.frames["resource_search"].detect(screenshot)
            if "resource_search_failed" in self.frames:
                sf_detected, sf_score = self.frames["resource_search_failed"].detect(screenshot)
            if "resource_action_menu" in self.frames:
                am_detected, am_score = self.frames["resource_action_menu"].detect(screenshot)

            # Clean base: base present, no SF, no AM
            if base_detected and not sf_detected and not am_detected:
                print(f"[CLEAN BASE] PASS elapsed={elapsed:.2f}s polls={poll_count}")
                print(f"  base={base_detected} (score={base_score:.4f})")
                print(f"  search_failed={sf_detected}")
                print(f"  action_menu={am_detected}")
                return True

            time.sleep(interval)

        # Timeout — log final state
        screenshot = self._capture_screenshot()
        elapsed = time.time() - start_time

        base_detected, base_score = (False, 1.0)
        sf_detected, sf_score = (False, 1.0)
        am_detected, am_score = (False, 1.0)

        if "resource_search" in self.frames:
            base_detected, base_score = self.frames["resource_search"].detect(screenshot)
        if "resource_search_failed" in self.frames:
            sf_detected, sf_score = self.frames["resource_search_failed"].detect(screenshot)
        if "resource_action_menu" in self.frames:
            am_detected, am_score = self.frames["resource_action_menu"].detect(screenshot)

        print(f"[CLEAN BASE] TIMEOUT elapsed={elapsed:.2f}s polls={poll_count}")
        print(f"  base={base_detected} (score={base_score:.4f})")
        print(f"  search_failed={sf_detected} (score={sf_score:.4f})")
        print(f"  action_menu={am_detected} (score={am_score:.4f})")
        return False

    def _click_green_radar(self, screenshot: cv2.Mat) -> bool:
        """Click the green radar/resource-search control on World Map."""
        if "world_map_ready" not in self.frames:
            return False
        return self.frames["world_map_ready"].click_box("click", self.adapter, screenshot)

    def _select_resource_type(self, screenshot: cv2.Mat) -> bool:
        """Select the configured resource type in Resource Search."""
        if "resource_search" not in self.frames:
            return False

        resource_type = self.config.resource_type
        if resource_type not in self.frames["resource_search"].boxes:
            return False

        return self.frames["resource_search"].click_box(resource_type, self.adapter, screenshot)

    def _reset_level_to_max(self, screenshot: cv2.Mat):
        """Reset the search level to maximum by pressing level_increase up to 5 times."""
        if "resource_search" not in self.frames:
            return

        frame = self.frames["resource_search"]
        if "level_increase" not in frame.boxes:
            return

        # Press level_increase up to 5 times
        for _ in range(5):
            frame.click_box("level_increase", self.adapter, screenshot)
            time.sleep(0.2)

        self.current_level = self.config.max_level

    def _click_go(self, screenshot: cv2.Mat) -> bool:
        """Click the Go button in Resource Search."""
        if "resource_search" not in self.frames:
            return False
        return self.frames["resource_search"].click_box("go", self.adapter, screenshot)

    def _click_level_decrease(self, screenshot: cv2.Mat) -> bool:
        """Click the level decrease button."""
        if "resource_search" not in self.frames:
            return False
        return self.frames["resource_search"].click_box("level_decrease", self.adapter, screenshot)

    def _click_level_increase(self, screenshot: cv2.Mat) -> bool:
        """Click the level increase button."""
        if "resource_search" not in self.frames:
            return False
        return self.frames["resource_search"].click_box("level_increase", self.adapter, screenshot)

    def _click_gather(self, screenshot: cv2.Mat) -> bool:
        """Click the Gather button in the action menu."""
        if "resource_action_menu" not in self.frames:
            return False
        return self.frames["resource_action_menu"].click_box("click", self.adapter, screenshot)

    def _click_set_out(self, screenshot: cv2.Mat) -> bool:
        """Click the Set Out button on Formation screen."""
        if "gather_formation" not in self.frames:
            return False

        frame = self.frames["gather_formation"]
        if "set_out" not in frame.boxes:
            print("[GatherTask] ERROR: SET_OUT_BOX_NOT_FOUND in gather_formation frame")
            return False

        # Apply formation troop ratio if multi-fleet dispatch is configured
        fleet_count = getattr(self.config, 'fleet_count', None)
        if fleet_count is not None:
            current_index = self.successful_dispatches + 1
            ratio_percent = calculate_fleet_ratio(
                fleet_count=fleet_count,
                current_fleet_index=current_index,
            )
            if ratio_percent is not None:
                print(f"[GatherTask] Applying formation ratio {ratio_percent}% (fleet {current_index}/{fleet_count})")
                apply_formation_ratio(self.adapter, ratio_percent)
                time.sleep(0.5)
            else:
                print(f"[GatherTask] Fleet {current_index}/{fleet_count}: using 100% remaining troops")

        return frame.click_box("set_out", self.adapter, screenshot)


    def _ensure_world_map(self) -> Tuple[bool, Optional[GameState]]:
        """
        Ensure we are on the World Map Ready state.

        If on Main City, click the map button.
        If on other states, try to recover using EntryRecovery (ESC + close X buttons).

        Returns:
            (success, current_state)
        """
        screenshot = self._capture_screenshot()
        state = self._detect_state(screenshot)

        if state == GameState.WORLD_MAP_READY:
            return True, state

        if state == GameState.MAIN_CITY:
            # Click the map button (bottom-left area)
            # The map button is at approximately (50, 620) in game coordinates
            self.adapter.click(50, 620)
            time.sleep(1)

            # Wait for World Map Ready
            found, state = self._wait_for_state(GameState.WORLD_MAP_READY)
            return found, state

        # Delegate modal/ads recovery to EntryRecovery
        recovery = EntryRecovery(
            adapter=self.adapter,
            capture_fn=self._capture_screenshot,
            sleep_fn=time.sleep,
        )
        if hasattr(self, "frames"):
            for name in ["world_map_ready", "world_map_castle", "main_city_map_menu"]:
                if name in self.frames and self.frames[name] is not None:
                    recovery.frames[name] = self.frames[name]

        success, _ = recovery.ensure_entry_state(EntryState.WORLD_MAP_READY, max_attempts=3)
        screenshot = self._capture_screenshot()
        state = self._detect_state(screenshot)
        if success or state == GameState.WORLD_MAP_READY:
            return True, GameState.WORLD_MAP_READY

        return False, state

    def _open_resource_search(self) -> Tuple[bool, GameState]:
        """
        Open the Resource Search panel from World Map Ready.

        Returns:
            (success, current_state)
        """
        screenshot = self._capture_screenshot()
        state = self._detect_state(screenshot)

        if state != GameState.WORLD_MAP_READY:
            return False, state

        print(f"[WORLD MAP] verified")
        print(f"[RADAR] click")

        # Click green radar
        self._click_green_radar(screenshot)
        time.sleep(1)

        # Wait for Resource Search Base
        found, state = self._wait_for_state(GameState.RESOURCE_SEARCH_BASE)
        if found:
            print(f"[RESOURCE SEARCH] opened")
        return found, state

    def _select_and_reset_level(self, screenshot: cv2.Mat):
        """Select resource type and reset level to maximum."""
        self._select_resource_type(screenshot)
        time.sleep(0.3)
        self._reset_level_to_max(screenshot)
        time.sleep(0.3)

    def _scan_level(self) -> Tuple[GameState, Optional[GameState]]:
        """
        Scan the current level by clicking Go and waiting for result.

        Uses fast polling: 0.4s initial wait, 0.15s interval, 5.0s timeout.
        Requires clean RESOURCE_SEARCH_BASE before clicking Go.

        Returns:
            (result_state, detail_state)
        """
        # Clean-base guard: wait until previous Search Failed overlay clears
        if not self._wait_for_clean_resource_search_base(timeout=2.5, interval=0.10):
            print(f"[GO PRECHECK] CLEAN BASE FAILED — returning TRANSITION_FAILED")
            return GameState.UNKNOWN, None

        print(f"[GO PRECHECK] clean RESOURCE_SEARCH_BASE confirmed")

        # Capture fresh screenshot
        screenshot = self._capture_screenshot()

        # Click Go
        self._click_go(screenshot)
        print(f"[GO] click")

        # Fast polling for result (approved timing)
        initial_wait = 0.4
        poll_interval = 0.15
        result_timeout = 5.0

        time.sleep(initial_wait)
        print(f"[GO WAIT] start")

        # Best-score tracking across entire poll window
        best_sf_score = 1.0
        best_sf_time = 0.0
        best_sf_detected = False
        best_sf_frame = None

        best_am_score = 1.0
        best_am_time = 0.0
        best_am_detected = False

        start_time = time.time()
        poll_count = 0
        while time.time() - start_time < result_timeout:
            screenshot = self._capture_screenshot()
            state = self._detect_state(screenshot)
            elapsed = time.time() - start_time
            poll_count += 1

            # Direct detector scores for key frames
            sf_detected, sf_score = (False, 1.0)
            am_detected, am_score = (False, 1.0)
            base_detected, base_score = (False, 1.0)

            if "resource_search_failed" in self.frames:
                sf_detected, sf_score = self.frames["resource_search_failed"].detect(screenshot)
            if "resource_action_menu" in self.frames:
                am_detected, am_score = self.frames["resource_action_menu"].detect(screenshot)
            if "resource_search" in self.frames:
                base_detected, base_score = self.frames["resource_search"].detect(screenshot)

            # Track best SF score
            if sf_score < best_sf_score:
                best_sf_score = sf_score
                best_sf_time = elapsed
                best_sf_detected = sf_detected
                best_sf_frame = screenshot.copy()

            # Track best AM score
            if am_score < best_am_score:
                best_am_score = am_score
                best_am_time = elapsed
                best_am_detected = am_detected

            # Per-poll log
            print(f"[GO POLL] t={elapsed:.2f}")
            print(f"  state={state.value}")
            print(f"  sf={sf_score:.4f} {'true' if sf_detected else 'false'}")
            print(f"  am={am_score:.4f} {'true' if am_detected else 'false'}")
            print(f"  base={base_score:.4f} {'true' if base_detected else 'false'}")

            # State mismatch detection
            if sf_detected and state != GameState.RESOURCE_SEARCH_FAILED:
                print(f"[STATE MISMATCH]")
                print(f"  direct_search_failed=True")
                print(f"  shared_state={state.value}")
            if am_detected and state != GameState.RESOURCE_ACTION_MENU:
                print(f"[STATE MISMATCH]")
                print(f"  direct_action_menu=True")
                print(f"  shared_state={state.value}")

            # Decisive state check (same priority as before)
            if state == GameState.RESOURCE_ACTION_MENU:
                print(f"[GO WAIT] decisive state={state.value} elapsed={elapsed:.2f}s polls={poll_count}")
                return GameState.RESOURCE_ACTION_MENU, state
            elif state == GameState.RESOURCE_SEARCH_FAILED:
                print(f"[GO WAIT] decisive state={state.value} elapsed={elapsed:.2f}s polls={poll_count}")
                return GameState.RESOURCE_SEARCH_FAILED, state
            elif state == GameState.QUEUE_FULL:
                print(f"[GO WAIT] decisive state={state.value} elapsed={elapsed:.2f}s polls={poll_count}")
                return GameState.QUEUE_FULL, state

            time.sleep(poll_interval)

        # TIMEOUT — evaluate final screenshot for hybrid decision
        print(f"[GO WAIT] TIMEOUT after {result_timeout}s polls={poll_count}")
        screenshot = self._capture_screenshot()

        # Direct detector results on final frame
        am_detected, am_score = (False, 1.0)
        sf_detected, sf_score = (False, 1.0)
        base_detected, base_score = (False, 1.0)

        if "resource_action_menu" in self.frames:
            am_detected, am_score = self.frames["resource_action_menu"].detect(screenshot)
        if "resource_search_failed" in self.frames:
            sf_detected, sf_score = self.frames["resource_search_failed"].detect(screenshot)
        if "resource_search" in self.frames:
            base_detected, base_score = self.frames["resource_search"].detect(screenshot)

        # Decision order (human-approved):
        # 1. ACTION_MENU detected → FOUND
        # 2. SEARCH_FAILED detected → FAILED
        # 3. RESOURCE_SEARCH_BASE present + no ACTION_MENU → inferred FAILED
        # 4. Otherwise → TRANSITION_FAILED
        if am_detected:
            print(f"[GO WAIT] timeout with ACTION_MENU detected -> FOUND")
            return GameState.RESOURCE_ACTION_MENU, GameState.RESOURCE_ACTION_MENU

        if sf_detected:
            print(f"[GO WAIT] timeout with SEARCH_FAILED detected -> FAILED")
            return GameState.RESOURCE_SEARCH_FAILED, GameState.RESOURCE_SEARCH_FAILED

        if base_detected:
            print(f"[GO WAIT] timeout with RESOURCE_SEARCH_BASE still present")
            print(f"[SEARCH RESULT] INFERRED_SEARCH_FAILED")
            print(f"  cycle={getattr(self, '_current_cycle', '?')} pass={self.scan_pass} level={self.current_level}")
            print(f"  base_score={base_score:.4f}")
            print(f"  action_menu_score={am_score:.4f}")
            return GameState.RESOURCE_SEARCH_FAILED, GameState.RESOURCE_SEARCH_FAILED

        # Cannot classify — safe fallback
        print(f"[GO WAIT] timeout with unclassifiable state -> TRANSITION_FAILED")
        self._log_timeout_diagnostics_with_best(
            screenshot, best_sf_score, best_sf_time, best_sf_detected, best_sf_frame,
            best_am_score, best_am_time, best_am_detected)
        return GameState.UNKNOWN, None

    def _log_timeout_diagnostics_with_best(self, screenshot, best_sf_score, best_sf_time,
                                            best_sf_detected, best_sf_frame,
                                            best_am_score, best_am_time, best_am_detected):
        """Log direct detector results with best-score summary for timeout diagnosis."""
        print(f"[TIMEOUT DIAG]")

        # Shared _detect_state result
        state = self._detect_state(screenshot)
        print(f"  state={state.value}")

        # Individual detector scores on final frame
        sf_detected, sf_score = (False, 1.0)
        am_detected, am_score = (False, 1.0)
        base_detected, base_score = (False, 1.0)

        if "resource_search_failed" in self.frames:
            sf_detected, sf_score = self.frames["resource_search_failed"].detect(screenshot)
        if "resource_action_menu" in self.frames:
            am_detected, am_score = self.frames["resource_action_menu"].detect(screenshot)
        if "resource_search" in self.frames:
            base_detected, base_score = self.frames["resource_search"].detect(screenshot)

        print(f"  final frame:")
        print(f"    search_failed score={sf_score:.4f} detected={sf_detected}")
        print(f"    action_menu score={am_score:.4f} detected={am_detected}")
        print(f"    resource_search score={base_score:.4f} detected={base_detected}")

        # Best observed during entire poll window
        print(f"  best observed:")
        print(f"    search_failed score={best_sf_score:.4f} at {best_sf_time:.2f}s detected={best_sf_detected}")
        print(f"    action_menu score={best_am_score:.4f} at {best_am_time:.2f}s detected={best_am_detected}")

        # Save debug screenshots
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        cycle = getattr(self, '_current_cycle', 0)
        sp = self.scan_pass
        lv = self.current_level
        prefix = f"cycle{cycle}_pass{sp}_level{lv}"

        # Save timeout frame
        timeout_path = os.path.join(self.screenshot_dir, f"{prefix}_timeout_{ts}.png")
        cv2.imwrite(timeout_path, screenshot)
        print(f"  timeout frame: {timeout_path}")

        # Always save best SF frame (regardless of detected status)
        if best_sf_frame is not None:
            best_sf_path = os.path.join(self.screenshot_dir, f"{prefix}_best_sf_{ts}.png")
            cv2.imwrite(best_sf_path, best_sf_frame)
            print(f"[BEST SF FRAME]")
            print(f"  score={best_sf_score:.4f}")
            print(f"  time={best_sf_time:.2f}s")
            print(f"  detected={best_sf_detected}")
            print(f"  path={best_sf_path}")

    def _handle_search_failed(self, screenshot: cv2.Mat) -> bool:
        """
        Handle Search Failed by decreasing level.

        Returns:
            True if level was decreased successfully
        """
        if self.current_level > self.config.min_level:
            self._click_level_decrease(screenshot)
            self.current_level -= 1
            time.sleep(0.3)
            return True
        return False

    def _handle_resource_found(self) -> Tuple[bool, GameState]:
        """
        Handle Resource Found (Action Menu detected).

        Performs two Gather clicks with verification.

        Returns:
            (success, next_state)
        """
        # First Gather click
        print(f"[GATHER 1] click")
        screenshot = self._capture_screenshot()
        self._click_gather(screenshot)
        time.sleep(1)

        # Verify Resource Search disappeared and Action Menu still present
        screenshot = self._capture_screenshot()
        state = self._detect_state(screenshot)

        if state != GameState.RESOURCE_ACTION_MENU:
            print(f"[GATHER 1] verify FAILED: state={state.value}")
            return False, state

        # Check that Resource Search is NOT detected
        if "resource_search" in self.frames:
            search_detected, search_score = self.frames["resource_search"].detect(screenshot)
            if search_detected:
                print(f"[GATHER 1] WARNING: Resource Search still visible (score={search_score:.4f}")
                # Wait a bit more
                time.sleep(1)
                screenshot = self._capture_screenshot()
                state = self._detect_state(screenshot)
                if state != GameState.RESOURCE_ACTION_MENU:
                    return False, state

        print(f"[GATHER 1] ACTION_MENU present, SEARCH_BASE absent -> PASS")

        # Second Gather click
        print(f"[GATHER 2] click")
        self._click_gather(screenshot)
        time.sleep(1)

        # Wait for next state (Queue Full or Formation)
        screenshot = self._capture_screenshot()
        state = self._detect_state(screenshot)

        if state == GameState.QUEUE_FULL:
            print(f"[GATHER 2] -> QUEUE_FULL")
            return True, GameState.QUEUE_FULL
        elif state == GameState.GATHER_FORMATION:
            print(f"[GATHER 2] -> GATHER_FORMATION")
            return True, GameState.GATHER_FORMATION
        elif state == GameState.NO_TROOPS_AVAILABLE:
            print(f"[GATHER 2] -> NO_TROOPS_AVAILABLE")
            return True, GameState.NO_TROOPS_AVAILABLE
        else:
            # Wait a bit more
            print(f"[GATHER 2] waiting for formation, current state={state.value}")
            found, state = self._wait_for_state(
                GameState.GATHER_FORMATION,
                timeout=5,
                extra_check=GameState.QUEUE_FULL,
            )
            if found:
                print(f"[GATHER 2] -> GATHER_FORMATION")
            elif state == GameState.NO_TROOPS_AVAILABLE:
                print(f"[GATHER 2] -> NO_TROOPS_AVAILABLE")
                return True, GameState.NO_TROOPS_AVAILABLE
            elif state == GameState.QUEUE_FULL:
                print(f"[GATHER 2] -> QUEUE_FULL")
                return True, GameState.QUEUE_FULL
            else:
                print(f"[GATHER 2] -> {state.value if state else 'None'}")
            return found, state

    def _handle_queue_full(self) -> Tuple[bool, GatherResult]:
        """
        Handle Queue Full popup.

        Primary: Press ESC once and wait for World Map Ready.
        Fallback: Click top-left safe corner if ESC didn't recover.

        Returns:
            (success, result)
            - success=True if WORLD_MAP_READY was recovered
            - result is always GatherResult.QUEUE_FULL
        """
        # Step A: Press ESC once
        print(f"[QUEUE FULL] ESC")
        self._press_esc()

        # Step B: Wait briefly for WORLD_MAP_READY
        found, state = self._wait_for_state(GameState.WORLD_MAP_READY, timeout=5)

        if found:
            print(f"[QUEUE FULL] -> WORLD_MAP_READY via ESC")
            return True, GatherResult.QUEUE_FULL

        # Step D: ESC didn't work — fallback to top-left safe corner click
        fallback_gx, fallback_gy = 10, 10
        print(f"[QUEUE FULL] corner_fallback ({fallback_gx},{fallback_gy})")
        self.adapter.click(fallback_gx, fallback_gy)

        # Step E: Wait again for WORLD_MAP_READY
        found, state = self._wait_for_state(GameState.WORLD_MAP_READY, timeout=5)

        if found:
            print(f"[QUEUE FULL] -> WORLD_MAP_READY via corner")
        else:
            print(f"[QUEUE FULL] FAILED: state={state.value if state else 'None'}")

        return found, GatherResult.QUEUE_FULL

    def _handle_formation(self) -> Tuple[bool, GameState]:
        """
        Handle Gather Formation screen.

        Check for NO_TROOPS_AVAILABLE (Recruit button) before Set Out.
        If Recruit detected: ESC once, verify WORLD_MAP_READY, return NO_TROOPS_AVAILABLE.
        Otherwise: click Set Out, verify WORLD_MAP_READY, increment dispatches.

        Returns:
            (success, next_state)
        """
        screenshot = self._capture_screenshot()

        # Check for NO_TROOPS_AVAILABLE before attempting Set Out
        if self.no_troops_frame:
            recruit_detected, recruit_score = self.no_troops_frame.detect(screenshot)
            if recruit_detected:
                print(f"[FORMATION] NO_TROOPS_AVAILABLE detected")
                print(f"[NO TROOPS] Recruit button present (score={recruit_score:.4f})")
                print(f"[NO TROOPS] do not click Recruit")
                print(f"[NO TROOPS] do not click Set Out")
                return self._handle_no_troops()

        # Normal Formation flow: click Set Out
        print(f"[SET OUT] click")
        self._click_set_out(screenshot)
        time.sleep(1)

        # Wait for World Map Ready
        found, state = self._wait_for_state(GameState.WORLD_MAP_READY, timeout=15)

        if found:
            self.successful_dispatches += 1
            print(f"[SET OUT] -> WORLD_MAP_READY")
            print(f"[DISPATCH] {self.successful_dispatches}/{self.config.max_dispatches or 'unlimited'}")
        else:
            print(f"[SET OUT] FAILED: state={state.value if state else 'None'}")

        return found, state

    def _handle_no_troops(self) -> Tuple[bool, GameState]:
        """
        Handle NO_TROOPS_AVAILABLE recovery.

        Primary: ESC once, verify WORLD_MAP_READY.
        Fallback: click top-left safe corner (10,10), verify WORLD_MAP_READY.

        Returns:
            (True, NO_TROOPS_AVAILABLE) if recovered
            (False, TRANSITION_FAILED) if recovery failed
        """
        # Primary: ESC once
        print(f"[NO TROOPS] ESC")
        self._press_esc()

        # Wait for WORLD_MAP_READY
        found, state = self._wait_for_state(GameState.WORLD_MAP_READY, timeout=5)

        if found:
            print(f"[NO TROOPS] -> WORLD_MAP_READY via ESC")
            return True, GameState.NO_TROOPS_AVAILABLE

        # Fallback: top-left safe corner click
        fallback_gx, fallback_gy = 10, 10
        print(f"[NO TROOPS] corner_fallback ({fallback_gx},{fallback_gy})")
        self.adapter.click(fallback_gx, fallback_gy)

        # Wait again for WORLD_MAP_READY
        found, state = self._wait_for_state(GameState.WORLD_MAP_READY, timeout=5)

        if found:
            print(f"[NO TROOPS] -> WORLD_MAP_READY via corner")
            return True, GameState.NO_TROOPS_AVAILABLE

        print(f"[NO TROOPS] FAILED: state={state.value if state else 'None'}")
        return False, GameState.UNKNOWN

    def _run_single_scan_pass(self) -> Tuple[bool, GatherResult]:
        """
        Run a single scan pass from level 6 down to 1.

        Returns:
            (completed, result)
            - completed=True means resource was found and gathered
            - result is the final result if scan pass completed without finding resource
        """
        self.current_level = self.config.max_level

        # Select resource type and reset level
        screenshot = self._capture_screenshot()
        self._select_and_reset_level(screenshot)
        print(f"[RESOURCE] selected {self.config.resource_type}")
        print(f"[LEVEL RESET] logical level={self.config.max_level}")

        # Scan from max_level down to min_level
        for level in range(self.config.max_level, self.config.min_level - 1, -1):
            self.current_level = level
            print(f"[SEARCH] pass={self.scan_pass} level={level}")

            result_state, detail = self._scan_level()

            if result_state == GameState.RESOURCE_ACTION_MENU:
                # Resource found!
                success, next_state = self._handle_resource_found()
                if success:
                    if next_state == GameState.QUEUE_FULL:
                        queue_found, queue_result = self._handle_queue_full()
                        return False, queue_result
                    elif next_state == GameState.QUEUE_FULL:
                        queue_found, queue_result = self._handle_queue_full()
                        return False, queue_result
                    elif next_state == GameState.GATHER_FORMATION or next_state == GameState.NO_TROOPS_AVAILABLE:
                        success, next_state = self._handle_formation()
                        if success:
                            if next_state == GameState.NO_TROOPS_AVAILABLE:
                                # No troops available - terminal state
                                return False, GatherResult.NO_TROOPS_AVAILABLE
                            return True, None  # Successfully gathered
                        else:
                            return False, GatherResult.TRANSITION_FAILED
                else:
                    return False, GatherResult.TRANSITION_FAILED

            elif result_state == GameState.RESOURCE_SEARCH_FAILED:
                # Search failed - decrease level
                screenshot = self._capture_screenshot()
                if not self._handle_search_failed(screenshot):
                    # Level already at minimum
                    continue
                # Continue to next iteration (level will be decreased)

            elif result_state == GameState.QUEUE_FULL:
                queue_found, queue_result = self._handle_queue_full()
                return queue_found, queue_result

            elif result_state == GameState.UNKNOWN:
                return False, GatherResult.TIMEOUT

        # Scan pass completed without finding resource
        return False, None

    def run(self) -> GatherResult:
        """
        Run the complete Gather task.

        Returns:
            GatherResult indicating the outcome

        After run() completes, self.last_world_state contains the final
        detected GameState (or None if never reached world map).
        """
        print(f"[GatherTask] Starting Gather task for {self.config.resource_type}")

        # Validate resource type
        if self.config.resource_type not in VALID_GATHER_RESOURCES:
            print(f"[GatherTask] Unsupported resource_type: {self.config.resource_type}")
            print(f"[GatherTask] Valid types: {', '.join(VALID_GATHER_RESOURCES)}")
            self.last_world_state = None
            return GatherResult.INVALID_RESOURCE_TYPE

        # Ensure we're on World Map Ready
        success, state = self._ensure_world_map()
        if not success:
            print(f"[GatherTask] Failed to reach World Map Ready. Current state: {state}")
            self.last_world_state = state
            return GatherResult.MAIN_CITY_UNREACHABLE

        # Main search loop
        while True:
            # Check dispatch limit before starting a new cycle
            if (self.config.max_dispatches > 0 and
                    self.successful_dispatches >= self.config.max_dispatches):
                print(f"[GatherTask] Dispatch limit reached: "
                      f"{self.successful_dispatches}/{self.config.max_dispatches}")
                self.last_world_state = GameState.WORLD_MAP_READY
                return GatherResult.TEST_LIMIT_REACHED

            cycle_num = self.successful_dispatches + 1
            self._current_cycle = cycle_num
            print(f"[CYCLE {cycle_num}] dispatches={self.successful_dispatches}/{self.config.max_dispatches or 'unlimited'}")

            # Run scan passes for this cycle
            for scan_pass in range(1, self.config.max_scan_passes + 1):
                self.scan_pass = scan_pass
                print(f"[GatherTask] Starting scan pass {scan_pass}")

                # Open Resource Search
                found, state = self._open_resource_search()
                if not found:
                    print(f"[GatherTask] Failed to open Resource Search. State: {state}")
                    self.last_world_state = state
                    return GatherResult.TRANSITION_FAILED

                # Run single scan pass
                completed, result = self._run_single_scan_pass()

                if completed:
                    print(f"[GatherTask] Resource gathered successfully!")
                    # Dispatch counter incremented in _handle_formation
                    # Start next cycle from WORLD_MAP_READY
                    break

                if result == GatherResult.QUEUE_FULL:
                    self.last_world_state = GameState.WORLD_MAP_READY
                    return GatherResult.QUEUE_FULL

                if result is not None:
                    # NO_TROOPS_AVAILABLE: recovery already ensured WORLD_MAP_READY
                    if result == GatherResult.NO_TROOPS_AVAILABLE:
                        self.last_world_state = GameState.WORLD_MAP_READY
                    else:
                        self.last_world_state = GameState.WORLD_MAP_READY
                    return result

                # Scan pass completed without finding resource
                print(f"[GatherTask] Scan pass {scan_pass} completed without finding resource")

                # If this was the last scan pass, return RESOURCE_NOT_FOUND
                if scan_pass == self.config.max_scan_passes:
                    # Press ESC to close Resource Search
                    self._press_esc()
                    time.sleep(0.5)

                    # Wait for World Map Ready
                    found, state = self._wait_for_state(GameState.WORLD_MAP_READY, timeout=10)
                    if not found:
                        print(f"[GatherTask] Warning: After final ESC, state is {state}")

                    self.last_world_state = state
                    return GatherResult.RESOURCE_NOT_FOUND

        self.last_world_state = GameState.WORLD_MAP_READY
        return GatherResult.RESOURCE_NOT_FOUND
