# SOURCE_ANALYSIS.md - Phân tích toàn bộ source code AOZ

> Ngày phân tích: 12/09/2026

---

## 1. Entry Point

**File:** `main.py` (dòng 694-696)

```python
if __name__ == "__main__":
    main()
```

`main()` → `op_pywinauto()` (dòng 689)

Chương trình khởi động bằng cách:
1. Kết nối tới BlueStacks emulator qua `pywinauto.Application().connect()`
2. Tạo cửa sổ tkinter GUI
3. Chạy `root.mainloop()` chờ người dùng bấm nút

---

## 2. Tất cả module chính và chức năng

| Module | File | Chức năng |
|--------|------|-----------|
| **main** | `main.py` | Entry point, GUI tkinter, điều phối việc trích xuất ranking |
| **utils** | `utils.py` | Utility chung: image processing, template matching, mouse/keyboard/scroll, box operations, date helpers |
| **processRankingPage** | `processRankingPage.py` | Phân tích screenshot trang ranking, trích xuất rank/name/alliance/score từ mỗi cell |
| **processAllianceMembersPage** | `processAllianceMembersPage.py` | Phân tích trang thành viên liên minh, trích xuất city stats (BP, kills, losses, merit...) |
| **aooutils.ocr** | `aooutils/ocr.py` | Tất cả OCR readers dựa trên EasyOCR (số lớn, số nhỏ, text, rank, tên liên minh, merit progression, luxuriousness) |
| **aooutils.image** | `aooutils/image.py` | Image utility: trim, pad, grayscale, rescale, find_max_pattern, find_leftest_pattern |
| **aooutils.Navigator** | `aooutils/Navigator.py` | Hệ thống điều hướng BFS giữa các frame trong game |
| **pocGUI** | `pocGUI.py` | Web GUI (pywebview) cho việc insert/merge dữ liệu vào DB |
| **insertRankingsToDB** | `insert_rankings_to_db.py` | Logic merge + insert dữ liệu ranking vào SQLite DB |
| **nation_ranking_processing** | `nation_ranking_processing.py` | Merge dữ liệu ranking theo tên commander/alliance cross-ranking |
| **report** | `report.py` | Tạo báo cáo HTML với DataTables, graph progression |
| **clean_db** | `clean_db.py` | Dọn dẹp DB: xóa commander không cập nhật trong N tháng |
| **void_stats** | `void_stats.py` | Tính toán thống kê sự kiện Void |
| **RectangleEditor** | `RectangleEditor.py` | Tool tkinter để vẽ rectangle regions trên ảnh (dùng cho calibration) |
| **Log** | `Log.py` | HTML logger ghi lại quá trình merge/debug |

---

## 3. Phần code phụ thuộc BlueStacks

Toàn bộ tương tác với emulator đều đi qua **pywinauto** kết nối với BlueStacks:

### 3.1. Kết nối BlueStacks
- `main.py:1` — Đường dẫn cứng:
  ```python
  bluestack_path = r'C:\Program Files\BlueStacks_nxt\HD-Player.exe'
  ```
- `main.py:524` — Kết nối process:
  ```python
  app = Application().connect(path=bluestack_path)
  ```
- `main.py:525` — Lấy window:
  ```python
  dlg = app.top_window()
  ```

### 3.2. Kích thước cửa sổ
- `main.py:535-538` — Set size BlueStacks window:
  ```python
  winsize = (504, 927)
  dlg.set_focus()
  dlg.move_window(x=0, y=0, width=winsize[0], height=winsize[1])
  ```

### 3.3. Captures screenshot
- `window.capture_as_image()` — pywinauto method, được gọi tại:
  - `main.py:49, 85, 333, 362, 453`
  - `processAllianceMembersPage.py:162, 472, 488, 501`
- `capture_window(window)` — wrapper trong `utils.py:451-463`

### 3.4. Mouse & Keyboard
- Import từ `pywinauto`:
  - `utils.py:8` — `from pywinauto import mouse, keyboard`
  - `processRankingPage.py:10` — same
  - `processAllianceMembersPage.py:11` — same
  - `main.py:6` — `from pywinauto import Application`

### 3.5. Thư viện phụ trợ Windows-specific
- `utils.py:6-7` — `import win32api, win32con` (dùng cho scroll wheel)

