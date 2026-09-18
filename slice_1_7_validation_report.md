# Slice 1.7 Validation Report

## Summary
- **Status:** READY_FOR_GIT_CHECKPOINT_AND_CONTROLLED_LIVE_RETEST
- **Tests:** 9/9 PASSED
- **Date:** 2026-09-16

---

## 1. Approved QUEST_BUTTON Landmark

**Approved semantic:** Quest icon + label "Quest" in the BOTTOM NAVIGATION BAR.

**Exact UI element:** The second button from the left in the bottom navigation bar, containing:
- A blue Quest icon (top portion)
- The text label "Quest" (bottom portion)

**Important:** The floating gift/event icons on the left side of MAIN_CITY are NOT Quest landmarks. The reward badge ROI must NEVER be used as the Quest click target.

---

## 2. Source Screenshots Used

- `new_parterns/screen_main_city_quest_reward_available_01.png`
- `new_parterns/screen_main_city_quest_no_reward_01.png`
- `debug/quest_live/live_0001_main_city.png`

---

## 3. Templates Created

### QUEST_BUTTON Template

- **File:** `patterns/Quest/template_quest_button.png`
- **Source:** `new_parterns/screen_main_city_quest_reward_available_01.png`
- **Dimensions:** 70x32 pixels
- **Semantic:** Quest button text label "Quest" in bottom navigation bar
- **ref_box:** ((0.2125, 0.9509), (0.3875, 1.0))
- **Threshold:** 0.15 (standard TM_SQDIFF_NORMED)

**Why text-focused template:** The Quest button icon area shows significant brightness/contrast differences between offline and live screenshots (mean difference: 29.7), while the text label "Quest" remains stable (mean difference: 2.1). The text-focused template achieves excellent matching across all screenshot types.

---

## 4. Positive Validation

### Offline Reward Screenshot
- **Score:** 0.0000 (perfect match)
- **Box:** (85, 620) to (155, 652)
- **Center:** (120, 636)
- **In expected Quest button area:** True
- **Status:** PASS

### Offline No-Reward Screenshot
- **Score:** 0.0000 (perfect match)
- **Box:** (85, 620) to (155, 652)
- **Center:** (120, 636)
- **In expected Quest button area:** True
- **Status:** PASS

### Live Screenshot
- **Score:** 0.0011 (excellent match)
- **Box:** (85, 620) to (155, 652)
- **Center:** (120, 636)
- **In expected Quest button area:** True
- **Status:** PASS

---

## 5. Negative Validation

### Floating Left Icon
- **Region:** (0, 390) to (40, 430)
- **Score:** 1.0000 (no match)
- **Result:** NOT selected as QUEST_BUTTON
- **Status:** PASS

### Leftmost Button (Profile)
- **Region:** (0, 572) to (80, 652)
- **Score:** 1.0000 (no match)
- **Result:** NOT selected as QUEST_BUTTON
- **Status:** PASS

### Bag Button
- **Region:** (160, 572) to (240, 652)
- **Score:** 1.0000 (no match)
- **Result:** NOT selected as QUEST_BUTTON
- **Status:** PASS

### Mail Button
- **Region:** (240, 572) to (320, 652)
- **Score:** 1.0000 (no match)
- **Result:** NOT selected as QUEST_BUTTON
- **Status:** PASS

### Alliance Button
- **Region:** (320, 572) to (400, 652)
- **Score:** 1.0000 (no match)
- **Result:** NOT selected as QUEST_BUTTON
- **Status:** PASS

### Closest Negative Score
- **Score:** 1.0000
- **Status:** PASS (well above threshold 0.15)

---

## 6. Action Target Logic

**Production action method:** `QuestDetector.detect_quest_button()`

**Logic:**
1. Perform template matching on the full screenshot using the QUEST_BUTTON template
2. Find the best match location using `cv2.TM_SQDIFF_NORMED`
3. Calculate the match bounding box from the match location and template dimensions
4. Calculate the click target as the center of the match bounding box

**NO hard-coded coordinates.** The target is derived dynamically from the template match result.

**Formula:**
```
match_box = (match_x, match_y, match_x + template_width, match_y + template_height)
click_target = ((match_box[0] + match_box[2]) // 2, (match_box[1] + match_box[3]) // 2)
```

---

## 7. Old Target Regression

### Old Wrong Targets
- Old target 1: (27, 413) - floating left-side UI icon
- Old target 2: (23, 406) - incorrect Quest button coordinate

### New Target (from template matching)
- New target: (120, 636)
- New target != old target 1: True
- New target != old target 2: True

### Old Wrong Icon Region Check
- Old icon region: (0, 390) to (40, 430)
- Overlaps with QUEST_BUTTON box: False
- **Status:** PASS

---

## 8. MC_QUEST_REWARD Separation

**Confirmed:** The reward detector remains completely separate from QUEST_BUTTON target resolution.

**MC_QUEST_REWARD:**
- Uses connected-component analysis on blue badge pixels
- ROI: (30, 390) to (50, 410)
- Threshold: largest component area > 50

**QUEST_BUTTON:**
- Uses template matching on text label "Quest"
- Template: `patterns/Quest/template_quest_button.png`
- Threshold: 0.15

**Business flow:**
1. Detect MC_QUEST_REWARD (is there a reward?)
2. If True: Detect QUEST_BUTTON (where to click?)
3. Click QUEST_BUTTON center

The reward badge ROI is NEVER used as the Quest click target.

---

## 9. MAIN_CITY Architecture

**Confirmed:** Shared MAIN_CITY detector is still reused.

- `QuestTask._detect_main_city()` uses `Frame("main_city", "map_menu").am_i_here()`
- No duplicate MAIN_CITY detector logic
- No shared-locked files modified

---

## 10. Full Automated Regression

**Command:** `python test_quest_task.py`

**Tests passed:** 9/9

**Tests failed:** 0

**Test Results:**
- Test A: Quest Button Reward: PASS
- Test B: Quest Button No-Reward: PASS
- Test C: Quest Button Live: PASS
- Test D: Wrong Left Icon: PASS
- Test E: Neighboring Controls: PASS
- Test F: Old Target Regression: PASS
- Test G: Business Gate Reward: PASS
- Test H: Business Gate No Reward: PASS
- Test I: Slice 1 Regression: PASS

---

## 11. Files Changed

- `quest_task.py`: Added `detect_quest_button()` method to QuestDetector, updated `_open_quest()` to use template matching instead of hardcoded coordinates
- `test_quest_task.py`: Updated tests A-I for Slice 1.7
- `patterns/Quest/template_quest_button.png`: New template (text-focused)
- `patterns/Quest/template_quest_button.pickle`: Updated ref_box

---

## 12. Shared-lock Confirmation

**Expected:** NONE

**Actual:** NONE (no shared-locked files modified)

---

## 13. Diagnostic Files Created

- `debug/quest_live/diagnostic_slice_1_7/quest_button_match_offline_reward.png`
- `debug/quest_live/diagnostic_slice_1_7/quest_button_match_offline_no_reward.png`
- `debug/quest_live/diagnostic_slice_1_7/quest_button_match_live.png`
- `debug/quest_live/diagnostic_slice_1_7/negative_comparison.png`

Do not stage them.

---

## 14. Final Status

**READY_FOR_GIT_CHECKPOINT_AND_CONTROLLED_LIVE_RETEST**
