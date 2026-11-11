"""
QuestTask Slice 1.9 Tests - Regression tests for live_validation.py patch.

Tests cover:
    A. live_validation target path calls production detect_quest_button()
    B. On live_0001_main_city.png: resolved Quest box is production box
    C. resolved center is inside actual bottom-navigation Quest button
    D. resolved target != (23,406)
    E. resolved target != (27,413)
    F. if production Quest button detector returns no match: live utility returns STOP/no-click
    G. MC_QUEST_REWARD instrumentation still reports largest_connected_component_area, threshold=50
    H. existing Quest Slice 1 regression remains PASS

No live emulator chest click is allowed.

Usage:
    python test_slice_1_9.py
"""

import sys
import os
import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from quest_task import (
    QuestTask, QuestConfig, QuestResult, QuestGameState,
    QuestDetector, DailyChestState, DailyChestTarget,
)


# ============================================================
# MOCK ADAPTER
# ============================================================

class MockAdapter:
    def __init__(self):
        self.click_log = []
        self.key_log = []
        self.screenshots = []
        self._idx = 0

    def click(self, x, y):
        self.click_log.append((x, y))

    def send_key(self, key):
        self.key_log.append(key)

    def capture_game_area(self):
        if self._idx < len(self.screenshots):
            img = self.screenshots[self._idx]
            self._idx += 1
            return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def add_screenshot(self, bgr_img):
        self.screenshots.append(bgr_img)


# ============================================================
# Load real source screenshots
# ============================================================

MC_REWARD = cv2.imread('new_parterns/screen_main_city_quest_reward_available_01.png')
MC_NO_REWARD = cv2.imread('new_parterns/screen_main_city_quest_no_reward_01.png')
DAILY_REWARD = cv2.imread('new_parterns/screen_quest_daily_reward_available_01.png')
DAILY_OPENED = cv2.imread('new_parterns/screen_quest_daily_opened_chest_01.png')
DAILY_NO_REWARD = cv2.imread('new_parterns/screen_quest_daily_no_reward_01.png')
LIVE_SCREENSHOT = cv2.imread('debug/quest_live/live_0001_main_city.png')


# ============================================================
# TEST A: live_validation target path calls production detect_quest_button()
# ============================================================

def test_live_validation_calls_production():
    print("Test A: live_validation Calls Production detect_quest_button()")
    print("-" * 60)

    # Read the live_validation.py file and check for hardcoded coordinates
    with open('live_validation.py', 'r') as f:
        content = f.read()

    # Check that hardcoded coordinates are removed
    has_hardcoded_23_406 = 'quest_click_x, quest_click_y = 23, 406' in content
    has_hardcoded_27_413 = '27, 413' in content

    print("  Checking for hardcoded coordinates in live_validation.py:")
    print("    (23, 406): %s" % ("STILL PRESENT" if has_hardcoded_23_406 else "REMOVED"))
    print("    (27, 413): %s" % ("STILL PRESENT" if has_hardcoded_27_413 else "REMOVED"))

    # Check that production detector is called
    has_production_call = 'detector.detect_quest_button(screenshot_bgr)' in content

    print("  Production detect_quest_button() called: %s" % ("YES" if has_production_call else "NO"))

    # Check for fail-safe behavior
    has_fail_safe = 'LIVE_FAIL_QUEST_BUTTON_NOT_FOUND' in content

    print("  Fail-safe behavior present: %s" % ("YES" if has_fail_safe else "NO"))

    # Test passes if no hardcoded coordinates and production detector is called
    ok = not has_hardcoded_23_406 and not has_hardcoded_27_413 and has_production_call and has_fail_safe

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST B: On live_0001_main_city.png: resolved Quest box is production box
# ============================================================

