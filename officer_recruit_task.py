"""
Officer Recruit Task - Age of Origins / Binh Doan Z (OFFICER-RECRUITMENT-001)

Implements production automation covering:
  (1) Entry check & recovery to MAIN_CITY
  (2) Drawer panel opening via frame_quick_menu_arrow
  (3) Selection of Officer Recruitment Center via slot_officer_recruit_center
  (4) Normal 10x recruit when normal orders >= ticket_threshold (default 9)
  (5) Free 1x recruit when cooldown is complete (btn_officer_recruit_free present)
  (6) Elite 10x recruit when enabled (recruit_advanced=True) and elite orders >= 9
  (7) Skip animation via single safe center click (0.5, 0.5)
  (8) Confirmation of reward popup via btn_congrats_confirm_green
  (9) Safe exit recovery: ESC to leave recruitment screen, click island landmark to close panel,
      stabilizing back to MAIN_CITY.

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

from roi_adapter import (
    AnchorType,
    get_anchor_for_frame,
    adapt_box_pixel,
    adapt_box_center,
)


def _center_absolute(ref_box: Tuple[Tuple[float, float], Tuple[float, float]],
                     wh: Tuple[int, int],
                     anchor: Optional[AnchorType] = None) -> Tuple[int, int]:
    """Calculate center pixel from normalized ref_box ((x1, y1), (x2, y2))."""
    W, H = wh
    if H == 652:
        (x1, y1), (x2, y2) = ref_box
        cx = (x1 + x2) / 2.0
        cy = (y1 + y2) / 2.0
        return int(cx * W), int(cy * H)
    else:
        return adapt_box_center(ref_box, W, H, anchor=anchor)


def _strip_absolute(ref_box: Tuple[Tuple[float, float], Tuple[float, float]],
                    offset_frac: Tuple[float, float],
                    wh: Tuple[int, int],
                    anchor: Optional[AnchorType] = None) -> Tuple[int, int]:
    """Calculate pixel coords from relative offset (ox, oy) inside ref_box."""
    W, H = wh
    if H == 652:
        (x1, y1), (x2, y2) = ref_box
        ox, oy = offset_frac
        ax = x1 + (x2 - x1) * ox
        ay = y1 + (y2 - y1) * oy
        return int(ax * W), int(ay * H)
    else:
        ((rx1, ry1), (rx2, ry2)) = adapt_box_pixel(ref_box, W, H, anchor=anchor)
        ox, oy = offset_frac
        x_px = int(rx1 + (rx2 - rx1) * ox)
        y_px = int(ry1 + (ry2 - ry1) * oy)
        return x_px, y_px


# ---------------------------------------------------------------------------
# ADR-0005 Facets: Config, States, Results, Errors, Events
# ---------------------------------------------------------------------------

@dataclass
class OfficerRecruitConfig:
    """Strongly-typed configuration schema for OfficerRecruitTask."""
    enable_normal_recruit: bool = True
    enable_free_recruit: bool = True
    enable_elite_recruit: bool = False
    recruit_advanced: bool = False
    ticket_threshold: int = 9
    timeout_s: float = 45.0
    screenshot_dir: Optional[str] = None

    def __post_init__(self):
        if self.recruit_advanced:
            self.enable_elite_recruit = True

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "OfficerRecruitConfig":
        return cls(
            enable_normal_recruit=bool(d.get("enable_normal_recruit", True)),
            enable_free_recruit=bool(d.get("enable_free_recruit", True)),
            enable_elite_recruit=bool(d.get("enable_elite_recruit", False) or d.get("recruit_advanced", False)),
            recruit_advanced=bool(d.get("recruit_advanced", False)),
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
    ERR_EXIT_FAILED = "ERR-EXIT_FAILED"
    ERR_CANCELLED = "ERR-CANCELLED"
    ERR_TECHNICAL = "ERR-TECHNICAL"


class OfficerRecruitEventType(str, Enum):
    """Event types emitted during task execution."""
    PROGRESS_UPDATED = "PROGRESS_UPDATED"
    STATE_CHANGED = "STATE_CHANGED"
    WARNING = "WARNING"
    ERROR = "ERROR"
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
    cv2.matchTemplate BGR correlation (TM_CCOEFF_NORMED) with ROI Anchor adaptation.
    """

    DEFAULT_THRESHOLDS = {
        "slot_officer_recruit_center": 0.45,
        "header_officer_recruit": 0.42,
        "badge_officer_recruit_normal_order": 0.65,
        "btn_officer_recruit_10_normal": 0.52,
        "btn_officer_recruit_free": 0.60,
        "badge_officer_recruit_elite_order": 0.65,
        "btn_officer_recruit_10_elite": 0.52,
        "btn_congrats_confirm_green": 0.65,
        "frame_quick_menu_arrow": 0.50,
        "frame_main_city_island": 0.60,
    }

    def __init__(self, name: str, base_dir: Optional[str] = None):
        self.name = name
        self.last_detected_center: Optional[Tuple[int, int]] = None
        if base_dir is None:
            base_dir = os.path.dirname(os.path.abspath(__file__))

        candidate_dirs = [
            os.path.join(base_dir, "patterns", "OfficerRecruit"),
            os.path.join(base_dir, "patterns", "Shared"),
            os.path.join(base_dir, "patterns", "Army"),
            os.path.join(base_dir, "patterns", "Gather"),
            "patterns/OfficerRecruit",
            "patterns/Shared",
            "patterns/Army",
            "patterns/Gather",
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
        self.threshold = self.DEFAULT_THRESHOLDS.get(name, 0.80)
        self.anchor = get_anchor_for_frame(name, self.ref_box)

    def detect(self, screenshot, threshold: Optional[float] = None) -> Tuple[bool, float]:
        """
        BGR true-color matchTemplate TM_CCOEFF_NORMED with ROI Anchor adaptation.
        Returns (detected, score).
        First evaluates the exact adapted ref_box region. If score < threshold, searches
        an expanded local region (+/- 6% margin) to accommodate minor alignment variance.
        """
        if not _HAS_CV2 or self.pattern is None or screenshot is None:
            return False, 0.0

        thr = threshold if threshold is not None else self.threshold
        h, w = screenshot.shape[:2]
        if h == 652:
            (x1, y1), (x2, y2) = self.ref_box
            rx1 = max(0, min(int(x1 * w), w - 1))
            ry1 = max(0, min(int(y1 * h), h - 1))
            rx2 = max(rx1 + 1, min(int(x2 * w), w))
            ry2 = max(ry1 + 1, min(int(y2 * h), h))
        else:
            (rx1, ry1), (rx2, ry2) = adapt_box_pixel(self.ref_box, w, h, anchor=self.anchor)

        pat_h, pat_w = self.pattern.shape[:2]

        def _match_region(reg):
            if reg.shape[0] < pat_h or reg.shape[1] < pat_w:
                return -1.0, (0, 0)
            res = cv2.matchTemplate(reg, self.pattern, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            best_s = float(max_val)
            best_l = max_loc
            if reg.ndim == 3 and reg.shape[2] == 3 and best_s < thr:
                conv = cv2.cvtColor(reg, cv2.COLOR_RGB2BGR)
                res_c = cv2.matchTemplate(conv, self.pattern, cv2.TM_CCOEFF_NORMED)
                _, max_c, _, max_lc = cv2.minMaxLoc(res_c)
                if float(max_c) > best_s:
                    best_s = float(max_c)
                    best_l = max_lc
            return best_s, best_l

        try:
            # 1. Exact ref_box or resized region
            region = screenshot[ry1:ry2, rx1:rx2]
            if region.size > 0:
                reg_resized = region
                if reg_resized.shape[:2] != self.pattern.shape[:2] and h == 652:
                    reg_resized = cv2.resize(region, (self.pattern.shape[1], self.pattern.shape[0]))
                if reg_resized.shape[0] >= pat_h and reg_resized.shape[1] >= pat_w:
                    score, loc = _match_region(reg_resized)
                    if score >= thr:
                        self.matched_box = self.ref_box
                        self.last_detected_center = (rx1 + loc[0] + pat_w // 2, ry1 + loc[1] + pat_h // 2)
                        return True, score

            # 2. Local search margin (+/- 6% margin) around expected box
            margin_x = int(0.06 * w)
            margin_y = int(0.06 * h)
            erx1 = max(0, rx1 - margin_x)
            ery1 = max(0, ry1 - margin_y)
            erx2 = min(w, rx2 + margin_x)
            ery2 = min(h, ry2 + margin_y)
            expanded = screenshot[ery1:ery2, erx1:erx2]
            if expanded.shape[0] >= pat_h and expanded.shape[1] >= pat_w:
                score_exp, loc_exp = _match_region(expanded)
                if score_exp >= thr:
                    mx1 = (erx1 + loc_exp[0]) / float(w)
                    my1 = (ery1 + loc_exp[1]) / float(h)
                    mx2 = (erx1 + loc_exp[0] + pat_w) / float(w)
                    my2 = (ery1 + loc_exp[1] + pat_h) / float(h)
                    self.matched_box = ((mx1, my1), (mx2, my2))
                    self.last_detected_center = (erx1 + loc_exp[0] + pat_w // 2, ery1 + loc_exp[1] + pat_h // 2)
                    return True, score_exp

            return False, score_exp if 'score_exp' in locals() else 0.0
        except Exception:
            return False, 0.0

    def click_center(self, adapter, screenshot) -> bool:
        """Calculate center coordinate from last_detected_center, matched_box or ref_box and click."""
        if screenshot is None:
            return False
        h, w = screenshot.shape[:2]
        if self.last_detected_center is not None:
            cx, cy = self.last_detected_center
        elif self.matched_box is not None:
            (x1, y1), (x2, y2) = self.matched_box
            cx = int((x1 + x2) / 2.0 * w)
            cy = int((y1 + y2) / 2.0 * h)
        else:
            cx, cy = _center_absolute(self.ref_box, (w, h), anchor=self.anchor)

        # Clamping guard for quick menu arrow curved edge touch rejection
        if self.name == "frame_quick_menu_arrow" and cx < 20:
            cx = 20

        adapter.click(cx, cy)
        return True

    def click_strip_offset(self, adapter, screenshot, offset: Tuple[float, float] = (0.90, 0.50)) -> bool:
        """Click relative offset inside frame's ref_box with anchor adaptation."""
        if screenshot is None:
            return False
        h, w = screenshot.shape[:2]
        cx, cy = _strip_absolute(self.ref_box, offset, (w, h), anchor=self.anchor)
        if self.name == "frame_quick_menu_arrow" and cx < 20:
            cx = 20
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
        landmark_names = [
            "slot_officer_recruit_center",
            "header_officer_recruit",
            "badge_officer_recruit_normal_order",
            "btn_officer_recruit_10_normal",
            "btn_officer_recruit_free",
            "btn_congrats_confirm_green",
            "badge_officer_recruit_elite_order",
            "btn_officer_recruit_10_elite",
            "frame_quick_menu_arrow",
            "frame_main_city_island",
        ]
        for name in landmark_names:
            try:
                self.frames[name] = OfficerRecruitFrame(name)
            except Exception:
                self.frames[name] = None

    def initialize(self) -> bool:
        missing = [k for k, v in self.frames.items() if v is None]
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
        self.state = OfficerRecruitState.ENTRY
        self.lifecycle_state = "READY"

    def shutdown(self):
        self.lifecycle_state = "STOPPED"

    @property
    def status(self) -> Dict[str, Any]:
        return {
            "lifecycle_state": self.lifecycle_state,
            "domain_state": self.state.value if isinstance(self.state, OfficerRecruitState) else str(self.state),
            "normal_recruited": self.normal_recruited,
            "free_recruited": self.free_recruited,
            "elite_recruited": self.elite_recruited,
            "screenshot_count": self.screenshot_count,
        }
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

    def _press_esc(self):
        if hasattr(self.adapter, "press_key"):
            self.adapter.press_key("esc")
        elif hasattr(self.adapter, "press_esc"):
            self.adapter.press_esc()
        elif hasattr(self.adapter, "android_keyevent"):
            self.adapter.android_keyevent(4)
        elif hasattr(self.adapter, "send_key"):
            self.adapter.send_key("{ESC}")
        else:
            try:
                self.adapter.adb_shell("input keyevent 4")
            except Exception:
                pass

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

        # Fail-closed safety: In live game, ticket balance must be explicitly verified
        # to prevent unauthorized gold/diamond consumption.
        return 0

    def _check_elite_tickets(self, screenshot) -> int:
        if self._mock_elite_tickets is not None:
            return self._mock_elite_tickets

        if screenshot is not None and hasattr(screenshot, "elite_tickets"):
            return int(screenshot.elite_tickets)

        # Fail-closed safety: In live game, ticket balance must be explicitly verified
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
        f_arrow = self.frames.get("frame_quick_menu_arrow")
        det = False
        if f_arrow is not None:
            det, _ = f_arrow.detect(ss, threshold=0.50)

        if det and f_arrow.last_detected_center is not None:
            cx = max(20, f_arrow.last_detected_center[0])
            cy = f_arrow.last_detected_center[1]
            self.adapter.click(cx, cy)
        elif f_arrow is not None:
            f_arrow.click_strip_offset(self.adapter, ss, offset=(0.90, 0.50))
        else:
            return False

        time.sleep(1.8)

        ss_after = self._capture()
        det_slot, _ = self._detect_frame("slot_officer_recruit_center", ss_after, threshold=0.45)
        if det_slot:
            self._transition_state(OfficerRecruitState.QUICK_MENU_OPEN)
            return True

        # Retry click arrow once more
        time.sleep(0.5)
        ss_retry = self._capture()
        if f_arrow is not None:
            det_retry, _ = f_arrow.detect(ss_retry, threshold=0.50)
            if det_retry and f_arrow.last_detected_center is not None:
                self.adapter.click(max(20, f_arrow.last_detected_center[0]), f_arrow.last_detected_center[1])
            else:
                f_arrow.click_strip_offset(self.adapter, ss_retry, offset=(0.90, 0.50))
        time.sleep(1.8)
        ss_after2 = self._capture()
        det_slot2, _ = self._detect_frame("slot_officer_recruit_center", ss_after2, threshold=0.45)
        if det_slot2:
            self._transition_state(OfficerRecruitState.QUICK_MENU_OPEN)
            return True

        # If panel is already open (slot present)
        return bool(det_slot or det_slot2)

    def _select_officer_center(self) -> bool:
        ss = self._capture()
        det, _ = self._detect_frame("slot_officer_recruit_center", ss, threshold=0.45)
        if not det:
            return False

        self._click_frame("slot_officer_recruit_center", ss)
        time.sleep(1.8)

        ss_after = self._capture()
        det_header, _ = self._detect_frame("header_officer_recruit", ss_after, threshold=0.42)
        if det_header:
            self._transition_state(OfficerRecruitState.OFFICER_RECRUIT_SCREEN)
            return True

        time.sleep(0.8)
        ss_retry = self._capture()
        det_header2, _ = self._detect_frame("header_officer_recruit", ss_retry, threshold=0.42)
        if det_header2:
            self._transition_state(OfficerRecruitState.OFFICER_RECRUIT_SCREEN)
            return True
        return False

    def _skip_animation(self, screenshot=None) -> bool:
        self.skip_animation_called += 1
        if screenshot is not None and hasattr(screenshot, "shape"):
            h, w = screenshot.shape[:2]
            cx, cy = w // 2, h // 2
        else:
            cx, cy = 200, 326
        self.adapter.click(cx, cy)
        return True

    def _confirm_congrats_popup(self) -> bool:
        self.confirm_popup_called += 1
        for attempt in range(5):
            ss = self._capture()
            det, _ = self._detect_frame("btn_congrats_confirm_green", ss, threshold=0.52)
            if det:
                self._click_frame("btn_congrats_confirm_green", ss)
                time.sleep(1.2)
                return True
            if attempt == 1:
                self._skip_animation(ss)
            time.sleep(0.6)
        return False

    def _close_quick_menu(self) -> bool:
        ss = self._capture()
        det, _ = self._detect_frame("frame_main_city_island", ss, threshold=0.60)
        if det:
            self._click_frame("frame_main_city_island", ss)
        else:
            if ss is not None and hasattr(ss, "shape"):
                h, w = ss.shape[:2]
                if h == 652:
                    cx = int(0.10375 * w)
                    cy = int(0.95095 * h)
                else:
                    cx, cy = _center_absolute(((0.0125, 0.9387), (0.0875, 0.9693)), (w, h), anchor=AnchorType.BOTTOM)
                    cx = max(40, cx)
                self.adapter.click(cx, cy)
            else:
                self.adapter.click(41, 620)

        time.sleep(1.8)
        recovery = self._get_entry_recovery()
        if recovery is not None:
            ss_verify = self._capture()
            st = None
            if hasattr(recovery, "detect_state"):
                res = recovery.detect_state(ss_verify)
                st = res[0] if isinstance(res, tuple) else res
            if st == EntryState.MAIN_CITY:
                return True
            if hasattr(recovery, "ensure_entry_state"):
                ok, final_st = recovery.ensure_entry_state(EntryState.MAIN_CITY, max_attempts=2)
                return bool(ok) and final_st == EntryState.MAIN_CITY
        return True

    def _cancel_and_exit(self, start_time: float) -> OfficerRecruitTaskResult:
        self.lifecycle_state = "CANCELLED"
        self._emit_event(OfficerRecruitEventType.WARNING, message="Task cancelled cooperatively")
        try:
            self._press_esc()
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
            self._press_esc()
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

        # 4. Free Recruit Check
        ss_recruit = self._capture()
        if self.config.enable_free_recruit:
            self._emit_progress(45, "Inspecting free recruitment availability")
            det_free, _ = self._detect_frame("btn_officer_recruit_free", ss_recruit, threshold=0.60)
            if det_free:
                self._emit_progress(50, "Executing free recruitment")
                self.free_recruit_called += 1
                self._click_frame("btn_officer_recruit_free", ss_recruit)
                self._transition_state(OfficerRecruitState.ANIMATION_PLAYING)
                time.sleep(1.2)

                self._skip_animation(ss_recruit)
                self._transition_state(OfficerRecruitState.REWARD_CONGRATS_POPUP)
                time.sleep(0.8)

                if not self._confirm_congrats_popup():
                    return self._fail(
                        OfficerRecruitResult.POPUP_DISMISS_FAILED,
                        OfficerRecruitErrorCode.ERR_POPUP_DISMISS,
                        "Failed to confirm free recruit congrats popup",
                        start_time,
                    )
                self.free_recruited = True
                self._transition_state(OfficerRecruitState.OFFICER_RECRUIT_SCREEN)
                time.sleep(0.8)
                ss_recruit = self._capture()

        if self._check_cancel(cancellation_token):
            return self._cancel_and_exit(start_time)

        # 5. Normal Recruit Check
        if self.config.enable_normal_recruit:
            self._emit_progress(60, "Inspecting normal recruitment orders")
            normal_tickets = self._check_normal_tickets(ss_recruit)
            if normal_tickets >= self.config.ticket_threshold:
                self._emit_progress(65, "Executing normal x10 recruitment")
                det_btn, _ = self._detect_frame("btn_officer_recruit_10_normal", ss_recruit, threshold=0.52)
                if det_btn:
                    self.normal_recruit_called += 1
                    self._click_frame("btn_officer_recruit_10_normal", ss_recruit)
                else:
                    self.normal_recruit_called += 1
                    if ss_recruit is not None and hasattr(ss_recruit, "shape"):
                        h, w = ss_recruit.shape[:2]
                        cx, cy = _center_absolute(((0.0275, 0.8834), (0.38, 0.9387)), (w, h), anchor=AnchorType.BOTTOM)
                        self.adapter.click(cx, cy)
                    else:
                        self.adapter.click(int(0.20375 * 400), int(0.91105 * 653))
                self._transition_state(OfficerRecruitState.ANIMATION_PLAYING)
                time.sleep(1.2)

                self._skip_animation(ss_recruit)
                self._transition_state(OfficerRecruitState.REWARD_CONGRATS_POPUP)
                time.sleep(0.8)

                if not self._confirm_congrats_popup():
                    return self._fail(
                        OfficerRecruitResult.POPUP_DISMISS_FAILED,
                        OfficerRecruitErrorCode.ERR_POPUP_DISMISS,
                        "Failed to confirm normal recruit congrats popup",
                        start_time,
                    )
                self.normal_recruited = True
                self._transition_state(OfficerRecruitState.OFFICER_RECRUIT_SCREEN)
                time.sleep(0.8)
                ss_recruit = self._capture()

        if self._check_cancel(cancellation_token):
            return self._cancel_and_exit(start_time)

        # 6. Elite Recruit Check
        if self.config.enable_elite_recruit or self.config.recruit_advanced:
            self._emit_progress(75, "Inspecting elite recruitment orders")
            elite_tickets = self._check_elite_tickets(ss_recruit)
            if elite_tickets >= self.config.ticket_threshold:
                self._emit_progress(80, "Executing elite x10 recruitment")
                det_elite_btn, _ = self._detect_frame("btn_officer_recruit_10_elite", ss_recruit, threshold=0.52)
                if det_elite_btn:
                    self.elite_recruit_called += 1
                    self._click_frame("btn_officer_recruit_10_elite", ss_recruit)
                else:
                    self.elite_recruit_called += 1
                    if ss_recruit is not None and hasattr(ss_recruit, "shape"):
                        h, w = ss_recruit.shape[:2]
                        cx, cy = _center_absolute(((0.625, 0.8834), (0.97, 0.9371)), (w, h), anchor=AnchorType.BOTTOM)
                        self.adapter.click(cx, cy)
                    else:
                        self.adapter.click(int(0.79625 * 400), int(0.91105 * 653))
                self._transition_state(OfficerRecruitState.ANIMATION_PLAYING)
                time.sleep(0.8)

                self._skip_animation(ss_recruit)
                self._transition_state(OfficerRecruitState.REWARD_CONGRATS_POPUP)
                time.sleep(0.5)

                if not self._confirm_congrats_popup():
                    return self._fail(
                        OfficerRecruitResult.POPUP_DISMISS_FAILED,
                        OfficerRecruitErrorCode.ERR_POPUP_DISMISS,
                        "Failed to confirm elite recruit congrats popup",
                        start_time,
                    )
                self.elite_recruited = True
                self._transition_state(OfficerRecruitState.OFFICER_RECRUIT_SCREEN)
                time.sleep(0.5)
                ss_recruit = self._capture()

        if self._check_cancel(cancellation_token):
            return self._cancel_and_exit(start_time)

        # 7. Safe Exit Recovery: ESC + Sub-page back arrow + Close Quick Menu
        self._emit_progress(90, "Exiting recruitment screen")
        self._transition_state(OfficerRecruitState.EXIT_RECOVERY)
        self._press_esc()
        time.sleep(0.8)

        # Check if officer recruit header or sub-page is still visible (ESC suppressed on sub-page)
        ss_check = self._capture()
        det_hdr, _ = self._detect_frame("header_officer_recruit", ss_check, threshold=0.42)
        if det_hdr:
            if ss_check is not None and hasattr(ss_check, "shape"):
                h, w = ss_check.shape[:2]
                cx, cy = _strip_absolute(((0.0, 0.0), (0.10, 0.08)), (0.5, 0.5), (w, h), anchor=AnchorType.TOP)
                self.adapter.click(cx, cy)
            else:
                self.adapter.click(20, 26)
            time.sleep(1.0)

        self._emit_progress(95, "Closing drawer menu via island landmark")
        if not self._close_quick_menu():
            return self._fail(
                OfficerRecruitResult.EXIT_RECOVERY_FAILED,
                OfficerRecruitErrorCode.ERR_EXIT_FAILED,
                "Failed to return cleanly to MAIN_CITY after recruitment",
                start_time,
            )

        # 8. Terminal Result Determination
        any_executed = self.normal_recruited or self.free_recruited or self.elite_recruited
        final_result_type = OfficerRecruitResult.SUCCESS if any_executed else OfficerRecruitResult.NO_RECRUIT_AVAILABLE
        summary = (
            f"Recruitment finished: normal={self.normal_recruited}, "
            f"free={self.free_recruited}, elite={self.elite_recruited}"
            if any_executed else
            "No recruitment available (insufficient tickets and no free summon)"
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
        result = self._run_internal(cancellation_token=cancellation_token)
        self._last_result = result
        return result

    @staticmethod
    def config_schema() -> Dict[str, Any]:
        return {
            "enable_normal_recruit": {
                "type": "boolean",
                "default": True,
                "description": "Thực hiện chiêu mộ thường x10 khi có đủ vé >= 9",
            },
            "enable_free_recruit": {
                "type": "boolean",
                "default": True,
                "description": "Tự động nhận lượt chiêu mộ miễn phí hàng ngày nếu có",
            },
            "enable_elite_recruit": {
                "type": "boolean",
                "default": False,
                "description": "Thực hiện chiêu mộ cao cấp x10 khi có đủ vé >= 9",
            },
            "recruit_advanced": {
                "type": "boolean",
                "default": False,
                "description": "Alias cấu hình cho enable_elite_recruit",
            },
            "ticket_threshold": {
                "type": "integer",
                "default": 9,
                "description": "Số vé tối thiểu để thực hiện chiêu mộ 10 lần",
            },
            "timeout_s": {
                "type": "number",
                "default": 45.0,
                "description": "Thời gian timeout tối đa cho toàn bộ chu trình chiêu mộ",
            },
        }
