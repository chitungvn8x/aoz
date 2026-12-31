"""
switch_account_task.py - Switch Account Task conforming to ADR-0005 programmatic contract.

Supports multi-account switching between farm accounts on LDPlayer and Phone Farm.
Guarantees:
- Zero hardcoded pixel coordinates (geometry-based relative ROI adaptation via roi_adapter).
- Password security: plain passwords decrypted only at exact typing execution; never stored in
  TaskResult, logs, or string representations.
- Cooperative cancellation token handling.
- Deterministic lifecycle transitions: CREATED -> INITIALIZED -> READY -> RUNNING -> COMPLETED / FAILED / CANCELLED.
- Safe execution: In-game navigation (Flow 1) or Direct Login Screen (Flow 2) with verification of Main City.
"""

from __future__ import annotations

import logging
import os
import pickle
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

from roi_adapter import AnchorType, adapt_box_center, adapt_box_pixel, get_anchor_for_frame

logger = logging.getLogger(__name__)


class SwitchAccountResult(str, Enum):
    """Business outcomes for SwitchAccountTask conforming to ADR-0005."""
    SUCCESS = "SUCCESS"
    ALREADY_ACTIVE = "ALREADY_ACTIVE"
    CANCELLED = "CANCELLED"
    LOGIN_FAILED = "LOGIN_FAILED"
    LANDMARK_NOT_FOUND = "LANDMARK_NOT_FOUND"
    CREDENTIAL_ERROR = "CREDENTIAL_ERROR"
    TIMEOUT = "TIMEOUT"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"


class SwitchAccountErrorCode(str, Enum):
    """Categorized error taxonomy conforming to ADR-0005."""
    ERR_SW_TIMEOUT = "ERR-SW-TIMEOUT"
    ERR_SW_LANDMARK_MISSING = "ERR-SW-LANDMARK-MISSING"
    ERR_SW_LOGIN_FAILED = "ERR-SW-LOGIN-FAILED"
    ERR_SW_CREDENTIAL_ERROR = "ERR-SW-CREDENTIAL-ERROR"
    ERR_SW_DEVICE_ERROR = "ERR-SW-DEVICE-ERROR"
    ERR_SW_TECHNICAL_FAILURE = "ERR-SW-TECHNICAL-FAILURE"


class SwitchAccountEventType(str, Enum):
    """Observable telemetry event types conforming to ADR-0005."""
    STATE_CHANGED = "STATE_CHANGED"
    PROGRESS_UPDATED = "PROGRESS_UPDATED"
    FLOW_DETECTED = "FLOW_DETECTED"
    CREDENTIAL_TYPED = "CREDENTIAL_TYPED"
    WARNING = "WARNING"
    ERROR = "ERROR"
    COMPLETED = "COMPLETED"


class SwitchAccountState(str, Enum):
    """Fine-grained operation states for internal state machine."""
    ENTRY = "ENTRY"
    CHECK_ACTIVE = "CHECK_ACTIVE"
    DETECT_FLOW = "DETECT_FLOW"
    OPEN_PLAYER_INFO = "OPEN_PLAYER_INFO"
    OPEN_ACCOUNT_TAB = "OPEN_ACCOUNT_TAB"
    CLICK_SWITCH_ACCOUNT = "CLICK_SWITCH_ACCOUNT"
    WAIT_LOGIN_SCREEN = "WAIT_LOGIN_SCREEN"
    ENTER_USERNAME = "ENTER_USERNAME"
    ENTER_PASSWORD = "ENTER_PASSWORD"
    CLICK_LOGIN = "CLICK_LOGIN"
    VERIFY_MAIN_CITY = "VERIFY_MAIN_CITY"
    COMPLETE = "COMPLETE"


_ERROR_TAXONOMY: Dict[SwitchAccountResult, Tuple[str, bool, str]] = {
    SwitchAccountResult.SUCCESS: (
        "SW_OK",
        False,
        "NONE",
    ),
    SwitchAccountResult.ALREADY_ACTIVE: (
        "SW_ALREADY_ACTIVE",
        False,
        "NONE",
    ),
    SwitchAccountResult.CANCELLED: (
        "SW_CANCELLED",
        False,
        "NONE",
    ),
    SwitchAccountResult.LOGIN_FAILED: (
        SwitchAccountErrorCode.ERR_SW_LOGIN_FAILED.value,
        True,
        "RETRY_SWITCH_OR_VERIFY_CREDENTIALS",
    ),
    SwitchAccountResult.LANDMARK_NOT_FOUND: (
        SwitchAccountErrorCode.ERR_SW_LANDMARK_MISSING.value,
        True,
        "CHECK_SCREEN_AND_RETRY",
    ),
    SwitchAccountResult.CREDENTIAL_ERROR: (
        SwitchAccountErrorCode.ERR_SW_CREDENTIAL_ERROR.value,
        False,
        "VERIFY_ACCOUNT_CREDENTIALS",
    ),
    SwitchAccountResult.TIMEOUT: (
        SwitchAccountErrorCode.ERR_SW_TIMEOUT.value,
        True,
        "CHECK_EMULATOR_AND_RETRY",
    ),
    SwitchAccountResult.TECHNICAL_FAILURE: (
        SwitchAccountErrorCode.ERR_SW_TECHNICAL_FAILURE.value,
        False,
        "INSPECT_LOGS_AND_RETRY",
    ),
}


