"""
Phone Farm Adapter / AdbDeviceAdapter cho Samsung Galaxy Note10+ (va thiet bi Android that).
Quan ly da ADB server ports [5037, 5038], tu dong discover port theo serial,
chup lossless PNG, chuan hoa ve width=400 va map nguoc toa do truoc khi click.
"""

import os
import re
import time
import subprocess
from typing import Dict, List, Optional, Tuple
import cv2
import numpy as np

import wifi_devices
from adb_tools import find_adb
from device_adapter import DeviceAdapter

try:  # Timing instrumentation (measurement only); no-op if unavailable.
    from aoz_desktop.runtime.timing import record as _timing_record
except Exception:  # pragma: no cover
    def _timing_record(name, seconds):
        return None
from roi_adapter import (
    AnchorType,
    detect_viewport_insets,
    get_anchor_for_frame,
    set_viewport_insets,
)


_WRAPPER_FUNCS = {"press_esc", "_press_esc", "click", "_click", "send_key", "android_keyevent",
                  "swipe", "_swipe", "click_box", "_click_box", "tap", "_tap"}


def _caller_chain(depth: int = 3) -> str:
    """Short 'file:line func' chain of the code that asked for an input event
    (adapter/wrapper frames skipped). Diagnostics only."""
    try:
        import sys as _sys
        frame = _sys._getframe(2)
        out = []
        while frame is not None and len(out) < depth:
            code = frame.f_code
            fname = os.path.basename(code.co_filename)
            if fname not in ("phone_farm_adapter.py", "device_adapter.py") and code.co_name not in _WRAPPER_FUNCS:
                out.append(f"{fname}:{frame.f_lineno} {code.co_name}")
            frame = frame.f_back
        return " <- ".join(out) or "?"
    except Exception:
        return "?"


