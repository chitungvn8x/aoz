"""
Device Adapter - Interface cháº©n cho toÃ n bá»™ thiáº¿t bá»‹ Ä‘iá»u khiá»ƒn AOZ.
Há»— trá»£ cáº£ Emulator (LDPlayer, BlueStacks) vÃ  Phone Farm (AdbDeviceAdapter / PhoneFarmAdapter).
"""

from abc import ABC, abstractmethod
from typing import Tuple, Optional
import numpy as np


class DeviceAdapter(ABC):
    """Giao diá»‡n trá»«u tÆ°á»£ng DeviceAdapter Ä‘áº¡i diá»‡n cho má»™t thiáº¿t bá»‹ thá»±c thi AOZ."""

    @abstractmethod
    def connect(self) -> None:
        """Káº¿t ná»‘i tá»›i thiáº¿t bá»‹."""
        pass

    @abstractmethod
    def capture(self) -> np.ndarray:
        """
        Chá»¥p screenshot chuáº©n hÃ³a vá» khÃ´ng gian tá»a Ä‘á»™ nháº­n diá»‡n chuáº©n width=400.
        Giá»¯ nguyÃªn tá»· lá»‡ khung hÃ¬nh (aspect ratio).
        Tráº£ vá»: numpy array BGR (norm_height, 400, 3).
        """
        pass

    @abstractmethod
    def capture_raw(self) -> np.ndarray:
        """Chá»¥p áº£nh gá»‘c chÆ°a resize tá»« thiáº¿t bá»‹ (BGR)."""
        pass

    @abstractmethod
    def click(self, norm_x: int, norm_y: int) -> None:
        """
        Click táº¡i tá»a Ä‘á»™ trong khÃ´ng gian chuáº©n hÃ³a (width=400).
        Adapter tá»± Ä‘á»™ng map ngÆ°á»£c vá» pixel thá»±c táº¿ cá»§a thiáº¿t bá»‹ trÆ°á»›c khi click.
        """
        pass

    @abstractmethod
    def swipe(self, norm_x1: int, norm_y1: int, norm_x2: int, norm_y2: int, duration_ms: int = 500) -> None:
        """Swipe tá»« (norm_x1, norm_y1) tá»›i (norm_x2, norm_y2) theo khÃ´ng gian chuáº©n hÃ³a."""
        pass

    @abstractmethod
    def send_key(self, key: str) -> None:
        """Gá»­i phÃ­m (vÃ­ dá»¥ '{ESC}', '{ENTER}')."""
        pass

    @abstractmethod
    def android_keyevent(self, keycode: int) -> None:
        """Gá»­i keyevent Android (vÃ­ dá»¥ 4 = BACK/ESC, 66 = ENTER)."""
        pass

    @abstractmethod
    def input_text(self, text: str) -> None:
        """Nháº­p vÄƒn báº£n vÃ o trÆ°á»ng nháº­p liá»‡u."""
        pass

    @abstractmethod
    def get_scale(self) -> float:
        """Tráº£ vá» há»‡ sá»‘ co giÃ£n scale = 400.0 / raw_width."""
        pass

    @abstractmethod
    def get_normalized_dimensions(self) -> Tuple[int, int]:
        """Tráº£ vá» (normalized_width=400, normalized_height)."""
        pass

    @abstractmethod
    def get_device_dimensions(self) -> Tuple[int, int]:
        """Tráº£ vá» kÃ­ch thÆ°á»›c váº­t lÃ½ thá»±c táº¿ cá»§a mÃ n hÃ¬nh (raw_width, raw_height)."""
        pass

    def map_to_device(self, norm_x: int, norm_y: int) -> Tuple[int, int]:
        """Quy Ä‘á»•i tá»a Ä‘á»™ tá»« khÃ´ng gian chuáº©n hÃ³a (400xH) sang mÃ n hÃ¬nh váº­t lÃ½."""
        scale = self.get_scale()
        dev_x = round(norm_x / scale)
        dev_y = round(norm_y / scale)
        return dev_x, dev_y

    def map_to_normalized(self, dev_x: int, dev_y: int) -> Tuple[int, int]:
        """Quy Ä‘á»•i tá»a Ä‘á»™ tá»« mÃ n hÃ¬nh váº­t lÃ½ vá» khÃ´ng gian chuáº©n hÃ³a (400xH)."""
        scale = self.get_scale()
        norm_x = round(dev_x * scale)
        norm_y = round(dev_y * scale)
        return norm_x, norm_y

    @property
    def supports_shake(self) -> bool:
        """Kiá»ƒm tra thiáº¿t bá»‹ cÃ³ há»— trá»£ tÃ­nh nÄƒng rung/shake (máº·c Ä‘á»‹nh False)."""
        return False

    def shake(self) -> bool:
        """
        KÃ­ch hoáº¡t lá»‡nh rung/shake trÃªn thiáº¿t bá»‹ náº¿u Ä‘Æ°á»£c há»— trá»£.
        Tráº£ vá» True náº¿u thÃ nh cÃ´ng, False náº¿u khÃ´ng há»— trá»£ hoáº·c tháº¥t báº¡i.
        """
        return False


