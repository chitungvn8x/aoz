# HANDOFF.md — AOZ Automation Desktop & Phone Farm

> **Tài liệu bàn giao ngắn gọn** cho AI/kỹ sư tiếp quản. Chỉ ghi các thông tin vận hành, quyết định kiến trúc, trạng thái thực tế và ràng buộc nghiệp vụ **không thể tự suy ra chỉ bằng đọc code**.

---

## 1. Mục tiêu sản phẩm
- **App làm gì:** Ứng dụng Desktop Windows điều khiển tự động hóa game *Age of Origins / Age of Z* (`com.camelgames.aoz.vn`) đồng thời trên nhiều điện thoại thật (Phone Farm Note10+ qua ADB, màn hình chuẩn hóa `400x822`) và giả lập LDPlayer.
- **Cho ai:** Chủ dự án vận hành dàn máy farm nhiều tài khoản/thiết bị song song.
- **Luồng chính của người dùng:**
  1. Mở app (`run_desktop.bat` / `app_desktop.py`) → Quét thiết bị ADB (`Scan Devices`).
  2. Cấu hình Profile (thiết bị), Account (tài khoản + mật khẩu mã hóa), và Script (chuỗi 12–13 task game như Đọc thư, Thu hoạch, Đánh quái, Thu gom, Nâng cấp công trình, v.v.).
  3. Chọn tài khoản bắt đầu trên dropdown của Phone → Bấm **Chạy tất cả Phone** / **Chạy tất cả sẵn sàng** (chạy nối tiếp mọi account trên phone) hoặc **`▶ Chạy ngay`** (chỉ chạy duy nhất 1 account + 1 script đang chọn rồi đếm lùi).
  4. Bot tự mở/kiểm tra game → `EntryRecovery` dọn màn hình về `MAIN_CITY` → kiểm tra đúng account trong game (nếu sai tự chạy `SwitchAccountTask`) → chạy lần lượt các task → Scheduler đặt lịch đếm lùi cho chu kỳ kế tiếp.

---

## 2. Tech stack & Cách chạy dự án
- **Stack:** Python 3.11–3.13 (64-bit, Windows), PyQt6 + QtWebEngine (UI web HTML/CSS/JS giao tiếp qua `QWebChannel` trong `aoz_desktop/web/`), OpenCV (`TM_SQDIFF_NORMED` / `TM_CCOEFF_NORMED`), EasyOCR + PyTorch, ADB (`adb.exe`), mã hóa cục bộ AES-256 (`cryptography.fernet` gắn `MachineGuid`).
- **Cài đặt & Chạy trên Windows:**
  - Cài 1 lần: `setup_windows.bat` (tạo `.venv`, cài `requirements.txt`, tạo shortcut Desktop).
  - Chạy dev / app: `run_desktop.bat` hoặc `.\.venv\Scripts\python.exe app_desktop.py`.
  - Kéo bản mới: `update_aoz.bat` (`git pull origin integration/aoz-phone-farm` + `pip install -r requirements.txt`).
- **Build:** Chưa đóng gói `.exe` (chạy trực tiếp bằng `.venv` + `.bat`).
- **Test offline:**
  - Chạy từng nhóm `pytest`:
    - `python -m pytest test_entry_recovery.py test_fleet_tracker.py tests/desktop/test_task_adapter.py tests/desktop/test_engine.py tests/desktop/test_scheduler.py tests/desktop/test_profile_startup_orchestration.py -q`
    - `python -m pytest test_building_upgrade_task.py -k "low_confidence or dependency_panel_accepts_garage_any_level" -q`
  - **Không tự ý chạy live test trên phone thật** nếu chưa có xác nhận rõ ràng của chủ dự án.
- **Biến môi trường (chỉ ghi TÊN):** `AOZ_STORAGE_PATH`, `ADB_PATH`, `LDPLAYER_CONSOLE`, `AOZ_DEV_MODE` (cùng các biến Qt nội bộ tự gán trong `app_desktop.py`: `QTWEBENGINEPROCESS_PATH`, `QTWEBENGINE_RESOURCES_PATH`, `QTWEBENGINE_LOCALES_PATH`, `QT_AUTO_SCREEN_SCALE_FACTOR`).

---

