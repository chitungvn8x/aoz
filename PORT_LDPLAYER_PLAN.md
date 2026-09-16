# PORT_LDPLAYER_PLAN.md - Kế hoạch port BlueStacks → LDPlayer 9

> Ngày: 12/09/2026

---

## 1. Tổng hợp tất cả điểm phụ thuộc emulator

### 1.1. BlueStacks process/path

| File | Dòng | Code | Mô tả |
|------|------|------|-------|
| `main.py` | 1 | `bluestack_path = r'C:\Program Files\BlueStacks_nxt\HD-Player.exe'` | Đường dẫn executable |
| `main.py` | 523 | `#app = Application().start(...)` | Commented - start new instance |
| `main.py` | 524 | `app = Application().connect(path=bluestack_path)` | **Kết nối tới BlueStacks** |
| `main.py` | 525 | `dlg = app.top_window()` | Lấy main window handle |
| `main.py` | 528 | `op=app.windows()` | Liệt kê windows |

### 1.2. Window setup (size, focus, position)

| File | Dòng | Code | Mô tả |
|------|------|------|-------|
| `main.py` | 530 | `print(dlg.rectangle())` | In kích thước window |
| `main.py` | 535 | `winsize = (504, 927)` | **Kích thước cứng** |
| `main.py` | 537 | `dlg.set_focus()` | Focus window |
| `main.py` | 538 | `dlg.move_window(x=0, y=0, width=winsize[0], height=winsize[1])` | Di chuyển + resize |

### 1.3. Capture screenshot (`window.capture_as_image()`)

| File | Dòng | Context |
|------|------|---------|
| `main.py` | 49 | `extract_ranking_info()` — loop chính |
| `main.py` | 85 | `extract_ranking_info()` — retry capture |
| `main.py` | 333 | `extract_strongest_commander_ranking()` — initial capture |
| `main.py` | 362 | `proc_sc_page()` — capture SC page |
| `main.py` | 453 | `navigate_nation_rankings()` — capture để matchTemplate |
| `main.py` | 576 | `take_screenshot()` — GUI button |
| `processAllianceMembersPage.py` | 162 | `process_city_frame()` — retry capture |
| `processAllianceMembersPage.py` | 472 | `process_alliance_members_page()` — R3 capture |
| `processAllianceMembersPage.py` | 488 | `process_alliance_members_page()` — R2 capture |
| `processAllianceMembersPage.py` | 501 | `process_alliance_members_page()` — R1 capture |

**Wrapper function:**
- `utils.py:451-463` — `capture_window(window)` — gọi `window.capture_as_image()`

### 1.4. Window focus (`window.set_focus()`)

| File | Dòng |
|------|------|
| `main.py` | 79, 106, 272, 473 |
| `utils.py` | 445, 455 |
| `processAllianceMembersPage.py` | 250, 365, 440 |
| `aooutils/Navigator.py` | 146 |

### 1.5. Mouse click (`pywinauto.mouse.click()`)

| File | Dòng | Vị trí click |
|------|------|-------------|
| `utils.py` | 44 | Wrapper `click(position)` |
| `main.py` | 347 | KE phase ranking button |
| `main.py` | 358 | Total ranking button |
| `main.py` | 371 | Commander ranking button |
| `main.py` | 379 | Alliance ranking button |
| `main.py` | 461 | Tab ranking (computed từ matchTemplate) |
| `processRankingPage.py` | 245 | Alliance cell (x=20, y=computed) |
| `processRankingPage.py` | 248 | Alliance members button |
| `processAllianceMembersPage.py` | 160 | Close banner button |
| `processAllianceMembersPage.py` | 169 | Copy name button |
| `processAllianceMembersPage.py` | 230 | Merit button |
| `processAllianceMembersPage.py` | 340 | Member cell |
| `processAllianceMembersPage.py` | 420 | R1 leader icon |
| `processAllianceMembersPage.py` | 455 | Alliance summary members button |
| `processAllianceMembersPage.py` | 460 | R4 icon |
| `processAllianceMembersPage.py` | 475 | R3 icon (computed) |
| `processAllianceMembersPage.py` | 491 | R2 icon (computed) |
| `processAllianceMembersPage.py` | 504 | R1 icon (computed) |

