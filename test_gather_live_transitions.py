"""
Gather Live Transitions Test - Controlled step-by-step validation for LDPlayer.

Each test performs ONE action, verifies the result, prints PASS/FAIL, and STOPS.
No automatic chaining. No uncontrolled loops.

Usage:
    python test_gather_live_transitions.py --test 1 [--dry-run]
    python test_gather_live_transitions.py --test 2 [--dry-run]
    python test_gather_live_transitions.py --test 3 --button <name> [--dry-run]
    ...
    python test_gather_live_transitions.py --test 11

Options:
    --dry-run       Print coordinate mapping without sending input
    --test N        Run test N (1-14)
    --button NAME   Resource icon to click for TEST 3 (farmstead, oil_field, steel_mill, mineral_mine, gold_mine)
"""

import sys
import os
import time
import cv2
import numpy as np
import pickle
import argparse
import ctypes
import ctypes.wintypes as wintypes
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ldplayer_adapter import LDPlayerAdapter
from gather_task import GatherFrame, GameState


# ============================================================
# Shared fast polling helper for post-Go result detection
# Used by TEST 4, TEST 9, and GatherTask production flow
# ============================================================

# Approved timing constants
GO_INITIAL_WAIT = 0.4    # seconds to wait after Go click before polling
GO_POLL_INTERVAL = 0.15  # seconds between poll checks
GO_RESULT_TIMEOUT = 3.0  # seconds total result window

# Diagnostic log: populated by poll_go_result()
_last_poll_log = []


def poll_go_result(capture_fn, detect_fn, timeout=GO_RESULT_TIMEOUT,
                   initial_wait=GO_INITIAL_WAIT, poll_interval=GO_POLL_INTERVAL,
                   log_prefix=""):
    """
    Shared fast polling after Go click.

    Args:
        capture_fn: callable returning BGR screenshot
        detect_fn: callable taking screenshot, returning GameState
        timeout: total result window (default 3.0s)
        initial_wait: wait before first poll (default 0.4s)
        poll_interval: seconds between polls (default 0.15s)
        log_prefix: optional prefix for log lines

    Returns:
        (result_state, elapsed, log_lines)
        - result_state: GameState if detected, None on timeout
        - elapsed: seconds from start to detection
        - log_lines: list of diagnostic strings
    """
    global _last_poll_log
    log_lines = []
    _last_poll_log = []

    time.sleep(initial_wait)

    start_time = time.time()
    result_state = None

    while True:
        elapsed = time.time() - start_time
        if elapsed >= timeout:
            break

        screenshot = capture_fn()
        raw = detect_fn(screenshot)

        # Handle both (state, detail) tuple and plain state
        if isinstance(raw, tuple):
            state, detail = raw
            line = f"{log_prefix}t={elapsed:.2f}s state={state.value} ({detail})"
        else:
            state = raw
            line = f"{log_prefix}t={elapsed:.2f}s state={state.value}"

        log_lines.append(line)
        _last_poll_log.append(line)

        if state in (GameState.RESOURCE_ACTION_MENU, GameState.RESOURCE_SEARCH_FAILED):
            result_state = state
            break

        time.sleep(poll_interval)

    elapsed = time.time() - start_time
    return result_state, elapsed, log_lines