@dataclass
class SwitchAccountTaskResult:
    """Structured execution result conforming to ADR-0005."""
    success: bool
    result_type: str
    payload: Dict[str, Any]
    summary: str
    error_code: Optional[str] = None
    recoverable: Optional[bool] = None
    recovery_action: Optional[str] = None

    def __repr__(self) -> str:
        safe_payload = {k: v for k, v in self.payload.items() if "pass" not in k.lower()}
        return (
            f"SwitchAccountTaskResult(success={self.success}, "
            f"result_type='{self.result_type}', "
            f"error_code={self.error_code}, "
            f"summary='{self.summary}', "
            f"payload={safe_payload})"
        )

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


DEFAULT_POST_LOGIN_VERIFY_TIMEOUT_S: float = 120.0


@dataclass
class SwitchAccountConfig:
    """Strongly typed configuration for SwitchAccountTask."""
    target_account_id: str = ""
    current_account_id: Optional[str] = None
    username: str = ""
    password: str = ""
    timeout_s: float = 45.0
    poll_interval_s: float = 0.5
    transition_timeout_s: float = 10.0
    login_timeout_s: float = DEFAULT_POST_LOGIN_VERIFY_TIMEOUT_S
    threshold: float = 0.50
    pattern_dir: str = "patterns/Switch_account"

    def __repr__(self) -> str:
        return (
            f"SwitchAccountConfig(target_account_id='{self.target_account_id}', "
            f"current_account_id='{self.current_account_id}', "
            f"username='{self.username}', "
            f"password='***', "
            f"timeout_s={self.timeout_s})"
        )


