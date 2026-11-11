"""
ReadEmail Task - State machine for reading email (Slice 1 + Reward Gate + Slice 2 + Slice 3).

Slice 1 scope:
  Accept: MAIN_CITY | WORLD_MAP_READY
  Flow:
    detect MAIL_BADGE
    if absent -> NO_UNREAD_MAIL, zero Mail click, done
    if present -> click Mail once -> wait -> detect MAIL_SCREEN (landmark "System")
  Result: NO_UNREAD_MAIL | MAIL_SCREEN_REACHED

Reward Gate (after MAIL_SCREEN):
  Flow:
    detect REWARD_MAIL_AVAILABLE (gift icon in mail list)
    if absent -> ESC once -> verify neutral -> NO_REWARD_MAIL, done
    if present -> continue to Slice 2
  Result: NO_REWARD_MAIL (if no reward)

Slice 2 scope (extends from MAIL_SCREEN when reward available):
  Flow:
    click "..." -> wait -> detect MAIL_SELECTION_MODE (bottom action bar)
    -> click Select All -> wait -> detect MAIL_ALL_SELECTED (green checkmark)
    -> STOP
  Result: MAIL_ALL_SELECTED_REACHED

Slice 3 scope (extends from MAIL_ALL_SELECTED):
  Flow:
    verify MAIL_ALL_SELECTED=True, CONGRATULATIONS_REWARD=False
    -> click Read All + Claim All once -> wait
    -> detect CONGRATULATIONS_REWARD (landmark "Congratulations, you got")
    -> STOP
  Result: CONGRATULATIONS_REWARD_REACHED

NOT implemented:
  ESC closing Congratulations, verify back to MAIL_SCREEN,
  full E2E, Task registry, Script Runner integration.

Usage:
    task = ReadEmailTask(adapter, config)
    result = task.run()
"""

import cv2
import numpy as np
import os
import time
from enum import Enum
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from gather_task import GatherFrame


class ReadEmailResult(Enum):
    """Terminal results for the ReadEmail task."""
    NO_UNREAD_MAIL = "NO_UNREAD_MAIL"
    NO_REWARD_MAIL = "NO_REWARD_MAIL"
    MAIL_SCREEN_REACHED = "MAIL_SCREEN_REACHED"
    MAIL_ALL_SELECTED_REACHED = "MAIL_ALL_SELECTED_REACHED"
    CONGRATULATIONS_REWARD_REACHED = "CONGRATULATIONS_REWARD_REACHED"
    ENTRY_STATE_INVALID = "ENTRY_STATE_INVALID"
    MAIL_CLICK_FAILED = "MAIL_CLICK_FAILED"
    MAIL_SCREEN_NOT_DETECTED = "MAIL_SCREEN_NOT_DETECTED"
    DOTS_CLICK_FAILED = "DOTS_CLICK_FAILED"
    SELECTION_MODE_NOT_DETECTED = "SELECTION_MODE_NOT_DETECTED"
    SELECT_ALL_CLICK_FAILED = "SELECT_ALL_CLICK_FAILED"
    ALL_SELECTED_NOT_DETECTED = "ALL_SELECTED_NOT_DETECTED"
    READ_ALL_CLAIM_ALL_CLICK_FAILED = "READ_ALL_CLAIM_ALL_CLICK_FAILED"
    CONGRATULATIONS_NOT_DETECTED = "CONGRATULATIONS_NOT_DETECTED"
    CANCELLED = "CANCELLED"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"


class ReadEmailState(Enum):
    """Game states detected by the ReadEmail task."""
    MAIN_CITY = "MAIN_CITY"
    WORLD_MAP_READY = "WORLD_MAP_READY"
    MAIL_SCREEN = "MAIL_SCREEN"
    MAIL_SELECTION_MODE = "MAIL_SELECTION_MODE"
    MAIL_ALL_SELECTED = "MAIL_ALL_SELECTED"
    CONGRATULATIONS_REWARD = "CONGRATULATIONS_REWARD"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    UNKNOWN = "UNKNOWN"


# Backwards-compatible name retained for the existing offline test suite.
ReadEmailGameState = ReadEmailState


class ReadEmailEventType(Enum):
    """Typed application-observable event names required by ADR-0005."""
    STATE_CHANGED = "STATE_CHANGED"
    PROGRESS_UPDATED = "PROGRESS_UPDATED"
    WARNING = "WARNING"
    ERROR = "ERROR"
    COMPLETED = "COMPLETED"


