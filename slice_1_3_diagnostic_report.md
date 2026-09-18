# Slice 1.3 Diagnostic Report

**Date:** 2026-09-16
**Branch:** `feature/quest-task`
**Scope:** Diagnostic-only investigation of two live false-negative issues

---

## 1. MAIN_CITY Result

| Item | Value |
|------|-------|
| Human semantic | MAIN_CITY |
| Detector result | False |
| Template used | `patterns/Navigator/frame_main_city.png` (400x652) |
| ref_box | `((0.1, 0.3834), (0.3, 0.4417))` |
| Search region | (40, 250) to (120, 288) = 80x38 pixels |
| Threshold | 0.15 |
| Best score | 0.3309 |
| Best match location | N/A (score above threshold) |

### Root Cause

**STALE_TEMPLATE + WRONG_APPROACH**

The MAIN_CITY detector in `quest_task.py` uses an incorrect approach:

1. The template (`frame_main_city.png`) is the full 400x652 screenshot
2. The search region extracted via `ref_box` is only 80x38 pixels
3. `cv2.matchTemplate` is called with template > image, which produces invalid results
4. The resulting score (0.3309) is above the 0.15 threshold

The correct Navigator approach (in `aooutils/Navigator.py`) uses `get_box()` to extract the pattern from the reference screenshot, then searches for that pattern in the full live screenshot. The QuestTask implementation reversed this logic.

---

## 2. MAIN_CITY Diagnostic Evidence

| File | Description |
|------|-------------|
| `debug/quest_live/diagnostic_slice_1_3/main_city_search_region.png` | The 80x38 ref_box crop from live screenshot |
| `debug/quest_live/diagnostic_slice_1_3/main_city_match_annotated.png` | Annotated screenshot showing ref_box and match location |

---

## 3. MC_QUEST_REWARD Offline Reward

| Item | Value |
|------|-------|
| Screenshot | `new_parterns/screen_main_city_quest_reward_available_01.png` |
| Dimensions | 400x652 |
| ROI | (25, 390) to (55, 415) = 30x25 pixels |
| HSV bounds | H=100-130, S>100, V>180 |
| Qualifying pixels | 246 |
| Threshold | 160 |
| Decision | QUEST_HAS_REWARD = True |

---

## 4. MC_QUEST_REWARD Offline No-Reward

| Item | Value |
|------|-------|
| Screenshot | `new_parterns/screen_main_city_quest_no_reward_01.png` |
| Dimensions | 400x652 |
| ROI | (25, 390) to (55, 415) = 30x25 pixels |
| HSV bounds | H=100-130, S>100, V>180 |
| Qualifying pixels | 160 |
| Threshold | 160 |
| Decision | QUEST_HAS_REWARD = False (160 not > 160) |

---

## 5. MC_QUEST_REWARD Live

| Item | Value |
|------|-------|
| Screenshot | `debug/quest_live/live_0001_main_city.png` |
| Dimensions | 400x652 |
| ROI | (25, 390) to (55, 415) = 30x25 pixels |
| HSV bounds | H=100-130, S>100, V>180 |
| Qualifying pixels | 112 |
| Threshold | 160 |
| Decision | QUEST_HAS_REWARD = False |

---

## 6. Geometry Comparison

| Element | Offline Reward | Live | Delta |
|---------|---------------|------|-------|
| Quest button center | (30, 415) | (30, 418) | dx=0, dy=3 |
| Quest button bounding box | (0, 380)-(60, 450) | (5, 390)-(55, 447) | Shifted |
| ROI center | (40, 402) | (40, 402) | Same |
| Bottom nav bar | Present | Present | Same |

The Quest button is at approximately the same position in both screenshots. The ROI coordinates are identical.

---

## 7. Color Comparison

### Badge Region Analysis (y=370-400, x=0-60)

| Screenshot | Bright Blue Pixels |
|------------|-------------------|
| offline_reward | 214 |
| offline_no_reward | 112 |
| live | 48 |

### Key Finding

The live screenshot has significantly fewer bright blue pixels in the badge region (48 vs 214 for offline_reward). This is because:

