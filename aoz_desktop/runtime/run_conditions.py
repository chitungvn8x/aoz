"""When may a task of a script run? The conditions are ordinary keys of its config, so they follow the usual order
account > phone > script; 0 or missing = no condition. They are never passed on to the task itself.

The run record (RunLedger) belongs to account + task, whatever script ran it.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

COND_KEYS = ("cond_from_level", "cond_to_level", "cond_max_runs", "cond_min_hours", "cond_rest_hours")
TIME_KEYS = ("cond_max_runs", "cond_min_hours")      # a task with one of these is "due" at a certain time
FAILS_BEFORE_REST = 3
_DAY = 86400
_RECORD = {"day": str, "runs": int, "last_ok": float, "fails": int, "last_fail": float}


@dataclass(frozen=True)
class Skip:
    """Why a task does not run now. until: when that can change by itself; None = only with the city level."""
    reason: str
    until: Optional[float] = None
    over: bool = False                       # the city outgrew the task: it never runs again


def _number(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return 0
    try:
        return max(0, int(float(value)))
    except (ValueError, OverflowError):
        return 0


def rules(config: Any) -> Dict[str, int]:
    """The conditions that are really set in a task config."""
    if not isinstance(config, dict):
        return {}
    found = {key: _number(config.get(key)) for key in COND_KEYS}
    return {key: value for key, value in found.items() if value}


def without_conditions(config: Dict[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in config.items() if key not in COND_KEYS}


def run_day(now: float) -> str:
    """The game's day. It starts at 07:00 in Viet Nam, which is midnight UTC."""
    return time.strftime("%Y-%m-%d", time.gmtime(now))


def next_day(now: float) -> float:
    return (int(now // _DAY) + 1) * _DAY


def _clock(at: float, now: float) -> str:
    same = time.localtime(at)[:3] == time.localtime(now)[:3]
    return time.strftime("%H:%M" if same else "%H:%M ngày %d/%m", time.localtime(at))


def check(config: Any, level: Optional[int], record: Optional[Dict[str, Any]] = None,
          now: Optional[float] = None) -> Optional[Skip]:
    """None = the task may run."""
    want = rules(config)
    if not want:
        return None
    now = time.time() if now is None else now
    low, high = want.get("cond_from_level", 0), want.get("cond_to_level", 0)
    if low or high:
        if level is None:
            return Skip("Chờ đọc được cấp thành phố")
        if level < low:
            return Skip(f"Chờ cấp {low}, hiện cấp {level}")
        if high and level > high:
            return Skip(f"Chỉ chạy đến cấp {high}, hiện cấp {level}", over=True)

    record = record or {}
    closed = []
    limit, runs = want.get("cond_max_runs", 0), int(record.get("runs") or 0) if record.get("day") == run_day(now) else 0
    if limit and runs >= limit:
        closed.append(Skip(f"Đã đủ {runs}/{limit} lượt hôm nay", next_day(now)))
    apart, last = want.get("cond_min_hours", 0), float(record.get("last_ok") or 0)
    # A last run in the future means the clock of the PC was changed: it must not close the task for good.
    if apart and last <= now < last + apart * 3600:
        at = last + apart * 3600
        closed.append(Skip(f"Chờ đến {_clock(at, now)} (cách nhau {apart} giờ)", at))
    rest, fails, last = want.get("cond_rest_hours", 0), int(record.get("fails") or 0), float(record.get("last_fail") or 0)
    if rest and fails >= FAILS_BEFORE_REST and last <= now < last + rest * 3600:
        at = last + rest * 3600
        closed.append(Skip(f"Nghỉ đến {_clock(at, now)} sau {fails} lần hỏng", at))
    return max(closed, key=lambda skip: skip.until) if closed else None


def describe_skip(config: Any, level: Optional[int], record: Optional[Dict[str, Any]] = None,
                  now: Optional[float] = None) -> Optional[str]:
    """The same as text for the user; None = the task may run."""
    skip = check(config, level, record, now)
    return skip.reason if skip else None


class RunLedger:
    """Good runs of today, last good run and failures in a row of every task of one account."""

    PREFIX = "task_runs:"

    def __init__(self, storage, account_id: str, clock: Callable[[], float] = time.time):
        self._storage, self._key, self._clock = storage, f"{self.PREFIX}{account_id}", clock

    def _all(self) -> Dict[str, Dict[str, Any]]:
        data = self._storage.load_raw_setting(self._key)
        return dict(data) if isinstance(data, dict) else {}

    def record(self, task_key: str) -> Dict[str, Any]:
        found = self._all().get(task_key)
        if not isinstance(found, dict):
            return {}
        return {key: value for key, value in found.items()
                if key in _RECORD and isinstance(value, (_RECORD[key], int))}

    def _save(self, task_key: str, record: Dict[str, Any]) -> None:
        self._storage.save_raw_setting(self._key, {**self._all(), task_key: record})

    def success(self, task_key: str) -> None:
        now, old = self._clock(), self.record(task_key)
        runs = int(old.get("runs") or 0) if old.get("day") == run_day(now) else 0
        self._save(task_key, {"day": run_day(now), "runs": runs + 1, "last_ok": now})

    def failure(self, task_key: str) -> None:
        old = self.record(task_key)
        self._save(task_key, {**old, "fails": int(old.get("fails") or 0) + 1, "last_fail": self._clock()})

    def clear(self) -> None:
        self._storage.save_raw_setting(self._key, {})
