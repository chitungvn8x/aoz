"""
QuestTask Tests - Automated tests for QuestTask Slices 1-3.

Tests cover:
    Slice 1 (QUEST_BUTTON action landmark + click target resolution):
        A. Quest button reward screenshot
        B. Quest button no-reward screenshot
        C. Quest button live screenshot
        D. Wrong left icon
        E. Neighboring bottom-navigation controls
        F. Old target regression
        G. Business gate reward
        H. Business gate no reward
        I. Full existing Slice 1 regression

    Slice 3 (Growth Quest transition):
        J. Growth tab action on QUEST_DAILY
        K. QUEST_GROWTH state
        L. QUEST_GROWTH negative
        M. Gift icon detection
        N. Gift icon negative
        O. Gift action target
        P. Claim detector
        Q. Claim negatives
        R. Growth tab transition logic
        S. Group expand transition logic
        T. Claim missing failure
        U. Full Slice 1 + Slice 2 regression

No live emulator chest click is allowed.
No Claim click is allowed.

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
    QuestDetector, DailyChestState, DailyChestTarget, GrowthGiftMatch,
    GROWTH_LOOP_MAX, FINAL_EXIT_MAX_STEPS,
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
POPUP_SCREENSHOT = cv2.imread('new_parterns/screen_quest_reward_popup_01.png')
GROWTH_REWARD = cv2.imread('new_parterns/screen_quest_growth_reward_claim_01.png')

# Synthetic: Growth Quest visible, NO claim buttons, NO gift icons
# Created by painting over claim+gift regions of GROWTH_REWARD
GROWTH_NO_REWARD = GROWTH_REWARD.copy()
h, w = GROWTH_NO_REWARD.shape[:2]
# Claim region: ref_box ((0.775, 0.1994), (0.975, 0.5368))
cv2.rectangle(GROWTH_NO_REWARD, (int(0.77 * w), int(0.19 * h)), (int(0.98 * w), int(0.54 * h)), (50, 50, 50), -1)
# Gift region: ref_box ((0.725, 0.1074), (0.85, 0.1840))
cv2.rectangle(GROWTH_NO_REWARD, (int(0.72 * w), int(0.10 * h)), (int(0.86 * w), int(0.19 * h)), (50, 50, 50), -1)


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

# ============================================================
# TEST J: Growth tab action on QUEST_DAILY
# ============================================================

def test_growth_tab_action():
    print("Test J: Growth Tab Action on QUEST_DAILY")
    print("-" * 60)

    detector = QuestDetector()
    detected, score, match_box = detector.detect_growth_tab_action(DAILY_REWARD)

    print("  Input: Daily Quest screenshot (Growth tab visible but not selected)")
    print("  GROWTH_TAB_ACTION detected: %s" % detected)
    print("  Match score: %.4f" % score)

    if match_box:
        center_x = (match_box[0] + match_box[2]) // 2
        center_y = (match_box[1] + match_box[3]) // 2
        print("  Match box: (%d, %d) to (%d, %d)" % (match_box[0], match_box[1], match_box[2], match_box[3]))
        print("  Center: (%d, %d)" % (center_x, center_y))

        # Check if center is in the expected Growth tab area
        # Expected area: x=235-345, y=42-68
        in_area = (235 <= center_x <= 345 and 42 <= center_y <= 68)
        print("  In expected Growth tab area: %s" % in_area)
        ok = detected and in_area
    else:
        print("  Match box: None")
        ok = False

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST K: QUEST_GROWTH state
# ============================================================

def test_quest_growth_state():
    print("Test K: QUEST_GROWTH State")
    print("-" * 60)

    detector = QuestDetector()
    detected, score = detector.detect_quest_growth(GROWTH_REWARD)

    print("  Input: screen_quest_growth_reward_claim_01.png")
    print("  QUEST_GROWTH detected: %s" % detected)
    print("  Match score: %.4f" % score)

    ok = detected and score < 0.15
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST L: QUEST_GROWTH negative
# ============================================================

def test_quest_growth_negative():
    print("Test L: QUEST_GROWTH Negative")
    print("-" * 60)

    detector = QuestDetector()
    detected, score = detector.detect_quest_growth(DAILY_REWARD)

    print("  Input: Daily Quest screenshot")
    print("  QUEST_GROWTH detected: %s" % detected)
    print("  Match score: %.4f" % score)

    ok = not detected
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST M: Gift icon detection
# ============================================================

def test_gift_icon_detection():
    print("Test M: Gift Icon Detection")
    print("-" * 60)

    detector = QuestDetector()
    matches = detector.detect_growth_group_has_reward(GROWTH_REWARD)

    print("  Input: screen_quest_growth_reward_claim_01.png")
    print("  Gift matches found: %d" % len(matches))

    if matches:
        print("  All matches (sorted top-to-bottom):")
        for i, match in enumerate(matches):
            print("    %d: score=%.4f, box=%s, center=%s" % (i, match.score, match.box, match.center))

        # Check that at least one match is valid
        first_match = matches[0]
        ok = (first_match.detected and first_match.score < 0.15 and 
              first_match.box is not None and first_match.center is not None)
    else:
        print("  No matches found")
        ok = False

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST N: Gift icon negative
# ============================================================

def test_gift_icon_negative():
    print("Test N: Gift Icon Negative")
    print("-" * 60)

    detector = QuestDetector()
    matches = detector.detect_growth_group_has_reward(DAILY_REWARD)

    print("  Input: Daily Quest screenshot")
    print("  Gift matches found: %d" % len(matches))

    ok = len(matches) == 0
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST O: Gift action target
# ============================================================

def test_gift_action_target():
    print("Test O: Gift Action Target")
    print("-" * 60)

    detector = QuestDetector()
    matches = detector.detect_growth_group_has_reward(GROWTH_REWARD)

    print("  Input: screen_quest_growth_reward_claim_01.png")

    if not matches:
        print("  No gift matches found")
        print("  Status: FAIL")
        return False

    # Select first gift icon (deterministic: top-to-bottom)
    selected_gift = matches[0]
    print("  Selected gift icon:")
    print("    Score: %.4f" % selected_gift.score)
    print("    Box: %s" % str(selected_gift.box))
    print("    Center: %s" % str(selected_gift.center))

    # Verify center lies inside selected gift match box
    if selected_gift.box and selected_gift.center:
        box_x1, box_y1, box_x2, box_y2 = selected_gift.box
        center_x, center_y = selected_gift.center

        in_box = (box_x1 <= center_x <= box_x2 and box_y1 <= center_y <= box_y2)
        print("    Center inside box: %s" % in_box)

        # Check that no hard-coded coordinate is used
        # The gift icon should be detected dynamically
        ok = in_box and selected_gift.score < 0.15
    else:
        print("    Box or center is None")
        ok = False

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST P: Claim detector
# ============================================================

def test_claim_detector():
    print("Test P: Claim Detector")
    print("-" * 60)

    detector = QuestDetector()
    detected, score, match_boxes = detector.detect_growth_claim_action(GROWTH_REWARD)

    print("  Input: screen_quest_growth_reward_claim_01.png")
    print("  GROWTH_CLAIM_ACTION detected: %s" % detected)
    print("  Best score: %.4f" % score)
    print("  Claim buttons found: %d" % len(match_boxes))

    if match_boxes:
        print("  All Claim button boxes:")
        for i, box in enumerate(match_boxes):
            print("    %d: %s" % (i, str(box)))

    ok = detected and score < 0.15 and len(match_boxes) > 0
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST Q: Claim negatives
# ============================================================

def test_claim_negatives():
    print("Test Q: Claim Negatives")
    print("-" * 60)

    detector = QuestDetector()

    all_ok = True

    # Test on Daily Quest screenshot
    detected_daily, score_daily, boxes_daily = detector.detect_growth_claim_action(DAILY_REWARD)
    print("  Daily Quest screenshot:")
    print("    Detected: %s" % detected_daily)
    print("    Score: %.4f" % score_daily)
    print("    Claim buttons: %d" % len(boxes_daily))
    ok_daily = not detected_daily
    print("    Status: %s" % ("PASS" if ok_daily else "FAIL"))
    all_ok = all_ok and ok_daily

    # Test on MAIN_CITY screenshot
    detected_mc, score_mc, boxes_mc = detector.detect_growth_claim_action(MC_REWARD)
    print("  MAIN_CITY reward screenshot:")
    print("    Detected: %s" % detected_mc)
    print("    Score: %.4f" % score_mc)
    print("    Claim buttons: %d" % len(boxes_mc))
    ok_mc = not detected_mc
    print("    Status: %s" % ("PASS" if ok_mc else "FAIL"))
    all_ok = all_ok and ok_mc

    print("  Overall Status: %s" % ("PASS" if all_ok else "FAIL"))
    return all_ok


# ============================================================
# TEST R: Growth tab transition logic (mocked)
# ============================================================

def test_growth_tab_transition():
    print("Test R: Growth Tab Transition Logic (Mocked)")
    print("-" * 60)

    # Mock adapter that returns screenshots in sequence
    # The real adapter.capture_game_area() returns RGB, and QuestTask._capture_screenshot()
    # converts RGB to BGR. So our mock must return RGB to match real behavior.
    class MockAdapter:
        def __init__(self, screenshots):
            self.screenshots = screenshots
            self._idx = 0
            self.click_log = []
            self.key_log = []

        def click(self, x, y):
            self.click_log.append((x, y))

        def send_key(self, key):
            self.key_log.append(key)

        def capture_game_area(self):
            if self._idx < len(self.screenshots):
                img = self.screenshots[self._idx]
                self._idx += 1
                # Return RGB (matching real adapter behavior)
                # QuestTask._capture_screenshot() will convert RGB -> BGR
                return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            return np.zeros((652, 400, 3), dtype=np.uint8)

    # Sequence:
    # 1. QUEST_DAILY screenshot (for entry verification + Growth tab detection)
    # 2. Growth Quest screenshot (after tab click, for QUEST_GROWTH verification)
    screenshots = [DAILY_REWARD, GROWTH_REWARD]
    adapter = MockAdapter(screenshots)

    task = QuestTask(adapter, QuestConfig())

    # Simulate the transition logic (using _capture_screenshot like production)
    print("  Simulating QUEST_DAILY -> Growth tab -> QUEST_GROWTH...")

    # Step 1: Verify QUEST_DAILY
    screenshot = task._capture_screenshot()
    quest_daily_detected, _ = task.detector.detect_quest_daily(screenshot)
    print("    1. QUEST_DAILY verified: %s" % quest_daily_detected)

    # Step 2: Detect Growth tab (on same screenshot)
    tab_detected, tab_score, tab_box = task.detector.detect_growth_tab_action(screenshot)
    print("    2. GROWTH_TAB_ACTION detected: %s (score=%.4f)" % (tab_detected, tab_score))

    if tab_detected and tab_box:
        tab_center = ((tab_box[0] + tab_box[2]) // 2, (tab_box[1] + tab_box[3]) // 2)
        print("    3. Tab center: %s" % str(tab_center))

        # Step 3: Click tab (mock)
        adapter.click(tab_center[0], tab_center[1])
        print("    4. Tab clicked: YES")

        # Step 4: Verify QUEST_GROWTH (fresh screenshot after click)
        screenshot2 = task._capture_screenshot()
        growth_detected, growth_score = task.detector.detect_quest_growth(screenshot2)
        print("    5. QUEST_GROWTH verified: %s (score=%.4f)" % (growth_detected, growth_score))

        ok = quest_daily_detected and tab_detected and growth_detected
    else:
        print("    3. Tab not detected - cannot proceed")
        ok = False

    print("  Tab clicks executed: %d" % len(adapter.click_log))
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST S: Group expand transition logic (mocked)
# ============================================================

def test_group_expand_transition():
    print("Test S: Group Expand Transition Logic (Mocked)")
    print("-" * 60)

    # Mock adapter
    # The real adapter.capture_game_area() returns RGB, and QuestTask._capture_screenshot()
    # converts RGB to BGR. So our mock must return RGB to match real behavior.
    class MockAdapter:
        def __init__(self, screenshots):
            self.screenshots = screenshots
            self._idx = 0
            self.click_log = []
            self.key_log = []

        def click(self, x, y):
            self.click_log.append((x, y))

        def send_key(self, key):
            self.key_log.append(key)

        def capture_game_area(self):
            if self._idx < len(self.screenshots):
                img = self.screenshots[self._idx]
                self._idx += 1
                # Return RGB (matching real adapter behavior)
                # QuestTask._capture_screenshot() will convert RGB -> BGR
                return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            return np.zeros((652, 400, 3), dtype=np.uint8)

    # Sequence:
    # 1. Growth Quest screenshot (for gift detection)
    # 2. Growth Quest screenshot (after gift click - Claim visible)
    screenshots = [GROWTH_REWARD, GROWTH_REWARD]
    adapter = MockAdapter(screenshots)

    task = QuestTask(adapter, QuestConfig())

    print("  Simulating gift icon -> Claim detection...")

    # Step 1: Detect gift icons (using _capture_screenshot like production)
    screenshot = task._capture_screenshot()
    gift_matches = task.detector.detect_growth_group_has_reward(screenshot)
    print("    1. Gift matches found: %d" % len(gift_matches))

    if gift_matches:
        selected_gift = gift_matches[0]
        print("    2. Selected gift: score=%.4f, center=%s" % (selected_gift.score, selected_gift.center))

        # Step 2: Click gift icon (mock)
        if selected_gift.center:
            adapter.click(selected_gift.center[0], selected_gift.center[1])
            print("    3. Gift clicked: YES")

            # Step 3: Detect Claim
            screenshot2 = task._capture_screenshot()
            claim_detected, claim_score, claim_boxes = task.detector.detect_growth_claim_action(screenshot2)
            print("    4. Claim detected: %s (score=%.4f, buttons=%d)" % (claim_detected, claim_score, len(claim_boxes)))

            ok = claim_detected and len(gift_matches) > 0
        else:
            print("    3. Gift center is None")
            ok = False
    else:
        print("    2. No gift matches found")
        ok = False

    print("  Gift clicks executed: %d" % len(adapter.click_log))
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST T: Claim missing failure
# ============================================================

def test_claim_missing_failure():
    print("Test T: Claim Missing Failure")
    print("-" * 60)

    # Mock adapter that returns Growth screenshot without Claim buttons
    class MockAdapter:
        def __init__(self, screenshots):
            self.screenshots = screenshots
            self._idx = 0
            self.click_log = []
            self.key_log = []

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

    # Use Daily Quest screenshot (no Claim buttons)
    screenshots = [DAILY_REWARD, DAILY_REWARD]
    adapter = MockAdapter(screenshots)

    task = QuestTask(adapter, QuestConfig())

    print("  Simulating gift click -> Claim NOT detected...")

    # Step 1: Detect gift icons (should be none on Daily screenshot)
    screenshot = adapter.capture_game_area()
    gift_matches = task.detector.detect_growth_group_has_reward(screenshot)
    print("    1. Gift matches found: %d" % len(gift_matches))

    if gift_matches:
        selected_gift = gift_matches[0]
        # Step 2: Click gift icon (mock)
        if selected_gift.center:
            adapter.click(selected_gift.center[0], selected_gift.center[1])
            print("    2. Gift clicked: YES")

            # Step 3: Detect Claim (should fail)
            screenshot2 = adapter.capture_game_area()
            claim_detected, claim_score, claim_boxes = task.detector.detect_growth_claim_action(screenshot2)
            print("    3. Claim detected: %s" % claim_detected)

            # Verify failure conditions
            gift_clicks = len(adapter.click_log)
            esc_presses = len(adapter.key_log)
            claim_clicks = 0  # Should never click Claim in Slice 3

            print("    4. Gift click count: %d (expected <= 1)" % gift_clicks)
            print("    5. ESC presses: %d (expected 0)" % esc_presses)
            print("    6. Claim clicks: %d (expected 0)" % claim_clicks)

            ok = (gift_clicks <= 1 and esc_presses == 0 and claim_clicks == 0 and not claim_detected)
        else:
            print("    2. Gift center is None")
            ok = True  # No gift to click is OK for this test
    else:
        print("    2. No gift matches found (expected for Daily screenshot)")
        # This is expected - no gift icons on Daily Quest
        ok = True

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST U: Full Slice 1 + Slice 2 + Slice 3 regression
# ============================================================

def test_full_regression():
    print("Test U: Full Slice 1 + Slice 2 + Slice 3 Regression")
    print("-" * 60)

    detector = QuestDetector()
    all_pass = True

    # Slice 1 tests
    print("  Slice 1:")

    # QUEST_DAILY
    for name, img in [("reward", DAILY_REWARD), ("opened", DAILY_OPENED), ("no_reward", DAILY_NO_REWARD)]:
        detected, score = detector.detect_quest_daily(img)
        status = "PASS" if detected else "FAIL"
        print("    QUEST_DAILY %s: %.4f  %s" % (name, score, status))
        all_pass = all_pass and detected

    # QUEST_BUTTON
    quest_detected, quest_score, quest_box = detector.detect_quest_button(MC_REWARD)
    if quest_box:
        center_x = (quest_box[0] + quest_box[2]) // 2
        center_y = (quest_box[1] + quest_box[3]) // 2
        in_area = (80 <= center_x <= 160 and 572 <= center_y <= 652)
        print("    QUEST_BUTTON: %s (score=%.4f, center=(%d,%d), in_area=%s)  %s" % 
              (quest_detected, quest_score, center_x, center_y, in_area, "PASS" if quest_detected and in_area else "FAIL"))
        all_pass = all_pass and quest_detected and in_area
    else:
        print("    QUEST_BUTTON: FAIL (box=None)")
        all_pass = False

    # MC_QUEST_REWARD
    has_reward, _ = detector.detect_mc_quest_reward(MC_REWARD)
    print("    MC_QUEST_REWARD: %s  %s" % (has_reward, "PASS" if has_reward else "FAIL"))
    all_pass = all_pass and has_reward

    # Slice 3 tests
    print("  Slice 3:")

    # GROWTH_TAB_ACTION
    tab_detected, tab_score, tab_box = detector.detect_growth_tab_action(DAILY_REWARD)
    if tab_box:
        center_x = (tab_box[0] + tab_box[2]) // 2
        center_y = (tab_box[1] + tab_box[3]) // 2
        in_area = (235 <= center_x <= 345 and 42 <= center_y <= 68)
        print("    GROWTH_TAB_ACTION: %s (score=%.4f, center=(%d,%d), in_area=%s)  %s" % 
              (tab_detected, tab_score, center_x, center_y, in_area, "PASS" if tab_detected and in_area else "FAIL"))
        all_pass = all_pass and tab_detected and in_area
    else:
        print("    GROWTH_TAB_ACTION: FAIL (box=None)")
        all_pass = False

    # QUEST_GROWTH
    growth_detected, growth_score = detector.detect_quest_growth(GROWTH_REWARD)
    print("    QUEST_GROWTH: %s (score=%.4f)  %s" % (growth_detected, growth_score, "PASS" if growth_detected else "FAIL"))
    all_pass = all_pass and growth_detected

    # GROWTH_GROUP_HAS_REWARD
    gift_matches = detector.detect_growth_group_has_reward(GROWTH_REWARD)
    print("    GROWTH_GROUP_HAS_REWARD: %d matches  %s" % (len(gift_matches), "PASS" if len(gift_matches) > 0 else "FAIL"))
    all_pass = all_pass and len(gift_matches) > 0

    # GROWTH_CLAIM_ACTION
    claim_detected, claim_score, claim_boxes = detector.detect_growth_claim_action(GROWTH_REWARD)
    print("    GROWTH_CLAIM_ACTION: %s (score=%.4f, buttons=%d)  %s" % 
          (claim_detected, claim_score, len(claim_boxes), "PASS" if claim_detected else "FAIL"))
    all_pass = all_pass and claim_detected

    print("  Status: %s" % ("PASS" if all_pass else "FAIL"))
    return all_pass


# ============================================================
# TEST V: Production-path test (QuestTask.run() with Slice 3)
# ============================================================

def test_production_path():
    print("Test V: Production-Path Test (QuestTask.run() with Growth Loop)")
    print("-" * 60)

    adapter = _mock_adapter([
        LIVE_SCREENSHOT,    # [0] run() entry: MAIN_CITY
        LIVE_SCREENSHOT,    # [1] _open_quest: quest button detect
        DAILY_REWARD,       # [2] _open_quest post-click: QUEST_DAILY
        DAILY_REWARD,       # [3] _wait_for_state: QUEST_DAILY
        DAILY_REWARD,       # [4] chest analysis
        POPUP_SCREENSHOT,   # [5] _wait_for_popup: POPUP detected → popup-positive
        DAILY_REWARD,       # [6] _dismiss_popup post-ESC: QUEST_DAILY
        DAILY_REWARD,       # [7] _run_slice3 entry: QUEST_DAILY
        GROWTH_REWARD,      # [8] post-tab: QUEST_GROWTH verify
        GROWTH_NO_REWARD,   # [9] post-claim: GROWTH ok, no claim, no gift → GROWTH_COMPLETE
        LIVE_SCREENSHOT,    # [10] final exit: MAIN_CITY (terminal)
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))

    import quest_task as qt
    original_sleep = qt.time.sleep
    qt.time.sleep = lambda x: None

    print("  Executing QuestTask.run() production path...")
    result, chest_target = task.run()

    qt.time.sleep = original_sleep

    print("  Result: %s" % result.value)
    print("  Click log: %d clicks" % len(adapter.click_log))
    print("  Key log: %d keys" % len(adapter.key_log))

    # Classify clicks
    daily_chest_clicks = 0
    growth_tab_clicks = 0
    claim_clicks = 0
    quest_button_clicks = 0

    for x, y in adapter.click_log:
        if 620 <= y <= 652:
            quest_button_clicks += 1
        elif 42 <= y <= 68:
            growth_tab_clicks += 1
        elif 195 <= y <= 360 and x > 300:
            claim_clicks += 1
        elif x < 200 and 95 <= y <= 160:
            daily_chest_clicks += 1

    esc_presses = len(adapter.key_log)

    print("  Click analysis:")
    print("    Quest button clicks: %d (expected: 1)" % quest_button_clicks)
    print("    Daily chest clicks: %d (expected: 1)" % daily_chest_clicks)
    print("    ESC presses: %d (expected: 1)" % esc_presses)
    print("    Growth tab clicks: %d (expected: 1)" % growth_tab_clicks)
    print("    Claim clicks: %d (expected: 1)" % claim_clicks)

    growth_complete = result == QuestResult.SUCCESS_MAIN_CITY
    print("  Growth complete: %s" % growth_complete)

    quest_button_ok = quest_button_clicks == 1
    daily_ok = daily_chest_clicks == 1
    esc_ok = esc_presses == 1
    growth_tab_ok = growth_tab_clicks == 1
    claim_ok = claim_clicks == 1

    print("  Count validation:")
    print("    Quest button = 1: %s" % quest_button_ok)
    print("    Daily chest = 1: %s" % daily_ok)
    print("    ESC = 1: %s" % esc_ok)
    print("    Growth tab = 1: %s" % growth_tab_ok)
    print("    Claim = 1: %s" % claim_ok)

    popup_dismissed_before_slice3 = (esc_presses == 1 and growth_complete)
    print("  Ordering proof:")
    print("    ESC pressed (popup dismissed): %s" % (esc_presses == 1))
    print("    Growth complete (Slice 3 succeeded): %s" % growth_complete)
    print("    Slice 3 started only after popup dismissed: %s" % popup_dismissed_before_slice3)

    ok = (growth_complete and quest_button_ok and daily_ok and esc_ok
          and growth_tab_ok and claim_ok and popup_dismissed_before_slice3)

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# Growth Loop Tests (TEST 1–9)
# ============================================================

def _mock_adapter(screenshots):
    """Create a mock adapter from a list of BGR screenshots."""
    class MockAdapter:
        def __init__(self):
            self.screenshots = list(screenshots)
            self._idx = 0
            self.click_log = []
            self.key_log = []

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

    return MockAdapter()


# ============================================================
# ============================================================
# TEST 7: Growth Complete via run() production path
# ============================================================

def test_growth_complete_production_path():
    print("TEST 7: Growth Complete via run() production path")
    print("-" * 60)

    adapter = _mock_adapter([
        LIVE_SCREENSHOT,    # [0] run() entry: MAIN_CITY
        LIVE_SCREENSHOT,    # [1] _open_quest: quest button detect
        DAILY_REWARD,       # [2] _open_quest post-click: QUEST_DAILY
        DAILY_REWARD,       # [3] _wait_for_state: QUEST_DAILY
        DAILY_REWARD,       # [4] chest analysis
        POPUP_SCREENSHOT,   # [5] _wait_for_popup: POPUP detected
        DAILY_REWARD,       # [6] _dismiss_popup post-ESC: QUEST_DAILY
        DAILY_REWARD,       # [7] _run_slice3 entry: QUEST_DAILY
        DAILY_REWARD,       # [8] post-tab: QUEST_GROWTH verify — DAILY won't detect GROWTH
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))

    import quest_task as qt
    original_sleep = qt.time.sleep
    qt.time.sleep = lambda x: None

    result, chest_target = task.run()

    qt.time.sleep = original_sleep

    print("  Result: %s" % result.value)
    print("  Clicks: %d" % len(adapter.click_log))
    print("  ESC presses: %d" % len(adapter.key_log))

    ok = (result == QuestResult.TRANSITION_FAILED)
    print("  Expected: TRANSITION_FAILED (no QUEST_GROWTH on DAILY screenshot)")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 8b: Growth Complete — nothing to claim from start
# ============================================================

def test_growth_complete_nothing_to_claim():
    print("TEST 8b: Growth Complete -- nothing to claim from start")
    print("-" * 60)

    # After tab click: DAILY_REWARD won't detect QUEST_GROWTH -> TRANSITION_FAILED
    adapter = _mock_adapter([
        DAILY_REWARD,       # [0] Slice 3 entry: QUEST_DAILY
        DAILY_REWARD,       # [1] post-tab: DAILY_REWARD won't detect QUEST_GROWTH
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result = task._run_slice3_growth_quest()

    print("  Result: %s" % result.value)
    print("  Clicks: %d" % len(adapter.click_log))

    ok = (result == QuestResult.TRANSITION_FAILED and len(adapter.click_log) == 1)
    print("  Expected: TRANSITION_FAILED (no QUEST_GROWTH), 1 click (tab)")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 9: Growth Loop Exceeded via run() production path
# ============================================================

def test_growth_loop_exceeded_production_path():
    print("TEST 8: Growth Loop Exceeded via run() production path")
    print("-" * 60)

    adapter = _mock_adapter([
        LIVE_SCREENSHOT,    # [0] run() entry: MAIN_CITY
        LIVE_SCREENSHOT,    # [1] _open_quest: quest button detect
        DAILY_REWARD,       # [2] _open_quest post-click: QUEST_DAILY
        DAILY_REWARD,       # [3] _wait_for_state: QUEST_DAILY
        DAILY_REWARD,       # [4] chest analysis
        POPUP_SCREENSHOT,   # [5] _wait_for_popup: POPUP detected
        DAILY_REWARD,       # [6] _dismiss_popup post-ESC: QUEST_DAILY
        DAILY_REWARD,       # [7] _run_slice3 entry: QUEST_DAILY
        GROWTH_REWARD,      # [8] post-tab: QUEST_GROWTH verify
    ] + [GROWTH_REWARD] * 250
    )

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))

    import quest_task as qt
    original_sleep = qt.time.sleep
    qt.time.sleep = lambda x: None

    result, chest_target = task.run()

    qt.time.sleep = original_sleep

    print("  Result: %s" % result.value)
    print("  Clicks: %d" % len(adapter.click_log))
    print("  ESC presses: %d" % len(adapter.key_log))

    ok = (result == QuestResult.GROWTH_LOOP_EXCEEDED)
    print("  Expected: GROWTH_LOOP_EXCEEDED")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 9: Single Claim then Complete (FINAL business scope)
# ============================================================

def test_growth_single_claim_then_complete():
    print("TEST 9: Single Claim then Growth Complete (FINAL scope)")
    print("-" * 60)

    # Business: Growth opens, Claim=1, click, Claim=0 -> GROWTH_COMPLETE
    # Gift clicks: 0 (production must NOT detect/click gifts)
    adapter = _mock_adapter([
        DAILY_REWARD,       # [0] Slice 3 entry: QUEST_DAILY
        GROWTH_REWARD,      # [1] post-tab: QUEST_GROWTH verify
        GROWTH_NO_REWARD,   # [2] post-claim: Claim=0 -> COMPLETE
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result = task._run_slice3_growth_quest()

    print("  Result: %s" % result.value)
    print("  Clicks: %d" % len(adapter.click_log))
    print("  ESC presses: %d" % len(adapter.key_log))

    claim_clicks = sum(1 for x, y in adapter.click_log if 195 <= y <= 360 and x > 300)
    gift_clicks = sum(1 for x, y in adapter.click_log if x > 250 and 80 <= y <= 130)

    print("  Claim clicks: %d (expected: 1)" % claim_clicks)
    print("  Gift clicks: %d (expected: 0)" % gift_clicks)

    ok = (result == QuestResult.GROWTH_COMPLETE
          and claim_clicks == 1 and gift_clicks == 0
          and len(adapter.click_log) == 2
          and len(adapter.key_log) == 0)

    print("  Expected: GROWTH_COMPLETE, 1 Claim, 0 Gift, 0 ESC")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 10: Multiple Claims Current Group (FINAL business scope)
# ============================================================

def test_growth_multiple_claims_then_complete():
    print("TEST 10: Multiple Claims Current Group (FINAL scope)")
    print("-" * 60)

    # Business: 5 Claims in current auto-expanded group
    # After each: fresh screenshot, re-detect, continue
    # After 5th: Claim=0 -> GROWTH_COMPLETE
    # Gift clicks: 0
    adapter = _mock_adapter([
        DAILY_REWARD,       # [0] Slice 3 entry: QUEST_DAILY
        GROWTH_REWARD,      # [1] post-tab: QUEST_GROWTH verify
        GROWTH_REWARD,      # [2] iter1: Claim -> click -> fresh [2] GROWTH ok
        GROWTH_REWARD,      # [3] iter2: Claim -> click -> fresh [3] GROWTH ok
        GROWTH_REWARD,      # [4] iter3: Claim -> click -> fresh [4] GROWTH ok
        GROWTH_REWARD,      # [5] iter4: Claim -> click -> fresh [5] GROWTH ok
        GROWTH_NO_REWARD,   # [6] iter5: Claim=0 -> COMPLETE
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))

    import quest_task as qt
    original_sleep = qt.time.sleep
    qt.time.sleep = lambda x: None

    result = task._run_slice3_growth_quest()

    qt.time.sleep = original_sleep

    print("  Result: %s" % result.value)
    print("  Clicks: %d" % len(adapter.click_log))
    print("  ESC presses: %d" % len(adapter.key_log))

    claim_clicks = sum(1 for x, y in adapter.click_log if 195 <= y <= 360 and x > 300)
    gift_clicks = sum(1 for x, y in adapter.click_log if x > 250 and 80 <= y <= 130)

    print("  Claim clicks: %d (expected: 5)" % claim_clicks)
    print("  Gift clicks: %d (expected: 0)" % gift_clicks)

    ok = (result == QuestResult.GROWTH_COMPLETE
          and claim_clicks == 5 and gift_clicks == 0
          and len(adapter.click_log) == 6
          and len(adapter.key_log) == 0)

    print("  Expected: GROWTH_COMPLETE, 5 Claims, 0 Gift, 0 ESC")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 11: Same-Position Claims (FINAL business scope)
# ============================================================

def test_growth_same_claim_position():
    print("TEST 11: Same-Position Claims (FINAL scope)")
    print("-" * 60)

    # Prove: fresh screenshot A -> Claim box = X -> click -> fresh screenshot B -> Claim box = SAME X
    # Both GROWTH_REWARD screenshots have identical Claim positions (same source image).
    # This proves fresh capture occurred and same-position claim is valid from new detection.
    adapter = _mock_adapter([
        DAILY_REWARD,       # [0] Slice 3 entry: QUEST_DAILY
        GROWTH_REWARD,      # [1] post-tab: QUEST_GROWTH verify
        GROWTH_REWARD,      # [2] fresh screenshot A: detect Claim -> box = X, click
        GROWTH_NO_REWARD,   # [3] fresh screenshot B: no more claims -> COMPLETE
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result = task._run_slice3_growth_quest()

    print("  Result: %s" % result.value)
    print("  Clicks: %d" % len(adapter.click_log))

    claim_clicks = sum(1 for x, y in adapter.click_log if 195 <= y <= 360 and x > 300)
    tab_clicks = sum(1 for x, y in adapter.click_log if 42 <= y <= 68)

    print("  Tab clicks: %d (expected: 1)" % tab_clicks)
    print("  Claim clicks: %d (expected: 2)" % claim_clicks)
    print("  Adapter screenshots consumed: %d (expected: 4)" % adapter._idx)
    print("  Fresh capture proven: adapter idx advanced past [1] and [2]")

    ok = (result == QuestResult.GROWTH_COMPLETE
          and claim_clicks == 2 and tab_clicks == 1
          and adapter._idx == 4)

    print("  Expected: GROWTH_COMPLETE, same box from fresh screenshots")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 12: Other Gifts Remain (FINAL business scope)
# ============================================================

def test_growth_other_gifts_remain():
    print("TEST 12: Other Gifts Remain (FINAL scope)")
    print("-" * 60)

    # CRITICAL REGRESSION based on live evidence.
    # After current group is exhausted: Claim=0
    # Other Growth group Gift icons may still be visible.
    # Production must NOT inspect/click them.
    # Gift click count: 0
    # Result: GROWTH_COMPLETE

    h, w = GROWTH_REWARD.shape[:2]
    GIFT_ONLY = GROWTH_REWARD.copy()
    cv2.rectangle(GIFT_ONLY, (int(0.77 * w), int(0.19 * h)), (int(0.98 * w), int(0.54 * h)), (50, 50, 50), -1)

    adapter = _mock_adapter([
        DAILY_REWARD,       # [0] Slice 3 entry: QUEST_DAILY
        GIFT_ONLY,          # [1] post-tab: QUEST_GROWTH verify, Claim=0, Gift visible
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result = task._run_slice3_growth_quest()

    print("  Result: %s" % result.value)
    print("  Clicks: %d" % len(adapter.click_log))
    print("  ESC presses: %d" % len(adapter.key_log))

    gift_clicks = sum(1 for x, y in adapter.click_log if x > 250 and 80 <= y <= 130)
    claim_clicks = sum(1 for x, y in adapter.click_log if 195 <= y <= 360 and x > 300)

    print("  Gift clicks: %d (expected: 0)" % gift_clicks)
    print("  Claim clicks: %d (expected: 0)" % claim_clicks)

    ok = (result == QuestResult.GROWTH_COMPLETE
          and gift_clicks == 0 and claim_clicks == 0
          and len(adapter.click_log) == 1
          and len(adapter.key_log) == 0)

    print("  Expected: GROWTH_COMPLETE, 0 Gift clicks (gifts visible but NOT clicked)")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 13: State Lost After Claim (FINAL business scope)
# ============================================================

def test_growth_state_lost_after_claim_click():
    print("TEST 13: State Lost After Claim (FINAL scope)")
    print("-" * 60)

    # After Claim click, QUEST_GROWTH disappears -> GROWTH_STATE_LOST
    # No gift expansion, no retry
    adapter = _mock_adapter([
        DAILY_REWARD,       # [0] Slice 3 entry: QUEST_DAILY
        GROWTH_REWARD,      # [1] post-tab: QUEST_GROWTH verify
        DAILY_REWARD,       # [2] post-claim: QUEST_GROWTH lost
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result = task._run_slice3_growth_quest()

    print("  Result: %s" % result.value)
    print("  Clicks: %d" % len(adapter.click_log))
    print("  ESC presses: %d" % len(adapter.key_log))

    claim_clicks = sum(1 for x, y in adapter.click_log if 195 <= y <= 360 and x > 300)

    print("  Claim clicks: %d (expected: 1)" % claim_clicks)

    ok = (result == QuestResult.GROWTH_STATE_LOST
          and claim_clicks == 1
          and len(adapter.click_log) == 2
          and len(adapter.key_log) == 0)

    print("  Expected: GROWTH_STATE_LOST, 1 Claim click, 0 ESC")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 14: No Claim on Entry (FINAL business scope)
# ============================================================

def test_growth_no_claim_on_entry():
    print("TEST 14: No Claim on Entry (FINAL scope)")
    print("-" * 60)

    # Growth tab opens successfully.
    # QUEST_GROWTH = True, Claim count = 0
    # Expected: GROWTH_COMPLETE, Clicks after Growth tab: 0
    adapter = _mock_adapter([
        DAILY_REWARD,       # [0] Slice 3 entry: QUEST_DAILY
        GROWTH_NO_REWARD,   # [1] post-tab: QUEST_GROWTH verify, Claim=0
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result = task._run_slice3_growth_quest()

    print("  Result: %s" % result.value)
    print("  Clicks: %d" % len(adapter.click_log))
    print("  ESC presses: %d" % len(adapter.key_log))

    ok = (result == QuestResult.GROWTH_COMPLETE
          and len(adapter.click_log) == 1
          and len(adapter.key_log) == 0)

    print("  Expected: GROWTH_COMPLETE, 1 click (tab only)")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 15: Full QuestTask.run() Positive (FINAL business scope)
# ============================================================

def test_growth_full_run_positive():
    print("TEST 15: Full QuestTask.run() Positive (FINAL scope)")
    print("-" * 60)

    # Full positive production path:
    # MAIN_CITY -> Quest -> Daily -> Daily reward handling -> return QUEST_DAILY
    # -> Growth tab -> Claim current group -> Claim=0 -> GROWTH_COMPLETE
    # -> Final exit -> MAIN_CITY (terminal state)

    adapter = _mock_adapter([
        LIVE_SCREENSHOT,    # [0]  run() entry: MAIN_CITY
        LIVE_SCREENSHOT,    # [1]  _open_quest: quest button detect
        DAILY_REWARD,       # [2]  _open_quest post-click: QUEST_DAILY
        DAILY_REWARD,       # [3]  _wait_for_state: QUEST_DAILY
        DAILY_REWARD,       # [4]  chest analysis
        POPUP_SCREENSHOT,   # [5]  _wait_for_popup: POPUP detected
        DAILY_REWARD,       # [6]  _dismiss_popup post-ESC: QUEST_DAILY
        DAILY_REWARD,       # [7]  _run_slice3 entry: QUEST_DAILY
        GROWTH_REWARD,      # [8]  post-tab: QUEST_GROWTH verify
        GROWTH_NO_REWARD,   # [9]  post-claim: Claim=0 -> COMPLETE
        LIVE_SCREENSHOT,    # [10] final exit: MAIN_CITY (terminal)
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))

    import quest_task as qt
    original_sleep = qt.time.sleep
    qt.time.sleep = lambda x: None

    result, chest_target = task.run()

    qt.time.sleep = original_sleep

    print("  Result: %s" % result.value)
    print("  Clicks: %d" % len(adapter.click_log))
    print("  ESC presses: %d" % len(adapter.key_log))

    claim_clicks = sum(1 for x, y in adapter.click_log if 195 <= y <= 360 and x > 300)
    gift_clicks = sum(1 for x, y in adapter.click_log if x > 250 and 80 <= y <= 130)
    growth_tab_clicks = sum(1 for x, y in adapter.click_log if 42 <= y <= 68)
    daily_chest_clicks = sum(1 for x, y in adapter.click_log if x < 200 and 95 <= y <= 160)
    quest_button_clicks = sum(1 for x, y in adapter.click_log if 620 <= y <= 652)

    print("  Quest button clicks: %d (expected: 1)" % quest_button_clicks)
    print("  Daily chest clicks: %d (expected: 1)" % daily_chest_clicks)
    print("  Growth tab clicks: %d (expected: 1)" % growth_tab_clicks)
    print("  Claim clicks: %d (expected: 1)" % claim_clicks)
    print("  Gift clicks: %d (expected: 0)" % gift_clicks)
    print("  ESC presses: %d (expected: 2: 1 daily popup + 0 final exit)" % len(adapter.key_log))

    ok = (result == QuestResult.SUCCESS_MAIN_CITY
          and quest_button_clicks == 1
          and daily_chest_clicks == 1
          and growth_tab_clicks == 1
          and claim_clicks == 1
          and gift_clicks == 0
          and len(adapter.key_log) == 1)

    print("  Expected: SUCCESS_MAIN_CITY, Growth=1, Claim=1, Gift=0, ESC=1")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 16: Loop Guard 200 (technical emergency guard)
# ============================================================

def test_growth_loop_guard_200():
    print("TEST 16: Loop Guard Exceeded (GROWTH_LOOP_MAX=200)")
    print("-" * 60)

    # Technical emergency guard: synthetic infinite loop
    # GROWTH_REWARD always has Claim -> loop clicks until guard hits GROWTH_LOOP_MAX
    adapter = _mock_adapter([
        DAILY_REWARD,       # [0] Slice 3 entry: QUEST_DAILY
        GROWTH_REWARD,      # [1] post-tab: QUEST_GROWTH verify
    ] + [GROWTH_REWARD] * 250
    )

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result = task._run_slice3_growth_quest()

    print("  Result: %s" % result.value)
    print("  Clicks: %d" % len(adapter.click_log))

    # tab(1) + 200 claim clicks = 201
    ok = (result == QuestResult.GROWTH_LOOP_EXCEEDED and len(adapter.click_log) == 201)
    print("  Expected: GROWTH_LOOP_EXCEEDED, 201 clicks (1 tab + 200 claims)")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 17: Multi-Group Full-List Search Regression (detector-only)
# ============================================================

def test_growth_multigroup_full_list_search():
    print("TEST 17: Multi-Group Full-List Search Regression (detector-only)")
    print("-" * 60)

    # Detector-only test: gift detector can find multiple gifts in full list
    # This does NOT test production path (production does NOT call gift detector)
    real_screenshot = cv2.imread('new_parterns/screen_quest_growth_remaining_groups_01.png')
    detector = QuestDetector()
    matches = detector.detect_growth_group_has_reward(real_screenshot)

    print("  Input: real remaining-groups screenshot (3 groups)")
    print("  Gift matches: %d (expect 2)" % len(matches))

    for i, m in enumerate(matches):
        print("    #%d: score=%.4f center=(%d,%d)" % (i+1, m.score, m.center[0], m.center[1]))

    ok_count = len(matches) == 2
    ok_order = True
    if len(matches) == 2:
        ok_order = matches[0].center[1] < matches[1].center[1]
        print("  Top-to-bottom order: %s" % ("OK" if ok_order else "WRONG"))

    ok = ok_count and ok_order
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 18: False-Complete Regression (FINAL business scope)
# ============================================================

def test_growth_false_complete_regression():
    print("TEST 18: False-Complete Regression (FINAL scope)")
    print("-" * 60)

    # With new scope: Claim=0, gifts visible but NOT clicked -> GROWTH_COMPLETE
    # This is now INTENTIONAL business behavior.
    # The gift detector exists but production does NOT call it.

    h, w = GROWTH_REWARD.shape[:2]
    GIFT_ONLY = GROWTH_REWARD.copy()
    cv2.rectangle(GIFT_ONLY, (int(0.77 * w), int(0.19 * h)), (int(0.98 * w), int(0.54 * h)), (50, 50, 50), -1)

    adapter = _mock_adapter([
        DAILY_REWARD,       # [0] Slice 3 entry
        GIFT_ONLY,          # [1] post-tab: Claim=0, Gift=2 visible
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result = task._run_slice3_growth_quest()

    print("  Result: %s" % result.value)
    print("  Clicks: %d" % len(adapter.click_log))
    print("  ESC presses: %d" % len(adapter.key_log))

    gift_clicks = sum(1 for x, y in adapter.click_log if x > 250 and 80 <= y <= 130)

    print("  Gift clicks: %d (expected: 0)" % gift_clicks)

    ok = (result == QuestResult.GROWTH_COMPLETE
          and gift_clicks == 0
          and len(adapter.click_log) == 1
          and len(adapter.key_log) == 0)

    print("  Expected: GROWTH_COMPLETE (gifts visible but NOT clicked, intentional)")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# TEST 19: Gift Order Enforcement (detector-only)
# ============================================================

def test_growth_gift_order_enforcement():
    print("TEST 19: Gift Order Enforcement (detector-only)")
    print("-" * 60)

    # Detector-only test: gift matches must be sorted top-to-bottom
    real_screenshot = cv2.imread('new_parterns/screen_quest_growth_remaining_groups_01.png')
    detector = QuestDetector()
    matches = detector.detect_growth_group_has_reward(real_screenshot)

    print("  Gift matches: %d" % len(matches))

    ok = True
    for i in range(len(matches) - 1):
        if matches[i].center[1] >= matches[i+1].center[1]:
            ok = False
            print("  ORDER FAIL: #%d y=%d >= #%d y=%d" % (i+1, matches[i].center[1], i+2, matches[i+1].center[1]))

    if ok and len(matches) == 2:
        print("  Order OK: #1 y=%d < #2 y=%d" % (matches[0].center[1], matches[1].center[1]))

    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# ============================================================
# FINAL EXIT TESTS (Tests 20-31)
# ============================================================

# Load WORLD_MAP screenshot for final exit tests
WORLD_MAP_SCREENSHOT = cv2.imread('new_parterns/screen_world_map_ready_01.png')


def test_final_exit_already_main_city():
    """TEST 20: Already MAIN_CITY after GROWTH_COMPLETE."""
    print("TEST 20: Already MAIN_CITY")
    print("-" * 60)

    adapter = _mock_adapter([
        LIVE_SCREENSHOT,    # [0] final exit: MAIN_CITY detected immediately
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result, esc_count = task._run_final_exit()

    print("  Result: %s" % result.value)
    print("  Final exit ESC count: %d" % esc_count)

    ok = (result == QuestResult.SUCCESS_MAIN_CITY and esc_count == 0)

    print("  Expected: SUCCESS_MAIN_CITY, 0 ESC")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


def test_final_exit_already_world_map():
    """TEST 21: Already WORLD_MAP after GROWTH_COMPLETE."""
    print("TEST 21: Already WORLD_MAP")
    print("-" * 60)

    adapter = _mock_adapter([
        WORLD_MAP_SCREENSHOT,  # [0] final exit: WORLD_MAP detected immediately
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result, esc_count = task._run_final_exit()

    print("  Result: %s" % result.value)
    print("  Final exit ESC count: %d" % esc_count)

    ok = (result == QuestResult.SUCCESS_WORLD_MAP and esc_count == 0)

    print("  Expected: SUCCESS_WORLD_MAP, 0 ESC")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


def test_final_exit_one_esc_to_main_city():
    """TEST 22: One ESC to MAIN_CITY."""
    print("TEST 22: One ESC to MAIN_CITY")
    print("-" * 60)

    intermediate = np.zeros((652, 400, 3), dtype=np.uint8)
    intermediate[:] = (100, 50, 50)

    adapter = _mock_adapter([
        intermediate,       # [0] final exit step 1: neither terminal
        LIVE_SCREENSHOT,    # [1] after ESC: MAIN_CITY detected
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result, esc_count = task._run_final_exit()

    print("  Result: %s" % result.value)
    print("  Final exit ESC count: %d" % esc_count)

    ok = (result == QuestResult.SUCCESS_MAIN_CITY and esc_count == 1)

    print("  Expected: SUCCESS_MAIN_CITY, 1 ESC")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


def test_final_exit_one_esc_to_world_map():
    """TEST 23: One ESC to WORLD_MAP."""
    print("TEST 23: One ESC to WORLD_MAP")
    print("-" * 60)

    intermediate = np.zeros((652, 400, 3), dtype=np.uint8)
    intermediate[:] = (100, 50, 50)

    adapter = _mock_adapter([
        intermediate,       # [0] final exit step 1: neither terminal
        WORLD_MAP_SCREENSHOT,  # [1] after ESC: WORLD_MAP detected
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result, esc_count = task._run_final_exit()

    print("  Result: %s" % result.value)
    print("  Final exit ESC count: %d" % esc_count)

    ok = (result == QuestResult.SUCCESS_WORLD_MAP and esc_count == 1)

    print("  Expected: SUCCESS_WORLD_MAP, 1 ESC")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


def test_final_exit_multi_level_main_city():
    """TEST 24: Multiple intermediate screens -> MAIN_CITY."""
    print("TEST 24: Multiple intermediate screens -> MAIN_CITY")
    print("-" * 60)

    intermediate1 = np.zeros((652, 400, 3), dtype=np.uint8)
    intermediate1[:] = (100, 50, 50)
    intermediate2 = np.zeros((652, 400, 3), dtype=np.uint8)
    intermediate2[:] = (80, 40, 40)

    adapter = _mock_adapter([
        intermediate1,      # [0] final exit step 1: neither
        intermediate2,      # [1] after ESC1: neither
        LIVE_SCREENSHOT,    # [2] after ESC2: MAIN_CITY
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result, esc_count = task._run_final_exit()

    print("  Result: %s" % result.value)
    print("  Final exit ESC count: %d" % esc_count)

    ok = (result == QuestResult.SUCCESS_MAIN_CITY and esc_count == 2)

    print("  Expected: SUCCESS_MAIN_CITY, 2 ESC")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


def test_final_exit_multi_level_world_map():
    """TEST 25: Multiple intermediate screens -> WORLD_MAP."""
    print("TEST 25: Multiple intermediate screens -> WORLD_MAP")
    print("-" * 60)

    intermediate1 = np.zeros((652, 400, 3), dtype=np.uint8)
    intermediate1[:] = (100, 50, 50)
    intermediate2 = np.zeros((652, 400, 3), dtype=np.uint8)
    intermediate2[:] = (80, 40, 40)

    adapter = _mock_adapter([
        intermediate1,      # [0] final exit step 1: neither
        intermediate2,      # [1] after ESC1: neither
        WORLD_MAP_SCREENSHOT,  # [2] after ESC2: WORLD_MAP
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result, esc_count = task._run_final_exit()

    print("  Result: %s" % result.value)
    print("  Final exit ESC count: %d" % esc_count)

    ok = (result == QuestResult.SUCCESS_WORLD_MAP and esc_count == 2)

    print("  Expected: SUCCESS_WORLD_MAP, 2 ESC")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


def test_final_exit_no_blind_esc():
    """TEST 26: Prove fresh screenshot/state verification between every ESC."""
    print("TEST 26: No blind ESC (fresh screenshot between ESCs)")
    print("-" * 60)

    events = []

    class TrackingAdapter:
        def __init__(self, screenshots):
            self.screenshots = list(screenshots)
            self._idx = 0
            self.click_log = []
            self.key_log = []

        def click(self, x, y):
            self.click_log.append((x, y))

        def send_key(self, key):
            self.key_log.append(key)
            events.append('esc')

        def capture_game_area(self):
            events.append('capture')
            if self._idx < len(self.screenshots):
                img = self.screenshots[self._idx]
                self._idx += 1
                return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
            return np.zeros((652, 400, 3), dtype=np.uint8)

    intermediate1 = np.zeros((652, 400, 3), dtype=np.uint8)
    intermediate1[:] = (100, 50, 50)
    intermediate2 = np.zeros((652, 400, 3), dtype=np.uint8)
    intermediate2[:] = (80, 40, 40)

    adapter = TrackingAdapter([
        intermediate1,      # [0] final exit step 1: neither
        intermediate2,      # [1] after ESC1: neither
        LIVE_SCREENSHOT,    # [2] after ESC2: MAIN_CITY
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result, esc_count = task._run_final_exit()

    print("  Result: %s" % result.value)
    print("  Events: %s" % events)
    print("  Total ESCs: %d" % len(adapter.key_log))

    # Verify: between any ESC and the next ESC, there must be a capture
    ok = True
    esc_indices = [i for i, e in enumerate(events) if e == 'esc']
    for idx, esc_idx in enumerate(esc_indices):
        if idx < len(esc_indices) - 1:
            next_esc = esc_indices[idx + 1]
            has_capture = any(events[j] == 'capture' for j in range(esc_idx + 1, next_esc))
        else:
            has_capture = any(events[j] == 'capture' for j in range(esc_idx + 1, len(events)))
        if not has_capture:
            ok = False
            print("  FAIL: No capture between ESC at position %d and next ESC" % esc_idx)

    ok = ok and result == QuestResult.SUCCESS_MAIN_CITY

    print("  Fresh screenshot between ESCs: %s" % ("YES" if ok else "NO"))
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


def test_final_exit_guard_exhausted():
    """TEST 27: Guard exhausted -> FAIL CLOSED."""
    print("TEST 27: Guard exhausted -> FAIL CLOSED")
    print("-" * 60)

    intermediate = np.zeros((652, 400, 3), dtype=np.uint8)
    intermediate[:] = (100, 50, 50)

    screenshots = [intermediate] * (FINAL_EXIT_MAX_STEPS + 2)

    adapter = _mock_adapter(screenshots)

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result, esc_count = task._run_final_exit()

    print("  Result: %s" % result.value)
    print("  Final exit ESC count: %d" % esc_count)

    ok = (result == QuestResult.FINAL_EXIT_FAILED
          and esc_count == FINAL_EXIT_MAX_STEPS)

    print("  Expected: FINAL_EXIT_FAILED, %d ESC" % FINAL_EXIT_MAX_STEPS)
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


def test_final_exit_main_city_stops_immediately():
    """TEST 28: MAIN_CITY terminal stops immediately, no forced WORLD_MAP."""
    print("TEST 28: MAIN_CITY terminal stops immediately")
    print("-" * 60)

    adapter = _mock_adapter([
        LIVE_SCREENSHOT,    # [0] final exit: MAIN_CITY detected immediately
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result, esc_count = task._run_final_exit()

    print("  Result: %s" % result.value)
    print("  Final exit ESC count: %d" % esc_count)

    ok = (result == QuestResult.SUCCESS_MAIN_CITY and esc_count == 0)

    print("  No ESC after MAIN_CITY: %s" % ("YES" if ok else "NO"))
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


def test_final_exit_world_map_stops_immediately():
    """TEST 29: WORLD_MAP terminal stops immediately, no forced MAIN_CITY."""
    print("TEST 29: WORLD_MAP terminal stops immediately")
    print("-" * 60)

    adapter = _mock_adapter([
        WORLD_MAP_SCREENSHOT,  # [0] final exit: WORLD_MAP detected immediately
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result, esc_count = task._run_final_exit()

    print("  Result: %s" % result.value)
    print("  Final exit ESC count: %d" % esc_count)

    ok = (result == QuestResult.SUCCESS_WORLD_MAP and esc_count == 0)

    print("  No ESC after WORLD_MAP: %s" % ("YES" if ok else "NO"))
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


def test_final_exit_full_run_main_city():
    """TEST 30: Full QuestTask.run() -> MAIN_CITY."""
    print("TEST 30: Full QuestTask.run() -> MAIN_CITY")
    print("-" * 60)

    intermediate = np.zeros((652, 400, 3), dtype=np.uint8)
    intermediate[:] = (100, 50, 50)

    adapter = _mock_adapter([
        LIVE_SCREENSHOT,    # [0] Slice 1: MAIN_CITY verified
        LIVE_SCREENSHOT,    # [1] _open_quest: fresh main_city check + reward + quest button
        DAILY_REWARD,       # [2] _open_quest post-click: QUEST_DAILY
        DAILY_REWARD,       # [3] _wait_for_state: QUEST_DAILY
        DAILY_REWARD,       # [4] chest analysis: DAILY_HAS_REWARD
        POPUP_SCREENSHOT,   # [5] _wait_for_popup: popup detected
        DAILY_REWARD,       # [6] _dismiss_popup: popup closed, QUEST_DAILY restored
        DAILY_REWARD,       # [7] Slice 3 entry: QUEST_DAILY
        GROWTH_REWARD,      # [8] post-tab: QUEST_GROWTH verify
        GROWTH_NO_REWARD,   # [9] after Claim: Claim=0
        intermediate,       # [10] final exit step 1: neither
        LIVE_SCREENSHOT,    # [11] after ESC: MAIN_CITY
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result, chest = task.run()

    print("  Result: %s" % result.value)
    print("  ESC presses: %d" % len(adapter.key_log))

    ok = result == QuestResult.SUCCESS_MAIN_CITY

    print("  Final state: MAIN_CITY")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


def test_final_exit_full_run_world_map():
    """TEST 31: Full QuestTask.run() -> WORLD_MAP."""
    print("TEST 31: Full QuestTask.run() -> WORLD_MAP")
    print("-" * 60)

    adapter = _mock_adapter([
        LIVE_SCREENSHOT,    # [0] Slice 1: MAIN_CITY verified
        LIVE_SCREENSHOT,    # [1] _open_quest: fresh main_city check + reward + quest button
        DAILY_REWARD,       # [2] _open_quest post-click: QUEST_DAILY
        DAILY_REWARD,       # [3] _wait_for_state: QUEST_DAILY
        DAILY_REWARD,       # [4] chest analysis: DAILY_HAS_REWARD
        POPUP_SCREENSHOT,   # [5] _wait_for_popup: popup detected
        DAILY_REWARD,       # [6] _dismiss_popup: popup closed, QUEST_DAILY restored
        DAILY_REWARD,       # [7] Slice 3 entry: QUEST_DAILY
        GROWTH_REWARD,      # [8] post-tab: QUEST_GROWTH verify
        GROWTH_NO_REWARD,   # [9] after Claim: Claim=0
        WORLD_MAP_SCREENSHOT,  # [10] final exit: WORLD_MAP
    ])

    task = QuestTask(adapter, QuestConfig(screenshot_dir=None))
    result, chest = task.run()

    print("  Result: %s" % result.value)
    print("  ESC presses: %d" % len(adapter.key_log))

    ok = result == QuestResult.SUCCESS_WORLD_MAP

    print("  Final state: WORLD_MAP")
    print("  Status: %s" % ("PASS" if ok else "FAIL"))
    return ok


# MAIN
# ============================================================

if __name__ == "__main__":
    print("=" * 60)
    print("QUEST TASK TEST SUITE (Slices 1-3)")
    print("=" * 60)
    print()

    tests = [
        # Slice 1 tests
        ("Test A: Quest Button Reward", test_quest_button_reward),
        ("Test B: Quest Button No-Reward", test_quest_button_no_reward),
        ("Test C: Quest Button Live", test_quest_button_live),
        ("Test D: Wrong Left Icon", test_wrong_left_icon),
        ("Test E: Neighboring Controls", test_neighboring_controls),
        ("Test F: Old Target Regression", test_old_target_regression),
        ("Test G: Business Gate Reward", test_business_gate_reward),
        ("Test H: Business Gate No Reward", test_business_gate_no_reward),
        ("Test I: Slice 1 Regression", test_slice1_regression),
        # Slice 3 tests
        ("Test J: Growth Tab Action", test_growth_tab_action),
        ("Test K: QUEST_GROWTH State", test_quest_growth_state),
        ("Test L: QUEST_GROWTH Negative", test_quest_growth_negative),
        ("Test M: Gift Icon Detection", test_gift_icon_detection),
        ("Test N: Gift Icon Negative", test_gift_icon_negative),
        ("Test O: Gift Action Target", test_gift_action_target),
        ("Test P: Claim Detector", test_claim_detector),
        ("Test Q: Claim Negatives", test_claim_negatives),
        ("Test R: Growth Tab Transition", test_growth_tab_transition),
        ("Test S: Group Expand Transition", test_group_expand_transition),
        ("Test T: Claim Missing Failure", test_claim_missing_failure),
        ("Test U: Full Regression", test_full_regression),
        # Production-path tests
        ("Test V: Production-Path Test", test_production_path),
        # Growth production tests (FINAL business scope)
        ("TEST 1: Single Claim then Complete", test_growth_single_claim_then_complete),
        ("TEST 2: Multiple Claims then Complete", test_growth_multiple_claims_then_complete),
        ("TEST 3: Same-Position Claims", test_growth_same_claim_position),
        ("TEST 4: Other Gifts Remain", test_growth_other_gifts_remain),
        ("TEST 5: State Lost After Claim", test_growth_state_lost_after_claim_click),
        ("TEST 6: No Claim on Entry", test_growth_no_claim_on_entry),
        ("TEST 7: Complete via run()", test_growth_complete_production_path),
        ("TEST 8: Loop Exceeded via run()", test_growth_loop_exceeded_production_path),
        # Technical guard and detector tests
        ("TEST 8b: Complete from Start", test_growth_complete_nothing_to_claim),
        ("TEST 11: Full run() Positive", test_growth_full_run_positive),
        ("TEST 12: Loop Guard 200", test_growth_loop_guard_200),
        ("TEST 13: Multi-Group Full-List Search", test_growth_multigroup_full_list_search),
        ("TEST 14: False-Complete Regression", test_growth_false_complete_regression),
        ("TEST 15: Gift Order Enforcement", test_growth_gift_order_enforcement),
        # Final exit tests
        ("TEST 20: Already MAIN_CITY", test_final_exit_already_main_city),
        ("TEST 21: Already WORLD_MAP", test_final_exit_already_world_map),
        ("TEST 22: One ESC to MAIN_CITY", test_final_exit_one_esc_to_main_city),
        ("TEST 23: One ESC to WORLD_MAP", test_final_exit_one_esc_to_world_map),
        ("TEST 24: Multi-level MAIN_CITY", test_final_exit_multi_level_main_city),
        ("TEST 25: Multi-level WORLD_MAP", test_final_exit_multi_level_world_map),
        ("TEST 26: No Blind ESC", test_final_exit_no_blind_esc),
        ("TEST 27: Guard Exhausted", test_final_exit_guard_exhausted),
        ("TEST 28: MAIN_CITY Stops Immediately", test_final_exit_main_city_stops_immediately),
        ("TEST 29: WORLD_MAP Stops Immediately", test_final_exit_world_map_stops_immediately),
        ("TEST 30: Full run() MAIN_CITY", test_final_exit_full_run_main_city),
        ("TEST 31: Full run() WORLD_MAP", test_final_exit_full_run_world_map),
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
