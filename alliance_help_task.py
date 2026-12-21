"""
alliance_help_task.py - Alliance Quick Help Automation Task for AOZ.

Automates the quick help action for alliance members in Age of Origins:
  1. Verifies / stabilizes screen at MAIN_CITY.
  2. Scans for the floating handshake badge (badge_alliance_help) in the HUD / Alliance Hall area.
  3. If no badge present: finishes immediately with SUCCESS (NO_HELP_NEEDED).
  4. If badge present: clicks directly on the center of the badge, waits for UI stabilization,
     and verifies the badge is dismissed -> SUCCESS (ALL_HELPED / HELP_SENT).

Adheres to ADR-0005 Programmatic Application Integration Contract:
  - Strongly typed AllianceHelpConfig dataclass
  - Standard AllianceHelpState and AllianceHelpResult enums
  - 10 standard lifecycle states (CREATED -> RUNNING -> COMPLETED / FAILED / CANCELLED)
  - Standard error taxonomy: AllianceHelpErrorCode (ERR-AH-*)
  - Typed events: AllianceHelpEventType (STATE_CHANGED, PROGRESS_UPDATED, WARNING, ERROR, COMPLETED)
  - Public contract methods: __init__, run, cancel, status, is_running, last_result, config_schema
  - True-color BGR preservation (no BGR2RGB/grayscale conversion before template matching)
  - Safety rules: zero resource consumption, bounded verification, fail-closed handling
"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import os
import pickle
import time
from typing import Callable, List, Optional, Tuple, Dict, Any

import cv2
import numpy as np

try:
    from entry_recovery import EntryRecovery, EntryState
    from entry_recovery import dismiss_popup_esc_first as _dismiss_popup_esc_first
except ImportError:
    import sys
    sys.path.insert(0, r"D:\Automation AI Tool\AOZ_ALLIANCE_HELP")
    from entry_recovery import EntryRecovery, EntryState
    from entry_recovery import dismiss_popup_esc_first as _dismiss_popup_esc_first


class AllianceHelpState(Enum):
    """Domain execution states for Alliance Quick Help."""
    UNKNOWN = "UNKNOWN"
    ENTRY = "ENTRY"
    MAIN_CITY = "MAIN_CITY"
    STABILIZING_SCREEN = "STABILIZING_SCREEN"
    SCANNING_BADGE = "SCANNING_BADGE"
    CLICKING_HELP = "CLICKING_HELP"
    VERIFY_HELP_DONE = "VERIFY_HELP_DONE"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"


class AllianceHelpResult(Enum):
    """Terminal outcomes for Alliance Quick Help."""
    SUCCESS = "SUCCESS"
    ALL_HELPED = "ALL_HELPED"
    HELP_SENT = "HELP_SENT"
    NO_HELP_NEEDED = "NO_HELP_NEEDED"
    ENTRY_STATE_INVALID = "ENTRY_STATE_INVALID"
    SCREEN_STABILIZATION_FAILED = "SCREEN_STABILIZATION_FAILED"
    CLICK_FAILED = "CLICK_FAILED"
    CANCELLED = "CANCELLED"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"


class AllianceHelpEventType(Enum):
    """Application-contract typed event taxonomy."""
    STATE_CHANGED = "STATE_CHANGED"
    PROGRESS_UPDATED = "PROGRESS_UPDATED"
    WARNING = "WARNING"
    ERROR = "ERROR"
    COMPLETED = "COMPLETED"


class AllianceHelpErrorCode(Enum):
    """Standard ERR-AH-* error taxonomy (ADR-0005 error facet, pattern ^ERR-[A-Z0-9_-]+$)."""
    ERR_AH_ENTRY_STATE_INVALID = "ERR-AH-ENTRY_STATE_INVALID"
    ERR_AH_SCREEN_STABILIZATION_FAILED = "ERR-AH-SCREEN_STABILIZATION_FAILED"
    ERR_AH_CLICK_FAILED = "ERR-AH-CLICK_FAILED"
    ERR_AH_CANCELLED = "ERR-AH-CANCELLED"
    ERR_AH_TECHNICAL_FAILURE = "ERR-AH-TECHNICAL_FAILURE"


# Terminal results mapping to (error_code, recoverable, recovery_action)
_RESULT_ERROR_INFO: Dict[AllianceHelpResult, Tuple[Optional[str], Optional[bool], Optional[str]]] = {
    AllianceHelpResult.SUCCESS: (None, None, None),
    AllianceHelpResult.ALL_HELPED: (None, None, None),
    AllianceHelpResult.HELP_SENT: (None, None, None),
    AllianceHelpResult.NO_HELP_NEEDED: (None, None, None),
    AllianceHelpResult.ENTRY_STATE_INVALID: (
        AllianceHelpErrorCode.ERR_AH_ENTRY_STATE_INVALID.value,
        True,
        "RETRY_ENTRY_RECOVERY",
    ),
    AllianceHelpResult.SCREEN_STABILIZATION_FAILED: (
        AllianceHelpErrorCode.ERR_AH_SCREEN_STABILIZATION_FAILED.value,
        True,
        "MANUAL_MODAL_DISMISS_AND_RETRY",
    ),
    AllianceHelpResult.CLICK_FAILED: (
        AllianceHelpErrorCode.ERR_AH_CLICK_FAILED.value,
        True,
        "RETRY_CLICK_OR_VERIFY_NETWORK",
    ),
    AllianceHelpResult.CANCELLED: (
        AllianceHelpErrorCode.ERR_AH_CANCELLED.value,
        True,
        "RESUME_OR_RESTART",
    ),
    AllianceHelpResult.TECHNICAL_FAILURE: (
        AllianceHelpErrorCode.ERR_AH_TECHNICAL_FAILURE.value,
        False,
        "INSPECT_LOGS_AND_RESTART",
    ),
}

SUCCESS_RESULTS = {
    AllianceHelpResult.SUCCESS,
    AllianceHelpResult.ALL_HELPED,
    AllianceHelpResult.HELP_SENT,
    AllianceHelpResult.NO_HELP_NEEDED,
}


@dataclass
class AllianceHelpTaskResult:
    """Structured execution result conforming to ADR-0005 result facet."""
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
class AllianceHelpConfig:
    """Strongly typed configuration for Alliance Quick Help."""
    max_stabilize_attempts: int = 6
    post_click_delay_s: float = 1.2
    max_verify_attempts: int = 3
    verify_poll_interval_s: float = 0.4
    max_click_retries: int = 2
    fail_closed_on_unresponsive: bool = True
    match_threshold: float = 0.15
    close_threshold: float = 0.12
    timeout_s: float = 30.0
    pattern_dir: str = "patterns"
    custom_badge_pattern: Optional[np.ndarray] = None
    custom_ref_box: Optional[Tuple[Tuple[float, float], Tuple[float, float]]] = None


class AllianceHelpTask:
    """
    Alliance Quick Help Task conforming to ADR-0005 programmatic application contract.

    Lifecycle:
      1. ENTRY: verify / recover game screen to MAIN_CITY.
      2. STABILIZING_SCREEN: dismiss any popups, promotion ads, or login rewards.
      3. SCANNING_BADGE: scan for badge_alliance_help in the defined ref_box ROI.
         - If absent -> COMPLETE (NO_HELP_NEEDED).
      4. CLICKING_HELP: click center of badge_alliance_help bounding box.
      5. VERIFY_HELP_DONE: wait 1.0s-1.5s, verify badge dismissed within max attempts.
         - If dismissed -> COMPLETE (ALL_HELPED).
         - If persistent -> retry click or fail-closed (CLICK_FAILED).
    """

    # 10 standard task lifecycle states (task-lifecycle.schema.yaml)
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

    # Domain step progress mapping
    _PROGRESS_PCT: Dict[str, float] = {
        "ENTRY": 10.0,
        "MAIN_CITY": 25.0,
        "STABILIZING_SCREEN": 40.0,
        "SCANNING_BADGE": 60.0,
        "CLICKING_HELP": 75.0,
        "VERIFY_HELP_DONE": 90.0,
        "COMPLETE": 100.0,
    }

    _MAX_EVENT_HISTORY = 200

    # Default canonical ref_box for badge_alliance_help
    DEFAULT_REF_BOX: Tuple[Tuple[float, float], Tuple[float, float]] = (
        (0.73, 0.8497),
        (0.8, 0.8972),
    )

    def __init__(
        self,
        adapter=None,
        config: Optional[AllianceHelpConfig] = None,
        entry_recovery: Optional[EntryRecovery] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        on_state_change: Optional[Callable[[AllianceHelpState, AllianceHelpState], None]] = None,
        on_progress: Optional[Callable[[str, str], None]] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.adapter = adapter
        self.config = config or AllianceHelpConfig()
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

        # Domain state tracking
        self._state: AllianceHelpState = AllianceHelpState.UNKNOWN
        self._result: Optional[AllianceHelpResult] = None
        self._is_running: bool = False
        self._cancelled: bool = False
        self._error: Optional[str] = None
        self._start_time: Optional[float] = None
        self._end_time: Optional[float] = None

        # Application contract tracking
        self.lifecycle_state: str = "CREATED"
        self._lifecycle_history: List[Dict[str, Any]] = []
        self.events: List[Dict[str, Any]] = []
        self._progress_pct: float = 0.0
        self._last_result: Optional[AllianceHelpTaskResult] = None
        self._error_code: Optional[str] = None
        self._recoverable: Optional[bool] = None
        self._recovery_action: Optional[str] = None

        # Template & bounding box
        self._pattern_img: Optional[np.ndarray] = None
        self._ref_box: Tuple[Tuple[float, float], Tuple[float, float]] = self.DEFAULT_REF_BOX
        self._click_coords: Optional[Tuple[int, int]] = None

        self._load_patterns()

    # -- ADR-0005 Configuration Facet ----------------------------------------

    @staticmethod
    def config_schema() -> Dict[str, Any]:
        """Expose AllianceHelpConfig schema."""
        return {
            "max_stabilize_attempts": {
                "type": "integer",
                "default": 6,
                "description": "Maximum stabilization attempts before fail-closed",
            },
            "post_click_delay_s": {
                "type": "number",
                "default": 1.2,
                "description": "Seconds to wait after click before verification (1.0 - 1.5s)",
            },
            "max_verify_attempts": {
                "type": "integer",
                "default": 3,
                "description": "Verification attempts checking for badge dismissal (SR-AH-003)",
            },
            "verify_poll_interval_s": {
                "type": "number",
                "default": 0.4,
                "description": "Polling interval between verification attempts",
            },
            "max_click_retries": {
                "type": "integer",
                "default": 2,
                "description": "Maximum click retry attempts if badge does not disappear",
            },
            "fail_closed_on_unresponsive": {
                "type": "boolean",
                "default": True,
                "description": "Whether to fail-closed with CLICK_FAILED if badge persists",
            },
            "match_threshold": {
                "type": "number",
                "default": 0.15,
                "description": "Template match threshold for badge_alliance_help (TM_SQDIFF_NORMED)",
            },
            "close_threshold": {
                "type": "number",
                "default": 0.12,
                "description": "Template match threshold for promotional Close X button",
            },
            "timeout_s": {
                "type": "number",
                "default": 30.0,
                "description": "Overall execution timeout in seconds",
            },
            "pattern_dir": {
                "type": "string",
                "default": "patterns",
                "description": "Directory containing pattern templates",
            },
        }

    # -- Pattern & Landmark Loading ------------------------------------------

    def _load_patterns(self) -> None:
        """Load badge_alliance_help template and landmark metadata."""
        if self.config.custom_badge_pattern is not None:
            self._pattern_img = self.config.custom_badge_pattern
            if self.config.custom_ref_box is not None:
                self._ref_box = self.config.custom_ref_box
            return

        candidates = [
            os.path.join(self.config.pattern_dir, "NewTasks", "badge_alliance_help"),
            os.path.join(r"D:\Automation AI Tool\AOZ_ALLIANCE_HELP\patterns\NewTasks", "badge_alliance_help"),
            os.path.join("patterns", "NewTasks", "badge_alliance_help"),
            os.path.join(self.config.pattern_dir, "badge_alliance_help"),
        ]

        # 1. Try to load metadata from pickle
        for base in candidates:
            pickle_file = f"{base}.pickle"
            if os.path.isfile(pickle_file):
                try:
                    with open(pickle_file, "rb") as f:
                        data = pickle.load(f)
                    if isinstance(data, dict):
                        if "ref_box" in data:
                            self._ref_box = data["ref_box"]
                        elif "rectangles" in data and "ref" in data["rectangles"]:
                            self._ref_box = data["rectangles"]["ref"]
                    break
                except Exception as e:
                    print(f"[AllianceHelpTask] Warning: failed reading {pickle_file}: {e}")

        # 2. Try to load True-color BGR template image (cv2.imread retains BGR)
        for base in candidates:
            png_file = f"{base}.png"
            if os.path.isfile(png_file):
                # Preserve True-color BGR: IMREAD_COLOR retains 3-channel BGR
                img = cv2.imread(png_file, cv2.IMREAD_COLOR)
                if img is not None:
                    self._pattern_img = img
                    break

        if self.config.custom_ref_box is not None:
            self._ref_box = self.config.custom_ref_box

    # -- Lifecycle & Event Handling ------------------------------------------

    @classmethod
    def _can_transition(cls, current: str, target: str) -> bool:
        return target in cls._ALLOWED_TRANSITIONS.get(current, ())

    def _set_lifecycle(
        self,
        new_state: str,
        trigger: str,
        reason: Optional[str] = None,
    ) -> bool:
        """Record lifecycle transition, audit history, and emit STATE_CHANGED event."""
        old_state = self.lifecycle_state
        if old_state == new_state:
            return True
        if new_state not in self._LIFECYCLE:
            print(f"[AllianceHelpTask] Warning: unknown lifecycle state {new_state}")
            return False
        if not self._can_transition(old_state, new_state):
            print(
                f"[AllianceHelpTask] Warning: illegal lifecycle transition "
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
            AllianceHelpEventType.STATE_CHANGED.value,
            scope="LIFECYCLE",
            from_state=old_state,
            to_state=new_state,
            trigger=trigger,
            reason=reason,
        )
        return True

    def _ensure_lifecycle_running(self) -> None:
        """Normalize lifecycle up to RUNNING."""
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
        """Record typed event and invoke optional on_event callback."""
        event: Dict[str, Any] = {"event_type": event_type, "timestamp": time.time()}
        event.update(payload)
        self.events.append(event)
        if len(self.events) > self._MAX_EVENT_HISTORY:
            del self.events[: len(self.events) - self._MAX_EVENT_HISTORY]
        if self.on_event is not None:
            try:
                self.on_event(event)
            except Exception as e:
                print(f"[AllianceHelpTask] Warning: on_event callback error: {e}")

    def _set_state(self, new_state: AllianceHelpState) -> None:
        """Update domain state and trigger callbacks/events."""
        old_state = self._state
        self._state = new_state
        if old_state != new_state:
            self._emit_event(
                AllianceHelpEventType.STATE_CHANGED.value,
                scope="DOMAIN",
                from_state=old_state.value,
                to_state=new_state.value,
            )
        if self.on_state_change is not None and old_state != new_state:
            try:
                self.on_state_change(old_state, new_state)
            except Exception as e:
                print(f"[AllianceHelpTask] Warning: on_state_change callback error: {e}")
                self._emit_event(
                    AllianceHelpEventType.WARNING.value,
                    message=f"on_state_change callback error: {e}",
                    operation="STATE_CHANGED",
                )

    def _report_progress(self, step: str, message: str) -> None:
        """Emit progress update and invoke optional on_progress callback."""
        if self.on_progress is not None:
            try:
                self.on_progress(step, message)
            except Exception as e:
                print(f"[AllianceHelpTask] Warning: on_progress callback error: {e}")
                self._emit_event(
                    AllianceHelpEventType.WARNING.value,
                    message=f"on_progress callback error: {e}",
                    operation=step,
                )
        self._progress_pct = self._PROGRESS_PCT.get(step, self._progress_pct)
        self._emit_event(
            AllianceHelpEventType.PROGRESS_UPDATED.value,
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

    def _check_timeout(self) -> bool:
        """Check if execution exceeded timeout_s."""
        if self._start_time is None:
            return False
        return (time.time() - self._start_time) > self.config.timeout_s

    def _build_task_result(
        self,
        success: bool,
        error_code: Optional[str],
        recoverable: Optional[bool],
        recovery_action: Optional[str],
    ) -> AllianceHelpTaskResult:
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
            "click_coords": self._click_coords,
        }
        summary = f"AllianceHelp result={result_value}, state={self._state.value}"
        if self._error:
            summary = f"{summary}, error={self._error}"
        return AllianceHelpTaskResult(
            success=success,
            result_type=result_value or AllianceHelpResult.TECHNICAL_FAILURE.value,
            payload=payload,
            summary=summary,
            error_code=error_code,
            recoverable=recoverable,
            recovery_action=recovery_action,
        )

    def _finalize_run(self) -> None:
        """Finalize ADR-0005 task result, terminal lifecycle, and events."""
        try:
            if self._result is None:
                self._result = AllianceHelpResult.TECHNICAL_FAILURE
                if self._error is None:
                    self._error = "Run terminated without a result"

            success = self._result in SUCCESS_RESULTS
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
            elif self._result is AllianceHelpResult.CANCELLED:
                terminal = "CANCELLED"
            else:
                terminal = "FAILED"

            if self.lifecycle_state in ("RUNNING", "PAUSED"):
                self._set_lifecycle(terminal, "EVT_FINISHED", reason=error_code)

            if not success and error_code:
                self._emit_event(
                    AllianceHelpEventType.ERROR.value,
                    error_code=error_code,
                    message=self._error or error_code,
                    recoverable=bool(recoverable),
                    recovery_action=recovery_action,
                    result_type=self._result.value,
                )
            self._emit_event(
                AllianceHelpEventType.COMPLETED.value,
                success=success,
                summary=self._last_result.summary,
                result_type=self._last_result.result_type,
                error_code=error_code,
            )
        except Exception as e:
            print(f"[AllianceHelpTask] Warning: result finalization error: {e}")

    # -- Domain Logic & Computer Vision --------------------------------------

    def _detect_badge(
        self, screenshot: Optional[np.ndarray]
    ) -> Tuple[bool, float, Optional[Tuple[int, int]]]:
        """
        Detect presence of badge_alliance_help within ref_box in True-color BGR.

        Returns:
            Tuple of (detected: bool, score: float, center_coords: Optional[Tuple[int, int]])
        """
        if screenshot is None or self._pattern_img is None:
            return False, 1.0, None

        h, w = screenshot.shape[:2]
        pat_h, pat_w = self._pattern_img.shape[:2]
        if h != 652:
            try:
                from roi_adapter import adapt_box_pixel, get_anchor_for_frame, AnchorType
                anchor = get_anchor_for_frame("badge_alliance_help")
                (ref_x1, ref_y1), (ref_x2, ref_y2) = adapt_box_pixel(
                    self._ref_box, w, h, anchor=anchor
                )
            except Exception:
                ref_x1 = max(0, min(int(self._ref_box[0][0] * w), w - 1))
                ref_y1 = max(0, min(int(self._ref_box[0][1] * h), h - 1))
                ref_x2 = max(ref_x1 + 1, min(int(self._ref_box[1][0] * w), w))
                ref_y2 = max(ref_y1 + 1, min(int(self._ref_box[1][1] * h), h))
        else:
            ref_x1 = max(0, min(int(self._ref_box[0][0] * w), w - 1))
            ref_y1 = max(0, min(int(self._ref_box[0][1] * h), h - 1))
            ref_x2 = max(ref_x1 + 1, min(int(self._ref_box[1][0] * w), w))
            ref_y2 = max(ref_y1 + 1, min(int(self._ref_box[1][1] * h), h))

        # Pad search region by 15px to allow flexible template matching without resizing distortions
        pad = 15
        roi_x1 = max(0, ref_x1 - pad)
        roi_y1 = max(0, ref_y1 - pad)
        roi_x2 = min(w, ref_x2 + pad)
        roi_y2 = min(h, ref_y2 + pad)

        roi = screenshot[roi_y1:roi_y2, roi_x1:roi_x2]
        if roi.size == 0 or roi.shape[0] < pat_h or roi.shape[1] < pat_w:
            # Fallback if screenshot is too small or ROI is tiny
            roi = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]
            if roi.shape[0] != pat_h or roi.shape[1] != pat_w:
                try:
                    roi = cv2.resize(roi, (pat_w, pat_h))
                except Exception:
                    return False, 1.0, None
            roi_x1, roi_y1 = ref_x1, ref_y1

        # LDPlayer's 400x652 rendering is the calibrated baseline and must keep
        # its original strict, single-scale SQDIFF contract.  Phone captures
        # retain their aspect ratio (for Hermes: 400x822) and render this small
        # badge at a slightly different scale, with the chat marquee sometimes
        # crossing its bottom tip.
        is_phone_geometry = h != 652 or (
            self.adapter is not None
            and self.adapter.__class__.__name__ == "PhoneFarmAdapter"
        )
        match_scales = (1.0, 0.95, 1.05, 1.10, 1.15) if is_phone_geometry else (1.0,)
        phone_sq_threshold = max(self.config.match_threshold, 0.35)
        phone_cc_threshold = 0.45

        def _match_in_roi(roi_img: np.ndarray) -> Tuple[bool, float, Optional[Tuple[int, int]]]:
            try:
                best_score = 1.0
                for scale in match_scales:
                    scaled_w = max(1, int(round(pat_w * scale)))
                    scaled_h = max(1, int(round(pat_h * scale)))
                    if scaled_h > roi_img.shape[0] or scaled_w > roi_img.shape[1]:
                        continue
                    if scale == 1.0:
                        pattern = self._pattern_img
                    else:
                        interpolation = cv2.INTER_CUBIC if scale > 1.0 else cv2.INTER_AREA
                        pattern = cv2.resize(
                            self._pattern_img,
                            (scaled_w, scaled_h),
                            interpolation=interpolation,
                        )

                    sq_res = cv2.matchTemplate(roi_img, pattern, cv2.TM_SQDIFF_NORMED)
                    min_val, _, min_loc, _ = cv2.minMaxLoc(sq_res)
                    score = float(min_val)
                    best_score = min(best_score, score)

                    if not is_phone_geometry:
                        if score <= self.config.match_threshold:
                            cx = roi_x1 + min_loc[0] + scaled_w // 2
                            cy = roi_y1 + min_loc[1] + scaled_h // 2
                            return True, score, (cx, cy)
                        continue

                    # CCOEFF is less sensitive to the marquee's brightness
                    # contamination.  It is phone-only; the calibrated
                    # LDPlayer threshold above remains exactly unchanged.
                    cc_res = cv2.matchTemplate(roi_img, pattern, cv2.TM_CCOEFF_NORMED)
                    _, max_val, _, max_loc = cv2.minMaxLoc(cc_res)
                    if score <= phone_sq_threshold:
                        loc = min_loc
                    elif float(max_val) >= phone_cc_threshold:
                        loc = max_loc
                    else:
                        continue

                    cx = roi_x1 + loc[0] + scaled_w // 2
                    cy = roi_y1 + loc[1] + scaled_h // 2
                    return True, score, (cx, cy)

                return False, best_score, None
            except Exception as e:
                print(f"[AllianceHelpTask] Error in matchTemplate: {e}")
                return False, 1.0, None

        detected, score, coords = _match_in_roi(roi)
        if detected:
            return True, score, coords

        # Dual-color resilience fallback if adapter returns RGB stream
        if len(roi.shape) == 3 and roi.shape[2] == 3:
            roi_sw = cv2.cvtColor(roi, cv2.COLOR_BGR2RGB)
            det_sw, score_sw, coords_sw = _match_in_roi(roi_sw)
            if det_sw:
                return True, score_sw, coords_sw
            score = min(score, score_sw)

        return False, score, None

    def _click_help_badge(self, coords: Tuple[int, int]) -> bool:
        """
        Click directly on the center of the detected help badge.
        Adheres to SR-AH-002: clicks only within ref_box bounds.
        """
        self._click_coords = coords
        if self.adapter is not None and hasattr(self.adapter, "click"):
            try:
                self.adapter.click(coords[0], coords[1])
                return True
            except Exception as e:
                print(f"[AllianceHelpTask] Error calling adapter.click: {e}")
                return False

        if self.entry_recovery is not None and hasattr(self.entry_recovery, "click"):
            try:
                self.entry_recovery.click(coords[0], coords[1])
                return True
            except Exception as e:
                print(f"[AllianceHelpTask] Error calling entry_recovery.click: {e}")
                return False

        return False

    def _verify_dismissed(self, screenshot: Optional[np.ndarray]) -> bool:
        """Verify that badge_alliance_help is no longer present."""
        detected, _, _ = self._detect_badge(screenshot)
        return not detected

    # -- Public Contract Methods ---------------------------------------------

    def run(self, cancel_token=None) -> AllianceHelpResult:
        """
        Execute Alliance Quick Help task conforming to ADR-0005.

        Steps:
          1. Entry state recovery: reach clean MAIN_CITY.
          2. Screen stabilization: dismiss popups/modals.
          3. Scan badge: if absent -> NO_HELP_NEEDED (SUCCESS).
          4. Click badge: click center of badge.
          5. Verify dismissal: wait 1.0-1.5s, verify badge dismissed -> ALL_HELPED (SUCCESS).
        """
        self._is_running = True
        self._cancelled = False
        self._error = None
        self._start_time = time.time()
        self._end_time = None
        self._result = None
        self._click_coords = None

        self._ensure_lifecycle_running()

        try:
            # Step 1: Entry State Recovery to MAIN_CITY
            self._set_state(AllianceHelpState.ENTRY)
            self._report_progress("ENTRY", "Verifying or recovering to MAIN_CITY")

            if self._check_cancellation(cancel_token):
                self._set_state(AllianceHelpState.FAILED)
                self._result = AllianceHelpResult.CANCELLED
                return self._result

            reached_entry, current_entry = self.entry_recovery.ensure_entry_state(
                target_state=EntryState.MAIN_CITY
            )

            if not reached_entry or current_entry != EntryState.MAIN_CITY:
                self._set_state(AllianceHelpState.FAILED)
                self._error = f"Unable to reach MAIN_CITY; current state is {current_entry}"
                self._result = AllianceHelpResult.ENTRY_STATE_INVALID
                return self._result

            self._set_state(AllianceHelpState.MAIN_CITY)

            if self._check_cancellation(cancel_token):
                self._set_state(AllianceHelpState.FAILED)
                self._result = AllianceHelpResult.CANCELLED
                return self._result

            # Step 2: Screen Stabilization (dismiss popups, modals, login rewards)
            self._set_state(AllianceHelpState.STABILIZING_SCREEN)
            self._report_progress("STABILIZING_SCREEN", "Dismissing popups and promotional overlays")

            stabilized = False
            for attempt in range(self.config.max_stabilize_attempts):
                if self._check_cancellation(cancel_token):
                    self._set_state(AllianceHelpState.FAILED)
                    self._result = AllianceHelpResult.CANCELLED
                    return self._result

                if self._check_timeout():
                    self._set_state(AllianceHelpState.FAILED)
                    self._error = f"Screen stabilization timed out after {self.config.timeout_s}s"
                    self._result = AllianceHelpResult.TECHNICAL_FAILURE
                    return self._result

                screenshot = self.entry_recovery.capture_screenshot()
                if screenshot is None:
                    self._emit_event(
                        AllianceHelpEventType.WARNING.value,
                        message="capture_screenshot returned None during stabilization",
                        operation="STABILIZING_SCREEN",
                    )
                    self.sleep_fn(0.5)
                    continue

                # Handle login rewards / congratulation modal
                if hasattr(self.entry_recovery, "handle_login_reward_or_modal"):
                    if self.entry_recovery.handle_login_reward_or_modal(screenshot, allow_esc=False):
                        self.sleep_fn(1.0)
                        continue

                # Handle Close X button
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

                # Verify clean MAIN_CITY
                st, _ = self.entry_recovery.detect_state(screenshot)
                if st == EntryState.MAIN_CITY:
                    stabilized = True
                    break

                # If state is not clean MAIN_CITY, recover safely without blind clicks
                if hasattr(self.entry_recovery, "ensure_entry_state"):
                    ok_st, cur_st = self.entry_recovery.ensure_entry_state(EntryState.MAIN_CITY, max_attempts=1)
                    if ok_st and cur_st == EntryState.MAIN_CITY:
                        stabilized = True
                        break
                self.sleep_fn(0.8)

            if not stabilized:
                sc = self.entry_recovery.capture_screenshot()
                close_pos = (
                    self.entry_recovery.find_close_x_button(sc, threshold=self.config.close_threshold)
                    if sc is not None
                    else None
                )
                st, _ = self.entry_recovery.detect_state(sc)
                if close_pos is not None or st != EntryState.MAIN_CITY:
                    self._set_state(AllianceHelpState.FAILED)
                    self._error = "Screen stabilization failed: popup persists or not in MAIN_CITY"
                    self._result = AllianceHelpResult.SCREEN_STABILIZATION_FAILED
                    return self._result

            # Step 3: Scan for Alliance Help Badge
            self._set_state(AllianceHelpState.SCANNING_BADGE)
            self._report_progress("SCANNING_BADGE", "Scanning for badge_alliance_help")

            if self._check_cancellation(cancel_token):
                self._set_state(AllianceHelpState.FAILED)
                self._result = AllianceHelpResult.CANCELLED
                return self._result

            if self._check_timeout():
                self._set_state(AllianceHelpState.FAILED)
                self._error = f"Task timed out before scanning badge after {self.config.timeout_s}s"
                self._result = AllianceHelpResult.TECHNICAL_FAILURE
                return self._result

            scan_screenshot = self.entry_recovery.capture_screenshot()
            has_badge, score, badge_center = self._detect_badge(scan_screenshot)

            if not has_badge:
                # No badge detected -> No help needed! (SUCCESS)
                self._set_state(AllianceHelpState.COMPLETE)
                self._report_progress("COMPLETE", "No pending alliance help requests (NO_HELP_NEEDED)")
                self._result = AllianceHelpResult.NO_HELP_NEEDED
                return self._result

            # Step 4 & 5: Badge detected -> Click & Verify Dismissal
            badge_dismissed = False
            for retry in range(self.config.max_click_retries):
                if self._check_cancellation(cancel_token):
                    self._set_state(AllianceHelpState.FAILED)
                    self._result = AllianceHelpResult.CANCELLED
                    return self._result

                if self._check_timeout():
                    self._set_state(AllianceHelpState.FAILED)
                    self._error = f"Task timed out during help click/verify after {self.config.timeout_s}s"
                    self._result = AllianceHelpResult.TECHNICAL_FAILURE
                    return self._result

                # Click help badge
                self._set_state(AllianceHelpState.CLICKING_HELP)
                self._report_progress(
                    "CLICKING_HELP",
                    f"Clicking alliance help badge at {badge_center} (attempt {retry + 1}/{self.config.max_click_retries})",
                )

                click_ok = self._click_help_badge(badge_center)
                if not click_ok:
                    self._set_state(AllianceHelpState.FAILED)
                    self._error = "Failed to dispatch click command to emulator adapter"
                    self._result = AllianceHelpResult.TECHNICAL_FAILURE
                    return self._result

                # Step 5: Verification after post-click stabilization delay (1.0s - 1.5s)
                self._set_state(AllianceHelpState.VERIFY_HELP_DONE)
                self._report_progress(
                    "VERIFY_HELP_DONE",
                    f"Waiting {self.config.post_click_delay_s}s for UI update and verifying badge dismissal",
                )
                self.sleep_fn(self.config.post_click_delay_s)

                for v_attempt in range(self.config.max_verify_attempts):
                    if self._check_cancellation(cancel_token):
                        self._set_state(AllianceHelpState.FAILED)
                        self._result = AllianceHelpResult.CANCELLED
                        return self._result

                    v_screenshot = self.entry_recovery.capture_screenshot()
                    if self._verify_dismissed(v_screenshot):
                        badge_dismissed = True
                        break
                    self.sleep_fn(self.config.verify_poll_interval_s)

                if badge_dismissed:
                    break

            if badge_dismissed:
                self._set_state(AllianceHelpState.COMPLETE)
                self._report_progress(
                    "COMPLETE", "Alliance quick help sent successfully; badge dismissed (ALL_HELPED)"
                )
                self._result = AllianceHelpResult.ALL_HELPED
                return self._result
            else:
                # Persistent badge handling
                if self.config.fail_closed_on_unresponsive:
                    self._set_state(AllianceHelpState.FAILED)
                    self._error = (
                        f"Alliance help badge persisted after {self.config.max_click_retries} click attempts"
                    )
                    self._result = AllianceHelpResult.CLICK_FAILED
                    return self._result
                else:
                    # SR-AH-003: Log warning and terminate gracefully to avoid building click spam
                    self._emit_event(
                        AllianceHelpEventType.WARNING.value,
                        message="Badge persisted after click; terminating cleanly per SR-AH-003",
                        operation="VERIFY_HELP_DONE",
                    )
                    self._set_state(AllianceHelpState.COMPLETE)
                    self._report_progress(
                        "COMPLETE", "Alliance quick help sent; badge persisted (HELP_SENT)"
                    )
                    self._result = AllianceHelpResult.HELP_SENT
                    return self._result

        except Exception as e:
            self._set_state(AllianceHelpState.FAILED)
            self._error = f"Technical exception during alliance help execution: {e}"
            self._result = AllianceHelpResult.TECHNICAL_FAILURE
            return self._result

        finally:
            self._is_running = False
            self._end_time = time.time()
            self._finalize_run()

    def cancel(self) -> None:
        """Signal the task to gracefully cancel."""
        self._cancelled = True
        if self._can_transition(self.lifecycle_state, "CANCELLED"):
            self._set_lifecycle("CANCELLED", "CMD_CANCEL")

    def is_running(self) -> bool:
        """Return True if task is currently executing."""
        return self._is_running

    def last_result(self) -> Optional[AllianceHelpTaskResult]:
        """Return structured execution result of the most recent run()."""
        return self._last_result

    def status(self) -> Dict[str, Any]:
        """Return structured status and telemetry conforming to ADR-0005."""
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
        }
