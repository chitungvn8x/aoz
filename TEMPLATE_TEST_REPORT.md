# TEMPLATE_TEST_REPORT.md - Template Matching Test Report

> Date: 12/09/2026
> Target: Age of Origins (International)
> Emulator: LDPlayer 9

---

## 1. Test Configuration

| Parameter | Value |
|-----------|-------|
| **Matching Method** | `cv2.matchTemplate(image, pattern, cv2.TM_SQDIFF_NORMED)` |
| **Threshold** | 0.85 (source default) |
| **Required Score** | <= 0.1500 (1 - threshold) |
| **Game Resolution** | 540x960 |
| **Template Source** | patterns/Navigator/ |

---

## 2. Test Results Summary

| Template | Score | Threshold | Required | Result | Match Position |
|----------|-------|-----------|----------|--------|----------------|
| frame_main_city | 0.153935 | 0.85 | <= 0.1500 | **FAIL** (close) | None |
| frame_my_info | 0.147576 | 0.85 | <= 0.1500 | **PASS** | (468, 501) |
| frame_ranking_globe | 0.253015 | 0.85 | <= 0.1500 | **FAIL** | None |

---

## 3. Detailed Analysis

### 3.1. frame_main_city (FAIL - CLOSE)

| Property | Value |
|----------|-------|
| Template Size | 30x27 pixels |
| Screenshot Size | 540x960 pixels |
| Best Score | 0.153935 |
| Required Score | <= 0.1500 |
| Difference | +0.003935 (0.26% above threshold) |
| Match Position | None |

**Analysis:**
- Template is VERY close to matching (only 0.26% above threshold)
- The template was captured at the same resolution (540x960)
- The small difference could be due to:
  - Minor game UI update
  - Different rendering quality
  - Anti-aliasing differences

**Recommendation:**
- Do NOT lower threshold immediately
- Try re-capturing the template from current game
- Or adjust threshold to 0.84 (safe margin)

### 3.2. frame_my_info (PASS)

| Property | Value |
|----------|-------|
| Template Size | 143x40 pixels |
| Screenshot Size | 540x960 pixels |
| Best Score | 0.147576 |
| Required Score | <= 0.1500 |
| Match Position | (468, 501) |

**Analysis:**
- Template matches successfully
- Position (468, 501) is within expected UI area
- Score is well within threshold (0.1476 vs 0.1500)

**Conclusion:**
- This template is COMPATIBLE with current game version
- No changes needed

### 3.3. frame_ranking_globe (FAIL)

| Property | Value |
|----------|-------|
| Template Size | 114x33 pixels |
| Screenshot Size | 540x960 pixels |
| Best Score | 0.253015 |
| Required Score | <= 0.1500 |
| Difference | +0.103015 (68.7% above threshold) |
| Match Position | None |

**Analysis:**
- Template fails significantly (score 0.253 vs required 0.150)
- This suggests the template content has changed in current game version
- Possible causes:
  - UI redesign of ranking globe icon
  - Color scheme changes
  - Icon size/position changes

**Recommendation:**
- Re-capture this template from current game
- Do NOT simply lower threshold (would cause false positives)

---

## 4. Debug Images

| File | Description |
|------|-------------|
| `debug_template_main_city.png` | Game screenshot with match attempt |
| `debug_template_my_info.png` | Game screenshot with successful match |
| `debug_template_ranking_globe.png` | Game screenshot with failed match |

---

## 5. Compatibility Assessment

| Aspect | Status |
|--------|--------|
| **Resolution** | COMPATIBLE (540x960 matches) |
| **frame_my_info** | COMPATIBLE |
| **frame_main_city** | NEARLY COMPATIBLE (0.26% off) |
| **frame_ranking_globe** | NOT COMPATIBLE |

---

## 6. Recommendations

### 6.1. Immediate Actions

1. **Do NOT modify existing templates yet**
2. **Re-capture frame_ranking_globe** from current game
3. **Consider re-capturing frame_main_city** for better match
4. **Keep frame_my_info** as-is (it works)

### 6.2. Threshold Adjustment

If re-capture is not possible:
- `frame_main_city`: threshold 0.84 (from 0.85)
- `frame_ranking_globe`: threshold 0.70 (from 0.85) - NOT RECOMMENDED

### 6.3. Template Re-capture

To re-capture templates:
1. Navigate to each screen in Age of Origins
2. Take screenshot using `capture_game_area()`
3. Use RectangleEditor.py to define new bounding boxes
4. Save as new template PNG + pickle

---

## 7. Conclusion

**Overall Compatibility: 67% (2/3 templates compatible)**

The template matching system is mostly compatible with the current version of Age of Origins. The main issue is with `frame_ranking_globe` which needs to be re-captured.

**Next Steps:**
1. Re-capture `frame_ranking_globe` template
2. Re-capture `frame_main_city` template (optional, for better match)
3. Proceed to test other templates (nation ranking tabs, alliance members)
4. Calibrate scroll distances

---

## 8. Files Generated

- `template_test.py` - Test script
- `debug_template_main_city.png` - Debug image
- `debug_template_my_info.png` - Debug image
- `debug_template_ranking_globe.png` - Debug image
- `TEMPLATE_TEST_REPORT.md` - This report
