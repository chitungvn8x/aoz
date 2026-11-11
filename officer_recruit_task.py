"""
Officer Recruit Task - Age of Origins / Binh Doan Z (OFFICER-RECRUITMENT-001)

Implements production automation covering:
  (1) Entry check & recovery to MAIN_CITY
  (2) Drawer panel opening via frame_quick_menu_arrow
  (3) Selection of Officer Recruitment Center via slot_officer_recruit_center
  (4) Daily free 1x recruit when btn_officer_recruit_free is present
  (5) Fail-closed spend-prompt guard (no gold, diamonds, or recruitment cards)
  (6) Reward confirmation only when the congrats and confirm landmarks agree
  (7) Landmark-only back navigation and drawer retraction to MAIN_CITY.

Zero coordinate hardcoding: all positions derived from template ref_box / matched bounding boxes.
Adheres to ADR-0003 (Fail-Closed Safety) and ADR-0005 (Programmatic Application Contract).
"""

import os
import pickle
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Tuple, Dict, Any, List, Callable

try:
    import cv2
    import numpy as np
    _HAS_CV2 = True
except ImportError:
    _HAS_CV2 = False

from entry_recovery import EntryState, EntryRecovery
try:
    from adaptive_entry_guard import create_entry_recovery, AdaptiveEntryRecovery
    _HAS_ADAPTIVE_GUARD = True
except ImportError:
    _HAS_ADAPTIVE_GUARD = False


# ---------------------------------------------------------------------------
# ADR-0005 Facets: Config, States, Results, Errors, Events
# ---------------------------------------------------------------------------

