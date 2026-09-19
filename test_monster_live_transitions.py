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
        """TEST 5: Entry Diagnostic - validates Monster Report transition using production helper.

        Expected sequence:
        WORLD_MAP_READY -> click Radar -> RESOURCE_SEARCH_BASE
        -> production _select_monster_report (locate + swipe + click)
        -> MONSTER_SEARCH_BASE

        Stops after validating the Monster Report transition.
        Does NOT proceed to level input or Go.
        """
        import cv2

        DIAG_DIR = "debug/monster_entry_diagnostic"
        os.makedirs(DIAG_DIR, exist_ok=True)

        print("TEST 5: ENTRY DIAGNOSTIC (production Monster Report localization)")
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

        # --- Load frames for detection ---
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
            print("=== TEST 5 RESULT: FAIL ===")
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
            print("=== TEST 5 RESULT: FAIL ===")
            print("Root cause: C - detector false positive")
            return False
        print(f"  OK: MSB score {msb:.4f} >= 0.15 (no false positive)")
        print()

        # --- Step 4: Production Monster Report selection ---
        print("Step 4: Production Monster Report selection (adapter.swipe + locate + click)")
        if self.dry_run:
            print("  DRY RUN: Would call task._select_monster_report()")
            print("  DRY RUN: Would verify MONSTER_SEARCH_BASE")
            print()
            print("=== TEST 5 RESULT: DRY RUN PASS ===")
            return True

        # Create MonsterTask instance for production helper
        config = MonsterConfig(configured_level=1)
        task = MonsterTask(self.adapter, config)

        print("  Calling task._select_monster_report()...")
        print()
        mr_result = task._select_monster_report()
        print()
        print(f"  _select_monster_report returned: {mr_result}")

        if not mr_result:
            print()
            print("=== TEST 5 RESULT: FAIL ===")
            print("Root cause: Monster Report localization failed (exhausted max swipes)")
            return False

        # --- Step 5: Verify MONSTER_SEARCH_BASE ---
        print()
        print("Step 5: Verify MONSTER_SEARCH_BASE after Monster Report click")
        time.sleep(1.0)
        screenshot = self.capture()
        state, score, rsb, msb, msf = detect_and_log(screenshot, "after_click")
        self.save_debug_screenshot(screenshot, "diag_03_after_click")

        found_msb = state == MonsterGameState.MONSTER_SEARCH_BASE

        print()
        print("=" * 60)
        print("=== TEST 5 REPORT ===")
        print("=" * 60)
        print(f"  Initial state: WORLD_MAP_READY (confirmed)")
        print(f"  After Radar: RESOURCE_SEARCH_BASE (confirmed)")
        print(f"  MR selection: production _select_monster_report (confirmed)")
        print(f"  MR result: {mr_result}")
        print(f"  State after click: {state.value}")
        print(f"  MSB score after click: {msb:.4f}")
        print(f"  RSB score after click: {rsb:.4f}")
        print(f"  MSF score after click: {msf:.4f}")
        print(f"  Debug screenshots: {DIAG_DIR}/diag_01_initial.png .. diag_03_after_click.png")

        if found_msb:
            print()
            print("=== TEST 5 RESULT: PASS ===")
            return True
        else:
            print()
            print("=== TEST 5 RESULT: FAIL ===")
            print(f"Root cause: Click succeeded but state={state.value}, expected MONSTER_SEARCH_BASE")
            if rsb < 0.15:
                print("  (RSB score low - may have navigated away)")
            elif msb >= 0.15:
                print("  (MSB score high but state not resolved)")
            return False

    def test_level_controls_diagnostic(self):
        """TEST 6: Level Controls Diagnostic - level input click + minus click.

        Uses Monster-specific frame for all control coordinates.
        PASS requires: precondition met, level input stays in MSB, minus stays in MSB.
        FAIL if minus click leaves MONSTER_SEARCH_BASE.
        """
        import cv2

        DIAG_DIR = os.path.abspath("debug/monster_level_diagnostic")
        os.makedirs(DIAG_DIR, exist_ok=True)

        W, H = 400, 652

        if self.level is None:
            print("ERROR: --level argument is required for TEST 6")
            return False

        def save_verified(screenshot, name):
            path = os.path.join(DIAG_DIR, "%s.png" % name)
            ok = cv2.imwrite(path, screenshot)
            status = "SUCCESS" if ok else "FAIL"
            print("  Saved: %s  Path: %s" % (status, path))
            return ok

        print("TEST 6: LEVEL CONTROLS DIAGNOSTIC (v3 - Monster frame)")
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

        msb_frame = self._frames.get("monster_search_base")
        if msb_frame is None:
            print("  FAIL: monster_search_base frame not loaded")
            return False

        # --- Helper: detect and log ---
        def detect_and_log(screenshot, label):
            state, score = self.detect_state(screenshot)
            msb_score = 1.0
            msf_score = 1.0
            rsb_score = 1.0
            if "monster_search_base" in self._frames:
                _, msb_score = self._frames["monster_search_base"].detect(screenshot)
            if "monster_search_found" in self._frames:
                _, msf_score = self._frames["monster_search_found"].detect(screenshot)
            if "resource_search" in self._frames:
                _, rsb_score = self._frames["resource_search"].detect(screenshot)
            print("  [%s] state=%s  MSB=%.4f  MSF=%.4f  RSB=%.4f" % (
                label, state.value, msb_score, msf_score, rsb_score))
            return state, score, msb_score, msf_score, rsb_score

        def log_control(name, frame_key):
            frame_obj = self._frames.get(frame_key)
            if frame_obj is None or name not in frame_obj.boxes:
                print("  WARNING: '%s' not in %s frame" % (name, frame_key))
                return None, 0, 0
            box = frame_obj.boxes[name]
            cx = int((box[0][0] + box[1][0]) / 2 * W)
            cy = int((box[0][1] + box[1][1]) / 2 * H)
            px0, py0 = int(box[0][0] * W), int(box[0][1] * H)
            px1, py1 = int(box[1][0] * W), int(box[1][1] * H)
            print("  %s:" % name)
            print("    source: %s frame" % frame_key)
            print("    normalized: %s" % (box,))
            print("    pixel: (%d,%d)-(%d,%d)" % (px0, py0, px1, py1))
            print("    center: (%d,%d)" % (cx, cy))
            return box, cx, cy

        # ============================================================
        # STEP 1: Verify MONSTER_SEARCH_BASE precondition
        # ============================================================
        print("STEP 1: Verify MONSTER_SEARCH_BASE precondition")
        screenshot = self.capture()
        state, score, msb, msf, rsb = detect_and_log(screenshot, "initial")
        save_verified(screenshot, "diag_01_before_level_field")

        if state != MonsterGameState.MONSTER_SEARCH_BASE:
            print("  FAIL: Expected MONSTER_SEARCH_BASE, got %s" % state.value)
            print()
            print("=== TEST 6 RESULT: FAIL ===")
            print("Root cause: Precondition not met")
            return False

        print("  OK: At MONSTER_SEARCH_BASE")
        print()

        # ============================================================
        # STEP 2: Log Monster-specific mappings
        # ============================================================
        print("STEP 2: Monster-specific control mappings")
        h, w = screenshot.shape[:2]

        li_box, li_cx, li_cy = log_control("level_input", "monster_search_base")
        print()
        ld_box, ld_cx, ld_cy = log_control("level_decrease", "monster_search_base")
        print()
        lii_box, lii_cx, lii_cy = log_control("level_increase", "monster_search_base")
        print()
        go_box, go_cx, go_cy = log_control("go", "monster_search_base")
        print()

        if li_box is None:
            print("  FAIL: level_input not found in Monster frame")
            return False
        if ld_box is None:
            print("  FAIL: level_decrease not found in Monster frame")
            return False

        # ============================================================
        # STEP 3: Click level input field
        # ============================================================
        print("STEP 3: Click level input field")
        lf_before_state = state
        lf_after_click_state = None
        lf_after_enter_state = None

        if self.dry_run:
            print("  DRY RUN: Would click (%d,%d)" % (li_cx, li_cy))
        else:
            print("  Clicking (%d,%d)..." % (li_cx, li_cy))
            self.adapter.click(li_cx, li_cy)
            time.sleep(0.8)

            screenshot = self.capture()
            lf_after_click_state, score, msb, msf, rsb = detect_and_log(
                screenshot, "after_level_click"
            )
            save_verified(screenshot, "diag_02_after_level_field_click")

            if lf_after_click_state == MonsterGameState.MONSTER_SEARCH_BASE:
                print("  UI still shows MONSTER_SEARCH_BASE after click (expected)")
            else:
                print("  UI transitioned to: %s" % lf_after_click_state.value)
                print("  -> Click likely hit a different control")
        print()

        # ============================================================
        # STEP 4: Level input via keyboard
        # ============================================================
        print("STEP 4: Level input (Ctrl+A -> type -> ENTER)")
        if self.dry_run:
            print("  DRY RUN: Would type '%s' and press ENTER" % self.level)
        else:
            self.adapter.press_key_combo("ctrl", "a")
            time.sleep(0.2)
            self.adapter.type_text(str(self.level))
            time.sleep(0.2)
            self.adapter.send_key("{ENTER}")
            time.sleep(0.8)

            screenshot = self.capture()
            lf_after_enter_state, score, msb, msf, rsb = detect_and_log(
                screenshot, "after_level_enter"
            )
            save_verified(screenshot, "diag_03_after_level_enter")

            if lf_after_enter_state == MonsterGameState.MONSTER_SEARCH_BASE:
                print("  OK: Back to MONSTER_SEARCH_BASE after ENTER")
                print("  MSB score: %.4f" % msb)
            else:
                print("  State after ENTER: %s" % lf_after_enter_state.value)
                print("  -> Level input may have triggered unexpected navigation")
        print()

        # ============================================================
        # STEP 5: Click minus once
        # ============================================================
        print("STEP 5: Click minus button")
        minus_before_state = None
        minus_after_state = None
        minus_after_msb = 1.0

        if self.dry_run:
            print("  DRY RUN: Would click (%d,%d)" % (ld_cx, ld_cy))
        else:
            screenshot_before = self.capture()
            minus_before_state, _, msb_before, _, _ = detect_and_log(
                screenshot_before, "before_minus"
            )
            save_verified(screenshot_before, "diag_04_before_minus")

            print("  Clicking (%d,%d)..." % (ld_cx, ld_cy))
            self.adapter.click(ld_cx, ld_cy)
            time.sleep(0.5)

            screenshot = self.capture()
            minus_after_state, score, minus_after_msb, msf, rsb = detect_and_log(
                screenshot, "after_minus"
            )
            save_verified(screenshot, "diag_05_after_minus")

            if minus_after_state == MonsterGameState.MONSTER_SEARCH_BASE:
                print("  OK: UI remained in MONSTER_SEARCH_BASE after minus")
                print("  MSB score: %.4f" % minus_after_msb)
            else:
                print("  UI transitioned to: %s" % minus_after_state.value)
                print("  -> Minus click hit wrong control or triggered navigation")
        print()

        # ============================================================
        # FINAL REPORT - separate classifications
        # ============================================================
        print("=" * 60)
        print("=== TEST 6 REPORT (v3) ===")
        print("=" * 60)

        print()
        print("LEVEL INPUT:")
        print("  source: Monster frame (monster_search_base)")
        if li_box:
            print("  normalized: %s" % (li_box,))
            print("  pixel center: (%d,%d)" % (li_cx, li_cy))
        if not self.dry_run:
            print("  before:     %s" % lf_before_state.value)
            print("  after click: %s" % (lf_after_click_state.value if lf_after_click_state else "N/A"))
            print("  after ENTER: %s" % (lf_after_enter_state.value if lf_after_enter_state else "N/A"))

        print()
        print("MINUS:")
        print("  source: Monster frame (monster_search_base)")
        if ld_box:
            print("  normalized: %s" % (ld_box,))
            print("  pixel center: (%d,%d)" % (ld_cx, ld_cy))
        if not self.dry_run:
            print("  before: %s" % (minus_before_state.value if minus_before_state else "N/A"))
            print("  after:  %s" % (minus_after_state.value if minus_after_state else "N/A"))
            print("  MSB after: %.4f" % minus_after_msb)

        print()
        print("PLUS:")
        print("  source: Monster frame (monster_search_base)")
        if lii_box:
            print("  normalized: %s" % (lii_box,))
            print("  pixel center: (%d,%d)" % (lii_cx, lii_cy))

        print()
        print("GO:")
        print("  source: Monster frame (monster_search_base)")
        if go_box:
            print("  normalized: %s" % (go_box,))
            print("  pixel center: (%d,%d)" % (go_cx, go_cy))

        print()
        print("DEBUG SCREENSHOTS:")
        print("  %s/diag_01_before_level_field.png" % DIAG_DIR)
        print("  %s/diag_02_after_level_field_click.png" % DIAG_DIR)
        print("  %s/diag_03_after_level_enter.png" % DIAG_DIR)
        print("  %s/diag_04_before_minus.png" % DIAG_DIR)
        print("  %s/diag_05_after_minus.png" % DIAG_DIR)
        print("  %s/monster_controls_overlay.png" % DIAG_DIR)
        print()

        # --- PASS/FAIL determination ---
        if self.dry_run:
            print("=== TEST 6 RESULT: DRY RUN (no live verification) ===")
            return True

        # Check precondition was met (already verified above)
        # Check level input stayed in MSB
        lf_ok = lf_after_enter_state == MonsterGameState.MONSTER_SEARCH_BASE
        # Check minus stayed in MSB
        minus_ok = minus_after_state == MonsterGameState.MONSTER_SEARCH_BASE

        if lf_ok and minus_ok:
            print("=== TEST 6 RESULT: PASS ===")
            return True
        else:
            reasons = []
            if not lf_ok:
                reasons.append("level input left MONSTER_SEARCH_BASE (state=%s)" % (
                    lf_after_enter_state.value if lf_after_enter_state else "N/A"))
            if not minus_ok:
                reasons.append("minus click left MONSTER_SEARCH_BASE (state=%s)" % (
                    minus_after_state.value if minus_after_state else "N/A"))
            print("=== TEST 6 RESULT: FAIL ===")
            print("Reasons: %s" % "; ".join(reasons))
            return False

    def test_level_input_keyboard_diagnostic(self):
        """TEST 7: Level Input Keyboard Diagnostic.

        Tests whether Ctrl+A -> type -> ENTER actually overwrites the level value.
        Captures screenshots at every step for visual verification.
        """
        import cv2

        DIAG_DIR = os.path.abspath("debug/monster_level_input_diagnostic")
        os.makedirs(DIAG_DIR, exist_ok=True)

        W, H = 400, 652

        if self.level is None:
            print("ERROR: --level argument is required for TEST 7")
            return False

        print("TEST 7: LEVEL INPUT KEYBOARD DIAGNOSTIC")
        print("=" * 60)
        print()

        # Remove stale screenshots
        for stale_name in ["diag_01_before_click.png", "diag_02_after_click.png",
                           "diag_03_after_ctrl_a.png", "diag_04_after_type.png",
                           "diag_05_after_enter.png"]:
            stale_path = os.path.join(DIAG_DIR, stale_name)
            if os.path.exists(stale_path):
                os.remove(stale_path)
                print("  Removed stale: %s" % stale_path)

        def save_verified(screenshot, name):
            path = os.path.join(DIAG_DIR, "%s.png" % name)
            print("  [%s] capture frame:" % name)
            if screenshot is None:
                print("    FAIL: frame is None")
                return False
            print("    shape: %s" % str(screenshot.shape))
            print("    dtype: %s" % screenshot.dtype)
            print("    contiguous: %s" % screenshot.flags["C_CONTIGUOUS"])
            # Normalize to contiguous uint8 BGR for cv2.imwrite
            import numpy as np
            if not screenshot.flags["C_CONTIGUOUS"]:
                screenshot = np.ascontiguousarray(screenshot)
                print("    normalized to contiguous")
            if screenshot.dtype != np.uint8:
                screenshot = screenshot.astype(np.uint8)
                print("    normalized to uint8")
            ok = cv2.imwrite(path, screenshot)
            status = "SUCCESS" if ok else "FAIL"
            print("    imwrite result: %s" % status)
            print("    absolute path: %s" % path)
            if not ok:
                print("    FAIL: cv2.imwrite returned False")
            return ok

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

        msb_frame = self._frames.get("monster_search_base")
        if msb_frame is None:
            print("  FAIL: monster_search_base frame not loaded")
            return False

        def detect_and_log(screenshot, label):
            state, score = self.detect_state(screenshot)
            msb_score = 1.0
            msf_score = 1.0
            rsb_score = 1.0
            if "monster_search_base" in self._frames:
                _, msb_score = self._frames["monster_search_base"].detect(screenshot)
            if "monster_search_found" in self._frames:
                _, msf_score = self._frames["monster_search_found"].detect(screenshot)
            if "resource_search" in self._frames:
                _, rsb_score = self._frames["resource_search"].detect(screenshot)
            print("  [%s] state=%s  MSB=%.4f  MSF=%.4f  RSB=%.4f" % (
                label, state.value, msb_score, msf_score, rsb_score))
            return state, score, msb_score, msf_score, rsb_score

        # ============================================================
        # STEP A: Verify precondition
        # ============================================================
        print("STEP A: Verify MONSTER_SEARCH_BASE precondition")
        screenshot = self.capture()
        state, score, msb, msf, rsb = detect_and_log(screenshot, "initial")
        diag01_ok = save_verified(screenshot, "diag_01_before_click")

        if state != MonsterGameState.MONSTER_SEARCH_BASE:
            print("  FAIL: Expected MONSTER_SEARCH_BASE, got %s" % state.value)
            print()
            print("=== TEST 7 RESULT: FAIL ===")
            return False

        if not diag01_ok:
            print("  FAIL: diag_01_before_click screenshot failed")
            print()
            print("=== TEST 7 RESULT: FAIL ===")
            return False

        # Log level_input mapping
        if "level_input" not in msb_frame.boxes:
            print("  FAIL: level_input not in Monster frame")
            return False

        box = msb_frame.boxes["level_input"]
        cx = int((box[0][0] + box[1][0]) / 2 * W)
        cy = int((box[0][1] + box[1][1]) / 2 * H)
        print("  OK: At MONSTER_SEARCH_BASE")
        print("  level_input: norm=%s  center=(%d,%d)" % (box, cx, cy))
        print()

        # ============================================================
        # STEP B: Click level input
        # ============================================================
        print("STEP B: Click level input")
        screenshots_ok = True
        if self.dry_run:
            print("  DRY RUN: Would click (%d,%d)" % (cx, cy))
        else:
            print("  Clicking (%d,%d)..." % (cx, cy))
            self.adapter.click(cx, cy)
            time.sleep(0.8)

            screenshot = self.capture()
            state2, score2, msb2, _, _ = detect_and_log(screenshot, "after_click")
            if not save_verified(screenshot, "diag_02_after_click"):
                screenshots_ok = False
        print()

        # ============================================================
        # STEP C: Ctrl+A
        # ============================================================
        print("STEP C: Ctrl+A (select all)")
        if self.dry_run:
            print("  DRY RUN: Would press Ctrl+A")
        else:
            self.adapter.press_key_combo("ctrl", "a")
            time.sleep(0.3)

            screenshot = self.capture()
            state3, score3, msb3, _, _ = detect_and_log(screenshot, "after_ctrl_a")
            if not save_verified(screenshot, "diag_03_after_ctrl_a"):
                screenshots_ok = False
            print("  -> Screenshot shows whether text is selected/highlighted")
        print()

        # ============================================================
        # STEP D: Type value
        # ============================================================
        print("STEP D: Type '%s'" % self.level)
        if self.dry_run:
            print("  DRY RUN: Would type '%s'" % self.level)
        else:
            self.adapter.type_text(str(self.level))
            time.sleep(0.3)

            screenshot = self.capture()
            state4, score4, msb4, _, _ = detect_and_log(screenshot, "after_type")
            if not save_verified(screenshot, "diag_04_after_type"):
                screenshots_ok = False
            print("  -> Screenshot shows value in input field BEFORE Enter")
        print()

        # ============================================================
        # STEP E: Enter
        # ============================================================
        print("STEP E: Enter")
        if self.dry_run:
            print("  DRY RUN: Would press Enter")
        else:
            self.adapter.send_key("{ENTER}")
            time.sleep(0.8)

            screenshot = self.capture()
            state5, score5, msb5, _, _ = detect_and_log(screenshot, "after_enter")
            if not save_verified(screenshot, "diag_05_after_enter"):
                screenshots_ok = False
        print()

        # Check screenshot failures
        if not screenshots_ok:
            print("=" * 60)
            print("=== TEST 7 RESULT: FAIL ===")
            print("=" * 60)
            print("One or more required screenshots failed to save")
            return False

        # ============================================================
        # DIAGNOSTIC REPORT
        # ============================================================
        print("=" * 60)
        print("=== TEST 7 REPORT ===")
        print("=" * 60)
        print()
        print("KEYBOARD COMBO BACKEND: SendInput")
        print("  press_key_combo('ctrl','a'):")
        print("    SetForegroundWindow(hwnd)")
        print("    Sleep 0.10s (foreground settle)")
        print("    SendInput 4 events: CTRL_DOWN, A_DOWN, A_UP, CTRL_UP")
        print("    Sleep 0.10s (combo settle)")
        print()
        print("  type_text('%s'):" % self.level)
        print("    SetForegroundWindow(hwnd)")
        print("    For each char: keybd_event(DOWN), keybd_event(UP), sleep(0.02)")
        print()
        print("  send_key('{ENTER}'):")
        print("    SetForegroundWindow(hwnd)")
        print("    keybd_event(VK_RETURN, DOWN), keybd_event(VK_RETURN, UP)")
        print()

        print("STEP RESULTS:")
        if not self.dry_run:
            print("  Before click:  %s (MSB=%.4f)" % (state.value, msb))
            print("  After click:   %s (MSB=%.4f)" % (state2.value, msb2))
            print("  After Ctrl+A:  %s (MSB=%.4f)" % (state3.value, msb3))
            print("  After type:    %s (MSB=%.4f)" % (state4.value, msb4))
            print("  After Enter:   %s (MSB=%.4f)" % (state5.value, msb5))
        print()

        print("SCREENSHOTS (human review required):")
        print("  %s/diag_01_before_click.png" % DIAG_DIR)
        print("  %s/diag_02_after_click.png" % DIAG_DIR)
        print("  %s/diag_03_after_ctrl_a.png" % DIAG_DIR)
        print("  %s/diag_04_after_type.png" % DIAG_DIR)
        print("  %s/diag_05_after_enter.png" % DIAG_DIR)
        print()

        print("=== TEST 7 RESULT: REVIEW_REQUIRED ===")
        print("Visual confirmation needed from diag_03 (selected?) and diag_04 (value?)")
        return None  # None = REVIEW_REQUIRED (not PASS, not FAIL)

    # ================================================================
    # TEST 8: ADB Level Input Diagnostic
    # ================================================================
    def _adb(self, *args):
        """Execute an ADB command and return (returncode, stdout, stderr).

        Diagnostic-only helper. Not added to production adapter.
        Targets emulator-5554 explicitly.
        """
        import subprocess
        adb_path = r"C:\Users\chitu\lssbot_5\platform-tools\adb.exe"
        cmd = [adb_path, "-s", "emulator-5554"] + list(args)
        cmd_str = " ".join(cmd)
        print("    CMD: %s" % cmd_str)
        try:
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=10
            )
            stdout = proc.stdout.strip() if proc.stdout else ""
            stderr = proc.stderr.strip() if proc.stderr else ""
            print("    RC:  %d" % proc.returncode)
            if stdout:
                print("    OUT: %s" % stdout[:200])
            if stderr:
                print("    ERR: %s" % stderr[:200])
            return proc.returncode, stdout, stderr
        except subprocess.TimeoutExpired:
            print("    TIMEOUT after 10s")
            return -1, "", "timeout"
        except Exception as e:
            print("    ERROR: %s" % str(e))
            return -1, "", str(e)

    def _adb_key(self, keycode):
        """Send an Android key event via ADB."""
        rc, out, err = self._adb("shell", "input", "keyevent", str(keycode))
        return rc

    def _adb_text(self, text):
        """Send text via ADB."""
        rc, out, err = self._adb("shell", "input", "text", str(text))
        return rc

    def test_level_input_adb_diagnostic(self):
        """TEST 8: ADB DELETE/TEXT/ENTER level input diagnostic."""
        import cv2
        import numpy as np

        DIAG_DIR = os.path.abspath("debug/monster_adb_level_diagnostic")
        os.makedirs(DIAG_DIR, exist_ok=True)

        W, H = 400, 652

        if self.level is None:
            print("ERROR: --level argument is required for TEST 8")
            return False

        print("TEST 8: ADB LEVEL INPUT DIAGNOSTIC")
        print("=" * 60)
        print()

        # Remove stale screenshots
        for stale_name in ["diag_01_before_click.png", "diag_02_after_click.png",
                           "diag_03_after_del_1.png", "diag_04_after_del_2.png",
                           "diag_05_after_del_3.png", "diag_06_after_text.png",
                           "diag_07_after_enter.png"]:
            stale_path = os.path.join(DIAG_DIR, stale_name)
            if os.path.exists(stale_path):
                os.remove(stale_path)
                print("  Removed stale: %s" % stale_path)

        def save_verified(screenshot, name):
            path = os.path.join(DIAG_DIR, "%s.png" % name)
            print("  [%s] capture frame:" % name)
            if screenshot is None:
                print("    FAIL: frame is None")
                return False
            print("    shape: %s" % str(screenshot.shape))
            print("    dtype: %s" % screenshot.dtype)
            print("    contiguous: %s" % screenshot.flags["C_CONTIGUOUS"])
            if not screenshot.flags["C_CONTIGUOUS"]:
                screenshot = np.ascontiguousarray(screenshot)
                print("    normalized to contiguous")
            if screenshot.dtype != np.uint8:
                screenshot = screenshot.astype(np.uint8)
                print("    normalized to uint8")
            ok = cv2.imwrite(path, screenshot)
            status = "SUCCESS" if ok else "FAIL"
            print("    imwrite result: %s" % status)
            print("    absolute path: %s" % path)
            if not ok:
                print("    FAIL: cv2.imwrite returned False")
            return ok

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
            msf_loaded = "monster_search_found" in self._frames
            rsb_loaded = "resource_search" in self._frames
            msb_raw = None
            msf_raw = None
            rsb_raw = None
            if msb_loaded:
                _, msb_raw = self._frames["monster_search_base"].detect(screenshot)
            if msf_loaded:
                _, msf_raw = self._frames["monster_search_found"].detect(screenshot)
            if rsb_loaded:
                _, rsb_raw = self._frames["resource_search"].detect(screenshot)
            print("  [%s] TEMPLATE LOADED: MSB=%s  MSF=%s  RSB=%s" % (
                label, msb_loaded, msf_loaded, rsb_loaded))
            if msb_raw is not None:
                print("  [%s] MSB raw_score=%.4f  matched=%s" % (label, msb_raw, msb_raw <= 0.15))
            if msf_raw is not None:
                print("  [%s] MSF raw_score=%.4f  matched=%s" % (label, msf_raw, msf_raw <= 0.15))
            if rsb_raw is not None:
                print("  [%s] RSB raw_score=%.4f  matched=%s" % (label, rsb_raw, rsb_raw <= 0.15))
            print("  [%s] state=%s  score=%.4f" % (label, state.value, score))
            return state, score, msb_raw or 1.0, msf_raw or 1.0, rsb_raw or 1.0

        # ============================================================
        # STEP A: Verify MONSTER_SEARCH_BASE and click level_input
        # ============================================================
        print("STEP A: Verify MONSTER_SEARCH_BASE and click level_input")
        screenshot = self.capture()
        state, score, msb, msf, rsb = detect_and_log(screenshot, "initial")
        diag01_ok = save_verified(screenshot, "diag_01_before_click")

        if state != MonsterGameState.MONSTER_SEARCH_BASE:
            print("  FAIL: Expected MONSTER_SEARCH_BASE, got %s" % state.value)
            print("=== TEST 8 RESULT: FAIL ===")
            return False
        if not diag01_ok:
            print("=== TEST 8 RESULT: FAIL ===")
            return False

        if "level_input" not in msb_frame.boxes:
            print("  FAIL: level_input not in Monster frame")
            return False

        box = msb_frame.boxes["level_input"]
        cx = int((box[0][0] + box[1][0]) / 2 * W)
        cy = int((box[0][1] + box[1][1]) / 2 * H)
        print("  OK: At MONSTER_SEARCH_BASE")
        print("  level_input: norm=%s  center=(%d,%d)" % (box, cx, cy))

        # Click level_input
        if self.dry_run:
            print("  DRY RUN: Would click (%d,%d)" % (cx, cy))
        else:
            print("  Clicking (%d,%d)..." % (cx, cy))
            self.adapter.click(cx, cy)
            time.sleep(0.8)

            screenshot = self.capture()
            state2, score2, msb2, _, _ = detect_and_log(screenshot, "after_click")
            if not save_verified(screenshot, "diag_02_after_click"):
                print("=== TEST 8 RESULT: FAIL ===")
                return False
        print()

        # ============================================================
        # STEP B: ADB DELETE existing digits
        # ============================================================
        print("STEP B: ADB DELETE (KEYCODE_DEL=67)")
        if self.dry_run:
            print("  DRY RUN: Would send 3x KEYCODE_DEL")
        else:
            # DEL #1
            print("  DEL #1:")
            rc = self._adb_key(67)
            if rc != 0:
                print("  FAIL: ADB DEL #1 failed (rc=%d)" % rc)
                print("=== TEST 8 RESULT: FAIL ===")
                return False
            time.sleep(0.3)
            screenshot = self.capture()
            detect_and_log(screenshot, "after_del_1")
            if not save_verified(screenshot, "diag_03_after_del_1"):
                print("=== TEST 8 RESULT: FAIL ===")
                return False

            # DEL #2
            print("  DEL #2:")
            rc = self._adb_key(67)
            if rc != 0:
                print("  FAIL: ADB DEL #2 failed (rc=%d)" % rc)
                print("=== TEST 8 RESULT: FAIL ===")
                return False
            time.sleep(0.3)
            screenshot = self.capture()
            detect_and_log(screenshot, "after_del_2")
            if not save_verified(screenshot, "diag_04_after_del_2"):
                print("=== TEST 8 RESULT: FAIL ===")
                return False

            # DEL #3 (safety)
            print("  DEL #3 (safety):")
            rc = self._adb_key(67)
            if rc != 0:
                print("  FAIL: ADB DEL #3 failed (rc=%d)" % rc)
                print("=== TEST 8 RESULT: FAIL ===")
                return False
            time.sleep(0.3)
            screenshot = self.capture()
            detect_and_log(screenshot, "after_del_3")
            if not save_verified(screenshot, "diag_05_after_del_3"):
                print("=== TEST 8 RESULT: FAIL ===")
                return False
        print()

        # ============================================================
        # STEP C: ADB INPUT TEXT
        # ============================================================
        print("STEP C: ADB input text %d" % self.level)
        if self.dry_run:
            print("  DRY RUN: Would input text '%d'" % self.level)
        else:
            rc = self._adb_text(str(self.level))
            if rc != 0:
                print("  FAIL: ADB input text failed (rc=%d)" % rc)
                print("=== TEST 8 RESULT: FAIL ===")
                return False
            time.sleep(0.3)
            screenshot = self.capture()
            detect_and_log(screenshot, "after_text")
            if not save_verified(screenshot, "diag_06_after_text"):
                print("=== TEST 8 RESULT: FAIL ===")
                return False
            print("  -> Human expected: field shows '%d'" % self.level)
        print()

        # ============================================================
        # STEP D: ADB ENTER
        # ============================================================
        print("STEP D: ADB ENTER (KEYCODE_ENTER=66)")
        if self.dry_run:
            print("  DRY RUN: Would send KEYCODE_ENTER")
        else:
            rc = self._adb_key(66)
            if rc != 0:
                print("  FAIL: ADB ENTER failed (rc=%d)" % rc)
                print("=== TEST 8 RESULT: FAIL ===")
                return False
            time.sleep(0.8)
            screenshot = self.capture()
            state5, score5, msb5, _, _ = detect_and_log(screenshot, "after_enter")
            if not save_verified(screenshot, "diag_07_after_enter"):
                print("=== TEST 8 RESULT: FAIL ===")
                return False
        print()

        # ============================================================
        # DIAGNOSTIC REPORT
        # ============================================================
        print("=" * 60)
        print("=== TEST 8 REPORT ===")
        print("=" * 60)
        print()
        print("ADB MECHANISM:")
        print("  ADB executable: C:\\Users\\chitu\\lssbot_5\\platform-tools\\adb.exe")
        print("  Target device: emulator-5554")
        print()
        print("COMMANDS EXECUTED:")
        print("  KEYCODE_DEL  = 67  (delete/backspace)")
        print("  KEYCODE_ENTER = 66 (enter)")
        print("  input text %d" % self.level)
        print()
        if not self.dry_run:
            print("STEP RESULTS:")
            print("  Before click:  %s (MSB=%.4f)" % (state.value, msb))
            print("  After click:   %s (MSB=%.4f)" % (state2.value, msb2))
            print("  After DEL #1:  see diag_03")
            print("  After DEL #2:  see diag_04")
            print("  After DEL #3:  see diag_05")
            print("  After text:    see diag_06")
            print("  After ENTER:   %s (MSB=%.4f)" % (state5.value, msb5))
        print()
        print("SCREENSHOTS (human review required):")
        print("  %s/diag_01_before_click.png" % DIAG_DIR)
        print("  %s/diag_02_after_click.png" % DIAG_DIR)
        print("  %s/diag_03_after_del_1.png" % DIAG_DIR)
        print("  %s/diag_04_after_del_2.png" % DIAG_DIR)
        print("  %s/diag_05_after_del_3.png" % DIAG_DIR)
        print("  %s/diag_06_after_text.png" % DIAG_DIR)
        print("  %s/diag_07_after_enter.png" % DIAG_DIR)
        print()

        print("=== TEST 8 RESULT: REVIEW_REQUIRED ===")
        print("Visual confirmation needed:")
        print("  diag_03-05: did DEL remove digits?")
        print("  diag_06: field shows exactly '%d'?" % self.level)
        print("  diag_07: level committed as '%d'?" % self.level)
        return None  # None = REVIEW_REQUIRED

    # ================================================================
    # TEST 9: Long-Press Level Input Diagnostic
    # ================================================================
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
        elif test_num == 6:
            return self.test_level_controls_diagnostic()
        elif test_num == 7:
            return self.test_level_input_keyboard_diagnostic()
        elif test_num == 8:
            return self.test_level_input_adb_diagnostic()
        elif test_num == 9:
            return self.test_level_longpress_diagnostic()
        else:
            print("ERROR: Unknown test %d" % test_num)
            return False