class PhoneFarmAdapter(DeviceAdapter):
    """
    Adapter dieu khien dien thoai Android that qua ADB truc tiep.
    Tu dong discover serial tren cac port [5037, 5038] cua Xiaowei.
    """

    # Cache port theo serial giua cac instance
    _PORT_CACHE: dict = {}
    _TRANSPORT_CACHE: dict = {}

    UI_MATCH_THRESHOLDS = dict(
        DeviceAdapter.UI_MATCH_THRESHOLDS,
        formation_landmark=0.38, action_menu=0.29, gather_button=0.30,
        commander_skill_ready=0.38,
    )

    @classmethod
    def ui_search_padding(cls, name, ref_box):
        if name == "resource_search_base_vn":
            return (10, 10)
        if get_anchor_for_frame(name, ref_box) in (AnchorType.CENTER, AnchorType.BOTTOM):
            return (15, 25)
        return (0, 0)

    @classmethod
    def ui_center(cls, name, pixel_box, screen_size=None, *, ref_box=None):
        x, y = super().ui_center(name, pixel_box, screen_size, ref_box=ref_box)
        if name == "formation_preset_slot":
            if ref_box is not None and screen_size is not None:
                y = round((ref_box[0][1] + ref_box[1][1]) * 0.5 * screen_size[1])
            elif screen_size is not None:
                y = round(103 * screen_size[1] / cls.UI_BASELINE_SIZE[1])
            else:
                y = round(103 * cls.TARGET_SIZE[1] / cls.UI_BASELINE_SIZE[1])
        return x, y

    def confirm_ratio_input(self, sleep_fn=time.sleep) -> None:
        """Phone profile: commit through Android ENTER."""
        sleep_fn(0.2)
        self.check_cancelled()
        self.android_keyevent(66)
        sleep_fn(0.5)


    def __init__(
        self,
        serial: str,
        adb_path: Optional[str] = None,
        ports: Optional[List[int]] = None,
        target_width: int = 400,
    ):
        self.serial = str(serial).strip()
        adb_path = adb_path or find_adb()
        if not adb_path:
            raise FileNotFoundError("Máy tính không có adb. Hãy chạy setup_windows.bat để cài lại, rồi mở lại app.")
        self.adb_path = os.path.abspath(adb_path)
        self.ports = ports or [5037, 5038]
        self.target_width = int(target_width)

        self.active_port: Optional[int] = self._PORT_CACHE.get(self.serial)
        # Ten adb dang goi may nay: chinh la serial khi cam cap, "ip:port" khi noi wifi.
        self.transport: str = self._TRANSPORT_CACHE.get(self.serial, self.serial)
        self.raw_width: Optional[int] = None
        self.raw_height: Optional[int] = None
        self.scale: float = 1.0
        self.norm_height: Optional[int] = None

        self._last_raw_screenshot: Optional[np.ndarray] = None
        self._last_norm_screenshot: Optional[np.ndarray] = None

        # Vien den (top, bottom) theo pixel chuan hoa, do tu anh screencap.
        # None = chua do duoc -> roi_adapter dung gia tri lich su (844 -> 39).
        self.viewport_insets: Optional[Tuple[int, int]] = None
        self._pending_viewport_insets: Optional[Tuple[int, int]] = None

        if not os.path.exists(self.adb_path):
            # Mot so filesystem ao (Xiaowei) tra ve False voi os.path.exists()
            # du binary thuc su co the chay. Thu verify bang cach goi adb version.
            try:
                subprocess.run(
                    [self.adb_path, "version"],
                    capture_output=True, timeout=5, check=True
                )
            except Exception:
                raise FileNotFoundError(f"Khong tim thay hoac khong chay duoc adb tai: {self.adb_path}")

    def discover_port(self) -> int:
        """
        Quet danh sach cac port [5037, 5038] de tim port dang ket noi voi self.serial.
        Kiem tra cached port truoc de toi uu toc do.
        """
        # Thu cached port truoc
        cached = self._PORT_CACHE.get(self.serial)
        ports_to_try = [cached] + [p for p in self.ports if p != cached] if cached else self.ports

        print(f"[PhoneFarmAdapter] Dang tim kiem thiet bi {self.serial} tren cac port {ports_to_try}...")
        port = self._find_transport(ports_to_try)
        if port is None and wifi_devices.reconnect(self.adb_path, self.serial):
            port = self._find_transport(self.ports)
        if port is not None:
            return port

        raise ConnectionError(
            f"Khong tim thay thiet bi {self.serial} tren bat ky port nao trong {self.ports}."
        )

    def _find_transport(self, ports_to_try) -> Optional[int]:
        for port in ports_to_try:
            if port is None:
                continue
            try:
                res = subprocess.run(
                    [self.adb_path, "-P", str(port), "devices"],
                    capture_output=True,
                    text=True,
                    timeout=4,
                )
                if res.returncode == 0:
                    rows = [line.strip().split() for line in res.stdout.splitlines()]
                    states, names = wifi_devices.canonical({r[0]: r[1] for r in rows if len(r) == 2})
                    if states.get(self.serial) == "device":
                        name = names[self.serial]
                        if not wifi_devices.matches(self.adb_path, port, name, self.serial):
                            print(f"[PhoneFarmAdapter] {name} khong phai may {self.serial}: bo qua.")
                            continue
                        print(f"[PhoneFarmAdapter] [OK] Tim thay {self.serial} tren port {port} (status: device, {name}).")
                        self.active_port, self.transport = port, name
                        self._PORT_CACHE[self.serial] = port
                        self._TRANSPORT_CACHE[self.serial] = name
                        return port
            except Exception as e:
                print(f"[PhoneFarmAdapter] Loi kiem tra port {port}: {e}")
        return None

    def _ensure_connected(self) -> int:
        """Dam bao active_port hop le va thiet bi san sang."""
        if self.active_port is None:
            return self.discover_port()
        return self.active_port

    def _run_adb_cmd(self, cmd_args: List[str], retry_on_disconnect: bool = True, timeout: int = 10) -> subprocess.CompletedProcess:
        """Thuc thi lenh adb voi co che rediscover port neu thiet bi bi ngat ket noi."""
        self.check_cancelled()
        port = self._ensure_connected()
        full_cmd = [self.adb_path, "-P", str(port), "-s", self.transport] + cmd_args

        _t0 = time.perf_counter()
        try:
            res = subprocess.run(full_cmd, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            _timing_record("adb_timeout", time.perf_counter() - _t0)
            if retry_on_disconnect:
                print(f"[PhoneFarmAdapter] Command timed out tren port {port}. Thu rediscover...")
                self._PORT_CACHE.pop(self.serial, None)
                self.discover_port()
                return self._run_adb_cmd(cmd_args, retry_on_disconnect=False, timeout=timeout)
            raise

        _timing_record("screencap_adb" if "screencap" in cmd_args else "adb_cmd", time.perf_counter() - _t0)

        # Kiem tra neu loi device not found
        stderr_text = res.stderr.decode("utf-8", errors="ignore")
        if res.returncode != 0 and re.search(r"device ('[^']*' )?not found|device offline", stderr_text.lower()):
            if retry_on_disconnect:
                print(f"[PhoneFarmAdapter] Thiet bi mat ket noi tren port {port}. Dang rediscover port...")
                self._PORT_CACHE.pop(self.serial, None)
                self.discover_port()
                return self._run_adb_cmd(cmd_args, retry_on_disconnect=False, timeout=timeout)

        return res

    def connect(self) -> None:
        """Khoi tao ket noi va doc thong so man hinh."""
        self.discover_port()
        # Chup screenshot ban dau de xac dinh kich thuoc
        self.capture()
        print(f"[PhoneFarmAdapter] Ket noi thanh cong {self.serial}: raw={self.raw_width}x{self.raw_height}, norm={self.target_width}x{self.norm_height}, scale={self.scale:.6f}")

    # Per phone: average seconds of each capture method ("png", "raw").
    # inf = the phone does not support it. Kept across adapter instances.
    _CAPTURE_COST: Dict[str, Dict[str, float]] = {}
    _CAPTURE_COUNT: Dict[str, int] = {}
    _CAPTURE_PROBE_EVERY = 100

    def _pick_capture_method(self) -> str:
        """The faster method for this phone; the other one is re-measured now and then.

        PNG encoding on the phone takes 1-3.5 s, while the raw frame is ~2.5x
        more data over USB, so the winner depends on phone and hub load.
        """
        cost = self._CAPTURE_COST.setdefault(self.serial, {})
        count = self._CAPTURE_COUNT[self.serial] = self._CAPTURE_COUNT.get(self.serial, 0) + 1
        if "png" not in cost:
            return "png"
        if "raw" not in cost:
            return "raw"
        best, other = ("raw", "png") if cost["raw"] < cost["png"] else ("png", "raw")
        if count % self._CAPTURE_PROBE_EVERY == 0 and cost[other] != float("inf"):
            return other
        return best

    def _record_capture_cost(self, method: str, seconds: float) -> None:
        cost = self._CAPTURE_COST.setdefault(self.serial, {})
        old = cost.get(method)
        cost[method] = seconds if old is None else 0.5 * old + 0.5 * seconds

    def _screencap_uncompressed(self) -> Optional[np.ndarray]:
        """Same pixels as the PNG, without encoding; None when not usable."""
        try:
            res = self._run_adb_cmd(["exec-out", "screencap"], timeout=12)
        except subprocess.TimeoutExpired:
            return None
        data = res.stdout
        if res.returncode != 0 or not isinstance(data, bytes) or len(data) < 16:
            return None
        width, height, pixel_format = (int(v) for v in np.frombuffer(data, "<u4", 3))
        header = len(data) - width * height * 4
        # RGBA_8888 / RGBX_8888 only; header is 12 bytes (16 since Android 9).
        if pixel_format not in (1, 2) or header not in (12, 16):
            return None
        rgba = np.frombuffer(data, np.uint8, offset=header).reshape(height, width, 4)
        return cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR)

    def capture_raw(self) -> np.ndarray:
        """Chup screenshot goc (lossless) tu dien thoai."""
        started = time.perf_counter()
        if self._pick_capture_method() == "raw":
            image = self._screencap_uncompressed()
            if image is not None:
                self._record_capture_cost("raw", time.perf_counter() - started)
                self.raw_height, self.raw_width = image.shape[:2]
                self._last_raw_screenshot = image
                return image
            print(f"[PhoneFarmAdapter] {self.serial}: uncompressed screencap not usable, keeping PNG.")
            self._CAPTURE_COST[self.serial]["raw"] = float("inf")
            started = time.perf_counter()

        for attempt in range(2):             # now and then a picture arrives cut off (2027-01-01, 2027-01-02)
            res = self._run_adb_cmd(["exec-out", "screencap", "-p"], timeout=12)
            if res.returncode != 0 or not res.stdout:
                raise RuntimeError(f"Loi chup screencap tren {self.serial}: {res.stderr.decode('utf-8', errors='ignore')}")

            _t_dec = time.perf_counter()
            img_np = np.frombuffer(res.stdout, np.uint8)
            img_bgr = cv2.imdecode(img_np, cv2.IMREAD_COLOR)
            _timing_record("png_decode", time.perf_counter() - _t_dec)
            if img_bgr is not None:
                break
        if img_bgr is None:
            raise RuntimeError(f"Khong the decode anh PNG tu screencap (bytes={len(res.stdout)})")

        self._record_capture_cost("png", time.perf_counter() - started)
        self.raw_height, self.raw_width = img_bgr.shape[:2]
        self._last_raw_screenshot = img_bgr
        return img_bgr

    def capture(self) -> np.ndarray:
        """
        Chup screenshot lossless PNG, doc kich thuoc runtime,
        chuan hoa ve target_width=400 giu nguyen aspect ratio.
        TUYET DOI KHONG resize ve 400x652.
        """
        if self.watch_game and time.monotonic() - self._game_checked_at >= self.GAME_CHECK_EVERY_S:
            self._check_game_open()
        raw_bgr = self.capture_raw()
        h, w = raw_bgr.shape[:2]

        self.scale = self.target_width / float(w)
        self.norm_height = round(h * self.scale)

        norm_bgr = cv2.resize(raw_bgr, (self.target_width, self.norm_height), interpolation=cv2.INTER_AREA)
        self._last_norm_screenshot = norm_bgr
        self._update_viewport_insets(raw_bgr)
        return norm_bgr

    def _update_viewport_insets(self, raw_bgr: np.ndarray) -> None:
        """Do vien den tren anh goc va dang ky cho roi_adapter (thread hien tai).

        Lan do dau tien duoc nhan ngay; sau do mot gia tri khac chi duoc nhan khi
        hai lan chup lien tiep cung ra gia tri do (chong nhieu khi loading /
        chuyen canh). Anh khong dang tin (den toan bo) thi giu gia tri cu.
        """
        detected = detect_viewport_insets(raw_bgr)
        if detected is not None:
            measured = (int(detected[0] * self.scale), int(detected[1] * self.scale))
            if self.viewport_insets is None or measured == self.viewport_insets:
                if self.viewport_insets is None:
                    print(f"[PhoneFarmAdapter] Viewport insets {self.serial}: top={measured[0]} bottom={measured[1]} (norm px)")
                self.viewport_insets = measured
                self._pending_viewport_insets = None
            elif measured == self._pending_viewport_insets:
                print(f"[PhoneFarmAdapter] Viewport insets {self.serial} doi {self.viewport_insets} -> {measured}")
                self.viewport_insets = measured
                self._pending_viewport_insets = None
            else:
                self._pending_viewport_insets = measured
        if self.viewport_insets is not None and self.norm_height:
            set_viewport_insets(self.norm_height, *self.viewport_insets)

    def capture_game_area(self) -> np.ndarray:
        """Tuong thich interface Task cu: tra ve anh screenshot chuan hoa."""
        return self.capture()

    def capture_screenshot(self) -> np.ndarray:
        """Alias cho capture() tuong thich EntryRecovery va adapter interfaces."""
        return self.capture()

    def click(self, norm_x: int, norm_y: int) -> None:
        """
        Nhan toa do normalized (400xH), quy doi sang toa do dien thoai that,
        va gui lenh adb shell input tap.
        """
        dev_x, dev_y = self.map_to_device(norm_x, norm_y)
        print(f"[PhoneFarmAdapter] CLICK norm=({norm_x}, {norm_y}) -> device=({dev_x}, {dev_y}) [scale={self.scale:.4f}] by {_caller_chain(2)}")
        self._run_adb_cmd(["shell", "input", "tap", str(dev_x), str(dev_y)])

    def swipe(self, norm_x1: int, norm_y1: int, norm_x2: int, norm_y2: int, duration_ms: int = 500) -> None:
        """Quy doi toa do normalized va thuc hien swipe tren thiet bi that."""
        dx1, dy1 = self.map_to_device(norm_x1, norm_y1)
        dx2, dy2 = self.map_to_device(norm_x2, norm_y2)
        print(f"[PhoneFarmAdapter] SWIPE norm=({norm_x1},{norm_y1})->({norm_x2},{norm_y2}) => dev=({dx1},{dy1})->({dx2},{dy2}) [{duration_ms}ms] by {_caller_chain(2)}")
        self._run_adb_cmd(["shell", "input", "swipe", str(dx1), str(dy1), str(dx2), str(dy2), str(duration_ms)])

    def send_key(self, key: str) -> None:
        """Map cac phim string thong dung ve keyevent Android."""
        if key == "{ESC}":
            self.android_keyevent(4)
        elif key == "{ENTER}":
            self.android_keyevent(66)
        else:
            print(f"[PhoneFarmAdapter] Warning: Phim {key} chua co mapping, bo qua.")

    def android_keyevent(self, keycode: int) -> None:
        """Gui Android keyevent (4 = BACK, 66 = ENTER, v.v.)."""
        if int(keycode) == 4:
            self._check_game_open()
        if int(keycode) == 4:
            print(f"[PhoneFarmAdapter] KEYEVENT keycode=4 (BACK/ESC) by {_caller_chain(4)}")
        else:
            print(f"[PhoneFarmAdapter] KEYEVENT keycode={keycode} by {_caller_chain(1)}")
        self._run_adb_cmd(["shell", "input", "keyevent", str(keycode)])

    # ---- Game process control (used by startup frozen-game recovery and the
    # manual "Restart game" button). Package names mirror the orchestrator.
    GAME_PACKAGES = ("com.camelgames.aoz.vn", "com.camelgames.aoz")

    def _shell_out(self, *args: str) -> str:
        res = self._run_adb_cmd(["shell", *args])
        return res.stdout.decode("utf-8", errors="ignore").strip()

    # Bat boi ProfileRunner trong luc chay task: game tat thi dung task ngay bang GameClosedError.
    watch_game = False
    GAME_CHECK_EVERY_S = 15.0
    _game_checked_at = 0.0

    def get_current_package(self) -> Optional[str]:
        """App dang o truoc; "android" = bang bao loi cua Android; None = khong biet (thanh thong bao, IME...)."""
        out = self._shell_out("dumpsys window | grep -E 'mCurrentFocus|mFocusedApp'")
        for key in ("mCurrentFocus", "mFocusedApp"):
            for line in out.splitlines():
                if key not in line or "=null" in line:
                    continue
                if "Application Error" in line or "Application Not Responding" in line:
                    return "android"
                m = re.search(r"\bu\d+ ([A-Za-z][\w.]*)/", line)
                if m:
                    return m.group(1)
                if key == "mCurrentFocus":
                    return None              # bang he thong dang che: chua ket luan duoc
        return None

    def _game_covered_by(self) -> Optional[str]:
        front = self.get_current_package()
        if front is None or "camelgames" in front:
            return None
        if front == "android" or "launcher" in front or self.running_game_package() is None:
            return front
        # Bang thanh toan / dang nhap Google nam tren game: game van con do.
        return None if front.startswith(("com.android.vending", "com.google.android.")) else front

    def game_closed(self) -> Optional[str]:
        """App dang o cho cua game khi game da tat; None = game con mo hoac khong chac. Xem 2 lan."""
        try:
            if self._game_covered_by() is None:
                return None
            time.sleep(1.0)
            return self._game_covered_by()
        except InterruptedError:
            raise
        except Exception as e:
            print(f"[PhoneFarmAdapter] Khong kiem tra duoc game con mo khong: {e}")
            return None

    def _check_game_open(self) -> None:
        if not self.watch_game:
            return
        self._game_checked_at = time.monotonic()
        front = self.game_closed()
        if front:
            from device_adapter import GameClosedError
            print(f"[PhoneFarmAdapter] GAME DA TAT: dang hien {front}")
            raise GameClosedError(front)

    def running_game_package(self) -> Optional[str]:
        """Package of the running AOZ game, or None."""
        for pkg in self.GAME_PACKAGES:
            out = self._shell_out("pidof", pkg)
            if out and any(p.isdigit() for p in out.split()):
                return pkg
        return None

    def _installed_game_package(self) -> str:
        out = self._shell_out("pm", "list", "packages", "camelgames")
        for pkg in self.GAME_PACKAGES:
            if f"package:{pkg}" in out:
                return pkg
        return self.GAME_PACKAGES[0]

    def stop_game(self) -> bool:
        """Force-stop the AOZ game. True when no game process remains."""
        pkg = self.running_game_package() or self._installed_game_package()
        print(f"[PhoneFarmAdapter] FORCE-STOP {pkg} by {_caller_chain(2)}")
        self._run_adb_cmd(["shell", "am", "force-stop", pkg])
        time.sleep(2.0)
        return self.running_game_package() is None

    def launch_game(self, timeout_s: float = 30.0) -> bool:
        """Launch the AOZ game; True once its process is up."""
        pkg = self._installed_game_package()
        print(f"[PhoneFarmAdapter] LAUNCH {pkg}")
        self._run_adb_cmd(["shell", "monkey", "-p", pkg, "-c",
                           "android.intent.category.LAUNCHER", "1"])
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if self.running_game_package():
                return True
            time.sleep(1.0)
        return False

    def restart_game(self) -> bool:
        """Force-stop then relaunch the AOZ game."""
        self.stop_game()
        return self.launch_game()

    def input_text(self, text: str) -> None:
        """Nhap text qua adb shell input text."""
        escaped = text.replace(" ", "\\ ")
        self._run_adb_cmd(["shell", "input", "text", escaped])

    def android_input_text(self, text: str) -> None:
        """Alias cho input_text tuong thich contract Task."""
        self.input_text(text)

    def android_long_press(self, norm_x: int, norm_y: int, duration_ms: int = 1800) -> None:
        """Thuc hien long press tai toa do normalized (tu dong adapt BOTTOM neu o day man hinh)."""
        if self.norm_height != 652 and norm_y > 550:
            if 600 <= norm_y <= 630 and norm_x <= 35:
                # Android text input field bar on phone: sits above system nav bar at device y~1005
                dev_x = 35
                dev_y = int(1005 * (self.raw_height / 1110.0)) if self.raw_height else 1005
                norm_x, norm_y = self.map_to_normalized(dev_x, dev_y)
            else:
                norm_y = self.norm_height - (652 - norm_y)
        dev_x, dev_y = self.map_to_device(norm_x, norm_y)
        print(f"[PhoneFarmAdapter] LONG_PRESS norm=({norm_x}, {norm_y}) -> device=({dev_x}, {dev_y}) [{duration_ms}ms]")
        self._run_adb_cmd(["shell", "input", "swipe", str(dev_x), str(dev_y), str(dev_x), str(dev_y), str(duration_ms)])

    @staticmethod
    def _select_all_toolbar_center(screenshot: np.ndarray) -> Optional[Tuple[int, int]]:
        """Locate the first item in Android's text-selection toolbar.

        Hermes renders the Vietnamese ``Chọn tất cả`` action immediately above
        the bottom editor.  Detecting the white toolbar first prevents a blind
        tap into the game when long-press did not open native selection.
        """
        if screenshot is None or screenshot.size == 0:
            return None
        h, w = screenshot.shape[:2]
        x1, x2 = int(0.03 * w), int(0.28 * w)
        y1, y2 = max(0, h - 130), max(0, h - 111)
        roi = screenshot[y1:y2, x1:x2]
        if roi.size == 0:
            return None
        white_ratio = float(np.mean(np.all(roi > 200, axis=2)))
        if white_ratio < 0.75:
            return None
        return round(0.145 * w), h - 109

    @staticmethod
    def _text_selection_visible(screenshot: np.ndarray) -> bool:
        """Verify Android selection handles/highlight appeared in the editor."""
        if screenshot is None or screenshot.size == 0:
            return False
        h, w = screenshot.shape[:2]
        roi = screenshot[max(0, h - 97):max(0, h - 47), :int(0.20 * w)]
        if roi.size == 0:
            return False
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        cyan = (
            (hsv[:, :, 0] >= 80) & (hsv[:, :, 0] <= 110)
            & (hsv[:, :, 1] > 80) & (hsv[:, :, 2] > 100)
        )
        return int(np.count_nonzero(cyan)) >= 250

    def select_all_text(self, norm_x: int = 20, norm_y: int = 618, duration_ms: int = 1800) -> bool:
        """Open and click native ``Chọn tất cả``, then verify selection."""
        self.android_long_press(norm_x, norm_y, duration_ms)
        time.sleep(0.35)
        menu_screen = self.capture_game_area()
        center = self._select_all_toolbar_center(menu_screen)
        if center is None:
            print("[PhoneFarmAdapter] SELECT_ALL toolbar not detected; refusing blind tap")
            return False
        print(f"[PhoneFarmAdapter] SELECT_ALL toolbar detected; clicking norm={center}")
        self.click(*center)
        time.sleep(0.20)
        selected_screen = self.capture_game_area()
        selected = self._text_selection_visible(selected_screen)
        print(f"[PhoneFarmAdapter] SELECT_ALL selection_verified={selected}")
        return selected

    def get_scale(self) -> float:
        return self.scale

    def get_normalized_dimensions(self) -> Tuple[int, int]:
        return (self.target_width, self.norm_height or 822)

    def get_device_dimensions(self) -> Tuple[int, int]:
        # Verified Samsung S10+ fallback; live capture dimensions take precedence.
        return (self.raw_width or 1080, self.raw_height or 2280)

    @property
    def device_type(self) -> str:
        """Identify this adapter as physical PHONE."""
        return "PHONE"

    def confirm_ime(self) -> None:
        """Gui phim ENTER (keycode 66) de confirm/commit du lieu dang go tren IME va giai phong IME."""
        print(f"[PhoneFarmAdapter] confirm_ime: sending KEYCODE_ENTER (66)")
        self.android_keyevent(66)
        time.sleep(0.4)

    def dismiss_ime(self) -> None:
        """Dong soft keyboard an toan neu con hien thi de tranh che khuat button/landmarks."""
        print(f"[PhoneFarmAdapter] dismiss_ime: checking IME visibility")
        try:
            res = self._run_adb_cmd(["shell", "dumpsys", "input_method"], timeout=4)
            stdout_str = res.stdout.decode("utf-8", errors="ignore") if hasattr(res, "stdout") else ""
            if "mIsInputViewShown=true" in stdout_str or "mCurMethod=" in stdout_str:
                self.android_keyevent(66)
                time.sleep(0.2)
        except Exception as e:
            print(f"[PhoneFarmAdapter] dismiss_ime warning: {e}")

    def is_field_focused(self, field_type: str = "any") -> bool:
        """
        Kiem tra xem field dang co focus hop le qua dumpsys input_method.
        - 'password': inputType 0x80081 hoac 524417 (TYPE_TEXT_VARIATION_PASSWORD).
        - 'username' / 'text': inputType 0x80001 hoac 524289.
        - 'any': mServedInputConnectionWrapper != null va inputType != 0x0.
        """
        try:
            res = self._run_adb_cmd(["shell", "dumpsys", "input_method"], timeout=4)
            out = res.stdout.decode("utf-8", errors="ignore") if hasattr(res, "stdout") else ""
            if "mServedInputConnectionWrapper=null" in out:
                return False
            idx = out.find("mCurrentTextBoxAttribute:")
            if idx != -1:
                chunk = out[idx:idx + 350]
                if field_type == "password":
                    return "0x80081" in chunk or "524417" in chunk
                elif field_type in ("username", "text"):
                    return "0x80001" in chunk or "524289" in chunk
                else:
                    return "inputType=0x0" not in chunk
            return False
        except Exception as e:
            print(f"[PhoneFarmAdapter] is_field_focused warning: {e}")
            return False

    def ensure_field_focused(self, norm_x: int, norm_y: int, field_type: str = "any", max_attempts: int = 3) -> bool:
        """
        Dam bao o input nhan duoc focus that su truoc khi go text.
        Tap vao toa do va kiem tra dumpsys input_method.
        """
        for attempt in range(max_attempts):
            if self.is_field_focused(field_type):
                print(f"[PhoneFarmAdapter] Field '{field_type}' is ALREADY focused.")
                return True
            target_y = norm_y
            if field_type == "password" and attempt > 0 and self.norm_height > 700:
                target_y = norm_y + 10
            print(f"[PhoneFarmAdapter] ensure_field_focused attempt {attempt + 1}/{max_attempts} at ({norm_x}, {target_y})...")
            self.click(norm_x, target_y)
            time.sleep(0.4)
            if self.is_field_focused(field_type):
                print(f"[PhoneFarmAdapter] Field '{field_type}' successfully focused.")
                return True
        return self.is_field_focused(field_type)

    def clear_field(self) -> None:
        """Xoa sach noi dung dang co trong input field bang batch keyevents."""
        print(f"[PhoneFarmAdapter] clear_field: clearing text")
        del_keys = ["67"] * 35
        self._run_adb_cmd(["shell", "input", "keyevent", "123", *del_keys])
        time.sleep(0.1)

    @property
    def supports_shake(self) -> bool:
        """Phone Farm does not support software shake/sensor injection."""
        return False

    def shake(self) -> bool:
        """Physical phone hardware cannot simulate accelerometer shake via ADB."""
        return False


# Alias
AdbDeviceAdapter = PhoneFarmAdapter

