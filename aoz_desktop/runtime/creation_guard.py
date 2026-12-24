"""One gate for creating game accounts, shared by every phone.

The game refuses new characters after too many attempts and does not say what it counts (device, network...).
So only one phone creates at a time, and once the game refuses, every phone waits. The deadline is kept in a
file next to the app storage because scheduler wakes are lost when the app closes.
"""

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Dict, Optional

logger = logging.getLogger(__name__)

BUSY_RETRY_S = 5 * 60            # another phone is creating: look again later, let this phone do other work
MAX_COOLDOWN_S = 24 * 3600       # a deadline further away is a bad file or a wrong clock


class CreationGuard:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._holder: Optional[str] = None
        self._retry_at = self._load()

    def _load(self) -> float:
        try:
            return float(json.loads(self.path.read_text(encoding="utf-8"))["retry_at"])
        except FileNotFoundError:
            return 0.0
        except Exception as exc:
            logger.warning("Account creation deadline unreadable, ignored: %s", exc)
            return 0.0

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps({"retry_at": self._retry_at}), encoding="utf-8")
            os.replace(temp, self.path)
        except OSError as exc:       # still enforced in memory until the app closes
            logger.error("Account creation deadline could not be saved: %s", exc)

    def acquire(self, holder: str) -> Optional[float]:
        """None: this phone may create now (call release after). Otherwise the time to try again."""
        with self._lock:
            now = time.time()
            if now < self._retry_at <= now + MAX_COOLDOWN_S:
                return self._retry_at
            if self._holder not in (None, holder):
                return now + BUSY_RETRY_S
            self._holder = holder
            return None

    def release(self, holder: str) -> None:
        with self._lock:
            if self._holder == holder:
                self._holder = None

    def refused(self, retry_at: float) -> None:
        """The game refused a new character: nobody tries again before retry_at."""
        with self._lock:
            self._retry_at = min(float(retry_at), time.time() + MAX_COOLDOWN_S)
            self._save()


_guards: Dict[str, CreationGuard] = {}
_guards_lock = threading.Lock()


def guard_for(storage) -> CreationGuard:
    path = Path(storage.storage_path).parent / "account_creation_guard.json"
    with _guards_lock:
        if str(path) not in _guards:
            _guards[str(path)] = CreationGuard(path)
        return _guards[str(path)]
