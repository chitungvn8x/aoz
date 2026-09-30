"""
Device Adapter - Interface chẩn cho toàn bộ thiết bị điều khiển AOZ.
Hỗ trợ cả Emulator (LDPlayer, BlueStacks) và Phone Farm (AdbDeviceAdapter / PhoneFarmAdapter).
"""

from abc import ABC, abstractmethod
from typing import Tuple, Optional
import numpy as np


class DeviceAdapter(ABC):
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

