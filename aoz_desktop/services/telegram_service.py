"""
Telegram Notification and Alert Dispatcher Service.
Provides:
- Asynchronous dispatch to Telegram Bot API.
- Scope filtering (FATAL_AND_ATTACK, FATAL_ONLY, ALL_CYCLES).
- Offline / mock testing capabilities.
- Storage persistence of configuration.
"""

from __future__ import annotations

import json
import logging
import threading
import urllib.request
import urllib.parse
from typing import Optional, Dict, Any, Callable
from aoz_desktop.core.storage import EncryptedLocalStorage

logger = logging.getLogger(__name__)


class TelegramService:
    """Enterprise Telegram Alert Service for AOZ Desktop."""

    SETTINGS_KEY = "telegram_settings"

    def __init__(
        self,
        storage: Optional[EncryptedLocalStorage] = None,
        http_poster: Optional[Callable[[str, dict], bool]] = None
    ):
        self.storage = storage
        self._http_poster = http_poster or self._default_http_post

        # Default configuration
        self.bot_token: str = ""
        self.chat_id: str = ""
        self.scope: str = "FATAL_AND_ATTACK"
        self.enabled: bool = False

        self._load_settings()

    def _load_settings(self):
        """Loads credentials and preferences from encrypted storage if available."""
        if self.storage:
            saved = self.storage.load_raw_setting(self.SETTINGS_KEY)
            if saved and isinstance(saved, dict):
                self.bot_token = saved.get("bot_token", "")
                self.chat_id = saved.get("chat_id", "")
                self.scope = saved.get("scope", "FATAL_AND_ATTACK")
                self.enabled = saved.get("enabled", bool(self.bot_token and self.chat_id))

    def save_settings(self, bot_token: str, chat_id: str, scope: str = "FATAL_AND_ATTACK", enabled: bool = True):
        """Saves telegram settings to encrypted storage."""
        self.bot_token = bot_token.strip()
        self.chat_id = chat_id.strip()
        self.scope = scope
        self.enabled = enabled and bool(self.bot_token and self.chat_id)

        if self.storage:
            self.storage.save_raw_setting(self.SETTINGS_KEY, {
                "bot_token": self.bot_token,
                "chat_id": self.chat_id,
                "scope": self.scope,
                "enabled": self.enabled
            })

    def should_alert(self, event_type: str) -> bool:
        """
        Determines whether the given event type passes the configured scope filter.
        Event types:
        - "FATAL": Profile blocked, connection lost, unrecoverable crash
        - "ATTACK": Sentry red border attack detection
        - "CYCLE_COMPLETE": Routine script cycle finished
        """
        if not self.enabled or not self.bot_token or not self.chat_id:
            return False

        if self.scope == "ALL_CYCLES":
            return True
        elif self.scope == "FATAL_AND_ATTACK":
            return event_type in ("FATAL", "ATTACK")
        elif self.scope == "FATAL_ONLY":
            return event_type == "FATAL"
        return False

    def send_alert(
        self,
        event_type: str,
        title: str,
        message: str,
        sync: bool = False
    ) -> bool:
        """
        Dispatches alert message according to configured scope.
        When sync=False, message is dispatched in a background daemon thread.
        """
        if not self.should_alert(event_type):
            return False

        payload = self._build_message(event_type, title, message)

        if sync:
            return self._dispatch(payload)
        else:
            threading.Thread(
                target=self._dispatch,
                args=(payload,),
                daemon=True,
                name="TelegramAlertDispatch"
            ).start()
            return True

    def send_test_message(self, token: str, chat_id: str) -> bool:
        """Sends a verification test message immediately."""
        token = token.strip()
        chat_id = chat_id.strip()
        if not token or not chat_id:
            return False

        text = "🔔 <b>AOZ Desktop Pro</b>\nKiểm tra kết nối Telegram thành công! Hệ thống sẵn sàng gửi cảnh báo."
        return self._http_poster(
            f"https://api.telegram.org/bot{token}/sendMessage",
            {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
        )

    def _build_message(self, event_type: str, title: str, message: str) -> dict:
        icons = {
            "FATAL": "🚨 [KHẨN CẤP - PROFILE BLOCKED]",
            "ATTACK": "⚔️ [CẢNH BÁO TẤN CÔNG - SENTRY RED BORDER]",
            "CYCLE_COMPLETE": "✅ [HOÀN THÀNH CHU KỲ]"
        }
        icon_str = icons.get(event_type, "ℹ️ [THÔNG BÁO]")
        formatted_text = f"<b>{icon_str}</b>\n<b>{title}</b>\n\n{message}"
        return {
            "chat_id": self.chat_id,
            "text": formatted_text,
            "parse_mode": "HTML"
        }

    def _dispatch(self, payload: dict) -> bool:
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        try:
            return self._http_poster(url, payload)
        except Exception as e:
            logger.error("Failed to dispatch Telegram message: %s", e)
            return False

    def _default_http_post(self, url: str, data: dict) -> bool:
        try:
            req_data = json.dumps(data).encode("utf-8")
            req = urllib.request.Request(
                url,
                data=req_data,
                headers={"Content-Type": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=5) as response:
                return response.status == 200
        except Exception as e:
            logger.warning("Telegram HTTP request error: %s", e)
            return False
