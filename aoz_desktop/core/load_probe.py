"""Which part of the app uses the CPU, asked for by do_may.py. Only measures; sleeps until a request file appears."""
from __future__ import annotations

import ctypes
import json
import linecache
import logging
import os
import sys
import threading
import time
from collections import Counter
from typing import Any, Dict, Optional, Tuple

logger = logging.getLogger("aoz_desktop.load_probe")
STEP_S = 0.25
OCR = "Đọc chữ (OCR)"
MATCH = "Dò hình"
IMAGE = "Xử lý ảnh khác"
SCREEN = "Chụp màn hình, ADB"
PAGE = "Dữ liệu cho giao diện"
WINDOW = "Vẽ cửa sổ app"
REST = "Việc khác của bot"
NATIVE = "Luồng nền của thư viện"


def kind_of(frame: Any, is_main: bool) -> Tuple[str, str]:
    """(part of the app, place in our own code) of one running thread."""
    kind, place, inner = None, "", frame
    line = linecache.getline(frame.f_code.co_filename, frame.f_lineno)
    while frame is not None:
        path = frame.f_code.co_filename.replace("\\", "/").lower()
        name = path.rsplit("/", 1)[-1]
        if "/easyocr/" in path or "/torch/" in path or "/winrt/" in path or name == "screen_text.py":
            kind = OCR
        elif kind is None and (name == "subprocess.py" or name == "socket.py"):
            kind = SCREEN
        elif kind is None and name in ("aoz_bridge.py", "wall_data.py", "journal.py"):
            kind = PAGE
        if not place and "site-packages" not in path and "/lib/" not in path:
            place = f"{name}:{frame.f_code.co_name}"
        frame = frame.f_back
    if kind is None:
        kind = MATCH if "matchTemplate" in line else IMAGE if "cv2." in line or "np." in line else None
    if kind is None:
        kind = WINDOW if is_main else REST
    return kind, place or inner.f_code.co_name


def _windows():
    """Own copy of kernel32 that keeps the interpreter lock: with a busy bot, giving it up for each of
    the many short calls means queueing behind every other thread again and again."""
    kernel = ctypes.PyDLL("kernel32")
    kernel.OpenThread.restype = ctypes.c_void_p
    return kernel


def _seconds(kernel: Any, handle: int) -> float:
    """CPU seconds one thread has used."""
    times = [ctypes.c_ulonglong() for _ in range(4)]
    if not kernel.GetThreadTimes(ctypes.c_void_p(handle), *map(ctypes.byref, times)):
        return 0.0
    return (times[2].value + times[3].value) / 1e7


def measure(seconds: float) -> Dict[str, Any]:
    kernel = _windows()
    handles: Dict[int, Optional[int]] = {}
    used: Dict[int, float] = {}
    kinds, places = Counter(), Counter()
    main, me = threading.main_thread().ident, threading.get_ident()
    end, before = time.monotonic() + seconds, time.process_time()
    try:
        while time.monotonic() < end:
            time.sleep(STEP_S)
            frames, seen_ocr, known = sys._current_frames(), False, 0.0
            for thread in threading.enumerate():
                native, frame = thread.native_id, frames.get(thread.ident)
                if not native or frame is None:
                    continue
                if native not in handles:
                    handles[native] = kernel.OpenThread(0x0040, False, native)      # only to read its times
                    used[native] = _seconds(kernel, handles[native] or 0)
                    continue
                now = _seconds(kernel, handles[native] or 0)
                spent, used[native] = max(0.0, now - used[native]), now
                known += spent
                if thread.ident == me:
                    continue
                kind, place = kind_of(frame, thread.ident == main)
                seen_ocr = seen_ocr or kind == OCR
                if spent:
                    kinds[kind] += spent
                    places[f"{kind} | {place}"] += spent
            total = time.process_time()
            # helper threads inside the libraries; torch only works on them while text is being read
            kinds[OCR if seen_ocr else NATIVE] += max(0.0, total - before - known)
            before = total
            del frames
    finally:
        for handle in filter(None, handles.values()):
            kernel.CloseHandle(ctypes.c_void_p(handle))
    return {"kinds": dict(kinds), "places": dict(places.most_common(15)), "threads": threading.active_count()}


def _watch(folder: str) -> None:
    ask, answer = os.path.join(folder, "do_may.hoi"), os.path.join(folder, "do_may.tra_loi")
    while True:
        time.sleep(2)
        try:
            if not os.path.exists(ask):
                continue
            with open(ask, encoding="utf-8") as file:
                seconds = min(300.0, float(file.read()))
            os.remove(ask)
        except (OSError, ValueError):           # still being written: next time
            continue
        try:
            got = measure(seconds)
        except Exception as exc:
            logger.exception("load probe failed")
            got = {"error": repr(exc)}
        for _ in range(10):                     # a virus scanner may hold the new file for a moment
            try:
                with open(answer + ".tmp", "w", encoding="utf-8") as file:
                    json.dump(got, file, ensure_ascii=False)
                os.replace(answer + ".tmp", answer)
                break
            except OSError:
                time.sleep(.5)


def start(root: str) -> None:
    if sys.platform == "win32":
        threading.Thread(target=_watch, args=(os.path.join(root, "logs"),), name="load-probe", daemon=True).start()