class ReadEmailErrorCode(Enum):
    """Stable error taxonomy for application integrations."""
    ERR_ENTRY_STATE_INVALID = "ERR-READ-EMAIL-ENTRY-STATE-INVALID"
    ERR_MAIL_CLICK_FAILED = "ERR-READ-EMAIL-MAIL-CLICK-FAILED"
    ERR_MAIL_SCREEN_NOT_DETECTED = "ERR-READ-EMAIL-MAIL-SCREEN-NOT-DETECTED"
    ERR_DOTS_CLICK_FAILED = "ERR-READ-EMAIL-DOTS-CLICK-FAILED"
    ERR_SELECTION_MODE_NOT_DETECTED = "ERR-READ-EMAIL-SELECTION-MODE-NOT-DETECTED"
    ERR_SELECT_ALL_CLICK_FAILED = "ERR-READ-EMAIL-SELECT-ALL-CLICK-FAILED"
    ERR_ALL_SELECTED_NOT_DETECTED = "ERR-READ-EMAIL-ALL-SELECTED-NOT-DETECTED"
    ERR_CLAIM_ALL_CLICK_FAILED = "ERR-READ-EMAIL-CLAIM-ALL-CLICK-FAILED"
    ERR_CONGRATULATIONS_NOT_DETECTED = "ERR-READ-EMAIL-CONGRATULATIONS-NOT-DETECTED"
    ERR_CANCELLED = "ERR-READ-EMAIL-CANCELLED"
    ERR_TECHNICAL_FAILURE = "ERR-READ-EMAIL-TECHNICAL-FAILURE"


@dataclass
class ReadEmailConfig:
    """Configuration for the ReadEmail task."""
    transition_timeout: float = 8.0
    poll_interval: float = 0.5
    screenshot_dir: Optional[str] = None
    green_check_threshold: float = 0.05


@dataclass
class ReadEmailTaskResult:
    """Structured result exposed through ``last_result()``."""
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


_RESULT_ERROR_INFO: Dict[ReadEmailResult, Tuple[Optional[str], Optional[bool], Optional[str]]] = {
    ReadEmailResult.NO_UNREAD_MAIL: (None, None, None),
    ReadEmailResult.NO_REWARD_MAIL: (None, None, None),
    ReadEmailResult.MAIL_SCREEN_REACHED: (None, None, None),
    ReadEmailResult.MAIL_ALL_SELECTED_REACHED: (None, None, None),
    ReadEmailResult.CONGRATULATIONS_REWARD_REACHED: (None, None, None),
    ReadEmailResult.ENTRY_STATE_INVALID: (ReadEmailErrorCode.ERR_ENTRY_STATE_INVALID.value, True, "RETRY_ENTRY_RECOVERY"),
    ReadEmailResult.MAIL_CLICK_FAILED: (ReadEmailErrorCode.ERR_MAIL_CLICK_FAILED.value, True, "RETRY_MAIL_CLICK"),
    ReadEmailResult.MAIL_SCREEN_NOT_DETECTED: (ReadEmailErrorCode.ERR_MAIL_SCREEN_NOT_DETECTED.value, True, "RETRY_FROM_ENTRY"),
    ReadEmailResult.DOTS_CLICK_FAILED: (ReadEmailErrorCode.ERR_DOTS_CLICK_FAILED.value, True, "RETRY_DOTS_CLICK"),
    ReadEmailResult.SELECTION_MODE_NOT_DETECTED: (ReadEmailErrorCode.ERR_SELECTION_MODE_NOT_DETECTED.value, True, "RETRY_FROM_MAIL_SCREEN"),
    ReadEmailResult.SELECT_ALL_CLICK_FAILED: (ReadEmailErrorCode.ERR_SELECT_ALL_CLICK_FAILED.value, True, "RETRY_SELECT_ALL"),
    ReadEmailResult.ALL_SELECTED_NOT_DETECTED: (ReadEmailErrorCode.ERR_ALL_SELECTED_NOT_DETECTED.value, True, "RETRY_SELECT_ALL"),
    ReadEmailResult.READ_ALL_CLAIM_ALL_CLICK_FAILED: (ReadEmailErrorCode.ERR_CLAIM_ALL_CLICK_FAILED.value, True, "RETRY_CLAIM_ALL"),
    ReadEmailResult.CONGRATULATIONS_NOT_DETECTED: (ReadEmailErrorCode.ERR_CONGRATULATIONS_NOT_DETECTED.value, True, "VERIFY_REWARD_STATE"),
    ReadEmailResult.CANCELLED: (ReadEmailErrorCode.ERR_CANCELLED.value, True, "RETRY_FROM_ENTRY"),
    ReadEmailResult.TECHNICAL_FAILURE: (ReadEmailErrorCode.ERR_TECHNICAL_FAILURE.value, False, "INSPECT_DIAGNOSTICS"),
}