class LandmarkPattern:
    """
    Resilient landmark matcher conforming strictly to the modern AOZ Frame architecture
    (TM_CCOEFF_NORMED + BGR/RGB dual-channel resilience + bounded ROI search).
    Eliminates legacy blue-tint channel mismatch and prohibits unconstrained global scanning.
    """

    DEFAULT_THRESHOLDS = {
        "btn_open_player_info": 0.50,
        "tab_account": 0.50,
        "btn_switch_account": 0.50,
        "input_username": 0.50,
        "input_password": 0.50,
        "btn_login": 0.50,
    }

    MOVED_BUTTON_THRESHOLD = 0.75
    # Tall phones (S10+) draw the login form about 8% larger and lower than the adapted boxes, so the
    # password box lands on the username row. Offsets are measured from the green login button.
    LOGIN_FORM_SCALE = 1.08
    LOGIN_FORM_OFFSETS = {"input_username": (20, -88), "input_password": (20, -45), "btn_login": (0, 0)}

    def __init__(self, name: str, base_dir: str = "patterns/Switch_account"):
        self.name = name
        self.pattern: Optional[np.ndarray] = None
        self.ref_box: Optional[Tuple[Tuple[float, float], Tuple[float, float]]] = None
        self._source_dir = base_dir
        self.threshold = self.DEFAULT_THRESHOLDS.get(name, 0.50)

        search_dirs = [
            base_dir,
            os.path.join(base_dir, "Switch_account"),
            os.path.join("screenshots", "Switch_account"),
            os.path.join("patterns", "Switch_account"),
        ]

        for d in search_dirs:
            png_path = os.path.join(d, f"{name}.png")
            pkl_path = os.path.join(d, f"{name}.pickle")
            if os.path.exists(png_path):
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
                            elif name in data:
                                self.ref_box = data[name]
                    except Exception as e:
                        logger.debug("Error loading pickle %s: %s", pkl_path, e)
                break

    def is_loaded(self) -> bool:
        return self.pattern is not None

    def _match_moved_login_form(self, screenshot: np.ndarray) -> Optional[Tuple[bool, float, Tuple[int, int]]]:
        """Locate this landmark from the login button, only when the form is not at its usual place.

        Phones where the login button is found in its adapted box (Note10+, LDPlayer) never get here.
        """
        sh, sw = screenshot.shape[:2]
        button = self if self.name == "btn_login" else LandmarkPattern("btn_login", self._source_dir)
        if button.pattern is None or button.ref_box is None or sw < 300:
            return None
        k = sw / 400.0
        pattern = cv2.resize(button.pattern, None, fx=self.LOGIN_FORM_SCALE * k, fy=self.LOGIN_FORM_SCALE * k)
        x1, y1 = int(0.20 * sw), int(0.55 * sh)
        area = screenshot[y1:int(0.95 * sh), x1:int(0.80 * sw)]
        if area.shape[0] < pattern.shape[0] or area.shape[1] < pattern.shape[1]:
            return None
        _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, pattern, cv2.TM_CCOEFF_NORMED))
        if score < self.MOVED_BUTTON_THRESHOLD:
            return None
        if button._match_in_box(screenshot)[0]:
            return None
        # The register form has a similar green button; only the login form has the padlock row above it.
        padlock = LandmarkPattern("input_password", self._source_dir).pattern
        if padlock is None:
            return None
        icon = cv2.resize(padlock[:, :30], None, fx=self.LOGIN_FORM_SCALE * k, fy=self.LOGIN_FORM_SCALE * k)
        by, bx = y1 + loc[1] + pattern.shape[0] // 2, x1 + loc[0] + pattern.shape[1] // 2
        row = screenshot[max(0, by - round(70 * k)):by - round(20 * k), max(0, bx - round(145 * k)):bx - round(85 * k)]
        if row.shape[0] < icon.shape[0] or row.shape[1] < icon.shape[1] or \
                cv2.minMaxLoc(cv2.matchTemplate(row, icon, cv2.TM_CCOEFF_NORMED))[1] < 0.60:
            return None
        cx, cy = x1 + loc[0] + pattern.shape[1] // 2, y1 + loc[1] + pattern.shape[0] // 2
        anchor = get_anchor_for_frame(button.name, button.ref_box)
        _, usual_y = adapt_box_center(button.ref_box, actual_width=sw, actual_height=sh, anchor=anchor)
        if abs(cy - usual_y) <= 20 * k:
            return None
        dx, dy = self.LOGIN_FORM_OFFSETS[self.name]
        return True, float(score), (round(cx + dx * k), round(cy + dy * k))

    def match(
        self,
        screenshot: Optional[np.ndarray],
        threshold: Optional[float] = None,
    ) -> Tuple[bool, float, Optional[Tuple[int, int]]]:
        """
        Color-robust template matching using TM_CCOEFF_NORMED with ROI Anchor adaptation
        and BGR <-> RGB dual-channel check. Bounded locally (+/- 8% margin), never blind global search.
        """
        if screenshot is None or self.pattern is None:
            return False, 0.0, None

        if self.name in self.LOGIN_FORM_OFFSETS and self.ref_box is not None:
            moved = self._match_moved_login_form(screenshot)
            if moved is not None:
                return moved
        return self._match_in_box(screenshot, threshold)

    def _match_in_box(
        self,
        screenshot: np.ndarray,
        threshold: Optional[float] = None,
    ) -> Tuple[bool, float, Optional[Tuple[int, int]]]:
        """Match around the adapted reference box."""
        thr = threshold if threshold is not None else self.threshold
        sh, sw = screenshot.shape[:2]
        pat_h, pat_w = self.pattern.shape[:2]

        if sh < pat_h or sw < pat_w:
            return False, 0.0, None

        # Calculate adapted ROI
        if self.ref_box is not None:
            anchor = get_anchor_for_frame(self.name, self.ref_box)
            (rx1, ry1), (rx2, ry2) = adapt_box_pixel(
                self.ref_box, actual_width=sw, actual_height=sh, anchor=anchor
            )
        else:
            rx1, ry1, rx2, ry2 = 0, 0, sw, sh

        # Bounded local search (+/- margin around adapted ref_box)
        margin_x = int(0.08 * sw)
        # Keep vertical margin bounded to avoid bleeding into adjacent fields, while ensuring pattern fits across diverse device aspect ratios
        box_h = ry2 - ry1
        margin_y = min(int(0.08 * sh), max(int(pat_h * 0.5), int(box_h * 0.35)))
        sx1 = max(0, rx1 - margin_x)
        sy1 = max(0, ry1 - margin_y)
        sx2 = min(sw, rx2 + margin_x)
        sy2 = min(sh, ry2 + margin_y)

        search_region = screenshot[sy1:sy2, sx1:sx2]
        if search_region.shape[0] < pat_h or search_region.shape[1] < pat_w:
            return False, 0.0, None

        def _match_region(region: np.ndarray, pattern: np.ndarray) -> Tuple[float, Tuple[int, int]]:
            res = cv2.matchTemplate(region, pattern, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            best_s = float(max_val)
            best_l = max_loc
            # Dual-channel resilience (handles BGR <-> RGB swapped channels / blue tint)
            if region.ndim == 3 and region.shape[2] == 3 and best_s < thr:
                conv = cv2.cvtColor(region, cv2.COLOR_RGB2BGR)
                res_c = cv2.matchTemplate(conv, pattern, cv2.TM_CCOEFF_NORMED)
                _, max_c, _, max_lc = cv2.minMaxLoc(res_c)
                if float(max_c) > best_s:
                    best_s = float(max_c)
                    best_l = max_lc
            return best_s, best_l

        best_score, best_loc = _match_region(search_region, self.pattern)
        # The player-info HUD icon also renders 10% larger than the saved crop.
        # TC02 MAIN_CITY/WORLD_MAP captures reproduce this scale mismatch. Keep
        # the same bounded ROI, threshold and anchor; do not alter other landmarks.
        if best_score < thr and self.name == "btn_open_player_info" and self.ref_box is not None:
            dyn_scale = 1.10 * (sw / 400.0)
            scaled = cv2.resize(self.pattern, None, fx=dyn_scale, fy=dyn_scale,
                                interpolation=cv2.INTER_LINEAR)
            if (search_region.shape[0] >= scaled.shape[0]
                    and search_region.shape[1] >= scaled.shape[1]):
                scaled_score, scaled_loc = _match_region(search_region, scaled)
                if scaled_score > best_score:
                    best_score, best_loc = scaled_score, scaled_loc
        # On tall phones the account page puts this button below the adapted box (S10+: 29 px).
        # Look down the centre column in true colour only: the red "start a new game" button
        # right under it scores below 0.3, but would look blue with swapped channels.
        if best_score < thr and self.name == "btn_switch_account":
            x1, y1 = int(0.20 * sw), int(0.50 * sh)
            column = screenshot[y1:int(0.80 * sh), x1:int(0.80 * sw)]
            if column.shape[0] >= pat_h and column.shape[1] >= pat_w:
                _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(column, self.pattern, cv2.TM_CCOEFF_NORMED))
                if score >= self.MOVED_BUTTON_THRESHOLD:
                    return True, float(score), (x1 + loc[0] + pat_w // 2, y1 + loc[1] + pat_h // 2)
        if best_score >= thr:
            if self.ref_box is not None:
                cx, cy = adapt_box_center(self.ref_box, actual_width=sw, actual_height=sh, anchor=anchor)
            else:
                cx = sx1 + best_loc[0] + pat_w // 2
                cy = sy1 + best_loc[1] + pat_h // 2
            return True, best_score, (cx, cy)

        return False, best_score, None



class SwitchAccountTask:
    """
    SwitchAccountTask conforming to ADR-0005 programmatic interface boundary.
    Performs account switching orchestrations across LDPlayer and physical phone devices.
    """

    # ADR-0005 Lifecycle states
    _LIFECYCLE: List[str] = [
        "CREATED",
        "INITIALIZED",
        "READY",
        "RUNNING",
        "STOPPING",
        "STOPPED",
        "COMPLETED",
        "FAILED",
        "CANCELLED",
    ]

    _ALLOWED_TRANSITIONS: Dict[str, Tuple[str, ...]] = {
        "CREATED": ("INITIALIZED",),
        "INITIALIZED": ("READY", "FAILED"),
        "READY": ("RUNNING", "CANCELLED"),
        "RUNNING": ("STOPPING", "COMPLETED", "FAILED", "CANCELLED"),
        "STOPPING": ("STOPPED", "FAILED"),
        "STOPPED": ("INITIALIZED", "READY"),
        "COMPLETED": ("INITIALIZED", "READY"),
        "FAILED": ("INITIALIZED", "READY"),
        "CANCELLED": ("INITIALIZED", "READY"),
    }

    _PROGRESS_PCT: Dict[str, float] = {
        "ENTRY": 5.0,
        "CHECK_ACTIVE": 10.0,
        "DETECT_FLOW": 20.0,
        "OPEN_PLAYER_INFO": 35.0,
        "OPEN_ACCOUNT_TAB": 50.0,
        "CLICK_SWITCH_ACCOUNT": 65.0,
        "WAIT_LOGIN_SCREEN": 75.0,
        "ENTER_CREDENTIALS": 85.0,
        "CLICK_LOGIN": 90.0,
        "VERIFY_MAIN_CITY": 95.0,
        "COMPLETE": 100.0,
    }

    def __init__(
        self,
        adapter: Any,
        config: Optional[SwitchAccountConfig] = None,
        entry_recovery: Optional[Any] = None,
        event_callback: Optional[Callable[[str, Dict[str, Any]], None]] = None,
        sleep_fn: Optional[Callable[[float], None]] = None,
        **kwargs,
    ):
        self.adapter = adapter
        if config is not None:
            self.config = config
        else:
            cfg_dict = {k: v for k, v in kwargs.items() if hasattr(SwitchAccountConfig, k)}
            self.config = SwitchAccountConfig(**cfg_dict)

        self.event_callback = event_callback
        self._sleep = sleep_fn if sleep_fn is not None else time.sleep

        # Lifecycle State
        self.lifecycle_state = "CREATED"
        self._cancel_requested = False
        self._stop_requested = False
        self._start_time: float = 0.0
        self._last_result: Optional[SwitchAccountTaskResult] = None
        self._event_history: List[Dict[str, Any]] = []

        # EntryRecovery guard
        if entry_recovery is not None:
            self.entry_recovery = entry_recovery
        else:
            try:
                from adaptive_entry_guard import create_entry_recovery
                self.entry_recovery = create_entry_recovery(adapter)
            except Exception:
                try:
                    from entry_recovery import EntryRecovery
                    self.entry_recovery = EntryRecovery(adapter=adapter)
                except Exception:
                    self.entry_recovery = None

        # Landmarks
        pdir = self.config.pattern_dir
        self.btn_open_player_info = LandmarkPattern("btn_open_player_info", pdir)
        self.tab_account = LandmarkPattern("tab_account", pdir)
        self.btn_switch_account = LandmarkPattern("btn_switch_account", pdir)
        self.input_username = LandmarkPattern("input_username", pdir)
        self.input_password = LandmarkPattern("input_password", pdir)
        self.btn_login = LandmarkPattern("btn_login", pdir)

        self._transition_to("INITIALIZED")
        self._transition_to("READY")

    # -- ADR-0005 Lifecycle & Telemetry Methods --------------------------------

    def _transition_to(self, new_state: str) -> None:
        allowed = self._ALLOWED_TRANSITIONS.get(self.lifecycle_state, ())
        if new_state not in allowed:
            logger.warning("Illegal transition %s -> %s ignored", self.lifecycle_state, new_state)
            return

        old_state = self.lifecycle_state
        self.lifecycle_state = new_state
        self._emit_event(
            SwitchAccountEventType.STATE_CHANGED.value,
            {"from_state": old_state, "to_state": new_state},
        )

    def _emit_event(self, event_type: str, data: Optional[Dict[str, Any]] = None) -> None:
        payload = data or {}
        event_record = {
            "event_type": event_type,
            "lifecycle_state": self.lifecycle_state,
            "timestamp": time.time(),
            "data": payload,
        }
        self._event_history.append(event_record)
        if len(self._event_history) > 200:
            self._event_history.pop(0)

        if self.event_callback:
            try:
                self.event_callback(event_type, event_record)
            except Exception as e:
                logger.debug("event_callback error: %s", e)

    def cancel(self) -> None:
        """Cooperative cancellation token."""
        self._cancel_requested = True
        self._emit_event(
            SwitchAccountEventType.WARNING.value,
            {"reason": "Cancellation requested by supervisor"},
        )

    def stop(self) -> None:
        """Cooperative stop token."""
        self._stop_requested = True
        self._emit_event(
            SwitchAccountEventType.WARNING.value,
            {"reason": "Stop requested by supervisor"},
        )

    def status(self) -> Dict[str, Any]:
        """ADR-0005 structured status facet."""
        elapsed = time.time() - self._start_time if self._start_time > 0 else 0.0
        return {
            "lifecycle_state": self.lifecycle_state,
            "task_key": "switch_account",
            "target_account_id": self.config.target_account_id,
            "elapsed_seconds": round(elapsed, 2),
            "cancelled": self._cancel_requested,
            "stopped": self._stop_requested,
        }

    def last_result(self) -> Optional[SwitchAccountTaskResult]:
        return self._last_result

    @classmethod
    def config_schema(cls) -> Dict[str, Any]:
        """JSON Schema representation of SwitchAccountConfig."""
        return {
            "type": "object",
            "properties": {
                "target_account_id": {"type": "string", "default": ""},
                "current_account_id": {"type": "string", "default": ""},
                "username": {"type": "string", "default": ""},
                "password": {"type": "string", "default": ""},
                "timeout_s": {"type": "number", "default": 45.0, "minimum": 5.0, "maximum": 180.0},
                "poll_interval_s": {"type": "number", "default": 0.5, "minimum": 0.1, "maximum": 5.0},
            },
            "required": ["target_account_id"],
        }

    # -- Helpers ---------------------------------------------------------------

    def _capture_screen(self) -> Optional[np.ndarray]:
        if self.entry_recovery is not None and hasattr(self.entry_recovery, "capture_screenshot"):
            return self.entry_recovery.capture_screenshot()
        if hasattr(self.adapter, "capture_screenshot"):
            return self.adapter.capture_screenshot()
        if hasattr(self.adapter, "capture_game_area"):
            return self.adapter.capture_game_area()
        if hasattr(self.adapter, "capture"):
            return self.adapter.capture()
        return None

    def _click_coord(self, x: int, y: int) -> None:
        if hasattr(self.adapter, "android_tap"):
            try:
                self.adapter.android_tap(x, y)
                return
            except Exception as e:
                logger.warning("android_tap failed, falling back to adapter.click: %s", e)
        if hasattr(self.adapter, "click"):
            self.adapter.click(x, y)

    def _type_text(self, text: str) -> None:
        if hasattr(self.adapter, "type_text"):
            self.adapter.type_text(text)
        elif hasattr(self.adapter, "input_text"):
            self.adapter.input_text(text)
        elif hasattr(self.adapter, "android_input_text"):
            self.adapter.android_input_text(text)
        else:
            raise NotImplementedError(
                f"Adapter {type(self.adapter).__name__} does not provide a typing interface "
                f"(type_text / input_text / android_input_text)"
            )

    def _press_key_combo(self, modifier: str, key: str) -> None:
        if hasattr(self.adapter, "press_key_combo"):
            self.adapter.press_key_combo(modifier, key)
        elif hasattr(self.adapter, "android_keyevent"):
            # Select all and delete on Android
            # keycode 29 = A, 67 = DEL, 113 = CTRL_LEFT
            self.adapter.android_keyevent(67)

    def _clear_field(self) -> None:
        """Thoroughly clear input field on Android / Desktop."""
        try:
            if hasattr(self.adapter, "clear_field") and callable(self.adapter.clear_field):
                self.adapter.clear_field()
                return
            if hasattr(self.adapter, "android_keyevent"):
                # Move cursor to end, then send multiple DEL keyevents to wipe any residual text
                self.adapter.android_keyevent(123)  # KEYCODE_MOVE_END
                self._sleep(0.05)
                for _ in range(40):
                    self.adapter.android_keyevent(67)  # KEYCODE_DEL
            elif hasattr(self.adapter, "press_key_combo"):
                self._press_key_combo("ctrl", "a")
                self._sleep(0.05)
                if hasattr(self.adapter, "send_key"):
                    self.adapter.send_key("{BACKSPACE}")
        except Exception as e:
            logger.debug("Field clear warning: %s", e)

    def _confirm_ime(self) -> None:
        """Confirm / commit input on active IME and settle focus."""
        if hasattr(self.adapter, "confirm_ime") and callable(self.adapter.confirm_ime):
            self.adapter.confirm_ime()
        elif hasattr(self.adapter, "android_keyevent"):
            dev_type = getattr(self.adapter, "device_type", None)
            if dev_type == "PHONE" or (hasattr(self.adapter, "supports_shake") and not self.adapter.supports_shake):
                self.adapter.android_keyevent(66)  # KEYCODE_ENTER
                self._sleep(0.3)

    def _dismiss_ime(self) -> None:
        """Dismiss / hide soft keyboard to reveal buttons obscured by IME."""
        if hasattr(self.adapter, "dismiss_ime") and callable(self.adapter.dismiss_ime):
            self.adapter.dismiss_ime()
        elif hasattr(self.adapter, "android_keyevent"):
            dev_type = getattr(self.adapter, "device_type", None)
            if dev_type == "PHONE" or (hasattr(self.adapter, "supports_shake") and not self.adapter.supports_shake):
                self.adapter.android_keyevent(66)
                self._sleep(0.2)

    def _ensure_field_focused(self, x: int, y: int, field_type: str = "password") -> bool:
        """Ensure input field receives focus before typing."""
        if hasattr(self.adapter, "ensure_field_focused") and callable(self.adapter.ensure_field_focused):
            return bool(self.adapter.ensure_field_focused(x, y, field_type))
        # Default fallback: click the coordinate
        self._click_coord(x, y)
        self._sleep(0.3)
        if hasattr(self.adapter, "is_field_focused") and callable(self.adapter.is_field_focused):
            if not self.adapter.is_field_focused(field_type):
                self._click_coord(x, y + 10)
                self._sleep(0.3)
            return bool(self.adapter.is_field_focused(field_type))
        return True

    def _build_result(
        self,
        result_type: SwitchAccountResult,
        summary: str,
        payload_extra: Optional[Dict[str, Any]] = None,
    ) -> SwitchAccountTaskResult:
        err_code, rec, rec_act = _ERROR_TAXONOMY.get(
            result_type,
            (SwitchAccountErrorCode.ERR_SW_TECHNICAL_FAILURE.value, False, "INSPECT_LOGS"),
        )
        success = result_type in (SwitchAccountResult.SUCCESS, SwitchAccountResult.ALREADY_ACTIVE)

        payload: Dict[str, Any] = {
            "target_account_id": self.config.target_account_id,
            "username": self.config.username,
            "elapsed_seconds": round(time.time() - self._start_time, 2) if self._start_time > 0 else 0.0,
        }
        if payload_extra:
            payload.update(payload_extra)

        # SECURITY INVARIANT: Strip any accidental password keys
        safe_payload = {k: v for k, v in payload.items() if "pass" not in k.lower()}

        res = SwitchAccountTaskResult(
            success=success,
            result_type=result_type.value,
            payload=safe_payload,
            summary=summary,
            error_code=None if success else err_code,
            recoverable=rec,
            recovery_action=rec_act,
        )
        self._last_result = res
        return res

    def _wait_for_landmark(
        self,
        landmark: LandmarkPattern,
        timeout_s: float,
        threshold: Optional[float] = None,
        desc: str = "",
    ) -> Optional[Tuple[int, int]]:
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            if self._cancel_requested or self._stop_requested:
                return None
            screen = self._capture_screen()
            matched, score, coords = landmark.match(screen, threshold=threshold)
            if matched and coords is not None:
                return coords
            self._sleep(self.config.poll_interval_s)
        logger.warning("Timed out waiting for landmark '%s' (%s)", landmark.name, desc)
        return None

    landed_in_opening = False                # the login worked, but the character was never played

    def _verify_logged_in_state(self, timeout_s: float = DEFAULT_POST_LOGIN_VERIFY_TIMEOUT_S) -> bool:
        """Verify that game transitions to Main City / World Map after login, dismissing any popups."""
        deadline = time.time() + timeout_s
        tutorial_check_at = time.time() + 10.0
        while time.time() < deadline:
            if self._cancel_requested or self._stop_requested:
                return False

            screen = self._capture_screen()

            # 1. Fast check with entry_recovery if already at Main City or World Map
            if self.entry_recovery is not None:
                try:
                    from entry_recovery import EntryState
                    st, _ = self.entry_recovery.detect_state(screen)
                    if st in (EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY):
                        return True
                except Exception as e:
                    logger.debug("entry_recovery.detect_state error: %s", e)

            # 2. Check if still at login screen
            if screen is not None:
                try:
                    matched_login, _, _ = self.btn_login.match(screen, threshold=self.config.threshold)
                    if matched_login:
                        self._sleep(self.config.poll_interval_s)
                        continue
                except StopIteration:
                    pass

            # A character that was registered but never played starts in the opening battles: no city will come.
            # The engine plays them; do not tap around in there until the timeout.
            if time.time() >= tutorial_check_at:
                try:
                    from account_creation_task import opening_on_screen
                    if opening_on_screen(self.adapter, wait=self._sleep):
                        self.landed_in_opening = True
                        logger.info("Login landed in the opening battles of a new character.")
                        return False
                except Exception as e:
                    logger.debug("opening check error: %s", e)
                tutorial_check_at = time.time() + 10.0

            # 3. Use entry_recovery to dismiss post-login ads/banners with bounded recovery slice
            # Bounded slice prevents inner recovery from blocking the outer loop deadline (max_attempts=2 per slice)
            if self.entry_recovery is not None:
                try:
                    from entry_recovery import EntryState
                    if hasattr(self.entry_recovery, "ensure_entry_state"):
                        remaining_budget = deadline - time.time()
                        if remaining_budget > 0.5:
                            # Run short bounded recovery slice
                            ok, final_st = self.entry_recovery.ensure_entry_state(
                                target_state=EntryState.MAIN_CITY,
                                max_attempts=2,
                                allow_esc=False,
                            )
                            if ok and final_st in (EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY):
                                return True
                except Exception as e:
                    logger.debug("entry_recovery.ensure_entry_state error: %s", e)

            # 4. Fallback landmark check
            try:
                matched_info, _, _ = self.btn_open_player_info.match(screen, threshold=self.config.threshold)
                if matched_info:
                    return True
            except Exception:
                pass

            self._sleep(self.config.poll_interval_s)
        return False

    # -- Execution Entry Point -------------------------------------------------

    def execute_request(self, request: Dict[str, Any]) -> SwitchAccountTaskResult:
        """ADR-0005 execute_request entry point."""
        for k, v in request.items():
            if hasattr(self.config, k):
                setattr(self.config, k, v)
        return self.run()

    def run(self) -> SwitchAccountTaskResult:
        """
        Execute the account switch workflow.
        Returns SwitchAccountTaskResult conforming strictly to ADR-0005.
        """
        self._start_time = time.time()
        self._transition_to("RUNNING")

        try:
            # 1. Active Check: Already on target account
            self._emit_event(
                SwitchAccountEventType.PROGRESS_UPDATED.value,
                {"progress": self._PROGRESS_PCT["CHECK_ACTIVE"], "state": SwitchAccountState.CHECK_ACTIVE.value},
            )
            if (
                self.config.current_account_id
                and self.config.target_account_id
                and self.config.current_account_id == self.config.target_account_id
            ):
                self._transition_to("COMPLETED")
                return self._build_result(
                    SwitchAccountResult.ALREADY_ACTIVE,
                    f"Already on target account '{self.config.target_account_id}'. Switch bypassed.",
                )

            # Check cooperative cancellation
            if self._cancel_requested:
                self._transition_to("CANCELLED")
                return self._build_result(SwitchAccountResult.CANCELLED, "Switch account cancelled before start.")

            # Validate credentials before UI clicks
            if not self.config.username or not self.config.password:
                self._transition_to("FAILED")
                return self._build_result(
                    SwitchAccountResult.CREDENTIAL_ERROR,
                    "Target account username or password missing.",
                )

            # 2. Flow Detection: Detect whether already at Login screen or In Game
            self._emit_event(
                SwitchAccountEventType.PROGRESS_UPDATED.value,
                {"progress": self._PROGRESS_PCT["DETECT_FLOW"], "state": SwitchAccountState.DETECT_FLOW.value},
            )
            initial_screen = self._capture_screen()
            is_at_login = False

            if initial_screen is not None:
                login_match, _, _ = self.btn_login.match(initial_screen, threshold=self.config.threshold)
                user_match, _, _ = self.input_username.match(initial_screen, threshold=self.config.threshold)
                if login_match or user_match:
                    is_at_login = True

            flow_name = "FLOW_2_DIRECT_LOGIN" if is_at_login else "FLOW_1_IN_GAME"
            self._emit_event(
                SwitchAccountEventType.FLOW_DETECTED.value,
                {"flow": flow_name},
            )

            # 3. Flow 1: In Game navigation to Login Screen
            if not is_at_login:
                # Step 1: Click btn_open_player_info
                self._emit_event(
                    SwitchAccountEventType.PROGRESS_UPDATED.value,
                    {"progress": self._PROGRESS_PCT["OPEN_PLAYER_INFO"], "state": SwitchAccountState.OPEN_PLAYER_INFO.value},
                )
                info_coords = self._wait_for_landmark(
                    self.btn_open_player_info,
                    timeout_s=self.config.transition_timeout_s,
                    threshold=self.config.threshold,
                    desc="Player Info Button",
                )
                if not info_coords:
                    if self._cancel_requested:
                        self._transition_to("CANCELLED")
                        return self._build_result(SwitchAccountResult.CANCELLED, "Cancelled waiting for player info button.")
                    self._transition_to("FAILED")
                    return self._build_result(
                        SwitchAccountResult.LANDMARK_NOT_FOUND,
                        "Could not locate 'btn_open_player_info' in game screen.",
                    )

                self._click_coord(info_coords[0], info_coords[1])
                self._sleep(1.0)

                # Step 2: Click tab_account
                self._emit_event(
                    SwitchAccountEventType.PROGRESS_UPDATED.value,
                    {"progress": self._PROGRESS_PCT["OPEN_ACCOUNT_TAB"], "state": SwitchAccountState.OPEN_ACCOUNT_TAB.value},
                )
                tab_coords = self._wait_for_landmark(
                    self.tab_account,
                    timeout_s=self.config.transition_timeout_s,
                    threshold=self.config.threshold,
                    desc="Account Tab",
                )
                if not tab_coords:
                    if self._cancel_requested:
                        self._transition_to("CANCELLED")
                        return self._build_result(SwitchAccountResult.CANCELLED, "Cancelled waiting for account tab.")
                    self._transition_to("FAILED")
                    return self._build_result(
                        SwitchAccountResult.LANDMARK_NOT_FOUND,
                        "Could not locate 'tab_account' in player info screen.",
                    )

                self._click_coord(tab_coords[0], tab_coords[1])
                self._sleep(1.0)

                # Step 3: Click btn_switch_account
                self._emit_event(
                    SwitchAccountEventType.PROGRESS_UPDATED.value,
                    {"progress": self._PROGRESS_PCT["CLICK_SWITCH_ACCOUNT"], "state": SwitchAccountState.CLICK_SWITCH_ACCOUNT.value},
                )
                switch_btn_coords = self._wait_for_landmark(
                    self.btn_switch_account,
                    timeout_s=self.config.transition_timeout_s,
                    threshold=self.config.threshold,
                    desc="Switch Account Button",
                )
                if not switch_btn_coords:
                    if self._cancel_requested:
                        self._transition_to("CANCELLED")
                        return self._build_result(SwitchAccountResult.CANCELLED, "Cancelled waiting for switch account button.")
                    self._transition_to("FAILED")
                    return self._build_result(
                        SwitchAccountResult.LANDMARK_NOT_FOUND,
                        "Could not locate 'btn_switch_account' in account tab.",
                    )

                self._click_coord(switch_btn_coords[0], switch_btn_coords[1])
                self._sleep(1.5)

            # 4. Wait for Login Screen
            self._emit_event(
                SwitchAccountEventType.PROGRESS_UPDATED.value,
                {"progress": self._PROGRESS_PCT["WAIT_LOGIN_SCREEN"], "state": SwitchAccountState.WAIT_LOGIN_SCREEN.value},
            )
            user_input_coords = self._wait_for_landmark(
                self.input_username,
                timeout_s=self.config.transition_timeout_s,
                threshold=self.config.threshold,
                desc="Username Input Field",
            )
            if not user_input_coords:
                if self._cancel_requested:
                    self._transition_to("CANCELLED")
                    return self._build_result(SwitchAccountResult.CANCELLED, "Cancelled waiting for login screen.")
                self._transition_to("FAILED")
                return self._build_result(
                    SwitchAccountResult.LANDMARK_NOT_FOUND,
                    "Login screen not detected: missing 'input_username'.",
                )

            # 5. Type Username & Password
            self._emit_event(
                SwitchAccountEventType.PROGRESS_UPDATED.value,
                {"progress": self._PROGRESS_PCT["ENTER_CREDENTIALS"], "state": SwitchAccountState.ENTER_USERNAME.value},
            )

            # Click username field & type
            self._click_coord(user_input_coords[0], user_input_coords[1])
            self._sleep(0.3)
            self._clear_field()
            self._sleep(0.1)
            try:
                self._type_text(self.config.username)
            except Exception as e:
                self._transition_to("FAILED")
                return self._build_result(
                    SwitchAccountResult.CREDENTIAL_ERROR,
                    f"Failed typing username: {e}",
                )

            # Confirm IME after username so soft keyboard commits and releases focus
            self._confirm_ime()
            self._emit_event(
                SwitchAccountEventType.CREDENTIAL_TYPED.value,
                {"field": "username", "ime_confirmed": True},
            )
            self._sleep(0.4)

            # Click password field & type
            pwd_coords = self._wait_for_landmark(
                self.input_password,
                timeout_s=self.config.transition_timeout_s,
                threshold=self.config.threshold,
                desc="Password Input Field",
            )
            if not pwd_coords:
                self._transition_to("FAILED")
                return self._build_result(
                    SwitchAccountResult.LANDMARK_NOT_FOUND,
                    "Password input field 'input_password' not found.",
                )

            pwd_focused = self._ensure_field_focused(pwd_coords[0], pwd_coords[1], "password")
            self._sleep(0.2)
            self._clear_field()
            self._sleep(0.1)
            try:
                # Type password immediately from config
                self._type_text(self.config.password)
            except Exception as e:
                self._transition_to("FAILED")
                return self._build_result(
                    SwitchAccountResult.CREDENTIAL_ERROR,
                    f"Failed typing password: {e}",
                )

            # Dismiss IME after password to reveal login buttons/modals
            self._dismiss_ime()
            self._emit_event(
                SwitchAccountEventType.CREDENTIAL_TYPED.value,
                {"field": "password", "focused": pwd_focused},
            )
            self._sleep(0.4)

            # 6. Click Login Button
            self._emit_event(
                SwitchAccountEventType.PROGRESS_UPDATED.value,
                {"progress": self._PROGRESS_PCT["CLICK_LOGIN"], "state": SwitchAccountState.CLICK_LOGIN.value},
            )
            login_btn_coords = self._wait_for_landmark(
                self.btn_login,
                timeout_s=self.config.transition_timeout_s,
                threshold=self.config.threshold,
                desc="Login Button",
            )
            if not login_btn_coords:
                self._transition_to("FAILED")
                return self._build_result(
                    SwitchAccountResult.LANDMARK_NOT_FOUND,
                    "Login button 'btn_login' not found.",
                )

            self._click_coord(login_btn_coords[0], login_btn_coords[1])
            self._sleep(2.0)

            # 7. Post-Switch Verification
            self._emit_event(
                SwitchAccountEventType.PROGRESS_UPDATED.value,
                {"progress": self._PROGRESS_PCT["VERIFY_MAIN_CITY"], "state": SwitchAccountState.VERIFY_MAIN_CITY.value},
            )
            verified = self._verify_logged_in_state(timeout_s=self.config.login_timeout_s)

            if not verified:
                if self._cancel_requested:
                    self._transition_to("CANCELLED")
                    return self._build_result(SwitchAccountResult.CANCELLED, "Cancelled waiting for post-switch login.")
                self._transition_to("FAILED")
                return self._build_result(
                    SwitchAccountResult.LOGIN_FAILED,
                    "Failed to verify Main City or logged in state after login submission.",
                )

            # 8. Success Terminal
            self._emit_event(
                SwitchAccountEventType.PROGRESS_UPDATED.value,
                {"progress": self._PROGRESS_PCT["COMPLETE"], "state": SwitchAccountState.COMPLETE.value},
            )
            self._transition_to("COMPLETED")
            return self._build_result(
                SwitchAccountResult.SUCCESS,
                f"Successfully switched to account '{self.config.target_account_id}'.",
                payload_extra={"flow": flow_name},
            )

        except Exception as e:
            logger.exception("Unexpected exception in SwitchAccountTask: %s", e)
            self._transition_to("FAILED")
            return self._build_result(
                SwitchAccountResult.TECHNICAL_FAILURE,
                f"SwitchAccountTask failed with exception: {e}",
            )
