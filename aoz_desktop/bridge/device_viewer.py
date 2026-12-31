"""Live view of ONE phone or LDPlayer instance, with optional hand control.

Pictures and taps run on their own threads, never on the UI thread. While the bot works on the
phone its own newest frame is shown, so watching costs the phone nothing.
Never log the picture or where the user tapped.
"""
from __future__ import annotations

import base64
import logging
import math
import queue
import subprocess
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple

import cv2

logger = logging.getLogger(__name__)

VIEW_WIDTH = 540                # picture sent to the page; the phone's own is 1080 wide or more
JPEG_QUALITY = 72
MIN_GAP_S = 0.4                 # between two pictures
BOT_SILENT_S = 15.0             # bot working but no new frame for this long: take one ourselves
BUSY_GAP_S = 10.0               # between our own captures while the bot works
RETRY_S = (2.0, 4.0, 8.0, 15.0)
TAP_MAX_AGE_S = 5.0             # a tap that waited longer would land on another screen
MAX_WAITING_TAPS = 4
LONG_PRESS_MAX_MS = 3000


def error_text(exc: BaseException) -> str:
    """What the user reads; the raw message can hold serials and paths."""
    if isinstance(exc, subprocess.TimeoutExpired):
        return "Thiết bị trả lời quá chậm (quá 12 giây)."
    if isinstance(exc, FileNotFoundError):
        return "Máy tính không có adb nên không xem được màn hình."
    if isinstance(exc, ConnectionError):
        return "Mất kết nối với thiết bị. Kiểm tra cáp, wifi hoặc máy ảo đã bật chưa."
    return "Không lấy được ảnh từ thiết bị."


def encode_frame(image: Any) -> Tuple[str, int, int]:
    """BGR picture -> (jpeg data URL, real width, real height)."""
    height, width = image.shape[:2]
    if width > VIEW_WIDTH:
        image = cv2.resize(image, (VIEW_WIDTH, round(height * VIEW_WIDTH / width)), interpolation=cv2.INTER_AREA)
    ok, data = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        raise RuntimeError("jpeg")
    return "data:image/jpeg;base64," + base64.b64encode(data.tobytes()).decode("ascii"), width, height


def to_pixels(fx: Any, fy: Any, size: Tuple[int, int]) -> Optional[Tuple[int, int]]:
    """Share of the picture (0..1) -> device pixel; None when outside the picture.

    The picture is the phone's whole screen, black band included, so no band correction is needed.
    """
    try:
        fx, fy = float(fx), float(fy)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(fx) and math.isfinite(fy) and 0 <= fx <= 1 and 0 <= fy <= 1):
        return None
    width, height = size
    return min(int(fx * width), width - 1), min(int(fy * height), height - 1)


class _Session:
    def __init__(self, number: int, profile: Any):
        self.id = number
        self.profile = profile
        self.closed = threading.Event()
        self.wake = threading.Event()
        self.opened_at = time.monotonic()
        self.lock = threading.RLock()            # unlocked / warned / running / size
        self.unlocked = False
        self.warned = False                      # user accepted to tap while the bot runs
        self.running = False
        self.size: Optional[Tuple[int, int]] = None
        self.state = "connecting"
        self.message = ""
        self.take_now = False
        self.taps: "queue.Queue" = queue.Queue(maxsize=MAX_WAITING_TAPS)
        self.threads = []

    def wait(self, seconds: float) -> None:
        self.wake.wait(max(0.0, seconds))
        self.wake.clear()