def main():
    # Ensure LDPLAYER_CONSOLE env var is set for adapter ldconsole resolution
    if not os.environ.get("LDPLAYER_CONSOLE"):
        candidate = r"D:\LDPlayer\LDPlayer9\ldconsole.exe"
        if os.path.isfile(candidate):
            os.environ["LDPLAYER_CONSOLE"] = candidate

    parser = argparse.ArgumentParser(
        description="Monster Live Transitions Test (Slice 1)"
    )
    parser.add_argument("--test", type=int, required=True, choices=[1, 2, 3, 4, 5, 6, 7, 8, 9],
                        help="Test number to run (1-9)")
    parser.add_argument("--level", type=int, default=None,
                        help="Monster level for tests 2, 4, 6, 7, 8, and 9")
    parser.add_argument("--dry-run", action="store_true",
                        help="Print coordinate mapping without sending input")
    args = parser.parse_args()

    if args.level is None and args.test in (2, 4, 6, 7, 8, 9):
        print("ERROR: --level argument is required for tests 2, 4, 6, 7, 8, and 9")
        sys.exit(1)

    tester = MonsterLiveTester(dry_run=args.dry_run, level=args.level)
    tester.connect()

    result = tester.run_test(args.test)

    print()
    print("=" * 60)
    if result is True:
        print("TEST %d: PASS" % args.test)
        exit_code = 0
    elif result is None:
        print("TEST %d: REVIEW_REQUIRED" % args.test)
        exit_code = 2
    else:
        print("TEST %d: FAIL" % args.test)
        exit_code = 1
    print("=" * 60)

    sys.exit(exit_code)


if __name__ == "__main__":
    main()
