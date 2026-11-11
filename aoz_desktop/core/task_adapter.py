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
            merged_config.update(config_dict)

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

        m_cfg = MonsterConfig(
            configured_level=int(cfg.get("configured_level", 15)),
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
        import importlib

        mod_name, cls_name = TASK_CLASS_MAPPING[self.canonical_key]
        mod = importlib.import_module(mod_name)
        cls_obj = getattr(mod, cls_name)

        # Instantiate task
        try:
            self._task_instance = cls_obj(self.device_adapter)
        except Exception:
            self._task_instance = cls_obj(self.device_adapter, **cfg)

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