## 3. Kiến trúc chính
- `app_desktop.py` & `aoz_desktop/`:
  - `web/` (`index.html`, `scripts/app.js`) & `bridge/aoz_bridge.py`: Giao diện WebEngine V4.6 và cầu nối PyQt.
  - `core/storage.py`: Lưu trữ mã hóa `desktop_storage.enc` theo `MachineGuid` Windows (`C:\Users\<user>\data\desktop_storage.enc` hoặc `<repo>\data\desktop_storage.enc`).
  - `core/task_registry.py` & `core/task_adapter.py`: Schema cấu hình UI và bộ chuyển đổi chạy 13 gameplay tasks.
  - `runtime/profile_startup_orchestrator.py`: Khởi động game, `WAIT_SCREEN_READY`, `EntryRecovery` trước khi vào script.
  - `runtime/engine.py` & `runtime/scheduler.py`: Vòng lặp `ProfileRunner`, đổi account, giữ ranh giới `ENTRY`, và điều phối lịch chạy lại.
- `entry_recovery.py`: Dọn modal/banner/màn hình lộn xộn về `MAIN_CITY` / `WORLD_MAP_READY`.
- `fleet_tracker.py` & `gather_scheduler.py`: Đếm số xe đang chạy trên bản đồ (gồm đọc số ẩn dưới mũi tên `▼`) và đọc OCR / parse thời gian thu gom.
- **13 file Task gốc ở root** (`building_upgrade_task.py`, `gather_task.py`, `monster_task.py`, `quest_task.py`, `read_email_task.py`, `switch_account_task.py`, v.v.) + `patterns/<Task>/` (`.png` + `.pickle`).

---

## 4. Các quyết định quan trọng đã chốt & Lý do
- **Nhánh Git triển khai chuẩn:** Dùng **`origin/integration/aoz-phone-farm`** (commit mới nhất `bc5cd60`). Nhánh `origin/integration/aoz` (`e252e25`) là nhánh cũ rẽ nhánh chứa bộ `setup_windows.ps1` + `aoz_desktop/updater/` (chưa gộp sang `aoz-phone-farm` để tránh xung đột với `task_adapter.py` và `entry_recovery.py` đã test thật trên 5 phone).
- **Không đóng gói `.exe`:** Stack có PyQt6 WebEngine + PyTorch + EasyOCR nặng (~1.5–3 GB), dễ bị Windows Defender chặn nhầm và chậm khi giải nén; chọn chạy qua `.venv` + `.bat`.
- **Kẹt màn hình thì khởi động lại game 1 lần cho mỗi bước (2026-12-26):** `_restart_stuck_game` dùng ở mọi chỗ một bước không đi tiếp được (vào bước, trước khi chạy lại, về thành sau lỗi, thoát bước, task lỗi bất ngờ), kể cả màn hình đăng nhập và mua hàng (chỉ tắt game, không bấm gì). Chỉ `BLOCKED` khi chính bước đó kẹt lần nữa. `SAFETY_VIOLATION` vẫn khóa ngay. Phần mở đầu kẹt (`OPENING`) cũng được 1 lần; chưa đăng ký xong (`PENDING`) thì không, vì có thể tạo thêm nhân vật khách. Chỉ áp dụng cho điện thoại.
- **Đăng nhập sẵn trước khi ngủ (2026-12-26):** hết việc tới hạn thì `_log_in_ahead` vào account chạy kế tiếp (`peek_next_account` chọn giống `pop_due_script`), thử 1 lần, lỗi thì không khóa phone, tới giờ `_ensure_account` làm lại như cũ. Account chưa tạo, chưa chạy lần nào hoặc đang chờ thử lại thì tới giờ mới vào. Khi thức dậy không đọc lại tên thành phố nếu đã đọc được trước khi ngủ (`_ahead_confirmed`); vẫn đọc lại nếu game bị tắt/mở lại hoặc phone bị tạm tắt trên app.
- **Khóa file dữ liệu không còn phụ thuộc card mạng (2026-12-26):** trước đây khóa gồm cả `uuid.getnode()`, khởi động lại Windows có thể đổi số này và app không mở được (log ghi `unavailable ()`). Nay khóa chỉ dùng MachineGuid. Gặp file khóa cũ, `storage.py` tự tìm số card cũ (`machine_key.py`: card hiện có, ổ đĩa, shortcut gần đây), đổi khóa và để lại `desktop_storage.enc.bak_old_key`. Không tìm được thì hiện hộp thông báo và không động vào file. Code cũ hơn không mở được file đã đổi khóa.
- **App có adb riêng (2026-12-26):** `adb_tools.py` tải bản cố định 35.0.2 từ Google vào `platform-tools/` (không vào git); `setup_windows.bat`, `update_aoz.bat` và `run_desktop.bat` tự gọi khi thiếu. Mọi chỗ cần adb dùng `find_adb()`, không ghi cứng đường dẫn Xiaowei nữa. `AOZ_ADB_PATH` để ép dùng adb khác. Lỗi bất ngờ lúc khởi động phone nay thành `BLOCKED` kèm lý do.
- **Game tự tắt / đổi tài khoản lỗi (2026-12-25):** trong lúc chạy task, `PhoneFarmAdapter.watch_game` kiểm tra app đang ở trước (trước mỗi ESC và tối đa 15 giây một lần khi chụp); game mất thì `GameClosedError` (là `BaseException` để task không nuốt mất) cắt task ngay, runner mở lại game và chạy lại task, tối đa 3 lần/giờ rồi mới `BLOCKED`. Chỉ áp dụng cho điện thoại, LDPlayer thì không. Đổi tài khoản lỗi: thử lại ngay 1 lần, rồi 2 lượt nữa cách 5 phút (khởi động lại game trước, tài khoản khác vẫn chạy), rồi mới `BLOCKED`; sai cấu hình mật khẩu thì `BLOCKED` ngay.
- **Lịch tự động thức theo mốc sớm nhất (đổi 2026-12-24, thay quyết định "giữ mốc Gather cũ, bỏ qua `_building_wakes` từ lần chạy 2"):** mỗi lượt đọc lại giờ của từng xe (`gather_wake.py`) và giờ công trình (`build_clock.py`), thức khi xe đầu tiên về hoặc công trình xong; hai mốc cách nhau dưới 10 phút gộp làm một ở mốc sau. Giờ xe chỉ được nhận khi hai lần đọc giảm khớp nhau; không đọc được sau 3 phút → 4 giờ riêng cho xe đó. Giờ hành quân đọc ngay trên nút "Xuất phát" ở màn hình đội hình: trên 3 phút → tính luôn 4 giờ thu thập cho xe đó, không chờ; từ 3 phút trở xuống → chờ xe tới mỏ rồi đọc giờ thật. Quãng đường nhớ riêng từng xe. Thiếu xe → thử lại sau 30 phút, tối đa 2 lần liên tiếp.
- **Đóng menu ngăn kéo (Left Quick Menu):** Tuyệt đối không dùng Android `BACK/ESC` (vì game bật popup "Thoát Game"), phải bấm landmark đảo chính (`frame_main_city_island`).
- **Tài khoản `desktop_storage.enc` khóa theo phần cứng:** Chuyển sang máy Windows khác phải mã hóa lại theo `get_hardware_machine_id()` của máy đích, không copy thẳng file `.enc` cũ.