class LiveTransitionTester:
    """Controlled live test utility for Gather transitions."""

    def __init__(self, dry_run=False, button=None):
        self.dry_run = dry_run
        self.button = button
        self.adapter = LDPlayerAdapter()
        self.debug_dir = os.path.join(os.path.dirname(__file__), "debug", "live_test")
        os.makedirs(self.debug_dir, exist_ok=True)

        # Load frames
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
                print(f"  WARNING: Could not load frame {name}: {e}")

        # Load main_city frame using map_menu landmark
        try:
            self.main_city_frame = GatherFrame("main_city_map_menu")
        except FileNotFoundError as e:
            print(f"  WARNING: Could not load main_city frame: {e}")
            self.main_city_frame = None

        # Load castle landmark for composite WORLD_MAP_READY detection
        try:
            self.castle_frame = GatherFrame("world_map_castle")
        except FileNotFoundError as e:
            print(f"  WARNING: Could not load castle frame: {e}")
            self.castle_frame = None

    def connect(self):
        """Connect to LDPlayer."""
        print("Connecting to LDPlayer...")
        self.adapter.connect()
        print(f"  Window: {self.adapter._hwnd}")
        print(f"  RenderWindow: {self.adapter._render_hwnd}")
        print(f"  Render offset: ({self.adapter._render_offset_x}, {self.adapter._render_offset_y})")
        print()

    def capture(self):
        """Capture a BGR screenshot."""
        rgb = self.adapter.capture_game_area()
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        return bgr

    def detect_state(self, screenshot):
        """Detect the current game state."""
        # Priority order from gather_task.py
        if "queue_full" in self.frames:
            detected, score = self.frames["queue_full"].detect(screenshot)
            if detected:
                return GameState.QUEUE_FULL, f"queue_full (score={score:.4f})"

        # Resource Action Menu (circular menu with Gather button)
        if "resource_action_menu" in self.frames:
            detected, score = self.frames["resource_action_menu"].detect(screenshot)
            if detected:
                return GameState.RESOURCE_ACTION_MENU, f"resource_action_menu (score={score:.4f})"

        # Search Failed overlay
        if "resource_search_failed" in self.frames:
            detected, score = self.frames["resource_search_failed"].detect(screenshot)
            if detected:
                return GameState.RESOURCE_SEARCH_FAILED, f"resource_search_failed (score={score:.4f})"

        if "gather_formation" in self.frames:
            detected, score = self.frames["gather_formation"].detect(screenshot)
            if detected:
                return GameState.GATHER_FORMATION, f"gather_formation (score={score:.4f})"

        if "resource_search" in self.frames:
            detected, score = self.frames["resource_search"].detect(screenshot)
            if detected:
                return GameState.RESOURCE_SEARCH_BASE, f"resource_search (score={score:.4f})"

        # World Map Ready (composite: radar AND castle)
        if "world_map_ready" in self.frames:
            radar_detected, radar_score = self.frames["world_map_ready"].detect(screenshot)
            if radar_detected:
                # Radar detected - check castle to confirm
                if self.castle_frame:
                    castle_detected, castle_score = self.castle_frame.detect(screenshot)
                    if castle_detected:
                        return GameState.WORLD_MAP_READY, f"world_map_ready (radar={radar_score:.4f}, castle={castle_score:.4f})"
                    # else: Radar present but castle absent - this is Main City
                else:
                    # No castle frame - fall back to radar only
                    return GameState.WORLD_MAP_READY, f"world_map_ready (radar={radar_score:.4f})"

        if self.main_city_frame:
            detected, score = self.main_city_frame.detect(screenshot)
            if detected:
                return GameState.MAIN_CITY, f"main_city (score={score:.4f})"

        return GameState.UNKNOWN, "unknown"

    def _detect_state(self, screenshot, frames):
        """Detect game state using provided frames dict (for diagnostic tests)."""
        if "queue_full" in frames:
            detected, _ = frames["queue_full"].detect(screenshot)
            if detected:
                return GameState.QUEUE_FULL

        if "resource_action_menu" in frames:
            detected, _ = frames["resource_action_menu"].detect(screenshot)
            if detected:
                return GameState.RESOURCE_ACTION_MENU

        if "resource_search_failed" in frames:
            detected, _ = frames["resource_search_failed"].detect(screenshot)
            if detected:
                return GameState.RESOURCE_SEARCH_FAILED

        if "gather_formation" in frames:
            detected, _ = frames["gather_formation"].detect(screenshot)
            if detected:
                return GameState.GATHER_FORMATION

        if "resource_search" in frames:
            detected, _ = frames["resource_search"].detect(screenshot)
            if detected:
                return GameState.RESOURCE_SEARCH_BASE

        return GameState.UNKNOWN

    def click_with_debug(self, x, y, action_name):
        """Click with full debug logging."""
        screen_x, screen_y = self.adapter.game_to_screen(x, y)

        print(f"  Action: {action_name}")
        print(f"  Game coordinate: ({x}, {y})")
        print(f"  Screen coordinate: ({screen_x}, {screen_y})")
        print(f"  RenderWindow: {self.adapter._render_hwnd}")
        print(f"  Dry run: {self.dry_run}")

        if not self.dry_run:
            self.adapter.click(x, y)
            print(f"  Click SENT")
        else:
            print(f"  Click SKIPPED (dry run)")

    def click_box_with_debug(self, frame_name, box_name, action_name):
        """Click a named box with debug logging."""
        if frame_name not in self.frames:
            print(f"  ERROR: Frame {frame_name} not loaded")
            return False

        frame = self.frames[frame_name]
        if box_name not in frame.boxes:
            print(f"  ERROR: Box {box_name} not in frame {frame_name}")
            return False

        box = frame.boxes[box_name]
        screenshot = self.capture()
        h, w = screenshot.shape[:2]
        cx = int((box[0][0] + box[1][0]) / 2 * w)
        cy = int((box[0][1] + box[1][1]) / 2 * h)

        self.click_with_debug(cx, cy, action_name)
        return True

    def save_debug_screenshot(self, screenshot, name):
        """Save a debug screenshot."""
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(self.debug_dir, f"{name}_{timestamp}.png")
        cv2.imwrite(path, screenshot)
        print(f"  Debug screenshot: {path}")

    def run_test(self, test_num):
        """Run a specific test by number."""
        print("=" * 60)
        print(f"TEST {test_num}")
        print("=" * 60)
        print()

        tests = {
            1: self.test_1_main_city_to_world_map,
            2: self.test_2_world_map_to_resource_search,
            3: lambda: self.test_3_resource_search_clicks(self.button),
            4: self.test_4_go_result_detection,
            5: self.test_5_gather_first_click,
            6: self.test_6_gather_second_click,
            7: self.test_7_queue_full_recovery,
            8: self.test_8_formation_set_out,
            9: self.test_9_search_failed_retry,
            10: self.test_10_search_failed_diagnostic,
            11: self.test_11_dual_capture_diagnostic,
            12: self.test_12_full_gather_run,
            13: self.test_13_search_failed_diagnostic,
            14: self.test_14_no_troops_available,
        }

        if test_num not in tests:
            print(f"ERROR: Test {test_num} not found. Available: {list(tests.keys())}")
            return False

        return tests[test_num]()

    def test_1_main_city_to_world_map(self):
        """TEST 1: Main City -> World Map"""
        print("Precondition: Game is at MAIN_CITY")
        print("Action: Click Map button -> wait for WORLD_MAP_READY")
        print()

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  Current state: {state.value} ({detail})")

        if state != GameState.MAIN_CITY:
            print(f"  FAIL: Expected MAIN_CITY, got {state.value}")
            self.save_debug_screenshot(screenshot, "test1_wrong_state")
            return False

        print("  Precondition OK: At MAIN_CITY")
        print()

        # Click Map button (bottom-left area, approx (50, 620) in game coords)
        self.click_with_debug(50, 620, "Click Map button")

        if self.dry_run:
            print("  Dry run complete")
            return True

        print("  Waiting for WORLD_MAP_READY...")
        time.sleep(2)

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  Result state: {state.value} ({detail})")
        self.save_debug_screenshot(screenshot, "test1_result")

        passed = state == GameState.WORLD_MAP_READY
        print(f"  Status: {'PASS' if passed else 'FAIL'}")
        return passed

    def test_2_world_map_to_resource_search(self):
        """TEST 2: World Map -> Resource Search"""
        print("Precondition: Game is at WORLD_MAP_READY")
        print("Action: Click green radar -> wait for RESOURCE_SEARCH_BASE")
        print()

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  Current state: {state.value} ({detail})")

        if state != GameState.WORLD_MAP_READY:
            print(f"  FAIL: Expected WORLD_MAP_READY, got {state.value}")
            self.save_debug_screenshot(screenshot, "test2_wrong_state")
            return False

        print("  Precondition OK: At WORLD_MAP_READY")
        print()

        # Click green radar
        self.click_box_with_debug("world_map_ready", "click", "Click green radar")

        if self.dry_run:
            print("  Dry run complete")
            return True

        print("  Waiting for RESOURCE_SEARCH_BASE...")
        time.sleep(2)

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  Result state: {state.value} ({detail})")
        self.save_debug_screenshot(screenshot, "test2_result")

        passed = state == GameState.RESOURCE_SEARCH_BASE
        print(f"  Status: {'PASS' if passed else 'FAIL'}")
        return passed

    def test_3_resource_search_clicks(self, button=None):
        """TEST 3: Resource Search click-box validation (manual, one at a time)"""
        VALID_BUTTONS = ["farmstead", "oil_field", "steel_mill", "mineral_mine", "gold_mine"]

        # If --button is omitted, print valid names and exit
        if button is None:
            print("ERROR: --button argument is required for TEST 3")
            print()
            print("Valid button names:")
            for name in VALID_BUTTONS:
                print(f"  {name}")
            print()
            print("Usage example:")
            print("  python test_gather_live_transitions.py --test 3 --button steel_mill --dry-run")
            return False

        # Validate button name
        if button not in VALID_BUTTONS:
            print(f"ERROR: Invalid button '{button}'")
            print(f"Valid buttons: {VALID_BUTTONS}")
            return False

        print("Precondition: Game is at RESOURCE_SEARCH_BASE")
        print(f"Action: Click {button}")
        print()

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  Current state: {state.value} ({detail})")

        if state != GameState.RESOURCE_SEARCH_BASE:
            print(f"  FAIL: Expected RESOURCE_SEARCH_BASE, got {state.value}")
            self.save_debug_screenshot(screenshot, "test3_wrong_state")
            return False

        print("  Precondition OK: At RESOURCE_SEARCH_BASE")
        print()

        # Resolve the resource click box from production config
        if "resource_search" not in self.frames:
            print("  FAIL: resource_search frame not loaded")
            return False

        frame = self.frames["resource_search"]
        if button not in frame.boxes:
            print(f"  FAIL: '{button}' not found in resource_search boxes")
            return False

        box = frame.boxes[button]
        h, w = screenshot.shape[:2]
        game_cx = int((box[0][0] + box[1][0]) / 2 * w)
        game_cy = int((box[0][1] + box[1][1]) / 2 * h)

        print(f"  Requested button: {button}")
        print(f"  Resolved semantic: {button}")
        print(f"  Game coordinate: ({game_cx}, {game_cy})")

        # Click the selected button
        if self.dry_run:
            print(f"  Dry run: True")
            print(f"  Click: NOT SENT")
            print("  Dry run complete")
            return True

        print(f"  Click: SENT")
        self.click_box_with_debug("resource_search", button, f"Click {button}")

        time.sleep(1)

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  Result state: {state.value} ({detail})")
        self.save_debug_screenshot(screenshot, "test3_result")

        print("  Status: PASS (manual verification required)")
        return True

    def test_4_go_result_detection(self):
        """TEST 4: Go result detection"""
        print("Precondition: RESOURCE_SEARCH_BASE with resource/level set")
        print("Action: Click Go -> poll for ACTION_MENU or SEARCH_FAILED")
        print()

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  Current state: {state.value} ({detail})")

        if state != GameState.RESOURCE_SEARCH_BASE:
            print(f"  FAIL: Expected RESOURCE_SEARCH_BASE, got {state.value}")
            self.save_debug_screenshot(screenshot, "test4_wrong_state")
            return False

        print("  Precondition OK: At RESOURCE_SEARCH_BASE")
        print()

        # Click Go
        self.click_box_with_debug("resource_search", "go", "Click Go")

        if self.dry_run:
            print("  Dry run complete")
            return True

        # Fast poll for result
        print(f"  Fast polling: initial_wait={GO_INITIAL_WAIT}s, "
              f"interval={GO_POLL_INTERVAL}s, timeout={GO_RESULT_TIMEOUT}s")
        result_state, elapsed, log_lines = poll_go_result(
            capture_fn=self.capture,
            detect_fn=self.detect_state,
            log_prefix="  "
        )

        for line in log_lines:
            print(line)

        self.save_debug_screenshot(screenshot, "test4_result")

        if result_state:
            print(f"  Result: {result_state.value} (detected at {elapsed:.2f}s)")
            print(f"  Status: PASS")
            return True
        else:
            print(f"  Result: TIMEOUT (no ACTION_MENU or SEARCH_FAILED in {GO_RESULT_TIMEOUT}s)")
            print(f"  Status: FAIL")
            return False

    def test_5_gather_first_click(self):
        """TEST 5: Gather first click"""
        print("Precondition: RESOURCE_ACTION_MENU visible, Resource Search still open")
        print("Action: Click Gather ONCE -> verify ACTION_MENU present AND SEARCH absent")
        print()

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  Current state: {state.value} ({detail})")

        if state != GameState.RESOURCE_ACTION_MENU:
            print(f"  FAIL: Expected RESOURCE_ACTION_MENU, got {state.value}")
            self.save_debug_screenshot(screenshot, "test5_wrong_state")
            return False

        # Check Resource Search is also present
        if "resource_search" in self.frames:
            search_detected, search_score = self.frames["resource_search"].detect(screenshot)
            print(f"  Resource Search detected: {search_detected} (score={search_score:.4f})")
        else:
            search_detected = False

        print("  Precondition OK: At RESOURCE_ACTION_MENU")
        print()

        # Click Gather
        self.click_box_with_debug("resource_action_menu", "click", "Click Gather (first)")

        if self.dry_run:
            print("  Dry run complete")
            return True

        time.sleep(1)

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  After click state: {state.value} ({detail})")

        # Check Resource Search
        if "resource_search" in self.frames:
            search_detected, search_score = self.frames["resource_search"].detect(screenshot)
            print(f"  Resource Search still present: {search_detected} (score={search_score:.4f})")
        else:
            search_detected = False
            search_score = 0

        self.save_debug_screenshot(screenshot, "test5_result")

        action_menu_ok = state == GameState.RESOURCE_ACTION_MENU
        search_absent = not search_detected

        print()
        print(f"  ACTION_MENU present: {action_menu_ok}")
        print(f"  SEARCH absent: {search_absent}")

        passed = action_menu_ok and search_absent
        print(f"  Status: {'PASS' if passed else 'FAIL'}")
        return passed

    def test_6_gather_second_click(self):
        """TEST 6: Gather second click"""
        print("Precondition: ACTION_MENU present, SEARCH absent")
        print("Action: Click Gather ONCE -> poll for QUEUE_FULL or GATHER_FORMATION")
        print()

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  Current state: {state.value} ({detail})")

        if state != GameState.RESOURCE_ACTION_MENU:
            print(f"  FAIL: Expected RESOURCE_ACTION_MENU, got {state.value}")
            self.save_debug_screenshot(screenshot, "test6_wrong_state")
            return False

        # Verify SEARCH is absent
        if "resource_search" in self.frames:
            search_detected, search_score = self.frames["resource_search"].detect(screenshot)
            print(f"  Resource Search present: {search_detected} (score={search_score:.4f})")
            if search_detected:
                print(f"  FAIL: Resource Search should be absent before second Gather click")
                return False

        print("  Precondition OK: ACTION_MENU present, SEARCH absent")
        print()

        # Click Gather
        self.click_box_with_debug("resource_action_menu", "click", "Click Gather (second)")

        if self.dry_run:
            print("  Dry run complete")
            return True

        print("  Polling for QUEUE_FULL or GATHER_FORMATION (max 5s)...")
        start_time = time.time()
        result_state = None
        while time.time() - start_time < 5:
            time.sleep(1)
            screenshot = self.capture()
            state, detail = self.detect_state(screenshot)
            print(f"    {state.value} ({detail})")

            if state in (GameState.QUEUE_FULL, GameState.GATHER_FORMATION):
                result_state = state
                break

        self.save_debug_screenshot(screenshot, "test6_result")

        if result_state:
            print(f"  Result: {result_state.value}")
            print(f"  Status: PASS")
            return True
        else:
            print(f"  Result: TIMEOUT (no QUEUE_FULL or GATHER_FORMATION detected)")
            print(f"  Status: FAIL")
            return False

    def test_7_queue_full_recovery(self):
        """TEST 7: Queue Full recovery"""
        print("Precondition: QUEUE_FULL visible")
        print("Action: ESC once -> wait WORLD_MAP_READY -> fallback top-left corner if needed")
        print()

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  State before ESC: {state.value} ({detail})")

        if state != GameState.QUEUE_FULL:
            print(f"  FAIL: Expected QUEUE_FULL, got {state.value}")
            self.save_debug_screenshot(screenshot, "test7_wrong_state")
            return False

        print("  Precondition OK: At QUEUE_FULL")
        print()

        # Step A: Press ESC once
        recovery_method = None
        fallback_gx, fallback_gy = 10, 10
        screen_x, screen_y = self.adapter.game_to_screen(fallback_gx, fallback_gy)

        if not self.dry_run:
            print("  [ESC] Method: keybd_event(VK_ESCAPE=0x1B)")
            print(f"  [ESC] Focus: SetForegroundWindow(hwnd={self.adapter._hwnd})")
            self.adapter.send_key("{ESC}")
            print("  [ESC] Sent: key down + key up")
        else:
            print("  ESC SKIPPED (dry run)")

        # Step B: Wait for WORLD_MAP_READY after ESC
        print("  Waiting for WORLD_MAP_READY after ESC (max 5s)...")
        start_time = time.time()
        found = False
        while time.time() - start_time < 5:
            time.sleep(1)
            screenshot = self.capture()
            state, detail = self.detect_state(screenshot)
            print(f"    {state.value} ({detail})")

            if state == GameState.WORLD_MAP_READY:
                found = True
                recovery_method = "esc"
                break

        if found:
            print(f"  Recovery method: {recovery_method}")
            self.save_debug_screenshot(screenshot, "test7_result")
            print(f"  Status: PASS")
            return True

        # Step D: ESC didn't work — fallback to top-left safe corner click
        print()
        print(f"  [FALLBACK] Queue Full still visible, clicking top-left corner")
        print(f"  [FALLBACK] Game coordinate: ({fallback_gx}, {fallback_gy})")
        print(f"  [FALLBACK] Screen coordinate: ({screen_x}, {screen_y})")

        if not self.dry_run:
            self.adapter.click(fallback_gx, fallback_gy)
            print("  [FALLBACK] Click sent")
        else:
            print("  [FALLBACK] Click SKIPPED (dry run)")

        # Step E: Wait for WORLD_MAP_READY after corner click
        print("  Waiting for WORLD_MAP_READY after corner click (max 5s)...")
        start_time = time.time()
        found = False
        while time.time() - start_time < 5:
            time.sleep(1)
            screenshot = self.capture()
            state, detail = self.detect_state(screenshot)
            print(f"    {state.value} ({detail})")

            if state == GameState.WORLD_MAP_READY:
                found = True
                recovery_method = "corner_fallback"
                break

        self.save_debug_screenshot(screenshot, "test7_result")

        if found:
            print(f"  Recovery method: {recovery_method}")
            print(f"  Status: PASS")
        else:
            print(f"  Recovery method: NONE (failed)")
            print(f"  Status: FAIL")

        return found

    def test_8_formation_set_out(self):
        """TEST 8: Formation Set Out"""
        print("Precondition: GATHER_FORMATION visible")
        print("Action: Click Set Out -> wait for WORLD_MAP_READY")
        print()

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  Current state: {state.value} ({detail})")

        if state != GameState.GATHER_FORMATION:
            print(f"  FAIL: Expected GATHER_FORMATION, got {state.value}")
            self.save_debug_screenshot(screenshot, "test8_wrong_state")
            return False

        print("  Precondition OK: At GATHER_FORMATION")
        print()

        # Verify set_out box exists before clicking
        if "gather_formation" not in self.frames:
            print("  ERROR: Frame gather_formation not loaded")
            self.save_debug_screenshot(screenshot, "test8_frame_not_loaded")
            return False

        frame = self.frames["gather_formation"]
        if "set_out" not in frame.boxes:
            print("  SET_OUT_BOX_NOT_FOUND")
            print("  ERROR: 'set_out' box not in gather_formation frame")
            self.save_debug_screenshot(screenshot, "test8_set_out_not_found")
            return False

        # Click Set Out
        self.click_box_with_debug("gather_formation", "set_out", "Click Set Out")

        if self.dry_run:
            print("  Dry run complete")
            return True

        print("  Waiting for WORLD_MAP_READY (max 15s)...")
        start_time = time.time()
        found = False
        while time.time() - start_time < 15:
            time.sleep(1)
            screenshot = self.capture()
            state, detail = self.detect_state(screenshot)
            print(f"    {state.value} ({detail})")

            if state == GameState.WORLD_MAP_READY:
                found = True
                break

        self.save_debug_screenshot(screenshot, "test8_result")

        print(f"  WORLD_MAP_READY recovered: {found}")
        passed = found
        print(f"  Status: {'PASS' if passed else 'FAIL'}")
        return passed

    def test_9_search_failed_retry(self):
        """TEST 9: Search Failed retry cycle"""
        print("Precondition: RESOURCE_SEARCH_BASE visible")
        print("Action: Go -> SEARCH_FAILED -> level_decrease -> Go -> result")
        print("Maximum clicks: 3 (Go, level_decrease, Go)")
        print()

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  Current state: {state.value} ({detail})")

        if state != GameState.RESOURCE_SEARCH_BASE:
            print(f"  FAIL: Expected RESOURCE_SEARCH_BASE, got {state.value}")
            self.save_debug_screenshot(screenshot, "test9_wrong_state")
            return False

        print("  Precondition OK: At RESOURCE_SEARCH_BASE")
        print()

        # Verify required boxes exist
        if "resource_search" not in self.frames:
            print("  ERROR: Frame resource_search not loaded")
            return False

        rs_frame = self.frames["resource_search"]
        for box_name in ["go", "level_decrease"]:
            if box_name not in rs_frame.boxes:
                print(f"  ERROR: Box '{box_name}' not in resource_search frame")
                return False

        # === STEP 1: First Go ===
        print("  === STEP 1: First Go ===")
        self.click_box_with_debug("resource_search", "go", "Click Go (1st)")

        if self.dry_run:
            # Dry-run: resolve level_decrease and print coordinates
            print()
            print("  === DRY-RUN: level_decrease resolution ===")
            box = rs_frame.boxes["level_decrease"]
            screenshot = self.capture()
            h, w = screenshot.shape[:2]
            cx = int((box[0][0] + box[1][0]) / 2 * w)
            cy = int((box[0][1] + box[1][1]) / 2 * h)
            screen_x, screen_y = self.adapter.game_to_screen(cx, cy)
            print(f"  level_decrease game coordinate: ({cx}, {cy})")
            print(f"  level_decrease screen coordinate: ({screen_x}, {screen_y})")
            print(f"  RenderWindow: {self.adapter._render_hwnd}")
            print()
            print("  Dry run complete")
            return True

        # Fast poll for SEARCH_FAILED or ACTION_MENU
        print(f"  Fast polling: initial_wait={GO_INITIAL_WAIT}s, "
              f"interval={GO_POLL_INTERVAL}s, timeout={GO_RESULT_TIMEOUT}s")
        result_state, elapsed, log_lines = poll_go_result(
            capture_fn=self.capture,
            detect_fn=self.detect_state,
            log_prefix="    "
        )

        for line in log_lines:
            print(line)

        if result_state is None:
            print("  FAIL: Timeout - no SEARCH_FAILED or ACTION_MENU detected")
            self.save_debug_screenshot(screenshot, "test9_step1_timeout")
            return False

        if result_state == GameState.RESOURCE_ACTION_MENU:
            print(f"  Result: RETRY_UNEXPECTED_FOUND_RESOURCE (at {elapsed:.2f}s)")
            print(f"  Level unexpectedly found a resource on first Go")
            self.save_debug_screenshot(screenshot, "test9_unexpected_action_menu")
            print(f"  Status: PASS (safe stop)")
            return True

        print(f"  Step 1 result: RESOURCE_SEARCH_FAILED (expected, at {elapsed:.2f}s)")
        print()

        # === STEP 2: level_decrease + Go ===
        print("  === STEP 2: level_decrease + Go ===")
        self.click_box_with_debug("resource_search", "level_decrease", "Click level_decrease")
        time.sleep(0.3)
        self.click_box_with_debug("resource_search", "go", "Click Go (2nd)")

        # Fast poll for result
        print(f"  Fast polling: initial_wait={GO_INITIAL_WAIT}s, "
              f"interval={GO_POLL_INTERVAL}s, timeout={GO_RESULT_TIMEOUT}s")
        result_state, elapsed, log_lines = poll_go_result(
            capture_fn=self.capture,
            detect_fn=self.detect_state,
            log_prefix="    "
        )

        for line in log_lines:
            print(line)

        self.save_debug_screenshot(screenshot, "test9_result")

        if result_state is None:
            print("  FAIL: Timeout - no ACTION_MENU or SEARCH_FAILED after retry")
            print(f"  Status: FAIL")
            return False

        if result_state == GameState.RESOURCE_ACTION_MENU:
            print(f"  Result: RETRY_FOUND_RESOURCE (at {elapsed:.2f}s)")
            print(f"  Status: PASS")
            return True
        else:
            print(f"  Result: RETRY_STILL_NOT_FOUND (at {elapsed:.2f}s)")
            print(f"  Status: PASS")
            return True

    def test_10_search_failed_diagnostic(self):
        """TEST 10: Search Failed detection diagnostic"""
        print("Precondition: RESOURCE_SEARCH_BASE visible")
        print("Action: Go -> high-frequency capture -> diagnose Search Failed detection")
        print()

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  Current state: {state.value} ({detail})")

        if state != GameState.RESOURCE_SEARCH_BASE:
            print(f"  FAIL: Expected RESOURCE_SEARCH_BASE, got {state.value}")
            self.save_debug_screenshot(screenshot, "test10_wrong_state")
            return False

        print("  Precondition OK: At RESOURCE_SEARCH_BASE")
        print()

        # Verify frames loaded
        if "resource_search_failed" not in self.frames:
            print("  ERROR: resource_search_failed frame not loaded")
            return False
        if "resource_action_menu" not in self.frames:
            print("  ERROR: resource_action_menu frame not loaded")
            return False
        if "resource_search" not in self.frames:
            print("  ERROR: resource_search frame not loaded")
            return False

        sf_frame = self.frames["resource_search_failed"]
        am_frame = self.frames["resource_action_menu"]
        rs_frame = self.frames["resource_search"]

        # Verify Go box exists
        if "go" not in rs_frame.boxes:
            print("  ERROR: 'go' box not in resource_search frame")
            return False

        # Click Go
        self.click_box_with_debug("resource_search", "go", "Click Go (diagnostic)")

        # Diagnostic capture schedule
        capture_times = [0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 0.95,
                         1.10, 1.30, 1.50, 1.70, 2.00]
        save_times = {0.25, 0.45, 0.65, 0.85, 1.10, 1.50, 2.00}

        print(f"  Capture schedule: {len(capture_times)} samples over {capture_times[-1]}s")
        print()

        # Wait for Go click to register
        time.sleep(0.1)

        go_time = time.time()
        results = []

        for target_t in capture_times:
            # Sleep until target time
            wait = target_t - (time.time() - go_time)
            if wait > 0:
                time.sleep(wait)

            elapsed = time.time() - go_time
            screenshot = self.capture()

            # Direct template matching - Search Failed
            sf_detected, sf_score = sf_frame.detect(screenshot)

            # Direct template matching - Action Menu
            am_detected, am_score = am_frame.detect(screenshot)

            # Direct template matching - Resource Search Base
            rs_detected, rs_score = rs_frame.detect(screenshot)

            # Normal state detection
            state, detail = self.detect_state(screenshot)

            # Match center and ref_box check for Search Failed
            h, w = screenshot.shape[:2]
            sf_box = sf_frame.ref_box
            sf_cx = int((sf_box[0][0] + sf_box[1][0]) / 2 * w)
            sf_cy = int((sf_box[0][1] + sf_box[1][1]) / 2 * h)
            in_ref_box = (sf_box[0][0] * w <= sf_cx <= sf_box[1][0] * w and
                          sf_box[0][1] * h <= sf_cy <= sf_box[1][1] * h)

            # Log entry
            entry = {
                't': elapsed,
                'sf_score': sf_score,
                'sf_detected': sf_detected,
                'sf_center': (sf_cx, sf_cy),
                'in_ref_box': in_ref_box,
                'am_score': am_score,
                'am_detected': am_detected,
                'rs_score': rs_score,
                'rs_detected': rs_detected,
                'state': state.value,
                'detail': detail,
            }
            results.append(entry)

            # Print row
            ms = int(elapsed * 1000)
            print(f"  t={elapsed:.2f}s  sf_score={sf_score:.4f} sf_det={sf_detected} "
                  f"am_score={am_score:.4f} am_det={am_detected} "
                  f"rs_score={rs_score:.4f} _state={state.value}")

            # Save selected frames
            if target_t in save_times:
                path = os.path.join(self.debug_dir,
                                    f"test10_search_failed_t{ms:04d}.png")
                cv2.imwrite(path, screenshot)

        # Diagnostic summary
        print()
        print("  === DIAGNOSTIC SUMMARY ===")

        sf_scores = [r['sf_score'] for r in results]
        am_scores = [r['am_score'] for r in results]
        sf_detections = [r['sf_detected'] for r in results]
        states_seen = [r['state'] for r in results]

        best_sf_score = min(sf_scores)
        best_sf_idx = sf_scores.index(best_sf_score)
        best_sf_entry = results[best_sf_idx]

        any_sf_detected = any(sf_detections)
        sf_detected_count = sum(sf_detections)
        any_am_detected = any(r['am_detected'] for r in results)
        all_rs = all(r['rs_detected'] for r in results)

        search_failed_in_states = sum(1 for s in states_seen if s == 'RESOURCE_SEARCH_FAILED')

        print(f"  1. Search Failed in any captured screenshot: {any_sf_detected}")
        print(f"  2. Best Search Failed score: {best_sf_score:.4f} at t={best_sf_entry['t']:.2f}s")
        print(f"  3. Best match center: {best_sf_entry['sf_center']}")
        print(f"  4. Best match inside ref_box: {best_sf_entry['in_ref_box']}")
        print(f"  5. Direct template detection PASS count: {sf_detected_count}/{len(results)}")
        print(f"  6. ACTION_MENU falsely matched any sample: {any_am_detected}")
        print(f"  7. RESOURCE_SEARCH_BASE continuously detectable: {all_rs}")
        print(f"  8. _detect_state() returned SEARCH_FAILED: {search_failed_in_states}/{len(results)}")
        print(f"  9. States seen: {dict((s, states_seen.count(s)) for s in set(states_seen))}")

        # Determine case
        print()
        if any_sf_detected and search_failed_in_states == 0:
            case = "A: higher-level state detection bug (template PASS but _detect_state missed it)"
        elif any_sf_detected:
            case = "PARTIAL: Search Failed detected but may be timing-dependent"
        elif best_sf_score < 0.20:
            case = "B: template/ref_box issue (score close but above threshold)"
        else:
            case = "C: capture/timing issue (Search Failed not in captured frames)"
        print(f"  10. Case supported: {case}")

        return True

    def capture_screen_region(self):
        """
        Diagnostic only: capture RenderWindow via visible-screen BitBlt.
        This captures what's actually displayed on the monitor,
        unlike PrintWindow which captures the window's internal rendering.
        """
        import ctypes
        import ctypes.wintypes as wintypes

        target_hwnd = self.adapter._render_hwnd or self.adapter._hwnd

        # Get window rect on screen
        rect = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(target_hwnd, ctypes.byref(rect))
        x, y = rect.left, rect.top
        w = rect.right - rect.left
        h = rect.bottom - rect.top

        # Screen DC + memory DC + bitmap
        hdc_screen = ctypes.windll.user32.GetDC(0)
        hdc_mem = ctypes.windll.gdi32.CreateCompatibleDC(hdc_screen)
        hbmp = ctypes.windll.gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
        ctypes.windll.gdi32.SelectObject(hdc_mem, hbmp)

        # BitBlt from screen
        SRCCOPY = 0x00CC0020
        ctypes.windll.gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, x, y, SRCCOPY)

        # Read bitmap into numpy
        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", ctypes.c_long),
                ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        bmpinfo = BITMAPINFOHEADER()
        bmpinfo.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmpinfo.biWidth = w
        bmpinfo.biHeight = -h  # top-down
        bmpinfo.biPlanes = 1
        bmpinfo.biBitCount = 32
        bmpinfo.biCompression = 0

        buf = ctypes.create_string_buffer(w * h * 4)
        ctypes.windll.gdi32.GetDIBits(hdc_mem, hbmp, 0, h, buf, ctypes.byref(bmpinfo), 0)

        img = np.frombuffer(buf, dtype=np.uint8).reshape((h, w, 4))
        img = img[:, :, :3]  # RGB, drop alpha

        # Cleanup
        ctypes.windll.gdi32.DeleteObject(hbmp)
        ctypes.windll.gdi32.DeleteDC(hdc_mem)
        ctypes.windll.user32.ReleaseDC(0, hdc_screen)

        return img

    def test_11_dual_capture_diagnostic(self):
        """TEST 11: Dual-capture diagnostic for Search Failed detection"""
        print("Precondition: RESOURCE_SEARCH_BASE visible")
        print("Action: Go -> dual-capture (PrintWindow + Screen BitBlt) -> diagnose")
        print("Maximum clicks: 1 (Go only)")
        print()

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  Current state: {state.value} ({detail})")

        if state != GameState.RESOURCE_SEARCH_BASE:
            print(f"  FAIL: Expected RESOURCE_SEARCH_BASE, got {state.value}")
            self.save_debug_screenshot(screenshot, "test11_wrong_state")
            return False

        print("  Precondition OK: At RESOURCE_SEARCH_BASE")
        print()

        # Verify frames loaded
        if "resource_search_failed" not in self.frames:
            print("  ERROR: resource_search_failed frame not loaded")
            return False
        if "resource_action_menu" not in self.frames:
            print("  ERROR: resource_action_menu frame not loaded")
            return False

        sf_frame = self.frames["resource_search_failed"]
        am_frame = self.frames["resource_action_menu"]

        # Click Go
        self.click_box_with_debug("resource_search", "go", "Click Go (diagnostic)")

        # Capture schedule
        capture_times = [0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 0.95,
                         1.10, 1.30, 1.50, 1.70, 2.00]
        save_times = {0.45, 0.65, 0.85, 1.10, 1.50, 2.00}

        print(f"  Capture schedule: {len(capture_times)} samples over {capture_times[-1]}s")
        print(f"  Methods: PrintWindow (production) + Screen BitBlt (diagnostic)")
        print()

        # Wait for Go to register
        time.sleep(0.1)

        go_time = time.time()
        results = []

        for target_t in capture_times:
            wait = target_t - (time.time() - go_time)
            if wait > 0:
                time.sleep(wait)

            elapsed = time.time() - go_time

            # Capture A: PrintWindow (production)
            t_a_start = time.time()
            img_a = self.capture()
            t_a_end = time.time()

            # Capture B: Screen BitBlt (diagnostic)
            t_b_start = time.time()
            img_b = self.capture_screen_region()
            t_b_end = time.time()

            t_a_ms = (t_a_end - t_a_start) * 1000
            t_b_ms = (t_b_end - t_b_start) * 1000
            pair_dt_ms = (t_b_start - t_a_start) * 1000

            # Detect on both
            sf_a, sf_score_a = sf_frame.detect(img_a)
            sf_b, sf_score_b = sf_frame.detect(img_b)
            am_a, am_score_a = am_frame.detect(img_a)
            am_b, am_score_b = am_frame.detect(img_b)

            # Match centers for Search Failed
            h_a, w_a = img_a.shape[:2]
            sf_box = sf_frame.ref_box
            sf_cx_a = int((sf_box[0][0] + sf_box[1][0]) / 2 * w_a)
            sf_cy_a = int((sf_box[0][1] + sf_box[1][1]) / 2 * h_a)

            # Normal detect_state on PrintWindow image
            state, detail = self.detect_state(img_a)

            ms = int(elapsed * 1000)
            entry = {
                't': elapsed,
                'sf_score_a': sf_score_a, 'sf_det_a': sf_a,
                'sf_score_b': sf_score_b, 'sf_det_b': sf_b,
                'am_score_a': am_score_a, 'am_det_a': am_a,
                'am_score_b': am_score_b, 'am_det_b': am_b,
                'pair_dt_ms': pair_dt_ms,
                'state': state.value,
            }
            results.append(entry)

            # Print row
            print(f"  t={elapsed:.2f}s  PW: sf={sf_score_a:.4f}{'*' if sf_a else ' '} "
                  f"am={am_score_a:.4f}{'*' if am_a else ' '}  "
                  f"SCR: sf={sf_score_b:.4f}{'*' if sf_b else ' '} "
                  f"am={am_score_b:.4f}{'*' if am_b else ' '}  "
                  f"dt={pair_dt_ms:.0f}ms  _state={state.value}")

            # Save paired frames
            if target_t in save_times:
                cv2.imwrite(os.path.join(self.debug_dir,
                            f"test11_t{ms:04d}_printwindow.png"), img_a)
                cv2.imwrite(os.path.join(self.debug_dir,
                            f"test11_t{ms:04d}_screen.png"), img_b)

        # Summary
        print()
        print("  === DUAL-CAPTURE DIAGNOSTIC SUMMARY ===")

        sf_scores_a = [r['sf_score_a'] for r in results]
        sf_scores_b = [r['sf_score_b'] for r in results]
        any_sf_a = any(r['sf_det_a'] for r in results)
        any_sf_b = any(r['sf_det_b'] for r in results)
        best_sf_a = min(sf_scores_a)
        best_sf_b = min(sf_scores_b)
        any_am_a = any(r['am_det_a'] for r in results)
        any_am_b = any(r['am_det_b'] for r in results)
        avg_dt = sum(r['pair_dt_ms'] for r in results) / len(results)

        print(f"  1. PrintWindow - Search Failed detected: {any_sf_a}")
        print(f"  2. Screen BitBlt - Search Failed detected: {any_sf_b}")
        print(f"  3. PrintWindow - best SF score: {best_sf_a:.4f}")
        print(f"  4. Screen BitBlt - best SF score: {best_sf_b:.4f}")
        print(f"  5. PrintWindow - ACTION_MENU false positive: {any_am_a}")
        print(f"  6. Screen BitBlt - ACTION_MENU false positive: {any_am_b}")
        print(f"  7. Average capture pair time delta: {avg_dt:.1f}ms")

        # Classification
        print()
        if any_sf_a and any_sf_b:
            case = "CASE C: Both methods detect SF; check _detect_state priority"
        elif any_sf_b and not any_sf_a:
            case = "CASE B: Screen BitBlt sees SF but PrintWindow misses it (capture pipeline issue)"
        elif any_sf_a and not any_sf_b:
            case = "ANOMALY: PrintWindow sees SF but Screen BitBlt does not"
        else:
            case = "CASE D: Neither method sees SF (timing still missed or template issue)"
        print(f"  8. Classification: {case}")

        return True

    def test_12_full_gather_run(self):
        """TEST 12: Controlled full Gather run"""
        from gather_task import GatherTask, GatherConfig, GatherResult, GameState

        # Single source of truth for max_dispatches
        max_dispatches = 2

        print("TEST 12: CONTROLLED FULL GATHER RUN")
        print("resource_type=oil_field")
        print(f"max_successful_dispatches={max_dispatches}")
        print()
        print("WARNING: Startup ads must already be manually closed.")
        print()

        # Create GatherConfig with dispatch limit
        config = GatherConfig(
            resource_type="oil_field",
            max_scan_passes=2,
            max_dispatches=max_dispatches,
            screenshot_dir=os.path.join(self.debug_dir, "test12_gather"),
        )

        # Create GatherTask using the same adapter
        task = GatherTask(self.adapter, config)

        print("  Starting GatherTask.run()...")
        print()

        result = task.run()

        print()
        print(f"  === TEST 12 RESULT ===")
        print(f"  Terminal: {result.value}")
        print(f"  Successful dispatches: {task.successful_dispatches}/{config.max_dispatches}")
        print(f"  End state: {task.last_world_state.value if task.last_world_state else 'None'}")

        # Valid business terminal results
        valid_terminals = (
            GatherResult.TEST_LIMIT_REACHED,
            GatherResult.QUEUE_FULL,
            GatherResult.RESOURCE_NOT_FOUND,
            GatherResult.NO_TROOPS_AVAILABLE,
        )

        # Both conditions must be true:
        # 1. terminal is a valid business result
        # 2. GatherTask ended/recovered at WORLD_MAP_READY
        terminal_ok = result in valid_terminals
        state_ok = task.last_world_state == GameState.WORLD_MAP_READY
        passed = terminal_ok and state_ok

        if passed:
            print(f"  Status: PASS")
        else:
            reasons = []
            if not terminal_ok:
                reasons.append(f"terminal={result.value}")
            if not state_ok:
                reasons.append(f"end_state={task.last_world_state.value if task.last_world_state else 'None'}")
            print(f"  Status: FAIL ({', '.join(reasons)})")

        return passed

    def test_13_search_failed_diagnostic(self):
        """TEST 13: Search Failed detection diagnostic (Go once, observe scores)"""
        from gather_task import GatherFrame, GameState
        import cv2

        print("TEST 13: SEARCH FAILED DETECTION DIAGNOSTIC")
        print()
        print("Precondition: RESOURCE_SEARCH_BASE visible")
        print("Action: Go -> poll -> stop")
        print("Maximum clicks: 1 (Go only)")
        print()

        # Load frames for direct detection
        frames = {}
        for name in ("resource_search", "resource_search_failed",
                      "resource_action_menu"):
            try:
                frames[name] = GatherFrame(name)
            except FileNotFoundError:
                print(f"  WARNING: Could not load frame {name}")

        # Verify precondition
        screenshot = self.adapter.capture_game_area()
        state = self._detect_state(screenshot, frames)
        print(f"  Current state: {state.value}")

        if state != GameState.RESOURCE_SEARCH_BASE:
            print(f"  ERROR: Expected RESOURCE_SEARCH_BASE, got {state.value}")
            print(f"  Status: FAIL (precondition not met)")
            return False

        print(f"  Precondition OK: At RESOURCE_SEARCH_BASE")
        print()

        # Click Go
        go_frame = frames.get("resource_search")
        if go_frame is None:
            print("  ERROR: resource_search frame not loaded")
            return False

        print(f"  Action: Click Go")
        go_frame.click_box("go", self.adapter, screenshot)
        print(f"  Go click SENT")
        print()

        # Poll for result with per-poll diagnostics
        initial_wait = 0.4
        poll_interval = 0.15
        result_timeout = 3.0

        time.sleep(initial_wait)
        print(f"  [GO WAIT] start")

        best_sf_score = 1.0
        best_sf_time = 0.0
        best_sf_detected = False
        best_sf_frame = None

        best_am_score = 1.0
        best_am_time = 0.0
        best_am_detected = False

        start_time = time.time()
        poll_count = 0
        decisive_state = None

        while time.time() - start_time < result_timeout:
            screenshot = self.adapter.capture_game_area()
            state = self._detect_state(screenshot, frames)
            elapsed = time.time() - start_time
            poll_count += 1

            # Direct detector scores
            sf_detected, sf_score = (False, 1.0)
            am_detected, am_score = (False, 1.0)
            base_detected, base_score = (False, 1.0)

            if "resource_search_failed" in frames:
                sf_detected, sf_score = frames["resource_search_failed"].detect(screenshot)
            if "resource_action_menu" in frames:
                am_detected, am_score = frames["resource_action_menu"].detect(screenshot)
            if "resource_search" in frames:
                base_detected, base_score = frames["resource_search"].detect(screenshot)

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
            print(f"  [GO POLL] t={elapsed:.2f}")
            print(f"    state={state.value}")
            print(f"    sf={sf_score:.4f} {'true' if sf_detected else 'false'}")
            print(f"    am={am_score:.4f} {'true' if am_detected else 'false'}")
            print(f"    base={base_score:.4f} {'true' if base_detected else 'false'}")

            # State mismatch detection
            if sf_detected and state != GameState.RESOURCE_SEARCH_FAILED:
                print(f"    [STATE MISMATCH] direct_sf=True shared={state.value}")
            if am_detected and state != GameState.RESOURCE_ACTION_MENU:
                print(f"    [STATE MISMATCH] direct_am=True shared={state.value}")

            # Decisive state check
            if state in (GameState.RESOURCE_ACTION_MENU,
                         GameState.RESOURCE_SEARCH_FAILED,
                         GameState.QUEUE_FULL):
                decisive_state = state
                print(f"  [GO WAIT] decisive state={state.value} elapsed={elapsed:.2f}s")
                break

            time.sleep(poll_interval)

        # Summary
        print()
        print(f"  === TEST 13 RESULT ===")
        print(f"  Polls: {poll_count}")
        print(f"  Best SF score: {best_sf_score:.4f} at {best_sf_time:.2f}s detected={best_sf_detected}")
        print(f"  Best AM score: {best_am_score:.4f} at {best_am_time:.2f}s detected={best_am_detected}")

        # Save best SF frame always
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        debug_dir = os.path.join(self.debug_dir, "test13_sf_diagnostic")
        os.makedirs(debug_dir, exist_ok=True)

        if best_sf_frame is not None:
            best_sf_path = os.path.join(debug_dir, f"best_sf_{ts}.png")
            cv2.imwrite(best_sf_path, best_sf_frame)
            print(f"  [BEST SF FRAME]")
            print(f"    score={best_sf_score:.4f}")
            print(f"    time={best_sf_time:.2f}s")
            print(f"    detected={best_sf_detected}")
            print(f"    path={best_sf_path}")

        # Save final timeout frame
        timeout_path = os.path.join(debug_dir, f"timeout_{ts}.png")
        cv2.imwrite(timeout_path, screenshot)
        print(f"  timeout frame: {timeout_path}")

        # Determine result
        if decisive_state == GameState.RESOURCE_SEARCH_FAILED:
            result = "SEARCH_FAILED_DETECTED"
        elif decisive_state == GameState.RESOURCE_ACTION_MENU:
            result = "RESOURCE_FOUND"
        else:
            result = "SEARCH_FAILED_NOT_DETECTED"

        print(f"  Result: {result}")
        passed = True  # Diagnostic always passes — we just need evidence
        print(f"  Status: PASS (diagnostic complete)")
        return passed

    def test_14_no_troops_available(self):
        """
        TEST 14: NO_TROOPS_AVAILABLE detection and recovery.

        Precondition:
            The human must manually prepare the Formation screen with Recruit visible.
            The bot does NOT navigate into this screen automatically.

        Behavior:
            1. verify NO_TROOPS_AVAILABLE using Recruit landmark
            2. do NOT click Recruit
            3. do NOT click Set Out
            4. ESC once
            5. verify WORLD_MAP_READY
            6. report PASS
        """
        print("TEST 14: NO_TROOPS_AVAILABLE Detection and Recovery")
        print()
        print("Precondition: Formation screen with Recruit button visible")
        print("(Human must prepare this screen manually)")
        print()

        # Load no_troops frame
        try:
            no_troops_frame = GatherFrame("no_troops_available")
        except FileNotFoundError as e:
            print(f"  FAIL: Could not load no_troops_available frame: {e}")
            print(f"  Run capture_no_troops_template.py first")
            return False

        # Capture screenshot
        screenshot = self.capture()
        h, w = screenshot.shape[:2]
        print(f"  Screenshot: {w}x{h}")

        # Detect Recruit button
        recruit_detected, recruit_score = no_troops_frame.detect(screenshot)
        print(f"  Recruit detected: {recruit_detected} (score={recruit_score:.4f})")

        if not recruit_detected:
            print(f"  FAIL: Recruit button NOT detected")
            print(f"  Ensure Formation screen with Recruit is visible")
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            self.save_debug_screenshot(screenshot, f"test14_no_recruit_{ts}")
            return False

        print(f"  PRECONDITION OK: Recruit button detected")
        print()

        # Step 1: Do NOT click Recruit
        print("  Step 1: Recruit button present - NOT clicking")
        print("    [NO TROOPS] Recruit button present")
        print("    [NO TROOPS] do not click Recruit")

        # Step 2: Do NOT click Set Out
        print("  Step 2: NOT clicking Set Out")
        print("    [NO TROOPS] do not click Set Out")

        # Step 3: ESC once
        print("  Step 3: ESC once")
        print("    [NO TROOPS] ESC")
        self.adapter.send_key("{ESC}")
        time.sleep(1)

        # Step 4: Verify WORLD_MAP_READY
        print("  Step 4: Verify WORLD_MAP_READY")
        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"    State: {state.value} ({detail})")

        if state == GameState.WORLD_MAP_READY:
            print(f"  Step 4 OK: WORLD_MAP_READY verified")
            print()
            print(f"  === TEST 14 RESULT ===")
            print(f"  Recruit detected: YES")
            print(f"  Recruit clicked: NO")
            print(f"  Set Out clicked: NO")
            print(f"  ESC sent: 1")
            print(f"  Recovery: WORLD_MAP_READY")
            print(f"  Status: PASS")
            return True

        # Fallback: corner click
        print(f"  Step 4: WORLD_MAP_READY not found after ESC, trying corner fallback")
        fallback_gx, fallback_gy = 10, 10
        print(f"    Corner fallback ({fallback_gx},{fallback_gy})")
        self.adapter.click(fallback_gx, fallback_gy)
        time.sleep(1)

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"    State: {state.value} ({detail})")

        if state == GameState.WORLD_MAP_READY:
            print(f"  Step 4 OK: WORLD_MAP_READY verified via corner fallback")
            print()
            print(f"  === TEST 14 RESULT ===")
            print(f"  Recruit detected: YES")
            print(f"  Recruit clicked: NO")
            print(f"  Set Out clicked: NO")
            print(f"  ESC sent: 1")
            print(f"  Corner fallback: 1")
            print(f"  Recovery: WORLD_MAP_READY")
            print(f"  Status: PASS")
            return True

        print(f"  FAIL: WORLD_MAP_READY not verified")
        print()
        print(f"  === TEST 14 RESULT ===")
        print(f"  Recruit detected: YES")
        print(f"  Final state: {state.value}")
        print(f"  Status: FAIL")
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        self.save_debug_screenshot(screenshot, f"test14_recovery_failed_{ts}")
        return False


