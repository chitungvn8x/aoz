"""
Phone alerts: push notifications to the user's own phone through the ntfy app.

The user installs "ntfy", scans the QR code in Settings and is done: no account,
bot or token. A channel is only a hard-to-guess name, and whoever knows it can
read the messages, so the name is random and stored encrypted, and messages
carry no login data.

Every blocked phone arrives through ExecutionEngine.profile_blocked_alert.
The service also stands in for the engine's `telegram_service` to receive
CYCLE_COMPLETE; its FATAL calls are ignored because the signal covers them.
"""
from __future__ import annotations

import base64
import logging
import queue
import re
import secrets
import threading
import time
from typing import Any, Callable, Dict, Optional, Tuple

logger = logging.getLogger(__name__)

SERVER_HOST = "ntfy.sh"
SERVER_URL = f"https://{SERVER_HOST}/"
PRIORITY_URGENT = 5
PRIORITY_NORMAL = 3
REPEAT_WINDOW_S = 600.0
RETRY_DELAYS_S = (5.0, 30.0, 120.0, 600.0)
MAX_DETAIL_CHARS = 400

# The user did these on purpose, at the PC.
SILENT_CODES = {"MANUAL_LOCK", "ERR_CANCELLED"}

CODE_TEXT = {
    "ERR_DEVICE_CONNECT_FAILED": "Không kết nối được với điện thoại. Kiểm tra cáp hoặc wifi.",
    "ERR_DEVICE_CONNECT_RETRY_EXHAUSTED": "Mất kết nối với điện thoại. Kiểm tra cáp hoặc wifi.",
    "ERR_LDPLAYER_STARTUP_FAILED": "Không mở được LDPlayer.",
    "ERR_GAME_LAUNCH_FAILED": "Không mở được game.",
    "ERR_SCREEN_NOT_READY": "Game không vào được màn hình chính.",
    "ERR_ENTRY_RECOVERY_FAILED": "Game không vào được màn hình chính.",
    "ERR_INITIAL_LOGIN_FAILED": "Đăng nhập tài khoản thất bại.",
    "ERR_ACCOUNT_SWITCH_FAILED": "Chuyển tài khoản thất bại.",
    "ERR_STARTUP_ACCOUNT_MISMATCH": "Game đang mở một tài khoản không thuộc máy này.",
    "ERR_ACCOUNT_NOT_CREATED": "Tài khoản chưa được tạo trong game.",
}

_CODE_PREFIX = re.compile(r"^\[([A-Z0-9_]+)\]\s*")


def new_topic() -> str:
    return "aoz-" + secrets.token_hex(10)


def split_reason(reason: str) -> Tuple[str, str]:
    """'[ERR_X] detail' -> ('ERR_X', 'detail')."""
    text = str(reason or "").strip()
    match = _CODE_PREFIX.match(text)
    return (match.group(1), text[match.end():]) if match else ("", text)


def http_publish(payload: Dict[str, Any]) -> Tuple[bool, str]:
    """POST one message. Returns (ok, error text for the user)."""
    import requests

    try:
        res = requests.post(SERVER_URL, json=payload, timeout=10)
    except requests.RequestException as exc:
        # The exception text is not logged: it can hold the request details.
        logger.warning("Phone alert not sent: %s", type(exc).__name__)
        return False, "Không kết nối được tới ntfy.sh. Kiểm tra mạng của máy tính."
    if res.status_code == 200:
        return True, ""
    logger.warning("Phone alert refused: HTTP %s", res.status_code)
    if res.status_code == 429:
        return False, "Đã gửi quá nhiều tin, ntfy.sh tạm từ chối. Thử lại sau."
    return False, f"ntfy.sh từ chối tin nhắn (HTTP {res.status_code})."