---

## 5. Trạng thái hiện tại
- **Đã xong & chạy ổn định trên máy mới (`integration/aoz-phone-farm` @ `bc5cd60`):**
  - Toàn bộ 13 task đã nghiệm thu và tích hợp; `EntryRecovery` đã xử lý được màn hình lộn xộn, `EXIT_GAME_MODAL` ("Không"), `PURCHASE_OR_RESOURCE_CONFIRM` false-positive, và màn hình con toàn màn hình không có nút `X`.
  - `GatherTask` đã map đúng `food/oil/iron/mineral`, đếm được >3 xe qua `FleetTracker` OCR, tính đúng `estimated_gather_time` (Mode A) / OCR (Mode B) và tái sử dụng mốc cũ.
  - `BuildingUpgradeTask` đã bỏ khóa cứng `Xưởng xe Lv.12 -> Lv.13`, bật `AUTO_UPGRADE_DEPENDENCY`, và thêm retry chờ ổn định `LOW_CONFIDENCE` ở `QUEUE_CHECK`.
  - Đã có sẵn `setup_windows.bat`, `run_desktop.bat`, `update_aoz.bat`.
- **Đang làm dở / Chưa gộp:**
  - Tính năng **In-App Self-Update** (`aoz_desktop/updater/`, `scripts/release/build_release_package.py`) đang nằm ở nhánh `e252e25` (`origin/integration/aoz`), **chưa** gộp vào `integration/aoz-phone-farm`.
  - Nút chạy hết toàn bộ account cho **riêng 1 phone lẻ** trên UI: backend đã có `aoz_bridge.py::runProfile`, nhưng `aoz_desktop/web/scripts/app.js` (hàm `executeRunNow`) đang trỏ nút `▶ Chạy ngay` vào `runNow` (chỉ chạy 1 account/1 script) và che mất nhánh `runProfile`.
  - Tài liệu/governance nội bộ ở workspace cũ `D:\Automation AI Tool\AOZ_ORCHESTRATION` (`.agents/`, `docs/knowledge/*.yaml`) chưa đồng bộ lên nhánh `integration/aoz-phone-farm`.