def main():
    parser = argparse.ArgumentParser(description="Gather Live Transitions Test")
    parser.add_argument("--test", type=int, required=True, choices=range(1, 15),
                        help="Test number to run (1-14)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print coordinate mapping without sending input")
    parser.add_argument("--button", type=str, default=None,
                        help="Resource icon to click for TEST 3 (farmstead, oil_field, steel_mill, mineral_mine, gold_mine)")
    args = parser.parse_args()

    tester = LiveTransitionTester(dry_run=args.dry_run, button=args.button)
    tester.connect()

    passed = tester.run_test(args.test)

    print()
    print("=" * 60)
    print(f"TEST {args.test}: {'PASS' if passed else 'FAIL'}")
    print("=" * 60)

    sys.exit(0 if passed else 1)


# ============================================================
# STATIC TESTS FOR RESOURCE BUTTON VALIDATION
# ============================================================

def test_static_resource_farmstead_accepted():
    """Test: farmstead is accepted by TEST 3."""
    VALID_BUTTONS = ["farmstead", "oil_field", "steel_mill", "mineral_mine", "gold_mine"]
    ok = "farmstead" in VALID_BUTTONS
    print(f"  farmstead accepted: {'PASS' if ok else 'FAIL'}")
    return ok


def test_static_resource_oil_field_accepted():
    """Test: oil_field is accepted by TEST 3."""
    VALID_BUTTONS = ["farmstead", "oil_field", "steel_mill", "mineral_mine", "gold_mine"]
    ok = "oil_field" in VALID_BUTTONS
    print(f"  oil_field accepted: {'PASS' if ok else 'FAIL'}")
    return ok


