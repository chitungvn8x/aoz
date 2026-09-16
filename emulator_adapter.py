"""
Emulator Adapter - Interface chung cho moi emulator.

Su dung strategy pattern de ho tro nhieu emulator ma khong can
thay doi source code hien tai.

Usage:
    adapter = BlueStacksAdapter(path="...")
    adapter.connect()
    img = adapter.capture()
"""

import numpy as np


class EmulatorAdapter:
    """Interface chung cho moi emulator."""

    def connect(self) -> None:
        """Ket noi toi emulator window."""
        raise NotImplementedError

    def capture(self) -> np.ndarray:
        """Chup screenshot, tra ve numpy array RGB (H, W, 3)."""
        raise NotImplementedError

    def click(self, x: int, y: int) -> None:
        """Click tai toa do (x, y) tren window."""
        raise NotImplementedError

    def scroll(self, x: int, y: int, delta: int) -> None:
        """Scroll wheel tai vi tri (x, y) voi delta."""
        raise NotImplementedError

    def send_key(self, key: str) -> None:
        """Gui phim (e.g. '{ESC}')."""
        raise NotImplementedError

    def focus(self) -> None:
        """Focus vao emulator window."""
        raise NotImplementedError

    def get_window_rect(self) -> tuple:
        """Tra ve (left, top, width, height) cua window."""
        raise NotImplementedError

    def get_screenshot_size(self) -> tuple:
        """Tra ve (width, height) cua screenshot."""
        raise NotImplementedError


class BlueStacksAdapter(EmulatorAdapter):
    """BlueStacks adapter - giu nguyen behavior hien tai."""

    def __init__(self, path=r"C:\Program Files\BlueStacks_nxt\HD-Player.exe"):
        self._path = path
        self._app = None
        self._window = None

    def connect(self) -> None:
        from pywinauto import Application

        self._app = Application().connect(path=self._path)
        self._window = self._app.top_window()

    def capture(self) -> np.ndarray:
        return np.array(self._window.capture_as_image())

    def click(self, x: int, y: int) -> None:
        from pywinauto import mouse

        mouse.click(button="left", coords=(x, y))

    def scroll(self, x: int, y: int, delta: int) -> None:
        import win32con
        import win32api
        from pywinauto import mouse

        mouse.move(coords=(x, y))
        win32api.mouse_event(
            win32con.MOUSEEVENTF_WHEEL | win32con.MOUSEEVENTF_ABSOLUTE,
            x, y, delta
        )

    def send_key(self, key: str) -> None:
        from pywinauto import keyboard

        keyboard.send_keys(key)

    def focus(self) -> None:
        self._window.set_focus()

    def get_window_rect(self) -> tuple:
        r = self._window.rectangle()
        return (r.left, r.top, r.width(), r.height())

    def get_screenshot_size(self) -> tuple:
        img = self.capture()
        return (img.shape[1], img.shape[0])

    @property
    def window(self):
        return self._window
