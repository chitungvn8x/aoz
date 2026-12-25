"""
Device Adapter - Interface chẩn cho toàn bộ thiết bị điều khiển AOZ.
Hỗ trợ cả Emulator (LDPlayer, BlueStacks) và Phone Farm (AdbDeviceAdapter / PhoneFarmAdapter).
"""

from abc import ABC, abstractmethod
from typing import Tuple, Optional, Any
import time
import cv2
import numpy as np

from roi_adapter import (adapt_box_pixel, adapt_point_pixel,
                         get_anchor_for_frame, pad_box_pixel)


class DeviceAdapter(ABC):
    UI_BASELINE_SIZE = (400, 652)
    RATIO_IME_OK_COORD = (365, 625)
    UI_MATCH_THRESHOLDS = {
        "formation_landmark": 0.20,
        "slider_plus": 0.10,
        "action_menu": 0.15,
        "gather_button": 0.20,
        "percent_box_post_input": 0.35,
    }

    @classmethod
    def ui_threshold(cls, name, default=0.15):
        return cls.UI_MATCH_THRESHOLDS.get(name, default)

    @classmethod
    def ui_search_padding(cls, name, ref_box):
        return (0, 0)

    @classmethod
    def ui_box(cls, name, ref_box, screen_size, *, ref_padding=0.0,
               search=False, rounded=False):
        """Baseline-relative box -> current screenshot pixels; never raw pixels."""
        anchor = get_anchor_for_frame(name, ref_box)
        (x1, y1), (x2, y2) = ref_box
        expanded = ((x1 - ref_padding, y1 - ref_padding),
                    (x2 + ref_padding, y2 + ref_padding))
        width, height = screen_size
        box = adapt_box_pixel(expanded, width, height, anchor=anchor,
                              rounded=rounded)
        px, py = cls.ui_search_padding(name, ref_box) if search else (0, 0)
        return pad_box_pixel(box, width, height, px, py)

    @classmethod
    def ui_point(cls, name, baseline_point, screen_size):
        """Baseline pixel point -> current screenshot pixels, exactly once."""
        x, y = baseline_point
        bw, bh = cls.UI_BASELINE_SIZE
        ref = ((x / bw, y / bh), (x / bw, y / bh))
        return adapt_point_pixel(baseline_point, *screen_size,
                                 anchor=get_anchor_for_frame(name, ref))

    @classmethod
    def ui_center(cls, name, pixel_box, screen_size=None, *, ref_box=None):
        (x1, y1), (x2, y2) = pixel_box
        return (x1 + x2) // 2, y1 + max(1, y2 - y1) // 2

    @classmethod
    def find_slider_plus(cls, screenshot, template, plus_ref, percent_ref):
        """Search the anchored control cluster, padded by template dimensions."""
        if screenshot is None or template is None:
            return None
        height, width = screenshot.shape[:2]
        th, tw = template.shape[:2]
        boxes = [cls.ui_box(name, ref, (width, height), rounded=True)
                 for name, ref in (
                     ("formation_slider_plus", plus_ref),
                     ("formation_percent_box", percent_ref))]
        cluster = ((min(b[0][0] for b in boxes), min(b[0][1] for b in boxes)),
                   (max(b[1][0] for b in boxes), max(b[1][1] for b in boxes)))
        (left, top), (right, bottom) = pad_box_pixel(
            cluster, width, height, tw, th)
        roi = screenshot[top:bottom, left:right]
        if roi.shape[0] < th or roi.shape[1] < tw:
            return None
        result = cv2.matchTemplate(roi, template, cv2.TM_SQDIFF_NORMED)
        score, _, loc, _ = cv2.minMaxLoc(result)
        if score <= cls.ui_threshold("slider_plus"):
            return left + loc[0] + tw // 2, top + loc[1] + th // 2
        return None

    def confirm_ratio_input(self, sleep_fn=time.sleep) -> None:
        """LDPlayer profile: explicit OK, then ENTER. Dispatch is not verification."""
        self.check_cancelled()
        self.click(*self.ui_point("formation_ime_ok", self.RATIO_IME_OK_COORD,
                                  self.get_normalized_dimensions()))
        sleep_fn(0.2)
        self.check_cancelled()
        self.android_keyevent(66)
        sleep_fn(0.5)

    """Giao diện trừu tượng DeviceAdapter đại diện cho một thiết bị thực thi AOZ."""

    @abstractmethod
    def connect(self) -> None:
        """Kết nối tới thiết bị."""
        pass

    @abstractmethod
    def capture(self) -> np.ndarray:
        """
        Chụp screenshot chuẩn hóa về không gian tọa độ nhận diện chuẩn width=400.
        Giữ nguyên tỷ lệ khung hình (aspect ratio).
        Trả về: numpy array BGR (norm_height, 400, 3).
        """
        pass

    @abstractmethod
    def capture_raw(self) -> np.ndarray:
        """Chụp ảnh gốc chưa resize từ thiết bị (BGR)."""
        pass

    @abstractmethod
    def click(self, norm_x: int, norm_y: int) -> None:
        """
        Click tại tọa độ trong không gian chuẩn hóa (width=400).
        Adapter tự động map ngược về pixel thực tế của thiết bị trước khi click.
        """
        pass

    @abstractmethod
    def swipe(self, norm_x1: int, norm_y1: int, norm_x2: int, norm_y2: int, duration_ms: int = 500) -> None:
        """Swipe từ (norm_x1, norm_y1) tới (norm_x2, norm_y2) theo không gian chuẩn hóa."""
        pass

    @abstractmethod
    def send_key(self, key: str) -> None:
        """Gửi phím (ví dụ '{ESC}', '{ENTER}')."""
        pass

    @abstractmethod
    def android_keyevent(self, keycode: int) -> None:
        """Gửi keyevent Android (ví dụ 4 = BACK/ESC, 66 = ENTER)."""
        pass

    @abstractmethod
    def input_text(self, text: str) -> None:
        """Nhập văn bản vào trường nhập liệu."""
        pass

    def android_long_press(self, norm_x: int, norm_y: int, duration_ms: int = 1800) -> None:
        """Thuc hien long press tai toa do normalized."""
        pass

    def select_all_text(self, norm_x: int = 20, norm_y: int = 618, duration_ms: int = 1800) -> None:
        """Chon toan bo van ban trong truong nhap lieu tai toa do normalized."""
        self.android_long_press(norm_x, norm_y, duration_ms)

    @abstractmethod
    def get_scale(self) -> float:
        """Trả về hệ số co giãn scale = 400.0 / raw_width."""
        pass

    @abstractmethod
    def get_normalized_dimensions(self) -> Tuple[int, int]:
        """Trả về (normalized_width=400, normalized_height)."""
        pass

    @abstractmethod
    def get_device_dimensions(self) -> Tuple[int, int]:
        """Trả về kích thước vật lý thực tế của màn hình (raw_width, raw_height)."""
        pass

    def map_to_device(self, norm_x: int, norm_y: int) -> Tuple[int, int]:
        """Quy đổi tọa độ từ không gian chuẩn hóa (400xH) sang màn hình vật lý."""
        scale = self.get_scale()
        dev_x = round(norm_x / scale)
        dev_y = round(norm_y / scale)
        return dev_x, dev_y

    def map_to_normalized(self, dev_x: int, dev_y: int) -> Tuple[int, int]:
        """Quy đổi tọa độ từ màn hình vật lý về không gian chuẩn hóa (400xH)."""
        scale = self.get_scale()
        norm_x = round(dev_x * scale)
        norm_y = round(dev_y * scale)
        return norm_x, norm_y

    @property
    def supports_shake(self) -> bool:
        """Kiểm tra thiết bị có hỗ trợ tính năng rung/shake (mặc định False)."""
        return False

    def shake(self) -> bool:
        """
        Kích hoạt lệnh rung/shake trên thiết bị nếu được hỗ trợ.
        Trả về True nếu thành công, False nếu không hỗ trợ hoặc thất bại.
        """
        return False

    _stop_event: Optional[Any] = None

    def set_stop_event(self, stop_event: Any) -> None:
        """Set cooperative cancellation stop event."""
        self._stop_event = stop_event

    def check_cancelled(self) -> None:
        """Raise InterruptedError if stop_event is set to halt running task immediately."""
        if self._stop_event is not None and getattr(self._stop_event, "is_set", lambda: False)():
            raise InterruptedError("Operation cancelled by user stop request.")