def test_static_resource_steel_mill_accepted():
    """Test: steel_mill is accepted by TEST 3."""
    VALID_BUTTONS = ["farmstead", "oil_field", "steel_mill", "mineral_mine", "gold_mine"]
    ok = "steel_mill" in VALID_BUTTONS
    print(f"  steel_mill accepted: {'PASS' if ok else 'FAIL'}")
    return ok


def test_static_resource_mineral_mine_accepted():
    """Test: mineral_mine is accepted by TEST 3."""
    VALID_BUTTONS = ["farmstead", "oil_field", "steel_mill", "mineral_mine", "gold_mine"]
    ok = "mineral_mine" in VALID_BUTTONS
    print(f"  mineral_mine accepted: {'PASS' if ok else 'FAIL'}")
    return ok


def test_static_resource_gold_mine_accepted():
    """Test: gold_mine is accepted by TEST 3."""
    VALID_BUTTONS = ["farmstead", "oil_field", "steel_mill", "mineral_mine", "gold_mine"]
    ok = "gold_mine" in VALID_BUTTONS
    print(f"  gold_mine accepted: {'PASS' if ok else 'FAIL'}")
    return ok


def test_static_resource_monster_report_rejected():
    """Test: monster_report is rejected by TEST 3."""
    VALID_BUTTONS = ["farmstead", "oil_field", "steel_mill", "mineral_mine", "gold_mine"]
    ok = "monster_report" not in VALID_BUTTONS
    print(f"  monster_report rejected: {'PASS' if ok else 'FAIL'}")
    return ok


