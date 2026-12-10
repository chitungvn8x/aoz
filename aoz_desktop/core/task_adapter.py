"""
Legacy Task Adapter: Unified ADR-0005 Programmatic Interface Wrapper.
Bridges both modern ADR-0005 tasks and legacy blocking tasks into a uniform contract.
Provides cooperative cancellation, standard status telemetry, structured results,
and dynamic next_wake_at extraction (specifically for GatherTask).
"""

from __future__ import annotations

import math
import time
import threading
import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from aoz_desktop.core.task_registry import TaskRegistry, normalize_task_key

logger = logging.getLogger(__name__)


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

        # 5. ADR-0005 Standard Tasks
        else:
            return self._run_adr0005_standard_task(cfg)

    def _run_gather_task(self, cfg: Dict[str, Any]) -> TaskExecutionResult:
        """Run GatherTask with timing extraction for dynamic wake."""
        import gather_task as gt_mod
        from gather_task import GatherTask, GatherConfig, GatherResult

        g_cfg = GatherConfig(
            resource_type=cfg.get("resource_type", "food"),
            max_scan_passes=cfg.get("max_scan_passes", 2),
            min_level=cfg.get("min_level", 1),
            max_level=cfg.get("max_level", 6),
            fleet_count=cfg.get("fleet_count", 3),
            poll_interval=cfg.get("poll_interval", 0.5),
            transition_timeout=cfg.get("transition_timeout", 10.0),
            screenshot_dir=cfg.get("screenshot_dir", None),
            use_preset=cfg.get("use_preset", True),
            override_preset=cfg.get("override_preset", True),
        )
        self._task_instance = GatherTask(self.device_adapter, g_cfg)
        
        raw_res = self._task_instance.run()
        elapsed = time.time() - self._start_time

        # Extract dynamic next_wake_at
        # Travel time + gather duration
        next_wake_at = None
        travel_sec = getattr(self._task_instance, "last_travel_time_seconds", None)
        if travel_sec and travel_sec > 0:
            # Round-trip + estimated gather duration (e.g. 7200s or parsed queue time)
            gather_duration = 5400.0  # default 1.5h
            next_wake_at = time.time() + (travel_sec * 2) + gather_duration

        success = raw_res in (GatherResult.QUEUE_FULL, GatherResult.TEST_LIMIT_REACHED)
        res_str = raw_res.value if hasattr(raw_res, "value") else str(raw_res)

        return TaskExecutionResult(
            task_key=self.canonical_key,
            success=success,
            status="COMPLETED" if success else "FAILED",
            result_type=res_str,
            summary=f"Gather completed with result: {res_str}",
            elapsed_seconds=elapsed,
            next_wake_at=next_wake_at,
            telemetry={"travel_seconds": travel_sec},
        )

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
        self._task_instance = MonsterTask(self.device_adapter, m_cfg)
        loop_result = None
        if cfg.get("_max_dispatches_explicit", False) and max_dispatches == 0:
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
        )
        res_str = raw_res.value if hasattr(raw_res, "value") else str(raw_res)

        return TaskExecutionResult(
            task_key=self.canonical_key,
            success=success,
            status="COMPLETED" if success else "FAILED",
            result_type=res_str,
            summary=f"Monster attack result: {res_str}",
            elapsed_seconds=elapsed,
            telemetry=(
                {"dispatched_fleets": loop_result.total_dispatches}
                if loop_result is not None
                else {}
            ),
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

    def _run_quest_task(self, cfg: Dict[str, Any]) -> TaskExecutionResult:
        """Run QuestTask."""
        from quest_task import QuestTask, QuestConfig, QuestResult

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
            summary=f"Quest reward claim result: {res_str}",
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
