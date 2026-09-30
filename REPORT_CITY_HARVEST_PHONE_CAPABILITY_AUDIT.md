# REPORT: CITY HARVEST PHONE CAPABILITY AUDIT & FEASIBILITY ANALYSIS

**Target Task:** `CityHarvestTask` (`city_harvest_task.py`)  
**Target Hardware:** Samsung Galaxy Note10+ Farm (5 Physical Devices)  
**Audit Type:** Read-Only Capability Discovery & Technical Feasibility Audit (NO Implementation)  
**Date:** 2026-09-30  
**Status:** **AUDIT COMPLETE — PROPOSAL: LDPLAYER-ONLY (OR CAPABILITY-GATED)**

---

## 1. Executive Summary

A comprehensive read-only audit of `city_harvest_task.py`, `D:\xiaowei_android\`, and live physical Samsung Galaxy Note10+ devices was conducted to determine how (and whether) `CityHarvestTask` can be supported on physical phone farm hardware.

### Key Audit Findings:
1. **Xiaowei:** Has **0** sensor simulation, shake CLI, or accelerometer injection capabilities. `xiaowei.exe` only handles USB screen mirroring, input events, and network connection handshakes.
2. **Android ADB on Note10+:** Physical Note10+ devices run stock Samsung OneUI ROM (`SELinux: enforcing`, `uid=2000(shell)`, unrooted). Android's sensor architecture connects the `LSM6DSO Acceleration Sensor` directly to Samsung's hardware SensorHub (SSP) via I2C/SPI bus. Standard ADB shell provides **0** CLI capabilities to inject sensor events into 3rd-party apps. Commands like `adb emu sensor` are emulator-exclusive (QEMU).
3. **Age of Origins Game Engine:** Unity3D game process (`package=unknown_package_pid_9330`) registers a direct listener for `LSM6DSO Acceleration Sensor`. The game provides **no universal in-city UI button** for collecting all building-produced resources.
4. **Feasibility Verdict:** Software-triggered shake harvest is **strictly impossible on non-rooted physical Android phones via ADB**. `CityHarvestTask` must be classified as **`LDPLAYER_ONLY`** (or gated via `supports_city_harvest_shake = False`), preventing false successes or broken executions on Phone Farm.

---

## 2. Answers to All 11 Mandatory Audit Questions

### Q1. CityHarvest Business Flow Hiện Tại
`CityHarvestTask` tuân thủ ADR-0005 với lifecycle 5 bước:
1. **`ENTRY`**: Kiểm tra trạng thái màn hình ban đầu qua `EntryRecovery`.
2. **`MAIN_CITY` / `STABILIZING_SCREEN`**: Đảm bảo game ở `MAIN_CITY`, đóng modal quảng cáo/popup bằng `find_close_x_button` hoặc neutral tap `(350, 400)`. Cấm blind ESC tại `MAIN_CITY`.
3. **`SHAKING_DEVICE`**: Kích hoạt giả lập rung thiết bị (shake/rock) để game tự động thu gom toàn bộ tài nguyên (Food, Oil, Steel, Mineral) đang sẵn có tại các công trình.
4. **`HARVEST_VERIFY`**: Chờ animation thu hoạch hoàn tất (`post_shake_delay_s = 2.0s`) và xác nhận lại màn hình vẫn là `MAIN_CITY` sạch.
5. **`COMPLETE`**: Kết thúc thành công (`CityHarvestResult.SUCCESS`).

### Q2. Chính Xác 10 Dependency `ldconsole` Nằm Ở Đâu
Toàn bộ các tham chiếu `ldconsole` trong `city_harvest_task.py` tập trung 100% tại phương thức `_trigger_shake()` (dòng 488 - 540):
1. **Dòng 488**: Docstring tham chiếu lệnh CLI `ldconsole.exe rock --index <idx>`.
2. **Dòng 502**: Khởi tạo biến `ldconsole_path = None`.
3. **Dòng 503**: Kiểm tra method `hasattr(self.adapter, "_resolve_ldconsole_path")`.
4. **Dòng 505**: Gọi `self.adapter._resolve_ldconsole_path()`.
5. **Dòng 509**: Guard `if not ldconsole_path:`.
6. **Dòng 511**: Đọc thuộc tính `getattr(self.adapter, "_ldconsole_path", None)`.
7. **Dòng 512**: Hardcoded path candidate `r"D:\LDPlayer\LDPlayer9\ldconsole.exe"`.
8. **Dòng 513**: Hardcoded path candidate `r"C:\LDPlayer\LDPlayer9\ldconsole.exe"`.
9. **Dòng 516**: Gán `ldconsole_path = candidate`.
10. **Dòng 519**: Kiểm tra `if ldconsole_path and os.path.isfile(ldconsole_path):`.
11. **Dòng 529**: Lệnh thực thi `subprocess.run([ldconsole_path, "rock", "--index", str(idx)], ...)`.
12. **Dòng 536**: Log dispatch `print(f"[CityHarvestTask] Native ldconsole rock dispatched to instance {idx}")`.
13. **Dòng 539**: Log warning `print(f"[CityHarvestTask] Warning: ldconsole rock failed ({e}), falling back to Ctrl+6")`.
*(Ngoài ra, fallback Win32 tại dòng 542 - 575 trực tiếp gọi `user32.keybd_event` để gửi tổ hợp phím `Ctrl + 6` vào cửa sổ Windows của LDPlayer).*

### Q3. Xiaowei Có Shake / Sensor Capability Không
**KHÔNG.**
- Đã audit toàn bộ thư mục `D:\xiaowei_android\`:
  - `xiaowei.exe`: Binary quét regex tìm thấy 0 match cho `sensor`, 0 match cho `accelerometer`. 98 lần xuất hiện từ `shake` thực chất là các chuỗi mạng TLS handshake (`server_handshake`, `handshake timeout`) từ thư viện Rust.
  - `bridge.exe`: Tiến trình wrapper khởi chạy command.
  - `tools\`: Chứa `adb.exe`, `util` (APK/JAR hỗ trợ capture màn hình và bàn phím), `XWCaptureScreen`, `XWKeyboard.apk`.
  - Không có bất kỳ CLI command, plugin, hay API nào hỗ trợ giả lập gia tốc kế hay gửi lệnh shake.

### Q4. ADB Trên Note10+ Có Inject Sensor Thực Tế Được Không
**KHÔNG.**
- **Kiểm tra dịch vụ Android:**
  - `dumpsys sensorservice`: Xác nhận Note10+ có 40 cảm biến phần cứng thật. `com.unity3d.player` và tiến trình game AOZ lắng nghe trực tiếp phần cứng `LSM6DSO Acceleration Sensor` qua Sensor HAL.
  - `cmd sensorservice`: Chỉ hỗ trợ các lệnh quản lý trạng thái UID (`get-uid-state`, `set-uid-state`, `reset-uid-state`). **Không có lệnh inject sensor**.
  - `cmd sensor_service`: Không tồn tại trên thiết bị.
  - `adb emu sensor`: Không hoạt động trên điện thoại thật (chỉ dành cho QEMU emulator console).
- **Kiểm tra evdev input:**
  - `getevent -p`: Liệt kê các thiết bị input (`sec_e-pen`, `gpio_keys`, `hall`, `grip_sensor`, `ssp_context`). Cảm biến gia tốc `LSM6DSO` nằm trên bus I2C/SPI nối vào Samsung SensorHub (SSP), không lộ diện dưới dạng Linux evdev node để ghi `sendevent`.
- **Quyền hạn hệ thống:**
  - Shell chạy dưới `uid=2000(shell)`, `SELinux: context=u:r:shell:s0`. Thiết bị không có `su` (unrooted).
  - API `SensorManager.injectSensorEvent()` trong Android framework yêu cầu permission cấp hệ thống (`signatureOrSystem`), shell không có quyền kích hoạt chế độ data injection trên stock ROM.

### Q5. Game Có Alternative UI / Gesture Không
**KHÔNG.**
- **Về UI:** Trong Age of Origins, Camel Games **không thiết kế nút bấm "Thu hoạch tất cả"** trên giao diện Main City. Nút thu hoạch duy nhất trên UI là Kỹ năng Chỉ huy "Bội thu" (Harvest Skill), thuộc về `CommanderSkillTask` (đã rollout PASS 5/5, cooldown 24h).
- **Về Gesture:** Người chơi có thể vuốt tay chạm vào từng bubble tài nguyên bay lơ lửng trên từng nhà máy. Tuy nhiên:
  - Bản đồ thành phố là không gian 3D isometric có thể bị pan/zoom tùy ý.
  - Vị trí các mỏ tài nguyên khác nhau hoàn toàn giữa các tài khoản và cấp độ công trình.
  - Cơ chế vuốt từng nhà không tương thích với contract `CityHarvestTask` hiện tại (vốn dựa trên 1 trigger shake toàn màn hình).

### Q6. Kết Quả Optional Single-Phone Probe
**BƯỚC NÀY ĐÃ ĐƯỢC DỪNG (STOP) THEO ĐÚNG NGUYÊN TẮC AN TOÀN:**
- Theo quy định tại Phase 3: *"Chỉ được chạy nếu audit tìm thấy một phương án software shake rõ ràng, không cần root và không có nguy cơ thay đổi hệ thống. Nếu không có phương án đủ an toàn: STOP, không thử đoán."*
- Vì không tồn tại cơ chế software shake an toàn nào trên Note10+ không root, Agent **không gửi bất kỳ lệnh đoán mù hoặc can thiệp không xác định nào vào điện thoại thật**.

### Q7. Phương Án Khả Thi Nhất
Phương án khả thi và trung thực nhất về mặt kỹ thuật phần mềm:
- **Phương án 1 (Khuyến nghị cao nhất):** Phân loại `CityHarvestTask = LDPLAYER_ONLY`. Bổ sung capability flag `supports_city_harvest_shake` vào `DeviceAdapter` (`True` cho `LDPlayerAdapter`, `False` cho `PhoneFarmAdapter`).
- **Phương án 2 (Phần cứng):** Nếu người dùng bắt buộc cần harvest trên Phone Farm, phải sử dụng cơ chế rung vật lý bên ngoài (ví dụ giá đỡ rung cơ học hoặc rung motor của farm), không thể điều khiển bằng ADB thuần.

### Q8. Có Cần Root Không
- **CÓ.** Nếu muốn ép Android cho phép phần mềm inject sensor event vào Sensor HAL, thiết bị bắt buộc phải root để patch HAL hoặc cài đặt Xposed/Frida module can thiệp vào `SensorManager`.
- Việc root 5 máy Note10+ là **rủi ro rất cao** (ảnh hưởng Knox, bảo mật, độ ổn định farm) và **không được khuyến nghị**.

### Q9. Có Cần Sửa Shared DeviceAdapter Contract Không
**CÓ (Đề xuất thêm capability query, không phá vỡ contract cũ):**
- Thêm thuộc tính hoặc method vào `DeviceAdapter`:
  ```python
  class DeviceAdapter(ABC):
      @property
      def supports_shake(self) -> bool:
          return False

      def shake(self) -> bool:
          return False
  ```
- `LDPlayerAdapter`: Triển khai `supports_shake = True`, chuyển toàn bộ logic `ldconsole rock` và `Ctrl+6` từ `CityHarvestTask` vào `LDPlayerAdapter.shake()`.
- `PhoneFarmAdapter`: Triển khai `supports_shake = False`, `shake()` trả về `False` ngay lập tức.
- `CityHarvestTask`: Loại bỏ hoàn toàn 10 hardcoded `ldconsole` và Win32 `Ctrl+6`. Chỉ gọi `self.adapter.shake()`. Nếu adapter không hỗ trợ shake, task kết thúc có kiểm soát với `UNSUPPORTED_ON_DEVICE` hoặc skip an toàn.

### Q10. CityHarvest Có Thể Rollout Phone Farm Hay Phải Giữ LDPlayer-Only
- **`CityHarvestTask` PHẢI GIỮ `LDPLAYER_ONLY`** (hoặc `UNSUPPORTED_ON_PHONE`).
- **Tuyệt đối không fake success:** Không được giả lập PASS khi không thực sự thu hoạch được tài nguyên trong game.

### Q11. Cam Kết Thực Thi
- **TUÂN THỦ TUYỆT ĐỐI:** Không sửa code `CityHarvestTask`, không sửa shared foundation, không rollout cho đến khi User có chỉ thị duyệt (APPROVE) chính thức.

---

## 3. Ma Trận Phân Loại Các Phương Án (Phase 2 Classification)

| Phương Án | Supported | Bằng Chứng Kỹ Thuật | Cần Root? | Ảnh Hưởng 5-Phone Farm? | Phá Compat LDPlayer? | Mức Rủi Ro |
|:---|:---:|:---|:---:|:---:|:---:|:---:|
| **A. `XIAOWEI_NATIVE_SHAKE`** | **NO** | Binary `xiaowei.exe` 0 sensor strings, tools chỉ gồm screen/key | Không | Không áp dụng | Không | Thấp |
| **B. `ADB_SENSOR_INJECTION`** | **NO** | `cmd sensorservice` không có inject CLI; LSM6DSO qua I2C/SSP | Có | Rất cao (yêu cầu root/patch) | Không | Cực cao |
| **C. `GAME_UI_EQUIVALENT`** | **NO** | AOZ không có nút "Harvest All" trên UI Main City | Không | Không áp dụng | Không | Thấp |
| **D. `GAME_GESTURE_EQUIVALENT`** | **NO** | Vuốt từng mỏ phụ thuộc camera/pan/zoom, sai contract task | Không | Phải viết lại task từ đầu | Có | Cao |
| **E. `PHYSICAL_SHAKE_ONLY`** | **YES** | Cảm biến phần cứng `LSM6DSO` phản hồi khi điện thoại chuyển động thật | Không | Cần phần cứng rung cơ học | Không | Trung bình |
| **F. `UNSUPPORTED_ON_PHONE`** | **YES** | Phân loại chuẩn kiến trúc: Shake là tính năng emulator-only | Không | An toàn tuyệt đối (skip clean) | Không | **KHÔNG RỦI RO** |

---

## 4. Đề Xuất Kiến Trúc Cuối (Phase 4 Architectural Proposal)

Khi User duyệt hướng đi, kiến trúc chuẩn hóa sẽ tách biệt hoàn toàn trách nhiệm:

```mermaid
flowchart TD
    Task["CityHarvestTask"] --> Check{"adapter.supports_shake?"}
    Check -- Yes --> ShakeCall["adapter.shake()"]
    Check -- No --> Terminate["Return UNSUPPORTED_ON_DEVICE / SAFE_SKIP"]
    
    subgraph LDPlayer_Runtime
        ShakeCall --> LD["LDPlayerAdapter.shake()"]
        LD --> Rock["ldconsole rock --index <idx>"]
        Rock -- Fallback --> Hotkey["Ctrl + 6"]
    end
    
    subgraph PhoneFarm_Runtime
        ShakeCall -.-> PF["PhoneFarmAdapter.shake() -> False"]
    end
```

- **`CityHarvestTask`** trở nên 100% độc lập với nền tảng, không còn bất kỳ dòng code `ldconsole` hay Win32 nào.
- Hệ thống duy trì tính trung thực cao nhất: báo cáo chính xác khả năng của phần cứng, không sinh lỗi và không fake kết quả.
