"""
LDPlayer 9 Adapter - Ket noi va dieu khien LDPlayer 9.

Luu y: Process name chua duoc xac minh. Can chay test de xac nhan.
Cac cach xac minh:
  1. Mo Task Manager, tim LDPlayer process
  2. Dung script: tasklist /FI "IMAGENAME eq dnplayer.exe"
  3. Dung pywinauto: Desktop(backend="uia").windows() va tim window co 'LDPlayer' trong title

Usage:
    adapter = LDPlayerAdapter()
    adapter.connect()
    img = adapter.capture()
"""

import os
import shutil
import subprocess
import numpy as np
from emulator_adapter import EmulatorAdapter
from device_adapter import DeviceAdapter


class LDPlayerAdapter(EmulatorAdapter, DeviceAdapter):
    """LDPlayer 9 adapter - da xac minh process name sau khi test."""

    def __init__(self, process_name=None, window_title=None, window_size=None,
                 serial=None, adb_path=None, **kwargs):
        """
        Args:
            process_name: Ten process LDPlayer (e.g. 'dnplayer.exe').
                         Neu None, se thu nhieu cach connect.
            window_title: Window title de match (regex).
                         Neu None, se doc tu emulator_config.json
            window_size: Kich thuoc window (width, height).
                         Neu None, khong resize.
        """
        import json, os
        self.serial = serial
        self.adb_path = adb_path
        # Doc tu config neu khong truyen tham so
        if process_name is None and window_title is None:
            try:
                config_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'emulator_config.json')
                with open(config_path, 'r') as f:
                    cfg = json.load(f)
                ld_cfg = cfg.get('ldplayer', {})
                process_name = process_name or ld_cfg.get('process_name')
                window_title = window_title or ld_cfg.get('window_title')
            except Exception:
                pass
        self._process_name = process_name
        self._window_title = window_title
        self._window_size = window_size
        self._app = None
        self._window = None
        self._render_hwnd = None  # Child window "RenderWindow" (540x960)
        self._render_offset_x = 0  # RenderWindow left offset from window
        self._render_offset_y = 0  # RenderWindow top offset from window
        self._ldconsole_path = None  # Resolved lazily by _resolve_ldconsole_path()

    def _resolve_adb_path(self) -> str:
        """Resolve the configured ADB executable without selecting another device."""
        if self.adb_path:
            return self.adb_path
        return shutil.which("adb.exe") or shutil.which("adb") or "adb"

    def _resolve_serial(self):
        """Return the explicitly bound device serial, if one was configured."""
        return self.serial

    def android_tap(self, x: int, y: int) -> None:
        """Dispatch an Android tap strictly to this adapter's bound serial."""
        cmd = [self._resolve_adb_path()]
        if self.serial:
            cmd.extend(["-s", str(self.serial)])
        cmd.extend(["shell", "input", "tap", str(int(x)), str(int(y))])
        subprocess.run(cmd, capture_output=True, text=True, timeout=5, shell=False)

    def _resolve_ldconsole_path(self) -> str:
        """Resolve ldconsole.exe path.

        Resolution order:
        1. LDPLAYER_CONSOLE environment variable, if supplied and valid
        2. Executable beside adapter (ldconsole.exe, dnconsole.exe)
        3. shutil.which("ldconsole.exe")
        4. shutil.which("dnconsole.exe")
        5. FileNotFoundError if none found

        Returns:
            Absolute path to ldconsole.exe

        Raises:
            FileNotFoundError: if ldconsole.exe cannot be found
        """
        if self._ldconsole_path and os.path.isfile(self._ldconsole_path):
            return self._ldconsole_path

        adapter_dir = os.path.dirname(os.path.abspath(__file__))

        # 1. Environment variable
        env_path = os.environ.get("LDPLAYER_CONSOLE")
        if env_path and os.path.isfile(env_path):
            self._ldconsole_path = env_path
            return self._ldconsole_path

        # 2. Executable beside adapter
        for name in ("ldconsole.exe", "dnconsole.exe"):
            candidate = os.path.join(adapter_dir, name)
            if os.path.isfile(candidate):
                self._ldconsole_path = candidate
                return self._ldconsole_path

        # 3-4. PATH search
        for name in ("ldconsole.exe", "dnconsole.exe"):
            found = shutil.which(name)
            if found:
                self._ldconsole_path = found
                return self._ldconsole_path

        # 5. Windows Registry lookup
        try:
            import winreg
            for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                for sub in (r"Software\XuanZhi\LDPlayer9", r"Software\leidian\LDPlayer9", r"SOFTWARE\WOW6432Node\XuanZhi\LDPlayer9"):
                    try:
                        with winreg.OpenKey(root, sub) as key:
                            install_dir, _ = winreg.QueryValueEx(key, "InstallDir")
                            c = os.path.join(install_dir, "ldconsole.exe")
                            if os.path.isfile(c):
                                self._ldconsole_path = c
                                return self._ldconsole_path
                    except Exception:
                        pass
        except Exception:
            pass

        raise FileNotFoundError(
            "Cannot find ldconsole.exe. "
            "Set LDPLAYER_CONSOLE env var to the full path, "
            "or ensure ldconsole.exe is on PATH."
        )

    def _resolve_instance_index(self) -> int:
        """Resolve the LDPlayer instance index matching this adapter's HWND.

        Uses ldconsole list2 to enumerate instances, then matches the
        top-level window handle (HWND) numerically against self._hwnd.

        list2 schema:
            index,title,top_hwnd,bind_hwnd,running,pid,vbox_pid,[width,height,dpi]

        Only parts[2] (top-level HWND) is used for matching.

        Returns:
            Instance index as native Python int

        Raises:
            RuntimeError: if not connected, list2 fails, or no unique match
        """
        if not self._hwnd:
            raise RuntimeError(
                "Cannot resolve instance index: adapter not connected (no HWND)."
            )

        ldconsole = self._resolve_ldconsole_path()

        try:
            result = subprocess.run(
                [ldconsole, "list2"],
                capture_output=True,
                text=True,
                timeout=10,
                shell=False,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError("ldconsole list2 timed out after 10s")
        except OSError as e:
            raise RuntimeError(f"Failed to execute ldconsole list2: {e}")

        if result.returncode != 0:
            raise RuntimeError(
                f"ldconsole list2 failed with return code {result.returncode}: "
                f"{result.stderr.strip()}"
            )

        output = result.stdout.strip()
        if not output:
            raise RuntimeError("ldconsole list2 returned empty output")

        target_hwnd = int(self._hwnd)
        matched_index = None
        match_count = 0

        for line in output.splitlines():
            line = line.strip()
            if not line:
                continue

            parts = line.split(",")
            # Need at least: index, title, top_hwnd (3 fields)
            if len(parts) < 3:
                continue

            try:
                row_index = int(parts[0])
            except ValueError:
                continue

            # parts[2] = top-level window handle (the ONLY field to match)
            try:
                row_top_hwnd = int(parts[2])
            except ValueError:
                continue

            if row_top_hwnd == target_hwnd:
                matched_index = row_index
                match_count += 1

        if match_count == 0:
            raise RuntimeError(
                f"No LDPlayer instance found with HWND={target_hwnd}. "
                f"ldconsole list2 output:\n{output}"
            )

        if match_count > 1:
            raise RuntimeError(
                f"Multiple LDPlayer instances matched HWND={target_hwnd}. "
                f"match_count={match_count}"
            )

        return int(matched_index)

    def _run_android_shell(self, command: str) -> str:
        """Execute an Android shell command via ldconsole adb.

        Args:
            command: The full shell command string (e.g. "input swipe 20 618 20 618 1800")

        Returns:
            stdout output as string

        Raises:
            RuntimeError: if resolution fails, adb fails, or non-zero return
        """
        index = self._resolve_instance_index()
        ldconsole = self._resolve_ldconsole_path()

        args = [
            ldconsole,
            "adb",
            "--index", str(index),
            "--command", f"shell {command}",
        ]

        try:
            result = subprocess.run(
                args,
                capture_output=True,
                text=True,
                timeout=30,
                shell=False,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(
                f"Android shell command timed out after 30s: {command}"
            )
        except OSError as e:
            raise RuntimeError(
                f"Failed to execute ldconsole adb: {e}"
            )

        if result.returncode != 0:
            raise RuntimeError(
                f"Android shell command failed (rc={result.returncode}): {command}\n"
                f"stderr: {result.stderr.strip()}"
            )

        return result.stdout.strip()

    def android_long_press(self, x: int, y: int, duration_ms: int = 1800) -> None:
        """Perform a long press at Android coordinates via ADB.

        Issues: input swipe x y x y duration_ms
        Same start/end produces a long press.

        Args:
            x: Android x coordinate
            y: Android y coordinate
            duration_ms: Duration in milliseconds (must be positive)
        """
        x = int(x)
        y = int(y)
        duration_ms = int(duration_ms)

        if duration_ms <= 0:
            raise ValueError(f"duration_ms must be positive, got {duration_ms}")

        self._run_android_shell(f"input swipe {x} {y} {x} {y} {duration_ms}")

    def android_input_text(self, text: str) -> None:
        """Send text input via ADB.

        Issues: input text <text>

        Safe for numeric and simple alphanumeric input.
        Spaces are escaped for shell safety.

        Args:
            text: Text to input (e.g. "8", "18", "hello")
        """
        if not text:
            raise ValueError("text must not be empty")

        # Sanitize: only allow alphanumeric, dots, hyphens, underscores, spaces
        import re
        if not re.match(r'^[a-zA-Z0-9._\- ]+$', text):
            raise ValueError(
                f"text contains disallowed characters: {text!r}. "
                f"Only alphanumeric, dot, hyphen, underscore, space allowed."
            )

        # Escape spaces for shell
        escaped = text.replace(" ", "\\ ")
        self._run_android_shell(f"input text {escaped}")

    def android_keyevent(self, keycode) -> None:
        """Send a keyevent via ADB, falling back to Win32 send_key if ldconsole unavailable."""
        keycode = int(keycode)
        try:
            self._run_android_shell(f"input keyevent {keycode}")
        except Exception:
            if keycode == 4 and hasattr(self, "send_key"):
                self.send_key("{ESC}")
            elif keycode == 66 and hasattr(self, "send_key"):
                self.send_key("{ENTER}")
            else:
                raise

    def connect(self) -> None:
        import ctypes
        import ctypes.wintypes as wintypes
        import re

        # Tim window theo title
        title_pattern = self._window_title or ".*LDPlayer.*"
        self._hwnd = None

        # Define callback type
        EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

        def callback(hwnd, lparam):
            length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
            if length > 0:
                buff = ctypes.create_unicode_buffer(length + 1)
                ctypes.windll.user32.GetWindowTextW(hwnd, buff, length + 1)
                title = buff.value
                if re.match(title_pattern, title):
                    self._hwnd = hwnd
                    return False
            return True

        ctypes.windll.user32.EnumWindows(EnumWindowsProc(callback), 0)

        if self._hwnd:
            length = ctypes.windll.user32.GetWindowTextLengthW(self._hwnd)
            buff = ctypes.create_unicode_buffer(length + 1)
            ctypes.windll.user32.GetWindowTextW(self._hwnd, buff, length + 1)
            title = buff.value
            print(f"[LDPlayer] Found window: '{title}' (hwnd={self._hwnd})")
            
            # Tim child window "RenderWindow" (game render area)
            self._find_render_child()
        else:
            # Liet ke windows de debug
            print("\n[LDPlayer] Khong tim thay window. Danh sach windows hien co:")
            def list_callback(hwnd, _):
                length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
                if length > 0:
                    buff = ctypes.create_unicode_buffer(length + 1)
                    ctypes.windll.user32.GetWindowTextW(hwnd, buff, length + 1)
                    title = buff.value
                    if title.strip():
                        try:
                            print(f"  - Title: '{title}', hwnd={hwnd}")
                        except UnicodeEncodeError:
                            print(f"  - Title: (unicode), hwnd={hwnd}")
                return True
            ctypes.windll.user32.EnumWindows(EnumWindowsProc(list_callback), 0)
            raise ConnectionError(
                "Khong ket noi duoc LDPlayer. "
                "Hay kiem tra process name hoac window title."
            )

    def _find_render_child(self) -> None:
        """Tim child window 'RenderWindow' (game render area 540x960)."""
        import ctypes
        import ctypes.wintypes as wintypes

        self._render_hwnd = None

        def enum_children(h, lparam):
            cls_buff = ctypes.create_unicode_buffer(256)
            ctypes.windll.user32.GetClassNameW(h, cls_buff, 256)
            if cls_buff.value == 'RenderWindow':
                self._render_hwnd = h
                rect = wintypes.RECT()
                ctypes.windll.user32.GetWindowRect(h, ctypes.byref(rect))
                w = rect.right - rect.left
                h_px = rect.bottom - rect.top
                
                # Lay offset tu LDPlayer window
                win_rect = wintypes.RECT()
                ctypes.windll.user32.GetWindowRect(self._hwnd, ctypes.byref(win_rect))
                self._render_offset_x = rect.left - win_rect.left
                self._render_offset_y = rect.top - win_rect.top
                
                print(f"[LDPlayer] Found RenderWindow: hwnd={h}, size={w}x{h_px}")
                print(f"[LDPlayer] RenderWindow offset: left={self._render_offset_x}, top={self._render_offset_y}")
                return False
            return True

        EnumChildrenProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        ctypes.windll.user32.EnumChildWindows(self._hwnd, EnumChildrenProc(enum_children), 0)

        if not self._render_hwnd:
            print("[LDPlayer] WARNING: RenderWindow child not found, using full window")

    def capture_game_area(self) -> np.ndarray:
        """Chup chinh xac vung game (RenderWindow child window).
        
        Tra ve: numpy array RGB (960, 540, 3)
        """
        import ctypes
        import ctypes.wintypes as wintypes

        # Neu co render child window -> capture truc tiep
        if self._render_hwnd:
            target_hwnd = self._render_hwnd
        else:
            target_hwnd = self._hwnd

        # Lay kich thuoc
        rect = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(target_hwnd, ctypes.byref(rect))
        width = rect.right - rect.left
        height = rect.bottom - rect.top

        # Tao DC va bitmap
        hwndDC = ctypes.windll.user32.GetDC(target_hwnd)
        mfcDC = ctypes.windll.gdi32.CreateCompatibleDC(hwndDC)
        saveBitMap = ctypes.windll.gdi32.CreateCompatibleBitmap(hwndDC, width, height)
        ctypes.windll.gdi32.SelectObject(mfcDC, saveBitMap)
        ctypes.windll.user32.PrintWindow(target_hwnd, mfcDC, 3)

        # Dinh nghia BITMAPINFOHEADER
        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", ctypes.c_long),
                ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        bmpinfo = BITMAPINFOHEADER()
        bmpinfo.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmpinfo.biWidth = width
        bmpinfo.biHeight = -height
        bmpinfo.biPlanes = 1
        bmpinfo.biBitCount = 32
        bmpinfo.biCompression = 0

        buf = ctypes.create_string_buffer(width * height * 4)
        ctypes.windll.gdi32.GetDIBits(mfcDC, saveBitMap, 0, height, buf, ctypes.byref(bmpinfo), 0)

        # Convert sang numpy array
        img = np.frombuffer(buf, dtype=np.uint8).reshape((height, width, 4))
        img = img[:, :, :3]

        # Cleanup
        ctypes.windll.gdi32.DeleteObject(saveBitMap)
        ctypes.windll.gdi32.DeleteDC(mfcDC)
        ctypes.windll.user32.ReleaseDC(target_hwnd, hwndDC)

        return img

    def capture_screenshot(self) -> np.ndarray:
        """Capture game area as BGR numpy array (alias for capture_game_area)."""
        return self.capture_game_area()

    def screencap(self) -> np.ndarray:
        """Alias for capture_screenshot / capture_game_area."""
        return self.capture_game_area()

    def capture_with_debug(self) -> tuple:
        """Chup full window + game area, luu debug files, in thong tin.
        
        Tra ve: (full_image, game_area_image)
        """
        import ctypes
        import ctypes.wintypes as wintypes
        import cv2

        # Full window
        full_img = self.capture()
        
        # Game area
        game_img = self.capture_game_area()

        # In thong tin
        print()
        print('=== LDPlayer Screenshot Debug ===')
        rect = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(self._hwnd, ctypes.byref(rect))
        ww = rect.right - rect.left
        wh = rect.bottom - rect.top
        
        client_rect = wintypes.RECT()
        ctypes.windll.user32.GetClientRect(self._hwnd, ctypes.byref(client_rect))
        cw = client_rect.right - client_rect.left
        ch = client_rect.bottom - client_rect.top

        print(f'Full window rect:  ({rect.left}, {rect.top})-({rect.right}, {rect.bottom}) = {ww}x{wh}')
        print(f'Client rect:       {cw}x{ch}')
        print(f'Full screenshot:   {full_img.shape[1]}x{full_img.shape[0]}')
        print(f'Game area:         {game_img.shape[1]}x{game_img.shape[0]}')
        
        if self._render_hwnd:
            rrect = wintypes.RECT()
            ctypes.windll.user32.GetWindowRect(self._render_hwnd, ctypes.byref(rrect))
            rw = rrect.right - rrect.left
            rh = rrect.bottom - rrect.top
            print(f'RenderWindow:      {rw}x{rh} at ({rrect.left}, {rrect.top})')
            print(f'Crop offsets:      left={rrect.left}, top={rrect.top}, right={ww-rrect.right+rect.left}, bottom={wh-rrect.bottom+rect.top}')
        
        print(f'Android resolution: 540x960')
        print(f'Game area match:    {"YES" if game_img.shape[1] == 540 and game_img.shape[0] == 960 else "NO"}')
        print()

        # Luu debug files
        debug_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'debug')
        os.makedirs(debug_dir, exist_ok=True)
        cv2.imwrite(os.path.join(debug_dir, 'debug_full_window.png'), cv2.cvtColor(full_img, cv2.COLOR_RGB2BGR))
        cv2.imwrite(os.path.join(debug_dir, 'debug_game_area.png'), cv2.cvtColor(game_img, cv2.COLOR_RGB2BGR))
        print('Saved: debug/debug_full_window.png, debug/debug_game_area.png')

        return full_img, game_img

    def setup_window(self, x=0, y=0) -> None:
        """Setup window position va size (neu can)."""
        import ctypes
        if self._window_size:
            width, height = self._window_size
            ctypes.windll.user32.MoveWindow(self._hwnd, x, y, width, height, True)
            print(f"[LDPlayer] Window set to {width}x{height} at ({x}, {y})")

    def capture(self) -> np.ndarray:
        """Chup screenshot dung ctypes + PrintWindow."""
        import ctypes
        import ctypes.wintypes as wintypes

        # Lay kich thuoc window
        rect = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(self._hwnd, ctypes.byref(rect))
        width = rect.right - rect.left
        height = rect.bottom - rect.top

        # Tao DC va bitmap
        hwndDC = ctypes.windll.user32.GetDC(self._hwnd)
        mfcDC = ctypes.windll.gdi32.CreateCompatibleDC(hwndDC)
        saveBitMap = ctypes.windll.gdi32.CreateCompatibleBitmap(hwndDC, width, height)
        ctypes.windll.gdi32.SelectObject(mfcDC, saveBitMap)

        # Copy tu window sang bitmap
        ctypes.windll.user32.PrintWindow(self._hwnd, mfcDC, 3)

        # Dinh nghia BITMAPINFOHEADER
        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", ctypes.c_long),
                ("biHeight", ctypes.c_long),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        bmpinfo = BITMAPINFOHEADER()
        bmpinfo.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmpinfo.biWidth = width
        bmpinfo.biHeight = -height  # Top-down
        bmpinfo.biPlanes = 1
        bmpinfo.biBitCount = 32
        bmpinfo.biCompression = 0  # BI_RGB

        buf = ctypes.create_string_buffer(width * height * 4)
        ctypes.windll.gdi32.GetDIBits(mfcDC, saveBitMap, 0, height, buf, ctypes.byref(bmpinfo), 0)

        # Convert sang numpy array
        img = np.frombuffer(buf, dtype=np.uint8).reshape((height, width, 4))
        img = img[:, :, :3]  # RGB (bo alpha)

        # Cleanup
        ctypes.windll.gdi32.DeleteObject(saveBitMap)
        ctypes.windll.gdi32.DeleteDC(mfcDC)
        ctypes.windll.user32.ReleaseDC(self._hwnd, hwndDC)

        return img

    def game_to_screen(self, gx: int, gy: int) -> tuple:
        """Chuyen toa do game (400x652) sang toa do Windows screen.
        
        Args:
            gx: toa do x trong game (int, numpy.int32, numpy.int64 accepted)
            gy: toa do y trong game (int, numpy.int32, numpy.int64 accepted)
        
        Returns:
            (screen_x, screen_y) as native Python ints on Windows desktop
        """
        import ctypes
        import ctypes.wintypes as wintypes
        rect = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(self._hwnd, ctypes.byref(rect))
        sx = int(rect.left + self._render_offset_x + gx)
        sy = int(rect.top + self._render_offset_y + gy)
        return (sx, sy)

    def screen_to_game(self, sx: int, sy: int) -> tuple:
        """Chuyen toa do Windows screen sang toa do game (540x960).
        
        Args:
            sx: toa do x tren Windows desktop
            sy: toa do y tren Windows desktop
        
        Returns:
            (gx, gy) trong game (0-539, 0-959)
        """
        gx = sx - self._render_offset_x
        gy = sy - self._render_offset_y
        return (gx, gy)

    def click(self, x: int, y: int) -> None:
        """Click tai toa do GAME (540x960).
        
        Adapter tu dong chuyen thanh toa do Windows screen.
        Accepts int, numpy.int32, numpy.int64 coordinates.
        """
        if self.serial:
            self.android_tap(x, y)
            return

        import ctypes
        # Chuyen game coordinate -> screen coordinate (native Python int)
        screen_x, screen_y = self.game_to_screen(x, y)
        screen_x = int(screen_x)
        screen_y = int(screen_y)
        ctypes.windll.user32.SetCursorPos(screen_x, screen_y)
        ctypes.windll.user32.mouse_event(0x0002, screen_x, screen_y, 0, 0)  # MOUSEEVENTF_LEFTDOWN
        ctypes.windll.user32.mouse_event(0x0004, screen_x, screen_y, 0, 0)  # MOUSEEVENTF_LEFTUP

    def scroll(self, x: int, y: int, delta: int) -> None:
        """Scroll tai toa do game (400x652).
        
        Adapter tu dong chuyen thanh toa do Windows screen.
        Accepts int, numpy.int32, numpy.int64 coordinates.
        """
        import ctypes
        screen_x, screen_y = self.game_to_screen(x, y)
        screen_x = int(screen_x)
        screen_y = int(screen_y)
        ctypes.windll.user32.SetCursorPos(screen_x, screen_y)
        ctypes.windll.user32.mouse_event(0x0800, screen_x, screen_y, int(delta), 0)  # MOUSEEVENTF_WHEEL

    def swipe(self, start_x: int, start_y: int, end_x: int, end_y: int, duration_ms: int = 300) -> None:
        """Swipe from start to end using mouse drag (game coordinates).

        Converts game coordinates to screen coordinates, then performs
        a deterministic drag: press at start, move to end, release.

        Args:
            start_x: Starting x in game coordinates
            start_y: Starting y in game coordinates
            end_x: Ending x in game coordinates
            end_y: Ending y in game coordinates
            duration_ms: Duration of the drag movement in milliseconds

        Accepts int, numpy.int32, numpy.int64 coordinates.
        """
        import ctypes
        import time

        screen_x1, screen_y1 = self.game_to_screen(start_x, start_y)
        screen_x2, screen_y2 = self.game_to_screen(end_x, end_y)

        # Ensure native Python int for Win32 API calls
        screen_x1 = int(screen_x1)
        screen_y1 = int(screen_y1)
        screen_x2 = int(screen_x2)
        screen_y2 = int(screen_y2)

        MOUSEEVENTF_LEFTDOWN = 0x0002
        MOUSEEVENTF_LEFTUP = 0x0004

        # Press down at start
        ctypes.windll.user32.SetCursorPos(screen_x1, screen_y1)
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTDOWN, screen_x1, screen_y1, 0, 0)

        # Move in steps for smooth drag
        steps = 10
        step_delay = duration_ms / steps / 1000.0
        for i in range(1, steps + 1):
            t = i / steps
            cx = int(screen_x1 + (screen_x2 - screen_x1) * t)
            cy = int(screen_y1 + (screen_y2 - screen_y1) * t)
            ctypes.windll.user32.SetCursorPos(cx, cy)
            time.sleep(step_delay)

        # Release at end
        ctypes.windll.user32.mouse_event(MOUSEEVENTF_LEFTUP, screen_x2, screen_y2, 0, 0)

    def send_key(self, key: str) -> None:
        import ctypes
        # Ensure LDPlayer window has foreground focus before sending key
        ctypes.windll.user32.SetForegroundWindow(self._hwnd)
        import time
        time.sleep(0.05)
        # Gui phim den window
        if key == "{ESC}":
            vk_code = 0x1B  # VK_ESCAPE
        elif key == "{ENTER}":
            vk_code = 0x0D  # VK_RETURN
        else:
            vk_code = ord(key.upper())
        ctypes.windll.user32.keybd_event(vk_code, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk_code, 0, 0x0002, 0)  # KEYEVENTF_KEYUP

    def type_text(self, text: str) -> None:
        """Type a string of characters using keybd_event."""
        import ctypes
        import time

        ctypes.windll.user32.SetForegroundWindow(self._hwnd)
        time.sleep(0.05)

        for char in text:
            vk_code = ord(char.upper())
            # Key down
            ctypes.windll.user32.keybd_event(vk_code, 0, 0, 0)
            # Key up
            ctypes.windll.user32.keybd_event(vk_code, 0, 0x0002, 0)
            time.sleep(0.02)

    def press_key_combo(self, modifier: str, key: str) -> None:
        """Press a key combination like Ctrl+A using Win32 SendInput.

        Args:
            modifier: 'ctrl', 'alt', or 'shift'
            key: The key to press with the modifier
        """
        import ctypes
        import ctypes.wintypes as wintypes
        import time

        # VK codes
        modifier_vk = {
            'ctrl': 0x11,   # VK_CONTROL
            'alt': 0x12,    # VK_MENU
            'shift': 0x10,  # VK_SHIFT
        }

        mod_vk = modifier_vk.get(modifier.lower())
        if mod_vk is None:
            return

        key_vk = ord(key.upper())

        # --- Win32 structures for SendInput ---
        INPUT_KEYBOARD = 1
        KEYEVENTF_KEYUP = 0x0002

        class KEYBDINPUT(ctypes.Structure):
            _fields_ = [
                ("wVk", wintypes.WORD),
                ("wScan", wintypes.WORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        class MOUSEINPUT(ctypes.Structure):
            _fields_ = [
                ("dx", ctypes.c_long),
                ("dy", ctypes.c_long),
                ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_size_t),
            ]

        class HARDWAREINPUT(ctypes.Structure):
            _fields_ = [
                ("uMsg", wintypes.DWORD),
                ("wParamL", wintypes.WORD),
                ("wParamH", wintypes.WORD),
            ]

        class _INPUT_UNION(ctypes.Union):
            _fields_ = [
                ("ki", KEYBDINPUT),
                ("mi", MOUSEINPUT),
                ("hi", HARDWAREINPUT),
            ]

        class INPUT(ctypes.Structure):
            _fields_ = [
                ("type", wintypes.DWORD),
                ("union", _INPUT_UNION),
            ]

        user32 = ctypes.windll.user32
        user32.SendInput.argtypes = [
            wintypes.UINT,
            ctypes.POINTER(INPUT),
            ctypes.c_int,
        ]
        user32.SendInput.restype = wintypes.UINT

        # Foreground
        user32.SetForegroundWindow(self._hwnd)
        time.sleep(0.10)

        # Build 4 keyboard events: MOD DOWN, KEY DOWN, KEY UP, MOD UP
        events = (INPUT * 4)()

        # Event 0: Modifier DOWN
        events[0].type = INPUT_KEYBOARD
        events[0].union.ki.wVk = mod_vk
        events[0].union.ki.dwFlags = 0

        # Event 1: Key DOWN
        events[1].type = INPUT_KEYBOARD
        events[1].union.ki.wVk = key_vk
        events[1].union.ki.dwFlags = 0

        # Event 2: Key UP
        events[2].type = INPUT_KEYBOARD
        events[2].union.ki.wVk = key_vk
        events[2].union.ki.dwFlags = KEYEVENTF_KEYUP

        # Event 3: Modifier UP
        events[3].type = INPUT_KEYBOARD
        events[3].union.ki.wVk = mod_vk
        events[3].union.ki.dwFlags = KEYEVENTF_KEYUP

        # Send all 4 events atomically
        inserted = user32.SendInput(4, events, ctypes.sizeof(INPUT))

        if inserted < 4:
            err = ctypes.get_last_error()
            raise RuntimeError(
                "press_key_combo SendInput failed: inserted %d of 4 events, "
                "GetLastError=%d" % (inserted, err)
            )

        time.sleep(0.10)

    def focus(self) -> None:
        import ctypes
        ctypes.windll.user32.SetForegroundWindow(self._hwnd)

    def get_window_rect(self) -> tuple:
        import ctypes
        import ctypes.wintypes as wintypes
        rect = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(self._hwnd, ctypes.byref(rect))
        return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)

    def get_game_area_rect(self) -> tuple:
        """Tra ve game area rectangle (RenderWindow) tren Windows screen.
        
        Returns:
            (left, top, width, height) tren Windows desktop
        """
        import ctypes
        import ctypes.wintypes as wintypes
        if self._render_hwnd:
            rect = wintypes.RECT()
            ctypes.windll.user32.GetWindowRect(self._render_hwnd, ctypes.byref(rect))
            return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)
        else:
            return self.get_window_rect()

    def get_screenshot_size(self) -> tuple:
        img = self.capture()
        return (img.shape[1], img.shape[0])

    def capture_raw(self) -> np.ndarray:
        return self.capture()

    def get_scale(self) -> float:
        return 1.0

    def get_normalized_dimensions(self) -> tuple:
        return (400, 652)

    def get_device_dimensions(self) -> tuple:
        return self.get_screenshot_size()

    def input_text(self, text: str) -> None:
        """Nhap text qua LDPlayer CLI action call.keyboard."""
        try:
            ldconsole = self._resolve_ldconsole_path()
            idx = 0
            try:
                idx = self._resolve_instance_index()
            except Exception:
                idx = 0
            subprocess.run([ldconsole, "action", "--index", str(idx), "--key", "call.keyboard", "--value", str(text)], timeout=5)
        except Exception:
            pass

    @property
    def supports_shake(self) -> bool:
        """LDPlayer supports device shake via ldconsole rock and Ctrl+6."""
        return True

    def shake(self) -> bool:
        """
        Execute device shake command on LDPlayer.

        Hierarchy:
        1. Primary: Native LDPlayer CLI `ldconsole.exe rock --index <idx>` (official "摇一摇" Shake command).
        2. Fallback: Win32 focused `Ctrl + 6` (default LDPlayer Shake hotkey) with keybd_event and press_key_combo.
        """
        # 1. Primary: Native ldconsole rock CLI command
        try:
            ldconsole_path = None
            try:
                ldconsole_path = self._resolve_ldconsole_path()
            except Exception:
                pass

            if not ldconsole_path:
                ldconsole_path = getattr(self, "_ldconsole_path", None)

            if ldconsole_path and os.path.isfile(ldconsole_path):
                idx = 0
                try:
                    idx = self._resolve_instance_index()
                except Exception:
                    idx = 0

                res = subprocess.run(
                    [ldconsole_path, "rock", "--index", str(idx)],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    shell=False,
                )
                if res.returncode == 0:
                    print(f"[LDPlayerAdapter] Native ldconsole rock dispatched to instance {idx}")
                    return True
                else:
                    print(f"[LDPlayerAdapter] ldconsole rock returned {res.returncode}, falling back to Ctrl+6")
        except Exception as e:
            print(f"[LDPlayerAdapter] Warning: ldconsole rock failed ({e}), falling back to Ctrl+6")

        # 2. Fallback: Win32 focused Ctrl + 6 hotkey (strictly without F6 to avoid keymapping dialog)
        try:
            import ctypes
            import time
            user32 = ctypes.windll.user32

            hwnd = getattr(self, "_hwnd", None)
            if hwnd:
                try:
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                    user32.SetForegroundWindow(hwnd)
                    time.sleep(0.15)
                except Exception:
                    pass

            VK_CONTROL = 0x11
            VK_6 = 0x36
            KEYEVENTF_KEYUP = 0x0002

            scan_mod = user32.MapVirtualKeyW(VK_CONTROL, 0)
            scan_6 = user32.MapVirtualKeyW(VK_6, 0)

            # Modifier DOWN
            user32.keybd_event(VK_CONTROL, scan_mod, 0, 0)
            time.sleep(0.05)

            # Key DOWN
            user32.keybd_event(VK_6, scan_6, 0, 0)
            time.sleep(0.15)

            # Key UP
            user32.keybd_event(VK_6, scan_6, KEYEVENTF_KEYUP, 0)

            # Modifier UP
            time.sleep(0.05)
            user32.keybd_event(VK_CONTROL, scan_mod, KEYEVENTF_KEYUP, 0)

            if hasattr(self, "press_key_combo") and callable(self.press_key_combo):
                try:
                    self.press_key_combo("ctrl", "6")
                except Exception:
                    pass

            print("[LDPlayerAdapter] Fallback Win32 Ctrl+6 shake dispatched successfully")
            return True
        except Exception as e:
            print(f"[LDPlayerAdapter] Fallback Win32 shake failed: {e}")
            return False

    @property
    def window(self):
        """Tra ve wrapper object tuong tu pywinauto window."""
        return LDPlayerWindowWrapper(self)


