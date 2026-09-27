"""
bio_exploration_task.py - Biochemical Exploration Automation Task for AOZ.

Automates the daily biochemical exploration and rewards collection in Age of Origins:
1. Detects floating radar icon (icon_bio_radar_floating) above Biochemical Lab at MAIN_CITY.
2. If radar icon is absent, completes safely with NO_EXPLORATION_AVAILABLE.
3. Opens the exploration window and verifies title_bio_exploration.
4. Claims previously completed rewards if btn_bio_claim_reward is present.
5. Executes up to 3 exploration rounds:
   - Evaluates the 3 mission groups by tier: tier_item_purple > tier_item_blue > tier_item_green.
   - If Purple is present: immediately selects the Purple mission.
   - If Purple is absent and btn_bio_refresh_free is visible with 'Miễn phí': refreshes and re-evaluates.
   - STRICT SAFETY GUARD: NEVER clicks refresh if 'Miễn phí' is absent (no gold/diamond spending).
     When free refreshes run out, selects the highest available tier (Blue > Green).
   - Dispatches exploration (btn_bio_explore) -> waits 2.0s for mining animation (title_bio_mining)
     -> clicks btn_bio_claim_reward -> dismisses congrats popup (header_congrats_vi) with ESC.
6. Closes panel with ESC and verifies safe recovery to MAIN_CITY.
7. Preserves True-color BGR without color channel swapping.

Adheres strictly to ADR-0005 Programmatic Application Integration Contract:
  - Strongly typed BioExplorationConfig dataclass & config_schema()
  - 10 standard lifecycle states with audited state transitions
  - Standard BioExplorationState & BioExplorationResult enums
  - Error taxonomy ERR-BE-* with recovery actions
  - Event streaming via BioExplorationEventType and on_event callback
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import os
import pickle
import time
from typing import Callable, Dict, List, Optional, Tuple, Any

import numpy as np

try:
    import cv2
    _HAS_CV2 = True
except ImportError:
    _HAS_CV2 = False

from entry_recovery import EntryRecovery, EntryState


class BioExplorationState(Enum):
    """Domain execution states for the Biochemical Exploration task."""
    ENTRY = "ENTRY"
    STABILIZING_SCREEN = "STABILIZING_SCREEN"
    LOCATING_BIO_BUILDING = "LOCATING_BIO_BUILDING"
    IN_EXPLORATION_PANEL = "IN_EXPLORATION_PANEL"
    CLAIMING_REWARDS = "CLAIMING_REWARDS"
    EVALUATING_TIERS = "EVALUATING_TIERS"
    REFRESHING_FREE = "REFRESHING_FREE"
    DISPATCHING_EXPLORE = "DISPATCHING_EXPLORE"
    CLOSING_PANEL = "CLOSING_PANEL"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class BioExplorationResult(Enum):
    """Terminal outcomes for the Biochemical Exploration task."""
    SUCCESS = "SUCCESS"
    EXPLORATION_DISPATCHED = "EXPLORATION_DISPATCHED"
    NO_EXPLORATION_AVAILABLE = "NO_EXPLORATION_AVAILABLE"
    ALL_SLOTS_BUSY = "ALL_SLOTS_BUSY"
    BUILDING_NOT_FOUND = "BUILDING_NOT_FOUND"
    PANEL_OPEN_FAILED = "PANEL_OPEN_FAILED"
    EXPLORE_CLICK_FAILED = "EXPLORE_CLICK_FAILED"
    ENTRY_RECOVERY_FAILED = "ENTRY_RECOVERY_FAILED"
    SCREEN_STABILIZATION_FAILED = "SCREEN_STABILIZATION_FAILED"
    CANCELLED = "CANCELLED"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"


class BioExplorationEventType(Enum):
    """Typed application-observable event names."""
    STATE_CHANGED = "STATE_CHANGED"
    PROGRESS_UPDATED = "PROGRESS_UPDATED"
    WARNING = "WARNING"
    ERROR = "ERROR"
    COMPLETED = "COMPLETED"


class BioExplorationErrorCode(Enum):
    """Standard ERR-BE-* error taxonomy."""
    ERR_BUILDING_NOT_FOUND = "ERR-BE-BUILDING_NOT_FOUND"
    ERR_PANEL_OPEN_FAILED = "ERR-BE-PANEL_OPEN_FAILED"
    ERR_EXPLORE_CLICK_FAILED = "ERR-BE-EXPLORE_CLICK_FAILED"
    ERR_ENTRY_RECOVERY_FAILED = "ERR-BE-ENTRY_RECOVERY_FAILED"
    ERR_SCREEN_STABILIZATION_FAILED = "ERR-BE-SCREEN_STABILIZATION_FAILED"
    ERR_MINING_POPUP_FAILED = "ERR-BE-MINING_POPUP_FAILED"
    ERR_CLAIM_REWARD_FAILED = "ERR-BE-CLAIM_REWARD_FAILED"
    ERR_CLOSE_FAILED = "ERR-BE-CLOSE_FAILED"
    ERR_CANCELLED = "ERR-BE-CANCELLED"
    ERR_TECHNICAL_FAILURE = "ERR-BE-TECHNICAL_FAILURE"


_RESULT_ERROR_INFO: Dict[BioExplorationResult, Tuple[Optional[str], Optional[bool], Optional[str]]] = {
    BioExplorationResult.SUCCESS: (None, None, None),
    BioExplorationResult.EXPLORATION_DISPATCHED: (None, None, None),
    BioExplorationResult.NO_EXPLORATION_AVAILABLE: (None, None, None),
    BioExplorationResult.ALL_SLOTS_BUSY: (None, None, None),
    BioExplorationResult.BUILDING_NOT_FOUND: (
        BioExplorationErrorCode.ERR_BUILDING_NOT_FOUND.value,
        True,
        "VERIFY_BIO_BUILDING_UNLOCKED_OR_NAVIGATE",
    ),
    BioExplorationResult.PANEL_OPEN_FAILED: (
        BioExplorationErrorCode.ERR_PANEL_OPEN_FAILED.value,
        True,
        "RETRY_OPEN_EXPLORATION_PANEL",
    ),
    BioExplorationResult.EXPLORE_CLICK_FAILED: (
        BioExplorationErrorCode.ERR_EXPLORE_CLICK_FAILED.value,
        True,
        "RETRY_DISPATCH_EXPLORE",
    ),
    BioExplorationResult.ENTRY_RECOVERY_FAILED: (
        BioExplorationErrorCode.ERR_ENTRY_RECOVERY_FAILED.value,
        True,
        "RETRY_ENTRY_RECOVERY",
    ),
    BioExplorationResult.SCREEN_STABILIZATION_FAILED: (
        BioExplorationErrorCode.ERR_SCREEN_STABILIZATION_FAILED.value,
        True,
        "MANUAL_MODAL_DISMISS_AND_RETRY",
    ),
    BioExplorationResult.CANCELLED: (
        BioExplorationErrorCode.ERR_CANCELLED.value,
        True,
        "RESUME_OR_RESTART",
    ),
    BioExplorationResult.TECHNICAL_FAILURE: (
        BioExplorationErrorCode.ERR_TECHNICAL_FAILURE.value,
        False,
        "INSPECT_LOGS_AND_RESTART",
    ),
}


@dataclass
class BioExplorationTaskResult:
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
class BioExplorationConfig:
    """Strongly-typed configuration for Biochemical Exploration."""
    max_stabilize_attempts: int = 6
    max_exploration_rounds: int = 3
    max_refresh_attempts: int = 5
    mining_animation_delay_s: float = 2.0
    post_click_delay_s: float = 0.8
    threshold: float = 0.15
    tier_threshold: float = 0.25
    pattern_dir: str = "patterns/NewTasks"
    timeout_s: float = 60.0


@dataclass
class PatternData:
    """Pattern asset holder."""
    name: str
    ref_box: Tuple[Tuple[float, float], Tuple[float, float]]
    image: Optional[np.ndarray] = None


class BioExplorationTask:
    """
    Biochemical Exploration Task conforming to ADR-0005 programmatic contract.

    Lifecycle:
      1. ENTRY: verify / recover game screen to MAIN_CITY.
      2. STABILIZING_SCREEN: dismiss any promotional ads or modal banners.
      3. LOCATING_BIO_BUILDING: detect floating radar above Biochemical building.
      4. IN_EXPLORATION_PANEL: verify exploration panel is opened.
      5. CLAIMING_REWARDS: claim any previously completed rewards.
      6. EVALUATING_TIERS: inspect 3 mission slots (Purple > Blue > Green).
      7. REFRESHING_FREE: refresh missions strictly when free ('Miễn phí').
      8. DISPATCHING_EXPLORE: click explore button, wait animation, claim, dismiss popup.
      9. CLOSING_PANEL: send ESC and verify clean return to MAIN_CITY.
      10. COMPLETE: terminal outcome.
    """

    # 10 standard lifecycle states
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

    # Authoritative legal transitions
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

    # Domain step -> progress percentage for PROGRESS_UPDATED events
    _PROGRESS_PCT: Dict[str, float] = {
        "ENTRY": 5.0,
        "STABILIZING_SCREEN": 15.0,
        "LOCATING_BIO_BUILDING": 25.0,
        "IN_EXPLORATION_PANEL": 40.0,
        "CLAIMING_REWARDS": 50.0,
        "EVALUATING_TIERS": 65.0,
        "REFRESHING_FREE": 75.0,
        "DISPATCHING_EXPLORE": 85.0,
        "CLOSING_PANEL": 95.0,
        "COMPLETE": 100.0,
    }

    # Normalized bounding boxes for the 3 mission slots (Top, Middle, Bottom)
    SLOT_TIER_BOXES: List[Tuple[Tuple[float, float], Tuple[float, float]]] = [
        ((0.13, 0.3206), (0.245, 0.3926)),   # Slot 0 (Top)
        ((0.13, 0.5107), (0.2475, 0.5813)),  # Slot 1 (Middle)
        ((0.13, 0.7009), (0.24, 0.7730)),    # Slot 2 (Bottom)
    ]

    SLOT_EXPLORE_BOXES: List[Tuple[Tuple[float, float], Tuple[float, float]]] = [
        ((0.6825, 0.3176), (0.88, 0.3743)),  # Slot 0 (Top)
        ((0.6825, 0.5077), (0.88, 0.5644)),  # Slot 1 (Middle)
        ((0.6825, 0.6979), (0.88, 0.7546)),  # Slot 2 (Bottom)
    ]

    TIER_PURPLE = "PURPLE"
    TIER_BLUE = "BLUE"
    TIER_GREEN = "GREEN"
    TIER_UNKNOWN = "UNKNOWN"

    TIER_RANKS: Dict[str, int] = {
        TIER_PURPLE: 3,
        TIER_BLUE: 2,
        TIER_GREEN: 1,
        TIER_UNKNOWN: 0,
    }

    _MAX_EVENT_HISTORY = 200

    def __init__(
        self,
        adapter=None,
        config: Optional[BioExplorationConfig] = None,
        entry_recovery: Optional[EntryRecovery] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        on_state_change: Optional[Callable[[BioExplorationState, BioExplorationState], None]] = None,
        on_progress: Optional[Callable[[str, str], None]] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.adapter = adapter
        self.config = config or BioExplorationConfig()
        self.sleep_fn = sleep_fn
        self.on_state_change = on_state_change
        self.on_progress = on_progress
        self.on_event = on_event

        if entry_recovery is not None:
            self.entry_recovery = entry_recovery
        else:
            self.entry_recovery = EntryRecovery(
                adapter=self.adapter,
                pattern_dir="patterns",
                sleep_fn=self.sleep_fn,
            )

        # Internal state tracking
        self._state: BioExplorationState = BioExplorationState.UNKNOWN
        self._result: Optional[BioExplorationResult] = None
        self._is_running: bool = False
        self._cancelled: bool = False
        self._error: Optional[str] = None
        self._start_time: Optional[float] = None
        self._end_time: Optional[float] = None

        # Lifecycle & audit
        self.lifecycle_state: str = "CREATED"
        self._lifecycle_history: List[Dict[str, Any]] = []
        self.events: List[Dict[str, Any]] = []
        self._progress_pct: float = 0.0
        self._last_result: Optional[BioExplorationTaskResult] = None
        self._error_code: Optional[str] = None
        self._recoverable: Optional[bool] = None
        self._recovery_action: Optional[str] = None

        # Load patterns
        self.patterns: Dict[str, PatternData] = {}
        self._load_patterns()

        self._set_lifecycle("INITIALIZED", "INIT")
        self._set_lifecycle("READY", "SETUP_COMPLETE")

    @staticmethod
    def config_schema() -> Dict[str, Any]:
        """Expose BioExplorationConfig schema."""
        return {
            "max_stabilize_attempts": {
                "type": "integer",
                "default": 6,
                "description": "Maximum screen stabilization attempts",
            },
            "max_exploration_rounds": {
                "type": "integer",
                "default": 3,
                "description": "Maximum exploration dispatch rounds per run",
            },
            "max_refresh_attempts": {
                "type": "integer",
                "default": 5,
                "description": "Maximum free refresh attempts before selecting best available tier",
            },
            "mining_animation_delay_s": {
                "type": "number",
                "default": 2.0,
                "description": "Seconds to wait during mining animation before claiming",
            },
            "post_click_delay_s": {
                "type": "number",
                "default": 0.8,
                "description": "Cooldown delay in seconds after clicks",
            },
            "threshold": {
                "type": "number",
                "default": 0.15,
                "description": "Template match threshold for landmarks and buttons",
            },
            "tier_threshold": {
                "type": "number",
                "default": 0.25,
                "description": "Template match threshold for tier item badges",
            },
            "pattern_dir": {
                "type": "string",
                "default": "patterns/NewTasks",
                "description": "Directory containing biochemical landmarks and patterns",
            },
            "timeout_s": {
                "type": "number",
                "default": 60.0,
                "description": "Execution timeout in seconds",
            },
        }

    def _load_patterns(self) -> None:
        """Load pattern templates and bounding boxes from configured pattern_dir."""
        base_dir = os.path.dirname(os.path.abspath(__file__))
        pattern_dir = self.config.pattern_dir
        if not os.path.isabs(pattern_dir):
            pattern_dir = os.path.join(base_dir, pattern_dir)

        pattern_names = [
            "icon_bio_radar_floating",
            "title_bio_exploration",
            "title_bio_mining",
            "btn_bio_claim_reward",
            "btn_bio_explore",
            "btn_bio_refresh_free",
            "tier_item_purple",
            "tier_item_blue",
            "tier_item_green",
            "header_congrats_vi",
        ]

        for name in pattern_names:
            png_path = os.path.join(pattern_dir, f"{name}.png")
            pkl_path = os.path.join(pattern_dir, f"{name}.pickle")

            img = None
            if _HAS_CV2 and os.path.exists(png_path):
                # Preserve True-color BGR without conversion
                img = cv2.imread(png_path)

            ref_box = None
            if os.path.exists(pkl_path):
                try:
                    with open(pkl_path, "rb") as f:
                        data = pickle.load(f)
                    ref_box = data.get("ref_box") or data.get("click")
                except Exception as e:
                    print(f"[BioExplorationTask] Warning: error reading {pkl_path}: {e}")

            if ref_box is not None:
                self.patterns[name] = PatternData(name=name, ref_box=ref_box, image=img)

    def last_result(self) -> Optional[BioExplorationTaskResult]:
        """Return the structured result of the most recent run()."""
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
        """Record a lifecycle transition and emit a STATE_CHANGED event."""
        old_state = self.lifecycle_state
        if old_state == new_state:
            return True
        if new_state not in self._LIFECYCLE:
            print(f"[BioExplorationTask] Warning: unknown lifecycle state {new_state}")
            return False
        if not self._can_transition(old_state, new_state):
            print(
                f"[BioExplorationTask] Warning: illegal lifecycle transition "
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
            BioExplorationEventType.STATE_CHANGED.value,
            scope="LIFECYCLE",
            from_state=old_state,
            to_state=new_state,
            trigger=trigger,
            reason=reason,
        )
        return True

    def _ensure_lifecycle_running(self) -> None:
        """Normalize lifecycle up to RUNNING using legal transitions."""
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
        """Emit a typed event to history and optional on_event callback."""
        event: Dict[str, Any] = {"event_type": event_type, "timestamp": time.time()}
        event.update(payload)
        self.events.append(event)
        if len(self.events) > self._MAX_EVENT_HISTORY:
            del self.events[: len(self.events) - self._MAX_EVENT_HISTORY]
        if self.on_event is not None:
            try:
                self.on_event(event)
            except Exception as e:
                print(f"[BioExplorationTask] Warning: on_event callback error: {e}")

    def _build_task_result(
        self,
        success: bool,
        error_code: Optional[str],
        recoverable: Optional[bool],
        recovery_action: Optional[str],
    ) -> BioExplorationTaskResult:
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
        }
        summary = f"BioExploration result={result_value}, state={self._state.value}"
        if self._error:
            summary = f"{summary}, error={self._error}"
        return BioExplorationTaskResult(
            success=success,
            result_type=result_value or BioExplorationResult.TECHNICAL_FAILURE.value,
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
                self._result = BioExplorationResult.TECHNICAL_FAILURE
                if self._error is None:
                    self._error = "Run terminated without a result"

            success = self._result in (
                BioExplorationResult.SUCCESS,
                BioExplorationResult.EXPLORATION_DISPATCHED,
                BioExplorationResult.NO_EXPLORATION_AVAILABLE,
                BioExplorationResult.ALL_SLOTS_BUSY,
            )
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
            elif self._result is BioExplorationResult.CANCELLED:
                terminal = "CANCELLED"
            else:
                terminal = "FAILED"

            if self.lifecycle_state in ("RUNNING", "PAUSED"):
                self._set_lifecycle(terminal, "EVT_FINISHED", reason=error_code)

            if not success and error_code:
                self._emit_event(
                    BioExplorationEventType.ERROR.value,
                    error_code=error_code,
                    message=self._error or error_code,
                    recoverable=bool(recoverable),
                    recovery_action=recovery_action,
                    result_type=self._result.value,
                )
            self._emit_event(
                BioExplorationEventType.COMPLETED.value,
                success=success,
                summary=self._last_result.summary,
                result_type=self._last_result.result_type,
                error_code=error_code,
            )
        except Exception as e:
            print(f"[BioExplorationTask] Warning: result finalization error: {e}")

    def _set_state(self, new_state: BioExplorationState) -> None:
        """Update domain state and trigger state change callback."""
        old_state = self._state
        if old_state == new_state:
            return
        self._state = new_state
        if self.on_state_change is not None:
            try:
                self.on_state_change(old_state, new_state)
            except Exception as e:
                print(f"[BioExplorationTask] Warning: on_state_change callback error: {e}")
        self._emit_event(
            BioExplorationEventType.STATE_CHANGED.value,
            scope="DOMAIN",
            from_state=old_state.value,
            to_state=new_state.value,
        )

    def _update_progress(self, domain_step: str, message: str) -> None:
        """Record progress percentage and emit PROGRESS_UPDATED event."""
        pct = self._PROGRESS_PCT.get(domain_step, self._progress_pct)
        self._progress_pct = pct
        if self.on_progress is not None:
            try:
                self.on_progress(domain_step, message)
            except Exception as e:
                print(f"[BioExplorationTask] Warning: on_progress callback error: {e}")
        self._emit_event(
            BioExplorationEventType.PROGRESS_UPDATED.value,
            step=domain_step,
            progress_pct=pct,
            message=message,
        )

    def cancel(self) -> None:
        """Request cooperative cancellation."""
        self._cancelled = True
        self._is_running = False

    def is_running(self) -> bool:
        """Check if task is currently executing."""
        return self._is_running

    def status(self) -> Dict[str, Any]:
        """Inspect current state and telemetry snapshot."""
        elapsed = 0.0
        if self._start_time:
            end = self._end_time or time.time()
            elapsed = round(end - self._start_time, 3)

        return {
            "state": self._state.value,
            "result": self._result.value if self._result is not None else None,
            "lifecycle": self.lifecycle_state,
            "is_running": self._is_running,
            "cancelled": self._cancelled,
            "progress_pct": self._progress_pct,
            "error": self._error,
            "error_code": self._error_code,
            "recoverable": self._recoverable,
            "recovery_action": self._recovery_action,
            "elapsed_time": elapsed,
            "events_count": len(self.events),
            "last_result": self._last_result.as_dict() if self._last_result else None,
        }

    # -- Visual Processing & Interaction Helpers ----------------------------

    def _capture(self) -> Optional[np.ndarray]:
        """Capture screenshot preserving True-color BGR."""
        if self.entry_recovery is not None:
            shot = self.entry_recovery.capture_screenshot()
            if shot is not None:
                return shot
        if self.adapter is not None:
            if hasattr(self.adapter, "capture_screenshot"):
                return self.adapter.capture_screenshot()
            if hasattr(self.adapter, "capture_game_area"):
                return self.adapter.capture_game_area()
            if hasattr(self.adapter, "screencap"):
                return self.adapter.screencap()
        return None

    def _box_to_pixel(
        self,
        box: Tuple[Tuple[float, float], Tuple[float, float]],
        w: int,
        h: int,
    ) -> Tuple[int, int]:
        """Convert normalized box to pixel center."""
        (x1, y1), (x2, y2) = box
        cx = int(((x1 + x2) / 2.0) * w)
        cy = int(((y1 + y2) / 2.0) * h)
        return cx, cy

    def _click_box(self, box: Tuple[Tuple[float, float], Tuple[float, float]], screenshot: Optional[np.ndarray]) -> None:
        """Click the center of a normalized box."""
        if self.adapter is None:
            return
        w, h = 400, 652
        if screenshot is not None and len(screenshot.shape) >= 2:
            h, w = screenshot.shape[:2]
        cx, cy = self._box_to_pixel(box, w, h)
        if hasattr(self.adapter, "click"):
            self.adapter.click(cx, cy)

    def _press_esc(self) -> None:
        """Send a single ESC keyevent safely."""
        if self.entry_recovery is not None and hasattr(self.entry_recovery, "press_esc"):
            self.entry_recovery.press_esc()
            return
        if self.adapter is not None:
            if hasattr(self.adapter, "android_keyevent"):
                self.adapter.android_keyevent(4)
            elif hasattr(self.adapter, "send_key"):
                self.adapter.send_key("{ESC}")

    def _match_box(
        self,
        screenshot: np.ndarray,
        pattern: np.ndarray,
        box: Tuple[Tuple[float, float], Tuple[float, float]],
        threshold: float = 0.15,
    ) -> Tuple[bool, float]:
        """Match pattern against a cropped normalized region using TM_SQDIFF_NORMED in BGR."""
        if not _HAS_CV2 or screenshot is None or pattern is None:
            return False, 1.0

        h, w = screenshot.shape[:2]
        (x1, y1), (x2, y2) = box
        rx1 = max(0, min(int(x1 * w), w - 1))
        ry1 = max(0, min(int(y1 * h), h - 1))
        rx2 = max(rx1 + 1, min(int(x2 * w), w))
        ry2 = max(ry1 + 1, min(int(y2 * h), h))

        region = screenshot[ry1:ry2, rx1:rx2]
        if region.size == 0:
            return False, 1.0

        if region.shape[0] < pattern.shape[0] or region.shape[1] < pattern.shape[1]:
            try:
                region = cv2.resize(region, (pattern.shape[1], pattern.shape[0]))
            except Exception:
                return False, 1.0

        try:
            res = cv2.matchTemplate(region, pattern, cv2.TM_SQDIFF_NORMED)
            score = float(cv2.minMaxLoc(res)[0])
            return score <= threshold, score
        except Exception:
            return False, 1.0

    def _detect_pattern(
        self,
        name: str,
        screenshot: Optional[np.ndarray],
        threshold: Optional[float] = None,
    ) -> Tuple[bool, float]:
        """Detect a named pattern within its defined ref_box."""
        if screenshot is None or name not in self.patterns:
            return False, 1.0
        pat = self.patterns[name]
        if pat.image is None or pat.ref_box is None:
            return False, 1.0
        th = threshold if threshold is not None else self.config.threshold
        return self._match_box(screenshot, pat.image, pat.ref_box, threshold=th)

    def _detect_slot_tier(
        self,
        screenshot: np.ndarray,
        slot_idx: int,
    ) -> Tuple[str, float]:
        """
        Evaluate mission tier in given slot (0, 1, 2) by matching against Purple, Blue, Green templates.
        Returns: (tier_name, match_score)
        """
        if not _HAS_CV2 or screenshot is None or slot_idx < 0 or slot_idx >= len(self.SLOT_TIER_BOXES):
            return self.TIER_UNKNOWN, 1.0

        box = self.SLOT_TIER_BOXES[slot_idx]
        tier_patterns = [
            (self.TIER_PURPLE, "tier_item_purple"),
            (self.TIER_BLUE, "tier_item_blue"),
            (self.TIER_GREEN, "tier_item_green"),
        ]

        best_tier = self.TIER_UNKNOWN
        best_score = 1.0

        for tier_name, pat_name in tier_patterns:
            pat = self.patterns.get(pat_name)
            if pat is not None and pat.image is not None:
                _, score = self._match_box(screenshot, pat.image, box, threshold=self.config.tier_threshold)
                if score < best_score:
                    best_score = score
                    best_tier = tier_name

        if best_score <= self.config.tier_threshold:
            return best_tier, best_score
        return self.TIER_UNKNOWN, best_score

    def _is_slot_explorable(
        self,
        screenshot: np.ndarray,
        slot_idx: int,
    ) -> bool:
        """Check if explore button is available for a given slot."""
        if screenshot is None:
            return False
        pat = self.patterns.get("btn_bio_explore")
        if pat is None or pat.image is None:
            return True
        box = self.SLOT_EXPLORE_BOXES[slot_idx]
        is_match, _ = self._match_box(screenshot, pat.image, box, threshold=self.config.threshold)
        return is_match

    # -- Execution Orchestration --------------------------------------------

    def run(self) -> BioExplorationResult:
        """Execute the Biochemical Exploration workflow."""
        self._start_time = time.time()
        self._end_time = None
        self._is_running = True
        self._cancelled = False
        self._error = None
        self._result = None

        self._ensure_lifecycle_running()

        try:
            return self._execute_workflow()
        except Exception as e:
            self._error = f"Unhandled exception: {str(e)}"
            self._result = BioExplorationResult.TECHNICAL_FAILURE
            self._set_state(BioExplorationState.FAILED)
            return self._result
        finally:
            self._is_running = False
            self._end_time = time.time()
            self._finalize_run()

    def _execute_workflow(self) -> BioExplorationResult:
        """Inner workflow execution with bounded retries and fail-closed error handling."""
        # 1. ENTRY & Screen Stabilization
        self._set_state(BioExplorationState.ENTRY)
        self._update_progress("ENTRY", "Verifying initial state at MAIN_CITY")

        if self._cancelled:
            self._result = BioExplorationResult.CANCELLED
            return self._result

        self._set_state(BioExplorationState.STABILIZING_SCREEN)
        self._update_progress("STABILIZING_SCREEN", "Stabilizing screen and dismissing modal banners")

        ok, entry_state = self.entry_recovery.ensure_entry_state(EntryState.MAIN_CITY)
        if not ok or entry_state != EntryState.MAIN_CITY:
            self._error = f"Failed to ensure MAIN_CITY entry state (current: {entry_state})"
            self._result = BioExplorationResult.ENTRY_RECOVERY_FAILED
            self._set_state(BioExplorationState.FAILED)
            return self._result

        if hasattr(self.entry_recovery, "dismiss_all_popups"):
            self.entry_recovery.dismiss_all_popups(max_attempts=self.config.max_stabilize_attempts)

        if self._cancelled:
            self._result = BioExplorationResult.CANCELLED
            return self._result

        # 2. LOCATING BIO RADAR
        self._set_state(BioExplorationState.LOCATING_BIO_BUILDING)
        self._update_progress("LOCATING_BIO_BUILDING", "Scanning for floating radar on Biochemical Lab")

        screenshot = self._capture()
        has_radar, radar_score = self._detect_pattern("icon_bio_radar_floating", screenshot)

        if not has_radar:
            # Safe completion: no exploration available currently
            self._update_progress("COMPLETE", "No floating radar found; exploration is not available")
            self._result = BioExplorationResult.NO_EXPLORATION_AVAILABLE
            self._set_state(BioExplorationState.COMPLETE)
            return self._result

        # Radar found -> Click to open exploration panel
        pat_radar = self.patterns["icon_bio_radar_floating"]
        self._click_box(pat_radar.ref_box, screenshot)
        self.sleep_fn(self.config.post_click_delay_s)

        if self._cancelled:
            self._result = BioExplorationResult.CANCELLED
            return self._result

        # 3. VERIFY EXPLORATION PANEL OPEN
        self._set_state(BioExplorationState.IN_EXPLORATION_PANEL)
        self._update_progress("IN_EXPLORATION_PANEL", "Verifying exploration panel opened")

        panel_opened = False
        for _ in range(3):
            screenshot = self._capture()
            has_title, _ = self._detect_pattern("title_bio_exploration", screenshot)
            if has_title:
                panel_opened = True
                break
            self.sleep_fn(0.5)

        if not panel_opened:
            self._error = "Biochemical exploration panel failed to open"
            self._result = BioExplorationResult.PANEL_OPEN_FAILED
            self._set_state(BioExplorationState.FAILED)
            return self._result

        # 4. CLAIM OLD REWARDS IF PRESENT
        has_old_claim, _ = self._detect_pattern("btn_bio_claim_reward", screenshot)
        if has_old_claim:
            self._set_state(BioExplorationState.CLAIMING_REWARDS)
            self._update_progress("CLAIMING_REWARDS", "Claiming previously completed rewards")
            pat_claim = self.patterns["btn_bio_claim_reward"]
            self._click_box(pat_claim.ref_box, screenshot)
            self.sleep_fn(self.config.post_click_delay_s)

            # Dismiss congrats popup if shown
            screenshot = self._capture()
            has_congrats, _ = self._detect_pattern("header_congrats_vi", screenshot)
            if has_congrats:
                self._press_esc()
                self.sleep_fn(0.5)

        # 5. EXPLORATION ROUNDS (up to max_exploration_rounds)
        rounds_completed = 0

        for round_idx in range(self.config.max_exploration_rounds):
            if self._cancelled:
                self._result = BioExplorationResult.CANCELLED
                return self._result

            self._set_state(BioExplorationState.EVALUATING_TIERS)
            self._update_progress(
                "EVALUATING_TIERS",
                f"Starting round {round_idx + 1}/{self.config.max_exploration_rounds}: Evaluating mission tiers",
            )

            selected_slot = None
            selected_tier = None

            # Sub-loop for refreshing missions
            for refresh_attempt in range(self.config.max_refresh_attempts + 1):
                if self._cancelled:
                    self._result = BioExplorationResult.CANCELLED
                    return self._result

                screenshot = self._capture()

                # Evaluate all 3 slots
                slot_evals = []
                for i in range(len(self.SLOT_TIER_BOXES)):
                    is_explorable = self._is_slot_explorable(screenshot, i)
                    tier_name, score = self._detect_slot_tier(screenshot, i)
                    rank = self.TIER_RANKS.get(tier_name, 0)
                    slot_evals.append({
                        "slot": i,
                        "explorable": is_explorable,
                        "tier": tier_name,
                        "rank": rank,
                        "score": score,
                    })

                explorable_slots = [s for s in slot_evals if s["explorable"]]
                if not explorable_slots:
                    # No slots can be explored
                    break

                # Priority 1: Purple (Tím) -> Select immediately
                purple_candidates = [s for s in explorable_slots if s["tier"] == self.TIER_PURPLE]
                if purple_candidates:
                    selected_slot = purple_candidates[0]["slot"]
                    selected_tier = self.TIER_PURPLE
                    break

                # No Purple: Check if free refresh is available ('Miễn phí')
                has_free_refresh, _ = self._detect_pattern("btn_bio_refresh_free", screenshot)
                if has_free_refresh and refresh_attempt < self.config.max_refresh_attempts:
                    # Refreshing strictly free
                    self._set_state(BioExplorationState.REFRESHING_FREE)
                    self._update_progress(
                        "REFRESHING_FREE",
                        f"Free refresh attempt {refresh_attempt + 1}: Clicking free refresh button",
                    )
                    pat_refresh = self.patterns["btn_bio_refresh_free"]
                    self._click_box(pat_refresh.ref_box, screenshot)
                    self.sleep_fn(self.config.post_click_delay_s)
                    self._set_state(BioExplorationState.EVALUATING_TIERS)
                    continue
                else:
                    # STRICT SAFETY RULE: DO NOT click refresh if not free (never spend gold/diamonds)
                    # Fallback to highest available tier: Blue > Green > first explorable
                    explorable_slots.sort(key=lambda s: s["rank"], reverse=True)
                    best_slot = explorable_slots[0]
                    selected_slot = best_slot["slot"]
                    selected_tier = best_slot["tier"]
                    break

            if selected_slot is None:
                # No slot available to dispatch
                break

            # Dispatch chosen slot
            self._set_state(BioExplorationState.DISPATCHING_EXPLORE)
            self._update_progress(
                "DISPATCHING_EXPLORE",
                f"Dispatching exploration on slot {selected_slot} (Tier: {selected_tier})",
            )

            box_explore = self.SLOT_EXPLORE_BOXES[selected_slot]
            self._click_box(box_explore, screenshot)
            self.sleep_fn(self.config.post_click_delay_s)

            if self._cancelled:
                self._result = BioExplorationResult.CANCELLED
                return self._result

            # Mining animation and reward claiming
            screenshot = self._capture()
            has_mining, _ = self._detect_pattern("title_bio_mining", screenshot)

            # Wait for mining animation (prompt: "chờ 2.0s animation")
            self.sleep_fn(self.config.mining_animation_delay_s)

            # Claim reward
            screenshot = self._capture()
            self._detect_pattern("btn_bio_claim_reward", screenshot)
            pat_claim = self.patterns.get("btn_bio_claim_reward")
            if pat_claim is not None:
                self._click_box(pat_claim.ref_box, screenshot)
                self.sleep_fn(self.config.post_click_delay_s)

            # Close congrats modal using ESC
            screenshot = self._capture()
            has_congrats, _ = self._detect_pattern("header_congrats_vi", screenshot)
            if has_congrats:
                self._press_esc()
                self.sleep_fn(0.5)
                # Verify congrats closed
                screenshot = self._capture()
                if self._detect_pattern("header_congrats_vi", screenshot)[0]:
                    self._press_esc()
                    self.sleep_fn(0.5)

            rounds_completed += 1

        # 6. CLOSING PANEL & RECOVERING TO MAIN_CITY
        self._set_state(BioExplorationState.CLOSING_PANEL)
        self._update_progress("CLOSING_PANEL", "Closing exploration panel via ESC and restoring MAIN_CITY")

        self._press_esc()
        self.sleep_fn(1.0)

        ok, entry_state = self.entry_recovery.ensure_entry_state(EntryState.MAIN_CITY)
        if not ok or entry_state != EntryState.MAIN_CITY:
            self._error = "Failed to restore MAIN_CITY entry state after closing panel"
            self._result = BioExplorationResult.ENTRY_RECOVERY_FAILED
            self._set_state(BioExplorationState.FAILED)
            return self._result

        if rounds_completed > 0:
            self._result = BioExplorationResult.EXPLORATION_DISPATCHED
        else:
            self._result = BioExplorationResult.ALL_SLOTS_BUSY

        self._set_state(BioExplorationState.COMPLETE)
        self._update_progress("COMPLETE", f"Completed {rounds_completed} exploration round(s)")
        return self._result
