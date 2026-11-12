"""
Legacy Task Adapter: Unified ADR-0005 Programmatic Interface Wrapper.
Bridges both modern ADR-0005 tasks and legacy blocking tasks into a uniform contract.
Provides cooperative cancellation, standard status telemetry, structured results,
and dynamic next_wake_at extraction (specifically for GatherTask).
"""

from __future__ import annotations

import time
import threading
import logging
import importlib
import dataclasses
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional

from aoz_desktop.core.task_registry import TaskRegistry, normalize_task_key

logger = logging.getLogger(__name__)


GATHER_RESOURCE_MAP: Dict[str, str] = {
    "food": "farmstead",
    "oil": "oil_field",
    "iron": "steel_mill",
    "mineral": "mineral_mine",
    "farmstead": "farmstead",
    "oil_field": "oil_field",
    "steel_mill": "steel_mill",
    "mineral_mine": "mineral_mine",
}

ADR0005_CONFIG_MAPPING: Dict[str, tuple[str, str]] = {
    "city_harvest_task": ("city_harvest_task", "CityHarvestConfig"),
    "alliance_tech_task": ("alliance_tech_task", "AllianceTechConfig"),
    "alliance_help_task": ("alliance_help_task", "AllianceHelpConfig"),
    "daily_login_task": ("daily_login_task", "DailyLoginConfig"),
    "commander_skill_task": ("commander_skill_task", "CommanderSkillConfig"),
    "wounded_healing_task": ("wounded_healing_task", "WoundedHealingConfig"),
    "officer_recruit_task": ("officer_recruit_task", "OfficerRecruitConfig"),
    "bio_exploration_task": ("bio_exploration_task", "BioExplorationConfig"),
}