### Tổng kết: **Phụ thuộc 100% vào BlueStacks + pywinauto**
Không có phần nào chạy được nếu không có BlueStacks đang chạy.

---

## 4. Phân tích từng chức năng cụ thể

### 4.1. Capture Screenshot

**Vị trí chính:**
- `utils.py:451-463` — `capture_window()`:
  ```python
  def capture_window(window, initial_sleep=0, validation_function=None, sleep=0.1, max_attempts=20):
      for i in range(max_attempts):
          image = np.array(window.capture_as_image())
          if validation_function is None or validation_function(image):
              return image
          time.sleep(sleep)
      raise Exception("Could not capture window")
  ```
- Gọi trực tiếp `window.capture_as_image()` tại:
  - `main.py:49, 85, 333, 362, 453, 576`
  - `processAllianceMembersPage.py:162, 472, 488, 501`
- `main.py:576` — Screenshot cho GUI:
  ```python
  image = dlg.capture_as_image()
  ```

### 4.2. Click

**Vị trí:**
- `utils.py:43-44` — Wrapper:
  ```python
  def click(position):
      mouse.click(button='left', coords=position)
  ```
- `utils.py:49-51` — Click center of box:
  ```python
  def click_center(image, box):
      center = get_box_center(image, box)
      click(center)
  ```
- Gọi trực tiếp `mouse.click()` tại:
  - `main.py:347, 358, 371, 379, 461`
  - `processRankingPage.py:245, 248`
  - `processAllianceMembersPage.py:160, 169, 230, 340, 420, 460, 475, 491, 504`

### 4.3. Scroll

**Vị trí:**
- `utils.py:444-449` — `mouse_scroll()`:
  ```python
  def mouse_scroll(window, dist, position=None):
      window.set_focus()
      if position is None:
          position = center(window)
      mouse.move(coords=position)
      win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL | win32con.MOUSEEVENTF_ABSOLUTE,
                           position[0], position[1], dist)
  ```
- Gọi tại:
  - `main.py:80` (scroll up khi retry), `main.py:107` (scroll down ranking), `main.py:474` (scroll down tabs)
  - `processAllianceMembersPage.py:367` (scroll members list), `processAllianceMembersPage.py:448` (scroll up to R3)

### 4.4. Gửi ESC

**Vị trí:**
- `utils.py:46-47` — Wrapper:
  ```python
  def send_key(key):
      keyboard.send_keys(key)
  ```
- Gọi trực tiếp `keyboard.send_keys("{ESC}")` tại:
  - `main.py:353, 376, 384, 466` — Thoát khỏi sub-ranking
  - `processRankingPage.py:257, 259` — Thoát khỏi alliance members detail
  - `processAllianceMembersPage.py:256, 358, 428, 453` — Thoát khỏi city frame
  - `aooutils/Navigator.py:30` — MoverKeyboard
  - `aooutils/Navigator.py:115` — reset navigation

### 4.5. Template Matching

**Các vị trí sử dụng `cv2.matchTemplate`:**

| File | Dòng | Mục đích |
|------|------|----------|
| `main.py` | 456 | Tìm tab ranking trên trang nation ranking |
| `utils.py` | 169, 185 | `template_match()` — so sánh 2 ảnh |
| `utils.py` | 310 | `find_max_pattern()` — tìm vị trí pattern trong ảnh |
| `utils.py` | 375, 380, 401, 406 | `remove_alliance_name2/3()` — tìm ngoặc |
| `aooutils/image.py` | 60, 81 | `find_max_pattern()`, `find_leftest_pattern()` |
| `aooutils/Navigator.py` | 52 | Kiểm tra frame nào đang hiển thị |
| `aooutils/ocr.py` | 340, 343 | `detect_alliance_box()` — tìm ngoặc |
| `aooutils/ocr.py` | 459 | `ReaderLuxuriousness` — detect icon luxuriousness |
| `processAllianceMembersPage.py` | 274, 293, 436, 441, 474, 490, 503 | Tìm sword icon, R3/R2/R1 icon, detect duplicate images |

**Các loại matching:**
- `cv2.TM_CCOEFF_NORMED` — Most common (so sánh tương quan)
- `cv2.TM_SQDIFF_NORMED` — Dùng cho `find_max_pattern()`
- `skeleton_match()` (`utils.py:193-223`) — Matching dựa trên skeleton hóa (higra library)
- `match_image_name()` (`utils.py:226-254`) — Kết hợp template_match + skeleton_match