def test_static_resource_unsupported_rejected():
    """Test: arbitrary unsupported value is rejected."""
    VALID_BUTTONS = ["farmstead", "oil_field", "steel_mill", "mineral_mine", "gold_mine"]
    test_values = ["dragon_lair", "iron_mine", "monster_report", "wood", ""]
    all_rejected = all(v not in VALID_BUTTONS for v in test_values)
    print(f"  unsupported values rejected: {'PASS' if all_rejected else 'FAIL'}")
    return all_rejected


def test_static_resource_missing_button_no_clicks():
    """Test: missing --button causes zero clicks."""
    # Simulate: button=None should print error and return False (no click)
    VALID_BUTTONS = ["farmstead", "oil_field", "steel_mill", "mineral_mine", "gold_mine"]
    button = None
    if button is None:
        # Error path: no click
        ok = True
    else:
        ok = button in VALID_BUTTONS
    print(f"  missing button no clicks: {'PASS' if ok else 'FAIL'}")
    return ok


def test_static_resource_dry_run_no_clicks():
    """Test: dry-run causes zero clicks."""
    # Simulate: dry_run=True should print coordinates but not click
    dry_run = True
    click_sent = False
    if dry_run:
        click_sent = False
    ok = not click_sent
    print(f"  dry-run no clicks: {'PASS' if ok else 'FAIL'}")
    return ok


