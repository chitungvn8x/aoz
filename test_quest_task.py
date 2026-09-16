"""
QuestTask Tests - Automated tests for QuestTask Slice 1.1 + Slice 1.2 + Slice 1.5.

Tests cover:
    Slice 1.5 (MAIN_CITY architecture + MC_QUEST_REWARD robustness):
        A. MAIN_CITY architecture verification
        B. Live MAIN_CITY detection
        C. Non-MAIN_CITY detection
        D. Offline reward detection
        E. Offline no-reward detection
        F. Live reward detection
        G. Business gate reward
        H. Business gate no reward
        I. Full existing Quest Slice 1 regression

No live emulator chest click is allowed.

Usage:
    python test_quest_task.py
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
# TEST A: MAIN_CITY architecture verification
# ============================================================

def test_main_city_architecture():
    print("Test A: MAIN_CITY Architecture Verification")
    print("-" * 60)

    # Verify QuestTask uses shared Frame class from aooutils.Navigator
    try:
        from aooutils.Navigator import Frame
        print("  Shared Frame class imported: OK")
    except ImportError:
        print("  Shared Frame class imported: FAIL")
        return False

    # Verify QuestTask has _main_city_frame attribute
    class MockAdapter:
        def capture_game_area(self):
            return np.zeros((652, 400, 3), dtype=np.uint8)
        def click(self, x, y):
            pass
        def send_key(self, key):
            pass

    adapter = MockAdapter()
    task = QuestTask(adapter, QuestConfig())

    if hasattr(task, '_main_city_frame'):
        print("  QuestTask._main_city_frame exists: OK")
        frame = task._main_city_frame
        print("  Frame type: %s" % type(frame).__name__)
        print("  Frame name: %s" % frame.name)
        print("  Uses map_menu landmark: %s" % (frame.ref_box is not None))
        return True
    else:
        print("  QuestTask._main_city_frame exists: FAIL")
        return False


# ============================================================
# TEST B: Live MAIN_CITY detection
# ============================================================

def test_main_city_live():
    print("Test B: Live MAIN_CITY Detection")
    print("-" * 60)

    class MockAdapter:
        def capture_game_area(self):
            return cv2.cvtColor(LIVE_SCREENSHOT, cv2.COLOR_BGR2RGB)
        def click(self, x, y):
            pass
        def send_key(self, key):
            pass

    adapter = MockAdapter()
    task = QuestTask(adapter, QuestConfig())

    result = task._detect_main_city(LIVE_SCREENSHOT)
    print("  Live screenshot: _detect_main_city() = %s" % result)
    print("  Expected: True")
    print("  Status: %s" % ("PASS" if result else "FAIL"))
    return result


# ============================================================
# TEST C: Non-MAIN_CITY detection
# ============================================================

def test_main_city_negative():
    print("Test C: Non-MAIN_CITY Detection")
    print("-" * 60)

    class MockAdapter:
        def capture_game_area(self):
            return np.zeros((652, 400, 3), dtype=np.uint8)
        def click(self, x, y):
            pass
        def send_key(self, key):
            pass

    adapter = MockAdapter()
    task = QuestTask(adapter, QuestConfig())

    # Use a black screenshot (not MAIN_CITY)
    black = np.zeros((652, 400, 3), dtype=np.uint8)
    result = task._detect_main_city(black)
    print("  Black screenshot: _detect_main_city() = %s" % result)
    print("  Expected: False")
    print("  Status: %s" % ("PASS" if not result else "FAIL"))
    return not result


# ============================================================
# TEST D: Offline reward detection
# ============================================================

def test_mc_quest_reward_offline_reward():
    print("Test D: Offline Reward Detection")
    print("-" * 60)

    detector = QuestDetector()
    has_reward, largest_area = detector.detect_mc_quest_reward(MC_REWARD)

    print("  Offline reward screenshot:")
    print("    Largest component area: %d pixels" % int(largest_area))
    print("    Threshold: 50 pixels")
    print("    QUEST_HAS_REWARD: %s" % has_reward)
    print("    Expected: True")
    print("  Status: %s" % ("PASS" if has_reward else "FAIL"))
    return has_reward


# ============================================================
# TEST E: Offline no-reward detection
# ============================================================

def test_mc_quest_reward_offline_no_reward():
    print("Test E: Offline No-Reward Detection")
    print("-" * 60)

    detector = QuestDetector()
    has_reward, largest_area = detector.detect_mc_quest_reward(MC_NO_REWARD)

    print("  Offline no-reward screenshot:")
    print("    Largest component area: %d pixels" % int(largest_area))
    print("    Threshold: 50 pixels")
    print("    QUEST_HAS_REWARD: %s" % has_reward)
    print("    Expected: False")
    print("  Status: %s" % ("PASS" if not has_reward else "FAIL"))
    return not has_reward


# ============================================================
# TEST F: Live reward detection
# ============================================================

def test_mc_quest_reward_live():
    print("Test F: Live Reward Detection")
    print("-" * 60)

    detector = QuestDetector()
    has_reward, largest_area = detector.detect_mc_quest_reward(LIVE_SCREENSHOT)

    print("  Live screenshot:")
    print("    Largest component area: %d pixels" % int(largest_area))
    print("    Threshold: 50 pixels")
    print("    QUEST_HAS_REWARD: %s" % has_reward)
    print("    Expected: True")
    print("  Status: %s" % ("PASS" if has_reward else "FAIL"))
    return has_reward


# ============================================================
# TEST G: Business gate reward
# ============================================================

def test_business_gate_reward():
    print("Test G: Business Gate Reward")
    print("-" * 60)

    # Use live screenshot for MAIN_CITY detection (offline screenshots have different brightness)
    class MockAdapter:
        def capture_game_area(self):
            return cv2.cvtColor(LIVE_SCREENSHOT, cv2.COLOR_BGR2RGB)
        def click(self, x, y):
            pass
        def send_key(self, key):
            pass

    adapter = MockAdapter()
    task = QuestTask(adapter, QuestConfig())

    # Test MAIN_CITY detection
    is_main_city = task._detect_main_city(LIVE_SCREENSHOT)
    print("  MAIN_CITY detected: %s" % is_main_city)

    # Test MC_QUEST_REWARD detection
    detector = QuestDetector()
    has_reward, largest_area = detector.detect_mc_quest_reward(LIVE_SCREENSHOT)
    print("  QUEST_HAS_REWARD: %s (largest_area: %d)" % (has_reward, int(largest_area)))

    # Business gate result
    if is_main_city and has_reward:
        result = "QUEST_HAS_REWARD"
    else:
        result = "NO_QUEST_REWARD_AVAILABLE"
    print("  Business gate result: %s" % result)
    print("  Expected: QUEST_HAS_REWARD")

    ok = is_main_city and has_reward and result == "QUEST_HAS_REWARD"
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST H: Business gate no reward
# ============================================================

def test_business_gate_no_reward():
    print("Test H: Business Gate No Reward")
    print("-" * 60)

    # Use live screenshot for MAIN_CITY detection, but no-reward for MC_QUEST_REWARD
    class MockAdapter:
        def capture_game_area(self):
            return cv2.cvtColor(LIVE_SCREENSHOT, cv2.COLOR_BGR2RGB)
        def click(self, x, y):
            pass
        def send_key(self, key):
            pass

    adapter = MockAdapter()
    task = QuestTask(adapter, QuestConfig())

    # Test MAIN_CITY detection
    is_main_city = task._detect_main_city(LIVE_SCREENSHOT)
    print("  MAIN_CITY detected: %s" % is_main_city)

    # Test MC_QUEST_REWARD detection on no-reward screenshot
    detector = QuestDetector()
    has_reward, largest_area = detector.detect_mc_quest_reward(MC_NO_REWARD)
    print("  QUEST_HAS_REWARD: %s (largest_area: %d)" % (has_reward, int(largest_area)))

    # Business gate result
    if is_main_city and has_reward:
        result = "QUEST_HAS_REWARD"
    else:
        result = "NO_QUEST_REWARD_AVAILABLE"
    print("  Business gate result: %s" % result)
    print("  Expected: NO_QUEST_REWARD_AVAILABLE")

    ok = is_main_city and not has_reward and result == "NO_QUEST_REWARD_AVAILABLE"
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST I: Full existing Quest Slice 1 regression
# ============================================================

def test_full_regression():
    print("Test I: Full Existing Quest Slice 1 Regression")
    print("-" * 60)

    detector = QuestDetector()
    all_pass = True

    # Test QUEST_DAILY on all Daily screenshots
    print("  QUEST_DAILY detection:")
    for name, img in [("reward", DAILY_REWARD), ("opened", DAILY_OPENED), ("no_reward", DAILY_NO_REWARD)]:
        detected, score = detector.detect_quest_daily(img)
        status = "PASS" if detected else "FAIL"
        print("    %s: %.4f  %s" % (name, score, status))
        all_pass = all_pass and detected

    # Test QUEST_DAILY on MC screenshots (should be False)
    for name, img in [("mc_reward", MC_REWARD), ("mc_no_reward", MC_NO_REWARD)]:
        detected, score = detector.detect_quest_daily(img)
        status = "PASS" if not detected else "FAIL"
        print("    %s: %.4f  %s" % (name, score, status))
        all_pass = all_pass and not detected

    # Test DAILY_HAS_REWARD
    print("  DAILY_HAS_REWARD detection:")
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
    print("    DAILY_REWARD: all_closed=%s, target_first=%s" % (all_closed, target_first))
    all_pass = all_pass and all_closed and target_first

    chest_target = detector.analyze_daily_chests(DAILY_OPENED)
    opened_exists = any(s == DailyChestState.OPENED for s in chest_target.chest_states)
    closed_after = chest_target.target_index is not None and chest_target.target_index > 0
    print("    DAILY_OPENED: opened_exists=%s, closed_after=%s" % (opened_exists, closed_after))
    all_pass = all_pass and opened_exists and closed_after

    chest_target = detector.analyze_daily_chests(DAILY_NO_REWARD)
    no_target = chest_target.target_index is None
    print("    DAILY_NO_REWARD: no_target=%s" % no_target)
    all_pass = all_pass and no_target

    # Test chest cross-validation
    print("  Chest template cross-validation:")
    crop_closed_30 = DAILY_REWARD[95:160, 30:85]
    crop_opened_30 = DAILY_OPENED[95:160, 30:85]

    cs_closed, cs_score = detector.frames["daily_chest_closed_small"].detect_crop(crop_closed_30)
    cs_opened, cs_open_score = detector.frames["daily_chest_closed_small"].detect_crop(crop_opened_30)
    print("    Closed template vs reward(30pts): %.4f  %s" % (cs_score, "PASS" if cs_closed else "FAIL"))
    print("    Closed template vs opened(30pts): %.4f  %s" % (cs_open_score, "PASS" if not cs_opened else "FAIL"))
    all_pass = all_pass and cs_closed and not cs_opened

    os_closed, os_score = detector.frames["daily_chest_opened_small"].detect_crop(crop_closed_30)
    os_opened, os_open_score = detector.frames["daily_chest_opened_small"].detect_crop(crop_opened_30)
    print("    Opened template vs reward(30pts): %.4f  %s" % (os_score, "PASS" if not os_closed else "FAIL"))
    print("    Opened template vs opened(30pts): %.4f  %s" % (os_open_score, "PASS" if os_opened else "FAIL"))
    all_pass = all_pass and not os_closed and os_opened

    # Test enums
    print("  Enum distinctness:")
    r_vals = [r.value for r in QuestResult]
    r_ok = len(r_vals) == len(set(r_vals))
    c_vals = [s.value for s in DailyChestState]
    c_ok = len(c_vals) == len(set(c_vals))
    print("    QuestResult: %s  %s" % (r_ok, "PASS" if r_ok else "FAIL"))
    print("    DailyChestState: %s  %s" % (c_ok, "PASS" if c_ok else "FAIL"))
    all_pass = all_pass and r_ok and c_ok

    print("  Status: %s" % ("PASS" if all_pass else "FAIL"))
    return all_pass


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("QUEST TASK TEST SUITE (Slice 1.1 + Slice 1.2 + Slice 1.5)")
    print("=" * 60)
    print()

    tests = [
        ("Test A: MAIN_CITY Architecture", test_main_city_architecture),
        ("Test B: Live MAIN_CITY", test_main_city_live),
        ("Test C: Non-MAIN_CITY", test_main_city_negative),
        ("Test D: Offline Reward", test_mc_quest_reward_offline_reward),
        ("Test E: Offline No-Reward", test_mc_quest_reward_offline_no_reward),
        ("Test F: Live Reward", test_mc_quest_reward_live),
        ("Test G: Business Gate Reward", test_business_gate_reward),
        ("Test H: Business Gate No Reward", test_business_gate_no_reward),
        ("Test I: Full Regression", test_full_regression),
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
