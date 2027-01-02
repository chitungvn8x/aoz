"""
Legacy Task Adapter: Unified ADR-0005 Programmatic Interface Wrapper.
Bridges both modern ADR-0005 tasks and legacy blocking tasks into a uniform contract.
Provides cooperative cancellation, standard status telemetry, structured results,
and dynamic next_wake_at extraction (specifically for GatherTask).
"""

from __future__ import annotations

import importlib
import math
import time
import threading
import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from aoz_desktop.core.task_registry import TaskRegistry, normalize_task_key

logger = logging.getLogger(__name__)
_event_logger = logging.getLogger("aoz.print.task_event")


class StandardTaskLifecycle(str, Enum):
    """Unified ADR-0005 lifecycle states across all tasks."""
    CREATED = "CREATED"
    INITIALIZED = "INITIALIZED"
    READY = "READY"
    RUNNING = "RUNNING"
    STOPPING = "STOPPING"
    STOPPED = "STOPPED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


@dataclass
class TaskExecutionResult:
    """Standardized result facet conforming to ADR-0005."""
    task_key: str
    success: bool
    status: str
    result_type: str
    summary: str
    elapsed_seconds: float = 0.0
    next_wake_at: Optional[float] = None
    telemetry: Dict[str, Any] = field(default_factory=dict)
    error_code: Optional[str] = None