### 1.6. Mouse move (`pywinauto.mouse.move()`)

| File | Dòng |
|------|------|
| `utils.py` | 448 | `mouse_scroll()` — di chuyển tới vị trí scroll |

### 1.7. Keyboard (`pywinauto.keyboard.send_keys()`)

| File | Dòng | Phím |
|------|------|------|
| `utils.py` | 47 | Wrapper `send_key(key)` |
| `main.py` | 353, 376, 384, 466 | `{ESC}` |
| `processRankingPage.py` | 257, 259 | `{ESC}` |
| `processAllianceMembersPage.py` | 256, 358, 428, 453 | `{ESC}` |
| `aooutils/Navigator.py` | 30 | `{ESC}` (MoverKeyboard) |
| `aooutils/Navigator.py` | 115 | `{ESC}` (Navigator.reset) |

### 1.8. Scroll (win32api)

| File | Dòng | Code |
|------|------|------|
| `utils.py` | 444-449 | `mouse_scroll()` dùng `win32api.mouse_event(MOUSEEVENTF_WHEEL)` |

**Gọi tại:**
| File | Dòng |
|------|------|
| `main.py` | 80, 107, 474 |
| `processAllianceMembersPage.py` | 367, 448 |

### 1.9. Window rectangle (`window.rectangle()`)

| File | Dòng |
|------|------|
| `utils.py` | 141 | `center(window)` — tính tọa độ center |
| `main.py` | 530 | Print debug |

### 1.10. Clipboard (pyperclip)

| File | Dòng | Code |
|------|------|------|
| `processAllianceMembersPage.py` | 13 | `import pyperclip` |
| `processAllianceMembersPage.py` | 176 | `pyperclip.paste()` — đọc tên từ clipboard |

---

## 2. Phân loại code

### A. Emulator-Independent — GIỮ NGUYÊN

| Module | File | Lý do |
|--------|------|-------|
| **OCR readers** | `aooutils/ocr.py` | Chỉ nhận numpy image, không phụ thuộc emulator |
| **Image utilities** | `aooutils/image.py` | Pure image processing |
| **Ranking processing** | `processRankingPage.py` | Nhận numpy image (trừ 2 dòng dùng mouse/keyboard cho ALLIANCE_MEMBERS) |
| **Alliance members processing** | `processAllianceMembersPage.py` | Nhận numpy image (trừ mouse/keyboard/scroll calls) |
| **Nation ranking merge** | `nation_ranking_processing.py` | Pure logic + OpenCV |
| **Report** | `report.py` | Pure HTML generation |
| **Clean DB** | `clean_db.py` | Pure SQLite |
| **Void stats** | `void_stats.py` | Pure SQLite + pandas |
| **DB insert** | `insert_rankings_to_db.py` | Pure SQLite + matching logic |
| **Rectangle editor** | `RectangleEditor.py` | tkinter GUI, không cần emulator |
| **Logger** | `Log.py` | Pure HTML logging |
| **Template images** | `patterns/nation_ranking_*.png` | Ảnh template — giữ nguyên nếu game không update |
| **Pickle rectangles** | `*.pickle` | ROI definitions — giữ nguyên nếu game layout không đổi |

### B. Emulator Adapter — CẦN THAY ĐỔI