@dataclass
class OfficerRecruitConfig:
    """Strongly-typed configuration schema for OfficerRecruitTask."""
    # Paid/card recruitment switches remain in the schema for compatibility, but
    # the daily-free task never executes them.
    enable_normal_recruit: bool = False
    enable_free_recruit: bool = True
    enable_elite_recruit: bool = False
    recruit_advanced: bool = False
    ticket_threshold: int = 9
    timeout_s: float = 45.0
    screenshot_dir: Optional[str] = None

    def __post_init__(self):
        self.enable_normal_recruit = False
        self.enable_elite_recruit = False
        self.recruit_advanced = False

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "OfficerRecruitConfig":
        return cls(
            enable_normal_recruit=False,
            enable_free_recruit=bool(d.get("enable_free_recruit", True)),
            enable_elite_recruit=False,
            recruit_advanced=False,
            ticket_threshold=int(d.get("ticket_threshold", 9)),
            timeout_s=float(d.get("timeout_s", 45.0)),
            screenshot_dir=d.get("screenshot_dir"),
        )

    @classmethod
    def from_yaml(cls, path: str = "config/officer_recruit_config.yaml") -> "OfficerRecruitConfig":
        if not os.path.isabs(path):
            path = os.path.join(os.path.dirname(__file__), path)
        if not os.path.exists(path):
            return cls()
        try:
            import yaml
            with open(path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            return cls.from_dict(data)
        except Exception:
            return cls()


class OfficerRecruitState(str, Enum):
    """Domain states for officer recruitment lifecycle."""
    ENTRY = "ENTRY"
    MAIN_CITY = "MAIN_CITY"
    QUICK_MENU_OPEN = "QUICK_MENU_OPEN"
    OFFICER_RECRUIT_SCREEN = "OFFICER_RECRUIT_SCREEN"
    ANIMATION_PLAYING = "ANIMATION_PLAYING"
    REWARD_CONGRATS_POPUP = "REWARD_CONGRATS_POPUP"
    EXIT_RECOVERY = "EXIT_RECOVERY"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"


class OfficerRecruitResult(str, Enum):
    """Terminal result classification for OfficerRecruitTask."""
    SUCCESS = "SUCCESS"
    NO_RECRUIT_AVAILABLE = "NO_RECRUIT_AVAILABLE"
    ENTRY_STATE_INVALID = "ENTRY_STATE_INVALID"
    PANEL_OPEN_FAILED = "PANEL_OPEN_FAILED"
    RECRUIT_CENTER_NOT_FOUND = "RECRUIT_CENTER_NOT_FOUND"
    RECRUIT_SCREEN_LOAD_FAILED = "RECRUIT_SCREEN_LOAD_FAILED"
    POPUP_DISMISS_FAILED = "POPUP_DISMISS_FAILED"
    SPEND_PROMPT_DETECTED = "SPEND_PROMPT_DETECTED"
    EXIT_RECOVERY_FAILED = "EXIT_RECOVERY_FAILED"
    CANCELLED = "CANCELLED"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"


class OfficerRecruitErrorCode(str, Enum):
    """Standardized error codes for diagnostic classification."""
    ERR_ENTRY_STATE_INVALID = "ERR-ENTRY_STATE_INVALID"
    ERR_PANEL_OPEN_FAILED = "ERR-PANEL_OPEN_FAILED"
    ERR_RECRUIT_CENTER_NOT_FOUND = "ERR-RECRUIT_NOT_FOUND"
    ERR_RECRUIT_SCREEN_LOAD_FAILED = "ERR-RECRUIT_SCREEN_LOAD_FAILED"
    ERR_POPUP_DISMISS = "ERR-POPUP_DISMISS"
    ERR_SPEND_PROMPT = "ERR-SPEND_PROMPT"
    ERR_EXIT_FAILED = "ERR-EXIT_FAILED"
    ERR_CANCELLED = "ERR-CANCELLED"
    ERR_TECHNICAL = "ERR-TECHNICAL"


class OfficerRecruitEventType(str, Enum):
    """Event types emitted during task execution."""
    PROGRESS_UPDATED = "PROGRESS_UPDATED"
    STATE_CHANGED = "STATE_CHANGED"
    WARNING = "WARNING"
    ERROR = "ERROR"
    SAFETY_ABORT = "SAFETY_ABORT"
    COMPLETED = "COMPLETED"


@dataclass
class OfficerRecruitEvent:
    """Structured telemetry event."""
    event_type: OfficerRecruitEventType
    payload: Dict[str, Any]
    timestamp: float = field(default_factory=time.time)


@dataclass
class OfficerRecruitTaskResult:
    """Structured return contract across AOZ orchestration."""
    success: bool
    result_type: OfficerRecruitResult
    normal_recruited: bool = False
    free_recruited: bool = False
    elite_recruited: bool = False
    elapsed_time: float = 0.0
    summary: str = ""
    error_code: Optional[OfficerRecruitErrorCode] = None

    def __eq__(self, other: Any) -> bool:
        if isinstance(other, OfficerRecruitResult):
            return self.result_type == other
        if isinstance(other, str):
            return self.result_type.value == other or self.result_type == other
        if isinstance(other, OfficerRecruitTaskResult):
            return self.result_type == other.result_type and self.success == other.success
        return super().__eq__(other)


class CancellationToken:
    """Cooperative cancellation token supporting is_cancelled and is_set."""
    def __init__(self):
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    @property
    def is_cancelled(self) -> bool:
        return self._cancelled

    def is_set(self) -> bool:
        return self._cancelled


# ---------------------------------------------------------------------------
# Template Frame Representation
# ---------------------------------------------------------------------------

class OfficerRecruitFrame:
    """
    Template frame wrapper for landmark matching.
    Reads png and pickle files, extracts normalized ref_box, and uses
    cv2.matchTemplate BGR correlation (TM_CCOEFF_NORMED).
    """

    def __init__(self, name: str, base_dir: Optional[str] = None):
        self.name = name
        if base_dir is None:
            base_dir = os.path.dirname(os.path.abspath(__file__))

        candidate_dirs = [
            os.path.join(base_dir, "patterns", "OfficerRecruit"),
            os.path.join(base_dir, "patterns", "Shared"),
            os.path.join(base_dir, "patterns", "Army"),
            os.path.join(base_dir, "patterns", "Gather"),
            os.path.join(base_dir, "patterns", "NewTasks"),
            "patterns/OfficerRecruit",
            "patterns/Shared",
            "patterns/Army",
            "patterns/Gather",
            "patterns/NewTasks",
        ]

        pattern_path = None
        pickle_path = None
        for cdir in candidate_dirs:
            p_png = os.path.join(cdir, f"{name}.png")
            p_pkl = os.path.join(cdir, f"{name}.pickle")
            if os.path.exists(p_png) and os.path.exists(p_pkl):
                pattern_path = p_png
                pickle_path = p_pkl
                break

        if not pattern_path or not pickle_path:
            raise FileNotFoundError(f"Landmark {name} not found in candidate pattern directories: {candidate_dirs}")

        self.pattern_path = pattern_path
        self.pickle_path = pickle_path

        if _HAS_CV2:
            self.pattern = cv2.imread(pattern_path)
        else:
            self.pattern = None

        with open(pickle_path, "rb") as f:
            data = pickle.load(f)

        if isinstance(data, dict) and "ref_box" in data:
            self.ref_box = data["ref_box"]
        else:
            raise ValueError(f"No ref_box found in {pickle_path}")

        self.matched_box = None

    def detect(self, screenshot, threshold: float = 0.80) -> Tuple[bool, float]:
        """
        BGR true-color matchTemplate TM_CCOEFF_NORMED.
        Returns (detected, score).
        First evaluates the exact ref_box region. If score < threshold, searches
        an expanded local region (+/- 4% margin) to accommodate minor alignment variance.
        """
        if not _HAS_CV2 or self.pattern is None or screenshot is None:
            return False, 0.0
        h, w = screenshot.shape[:2]
        (x1, y1), (x2, y2) = self.ref_box
        rx1 = max(0, min(int(x1 * w), w - 1))
        ry1 = max(0, min(int(y1 * h), h - 1))
        rx2 = max(rx1 + 1, min(int(x2 * w), w))
        ry2 = max(ry1 + 1, min(int(y2 * h), h))
        region = screenshot[ry1:ry2, rx1:rx2]
        if region.size == 0:
            return False, 0.0

        def _match_region(reg):
            res = cv2.matchTemplate(reg, self.pattern, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            best_s = float(max_val)
            best_l = max_loc
            if reg.ndim == 3 and reg.shape[2] == 3 and best_s < threshold:
                conv = cv2.cvtColor(reg, cv2.COLOR_RGB2BGR)
                res_c = cv2.matchTemplate(conv, self.pattern, cv2.TM_CCOEFF_NORMED)
                _, max_c, _, max_lc = cv2.minMaxLoc(res_c)
                if float(max_c) > best_s:
                    best_s = float(max_c)
                    best_l = max_lc
            return best_s, best_l

        try:
            reg_resized = region
            if reg_resized.shape[:2] != self.pattern.shape[:2]:
                reg_resized = cv2.resize(region, (self.pattern.shape[1], self.pattern.shape[0]))
            score, _ = _match_region(reg_resized)
            if score >= threshold:
                self.matched_box = self.ref_box
                return True, score

            margin_x = int(0.04 * w)
            margin_y = int(0.04 * h)
            erx1 = max(0, rx1 - margin_x)
            ery1 = max(0, ry1 - margin_y)
            erx2 = min(w, rx2 + margin_x)
            ery2 = min(h, ry2 + margin_y)
            expanded = screenshot[ery1:ery2, erx1:erx2]
            if expanded.shape[0] >= self.pattern.shape[0] and expanded.shape[1] >= self.pattern.shape[1]:
                score_exp, loc_exp = _match_region(expanded)
                if score_exp >= threshold:
                    mx1 = (erx1 + loc_exp[0]) / float(w)
                    my1 = (ery1 + loc_exp[1]) / float(h)
                    mx2 = (erx1 + loc_exp[0] + self.pattern.shape[1]) / float(w)
                    my2 = (ery1 + loc_exp[1] + self.pattern.shape[0]) / float(h)
                    self.matched_box = ((mx1, my1), (mx2, my2))
                    return True, score_exp

            return False, score
        except Exception:
            return False, 0.0

    def click_center(self, adapter, screenshot) -> bool:
        """Calculate center coordinate from matched_box or ref_box and click."""
        if screenshot is None:
            return False
        h, w = screenshot.shape[:2]
        box = self.matched_box if self.matched_box is not None else self.ref_box
        (x1, y1), (x2, y2) = box
        cx = int((x1 + x2) / 2.0 * w)
        cy = int((y1 + y2) / 2.0 * h)
        adapter.click(cx, cy)
        return True

# ---------------------------------------------------------------------------
# OfficerRecruitTask Implementation
# ---------------------------------------------------------------------------

class OfficerRecruitTask:
    """
    OfficerRecruitTask - Automation for Officer Recruitment Center.

    Lifecycle:
      initialize -> run(cancellation_token) -> stop/cancel/reset/shutdown
    """

    _LIFECYCLE_STATES = [
        "CREATED", "INITIALIZED", "READY", "RUNNING", "STOPPING",
        "STOPPED", "COMPLETED", "FAILED", "CANCELLED"
    ]

    def __init__(
        self,
        adapter,
        config: Optional[OfficerRecruitConfig] = None,
        config_path: str = "config/officer_recruit_config.yaml",
        entry_recovery=None,
        on_progress: Optional[Callable[[str, str], None]] = None,
        **kwargs,
    ):
        self.adapter = adapter
        self.on_progress = on_progress
        if config is not None:
            self.config = config
        else:
            if not os.path.isabs(config_path):
                config_path = os.path.join(os.path.dirname(__file__), config_path)
            if os.path.exists(config_path):
                self.config = OfficerRecruitConfig.from_yaml(config_path)
            else:
                self.config = OfficerRecruitConfig()

        self.screenshot_dir = self.config.screenshot_dir or "debug/officer_recruit"
        self.lifecycle_state = "CREATED"
        self.state = OfficerRecruitState.ENTRY
        self._cancelled = False
        self._stopped = False
        self._is_running = False
        self._drawer_open = False
        self._recruit_screen_open = False
        self.screenshot_count = 0

        self.open_menu_called = 0
        self.normal_recruit_called = 0
        self.free_recruit_called = 0
        self.elite_recruit_called = 0
        self.skip_animation_called = 0
        self.confirm_popup_called = 0

        self.normal_recruited = False
        self.free_recruited = False
        self.elite_recruited = False

        self._mock_normal_tickets: Optional[int] = None
        self._mock_elite_tickets: Optional[int] = None
        self._last_result: Optional[OfficerRecruitTaskResult] = None

        self._event_listeners: List[Callable[[OfficerRecruitEvent], None]] = []
        self._entry_recovery = entry_recovery

        self.frames: Dict[str, Optional[OfficerRecruitFrame]] = {}
        required_landmarks = [
            "slot_officer_recruit_center",
            "header_officer_recruit",
            "btn_officer_recruit_free",
            "btn_congrats_confirm_green",
            "header_congrats_vi",
            "frame_quick_menu_arrow",
            "frame_main_city_island",
            "frame_detail_back_button",
        ]
        optional_safety_landmarks = [
            "prompt_recruit_diamond_spend",
            "prompt_recruit_card_spend",
        ]
        self._required_landmarks = set(required_landmarks)
        for name in required_landmarks + optional_safety_landmarks:
            try:
                self.frames[name] = OfficerRecruitFrame(name)
            except Exception:
                self.frames[name] = None

    def initialize(self) -> bool:
        missing = [k for k in self._required_landmarks if self.frames.get(k) is None]
        if missing:
            self.lifecycle_state = "FAILED"
            self._emit_event(
                OfficerRecruitEventType.ERROR,
                error_code=OfficerRecruitErrorCode.ERR_TECHNICAL.value,
                message=f"Missing landmarks: {missing}",
            )
            return False

        if not isinstance(self.config.ticket_threshold, int) or self.config.ticket_threshold < 1:
            self.lifecycle_state = "FAILED"
            return False

        self.lifecycle_state = "INITIALIZED"
        self.lifecycle_state = "READY"
        return True

    def stop(self):
        self._stopped = True
        self.lifecycle_state = "STOPPING"

    def cancel(self):
        self._cancelled = True
        self.lifecycle_state = "CANCELLED"

    def reset(self):
        self.open_menu_called = 0
        self.normal_recruit_called = 0
        self.free_recruit_called = 0
        self.elite_recruit_called = 0
        self.skip_animation_called = 0
        self.confirm_popup_called = 0
        self.normal_recruited = False
        self.free_recruited = False
        self.elite_recruited = False
        self._cancelled = False
        self._stopped = False
        self._is_running = False
        self._drawer_open = False
        self._recruit_screen_open = False
        self.state = OfficerRecruitState.ENTRY
        self.lifecycle_state = "READY"

    def shutdown(self):
        self.lifecycle_state = "STOPPED"

    def status(self) -> Dict[str, Any]:
        return {
            "lifecycle_state": self.lifecycle_state,
            "domain_state": self.state.value if isinstance(self.state, OfficerRecruitState) else str(self.state),
            "normal_recruited": self.normal_recruited,
            "free_recruited": self.free_recruited,
            "elite_recruited": self.elite_recruited,
            "screenshot_count": self.screenshot_count,
            "is_running": self._is_running,
            "cancelled": self._cancelled,
            "last_result": self._last_result.result_type.value if self._last_result else None,
        }

    def is_running(self) -> bool:
        return self._is_running

    def last_result(self) -> Optional[OfficerRecruitTaskResult]:
        return self._last_result

    def add_event_listener(self, listener: Callable[[OfficerRecruitEvent], None]):
        self._event_listeners.append(listener)

    def _emit_event(self, event_type: OfficerRecruitEventType, **kwargs):
        event = OfficerRecruitEvent(event_type=event_type, payload=kwargs)
        for listener in self._event_listeners:
            try:
                listener(event)
            except Exception:
                pass

    def _emit_progress(self, percentage: int, message: str, operation: str = "OFFICER_RECRUIT"):
        if self.on_progress:
            try:
                self.on_progress(f"{percentage}%", message)
            except Exception:
                pass
        self._emit_event(
            OfficerRecruitEventType.PROGRESS_UPDATED,
            percentage=percentage,
            message=message,
            operation=operation,
        )

    def _transition_state(self, to_state: OfficerRecruitState):
        from_state = self.state
        self.state = to_state
        if self.on_progress:
            try:
                self.on_progress(to_state.name if hasattr(to_state, 'name') else str(to_state), f"State -> {to_state.value if hasattr(to_state, 'value') else str(to_state)}")
            except Exception:
                pass
        self._emit_event(
            OfficerRecruitEventType.STATE_CHANGED,
            from_state=from_state.value,
            to_state=to_state.value,
            scope="DOMAIN",
        )

    def _check_cancel(self, token: Optional[Any] = None) -> bool:
        if self._cancelled or self._stopped:
            return True
        if token is not None:
            if hasattr(token, "is_cancelled"):
                return bool(token.is_cancelled)
            if hasattr(token, "is_set"):
                return bool(token.is_set())
        return False

    def _capture(self):
        raw = self.adapter.capture_game_area()
        self.screenshot_count += 1
        if self.screenshot_dir:
            try:
                os.makedirs(self.screenshot_dir, exist_ok=True)
            except Exception:
                pass
        return raw

    def _get_entry_recovery(self):
        if self._entry_recovery is None:
            if _HAS_ADAPTIVE_GUARD:
                self._entry_recovery = create_entry_recovery(self.adapter)
            else:
                self._entry_recovery = EntryRecovery(self.adapter)
        return self._entry_recovery

    def _detect_frame(self, name: str, screenshot, threshold: Optional[float] = None) -> Tuple[bool, float]:
        frame = self.frames.get(name)
        if frame is None:
            return False, 0.0
        if threshold is None:
            if name == "btn_officer_recruit_free":
                threshold = 0.82
            elif name in ("frame_quick_menu_arrow", "frame_main_city_island"):
                threshold = 0.75
            else:
                threshold = 0.80
        return frame.detect(screenshot, threshold=threshold)

    def _click_frame(self, name: str, screenshot) -> bool:
        frame = self.frames.get(name)
        if frame is None:
            return False
        return frame.click_center(self.adapter, screenshot)

    def set_mock_tickets(self, normal: Optional[int] = None, elite: Optional[int] = None):
        self._mock_normal_tickets = normal
        self._mock_elite_tickets = elite

    def _check_normal_tickets(self, screenshot) -> int:
        if self._mock_normal_tickets is not None:
            return self._mock_normal_tickets

        if screenshot is not None and hasattr(screenshot, "normal_tickets"):
            return int(screenshot.normal_tickets)

        # In live game, presence of the x10 recruit button indicates >= 9 orders
        det_btn, _ = self._detect_frame("btn_officer_recruit_10_normal", screenshot, threshold=0.68)
        if det_btn:
            return 10

        det_badge, _ = self._detect_frame("badge_officer_recruit_normal_order", screenshot, threshold=0.65)
        if det_badge:
            return 10
        return 0

    def _check_elite_tickets(self, screenshot) -> int:
        if self._mock_elite_tickets is not None:
            return self._mock_elite_tickets

        if screenshot is not None and hasattr(screenshot, "elite_tickets"):
            return int(screenshot.elite_tickets)

        det_btn, _ = self._detect_frame("btn_officer_recruit_10_elite", screenshot, threshold=0.68)
        if det_btn:
            return 10

        det_badge, _ = self._detect_frame("badge_officer_recruit_elite_order", screenshot, threshold=0.65)
        if det_badge:
            return 10
        return 0

    def _ensure_entry_state(self) -> bool:
        recovery = self._get_entry_recovery()
        if recovery is None:
            return True

        try:
            ss = self._capture()
            st = None
            if hasattr(recovery, "detect_state"):
                res = recovery.detect_state(ss)
                st = res[0] if isinstance(res, tuple) else res

            if st == EntryState.MAIN_CITY:
                self._transition_state(OfficerRecruitState.MAIN_CITY)
                return True

            if hasattr(recovery, "ensure_entry_state"):
                ok, final_st = recovery.ensure_entry_state(EntryState.MAIN_CITY, max_attempts=4)
                if ok and final_st == EntryState.MAIN_CITY:
                    self._transition_state(OfficerRecruitState.MAIN_CITY)
                    return True
            return False
        except Exception as e:
            self._emit_event(
                OfficerRecruitEventType.ERROR,
                error_code=OfficerRecruitErrorCode.ERR_ENTRY_STATE_INVALID.value,
                message=str(e),
            )
            return False

    def _open_quick_menu(self) -> bool:
        self.open_menu_called += 1
        ss = self._capture()
        det, _ = self._detect_frame("frame_quick_menu_arrow", ss, threshold=0.70)
        if not det or not self._click_frame("frame_quick_menu_arrow", ss):
            return False

        time.sleep(1.2)

        ss_after = self._capture()
        det_slot, _ = self._detect_frame("slot_officer_recruit_center", ss_after, threshold=0.70)
        if det_slot:
            self._drawer_open = True
            self._transition_state(OfficerRecruitState.QUICK_MENU_OPEN)
            return True

        # A retry is allowed only after re-detecting the arrow landmark.
        time.sleep(0.5)
        ss_retry = self._capture()
        det_arrow, _ = self._detect_frame("frame_quick_menu_arrow", ss_retry, threshold=0.70)
        if not det_arrow or not self._click_frame("frame_quick_menu_arrow", ss_retry):
            return False
        time.sleep(1.2)
        ss_after2 = self._capture()
        det_slot2, _ = self._detect_frame("slot_officer_recruit_center", ss_after2, threshold=0.70)
        if det_slot2:
            self._drawer_open = True
            self._transition_state(OfficerRecruitState.QUICK_MENU_OPEN)
            return True
        return False

    def _select_officer_center(self) -> bool:
        ss = self._capture()
        det, _ = self._detect_frame("slot_officer_recruit_center", ss, threshold=0.80)
        if not det:
            return False

        self._click_frame("slot_officer_recruit_center", ss)
        time.sleep(1.0)

        ss_after = self._capture()
        det_header, _ = self._detect_frame("header_officer_recruit", ss_after, threshold=0.80)
        if det_header:
            self._recruit_screen_open = True
            self._transition_state(OfficerRecruitState.OFFICER_RECRUIT_SCREEN)
            return True

        time.sleep(0.5)
        ss_retry = self._capture()
        det_header2, _ = self._detect_frame("header_officer_recruit", ss_retry, threshold=0.80)
        if det_header2:
            self._recruit_screen_open = True
            self._transition_state(OfficerRecruitState.OFFICER_RECRUIT_SCREEN)
            return True
        return False

    def _confirm_congrats_popup(self) -> bool:
        self.confirm_popup_called += 1
        for attempt in range(3):
            ss = self._capture()
            if self._spend_prompt_detected(ss):
                return False
            det_header, _ = self._detect_frame("header_congrats_vi", ss, threshold=0.80)
            det_button, _ = self._detect_frame("btn_congrats_confirm_green", ss, threshold=0.80)
            if det_header and det_button:
                self._click_frame("btn_congrats_confirm_green", ss)
                time.sleep(0.6)
                return True
            time.sleep(0.4)
        return False

    def _close_quick_menu(self) -> bool:
        if self._recruit_screen_open:
            ss_recruit = self._capture()
            det_back, _ = self._detect_frame("frame_detail_back_button", ss_recruit, threshold=0.75)
            if not det_back or not self._click_frame("frame_detail_back_button", ss_recruit):
                return False
            self._recruit_screen_open = False
            time.sleep(1.0)

        if not self._drawer_open:
            return True

        ss = self._capture()
        det, _ = self._detect_frame("frame_main_city_island", ss, threshold=0.75)
        if not det or not self._click_frame("frame_main_city_island", ss):
            return False

        time.sleep(1.5)
        recovery = self._get_entry_recovery()
        if recovery is not None:
            ss_verify = self._capture()
            st = None
            if hasattr(recovery, "detect_state"):
                res = recovery.detect_state(ss_verify)
                st = res[0] if isinstance(res, tuple) else res
            if st == EntryState.MAIN_CITY:
                self._drawer_open = False
                return True
            return False
        return False

    def _spend_prompt_detected(self, screenshot) -> bool:
        """Recognize a paid/card confirmation and force an immediate safety abort."""
        for name in ("prompt_recruit_diamond_spend", "prompt_recruit_card_spend"):
            detected, _ = self._detect_frame(name, screenshot, threshold=0.80)
            if detected:
                self._emit_event(
                    OfficerRecruitEventType.SAFETY_ABORT,
                    error_code=OfficerRecruitErrorCode.ERR_SPEND_PROMPT.value,
                    landmark=name,
                    message="Spend prompt detected; no confirmation was clicked",
                )
                return True
        return False

    def _cancel_and_exit(self, start_time: float) -> OfficerRecruitTaskResult:
        self.lifecycle_state = "CANCELLED"
        self._emit_event(OfficerRecruitEventType.WARNING, message="Task cancelled cooperatively")
        try:
            self._close_quick_menu()
        except Exception:
            pass
        return OfficerRecruitTaskResult(
            success=False,
            result_type=OfficerRecruitResult.CANCELLED,
            normal_recruited=self.normal_recruited,
            free_recruited=self.free_recruited,
            elite_recruited=self.elite_recruited,
            elapsed_time=time.time() - start_time,
            summary="Officer recruitment cancelled by cancellation token",
            error_code=OfficerRecruitErrorCode.ERR_CANCELLED,
        )

    def _fail(
        self,
        result_type: OfficerRecruitResult,
        error_code: OfficerRecruitErrorCode,
        summary: str,
        start_time: float,
    ) -> OfficerRecruitTaskResult:
        self._transition_state(OfficerRecruitState.FAILED)
        self.lifecycle_state = "FAILED"
        self._emit_event(
            OfficerRecruitEventType.ERROR,
            error_code=error_code.value,
            message=summary,
        )
        try:
            self._close_quick_menu()
        except Exception:
            pass
        return OfficerRecruitTaskResult(
            success=False,
            result_type=result_type,
            normal_recruited=self.normal_recruited,
            free_recruited=self.free_recruited,
            elite_recruited=self.elite_recruited,
            elapsed_time=time.time() - start_time,
            summary=summary,
            error_code=error_code,
        )

    def _run_internal(self, cancellation_token: Optional[Any] = None) -> OfficerRecruitTaskResult:
        start_time = time.time()
        self.lifecycle_state = "RUNNING"
        self._emit_progress(0, "Initiating officer recruitment task")

        if self._check_cancel(cancellation_token):
            return self._cancel_and_exit(start_time)

        # 1. Entry state check & recovery
        self._emit_progress(10, "Verifying MAIN_CITY entry state")
        if not self._ensure_entry_state():
            return self._fail(
                OfficerRecruitResult.ENTRY_STATE_INVALID,
                OfficerRecruitErrorCode.ERR_ENTRY_STATE_INVALID,
                "Failed to reach or verify MAIN_CITY entry state",
                start_time,
            )

        if self._check_cancel(cancellation_token):
            return self._cancel_and_exit(start_time)

        # 2. Open quick menu
        self._emit_progress(20, "Opening left drawer panel")
        if not self._open_quick_menu():
            return self._fail(
                OfficerRecruitResult.PANEL_OPEN_FAILED,
                OfficerRecruitErrorCode.ERR_PANEL_OPEN_FAILED,
                "Failed to open drawer menu via frame_quick_menu_arrow",
                start_time,
            )

        if self._check_cancel(cancellation_token):
            return self._cancel_and_exit(start_time)

        # 3. Select Officer Recruitment Center
        self._emit_progress(30, "Selecting Officer Recruitment Center slot")
        if not self._select_officer_center():
            ss_check = self._capture()
            det_slot, _ = self._detect_frame("slot_officer_recruit_center", ss_check, threshold=0.80)
            if not det_slot:
                return self._fail(
                    OfficerRecruitResult.RECRUIT_CENTER_NOT_FOUND,
                    OfficerRecruitErrorCode.ERR_RECRUIT_CENTER_NOT_FOUND,
                    "slot_officer_recruit_center not found in drawer panel",
                    start_time,
                )
            return self._fail(
                OfficerRecruitResult.RECRUIT_SCREEN_LOAD_FAILED,
                OfficerRecruitErrorCode.ERR_RECRUIT_SCREEN_LOAD_FAILED,
                "Officer recruitment screen failed to load header",
                start_time,
            )

        if self._check_cancel(cancellation_token):
            return self._cancel_and_exit(start_time)

        # 4. Daily-free recruit only. Normal/elite/card recruitment is
        # deliberately outside this task's authority.
        ss_recruit = self._capture()
        if self.config.enable_free_recruit:
            self._emit_progress(60, "Inspecting free recruitment availability")
            if self._spend_prompt_detected(ss_recruit):
                return self._fail(
                    OfficerRecruitResult.SPEND_PROMPT_DETECTED,
                    OfficerRecruitErrorCode.ERR_SPEND_PROMPT,
                    "Spend prompt detected before free recruitment; aborted without confirmation",
                    start_time,
                )
            det_free, _ = self._detect_frame("btn_officer_recruit_free", ss_recruit, threshold=0.82)
            if det_free:
                self._emit_progress(65, "Executing free recruitment")
                self.free_recruit_called += 1
                self._click_frame("btn_officer_recruit_free", ss_recruit)
                self._transition_state(OfficerRecruitState.ANIMATION_PLAYING)
                time.sleep(0.8)

                ss_after_free = self._capture()
                if self._spend_prompt_detected(ss_after_free):
                    return self._fail(
                        OfficerRecruitResult.SPEND_PROMPT_DETECTED,
                        OfficerRecruitErrorCode.ERR_SPEND_PROMPT,
                        "Spend prompt appeared after free-button click; aborted without confirmation",
                        start_time,
                    )
                self._transition_state(OfficerRecruitState.REWARD_CONGRATS_POPUP)
                time.sleep(0.5)

                if not self._confirm_congrats_popup():
                    return self._fail(
                        OfficerRecruitResult.POPUP_DISMISS_FAILED,
                        OfficerRecruitErrorCode.ERR_POPUP_DISMISS,
                        "Failed to confirm free recruit congrats popup",
                        start_time,
                    )
                self.free_recruited = True
                self._transition_state(OfficerRecruitState.OFFICER_RECRUIT_SCREEN)
                time.sleep(0.5)
                ss_recruit = self._capture()

        if self._check_cancel(cancellation_token):
            return self._cancel_and_exit(start_time)

        # 5. Safe exit: landmark back navigation, then drawer retraction.
        self._emit_progress(90, "Exiting recruitment screen via detected landmarks")
        self._transition_state(OfficerRecruitState.EXIT_RECOVERY)

        self._emit_progress(95, "Closing drawer menu via island landmark")
        if not self._close_quick_menu():
            return self._fail(
                OfficerRecruitResult.EXIT_RECOVERY_FAILED,
                OfficerRecruitErrorCode.ERR_EXIT_FAILED,
                "Failed to return cleanly to MAIN_CITY after recruitment",
                start_time,
            )

        # 8. Terminal Result Determination
        any_executed = self.free_recruited
        final_result_type = OfficerRecruitResult.SUCCESS if any_executed else OfficerRecruitResult.NO_RECRUIT_AVAILABLE
        summary = (
            "Daily free recruitment completed"
            if any_executed else
            "Daily free recruitment is not available"
        )

        self._transition_state(OfficerRecruitState.COMPLETE)
        self.lifecycle_state = "COMPLETED"
        self._emit_progress(100, summary)
        self._emit_event(
            OfficerRecruitEventType.COMPLETED,
            success=True,
            result_type=final_result_type.value,
            summary=summary,
        )

        return OfficerRecruitTaskResult(
            success=True,
            result_type=final_result_type,
            normal_recruited=self.normal_recruited,
            free_recruited=self.free_recruited,
            elite_recruited=self.elite_recruited,
            elapsed_time=time.time() - start_time,
            summary=summary,
        )

    def run(self, cancellation_token: Optional[Any] = None) -> OfficerRecruitTaskResult:
        self._is_running = True
        try:
            result = self._run_internal(cancellation_token=cancellation_token)
        except Exception as exc:
            result = self._fail(
                OfficerRecruitResult.TECHNICAL_FAILURE,
                OfficerRecruitErrorCode.ERR_TECHNICAL,
                f"Technical failure: {exc}",
                time.time(),
            )
        finally:
            self._is_running = False
        self._last_result = result
        return result

    @staticmethod
    def config_schema() -> Dict[str, Any]:
        return {
            "enable_normal_recruit": {
                "type": "boolean",
                "default": False,
                "readOnly": True,
                "description": "Compatibility field; normal card recruitment is always disabled",
            },
            "enable_free_recruit": {
                "type": "boolean",
                "default": True,
                "description": "Claim the daily free recruitment when its landmark is present",
            },
            "enable_elite_recruit": {
                "type": "boolean",
                "default": False,
                "readOnly": True,
                "description": "Compatibility field; elite card recruitment is always disabled",
            },
            "recruit_advanced": {
                "type": "boolean",
                "default": False,
                "readOnly": True,
                "description": "Compatibility field; advanced recruitment is always disabled",
            },
            "ticket_threshold": {
                "type": "integer",
                "default": 9,
                "readOnly": True,
                "description": "Compatibility field; ticket recruitment is never executed",
            },
            "timeout_s": {
                "type": "number",
                "default": 45.0,
                "description": "Maximum execution time in seconds",
            },
        }
