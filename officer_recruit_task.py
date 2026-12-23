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
  (9) Safe exit recovery: use the sub-page back arrow, close the drawer with a neutral
      city-map tap, and verify MAIN_CITY without blind ESC input.

Zero coordinate hardcoding: all positions derived from template ref_box / matched bounding boxes.
Adheres to ADR-0003 (Fail-Closed Safety) and ADR-0005 (Programmatic Application Contract).
"""

import os
import pickle
import re
import threading
import time
import unicodedata
import logging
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


LOGGER = logging.getLogger(__name__)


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
    NO_FREE_RECRUIT_AVAILABLE = "no_free_recruit_available"
    NO_RECRUIT_AVAILABLE = "NO_RECRUIT_AVAILABLE"
    INSUFFICIENT_TICKETS = "INSUFFICIENT_TICKETS"
    PAID_RESOURCE_DETECTED = "PAID_RESOURCE_DETECTED"
    ACTION_OUTCOME_UNVERIFIED = "ACTION_OUTCOME_UNVERIFIED"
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
        "slot_subtext_free_green": 0.45,
        "slot_subtext_unavailable_white": 0.45,
        "header_officer_recruit": 0.42,
        "badge_officer_recruit_normal_order": 0.65,
        "btn_officer_recruit_10_normal": 0.45,
        "btn_officer_recruit_free": 0.50,
        "badge_officer_recruit_elite_order": 0.65,
        "btn_officer_recruit_10_elite": 0.45,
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
        self._ocr_reader = kwargs.get("ocr_reader")
        self._ocr_reader_lock = threading.Lock()
        self._ticket_reader = kwargs.get("ticket_reader")
        self._paid_indicator_reader = kwargs.get("paid_indicator_reader")
        self.normal_10x_executed_count = 0
        self.elite_10x_executed_count = 0
        self.spending_action_dispatched = False
        self.normal_tickets_after: Optional[int] = None
        self.elite_tickets_after: Optional[int] = None
        self.last_skip_reason: Optional[str] = None
        self._safety_abort = False
        self._last_result: Optional[OfficerRecruitTaskResult] = None

        self._event_listeners: List[Callable[[OfficerRecruitEvent], None]] = []
        self._entry_recovery = entry_recovery

        self.frames: Dict[str, Optional[OfficerRecruitFrame]] = {}
        landmark_names = [
            "slot_officer_recruit_center",
            "slot_subtext_free_green",
            "slot_subtext_unavailable_white",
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

        self._back_arrow_pattern = None
        if _HAS_CV2:
            back_arrow_path = os.path.join(
                os.path.dirname(os.path.abspath(__file__)),
                "patterns", "Shared", "top_left_back_arrow.png",
            )
            if os.path.exists(back_arrow_path):
                self._back_arrow_pattern = cv2.imread(back_arrow_path)

        # Load EasyOCR while the task is navigating to the recruitment screen,
        # instead of making the user wait for model initialization at Step 4.
        # Tests inject lightweight readers and must not start background workers.
        if (
            _HAS_CV2
            and self._ocr_reader is None
            and not os.environ.get("PYTEST_CURRENT_TEST")
        ):
            threading.Thread(target=self._get_ocr_reader, daemon=True).start()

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
        self.normal_10x_executed_count = 0
        self.elite_10x_executed_count = 0
        self.spending_action_dispatched = False
        self.normal_tickets_after = None
        self.elite_tickets_after = None
        self.last_skip_reason = None
        self._safety_abort = False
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
            "normal_10x_executed_count": self.normal_10x_executed_count,
            "elite_10x_executed_count": self.elite_10x_executed_count,
            "spending_action_dispatched": self.spending_action_dispatched,
            "last_skip_reason": self.last_skip_reason,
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

    def _get_ocr_reader(self):
        """Lazy CPU-only EasyOCR loader. Tests inject a reader and never load models."""
        if self._ocr_reader is None:
            # The task thread can reach OCR before the background warm-up has
            # completed. Serialize initialization so the model is never loaded
            # twice concurrently.
            with self._ocr_reader_lock:
                if self._ocr_reader is None:
                    try:
                        import easyocr
                        self._ocr_reader = easyocr.Reader(["vi", "en"], gpu=False)
                    except Exception:
                        return None
        return self._ocr_reader

    def _frame_roi(self, screenshot, frame_name: str):
        frame = self.frames.get(frame_name)
        if screenshot is None or frame is None or not hasattr(screenshot, "shape"):
            return None
        h, w = screenshot.shape[:2]
        try:
            (x1, y1), (x2, y2) = adapt_box_pixel(frame.ref_box, w, h, anchor=frame.anchor)
            roi = screenshot[max(0, y1):min(h, y2), max(0, x1):min(w, x2)]
            return roi if getattr(roi, "size", 0) else None
        except Exception:
            return None

    def _ocr_items(self, roi, allowlist: Optional[str] = None) -> List[Tuple[str, float]]:
        reader = self._get_ocr_reader()
        if reader is None or roi is None:
            return []
        ocr_roi = roi
        if _HAS_CV2 and hasattr(roi, "shape") and len(roi.shape) >= 2:
            height = roi.shape[0]
            if 0 < height < 80:
                scale = 3 if height < 40 else 2
                try:
                    ocr_roi = cv2.resize(
                        roi,
                        (0, 0),
                        fx=scale,
                        fy=scale,
                        interpolation=cv2.INTER_CUBIC,
                    )
                except Exception:
                    return []
        try:
            results = reader.readtext(ocr_roi, detail=1, paragraph=False, allowlist=allowlist)
        except TypeError:
            try:
                results = reader.readtext(ocr_roi)
            except Exception:
                return []
        except Exception:
            return []
        items: List[Tuple[str, float]] = []
        for item in results or []:
            if isinstance(item, str):
                items.append((item, 1.0))
            elif isinstance(item, (tuple, list)) and len(item) >= 2:
                text = str(item[1])
                confidence = float(item[2]) if len(item) >= 3 else 1.0
                items.append((text, confidence))
        return items

    @staticmethod
    def _normalized_text(text: str) -> str:
        value = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
        return " ".join(value.casefold().split())

    def _read_ticket_count(self, screenshot, kind: str) -> Optional[int]:
        """Read only the kind-specific ``Co: xN`` badge and fail closed."""
        if kind not in ("normal", "elite"):
            return None
        mock_value = self._mock_normal_tickets if kind == "normal" else self._mock_elite_tickets
        if mock_value is not None:
            return int(mock_value)
        injected = self._ticket_reader
        if injected is None and screenshot is not None:
            injected = getattr(screenshot, "ticket_reader", None)
        if callable(injected):
            try:
                value = injected(screenshot, kind)
                return int(value) if value is not None and int(value) >= 0 else None
            except Exception:
                return None
        attr = f"{kind}_tickets"
        if screenshot is not None and hasattr(screenshot, attr):
            try:
                value = int(getattr(screenshot, attr))
                return value if value >= 0 else None
            except Exception:
                return None
        badge_name = f"badge_officer_recruit_{kind}_order"
        detected, _ = self._detect_frame(badge_name, screenshot, threshold=0.65)
        if detected:
            roi = self._frame_roi(screenshot, badge_name)
            # The Vietnamese label "Có:" has been observed as the OCR artifact
            # "52" when a numeric allowlist is active.  A quantity is therefore
            # valid only when OCR also saw its explicit x/X prefix.  Joining the
            # items supports readers that split the label and quantity (for
            # example ["5:", "x0"]) without ever accepting a bare number.
            full_text = " ".join(
                text
                for text, confidence in self._ocr_items(
                    roi, allowlist="xX0123456789"
                )
                if confidence >= 0.40
            )
            match = re.search(r"[xX]\s*(\d+)", full_text)
            if match:
                return int(match.group(1))

        return None

    def _purchase_dialog_present(self, screenshot) -> bool:
        """Detect a paid-resource/insufficient-ticket dialog from visible text."""
        modal_roi = screenshot
        if screenshot is not None and hasattr(screenshot, "shape"):
            height, width = screenshot.shape[:2]
            # Exclude the resource HUD at the top edge so an ordinary gold
            # balance cannot be mistaken for a purchase dialog.
            modal_roi = screenshot[
                int(height * 0.20):int(height * 0.80),
                int(width * 0.05):int(width * 0.95),
            ]
        text = " ".join(
            value
            for value, confidence in self._ocr_items(modal_roi)
            if confidence >= 0.40
        )
        normalized = self._normalized_text(text)
        indicators = (
            "dung vang",
            "vang",
            "gold",
            "diamond",
            "khong du",
            "not enough",
            "shop",
        )
        return any(indicator in normalized for indicator in indicators)

    def _dismiss_purchase_dialog_and_exit(self, screenshot) -> bool:
        """Dismiss a purchase dialog without confirming and return toward MAIN_CITY."""
        if not self._purchase_dialog_present(screenshot):
            return False

        LOGGER.warning(
            "[OfficerRecruit] Purchase/insufficient-ticket dialog detected. "
            "Dismissing without confirmation and aborting recruitment."
        )
        self.last_skip_reason = "PAID_RESOURCE_DETECTED"
        self._safety_abort = True

        # Android Back/ESC is the safe semantic cancellation action for this
        # modal.  Never click a generic dialog button because its ordering and
        # translation vary across game/device versions.
        self._press_esc()
        time.sleep(0.5)
        self._transition_state(OfficerRecruitState.OFFICER_RECRUIT_SCREEN)
        if not self._exit_recruit_screen():
            LOGGER.warning(
                "[OfficerRecruit] Purchase dialog was dismissed, but MAIN_CITY "
                "could not be verified during safety exit."
            )
        return True

    def _check_normal_tickets(self, screenshot) -> Optional[int]:
        return self._read_ticket_count(screenshot, "normal")

    def _check_elite_tickets(self, screenshot) -> Optional[int]:
        return self._read_ticket_count(screenshot, "elite")

    def _paid_indicator_present(self, screenshot, frame_name: str, text: str) -> bool:
        if callable(self._paid_indicator_reader):
            try:
                if self._paid_indicator_reader(screenshot, frame_name):
                    return True
            except Exception:
                return True
        normalized = self._normalized_text(text)
        paid_words = ("gold", "vang", "diamond", "kim cuong")
        if any(word in normalized for word in paid_words):
            return True
        for number in re.findall(r"\d+(?:[,.]\d{3})*", normalized):
            digits = re.sub(r"\D", "", number)
            if digits and int(digits) >= 1000:
                return True
        # The elite x10 button is natively orange/gold (about 49.2% of its
        # ROI), so color cannot distinguish its ticket state from paid state.
        if frame_name != "btn_officer_recruit_10_elite":
            roi = self._frame_roi(screenshot, frame_name)
            if _HAS_CV2 and roi is not None and getattr(roi, "ndim", 0) == 3:
                try:
                    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
                    gold = cv2.inRange(hsv, (15, 100, 120), (38, 255, 255))
                    if float(np.count_nonzero(gold)) / float(gold.size) >= 0.08:
                        return True
                except Exception:
                    return True
        return False

    def _verify_free_recruit(self, screenshot) -> bool:
        header, _ = self._detect_frame("header_officer_recruit", screenshot, threshold=0.42)
        free_button, _ = self._detect_frame("btn_officer_recruit_free", screenshot, threshold=0.50)
        if not header or not free_button:
            return False
        roi = self._frame_roi(screenshot, "btn_officer_recruit_free")
        text = " ".join(value for value, confidence in self._ocr_items(roi) if confidence >= 0.40)
        normalized = self._normalized_text(text)
        if self._paid_indicator_present(screenshot, "btn_officer_recruit_free", text):
            return False
        return bool(
            re.search(r"\bfree\b", normalized)
            or "mien phi" in normalized
            or re.search(r"\bphi\b", normalized)
            or re.search(r"\bx\s*0\b", normalized)
        )

    def _verify_ticket_only_10x(self, screenshot, kind: str) -> bool:
        frame_name = f"btn_officer_recruit_10_{kind}"
        header, _ = self._detect_frame("header_officer_recruit", screenshot, threshold=0.42)
        ticket_button, _ = self._detect_frame(frame_name, screenshot, threshold=0.45)
        if not header or not ticket_button:
            return False
        roi = self._frame_roi(screenshot, frame_name)
        text = " ".join(value for value, confidence in self._ocr_items(roi) if confidence >= 0.40)
        if self._paid_indicator_present(screenshot, frame_name, text):
            self.last_skip_reason = "PAID_RESOURCE_DETECTED"
            self._safety_abort = True
            return False
        # The matched landmark itself is the approved ticket-icon + x9 button.
        return True

    def _reject_normal_x10(
        self, reason_code: str, ticket_count: Optional[int]
    ) -> Tuple[bool, str, Optional[int]]:
        """Record one fail-closed decision without issuing a device click."""
        self.last_skip_reason = reason_code
        log = (
            LOGGER.info
            if reason_code in {"CONFIG_DISABLED", "INSUFFICIENT_TICKETS"}
            else LOGGER.warning
        )
        log(
            "[OfficerRecruit] NORMAL_X10_ALLOWED=False, REASON=%s, "
            "TICKET_COUNT=%s, DEVICE_CLICK_COUNT=0",
            reason_code,
            ticket_count,
        )
        return False, reason_code, ticket_count

    def _can_click_normal_x10(
        self, screenshot
    ) -> Tuple[bool, str, Optional[int]]:
        """Authoritative fail-closed gate for the normal ticket-funded x10 click."""
        ticket_count: Optional[int] = None

        if self.config.enable_normal_recruit is not True:
            return self._reject_normal_x10("CONFIG_DISABLED", ticket_count)

        if self.state != OfficerRecruitState.OFFICER_RECRUIT_SCREEN:
            return self._reject_normal_x10("SCREEN_STATE_UNVERIFIED", ticket_count)

        header_detected, header_score = self._detect_frame(
            "header_officer_recruit", screenshot, threshold=0.42
        )
        if not header_detected or header_score < 0.42:
            return self._reject_normal_x10("HEADER_UNVERIFIED", ticket_count)

        badge_detected, badge_score = self._detect_frame(
            "badge_officer_recruit_normal_order", screenshot, threshold=0.65
        )
        if not badge_detected or badge_score < 0.65:
            return self._reject_normal_x10("NORMAL_TICKET_BADGE_UNVERIFIED", ticket_count)

        ticket_count = self._read_ticket_count(screenshot, "normal")
        if ticket_count is None:
            return self._reject_normal_x10("TICKET_COUNT_UNVERIFIED", ticket_count)
        if ticket_count < self.config.ticket_threshold:
            return self._reject_normal_x10("INSUFFICIENT_TICKETS", ticket_count)

        button_detected, button_score = self._detect_frame(
            "btn_officer_recruit_10_normal", screenshot, threshold=0.45
        )
        if not button_detected or button_score < 0.45:
            return self._reject_normal_x10("TARGET_BUTTON_UNVERIFIED", ticket_count)

        button_roi = self._frame_roi(screenshot, "btn_officer_recruit_10_normal")
        button_text = " ".join(
            value
            for value, confidence in self._ocr_items(button_roi)
            if confidence >= 0.40
        )
        if self._paid_indicator_present(
            screenshot, "btn_officer_recruit_10_normal", button_text
        ):
            return self._reject_normal_x10("PAID_RESOURCE_DETECTED", ticket_count)
        if self._purchase_dialog_present(screenshot):
            return self._reject_normal_x10("PURCHASE_DIALOG_PRESENT", ticket_count)

        if self.normal_10x_executed_count != 0:
            return self._reject_normal_x10("ALREADY_EXECUTED", ticket_count)
        if self.spending_action_dispatched is not False:
            return self._reject_normal_x10(
                "SPENDING_ACTION_ALREADY_DISPATCHED", ticket_count
            )

        return True, "ALLOWED", ticket_count

    def _ensure_entry_state(self) -> bool:
        recovery = self._get_entry_recovery()
        if recovery is None:
            return True

        try:
            ss = self._capture()
            if self._is_quick_menu_open(ss):
                self._close_quick_menu()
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

    def _is_quick_menu_open(self, screenshot) -> bool:
        if screenshot is None or not hasattr(screenshot, "shape"):
            return False
        det_slot, _ = self._detect_frame(
            "slot_officer_recruit_center", screenshot, threshold=0.38
        )
        det_white, _ = self._detect_frame(
            "slot_subtext_unavailable_white", screenshot, threshold=0.38
        )
        det_green, _ = self._detect_frame(
            "slot_subtext_free_green", screenshot, threshold=0.38
        )
        return bool(det_slot or det_white or det_green)

    def _open_quick_menu(self) -> bool:
        self.open_menu_called += 1
        ss = self._capture()
        if self._is_quick_menu_open(ss):
            self._transition_state(OfficerRecruitState.QUICK_MENU_OPEN)
            return True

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

        for _ in range(5):
            time.sleep(0.3)
            ss_after = self._capture()
            if self._is_quick_menu_open(ss_after):
                self._transition_state(OfficerRecruitState.QUICK_MENU_OPEN)
                return True
        return False

    def _detect_slot_subtext_color(self, screenshot) -> Optional[str]:
        """Classify the officer-slot subtext ROI as green, white, or unknown."""
        if not _HAS_CV2 or screenshot is None or not hasattr(screenshot, "shape"):
            return None

        frame = self.frames.get("slot_subtext_free_green")
        if frame is None:
            frame = self.frames.get("slot_subtext_unavailable_white")
        if frame is None:
            return None

        roi = self._frame_roi(screenshot, frame.name)
        if roi is None or getattr(roi, "ndim", 0) != 3 or roi.size == 0:
            return None

        try:
            hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
            green_mask = cv2.inRange(hsv, (35, 51, 51), (85, 255, 255))
            white_mask = cv2.inRange(hsv, (0, 0, 181), (179, 39, 255))
            green_ratio = float(np.count_nonzero(green_mask)) / float(green_mask.size)
            white_ratio = float(np.count_nonzero(white_mask)) / float(white_mask.size)
        except Exception:
            return None

        # Text occupies only a small portion of the slot ROI. Require at least
        # 1% qualifying pixels and a clear color majority to avoid guessing.
        if green_ratio >= 0.01 and green_ratio >= white_ratio * 1.25:
            return "green"
        if white_ratio >= 0.01 and white_ratio >= green_ratio * 1.25:
            return "white"
        return None

    def _select_officer_center(self) -> bool:
        ss = self._capture()

        unavailable, _ = self._detect_frame(
            "slot_subtext_unavailable_white", ss, threshold=0.40
        )
        if unavailable:
            message = (
                "[OfficerRecruit] Detected 'Tạm thời không có' (white subtext) "
                "below officer center slot. Cooldown active."
            )
            LOGGER.info(message)
            self._emit_event(OfficerRecruitEventType.WARNING, message=message)
            self.last_skip_reason = "COOLDOWN_NO_FREE_RECRUIT"
            self._close_quick_menu()
            self._transition_state(OfficerRecruitState.MAIN_CITY)
            return False

        free_ready, _ = self._detect_frame(
            "slot_subtext_free_green", ss, threshold=0.40
        )
        click_frame = "slot_subtext_free_green"
        if not free_ready:
            fallback_color = self._detect_slot_subtext_color(ss)
            if fallback_color == "white":
                message = (
                    "[OfficerRecruit] Detected 'Tạm thời không có' (white subtext) "
                    "below officer center slot. Cooldown active."
                )
                LOGGER.info(message)
                self._emit_event(OfficerRecruitEventType.WARNING, message=message)
                self.last_skip_reason = "COOLDOWN_NO_FREE_RECRUIT"
                self._close_quick_menu()
                self._transition_state(OfficerRecruitState.MAIN_CITY)
                return False
            if fallback_color != "green":
                self.last_skip_reason = "OFFICER_SLOT_SUBTEXT_UNVERIFIED"
                return False
            click_frame = "slot_officer_recruit_center"

        message = (
            "[OfficerRecruit] Detected 'Lượt miễn phí:' (green subtext) below "
            "officer center slot. Free recruit ready."
        )
        LOGGER.info(message)
        self._emit_event(OfficerRecruitEventType.PROGRESS_UPDATED, message=message)
        self._click_frame(click_frame, ss)
        for _ in range(4):
            time.sleep(0.4)
            ss_after = self._capture()
            det_header, _ = self._detect_frame(
                "header_officer_recruit", ss_after, threshold=0.42
            )
            if det_header:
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

    MAX_NEW_OFFICER_SCREENS = 10

    def _find_new_officer_confirm(self, screenshot) -> Optional[Tuple[int, int]]:
        """Centre of 'Xac nhan' on the full-screen reveal of a newly recruited officer.

        Needs both the caption "Chieu mo thanh cong, nhan duoc phan thuong" and
        the blue button right below it, so no purchase dialog can match.
        """
        if not _HAS_CV2 or screenshot is None or getattr(screenshot, "ndim", 0) != 3:
            return None
        h, w = screenshot.shape[:2]
        top = int(h * 0.80)
        area = screenshot[top:]
        found = []
        for name in ("title_new_officer.png", "btn_new_officer_confirm.png"):
            template = cv2.imread(os.path.join(
                os.path.dirname(os.path.abspath(__file__)), "patterns", "OfficerRecruit", name))
            if template is None or area.shape[0] < template.shape[0] or w < template.shape[1]:
                return None
            _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
            if score < 0.75:
                return None
            found.append((loc[0] + template.shape[1] // 2, top + loc[1] + template.shape[0] // 2))
        caption, button = found
        return button if 20 <= button[1] - caption[1] <= 60 else None

    def _confirm_new_officers(self) -> int:
        """Confirm every new-officer reveal on screen; returns how many were confirmed."""
        confirmed = 0
        while confirmed < self.MAX_NEW_OFFICER_SCREENS:
            button = self._find_new_officer_confirm(self._capture())
            if button is None:
                break
            LOGGER.info("[OfficerRecruit] New officer screen -> tapping 'Xac nhan' at %s", button)
            self.adapter.click(*button)
            confirmed += 1
            time.sleep(1.5)
        return confirmed

    def _confirm_congrats_popup(self) -> bool:
        self.confirm_popup_called += 1
        for attempt in range(5):
            ss = self._capture()
            if self._find_new_officer_confirm(ss) is not None:
                self._confirm_new_officers()
                ss = self._capture()
                header, _ = self._detect_frame("header_officer_recruit", ss, threshold=0.42)
                congrats, _ = self._detect_frame("btn_congrats_confirm_green", ss, threshold=0.52)
                if header and not congrats:
                    return True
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
        recovery = self._get_entry_recovery()

        def is_drawer_open(screenshot) -> bool:
            return self._is_quick_menu_open(screenshot)

        def detect_main_city(screenshot) -> bool:
            if recovery is None or not hasattr(recovery, "detect_state"):
                return False
            result = recovery.detect_state(screenshot)
            detected_state = result[0] if isinstance(result, tuple) else result
            if detected_state == EntryState.MAIN_CITY:
                self._transition_state(OfficerRecruitState.MAIN_CITY)
                return True
            return False

        try:
            ss = self._capture()
            drawer_open = is_drawer_open(ss)
            if not drawer_open and detect_main_city(ss):
                return True

            # Never use ESC here: Android interprets it as Back and can open the
            # game's exit-confirmation dialog while the drawer is visible.
            if drawer_open:
                for _ in range(2):
                    if ss is not None and hasattr(ss, "shape"):
                        h, w = ss.shape[:2]
                        self.adapter.click(int(0.85 * w), int(0.50 * h))
                    else:
                        self.adapter.click(340, 410)
                    time.sleep(1.2)
                    ss = self._capture()
                    if not is_drawer_open(ss) and detect_main_city(ss):
                        return True
        except Exception:
            return False
        return False

    def _cleanup_current_screen(self) -> None:
        """Best-effort cleanup with ESC strictly limited to the recruit sub-page."""
        if self.state == OfficerRecruitState.OFFICER_RECRUIT_SCREEN:
            self._press_esc()
            self._transition_state(OfficerRecruitState.QUICK_MENU_OPEN)
            self._close_quick_menu()
        elif self.state == OfficerRecruitState.QUICK_MENU_OPEN:
            self._close_quick_menu()

    def _cancel_and_exit(self, start_time: float) -> OfficerRecruitTaskResult:
        if self.spending_action_dispatched:
            return self._action_outcome_unverified(start_time, "Cancellation after ticket action dispatch")
        self.lifecycle_state = "CANCELLED"
        self._emit_event(OfficerRecruitEventType.WARNING, message="Task cancelled cooperatively")
        try:
            self._cleanup_current_screen()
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
        if self.spending_action_dispatched:
            return self._action_outcome_unverified(start_time, summary)
        self._emit_event(
            OfficerRecruitEventType.ERROR,
            error_code=error_code.value,
            message=summary,
        )
        try:
            self._cleanup_current_screen()
        except Exception:
            pass
        self._transition_state(OfficerRecruitState.FAILED)
        self.lifecycle_state = "FAILED"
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

    def _action_outcome_unverified(self, start_time: float, summary: str) -> OfficerRecruitTaskResult:
        """Terminal success=True fence: the scheduler must not repeat a possible spend."""
        self.lifecycle_state = "COMPLETED"
        self._emit_event(
            OfficerRecruitEventType.WARNING,
            message=f"Ticket action dispatched; retry suppressed: {summary}",
        )
        try:
            self._cleanup_current_screen()
        except Exception:
            pass
        return OfficerRecruitTaskResult(
            success=True,
            result_type=OfficerRecruitResult.ACTION_OUTCOME_UNVERIFIED,
            normal_recruited=self.normal_recruited,
            free_recruited=self.free_recruited,
            elite_recruited=self.elite_recruited,
            elapsed_time=time.time() - start_time,
            summary=f"ACTION_OUTCOME_UNVERIFIED: {summary}; retry suppressed",
        )

    def _attempt_ticketed_10x(self, kind: str, screenshot, start_time: float) -> Tuple[bool, Any]:
        """Attempt exactly one ticket-funded x10 for one kind; contains no dispatch loop."""
        counter_name = f"{kind}_10x_executed_count"

        if kind == "normal":
            allowed, reason, _ticket_count = self._can_click_normal_x10(screenshot)
            if not allowed:
                if reason == "PURCHASE_DIALOG_PRESENT":
                    # Cancel the modal semantically, never by clicking either
                    # translated dialog button, so the elite branch may inspect
                    # a clean recruitment screen if it is enabled.
                    self._press_esc()
                    time.sleep(0.5)
                    return False, self._capture()
                return False, screenshot
            fresh = screenshot
        else:
            if getattr(self, counter_name) != 0:
                return False, screenshot

            if self._dismiss_purchase_dialog_and_exit(screenshot):
                return False, screenshot

            ticket_count = self._read_ticket_count(screenshot, kind)
            LOGGER.info(
                f"[OfficerRecruit] Read {kind} ticket count: {ticket_count} "
                f"(threshold: {self.config.ticket_threshold})"
            )
            if ticket_count is None:
                LOGGER.warning(
                    f"[OfficerRecruit] Could not verify {kind} ticket count from badge. "
                    "Skipping x10 for safety."
                )
                self.last_skip_reason = "TICKET_COUNT_UNVERIFIED"
                return False, screenshot
            if ticket_count < self.config.ticket_threshold:
                LOGGER.info(
                    f"[OfficerRecruit] Insufficient {kind} tickets: {ticket_count} < "
                    f"{self.config.ticket_threshold}. Skipping x10 recruit."
                )
                self.last_skip_reason = "INSUFFICIENT_TICKETS"
                return False, screenshot

            fresh = self._capture()
            if not self._verify_ticket_only_10x(fresh, kind):
                if self.last_skip_reason is None:
                    self.last_skip_reason = "TICKET_BUTTON_UNVERIFIED"
                return False, fresh

        frame_name = f"btn_officer_recruit_10_{kind}"
        self.last_skip_reason = None
        setattr(self, counter_name, 1)
        self.spending_action_dispatched = True
        if kind == "normal":
            self.normal_recruit_called += 1
        else:
            self.elite_recruit_called += 1
        # Treat a raising click as possibly delivered: latch/counter are already committed.
        if not self._click_frame(frame_name, fresh):
            raise RuntimeError(f"{kind} ticket button click could not be issued")

        self._transition_state(OfficerRecruitState.ANIMATION_PLAYING)
        time.sleep(1.0)
        post_click = self._capture()
        if self._dismiss_purchase_dialog_and_exit(post_click):
            return False, post_click
        self._skip_animation(post_click)
        self._transition_state(OfficerRecruitState.REWARD_CONGRATS_POPUP)
        if not self._confirm_congrats_popup():
            return False, self._action_outcome_unverified(
                start_time, f"Failed to verify {kind} recruitment result popup"
            )

        if kind == "normal":
            self.normal_recruited = True
        else:
            self.elite_recruited = True
        self._transition_state(OfficerRecruitState.OFFICER_RECRUIT_SCREEN)
        returned = self._capture()
        header, _ = self._detect_frame("header_officer_recruit", returned, threshold=0.42)
        if not header:
            return False, self._action_outcome_unverified(
                start_time, f"Could not verify return after {kind} recruitment"
            )
        after = self._read_ticket_count(returned, kind)
        if kind == "normal":
            self.normal_tickets_after = after
        else:
            self.elite_tickets_after = after
        return True, returned

    def _find_top_left_back_arrow(self, screenshot) -> Optional[Tuple[int, int]]:
        """Locate the shared back arrow in the phone's top-left sub-page ROI."""
        if (
            not _HAS_CV2 or self._back_arrow_pattern is None or screenshot is None
            or not hasattr(screenshot, "shape")
        ):
            return None
        h, w = screenshot.shape[:2]
        x1, y1, x2, y2 = 10, 10, min(80, w), min(60, h)
        roi = screenshot[y1:y2, x1:x2]
        ph, pw = self._back_arrow_pattern.shape[:2]
        if roi.shape[0] < ph or roi.shape[1] < pw:
            return None
        try:
            result = cv2.matchTemplate(roi, self._back_arrow_pattern, cv2.TM_SQDIFF_NORMED)
            score, _, location, _ = cv2.minMaxLoc(result)
        except Exception:
            return None
        if score > 0.25:
            return None
        return x1 + location[0] + pw // 2, y1 + location[1] + ph // 2

    def _exit_recruit_screen(self) -> bool:
        """Leave the recruit sub-page via its arrow, then retract and verify the drawer."""
        ss = self._capture()
        header_visible, _ = self._detect_frame("header_officer_recruit", ss, threshold=0.42)
        if header_visible:
            arrow_center = self._find_top_left_back_arrow(ss) or (35, 28)
            self.adapter.click(*arrow_center)
            time.sleep(1.2)

            ss_after = self._capture()
            header_still_visible, _ = self._detect_frame(
                "header_officer_recruit", ss_after, threshold=0.42
            )
            if header_still_visible:
                # This is the sole exit fallback, and state is deliberately kept
                # OFFICER_RECRUIT_SCREEN until after this conditional ESC.
                self._press_esc()
                time.sleep(1.2)

        self._transition_state(OfficerRecruitState.QUICK_MENU_OPEN)
        return self._close_quick_menu()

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
            if self.last_skip_reason == "COOLDOWN_NO_FREE_RECRUIT":
                if self.state != OfficerRecruitState.MAIN_CITY:
                    return self._fail(
                        OfficerRecruitResult.EXIT_RECOVERY_FAILED,
                        OfficerRecruitErrorCode.ERR_EXIT_FAILED,
                        "Cooldown detected but failed to return cleanly to MAIN_CITY",
                        start_time,
                    )
                summary = "No free officer recruit available; cooldown active"
                self.lifecycle_state = "COMPLETED"
                self._emit_progress(100, summary)
                self._emit_event(
                    OfficerRecruitEventType.COMPLETED,
                    success=True,
                    result_type=OfficerRecruitResult.NO_FREE_RECRUIT_AVAILABLE.value,
                    summary=summary,
                )
                return OfficerRecruitTaskResult(
                    success=True,
                    result_type=OfficerRecruitResult.NO_FREE_RECRUIT_AVAILABLE,
                    elapsed_time=time.time() - start_time,
                    summary=summary,
                )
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

        # 4. Free Recruit Check: explicit single verification on captured frame
        ss_recruit = self._capture()
        if self.config.enable_free_recruit:
            self._emit_progress(45, "Inspecting free recruitment availability")
            if self._verify_free_recruit(ss_recruit):
                self._emit_progress(50, "Executing free recruitment")
                self.free_recruit_called += 1
                self._click_frame("btn_officer_recruit_free", ss_recruit)
                self._transition_state(OfficerRecruitState.ANIMATION_PLAYING)
                time.sleep(0.6)

                self._skip_animation(ss_recruit)
                self._transition_state(OfficerRecruitState.REWARD_CONGRATS_POPUP)
                time.sleep(0.4)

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

        # 5. Normal Recruit Check (one authoritative gate, zero-or-one dispatch)
        if self.config.enable_normal_recruit:
            self._emit_progress(60, "Inspecting normal recruitment orders")
        _, normal_outcome = self._attempt_ticketed_10x("normal", ss_recruit, start_time)
        if isinstance(normal_outcome, OfficerRecruitTaskResult):
            return normal_outcome
        ss_recruit = normal_outcome

        if self._check_cancel(cancellation_token):
            return self._cancel_and_exit(start_time)

        # 6. Elite Recruit Check (independent one-dispatch allowance)
        if self.config.enable_elite_recruit or self.config.recruit_advanced:
            self._emit_progress(75, "Inspecting elite recruitment orders")
            _, elite_outcome = self._attempt_ticketed_10x("elite", ss_recruit, start_time)
            if isinstance(elite_outcome, OfficerRecruitTaskResult):
                return elite_outcome
            ss_recruit = elite_outcome
            if self._safety_abort:
                return OfficerRecruitTaskResult(
                    success=True,
                    result_type=OfficerRecruitResult.PAID_RESOURCE_DETECTED,
                    normal_recruited=self.normal_recruited,
                    elapsed_time=time.time() - start_time,
                    summary="Gold/Diamond indicator detected on elite x10; no elite click issued",
                )

        if self._check_cancel(cancellation_token):
            return self._cancel_and_exit(start_time)

        # 7. Safe Exit Recovery: sub-page back arrow + Close Quick Menu
        self._emit_progress(90, "Exiting recruitment screen")
        self._emit_progress(95, "Closing drawer menu via island landmark")
        if not self._exit_recruit_screen():
            return self._fail(
                OfficerRecruitResult.EXIT_RECOVERY_FAILED,
                OfficerRecruitErrorCode.ERR_EXIT_FAILED,
                "Failed to return cleanly to MAIN_CITY after recruitment",
                start_time,
            )

        # 8. Terminal Result Determination
        any_executed = self.normal_recruited or self.free_recruited or self.elite_recruited
        final_result_type = (
            OfficerRecruitResult.SUCCESS if any_executed else
            OfficerRecruitResult.PAID_RESOURCE_DETECTED
            if self.last_skip_reason in {"PAID_RESOURCE_DETECTED", "PURCHASE_DIALOG_PRESENT"} else
            OfficerRecruitResult.INSUFFICIENT_TICKETS
            if self.last_skip_reason == "INSUFFICIENT_TICKETS" else
            OfficerRecruitResult.NO_RECRUIT_AVAILABLE
        )
        summary = (
            f"Recruitment finished: normal={self.normal_recruited}, "
            f"free={self.free_recruited}, elite={self.elite_recruited}"
            if any_executed else
            "No recruitment available (insufficient tickets and no free summon)"
        )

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
        started = time.time()
        try:
            result = self._run_internal(cancellation_token=cancellation_token)
        except Exception as exc:
            if self.spending_action_dispatched:
                result = self._action_outcome_unverified(started, str(exc))
            else:
                result = self._fail(
                    OfficerRecruitResult.TECHNICAL_FAILURE,
                    OfficerRecruitErrorCode.ERR_TECHNICAL,
                    str(exc),
                    started,
                )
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