### 4.6. OCR

**Tất cả OCR thực thi qua EasyOCR** (`aooutils/ocr.py`):

| Reader Class | File:Dòng | Chức năng | Tham số đặc biệt |
|-------------|-----------|-----------|-------------------|
| `ReaderLargeNumbers` | `ocr.py:155-179` | Đọc số lớn (score, BP, kills...) | scale=3, padsize=20, digits only |
| `ReaderSmallNumbers` | `ocr.py:213-239` | Đọc số nhỏ (city level) | scale=3, duplications=5 (để提高 độ chính xác) |
| `ReaderText` | `ocr.py:182-210` | Đọc text (tên, nation...) | scale=3 (default), duplications configurable |
| `ReaderRank` | `ocr.py:244-275` | Đọc rank (top 1-3 detect bằng màu, còn lại OCR) | Knows gold/silver/bronze colors |
| `ReaderAllianceName` | `ocr.py:350-446` | Tách tên alliance (trong ngoặc) và tên commander | Sử dụng parenthesis matching |
| `ReaderMeritProgression` | `ocr.py:278-313` | Đọc merit progression (x/y) | Mask theo màu, erosions |
| `ReaderLuxuriousness` | `ocr.py:448-476` | Đọc giá trị luxuriousness | Template match icon để xác định offset |

**Preprocessing chung** (`ocr.py:140-153`):
```python
def preprocess_image(image, *, invert=False, scale=2, padsize=10, duplications=0, threshold=140, border=2):
```

**Đọc EasyOCR** (`ocr.py:114-137`):
```python
def _readtext_easyocr(self, image, mode=None, allowed_chars=None):
    data = reader.recognize(image, allowlist=allowlist, detail=0)
```

### 4.7. Navigation

**Vị trí:** `aooutils/Navigator.py`

**Cấu trúc:**
- **Frame** (dòng 34-64): Đại diện cho một game screen, có `ref_pattern` (ảnh mẫu để detect), `exits` (các frame có thể tới)
- **Mover** (dòng 6-30): Abstract class cho cách di chuyển giữa frames
  - `MoverClick` — click vào button
  - `MoverKeyboard` — gửi phím (ESC)
- **Navigator** (dòng 86-151): BFS pathfinding + ejecution

**Các Frame hiện có:**
- `frame_main_city` (main city screen)
- `frame_exit` (confirm exit dialog)
- `frame_my_info` (my info screen)
- `frame_ranking_globe` (global ranking)
- `frame_ranking_nation` (nation ranking)
- `frame_event_menu` (event menu)

**Graph:**
```
main_city ↔ exit (ESC)
main_city → my_info (click "my_info" button)
my_info → ranking_globe (click "ranking" button)
ranking_globe → ranking_nation (click "nation_ranking" button)
ranking_nation → ranking_globe (click "globe_ranking" button)
main_city → event_menu (click "event_menu" button)
event_menu → main_city (ESC)
```

**Cách detect frame** (`Navigator.py:50-58`):
```python
def am_i_here(self, screenshot):
    center = find_max_pattern(screenshot, self.ref_pattern)
    if center is None:
        return False
    if not is_in_box(screenshot, center, self.ref_box):
        return False
    return True
```

### 4.8. GUI

#### 4.8.1. GUI chính (tkinter) — `main.py:519-676`
- **Cửa sổ:** `Tk()` với 300x500 pixels
- **Input fields:** Text field nhập số nation, text field nhập tên/alliances cần chi tiết
- **Các nút chức năng:**
  - "Take Screenshot" — chụp và lưu ảnh
  - "Strongest Commander" — trích xuất ranking SC
  - "N. Rankings Fast" — quét nhanh các ranking
  - "N. Rankings + Members" — quét chi tiết including member stats
  - "go to" (hidden) — navigate đến frame
  - "relocate" (hidden) — xác định frame hiện tại

#### 4.8.2. Web GUI (pywebview) — `pocGUI.py`
- Dùng `pywebview` hiển thị `GUI/index.html`
- **Các trang:**
  - Main page — chọn thao tác
  - Ranking fusion page — merge ranking data
  - Commander fusion page — merge commander names
  - Finalize data insertion
  - Void stats
