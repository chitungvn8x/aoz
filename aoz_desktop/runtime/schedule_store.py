"""Keeps the pending schedule in a file so that closing the app does not lose it.

`previous` holds what the last session left. Nothing in it runs by itself: the user chooses between the old
schedule and a new one. Until then it stays in the file, except for scripts scheduled again in this session.
"""

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Set, Tuple

logger = logging.getLogger(__name__)

Entry = Dict[str, Any]
FIELDS = {"profile_id": str, "account_id": str, "script_id": str, "priority": int, "due": float, "source": str}


def entry_key(entry: Entry) -> Tuple[str, str, str]:
    return entry["profile_id"], entry["account_id"], entry["script_id"]


def _clean(raw: Any) -> Entry:
    entry = {name: kind(raw[name]) for name, kind in FIELDS.items()}
    for wake in ("gather", "building", "event"):
        if raw.get(wake) is not None:
            entry[wake] = float(raw[wake])
    return entry


class ScheduleStore:
    def __init__(self, path):
        self.path = Path(path)
        self.previous: List[Entry] = []
        self._written = None
        self._write_failed = False
        try:
            for raw in json.loads(self.path.read_text(encoding="utf-8"))["entries"]:
                try:
                    self.previous.append(_clean(raw))
                except (KeyError, TypeError, ValueError, AttributeError):
                    logger.warning("Saved schedule entry ignored: unreadable")
        except FileNotFoundError:
            pass
        except Exception as exc:
            logger.warning("Saved schedule unreadable, starting empty: %s", exc)

    def update(self, current: List[Entry], touched: Set[Tuple[str, str, str]]) -> None:
        """Save this session's schedule plus what is still undecided from the last one."""
        if self.previous:
            self.previous = [e for e in self.previous if entry_key(e) not in touched]
        entries = self.previous + current
        if entries == self._written:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps({"version": 1, "entries": entries}, ensure_ascii=False), encoding="utf-8")
            os.replace(temp, self.path)
            self._written, self._write_failed = entries, False
        except OSError as exc:                   # tried again at the next change or poll
            if not self._write_failed:
                logger.error("Schedule could not be saved: %s", exc)
            self._write_failed = True