class LDPlayerWindowWrapper:
    """Wrapper class de LDPlayer hoat dong tuong tu pywinauto window."""
    
    def __init__(self, adapter):
        self._adapter = adapter
        self._hwnd = adapter._hwnd
    
    def capture_as_image(self):
        """Chup screenshot game area va tra ve PIL Image.
        
        Su dung capture_game_area() de lay chinh xac vung render 540x960.
        """
        from PIL import Image
        img = self._adapter.capture_game_area()
        return Image.fromarray(img)
    
    def set_focus(self):
        """Focus vao window."""
        self._adapter.focus()
    
    def rectangle(self):
        """Tra ve window rectangle."""
        import ctypes
        import ctypes.wintypes as wintypes
        rect = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(self._hwnd, ctypes.byref(rect))
        return WindowRect(rect.left, rect.top, rect.right, rect.bottom)
    
    def move_window(self, x=0, y=0, width=None, height=None):
        """Di chuyen va resize window."""
        import ctypes
        if width and height:
            ctypes.windll.user32.MoveWindow(self._hwnd, x, y, width, height, True)


class WindowRect:
    """Class mo phong pywinauto WindowRectangle."""
    def __init__(self, left, top, right, bottom):
        self.left = left
        self.top = top
        self.right = right
        self.bottom = bottom
    
    def width(self):
        return self.right - self.left
    
    def height(self):
        return self.bottom - self.top
