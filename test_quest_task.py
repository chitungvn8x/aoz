"""
QuestTask Tests - Automated tests for QuestTask Slice 1.1 + Slice 1.2.

Tests cover:
    Slice 1.2 (MC_QUEST_REWARD fix):
        A. Reward available -> QUEST_HAS_REWARD = True
        B. No reward -> QUEST_HAS_REWARD = False
        C. Business gate: reward -> Quest action, no reward -> NO_QUEST_REWARD_AVAILABLE
    Slice 1.1 regression:
        D. Existing QuestTask automated suite (QUEST_DAILY, DAILY_HAS_REWARD, etc.)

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


# ============================================================
# TEST A: MAIN_CITY reward available (Slice 1.2)
# ============================================================

def test_main_city_reward_available():
    print("Test A: MAIN_CITY Reward Available")
    print("-" * 60)

    detector = QuestDetector()
    has_reward, blue_bright = detector.detect_mc_quest_reward(MC_REWARD)
    print("  mc_reward blue_bright: %.0f" % blue_bright)
    print("  QUEST_HAS_REWARD: %s" % has_reward)
    print("  Status: %s" % ("PASS" if has_reward else "FAIL"))
    return has_reward


# ============================================================
# TEST B: MAIN_CITY no reward (Slice 1.2)
# ============================================================

def test_main_city_no_reward():
    print("Test B: MAIN_CITY No Reward")
    print("-" * 60)

    detector = QuestDetector()
    has_reward, blue_bright = detector.detect_mc_quest_reward(MC_NO_REWARD)
    print("  mc_no_reward blue_bright: %.0f" % blue_bright)
    print("  QUEST_HAS_REWARD: %s" % has_reward)
    result = not has_reward
    print("  Status: %s" % ("PASS" if result else "FAIL"))
    return result


# ============================================================
# TEST C: Business gate (Slice 1.2)
# ============================================================

def test_business_gate():
    print("Test C: Business Gate")
    print("-" * 60)

    detector = QuestDetector()

    # Reward screenshot: Quest action may be selected
    has_reward_r, _ = detector.detect_mc_quest_reward(MC_REWARD)
    quest_action_r = has_reward_r
    print("  Reward screenshot:")
    print("    QUEST_HAS_REWARD: %s" % has_reward_r)
    print("    Quest action selected: %s" % quest_action_r)

    # No-reward screenshot: NO_QUEST_REWARD_AVAILABLE
    has_reward_n, _ = detector.detect_mc_quest_reward(MC_NO_REWARD)
    quest_action_n = has_reward_n
    result_n = "NO_QUEST_REWARD_AVAILABLE" if not has_reward_n else "QUEST_HAS_REWARD"
    print("  No-reward screenshot:")
    print("    QUEST_HAS_REWARD: %s" % has_reward_n)
    print("    Quest action selected: %s" % quest_action_n)
    print("    Result: %s" % result_n)

    ok = (quest_action_r and not quest_action_n and result_n == "NO_QUEST_REWARD_AVAILABLE")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 3: Daily reward, zero opened chest
# ============================================================

def test_daily_reward_zero_opened():
    print("Test 3: Daily Reward, Zero Opened Chest")
    print("-" * 60)

    detector = QuestDetector()

    quest_daily, q_score = detector.detect_quest_daily(DAILY_REWARD)
    has_reward, r_score = detector.detect_daily_has_reward(DAILY_REWARD)
    print("  QUEST_DAILY: %s (score=%.4f)" % (quest_daily, q_score))
    print("  DAILY_HAS_REWARD: %s (score=%.4f)" % (has_reward, r_score))

    chest_target = detector.analyze_daily_chests(DAILY_REWARD)
    print("  chest_states: %s" % [s.value for s in chest_target.chest_states])
    print("  target_index: %s" % chest_target.target_index)

    all_closed = all(s == DailyChestState.CLOSED for s in chest_target.chest_states)
    target_first = chest_target.target_index == 0
    ok = quest_daily and has_reward and all_closed and target_first
    print("  all_closed: %s" % all_closed)
    print("  target_first: %s" % target_first)
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 4: Daily reward, opened prefix exists
# ============================================================

def test_daily_reward_opened_prefix():
    print("Test 4: Daily Reward, Opened Prefix")
    print("-" * 60)

    detector = QuestDetector()

    quest_daily, q_score = detector.detect_quest_daily(DAILY_OPENED)
    has_reward, r_score = detector.detect_daily_has_reward(DAILY_OPENED)
    print("  QUEST_DAILY: %s (score=%.4f)" % (quest_daily, q_score))
    print("  DAILY_HAS_REWARD: %s (score=%.4f)" % (has_reward, r_score))

    chest_target = detector.analyze_daily_chests(DAILY_OPENED)
    print("  chest_states: %s" % [s.value for s in chest_target.chest_states])
    print("  target_index: %s" % chest_target.target_index)
    print("  target_pos: (%s, %s)" % (chest_target.target_x, chest_target.target_y))

    opened_exists = any(s == DailyChestState.OPENED for s in chest_target.chest_states)
    closed_after = chest_target.target_index is not None and chest_target.target_index > 0
    ok = quest_daily and has_reward and opened_exists and closed_after

    if opened_exists:
        opened_indices = [i for i, s in enumerate(chest_target.chest_states)
                          if s == DailyChestState.OPENED]
        opened_end = max(opened_indices) + 1
        print("  opened_indices: %s" % opened_indices)
        print("  opened_end: %d" % opened_end)
        if opened_end < len(chest_target.chest_states):
            expected = opened_end
            print("  expected_target: %d" % expected)
            ok = ok and chest_target.target_index == expected

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 5: Daily no reward
# ============================================================

def test_daily_no_reward():
    print("Test 5: Daily No Reward")
    print("-" * 60)

    detector = QuestDetector()

    quest_daily, q_score = detector.detect_quest_daily(DAILY_NO_REWARD)
    has_reward, r_score = detector.detect_daily_has_reward(DAILY_NO_REWARD)
    print("  QUEST_DAILY: %s (score=%.4f)" % (quest_daily, q_score))
    print("  DAILY_HAS_REWARD: %s (score=%.4f)" % (has_reward, r_score))

    chest_target = detector.analyze_daily_chests(DAILY_NO_REWARD)
    print("  target_index: %s" % chest_target.target_index)

    ok = quest_daily and not has_reward and chest_target.target_index is None
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 6: Real opened/closed cross-validation
# ============================================================

def test_chest_cross_validation():
    print("Test 6: Chest Template Cross-Validation")
    print("-" * 60)

    detector = QuestDetector()
    all_ok = True

    # 30pts: CLOSED in reward, OPENED in opened_chest
    crop_closed_30 = DAILY_REWARD[95:160, 30:85]
    crop_opened_30 = DAILY_OPENED[95:160, 30:85]

    cs_closed, cs_score = detector.frames["daily_chest_closed_small"].detect_crop(crop_closed_30)
    cs_opened, cs_open_score = detector.frames["daily_chest_closed_small"].detect_crop(crop_opened_30)
    print("  Closed template vs reward(30pts):  %.4f  %s" % (cs_score, "PASS" if cs_closed else "FAIL"))
    print("  Closed template vs opened(30pts):  %.4f  %s" % (cs_open_score, "PASS" if not cs_opened else "FAIL"))
    all_ok = all_ok and cs_closed and not cs_opened

    os_closed, os_score = detector.frames["daily_chest_opened_small"].detect_crop(crop_closed_30)
    os_opened, os_open_score = detector.frames["daily_chest_opened_small"].detect_crop(crop_opened_30)
    print("  Opened template vs reward(30pts):  %.4f  %s" % (os_score, "PASS" if not os_closed else "FAIL"))
    print("  Opened template vs opened(30pts):  %.4f  %s" % (os_open_score, "PASS" if os_opened else "FAIL"))
    all_ok = all_ok and not os_closed and os_opened

    # 360pts: CLOSED in reward
    crop_closed_360 = DAILY_REWARD[85:160, 330:395]
    cs360_closed, cs360_score = detector.frames["daily_chest_closed_large"].detect_crop(crop_closed_360)
    print("  Large closed template vs reward(360pts): %.4f  %s" % (cs360_score, "PASS" if cs360_closed else "FAIL"))
    all_ok = all_ok and cs360_closed

    print("  Status: %s" % ("PASS" if all_ok else "FAIL"))
    return all_ok


# ============================================================
# TEST: QUEST_DAILY on all Daily screenshots
# ============================================================

def test_quest_daily_all():
    print("Test: QUEST_DAILY on all Daily screenshots")
    print("-" * 60)

    detector = QuestDetector()
    all_pass = True
    for name, img in [("reward", DAILY_REWARD), ("opened", DAILY_OPENED), ("no_reward", DAILY_NO_REWARD)]:
        detected, score = detector.detect_quest_daily(img)
        status = "PASS" if detected else "FAIL"
        print("  %s: %.4f  %s" % (name, score, status))
        all_pass = all_pass and detected

    for name, img in [("mc_reward", MC_REWARD), ("mc_no_reward", MC_NO_REWARD)]:
        detected, score = detector.detect_quest_daily(img)
        status = "PASS" if not detected else "FAIL"
        print("  %s: %.4f  %s" % (name, score, status))
        all_pass = all_pass and not detected

    print("  Status: %s" % ("PASS" if all_pass else "FAIL"))
    return all_pass


# ============================================================
# TEST: DAILY_HAS_REWARD positive/negative
# ============================================================

def test_daily_has_reward():
    print("Test: DAILY_HAS_REWARD positive/negative")
    print("-" * 60)

    detector = QuestDetector()
    all_pass = True

    for name, img in [("reward", DAILY_REWARD), ("opened", DAILY_OPENED)]:
        detected, score = detector.detect_daily_has_reward(img)
        status = "PASS" if detected else "FAIL"
        print("  %s: %.4f  %s" % (name, score, status))
        all_pass = all_pass and detected

    detected, score = detector.detect_daily_has_reward(DAILY_NO_REWARD)
    status = "PASS" if not detected else "FAIL"
    print("  no_reward: %.4f  %s" % (score, status))
    all_pass = all_pass and not detected

    print("  Status: %s" % ("PASS" if all_pass else "FAIL"))
    return all_pass


# ============================================================
# TEST: Enums distinct
# ============================================================

def test_enums():
    print("Test: Enum Distinctness")
    print("-" * 60)

    r_vals = [r.value for r in QuestResult]
    r_ok = len(r_vals) == len(set(r_vals))
    c_vals = [s.value for s in DailyChestState]
    c_ok = len(c_vals) == len(set(c_vals))
    print("  QuestResult: %s  %s" % (r_ok, "PASS" if r_ok else "FAIL"))
    print("  DailyChestState: %s  %s" % (c_ok, "PASS" if c_ok else "FAIL"))
    return r_ok and c_ok


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("QUEST TASK TEST SUITE (Slice 1.1 + Slice 1.2)")
    print("=" * 60)
    print()

    tests = [
        ("Test A: MC Reward Available (1.2)", test_main_city_reward_available),
        ("Test B: MC No Reward (1.2)", test_main_city_no_reward),
        ("Test C: Business Gate (1.2)", test_business_gate),
        ("Test D: Daily Reward Zero Opened (1.1)", test_daily_reward_zero_opened),
        ("Test D: Daily Reward Opened Prefix (1.1)", test_daily_reward_opened_prefix),
        ("Test D: Daily No Reward (1.1)", test_daily_no_reward),
        ("Test D: Chest Cross-Validation (1.1)", test_chest_cross_validation),
        ("Test D: QUEST_DAILY All (1.1)", test_quest_daily_all),
        ("Test D: DAILY_HAS_REWARD (1.1)", test_daily_has_reward),
        ("Test D: Enums Distinct (1.1)", test_enums),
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
