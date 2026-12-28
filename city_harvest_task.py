"""
city_harvest_task.py - City Resource Harvest Automation Task for AOZ.

Automates the collection of in-city produced resources (Food, Oil, Steel, Minerals)
by stabilizing the screen at MAIN_CITY and then either:
  - "shake": triggering the LDPlayer device shake (emulators), or
  - "tap_bubbles": moving the camera to the resource regions and tapping one
    resource bubble per type (physical phones; one tap collects that type city-wide).
"auto" (default) picks shake when the adapter supports it, otherwise tap_bubbles.

Adheres to ADR-0005 Programmatic Application Integration Contract:
  - Strongly typed CityHarvestConfig dataclass
  - Standard CityHarvestState and CityHarvestResult enums
  - Public contract methods: __init__, run, cancel, status, is_running
  - Fail-closed error handling and safety rules (no blind ESC at MAIN_CITY)

Application-contract facets (additive, fully backward compatible):
  - configuration: CityHarvestTask.config_schema()
  - lifecycle: CityHarvestTask._LIFECYCLE + status()["lifecycle"] / lifecycle_history
  - result: CityHarvestTaskResult via last_result() and status()["last_result"]
  - error: CityHarvestErrorCode (ERR-*) + error_code/recoverable/recovery_action
  - events: CityHarvestEventType (STATE_CHANGED / PROGRESS_UPDATED / WARNING /
    ERROR / COMPLETED) delivered to the optional on_event callback
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import logging
import os
import subprocess
import time
from typing import Callable, List, Optional, Tuple, Dict, Any

import numpy as np

from entry_recovery import EntryRecovery, EntryState
from entry_recovery import dismiss_popup_esc_first as _dismiss_popup_esc_first
from city_harvest_bubbles import (
    DEFAULT_REGION_ORDER,
    MINERAL_HALL_LEVEL,
    REGION_ROUTES,
    REGION_TYPES,
    BubbleDetector,
    CityCamera,
)

logger = logging.getLogger(__name__)


class CityHarvestState(Enum):
    """Execution states for the City Resource Harvest task."""
    ENTRY = "ENTRY"
    MAIN_CITY = "MAIN_CITY"
    STABILIZING_SCREEN = "STABILIZING_SCREEN"
    SHAKING_DEVICE = "SHAKING_DEVICE"
    HARVESTING_BUBBLES = "HARVESTING_BUBBLES"
    HARVEST_VERIFY = "HARVEST_VERIFY"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class CityHarvestResult(Enum):
    """Terminal outcomes for the City Resource Harvest task."""
    SUCCESS = "SUCCESS"
    ENTRY_STATE_INVALID = "ENTRY_STATE_INVALID"
    SCREEN_STABILIZATION_FAILED = "SCREEN_STABILIZATION_FAILED"
    SHAKE_EXECUTION_FAILED = "SHAKE_EXECUTION_FAILED"
    CANCELLED = "CANCELLED"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"
    UNSUPPORTED_ON_DEVICE = "UNSUPPORTED_ON_DEVICE"
    CAMERA_RESET_FAILED = "CAMERA_RESET_FAILED"
    WORLD_INPUT_STUCK = "WORLD_INPUT_STUCK"
    BUBBLE_TAP_FAILED = "BUBBLE_TAP_FAILED"


class CityHarvestEventType(Enum):
    """Typed application-observable event names (application-contract events facet)."""
    STATE_CHANGED = "STATE_CHANGED"
    PROGRESS_UPDATED = "PROGRESS_UPDATED"
    WARNING = "WARNING"
    ERROR = "ERROR"
    COMPLETED = "COMPLETED"


class CityHarvestErrorCode(Enum):
    """Standard ERR-* error taxonomy (application-contract error facet, pattern ^ERR-[A-Z0-9_-]+$)."""
    ERR_ENTRY_STATE_INVALID = "ERR-ENTRY_STATE_INVALID"
    ERR_SCREEN_STABILIZATION_FAILED = "ERR-SCREEN_STABILIZATION_FAILED"
    ERR_SHAKE_EXECUTION_FAILED = "ERR-SHAKE_EXECUTION_FAILED"
    ERR_CANCELLED = "ERR-CANCELLED"
    ERR_TECHNICAL_FAILURE = "ERR-TECHNICAL_FAILURE"
    ERR_UNSUPPORTED_ON_DEVICE = "ERR-UNSUPPORTED_ON_DEVICE"
    ERR_CAMERA_RESET_FAILED = "ERR-CAMERA_RESET_FAILED"
    ERR_WORLD_INPUT_STUCK = "ERR-WORLD_INPUT_STUCK"
    ERR_BUBBLE_TAP_FAILED = "ERR-BUBBLE_TAP_FAILED"


# Terminal CityHarvestResult -> (error_code, recoverable, recovery_action)
_RESULT_ERROR_INFO: Dict[CityHarvestResult, Tuple[Optional[str], Optional[bool], Optional[str]]] = {
    CityHarvestResult.SUCCESS: (None, None, None),
    CityHarvestResult.ENTRY_STATE_INVALID: (
        CityHarvestErrorCode.ERR_ENTRY_STATE_INVALID.value,
        True,
        "RETRY_ENTRY_RECOVERY",
    ),
    CityHarvestResult.SCREEN_STABILIZATION_FAILED: (
        CityHarvestErrorCode.ERR_SCREEN_STABILIZATION_FAILED.value,
        True,
        "MANUAL_MODAL_DISMISS_AND_RETRY",
    ),
    CityHarvestResult.SHAKE_EXECUTION_FAILED: (
        CityHarvestErrorCode.ERR_SHAKE_EXECUTION_FAILED.value,
        True,
        "RETRY_SHAKE",
    ),
    CityHarvestResult.CANCELLED: (
        CityHarvestErrorCode.ERR_CANCELLED.value,
        True,
        "RESUME_OR_RESTART",
    ),
    CityHarvestResult.TECHNICAL_FAILURE: (
        CityHarvestErrorCode.ERR_TECHNICAL_FAILURE.value,
        False,
        "INSPECT_LOGS_AND_RESTART",
    ),
    CityHarvestResult.UNSUPPORTED_ON_DEVICE: (
        CityHarvestErrorCode.ERR_UNSUPPORTED_ON_DEVICE.value,
        False,
        "EXECUTE_ON_SUPPORTED_DEVICE",
    ),
    CityHarvestResult.CAMERA_RESET_FAILED: (
        CityHarvestErrorCode.ERR_CAMERA_RESET_FAILED.value,
        True,
        "RETRY_CAMERA_RESET",
    ),
    CityHarvestResult.WORLD_INPUT_STUCK: (
        CityHarvestErrorCode.ERR_WORLD_INPUT_STUCK.value,
        True,
        "RESTART_GAME_AND_RETRY",
    ),
    CityHarvestResult.BUBBLE_TAP_FAILED: (
        CityHarvestErrorCode.ERR_BUBBLE_TAP_FAILED.value,
        True,
        "RETRY_HARVEST",
    ),
}

HARVEST_STRATEGIES: Tuple[str, ...] = ("auto", "shake", "tap_bubbles")


@dataclass
class CityHarvestTaskResult:
    """Structured execution result (application-contract result facet)."""
    success: bool
    result_type: str
    payload: Dict[str, Any]
    summary: str
    error_code: Optional[str] = None
    recoverable: Optional[bool] = None
    recovery_action: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "result_type": self.result_type,
            "payload": dict(self.payload),
            "summary": self.summary,
            "error_code": self.error_code,
            "recoverable": self.recoverable,
            "recovery_action": self.recovery_action,
        }


@dataclass
class CityHarvestConfig:
    """Strongly-typed configuration for City Resource Harvest."""
    max_stabilize_attempts: int = 6
    post_shake_delay_s: float = 2.0
    timeout_s: float = 30.0
    close_threshold: float = 0.12
    pattern_dir: str = "patterns"
    # "auto" | "shake" | "tap_bubbles" (auto: shake if supported, else tap_bubbles)
    harvest_strategy: str = "auto"
    # tap_bubbles needs camera resets (~20 s each); its effective timeout is
    # max(timeout_s, bubble_timeout_s) so the legacy 30 s default keeps working.
    bubble_timeout_s: float = 300.0
    bubble_regions: Tuple[str, ...] = DEFAULT_REGION_ORDER
    bubble_match_threshold: float = 0.80
    post_tap_delay_s: float = 2.5
    # Main Hall level of the account when the app knows it; None = unknown. The mineral mines open at Lv.20.
    city_level: Optional[int] = None


class CityHarvestTask:
    """
    City Resource Harvest Task conforming to ADR-0005 programmatic contract.

    Lifecycle:
      1. ENTRY: verify / recover game screen to MAIN_CITY.
      2. STABILIZING_SCREEN: dismiss any promotional ads, login rewards, or modal banners.
      3. SHAKING_DEVICE: send device shake command via adapter.
      4. HARVEST_VERIFY: allow harvest animation to complete and verify clean MAIN_CITY.
      5. COMPLETE: terminal success.
    """

    # task lifecycle states (task-lifecycle.schema.yaml lifecycle_state enum)
    _LIFECYCLE: List[str] = [
        "CREATED",
        "INITIALIZED",
        "READY",
        "RUNNING",
        "PAUSED",
        "STOPPING",
        "STOPPED",
        "COMPLETED",
        "FAILED",
        "CANCELLED",
    ]

    # authoritative legal transitions (task-lifecycle.schema.yaml allowed_transitions)
    _ALLOWED_TRANSITIONS: Dict[str, Tuple[str, ...]] = {
        "CREATED": ("INITIALIZED",),
        "INITIALIZED": ("READY", "FAILED"),
        "READY": ("RUNNING", "CANCELLED"),
        "RUNNING": ("PAUSED", "STOPPING", "COMPLETED", "FAILED", "CANCELLED"),
        "PAUSED": ("RUNNING", "STOPPING", "CANCELLED"),
        "STOPPING": ("STOPPED", "FAILED"),
        "STOPPED": ("INITIALIZED", "READY"),
        "COMPLETED": ("INITIALIZED", "READY"),
        "FAILED": ("INITIALIZED", "READY"),
        "CANCELLED": ("INITIALIZED", "READY"),
    }

    # domain step -> progress percentage for PROGRESS_UPDATED events
    _PROGRESS_PCT: Dict[str, float] = {
        "ENTRY": 10.0,
        "MAIN_CITY": 30.0,
        "STABILIZING_SCREEN": 50.0,
        "SHAKING_DEVICE": 70.0,
        "HARVESTING_BUBBLES": 70.0,
        "HARVEST_VERIFY": 90.0,
        "COMPLETE": 100.0,
    }

    _MAX_EVENT_HISTORY = 200

    def __init__(
        self,
        adapter=None,
        config: Optional[CityHarvestConfig] = None,
        entry_recovery: Optional[EntryRecovery] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        on_state_change: Optional[Callable[[CityHarvestState, CityHarvestState], None]] = None,
        on_progress: Optional[Callable[[str, str], None]] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
        camera_reset_fn: Optional[Callable[[], bool]] = None,
        bubble_detector: Optional[BubbleDetector] = None,
    ):
        self.adapter = adapter
        self.config = config or CityHarvestConfig()
        self.sleep_fn = sleep_fn
        self.on_state_change = on_state_change
        self.on_progress = on_progress
        self.on_event = on_event

        if entry_recovery is not None:
            self.entry_recovery = entry_recovery
        else:
            self.entry_recovery = EntryRecovery(
                adapter=self.adapter,
                pattern_dir=self.config.pattern_dir,
                sleep_fn=self.sleep_fn,
            )

        # tap_bubbles collaborators (injectable for tests; built lazily otherwise)
        self._camera_reset_fn = camera_reset_fn
        self._bubble_detector = bubble_detector
        self._reset_helper = None

        # Internal state tracking
        self._state: CityHarvestState = CityHarvestState.UNKNOWN
        self._strategy_used: Optional[str] = None
        self._harvest_report: Dict[str, Any] = {}
        self._result: Optional[CityHarvestResult] = None
        self._is_running: bool = False
        self._cancelled: bool = False
        self._error: Optional[str] = None
        self._start_time: Optional[float] = None
        self._end_time: Optional[float] = None

        # Application-contract substance (additive)
        self.lifecycle_state: str = "CREATED"
        self._lifecycle_history: List[Dict[str, Any]] = []
        self.events: List[Dict[str, Any]] = []
        self._progress_pct: float = 0.0
        self._last_result: Optional[CityHarvestTaskResult] = None
        self._error_code: Optional[str] = None
        self._recoverable: Optional[bool] = None
        self._recovery_action: Optional[str] = None

    # -- application-contract substance (additive) -------------------------

    @staticmethod
    def config_schema() -> Dict[str, Any]:
        """Expose CityHarvestConfig schema (application-contract configuration facet)."""
        return {
            "max_stabilize_attempts": {
                "type": "integer",
                "default": 6,
                "description": "Maximum stabilization attempts before fail-closed",
            },
            "post_shake_delay_s": {
                "type": "number",
                "default": 2.0,
                "description": "Seconds to wait for harvest animation after shake",
            },
            "timeout_s": {
                "type": "number",
                "default": 30.0,
                "description": "Overall execution timeout in seconds",
            },
            "close_threshold": {
                "type": "number",
                "default": 0.12,
                "description": "Template match threshold for the promotional Close X button",
            },
            "pattern_dir": {
                "type": "string",
                "default": "patterns",
                "description": "Directory containing entry-recovery pattern templates",
            },
            "harvest_strategy": {
                "type": "string",
                "default": "auto",
                "enum": list(HARVEST_STRATEGIES),
                "description": "auto = shake when the device supports it, otherwise tap resource bubbles",
            },
            "bubble_timeout_s": {
                "type": "number",
                "default": 300.0,
                "description": "Overall timeout used by the tap_bubbles strategy (camera resets are slow)",
            },
            "bubble_match_threshold": {
                "type": "number",
                "default": 0.80,
                "description": "Template match threshold for resource bubbles",
            },
            "city_level": {
                "type": "integer",
                "default": None,
                "description": "Main Hall level when known; mineral is skipped below Lv.20",
            },
            "post_tap_delay_s": {
                "type": "number",
                "default": 2.5,
                "description": "Seconds to wait for the bubble collect animation after a tap",
            },
        }

    def last_result(self) -> Optional[CityHarvestTaskResult]:
        """Return the structured result of the most recent run(), if any."""
        return self._last_result

    @classmethod
    def _can_transition(cls, current: str, target: str) -> bool:
        return target in cls._ALLOWED_TRANSITIONS.get(current, ())

    def _set_lifecycle(
        self,
        new_state: str,
        trigger: str,
        reason: Optional[str] = None,
    ) -> bool:
        """Record a lifecycle transition, its audit entry, and a STATE_CHANGED event."""
        old_state = self.lifecycle_state
        if old_state == new_state:
            return True
        if new_state not in self._LIFECYCLE:
            print(f"[CityHarvestTask] Warning: unknown lifecycle state {new_state}")
            return False
        if not self._can_transition(old_state, new_state):
            print(
                f"[CityHarvestTask] Warning: illegal lifecycle transition "
                f"{old_state} -> {new_state} ({trigger}); applying anyway"
            )
        self.lifecycle_state = new_state
        self._lifecycle_history.append(
            {
                "from_state": old_state,
                "to_state": new_state,
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "trigger": trigger,
                "reason": reason,
            }
        )
        self._emit_event(
            CityHarvestEventType.STATE_CHANGED.value,
            scope="LIFECYCLE",
            from_state=old_state,
            to_state=new_state,
            trigger=trigger,
            reason=reason,
        )
        return True

    def _ensure_lifecycle_running(self) -> None:
        """Normalize lifecycle up to RUNNING using legal transitions only."""
        guard = 0
        while self.lifecycle_state != "RUNNING" and guard <= len(self._LIFECYCLE):
            guard += 1
            for target in ("INITIALIZED", "READY", "RUNNING"):
                if target != self.lifecycle_state and self._can_transition(self.lifecycle_state, target):
                    self._set_lifecycle(target, "CMD_START")
                    break
            else:
                self._set_lifecycle("RUNNING", "CMD_START", reason="forced normalization")
                break

    def _emit_event(self, event_type: str, **payload: Any) -> None:
        """Append a typed contract event and forward it to the optional on_event callback."""
        event: Dict[str, Any] = {"event_type": event_type, "timestamp": time.time()}
        event.update(payload)
        self.events.append(event)
        if len(self.events) > self._MAX_EVENT_HISTORY:
            del self.events[: len(self.events) - self._MAX_EVENT_HISTORY]
        if self.on_event is not None:
            try:
                self.on_event(event)
            except Exception as e:
                print(f"[CityHarvestTask] Warning: on_event callback error: {e}")

    def _build_task_result(
        self,
        success: bool,
        error_code: Optional[str],
        recoverable: Optional[bool],
        recovery_action: Optional[str],
    ) -> CityHarvestTaskResult:
        result_value = self._result.value if self._result is not None else None
        payload: Dict[str, Any] = {
            "state": self._state.value,
            "domain_result": result_value,
            "lifecycle": self.lifecycle_state,
            "error": self._error,
            "cancelled": self._cancelled,
            "elapsed_time": round(
                (self._end_time - self._start_time) if self._start_time and self._end_time else 0.0, 3
            ),
            "strategy": self._strategy_used,
        }
        if self._harvest_report:
            payload.update(self._harvest_report)
        summary = f"CityHarvest result={result_value}, state={self._state.value}"
        if self._error:
            summary = f"{summary}, error={self._error}"
        return CityHarvestTaskResult(
            success=success,
            result_type=result_value or CityHarvestResult.TECHNICAL_FAILURE.value,
            payload=payload,
            summary=summary,
            error_code=error_code,
            recoverable=recoverable,
            recovery_action=recovery_action,
        )

    def _finalize_run(self) -> None:
        """Derive structured result, error taxonomy, terminal lifecycle and events."""
        try:
            if self._result is None:
                self._result = CityHarvestResult.TECHNICAL_FAILURE
                if self._error is None:
                    self._error = "Run terminated without a result"
            success = self._result is CityHarvestResult.SUCCESS
            error_code, recoverable, recovery_action = _RESULT_ERROR_INFO.get(
                self._result, (None, None, None)
            )
            self._error_code = error_code
            self._recoverable = recoverable
            self._recovery_action = recovery_action
            self._last_result = self._build_task_result(
                success, error_code, recoverable, recovery_action
            )

            if success:
                terminal = "COMPLETED"
            elif self._result is CityHarvestResult.CANCELLED:
                terminal = "CANCELLED"
            else:
                terminal = "FAILED"
            if self.lifecycle_state in ("RUNNING", "PAUSED"):
                self._set_lifecycle(terminal, "EVT_FINISHED", reason=error_code)

            if not success and error_code:
                self._emit_event(
                    CityHarvestEventType.ERROR.value,
                    error_code=error_code,
                    message=self._error or error_code,
                    recoverable=bool(recoverable),
                    recovery_action=recovery_action,
                    result_type=self._result.value,
                )
            self._emit_event(
                CityHarvestEventType.COMPLETED.value,
                success=success,
                summary=self._last_result.summary,
                result_type=self._last_result.result_type,
                error_code=error_code,
            )
        except Exception as e:
            print(f"[CityHarvestTask] Warning: result finalization error: {e}")

    def _set_state(self, new_state: CityHarvestState) -> None:
        """Update current task state and invoke transition callback."""
        old_state = self._state
        self._state = new_state
        if old_state != new_state:
            self._emit_event(
                CityHarvestEventType.STATE_CHANGED.value,
                scope="DOMAIN",
                from_state=old_state.value,
                to_state=new_state.value,
            )
        if self.on_state_change is not None and old_state != new_state:
            try:
                self.on_state_change(old_state, new_state)
            except Exception as e:
                print(f"[CityHarvestTask] Warning: on_state_change callback error: {e}")
                self._emit_event(
                    CityHarvestEventType.WARNING.value,
                    message=f"on_state_change callback error: {e}",
                    operation="STATE_CHANGED",
                )

    def _report_progress(self, step: str, message: str) -> None:
        """Emit progress update event."""
        if self.on_progress is not None:
            try:
                self.on_progress(step, message)
            except Exception as e:
                print(f"[CityHarvestTask] Warning: on_progress callback error: {e}")
                self._emit_event(
                    CityHarvestEventType.WARNING.value,
                    message=f"on_progress callback error: {e}",
                    operation=step,
                )
        self._progress_pct = self._PROGRESS_PCT.get(step, self._progress_pct)
        self._emit_event(
            CityHarvestEventType.PROGRESS_UPDATED.value,
            percentage=self._progress_pct,
            operation=step,
            message=message,
        )

    def _check_cancellation(self, cancel_token=None) -> bool:
        """Check if task cancellation was requested."""
        if self._cancelled:
            return True
        if cancel_token is not None:
            if callable(cancel_token):
                return bool(cancel_token())
            if hasattr(cancel_token, "is_cancelled"):
                val = cancel_token.is_cancelled
                return bool(val() if callable(val) else val)
            if hasattr(cancel_token, "is_set"):
                return bool(cancel_token.is_set())
            if isinstance(cancel_token, bool):
                return cancel_token
        return False

    def _effective_timeout_s(self) -> float:
        if self._strategy_used == "tap_bubbles":
            return max(self.config.timeout_s, self.config.bubble_timeout_s)
        return self.config.timeout_s

    def _check_timeout(self) -> bool:
        """Check if execution exceeded the timeout of the active strategy."""
        if self._start_time is None:
            return False
        return (time.time() - self._start_time) > self._effective_timeout_s()

    def _adapter_supports_shake(self) -> bool:
        supports_shake = getattr(self.adapter, "supports_shake", None)
        if supports_shake is None:
            supports_shake = hasattr(self.adapter, "shake") or hasattr(self.adapter, "press_key_combo")
        return bool(supports_shake)

    def _resolve_strategy(self) -> str:
        """Map config.harvest_strategy to the concrete strategy for this device."""
        strategy = (self.config.harvest_strategy or "auto").strip().lower()
        if strategy not in HARVEST_STRATEGIES:
            raise ValueError(f"Unknown harvest_strategy: {self.config.harvest_strategy}")
        if strategy == "auto":
            return "shake" if self._adapter_supports_shake() else "tap_bubbles"
        return strategy

    # -- tap_bubbles strategy ----------------------------------------------

    def _default_camera_reset(self) -> bool:
        """Canonical MAIN_ZONE reset (World Map -> City toggle with popup handling).

        Reuses BuildingUpgradeTask.reset_to_main_zone(), which is live-verified on
        Phone Farm; imported lazily to keep the shake path lightweight.
        """
        if self._reset_helper is None:
            from building_upgrade_task import BuildingUpgradeTask, BuildingUpgradeConfig

            self._reset_helper = BuildingUpgradeTask(
                adapter=self.adapter,
                config=BuildingUpgradeConfig(target_building="building_farm", use_resources=False),
                entry_recovery=self.entry_recovery,
            )
        ok = bool(self._reset_helper.reset_to_main_zone(timeout=20.0))
        if not ok:
            self._error = f"MAIN_ZONE reset failed: {getattr(self._reset_helper, '_error', None)}"
        return ok

    def _get_bubble_detector(self) -> BubbleDetector:
        if self._bubble_detector is None:
            self._bubble_detector = BubbleDetector(
                template_dir=os.path.join(self.config.pattern_dir, "CityHarvest"),
                threshold=self.config.bubble_match_threshold,
            )
        return self._bubble_detector

    def _capture_game_area(self) -> Optional[np.ndarray]:
        if hasattr(self.adapter, "capture_game_area"):
            return self.adapter.capture_game_area()
        return self.entry_recovery.capture_screenshot()

    def _recover_city_after_tap(self, rtype: str) -> Optional[str]:
        """Make sure the city view is visible after a bubble tap.

        If a popup / promo video covers the city, press ESC exactly once (Android
        BACK on phones). Returns None when already on MAIN_CITY, the dismissed
        state name when ESC brought the city back, or "FAILED:<state>" (with
        self._error set) otherwise.
        """
        rec = self.entry_recovery
        st, _ = rec.detect_state(rec.capture_screenshot())
        if st == EntryState.MAIN_CITY:
            return None
        logger.warning("CityHarvest: screen left MAIN_CITY (%s) after tapping %s; pressing ESC once", st, rtype)
        rec.press_esc()
        self.sleep_fn(1.5)
        screen = rec.capture_screenshot()
        # ESC on a bare city opens "Exit game?": answer "Không" instead of a 2nd ESC.
        if screen is not None and hasattr(rec, "is_exit_game_modal_present"):
            try:
                exit_modal, _ = rec.is_exit_game_modal_present(screen)
            except Exception:
                exit_modal = False
            if exit_modal:
                rec.handle_exit_game_modal(screen)
                self.sleep_fn(1.2)
                screen = rec.capture_screenshot()
        current, _ = rec.detect_state(screen)
        if current == EntryState.MAIN_CITY:
            return getattr(st, "value", str(st))
        self._error = (
            f"Tapping the {rtype} bubble left the screen in {st} and one ESC did not "
            f"bring the city back (now {current})"
        )
        return f"FAILED:{getattr(current, 'value', current)}"

    def _mineral_unlocked(self) -> bool:
        """False only when something says so: a known hall level, or the top bar without a mineral counter."""
        level = self.config.city_level
        if level is not None and level < MINERAL_HALL_LEVEL:
            return False
        screen = self._capture_game_area()
        if screen is None or getattr(screen, "size", 0) == 0:
            return True
        from resource_scanner import read_resource_bar
        try:
            bar = read_resource_bar(screen)
        except Exception as exc:
            logger.warning("CityHarvest: resource bar not readable: %s", exc)
            return True
        return bar is None or bar["mineral"][1] != "NOT_UNLOCKED"

    def _harvest_bubbles(self, cancel_token=None) -> Optional[CityHarvestResult]:
        """Tap one bubble per resource type across the configured regions.

        Returns None on success (report in self._harvest_report), otherwise the
        terminal CityHarvestResult.
        """
        detector = self._get_bubble_detector()
        detectable = detector.detectable_types
        if not detectable:
            self._error = "No resource bubble templates found (patterns/CityHarvest/bubble_*.png)"
            return CityHarvestResult.TECHNICAL_FAILURE

        camera = CityCamera(
            adapter=self.adapter,
            reset_fn=self._camera_reset_fn or self._default_camera_reset,
            sleep_fn=self.sleep_fn,
        )
        collected: Dict[str, Dict[str, Any]] = {}
        remaining = list(detectable)
        locked: List[str] = []
        if "mineral" in remaining and not self._mineral_unlocked():
            remaining.remove("mineral")
            locked.append("mineral")
        regions_visited: List[str] = []

        for region in self.config.bubble_regions:
            if not remaining:
                break
            if not set(remaining) & set(REGION_TYPES.get(region, remaining)):
                continue
            if region not in REGION_ROUTES:
                self._error = f"Unknown bubble region: {region}"
                return CityHarvestResult.TECHNICAL_FAILURE
            if self._check_cancellation(cancel_token):
                return CityHarvestResult.CANCELLED
            if self._check_timeout():
                self._error = f"Bubble harvest timed out after {self._effective_timeout_s()}s"
                return CityHarvestResult.TECHNICAL_FAILURE

            self._report_progress("HARVESTING_BUBBLES", f"Moving camera to {region}")
            came_from = regions_visited[-1] if regions_visited else None
            ok, failure = camera.go_to_region(region, came_from)
            regions_visited.append(region)
            if not ok and failure == "CAMERA_STUCK" and region == "RESOURCE_MINERAL" and came_from:
                # Earlier regions were reached, so the game takes input: this is the east edge of the map.
                logger.info("CityHarvest: camera stopped before the end of the %s route; looking here", region)
            elif not ok:
                if failure == "RESET_FAILED":
                    if not self._error:
                        self._error = "MAIN_ZONE camera reset failed"
                    return CityHarvestResult.CAMERA_RESET_FAILED
                self._error = (
                    f"Camera did not move while navigating to {region} with any drag start point "
                    f"(diffs={[round(d, 1) for d in camera.last_diffs[-5:]]}); "
                    "the game is likely ignoring world input - restart the game"
                )
                return CityHarvestResult.WORLD_INPUT_STUCK

            screen = self._capture_game_area()
            found = detector.detect(screen)
            self._emit_event(
                CityHarvestEventType.PROGRESS_UPDATED.value,
                percentage=self._progress_pct,
                operation="HARVESTING_BUBBLES",
                message=f"{region}: bubbles found " + str({k: len(v) for k, v in found.items()}),
            )

            for rtype in list(remaining):
                matches = found.get(rtype) or []
                if not matches:
                    continue
                if self._check_cancellation(cancel_token):
                    return CityHarvestResult.CANCELLED
                tapped = False
                for match in matches[:2]:
                    self._report_progress(
                        "HARVESTING_BUBBLES",
                        f"Tapping {rtype} bubble at ({match.x:.0f},{match.y:.0f}) score={match.score:.2f}",
                    )
                    self.adapter.click(int(round(match.x)), int(round(match.y)))
                    self.sleep_fn(self.config.post_tap_delay_s)
                    # A popup/promo video covering the city hides every bubble, which
                    # would look like a successful collect: only count on MAIN_CITY.
                    popup = self._recover_city_after_tap(rtype)
                    if popup is not None and popup.startswith("FAILED"):
                        return CityHarvestResult.BUBBLE_TAP_FAILED
                    after = detector.detect(self._capture_game_area())
                    left = len(after.get(rtype) or [])
                    if left < len(matches):
                        collected[rtype] = {
                            "region": region,
                            "bubbles_before": len(matches),
                            "bubbles_after": left,
                            "score": round(match.score, 3),
                            "tap": [int(round(match.x)), int(round(match.y))],
                        }
                        if popup:
                            collected[rtype]["popup_dismissed"] = popup
                        remaining.remove(rtype)
                        found = after
                        tapped = True
                        break
                if not tapped:
                    self._error = f"{rtype} bubble did not disappear after tapping"
                    return CityHarvestResult.BUBBLE_TAP_FAILED

        self._harvest_report = {
            "harvested_count": len(collected),
            "resources_gained": bool(collected),
            "harvested_types": sorted(collected),
            "harvest_details": collected,
            "not_found_types": sorted(remaining),
            "locked_types": locked,
            "undetectable_types": sorted(set(("food", "oil", "steel", "mineral")) - set(detectable)),
            "regions_visited": regions_visited,
        }
        return None

    def _trigger_shake(self) -> bool:
        """
        Execute device shake command via adapter.
        Delegates completely to self.adapter.shake().
        """
        if self.adapter is None:
            self._error = "Adapter is None; cannot perform device shake"
            return False

        # 1. Primary: Custom or standard adapter.shake()
        if hasattr(self.adapter, "shake") and callable(self.adapter.shake):
            try:
                res = self.adapter.shake()
                return True if res is None else bool(res)
            except Exception as e:
                self._error = f"Exception during adapter.shake(): {e}"
                return False

        # 2. Fallback: Key combination for legacy mock adapters
        if hasattr(self.adapter, "press_key_combo") and callable(self.adapter.press_key_combo):
            try:
                self.adapter.press_key_combo("ctrl", "6")
                return True
            except Exception as e:
                self._error = f"Exception during press_key_combo: {e}"
                return False

        self._error = "Adapter has neither shake() nor press_key_combo()"
        return False

    def run(self, cancel_token=None) -> CityHarvestResult:
        """
        Execute the City Resource Harvest workflow.

        Args:
            cancel_token: Optional token or callable checked at every step.

        Returns:
            CityHarvestResult enum reflecting final outcome.
        """
        self._is_running = True
        self._error = None
        self._result = None
        self._error_code = None
        self._recoverable = None
        self._recovery_action = None
        self._last_result = None
        self._start_time = time.time()
        self._end_time = None
        self._strategy_used = None
        self._harvest_report = {}
        self._ensure_lifecycle_running()

        try:
            # Immediate pre-flight cancellation check
            if self._check_cancellation(cancel_token):
                self._set_state(CityHarvestState.FAILED)
                self._result = CityHarvestResult.CANCELLED
                return self._result
            # Step 1: Initial Entry Check & Recovery
            self._set_state(CityHarvestState.ENTRY)
            self._report_progress("ENTRY", "Checking initial game entry state")

            if self._check_cancellation(cancel_token):
                self._set_state(CityHarvestState.FAILED)
                self._result = CityHarvestResult.CANCELLED
                return self._result

            # Ensure entry state is MAIN_CITY (allow_esc=False prevents exit dialog)
            reached_entry, current_entry = self.entry_recovery.ensure_entry_state(
                target_state=EntryState.MAIN_CITY,
                max_attempts=self.config.max_stabilize_attempts,
                allow_esc=False,
            )

            if not reached_entry or current_entry != EntryState.MAIN_CITY:
                self._set_state(CityHarvestState.FAILED)
                self._error = f"Unable to reach MAIN_CITY; current state is {current_entry}"
                self._result = CityHarvestResult.ENTRY_STATE_INVALID
                return self._result

            self._set_state(CityHarvestState.MAIN_CITY)

            if self._check_cancellation(cancel_token):
                self._set_state(CityHarvestState.FAILED)
                self._result = CityHarvestResult.CANCELLED
                return self._result

            # Resolve strategy; forced "shake" keeps the fail-safe gate for physical phones
            self._strategy_used = self._resolve_strategy()
            if self._strategy_used == "shake" and not self._adapter_supports_shake():
                self._set_state(CityHarvestState.FAILED)
                self._error = "Device does not support shake capability (UNSUPPORTED_ON_DEVICE)"
                self._result = CityHarvestResult.UNSUPPORTED_ON_DEVICE
                print(f"[CityHarvestTask] Controlled termination: {self._error}")
                return self._result

            # Step 2: Screen Stabilization (dismiss popups, promotions, login rewards)
            self._set_state(CityHarvestState.STABILIZING_SCREEN)
            self._report_progress("STABILIZING_SCREEN", "Dismissing popups and promotional overlays")

            stabilized = False
            for attempt in range(self.config.max_stabilize_attempts):
                if self._check_cancellation(cancel_token):
                    self._set_state(CityHarvestState.FAILED)
                    self._result = CityHarvestResult.CANCELLED
                    return self._result

                if self._check_timeout():
                    self._set_state(CityHarvestState.FAILED)
                    self._error = f"Stabilization timed out after {self.config.timeout_s}s"
                    self._result = CityHarvestResult.TECHNICAL_FAILURE
                    return self._result

                screenshot = self.entry_recovery.capture_screenshot()
                if screenshot is None:
                    self._emit_event(
                        CityHarvestEventType.WARNING.value,
                        message="capture_screenshot returned None during stabilization",
                        operation="STABILIZING_SCREEN",
                    )
                    self.sleep_fn(0.5)
                    continue

                # Priority A: Check and handle login rewards / congratulations modal
                if self.entry_recovery.handle_login_reward_or_modal(screenshot, allow_esc=False):
                    self.sleep_fn(1.0)
                    continue

                # Priority B: Check for Close X button on promotional ads/banners
                close_pos = self.entry_recovery.find_close_x_button(
                    screenshot, threshold=self.config.close_threshold
                )
                if close_pos is not None:
                    # Popup policy: ESC first, Close X only as fallback.
                    if not _dismiss_popup_esc_first(self.entry_recovery, screenshot, close_pos,
                                                    self.config.close_threshold):
                        self.entry_recovery.click(close_pos[0], close_pos[1])
                    self.sleep_fn(1.0)
                    continue

                # Priority C: Verify screen is clean MAIN_CITY
                st, _ = self.entry_recovery.detect_state(screenshot)
                if st == EntryState.MAIN_CITY:
                    stabilized = True
                    break

                # Unrecognized modal or overlay without Close X: tap neutral area
                # DO NOT send blind ESC at MAIN_CITY
                self.entry_recovery.click(350, 400)
                self.sleep_fn(0.8)

            if not stabilized:
                # Final check to verify if screen is indeed MAIN_CITY without close X
                sc = self.entry_recovery.capture_screenshot()
                close_pos = self.entry_recovery.find_close_x_button(
                    sc, threshold=self.config.close_threshold
                ) if sc is not None else None
                st, _ = self.entry_recovery.detect_state(sc)

                if close_pos is not None or st != EntryState.MAIN_CITY:
                    self._set_state(CityHarvestState.FAILED)
                    self._error = "Screen stabilization failed: popup persists or not in MAIN_CITY"
                    self._result = CityHarvestResult.SCREEN_STABILIZATION_FAILED
                    return self._result

            if self._strategy_used == "tap_bubbles":
                # Step 3 (phones): tap resource bubbles region by region
                self._set_state(CityHarvestState.HARVESTING_BUBBLES)
                self._report_progress("HARVESTING_BUBBLES", "Harvesting by tapping resource bubbles")
                failure = self._harvest_bubbles(cancel_token)
                if failure is not None:
                    self._set_state(CityHarvestState.FAILED)
                    self._result = failure
                    return self._result
                self._set_state(CityHarvestState.HARVEST_VERIFY)
                self._report_progress(
                    "HARVEST_VERIFY",
                    f"Harvested types: {self._harvest_report.get('harvested_types')}, "
                    f"not found: {self._harvest_report.get('not_found_types')}",
                )
                self._set_state(CityHarvestState.COMPLETE)
                self._report_progress("COMPLETE", "City Resource Harvest completed successfully")
                self._result = CityHarvestResult.SUCCESS
                return self._result

            # Step 3: Trigger Device Shake
            self._set_state(CityHarvestState.SHAKING_DEVICE)
            self._report_progress("SHAKING_DEVICE", "Triggering emulator device shake to harvest resources")

            if self._check_cancellation(cancel_token):
                self._set_state(CityHarvestState.FAILED)
                self._result = CityHarvestResult.CANCELLED
                return self._result

            if self._check_timeout():
                self._set_state(CityHarvestState.FAILED)
                self._error = f"Task timed out before shake after {self.config.timeout_s}s"
                self._result = CityHarvestResult.TECHNICAL_FAILURE
                return self._result

            shake_success = self._trigger_shake()
            if not shake_success:
                self._set_state(CityHarvestState.FAILED)
                self._result = CityHarvestResult.SHAKE_EXECUTION_FAILED
                return self._result

            # Step 4: Settle & Harvest Verification
            self._set_state(CityHarvestState.HARVEST_VERIFY)
            self._report_progress("HARVEST_VERIFY", "Waiting for harvest animation to complete")

            if self._check_cancellation(cancel_token):
                self._set_state(CityHarvestState.FAILED)
                self._result = CityHarvestResult.CANCELLED
                return self._result

            self.sleep_fn(self.config.post_shake_delay_s)

            post_sc = self.entry_recovery.capture_screenshot()
            post_st, _ = self.entry_recovery.detect_state(post_sc)
            if post_st != EntryState.MAIN_CITY:
                self._set_state(CityHarvestState.FAILED)
                self._error = f"Post-shake state invalid: expected MAIN_CITY, got {post_st}"
                self._result = CityHarvestResult.SCREEN_STABILIZATION_FAILED
                return self._result

            # Step 5: Complete
            self._set_state(CityHarvestState.COMPLETE)
            self._report_progress("COMPLETE", "City Resource Harvest completed successfully")
            self._result = CityHarvestResult.SUCCESS
            return self._result

        except Exception as e:
            self._set_state(CityHarvestState.FAILED)
            self._error = f"Technical exception during harvest execution: {e}"
            self._result = CityHarvestResult.TECHNICAL_FAILURE
            return self._result

        finally:
            self._is_running = False
            self._end_time = time.time()
            self._finalize_run()

    def cancel(self) -> None:
        """Signal the task to gracefully cancel at the next opportunity."""
        self._cancelled = True
        if self._can_transition(self.lifecycle_state, "CANCELLED"):
            self._set_lifecycle("CANCELLED", "CMD_CANCEL")

    def is_running(self) -> bool:
        """Return True if task is currently executing."""
        return self._is_running

    def status(self) -> Dict[str, Any]:
        """
        Return structured telemetry and execution status conforming to ADR-0005.

        Legacy keys (state/result/is_running/cancelled/error/elapsed_time) are
        unchanged; lifecycle/result/error/event contract fields are additive.
        """
        now = time.time()
        start = self._start_time or now
        end = self._end_time or now
        elapsed = end - start if self._start_time else 0.0

        return {
            "state": self._state.value,
            "result": self._result.value if self._result else None,
            "is_running": self._is_running,
            "cancelled": self._cancelled,
            "error": self._error,
            "elapsed_time": round(elapsed, 3),
            "lifecycle": self.lifecycle_state,
            "lifecycle_history": list(self._lifecycle_history),
            "last_result": self._last_result.as_dict() if self._last_result else None,
            "error_code": self._error_code,
            "recoverable": self._recoverable,
            "recovery_action": self._recovery_action,
            "strategy": self._strategy_used,
            "harvest_report": dict(self._harvest_report),
        }


if __name__ == "__main__":
    print("[CityHarvestTask] Standalone invocation requested.")
    try:
        from ldplayer_adapter import LDPlayerAdapter
        adapter = LDPlayerAdapter()
        adapter.connect()
        task = CityHarvestTask(adapter=adapter)
        res = task.run()
        print(f"[CityHarvestTask] Finished with result: {res}")
        print(f"[CityHarvestTask] Status: {task.status()}")
    except Exception as exc:
        print(f"[CityHarvestTask] Error in standalone execution: {exc}")
