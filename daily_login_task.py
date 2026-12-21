"""
daily_login_task.py - Daily Login Reward Automation Task for AOZ.

Automates claiming daily login rewards (Điểm danh đăng nhập hàng ngày):
  1. Detects Daily Login modal via header_daily_login_vi (or btn_daily_claim_green).
  2. If modal appears: clicks btn_daily_claim_green to claim reward.
  3. Awaits congratulations modal (header_congrats_vi) and dismisses it via ESC.
  4. Dismisses promotional ads/popups using find_close_x_button from entry_recovery.py.
  5. Verifies safe recovery to MAIN_CITY.
  6. If modal not found within timeout: infers reward already claimed, clears popups,
     and completes with ALREADY_CLAIMED (SKIPPED).

Adheres to ADR-0005 Programmatic Application Integration Contract:
  - Strongly typed DailyLoginConfig dataclass
  - Standard DailyLoginState and DailyLoginResult enums
  - Public contract methods: __init__, run, cancel, status, is_running, last_result
  - Fail-closed error handling and safety rules (True-color BGR preservation)
  - 10 standard lifecycle states (CREATED -> INITIALIZED -> READY -> RUNNING -> ...)
  - Error taxonomy: DailyLoginErrorCode (ERR-DL-*)
  - Event types: DailyLoginEventType (STATE_CHANGED, PROGRESS_UPDATED, WARNING, ERROR, COMPLETED)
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
from entry_recovery import dismiss_popup_esc_first as _dismiss_popup_esc_first


class DailyLoginState(Enum):
    """Execution states for the Daily Login Reward task."""
    ENTRY = "ENTRY"
    CHECKING_MODAL = "CHECKING_MODAL"
    CLAIMING_REWARD = "CLAIMING_REWARD"
    DISMISSING_CONGRATS = "DISMISSING_CONGRATS"
    RECOVERING_MAIN_CITY = "RECOVERING_MAIN_CITY"
    SKIPPED_ALREADY_CLAIMED = "SKIPPED_ALREADY_CLAIMED"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class DailyLoginResult(Enum):
    """Terminal outcomes for the Daily Login Reward task."""
    SUCCESS = "SUCCESS"
    ALREADY_CLAIMED = "ALREADY_CLAIMED"
    MODAL_NOT_FOUND = "MODAL_NOT_FOUND"
    CLAIM_CLICK_FAILED = "CLAIM_CLICK_FAILED"
    CONGRATS_DISMISS_FAILED = "CONGRATS_DISMISS_FAILED"
    ENTRY_RECOVERY_FAILED = "ENTRY_RECOVERY_FAILED"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"


class DailyLoginEventType(Enum):
    """Typed application-observable event names."""
    STATE_CHANGED = "STATE_CHANGED"
    PROGRESS_UPDATED = "PROGRESS_UPDATED"
    WARNING = "WARNING"
    ERROR = "ERROR"
    COMPLETED = "COMPLETED"


class DailyLoginErrorCode(Enum):
    """Standard ERR-DL-* error taxonomy."""
    ERR_DL_MODAL_NOT_FOUND = "ERR-DL-MODAL_NOT_FOUND"
    ERR_DL_CLAIM_CLICK_FAILED = "ERR-DL-CLAIM_CLICK_FAILED"
    ERR_DL_CONGRATS_DISMISS_FAILED = "ERR-DL-CONGRATS_DISMISS_FAILED"
    ERR_DL_ENTRY_RECOVERY_FAILED = "ERR-DL-ENTRY_RECOVERY_FAILED"
    ERR_DL_CANCELLED = "ERR-DL-CANCELLED"
    ERR_DL_TIMEOUT = "ERR-DL-TIMEOUT"
    ERR_DL_TECHNICAL_FAILURE = "ERR-DL-TECHNICAL_FAILURE"


# Terminal DailyLoginResult -> (error_code, recoverable, recovery_action)
_RESULT_ERROR_INFO: Dict[DailyLoginResult, Tuple[Optional[str], Optional[bool], Optional[str]]] = {
    DailyLoginResult.SUCCESS: (None, None, None),
    DailyLoginResult.ALREADY_CLAIMED: (None, None, None),
    DailyLoginResult.MODAL_NOT_FOUND: (
        DailyLoginErrorCode.ERR_DL_MODAL_NOT_FOUND.value,
        True,
        "VERIFY_GAME_LOGIN_STATE",
    ),
    DailyLoginResult.CLAIM_CLICK_FAILED: (
        DailyLoginErrorCode.ERR_DL_CLAIM_CLICK_FAILED.value,
        True,
        "RETRY_CLAIM_CLICK",
    ),
    DailyLoginResult.CONGRATS_DISMISS_FAILED: (
        DailyLoginErrorCode.ERR_DL_CONGRATS_DISMISS_FAILED.value,
        True,
        "DISMISS_POPUP_MANUALLY",
    ),
    DailyLoginResult.ENTRY_RECOVERY_FAILED: (
        DailyLoginErrorCode.ERR_DL_ENTRY_RECOVERY_FAILED.value,
        True,
        "RETRY_ENTRY_RECOVERY",
    ),
    DailyLoginResult.CANCELLED: (
        DailyLoginErrorCode.ERR_DL_CANCELLED.value,
        True,
        "RESUME_OR_RESTART",
    ),
    DailyLoginResult.TIMEOUT: (
        DailyLoginErrorCode.ERR_DL_TIMEOUT.value,
        True,
        "CHECK_EMULATOR_AND_RETRY",
    ),
    DailyLoginResult.TECHNICAL_FAILURE: (
        DailyLoginErrorCode.ERR_DL_TECHNICAL_FAILURE.value,
        False,
        "INSPECT_LOGS_AND_RESTART",
    ),
}


@dataclass
class DailyLoginTaskResult:
    """Structured execution result conforming to ADR-0005."""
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
class DailyLoginConfig:
    """Strongly typed configuration for Daily Login Reward."""
    timeout_s: float = 30.0
    modal_timeout_s: float = 8.0
    poll_interval_s: float = 0.5
    max_dismiss_attempts: int = 5
    max_recovery_attempts: int = 6
    header_threshold: float = 0.15
    claim_threshold: float = 0.15
    congrats_threshold: float = 0.15
    close_x_threshold: float = 0.06
    pattern_dir: str = "patterns"
    screenshot_dir: Optional[str] = None


class LandmarkPattern:
    """Encapsulates template image and bounding box metadata for CV matching."""

    def __init__(self, name: str, base_dir: str = "patterns"):
        self.name = name
        self.pattern: Optional[np.ndarray] = None
        self.ref_box: Optional[Tuple[Tuple[float, float], Tuple[float, float]]] = None

        search_dirs = [
            os.path.join(base_dir, "NewTasks"),
            os.path.join(base_dir, "Shared"),
            base_dir,
        ]

        for d in search_dirs:
            png_path = os.path.join(d, f"{name}.png")
            pkl_path = os.path.join(d, f"{name}.pickle")
            if os.path.exists(png_path):
                # Preserving True-color BGR (cv2.imread loads native BGR)
                self.pattern = cv2.imread(png_path)
                if os.path.exists(pkl_path):
                    try:
                        with open(pkl_path, "rb") as f:
                            data = pickle.load(f)
                            if "ref_box" in data:
                                self.ref_box = data["ref_box"]
                            elif "rectangles" in data:
                                boxes = data["rectangles"]
                                self.ref_box = boxes.get("ref", next(iter(boxes.values()), None))
                    except Exception as e:
                        print(f"[DailyLoginTask] Warning loading pickle {pkl_path}: {e}")
                break

    def is_loaded(self) -> bool:
        return self.pattern is not None

    def match(
        self,
        screenshot: Optional[np.ndarray],
        threshold: float = 0.15,
    ) -> Tuple[bool, float, Optional[Tuple[int, int]]]:
        """
        Detect landmark presence in screenshot.
        Preserves True-color BGR without channel swapping.
        Includes dual-color resilience fallback if adapter returns RGB stream.
        First attempts ROI matching using ref_box, then falls back to full template match.
        """
        if screenshot is None or self.pattern is None:
            return False, 1.0, None

        sh, sw = screenshot.shape[:2]
        ph, pw = self.pattern.shape[:2]

        if sh < ph or sw < pw:
            return False, 1.0, None

        def _do_match(sc: np.ndarray) -> Tuple[bool, float, Optional[Tuple[int, int]]]:
            # 1. ROI Matching using ref_box if available
            if self.ref_box is not None:
                try:
                    if sh != 652:
                        try:
                            from roi_adapter import adapt_box_pixel, get_anchor_for_frame, AnchorType
                            anchor = get_anchor_for_frame(self.name, self.ref_box)
                            (rx1, ry1), (rx2, ry2) = adapt_box_pixel(self.ref_box, sw, sh, anchor=anchor)
                        except Exception:
                            rx1 = max(0, min(int(self.ref_box[0][0] * sw), sw - 1))
                            ry1 = max(0, min(int(self.ref_box[0][1] * sh), sh - 1))
                            rx2 = max(rx1 + 1, min(int(self.ref_box[1][0] * sw), sw))
                            ry2 = max(ry1 + 1, min(int(self.ref_box[1][1] * sh), sh))
                    else:
                        rx1 = max(0, min(int(self.ref_box[0][0] * sw), sw - 1))
                        ry1 = max(0, min(int(self.ref_box[0][1] * sh), sh - 1))
                        rx2 = max(rx1 + 1, min(int(self.ref_box[1][0] * sw), sw))
                        ry2 = max(ry1 + 1, min(int(self.ref_box[1][1] * sh), sh))

                    roi = sc[ry1:ry2, rx1:rx2]
                    if roi.shape[0] == ph and roi.shape[1] == pw:
                        res = cv2.matchTemplate(roi, self.pattern, cv2.TM_SQDIFF_NORMED)
                        score = float(res[0][0])
                        if score <= threshold:
                            cx = (rx1 + rx2) // 2
                            cy = (ry1 + ry2) // 2
                            return True, score, (cx, cy)
                    elif roi.shape[0] >= ph and roi.shape[1] >= pw:
                        res = cv2.matchTemplate(roi, self.pattern, cv2.TM_SQDIFF_NORMED)
                        min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                        if min_val <= threshold:
                            cx = rx1 + min_loc[0] + pw // 2
                            cy = ry1 + min_loc[1] + ph // 2
                            return True, float(min_val), (cx, cy)
                except Exception:
                    pass

            # 2. Global Template Matching Fallback
            res = cv2.matchTemplate(sc, self.pattern, cv2.TM_SQDIFF_NORMED)
            min_val, _, min_loc, _ = cv2.minMaxLoc(res)
            if min_val <= threshold:
                cx = min_loc[0] + pw // 2
                cy = min_loc[1] + ph // 2
                return True, float(min_val), (cx, cy)

            return False, float(min_val), None

        matched, score, coords = _do_match(screenshot)
        if matched:
            return matched, score, coords

        # Dual-color resilience: fallback to channel-swapped match if adapter provides RGB stream
        if len(screenshot.shape) == 3 and screenshot.shape[2] == 3:
            try:
                sc_swapped = cv2.cvtColor(screenshot, cv2.COLOR_BGR2RGB)
                matched_sw, score_sw, coords_sw = _do_match(sc_swapped)
                if matched_sw or score_sw < score:
                    return matched_sw, score_sw, coords_sw
            except Exception:
                pass

        return matched, score, coords


class DailyLoginTask:
    """
    Daily Login Reward Task conforming to ADR-0005 programmatic contract.

    Lifecycle:
      1. ENTRY: Initialize task, inspect initial screen state.
      2. CHECKING_MODAL: Scan for header_daily_login_vi (or claim button).
         If not detected within timeout, conclude ALREADY_CLAIMED (SKIPPED).
      3. CLAIMING_REWARD: Locate and click btn_daily_claim_green.
      4. DISMISSING_CONGRATS: Wait for header_congrats_vi and dismiss via ESC.
      5. RECOVERING_MAIN_CITY: Dismiss promotional ads using find_close_x_button
         and ensure safe return to MAIN_CITY.
      6. COMPLETE: Terminal success (SUCCESS or ALREADY_CLAIMED).
    """

    # 10 standard lifecycle states (ADR-0005 lifecycle facet)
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

    _PROGRESS_PCT: Dict[str, float] = {
        "ENTRY": 10.0,
        "CHECKING_MODAL": 25.0,
        "CLAIMING_REWARD": 50.0,
        "DISMISSING_CONGRATS": 70.0,
        "RECOVERING_MAIN_CITY": 85.0,
        "SKIPPED_ALREADY_CLAIMED": 95.0,
        "COMPLETE": 100.0,
    }

    _MAX_EVENT_HISTORY = 200

    def __init__(
        self,
        adapter=None,
        config: Optional[DailyLoginConfig] = None,
        entry_recovery: Optional[EntryRecovery] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        on_state_change: Optional[Callable[[DailyLoginState, DailyLoginState], None]] = None,
        on_progress: Optional[Callable[[str, str], None]] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.adapter = adapter
        self.config = config or DailyLoginConfig()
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
        self._state: DailyLoginState = DailyLoginState.UNKNOWN
        self._result: Optional[DailyLoginResult] = None
        self._is_running: bool = False
        self._cancelled: bool = False
        self._error: Optional[str] = None
        self._start_time: Optional[float] = None
        self._end_time: Optional[float] = None

        # Application contract substance
        self.lifecycle_state: str = "CREATED"
        self._lifecycle_history: List[Dict[str, Any]] = []
        self.events: List[Dict[str, Any]] = []
        self._progress_pct: float = 0.0
        self._last_result: Optional[DailyLoginTaskResult] = None
        self._error_code: Optional[str] = None
        self._recoverable: Optional[bool] = None
        self._recovery_action: Optional[str] = None

        # Landmarks
        self.header_daily_login = LandmarkPattern("header_daily_login_vi", self.config.pattern_dir)
        self.btn_daily_claim = LandmarkPattern("btn_daily_claim_green", self.config.pattern_dir)
        self.header_congrats = LandmarkPattern("header_congrats_vi", self.config.pattern_dir)

    @staticmethod
    def config_schema() -> Dict[str, Any]:
        """Expose DailyLoginConfig schema."""
        return {
            "timeout_s": {
                "type": "number",
                "default": 30.0,
                "description": "Overall task timeout in seconds",
            },
            "modal_timeout_s": {
                "type": "number",
                "default": 8.0,
                "description": "Seconds to wait for daily login modal before skipping",
            },
            "poll_interval_s": {
                "type": "number",
                "default": 0.5,
                "description": "Polling interval between screen checks",
            },
            "max_dismiss_attempts": {
                "type": "integer",
                "default": 5,
                "description": "Maximum attempts to dismiss congratulations and ads",
            },
            "max_recovery_attempts": {
                "type": "integer",
                "default": 6,
                "description": "Maximum recovery attempts to reach MAIN_CITY",
            },
            "header_threshold": {
                "type": "number",
                "default": 0.15,
                "description": "Template match threshold for daily login header",
            },
            "claim_threshold": {
                "type": "number",
                "default": 0.15,
                "description": "Template match threshold for claim button",
            },
            "congrats_threshold": {
                "type": "number",
                "default": 0.15,
                "description": "Template match threshold for congratulations header",
            },
            "close_x_threshold": {
                "type": "number",
                "default": 0.06,
                "description": "Template match threshold for promotional Close X button",
            },
            "pattern_dir": {
                "type": "string",
                "default": "patterns",
                "description": "Root pattern templates directory",
            },
            "screenshot_dir": {
                "type": "string",
                "default": None,
                "description": "Optional debug screenshot directory",
            },
        }

    def last_result(self) -> Optional[DailyLoginTaskResult]:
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
        old_state = self.lifecycle_state
        if old_state == new_state:
            return True
        if new_state not in self._LIFECYCLE:
            print(f"[DailyLoginTask] Warning: unknown lifecycle state {new_state}")
            return False
        if not self._can_transition(old_state, new_state):
            print(
                f"[DailyLoginTask] Warning: illegal lifecycle transition "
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
            DailyLoginEventType.STATE_CHANGED.value,
            scope="LIFECYCLE",
            from_state=old_state,
            to_state=new_state,
            trigger=trigger,
            reason=reason,
        )
        return True

    def _ensure_lifecycle_running(self) -> None:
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
        event: Dict[str, Any] = {"event_type": event_type, "timestamp": time.time()}
        event.update(payload)
        self.events.append(event)
        if len(self.events) > self._MAX_EVENT_HISTORY:
            del self.events[: len(self.events) - self._MAX_EVENT_HISTORY]
        if self.on_event is not None:
            try:
                self.on_event(event)
            except Exception as e:
                print(f"[DailyLoginTask] Warning: on_event callback error: {e}")

    def _build_task_result(
        self,
        success: bool,
        error_code: Optional[str],
        recoverable: Optional[bool],
        recovery_action: Optional[str],
    ) -> DailyLoginTaskResult:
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
        summary = f"DailyLogin result={result_value}, state={self._state.value}"
        if self._error:
            summary = f"{summary}, error={self._error}"
        return DailyLoginTaskResult(
            success=success,
            result_type=result_value or DailyLoginResult.TECHNICAL_FAILURE.value,
            payload=payload,
            summary=summary,
            error_code=error_code,
            recoverable=recoverable,
            recovery_action=recovery_action,
        )

    def _finalize_run(self) -> None:
        try:
            if self._result is None:
                self._result = DailyLoginResult.TECHNICAL_FAILURE
                if self._error is None:
                    self._error = "Run terminated without a result"
            success = self._result in (DailyLoginResult.SUCCESS, DailyLoginResult.ALREADY_CLAIMED)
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
            elif self._result is DailyLoginResult.CANCELLED:
                terminal = "CANCELLED"
            else:
                terminal = "FAILED"
            if self.lifecycle_state in ("RUNNING", "PAUSED"):
                self._set_lifecycle(terminal, "EVT_FINISHED", reason=error_code)

            if not success and error_code:
                self._emit_event(
                    DailyLoginEventType.ERROR.value,
                    error_code=error_code,
                    message=self._error or error_code,
                    recoverable=bool(recoverable),
                    recovery_action=recovery_action,
                    result_type=self._result.value,
                )
            self._emit_event(
                DailyLoginEventType.COMPLETED.value,
                success=success,
                summary=self._last_result.summary,
                result_type=self._last_result.result_type,
                error_code=error_code,
            )
        except Exception as e:
            print(f"[DailyLoginTask] Warning: result finalization error: {e}")

    def _set_state(self, new_state: DailyLoginState) -> None:
        old_state = self._state
        self._state = new_state
        if old_state != new_state:
            self._emit_event(
                DailyLoginEventType.STATE_CHANGED.value,
                scope="DOMAIN",
                from_state=old_state.value,
                to_state=new_state.value,
            )
        if self.on_state_change is not None and old_state != new_state:
            try:
                self.on_state_change(old_state, new_state)
            except Exception as e:
                print(f"[DailyLoginTask] Warning: on_state_change callback error: {e}")
                self._emit_event(
                    DailyLoginEventType.WARNING.value,
                    message=f"on_state_change callback error: {e}",
                    operation="STATE_CHANGED",
                )

    def _report_progress(self, step: str, message: str) -> None:
        if self.on_progress is not None:
            try:
                self.on_progress(step, message)
            except Exception as e:
                print(f"[DailyLoginTask] Warning: on_progress callback error: {e}")
                self._emit_event(
                    DailyLoginEventType.WARNING.value,
                    message=f"on_progress callback error: {e}",
                    operation=step,
                )
        self._progress_pct = self._PROGRESS_PCT.get(step, self._progress_pct)
        self._emit_event(
            DailyLoginEventType.PROGRESS_UPDATED.value,
            percentage=self._progress_pct,
            operation=step,
            message=message,
        )

    def _check_cancellation(self, cancel_token=None) -> bool:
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
        if self._start_time is None:
            return False
        return (time.time() - self._start_time) > self.config.timeout_s

    def _capture_screenshot(self) -> Optional[np.ndarray]:
        if self.entry_recovery is not None:
            sc = self.entry_recovery.capture_screenshot()
            if sc is not None:
                return sc
        if self.adapter is not None:
            for method in ("capture_game_area", "capture", "capture_screenshot", "screencap"):
                fn = getattr(self.adapter, method, None)
                if callable(fn):
                    sc = fn()
                    if sc is not None:
                        return sc
        return None

    def _click(self, x: int, y: int) -> None:
        if self.entry_recovery is not None and hasattr(self.entry_recovery, "click"):
            self.entry_recovery.click(x, y)
        elif self.adapter is not None and hasattr(self.adapter, "click"):
            self.adapter.click(x, y)

    def _press_esc(self) -> None:
        if self.entry_recovery is not None and hasattr(self.entry_recovery, "press_esc"):
            self.entry_recovery.press_esc()
        elif self.adapter is not None:
            if hasattr(self.adapter, "android_keyevent"):
                self.adapter.android_keyevent(4)
            elif hasattr(self.adapter, "send_key"):
                self.adapter.send_key("{ESC}")

    def run(self, cancel_token=None) -> DailyLoginResult:
        """
        Execute the Daily Login Reward workflow.

        Args:
            cancel_token: Optional token or callable checked at every state transition.

        Returns:
            DailyLoginResult outcome enum.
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
        self._ensure_lifecycle_running()

        try:
            # Pre-flight cancellation check
            if self._check_cancellation(cancel_token):
                self._set_state(DailyLoginState.FAILED)
                self._result = DailyLoginResult.CANCELLED
                return self._result

            # -------------------------------------------------------------
            # Step 1: ENTRY
            # -------------------------------------------------------------
            self._set_state(DailyLoginState.ENTRY)
            self._report_progress("ENTRY", "Starting Daily Login Reward task")

            if self._check_cancellation(cancel_token):
                self._set_state(DailyLoginState.FAILED)
                self._result = DailyLoginResult.CANCELLED
                return self._result

            if self._check_timeout():
                self._set_state(DailyLoginState.FAILED)
                self._error = "Timeout reached during ENTRY state"
                self._result = DailyLoginResult.TIMEOUT
                return self._result

            # -------------------------------------------------------------
            # Step 2: CHECKING_MODAL
            # -------------------------------------------------------------
            self._set_state(DailyLoginState.CHECKING_MODAL)
            self._report_progress("CHECKING_MODAL", "Scanning for Daily Login modal")

            modal_found = False
            claim_pos = None
            modal_scan_start = time.time()

            while (time.time() - modal_scan_start) < self.config.modal_timeout_s:
                if self._check_cancellation(cancel_token):
                    self._set_state(DailyLoginState.FAILED)
                    self._result = DailyLoginResult.CANCELLED
                    return self._result

                if self._check_timeout():
                    self._set_state(DailyLoginState.FAILED)
                    self._error = "Timeout exceeded while scanning for modal"
                    self._result = DailyLoginResult.TIMEOUT
                    return self._result

                sc = self._capture_screenshot()
                if sc is None:
                    self._emit_event(
                        DailyLoginEventType.WARNING.value,
                        message="Screenshot returned None during modal check",
                        operation="CHECKING_MODAL",
                    )
                    self.sleep_fn(self.config.poll_interval_s)
                    continue

                # Check header landmark
                h_det, _, _ = self.header_daily_login.match(sc, threshold=self.config.header_threshold)
                # Check claim button landmark
                c_det, _, c_pos = self.btn_daily_claim.match(sc, threshold=self.config.claim_threshold)

                if h_det or c_det:
                    modal_found = True
                    claim_pos = c_pos
                    break

                self.sleep_fn(self.config.poll_interval_s)

            # Modal not found after timeout -> infer already claimed
            if not modal_found:
                self._set_state(DailyLoginState.SKIPPED_ALREADY_CLAIMED)
                self._report_progress(
                    "SKIPPED_ALREADY_CLAIMED",
                    "Daily login modal not found within timeout; reward inferred as already claimed",
                )

                # Clear promotional popups if any
                sc = self._capture_screenshot()
                if sc is not None:
                    close_pos = self.entry_recovery.find_close_x_button(
                        sc, threshold=self.config.close_x_threshold
                    )
                    if close_pos is not None:
                        # Popup policy: ESC first, Close X only as fallback.
                        if not _dismiss_popup_esc_first(self.entry_recovery, sc, close_pos,
                                                        self.config.close_x_threshold):
                            self._click(close_pos[0], close_pos[1])
                        self.sleep_fn(0.5)

                # Ensure UI is at MAIN_CITY
                self.entry_recovery.ensure_entry_state(
                    target_state=EntryState.MAIN_CITY,
                    max_attempts=self.config.max_recovery_attempts,
                    allow_esc=False,
                )

                self._set_state(DailyLoginState.COMPLETE)
                self._result = DailyLoginResult.ALREADY_CLAIMED
                return self._result

            # -------------------------------------------------------------
            # Step 3: CLAIMING_REWARD
            # -------------------------------------------------------------
            self._set_state(DailyLoginState.CLAIMING_REWARD)
            self._report_progress("CLAIMING_REWARD", "Modal detected; locating and clicking claim button")

            if self._check_cancellation(cancel_token):
                self._set_state(DailyLoginState.FAILED)
                self._result = DailyLoginResult.CANCELLED
                return self._result

            # If claim button was not located during modal scan, locate it now
            if claim_pos is None:
                sc = self._capture_screenshot()
                c_det, _, claim_pos = self.btn_daily_claim.match(sc, threshold=self.config.claim_threshold)

            if claim_pos is None:
                # Button not found -> fail-closed
                self._set_state(DailyLoginState.FAILED)
                self._error = "Modal open but claim button btn_daily_claim_green could not be located"
                self._result = DailyLoginResult.CLAIM_CLICK_FAILED
                return self._result

            # Click the claim button
            self._click(claim_pos[0], claim_pos[1])
            self.sleep_fn(1.0)

            # -------------------------------------------------------------
            # Step 4: DISMISSING_CONGRATS
            # -------------------------------------------------------------
            self._set_state(DailyLoginState.DISMISSING_CONGRATS)
            self._report_progress("DISMISSING_CONGRATS", "Waiting for congratulations modal and dismissing via ESC")

            if self._check_cancellation(cancel_token):
                self._set_state(DailyLoginState.FAILED)
                self._result = DailyLoginResult.CANCELLED
                return self._result

            congrats_seen = False
            congrats_start = time.time()
            congrats_wait_s = 4.0

            while (time.time() - congrats_start) < congrats_wait_s:
                sc = self._capture_screenshot()
                if sc is not None:
                    c_det, _, _ = self.header_congrats.match(sc, threshold=self.config.congrats_threshold)
                    if c_det:
                        congrats_seen = True
                        break
                self.sleep_fn(self.config.poll_interval_s)

            # Dismiss congratulations popup via neutral tap (safe, zero blind ESC)
            tap_y = int(sc.shape[0] / 2 + (500 - 326)) if (sc is not None and sc.shape[0] != 652) else 500
            self._click(200, tap_y)
            self.sleep_fn(1.0)

            # -------------------------------------------------------------
            # Step 5: RECOVERING_MAIN_CITY
            # -------------------------------------------------------------
            self._set_state(DailyLoginState.RECOVERING_MAIN_CITY)
            self._report_progress("RECOVERING_MAIN_CITY", "Clearing promotional ads and restoring MAIN_CITY")

            if self._check_cancellation(cancel_token):
                self._set_state(DailyLoginState.FAILED)
                self._result = DailyLoginResult.CANCELLED
                return self._result

            # First dismiss promotional popups safely
            self.entry_recovery.dismiss_all_popups(max_attempts=self.config.max_dismiss_attempts)

            # Ensure UI reaches MAIN_CITY without blind ESC
            reached, curr_st = self.entry_recovery.ensure_entry_state(
                target_state=EntryState.MAIN_CITY,
                max_attempts=self.config.max_dismiss_attempts,
                allow_esc=False,
            )

            # Final verification of MAIN_CITY state
            final_sc = self._capture_screenshot()
            final_st, _ = self.entry_recovery.detect_state(final_sc)

            if final_st == EntryState.MAIN_CITY:
                self._set_state(DailyLoginState.COMPLETE)
                self._report_progress("COMPLETE", "Daily login reward claimed successfully, MAIN_CITY verified")
                self._result = DailyLoginResult.SUCCESS
                return self._result
            else:
                self._set_state(DailyLoginState.FAILED)
                self._error = f"Unable to recover to MAIN_CITY after claiming reward; state is {final_st}"
                self._result = DailyLoginResult.ENTRY_RECOVERY_FAILED
                return self._result

        except Exception as e:
            self._set_state(DailyLoginState.FAILED)
            self._error = f"Technical exception during daily login execution: {e}"
            self._result = DailyLoginResult.TECHNICAL_FAILURE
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
        """Return structured execution telemetry conforming to ADR-0005."""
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