| Module | File | Thay đổi cần thiết |
|--------|------|---------------------|
| **main.py** | `main.py` | Bỏ hardcode BlueStacks path. Sửa `op_pywinauto()` để dùng adapter. Bỏ `winsize = (504, 927)`. |
| **utils.py** | `utils.py:8` | Import adapter thay vì `from pywinauto import mouse, keyboard` |
| **utils.py** | `utils.py:6-7` | `win32api` scroll — cần adapter cho LDPlayer |
| **utils.py** | `utils.py:444-449` | `mouse_scroll()` — cần thay win32api bằng adapter hoặc LDPlayer API |
| **utils.py** | `utils.py:451-463** | `capture_window()` — dùng adapter thay `window.capture_as_image()` |
| **utils.py** | `utils.py:140-142` | `center(window)` — dùng adapter thay `window.rectangle()` |
| **processRankingPage.py** | `processRankingPage.py:10` | Import adapter thay pywinauto |
| **processAllianceMembersPage.py** | `processAllianceMembersPage.py:11` | Import adapter thay pywinauto |
| **aooutils/Navigator.py** | `aooutils/Navigator.py:1` | Import adapter thay pywinauto |

### C. Game-Version Dependent — CÓ THỂ CẦN CẬP NHẬT

| Mục | File | Ghi chú |
|-----|------|---------|
| **Template PNG** | `patterns/nation_ranking_*.png` | Phụ thuộc giao diện game. Nếu LDPlayer chạy cùng game version → giữ nguyên. |
| **Template PNG** | `patterns/alliance_members_frame*.png` | Same |
| **Template PNG** | `patterns/Luxuriousness_Large.png` | Same |
| **Navigator frames** | `patterns/Navigator/frame_*.png` | Same — phụ thuộc giao diện game |
| **Pickle rectangles** | `*.pickle` | ROI definitions — phụ thuộc resolution game. Xem section 5. |
| **Parenthesis images** | `screenshots/par_*.png` | Same |
| **Merit values dict** | `processAllianceMembersPage.py:115-149` | Game data — giữ nguyên |
| **Rank color means** | `aooutils/ocr.py:249-251` | Game data — giữ nguyên |

### D. Không cần thay đổi ở giai đoạn port

| Module | Lý do |
|--------|-------|
| `nation_ranking_processing.py` | Pure data processing |
| `insert_rankings_to_db.py` | Pure DB logic |
| `report.py` | Pure HTML |
| `clean_db.py` | Pure DB cleanup |
| `void_stats.py` | Pure DB query |
| `RectangleEditor.py` | Tool riêng, không cần emulator |
| `Log.py` | Logger |
| `conf.json` | Config |

---

## 3. Đề xuất kiến trúc adapter

### 3.1. Có nên tạo lớp `EmulatorController`?

**Phân tích:**
- Source hiện tại gọi `window.capture_as_image()`, `mouse.click()`, `keyboard.send_keys()` ở **~50+ vị trí** rải rác nhiều file
- Nếu sửa rải rác → dễ sai, khó maintain
- Nếu tạo adapter → chỉ sửa ở adapter + 1 nơi inject

**Kết luận: Nên tạo adapter.**

### 3.2. Đề xuất kiến trúc

```python
# emulator_adapter.py (file mới)

class EmulatorAdapter:
    """Interface chung cho mọi emulator."""

    def connect(self) -> None:
        """Kết nối tới emulator window."""
        raise NotImplementedError

    def capture(self) -> np.ndarray:
        """Chụp screenshot, trả về numpy array (RGB)."""
        raise NotImplementedError

    def click(self, x: int, y: int) -> None:
        """Click tại tọa độ (x, y) trên window."""
        raise NotImplementedError

    def scroll(self, x: int, y: int, delta: int) -> None:
        """Scroll wheel tại vị trí (x, y) với delta."""
        raise NotImplementedError

    def send_key(self, key: str) -> None:
        """Gửi phím (e.g. '{ESC}')."""
        raise NotImplementedError

    def focus(self) -> None:
        """Focus vào emulator window."""
        raise NotImplementedError

    def get_window_rect(self) -> tuple:
        """Trả về (left, top, width, height) của window."""
        raise NotImplementedError

    def get_screenshot_size(self) -> tuple:
        """Trả về (width, height) của screenshot region (bỏ title bar nếu cần)."""
        raise NotImplementedError
```

```python
# bluestack_adapter.py (file mới)

class BlueStacksAdapter(EmulatorAdapter):
    def __init__(self, path=r'C:\Program Files\BlueStacks_nxt\HD-Player.exe'):
        self._path = path
        self._app = None
        self._window = None

    def connect(self):
        from pywinauto import Application
        self._app = Application().connect(path=self._path)
        self._window = self._app.top_window()

    def capture(self):
        import numpy as np
        return np.array(self._window.capture_as_image())

    def click(self, x, y):
        from pywinauto import mouse
        mouse.click(button='left', coords=(x, y))

    def scroll(self, x, y, delta):
        import win32api, win32con
        from pywinauto import mouse
        mouse.move(coords=(x, y))
        win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL | win32con.MOUSEEVENTF_ABSOLUTE, x, y, delta)

    def send_key(self, key):
        from pywinauto import keyboard
        keyboard.send_keys(key)

    def focus(self):
        self._window.set_focus()

    def get_window_rect(self):
        r = self._window.rectangle()
        return (r.left, r.top, r.width, r.height)

    def get_screenshot_size(self):
        img = self.capture()
        return (img.shape[1], img.shape[0])