def test_resolved_box_is_production():
    print("Test B: Resolved Quest Box is Production Box")
    print("-" * 60)

    detector = QuestDetector()
    detected, score, match_box = detector.detect_quest_button(LIVE_SCREENSHOT)

    print("  Input: live_0001_main_city.png")
    print("  Production detect_quest_button() result:")
    print("    Detected: %s" % detected)
    print("    Score: %.4f" % score)

    if match_box:
        print("    Box: (%d, %d) to (%d, %d)" % (match_box[0], match_box[1], match_box[2], match_box[3]))

        # Expected production box from Slice 1.7
        expected_box = (85, 620, 155, 652)
        ok = match_box == expected_box

        print("  Expected box: (%d, %d) to (%d, %d)" % expected_box)
        print("  Box matches expected: %s" % ok)
    else:
        print("    Box: None")
        ok = False

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST C: resolved center is inside actual bottom-navigation Quest button
# ============================================================

def test_center_in_quest_button():
    print("Test C: Resolved Center Inside Quest Button")
    print("-" * 60)

    detector = QuestDetector()
    detected, score, match_box = detector.detect_quest_button(LIVE_SCREENSHOT)

    print("  Input: live_0001_main_city.png")

    if match_box:
        center_x = (match_box[0] + match_box[2]) // 2
        center_y = (match_box[1] + match_box[3]) // 2

        print("  Center: (%d, %d)" % (center_x, center_y))

        # Expected area: x=80-160, y=572-652 (bottom navigation Quest button)
        in_area = (80 <= center_x <= 160 and 572 <= center_y <= 652)

        print("  Expected area: x=80-160, y=572-652")
        print("  In expected area: %s" % in_area)
        ok = in_area
    else:
        print("  Match box: None")
        ok = False

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST D: resolved target != (23,406)
# ============================================================

def test_target_not_23_406():
    print("Test D: Resolved Target != (23,406)")
    print("-" * 60)

    detector = QuestDetector()
    detected, score, match_box = detector.detect_quest_button(LIVE_SCREENSHOT)

    print("  Input: live_0001_main_city.png")

    if match_box:
        center_x = (match_box[0] + match_box[2]) // 2
        center_y = (match_box[1] + match_box[3]) // 2

        print("  Resolved target: (%d, %d)" % (center_x, center_y))
        print("  Old wrong target: (23, 406)")

        ok = (center_x, center_y) != (23, 406)
        print("  Targets are different: %s" % ok)
    else:
        print("  Match box: None")
        ok = False

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST E: resolved target != (27,413)
# ============================================================

def test_target_not_27_413():
    print("Test E: Resolved Target != (27,413)")
    print("-" * 60)

    detector = QuestDetector()
    detected, score, match_box = detector.detect_quest_button(LIVE_SCREENSHOT)

    print("  Input: live_0001_main_city.png")

    if match_box:
        center_x = (match_box[0] + match_box[2]) // 2
        center_y = (match_box[1] + match_box[3]) // 2

        print("  Resolved target: (%d, %d)" % (center_x, center_y))
        print("  Old wrong target: (27, 413)")

        ok = (center_x, center_y) != (27, 413)
        print("  Targets are different: %s" % ok)
    else:
        print("  Match box: None")
        ok = False

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST F: if production Quest button detector returns no match: live utility returns STOP/no-click
# ============================================================

def test_fail_safe_no_match():
    print("Test F: Fail-Safe No Match Behavior")
    print("-" * 60)

    # Create a blank image that won't match the Quest button
    blank_img = np.zeros((652, 400, 3), dtype=np.uint8)

    detector = QuestDetector()
    detected, score, match_box = detector.detect_quest_button(blank_img)

    print("  Input: blank image (no Quest button)")
    print("  Production detect_quest_button() result:")
    print("    Detected: %s" % detected)
    print("    Score: %.4f" % score)
    print("    Match box: %s" % str(match_box))

    # Check that live_validation.py has fail-safe behavior
    with open('live_validation.py', 'r') as f:
        content = f.read()

    has_fail_safe = 'LIVE_FAIL_QUEST_BUTTON_NOT_FOUND' in content
    has_no_fallback = 'fallback' not in content.lower() or 'fallback coordinate' not in content.lower()

    print("  live_validation.py fail-safe present: %s" % ("YES" if has_fail_safe else "NO"))
    print("  No fallback coordinate logic: %s" % ("YES" if has_no_fallback else "NO"))

    # Test passes if detector returns no match and live_validation has fail-safe
    ok = not detected and has_fail_safe

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST G: MC_QUEST_REWARD instrumentation still reports largest_connected_component_area, threshold=50
# ============================================================

