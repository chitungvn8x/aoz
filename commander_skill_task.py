"""
commander_skill_task.py - Commander Skill Harvest Automation Task for AOZ.

Automates the activation of the Commander's "Harvest" (Bội Thu Tài Nguyên) skill:
1. Verifies/stabilizes UI at MAIN_CITY.
2. Checks if commander skill shortcut is ready (btn_commander_skill_ready with red dot).
3. If on cooldown: terminates immediately with SKILL_ON_COOLDOWN.
4. If ready: opens drawer (title_commander_skills), selects Harvest skill (icon_skill_harvest),
   clicks Use (btn_skill_use), waits for congrats popup (header_congrats_vi),
   closes popup and drawer via ESC, and verifies recovery back to MAIN_CITY.
5. Strict Safety: NEVER SPENDS GOLD OR DIAMONDS. Fail-closed on recharge/gold prompts.
6. Preserves True-color BGR for all template operations.

Adheres to ADR-0005 Programmatic Application Integration Contract:
  - Strongly typed CommanderSkillConfig dataclass
  - Standard CommanderSkillState and CommanderSkillResult enums
  - 10 standard lifecycle states with strict state transition validation
  - Public contract methods: __init__, run, cancel, pause, resume, status, is_running, last_result
  - Structured CommanderSkillTaskResult via last_result() and status()["last_result"]
  - ERR-CS-* error taxonomy (CommanderSkillErrorCode)
  - Application-contract events (CommanderSkillEventType)
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import os
import pickle
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

from entry_recovery import EntryRecovery, EntryState


class CommanderSkillState(Enum):
    """Domain execution states for the Commander Skill Harvest task."""
    ENTRY = "ENTRY"
    STABILIZING_SCREEN = "STABILIZING_SCREEN"
    CHECKING_SKILL_READY = "CHECKING_SKILL_READY"
    OPENING_SKILL_DRAWER = "OPENING_SKILL_DRAWER"
    SELECTING_HARVEST_SKILL = "SELECTING_HARVEST_SKILL"
    ACTIVATING_SKILL = "ACTIVATING_SKILL"
    CLOSING_DRAWER = "CLOSING_DRAWER"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class CommanderSkillResult(Enum):
    """Terminal outcomes for the Commander Skill Harvest task."""
    SKILL_ACTIVATED = "SKILL_ACTIVATED"
    SKILL_ON_COOLDOWN = "SKILL_ON_COOLDOWN"
    DRAWER_OPEN_FAILED = "DRAWER_OPEN_FAILED"
    SKILL_NOT_FOUND = "SKILL_NOT_FOUND"
    USE_BUTTON_NOT_AVAILABLE = "USE_BUTTON_NOT_AVAILABLE"
    ENTRY_RECOVERY_FAILED = "ENTRY_RECOVERY_FAILED"
    CANCELLED = "CANCELLED"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"


class CommanderSkillEventType(Enum):
    """Typed application-observable event names."""
    STATE_CHANGED = "STATE_CHANGED"
    PROGRESS_UPDATED = "PROGRESS_UPDATED"
    WARNING = "WARNING"
    ERROR = "ERROR"
    COMPLETED = "COMPLETED"


class CommanderSkillErrorCode(Enum):
    """Standard ERR-CS-* error taxonomy (pattern ^ERR-CS-[A-Z0-9_-]+$)."""
    ERR_CS_ENTRY_RECOVERY_FAILED = "ERR-CS-ENTRY-RECOVERY-FAILED"
    ERR_CS_DRAWER_OPEN_FAILED = "ERR-CS-DRAWER-OPEN-FAILED"
    ERR_CS_SKILL_NOT_FOUND = "ERR-CS-SKILL-NOT-FOUND"
    ERR_CS_USE_BUTTON_NOT_AVAILABLE = "ERR-CS-USE-BUTTON-NOT-AVAILABLE"
    ERR_CS_CONFIRM_OR_DIAMOND_REQUIRED = "ERR-CS-CONFIRM-OR-DIAMOND-REQUIRED"
    ERR_CS_CANCELLED = "ERR-CS-CANCELLED"
    ERR_CS_TECHNICAL_FAILURE = "ERR-CS-TECHNICAL-FAILURE"


# Terminal CommanderSkillResult -> (error_code, recoverable, recovery_action)
_RESULT_ERROR_INFO: Dict[CommanderSkillResult, Tuple[Optional[str], Optional[bool], Optional[str]]] = {
    CommanderSkillResult.SKILL_ACTIVATED: (None, None, None),
    CommanderSkillResult.SKILL_ON_COOLDOWN: (None, None, None),
    CommanderSkillResult.DRAWER_OPEN_FAILED: (
        CommanderSkillErrorCode.ERR_CS_DRAWER_OPEN_FAILED.value,
        True,
        "RETRY_OPEN_DRAWER",
    ),
    CommanderSkillResult.SKILL_NOT_FOUND: (
        CommanderSkillErrorCode.ERR_CS_SKILL_NOT_FOUND.value,
        False,
        "INSPECT_SKILL_LIST",
    ),
    CommanderSkillResult.USE_BUTTON_NOT_AVAILABLE: (
        CommanderSkillErrorCode.ERR_CS_USE_BUTTON_NOT_AVAILABLE.value,
        False,
        "CHECK_COOLDOWN_OR_REQUIREMENTS",
    ),
    CommanderSkillResult.ENTRY_RECOVERY_FAILED: (
        CommanderSkillErrorCode.ERR_CS_ENTRY_RECOVERY_FAILED.value,
        True,
        "RETRY_ENTRY_RECOVERY",
    ),
    CommanderSkillResult.CANCELLED: (
        CommanderSkillErrorCode.ERR_CS_CANCELLED.value,
        True,
        "RESUME_OR_RESTART",
    ),
    CommanderSkillResult.TECHNICAL_FAILURE: (
        CommanderSkillErrorCode.ERR_CS_TECHNICAL_FAILURE.value,
        False,
        "INSPECT_LOGS_AND_RESTART",
    ),
}


@dataclass
class CommanderSkillTaskResult:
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
class CommanderSkillConfig:
    """Strongly-typed configuration for Commander Skill Harvest."""
    pattern_dir: str = "patterns"
    max_stabilize_attempts: int = 6
    ready_threshold: float = 0.42
    title_threshold: float = 0.30
    harvest_threshold: float = 0.20
    use_btn_threshold: float = 0.20
    congrats_threshold: float = 0.20
    max_wait_drawer_s: float = 3.0
    max_wait_congrats_s: float = 4.0
    post_click_delay_s: float = 0.5
    timeout_s: float = 30.0
    require_red_dot: bool = True


@dataclass
class PatternLandmark:
    """Landmark pattern representation preserving True-color BGR and reference boxes."""
    name: str
    pattern: np.ndarray
    ref_box: Tuple[Tuple[float, float], Tuple[float, float]]
    click_coords: Optional[Tuple[float, float]] = None

    def match(
        self,
        screenshot: np.ndarray,
        threshold: float = 0.30,
        roi_padding: float = 0.05,
    ) -> Tuple[bool, float, Tuple[int, int]]:
        """
        Match landmark template against screenshot within padded ROI around ref_box.
        Preserves True-color BGR and supports adaptive anchoring across screen ratios.
        Returns: (matched, min_score, (click_x, click_y))
        """
        if screenshot is None or self.pattern is None:
            return False, 1.0, (0, 0)

        sh, sw = screenshot.shape[:2]
        th, tw = self.pattern.shape[:2]

        # Convert normalized ref_box to pixel coordinates with Anchor adaptation if sh != 652
        if sh != 652:
            try:
                from roi_adapter import adapt_box_pixel, get_anchor_for_frame
                anchor = get_anchor_for_frame(self.name, self.ref_box)
                (bx1, by1), (bx2, by2) = adapt_box_pixel(self.ref_box, sw, sh, anchor=anchor)
            except Exception:
                bx1 = max(0, min(int(self.ref_box[0][0] * sw), sw - 1))
                by1 = max(0, min(int(self.ref_box[0][1] * sh), sh - 1))
                bx2 = max(bx1 + 1, min(int(self.ref_box[1][0] * sw), sw))
                by2 = max(by1 + 1, min(int(self.ref_box[1][1] * sh), sh))
        else:
            bx1 = max(0, min(int(self.ref_box[0][0] * sw), sw - 1))
            by1 = max(0, min(int(self.ref_box[0][1] * sh), sh - 1))
            bx2 = max(bx1 + 1, min(int(self.ref_box[1][0] * sw), sw))
            by2 = max(by1 + 1, min(int(self.ref_box[1][1] * sh), sh))

        # Default fallback click point
        if self.click_coords:
            if sh != 652:
                try:
                    from roi_adapter import adapt_box_center, get_anchor_for_frame
                    anchor = get_anchor_for_frame(self.name, self.ref_box)
                    def_click_x, def_click_y = adapt_box_center(self.ref_box, sw, sh, anchor=anchor)
                except Exception:
                    def_click_x = int(self.click_coords[0] * sw)
                    def_click_y = int(self.click_coords[1] * sh)
            else:
                def_click_x = int(self.click_coords[0] * sw)
                def_click_y = int(self.click_coords[1] * sh)
        else:
            def_click_x = (bx1 + bx2) // 2
            def_click_y = (by1 + by2) // 2

        # Expanded ROI
        pad_x = int(sw * roi_padding)
        pad_y = int(sh * roi_padding)
        rx1 = max(0, bx1 - pad_x)
        ry1 = max(0, by1 - pad_y)
        rx2 = min(sw, bx2 + pad_x)
        ry2 = min(sh, by2 + pad_y)

        roi = screenshot[ry1:ry2, rx1:rx2]

        if roi.shape[0] < th or roi.shape[1] < tw:
            region = screenshot[by1:by2, bx1:bx2]
            if region.shape[0] != th or region.shape[1] != tw:
                try:
                    region = cv2.resize(region, (tw, th))
                except Exception:
                    return False, 1.0, (def_click_x, def_click_y)
            res = cv2.matchTemplate(region, self.pattern, cv2.TM_SQDIFF_NORMED)
            score = float(res[0][0])
            if score <= threshold:
                return True, score, (def_click_x, def_click_y)
            if len(region.shape) == 3 and region.shape[2] == 3:
                try:
                    res_sw = cv2.matchTemplate(cv2.cvtColor(region, cv2.COLOR_BGR2RGB), self.pattern, cv2.TM_SQDIFF_NORMED)
                    score_sw = float(res_sw[0][0])
                    if score_sw <= threshold or score_sw < score:
                        return score_sw <= threshold, score_sw, (def_click_x, def_click_y)
                except Exception:
                    pass
            return False, score, (def_click_x, def_click_y)

        res = cv2.matchTemplate(roi, self.pattern, cv2.TM_SQDIFF_NORMED)
        min_val, _, min_loc, _ = cv2.minMaxLoc(res)
        score = float(min_val)
        matched = score <= threshold
        click_x = rx1 + min_loc[0] + tw // 2
        click_y = ry1 + min_loc[1] + th // 2
        if matched:
            return True, score, (click_x, click_y)

        # Dual-color resilience fallback
        if len(roi.shape) == 3 and roi.shape[2] == 3:
            try:
                roi_sw = cv2.cvtColor(roi, cv2.COLOR_BGR2RGB)
                res_sw = cv2.matchTemplate(roi_sw, self.pattern, cv2.TM_SQDIFF_NORMED)
                min_val_sw, _, min_loc_sw, _ = cv2.minMaxLoc(res_sw)
                score_sw = float(min_val_sw)
                if score_sw <= threshold or score_sw < score:
                    click_x_sw = rx1 + min_loc_sw[0] + tw // 2
                    click_y_sw = ry1 + min_loc_sw[1] + th // 2
                    return score_sw <= threshold, score_sw, (click_x_sw, click_y_sw)
            except Exception:
                pass

        return False, score, (click_x, click_y)


class CommanderSkillTask:
    """
    Commander Skill Harvest Task conforming to ADR-0005 programmatic contract.
    """

    # 10 standard task lifecycle states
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

    # Domain step -> progress percentage
    _PROGRESS_PCT: Dict[str, float] = {
        "ENTRY": 10.0,
        "STABILIZING_SCREEN": 20.0,
        "CHECKING_SKILL_READY": 35.0,
        "OPENING_SKILL_DRAWER": 50.0,
        "SELECTING_HARVEST_SKILL": 65.0,
        "ACTIVATING_SKILL": 80.0,
        "CLOSING_DRAWER": 90.0,
        "COMPLETE": 100.0,
    }

    _MAX_EVENT_HISTORY = 200

    def __init__(
        self,
        adapter=None,
        config: Optional[CommanderSkillConfig] = None,
        entry_recovery: Optional[EntryRecovery] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        on_state_change: Optional[Callable[[CommanderSkillState, CommanderSkillState], None]] = None,
        on_progress: Optional[Callable[[str, str], None]] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.adapter = adapter
        self.config = config or CommanderSkillConfig()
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

        # Internal state tracking
        self._state: CommanderSkillState = CommanderSkillState.UNKNOWN
        self._result: Optional[CommanderSkillResult] = None
        self._is_running: bool = False
        self._cancelled: bool = False
        self._paused: bool = False
        self._error: Optional[str] = None
        self._start_time: Optional[float] = None
        self._end_time: Optional[float] = None

        # Application-contract substance
        self.lifecycle_state: str = "CREATED"
        self._lifecycle_history: List[Dict[str, Any]] = []
        self.events: List[Dict[str, Any]] = []
        self._progress_pct: float = 0.0
        self._last_result: Optional[CommanderSkillTaskResult] = None
        self._error_code: Optional[str] = None
        self._recoverable: Optional[bool] = None
        self._recovery_action: Optional[str] = None

        # Landmarks storage
        self.landmarks: Dict[str, Optional[PatternLandmark]] = {}
        self._load_landmarks()

        # Lifecycle transition to INITIALIZED and READY
        self._set_lifecycle("INITIALIZED", "INIT_DONE")
        self._set_lifecycle("READY", "INIT_DONE")

    def _load_landmarks(self) -> None:
        """Load pattern landmarks from pattern_dir."""
        landmark_names = [
            "btn_commander_skill_ready",
            "title_commander_skills",
            "icon_skill_harvest",
            "btn_skill_use",
            "header_congrats_vi",
        ]

        for name in landmark_names:
            self.landmarks[name] = self._load_single_landmark(name)

    def _load_single_landmark(self, name: str) -> Optional[PatternLandmark]:
        """Locate and load .png and .pickle for a landmark."""
        candidates = [
            os.path.join(self.config.pattern_dir, "NewTasks", name),
            os.path.join(self.config.pattern_dir, name),
            os.path.join("patterns", "NewTasks", name),
            os.path.join("patterns", name),
        ]

        png_path = None
        pickle_path = None

        for prefix in candidates:
            p_png = f"{prefix}.png"
            p_pkl = f"{prefix}.pickle"
            if os.path.exists(p_png) and os.path.exists(p_pkl):
                png_path = p_png
                pickle_path = p_pkl
                break

        if not png_path or not pickle_path:
            return None

        # Load image strictly preserving True-color BGR
        img = cv2.imread(png_path, cv2.IMREAD_COLOR)
        if img is None:
            return None

        try:
            with open(pickle_path, "rb") as f:
                data = pickle.load(f)
        except Exception:
            return None

        ref_box = None
        if "ref_box" in data:
            ref_box = data["ref_box"]
        elif "rectangles" in data:
            boxes = data["rectangles"]
            if "ref" in boxes:
                ref_box = boxes["ref"]
            else:
                first_k = next(iter(boxes))
                ref_box = boxes[first_k]

        if not ref_box:
            return None

        click_coords = None
        if "click" in data:
            c = data["click"]
            if isinstance(c, (tuple, list)) and len(c) == 2:
                if isinstance(c[0], (tuple, list)):
                    # Box ((x1, y1), (x2, y2))
                    click_coords = (
                        (c[0][0] + c[1][0]) / 2.0,
                        (c[0][1] + c[1][1]) / 2.0,
                    )
                else:
                    click_coords = (float(c[0]), float(c[1]))
        if not click_coords:
            click_coords = (
                (ref_box[0][0] + ref_box[1][0]) / 2.0,
                (ref_box[0][1] + ref_box[1][1]) / 2.0,
            )

        return PatternLandmark(
            name=name,
            pattern=img,
            ref_box=ref_box,
            click_coords=click_coords,
        )

    # -- Application contract methods ---------------------------------------

    @staticmethod
    def config_schema() -> Dict[str, Any]:
        """Expose CommanderSkillConfig schema."""
        return {
            "pattern_dir": {
                "type": "string",
                "default": "patterns",
                "description": "Base directory containing pattern templates",
            },
            "max_stabilize_attempts": {
                "type": "integer",
                "default": 6,
                "description": "Maximum stabilization attempts before fail-closed",
            },
            "ready_threshold": {
                "type": "number",
                "default": 0.42,
                "description": "Match threshold for btn_commander_skill_ready (SQDIFF_NORMED)",
            },
            "title_threshold": {
                "type": "number",
                "default": 0.30,
                "description": "Match threshold for title_commander_skills",
            },
            "harvest_threshold": {
                "type": "number",
                "default": 0.20,
                "description": "Match threshold for icon_skill_harvest",
            },
            "use_btn_threshold": {
                "type": "number",
                "default": 0.20,
                "description": "Match threshold for btn_skill_use",
            },
            "congrats_threshold": {
                "type": "number",
                "default": 0.20,
                "description": "Match threshold for header_congrats_vi",
            },
            "max_wait_drawer_s": {
                "type": "number",
                "default": 3.0,
                "description": "Max seconds to wait for drawer to open",
            },
            "max_wait_congrats_s": {
                "type": "number",
                "default": 4.0,
                "description": "Max seconds to wait for congrats popup",
            },
            "post_click_delay_s": {
                "type": "number",
                "default": 0.5,
                "description": "Delay in seconds after click actions",
            },
            "timeout_s": {
                "type": "number",
                "default": 30.0,
                "description": "Task overall timeout ceiling in seconds",
            },
            "require_red_dot": {
                "type": "boolean",
                "default": True,
                "description": "Verify red notification badge pixels on ready button",
            },
        }

    def status(self) -> Dict[str, Any]:
        """Report full task state dictionary."""
        return {
            "state": self._state.value,
            "result": self._result.value if self._result else None,
            "lifecycle": self.lifecycle_state,
            "lifecycle_history": list(self._lifecycle_history),
            "is_running": self._is_running,
            "progress_pct": self._progress_pct,
            "error": self._error,
            "last_result": self._last_result.as_dict() if self._last_result else None,
        }

    def is_running(self) -> bool:
        """Report whether task execution is active."""
        return self._is_running

    def last_result(self) -> Optional[CommanderSkillTaskResult]:
        """Return the structured result of the most recent run(), if any."""
        return self._last_result

    def cancel(self) -> None:
        """Request cooperative task cancellation."""
        self._cancelled = True
        if self._is_running and self.lifecycle_state in ("RUNNING", "PAUSED"):
            self._set_lifecycle("CANCELLED", "CMD_CANCEL")

    def pause(self) -> None:
        """Request cooperative task pause."""
        if self._is_running and self.lifecycle_state == "RUNNING":
            self._paused = True
            self._set_lifecycle("PAUSED", "CMD_PAUSE")

    def resume(self) -> None:
        """Resume task execution from paused state."""
        if self._paused and self.lifecycle_state == "PAUSED":
            self._paused = False
            self._set_lifecycle("RUNNING", "CMD_RESUME")

    @classmethod
    def _can_transition(cls, current: str, target: str) -> bool:
        return target in cls._ALLOWED_TRANSITIONS.get(current, ())

    def _set_lifecycle(
        self,
        new_state: str,
        trigger: str,
        reason: Optional[str] = None,
    ) -> bool:
        """Record lifecycle transition and emit STATE_CHANGED event."""
        old_state = self.lifecycle_state
        if old_state == new_state:
            return True
        if new_state not in self._LIFECYCLE:
            return False
        if not self._can_transition(old_state, new_state):
            print(f"[CommanderSkillTask] Warning: illegal transition {old_state} -> {new_state} ({trigger})")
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
            CommanderSkillEventType.STATE_CHANGED.value,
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
        """Append a typed contract event and invoke on_event callback."""
        event: Dict[str, Any] = {"event_type": event_type, "timestamp": time.time()}
        event.update(payload)
        self.events.append(event)
        if len(self.events) > self._MAX_EVENT_HISTORY:
            del self.events[: len(self.events) - self._MAX_EVENT_HISTORY]
        if self.on_event is not None:
            try:
                self.on_event(event)
            except Exception as e:
                print(f"[CommanderSkillTask] Warning: on_event callback error: {e}")

    def _set_state(self, new_state: CommanderSkillState) -> None:
        """Update domain state and invoke transition callback."""
        old_state = self._state
        self._state = new_state
        if old_state != new_state:
            self._emit_event(
                CommanderSkillEventType.STATE_CHANGED.value,
                scope="DOMAIN",
                from_state=old_state.value,
                to_state=new_state.value,
            )
        if self.on_state_change is not None and old_state != new_state:
            try:
                self.on_state_change(old_state, new_state)
            except Exception as e:
                print(f"[CommanderSkillTask] Warning: on_state_change error: {e}")

    def _report_progress(self, step: str, message: str) -> None:
        """Emit progress update event and callback."""
        pct = self._PROGRESS_PCT.get(step, self._progress_pct)
        self._progress_pct = pct
        self._emit_event(
            CommanderSkillEventType.PROGRESS_UPDATED.value,
            step=step,
            progress_pct=pct,
            message=message,
        )
        if self.on_progress is not None:
            try:
                self.on_progress(step, message)
            except Exception as e:
                print(f"[CommanderSkillTask] Warning: on_progress error: {e}")

    def _build_task_result(
        self,
        success: bool,
        error_code: Optional[str],
        recoverable: Optional[bool],
        recovery_action: Optional[str],
    ) -> CommanderSkillTaskResult:
        result_value = self._result.value if self._result is not None else None
        elapsed = round(
            (self._end_time - self._start_time) if self._start_time and self._end_time else 0.0, 3
        )
        payload: Dict[str, Any] = {
            "state": self._state.value,
            "domain_result": result_value,
            "lifecycle": self.lifecycle_state,
            "error": self._error,
            "cancelled": self._cancelled,
            "elapsed_time": elapsed,
        }
        summary = f"CommanderSkill result={result_value}, state={self._state.value}"
        if self._error:
            summary = f"{summary}, error={self._error}"

        return CommanderSkillTaskResult(
            success=success,
            result_type=result_value or CommanderSkillResult.TECHNICAL_FAILURE.value,
            payload=payload,
            summary=summary,
            error_code=error_code,
            recoverable=recoverable,
            recovery_action=recovery_action,
        )

    def _finalize_run(self) -> None:
        """Finalize execution result, lifecycle, and terminal events."""
        try:
            if self._result is None:
                self._result = CommanderSkillResult.TECHNICAL_FAILURE
                if self._error is None:
                    self._error = "Run terminated without explicit result"

            # Both SKILL_ACTIVATED and SKILL_ON_COOLDOWN are successful completions
            success = self._result in (
                CommanderSkillResult.SKILL_ACTIVATED,
                CommanderSkillResult.SKILL_ON_COOLDOWN,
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
            elif self._result is CommanderSkillResult.CANCELLED:
                terminal = "CANCELLED"
            else:
                terminal = "FAILED"

            if self.lifecycle_state in ("RUNNING", "PAUSED"):
                self._set_lifecycle(terminal, "EVT_FINISHED", reason=error_code)

            if not success and error_code:
                self._emit_event(
                    CommanderSkillEventType.ERROR.value,
                    error_code=error_code,
                    message=self._error or error_code,
                    recoverable=bool(recoverable),
                    recovery_action=recovery_action,
                    result_type=self._result.value,
                )

            self._emit_event(
                CommanderSkillEventType.COMPLETED.value,
                success=success,
                summary=self._last_result.summary,
                result_type=self._last_result.result_type,
                error_code=error_code,
            )
        except Exception as e:
            print(f"[CommanderSkillTask] Warning: result finalization error: {e}")

    # -- Safe interaction helpers -------------------------------------------

    def _capture_screenshot(self) -> Optional[np.ndarray]:
        """Capture screenshot preserving True-color BGR."""
        if self.entry_recovery is not None:
            img = self.entry_recovery.capture_screenshot()
            if img is not None:
                return img
        if self.adapter is not None:
            for method in ("capture_game_area", "capture", "capture_screenshot", "screencap"):
                fn = getattr(self.adapter, method, None)
                if callable(fn):
                    img = fn()
                    if img is not None:
                        return img
        return None

    def _click(self, x: int, y: int) -> None:
        """Click at coordinate via adapter."""
        if self.adapter is not None and hasattr(self.adapter, "click"):
            self.adapter.click(int(x), int(y))

    def _press_esc(self) -> None:
        """Send safe ESC / android keyevent 4 to emulator."""
        if self.entry_recovery is not None:
            self.entry_recovery.press_esc()
        elif self.adapter is not None:
            if hasattr(self.adapter, "android_keyevent"):
                self.adapter.android_keyevent(4)
            elif hasattr(self.adapter, "send_key"):
                self.adapter.send_key("{ESC}")

    def _check_skill_ready(self, screenshot: np.ndarray) -> Tuple[bool, float, Tuple[int, int]]:
        """
        Check if Commander Skill button is ready (btn_commander_skill_ready with red notification dot).
        Returns: (is_ready, score, click_coords)
        """
        lm = self.landmarks.get("btn_commander_skill_ready")
        if lm is None or screenshot is None:
            return False, 1.0, (0, 0)

        effective_threshold = max(self.config.ready_threshold, 0.42) if self.config.require_red_dot else self.config.ready_threshold
        matched, score, (cx, cy) = lm.match(screenshot, threshold=effective_threshold)
        if not matched:
            return False, score, (cx, cy)

        if self.config.require_red_dot:
            # Check red notification badge pixels in crop around button top-right
            th, tw = lm.pattern.shape[:2]
            top_y = max(0, cy - th // 2)
            left_x = max(0, cx - tw // 2)
            crop = screenshot[top_y:top_y + th, left_x:left_x + tw]
            if crop.shape[0] >= 15 and crop.shape[1] >= 35:
                badge_roi = crop[0:15, 25:crop.shape[1]]
                # Red in BGR (ch2=R, ch1=G, ch0=B)
                red_bgr = int(np.sum(
                    (badge_roi[:, :, 2] > 150) &
                    (badge_roi[:, :, 1] < 100) &
                    (badge_roi[:, :, 0] < 100)
                ))
                # Red in RGB (ch0=R, ch1=G, ch2=B)
                red_rgb = int(np.sum(
                    (badge_roi[:, :, 0] > 150) &
                    (badge_roi[:, :, 1] < 100) &
                    (badge_roi[:, :, 2] < 100)
                ))
                red_pixels = max(red_bgr, red_rgb)
                if red_pixels < 12:
                    # Missing red dot -> on cooldown
                    return False, score, (cx, cy)

        return True, score, (cx, cy)

    def _check_diamond_or_recharge_prompt(self, screenshot: np.ndarray) -> bool:
        """
        Safety check: Detect diamond/gold spending or recharge modals.
        TUYỆT ĐỐI KHÔNG DÙNG VÀNG HOẶC KIM CƯƠNG ĐỂ LÀM MỚI COOLDOWN.
        """
        if screenshot is None:
            return False

        # If a close_x button from Shared exists alongside dialog headers
        if self.entry_recovery is not None:
            close_pt = self.entry_recovery.find_close_x_button(screenshot)
            if close_pt is not None:
                # Modal present; if it is not congrats header, it could be a purchase/cooldown modal
                h_cong = self.landmarks.get("header_congrats_vi")
                if h_cong:
                    c_match, _, _ = h_cong.match(screenshot, threshold=self.config.congrats_threshold)
                    if not c_match:
                        return True
        return False

    def _check_harvest_cooldown_started(self, screenshot: np.ndarray) -> bool:
        """Confirm activation when Phone UI shows a cooldown instead of Congrats.

        On the 400x822 phone layout, a successful Harvest activation can return
        directly to the skill drawer.  Require three independent signals so this
        fallback cannot turn an arbitrary post-click screen into a success:
        the drawer title is still present, the Harvest icon remains at its known
        location with its ready badge removed, and bright cooldown text appears
        immediately below the icon.
        """
        if screenshot is None:
            return False

        title_lm = self.landmarks.get("title_commander_skills")
        harvest_lm = self.landmarks.get("icon_skill_harvest")
        if title_lm is None or harvest_lm is None:
            return False

        title_match, _, _ = title_lm.match(
            screenshot, threshold=self.config.title_threshold
        )
        if not title_match:
            return False

        # Badge removal changes the icon crop enough to score above the normal
        # ready-icon threshold (observed 0.354 versus 0.165 while ready).
        icon_match, _, (cx, cy) = harvest_lm.match(screenshot, threshold=0.45)
        if not icon_match:
            return False

        th, tw = harvest_lm.pattern.shape[:2]
        top_y = max(0, cy - th // 2)
        left_x = max(0, cx - tw // 2)
        crop = screenshot[top_y:top_y + th, left_x:left_x + tw]
        if crop.shape[0] < 18 or crop.shape[1] < 18:
            return False

        badge_roi = crop[0:18, max(0, crop.shape[1] - 18):crop.shape[1]]
        red_bgr = int(np.sum(
            (badge_roi[:, :, 2] > 150)
            & (badge_roi[:, :, 1] < 100)
            & (badge_roi[:, :, 0] < 100)
        ))
        red_rgb = int(np.sum(
            (badge_roi[:, :, 0] > 150)
            & (badge_roi[:, :, 1] < 100)
            & (badge_roi[:, :, 2] < 100)
        ))
        if max(red_bgr, red_rgb) >= 12:
            return False

        sh, sw = screenshot.shape[:2]
        timer_roi = screenshot[
            min(sh, cy + 25):min(sh, cy + 55),
            max(0, cx - 45):min(sw, cx + 45),
        ]
        if timer_roi.size == 0:
            return False
        bright_neutral = int(np.sum(
            (timer_roi[:, :, 0] > 100)
            & (timer_roi[:, :, 1] > 100)
            & (timer_roi[:, :, 2] > 100)
        ))
        return bright_neutral >= 50

    def _stabilize_main_city(self) -> bool:
        """Ensure UI is at clean MAIN_CITY, dismissing promotional ads."""
        self._set_state(CommanderSkillState.STABILIZING_SCREEN)
        self._report_progress("STABILIZING_SCREEN", "Stabilizing MAIN_CITY screen")

        for attempt in range(self.config.max_stabilize_attempts):
            if self._cancelled:
                return False

            ok, state = self.entry_recovery.ensure_entry_state(EntryState.MAIN_CITY)
            if ok and state == EntryState.MAIN_CITY:
                screenshot = self._capture_screenshot()
                if screenshot is None:
                    return True
                # Dismiss modal if present
                handled = self.entry_recovery.handle_login_reward_or_modal(screenshot)
                if not handled:
                    return True
                self.sleep_fn(self.config.post_click_delay_s)
            else:
                self.sleep_fn(self.config.post_click_delay_s)

        # Final check
        screenshot = self._capture_screenshot()
        cur_state, _ = self.entry_recovery.detect_state(screenshot)
        return cur_state == EntryState.MAIN_CITY

    # -- Main execution flow ------------------------------------------------

    def run(self) -> CommanderSkillResult:
        """
        Execute Commander Skill Harvest automation sequence.
        """
        self._is_running = True
        self._start_time = time.time()
        self._ensure_lifecycle_running()

        self._set_state(CommanderSkillState.ENTRY)
        self._report_progress("ENTRY", "Starting Commander Skill Harvest task")

        try:
            # 1. Stabilize screen at MAIN_CITY
            if not self._stabilize_main_city():
                self._error = "Failed to establish clean MAIN_CITY entry state"
                self._set_state(CommanderSkillState.FAILED)
                self._result = CommanderSkillResult.ENTRY_RECOVERY_FAILED
                return self._result

            if self._cancelled:
                self._set_state(CommanderSkillState.FAILED)
                self._result = CommanderSkillResult.CANCELLED
                return self._result

            # 2. Check skill ready button (with red dot)
            self._set_state(CommanderSkillState.CHECKING_SKILL_READY)
            self._report_progress("CHECKING_SKILL_READY", "Checking commander skill ready button")

            screenshot = self._capture_screenshot()
            if screenshot is None:
                self._error = "Unable to capture screenshot for skill ready check"
                self._set_state(CommanderSkillState.FAILED)
                self._result = CommanderSkillResult.TECHNICAL_FAILURE
                return self._result

            is_ready, score, ready_click = self._check_skill_ready(screenshot)
            if not is_ready:
                # Skill is on cooldown - successful completion with 0 diamond cost
                self._set_state(CommanderSkillState.COMPLETE)
                self._result = CommanderSkillResult.SKILL_ON_COOLDOWN
                return self._result

            # 3. Open skills drawer
            self._set_state(CommanderSkillState.OPENING_SKILL_DRAWER)
            self._report_progress("OPENING_SKILL_DRAWER", "Clicking ready button to open skill drawer")
            self._click(ready_click[0], ready_click[1])
            self.sleep_fn(self.config.post_click_delay_s)

            # Wait for title_commander_skills
            title_lm = self.landmarks.get("title_commander_skills")
            drawer_opened = False
            start_wait = time.time()
            while time.time() - start_wait < self.config.max_wait_drawer_s:
                if self._cancelled:
                    self._set_state(CommanderSkillState.FAILED)
                    self._result = CommanderSkillResult.CANCELLED
                    return self._result

                screenshot = self._capture_screenshot()
                if title_lm and screenshot is not None:
                    matched, _, _ = title_lm.match(screenshot, threshold=self.config.title_threshold)
                    if matched:
                        drawer_opened = True
                        break
                self.sleep_fn(0.2)

            if not drawer_opened:
                self._error = "Drawer title title_commander_skills not detected after click"
                # Safe cleanup: press ESC to close whatever opened
                self._press_esc()
                self._set_state(CommanderSkillState.FAILED)
                self._result = CommanderSkillResult.DRAWER_OPEN_FAILED
                return self._result

            # 4. Select Harvest Skill (ô đầu tiên hàng trên cùng)
            self._set_state(CommanderSkillState.SELECTING_HARVEST_SKILL)
            self._report_progress("SELECTING_HARVEST_SKILL", "Selecting Harvest skill icon")

            screenshot = self._capture_screenshot()
            harvest_lm = self.landmarks.get("icon_skill_harvest")
            if harvest_lm is None or screenshot is None:
                self._press_esc()
                self._set_state(CommanderSkillState.FAILED)
                self._result = CommanderSkillResult.SKILL_NOT_FOUND
                return self._result

            matched_harvest, _, harvest_click = harvest_lm.match(
                screenshot, threshold=self.config.harvest_threshold
            )
            if not matched_harvest:
                # The global shortcut badge can represent a different ready
                # commander skill.  If Harvest itself shows a timer, this is a
                # clean zero-cost cooldown result, not a missing-landmark error.
                if self._check_harvest_cooldown_started(screenshot):
                    self._press_esc()
                    self._set_state(CommanderSkillState.COMPLETE)
                    self._result = CommanderSkillResult.SKILL_ON_COOLDOWN
                    return self._result
                self._error = "icon_skill_harvest not found in skills list"
                self._press_esc()
                self._set_state(CommanderSkillState.FAILED)
                self._result = CommanderSkillResult.SKILL_NOT_FOUND
                return self._result

            self._click(harvest_click[0], harvest_click[1])
            self.sleep_fn(self.config.post_click_delay_s)

            # 5. Activate skill (btn_skill_use)
            self._set_state(CommanderSkillState.ACTIVATING_SKILL)
            self._report_progress("ACTIVATING_SKILL", "Verifying and clicking Use button")

            screenshot = self._capture_screenshot()
            if screenshot is None:
                self._press_esc()
                self._set_state(CommanderSkillState.FAILED)
                self._result = CommanderSkillResult.TECHNICAL_FAILURE
                return self._result

            # Safety check: Detect diamond/gold prompt
            if self._check_diamond_or_recharge_prompt(screenshot):
                self._error = "Diamond/Gold charge prompt detected; fail-closed activated"
                self._press_esc()
                self.sleep_fn(self.config.post_click_delay_s)
                self._press_esc()
                self._set_state(CommanderSkillState.COMPLETE)
                self._result = CommanderSkillResult.SKILL_ON_COOLDOWN
                return self._result

            use_lm = self.landmarks.get("btn_skill_use")
            if use_lm is None:
                self._press_esc()
                self._set_state(CommanderSkillState.FAILED)
                self._result = CommanderSkillResult.USE_BUTTON_NOT_AVAILABLE
                return self._result

            matched_use, _, use_click = use_lm.match(
                screenshot, threshold=self.config.use_btn_threshold
            )
            if not matched_use:
                self._error = "btn_skill_use not available or disabled"
                self._press_esc()
                self._set_state(CommanderSkillState.FAILED)
                self._result = CommanderSkillResult.USE_BUTTON_NOT_AVAILABLE
                return self._result

            self._click(use_click[0], use_click[1])
            use_clicked_at = time.time()
            self.sleep_fn(2.0)

            # 6. Wait for header_congrats_vi, close popup via ESC, close drawer via ESC
            congrats_lm = self.landmarks.get("header_congrats_vi")
            activation_confirmed = False
            start_wait_c = time.time()
            while time.time() - start_wait_c < self.config.max_wait_congrats_s:
                if self._cancelled:
                    break
                screenshot = self._capture_screenshot()
                if congrats_lm and screenshot is not None:
                    matched_c, _, _ = congrats_lm.match(
                        screenshot, threshold=self.config.congrats_threshold
                    )
                    if matched_c:
                        activation_confirmed = True
                        break
                if screenshot is not None and self._check_harvest_cooldown_started(screenshot):
                    activation_confirmed = True
                    break
                self.sleep_fn(0.2)

            # Ensure at least two seconds have elapsed since Use was clicked.
            remaining_use_wait = 2.0 - (time.time() - use_clicked_at)
            if remaining_use_wait > 0:
                self.sleep_fn(remaining_use_wait)

            # Press ESC to dismiss congratulations popup
            self._press_esc()
            self.sleep_fn(0.8)

            # Recheck UI before the second ESC to avoid closing MAIN_CITY or
            # confirming an Exit Game modal by mistake.
            screenshot = self._capture_screenshot()
            exit_modal_handled = False
            handle_exit_modal = getattr(self.entry_recovery, "handle_exit_game_modal", None)
            if screenshot is not None and callable(handle_exit_modal):
                exit_modal_handled = bool(handle_exit_modal(screenshot))
            current_state = EntryState.UNKNOWN
            if screenshot is not None and self.entry_recovery is not None:
                try:
                    current_state, _ = self.entry_recovery.detect_state(screenshot)
                except Exception:
                    current_state = EntryState.UNKNOWN
            # The reward popup may hide the drawer during the wait above; once
            # it is closed the drawer can show the Harvest cooldown.
            if not activation_confirmed and self._check_harvest_cooldown_started(screenshot):
                activation_confirmed = True
            if not exit_modal_handled and current_state != EntryState.MAIN_CITY:
                # Press ESC to close skill drawer.
                self._press_esc()
            self.sleep_fn(self.config.post_click_delay_s)

            # 7. Verify recovery to MAIN_CITY
            self._set_state(CommanderSkillState.CLOSING_DRAWER)
            self._report_progress("CLOSING_DRAWER", "Verifying recovery to MAIN_CITY")

            ok, end_state = self.entry_recovery.ensure_entry_state(EntryState.MAIN_CITY)
            if not activation_confirmed and ok and end_state == EntryState.MAIN_CITY:
                # The ready button was present before Use was clicked. If it is
                # gone now the skill was spent; a retry would only report
                # SKILL_ON_COOLDOWN from this same check.
                screenshot = self._capture_screenshot()
                if screenshot is not None and not self._check_skill_ready(screenshot)[0]:
                    activation_confirmed = True
            if activation_confirmed and ok and end_state == EntryState.MAIN_CITY:
                self._set_state(CommanderSkillState.COMPLETE)
                self._result = CommanderSkillResult.SKILL_ACTIVATED
            elif not activation_confirmed:
                self._error = "Harvest activation was not confirmed by Congrats or cooldown state"
                self._set_state(CommanderSkillState.FAILED)
                self._result = CommanderSkillResult.TECHNICAL_FAILURE
            else:
                self._error = "Failed to recover clean MAIN_CITY state after activating skill"
                self._set_state(CommanderSkillState.FAILED)
                self._result = CommanderSkillResult.ENTRY_RECOVERY_FAILED

            return self._result

        except Exception as e:
            self._error = f"Technical exception: {str(e)}"
            self._set_state(CommanderSkillState.FAILED)
            self._result = CommanderSkillResult.TECHNICAL_FAILURE
            return self._result

        finally:
            self._end_time = time.time()
            self._is_running = False
            self._finalize_run()