class UnifiedTaskAdapter:
    """
    Unified Application Contract Adapter.
    Wraps any of the 13 AOZ tasks to expose identical programmatic facets:
    - run(config: dict) -> TaskExecutionResult
    - cancel() / stop()
    - status() -> dict
    - last_result() -> Optional[TaskExecutionResult]
    - config_schema() -> dict
    - on_event callbacks
    """

    def __init__(
        self,
        task_key: str,
        adapter: Any,
        registry: Optional[TaskRegistry] = None,
        event_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None,
    ):
        self.registry = registry or TaskRegistry()
        self.raw_task_key = task_key
        self.canonical_key = self.registry.normalize_key(task_key)
        self.device_adapter = adapter
        self.event_callback = event_callback

        self.lifecycle_state = StandardTaskLifecycle.CREATED
        self._cancel_event = threading.Event()
        self._stop_event = threading.Event()
        self._last_result: Optional[TaskExecutionResult] = None
        self._start_time: float = 0.0
        self._task_instance: Optional[Any] = None

        self._initialize_task()

    def _initialize_task(self):
        """Instantiate underlying task if supported."""
        meta = self.registry.get_task_metadata(self.canonical_key)
        if not meta or not meta.is_available:
            self.lifecycle_state = StandardTaskLifecycle.FAILED
            logger.warning("Task '%s' is unavailable or not registered.", self.canonical_key)
            return

        self.lifecycle_state = StandardTaskLifecycle.READY

    def emit_event(self, event_type: str, data: Optional[Dict[str, Any]] = None):
        """Emit standardized task event to UI or supervisors."""
        payload = data or {}
        payload.update({
            "task_key": self.canonical_key,
            "lifecycle_state": self.lifecycle_state.value,
            "timestamp": time.time(),
        })
        try:  # Debug log only (aoz.print.* never reaches the main log).
            import threading as _threading
            _tag = (_threading.current_thread().name or "").replace("ProfileRunner-", "")
            _brief = {k: v for k, v in payload.items() if k not in ("timestamp", "task_key", "lifecycle_state")}
            _event_logger.info("[%s] %s %s %s", _tag, self.canonical_key, event_type, _brief)
        except Exception:
            pass
        if self.event_callback:
            try:
                self.event_callback(event_type, payload)
            except Exception as e:
                logger.debug("Event callback error: %s", e)

    def cancel(self):
        """Request cooperative cancellation."""
        self._cancel_event.set()
        if self._task_instance and hasattr(self._task_instance, "cancel"):
            try:
                self._task_instance.cancel()
            except Exception:
                pass
        self.lifecycle_state = StandardTaskLifecycle.CANCELLED
        self.emit_event("STATE_CHANGED", {"action": "cancel"})

    def stop(self):
        """Request cooperative stop."""
        self._stop_event.set()
        if self._task_instance and hasattr(self._task_instance, "stop"):
            try:
                self._task_instance.stop()
            except Exception:
                pass
        self.lifecycle_state = StandardTaskLifecycle.STOPPING
        self.emit_event("STATE_CHANGED", {"action": "stop"})

    def status(self) -> Dict[str, Any]:
        """Return standardized status telemetry conforming to ADR-0005."""
        if self._task_instance and hasattr(self._task_instance, "status"):
            try:
                raw_st = self._task_instance.status()
                if isinstance(raw_st, dict):
                    return raw_st
            except Exception:
                pass

        elapsed = time.time() - self._start_time if self._start_time > 0 else 0.0
        return {
            "state": self.lifecycle_state.value,
            "task_key": self.canonical_key,
            "elapsed_seconds": round(elapsed, 2),
            "cancelled": self._cancel_event.is_set(),
            "stopped": self._stop_event.is_set(),
        }

    def last_result(self) -> Optional[TaskExecutionResult]:
        """Return structured last execution result."""
        return self._last_result

    def config_schema(self) -> Dict[str, Any]:
        """Return JSON Schema for task configuration."""
        return self.registry.get_task_config_schema(self.canonical_key)

    def execute(self, config_dict: Optional[Dict[str, Any]] = None) -> TaskExecutionResult:
        """
        Execute task synchronously inside the caller's thread (typically worker thread).
        Guarantees structured TaskExecutionResult return.
        """
        self._cancel_event.clear()
        self._stop_event.clear()
        self._start_time = time.time()
        self.lifecycle_state = StandardTaskLifecycle.RUNNING
        self.emit_event("STATE_CHANGED", {"state": "RUNNING"})

        merged_config = self.registry.get_default_config(self.canonical_key)
        if config_dict:
            provided_config = dict(config_dict)
            if self.canonical_key == "bio_exploration_task" and "max_rounds" in provided_config:
                if "max_exploration_rounds" not in provided_config:
                    provided_config["max_exploration_rounds"] = provided_config["max_rounds"]
                provided_config.pop("max_rounds", None)
            merged_config.update(provided_config)
            if self.canonical_key == "monster_task":
                merged_config["_max_dispatches_explicit"] = "max_dispatches" in provided_config

        if merged_config.get("enabled") is False:
            result = TaskExecutionResult(
                task_key=self.canonical_key,
                success=True,
                status="SKIPPED_DISABLED",
                result_type="SKIPPED_DISABLED",
                summary=f"{self.canonical_key} is disabled",
                elapsed_seconds=time.time() - self._start_time,
            )
            self._last_result = result
            self.lifecycle_state = StandardTaskLifecycle.COMPLETED
            return result

        result: TaskExecutionResult
        try:
            result = self._dispatch_execution(merged_config)
        except Exception as e:
            logger.exception("Unexpected execution error in %s: %s", self.canonical_key, e)
            result = TaskExecutionResult(
                task_key=self.canonical_key,
                success=False,
                status=StandardTaskLifecycle.FAILED.value,
                result_type="EXCEPTION",
                summary=f"Uncaught task error: {e}",
                elapsed_seconds=time.time() - self._start_time,
                error_code="ERR-TECHNICAL",
            )

        self._last_result = result
        self.lifecycle_state = (
            StandardTaskLifecycle.COMPLETED if result.success else StandardTaskLifecycle.FAILED
        )
        self.emit_event("COMPLETED", {"success": result.success, "summary": result.summary})
        return result

    def _dispatch_execution(self, cfg: Dict[str, Any]) -> TaskExecutionResult:
        """Instantiate and run specific task implementation."""
        # 1. GatherTask
        if self.canonical_key == "gather_task":
            return self._run_gather_task(cfg)
        
        # 2. MonsterTask
        elif self.canonical_key == "monster_task":
            return self._run_monster_task(cfg)

        # 3. ReadEmailTask
        elif self.canonical_key == "read_email_task":
            return self._run_read_email_task(cfg)

        # 4. QuestTask
        elif self.canonical_key == "quest_task":
            return self._run_quest_task(cfg)

        elif self.canonical_key == "seven_day_plan_task" and cfg.get("_challenge_first"):
            return self._run_challenge_first(cfg)

        # 5. ADR-0005 Standard Tasks
        else:
            return self._run_adr0005_standard_task(cfg)

    def _stop_requested(self) -> bool:
        return self._stop_event.is_set() or self._cancel_event.is_set()

    def _pause(self, seconds: float) -> None:
        """Sleep in short steps so that Stop works; the caller checks _stop_requested()."""
        until = time.monotonic() + seconds
        while not self._stop_requested():
            left = until - time.monotonic()
            if left <= 0:
                break
            time.sleep(min(1.0, left))

    def _read_march_rows_now(self) -> tuple:
        """(rows, time of the reading). Never raises: an unread list only means no exact wake time."""
        from fleet_tracker import close_broadcast
        at = time.time()
        try:
            screen = self.device_adapter.capture_game_area()
            for _ in range(2):
                if not close_broadcast(self.device_adapter, screen):
                    break
                self._pause(1.0)
                at = time.time()
                screen = self.device_adapter.capture_game_area()
            if screen is None or getattr(screen, "size", 0) == 0:
                return [], at
            return self._read_all_march_rows(screen, keep_open=True), at
        except InterruptedError:
            raise
        except Exception as e:
            logger.warning("[GatherAdapter] March list read failed: %s", e)
            return [], at

    def _read_confirmed_march_rows(self) -> tuple:
        """March list whose countdowns were seen going down in two readings (three when needed)."""
        from gather_wake import OTHER, confirm_rows, march_kind

        first, t1 = self._read_march_rows_now()
        if not any(march_kind(r) != OTHER for r in first):
            return first, t1
        self._pause(2.0)
        second, t2 = self._read_march_rows_now()
        rows, at = confirm_rows(first, second, t2 - t1), t2
        if not second or any(march_kind(r) != OTHER and not r["seconds"] for r in rows):
            self._pause(2.0)
            third, t3 = self._read_march_rows_now()
            if third:
                by_first = confirm_rows(first, third, t3 - t1)
                by_second = confirm_rows(second, third, t3 - t2)
                longer, other = sorted((by_first, by_second), key=len, reverse=True)
                rows = [{**r, "seconds": r["seconds"] or (other[i]["seconds"] if i < len(other) else None)}
                        for i, r in enumerate(longer)]
                at = t3
            elif not second:
                rows, at = [{**r, "seconds": None} for r in first], t1
        logger.info("[GatherAdapter] March list: %s", [(march_kind(r), r["seconds"], r["text"]) for r in rows])
        return rows, at

    def _wait_for_arrivals(self, dispatched: list) -> None:
        """Wait for the fleets just sent that reach their mine within 3 minutes of setting out.

        The march time comes from the formation screen: a fleet with a longer way is not waited for.
        Only when it was not readable there, the march list is watched instead (it also fills in the trip).
        """
        from gather_wake import ARRIVAL_WAIT_S, TRAVELLING, arrival_pause, march_kind

        deadline = time.monotonic() + ARRIVAL_WAIT_S
        unread = [f for f in dispatched if not f.get("travel_read")]
        near = [f for f in dispatched if f.get("travel_read") and f["travel_time"] <= ARRIVAL_WAIT_S]
        if near:
            pause = min(max(f["dispatch_timestamp"] + f["travel_time"] for f in near) + 5.0 - time.time(), ARRIVAL_WAIT_S)
            if pause > 0 and not unread:
                logger.info("[GatherAdapter] Waiting %.0fs for %d fleet(s) to reach the mine; march times %s s.",
                            pause, len(near), [f["travel_time"] for f in dispatched])
                self._pause(pause)
        elif not unread:
            logger.info("[GatherAdapter] All mines are more than 3 minutes away (march times %s s): no waiting.",
                        [f["travel_time"] for f in dispatched])
        first_look = True
        while unread and not self._stop_requested():
            rows, at = self._read_march_rows_now()
            left = deadline - time.monotonic()
            if not rows:
                # List not readable on this layout: go by the travel times of the formation screen.
                arrival = max(f.get("dispatch_timestamp", at) + f.get("travel_time", 60) for f in dispatched) + 5.0
                self._pause(max(0.0, min(arrival - time.time(), left)))
                break
            if first_look:
                first_look = False
                on_road = [r["seconds"] for r in rows if march_kind(r) == TRAVELLING and r.get("seconds")]
                for f in unread:
                    f["travel_time"] = int(max(on_road, default=f.get("travel_time", 60)))
            pause = arrival_pause(rows, left)
            if pause is None:
                break
            logger.info("[GatherAdapter] Waiting %.0fs for a fleet to reach its mine (%.0fs of the wait left).",
                        pause, left)
            self._pause(pause)

    def _gather_return_plan(self, dispatched: list, fleet_count: int, active: int, estimated_s: Optional[int],
                            existing_due: Optional[float], known_fleets: Optional[list],
                            refill_retries: int) -> Dict[str, Any]:
        """When to run again: the first fleet that is home, or a new try to fill an empty slot."""
        from gather_wake import (HOME_BUFFER_S, OTHER, REFILL_RETRY_MAX, REFILL_RETRY_S, UNREAD_GATHER_S,
                                 fleets_seen, march_kind, merge_wakes, return_times, trips_of)

        if dispatched and not estimated_s:
            self._wait_for_arrivals(dispatched)
        rows, at = self._read_confirmed_march_rows()
        if len(rows) > 2:
            self._fold_march_list()
        known = list(known_fleets or []) + [
            {"travel": f.get("travel_time"), "arrive_at": f.get("dispatch_timestamp", at) + f.get("travel_time", 60),
             "ends_at": None} for f in dispatched]
        fleets = [r for r in rows if march_kind(r) != OTHER]
        if fleets:
            trips = trips_of(fleets, at, known)
            times = return_times(fleets, at, estimated_s, trips)
            known = fleets_seen(fleets, at, trips)
            out = len(fleets)
            logger.info("[GatherAdapter] One-way march times: %s s.", trips)
        else:
            out = active + len(dispatched)
            times = [float(existing_due)] if existing_due else []
            left = None if estimated_s or not (dispatched or out > 0 and not times) else self._read_legacy_gather_seconds()
            now = time.time()
            for f in dispatched:
                trip = f.get("travel_time", 60)
                times.append(now + left + trip + HOME_BUFFER_S if left else
                             f.get("dispatch_timestamp", at) + 2 * trip + (estimated_s or UNREAD_GATHER_S) + HOME_BUFFER_S)
            if out > 0 and not times:
                times.append(now + (left or estimated_s or UNREAD_GATHER_S) + HOME_BUFFER_S)

        missing = max(0, fleet_count - out)
        refill = missing > 0 and refill_retries < REFILL_RETRY_MAX
        if refill:
            times.append(time.time() + REFILL_RETRY_S)
        wake = merge_wakes(times)
        logger.info("[GatherAdapter] %d of %d gather fleet(s) out, home in %s min%s -> next run in %s min.",
                    out, fleet_count, [round((t - time.time()) / 60) for t in sorted(times)],
                    f" (incl. refill try {refill_retries + 1}/{REFILL_RETRY_MAX})" if refill else "",
                    round((wake - time.time()) / 60) if wake else None)
        return {"next_wake_at": wake, "fleets_out": out, "refill_retry": refill, "fleets": known}

    def _read_legacy_gather_seconds(self) -> Optional[int]:
        """Gather countdown through the older template path (layouts without readable march bars)."""
        from gather_scheduler import read_march_queue_gather_time
        try:
            return read_march_queue_gather_time(
                self.device_adapter.capture_game_area(), default_fallback_seconds=None)
        except InterruptedError:
            raise
        except Exception as e:
            logger.warning("[GatherAdapter] Gather timer read failed: %s", e)
            return None

    def _fold_march_list(self) -> None:
        """Close the march list again when a reading left it open."""
        from fleet_tracker import FleetTracker
        try:
            screen = self.device_adapter.capture_game_area()
            toggle = FleetTracker().find_list_toggle(screen, expanded=True)
            if toggle is not None and hasattr(self.device_adapter, "click"):
                self.device_adapter.click(*toggle)
                time.sleep(0.8)
        except InterruptedError:
            raise
        except Exception as e:
            logger.warning("[GatherAdapter] March list could not be closed: %s", e)

    def _read_all_march_rows(self, screenshot, keep_open: bool = False) -> list:
        """Every march bar; a list folded under "X Nhiều hơn" is opened and closed again.

        keep_open: several readings follow, the caller closes it with _fold_march_list().
        """
        from fleet_tracker import FleetTracker, read_march_rows

        rows = read_march_rows(screenshot)
        tracker = FleetTracker()
        toggle = tracker.find_list_toggle(screenshot, expanded=False) if len(rows) == 2 else None
        if toggle is not None and hasattr(self.device_adapter, "click"):
            logger.info("[GatherAdapter] Expanding march list at %s to read hidden marches", toggle)
            self.device_adapter.click(*toggle)
            time.sleep(1.2)
            expanded = self.device_adapter.capture_game_area()
            rows2 = read_march_rows(expanded) if expanded is not None else []
            if len(rows2) > len(rows):
                rows = rows2
                if keep_open:
                    return rows
            collapse = tracker.find_list_toggle(expanded, expanded=True) if expanded is not None else None
            if collapse is not None:
                self.device_adapter.click(*collapse)
                time.sleep(0.8)
            else:
                logger.warning("[GatherAdapter] March list collapse control not found; list left as is")
        return rows

    def _plan_gather_shares(self, monster_plan_size, active: int, fleet_count: int, screenshot):
        """Share plan when fleets of the monster task are still out, else None."""
        if not monster_plan_size or active <= 0:
            return None
        from gather_share import GatherSharePlan, is_gather_row
        try:
            rows = self._read_all_march_rows(screenshot)
        except InterruptedError:
            raise
        except Exception as e:
            logger.warning("[GatherAdapter] March list unreadable, no share plan: %s", e)
            return None
        gathering = sum(1 for r in rows if is_gather_row(r))
        pending = min(int(monster_plan_size), max(0, active - gathering))
        slots = fleet_count - (active - pending)
        logger.info("[GatherAdapter] Monster fleets still out: %d of %d; gather fleets to send: %d (march list %s)",
                    pending, monster_plan_size, slots, [r["text"] for r in rows])
        if pending <= 0 or slots <= 0:
            return None
        return GatherSharePlan(monster_plan_size, pending, slots, fleet_count - active)

    def _wait_for_monster_fleet(self, plan, on_map: int, tracker, state_check, deadline: float) -> int:
        """Wait until the next gather fleet can get its full share. Returns marches on the map."""
        while plan.must_wait():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                logger.info("[GatherAdapter] Monster fleet not home in time; splitting the troops at home.")
                plan.gave_up = True
                break
            logger.info("[GatherAdapter] Waiting for a monster fleet to come home (%d out, max %.0fs more).",
                        plan.pending, remaining)
            returned, now = tracker.wait_for_fleet_return(
                self.device_adapter, initial_count=on_map, timeout=remaining, poll_interval=3.0,
                cancel_check=lambda: self._stop_event.is_set() or self._cancel_event.is_set(),
                world_map_check=state_check,
            )
            check = getattr(self.device_adapter, "check_cancelled", None)
            if callable(check):
                check()  # raises when the user pressed Stop
            if self._stop_event.is_set() or self._cancel_event.is_set():
                raise InterruptedError("Gather stopped while waiting for monster fleets.")
            if returned:
                plan.fleets_home(on_map - now)
                on_map = now
        return on_map

    def _run_gather_task(self, cfg: Dict[str, Any]) -> TaskExecutionResult:
        """Run GatherTask with unified fleet limit, proactive FleetTracker check, and dynamic wake extraction."""
        from gather_task import GatherTask, GatherConfig, GatherResult, GameState
        from fleet_tracker import FleetTracker, count_when_visible
        from gather_scheduler import parse_time_to_seconds

        GATHER_RESOURCE_MAP = {
            "food": "farmstead",
            "oil": "oil_field",
            "iron": "steel_mill",
            "mineral": "mineral_mine",
        }
        random_resource = cfg.get("random_resource")
        if isinstance(random_resource, str):
            random_resource = random_resource.strip().lower() in ("true", "1", "yes")
        random_resource = bool(random_resource)
        raw_res_type = str(cfg.get("resource_type") or "food")
        mapped_res_type = GATHER_RESOURCE_MAP.get(raw_res_type, raw_res_type)

        raw_fc = cfg.get("fleet_count")
        # Farm, 2027-01-02: 3 fleets set, 1 vehicle in the city: it left with 33% of the troops and the bot
        # came back after 30 minutes to fill two places that do not exist.
        fleet_count = self._fleets_of_city(int(raw_fc) if raw_fc is not None else 2, cfg.get("_vehicles"))
        max_level = int(cfg.get("max_level", 6)) if cfg.get("max_level") is not None else 6
        target_max_lvl = max(1, min(6, max_level))

        logger.info(
            "[GatherAdapter] Initializing GatherTask: resource_type='%s' (mapped='%s'), max_level=%d, fleet_count=%d, estimated_time='%s'",
            "random" if random_resource else raw_res_type, "random" if random_resource else mapped_res_type, target_max_lvl, fleet_count, cfg.get("estimated_gather_time", "")
        )

        raw_estimated = cfg.get("estimated_gather_time") or cfg.get("estimated_harvest_time") or ""
        parsed_estimated_sec = None
        if isinstance(raw_estimated, (int, float)):
            parsed_estimated_sec = int(raw_estimated) if raw_estimated > 0 else None
        elif raw_estimated:
            parsed_estimated_sec = parse_time_to_seconds(str(raw_estimated).strip())

        existing_due = cfg.get("_existing_gather_due_at")
        has_valid_existing = (
            isinstance(existing_due, (int, float))
            and not isinstance(existing_due, bool)
            and float(existing_due) > (time.time() + 60.0)
        )
        plan_args = {
            "fleet_count": fleet_count,
            "estimated_s": parsed_estimated_sec if parsed_estimated_sec and parsed_estimated_sec > 0 else None,
            "existing_due": float(existing_due) if has_valid_existing else None,
            "known_fleets": cfg.get("_gather_fleets"),
            "refill_retries": int(cfg.get("_refill_retries") or 0),
        }

        # Build the task before probing so its state detector/recovery owns the
        # MAIN_CITY -> WORLD_MAP_READY transition. FleetTracker is valid only on map.
        g_cfg = GatherConfig(
            resource_type=mapped_res_type,
            max_scan_passes=int(cfg.get("max_scan_passes", 2)),
            min_level=int(cfg.get("min_level", 1)),
            max_level=target_max_lvl,
            fleet_count=fleet_count,
            max_dispatches=fleet_count,
            poll_interval=float(cfg.get("poll_interval", 0.5)),
            transition_timeout=float(cfg.get("transition_timeout", 10.0)),
            screenshot_dir=cfg.get("screenshot_dir"),
            use_preset=bool(cfg.get("use_preset", True)),
            override_preset=bool(cfg.get("override_preset", True)),
            estimated_gather_time=str(raw_estimated) if raw_estimated else "",
            random_resource=random_resource,
            city_level=cfg.get("city_level"),
        )
        if random_resource:
            mapped_res_type = "random"           # replaced by the types really sent after the run
        self._task_instance = GatherTask(self.device_adapter, g_cfg)

        # Proactive active fleet check via FleetTracker. Never interpret a Main
        # City/unknown frame (or a failed tracker probe) as zero active fleets.
        tracker = FleetTracker()
        active_fleets: Optional[int] = None
        sc_probe = None
        try:
            sc_probe = self.device_adapter.capture_game_area()
            probe_state = (
                self._task_instance._detect_state(sc_probe)
                if sc_probe is not None and getattr(sc_probe, "size", 0) > 0
                else GameState.UNKNOWN
            )
            if probe_state == GameState.MAIN_CITY:
                map_ready, _ = self._task_instance._ensure_world_map()
                if map_ready:
                    sc_probe = self.device_adapter.capture_game_area()
                    probe_state = self._task_instance._detect_state(sc_probe)
            if probe_state == GameState.WORLD_MAP_READY:
                counted, sc_probe = count_when_visible(
                    tracker, self.device_adapter.capture_game_area, first=sc_probe,
                    check=lambda sc: not self._stop_event.is_set() and not self._cancel_event.is_set()
                    and self._task_instance._detect_state(sc) == GameState.WORLD_MAP_READY,
                    adapter=self.device_adapter)
                active_fleets = int(counted) if counted is not None else None
        except Exception as e:
            logger.warning("[GatherAdapter] Fleet probe failed closed: %s", e)

        if active_fleets is None:
            logger.warning(
                "[GatherAdapter] Active fleet state is UNKNOWN because WORLD_MAP_READY "
                "was not confirmed; Gather dispatch is blocked."
            )
            return TaskExecutionResult(
                task_key=self.canonical_key,
                success=False,
                status="FAILED",
                result_type=GatherResult.UNKNOWN_STATE.value,
                summary="Gather fleet capacity is unknown; WORLD_MAP_READY was not confirmed.",
                elapsed_seconds=time.time() - self._start_time,
                next_wake_at=float(existing_due) if has_valid_existing else None,
                telemetry={
                    "active_fleets": None,
                    "fleet_count": fleet_count,
                    "fleet_probe_state": "UNKNOWN",
                    "resource_type": mapped_res_type,
                },
            )

        # Unified Fleet Limit for Gather:
        # Strictly never use max(1, available_slots) to force dispatches when slots are 0 or negative.
        available_dispatches = max(0, fleet_count - active_fleets)
        share_plan = self._plan_gather_shares(cfg.get("_monster_plan_size"), active_fleets, fleet_count, sc_probe)
        logger.info("[GatherAdapter] Fleet probe at start: %d march(es) on map, fleet_count=%d -> %d free.",
                    active_fleets, fleet_count, available_dispatches)
        if active_fleets > 0:
            try:  # Diagnostics: which marches (gather/monster) were out at gather start.
                from aoz_desktop.core.debug_frames import save_debug_frame
                save_debug_frame(sc_probe, "", self.canonical_key, f"start_marches{active_fleets}")
            except Exception:
                pass
        if share_plan is None and (available_dispatches <= 0 or active_fleets >= fleet_count):
            logger.info(
                "GatherTask: All %d fleets already active on map (%d detected). Handing off to dynamic schedule.",
                fleet_count, active_fleets
            )
            plan = self._gather_return_plan([], active=active_fleets, **plan_args)

            return TaskExecutionResult(
                task_key=self.canonical_key,
                success=True,
                status="COMPLETED",
                result_type="QUEUE_FULL",
                summary=f"Gather queue full ({active_fleets}/{fleet_count} active fleets on map). Next wake scheduled.",
                elapsed_seconds=time.time() - self._start_time,
                next_wake_at=plan["next_wake_at"],
                telemetry={
                    "fleets_out": plan["fleets_out"],
                    "refill_retry": plan["refill_retry"],
                    "fleets": plan["fleets"],
                    "active_fleets": active_fleets,
                    "fleet_count": fleet_count,
                    "resource_type": mapped_res_type,
                    "estimated_gather_time": raw_estimated,
                    "parsed_estimated_seconds": parsed_estimated_sec,
                },
            )

        gather_max_disp = share_plan.slots if share_plan is not None else available_dispatches
        g_cfg.max_dispatches = gather_max_disp
        self._task_instance.active_fleets_at_start = active_fleets

        # Real-time World Map active fleet check before each scan pass:
        # Enforces concurrent fleet limit on map (never dispatch beyond fleet_count).
        original_run_scan_pass = self._task_instance._run_single_scan_pass
        tracker_runtime = FleetTracker()

        def custom_run_single_scan_pass():
            try:
                sc_map = self._task_instance._capture_screenshot()
                if sc_map is not None and getattr(sc_map, "size", 0) > 0:
                    st_map = self._task_instance._detect_state(sc_map)
                    if st_map == GameState.WORLD_MAP_READY:
                        live_active, _ = count_when_visible(
                            tracker_runtime, self._task_instance._capture_screenshot, first=sc_map,
                            check=lambda sc: not self._stop_event.is_set() and not self._cancel_event.is_set()
                            and self._task_instance._detect_state(sc) == GameState.WORLD_MAP_READY,
                            adapter=self.device_adapter)
                        if live_active is None:
                            logger.warning("[GatherAdapter] March list stayed covered; no fleet is sent.")
                            return False, GatherResult.UNKNOWN_STATE
                        logger.info(
                            "[GatherAdapter] Real-time active fleets on WORLD_MAP_READY: %d/%d",
                            live_active, fleet_count
                        )
                        if live_active >= fleet_count:
                            logger.info(
                                "[GatherAdapter] Concurrent fleet limit (%d) reached on map. Exiting with QUEUE_FULL.",
                                fleet_count
                            )
                            return False, GatherResult.QUEUE_FULL
            except Exception as e:
                logger.warning("[GatherAdapter] Real-time fleet probe failed closed: %s", e)
                return False, GatherResult.UNKNOWN_STATE

            return original_run_scan_pass()

        self._task_instance._run_single_scan_pass = custom_run_single_scan_pass

        if share_plan is not None:
            from gather_share import MONSTER_WAIT_CEILING_S
            wait_deadline = time.monotonic() + MONSTER_WAIT_CEILING_S
            original_open_search = self._task_instance._open_resource_search

            def custom_open_resource_search():
                # Still on the World Map here: the march bars are readable.
                nonlocal active_fleets
                sent = self._task_instance.successful_dispatches
                while share_plan.sent < sent:
                    share_plan.fleet_sent()
                on_map = self._wait_for_monster_fleet(
                    share_plan, active_fleets + sent, tracker_runtime,
                    lambda sc: self._task_instance._detect_state(sc) == GameState.WORLD_MAP_READY,
                    wait_deadline)
                active_fleets = on_map - sent
                if share_plan.free <= 0:
                    self._share_queue_full = True
                    return False, GameState.WORLD_MAP_READY
                return original_open_search()

            self._share_queue_full = False
            self._task_instance._open_resource_search = custom_open_resource_search

        # Real-time Formation screen ratio adjustment and pre-Set Out limit check:
        original_click_set_out = self._task_instance._click_set_out

        def custom_click_set_out(screenshot):
            current_dispatches = getattr(self._task_instance, "successful_dispatches", 0)
            fc = getattr(self._task_instance.config, "fleet_count", None) or fleet_count

            # Slot check before Set Out: Do not exceed configured concurrent fleet limit
            if active_fleets + current_dispatches >= fc:
                logger.warning(
                    "[GatherAdapter] Pre-Set Out check: active fleets (%d) + session dispatches (%d) >= limit (%d). Aborting Set Out.",
                    active_fleets, current_dispatches, fc
                )
                self._task_instance.last_set_out_abort_result = GatherResult.QUEUE_FULL
                self._task_instance._press_esc()
                return False

            if share_plan is not None:
                from formation_ratio import apply_formation_ratio
                percent = share_plan.percent() if getattr(self._task_instance.config, "use_preset", True) else 100
                logger.info("[GatherAdapter] Gather fleet %d/%d: %d%% of the troops in the city (%d monster fleet(s) out).",
                            current_dispatches + 1, share_plan.slots, percent, share_plan.pending)
                if percent < 100 and not apply_formation_ratio(self.device_adapter, percent):
                    logger.warning("[GatherAdapter] Formation ratio failed; Set Out aborted.")
                    return False
                # "Final fleet" = set out with the formation as it is, no preset.
                self._task_instance.successful_dispatches = max(current_dispatches, fc - 1)
                try:
                    return original_click_set_out(screenshot)
                finally:
                    self._task_instance.successful_dispatches = current_dispatches

            effective_fleet_index = active_fleets + current_dispatches + 1
            is_last_fleet = (effective_fleet_index >= fc) or (current_dispatches + 1 >= gather_max_disp)

            # Native FLOW for final fleet:
            # When this is the final fleet, ensure GatherTask natively evaluates is_last_fleet=True
            # so it clicks Set Out directly with 100% remaining troops without selecting Preset 1 (33%)
            # and without calling apply_formation_ratio(100) or any artificial IME typing.
            if is_last_fleet and fc > 1 and getattr(self._task_instance.config, "use_preset", True):
                logger.info(
                    "[GatherAdapter] Final fleet (effective #%d, session %d/%d, limit %d): using 100%% remaining troops directly (native FLOW)",
                    effective_fleet_index, current_dispatches + 1, gather_max_disp, fc
                )
                self._task_instance.successful_dispatches = fc - 1

            try:
                res_set_out = original_click_set_out(screenshot)
            finally:
                # Always restore exact session dispatch counter
                self._task_instance.successful_dispatches = current_dispatches

            return res_set_out

        self._task_instance._click_set_out = custom_click_set_out

        raw_res = self._task_instance.run()
        if share_plan is not None and self._share_queue_full:
            raw_res = GatherResult.QUEUE_FULL
        elapsed = time.time() - self._start_time

        # Extract dispatched fleets and compute dynamic schedule
        raw_dispatched = getattr(self._task_instance, "dispatched_fleets", None)
        dispatched_fleets = []
        if isinstance(raw_dispatched, list):
            dispatched_fleets = [f for f in raw_dispatched if isinstance(f, dict)]

        success = raw_res in (GatherResult.QUEUE_FULL, GatherResult.TEST_LIMIT_REACHED)
        if not dispatched_fleets and success:
            last_t = getattr(self._task_instance, "last_travel_time_seconds", None)
            if isinstance(last_t, (int, float)) and last_t > 0:
                dispatched_fleets = [{
                    "fleet_index": 1,
                    "travel_time": int(last_t),
                    "dispatch_timestamp": self._start_time,
                }]

        gather_mode = ("MODE_A_ESTIMATED" if plan_args["estimated_s"] else "MODE_B_REALTIME") if dispatched_fleets else None
        plan = self._gather_return_plan(dispatched_fleets, active=active_fleets, **plan_args)
        if self._stop_requested():
            return TaskExecutionResult(
                task_key=self.canonical_key,
                success=False,
                status="CANCELLED",
                result_type="CANCELLED",
                summary="GatherTask stopped while reading the fleets' gather times.",
                elapsed_seconds=time.time() - self._start_time,
            )

        res_str = raw_res.value if hasattr(raw_res, "value") else str(raw_res)
        sent_note = ""
        locked_choice = getattr(self._task_instance, "locked_choice", None)
        if isinstance(locked_choice, str):       # chosen type still locked: the open types were gathered instead
            from gather_task import RESOURCE_CITY_LEVEL, RESOURCE_NAMES_VI
            random_resource = True
            sent_note = (f"; {RESOURCE_NAMES_VI.get(locked_choice, locked_choice)} chưa mở khóa (thành phố cần cấp "
                         f"{RESOURCE_CITY_LEVEL.get(locked_choice, '?')}), thu gom loại đã mở")
        if random_resource:
            from gather_task import RESOURCE_NAMES_VI
            sent = [f["resource_type"] for f in dispatched_fleets if f.get("resource_type")]
            mapped_res_type = sent[-1] if sent else "random"
            if sent:
                sent_note += "; ngẫu nhiên đã gửi: " + ", ".join(RESOURCE_NAMES_VI.get(t, t) for t in sent)
            else:
                sent_note += "; tài nguyên ngẫu nhiên, chưa gửi được đội nào"



        return TaskExecutionResult(
            task_key=self.canonical_key,
            success=success,
            status="COMPLETED" if success else "FAILED",
            result_type=res_str,
            summary=f"Gather completed with result: {res_str}{sent_note}",
            elapsed_seconds=elapsed,
            next_wake_at=plan["next_wake_at"],
            telemetry={
                "fleets_out": plan["fleets_out"],
                "refill_retry": plan["refill_retry"],
                "fleets": plan["fleets"],
                "travel_seconds": getattr(self._task_instance, "last_travel_time_seconds", None),
                "resource_type": mapped_res_type,
                "fleet_count": fleet_count,
                "active_fleets_before": active_fleets,
                "dispatched_slots": available_dispatches,
                "gather_mode": gather_mode,
                "dispatched_fleets": dispatched_fleets,
                "estimated_gather_time": raw_estimated,
                "parsed_estimated_seconds": parsed_estimated_sec,
            },
        )

    def _monster_stop_check(self) -> None:
        check = getattr(self.device_adapter, "check_cancelled", None)
        if callable(check):
            check()  # raises when the user pressed Stop
        if self._stop_event.is_set() or self._cancel_event.is_set():
            raise InterruptedError("Monster task stopped by the user.")

    def _run_event_boss(self, hooks, screenshot_dir, label="Mạt thế chủ mẫu", source=("event_boss", "EventBoss")) -> str:
        """The "Mạt thế chủ mẫu" or "Thiết quyền tận thế" event (10 fights, about every 7 days), before other monsters.

        Needs every troop at home, so it runs first. Never fails the Monster task.
        hooks: ledger, on_recall (gather fleets were called home), on_wait(time) (recall skill cools down).
        """
        hooks = hooks or {}
        try:
            ledger = hooks.get("ledger")
            reason = ledger.skip_reason() if ledger is not None else None
            if reason:
                logger.info("[MonsterAdapter] %s skipped: %s", label, reason)
                return f"; {label}: {reason}"
            boss = getattr(importlib.import_module(source[0]), source[1])(
                self.device_adapter, to_map=self._task_instance._ensure_world_map, ledger=ledger, on_recall=hooks.get("on_recall") or (lambda: None),
                screenshot_dir=screenshot_dir,
                should_stop=lambda: self._stop_event.is_set() or self._cancel_event.is_set())
            on_map, _ = self._task_instance._ensure_world_map()
            if not on_map:
                boss.leave()  # an interrupted run may have left the phone on one of its screens
                on_map, _ = self._task_instance._ensure_world_map()
            if not on_map:
                return f"; {label}: không về được bản đồ, sẽ thử lại lần sau"
            result = boss.run()
            self._monster_stop_check()
            if result.retry_at and hooks.get("on_wait"):
                hooks["on_wait"](result.retry_at)
            return f"; {label}: đánh {result.attacks} lượt, {result.summary}"
        except Exception as exc:
            self._monster_stop_check()
            logger.exception("[MonsterAdapter] %s failed; continuing with the other monsters", label)
            return f"; {label} lỗi: {exc}"

    def _fleets_of_city(self, wanted: Optional[int], has: Optional[int] = None) -> Optional[int]:
        """Fleets to share the troops among: the number set by the user, but never more than the city has.

        has: vehicles counted by an earlier task of the same visit; the menu is opened only without it.
        """
        if not wanted or wanted < 2:
            return wanted
        from vehicle_count import ROW, count_vehicles
        name = "GatherAdapter" if self.canonical_key == "gather_task" else "MonsterAdapter"
        try:
            from army_task import ArmyConfig, ArmyTask
            from entry_recovery import EntryRecovery, EntryState
            # ArmyTask does not recognise every World Map (S10+, 2027-01-01), and this task starts there.
            if has is None and EntryRecovery(self.device_adapter).ensure_entry_state(
                    EntryState.MAIN_CITY, max_attempts=3)[0]:
                has = count_vehicles(ArmyTask(self.device_adapter, ArmyConfig()))
        except Exception:
            self._monster_stop_check()
            logger.exception("[%s] The vehicles of the city could not be counted", name)
        self._monster_stop_check()
        self._vehicles = has
        logger.info("[%s] Vehicles in the city: %s, configured: %d.", name,
                    "not read" if has is None else f"{has} or more" if has >= ROW else has, wanted)
        return wanted if has is None or has >= ROW else min(wanted, has)

    def _run_elite_monster(self, ledger, screenshot_dir) -> str:
        """Super monster fights (2 per game day) before the normal ones.

        Never fails the Monster task: on any problem the normal monsters still run
        and the remaining fights are tried again in the next run of the day.
        """
        check_stop = self._monster_stop_check
        try:
            if ledger is not None and ledger.is_done():
                logger.info("[MonsterAdapter] Super monster: already done today, skipped.")
                return "; quái siêu cấp: đã đánh xong hôm nay"
            from elite_monster import EliteMonster
            elite = EliteMonster(
                self.device_adapter, to_map=self._task_instance._ensure_world_map, screenshot_dir=screenshot_dir,
                should_stop=lambda: self._stop_event.is_set() or self._cancel_event.is_set())
            on_map, _ = self._task_instance._ensure_world_map()
            if not on_map:
                elite.leave()  # an interrupted run may have left the phone on one of its screens
                on_map, _ = self._task_instance._ensure_world_map()
            if not on_map:
                return "; quái siêu cấp: không về được bản đồ, sẽ thử lại lần sau"
            result = elite.run()
            if result.done and ledger is not None:
                ledger.mark_done()
            check_stop()
            return f"; quái siêu cấp: đánh {result.fights} trận, {result.summary}"
        except Exception as exc:
            check_stop()
            logger.exception("[MonsterAdapter] Super monster failed; continuing with normal monsters")
            return f"; quái siêu cấp lỗi: {exc}"

    def _run_monster_task(self, cfg: Dict[str, Any]) -> TaskExecutionResult:
        """Run MonsterTask."""
        from monster_task import MonsterTask, MonsterConfig, MonsterResult

        def as_int(name: str, value: Any) -> int:
            if isinstance(value, bool):
                raise ValueError(f"{name} must be an integer")
            if isinstance(value, str) and not value.strip().lstrip("+-").isdigit():
                raise ValueError(f"{name} must be an integer")
            try:
                converted = int(value)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"{name} must be an integer") from exc
            if isinstance(value, float) and (not math.isfinite(value) or value != converted):
                raise ValueError(f"{name} must be an integer")
            return converted

        def as_float(name: str, value: Any) -> float:
            if isinstance(value, bool):
                raise ValueError(f"{name} must be numeric")
            try:
                converted = float(value)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"{name} must be numeric") from exc
            if not math.isfinite(converted):
                raise ValueError(f"{name} must be finite")
            return converted

        def as_bool(name: str, value: Any) -> bool:
            if isinstance(value, bool):
                return value
            if isinstance(value, int) and value in (0, 1):
                return bool(value)
            if isinstance(value, str):
                normalized = value.strip().lower()
                if normalized in ("true", "1", "yes"):
                    return True
                if normalized in ("false", "0", "no"):
                    return False
            raise ValueError(f"{name} must be a boolean")

        try:
            configured_level = as_int("configured_level", cfg.get("configured_level", 8))
            if not 1 <= configured_level <= 35:
                raise ValueError("configured_level must be between 1 and 35")

            march_timeout = as_float("march_timeout", cfg.get("march_timeout", 600.0))
            poll_interval = as_float("poll_interval", cfg.get("poll_interval", 5.0))
            if march_timeout <= 0:
                raise ValueError("march_timeout must be greater than zero")
            if poll_interval <= 0:
                raise ValueError("poll_interval must be greater than zero")

            max_dispatches = as_int("max_dispatches", cfg.get("max_dispatches", 0))
            if max_dispatches < 0:
                raise ValueError("max_dispatches must be zero or greater")

            raw_fleet_count = cfg.get("fleet_count")
            fleet_count = None if raw_fleet_count is None else as_int("fleet_count", raw_fleet_count)
            if fleet_count is not None and not 1 <= fleet_count <= 10:
                raise ValueError("fleet_count must be between 1 and 10")

            screenshot_dir = cfg.get("screenshot_dir")
            if screenshot_dir is not None and not isinstance(screenshot_dir, str):
                raise ValueError("screenshot_dir must be a string or null")

            max_minutes = as_int("max_minutes", cfg.get("max_minutes", 0) or 0)
            if max_minutes < 0:
                raise ValueError("max_minutes must be zero or greater")

            m_cfg = MonsterConfig(
                configured_level=configured_level,
                screenshot_dir=screenshot_dir,
                search_only=as_bool("search_only", cfg.get("search_only", False)),
                march_timeout=march_timeout,
                poll_interval=poll_interval,
                max_dispatches=max_dispatches,
                fleet_count=fleet_count,
                use_preset=as_bool("use_preset", cfg.get("use_preset", True)),
                override_preset=as_bool("override_preset", cfg.get("override_preset", False)),
                max_minutes=max_minutes,
            )
        except ValueError as exc:
            return TaskExecutionResult(
                task_key=self.canonical_key,
                success=False,
                status="FAILED",
                result_type="INVALID_CONFIG",
                summary=f"Invalid Monster configuration: {exc}",
                elapsed_seconds=time.time() - self._start_time,
                error_code="ERR-INVALID-CONFIG",
            )
        try:
            elite_enabled = as_bool("enable_elite_monster", cfg.get("enable_elite_monster", False))
        except ValueError:
            elite_enabled = False
        try:
            event_enabled = as_bool("enable_event_boss", cfg.get("enable_event_boss", False))
        except ValueError:
            event_enabled = False
        try:
            fist_enabled = as_bool("enable_iron_fist", cfg.get("enable_iron_fist", False))
        except ValueError:
            fist_enabled = False
        m_cfg.wait_home_at_end = bool(cfg.get("_wait_home_at_end", True))
        try:
            m_cfg.auto_level = as_bool("auto_level", cfg.get("auto_level", False)) and not m_cfg.search_only
        except ValueError:
            m_cfg.auto_level = False
        if m_cfg.auto_level:
            m_cfg.ledger = cfg.get("_monster_ledger")
            m_cfg.fleet_count = fleet_count = fleet_count or 1
            m_cfg.max_dispatches = 0    # the field is hidden then: a number saved earlier must not limit the run
        self._task_instance = MonsterTask(self.device_adapter, m_cfg)
        self._task_instance.run_while_waiting = cfg.get("_run_while_waiting")
        event_note = self._run_event_boss(cfg.get("_event_boss"), screenshot_dir) if event_enabled else ""
        fist_note = self._run_event_boss(cfg.get("_iron_fist"), screenshot_dir, "Thiết quyền tận thế",
                                         ("iron_fist", "IronFist")) if fist_enabled else ""
        elite_note = self._run_elite_monster(cfg.get("_elite_ledger"), screenshot_dir) if elite_enabled else ""
        if not m_cfg.search_only:
            m_cfg.fleet_count = fleet_count = self._fleets_of_city(fleet_count)
        loop_result = None
        if m_cfg.auto_level or (cfg.get("_max_dispatches_explicit", False) and max_dispatches == 0):
            loop_result = self._task_instance.run_loop(max_dispatches=None)
            raw_res = loop_result.terminal_reason
        else:
            raw_res = self._task_instance.run()
        elapsed = time.time() - self._start_time

        success = raw_res in (
            MonsterResult.SUCCESS,
            MonsterResult.FOUND,
            MonsterResult.QUEUE_FULL,
            MonsterResult.OUT_OF_MOBILITY,
            MonsterResult.TIME_LIMIT,
        )
        res_str = raw_res.value if hasattr(raw_res, "value") else str(raw_res)
        telemetry: Dict[str, Any] = {}
        summary = f"Monster attack result: {res_str}"
        if loop_result is not None:
            start_active = getattr(loop_result, "start_active_fleets", None)
            telemetry = {
                "dispatched_fleets": loop_result.total_dispatches,
                "fleet_count": fleet_count,
                "stop_reason": res_str,
                "start_active_fleets": start_active,
                "plan_size": getattr(self._task_instance, "_dispatch_plan_size", None),
            }
            summary += (f" (dispatched={loop_result.total_dispatches}, "
                        f"marches_on_map_at_start={start_active})")
            if raw_res == MonsterResult.TIME_LIMIT:
                summary += f"; đủ {max_minutes} phút đánh quái, thể lực còn lại để lượt sau"
            logger.info("[MonsterAdapter] %s", summary)
        if getattr(self, "_vehicles", None) is not None:
            telemetry["vehicles"] = self._vehicles       # the gather run of this visit shares by it too
        if m_cfg.auto_level and m_cfg.ledger is not None:
            summary += f"; {m_cfg.ledger.describe() or 'chưa chọn được cấp quái'}"
        summary += event_note + fist_note + elite_note

        return TaskExecutionResult(
            task_key=self.canonical_key,
            success=success,
            status="COMPLETED" if success else "FAILED",
            result_type=res_str,
            summary=summary,
            elapsed_seconds=elapsed,
            telemetry=telemetry,
        )

    def _run_read_email_task(self, cfg: Dict[str, Any]) -> TaskExecutionResult:
        """Run ReadEmailTask."""
        from read_email_task import ReadEmailTask, ReadEmailConfig, ReadEmailResult

        email_kwargs: Dict[str, Any] = {
            "transition_timeout": float(cfg.get("transition_timeout", 10.0)),
        }
        if cfg.get("poll_interval") is not None:
            email_kwargs["poll_interval"] = float(cfg["poll_interval"])
        if "screenshot_dir" in cfg:
            email_kwargs["screenshot_dir"] = cfg["screenshot_dir"]
        if cfg.get("green_check_threshold") is not None:
            email_kwargs["green_check_threshold"] = float(cfg["green_check_threshold"])
        e_cfg = ReadEmailConfig(**email_kwargs)
        self._task_instance = ReadEmailTask(self.device_adapter, e_cfg)
        raw_res = self._task_instance.run()
        elapsed = time.time() - self._start_time

        last_res_attr = getattr(self._task_instance, "last_result", None)
        task_result = last_res_attr() if callable(last_res_attr) else last_res_attr
        if task_result is None:
            task_result = raw_res
        error_code = getattr(task_result, "error_code", None) if task_result else None

        success = raw_res in (
            ReadEmailResult.CONGRATULATIONS_REWARD_REACHED,
            ReadEmailResult.NO_UNREAD_MAIL,
            ReadEmailResult.NO_REWARD_MAIL,
        )
        res_str = raw_res.value if hasattr(raw_res, "value") else str(raw_res)
        if raw_res == ReadEmailResult.CONGRATULATIONS_REWARD_REACHED:
            outcome_class = "ACTION_COMPLETED"
        elif raw_res in (ReadEmailResult.NO_UNREAD_MAIL, ReadEmailResult.NO_REWARD_MAIL):
            outcome_class = "EXPECTED_NO_ACTION"
        else:
            outcome_class = "FAILED"

        return TaskExecutionResult(
            task_key=self.canonical_key,
            success=success,
            status="COMPLETED" if success else "FAILED",
            result_type=res_str,
            summary=f"Email read result: {res_str}",
            elapsed_seconds=elapsed,
            telemetry={"outcome_class": outcome_class},
            error_code=error_code,
        )

    def _go_to_map(self) -> bool:
        """World map, closing an advert that popped up on the way."""
        from monster_task import MonsterConfig, MonsterTask
        return bool(MonsterTask(self.device_adapter, MonsterConfig())._ensure_world_map()[0])

    def _troops_home_hook(self, cfg: Dict[str, Any], ledger, should_stop):
        """Calls the gather fleets home for the ruins. None: Gather does not follow, or already used today."""
        on_recall = cfg.get("_on_recall")
        if on_recall is None or ledger is None or ledger.recalled_today():
            return None

        def recalled():
            ledger.note_recall()
            on_recall()

        def call_home():
            from troop_recall import TroopRecall
            if self._go_to_map():
                return TroopRecall(self.device_adapter, on_recall=recalled, to_map=self._go_to_map,
                                   should_stop=should_stop).call_home()
        return call_home

    def _fight_challenge(self, first: Dict[str, Any], should_stop) -> str:
        """The 7-day challenge fights at the start of a run. first: ProfileRunner._challenge_first."""
        from seven_day_plan_task import SevenDayPlanConfig, SevenDayPlanTask
        task = SevenDayPlanTask(self.device_adapter, SevenDayPlanConfig(
            challenge_ledger=first["challenge_ledger"], fight_first=True,
            call_home=self._troops_home_hook(first, first["_ruins_ledger"], should_stop)))
        before, self._task_instance = self._task_instance, task      # Stop reaches the running fight
        try:
            if should_stop():
                return ""
            task.run()
            return task.last_result().summary
        finally:
            self._task_instance = before

    def _run_challenge_first(self, cfg: Dict[str, Any]) -> TaskExecutionResult:
        """The fights alone, before every step of the script. Never a failed step."""
        try:
            summary = self._fight_challenge(cfg["_challenge_first"],
                                            lambda: self._stop_event.is_set() or self._cancel_event.is_set())
        except Exception as exc:
            logger.exception("[SevenDayAdapter] Challenge fights failed; continuing")
            summary = f"Khiêu chiến 7 ngày lỗi: {exc}"
        self._monster_stop_check()
        return TaskExecutionResult(
            task_key=self.canonical_key, success=True, status="COMPLETED", result_type="CHALLENGE_FIRST",
            summary=summary, elapsed_seconds=time.time() - self._start_time)

    def _go_to_port(self) -> bool:
        """Put the city camera at its start position, where the port (Cảng mậu dịch) is in view."""
        from building_upgrade_task import BuildingUpgradeTask
        return bool(BuildingUpgradeTask(adapter=self.device_adapter).reset_to_main_zone())

    def _move_camera(self, *swipes) -> bool:
        """City camera to its start position, then the given (direction, distance) swipes."""
        from building_upgrade_task import BuildingUpgradeTask, ZoneSwipeStep
        task = BuildingUpgradeTask(adapter=self.device_adapter)
        if not task.reset_to_main_zone():
            return False
        task.navigator.verify_swipes = True
        for step, (direction, distance) in enumerate(swipes, 1):
            task.navigator.execute_swipe_step(ZoneSwipeStep(step, direction, distance))
        return True

    def _go_to_gate(self) -> bool:
        """The troop gate (Quản lý bộ đội), left end of the wall."""
        return self._move_camera(("UP", 250), ("RIGHT", 80))

    def _go_to_garage(self) -> bool:
        """The garage (Xưởng xe), left of the Main Hall and above the troop gate."""
        return self._move_camera(("RIGHT", 200), ("UP", 70))

    def _check_troops(self, ledger) -> bool:
        """Total troops, fleets and fleet capacity, read in the garage. Never raises except for Stop."""
        try:
            from troop_check import TroopCheck
            return TroopCheck(self.device_adapter, ledger, go_to_garage=self._go_to_garage,
                              should_stop=self._stop_requested).run()
        except InterruptedError:
            raise
        except Exception:
            logger.exception("[ArmyAdapter] Troop check failed; the last answer stays")
            ledger.note_failure()
            return False

    def _go_to_science(self) -> bool:
        """The science centre (zone 02)."""
        return self._move_camera(("LEFT", 170), ("DOWN", 50))

    def _go_to_alliance(self) -> bool:
        """The alliance building and the statistics station beside it (first swipe of zone 03)."""
        return self._move_camera(("LEFT", 230))

    def _go_to_distribution(self) -> bool:
        """The distribution centre with the Z coin shop (zone 05)."""
        return self._move_camera(("LEFT", 260), ("LEFT", 90), ("UP", 300))

    def _go_to_command(self) -> bool:
        """The command centre with the officers (zone 01, stopped earlier so it is clear of the event icons)."""
        return self._move_camera(("RIGHT", 150), ("UP", 50))

    def _run_daily_jobs(self, cfg: Dict[str, Any]) -> List[str]:
        """Ruins, black market, soldier promotion, alliance gifts, Z coins, officers, research: the daily quests the bot plays itself, before their rewards are claimed.

        Never fails the quest task: a job that went wrong is reported and the next one still runs.
        """
        def ticked(name: str) -> bool:
            value = cfg.get(name)
            return value.strip().lower() in ("true", "1", "yes") if isinstance(value, str) else bool(value)

        if cfg.get("_skip_jobs"):
            return []                            # already done at the start of this script cycle
        should_stop = lambda: self._stop_event.is_set() or self._cancel_event.is_set()
        notes: List[str] = []

        ledger, ruins_ran = cfg.get("_ruins_ledger"), False
        if ticked("enable_ruins_exploration") and not (ledger and ledger.is_done()):
            ruins_ran = True
            try:
                from ruins_exploration import RuinsExploration
                try:
                    ratio = float(cfg.get("ruins_max_power_ratio", 1.5))
                    ratio = ratio if 0.5 <= ratio <= 5.0 else 1.5
                except (TypeError, ValueError):
                    ratio = 1.5
                result = RuinsExploration(self.device_adapter, ledger, max_power_ratio=ratio,
                                          to_map=self._go_to_map, should_stop=should_stop,
                                          call_home=self._troops_home_hook(cfg, ledger, should_stop)).run()
                notes.append(result.summary)
            except Exception as exc:
                logger.exception("[QuestAdapter] Ruins exploration failed; continuing")
                notes.append(f"Thăm dò phế tích lỗi: {exc}")
            self._monster_stop_check()

        # Every soldier is home now; the promotion below takes some away.
        first = cfg.get("_challenge_first")
        if first:
            try:
                from seven_day_plan_task import worth_a_visit
                if worth_a_visit(first, ruins_ran):
                    notes.append(self._fight_challenge(first, should_stop))
            except Exception as exc:
                logger.exception("[QuestAdapter] Challenge fights failed; continuing")
                notes.append(f"Khiêu chiến 7 ngày lỗi: {exc}")
            self._monster_stop_check()

        ledger = cfg.get("_market_ledger")
        if ticked("enable_black_market") and (ledger is None or ledger.is_due()):
            try:
                from black_market import ITEMS, BlackMarket
                result = BlackMarket(self.device_adapter, ledger,
                                     items=tuple(i for i in ITEMS if ticked(f"market_{i}")),
                                     go_to_port=self._go_to_port, should_stop=should_stop).run()
                notes.append(result.summary)
            except Exception as exc:
                logger.exception("[QuestAdapter] Black market failed; continuing")
                notes.append(f"Chợ đen lỗi: {exc}")
            self._monster_stop_check()

        # After the ruins: soldiers being promoted may be missing from the army.
        ledger = cfg.get("_promotion_ledger")
        if ticked("enable_soldier_promotion") and (ledger is None or ledger.is_due()):
            try:
                from soldier_promotion import SoldierPromotion
                result = SoldierPromotion(self.device_adapter, ledger, go_to_gate=self._go_to_gate,
                                          to_map=self._go_to_map, should_stop=should_stop).run()
                notes.append(result.summary)
            except Exception as exc:
                logger.exception("[QuestAdapter] Soldier promotion failed; continuing")
                notes.append(f"Thăng chức binh sĩ lỗi: {exc}")
            self._monster_stop_check()

        # The alliance gifts may hold Z coins, so they come before the shop.
        for enabled, ledger_key, name, start in (
                ("enable_alliance_gifts", "_alliance_ledger", "Lễ vật liên minh", self._start_alliance_gifts),
                ("enable_z_coin_shop", "_z_coin_ledger", "Giao dịch xu Z", self._start_z_coin_shop),
                ("enable_officer_training", "_officer_ledger", "Bồi dưỡng sĩ quan", self._start_officer_training),
                ("enable_tech_research", "_research_ledger", "Nghiên cứu công nghệ", self._start_tech_research)):
            if not ticked(enabled):
                continue
            ledger = cfg.get(ledger_key)
            try:
                due = ledger is None or (ledger.is_due() if ledger_key == "_alliance_ledger" else ledger.is_due(cfg))
                if due:
                    notes.append(start(cfg, ledger, should_stop).run().summary)
            except ModuleNotFoundError as exc:
                logger.error("[QuestAdapter] %s is not available: %s", name, exc)
            except Exception as exc:
                logger.exception("[QuestAdapter] %s failed; continuing", name)
                notes.append(f"{name} lỗi: {exc}")
            self._monster_stop_check()
        return notes

    def _start_alliance_gifts(self, cfg, ledger, should_stop):
        from alliance_gifts import AllianceGifts
        return AllianceGifts(self.device_adapter, ledger, go_to_alliance=self._go_to_alliance,
                             to_map=self._go_to_map, should_stop=should_stop)

    def _start_z_coin_shop(self, cfg, ledger, should_stop):
        from z_coin_shop import ZCoinShop
        return ZCoinShop(self.device_adapter, cfg, ledger, go_to_start=self._go_to_distribution,
                         to_map=self._go_to_map, should_stop=should_stop)

    def _start_officer_training(self, cfg, ledger, should_stop):
        from officer_training import OfficerTraining
        return OfficerTraining(self.device_adapter, cfg, ledger, go_to_start=self._go_to_command,
                               to_map=self._go_to_map, should_stop=should_stop)

    def _start_tech_research(self, cfg, ledger, should_stop):
        from tech_research import TechResearch
        return TechResearch(self.device_adapter, cfg, ledger, go_to_start=self._go_to_science,
                            to_map=self._go_to_map, should_stop=should_stop)

    def _run_quest_task(self, cfg: Dict[str, Any]) -> TaskExecutionResult:
        """Run QuestTask."""
        from quest_task import QuestTask, QuestConfig, QuestResult

        notes = self._run_daily_jobs(cfg)
        if cfg.get("_jobs_only"):
            return TaskExecutionResult(
                task_key=self.canonical_key, success=True, status="COMPLETED", result_type="DAILY_JOBS",
                summary="Việc hàng ngày: " + ("; ".join(notes) or "không có việc đến hạn"),
                elapsed_seconds=time.time() - self._start_time,
            )

        q_cfg = QuestConfig()
        self._task_instance = QuestTask(self.device_adapter, q_cfg)
        raw_res = self._task_instance.run()
        if isinstance(raw_res, tuple) and len(raw_res) >= 1:
            raw_res = raw_res[0]
        elapsed = time.time() - self._start_time

        success = raw_res in (
            QuestResult.SUCCESS_MAIN_CITY,
            QuestResult.SUCCESS_WORLD_MAP,
            QuestResult.GROWTH_COMPLETE,
            QuestResult.NO_QUEST_REWARD_AVAILABLE,
            QuestResult.DAILY_NO_REWARD,
        )
        res_str = raw_res.value if hasattr(raw_res, "value") else str(raw_res)

        return TaskExecutionResult(
            task_key=self.canonical_key,
            success=success,
            status="COMPLETED" if success else "FAILED",
            result_type=res_str,
            summary="; ".join([f"Quest reward claim result: {res_str}", *notes]),
            elapsed_seconds=elapsed,
        )

    def _run_adr0005_standard_task(self, cfg: Dict[str, Any]) -> TaskExecutionResult:
        """Run fully standardized ADR-0005 task."""
        from aoz_desktop.core.task_registry import TASK_CLASS_MAPPING, ADR0005_CONFIG_MAPPING
        import dataclasses
        import importlib
        import inspect

        mod_name, cls_name = TASK_CLASS_MAPPING[self.canonical_key]
        mod = importlib.import_module(mod_name)
        cls_obj = getattr(mod, cls_name)

        # Build typed ConfigClass instance from UI/script cfg when available
        config_obj = None
        cfg_entry = ADR0005_CONFIG_MAPPING.get(self.canonical_key)
        if cfg_entry:
            cfg_mod_name, cfg_cls_name = cfg_entry
            cfg_mod = mod if cfg_mod_name == mod_name else importlib.import_module(cfg_mod_name)
            cfg_cls = getattr(cfg_mod, cfg_cls_name, None)
        else:
            cfg_cls = getattr(mod, cls_name.replace("Task", "Config"), None)

        if cfg_cls is not None:
            if dataclasses.is_dataclass(cfg_cls):
                valid_fields = {f.name for f in dataclasses.fields(cfg_cls)}
            else:
                sig = inspect.signature(cfg_cls)
                valid_fields = {
                    name
                    for name, param in sig.parameters.items()
                    if name != "self"
                    and param.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
                }
            filtered_cfg = {k: v for k, v in (cfg or {}).items() if k in valid_fields and v is not None}
            config_obj = cfg_cls(**filtered_cfg)

        # Instantiate task with config object, falling back gracefully for non-standard signatures
        if config_obj is not None:
            try:
                self._task_instance = cls_obj(self.device_adapter, config=config_obj)
            except TypeError:
                try:
                    self._task_instance = cls_obj(self.device_adapter, config_obj)
                except TypeError:
                    self._task_instance = cls_obj(self.device_adapter)
        else:
            try:
                self._task_instance = cls_obj(self.device_adapter)
            except Exception:
                self._task_instance = cls_obj(self.device_adapter, **(cfg or {}))

        if self.canonical_key == "army_task" and (cfg or {}).get("_troop_ledger") is not None:
            self._task_instance.troop_ledger = cfg["_troop_ledger"]
            self._task_instance.check_troops = lambda: self._check_troops(cfg["_troop_ledger"])

        raw_res = None
        if hasattr(self._task_instance, "run"):
            raw_res = self._task_instance.run()
        elif hasattr(self._task_instance, "execute_request"):
            raw_res = self._task_instance.execute_request(cfg)

        elapsed = time.time() - self._start_time

        # Extract structured result
        if hasattr(self._task_instance, "last_result"):
            lr = self._task_instance.last_result()
            if lr is not None:
                succ = getattr(lr, "success", True)
                r_type = getattr(lr, "result_type", "SUCCESS")
                if hasattr(r_type, "value"):
                    r_type = r_type.value
                return TaskExecutionResult(
                    task_key=self.canonical_key,
                    success=succ,
                    status="COMPLETED" if succ else "FAILED",
                    result_type=str(r_type),
                    summary=getattr(lr, "summary", f"{self.canonical_key} finished"),
                    elapsed_seconds=elapsed,
                    error_code=getattr(lr, "error_code", None),
                    next_wake_at=getattr(lr, "next_wake_at", None),
                    telemetry=(dict(getattr(lr, "payload", None) or {})
                               if self.canonical_key in ("city_expansion_task", "city_development_task", "building_upgrade_task") else {}),
                )

        success = bool(raw_res)
        return TaskExecutionResult(
            task_key=self.canonical_key,
            success=success,
            status="COMPLETED" if success else "FAILED",
            result_type="COMPLETED" if success else "FAILED",
            summary=f"{self.canonical_key} executed",
            elapsed_seconds=elapsed,
        )
