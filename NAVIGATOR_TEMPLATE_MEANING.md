# NAVIGATOR_TEMPLATE_MEANING.md - Phan tich semantic Navigator Templates

> Date: 12/09/2026
> Target: Age of Origins (International)

---

## 1. frame_main_city

### 1.1. Template Information

| Property | Value |
|----------|-------|
| **Image File** | `patterns/Navigator/frame_main_city.png` |
| **Pickle File** | `patterns/Navigator/frame_main_city.pickle` |
| **Image Size** | 504x927 pixels (BlueStacks resolution) |
| **Boxes Defined** | `my_info`, `map_menu`, `event_menu` |

### 1.2. Semantic Meaning

**Frame Name:** `main_city`

**Purpose in Navigator.py:**
- Xác nhận người chơi đang ở **Main City screen** (màn hình chính)
- Được dùng làm `start_frame` và `current_frame` mặc định

**Cách hoạt động:**
```python
# Navigator.py line 67
frame_main_city = Frame("main_city", "event_menu")

# Navigator.py line 92
self.start_frame = frame_main_city
self.current_frame = frame_main_city
```

**Ref Box used for matching:** `event_menu`

### 1.3. Box Definitions

| Box Name | Normalized Coordinates | Pixel Coordinates | Mô tả |
|----------|------------------------|-------------------|-------|
| `my_info` | ((0.867, 0.94), (0.979, 0.976)) | (437, 872)-(494, 905) | Góc phải dưới - Avatar/Profile |
| `map_menu` | ((0.032, 0.905), (0.193, 0.985)) | (16, 839)-(97, 913) | Góc trái dưới - Map/Menu button |
| `event_menu` | ((0.048, 0.635), (0.108, 0.664)) | (24, 589)-(54, 615) | **TEMPLATE dùng để detect** |

### 1.4. Ref Pattern Analysis

**Pattern:** `event_menu` box
- **Size:** 30x27 pixels
- **Position:** Left side, ~63% from top
- **Vị trí trên Main City screen:** Bên trái, giữa màn hình

**Semantic:** Icon/按钮 đại diện cho Event Menu trên Main City screen

### 1.5. Flow trong Navigator

```
frame_main_city:
  - Exit "exit": -> frame_exit (via MoverKeyboard "{ESC}")
  - Exit "my_info": -> frame_my_info (via MoverClick on "my_info" box)
  - Exit "event_menu": -> frame_event_menu (via MoverClick on "event_menu" box)
```

### 1.6. Debug Image

`debug_frame_main_city_old.png` - Hiển thị:
- Ảnh gốc 504x927 với green box đánh dấu `event_menu` region
- Ảnh zoom 5x của pattern để xem rõ chi tiết

---

## 2. frame_ranking_globe

### 2.1. Template Information

| Property | Value |
|----------|-------|
| **Image File** | `patterns/Navigator/frame_ranking_globe.png` |
| **Pickle File** | `patterns/Navigator/frame_ranking_globe.pickle` |
| **Image Size** | 504x927 pixels (BlueStacks resolution) |
| **Boxes Defined** | `globe_ranking`, `nation_ranking` |

### 2.2. Semantic Meaning

**Frame Name:** `ranking_globe`

**Purpose in Navigator.py:**
- Xác nhận người chơi đang ở **Global Ranking screen**
- Màn hình hiển thị bảng xếp hạng toàn cầu

**Cách hoạt động:**
```python
# Navigator.py line 70
frame_ranking_globe = Frame("ranking_globe", "globe_ranking")
```

**Ref Box used for matching:** `globe_ranking`

### 2.3. Box Definitions

| Box Name | Normalized Coordinates | Pixel Coordinates | Mô tả |
|----------|------------------------|-------------------|-------|
| `globe_ranking` | ((0.145, 0.095), (0.370, 0.131)) | (73, 88)-(186, 121) | **TEMPLATE dùng để detect** - Tab "Globe Ranking" |
| `nation_ranking` | ((0.628, 0.095), (0.860, 0.128)) | (316, 88)-(433, 119) | Tab "Nation Ranking" |

### 2.4. Ref Pattern Analysis

**Pattern:** `globe_ranking` box
- **Size:** 114x33 pixels
- **Position:** Top-left area, ~10% from top
- **Vị trí trên Ranking screen:** Tab buttons ở trên cùng

**Semantic:** Tab button "Globe Ranking" trên màn hình Global Ranking

### 2.5. Flow trong Navigator

```
frame_ranking_globe:
  - Exit "ranking_nation": -> frame_ranking_nation (via MoverClick on "nation_ranking" box)
  - Exit "my_info": -> frame_my_info (via MoverKeyboard "{ESC}")
```

### 2.6. Debug Image

`debug_frame_ranking_globe_old.png` - Hiển thị:
- Ảnh gốc 504x927 với red box đánh dấu `globe_ranking` region
- Ảnh zoom 5x của pattern để xem rõ chi tiết

---

## 3. Summary: Semantic Mapping

| Frame | Template Used | Detects | Position |
|-------|---------------|---------|----------|
| `main_city` | `event_menu` (30x27) | Main City screen | Left side, 63% from top |
| `ranking_globe` | `globe_ranking` (114x33) | Global Ranking screen | Top-left, 10% from top |

---

## 4. Requirements for New Templates

### 4.1. frame_main_city

**Cần screenshot từ:** Main City screen (màn hình chính có thanh công cụ bên trái)

**Pattern cần crop:** Icon Event Menu bên trái màn hình

**Kích thước mẫu:** ~30x27 pixels (tại 540x960 sẽ là ~32x28)

### 4.2. frame_ranking_globe

**Cần screenshot từ:** Global Ranking screen (màn hình bảng xếp hạng)

**Pattern cần crop:** Tab button "Globe Ranking" ở trên cùng

**Kích thước mẫu:** ~114x33 pixels (tại 540x960 sẽ là ~121x35)

---

## 5. HƯỚNG DẪN CHO NGƯỜI DÙNG

### Bước 1: Chuẩn bị
- Mở LDPlayer với Age of Origins
- Đảm bảo game đang ở Main City screen

### Bước 2: Chụp screenshot Main City
- Click "Take Screenshot" trong web GUI
- Lưu file với tên `screenshot_main_city.png`
- Gửi file cho tôi

### Bước 3: Navigate đến Global Ranking
- Mở menu → vào Ranking → chọn Globe Ranking
- Đảm bảo đang ở Global Ranking screen

### Bước 4: Chụp screenshot Global Ranking
- Click "Take Screenshot" trong web GUI
- Lưu file với tên `screenshot_ranking_globe.png`
- Gửi file cho tôi

### Bước 5: Tôi sẽ làm gì
- Crop template mới từ screenshot
- Test với TM_SQDIFF_NORMED threshold 0.85
- Chỉ cập nhật file nếu PASS

---

## 6. Files Generated

- `NAVIGATOR_TEMPLATE_MEANING.md` - File này
- `debug_frame_main_city_old.png` - Debug image template cũ
- `debug_frame_ranking_globe_old.png` - Debug image template cũ