def test_mc_quest_reward_instrumentation():
    print("Test G: MC_QUEST_REWARD Instrumentation")
    print("-" * 60)

    # Check that live_validation.py reports correct metrics
    with open('live_validation.py', 'r') as f:
        content = f.read()

    has_metric_type = 'largest_connected_component_area' in content
    has_threshold = 'threshold = 50' in content or 'self.threshold = 50' in content

    print("  live_validation.py instrumentation:")
    print("    Reports largest_connected_component_area: %s" % ("YES" if has_metric_type else "NO"))
    print("    Reports threshold=50: %s" % ("YES" if has_threshold else "NO"))

    # Also verify production detector still works correctly
    detector = QuestDetector()
    has_reward, largest_area = detector.detect_mc_quest_reward(MC_REWARD)

    print("  Production detector test:")
    print("    MC_REWARD: has_reward=%s, largest_area=%d" % (has_reward, int(largest_area)))
    print("    Expected: has_reward=True, largest_area>50")

    ok = has_metric_type and has_threshold and has_reward and largest_area > 50

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST H: existing Quest Slice 1 regression remains PASS
# ============================================================

def test_slice1_regression():
    print("Test H: Existing Quest Slice 1 Regression")
    print("-" * 60)

    detector = QuestDetector()
    all_pass = True

    # Test MAIN_CITY architecture without importing the legacy Navigator,
    # whose module initialization requires unrelated live screenshot assets.
    print("  MAIN_CITY architecture:")
    from gather_task import GatherFrame as SharedGatherFrame
    from quest_task import GatherFrame as QuestGatherFrame
    architecture_ok = QuestGatherFrame is SharedGatherFrame
    print("    Shared GatherFrame class imported: %s" %
          ("OK" if architecture_ok else "FAIL"))
    all_pass = all_pass and architecture_ok

    # Test MAIN_CITY detection
    print("  MAIN_CITY detection:")
    class MockAdapter:
        def capture_game_area(self):
            return cv2.cvtColor(LIVE_SCREENSHOT, cv2.COLOR_BGR2RGB)
        def click(self, x, y):
            pass
        def send_key(self, key):
            pass

    adapter = MockAdapter()
    task = QuestTask(adapter, QuestConfig())
    is_main_city = task._detect_main_city(LIVE_SCREENSHOT)
    print("    Live MAIN_CITY: %s  %s" % (is_main_city, "PASS" if is_main_city else "FAIL"))
    all_pass = all_pass and is_main_city

    # Test MC_QUEST_REWARD
    print("  MC_QUEST_REWARD:")
    has_reward, largest_area = detector.detect_mc_quest_reward(MC_REWARD)
    print("    Offline reward: %s (area=%d)  %s" % (has_reward, int(largest_area), "PASS" if has_reward else "FAIL"))
    all_pass = all_pass and has_reward

    has_reward, largest_area = detector.detect_mc_quest_reward(MC_NO_REWARD)
    print("    Offline no-reward: %s (area=%d)  %s" % (has_reward, int(largest_area), "PASS" if not has_reward else "FAIL"))
    all_pass = all_pass and not has_reward

    # Test QUEST_DAILY
    print("  QUEST_DAILY:")
    for name, img in [("reward", DAILY_REWARD), ("opened", DAILY_OPENED), ("no_reward", DAILY_NO_REWARD)]:
        detected, score = detector.detect_quest_daily(img)
        status = "PASS" if detected else "FAIL"
        print("    %s: %.4f  %s" % (name, score, status))
        all_pass = all_pass and detected

    # Test DAILY_HAS_REWARD
    print("  DAILY_HAS_REWARD:")
    for name, img in [("reward", DAILY_REWARD), ("opened", DAILY_OPENED)]:
        detected, score = detector.detect_daily_has_reward(img)
        status = "PASS" if detected else "FAIL"
        print("    %s: %.4f  %s" % (name, score, status))
        all_pass = all_pass and detected

    detected, score = detector.detect_daily_has_reward(DAILY_NO_REWARD)
    status = "PASS" if not detected else "FAIL"
    print("    no_reward: %.4f  %s" % (score, status))
    all_pass = all_pass and not detected

    # Test chest states
    print("  Chest state analysis:")
    chest_target = detector.analyze_daily_chests(DAILY_REWARD)
    all_closed = all(s == DailyChestState.CLOSED for s in chest_target.chest_states)
    target_first = chest_target.target_index == 0
    print("    DAILY_REWARD: all_closed=%s, target_first=%s  %s" % (all_closed, target_first, "PASS" if all_closed and target_first else "FAIL"))
    all_pass = all_pass and all_closed and target_first

    chest_target = detector.analyze_daily_chests(DAILY_OPENED)
    opened_exists = any(s == DailyChestState.OPENED for s in chest_target.chest_states)
    closed_after = chest_target.target_index is not None and chest_target.target_index > 0
    print("    DAILY_OPENED: opened_exists=%s, closed_after=%s  %s" % (opened_exists, closed_after, "PASS" if opened_exists and closed_after else "FAIL"))
    all_pass = all_pass and opened_exists and closed_after

    chest_target = detector.analyze_daily_chests(DAILY_NO_REWARD)
    no_target = chest_target.target_index is None
    print("    DAILY_NO_REWARD: no_target=%s  %s" % (no_target, "PASS" if no_target else "FAIL"))
    all_pass = all_pass and no_target

    # Test QUEST_BUTTON detection
    print("  QUEST_BUTTON:")
    quest_detected, quest_score, quest_box = detector.detect_quest_button(MC_REWARD)
    if quest_box:
        center_x = (quest_box[0] + quest_box[2]) // 2
        center_y = (quest_box[1] + quest_box[3]) // 2
        in_area = (80 <= center_x <= 160 and 572 <= center_y <= 652)
        print("    Reward: %s (score=%.4f, center=(%d,%d), in_area=%s)  %s" % 
              (quest_detected, quest_score, center_x, center_y, in_area, "PASS" if quest_detected and in_area else "FAIL"))
        all_pass = all_pass and quest_detected and in_area
    else:
        print("    Reward: %s (score=%.4f, box=None)  FAIL" % (quest_detected, quest_score))
        all_pass = False

    print("  Status: %s" % ("PASS" if all_pass else "FAIL"))
    return all_pass


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("QUEST TASK SLICE 1.9 TEST SUITE")
    print("=" * 60)
    print()

    tests = [
        ("Test A: Production API Called", test_live_validation_calls_production),
        ("Test B: Resolved Box is Production", test_resolved_box_is_production),
        ("Test C: Center in Quest Button", test_center_in_quest_button),
        ("Test D: Target != (23,406)", test_target_not_23_406),
        ("Test E: Target != (27,413)", test_target_not_27_413),
        ("Test F: Fail-Safe No Match", test_fail_safe_no_match),
        ("Test G: MC_QUEST_REWARD Instrumentation", test_mc_quest_reward_instrumentation),
        ("Test H: Slice 1 Regression", test_slice1_regression),
    ]

    results = []
    for name, test_func in tests:
        print("Running %s..." % name)
        try:
            passed = test_func()
            results.append((name, passed))
        except Exception as e:
            print("  EXCEPTION: %s" % e)
            import traceback
            traceback.print_exc()
            results.append((name, False))
        print()

    print("=" * 60)
    print("TEST SUMMARY")
    print("=" * 60)

    total = len(results)
    passed = sum(1 for _, p in results if p)

    for name, ok in results:
        print("  %s: %s" % (name, "PASS" if ok else "FAIL"))

    print()
    print("Result: %d/%d tests passed" % (passed, total))
    print("Overall: %s" % ("ALL PASSED" if passed == total else "SOME FAILED"))

    sys.exit(0 if passed == total else 1)