- **API class** (`pocGUI.py:168-339`):
  - `init_ranking_data()` — Khởi tạo ranking data
  - `init_fusion_data()` — Khởi tạo fusion data
  - `data_insertion_process()` — Chạy algorithm insert
  - `compute_void_stats()` — Tính void stats
  - `open_file_dialog()` — Mở file dialog

#### 4.8.3. Rectangle Editor (tkinter) — `RectangleEditor.py`
- Tool để vẽ rectangles trên ảnh
- Lưu kết quả thành `.pickle` files
- Dùng cho việc calibration các ROI regions

---

## 5. Tất cả ảnh trong thư mục patterns và file sử dụng

### 5.1. `patterns/` — Ranking Tab Images

| Ảnh | File sử dụng | Dòng | Mục đích |
|-----|--------------|------|----------|
| `nation_ranking_commander_power.png` | `main.py` | 180 | Template matching tab Commander Power |
| `nation_ranking_commander_kill.png` | `main.py` | 181 | Template matching tab Commander Kill |
| `nation_ranking_commander_city.png` | `main.py` | 182 | Template matching tab Commander City |
| `nation_ranking_commander_officer.png` | `main.py` | 183 | Template matching tab Commander Officer |
| `nation_ranking_commander_titan.png` | `main.py` | 184 | Template matching tab Commander Titan |
| `nation_ranking_commander_warplane.png` | `main.py` | 185 | Template matching tab Commander Warplane |
| `nation_ranking_commander_island.png` | `main.py` | 186 | Template matching tab Commander Island |
| `nation_ranking_commander_merit.png` | `main.py` | 187 | Template matching tab Commander Merit |
| `nation_ranking_commander_level.png` | `main.py` | 188 | Template matching tab Commander Level |
| `nation_ranking_alliance_power.png` | `main.py` | 189, 190 | Template matching tab Alliance Power + Alliance Members |
| `nation_ranking_alliance_kill.png` | `main.py` | 191 | Template matching tab Alliance Kill |
| `nation_ranking_alliance_territory.png` | `main.py` | 192 | Template matching tab Alliance Territory |
| `nation_ranking_alliance_elite.png` | `main.py` | 193 | Template matching tab Alliance Elite |

### 5.2. `patterns/` — Alliance Members Page

| Ảnh | File sử dụng | Dòng | Mục đích |
|-----|--------------|------|----------|
| `alliance_members_frame.png` | `processAllianceMembersPage.py` | 93-95 | Detect alliance members page, extract arrow image |
| `alliance_members_frame_cell.png` | `processAllianceMembersPage.py` | 98-101 | Detect cell structure, extract sword icon |
| `alliance_members_frame_opened.png` | (debug only) | — | Reference screenshot |

### 5.3. `patterns/` — OCR / Luxuriousness

| Ảnh | File sử dụng | Dòng | Mục đích |
|-----|--------------|------|----------|
| `Luxuriousness_Large.png` | `aooutils/ocr.py` | 452 | Detect luxuriousness icon lớn (offset 88px) |

### 5.4. `patterns/` — Parenthesis Matching (legacy)

| Ảnh | File sử dụng | Dòng | Ghi chú |
|-----|--------------|------|---------|
| `parenthesis_left_one_line.png` | `utils.py` | 294 | **ĐÃ COMMENT** (đã chuyển sang screenshots/) |
| `parenthesis_right_one_line.png` | `utils.py` | 295 | **ĐÃ COMMENT** |
| `parenthesis_left_two_lines.png` | `utils.py` | 297 | **ĐÃ COMMENT** |
| `parenthesis_right_two_lines.png` | `utils.py` | 298 | **ĐÃ COMMENT** |

Hiện tại đang dùng bản từ `screenshots/par_left.png`, `par_right.png`, `par_left2.png`, `par_right2.png`

### 5.5. `patterns/` — Commander Ranking Frames (debug only)

| Ảnh | Ghi chú |
|------|---------|
| `commander_ranking_frame.png` | Debug reference |
| `commander_ranking_frame2.png` | Debug reference |
| `commander_ranking_frame3.png` | Debug reference |
| `commander_ranking_frame4.png` | Debug reference |

### 5.6. `patterns/` — Ranking Page References (debug only)

