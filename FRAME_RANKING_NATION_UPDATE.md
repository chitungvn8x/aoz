# FRAME_RANKING_NATION UPDATE REPORT

> Date: 12/09/2026
> Target: Age of Origins (International) on LDPlayer 9

---

## 1. Summary

| Item | Value |
|------|-------|
| Template | `frame_ranking_nation.png` |
| Old Size | 504x927 |
| New Size | 540x960 |
| Old Ref Box | `nation_ranking` at (310,86)-(435,119) = 125x33 |
| New Ref Box | `nation_ranking` at (272,55)-(520,103) = 248x48 |
| Status | **PASS** |

---

## 2. Old Template Analysis

### 2.1. Old Ref Box (nation_ranking)

**Normalized:** `((0.6161, 0.0938), (0.8644, 0.1288))`

**Pixel (504x927):** (310,86)-(435,119) = 125x33

**Semantic:** Tab button "Nation Ranking" on Ranking screen

### 2.2. Old Boxes

| Box | Normalized | Pixel (504x927) | Semantic |
|-----|------------|-----------------|----------|
| `globe_ranking` | ((0.1402, 0.0975), (0.3655, 0.13)) | (70,90)-(184,120) | Exit to Globe Ranking |
| `nation_ranking` | ((0.6161, 0.0938), (0.8644, 0.1288)) | (310,86)-(435,119) | Ref box for detection |

---

## 3. New Template Update

### 3.1. Source

**File:** `new_parterns/screen_ranking_nation_01.png`
**Size:** 542x995 (full window) -> 540x960 (game area extracted)

### 3.2. New Ref Box (nation_ranking)

**Normalized:** `((0.5037, 0.0573), (0.9630, 0.1073))`

**Pixel (540x960):** (272,55)-(520,103) = 248x48

**Semantic:** Tab button "Nation Ranking" (active tab, right side)

### 3.3. New Exit Box (globe_ranking)

**Normalized:** `((0.0315, 0.0583), (0.4926, 0.1073))`

**Pixel (540x960):** (17,56)-(266,103) = 249x47

**Semantic:** Tab button "Globe Ranking" (inactive tab, left side) - Exit to go back

### 3.4. New Boxes

| Box | Normalized | Pixel (540x960) | Center | Semantic |
|-----|------------|-----------------|--------|----------|
| `nation_ranking` | ((0.5037, 0.0573), (0.9630, 0.1073)) | (272,55)-(520,103) | (396,79) | Ref box (detection) |
| `globe_ranking` | ((0.0315, 0.0583), (0.4926, 0.1073)) | (17,56)-(266,103) | (141,79) | Exit to Globe Ranking |

---

## 4. Test Results

### 4.1. Test on Source Screenshot

```
Ref Pattern Size: 248x48
Score: 0.000000
Position: (272, 55)
In Box: True
Result: PASS
```

### 4.2. Cross-Screen Test (Main City)

```
Score: 0.381019
In Box: False
Result: FAIL (correct - not on Ranking Nation screen)
```

---

## 5. Files Changed

### 5.1. Updated Files

- `patterns/Navigator/frame_ranking_nation.png` - New template (540x960)
- `patterns/Navigator/frame_ranking_nation.pickle` - Updated boxes

### 5.2. Backup Files

- `patterns/Navigator/bak_ranking_nation/frame_ranking_nation.png` - Old template (504x927)
- `patterns/Navigator/bak_ranking_nation/frame_ranking_nation.pickle` - Old pickle

### 5.3. Debug Files

- `new_parterns/debug_ranking_nation_all_boxes.png` - All boxes on template
- `new_parterns/debug_ranking_nation_tabs.png` - Tab button analysis
- `new_parterns/debug_ranking_nation_landmarks.png` - Potential landmarks

---

## 6. Rollback

If issues arise, restore from backup:
```
copy patterns\Navigator\bak_ranking_nation\* patterns\Navigator\
```

---

## 7. Templates Updated Summary

| Template | Size | Ref Box | Status |
|----------|------|---------|--------|
| `frame_main_city` | 540x960 | event_menu | ✅ PASS |
| `frame_my_info` | 540x960 | ranking | ✅ PASS |
| `frame_ranking_globe` | 540x960 | globe_ranking | ✅ PASS |
| `frame_ranking_nation` | 540x960 | nation_ranking | ✅ PASS |

**Remaining:**
- ❌ `frame_exit` (504x927)
- ❌ `frame_event_menu` (536x927)

---

## 8. Conclusion

frame_ranking_nation has been successfully updated:
- Full screenshot (540x960) as frame image
- Updated `nation_ranking` ref_box to match new UI position
- Updated `globe_ranking` exit box for navigation
- Detection works correctly on source screenshot
- Cross-screen test confirms no false positives

**Status: COMPLETE**