class ReadEmailTask:
    """
    ReadEmail task - Slice 1 + Slice 2.

    Slice 1 Flow:
      1. Verify entry state is MAIN_CITY or WORLD_MAP_READY
      2. Detect MAIL_BADGE
      3. If absent -> NO_UNREAD_MAIL (zero Mail click)
      4. If present -> click Mail once -> wait -> detect MAIL_SCREEN -> done

    Slice 2 Flow (from MAIL_SCREEN):
      5. Click "..." once -> wait -> detect MAIL_SELECTION_MODE
      6. Click Select All once -> wait -> detect MAIL_ALL_SELECTED -> done
    """

    ENTRY_STATES = {ReadEmailState.MAIN_CITY, ReadEmailState.WORLD_MAP_READY}

    def __init__(
        self,
        adapter,
        config: Optional[ReadEmailConfig] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        on_state_change: Optional[Callable[[ReadEmailState, ReadEmailState], None]] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.adapter = adapter
        self.config = config or ReadEmailConfig()
        self.sleep_fn = sleep_fn
        self.on_state_change = on_state_change
        self.on_event = on_event
        self.screenshot_dir = self.config.screenshot_dir
        if self.screenshot_dir:
            os.makedirs(self.screenshot_dir, exist_ok=True)

        self.frames = {}
        self._load_frames()

        self.screenshot_count = 0
        self._state = ReadEmailState.UNKNOWN
        self._result: Optional[ReadEmailResult] = None
        self._last_result: Optional[ReadEmailTaskResult] = None
        self._is_running = False
        self._cancelled = False
        self._start_time: Optional[float] = None
        self._end_time: Optional[float] = None
        self._error: Optional[str] = None
        self._error_code: Optional[str] = None
        self._recoverable: Optional[bool] = None
        self._recovery_action: Optional[str] = None
        self.events: List[Dict[str, Any]] = []
        self.lifecycle_state = "CREATED"

    @staticmethod
    def config_schema() -> Dict[str, Any]:
        """Expose the strongly typed configuration facet required by ADR-0005."""
        return {
            "transition_timeout": {"type": "number", "default": 8.0, "minimum": 0.0},
            "poll_interval": {"type": "number", "default": 0.5, "minimum": 0.0},
            "screenshot_dir": {"type": ["string", "null"], "default": None},
            "green_check_threshold": {"type": "number", "default": 0.05, "minimum": 0.0, "maximum": 1.0},
        }

    def last_result(self) -> Optional[ReadEmailTaskResult]:
        return self._last_result

    def is_running(self) -> bool:
        return self._is_running

    def cancel(self) -> None:
        self._cancelled = True

    def status(self) -> Dict[str, Any]:
        now = time.time()
        elapsed = ((self._end_time or now) - self._start_time) if self._start_time else 0.0
        return {
            "state": self._state.value,
            "result": self._result.value if self._result else None,
            "is_running": self._is_running,
            "cancelled": self._cancelled,
            "error": self._error,
            "elapsed_time": round(elapsed, 3),
            "lifecycle": self.lifecycle_state,
            "last_result": self._last_result.as_dict() if self._last_result else None,
            "error_code": self._error_code,
            "recoverable": self._recoverable,
            "recovery_action": self._recovery_action,
        }

    def _emit(self, event_type: ReadEmailEventType, **payload: Any) -> None:
        event = {"event_type": event_type.value, "timestamp": time.time(), **payload}
        self.events.append(event)
        if len(self.events) > 200:
            del self.events[:-200]
        if self.on_event:
            try:
                self.on_event(event)
            except Exception:
                pass

    def _set_state(self, state: ReadEmailState) -> None:
        previous = self._state
        self._state = state
        if previous != state:
            self._emit(ReadEmailEventType.STATE_CHANGED, from_state=previous.value, to_state=state.value)
            if self.on_state_change:
                try:
                    self.on_state_change(previous, state)
                except Exception:
                    pass

    def _finish(self, result: ReadEmailResult) -> ReadEmailResult:
        self._result = result
        error_code, recoverable, recovery_action = _RESULT_ERROR_INFO[result]
        self._error_code = error_code
        self._recoverable = recoverable
        self._recovery_action = recovery_action
        success = error_code is None
        self._set_state(ReadEmailState.COMPLETE if success else ReadEmailState.FAILED)
        self.lifecycle_state = "COMPLETED" if success else ("CANCELLED" if result is ReadEmailResult.CANCELLED else "FAILED")
        self._last_result = ReadEmailTaskResult(
            success=success,
            result_type=result.value,
            payload={"screenshots_captured": self.screenshot_count},
            summary=result.value.replace("_", " ").title(),
            error_code=error_code,
            recoverable=recoverable,
            recovery_action=recovery_action,
        )
        if error_code:
            self._emit(ReadEmailEventType.ERROR, error_code=error_code, recoverable=recoverable)
        self._emit(ReadEmailEventType.COMPLETED, success=success, result_type=result.value, error_code=error_code)
        return result

    def _is_cancel_requested(self, cancel_token=None) -> bool:
        if self._cancelled:
            return True
        if cancel_token is None:
            return False
        if callable(cancel_token):
            return bool(cancel_token())
        if hasattr(cancel_token, "is_cancelled"):
            value = cancel_token.is_cancelled
            return bool(value() if callable(value) else value)
        if hasattr(cancel_token, "is_set"):
            return bool(cancel_token.is_set())
        return bool(cancel_token) if isinstance(cancel_token, bool) else False

    def _load_frames(self):
        frame_names = ["mail_badge", "mail_screen", "mail_icon"]
        for name in frame_names:
            try:
                self.frames[name] = GatherFrame(
                    name, pattern_dir="patterns/ReadEmailTask"
                )
            except FileNotFoundError as e:
                print(f"[ReadEmailTask] Warning: Could not load frame {name}: {e}")

        # Slice 2 frames
        slice2_frames = ["mail_selection_mode", "mail_dots_button",
                         "mail_green_check", "mail_select_all"]
        for name in slice2_frames:
            try:
                self.frames[name] = GatherFrame(
                    name, pattern_dir="patterns/ReadEmailTask"
                )
            except FileNotFoundError as e:
                print(f"[ReadEmailTask] Warning: Could not load frame {name}: {e}")

        # Slice 3 frames
        slice3_frames = ["mail_read_all_claim_all", "mail_congratulations_reward"]
        for name in slice3_frames:
            try:
                self.frames[name] = GatherFrame(
                    name, pattern_dir="patterns/ReadEmailTask"
                )
            except FileNotFoundError as e:
                print(f"[ReadEmailTask] Warning: Could not load frame {name}: {e}")

        # Bilingual congratulations detectors (Vietnamese Binh Doan Z + English)
        for cand_name, cand_dir in [
            ("header_congrats_vi", "patterns/NewTasks"),
            ("header_congrats", "patterns/Shared"),
            ("quest_reward_popup", "patterns/Quest"),
        ]:
            try:
                self.frames[cand_name] = GatherFrame(cand_name, pattern_dir=cand_dir)
            except Exception:
                pass

        # Reward gate frame
        try:
            self.frames["mail_reward_gift"] = GatherFrame(
                "mail_reward_gift", pattern_dir="patterns/ReadEmailTask"
            )
        except FileNotFoundError as e:
            print(f"[ReadEmailTask] Warning: Could not load frame mail_reward_gift: {e}")

        # Load MAIN_CITY detector from Gather patterns
        try:
            self.main_city_frame = GatherFrame("main_city_map_menu")
        except FileNotFoundError:
            self.main_city_frame = None

        # Load WORLD_MAP_READY detector from Gather patterns
        try:
            self.world_map_frame = GatherFrame("world_map_ready")
        except FileNotFoundError:
            self.world_map_frame = None

    def _capture_screenshot(self):
        screenshot = self.adapter.capture_game_area()
        is_direct_adb = hasattr(self.adapter, "serial") or hasattr(getattr(self.adapter, "base_adapter", None), "serial")
        if is_direct_adb and screenshot is not None and len(screenshot.shape) == 3 and screenshot.shape[2] == 3:
            screenshot = cv2.cvtColor(screenshot, cv2.COLOR_RGB2BGR)
        self.screenshot_count += 1

        if self.screenshot_dir:
            filename = f"read_email_{self.screenshot_count:04d}.png"
            filepath = os.path.join(self.screenshot_dir, filename)
            cv2.imwrite(filepath, screenshot)

        return screenshot

    def _detect_game_state(self, screenshot) -> ReadEmailGameState:
        # MAIL_SCREEN has highest priority (if already there)
        if "mail_screen" in self.frames:
            detected, _ = self.frames["mail_screen"].detect(screenshot)
            if detected:
                return ReadEmailGameState.MAIL_SCREEN

        # MAIN_CITY detection
        if self.main_city_frame:
            detected, _ = self.main_city_frame.detect(screenshot)
            if detected:
                return ReadEmailGameState.MAIN_CITY

        # WORLD_MAP_READY detection
        if self.world_map_frame:
            detected, _ = self.world_map_frame.detect(screenshot)
            if detected:
                return ReadEmailGameState.WORLD_MAP_READY

        # Check EntryRecovery as fallback (supports both English and Vietnamese Binh Doan Z)
        try:
            from entry_recovery import EntryRecovery, EntryState
            st, _ = EntryRecovery().detect_state(screenshot)
            if st == EntryState.MAIN_CITY:
                return ReadEmailGameState.MAIN_CITY
            if st == EntryState.WORLD_MAP_READY:
                return ReadEmailGameState.WORLD_MAP_READY
        except Exception:
            pass

        return ReadEmailGameState.UNKNOWN

    def _detect_mail_badge(self, screenshot) -> Tuple[bool, float]:
        if "mail_badge" not in self.frames:
            return False, 1.0
        return self.frames["mail_badge"].detect(screenshot)

    def _detect_mail_screen(self, screenshot) -> Tuple[bool, float]:
        # 1. English header
        if "mail_screen" in self.frames:
            detected, score = self.frames["mail_screen"].detect(screenshot)
            if detected:
                return True, score

        # 2. Bilingual / Language-independent: dots button ("...") present at bottom-right
        if "mail_dots_button" in self.frames:
            detected, score = self.frames["mail_dots_button"].detect(screenshot)
            if detected:
                return True, score

        return False, 1.0

    def _detect_mail_selection_mode(self, screenshot) -> Tuple[bool, float]:
        if "mail_selection_mode" not in self.frames:
            return False, 1.0
        return self.frames["mail_selection_mode"].detect(screenshot)

    def _detect_mail_all_selected(self, screenshot) -> Tuple[bool, float]:
        """Detect MAIL_ALL_SELECTED using green checkmark pixel analysis.

        Uses HSV green pixel ratio in the checkmark region instead of
        template matching, because the gift box icon in selection mode
        has similar shape to the green checkmark causing false positives.
        """
        if "mail_green_check" not in self.frames:
            return False, 1.0

        frame = self.frames["mail_green_check"]
        h, w = screenshot.shape[:2]

        # Extract ref region
        ref_x1 = int(frame.ref_box[0][0] * w)
        ref_y1 = int(frame.ref_box[0][1] * h)
        ref_x2 = int(frame.ref_box[1][0] * w)
        ref_y2 = int(frame.ref_box[1][1] * h)

        ref_x1 = max(0, min(ref_x1, w - 1))
        ref_y1 = max(0, min(ref_y1, h - 1))
        ref_x2 = max(ref_x1 + 1, min(ref_x2, w))
        ref_y2 = max(ref_y1 + 1, min(ref_y2, h))

        region = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]
        if region.size == 0:
            return False, 1.0

        # HSV green detection
        hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
        green_mask = cv2.inRange(hsv, (35, 50, 50), (85, 255, 255))
        green_ratio = np.sum(green_mask > 0) / green_mask.size

        detected = green_ratio > self.config.green_check_threshold
        # Return ratio as score (inverted: lower = more green = detected)
        score = 1.0 - green_ratio
        return detected, score

    def _click_mail(self, screenshot) -> bool:
        if "mail_icon" not in self.frames:
            return False
        detected, _ = self.frames["mail_icon"].detect(screenshot)
        if not detected:
            return False
        return self.frames["mail_icon"].click_box("click", self.adapter, screenshot)

    def _click_dots(self, screenshot) -> bool:
        if "mail_dots_button" not in self.frames:
            return False
        return self.frames["mail_dots_button"].click_box(
            "click", self.adapter, screenshot
        )

    def _click_select_all(self, screenshot) -> bool:
        if "mail_select_all" not in self.frames:
            return False
        return self.frames["mail_select_all"].click_box(
            "click", self.adapter, screenshot
        )

    def _detect_congratulations_reward(self, screenshot) -> Tuple[bool, float]:
        # 1. English congratulations detector
        if "mail_congratulations_reward" in self.frames:
            det, score = self.frames["mail_congratulations_reward"].detect(screenshot)
            if det:
                return True, score

        # 2. Vietnamese congratulations detectors ("Chúc mừng nhận được")
        for cand in ["header_congrats_vi", "header_congrats", "quest_reward_popup"]:
            if cand in self.frames:
                det, score = self.frames[cand].detect(screenshot, threshold=0.18)
                if det:
                    return True, score

        return False, 1.0

    def _click_read_all_claim_all(self, screenshot) -> bool:
        if "mail_read_all_claim_all" not in self.frames:
            return False
        return self.frames["mail_read_all_claim_all"].click_box(
            "click", self.adapter, screenshot
        )

    def _detect_reward_mail_available(self, screenshot) -> Tuple[bool, float]:
        if "mail_reward_gift" not in self.frames:
            return False, 1.0
        return self.frames["mail_reward_gift"].detect(screenshot)

    def _detect_main_city(self, screenshot) -> Tuple[bool, float]:
        try:
            from entry_recovery import EntryRecovery, EntryState
            st, sc = EntryRecovery().detect_state(screenshot)
            if st == EntryState.MAIN_CITY:
                return True, sc
        except Exception:
            pass
        if self.main_city_frame is None:
            return False, 1.0
        return self.main_city_frame.detect(screenshot)

    def _esc_once(self) -> bool:
        # Drawer Retraction Rule: ESC is prohibited while MAIN_CITY is active.
        if self._state is ReadEmailState.MAIN_CITY:
            self._emit(ReadEmailEventType.WARNING, message="ESC blocked in MAIN_CITY")
            return False
        self.adapter.send_key("{ESC}")
        return True

    def _wait_for_state(self, detect_fn, timeout: float, cancel_token=None) -> Tuple[bool, float]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self._is_cancel_requested(cancel_token):
                return False, 1.0
            self.sleep_fn(self.config.poll_interval)
            screenshot = self._capture_screenshot()
            detected, score = detect_fn(screenshot)
            if detected:
                return True, score
        return False, 1.0

    def run(self, cancel_token=None) -> ReadEmailResult:
        """Execute the landmark-driven workflow and return its terminal enum."""
        self._is_running = True
        self._result = None
        self._last_result = None
        self._error_code = None
        self._error = None
        self._recoverable = None
        self._recovery_action = None
        self._start_time = time.time()
        self._end_time = None
        self.lifecycle_state = "RUNNING"

        try:
            if self._is_cancel_requested(cancel_token):
                return self._finish(ReadEmailResult.CANCELLED)

            screenshot = self._capture_screenshot()
            game_state = self._detect_game_state(screenshot)
            self._set_state(game_state)
            if game_state not in self.ENTRY_STATES:
                return self._finish(ReadEmailResult.ENTRY_STATE_INVALID)

            badge_detected, _ = self._detect_mail_badge(screenshot)
            if not badge_detected:
                return self._finish(ReadEmailResult.NO_UNREAD_MAIL)

            if self._is_cancel_requested(cancel_token):
                return self._finish(ReadEmailResult.CANCELLED)
            if not self._click_mail(screenshot):
                return self._finish(ReadEmailResult.MAIL_CLICK_FAILED)

            screen_detected, _ = self._wait_for_state(
                self._detect_mail_screen, self.config.transition_timeout, cancel_token
            )
            if self._is_cancel_requested(cancel_token):
                return self._finish(ReadEmailResult.CANCELLED)
            if not screen_detected:
                return self._finish(ReadEmailResult.MAIL_SCREEN_NOT_DETECTED)
            self._set_state(ReadEmailState.MAIL_SCREEN)

            screenshot = self._capture_screenshot()
            mail_screen_ok, _ = self._detect_mail_screen(screenshot)
            if not mail_screen_ok:
                return self._finish(ReadEmailResult.MAIL_SCREEN_NOT_DETECTED)

            reward_available, _ = self._detect_reward_mail_available(screenshot)
            if not reward_available:
                # ESC is only legal after MAIL_SCREEN is positively established.
                if not self._esc_once():
                    return self._finish(ReadEmailResult.TECHNICAL_FAILURE)
                self.sleep_fn(1.0)
                exit_screenshot = self._capture_screenshot()
                st_exit = self._detect_game_state(exit_screenshot)
                if st_exit not in self.ENTRY_STATES:
                    return self._finish(ReadEmailResult.TECHNICAL_FAILURE)
                return self._finish(ReadEmailResult.NO_REWARD_MAIL)

            screenshot = self._capture_screenshot()
            mail_screen_ok, _ = self._detect_mail_screen(screenshot)
            sel_mode_already, _ = self._detect_mail_selection_mode(screenshot)
            all_selected_already, _ = self._detect_mail_all_selected(screenshot)
            if not mail_screen_ok:
                return self._finish(ReadEmailResult.MAIL_SCREEN_NOT_DETECTED)
            if sel_mode_already or all_selected_already:
                return self._finish(ReadEmailResult.TECHNICAL_FAILURE)
            if self._is_cancel_requested(cancel_token):
                return self._finish(ReadEmailResult.CANCELLED)
            if not self._click_dots(screenshot):
                return self._finish(ReadEmailResult.DOTS_CLICK_FAILED)

            sel_detected, _ = self._wait_for_state(
                self._detect_mail_selection_mode, self.config.transition_timeout, cancel_token
            )
            if self._is_cancel_requested(cancel_token):
                return self._finish(ReadEmailResult.CANCELLED)
            if not sel_detected:
                return self._finish(ReadEmailResult.SELECTION_MODE_NOT_DETECTED)
            self._set_state(ReadEmailState.MAIL_SELECTION_MODE)

            screenshot = self._capture_screenshot()
            sel_ok, _ = self._detect_mail_selection_mode(screenshot)
            all_sel_already, _ = self._detect_mail_all_selected(screenshot)
            if not sel_ok:
                return self._finish(ReadEmailResult.SELECTION_MODE_NOT_DETECTED)
            if all_sel_already:
                return self._finish(ReadEmailResult.TECHNICAL_FAILURE)
            if not self._click_select_all(screenshot):
                return self._finish(ReadEmailResult.SELECT_ALL_CLICK_FAILED)

            all_sel_detected, _ = self._wait_for_state(
                self._detect_mail_all_selected, self.config.transition_timeout, cancel_token
            )
            if self._is_cancel_requested(cancel_token):
                return self._finish(ReadEmailResult.CANCELLED)
            if not all_sel_detected:
                return self._finish(ReadEmailResult.ALL_SELECTED_NOT_DETECTED)
            self._set_state(ReadEmailState.MAIL_ALL_SELECTED)

            screenshot = self._capture_screenshot()
            all_sel_ok, _ = self._detect_mail_all_selected(screenshot)
            cong_already, _ = self._detect_congratulations_reward(screenshot)
            if not all_sel_ok:
                return self._finish(ReadEmailResult.ALL_SELECTED_NOT_DETECTED)
            if cong_already:
                return self._finish(ReadEmailResult.TECHNICAL_FAILURE)
            if not self._click_read_all_claim_all(screenshot):
                return self._finish(ReadEmailResult.READ_ALL_CLAIM_ALL_CLICK_FAILED)

            cong_detected, _ = self._wait_for_state(
                self._detect_congratulations_reward, self.config.transition_timeout, cancel_token
            )
            if self._is_cancel_requested(cancel_token):
                return self._finish(ReadEmailResult.CANCELLED)
            if not cong_detected:
                return self._finish(ReadEmailResult.CONGRATULATIONS_NOT_DETECTED)
            self._set_state(ReadEmailState.CONGRATULATIONS_REWARD)
            return self._finish(ReadEmailResult.CONGRATULATIONS_REWARD_REACHED)
        except Exception as exc:
            self._error = f"{type(exc).__name__}: {exc}"
            return self._finish(ReadEmailResult.TECHNICAL_FAILURE)
        finally:
            self._is_running = False
            self._end_time = time.time()
