# NAVIGATOR_TEMPLATE_UPDATE.md - Cap nhat Template Navigator

> Date: 12/09/2026
> Target: Age of Origins (International) on LDPlayer 9

---

## 1. Summary

| Template | Old Size | New Size | Old Score | New Score (Screenshot 1) | New Score (Screenshot 2) | Status |
|----------|----------|----------|-----------|--------------------------|--------------------------|--------|
| `frame_main_city` | 504x927 | 540x960 | 0.1539 | 0.0000 | 0.0023 | PASS |
| `frame_ranking_globe` | 504x927 | 540x960 | 0.2530 | 0.0000 | 0.2622 | PARTIAL |

---

## 2. Architecture Fix

### 2.1. Problem Identified

The previous update incorrectly set `event_menu` and `globe_ranking` boxes to `((0,0),(1,1))`, which is wrong because:

1. **Frame.__init__** loads full screenshot from `frame_<name>.png`
2. **Frame.__init__** loads normalized boxes from pickle
3. **Frame.__init__** crops `ref_pattern = get_box(screenshot, ref_box)`
4. **MoverClick** uses `frame.boxes[exit_name]` to click

Therefore:
- `event_menu` and `globe_ranking` are used for BOTH detection AND navigation
- They cannot be `((0,0),(1,1))` (entire image)

### 2.2. Correct Design

```
frame_<name>.png = FULL screenshot (540x960)
frame_<name>.pickle = normalized boxes for:
  - ref_box (for detection)
  - exit boxes (for navigation)
```

---

## 3. Files Changed

### 3.1. frame_main_city

**File:** `patterns/Navigator/frame_main_city.png`
- Size: 540x960 (FULL screenshot)
- Source: `new_parterns/game_main_city.png`

**File:** `patterns/Navigator/frame_main_city.pickle`
```python
{
    'rectangles': {
        'event_menu': ((0.0463, 0.6344), (0.1056, 0.6625)),  # px (25,609)-(57,636)
        'my_info': ((0.8667, 0.9406), (0.9796, 0.9760)),     # px (468,903)-(529,937)
        'map_menu': ((0.0315, 0.9042), (0.1907, 0.9844)),    # px (17,868)-(103,945)
    }
}
```

### 3.2. frame_ranking_globe

**File:** `patterns/Navigator/frame_ranking_globe.png`
- Size: 540x960 (FULL screenshot)
- Source: `new_parterns/game_ranking_globe.png`

**File:** `patterns/Navigator/frame_ranking_globe.pickle`
```python
{
    'rectangles': {
        'globe_ranking': ((0.1444, 0.0948), (0.3685, 0.1302)),  # px (77,91)-(199,125)
        'nation_ranking': ((0.6259, 0.0948), (0.8574, 0.1281)), # px (338,91)-(463,122)
    }
}
```

---

## 4. Normalized Coordinates

### 4.1. frame_main_city

| Box | Normalized | Pixel (540x960) | Center |
|-----|------------|-----------------|--------|
| `event_menu` | ((0.0463, 0.6344), (0.1056, 0.6625)) | (25,609)-(57,636) | (41,622) |
| `my_info` | ((0.8667, 0.9406), (0.9796, 0.9760)) | (468,903)-(529,937) | (498,920) |
| `map_menu` | ((0.0315, 0.9042), (0.1907, 0.9844)) | (17,868)-(103,945) | (60,906) |

### 4.2. frame_ranking_globe

| Box | Normalized | Pixel (540x960) | Center |
|-----|------------|-----------------|--------|
| `globe_ranking` | ((0.1444, 0.0948), (0.3685, 0.1302)) | (77,91)-(199,125) | (138,108) |
| `nation_ranking` | ((0.6259, 0.0948), (0.8574, 0.1281)) | (338,91)-(463,122) | (400,106) |

---

## 5. Test Results

### 5.1. Test Method
- Method: `cv2.TM_SQDIFF_NORMED`
- Threshold: 0.85 (score must be <= 0.1500 to PASS)

### 5.2. Screenshot 1 (Same as source)

**frame_main_city:**
```
Pattern: event_menu (32x27)
Score: 0.000000
Position: (25, 609)
Result: PASS
```

**frame_ranking_globe:**
```
Pattern: globe_ranking (122x34)
Score: 0.000000
Position: (77, 91)
Result: PASS
```

### 5.3. Screenshot 2 (Different capture)

**frame_main_city:**
```
Pattern: event_menu (32x27)
Score: 0.002296
Position: (26, 609)
Result: PASS
```

**frame_ranking_globe:**
```
Pattern: globe_ranking (122x34)
Score: 0.262217
Position: (200, 818)
Result: FAIL
```

### 5.4. Analysis

- **frame_main_city**: Works consistently across screenshots
- **frame_ranking_globe**: Fails on second screenshot
  - Possible cause: Game state changed (different screen)
  - Or: UI elements moved slightly
  - Need to verify the game was on Ranking Globe screen for both captures

---

## 6. Debug Files

- `new_parterns/debug_main_city_all_boxes.png` - All boxes on Main City
- `new_parterns/debug_ranking_globe_all_boxes.png` - All boxes on Ranking Globe
- `new_parterns/test_live_screenshot.png` - Live screenshot 1
- `new_parterns/test_live_screenshot_2.png` - Live screenshot 2
- `patterns/Navigator/bak_phase4c/` - Backup of previous state

---

## 7. Rollback

If issues arise, restore from backup:
```
copy patterns\Navigator\bak_phase4c\* patterns\Navigator\
```

---

## 8. Next Steps

1. **Verify game state** - Ensure both screenshots were taken on the correct screens
2. **Capture more screenshots** - Test on different game states
3. **Adjust boxes if needed** - Fine-tune coordinates based on actual UI
4. **Test Navigator.py** - Verify the updated templates work with actual navigation

---

## 9. Conclusion

The Navigator templates have been updated with the correct architecture:
- Full screenshots (540x960) as frame images
- Proper normalized boxes for detection and navigation
- Cross-test shows frame_main_city works consistently
- frame_ranking_globe needs further verification

**Status: PARTIAL COMPLETE**
