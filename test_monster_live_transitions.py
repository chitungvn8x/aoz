"""
Monster Live Transitions Test - Controlled step-by-step validation for LDPlayer.

Slice 1: Monster search only (no attack/formation/set-out).

Usage:
    python test_monster_live_transitions.py --test <test_number> --level <level>

Tests:
    1: Enter Monster Search (WORLD_MAP_READY -> MONSTER_SEARCH_BASE)
    2: Set Level (MONSTER_SEARCH_BASE -> set level -> verify)
    3: Search at Level (MONSTER_SEARCH_BASE -> Go -> detect FOUND or not-found)
    4: Full Slice 1 (enter -> set level -> search -> decrease if needed)
    5: Entry Diagnostic (detailed logging for Monster Report transition)
"""

import sys
import os
import time
import argparse

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from monster_task import MonsterTask, MonsterConfig, MonsterResult, MonsterGameState
from gather_task import GatherFrame, GameState


class MonsterLiveTester:
    """Controlled live test for MonsterTask Slice 1."""

    def __init__(self, dry_run=False, level=None):
        self.dry_run = dry_run
        self.level = level
        self.adapter = None
        self.debug_dir = "debug/monster_live"
        os.makedirs(self.debug_dir, exist_ok=True)

    def connect(self):
        """Connect to LDPlayer adapter."""
        from ldplayer_adapter import LDPlayerAdapter
        self.adapter = LDPlayerAdapter()
        self.adapter.connect()
        print(f"Connected to LDPlayer")

    def capture(self):
        """Capture screenshot and convert to BGR."""
        import cv2
        screenshot = self.adapter.capture_game_area()
        return cv2.cvtColor(screenshot, cv2.COLOR_RGB2BGR)

    def save_debug_screenshot(self, screenshot, name):
        """Save debug screenshot."""
        import cv2
        filepath = os.path.join(self.debug_dir, f"{name}.png")
        cv2.imwrite(filepath, screenshot)

    def detect_state(self, screenshot):
        """Detect current game state."""
        # Load frames for detection
        frames = {}
        for name in ["world_map_ready", "resource_search"]:
            try:
                frames[name] = GatherFrame(name)
            except FileNotFoundError:
                pass

        try:
            frames["monster_search_base"] = GatherFrame(
                "monster_search_base", pattern_dir="patterns/Monster"
            )
        except FileNotFoundError:
            pass

        try:
            frames["monster_search_found"] = GatherFrame(
                "monster_search_found", pattern_dir="patterns/Monster"
            )
        except FileNotFoundError:
            pass

        try:
            castle_frame = GatherFrame("world_map_castle")
        except FileNotFoundError:
            castle_frame = None

        h, w = screenshot.shape[:2]

        # Priority chain
        if "monster_search_found" in frames:
            detected, score = frames["monster_search_found"].detect(screenshot)
            if detected:
                return MonsterGameState.MONSTER_SEARCH_FOUND, score

        if "monster_search_base" in frames:
            detected, score = frames["monster_search_base"].detect(screenshot)
            if detected:
                return MonsterGameState.MONSTER_SEARCH_BASE, score

        # WORLD_MAP_READY (radar + castle)
        radar_detected = False
        castle_detected = False
        if "world_map_ready" in frames:
            radar_detected, _ = frames["world_map_ready"].detect(screenshot)
        if castle_frame:
            castle_detected, _ = castle_frame.detect(screenshot)
        if radar_detected and castle_detected:
            return MonsterGameState.WORLD_MAP_READY, 0.0

        if "resource_search" in frames:
            detected, score = frames["resource_search"].detect(screenshot)
            if detected:
                return MonsterGameState.RESOURCE_SEARCH_BASE, score

        return MonsterGameState.UNKNOWN, 1.0

    def test_1_enter_monster_search(self):
        """TEST 1: Enter Monster Search (WORLD_MAP_READY -> MONSTER_SEARCH_BASE)."""
        print("TEST 1: ENTER MONSTER SEARCH")
        print()
        print("Precondition: WORLD_MAP_READY")
        print("Action: Open Resource Search -> select Monster Report")
        print()

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  Current state: {state.value} ({detail})")

        if state != GameState.WORLD_MAP_READY:
            print(f"  ERROR: Expected WORLD_MAP_READY, got {state.value}")
            return False

        print("  Precondition OK: At WORLD_MAP_READY")
        print()

        # Click green radar
        print("  Clicking green radar...")
        if not self.dry_run:
            frame = GatherFrame("world_map_ready")
            frame.click_box("click", self.adapter, screenshot)
            time.sleep(1)

        # Wait for Resource Search
        print("  Waiting for Resource Search...")
        if not self.dry_run:
            for _ in range(10):
                screenshot = self.capture()
                state, detail = self.detect_state(screenshot)
                if state == MonsterGameState.RESOURCE_SEARCH_BASE:
                    break
                time.sleep(0.5)

        print(f"  State: {state.value}")
        print()

        # Select Monster Report
        print("  Selecting Monster Report...")
        if not self.dry_run:
            # Click on Monster Report tab area
            self.adapter.click(200, 100)
            time.sleep(1)

        # Wait for MONSTER_SEARCH_BASE
        print("  Waiting for MONSTER_SEARCH_BASE...")
        if not self.dry_run:
            for _ in range(10):
                screenshot = self.capture()
                state, detail = self.detect_state(screenshot)
                if state == MonsterGameState.MONSTER_SEARCH_BASE:
                    break
                time.sleep(0.5)

        print(f"  State: {state.value}")
        self.save_debug_screenshot(screenshot, "test1_result")

        ok = state == MonsterGameState.MONSTER_SEARCH_BASE
        print(f"  Status: {'PASS' if ok else 'FAIL'}")
        return ok

    def test_2_set_level(self):
        """TEST 2: Set Level (MONSTER_SEARCH_BASE -> set level -> verify)."""
        print("TEST 2: SET LEVEL")
        print()
        print("Precondition: MONSTER_SEARCH_BASE")
        print(f"Action: Set level to {self.level}")
        print()

        if self.level is None:
            print("  ERROR: --level argument is required for TEST 2")
            return False

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  Current state: {state.value}")

        if state != MonsterGameState.MONSTER_SEARCH_BASE:
            print(f"  ERROR: Expected MONSTER_SEARCH_BASE, got {state.value}")
            return False

        print("  Precondition OK: At MONSTER_SEARCH_BASE")
        print()

        # Click level input field
        print("  Clicking level input field...")
        if not self.dry_run:
            # Use resource_search level_bar coordinates
            frame = GatherFrame("resource_search")
            box = frame.boxes["level_bar"]
            h, w = screenshot.shape[:2]
            cx = int((box[0][0] + box[1][0]) / 2 * w)
            cy = int((box[0][1] + box[1][1]) / 2 * h)
            self.adapter.click(cx, cy)
            time.sleep(0.5)

        # Select all and type level
        print(f"  Setting level to {self.level}...")
        if not self.dry_run:
            self.adapter.press_key_combo("ctrl", "a")
            time.sleep(0.2)
            self.adapter.type_text(str(self.level))
            time.sleep(0.2)
            self.adapter.send_key("{ENTER}")
            time.sleep(0.5)

        print(f"  Level set to: {self.level}")
        print("  Status: PASS (manual verification required)")
        return True

    def test_3_search_at_level(self):
        """TEST 3: Search at Level (MONSTER_SEARCH_BASE -> Go -> detect)."""
        print("TEST 3: SEARCH AT LEVEL")
        print()
        print("Precondition: MONSTER_SEARCH_BASE with level set")
        print("Action: Go -> detect FOUND or not-found")
        print()

        screenshot = self.capture()
        state, detail = self.detect_state(screenshot)
        print(f"  Current state: {state.value}")

        if state != MonsterGameState.MONSTER_SEARCH_BASE:
            print(f"  ERROR: Expected MONSTER_SEARCH_BASE, got {state.value}")
            return False

        print("  Precondition OK: At MONSTER_SEARCH_BASE")
        print()

        # Click Go
        print("  Clicking Go...")
        if not self.dry_run:
            frame = GatherFrame("resource_search")
            box = frame.boxes["go"]
            h, w = screenshot.shape[:2]
            cx = int((box[0][0] + box[1][0]) / 2 * w)
            cy = int((box[0][1] + box[1][1]) / 2 * h)
            self.adapter.click(cx, cy)

        # Wait for result
        print("  Waiting for result...")
        if not self.dry_run:
            time.sleep(0.4)  # Initial wait
            for _ in range(30):  # 5 seconds max
                screenshot = self.capture()
                state, detail = self.detect_state(screenshot)
                if state == MonsterGameState.MONSTER_SEARCH_FOUND:
                    print(f"  FOUND! (score={detail:.4f})")
                    break
                time.sleep(0.15)

        self.save_debug_screenshot(screenshot, "test3_result")

        if state == MonsterGameState.MONSTER_SEARCH_FOUND:
            print("  Status: FOUND")
        else:
            print(f"  Status: NOT FOUND (state={state.value})")

        print("  Stopping here (no monster click)")
        return True

    def test_4_full_slice1(self):
        """TEST 4: Full Slice 1 (enter -> set level -> search -> decrease if needed)."""
        print("TEST 4: FULL SLICE 1")
        print()
        print("Precondition: WORLD_MAP_READY")
        print(f"Action: Enter Monster Search -> set level {self.level} -> search")
        print()

        if self.level is None:
            print("  ERROR: --level argument is required for TEST 4")
            return False

        # Create MonsterTask
        config = MonsterConfig(
            configured_level=self.level,
            screenshot_dir=self.debug_dir,
        )
        task = MonsterTask(self.adapter, config)

        print("  Starting MonsterTask.run()...")
        print()

        if self.dry_run:
            print("  Dry run: skipping actual execution")
            return True

        result = task.run()

        print()
        print(f"  === TEST 4 RESULT ===")
        print(f"  Terminal: {result.value}")
        print(f"  Final level: {task.current_level}")
        print(f"  End state: {task.last_world_state.value if task.last_world_state else 'None'}")

        ok = result in (MonsterResult.FOUND, MonsterResult.MONSTER_NOT_FOUND)
        if ok:
            print(f"  Status: PASS")
        else:
            print(f"  Status: FAIL ({result.value})")

        return ok

    def test_entry_diagnostic(self):
        """DIAGNOSTIC: Validate Monster Report transition with full logging.

        Expected sequence:
        WORLD_MAP_READY -> click Radar -> RESOURCE_SEARCH_BASE
        -> click Monster Report -> MONSTER_SEARCH_BASE

        Stops after validating the Monster Report transition.
        Does NOT proceed to level input or Go.
        """
        import cv2

        DIAG_DIR = "debug/monster_entry_diagnostic"
        os.makedirs(DIAG_DIR, exist_ok=True)

        print("DIAGNOSTIC: ENTRY FLOW (Monster Report transition)")
        print("=" * 60)
        print()

        # --- Helper: detect and log ---
        def detect_and_log(screenshot, label):
            state, score = self.detect_state(screenshot)
            rsb_score = 1.0
            msb_score = 1.0
            msf_score = 1.0
            if "resource_search" in self._frames:
                _, rsb_score = self._frames["resource_search"].detect(screenshot)
            if "monster_search_base" in self._frames:
                _, msb_score = self._frames["monster_search_base"].detect(screenshot)
            if "monster_search_found" in self._frames:
                _, msf_score = self._frames["monster_search_found"].detect(screenshot)
            print(f"  [{label}] state={state.value}  "
                  f"RSB={rsb_score:.4f}  MSB={msb_score:.4f}  MSF={msf_score:.4f}")
            return state, score, rsb_score, msb_score, msf_score

        # --- Load frames for the diagnostic ---
        self._frames = {}
        for name in ["world_map_ready", "resource_search"]:
            try:
                self._frames[name] = GatherFrame(name)
            except FileNotFoundError:
                pass
        try:
            self._frames["monster_search_base"] = GatherFrame(
                "monster_search_base", pattern_dir="patterns/Monster"
            )
        except FileNotFoundError:
            pass
        try:
            self._frames["monster_search_found"] = GatherFrame(
                "monster_search_found", pattern_dir="patterns/Monster"
            )
        except FileNotFoundError:
            pass
        try:
            self._castle_frame = GatherFrame("world_map_castle")
        except FileNotFoundError:
            self._castle_frame = None

        # --- Step 1: Verify WORLD_MAP_READY ---
        print("Step 1: Verify WORLD_MAP_READY")
        screenshot = self.capture()
        state, score, rsb, msb, msf = detect_and_log(screenshot, "initial")
        self.save_debug_screenshot(screenshot, "diag_01_initial")

        if state != MonsterGameState.WORLD_MAP_READY:
            print(f"  FAIL: Expected WORLD_MAP_READY, got {state.value}")
            return False
        print("  OK: At WORLD_MAP_READY")
        print()

        # --- Step 2: Click Radar ---
        print("Step 2: Click Radar")
        if self.dry_run:
            print("  DRY RUN: Would click radar")
        else:
            frame = GatherFrame("world_map_ready")
            h, w = screenshot.shape[:2]
            if "click" in frame.boxes:
                box = frame.boxes["click"]
                cx = int((box[0][0] + box[1][0]) / 2 * w)
                cy = int((box[0][1] + box[1][1]) / 2 * h)
                print(f"  Radar click: norm={box}  pixel=({cx},{cy})")
                self.adapter.click(cx, cy)
            else:
                print("  WARNING: No 'click' box in world_map_ready frame")
                self.adapter.click(200, 100)
            time.sleep(1.5)
        print()

        # --- Step 3: Wait for RESOURCE_SEARCH_BASE ---
        print("Step 3: Wait for RESOURCE_SEARCH_BASE")
        found_rsb = False
        for i in range(15):
            screenshot = self.capture()
            state, score, rsb, msb, msf = detect_and_log(screenshot, f"poll_{i}")
            if state == MonsterGameState.RESOURCE_SEARCH_BASE:
                found_rsb = True
                print(f"  -> RESOURCE_SEARCH_BASE detected at poll {i}")
                break
            time.sleep(0.5)

        self.save_debug_screenshot(screenshot, "diag_02_resource_search")

        if not found_rsb:
            print(f"  FAIL: RESOURCE_SEARCH_BASE never detected. Final state: {state.value}")
            print()
            print("=== DIAGNOSTIC RESULT: ENTRY FAIL ===")
            print("Root cause: Could not reach RESOURCE_SEARCH_BASE after clicking Radar")
            return False

        # --- FALSE POSITIVE CHECK ---
        print()
        print("Step 3b: FALSE POSITIVE CHECK")
        print(f"  MONSTER_SEARCH_BASE score while on RESOURCE_SEARCH_BASE: {msb:.4f}")
        if msb < 0.15:
            print(f"  *** FALSE POSITIVE DETECTED ***")
            print(f"  MONSTER_SEARCH_BASE detector fires on normal Resource Search!")
            print(f"  Score {msb:.4f} < threshold 0.15")
            print()
            print("=== DIAGNOSTIC RESULT: FALSE POSITIVE ===")
            print("Root cause: C - detector false positive")
            return False
        print(f"  OK: MSB score {msb:.4f} >= 0.15 (no false positive)")
        print()

        # --- Step 4: Log Monster Report click info ---
        print("Step 4: Monster Report click mapping")
        rsb_frame = self._frames.get("resource_search")
        has_monster_report = False
        if rsb_frame and hasattr(rsb_frame, 'boxes') and "monster_report" in rsb_frame.boxes:
            box = rsb_frame.boxes["monster_report"]
            cx = int((box[0][0] + box[1][0]) / 2 * 400)
            cy = int((box[0][1] + box[1][1]) / 2 * 652)
            print(f"  Source: production resource_search frame")
            print(f"  Box name: monster_report")
            print(f"  Normalized: {box}")
            print(f"  Pixel (400x652): ({cx},{cy})")
            has_monster_report = True
        else:
            cx, cy = 200, 100
            print(f"  Source: HARDCODED fallback (no monster_report in frame)")
            print(f"  Pixel (400x652): ({cx},{cy})")
            print(f"  WARNING: No production mapping exists for Monster Report")
            has_monster_report = False
        print()

        # --- Step 5: Click Monster Report ---
        print("Step 5: Click Monster Report")
        self.save_debug_screenshot(screenshot, "diag_03_before_monster_report_click")
        if self.dry_run:
            print(f"  DRY RUN: Would click ({cx},{cy})")
        else:
            print(f"  Clicking ({cx},{cy})...")
            self.adapter.click(cx, cy)
            time.sleep(1.5)
        print()

        # --- Step 6: Poll for MONSTER_SEARCH_BASE ---
        print("Step 6: Poll for MONSTER_SEARCH_BASE after Monster Report click")
        found_msb = False
        timeout = 8.0
        poll_interval = 0.5
        start = time.time()
        for i in range(int(timeout / poll_interval)):
            elapsed = time.time() - start
            screenshot = self.capture()
            state, score, rsb, msb, msf = detect_and_log(screenshot, f"post_click_{i}")

            if state == MonsterGameState.MONSTER_SEARCH_BASE:
                found_msb = True
                print(f"  -> MONSTER_SEARCH_BASE detected at {elapsed:.1f}s poll {i}")
                break
            time.sleep(poll_interval)

        self.save_debug_screenshot(screenshot, "diag_04_after_click_result")

        print()
        print("=" * 60)
        print("=== DIAGNOSTIC REPORT ===")
        print("=" * 60)
        print(f"  State after Radar: RESOURCE_SEARCH_BASE (confirmed)")
        print(f"  RSB score before Monster Report: {rsb:.4f}")
        print(f"  MSB score before Monster Report: {msb:.4f} (false positive check)")
        print(f"  Monster Report click: ({cx},{cy})")
        print(f"  Monster Report from frame: {has_monster_report}")
        print(f"  Monster Report actually clicked: {not self.dry_run}")

        if found_msb:
            print(f"  State after click: MONSTER_SEARCH_BASE")
            print(f"  MSB score after click: {msb:.4f}")
            print(f"  RSB score after click: {rsb:.4f}")
            print(f"  MSF score after click: {msf:.4f}")
            print(f"  Debug screenshots: {DIAG_DIR}/diag_01_initial.png .. diag_04_after_click_result.png")
            print()
            print("=== DIAGNOSTIC RESULT: ENTRY PASS ===")
            return True
        else:
            print(f"  State after click: {state.value} (NOT MONSTER_SEARCH_BASE)")
            print(f"  MSB score after click: {msb:.4f}")
            print(f"  RSB score after click: {rsb:.4f}")
            print(f"  MSF score after click: {msf:.4f}")
            print(f"  Debug screenshots: {DIAG_DIR}/diag_01_initial.png .. diag_04_after_click_result.png")

            # Classify root cause
            if rsb < 0.15:
                print()
                print("  Root cause: A - click missing or C - RSB false positive")
                print("  (Still on Resource Search after click, but RSB score is low)")
            elif msb < 0.15 and state != MonsterGameState.MONSTER_SEARCH_BASE:
                print()
                print("  Root cause: C - MONSTER_SEARCH_BASE false negative")
                print("  (MSB score is high but state not resolved as MSB)")
            else:
                print()
                print("  Root cause: B - click coordinates wrong or E - other")
                print("  (Click sent but game did not transition)")
            print()
            print("=== DIAGNOSTIC RESULT: ENTRY FAIL ===")
            return False

    def run_test(self, test_num):
        """Run a specific test."""
        if test_num == 1:
            return self.test_1_enter_monster_search()
        elif test_num == 2:
            return self.test_2_set_level()
        elif test_num == 3:
            return self.test_3_search_at_level()
        elif test_num == 4:
            return self.test_4_full_slice1()
        elif test_num == 5:
            return self.test_entry_diagnostic()
        elif test_num == 9:
            return self.test_level_longpress_diagnostic()
        else:
            print(f"ERROR: Unknown test {test_num}")
            return False

    def test_level_longpress_diagnostic(self):
        """TEST 9: Production level setter validation via MonsterTask._set_level().

        Calls the actual production _set_level() which uses:
            click level_input -> android_long_press -> android_input_text -> android_keyevent

        Does NOT maintain a separate ADB implementation.
        """
        import cv2
        import numpy as np

        DIAG_DIR = os.path.abspath("debug/monster_longpress_level_diagnostic")
        os.makedirs(DIAG_DIR, exist_ok=True)

        W, H = 400, 652

        if self.level is None:
            print("ERROR: --level argument is required for TEST 9")
            return False

        print("TEST 9: PRODUCTION LEVEL SETTER (Android ADB)")
        print("=" * 60)
        print()

        # --- Load frames ---
        self._frames = {}
        for name in ["world_map_ready", "resource_search"]:
            try:
                self._frames[name] = GatherFrame(name)
            except FileNotFoundError:
                pass
        try:
            self._frames["monster_search_base"] = GatherFrame(
                "monster_search_base", pattern_dir="patterns/Monster"
            )
        except FileNotFoundError:
            pass

        msb_frame = self._frames.get("monster_search_base")
        if msb_frame is None:
            print("  FAIL: monster_search_base frame not loaded")
            return False

        def detect_and_log(screenshot, label):
            state, score = self.detect_state(screenshot)
            msb_loaded = "monster_search_base" in self._frames
            msb_raw = None
            if msb_loaded:
                _, msb_raw = self._frames["monster_search_base"].detect(screenshot)
            print("  [%s] state=%s  MSB=%.4f" % (
                label, state.value, msb_raw or 1.0))
            return state, score, msb_raw or 1.0

        def save_verified(screenshot, name):
            path = os.path.join(DIAG_DIR, "%s.png" % name)
            if screenshot is None:
                print("    FAIL: frame is None")
                return False
            if not screenshot.flags["C_CONTIGUOUS"]:
                screenshot = np.ascontiguousarray(screenshot)
            if screenshot.dtype != np.uint8:
                screenshot = screenshot.astype(np.uint8)
            ok = cv2.imwrite(path, screenshot)
            print("  [%s] %s" % ("OK" if ok else "FAIL", path))
            return ok

        # ============================================================
        # HUMAN ENTRY WAIT: Verify MONSTER_SEARCH_BASE precondition
        # ============================================================
        print("PRECONDITION: MONSTER_SEARCH_BASE")
        print("  Required entry state: MONSTER_SEARCH_BASE")
        print()

        screenshot = self.capture()
        state, score, msb = detect_and_log(screenshot, "initial")
        save_verified(screenshot, "diag_01_before_set_level")

        if state != MonsterGameState.MONSTER_SEARCH_BASE:
            print()
            print("  ============================================")
            print("  HUMAN ENTRY WAIT")
            print("  ============================================")
            print("  Required entry state: MONSTER_SEARCH_BASE")
            print("  Current state: %s" % state.value)
            print()
            print("  Please navigate to MONSTER_SEARCH_BASE.")
            print("  Then press ENTER to continue, or Q to abort.")
            print("  ============================================")
            print()

            while True:
                user_input = input("  ENTER=retry / Q=abort: ").strip().lower()
                if user_input == 'q':
                    print("  ABORTED by user")
                    return False
                if user_input != '':
                    print("  Press ENTER to recheck, or Q to abort.")
                    continue
                screenshot = self.capture()
                state, score, msb = detect_and_log(screenshot, "retry")
                if state == MonsterGameState.MONSTER_SEARCH_BASE:
                    print("  OK: MONSTER_SEARCH_BASE detected")
                    break
                print("  Still not MONSTER_SEARCH_BASE. Try again or Q to abort.")

        print("  OK: At MONSTER_SEARCH_BASE")
        print()

        # ============================================================
        # STEP 1: Create MonsterTask and call production _set_level()
        # ============================================================
        print("STEP 1: Call production MonsterTask._set_level(%d)" % self.level)
        config = MonsterConfig(
            configured_level=self.level,
            screenshot_dir=DIAG_DIR,
        )
        task = MonsterTask(self.adapter, config)
        # Inherit frames from tester
        task.frames = dict(self._frames)

        if self.dry_run:
            print("  DRY RUN: Would call task._set_level(%d)" % self.level)
            return True

        result = task._set_level(self.level)
        print("  _set_level returned: %s" % result)
        print("  current_level: %d" % task.current_level)
        print()

        # ============================================================
        # STEP 2: Capture and verify
        # ============================================================
        print("STEP 2: Verify final state")
        time.sleep(0.5)
        screenshot = self.capture()
        state_after, score_after, msb_after = detect_and_log(screenshot, "after_set_level")
        save_verified(screenshot, "diag_02_after_set_level")

        # ============================================================
        # FINAL REPORT
        # ============================================================
        print()
        print("=" * 60)
        print("=== TEST 9 REPORT ===")
        print("=" * 60)
        print()
        print("PRODUCTION PATH:")
        print("  MonsterTask._set_level(%d)" % self.level)
        print("  -> click level_input (frame-derived)")
        print("  -> android_long_press(20, 618, 1800)")
        print("  -> android_input_text('%d')" % self.level)
        print("  -> android_keyevent(66)")
        print("  -> verify MONSTER_SEARCH_BASE")
        print("  -> update current_level")
        print()
        print("RESULTS:")
        print("  _set_level result: %s" % result)
        print("  current_level: %d" % task.current_level)
        print("  State after: %s (MSB=%.4f)" % (state_after.value, msb_after))
        print()
        print("SCREENSHOTS:")
        print("  %s/diag_01_before_set_level.png" % DIAG_DIR)
        print("  %s/diag_02_after_set_level.png" % DIAG_DIR)
        print()

        if result and state_after == MonsterGameState.MONSTER_SEARCH_BASE:
            print("=== TEST 9 RESULT: PASS ===")
            return True
        else:
            print("=== TEST 9 RESULT: FAIL ===")
            if not result:
                print("  _set_level returned False")
            if state_after != MonsterGameState.MONSTER_SEARCH_BASE:
                print("  State after: %s (expected MONSTER_SEARCH_BASE)" % state_after.value)
            return False



def main():
    parser = argparse.ArgumentParser(
        description="Monster Live Transitions Test (Slice 1)"
    )
    parser.add_argument("--test", type=int, required=True, choices=[1, 2, 3, 4, 5, 9],
                        help="Test number to run (1-5 or 9; 9=production level setter)")
    parser.add_argument("--level", type=int, default=None,
                        help="Monster level for tests 2, 4, and 9")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print coordinate mapping without sending input")
    args = parser.parse_args()

    if args.level is None and args.test in (2, 4, 9):
        print("ERROR: --level argument is required for tests 2, 4, and 9")
        sys.exit(1)

    tester = MonsterLiveTester(dry_run=args.dry_run, level=args.level)
    tester.connect()

    passed = tester.run_test(args.test)

    print()
    print("=" * 60)
    print(f"TEST {args.test}: {'PASS' if passed else 'FAIL'}")
    print("=" * 60)

    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
