"""Physical Android phone adapter copied from the AOZ phone-farm projects.

It discovers the device across the Xiaowei ADB server ports, captures lossless
PNG screenshots, normalizes them to width 400, and maps normalized inputs back
to physical-device coordinates.
"""

import os
import subprocess
from typing import List, Optional, Tuple

import cv2
import numpy as np

from device_adapter import DeviceAdapter


class PhoneFarmAdapter(DeviceAdapter):
    _PORT_CACHE: dict = {}

    def __init__(self, serial: str,
                 adb_path: str = r"D:\xiaowei_android\tools\adb.exe",
                 ports: Optional[List[int]] = None,
                 target_width: int = 400):
        self.serial = str(serial).strip()
        self.adb_path = os.path.abspath(adb_path)
        self.ports = ports or [5037, 5038]
        self.target_width = int(target_width)
        self.active_port: Optional[int] = self._PORT_CACHE.get(self.serial)
        self.raw_width: Optional[int] = None
        self.raw_height: Optional[int] = None
        self.scale = 1.0
        self.norm_height: Optional[int] = None
        self._last_raw_screenshot: Optional[np.ndarray] = None
        self._last_norm_screenshot: Optional[np.ndarray] = None
        if not os.path.exists(self.adb_path):
            try:
                subprocess.run([self.adb_path, "version"], capture_output=True,
                               timeout=5, check=True)
            except Exception as exc:
                raise FileNotFoundError(
                    f"ADB executable is unavailable: {self.adb_path}"
                ) from exc

    def discover_port(self) -> int:
        cached = self._PORT_CACHE.get(self.serial)
        ports = ([cached] + [p for p in self.ports if p != cached]
                 if cached else self.ports)
        print(f"[PhoneFarmAdapter] discovering {self.serial} on {ports}")
        for port in ports:
            if port is None:
                continue
            try:
                result = subprocess.run(
                    [self.adb_path, "-P", str(port), "devices"],
                    capture_output=True, text=True, timeout=4)
                if result.returncode == 0 and any(
                    line.split()[:2] == [self.serial, "device"]
                    for line in result.stdout.splitlines()
                ):
                    self.active_port = port
                    self._PORT_CACHE[self.serial] = port
                    print(f"[PhoneFarmAdapter] found {self.serial} on port {port}")
                    return port
            except Exception as exc:
                print(f"[PhoneFarmAdapter] port {port} probe failed: {exc}")
        raise ConnectionError(f"Device {self.serial} not found on ports {self.ports}")

    def _ensure_connected(self) -> int:
        return self.active_port if self.active_port is not None else self.discover_port()

    def _run_adb_cmd(self, cmd_args: List[str], retry_on_disconnect: bool = True,
                     timeout: int = 10) -> subprocess.CompletedProcess:
        port = self._ensure_connected()
        command = [self.adb_path, "-P", str(port), "-s", self.serial] + cmd_args
        try:
            result = subprocess.run(command, capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            if retry_on_disconnect:
                self._PORT_CACHE.pop(self.serial, None)
                self.active_port = None
                self.discover_port()
                return self._run_adb_cmd(cmd_args, False, timeout)
            raise
        stderr = result.stderr.decode("utf-8", errors="ignore").lower()
        if result.returncode and retry_on_disconnect and (
            "device not found" in stderr or "device offline" in stderr
        ):
            self._PORT_CACHE.pop(self.serial, None)
            self.active_port = None
            self.discover_port()
            return self._run_adb_cmd(cmd_args, False, timeout)
        return result

    def connect(self) -> None:
        self.discover_port()
        self.capture()
        print("[PhoneFarmAdapter] connected "
              f"raw={self.raw_width}x{self.raw_height} "
              f"norm={self.target_width}x{self.norm_height} scale={self.scale:.6f}")

    def capture_raw(self) -> np.ndarray:
        result = self._run_adb_cmd(["exec-out", "screencap", "-p"], timeout=12)
        if result.returncode != 0 or not result.stdout:
            detail = result.stderr.decode("utf-8", errors="ignore")
            raise RuntimeError(f"Screenshot failed on {self.serial}: {detail}")
        image = cv2.imdecode(np.frombuffer(result.stdout, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError(f"Could not decode screenshot ({len(result.stdout)} bytes)")
        self.raw_height, self.raw_width = image.shape[:2]
        self._last_raw_screenshot = image
        return image

    def capture(self) -> np.ndarray:
        raw = self.capture_raw()
        height, width = raw.shape[:2]
        self.scale = self.target_width / float(width)
        self.norm_height = round(height * self.scale)
        normalized = cv2.resize(raw, (self.target_width, self.norm_height),
                                interpolation=cv2.INTER_AREA)
        self._last_norm_screenshot = normalized
        return normalized

    def capture_game_area(self) -> np.ndarray:
        return self.capture()

    def capture_screenshot(self) -> np.ndarray:
        return self.capture()

    def click(self, norm_x: int, norm_y: int) -> None:
        dev_x, dev_y = self.map_to_device(norm_x, norm_y)
        print(f"[PhoneFarmAdapter] CLICK norm=({norm_x},{norm_y}) "
              f"device=({dev_x},{dev_y})")
        result = self._run_adb_cmd(
            ["shell", "input", "tap", str(dev_x), str(dev_y)])
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", errors="ignore"))

    def swipe(self, norm_x1: int, norm_y1: int, norm_x2: int, norm_y2: int,
              duration_ms: int = 500) -> None:
        dx1, dy1 = self.map_to_device(norm_x1, norm_y1)
        dx2, dy2 = self.map_to_device(norm_x2, norm_y2)
        result = self._run_adb_cmd([
            "shell", "input", "swipe", str(dx1), str(dy1), str(dx2), str(dy2),
            str(duration_ms)])
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", errors="ignore"))

    def send_key(self, key: str) -> None:
        if key == "{ESC}":
            self.android_keyevent(4)
        elif key == "{ENTER}":
            self.android_keyevent(66)
        else:
            raise ValueError(f"Unsupported key: {key}")

    def android_keyevent(self, keycode: int) -> None:
        print(f"[PhoneFarmAdapter] KEYEVENT {keycode}")
        result = self._run_adb_cmd(
            ["shell", "input", "keyevent", str(keycode)])
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", errors="ignore"))

    def input_text(self, text: str) -> None:
        result = self._run_adb_cmd(
            ["shell", "input", "text", text.replace(" ", "\\ ")])
        if result.returncode:
            raise RuntimeError(result.stderr.decode("utf-8", errors="ignore"))

    def android_input_text(self, text: str) -> None:
        self.input_text(text)

    def get_scale(self) -> float:
        return self.scale

    def get_normalized_dimensions(self) -> Tuple[int, int]:
        return self.target_width, self.norm_height or 822

    def get_device_dimensions(self) -> Tuple[int, int]:
        return self.raw_width or 1080, self.raw_height or 2220

    @property
    def device_type(self) -> str:
        return "PHONE"


AdbDeviceAdapter = PhoneFarmAdapter