| Ảnh | Ghi chú |
|------|---------|
| `Ranking_page1.png` | Debug reference |
| `Ranking_page2.png` | Debug reference |
| `Ranking_page3.png` | Debug reference |

### 5.7. `patterns/Navigator/` — Navigation System

| Ảnh | File sử dụng | Mục đích |
|-----|--------------|----------|
| `frame_main_city.png` + `.pickle` | `aooutils/Navigator.py:67` | Detect main city screen |
| `frame_exit.png` + `.pickle` | `aooutils/Navigator.py:68` | Detect exit dialog |
| `frame_my_info.png` + `.pickle` | `aooutils/Navigator.py:69` | Detect my info screen |
| `frame_ranking_globe.png` + `.pickle` | `aooutils/Navigator.py:70` | Detect global ranking screen |
| `frame_ranking_nation.png` + `.pickle` | `aooutils/Navigator.py:71` | Detect nation ranking screen |
| `frame_event_menu.png` + `.pickle` | `aooutils/Navigator.py:72` | Detect event menu screen |
| `frame_account.png` | (unused) | Reference |
| `frame_account_change.png` | (unused) | Reference |
| `frame_switch_account.png` | (unused) | Reference |

### 5.8. Pickle files (Root directory) — Rectangle Definitions

| File | File sử dụng | Mục đích |
|------|--------------|----------|
| `ranking_frame.pickle` | `processRankingPage.py:62` | Vùng ranking |
| `ranking_cell.pickle` | `processRankingPage.py:67` | Cell layout (default) |
| `merit_ranking_cell.pickle` | `processRankingPage.py:72` | Cell layout (merit) |
| `city_ranking_cell.pickle` | `processRankingPage.py:77` | Cell layout (city) |
| `island_ranking_cell.pickle` | `processRankingPage.py:82` | Cell layout (island) |
| `alliance_ranking_cell.pickle` | `processRankingPage.py:87` | Cell layout (alliance) |
| `alliance_elite_ranking_cell.pickle` | `processRankingPage.py:92` | Cell layout (alliance elite) |
| `alliance_territory_ranking_cell.pickle` | `processRankingPage.py:97` | Cell layout (alliance territory) |
| `cross_nation_alliance_ranking_cell.pickle` | `processRankingPage.py:102` | Cell layout (cross-nation alliance) |
| `cross_nation_commander_ranking_cell.pickle` | `processRankingPage.py:107` | Cell layout (cross-nation commander) |
| `alliance_summary_frame.pickle` | `processRankingPage.py:112` | Alliance summary frame |
| `alliance_members_frame.pickle` | `processAllianceMembersPage.py:37` | Alliance members page layout |
| `alliance_members_frame_cell.pickle` | `processAllianceMembersPage.py:53` | Alliance members cell layout |
| `city_info_frame.pickle` | `processAllianceMembersPage.py:59` | City info frame layout |
| `city_info_frame2.pickle` | `processAllianceMembersPage.py:74` | City info frame layout (variant 2) |
| `city_info_merite_frame.pickle` | `processAllianceMembersPage.py:87` | City merit frame layout |
| `keranking_frame.pickle` | `main.py:199` | KE ranking frame |
| `ke_phase_ranking_frame.pickle` | `main.py:203` | KE phase ranking frame |

---

## 6. Flow chạy chương trình

### 6.1. Flow tổng thể

```
┌─────────────────────────────────────────────────────┐
│                     main.py                          │
│                                                      │
│  if __name__ == "__main__":                          │
│      main()  ──────────────────────────────────┐     │
│                                                │     │
│  def main():                                   │     │
│      op_pywinauto()  ─────────────────────────┐│     │
│                                                ││     │
│  def op_pywinauto():                           ││     │
│      1. Application().connect(bluestack_path)  ││     │
│      2. dlg = app.top_window()                 ││     │
│      3. navigator = Navigator(dlg)             ││     │
│      4. dlg.move_window(504, 927)              ││     │
│      5. Tạo tkinter GUI:                      ││     │
│         - Text field: Nation number            ││     │
│         - Text field: Detailed alliances       ││     │
│         - Button "Take Screenshot"             ││     │
│         - Button "Strongest Commander"         ││     │
│         - Button "N. Rankings Fast"            ││     │
│         - Button "N. Rankings + Members"       ││     │
│      6. root.mainloop() ◄──────────────────┐  ││     │
│                                             │  ││     │
└─────────────────────────────────────────────┘──┘┘     │
                                                        │
User bấm nút → callback function                         │
```

