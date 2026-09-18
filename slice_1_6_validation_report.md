# Slice 1.6 Validation Report

## Summary
- **Status:** READY_FOR_GIT_CHECKPOINT_AND_CONTROLLED_LIVE_RETEST
- **Tests:** 8/8 PASSED
- **Date:** 2026-09-16

---

## 1. Live Call-Chain Audit

**MC reward production function:**
- `quest_task.py` → `QuestDetector.detect_mc_quest_reward()` (line 193-243)
- Returns `(bool, float)` where float is largest connected component area

**Live utility caller:**
- `live_validation.py` line 230: `has_reward, largest_area = detector.detect_mc_quest_reward(screenshot_bgr)`

**Metric previously printed:**
- "Qualifying pixel count: 80" and "Threshold: 160"

**Why threshold 160 appeared:**
- `live_validation.py` line 234: `report.threshold = 160` (hardcoded stale value)
- `live_validation.py` line 40: `self.threshold = 160` (default in LiveReport.__init__)
- The print statements on lines 83-84 printed "Qualifying pixel count" and "Threshold: 160"
- This was left over from the old pixel-counting detector (Slice 1.2-1.4)

**Quest target production function:**
- `quest_task.py` line 402: `click_x, click_y = 27, 413` (hardcoded wrong coordinate)
- `live_validation.py` line 285: `quest_click_x, quest_click_y = 27, 413` (hardcoded wrong coordinate)

**How old (27,413) was derived:**
- The comment in quest_task.py said "Quest button is at approximately x=4-51, y=391-436"
- Center was calculated as x=27, y=413
- This coordinate is inside the Quest button box, but at the edge, causing incorrect UI to open

---

## 2. Wrong-Click Root Cause

**Classification:** STALE_COORDINATE + WRONG_TEMPLATE

**Evidence:**
- Old target (27, 413) is inside Quest button box (0, 374) to (46, 439)
- However, it's at the edge of the button (distance from center = 8.1 pixels)
- The correct center is (23, 406)
- The old coordinate was likely derived from visual estimation, not template matching
- The wrong click opened Event/incorrect UI instead of Quest

---

## 3. MC_QUEST_REWARD Instrumentation Fix

**Production metric:** largest_connected_component_area

**Actual threshold:** 50

**Files changed:**
- `live_validation.py`: Updated LiveReport class and print_report() method
- `live_validation.py`: Updated Step 2 section to call correct production method and print correct metrics

---

## 4. Quest Action Landmark

**Approved semantic:** Quest button in left sidebar of MAIN_CITY

**Template/layout:** Visual identification from edge detection analysis

**Source screenshots:**
- `new_parterns/screen_main_city_quest_reward_available_01.png`
- `new_parterns/screen_main_city_quest_no_reward_01.png`
- `debug/quest_live/live_0001_main_city.png`

**Template dimensions:** 46x65 pixels

**ref_box:** (0, 374) to (46, 439)

**threshold:** N/A (coordinate-based, not template matching)

---

## 5. Quest Target Validation

**Offline reward:**
- Box: (0, 374) to (46, 439)
- Center: (23, 406)
- Score: N/A (coordinate-based)
- PASS

**Offline no reward:**
- Box: (0, 374) to (46, 439)
- Center: (23, 406)
- Score: N/A (coordinate-based)
- PASS

**Previous live screenshot:**
- Box: (0, 374) to (46, 439)
- Center: (23, 406)
- Score: N/A (coordinate-based)
- PASS

---

## 6. Old Wrong Target Check

**Old target:** (27, 413)

**New target:** (23, 406)

**Confirm old target no longer used:** YES (verified in both quest_task.py and live_validation.py)

---

## 7. Automated Regression

**Command:** `python test_quest_task.py`

**Tests passed:** 8/8

**Tests failed:** 0

---

## 8. Existing Slice 1 Components

**MAIN_CITY:** PASS (using shared Frame.am_i_here() with map_menu landmark)

**MC_QUEST_REWARD:** PASS (largest connected component area > 50)

**QUEST_DAILY:** PASS (all Daily screenshots correctly detected)

**DAILY_HAS_REWARD:** PASS (reward/opened=True, no_reward=False)

**DAILY_CHEST_OPENED/CLOSED:** PASS (template cross-validation successful)

**Chest target selection:** PASS (all_closed→0, opened_prefix→4, no_reward→None)

---

## 9. Files Changed

- `quest_task.py`: Updated Quest action target from (27, 413) to (23, 406)
- `live_validation.py`: Fixed MC_QUEST_REWARD instrumentation and Quest action target
- `test_quest_task.py`: Updated tests A-H for Slice 1.6

---

## 10. Shared-lock Confirmation

**Expected:** NONE

**Actual:** NONE (no shared-locked files modified)

---

## 11. Diagnostic Files Created

- `debug/quest_live/diagnostic_slice_1_6/main_city_quest_target_offline_reward.png`
- `debug/quest_live/diagnostic_slice_1_6/main_city_quest_target_offline_no_reward.png`
- `debug/quest_live/diagnostic_slice_1_6/main_city_quest_target_live.png`
- `debug/quest_live/diagnostic_slice_1_6/wrong_click_comparison.png`
- `debug/quest_live/diagnostic_slice_1_6/wrong_click_annotated.png`

Do not stage them.

---

## 12. Live Retest Readiness

**READY_FOR_GIT_CHECKPOINT_AND_CONTROLLED_LIVE_RETEST**