class DeviceViewer:
    """One session at a time; opening another phone ends the first."""

    def __init__(self, get_profile: Callable[[str], Any], make_adapter: Callable[[Any], Any],
                 get_runner: Callable[[str], Any],
                 on_frame: Callable[[Dict[str, Any]], None], on_state: Callable[[Dict[str, Any]], None]):
        self._get_profile = get_profile
        self._make_adapter = make_adapter
        self._get_runner = get_runner
        self._on_frame = on_frame
        self._on_state = on_state
        self._session: Optional[_Session] = None
        self._count = 0
        self._guard = threading.RLock()
        self._capture_locks: Dict[str, threading.Lock] = {}

    # -- called by the bridge (UI thread): all return at once ------------------------------------
    def open(self, profile_id: str) -> Dict[str, Any]:
        self.close()
        profile = self._get_profile(profile_id)
        if not profile:
            return {"success": False, "error": "Không tìm thấy hồ sơ này."}
        with self._guard:
            self._count += 1
            session = self._session = _Session(self._count, profile)
        session.running = self._bot(session)[1]
        self._start(session, self._capture_loop, "viewer-capture")
        return {"success": True, "session": session.id, "name": getattr(profile, "name", "") or "",
                "bot_running": session.running}

    def close(self, session_id: Optional[int] = None) -> None:
        with self._guard:
            session = self._session
            if session is None or (session_id and session.id != session_id):
                return
            self._session = None
        with session.lock:
            session.unlocked = False
            session.closed.set()
        self._forget_taps(session)
        session.wake.set()

    def shutdown(self, timeout: float = 1.0) -> None:
        session = self._session
        self.close()
        for thread in session.threads if session else []:
            thread.join(timeout)

    def set_control(self, session_id: int, unlocked: bool, confirmed: bool = False) -> Dict[str, Any]:
        session = self._current(session_id)
        if session is None:
            return {"success": False, "error": "Cửa sổ xem màn hình đã đóng."}
        if not unlocked:
            with session.lock:
                session.unlocked = session.warned = False
            self._forget_taps(session)
            return {"success": True, "unlocked": False}
        running = self._bot(session)[1]
        if running and not confirmed:
            return {"success": False, "needs_confirm": True, "unlocked": False}
        with session.lock:
            if session.closed.is_set():
                return {"success": False, "error": "Cửa sổ xem màn hình đã đóng."}
            session.unlocked, session.warned = True, running
        if len(session.threads) < 2:
            self._start(session, self._input_loop, "viewer-input")
        return {"success": True, "unlocked": True}

    def tap(self, session_id: int, fx: Any, fy: Any, hold_ms: Any = 0) -> Dict[str, Any]:
        return self.drag(session_id, fx, fy, fx, fy, hold_ms)

    def drag(self, session_id: int, fx1: Any, fy1: Any, fx2: Any, fy2: Any, ms: Any) -> Dict[str, Any]:
        session = self._current(session_id)
        size = session.size if session else None
        if size is None:
            return self._send(session, None)
        start, end = to_pixels(fx1, fy1, size), to_pixels(fx2, fy2, size)
        try:
            ms = int(ms)
        except (TypeError, ValueError, OverflowError):
            ms = 0
        if start is None or end is None:
            return {"success": False, "error": "Vị trí chạm nằm ngoài màn hình."}
        if start == end and ms <= 0:
            return self._send(session, ["shell", "input", "tap", *map(str, start)])
        ms = min(max(ms, 100), LONG_PRESS_MAX_MS)
        return self._send(session, ["shell", "input", "swipe", *map(str, start), *map(str, end), str(ms)])

    def back(self, session_id: int) -> Dict[str, Any]:
        return self._send(self._current(session_id), ["shell", "input", "keyevent", "4"])

    # -- inside --------------------------------------------------------------------------------
    def _send(self, session: Optional[_Session], command: Any) -> Dict[str, Any]:
        if session is None:
            return {"success": False, "error": "Cửa sổ xem màn hình đã đóng."}
        with session.lock:
            if not session.unlocked:
                return {"success": False, "error": "Đang ở chế độ chỉ xem."}
            if session.state != "live" or session.size is None or not command:
                return {"success": False, "error": "Chưa có ảnh mới từ thiết bị nên chưa điều khiển được."}
            try:
                session.taps.put_nowait((time.monotonic(), command))
            except queue.Full:
                return {"success": False, "error": "Thiết bị đang trả lời chậm. Đợi các lần chạm trước xong."}
        return {"success": True}

    def _current(self, session_id: Any) -> Optional[_Session]:
        session = self._session
        return session if session is not None and session.id == session_id else None

    @staticmethod
    def _forget_taps(session: _Session) -> None:
        try:
            while True:
                session.taps.get_nowait()
        except queue.Empty:
            pass

    @staticmethod
    def _start(session: _Session, target: Callable, name: str) -> None:
        thread = threading.Thread(target=target, args=(session,), name=name, daemon=True)
        session.threads.append(thread)
        thread.start()

    def _bot(self, session: _Session) -> Tuple[Any, bool, bool]:
        """(newest frame of the bot, its thread is alive, it is working right now)."""
        try:
            runner = self._get_runner(session.profile.id)
            if runner is None or not runner.isRunning():
                return None, False, False
            busy = bool(getattr(runner, "_run_account_id", None) or getattr(runner, "_is_executing_script", False) or getattr(runner, "_is_starting_up", False))
            try:
                frame = getattr(getattr(runner, "_device_adapter", None), "_last_raw_screenshot", None)
            except Exception:                     # adapter wrapper refuses while the bot is stopping
                frame = None
            return (frame if hasattr(frame, "shape") else None), True, busy
        except Exception as exc:
            logger.debug("viewer: bot state unreadable (%s)", type(exc).__name__)
            return None, False, False

    def _emit_state(self, session: _Session, **extra: Any) -> None:
        if session.closed.is_set():
            return
        self._on_state({"session": session.id, "state": session.state, "message": session.message,
                        "bot_running": session.running, "unlocked": session.unlocked, **extra})

    def _emit_frame(self, session: _Session, image: Any, shot_at: Optional[float], took: float, source: str) -> None:
        url, width, height = encode_frame(image)
        if session.closed.is_set():
            return
        with session.lock:
            session.size = (width, height)
            changed = session.state != "live"
            session.state, session.message = "live", ""
        self._on_frame({"session": session.id, "image": url, "width": width, "height": height,
                        "shot_at": int(shot_at * 1000) if shot_at else None,
                        "took_ms": int(took * 1000), "source": source})
        if changed:
            self._emit_state(session)

    def _new_adapter(self, session: _Session) -> Any:
        adapter = self._make_adapter(session.profile)
        if hasattr(adapter, "set_stop_event"):
            adapter.set_stop_event(session.closed)
        return adapter

    def _capture(self, session: _Session, adapter: Any) -> Any:
        """One capture at a time per phone, also right after closing and opening the same phone again."""
        lock = self._capture_locks.setdefault(str(session.profile.device_id), threading.Lock())
        while not lock.acquire(timeout=0.3):
            if session.closed.is_set():
                raise InterruptedError
        try:
            return adapter.capture_raw()
        finally:
            lock.release()

    def _capture_loop(self, session: _Session) -> None:
        adapter = None
        last_bot_frame, first_look = None, True
        bot_seen = session.opened_at
        next_own, errors = 0.0, 0
        while not session.closed.is_set():
            try:
                frame, running, busy = self._bot(session)
                self._follow_bot(session, running)
                if frame is not None and frame is not last_bot_frame:
                    # The first one may have been taken long ago: say so instead of guessing.
                    shot_at = None if first_look else time.time()
                    last_bot_frame, first_look, bot_seen, errors = frame, False, time.monotonic(), 0
                    self._emit_frame(session, frame, shot_at, 0.0, "bot")
                    session.wait(MIN_GAP_S)
                    continue
                first_look = False
                now = time.monotonic()
                if busy and now - bot_seen < BOT_SILENT_S:
                    session.wait(0.3)
                    continue
                if now < next_own and not (session.take_now and not busy):
                    session.wait(min(0.3, next_own - now))
                    continue
                session.take_now = False
                adapter = adapter or self._new_adapter(session)
                shot_at, started = time.time(), time.monotonic()
                image = self._capture(session, adapter)
                took = time.monotonic() - started
                self._emit_frame(session, image, shot_at, took, "direct")
                errors = 0
                # Rest only for the bot's sake: a phone nobody works on may take the next picture at once.
                next_own = time.monotonic() + (max(BUSY_GAP_S, 4 * took) if busy else MIN_GAP_S)
            except Exception as exc:
                if session.closed.is_set():
                    break
                logger.warning("viewer: no picture (%s)", type(exc).__name__)
                adapter = None
                with session.lock:
                    session.state, session.message = "error", error_text(exc)
                self._forget_taps(session)
                self._emit_state(session)
                next_own = time.monotonic() + RETRY_S[min(errors, len(RETRY_S) - 1)]
                errors += 1

    def _follow_bot(self, session: _Session, running: bool) -> None:
        with session.lock:
            if running == session.running and not (running and session.unlocked and not session.warned):
                return
            session.running = running
            session.warned = session.warned and running
            relocked = running and session.unlocked and not session.warned
            if relocked:                          # unlocked while idle: ask again now that both would tap
                session.unlocked = False
        if relocked:
            self._forget_taps(session)
        self._emit_state(session, relocked=relocked)

    def _input_loop(self, session: _Session) -> None:
        try:
            adapter = self._new_adapter(session)
            adapter._ensure_connected()           # so the first tap does not wait for the search
        except Exception:
            adapter = None
        while not session.closed.is_set():
            try:
                asked_at, command = session.taps.get(timeout=0.3)
            except queue.Empty:
                continue
            try:
                adapter = adapter or self._new_adapter(session)
                adapter._ensure_connected()       # may search for the phone: do it before the age check
                with session.lock:
                    if not session.unlocked or session.closed.is_set():
                        continue
                if time.monotonic() - asked_at > TAP_MAX_AGE_S:
                    self._emit_state(session, notice="Thiết bị trả lời chậm, đã bỏ một lần chạm cũ.")
                    continue
                # No retry: after a timeout nobody knows whether the first tap arrived.
                result = adapter._run_adb_cmd(command, retry_on_disconnect=False)
                if result.returncode != 0:
                    raise ConnectionError
                session.take_now = True
                session.wake.set()
            except Exception as exc:
                if session.closed.is_set():
                    break
                adapter = None
                logger.warning("viewer: input not sent (%s)", type(exc).__name__)
                self._emit_state(session, notice="Chưa gửi được thao tác. " + error_text(exc))