### 6.2. Flow "N. Rankings Fast"

```
User bấm "N. Rankings Fast"
    │
    ▼
navigate_nation_ranking_fast()  [main.py:602]
    │
    ├── populate_nation_data()  [main.py:567]
    │   └── nation_data = TempData("{nation}_tmp_nation_data.pickle")
    │
    └── navigate_nation_rankings(window, nation, scan_level=FAST)  [main.py:431]
        │
        ├── for each (key, rinfo) in ranking_info.items():
        │   │
        │   ├── [Kiểm tra scan_level] nếu rscan_level > FAST thì skip
        │   │
        │   ├── [Kiểm tra đã extract chưa] nếu key đã có trong data thì skip
        │   │
        │   ├── window.capture_as_image()  ← CAPTURE SCREENSHOT
        │   │
        │   ├── cv2.matchTemplate(image, ranking_image, TM_CCOEFF)  ← TEMPLATE MATCHING
        │   │   └── Tìm tab ranking cần click
        │   │
        │   ├── mouse.click(coords=...)  ← CLICK vào tab
        │   │
        │   ├── time.sleep(2)
        │   │
        │   ├── extract_ranking_info(window, max_rank, ranktype, nation_data, key)  [main.py:40]
        │   │   │
        │   │   ├── while len(data) < max_rank:
        │   │   │   │
        │   │   │   ├── window.capture_as_image()  ← CAPTURE
        │   │   │   │
        │   │   │   ├── process_ranking_screenshot(image, ...)  [processRankingPage.py:120]
        │   │   │   │   │
        │   │   │   │   ├── Segment cells (dùng connected components trên border)
        │   │   │   │   │
        │   │   │   │   └── for each cell:
        │   │   │   │       ├── get_box(sub, rank_box)    → readerRanks.read()     ← OCR RANK
        │   │   │   │       ├── get_box(sub, name_box)    → readerAllianceName.read()  ← OCR NAME+ALLIANCE
        │   │   │   │       ├── get_box(sub, value_box)   → readerLargeNumbers.read()  ← OCR SCORE
        │   │   │   │       └── return RankingRecord(rank, name, alliance, score, ...)
        │   │   │   │
        │   │   │   ├── mouse_scroll(window, -320)  ← SCROLL DOWN
        │   │   │   │
        │   │   │   └── time.sleep(1)
        │   │   │
        │   │   └── return data
        │   │
        │   ├── keyboard.send_keys("{ESC}")  ← GỬI ESC
        │   │
        │   ├── time.sleep(2)
        │   │
        │   └── [Mỗi 2 keys] mouse_scroll(window, -110) + time.sleep(0.75)
        │
        ├── Save data → file pickle (hoặc JSON nếu FAST scan)
        │
        └── nation_data.clear()
```

### 6.3. Flow "N. Rankings + Members" (Detailed)

```
User bấm "N. Rankings + Members"
    │
    ▼
navigate_nation_ranking_detailed()  [main.py:620]
    │
    ├── populate_nation_data()
    │
    ├── ranking_info["alliance_members"].max_rank = numDetailed
    ├── ranking_info["alliance_members"].filter = filter
    │
    └── navigate_nation_rankings(window, scan_level=DETAILED, nation)
        │
        ├── [Giống flow FAST nhưng thêm:]
        │
        └── Khi key == "alliance_members" và RankType.ALLIANCE_MEMBERS:
            │
            ├── process_ranking_screenshot()etect alliance name → mouse.click()  → alliance members button
            │
            └── process_alliance_members_page(window, nation_data, alliance)  [processAllianceMembersPage.py:379]
                │
                ├── Đọc R4/R3/R2/R1 counts (OCR)
                │
                ├── Click R4 icon → process_members(window, r4_number, ...)
                │   │
                │   ├── while len(found_names) < number:
                │   │   ├── capture_window(window)  ← CAPTURE
                │   │   ├── cv2.matchTemplate(sword_icon)  ← TEMPLATE MATCHING
                │   │   ├── mouse.click(cell)  ← CLICK on member
                │   │   ├── capture_window(validation=city_frame_validation)  ← CAPTURE
                │   │   ├── process_city_frame(image, window):
                │   │   │   ├── readerSmallNumbers.read(city_level)  ← OCR
                │   │   │   ├── mouse.click(copy_name)  ← COPY NAME to clipboard
                │   │   │   ├── pyperclip.paste()  ← READ clipboard
                │   │   │   ├── readerLargeNumbers.read(battle_power)  ← OCR
                │   │   │   ├── readerLargeNumbers.read(kills)  ← OCR
                │   │   │   ├── readerLargeNumbers.read(losses)  ← OCR
                │   │   │   ├── readerLargeNumbers.read(reputation)  ← OCR
                │   │   │   ├── readerLuxuriousness.read(luxuriousness)  ← OCR
                │   │   │   ├── readerText.read(merit_rank)  ← OCR
                │   │   │   ├── mouse.click(merit_button)  ← CLICK
                │   │   │   ├── readerMeritProgression.read(value)  ← OCR
                │   │   │   └── keyboard.send_keys("{ESC}")  ← ESC
                │   │   ├── keyboard.send_keys("{ESC}")  ← ESC
                │   │   └── mouse_scroll(window, -160)  ← SCROLL
                │   │
                │   └── return records
                │
                ├── Click R3 icon → process_members(...)
                ├── Click R2 icon → process_members(...)
                └── Click R1 icon → process_members(...)
```