---

## 6. Bug đã biết, Code tạm bợ & Chỗ dễ làm hỏng
- **`desktop_storage.enc` cũ trên máy dev (`C:\Users\chitu\data\desktop_storage.enc`)** có thể vẫn lưu giá trị cũ `'march_timeout': 120` trong cấu hình script đã tạo trước đây dù schema mới mặc định là `600.0`.
- **`tests/desktop/test_manual_run_mode.py`** và **`tests/desktop/test_quality_gate_false_pass_prevention.py`** có một số fail có sẵn do mock cũ chưa cập nhật theo `engine.py`/`task_registry.py` hiện tại.
- **`test_building_upgrade_task.py`** có một số ca cũ (`test_03`, `test_26`, `test_36`, `test_39`–`test_42`) bị fail có sẵn từ trước các bản vá gần nhất *(chưa điều tra lại toàn bộ nguyên nhân của các ca cũ này)*.
- **Chỗ dễ làm hỏng:**
  - Không chạy `test_entry_recovery.py` chung tiến trình `pytest` trước `test_task_adapter.py` nếu đường dẫn máy cũ còn `AOZ_DEVICE_ISOLATION` (do `test_entry_recovery.py` từng chèn path ngoài vào `sys.path` — *chưa kiểm tra lại trên máy clone sạch không có `AOZ_DEVICE_ISOLATION`*).
  - **Không sửa tùy tiện** `patterns/*` hoặc `threshold` nhận diện ảnh nếu chưa kiểm tra trên ảnh chụp thực tế Note10+ (`400x822`), rất dễ gây click nhầm hoặc kẹt modal.

---

## 7. Việc tiếp theo cần làm (theo thứ tự ưu tiên)
1. **Xác nhận `BuildingUpgradeTask` (`Xưởng xe` trên Phone 5)** đã bấm nâng cấp qua `QUEUE_CHECK` ổn định sau bản sửa `c9ad2e4`.
2. **Tách hoặc thêm nút "Chạy Phone" trên UI (`aoz_desktop/web/scripts/app.js`)** gọi `runProfile(profileId)` để chạy hết mọi account của riêng 1 phone (song song với `▶ Chạy ngay` chạy 1 account).
3. **(Nếu cần Self-Update trong app)** Tạo nhánh thử nghiệm từ `integration/aoz-phone-farm`, cherry-pick/merge chọn lọc `aoz_desktop/updater/` + `scripts/release/build_release_package.py` từ `e252e25` (giữ nguyên `task_adapter.py`, `entry_recovery.py`, `patterns/` của `bc5cd60`).
4. **Dọn các test mock cũ** (`test_manual_run_mode.py`, `test_quality_gate_false_pass_prevention.py`, các test cũ trong `test_building_upgrade_task.py`) nếu muốn toàn bộ suite xanh 100%.

---

## 8. Quy tắc & Phong cách làm việc chủ dự án yêu cầu
- **TUYỆT ĐỐI KHÔNG hardcode tọa độ pixel `(x, y)`** cho bất kỳ nút/hộp thoại UI nào trong game. Thiếu landmark nào phải liệt kê tên `frame_<name>.png/.pickle` để người dùng cắt bằng `pattern_updater_gui.py` (hoặc dựa vào landmark đã xác nhận).
- **13 Task đã nghiệm thu là vùng khóa chặt:** Không tự ý sửa logic bên trong các task đã chốt khi chưa có sự đồng ý rõ ràng của chủ dự án; ưu tiên xử lý ở lớp `aoz_desktop/` hoặc `entry_recovery.py`.
- **Không tự tiện cập nhật code khi chưa hỏi / chưa chốt phương án** khi đang điều tra lỗi: khi phát hiện lỗi lạ, phải giải thích nguyên nhân + dẫn chứng log/ảnh trước rồi mới sửa theo lệnh.
- **Không đoán mò, không bịa kết quả test/log:** Mọi chẩn đoán phải dựa trên file code thực tế, log thực tế (`logs/aoz_desktop.log`), hoặc ảnh chụp màn hình thật.