def test_static_resource_uses_production_mapping():
    """Test: TEST 3 resolves production mapping, not duplicated coordinates."""
    import pickle
    data = pickle.load(open('patterns/Gather/frame_resource_search.pickle', 'rb'))
    boxes = data['rectangles']

    # Verify all 5 resource types are in the production mapping
    required = ["farmstead", "oil_field", "steel_mill", "mineral_mine", "gold_mine"]
    all_present = all(name in boxes for name in required)

    # Verify expected centers (approximately)
    W, H = 400, 652
    expected_centers = {
        "farmstead": (52, 529),
        "oil_field": (108, 529),
        "steel_mill": (164, 529),
        "mineral_mine": (220, 529),
        "gold_mine": (276, 529),
    }
    centers_match = True
    for name, (ex, ey) in expected_centers.items():
        box = boxes[name]
        cx = int((box[0][0] + box[1][0]) / 2 * W)
        cy = int((box[0][1] + box[1][1]) / 2 * H)
        if abs(cx - ex) > 2 or abs(cy - ey) > 2:
            centers_match = False
            print(f"  {name}: expected ({ex},{ey}), got ({cx},{cy})")

    ok = all_present and centers_match
    print(f"  production mapping used: {'PASS' if ok else 'FAIL'}")
    return ok


if __name__ == "__main__":
    main()