```

```python
# ldplayer_adapter.py (file mới)

class LDPlayerAdapter(EmulatorAdapter):
    """LDPlayer 9 adapter — cần xác minh process name thực tế."""
    def __init__(self, process_name=None):
        self._process_name = process_name  # UNKNOWN - cần xác minh
        self._app = None
        self._window = None

    def connect(self):
        from pywinauto import Application
        # UNKNOWN: LDPlayer process name. Cách xác minh:
        #   1. Mở Task Manager, tìm LDPlayer process
        #   2. Hoặc dùng: app = Application().connect(title_re=".*LDPlayer.*")
        #   3. Hoặc dùng: app = Application().connect(path="...\\dnplayer.exe")
        self._app = Application().connect(path=self._process_name)
        self._window = self._app.top_window()

    def capture(self):
        import numpy as np
        # LDPlayer có thể cần crop title bar
        # UNKNOWN: xác minh screenshot có include title bar không
        return np.array(self._window.capture_as_image())

    def click(self, x, y):
        from pywinauto import mouse
        mouse.click(button='left', coords=(x, y))

    def scroll(self, x, y, delta):
        import win32api, win32con
        from pywinauto import mouse
        mouse.move(coords=(x, y))
        win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL | win32con.MOUSEEVENTF_ABSOLUTE, x, y, delta)

    def send_key(self, key):
        from pywinauto import keyboard
        keyboard.send_keys(key)

    def focus(self):
        self._window.set_focus()

    def get_window_rect(self):
        r = self._window.rectangle()
        return (r.left, r.top, r.width, r.height)

    def get_screenshot_size(self):
        img = self.capture()
        return (img.shape[1], img.shape[0])
```

### 3.3. Strategy pattern cho inject

```python
# main.py — thay đổi ở op_pywinauto()
def op_pywinauto():
    # Thay vì hardcode BlueStacks:
    #   app = Application().connect(path=bluestack_path)
    #   dlg = app.top_window()

    # Dùng adapter:
    adapter = create_adapter()  # factory function đọc config
    adapter.connect()
    # ... rest of code dùng adapter
```

### 3.4. Stub adapter cho Phase 1

```python
# stub_adapter.py — dùng để test mà không cần emulator

class StubAdapter(EmulatorAdapter):
    """Stub adapter — đọc ảnh từ file thay vì capture."""
    def __init__(self, image_dir="screenshots/"):
        self._image_dir = image_dir
        self._screen_index = 0

    def connect(self):
        print("Stub: connected (no emulator)")

    def capture(self):
        import cv2
        filename = f"{self._image_dir}screen_{self._screen_index}.png"
        img = cv2.imread(filename)
        import cv2 as cv
        return cv.cvtColor(img, cv.COLOR_BGR2RGB)

    def click(self, x, y):
        print(f"Stub: click ({x}, {y})")

    def scroll(self, x, y, delta):
        print(f"Stub: scroll ({x}, {y}, {delta})")

    def send_key(self, key):
        print(f"Stub: send_key {key}")

    def focus(self):
        print("Stub: focus")

    def get_window_rect(self):
        return (0, 0, 504, 927)

    def get_screenshot_size(self):
        return (504, 927)
```

---

## 4. LDPlayer 9 — Xác minh kỹ thuật

### 4.1. Process name / Window title

**CÁCH XÁC MINH (không tự đoán):**
1. Mở LDPlayer 9
2. Mở Task Manager → Details tab
3. Tìm process: thường là `dnplayer.exe` hoặc `LDPlayer9.exe`
4. Hoặc dùng Python:
```python
import subprocess
result = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq dnplayer.exe'], capture_output=True, text=True)
print(result.stdout)
```
5. Hoặc dùng pywinauto:
```python
from pywinauto import Desktop
windows = Desktop(backend="uia").windows()
for w in windows:
    if 'LDPlayer' in w.window_text():
        print(w.window_text(), w.process_id())
