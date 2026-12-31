"""
Priority Scheduler Module for AOZ Desktop Application.
Implements:
- script_due_at, task_due_at, task_next_wake_at, effective_next_wake.
- Non-preemptive priority queue per account script order.
- Multi-account timeline: tracks wake deadlines per account independently.
- Dynamic gather-driven wakeup rescheduling.
"""

from __future__ import annotations

import heapq
import time
import logging
import threading
from functools import wraps
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, Any

from gather_wake import merge_wakes

logger = logging.getLogger(__name__)

JOIN_BUILDING_S = 3600.0                     # fleets home this long before the next build run wait for it


def growing_wake(building: Optional[float], gather: Optional[float]) -> Optional[float]:
    """Next run of a city that is still growing: building decides, gathering joins it or gets a short run before it."""
    if building is None or gather is None:
        return building if gather is None else gather
    return gather if gather < building - JOIN_BUILDING_S else building


def synchronized(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapped


def saved(method):
    """synchronized, and the schedule file is brought up to date when the outermost call ends."""
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self._lock:
            self._depth += 1
            try:
                return method(self, *args, **kwargs)
            finally:
                self._depth -= 1
                if self._depth == 0 and self._store is not None:
                    self._store.update(self._snapshot(), self._touched)
    return wrapped


@dataclass(order=True)
class ScheduledItem:
    """Represents a scheduled item in the Priority Queue."""
    due_timestamp: float
    priority_index: int = field(compare=True)
    profile_id: str = field(compare=False)
    account_id: str = field(compare=False)
    script_id: str = field(compare=False)
    source: str = field(compare=False, default="USER")  # "USER" or "GATHER"


class PriorityScheduler:
    """
    Timeline scheduler managing due times across multiple accounts and scripts.
    Guarantees non-preemptive execution and priority queue ordering.
    """

    def __init__(self):
        self._lock = threading.RLock()
        self._depth = 0
        self._store = None                                   # ScheduleStore, only in the real app
        self._touched: set = set()                           # keys scheduled or removed in this session
        self._inflight: Dict[str, ScheduledItem] = {}        # profile_id -> item being executed now
        self._active_accounts = {}
        self._account_order = {}
        self._cycle_due = {}
        self._task_offsets = {}
        # Min-Heap of ScheduledItem: (due_timestamp, priority_index)
        self._queue: List[ScheduledItem] = []
        # Independent deadline sources per (profile_id, account_id, script_id).
        # _dynamic_wakes remains an alias for dashboard/backward compatibility.
        self._gather_wakes: Dict[Tuple[str, str, str], float] = {}
        self._building_wakes: Dict[Tuple[str, str, str], float] = {}
        # Extra run asked for by the event boss (its recall skill is ready). Not merged with the two above:
        # it stays until a run starts at or after it, whatever the schedule mode is.
        self._event_wakes: Dict[Tuple[str, str, str], float] = {}
        self._dynamic_wakes = self._gather_wakes
        # Tracking user recurring interval per script_id (seconds)
        self._recurring_intervals: Dict[str, float] = {}
        self._last_requeue_telemetry: Dict[Tuple[str, str, str], Dict[str, Any]] = {}

    @saved
    def attach_store(self, store) -> None:
        """Save every later change of the schedule through this store."""
        self._store = store

    def _snapshot(self) -> List[Dict[str, Any]]:
        now = time.time()
        items = list(self._queue)
        for profile_id, item in self._inflight.items():
            # Interrupted work must run again at once, without replacing a wake it already recorded.
            if not any(self._key(q) == self._key(item) and q.due_timestamp <= now
                       for q in self._queue):
                items.append(ScheduledItem(item.due_timestamp, -1, profile_id, item.account_id, item.script_id, "MANUAL"))
        entries = []
        for item in sorted(items, key=lambda i: (i.profile_id, i.due_timestamp, i.priority_index)):
            entry = {"profile_id": item.profile_id, "account_id": item.account_id, "script_id": item.script_id,
                     "priority": item.priority_index, "due": item.due_timestamp, "source": item.source}
            for name, wakes in (("gather", self._gather_wakes), ("building", self._building_wakes),
                                ("event", self._event_wakes)):
                if self._key(item) in wakes:
                    entry[name] = wakes[self._key(item)]
            entries.append(entry)
        return entries

    @staticmethod
    def _key(item: ScheduledItem) -> Tuple[str, str, str]:
        return item.profile_id, item.account_id, item.script_id

    @saved
    def snapshot(self) -> List[Dict[str, Any]]:
        """Pending work as plain data, including the script being executed."""
        return self._snapshot()

    @saved
    def restore(self, entries: List[Dict[str, Any]]) -> None:
        """Put saved entries back; overdue ones become due at once."""
        for entry in entries:
            key = (entry["profile_id"], entry["account_id"], entry["script_id"])
            for name, wakes in (("gather", self._gather_wakes), ("building", self._building_wakes),
                                ("event", self._event_wakes)):
                if entry.get(name) is not None:
                    wakes[key] = entry[name]
            self.schedule_script(*key, entry["priority"], entry["due"], entry["source"])

    @saved
    def finish(self, profile_id: str) -> None:
        """The popped script ended (completed, or already queued again)."""
        self._inflight.pop(profile_id, None)

    @saved
    def register_recurring_script(self, script_id: str, interval_seconds: float):
        """Register default recurring interval for a script."""
        self._recurring_intervals[script_id] = max(10.0, float(interval_seconds))

    @saved
    def schedule_script(
        self,
        profile_id: str,
        account_id: str,
        script_id: str,
        priority_index: int = 0,
        due_timestamp: Optional[float] = None,
        source: str = "USER"
    ):
        """Enqueue or reschedule one logical script execution.

        A profile/account/script tuple may have at most one pending queue item.
        Rescheduling replaces the old item instead of adding a duplicate.
        """
        if source != "MANUAL":
            # A wake recorded during a "run now" is still a normal wake: kept at -1 it would sit next to the
            # recurring item (two runs at the same time) and swallow the next "run now".
            priority_index = max(0, priority_index)
        self._touched.add((profile_id, account_id, script_id))
        self._account_order.setdefault((profile_id, account_id), len(self._account_order))
        due = due_timestamp if due_timestamp is not None else time.time()
        if source != "MANUAL":
            due = self._with_event((profile_id, account_id, script_id), due)
        matching = [
            queued for queued in self._queue
            if (
                queued.profile_id == profile_id
                and queued.account_id == account_id
                and queued.script_id == script_id
            )
        ]
        if source == "MANUAL":
            matching_manual = [q for q in matching if q.source == "MANUAL" or q.priority_index < 0]
            if matching_manual:
                return
        else:
            matching_recurring = [q for q in matching if q.source != "MANUAL" and q.priority_index >= 0]
            if len(matching_recurring) == 1:
                queued = matching_recurring[0]
                if (
                    queued.due_timestamp == due
                    and queued.priority_index == priority_index
                    and queued.source == source
                ):
                    return
            if matching_recurring:
                self._queue = [queued for queued in self._queue if not any(queued is old for old in matching_recurring)]
                heapq.heapify(self._queue)

        item = ScheduledItem(
            due_timestamp=due,
            priority_index=priority_index,
            profile_id=profile_id,
            account_id=account_id,
            script_id=script_id,
            source=source
        )
        heapq.heappush(self._queue, item)

    @saved
    def record_gather_wake(
        self,
        profile_id: str,
        account_id: str,
        script_id: str,
        priority_index: int,
        next_wake_at: float
    ):
        """
        Record dynamic wake timestamp returned by GatherTask.
        Schedules a full script rerun starting when troops return (Option A).
        """
        wake_key = (profile_id, account_id, script_id)
        self._gather_wakes[wake_key] = float(next_wake_at)
        effective_next = self._effective_deadline(wake_key)
        if effective_next is None:
            return
        effective_source = self._deadline_source(wake_key, effective_next)
        self.schedule_script(
            profile_id=profile_id,
            account_id=account_id,
            script_id=script_id,
            priority_index=priority_index,
            due_timestamp=effective_next,
            source=effective_source,
        )
        logger.info(
            "Registered gather dynamic wake for acc '%s', script '%s' at timestamp %f",
            account_id, script_id, next_wake_at
        )

    @saved
    def get_gather_wake(
        self, profile_id: str, account_id: str, script_id: str
    ) -> Optional[float]:
        """Return the recorded gather wake timestamp for a script, if any."""
        return self._gather_wakes.get((profile_id, account_id, script_id))

    def get_building_wake(self, profile_id: str, account_id: str, script_id: str) -> Optional[float]:
        """When the running construction of this script is finished, if known."""
        with self._lock:
            return self._building_wakes.get((profile_id, account_id, script_id))

    @saved
    def move_wakes(self, profile_id: str, account_id: str, old_script_id: str, new_script_id: str) -> None:
        """Another script took over this account: it inherits the fleets on the way, the construction and the event."""
        old, new = (profile_id, account_id, old_script_id), (profile_id, account_id, new_script_id)
        for wakes in (self._gather_wakes, self._building_wakes, self._event_wakes):
            at = wakes.pop(old, None)
            if at is not None:
                wakes[new] = at

    @saved
    def record_building_wake(
        self,
        profile_id: str,
        account_id: str,
        script_id: str,
        priority_index: int,
        next_wake_at: float,
    ):
        """Record a construction completion deadline without replacing gather ETA."""
        wake_key = (profile_id, account_id, script_id)
        self._building_wakes[wake_key] = float(next_wake_at)
        effective_next = self._effective_deadline(wake_key)
        if effective_next is None:
            return
        effective_source = self._deadline_source(wake_key, effective_next)
        self.schedule_script(
            profile_id=profile_id,
            account_id=account_id,
            script_id=script_id,
            priority_index=priority_index,
            due_timestamp=effective_next,
            source=effective_source,
        )
        logger.info(
            "Registered building dynamic wake for acc '%s', script '%s' at timestamp %f "
            "(effective=%f)",
            account_id, script_id, next_wake_at, effective_next,
        )

    def _with_event(self, wake_key: Tuple[str, str, str], due: Optional[float]) -> Optional[float]:
        event = self._event_wakes.get(wake_key)
        return due if event is None or due is None else min(due, event)

    @saved
    def record_event_wake(self, profile_id: str, account_id: str, script_id: str, priority_index: int, at: float):
        """Run this script at `at` at the latest; the normal schedule goes on after that run."""
        key = (profile_id, account_id, script_id)
        self._event_wakes[key] = float(at)
        queued = [q for q in self._queue if self._key(q) == key and q.source != "MANUAL" and q.priority_index >= 0]
        if queued:
            first = min(queued, key=lambda q: q.due_timestamp)
            self.schedule_script(*key, first.priority_index, first.due_timestamp, first.source)
        else:
            self.schedule_script(*key, priority_index, at, "USER")

    @saved
    def forget_gather_wakes(self, profile_id: str, account_id: str) -> List[str]:
        """Drop the gather return times of an account; returns the scripts that had one."""
        keys = [k for k in self._gather_wakes if k[:2] == (profile_id, account_id)]
        for key in keys:
            self._gather_wakes.pop(key)
        return [key[2] for key in keys]

    def _start(self, profile_id: str, item: ScheduledItem, now: float) -> None:
        self._inflight[profile_id] = item
        event = self._event_wakes.get(self._key(item))
        if event is not None and event <= now:
            self._event_wakes.pop(self._key(item))

    def _effective_deadline(
        self, wake_key: Tuple[str, str, str], now: Optional[float] = None
    ) -> Optional[float]:
        """Return the earliest still-future gather/building deadline.

        Two deadlines within a few minutes become one run, at the later of them.
        """
        current = time.time() if now is None else now
        candidates = [
            deadline for deadline in (
                self._gather_wakes.get(wake_key),
                self._building_wakes.get(wake_key),
            )
            if deadline is not None and deadline > current
        ]
        return merge_wakes(candidates)

    def _deadline_source(self, wake_key: Tuple[str, str, str], deadline: float) -> str:
        """Name the source selected for a unified auto-schedule deadline."""
        return "GATHER" if self._gather_wakes.get(wake_key) == deadline else "BUILDING_UPGRADE"

    def _track_requeue_decision(
        self,
        wake_key: Tuple[str, str, str],
        *,
        periodic_due_at: Optional[float],
        selected_trigger_source: Optional[str],
        next_run_at: Optional[float],
        reason: str,
        now: Optional[float] = None,
    ) -> Dict[str, Any]:
        current = time.time() if now is None else now
        next_run_at = self._with_event(wake_key, next_run_at)
        telemetry = {
            "building_due_at": self._building_wakes.get(wake_key),
            "gather_due_at": self._gather_wakes.get(wake_key),
            "periodic_due_at": periodic_due_at,
            "selected_trigger_source": selected_trigger_source,
            "next_run_at": next_run_at,
            "remaining_seconds": max(0.0, next_run_at - current) if next_run_at is not None else None,
            "reason": reason,
        }
        self._last_requeue_telemetry[wake_key] = telemetry
        logger.info("Schedule completion decision %s: %s", wake_key, telemetry)
        return telemetry

    @saved
    def get_last_requeue_telemetry(
        self, profile_id: str, account_id: str, script_id: str
    ) -> Optional[Dict[str, Any]]:
        decision = self._last_requeue_telemetry.get((profile_id, account_id, script_id))
        return dict(decision) if decision is not None else None

    @saved
    def get_effective_next_wake(self, profile_id: Optional[str] = None) -> Optional[float]:
        """Return earliest timestamp among scheduled items."""
        if not self._queue:
            return None
        if profile_id is None:
            return self._queue[0].due_timestamp
        
        filtered = [item.due_timestamp for item in self._queue if item.profile_id == profile_id]
        return min(filtered) if filtered else None

    @saved
    def pop_due_script(self, profile_id: str, current_time: Optional[float] = None) -> Optional[ScheduledItem]:
        """
        Pop the highest priority due script for the profile.
        Non-preemptive: Returns None if no scripts are due yet.
        """
        self._inflight.pop(profile_id, None)
        now = current_time if current_time is not None else time.time()
        due = [it for it in self._queue if it.profile_id == profile_id and it.due_timestamp <= now]
        if not due:
            return None

        # 1. Immediate priority to MANUAL items (Run Now with priority < 0)
        manual_items = [it for it in due if it.priority_index < 0]
        if manual_items:
            due_item = min(manual_items, key=lambda it: (it.priority_index, it.due_timestamp, it.script_id))
            self._queue = [it for it in self._queue if it is not due_item]
            heapq.heapify(self._queue)
            self._active_accounts[profile_id] = due_item.account_id
            key = (profile_id, due_item.account_id, due_item.script_id)
            self._cycle_due[key] = due_item.due_timestamp
            self._start(profile_id, due_item, now)
            return due_item

        # 2. Routine AUTO items
        active = self._active_accounts.get(profile_id)
        account_items = [it for it in due if it.account_id == active]
        if not account_items and due:
            active = min(due, key=lambda it: (it.due_timestamp, self._account_order.get((profile_id, it.account_id), 0))).account_id
            account_items = [it for it in due if it.account_id == active]
        if not account_items:
            self._active_accounts.pop(profile_id, None)
            return None
        self._active_accounts[profile_id] = active
        due_item = min(account_items, key=lambda it: (it.priority_index, it.due_timestamp, it.script_id))
        self._queue = [it for it in self._queue if it is not due_item]
        heapq.heapify(self._queue)
        key = (profile_id, due_item.account_id, due_item.script_id)
        self._cycle_due[key] = due_item.due_timestamp
        self._start(profile_id, due_item, now)

        return due_item

    @saved
    def peek_next_script(self, profile_id: Optional[str] = None) -> Optional[ScheduledItem]:
        """Peek the next due or queued scheduled item for the profile without removing it."""
        items = [it for it in self._queue if profile_id is None or it.profile_id == profile_id]
        if not items:
            return None
        return min(items, key=lambda x: (x.due_timestamp, x.priority_index))

    def queued_items(self, profile_id: str) -> List[ScheduledItem]:
        with self._lock:
            return [it for it in self._queue if it.profile_id == profile_id]

    def run_order(self, items: List[ScheduledItem], now: Optional[float] = None) -> List[ScheduledItem]:
        """*items* of one profile in the order pop_due_script will take them: what is due first (Run Now, then the
        rest of the account in work, then account by account), then the rest by time. For the dashboard."""
        now = time.time() if now is None else now
        first_due: Dict[str, float] = {}
        for it in items:
            first_due[it.account_id] = min(it.due_timestamp, first_due.get(it.account_id, it.due_timestamp))

        def rank(it):
            active = it.account_id != self._active_accounts.get(it.profile_id)
            order = self._account_order.get((it.profile_id, it.account_id), 0)
            if it.due_timestamp > now:
                return (3, it.due_timestamp, it.priority_index >= 0, active, order, it.priority_index, it.script_id)
            if it.priority_index < 0:
                return (0, it.priority_index, it.due_timestamp, 0, 0, 0, it.script_id)
            return (1 + active, first_due[it.account_id], order, it.account_id, it.priority_index,
                    it.due_timestamp, it.script_id)
        return sorted(items, key=rank)

    def peek_next_account(self, profile_id: str, is_enabled=None) -> Optional[ScheduledItem]:
        """The item whose account pop_due_script will pick at the next due time (same rule for equal times).

        *is_enabled(item)* leaves out scripts that were switched off and would be dropped anyway.
        """
        with self._lock:
            items = [it for it in self._queue if it.profile_id == profile_id]
        items = [it for it in items if is_enabled is None or is_enabled(it)]   # outside the lock: it reads storage
        if not items:
            return None
        first = min(it.due_timestamp for it in items)
        items = [it for it in items if it.due_timestamp == first]
        active = self._active_accounts.get(profile_id)
        return min(items, key=lambda it: (it.priority_index >= 0, it.account_id != active,
                                          self._account_order.get((profile_id, it.account_id), 0),
                                          it.priority_index, it.script_id))

    @saved
    def has_queued_item(self, profile_id: str, account_id: str, script_id: str) -> bool:
        """Check if a specific (profile_id, account_id, script_id) is currently queued."""
        return any(
            item.profile_id == profile_id and item.account_id == account_id and item.script_id == script_id
            for item in self._queue
        )

    @saved
    def remove_queued_item(self, profile_id: str, account_id: str, script_id: str) -> bool:
        """Remove any queued item matching profile_id, account_id, and script_id."""
        self._touched.add((profile_id, account_id, script_id))
        initial_len = len(self._queue)
        self._queue = [
            item for item in self._queue
            if not (item.profile_id == profile_id and item.account_id == account_id and item.script_id == script_id)
        ]
        if len(self._queue) != initial_len:
            heapq.heapify(self._queue)
            # Also clean up dynamic wake tracking for this specific account & script
            key = (profile_id, account_id, script_id)
            self._gather_wakes.pop(key, None)
            self._building_wakes.pop(key, None)
            self._event_wakes.pop(key, None)
            return True
        return False

    @saved
    def cancel_profile_items(self, profile_id: str):
        """Cancel and remove all pending scheduled items for a profile."""
        self._inflight.pop(profile_id, None)
        self._queue = [item for item in self._queue if item.profile_id != profile_id]
        heapq.heapify(self._queue)
        # Dynamic wakes are profile-scoped; cancellation must not affect another profile.
        for wakes in (self._gather_wakes, self._building_wakes, self._event_wakes):
            for key in [key for key in wakes if key[0] == profile_id]:
                wakes.pop(key, None)


    @saved
    def requeue_after_completion(
        self,
        profile_id: str,
        account_id: str,
        script_id: str,
        priority_index: int = 0,
        schedule_mode: str = "USER",
        default_interval_seconds: float = 21600.0,  # 6 hours fallback
        auto_schedule_enabled: bool = True,
        schedule_config: Optional[Dict[str, Any]] = None,
        source: str = "USER",
    ):
        """
        After script finishes, schedule next cycle:
        - Manual completions preserve an existing recurring item for the same tuple.
        - If auto_schedule_enabled is False: do NOT auto-requeue recurring cycle.
        - If GATHER mode and dynamic wake exists: already scheduled by record_gather_wake.
        - If USER mode: resolve interval or cron times from schedule_config (account override > profile override > script default),
          falling back to _recurring_intervals or default_interval_seconds.
        """
        if priority_index < 0 or source == "MANUAL":
            if any(
                queued.profile_id == profile_id
                and queued.account_id == account_id
                and queued.script_id == script_id
                and queued.source != "MANUAL"
                and queued.priority_index >= 0
                for queued in self._queue
            ):
                return self._track_requeue_decision(
                    (profile_id, account_id, script_id),
                    periodic_due_at=None,
                    selected_trigger_source=None,
                    next_run_at=None,
                    reason="manual_completion_preserved_existing_recurring_item",
                )

        if not auto_schedule_enabled:
            logger.info(
                "Auto schedule disabled for profile='%s', account='%s', script='%s'. Skipping auto-requeue.",
                profile_id, account_id, script_id
            )
            return self._track_requeue_decision(
                (profile_id, account_id, script_id),
                periodic_due_at=None,
                selected_trigger_source=None,
                next_run_at=None,
                reason="auto_schedule_disabled",
            )

        cfg = schedule_config or {}
        mode = (schedule_mode or cfg.get("mode") or "USER").upper()

        if mode == "USER":
            ui_mode = str(cfg.get("ui_mode", cfg.get("mode", "INTERVAL"))).upper()

            # 1. CRON mode
            cron_times = cfg.get("cron_times")
            if (ui_mode == "CRON" or "cron_times" in cfg) and isinstance(cron_times, list) and cron_times:
                import datetime
                now = time.time()
                now_dt = datetime.datetime.fromtimestamp(now)
                cands = []
                for t_str in cron_times:
                    try:
                        p = str(t_str).strip().split(":")
                        h, m = int(p[0]), int(p[1])
                        t_today = now_dt.replace(hour=h, minute=m, second=0, microsecond=0)
                        if t_today.timestamp() > now:
                            cands.append(t_today.timestamp())
                        else:
                            t_tomorrow = t_today + datetime.timedelta(days=1)
                            cands.append(t_tomorrow.timestamp())
                    except (ValueError, IndexError):
                        pass
                if cands:
                    next_due = min(cands)
                    self.schedule_script(
                        profile_id=profile_id,
                        account_id=account_id,
                        script_id=script_id,
                        priority_index=max(0, priority_index),
                        due_timestamp=next_due,
                        source="USER"
                    )
                    return self._track_requeue_decision(
                        (profile_id, account_id, script_id),
                        periodic_due_at=next_due,
                        selected_trigger_source="PERIODIC",
                        next_run_at=next_due,
                        reason="cron_schedule_selected",
                        now=now,
                    )

            # 2. INTERVAL mode
            interval_s = None
            if "interval_minutes" in cfg and cfg["interval_minutes"] is not None:
                interval_s = float(cfg["interval_minutes"]) * 60.0
            elif "interval" in cfg and cfg["interval"] is not None:
                # In AOZ Desktop UI, 'interval' field is in minutes (e.g. interval=5 is 5 minutes = 300s)
                interval_s = float(cfg["interval"]) * 60.0
            elif "repeat_minutes" in cfg and cfg["repeat_minutes"] is not None:
                interval_s = float(cfg["repeat_minutes"]) * 60.0
            elif "repeat_hours" in cfg and cfg["repeat_hours"] is not None:
                interval_s = float(cfg["repeat_hours"]) * 3600.0

            if interval_s is None or interval_s <= 0:
                interval_s = self._recurring_intervals.get(script_id, default_interval_seconds)

            interval_s = max(10.0, float(interval_s))
            # Decision 1A (Completion-based interval): next_run = completion_time + interval
            now = time.time()
            jitter_s = float(cfg.get("jitter", 0)) * 60.0 if "jitter" in cfg and cfg.get("jitter") is not None else 0.0
            import random
            jitter_offset = random.uniform(-jitter_s, jitter_s) if jitter_s > 0 else 0.0
            next_due = max(now + 10.0, now + interval_s + jitter_offset)
            self.schedule_script(
                profile_id=profile_id,
                account_id=account_id,
                script_id=script_id,
                priority_index=max(0, priority_index),
                due_timestamp=next_due,
                source="USER"
            )
            return self._track_requeue_decision(
                (profile_id, account_id, script_id),
                periodic_due_at=next_due,
                selected_trigger_source="PERIODIC",
                next_run_at=next_due,
                reason="periodic_schedule_selected",
                now=now,
            )
        elif mode in {"GATHER", "AUTO", "AUTO_SCHEDULE"}:
            # Preserve both sources. The deadline which triggered this run is now
            # expired, while the other source may still be a valid future wake.
            wake_key = (profile_id, account_id, script_id)
            effective_next = self._effective_deadline(wake_key)
            if effective_next is not None:
                effective_source = self._deadline_source(wake_key, effective_next)
                self.schedule_script(
                    profile_id=profile_id,
                    account_id=account_id,
                    script_id=script_id,
                    priority_index=max(0, priority_index),
                    due_timestamp=effective_next,
                    source=effective_source,
                )
                logger.info(
                    "Unified auto wake retained for profile='%s', account='%s', "
                    "script='%s' at %f (source=%s)",
                    profile_id, account_id, script_id, effective_next, effective_source,
                )
                return self._track_requeue_decision(
                    wake_key,
                    periodic_due_at=None,
                    selected_trigger_source=effective_source,
                    next_run_at=effective_next,
                    reason="earliest_dynamic_eta_selected",
                )

            # No future dynamic deadline exists: use the configured fallback.
            if "fallback_minutes" in cfg:
                fallback_interval = float(cfg["fallback_minutes"]) * 60.0
                interval_formula = "fallback_minutes * 60"
            elif "fallback_wait" in cfg:
                fallback_interval = float(cfg["fallback_wait"]) * 60.0
                interval_formula = "fallback_wait * 60"
            elif "interval_minutes" in cfg:
                fallback_interval = float(cfg["interval_minutes"]) * 60.0
                interval_formula = "interval_minutes * 60"
            elif "interval" in cfg:
                fallback_interval = float(cfg["interval"]) * 60.0
                interval_formula = "interval * 60"
            else:
                fallback_interval = float(default_interval_seconds)
                interval_formula = "default_interval_seconds"
            effective_fallback_interval = max(60.0, fallback_interval)
            logger.info(
                "GATHER fallback formula=%s; configured/default=%.3fs (%.3fmin); "
                "effective=max(60.0, %.3f)=%.3fs (%.3fmin)",
                interval_formula,
                fallback_interval,
                fallback_interval / 60.0,
                fallback_interval,
                effective_fallback_interval,
                effective_fallback_interval / 60.0,
            )
            anchor = self._cycle_due.get((profile_id, account_id, script_id), time.time())
            now = time.time()
            fallback_due = anchor + (max(0, int((now - anchor) // effective_fallback_interval)) + 1) * effective_fallback_interval
            self.schedule_script(
                profile_id=profile_id,
                account_id=account_id,
                script_id=script_id,
                priority_index=max(0, priority_index),
                due_timestamp=fallback_due,
                source="GATHER_FALLBACK"
            )
            return self._track_requeue_decision(
                wake_key,
                periodic_due_at=fallback_due,
                selected_trigger_source="AUTO_FALLBACK",
                next_run_at=fallback_due,
                reason="no_dynamic_eta_available_using_configured_fallback",
                now=now,
            )

    @saved
    def clear(self):
        """Clear all queue state."""
        self._inflight.clear()
        self._active_accounts.clear()
        self._account_order.clear()
        self._cycle_due.clear()
        self._task_offsets.clear()
        self._queue.clear()
        self._gather_wakes.clear()
        self._building_wakes.clear()
        self._event_wakes.clear()
        self._recurring_intervals.clear()
        self._last_requeue_telemetry.clear()
