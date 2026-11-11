"""Shared device adapter contract for emulator and physical-phone adapters."""

from abc import ABC, abstractmethod
from typing import Tuple

import numpy as np


class DeviceAdapter(ABC):
    @abstractmethod
    def connect(self) -> None: ...

    @abstractmethod
    def capture(self) -> np.ndarray: ...

    @abstractmethod
    def capture_raw(self) -> np.ndarray: ...

    @abstractmethod
    def click(self, norm_x: int, norm_y: int) -> None: ...

    @abstractmethod
    def swipe(self, norm_x1: int, norm_y1: int, norm_x2: int, norm_y2: int,
              duration_ms: int = 500) -> None: ...

    @abstractmethod
    def send_key(self, key: str) -> None: ...

    @abstractmethod
    def android_keyevent(self, keycode: int) -> None: ...

    @abstractmethod
    def input_text(self, text: str) -> None: ...

    @abstractmethod
    def get_scale(self) -> float: ...

    @abstractmethod
    def get_normalized_dimensions(self) -> Tuple[int, int]: ...

    @abstractmethod
    def get_device_dimensions(self) -> Tuple[int, int]: ...

    def map_to_device(self, norm_x: int, norm_y: int) -> Tuple[int, int]:
        scale = self.get_scale()
        return round(norm_x / scale), round(norm_y / scale)

    def map_to_normalized(self, dev_x: int, dev_y: int) -> Tuple[int, int]:
        scale = self.get_scale()
        return round(dev_x * scale), round(dev_y * scale)

    @property
    def supports_shake(self) -> bool:
        return False

    def shake(self) -> bool:
        return False