```

**Trạng thái: UNKNOWN — cần chạy trên máy có LDPlayer.**

### 4.2. pywinauto kết nối LDPlayer

**Hypothesis:** LDPlayer là Windows app, pywinauto có thể connect qua `Application().connect()`.

**Cách test:**
```python
from pywinauto import Application
# Thử 1: connect theo title
app = Application(backend="uia").connect(title_re=".*LDPlayer.*")
# Thử 2: connect theo process name
app = Application(backend="uia").connect(path="C:\\LDPlayer\\LDPlayer9\\dnplayer.exe")
# Thử 3: connect theo class name
app = Application(backend="uia").connect(class_name_re=".*LDPlayer.*")
```

**Trạng thái: UNKNOWN — cần test thực tế.**

### 4.3. Screenshot region (tránh title bar)

**Vấn đề:** BlueStacks window bao gồm title bar + toolbar + game area. `capture_as_image()` có thể chụp cả title bar.

**BlueStacks hiện tại:**
- Window size: 504x927 (`main.py:535`)
- Game resolution: 540x960 Android
- Screenshot thực tế có thể là 504x927 hoặc 540x960 tùy pywinauto capture method

**LDPlayer:**
- UNKNOWN: screenshot có include title bar không
- UNKNOWN: LDPlayer window size vs game resolution

**Cách xác minh:**
```python
adapter.connect()
adapter.focus()
img = adapter.capture()
print(f"Screenshot size: {img.shape}")  # (height, width, channels)
print(f"Window rect: {adapter.get_window_rect()}")
# So sánh: nếu img.shape == (927, 504, 3) thì chụp cả title bar
# Nếu img.shape khác window size → cần crop
```

**Trạng thái: UNKNOWN — cần test thực tế.**

---

## 5. Phân tích độ phân giải & scale

### 5.1. Ba loại độ phân giải

| LoáI | Giá trị hiện tại | Ghi chú |
|------|-----------------|---------|
| **Android resolution** | 540x960 | Game render ở đây |
| **Emulator window size** | 504x927 | Window trên Windows desktop |
| **Screenshot resolution** | 504x927 (pywinauto) | Kích thước numpy array từ `capture_as_image()` |

**Lưu ý:** 504 ≈ 540 × (504/540) ≈ 540 × 0.933. Có vẻ BlueStacks resize 540→504 khi hiển thị trên desktop.

### 5.2. Ảnh template đã chụp ở resolution nào?

**Phân tích:**
- `patterns/nation_ranking_*.png` — chụp từ `window.capture_as_image()` → **504x927** (hoặc region)
- `patterns/alliance_members_frame*.png` — same
- `patterns/Navigator/frame_*.png` — same
- Pickle rectangles — **normalized coordinates** (0-1 range, dựa trên screenshot size)

**Minh chứng pickle dùng normalized coords:**
```python
# utils.py:19-31
def get_box_absolute(image, box):
    height = image.shape[0]
    width = image.shape[1]
    box = ((int(minbx * width), int(minby * height)),
           (int(maxbx * width), int(maxby * height)))
    return box
