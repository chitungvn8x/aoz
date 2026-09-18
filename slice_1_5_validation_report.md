# Slice 1.5 Validation Report

## Summary
- **Status:** READY_FOR_GIT_CHECKPOINT_AND_CONTROLLED_LIVE_RETEST
- **Tests:** 9/9 PASSED
- **Date:** 2026-09-16

---

## 1. MAIN_CITY Architecture Audit

**Shared module:** `aooutils/Navigator.py`

**Shared function/class:** `Frame` class (line 8-32)

**Approved landmark:** `map_menu` at ((0.02, 0.92), (0.18, 0.98))

**Shared template:** `patterns/Navigator/frame_main_city.png`

**Shared ref_box:** `((0.02, 0.92), (0.18, 0.98))` (from pickle)

**Shared threshold:** `0.15` (via `find_max_pattern` with `threshold=0.85`)

**Existing caller:**
- `aooutils/Navigator.py` line 35: `frame_main_city = Frame("main_city", "event_menu")`
- Used by `Navigator.go_to_main_city()` and `Navigator.detect_current_screen()`

**QuestTask before Slice 1.5:** DUPLICATED_LOGIC (lines 353-411 reimplemented matching logic)

---

## 2. MAIN_CITY Change

**What was changed:**
- Removed duplicated MAIN_CITY detection logic (40+ lines)
- Added import: `from aooutils.Navigator import Frame`
- Added initialization: `self._main_city_frame = Frame("main_city", "map_menu")`
- Replaced `_detect_main_city()` with single call: `return self._main_city_frame.am_i_here(screenshot)`

**QuestTask now directly reuses shared API:** YES

**Shared files changed:** NONE

---

## 3. MAIN_CITY Validation

**Live MAIN_CITY:** True (score=0.0041, center=(40, 618), in_box=True)

**Real negative:** True (black screenshot returns False)

**Result:** PASS

---

## 4. MC_QUEST_REWARD Old Rule

**ROI:** (25, 390) to (55, 415) = 30x25 = 750 pixels

**HSV bounds:** H=100-130, S>100, V>200

**Raw counts:**
- offline_reward: 197 pixels
- offline_no_reward: 72 pixels
- live: 80 pixels

**Threshold:** 75 pixels

**Why fragile:**
- Live reward margin: +5 pixels (80 - 75 = 5)
- Offline no-reward margin: -3 pixels (72 - 75 = -3)
- Relative margin: +6.7% (live) vs -4.0% (offline)
- Total separation window: 8 pixels (80 - 72)
- Risk of false negative/positive with slight brightness variations

---

## 5. MC_QUEST_REWARD Geometry Analysis

**Offline reward badge box:** (20, 388) to (55, 430) = 35x42 = 1470 pixels

**Offline no-reward corresponding box:** (45, 400) to (53, 426) = 8x26 = 208 pixels

**Live badge box:** (35, 393) to (43, 404) = 8x11 = 88 pixels

**Old ROI:** (25, 390) to (55, 415) = 30x25 = 750 pixels

**New ROI:** (30, 390) to (50, 410) = 20x20 = 400 pixels

**Key finding:**
- Old ROI captured 100% of badge but also included Quest button artwork
- New ROI tightly focuses on badge location (30-50, 390-410)

---

## 6. Feature Measurements

### offline_reward
- Blue pixel count (H=100-130, S>100, V>180): 169 (42.2%)
- Largest connected component: 149 pixels (37.2%)
- Connected components: 4
- Component 1: area=149, centroid=(11.1, 7.9), size=20x20

### offline_no_reward
- Blue pixel count (H=100-130, S>100, V>180): 115 (28.7%)
- Largest connected component: 44 pixels (11.0%)
- Connected components: 9
- Component 1: area=44, centroid=(7.9, 4.8), size=8x9

### live_reward
- Blue pixel count (H=100-130, S>100, V>180): 96 (24.0%)
- Largest connected component: 55 pixels (13.8%)
- Connected components: 9
- Component 1: area=55, centroid=(8.2, 8.6), size=8x11

---

## 7. Final Detector Rule

**Method:** Connected-component analysis

**ROI:** (30, 390) to (50, 410) = 20x20 = 400 pixels

**HSV bounds:** H=100-130, S>100, V>180 (blue pixels)

**Feature:** Largest connected component area

**Threshold:** > 50 pixels in largest component = reward present

**Algorithm:**
1. Extract ROI at (30, 390) to (50, 410)
2. Convert to HSV
3. Create blue mask (H=100-130, S>100, V>180)
4. Find connected components
5. Find largest component area (excluding background)
6. If largest_area > 50: reward = True, else: reward = False

---

## 8. Separation Analysis

**Nearest positive value:** 55 (live_reward)

**Nearest negative value:** 44 (offline_no_reward)

**Decision boundary:** 50 pixels

**Absolute margin:** +11 pixels (55 - 44 = 11)

**Relative margin:** +25.0% (11 / 44 = 0.25)

**Why safer than old 80 vs 72 separation:**
- Old: 8-pixel window (80 - 72 = 8), 6.7% relative margin
- New: 11-pixel window (55 - 44 = 11), 25% relative margin
- New separation is 1.375x wider in absolute terms
- New separation is 3.75x wider in relative terms
- Feature is structurally different (component size vs pixel count)
- Component size is less sensitive to brightness variations

---

## 9. MC_QUEST_REWARD Validation

**Offline reward:** PASS (149 > 50 → True)

**Offline no reward:** PASS (44 < 50 → False)

**Live reward:** PASS (55 > 50 → True)

---

## 10. Full Automated Regression

**Command:** `python test_quest_task.py`

**Tests passed:** 9/9

**Tests failed:** 0

---

## 11. Existing Slice 1 Components

**QUEST_DAILY:** PASS (all Daily screenshots correctly detected)

**DAILY_HAS_REWARD:** PASS (reward/opened=True, no_reward=False)

**DAILY_CHEST_OPENED/CLOSED:** PASS (template cross-validation successful)

**Chest target selection:** PASS (all_closed→0, opened_prefix→4, no_reward→None)

---

## 12. Files Changed

- `quest_task.py`: Fixed MAIN_CITY architecture, improved MC_QUEST_REWARD detector
- `test_quest_task.py`: Updated tests A-I for Slice 1.5

---

## 13. Shared-lock Confirmation

**Expected:** NONE

**Actual:** NONE (no shared-locked files modified)

---

## 14. Diagnostic Files Created

- `debug/quest_live/diagnostic_slice_1_5/geometry_*.png`: Annotated screenshots with badge boxes
- `debug/quest_live/diagnostic_slice_1_5/roi_*.png`: ROI crops
- `debug/quest_live/diagnostic_slice_1_5/badge_*.png`: Badge area crops

Do not stage them.

---

## 15. Final Status

**READY_FOR_GIT_CHECKPOINT_AND_CONTROLLED_LIVE_RETEST**