class GameClosedError(BaseException):
    """The game is no longer on screen (it closed itself, or the phone went to its home screen).

    BaseException on purpose: tasks have many "except Exception" blocks that would swallow it and
    keep pressing ESC on the home screen. Raised only while the runner sets watch_game, and caught there.
    """


class CancellableDeviceAdapter:
    """
    Transparent proxy wrapping any DeviceAdapter to enforce cooperative cancellation.
    Before any hardware or communication interaction (click, swipe, capture, keyevent, text),
    checks whether stop_event is set. If set, immediately raises InterruptedError.
    """
    def __init__(self, target: Any, stop_event: Any = None):
        self._target = target
        self._stop_event = stop_event
        if hasattr(target, "set_stop_event"):
            try:
                target.set_stop_event(stop_event)
            except Exception:
                pass

    def set_stop_event(self, stop_event: Any) -> None:
        self._stop_event = stop_event
        if hasattr(self._target, "set_stop_event"):
            try:
                self._target.set_stop_event(stop_event)
            except Exception:
                pass

    def check_cancelled(self) -> None:
        if self._stop_event is not None and getattr(self._stop_event, "is_set", lambda: False)():
            raise InterruptedError("Operation cancelled by user stop request.")

    def click(self, *args, **kwargs) -> Any:
        self.check_cancelled()
        return self._target.click(*args, **kwargs)

    def swipe(self, *args, **kwargs) -> Any:
        self.check_cancelled()
        return self._target.swipe(*args, **kwargs)

    def capture(self, *args, **kwargs) -> Any:
        self.check_cancelled()
        return self._target.capture(*args, **kwargs)

    def capture_raw(self, *args, **kwargs) -> Any:
        self.check_cancelled()
        return self._target.capture_raw(*args, **kwargs)

    def capture_game_area(self, *args, **kwargs) -> Any:
        self.check_cancelled()
        if hasattr(self._target, "capture_game_area"):
            return self._target.capture_game_area(*args, **kwargs)
        return self._target.capture(*args, **kwargs)

    def capture_screenshot(self, *args, **kwargs) -> Any:
        self.check_cancelled()
        if hasattr(self._target, "capture_screenshot"):
            return self._target.capture_screenshot(*args, **kwargs)
        return self._target.capture(*args, **kwargs)

    def send_key(self, *args, **kwargs) -> Any:
        self.check_cancelled()
        return self._target.send_key(*args, **kwargs)

    def android_keyevent(self, *args, **kwargs) -> Any:
        self.check_cancelled()
        return self._target.android_keyevent(*args, **kwargs)

    def android_long_press(self, *args, **kwargs) -> Any:
        self.check_cancelled()
        return self._target.android_long_press(*args, **kwargs)

    def select_all_text(self, *args, **kwargs) -> Any:
        self.check_cancelled()
        return self._target.select_all_text(*args, **kwargs)

    def input_text(self, *args, **kwargs) -> Any:
        self.check_cancelled()
        return self._target.input_text(*args, **kwargs)

    def shake(self, *args, **kwargs) -> Any:
        self.check_cancelled()
        return self._target.shake(*args, **kwargs)

    def get_scale(self) -> float:
        return self._target.get_scale()

    def get_normalized_dimensions(self) -> Tuple[int, int]:
        return self._target.get_normalized_dimensions()

    def get_device_dimensions(self) -> Tuple[int, int]:
        return self._target.get_device_dimensions()

    def map_to_device(self, norm_x: int, norm_y: int) -> Tuple[int, int]:
        return self._target.map_to_device(norm_x, norm_y)

    def map_to_normalized(self, dev_x: int, dev_y: int) -> Tuple[int, int]:
        return self._target.map_to_normalized(dev_x, dev_y)

    def __getattr__(self, name: str) -> Any:
        self.check_cancelled()
        return getattr(self._target, name)

