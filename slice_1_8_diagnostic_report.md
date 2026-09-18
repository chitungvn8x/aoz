# Slice 1.8 Diagnostic Report

## Summary
- **Status:** DIAGNOSIS_COMPLETE
- **Root Cause:** live_validation.py uses HARDCODED coordinates instead of calling production detect_quest_button() method

---

## 1. Live Validation File Actually Executed

**Absolute path:** `D:\Automation AI Tool\AOZ_QUEST\live_validation.py`

---

## 2. QuestTask Module Actually Imported

**Absolute path:** `D:\Automation AI Tool\AOZ_QUEST\quest_task.py`

**Python module __file__ path:** `D:\Automation AI Tool\AOZ_QUEST\quest_task.py`

---

## 3. Current Git HEAD

**Commit:** `93a80458df4b2ae4cb490850e7d83736bfab9a72`

---

## 4. Production QUEST_BUTTON Implementation

**Function:** `QuestDetector.detect_quest_button()`

**Template:** `patterns/Quest/template_quest_button.png`

**Template dimensions:** 70x32 pixels

**ref_box:** ((0.2125, 0.9509), (0.3875, 1.0))

**Threshold:** 0.15 (standard TM_SQDIFF_NORMED)

**Return value structure:** `Tuple[bool, float, Optional[Tuple[int, int, int, int]]]`
- detected: True if QUEST_BUTTON detected
- score: Template matching score
- match_box: (x1, y1, x2, y2) bounding box

---

## 5. Production QUEST_BUTTON Result on live_0001_main_city.png

**Score:** 0.0056

**Box:** (85, 620) to (155, 652)

**Center:** (120, 636)

**Status:** PASS

---

## 6. live_validation.py Target-Resolution Implementation

**Function/path:** `main()` function, lines 288-296

**How target is produced:**

HARDCODED coordinates:
```python
# Resolve Quest action target
# Quest button is at (0, 374) to (46, 439) in MAIN_CITY
# Center: (23, 406)
quest_click_x, quest_click_y = 23, 406
```

**Does NOT call:** `detect_quest_button()`

**Does NOT call:** `_open_quest()`

**Uses:** Stale local logic with hardcoded coordinates

---

## 7. live_validation.py OFFLINE Result on the SAME Screenshot

**Box:** (0, 374) to (46, 439)

**Center:** (23, 406)

**Evidence:** Hardcoded values from lines 288-296 of live_validation.py

---

## 8. Comparison

**Production target:** (120, 636)

**Live utility target:** (23, 406)

**Same:** NO

**Difference:** 97 pixels in x, 230 pixels in y

---

## 9. Slice 1.7 Report Verification

**Previous claimed center:** (120, 636)

**Reproduced:** YES

**Production detector correctly returns:** (120, 636) on live_0001_main_city.png

**SLICE_1_7_PRODUCTION_DETECTOR_VALID = YES**

---

## 10. Wrong Target Root Cause

**Classification:** LIVE_VALIDATION_STALE_CODE + STALE_HARDCODED_COORDINATE

**Exact code evidence:**

`live_validation.py` lines 288-296:
```python
# Resolve Quest action target
# Quest button is at (0, 374) to (46, 439) in MAIN_CITY
# Center: (23, 406)
quest_click_x, quest_click_y = 23, 406
report.quest_click_x = quest_click_x
report.quest_click_y = quest_click_y

print("  Quest button target: (0, 374) to (46, 439)")
print("  Quest button center: (23, 406)")
print("  Click coordinate: (%d, %d)" % (quest_click_x, quest_click_y))
```

Also hardcoded in report printing (lines 96-97):
```python
print("  Action target box: (0, 374) to (46, 439)")
print("  Action target center: (23, 406)")
```

**Root cause:** live_validation.py was never updated to use the production `detect_quest_button()` method. It still contains the old hardcoded coordinates from Slice 1.6.

---

## 11. Import/Worktree Consistency

**live_validation.py path:** `D:\Automation AI Tool\AOZ_QUEST\live_validation.py`

**quest_task.py path:** `D:\Automation AI Tool\AOZ_QUEST\quest_task.py`

**duplicate module/path issue:** NO

**Import chain:**
- live_validation.py uses `sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))`
- Imports `from quest_task import QuestDetector, QuestTask, QuestConfig`
- Python resolves to `D:\Automation AI Tool\AOZ_QUEST\quest_task.py`

**No stale .pyc/__pycache__ issues detected.**

---

## 12. Diagnostic Files Created

- `debug/quest_live/diagnostic_slice_1_8/live_target_path_comparison.png`
- `debug/quest_live/diagnostic_slice_1_8/quest_button_template.png`
- `debug/quest_live/diagnostic_slice_1_8/quest_button_search_region_live.png`

Do not stage them.

---

## 13. Files Modified

**Expected:** NONE

**Actual:** NONE

---

## 14. Recommended Corrective Action

**Do NOT implement it in this Slice.**

**Required change:**

`live_validation.py` must be updated to call the production QUEST_BUTTON detector instead of using hardcoded coordinates.

**Specifically:**

1. In the `main()` function, after MC_QUEST_REWARD detection (around line 287), replace:
   ```python
   # Resolve Quest action target
   # Quest button is at (0, 374) to (46, 439) in MAIN_CITY
   # Center: (23, 406)
   quest_click_x, quest_click_y = 23, 406
   ```

   With:
   ```python
   # Detect QUEST_BUTTON using production detector
   quest_detected, quest_score, quest_box = detector.detect_quest_button(screenshot_bgr)
   
   if not quest_detected or quest_box is None:
       print("  QUEST_BUTTON not detected")
       report.result = "FAIL"
       report.result_reason = "QUEST_BUTTON not detected"
       report.print_report()
       return 1
   
   # Calculate click target from match box center
   quest_click_x = (quest_box[0] + quest_box[2]) // 2
   quest_click_y = (quest_box[1] + quest_box[3]) // 2
   ```

2. Update the report printing (lines 96-97) to use actual detected values instead of hardcoded text.

**Files to modify:**
- `live_validation.py` (Quest-owned, not shared-locked)

---

## 15. Final Status

**DIAGNOSIS_COMPLETE**