def _build_dataclass_config(config_cls: Any, cfg: Dict[str, Any]) -> Any:
    """Build a typed config from the fields owned by its dataclass."""
    if not dataclasses.is_dataclass(config_cls):
        return None

    valid_kwargs: Dict[str, Any] = {}
    for item in dataclasses.fields(config_cls):
        if item.name not in cfg:
            continue
        value = cfg[item.name]
        if value is None:
            if item.default is None or "Optional" in str(item.type):
                valid_kwargs[item.name] = None
            continue

        type_name = str(item.type)
        default = item.default if item.default is not dataclasses.MISSING else None
        if item.type is bool or isinstance(default, bool) or type_name in ("bool", "Optional[bool]"):
            value = value.strip().lower() in ("true", "1", "yes") if isinstance(value, str) else bool(value)
        elif item.type is int or (isinstance(default, int) and not isinstance(default, bool)) or type_name in ("int", "Optional[int]"):
            try:
                value = int(value)
            except (TypeError, ValueError):
                pass
        elif item.type is float or isinstance(default, float) or type_name in ("float", "Optional[float]"):
            try:
                value = float(value)
            except (TypeError, ValueError):
                pass
        elif item.type is str or isinstance(default, str) or type_name in ("str", "Optional[str]"):
            value = str(value)
        valid_kwargs[item.name] = value

    return config_cls(**valid_kwargs)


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

    GATHER_RESOURCE_MAP = GATHER_RESOURCE_MAP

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
            merged_config.update(config_dict)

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

        elif self.canonical_key == "army_task":
            return self._run_army_task(cfg)

        # 5. ADR-0005 Standard Tasks
        else:
            return self._run_adr0005_standard_task(cfg)

    def _run_gather_task(self, cfg: Dict[str, Any]) -> TaskExecutionResult:
        """Run GatherTask with timing extraction for dynamic wake."""
        import gather_task as gt_mod
        from gather_task import GatherTask, GatherConfig, GatherResult

        raw_resource = cfg.get("resource_type", "food")
        resource_type = GATHER_RESOURCE_MAP.get(
            str(raw_resource).lower(), str(raw_resource).lower()
        )
        fleet_count = cfg.get("fleet_count", 3)
        g_cfg = GatherConfig(
            resource_type=resource_type,
            max_scan_passes=cfg.get("max_scan_passes", 2),
            min_level=cfg.get("min_level", 1),
            max_level=cfg.get("max_level", 6),
            fleet_count=fleet_count,
            max_dispatches=(fleet_count if fleet_count is not None else cfg.get("max_dispatches", 0)),
            poll_interval=cfg.get("poll_interval", 0.5),
            transition_timeout=cfg.get("transition_timeout", 10.0),
            screenshot_dir=cfg.get("screenshot_dir"),
            use_preset=cfg.get("use_preset", True),
            override_preset=cfg.get("override_preset", True),
            estimated_gather_time=cfg.get("estimated_gather_time", ""),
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
            telemetry={"travel_seconds": travel_sec, "resource_type": resource_type},
        )

    def _run_monster_task(self, cfg: Dict[str, Any]) -> TaskExecutionResult:
        """Run MonsterTask."""
        from monster_task import MonsterTask, MonsterConfig, MonsterResult

        m_cfg = MonsterConfig(
            configured_level=int(cfg.get("configured_level", 15)),
        )
        from entry_recovery import EntryRecovery, EntryState
        entry_ok, _ = EntryRecovery(self.device_adapter).ensure_entry_state(
            target_state=EntryState.WORLD_MAP_READY,
            max_attempts=3,
            allow_esc=True,
            allow_task_esc_fallback=True,
        )
        if not entry_ok:
            return TaskExecutionResult(
                task_key=self.canonical_key,
                success=False,
                status="FAILED",
                result_type="ENTRY_FAILED",
                summary="Could not reach WORLD_MAP_READY",
                elapsed_seconds=time.time() - self._start_time,
            )
        self._task_instance = MonsterTask(self.device_adapter, m_cfg)
        raw_res = self._task_instance.run()
        elapsed = time.time() - self._start_time

        success = raw_res in (MonsterResult.SUCCESS, MonsterResult.FOUND, MonsterResult.QUEUE_FULL, MonsterResult.OUT_OF_MOBILITY)
        res_str = raw_res.value if hasattr(raw_res, "value") else str(raw_res)

        return TaskExecutionResult(
            task_key=self.canonical_key,
            success=success,
            status="COMPLETED" if success else "FAILED",
            result_type=res_str,
            summary=f"Monster attack result: {res_str}",
            elapsed_seconds=elapsed,
        )

    def _run_army_task(self, cfg: Dict[str, Any]) -> TaskExecutionResult:
        """Run ArmyTask with its required typed config and initialize phase."""
        from army_task import ArmyTask, ArmyConfig

        army_cfg = _build_dataclass_config(ArmyConfig, cfg)
        self._task_instance = ArmyTask(self.device_adapter, army_cfg)
        if hasattr(self._task_instance, "initialize") and not self._task_instance.initialize():
            return TaskExecutionResult(
                task_key=self.canonical_key,
                success=False,
                status="FAILED",
                result_type="INITIALIZE_FAILED",
                summary="ArmyTask initialization failed",
                elapsed_seconds=time.time() - self._start_time,
            )
        raw_res = self._task_instance.run(
            target_level=army_cfg.target_level,
            troop_slot=army_cfg.troop_slot,
        )
        return self._coerce_task_result(raw_res)

    def _run_read_email_task(self, cfg: Dict[str, Any]) -> TaskExecutionResult:
        """Run ReadEmailTask."""
        from read_email_task import ReadEmailTask, ReadEmailConfig, ReadEmailResult

        e_cfg = ReadEmailConfig(
            transition_timeout=float(cfg.get("transition_timeout", 10.0)),
        )
        self._task_instance = ReadEmailTask(self.device_adapter, e_cfg)
        raw_res = self._task_instance.run()
        elapsed = time.time() - self._start_time

        success = raw_res in (
            ReadEmailResult.REWARDS_CLAIMED,
            ReadEmailResult.NO_UNREAD_MAIL,
            ReadEmailResult.NO_REWARD_MAIL,
        )
        res_str = raw_res.value if hasattr(raw_res, "value") else str(raw_res)

        return TaskExecutionResult(
            task_key=self.canonical_key,
            success=success,
            status="COMPLETED" if success else "FAILED",
            result_type=res_str,
            summary=f"Email read result: {res_str}",
            elapsed_seconds=elapsed,
        )

    def _run_quest_task(self, cfg: Dict[str, Any]) -> TaskExecutionResult:
        """Run QuestTask."""
        from quest_task import QuestTask, QuestConfig, QuestResult

        q_cfg = QuestConfig()
        self._task_instance = QuestTask(self.device_adapter, q_cfg)
        raw_res = self._task_instance.run()
        elapsed = time.time() - self._start_time

        success = raw_res == QuestResult.SUCCESS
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
        from aoz_desktop.core.task_registry import TASK_CLASS_MAPPING

        mod_name, cls_name = TASK_CLASS_MAPPING[self.canonical_key]
        mod = importlib.import_module(mod_name)
        mod = importlib.reload(mod)
        cls_obj = getattr(mod, cls_name)

        config_module_name, config_cls_name = ADR0005_CONFIG_MAPPING[self.canonical_key]
        config_module = importlib.import_module(config_module_name)
        config_cls = getattr(config_module, config_cls_name)
        task_cfg = _build_dataclass_config(config_cls, cfg)

        self._task_instance = cls_obj(self.device_adapter, task_cfg)

        if hasattr(self._task_instance, "initialize"):
            initialized = self._task_instance.initialize()
            if initialized is False:
                return TaskExecutionResult(
                    task_key=self.canonical_key,
                    success=False,
                    status="FAILED",
                    result_type="INITIALIZE_FAILED",
                    summary=f"{self.canonical_key} initialization failed",
                    elapsed_seconds=time.time() - self._start_time,
                )

        raw_res = None
        if hasattr(self._task_instance, "run"):
            raw_res = self._task_instance.run()
        elif hasattr(self._task_instance, "execute_request"):
            raw_res = self._task_instance.execute_request(cfg)

        return self._coerce_task_result(raw_res)

    def _coerce_task_result(self, raw_res: Any) -> TaskExecutionResult:
        """Normalize dict, dataclass, enum, and boolean task results."""
        elapsed = time.time() - self._start_time

        if isinstance(raw_res, dict):
            success = bool(raw_res.get("success", False))
            result_type = raw_res.get("result_type", "SUCCESS" if success else "FAILED")
            return TaskExecutionResult(
                task_key=self.canonical_key,
                success=success,
                status="COMPLETED" if success else "FAILED",
                result_type=str(getattr(result_type, "value", result_type)),
                summary=str(raw_res.get("summary", f"{self.canonical_key} executed")),
                elapsed_seconds=elapsed,
                error_code=raw_res.get("error_code"),
            )

        if raw_res is not None and hasattr(raw_res, "success"):
            success = bool(getattr(raw_res, "success"))
            result_type = getattr(raw_res, "result_type", "SUCCESS" if success else "FAILED")
            return TaskExecutionResult(
                task_key=self.canonical_key,
                success=success,
                status="COMPLETED" if success else "FAILED",
                result_type=str(getattr(result_type, "value", result_type)),
                summary=str(getattr(raw_res, "summary", f"{self.canonical_key} executed")),
                elapsed_seconds=elapsed,
                error_code=getattr(raw_res, "error_code", None),
            )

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