```

→ Pickle rectangles **scale-independent** vì dùng tỷ lệ 0-1.

### 5.3. Ảnh template có scale được không?

**Nếu LDPlayer screenshot cùng resolution (504x927):**
→ Templates giữ nguyên. Không cần thay đổi.

**Nếu LDPlayer screenshot khác resolution:**
- **Templates (PNG):** cv2.matchTemplate vẫn hoạt động nếu scale gần. Nếu khác >20% → cần resize.
- **Pickle rectangles:** **GIỮ NGUYÊN** vì dùng normalized coords (0-1). Hàm `get_box_absolute()` tự scale.
- **OCR readers:** Nhận numpy image → tự xử lý. Không phụ thuộc resolution.
- **Cell height thresholds** (`processRankingPage.py:134,144-148`): `cell_min_height = 70`, `if cur - prev > 90`. **Scale-dependent.** Cần update nếu resolution đổi.
- **Scroll distances** (`mouse_scroll(window, -320)`, `-110`, `-160`, `170`): **Scale-dependent.** Cần calibrate lại.

### 5.4. Kết luận scale

| Mục | Scale-independent? | Cần làm gì |
|-----|-------------------|------------|
| Pickle rectangles (all *.pickle) | ✅ Yes (normalized 0-1) | Giữ nguyên |
| OCR readers | ✅ Yes (preprocess tự scale) | Giữ nguyên |
| Template PNG images | ⚠️ Nearly (nếu resolution gần) | Kiểm tra. Nếu khác >20% → resize templates. |
| Cell height thresholds | ❌ No | Calibrate lại với LDPlayer resolution |
| Scroll distances | ❌ No | Calibrate lại |
| Alliance member cell detection | ⚠️ Depends | Match sword icon → có thể cần resize template |
| Navigator frame detection | ⚠️ Depends | Match ref_pattern → có thể cần resize template |

---

## 6. Đánh giá templates & pickle

### 6.1. Pickle rectangles — KHÔNG CẦN LÀM LẠI

Tất cả pickle files dùng normalized coordinates (0-1). Hàm `get_box_absolute()` tự scale theo image size.

**Pickle files:**
- `ranking_frame.pickle` — ✅ giữ nguyên
- `ranking_cell.pickle` — ✅ giữ nguyên
- `merit_ranking_cell.pickle` — ✅ giữ nguyên
- `city_ranking_cell.pickle` — ✅ giữ nguyên
- `island_ranking_cell.pickle` — ✅ giữ nguyên
- `alliance_ranking_cell.pickle` — ✅ giữ nguyên
- `alliance_elite_ranking_cell.pickle` — ✅ giữ nguyên
- `alliance_territory_ranking_cell.pickle` — ✅ giữ nguyên
- `cross_nation_alliance_ranking_cell.pickle` — ✅ giữ nguyên
- `cross_nation_commander_ranking_cell.pickle` — ✅ giữ nguyên
- `alliance_summary_frame.pickle` — ✅ giữ nguyên
- `alliance_members_frame.pickle` — ✅ giữ nguyên
- `alliance_members_frame_cell.pickle` — ✅ giữ nguyên
- `city_info_frame.pickle` — ✅ giữ nguyên
- `city_info_frame2.pickle` — ✅ giữ nguyên
- `city_info_merite_frame.pickle` — ✅ giữ nguyên
- `keranking_frame.pickle` — ✅ giữ nguyên
- `ke_phase_ranking_frame.pickle` — ✅ giữ nguyên
- `patterns/Navigator/*.pickle` — ✅ giữ nguyên

### 6.2. Template PNG images

**Nếu LDPlayer chạy cùng game version, cùng Android resolution (540x960):**
→ Tất cả templates giữ nguyên.

**Nếu LDPlayer chạy resolution khác:**

| Ảnh | Ảnh endpoint | Có thể scale? | Cần làm lại? |
|-----|-------------|---------------|-------------|
| `nation_ranking_*.png` (14 ảnh) | `main.py:180-193` | ⚠️ matchTemplate cần size gần | Nếu khác >20% → cần resize templates |
| `alliance_members_frame.png` | `processAllianceMembersPage.py:93` | ⚠️ matchTemplate | Same |
| `alliance_members_frame_cell.png` | `processAllianceMembersPage.py:98` | ⚠️ matchTemplate | Same |
| `Luxuriousness_Large.png` | `aooutils/ocr.py:452` | ⚠️ matchTemplate | Same |
| `Navigator/frame_*.png` (6 ảnh) | `aooutils/Navigator.py:38` | ⚠️ matchTemplate | Same |
| `screenshots/par_*.png` (4 ảnh) | `utils.py:300-304`, `aooutils/ocr.py:330-334` | ⚠️ matchTemplate | Same |

### 6.3. Flow-dependent assets

| Mục | File | Cần cập nhật? |
|-----|------|--------------|
| Scroll distances | `main.py:80,107,474`, `processAllianceMembersPage.py:367,448` | ⚠️ YES nếu resolution khác |
| Cell height thresholds | `processRankingPage.py:134,144-148` | ⚠️ YES nếu resolution khác |
| Click coordinates (hardcoded) | `processRankingPage.py:245` — `x=20` | ⚠️ YES nếu layout khác |
| Merit values dict | `processAllianceMembersPage.py:115-149` | ❌ Game data, giữ nguyên |

---

## 7. Phase 1 Implementation — Cực nhỏ

### 7.1. Mục tiêu

Chỉ: **connect LDPlayer → focus → capture screenshot → lưu file**

Không click game, không OCR, không navigation.

### 7.2. Files cần tạo

```
emulator_adapter.py      — Interface + BlueStacks adapter
ldplayer_adapter.py      — LDPlayer adapter (UNKNOWN parts cần test)
phase1_test.py           — Script test Phase 1
```

### 7.3. Code Phase 1

#### `emulator_adapter.py`
```python
"""Emulator adapter interface + BlueStacks implementation."""
import numpy as np


class EmulatorAdapter:
    """Interface chung cho mọi emulator."""

    def connect(self):
        raise NotImplementedError

    def capture(self) -> np.ndarray:
        """Chụp screenshot, trả về numpy array RGB."""
        raise NotImplementedError

    def focus(self):
        raise NotImplementedError

    def get_window_rect(self) -> tuple:
        """Trả về (left, top, width, height)."""
        raise NotImplementedError

    def get_screenshot_size(self) -> tuple:
        """Trả về (width, height) screenshot."""
        raise NotImplementedError


class BlueStacksAdapter(EmulatorAdapter):
    """BlueStacks adapter — giữ nguyên behavior hiện tại."""

    def __init__(self, path=r'C:\Program Files\BlueStacks_nxt\HD-Player.exe'):
        self._path = path
        self._app = None
        self._window = None

    def connect(self):
        from pywinauto import Application
        self._app = Application().connect(path=self._path)
        self._window = self._app.top_window()

    def capture(self):
        return np.array(self._window.capture_as_image())

    def focus(self):
        self._window.set_focus()

    def get_window_rect(self):
        r = self._window.rectangle()
        return (r.left, r.top, r.width(), r.height())

    def get_screenshot_size(self):
        img = self.capture()
        return (img.shape[1], img.shape[0])

    # Giữ nguyên methods cũ cho backward compatibility
    @property
    def window(self):
        return self._window
```

#### `ldplayer_adapter.py`
```python
"""LDPlayer 9 adapter — UNKNOWN parts cần xác minh trên máy có LDPlayer."""
import numpy as np


class LDPlayerAdapter(EmulatorAdapter):
    """
    LDPlayer 9 adapter.

    UNKNOWN:
      - process_name / window title để connect
      - Screenshot có include title bar không
      - Window size vs screenshot size
    """

    def __init__(self, process_name=None, window_title=None):
        """
        Args:
            process_name: Tên process LDPlayer. UNKNOWN - cần xác minh.
            window_title: Window title để match. UNKNOWN - cần xác minh.
        """
        self._process_name = process_name
        self._window_title = window_title
        self._app = None
        self._window = None

    def connect(self):
        from pywinauto import Application

        # UNKNOWN: Thử nhiều cách connect
        # Cách 1: theo process name (cần xác minh)
        if self._process_name:
            self._app = Application(backend="uia").connect(path=self._process_name)
        # Cách 2: theo window title
        elif self._window_title:
            self._app = Application(backend="uia").connect(title_re=self._window_title)
        else:
            # Cách 3: thử title_re phổ biến
            self._app = Application(backend="uia").connect(title_re=".*LDPlayer.*")

        self._window = self._app.top_window()

    def capture(self) -> np.ndarray:
        """UNKNOWN: có thể cần crop title bar."""
        return np.array(self._window.capture_as_image())

    def focus(self):
        self._window.set_focus()

    def get_window_rect(self):
        r = self._window.rectangle()
        return (r.left, r.top, r.width(), r.height())

    def get_screenshot_size(self):
        img = self.capture()
        return (img.shape[1], img.shape[0])

    @property
    def window(self):
        return self._window
```

#### `phase1_test.py`
```python
"""Phase 1: Connect → focus → capture → save screenshot.
Không click, không OCR, không navigation.
"""
import sys
import time


def test_connect():
    print("=== Phase 1: Emulator Connection Test ===")
    print()

    # Chọn adapter
    emulator = input("Chọn emulator (1=BlueStacks, 2=LDPlayer): ").strip()

    if emulator == "1":
        from emulator_adapter import BlueStacksAdapter
        adapter = BlueStacksAdapter()
    elif emulator == "2":
        from ldplayer_adapter import LDPlayerAdapter
        process_name = input("LDPlayer process name (enter để bỏ qua): ").strip() or None
        adapter = LDPlayerAdapter(process_name=process_name)
    else:
        print("Invalid choice")
        return

    # 1. Connect
    print("\n[1] Connecting...")
    try:
        adapter.connect()
        print("    OK: Connected")
    except Exception as e:
        print(f"    FAIL: {e}")
        return

    # 2. Focus
    print("\n[2] Focusing window...")
    try:
        adapter.focus()
        print("    OK: Focused")
    except Exception as e:
        print(f"    FAIL: {e}")
        return

    # 3. Window rect
    print("\n[3] Window rectangle:")
    rect = adapter.get_window_rect()
    print(f"    left={rect[0]}, top={rect[1]}, width={rect[2]}, height={rect[3]}")

    # 4. Screenshot size
    print("\n[4] Screenshot size:")
    size = adapter.get_screenshot_size()
    print(f"    width={size[0]}, height={size[1]}")

    # 5. Capture
    print("\n[5] Capturing screenshot...")
    try:
        img = adapter.capture()
        print(f"    OK: shape={img.shape}, dtype={img.dtype}")
    except Exception as e:
        print(f"    FAIL: {e}")
        return

    # 6. Save
    filename = f"test_screenshot_{int(time.time())}.png"
    import cv2
    img_bgr = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
    cv2.imwrite(filename, img_bgr)
    print(f"    Saved: {filename}")

    print("\n=== Phase 1 COMPLETE ===")


if __name__ == "__main__":
    test_connect()
```

### 7.4. Cách chạy Phase 1

```bash
# Chạy trên máy có LDPlayer đang mở
python phase1_test.py
```

**Kết quả mong đợi:**
- Connected: OK
- Window rectangle: in ra tọa độ
- Screenshot size: in ra kích thước (vd: 504x927 hoặc khác)
- Saved: file PNG

**Nếu fail ở bước connect:**
- Xác minh LDPlayer process name (xem section 4.1)
- Thử `backend="uia"` hoặc `backend="win32"`
- Thử `title_re` khác

**Nếu screenshot có title bar:**
- Cần crop ảnh trước khi dùng
- Thêm hàm `crop_game_area()` trong adapter

---

## 8. Tổng kết & Next Steps

### 8.1. Tóm tắt thay đổi

| Giai đoạn | Mục tiêu | Files |
|-----------|----------|-------|
| **Phase 1** | Connect + capture + verify | `emulator_adapter.py`, `ldplayer_adapter.py`, `phase1_test.py` |
| **Phase 2** | Thay `main.py` dùng adapter | `main.py` |
| **Phase 3** | Thay `utils.py` dùng adapter | `utils.py` |
| **Phase 4** | Thay `processRankingPage.py`, `processAllianceMembersPage.py` | 2 files |
| **Phase 5** | Thay `aooutils/Navigator.py` | 1 file |
| **Phase 6** | Calibrate: scroll distances, cell heights | `main.py`, `processRankingPage.py`, `processAllianceMembersPage.py` |
| **Phase 7** | Test đầy đủ | Manual testing |

### 8.2. Ưu tiên

1. **Phase 1 trước** — Xác minh LDPlayer có thể connect bằng pywinauto
2. Nếu Phase 1 fail → có thể cần dùng LDPlayer ADB thay pywinauto (hoàn toàn khác)
3. Nếu Phase 1 OK → proceed Phase 2-5 tuần tự

### 8.3. Risk

| Risk | Impact | Probability | Mitigation |
|------|--------|-------------|------------|
| LDPlayer không connect được bằng pywinauto | Cao | UNKNOWN | Dùng LDPlayer ADB (ld.exe) hoặc pyautogui |
| Screenshot có title bar cần crop | Trung bình | Cao | Thêm crop step trong adapter |
| Resolution khác → templates fail | Trung bình | Thấp (nếu cùng game version) | Calibrate + resize templates |
| Scroll distances sai | Thấp | Cao (chắc chắn) | Calibrate lại |
