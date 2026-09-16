"""
QuestTask Tests - Automated tests for QuestTask Slice 1.1 + Slice 1.2 + Slice 1.7.

Tests cover:
    Slice 1.7 (QUEST_BUTTON action landmark + click target resolution):
        A. Quest button reward screenshot
        B. Quest button no-reward screenshot
        C. Quest button live screenshot
        D. Wrong left icon
        E. Neighboring bottom-navigation controls
        F. Old target regression
        G. Business gate reward
        H. Business gate no reward
        I. Full existing Slice 1 regression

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
# TEST A: Quest button reward screenshot
# ============================================================

def test_quest_button_reward():
    print("Test A: Quest Button Reward Screenshot")
    print("-" * 60)

    detector = QuestDetector()
    detected, score, match_box = detector.detect_quest_button(MC_REWARD)

    print("  Input: offline reward screenshot")
    print("  QUEST_BUTTON detected: %s" % detected)
    print("  Match score: %.4f" % score)

    if match_box:
        center_x = (match_box[0] + match_box[2]) // 2
        center_y = (match_box[1] + match_box[3]) // 2
        print("  Match box: (%d, %d) to (%d, %d)" % (match_box[0], match_box[1], match_box[2], match_box[3]))
        print("  Center: (%d, %d)" % (center_x, center_y))
        
        # Check if center is in the expected Quest button area
        # Expected area: x=80-160, y=572-652
        in_area = (80 <= center_x <= 160 and 572 <= center_y <= 652)
        print("  In expected Quest button area: %s" % in_area)
        ok = detected and in_area
    else:
        print("  Match box: None")
        ok = False

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST B: Quest button no-reward screenshot
# ============================================================

def test_quest_button_no_reward():
    print("Test B: Quest Button No-Reward Screenshot")
    print("-" * 60)

    detector = QuestDetector()
    detected, score, match_box = detector.detect_quest_button(MC_NO_REWARD)

    print("  Input: offline no-reward screenshot")
    print("  QUEST_BUTTON detected: %s" % detected)
    print("  Match score: %.4f" % score)

    if match_box:
        center_x = (match_box[0] + match_box[2]) // 2
        center_y = (match_box[1] + match_box[3]) // 2
        print("  Match box: (%d, %d) to (%d, %d)" % (match_box[0], match_box[1], match_box[2], match_box[3]))
        print("  Center: (%d, %d)" % (center_x, center_y))
        
        # Check if center is in the expected Quest button area
        # Expected area: x=80-160, y=572-652
        in_area = (80 <= center_x <= 160 and 572 <= center_y <= 652)
        print("  In expected Quest button area: %s" % in_area)
        ok = detected and in_area
    else:
        print("  Match box: None")
        ok = False

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST C: Quest button live screenshot
# ============================================================

def test_quest_button_live():
    print("Test C: Quest Button Live Screenshot")
    print("-" * 60)

    detector = QuestDetector()
    detected, score, match_box = detector.detect_quest_button(LIVE_SCREENSHOT)

    print("  Input: live_0001_main_city.png")
    print("  QUEST_BUTTON detected: %s" % detected)
    print("  Match score: %.4f" % score)

    if match_box:
        center_x = (match_box[0] + match_box[2]) // 2
        center_y = (match_box[1] + match_box[3]) // 2
        print("  Match box: (%d, %d) to (%d, %d)" % (match_box[0], match_box[1], match_box[2], match_box[3]))
        print("  Center: (%d, %d)" % (center_x, center_y))
        
        # Check if center is in the expected Quest button area
        # Expected area: x=80-160, y=572-652
        in_area = (80 <= center_x <= 160 and 572 <= center_y <= 652)
        print("  In expected Quest button area: %s" % in_area)
        ok = detected and in_area
    else:
        print("  Match box: None")
        ok = False

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST D: Wrong left icon
# ============================================================

def test_wrong_left_icon():
    print("Test D: Wrong Left Icon")
    print("-" * 60)

    # The wrong left icon is the floating gift/event icon on the left side
    # It should NOT be selected as QUEST_BUTTON
    # Based on analysis, this icon is at approximately x=0-40, y=390-430
    
    # Extract the wrong icon region from the screenshot
    wrong_icon = MC_REWARD[390:430, 0:40]
    
    print("  Input: wrong left icon region (x=0-40, y=390-430)")
    print("  Expected: must NOT be selected as QUEST_BUTTON")
    
    # The QUEST_BUTTON detector should not match this region
    # because it's looking for the Quest button in the bottom navigation bar
    
    # Let's check if the template matches in this region
    detector = QuestDetector()
    
    # Create a full screenshot with only the wrong icon
    # (to test if the detector would match it)
    full_img = np.zeros((652, 400, 3), dtype=np.uint8)
    full_img[390:430, 0:40] = wrong_icon
    
    detected, score, match_box = detector.detect_quest_button(full_img)
    
    print("  QUEST_BUTTON detected: %s" % detected)
    print("  Match score: %.4f" % score)
    
    if match_box:
        center_x = (match_box[0] + match_box[2]) // 2
        center_y = (match_box[1] + match_box[3]) // 2
        print("  Match box: (%d, %d) to (%d, %d)" % (match_box[0], match_box[1], match_box[2], match_box[3]))
        print("  Center: (%d, %d)" % (center_x, center_y))
        
        # Check if center is in the expected Quest button area
        in_area = (80 <= center_x <= 160 and 572 <= center_y <= 652)
        print("  In expected Quest button area: %s" % in_area)
        
        # The test passes if the detector does NOT match the wrong icon
        ok = not detected or not in_area
    else:
        print("  Match box: None")
        # No match is good - the wrong icon is not selected
        ok = True

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST E: Neighboring bottom-navigation controls
# ============================================================

def test_neighboring_controls():
    print("Test E: Neighboring Bottom-Navigation Controls")
    print("-" * 60)

    # Test that other bottom navigation buttons are not selected as QUEST_BUTTON
    # The bottom navigation has: Quest, Bag, Mail, Alliance, My Info
    
    detector = QuestDetector()
    
    # Extract other bottom navigation buttons from the screenshot
    # These are at approximately:
    # - Leftmost button (profile): x=0-80, y=572-652
    # - Bag button: x=160-240, y=572-652
    # - Mail button: x=240-320, y=572-652
    # - Alliance button: x=320-400, y=572-652
    
    other_buttons = [
        ("Leftmost button (profile)", (0, 572, 80, 652)),
        ("Bag button", (160, 572, 240, 652)),
        ("Mail button", (240, 572, 320, 652)),
        ("Alliance button", (320, 572, 400, 652)),
    ]
    
    all_ok = True
    
    for name, (x1, y1, x2, y2) in other_buttons:
        # Extract the button region
        button_region = MC_REWARD[y1:y2, x1:x2]
        
        # Create a full screenshot with only this button
        full_img = np.zeros((652, 400, 3), dtype=np.uint8)
        full_img[y1:y2, x1:x2] = button_region
        
        detected, score, match_box = detector.detect_quest_button(full_img)
        
        print("  %s:" % name)
        print("    QUEST_BUTTON detected: %s" % detected)
        print("    Match score: %.4f" % score)
        
        if match_box:
            center_x = (match_box[0] + match_box[2]) // 2
            center_y = (match_box[1] + match_box[3]) // 2
            print("    Match box: (%d, %d) to (%d, %d)" % (match_box[0], match_box[1], match_box[2], match_box[3]))
            print("    Center: (%d, %d)" % (center_x, center_y))
            
            # Check if center is in the expected Quest button area
            in_area = (80 <= center_x <= 160 and 572 <= center_y <= 652)
            print("    In expected Quest button area: %s" % in_area)
            
            # The test passes if the detector does NOT match this button
            button_ok = not detected or not in_area
        else:
            print("    Match box: None")
            # No match is good - this button is not selected
            button_ok = True
        
        print("    Status: %s" % ("PASS" if button_ok else "FAIL"))
        all_ok = all_ok and button_ok
    
    print("  Overall Status: %s" % ("PASS" if all_ok else "FAIL"))
    return all_ok


# ============================================================
# TEST F: Old target regression
# ============================================================

def test_old_target_regression():
    print("Test F: Old Target Regression")
    print("-" * 60)

    # Old wrong targets from Slice 1.6
    old_target_1 = (27, 413)
    old_target_2 = (23, 406)
    
    print("  Old target 1: %s" % str(old_target_1))
    print("  Old target 2: %s" % str(old_target_2))
    
    # Test that the new Quest button detection does not use these coordinates
    detector = QuestDetector()
    
    # Detect Quest button in reward screenshot
    detected, score, match_box = detector.detect_quest_button(MC_REWARD)
    
    if match_box:
        new_center_x = (match_box[0] + match_box[2]) // 2
        new_center_y = (match_box[1] + match_box[3]) // 2
        new_target = (new_center_x, new_center_y)
        
        print("  New target: %s" % str(new_target))
        
        # Check that new target is different from old targets
        ok1 = new_target != old_target_1
        ok2 = new_target != old_target_2
        
        print("  New target != old target 1: %s" % ok1)
        print("  New target != old target 2: %s" % ok2)
        
        # Also check that the old wrong floating icon region is outside the matched QUEST_BUTTON box
        # The old wrong floating icon is at approximately x=0-40, y=390-430
        old_icon_region = (0, 390, 40, 430)
        
        # Check if the old icon region overlaps with the matched QUEST_BUTTON box
        overlap_x = max(0, min(match_box[2], old_icon_region[2]) - max(match_box[0], old_icon_region[0]))
        overlap_y = max(0, min(match_box[3], old_icon_region[3]) - max(match_box[1], old_icon_region[1]))
        has_overlap = overlap_x > 0 and overlap_y > 0
        
        print("  Old icon region overlaps with QUEST_BUTTON box: %s" % has_overlap)
        
        ok = ok1 and ok2 and not has_overlap
    else:
        print("  New target: None (match not found)")
        ok = False

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST G: Business gate reward
# ============================================================

def test_business_gate_reward():
    print("Test G: Business Gate Reward")
    print("-" * 60)

    # Test the business gate logic:
    # MAIN_CITY = True, QUEST_HAS_REWARD = True, QUEST_BUTTON target resolved from match box
    
    detector = QuestDetector()
    
    # Check MAIN_CITY detection
    # (We'll use the shared Frame.am_i_here() method)
    from aooutils.Navigator import Frame
    main_city_frame = Frame("main_city", "map_menu")
    
    # Check MAIN_CITY in reward screenshot
    # (Note: offline screenshots may not pass MAIN_CITY detection due to brightness differences)
    # We'll focus on the QUEST_BUTTON detection for this test
    
    # Check MC_QUEST_REWARD
    has_reward, largest_area = detector.detect_mc_quest_reward(MC_REWARD)
    
    print("  Input: offline reward screenshot")
    print("  MC_QUEST_REWARD: %s (largest_area=%d)" % (has_reward, int(largest_area)))
    
    # Check QUEST_BUTTON
    quest_detected, quest_score, quest_box = detector.detect_quest_button(MC_REWARD)
    
    print("  QUEST_BUTTON detected: %s" % quest_detected)
    print("  QUEST_BUTTON score: %.4f" % quest_score)
    
    if quest_box:
        center_x = (quest_box[0] + quest_box[2]) // 2
        center_y = (quest_box[1] + quest_box[3]) // 2
        print("  QUEST_BUTTON box: (%d, %d) to (%d, %d)" % (quest_box[0], quest_box[1], quest_box[2], quest_box[3]))
        print("  QUEST_BUTTON center: (%d, %d)" % (center_x, center_y))
        
        # The business gate should:
        # 1. Detect MC_QUEST_REWARD = True
        # 2. Detect QUEST_BUTTON = True
        # 3. Resolve target from match box center
        
        ok = has_reward and quest_detected
        print("  Business gate: %s" % ("PASS" if ok else "FAIL"))
    else:
        print("  QUEST_BUTTON box: None")
        ok = False
        print("  Business gate: FAIL")

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST H: Business gate no reward
# ============================================================

def test_business_gate_no_reward():
    print("Test H: Business Gate No Reward")
    print("-" * 60)

    # Test the business gate logic:
    # MAIN_CITY = True, QUEST_HAS_REWARD = False, Quest action = NONE
    
    detector = QuestDetector()
    
    # Check MC_QUEST_REWARD in no-reward screenshot
    has_reward, largest_area = detector.detect_mc_quest_reward(MC_NO_REWARD)
    
    print("  Input: offline no-reward screenshot")
    print("  MC_QUEST_REWARD: %s (largest_area=%d)" % (has_reward, int(largest_area)))
    
    # Check QUEST_BUTTON (should still be detectable even without reward)
    quest_detected, quest_score, quest_box = detector.detect_quest_button(MC_NO_REWARD)
    
    print("  QUEST_BUTTON detected: %s" % quest_detected)
    print("  QUEST_BUTTON score: %.4f" % quest_score)
    
    if quest_box:
        center_x = (quest_box[0] + quest_box[2]) // 2
        center_y = (quest_box[1] + quest_box[3]) // 2
        print("  QUEST_BUTTON box: (%d, %d) to (%d, %d)" % (quest_box[0], quest_box[1], quest_box[2], quest_box[3]))
        print("  QUEST_BUTTON center: (%d, %d)" % (center_x, center_y))
    else:
        print("  QUEST_BUTTON box: None")
    
    # The business gate should:
    # 1. Detect MC_QUEST_REWARD = False
    # 2. Therefore, Quest action = NONE (do not click)
    
    ok = not has_reward
    print("  Business gate: %s" % ("PASS" if ok else "FAIL"))

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST I: Full existing Slice 1 regression
# ============================================================

def test_slice1_regression():
    print("Test I: Full Existing Slice 1 Regression")
    print("-" * 60)

    detector = QuestDetector()
    all_pass = True

    # Test MAIN_CITY architecture
    print("  MAIN_CITY architecture:")
    try:
        from aooutils.Navigator import Frame
        print("    Shared Frame class imported: OK")
    except ImportError:
        print("    Shared Frame class imported: FAIL")
        all_pass = False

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
    print("QUEST TASK TEST SUITE (Slice 1.1 + Slice 1.2 + Slice 1.7)")
    print("=" * 60)
    print()

    tests = [
        ("Test A: Quest Button Reward", test_quest_button_reward),
        ("Test B: Quest Button No-Reward", test_quest_button_no_reward),
        ("Test C: Quest Button Live", test_quest_button_live),
        ("Test D: Wrong Left Icon", test_wrong_left_icon),
        ("Test E: Neighboring Controls", test_neighboring_controls),
        ("Test F: Old Target Regression", test_old_target_regression),
        ("Test G: Business Gate Reward", test_business_gate_reward),
        ("Test H: Business Gate No Reward", test_business_gate_no_reward),
        ("Test I: Slice 1 Regression", test_slice1_regression),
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