1. The live screenshot shows a **different UI state** - there's a "Confirm recalling your Troops?" dialog overlay
2. The dialog partially obscures the Quest button area
3. The visible Quest button appears to have a reward badge, but the ROI coordinates don't capture it correctly due to the dialog overlay

### Representative HSV Values

**Offline reward badge area:**
- High saturation blue pixels: HSV H=104-120, S=100-250, V=150-255
- Many qualifying pixels in the 180+ V range

**Live badge area:**
- Fewer high-saturation blue pixels
- Many pixels have V < 180 (below threshold)
- The visible badge appears to be at a slightly different position or partially obscured

---

## 8. Root Cause Classification

### MAIN_CITY

**Primary:** `STALE_TEMPLATE`
**Secondary:** `WRONG_APPROACH`

The QuestTask implementation uses the full 400x652 template against an 80x38 search region, which is incorrect. The correct approach is to extract the pattern from the reference screenshot and search for it in the full live screenshot.

### MC_QUEST_REWARD

**Primary:** `WRONG_ROI`
**Secondary:** `COLOR_RANGE_MISMATCH`

The ROI coordinates (25, 390) to (55, 415) capture the Quest button icon area, but the actual reward badge may be at a slightly different position in the live screenshot. The live screenshot shows:
- Only 48 bright blue pixels in the badge region (vs 214 for offline)
- The badge appears to be partially obscured by a dialog overlay
- The current HSV bounds (V>180) may be too restrictive for the live badge

---

## 9. Recommended Next Action

**D. More source/live evidence is required.**

Reasons:
1. The MAIN_CITY false negative is caused by an incorrect implementation approach in `quest_task.py` - this is a Quest-owned fix
2. The MC_QUEST_REWARD false negative may be caused by:
   - Dialog overlay obscuring the badge in the live screenshot
   - Slightly different badge position in the live UI
   - HSV bounds that are too restrictive
3. Need to capture a clean MAIN_CITY screenshot without dialog overlays to properly validate the MC_QUEST_REWARD detector

---

## 10. Files Modified

**Expected:** NONE

Confirmed: No files were modified during this diagnostic.

---

## 11. Diagnostic Files Created

| File | Description |
|------|-------------|
| `debug/quest_live/diagnostic_slice_1_3/main_city_search_region.png` | 80x38 ref_box crop from live screenshot |
| `debug/quest_live/diagnostic_slice_1_3/main_city_template.png` | Full 400x652 MAIN_CITY template |
| `debug/quest_live/diagnostic_slice_1_3/main_city_match_annotated.png` | Annotated screenshot with ref_box and match |
| `debug/quest_live/diagnostic_slice_1_3/mc_reward_roi_offline_reward.png` | ROI crop from offline reward screenshot |
| `debug/quest_live/diagnostic_slice_1_3/mc_reward_roi_offline_no_reward.png` | ROI crop from offline no-reward screenshot |
| `debug/quest_live/diagnostic_slice_1_3/mc_reward_roi_live.png` | ROI crop from live screenshot |
| `debug/quest_live/diagnostic_slice_1_3/mc_reward_mask_offline_reward.png` | HSV mask from offline reward |
| `debug/quest_live/diagnostic_slice_1_3/mc_reward_mask_offline_no_reward.png` | HSV mask from offline no-reward |
| `debug/quest_live/diagnostic_slice_1_3/mc_reward_mask_live.png` | HSV mask from live screenshot |

---

## 12. Final Diagnostic Status

**DIAGNOSIS_COMPLETE**

Two independent root causes identified:

1. **MAIN_CITY false negative:** QuestTask uses incorrect template matching approach (template > search region). Fix: Extract pattern from reference screenshot, search in full live screenshot.

2. **MC_QUEST_REWARD false negative:** Live screenshot has dialog overlay obscuring badge, and ROI/HSV bounds may need adjustment for live UI state. Fix: Capture clean MAIN_CITY screenshot, potentially adjust ROI or HSV bounds.

Both fixes are Quest-owned and do not require shared changes.