class PhoneAlertService:
    SETTINGS_KEY = "phone_alert_settings"

    def __init__(
        self,
        storage: Any = None,
        publish: Callable[[Dict[str, Any]], Tuple[bool, str]] = http_publish,
        retry_delays: Tuple[float, ...] = RETRY_DELAYS_S,
    ):
        self.storage = storage
        self._publish = publish
        self._retry_delays = retry_delays
        self._lock = threading.Lock()
        self._queue: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self._worker: Optional[threading.Thread] = None
        self._last_sent: Dict[Tuple[str, str], float] = {}

        saved = (storage.load_raw_setting(self.SETTINGS_KEY) if storage else None) or {}
        self.enabled = bool(saved.get("enabled", False))
        self.on_cycle = bool(saved.get("on_cycle", False))
        self.topic = str(saved.get("topic") or "")

    # -- settings ---------------------------------------------------------------
    def update(self, enabled: bool, on_cycle: bool) -> None:
        self.enabled = bool(enabled)
        self.on_cycle = bool(on_cycle)
        if self.enabled and not self.topic:
            self.topic = new_topic()
        if self.storage:
            self.storage.save_raw_setting(self.SETTINGS_KEY, {
                "enabled": self.enabled, "on_cycle": self.on_cycle, "topic": self.topic,
            })

    def subscribe_link(self) -> str:
        return f"ntfy://{SERVER_HOST}/{self.topic}?display=AOZ"

    def qr_data_uri(self) -> str:
        """QR code of the subscribe link as a PNG data URI ('' while there is no channel)."""
        if not self.topic:
            return ""
        import cv2

        code = cv2.QRCodeEncoder.create().encode(self.subscribe_link())
        code = cv2.copyMakeBorder(code, 2, 2, 2, 2, cv2.BORDER_CONSTANT, value=255)
        code = cv2.resize(code, None, fx=6, fy=6, interpolation=cv2.INTER_NEAREST)
        ok, png = cv2.imencode(".png", code)
        return "data:image/png;base64," + base64.b64encode(png.tobytes()).decode("ascii") if ok else ""

    # -- events -----------------------------------------------------------------
    def profile_blocked(self, profile_id: str, profile_name: str, reason: str) -> bool:
        if not self.enabled:
            return False
        code, detail = split_reason(reason)
        if code in SILENT_CODES:
            return False
        now = time.monotonic()
        with self._lock:
            last = self._last_sent.get((profile_id, reason))
            if last is not None and now - last < REPEAT_WINDOW_S:
                return False
            self._last_sent[(profile_id, reason)] = now
        body = "\n".join(t for t in (CODE_TEXT.get(code, ""), detail[:MAX_DETAIL_CHARS]) if t)
        self._enqueue(f"{profile_name} đã dừng, cần xử lý", body or "Mở AOZ trên máy tính để xem.",
                      PRIORITY_URGENT, "rotating_light")
        return True

    def milestone(self, title: str, message: str) -> bool:
        """Something finished for good or needs a decision: sent whenever alerts are on, not only with on_cycle."""
        if not self.enabled:
            return False
        self._enqueue(title, message, PRIORITY_NORMAL, "checkered_flag")
        return True

    def should_alert(self, event_type: str) -> bool:
        return self.enabled and self.on_cycle and event_type == "CYCLE_COMPLETE"

    def send_alert(self, event_type: str, title: str, message: str) -> bool:
        if not self.should_alert(event_type):
            return False
        self._enqueue(title, message, PRIORITY_NORMAL, "white_check_mark")
        return True

    def send_test(self) -> Tuple[bool, str]:
        """Send right away and report the real result. Blocks: call off the UI thread."""
        if not self.enabled or not self.topic:
            return False, "Hãy bật cảnh báo trước."
        return self._publish(self._payload("AOZ: gửi thử thành công", "Điện thoại này sẽ nhận cảnh báo từ AOZ.",
                                           PRIORITY_URGENT, "bell"))

    # -- delivery ---------------------------------------------------------------
    def _payload(self, title: str, message: str, priority: int, tag: str) -> Dict[str, Any]:
        return {"topic": self.topic, "title": title, "message": message, "priority": priority, "tags": [tag]}

    def _enqueue(self, title: str, message: str, priority: int, tag: str) -> None:
        stamped = f"{message}\n{time.strftime('%H:%M %d/%m')}"   # a retried message can arrive late
        self._queue.put(self._payload(title, stamped, priority, tag))
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._run, name="phone-alerts", daemon=True)
                self._worker.start()

    def _run(self) -> None:
        while True:
            payload = self._queue.get()
            try:
                self._deliver(payload)
            except Exception:
                logger.exception("Phone alert delivery failed")
            finally:
                self._queue.task_done()

    def _deliver(self, payload: Dict[str, Any]) -> bool:
        for delay in (*self._retry_delays, None):
            if self._publish(payload)[0]:
                return True
            if delay is not None:
                time.sleep(delay)
        logger.error("Phone alert dropped after %d attempts: %s", len(self._retry_delays) + 1, payload["title"])
        return False
