# FRAME_MY_INFO UPDATE REPORT

> Date: 12/09/2026
> Target: Age of Origins (International) on LDPlayer 9

---

## 1. Summary

| Item | Value |
|------|-------|
| Template | `frame_my_info.png` |
| Old Size | 504x927 |
| New Size | 540x960 |
| Old Ref Box | `ranking` at (20,444)-(163,484) = 143x40 |
| New Ref Box | `ranking` at (8,399)-(173,444) = 165x45 |
| Status | **PASS** |

---

## 2. Old Template Analysis

### 2.1. Old Ref Box (ranking)

**Normalized:** `((0.0414, 0.48), (0.3241, 0.5225))`

**Pixel (504x927):** (20,444)-(163,484) = 143x40

**Semantic:** Tab/button "Ranking" on My Info screen

### 2.2. Old Boxes

| Box | Normalized | Pixel (504x927) |
|-----|------------|-----------------|
| `ranking` | ((0.0414, 0.48), (0.3241, 0.5225)) | (20,444)-(163,484) |
| `nation` | ((0.7747, 0.1413), (0.9655, 0.1675)) | (390,130)-(486,155) |
| `name` | ((0.3517, 0.1063), (0.5977, 0.1263)) | (177,98)-(301,117) |
| `account` | ((0.8138, 0.9163), (0.9080, 0.9688)) | (410,849)-(457,898) |
| `stats` | ((0.0782, 0.9213), (0.1908, 0.9763)) | (39,853)-(96,904) |

---

## 3. New Template Update

### 3.1. Source

**File:** `new_parterns/screenshot_my_info.png`
**Size:** 542x995 (full window) -> 540x960 (game area extracted)

### 3.2. New Ref Box (ranking)

**Normalized:** `((0.0148, 0.4156), (0.3204, 0.4625))`

**Pixel (540x960):** (8,399)-(173,444) = 165x45

**Semantic:** Tab/button "Ranking" on My Info screen (same UI element, updated position)

### 3.3. New Boxes

| Box | Normalized | Pixel (540x960) | Center |
|-----|------------|-----------------|--------|
| `ranking` | ((0.0148, 0.4156), (0.3204, 0.4625)) | (8,399)-(173,444) | (90,421) |
| `nation` | ((0.7747, 0.1413), (0.9655, 0.1675)) | (418,135)-(521,160) | (469,147) |
| `name` | ((0.3517, 0.1063), (0.5977, 0.1263)) | (189,102)-(322,121) | (255,111) |
| `account` | ((0.8138, 0.9163), (0.9080, 0.9688)) | (439,879)-(490,930) | (464,904) |
| `stats` | ((0.0782, 0.9213), (0.1908, 0.9763)) | (42,884)-(103,937) | (72,910) |

---

## 4. Test Results

### 4.1. Test on Source Screenshot

```
Score: 0.000000
Position: (8, 399)
In Box: True
Result: PASS
```

### 4.2. Test on Live Game (My Info Screen)

```
Score: 0.000000
Position: (9, 399)
In Box: True
Result: PASS
```

### 4.3. Cross-Screen Test (Main City)

```
Score: 0.341686
Position: (271, 619)
In Box: False
Result: FAIL (correct - not on My Info screen)
```

---

## 5. Files Changed

### 5.1. Updated Files

- `patterns/Navigator/frame_my_info.png` - New template (540x960)
- `patterns/Navigator/frame_my_info.pickle` - Updated boxes

### 5.2. Backup Files

- `patterns/Navigator/bak_my_info/frame_my_info.png` - Old template (504x927)
- `patterns/Navigator/bak_my_info/frame_my_info.pickle` - Old pickle

### 5.3. Debug Files

- `new_parterns/debug_my_info_all_boxes.png` - All boxes on template
- `new_parterns/debug_my_info_grid.png` - Grid overlay
- `new_parterns/debug_my_info_landmarks.png` - Potential landmarks
- `new_parterns/debug_my_info_candidates.png` - Landmark candidates
- `new_parterns/landmark_*.png` - Individual landmark regions

---

## 6. Rollback

If issues arise, restore from backup:
```
copy patterns\Navigator\bak_my_info\* patterns\Navigator\
```

---

## 7. Conclusion

frame_my_info has been successfully updated:
- Full screenshot (540x960) as frame image
- Updated `ranking` ref_box to match new UI position
- Detection works correctly on source screenshot and live game
- Cross-screen test confirms no false positives

**Status: COMPLETE**