### 6.4. Flow Strongest Commander

```
User bấm "Strongest Commander"
    │
    ▼
extract_strongest_commander_ranking(window, nation)  [main.py:309]
    │
    ├── capture screenshot → readerText.read(title) → event_type = "void"/"frenzy"
    │
    ├── Click KE phase ranking button
    ├── extract_ranking_info(100, CROSS_NATION_COMMANDER)  ← Commanders KE ranking
    ├── ESC
    │
    ├── Click Total ranking button
    │
    ├── Read nation score + other nation score (OCR)
    ├── Click Commander ranking button
    ├── extract_ranking_info(100, CROSS_NATION_COMMANDER)  ← Commanders SC ranking
    ├── ESC
    ├── Click Alliance ranking button
    ├── extract_ranking_info(15, CROSS_NATION_ALLIANCE)  ← Alliances SC ranking
    ├── ESC
    │
    └── Save data to pickle
```

---

## 7. Kết luận

### Cấu trúc chương trình
```
AOZ/
├── main.py                    ← ENTRY POINT + GUI chính (tkinter)
├── utils.py                   ← Utilities chung (image, mouse, keyboard, template matching)
├── processRankingPage.py      ← Parse ranking screenshots
├── processAllianceMembersPage.py ← Parse alliance member details
├── aooutils/
│   ├── ocr.py                 ← OCR (EasyOCR wrappers)
│   ├── image.py               ← Image utilities
│   └── Navigator.py           ← BFS game navigation
├── pocGUI.py                  ← Web GUI (pywebview) cho DB management
├── insert_rankings_to_db.py   ← DB insert logic
├── nation_ranking_processing.py ← Cross-ranking merge
├── report.py                  ← HTML report generation
├── clean_db.py                ← DB cleanup
├── void_stats.py              ← Void event statistics
├── RectangleEditor.py         ← ROI calibration tool
├── Log.py                     ← Debug HTML logger
├── conf.json                  ← Config (nation number)
├── patterns/                  ← Template images
│   ├── nation_ranking_*.png   ← Tab matching (14 images)
│   ├── alliance_members_frame*.png ← Alliance page detection
│   ├── Luxuriousness_Large.png     ← Luxuriousness icon
│   └── Navigator/             ← Frame detection for navigation
│       ├── frame_*.png + .pickle
├── *.pickle                   ← Rectangle/region definitions
├── cmp/                       ← Output JSON data
└── data/                      ← SQLite DB templates
```

### Phụ thuộc BlueStacks
- **100% required** — Không có mock/abstract layer
- Kết nối qua `pywinauto.Application().connect(path=bluestack_path)`
- Tất cả capture/click/scroll/keyboard đều qua pywinauto window object

### Thuộc tính Python
- Python 3.x
- pywinauto (Windows GUI automation)
- EasyOCR (OCR engine)
- OpenCV (template matching, image processing)
- numpy, PIL, imageio, scikit-image, sklearn, pandas
- tkinter (GUI)
- pywebview (Web GUI cho pocGUI)
- higra (skeleton matching)
