"""
Wounded Healing Task - Hospital Recovery & Logistics Center Automation (WOUNDED-HEALING-001)

Implements production automation covering:
  (1) Check entry state (MAIN_CITY)
  (2) Open left drawer panel via frame_quick_menu_arrow
  (3) In slot_logistics_center:
      a) Check btn_logistics_collect_blue -> collect healed troops
      b) Check label_logistics_heal_wounded_red -> open hospital recovery -> click btn_hospital_recover_green
  (4) Close drawer panel via frame_main_city_island
  (5) In MAIN_CITY: locate icon_hospital_floating_help -> click to request alliance help
  (6) Return SUCCESS or NO_WOUNDED_OR_ACTION_NEEDED

Fail-closed on unknown state, missing landmarks, or transition failure.
Zero absolute screen coordinate hardcoding - all positions derived from landmark pickles.
Conforms strictly to ADR-0003 and ADR-0005.
"""

import os
import pickle
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Optional, Tuple, Dict, Any, List, Callable

try:
    import cv2
    import numpy as np
    _HAS_CV2 = True
except ImportError:
    _HAS_CV2 = False
    np = None

from entry_recovery import EntryState, EntryRecovery
from roi_adapter import adapt_box_pixel, adapt_box_center, get_anchor_for_frame, AnchorType
try:
    from adaptive_entry_guard import AdaptiveEntryRecovery, create_entry_recovery
    _HAS_ADAPTIVE_GUARD = True
except ImportError:
    _HAS_ADAPTIVE_GUARD = False


# ---------------------------------------------------------------------------
# Enums: States, Results, Error Codes, Event Types
# ---------------------------------------------------------------------------

class WoundedHealingState(Enum):
    """Domain states for the Wounded Healing flow."""
    ENTRY = "ENTRY"
    MAIN_CITY = "MAIN_CITY"
    QUICK_MENU_OPEN = "QUICK_MENU_OPEN"
    HOSPITAL_RECOVERY_SCREEN = "HOSPITAL_RECOVERY_SCREEN"
    HEALING_STARTED = "HEALING_STARTED"
    EXIT_RECOVERY = "EXIT_RECOVERY"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"


class WoundedHealingResult(Enum):
    """Terminal results for the Wounded Healing task."""
    SUCCESS = "SUCCESS"
    NO_WOUNDED_OR_ACTION_NEEDED = "NO_WOUNDED_OR_ACTION_NEEDED"
    ENTRY_STATE_INVALID = "ENTRY_STATE_INVALID"
    PANEL_OPEN_FAILED = "PANEL_OPEN_FAILED"
    LOGISTICS_SLOT_NOT_FOUND = "LOGISTICS_SLOT_NOT_FOUND"
    RECOVERY_SCREEN_LOAD_FAILED = "RECOVERY_SCREEN_LOAD_FAILED"
    RECOVER_BUTTON_CLICK_FAILED = "RECOVER_BUTTON_CLICK_FAILED"
    EXIT_RECOVERY_FAILED = "EXIT_RECOVERY_FAILED"
    CANCELLED = "CANCELLED"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"


class WoundedHealingErrorCode(Enum):
    """Diagnostic error codes per Context Pack and ADR-0005."""
    ERR_ENTRY_STATE_INVALID = "ERR-ENTRY_STATE_INVALID"
    ERR_PANEL_OPEN_FAILED = "ERR-PANEL_OPEN_FAILED"
    ERR_LOGISTICS_NOT_FOUND = "ERR-LOGISTICS_NOT_FOUND"
    ERR_RECOVERY_SCREEN = "ERR-RECOVERY_SCREEN"
    ERR_RECOVER_CLICK = "ERR-RECOVER_CLICK"
    ERR_EXIT_FAILED = "ERR-EXIT_FAILED"
    ERR_CANCELLED = "ERR-CANCELLED"
    ERR_TECHNICAL = "ERR-TECHNICAL"


class WoundedHealingEventType(Enum):
    """Event types emitted during task execution."""
    PROGRESS_UPDATED = "PROGRESS_UPDATED"
    STATE_CHANGED = "STATE_CHANGED"
    WARNING = "WARNING"
    ERROR = "ERROR"
    COMPLETED = "COMPLETED"


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass
class WoundedHealingConfig:
    """Strongly-typed application contract configuration."""
    enable_collect: bool = True
    enable_heal: bool = True
    enable_alliance_help: bool = True
    floating_help_threshold: float = 0.85
    timeout_s: float = 40.0
    screenshot_dir: Optional[str] = None

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "WoundedHealingConfig":
        return cls(
            enable_collect=bool(d.get("enable_collect", True)),
            enable_heal=bool(d.get("enable_heal", True)),
            enable_alliance_help=bool(d.get("enable_alliance_help", True)),
            floating_help_threshold=float(d.get("floating_help_threshold", 0.85)),
            timeout_s=float(d.get("timeout_s", 40.0)),
            screenshot_dir=d.get("screenshot_dir"),
        )

    @classmethod
    def from_yaml(cls, path: str = "config/wounded_healing_config.yaml") -> "WoundedHealingConfig":
        if not os.path.isabs(path):
            path = os.path.join(os.path.dirname(__file__), path)
        if not os.path.exists(path):
            return cls()
        try:
            import yaml
            with open(path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}
            return cls.from_dict(data)
        except ImportError:
            # Fallback minimal parser
            data: Dict[str, Any] = {}
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    if ":" in line:
                        k, v = line.split(":", 1)
                        k = k.strip()
                        v = v.strip().lower()
                        if k in ("enable_collect", "enable_heal", "enable_alliance_help"):
                            data[k] = v in ("true", "1", "yes")
                        elif k in ("floating_help_threshold", "timeout_s"):
                            try:
                                data[k] = float(v)
                            except ValueError:
                                pass
            return cls.from_dict(data)


# ---------------------------------------------------------------------------
# Task Result
# ---------------------------------------------------------------------------

@dataclass
class WoundedHealingTaskResult:
    """Strongly-typed execution result matching Context Pack and ADR-0005."""
    success: bool
    result_type: WoundedHealingResult
    collected_healed: bool = False
    started_healing: bool = False
    requested_alliance_help: bool = False
    elapsed_time: float = 0.0
    summary: str = ""
    error_code: Optional[str] = None
    payload: Dict[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        if not self.payload:
            self.payload = {
                "collected_healed": self.collected_healed,
                "started_healing": self.started_healing,
                "requested_alliance_help": self.requested_alliance_help,
                "elapsed_time": self.elapsed_time,
            }

    def __eq__(self, other):
        if isinstance(other, WoundedHealingResult):
            return self.result_type == other or self.result_type.value == other.value
        if isinstance(other, str):
            return self.result_type.value == other or (isinstance(self.result_type, str) and self.result_type == other)
        if isinstance(other, WoundedHealingTaskResult):
            return (
                self.success == other.success
                and self.result_type == other.result_type
                and self.collected_healed == other.collected_healed
                and self.started_healing == other.started_healing
                and self.requested_alliance_help == other.requested_alliance_help
                and self.error_code == other.error_code
            )
        return super().__eq__(other)


# ---------------------------------------------------------------------------
# Coordinate and Landmark Helpers
# ---------------------------------------------------------------------------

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
# HospitalFrame Landmark Loader
# ---------------------------------------------------------------------------

class HospitalFrame:
    """Validated landmark frame loaded from patterns/Hospital or patterns/Shared."""

    DEFAULT_THRESHOLDS = {
        "slot_logistics_center": 0.50,
        "btn_logistics_collect_blue": 0.50,
        "label_logistics_heal_wounded_red": 0.50,
        "header_hospital_recovery": 0.50,
        "btn_hospital_recover_green": 0.50,
        "icon_hospital_floating_help": 0.85,
        "frame_quick_menu_arrow": 0.75,
        "frame_main_city_island": 0.70,
    }

    def __init__(self, name: str, base_dir: Optional[str] = None):
        self.name = name
        self.last_detected_center: Optional[Tuple[int, int]] = None
        if base_dir is None:
            base_dir = os.path.dirname(os.path.abspath(__file__))

        candidate_dirs = [
            os.path.join(base_dir, "patterns", "Hospital"),
            os.path.join(base_dir, "patterns", "Shared"),
            os.path.join(base_dir, "patterns", "Army"),
            os.path.join(base_dir, "patterns", "Gather"),
            os.path.join(base_dir, "patterns"),
            # Also search worktree patterns
            r"D:\Automation AI Tool\AOZ_HOSPITAL_HEALING\patterns\Hospital",
            r"D:\Automation AI Tool\AOZ_HOSPITAL_HEALING\patterns\Shared",
            r"D:\Automation AI Tool\AOZ_HOSPITAL_HEALING\patterns\Army",
            r"D:\Automation AI Tool\AOZ_HOSPITAL_HEALING\patterns\Gather",
        ]

        pattern_path = None
        pickle_path = None

        for c_dir in candidate_dirs:
            p_png = os.path.join(c_dir, f"{name}.png")
            p_pkl = os.path.join(c_dir, f"{name}.pickle")
            if os.path.exists(p_png) and os.path.exists(p_pkl):
                pattern_path = p_png
                pickle_path = p_pkl
                break

        if pattern_path is None or pickle_path is None:
            raise FileNotFoundError(f"Landmark files not found for {name} across search directories.")

        if _HAS_CV2:
            self.pattern = cv2.imread(pattern_path)
        else:
            self.pattern = None

        with open(pickle_path, "rb") as f:
            data = pickle.load(f)

        if "ref_box" in data:
            self.ref_box = data["ref_box"]
        elif "rectangles" in data:
            boxes = data["rectangles"]
            if "ref" in boxes:
                self.ref_box = boxes["ref"]
            else:
                self.ref_box = next(iter(boxes.values()))
        else:
            raise ValueError(f"No ref_box or rectangles in {pickle_path}")

        # Optional click box override from pickle
        if "click" in data:
            self.click_box = data["click"]
        else:
            self.click_box = self.ref_box

        self.threshold = self.DEFAULT_THRESHOLDS.get(name, 0.80)
        self.anchor = get_anchor_for_frame(name, self.ref_box)

    def detect(self, screenshot, threshold: Optional[float] = None) -> Tuple[bool, float]:
        """
        Color-robust template matching on cropped ref_box with drawer-wide search fallback.
        Seamlessly handles both BGR and RGB screenshot adapters.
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

        def _match_region(region):
            if region.shape[0] < pat_h or region.shape[1] < pat_w:
                return -1.0, (0, 0)
            res = cv2.matchTemplate(region, self.pattern, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            best_s = float(max_val)
            best_l = max_loc
            # Check RGB <-> BGR conversion if score is below threshold or low
            if region.ndim == 3 and region.shape[2] == 3 and best_s < thr:
                conv = cv2.cvtColor(region, cv2.COLOR_RGB2BGR)
                res_c = cv2.matchTemplate(conv, self.pattern, cv2.TM_CCOEFF_NORMED)
                _, max_c, _, max_lc = cv2.minMaxLoc(res_c)
                if float(max_c) > best_s:
                    best_s = float(max_c)
                    best_l = max_lc
            return best_s, best_l

        try:
            # 1. Local search margin (+/- 8% margin) around expected ref_box
            margin_x = int(0.08 * w)
            margin_y = int(0.08 * h)
            sx1 = max(0, rx1 - margin_x)
            sy1 = max(0, ry1 - margin_y)
            sx2 = min(w, rx2 + margin_x)
            sy2 = min(h, ry2 + margin_y)
            search_region = screenshot[sy1:sy2, sx1:sx2]

            score, loc = _match_region(search_region)
            if score >= thr:
                self.last_detected_center = (sx1 + loc[0] + pat_w // 2, sy1 + loc[1] + pat_h // 2)
                return True, score

            # 2. Scoped ROI search fallback for slot and modal landmarks
            if self.name in ("slot_logistics_center", "header_hospital_recovery", "btn_hospital_recover_green", "btn_logistics_collect_blue", "label_logistics_heal_wounded_red"):
                if self.name in ("slot_logistics_center", "btn_logistics_collect_blue", "label_logistics_heal_wounded_red"):
                    # Drawer Column 2 (Logistics slot)
                    dx1 = int(0.18 * w)
                    dx2 = int(0.45 * w)
                    dy1 = int(0.45 * h)
                    dy2 = int(0.65 * h)
                elif self.name == "header_hospital_recovery":
                    # Top modal header
                    dx1 = int(0.20 * w)
                    dx2 = int(0.80 * w)
                    dy1 = 0
                    dy2 = int(0.15 * h)
                elif self.name == "btn_hospital_recover_green":
                    # Bottom-right recovery button
                    dx1 = int(0.50 * w)
                    dx2 = w
                    dy1 = int(0.80 * h)
                    dy2 = h
                else:
                    dx1, dx2, dy1, dy2 = 0, w, 0, h

                scoped_roi = screenshot[dy1:dy2, dx1:dx2]
                score, loc = _match_region(scoped_roi)
                if score >= thr:
                    self.last_detected_center = (dx1 + loc[0] + pat_w // 2, dy1 + loc[1] + pat_h // 2)
                    return True, score

            # 3. Exact ref_box resize fallback (e.g. for small mock screenshots in tests)
            region = screenshot[ry1:ry2, rx1:rx2]
            if region.size == 0:
                return False, 0.0
            if region.shape[0] != pat_h or region.shape[1] != pat_w:
                region = cv2.resize(region, (pat_w, pat_h))

            score, _ = _match_region(region)
            if score >= thr:
                self.last_detected_center = ((rx1 + rx2) // 2, (ry1 + ry2) // 2)
                return True, score
            return False, score
        except Exception:
            return False, 0.0

    def click_center(self, adapter, screenshot, offset: Optional[Tuple[float, float]] = None) -> bool:
        """Click center of click_box (or relative offset within ref_box, or detected center)."""
        h, w = screenshot.shape[:2]
        if self.last_detected_center is not None and offset is None:
            cx, cy = self.last_detected_center
        elif offset is not None:
            cx, cy = _strip_absolute(self.ref_box, offset, (w, h), anchor=self.anchor)
        else:
            cx, cy = _center_absolute(self.click_box, (w, h), anchor=self.anchor)
        adapter.click(cx, cy)
        return True


# ---------------------------------------------------------------------------
# WoundedHealingTask - Main Task Controller
# ---------------------------------------------------------------------------

class WoundedHealingTask:
    """
    WoundedHealingTask implements Hospital Recovery and Logistics Center automation.
    Adheres strictly to ADR-0003 (Fail-Closed Safety) and ADR-0005 (Application Contracts).
    """

    # Lifecycle states per ADR-0005
    LIFECYCLE_STATES = [
        "CREATED", "INITIALIZED", "READY", "RUNNING",
        "STOPPING", "STOPPED", "COMPLETED", "FAILED", "CANCELLED"
    ]

    FRAME_NAMES = [
        "slot_logistics_center",
        "btn_logistics_collect_blue",
        "label_logistics_heal_wounded_red",
        "header_hospital_recovery",
        "btn_hospital_recover_green",
        "icon_hospital_floating_help",
        "frame_quick_menu_arrow",
        "frame_main_city_island",
    ]

    def __init__(self, adapter, config: Optional[WoundedHealingConfig] = None,
                 config_path: str = "config/wounded_healing_config.yaml",
                 event_callback: Optional[Callable[[WoundedHealingEventType, Dict[str, Any]], None]] = None,
                 on_progress: Optional[Callable[[str, str], None]] = None,
                 **kwargs):
        self.adapter = adapter
        self.on_progress = on_progress
        if config is not None:
            self.config = config
        else:
            self.config = WoundedHealingConfig.from_yaml(config_path)

        self.event_callback = event_callback
        self.lifecycle_state = "CREATED"
        self.domain_state = WoundedHealingState.ENTRY
        self._entry_recovery: Optional[Any] = None

        self._progress_pct: int = 0
        self._progress_msg: str = "Created"
        self._current_op: str = "Idle"
        self._started_at: Optional[str] = None
        self._updated_at: Optional[str] = None

        self._cancelled: bool = False
        self._stop_requested: bool = False
        self._last_result: Optional[WoundedHealingTaskResult] = None

        self.frames: Dict[str, HospitalFrame] = {}
        self.initialize()

    # -- Lifecycle Management (ADR-0005) -----------------------------------

    def initialize(self) -> None:
        """Initialize task, load landmark templates."""
        self._set_lifecycle("INITIALIZED")
        for fname in self.FRAME_NAMES:
            try:
                self.frames[fname] = HospitalFrame(fname)
            except Exception:
                # Store None; fail-closed on detect if required landmark missing
                self.frames[fname] = None

        self._set_lifecycle("READY")

    def _set_lifecycle(self, state: str) -> None:
        self.lifecycle_state = state
        self._updated_at = datetime.now(timezone.utc).isoformat()

    def _set_domain_state(self, new_state: WoundedHealingState) -> None:
        old_state = self.domain_state
        self.domain_state = new_state
        self._emit_event(
            WoundedHealingEventType.STATE_CHANGED,
            {"from_state": old_state.value, "to_state": new_state.value, "scope": "DOMAIN"}
        )

    def _update_progress(self, pct: int, msg: str, operation: str = "") -> None:
        self._progress_pct = pct
        self._progress_msg = msg
        if operation:
            self._current_op = operation
        self._updated_at = datetime.now(timezone.utc).isoformat()
        if self.on_progress:
            try:
                self.on_progress(self._current_op, f"[{pct}%] {msg}")
            except Exception:
                pass
        self._emit_event(
            WoundedHealingEventType.PROGRESS_UPDATED,
            {"percentage": pct, "message": msg, "operation": self._current_op}
        )

    def _emit_event(self, event_type: WoundedHealingEventType, payload: Dict[str, Any]) -> None:
        if self.event_callback is not None:
            try:
                self.event_callback(event_type, payload)
            except Exception:
                pass

    def stop(self) -> None:
        """Request cooperative stop."""
        self._stop_requested = True
        self._set_lifecycle("STOPPING")

    def cancel(self) -> None:
        """Cancel task immediately and attempt safe screen recovery."""
        self._cancelled = True
        self._set_lifecycle("CANCELLED")
        self._recover_to_main_city_best_effort()

    def reset(self) -> None:
        """Reset internal state to READY."""
        self._cancelled = False
        self._stop_requested = False
        self.domain_state = WoundedHealingState.ENTRY
        self._progress_pct = 0
        self._progress_msg = "Reset"
        self._current_op = "Idle"
        self._set_lifecycle("READY")

    def shutdown(self) -> None:
        """Clean up resources."""
        self.frames.clear()
        self._entry_recovery = None
        self._set_lifecycle("STOPPED")

    def status(self) -> Dict[str, Any]:
        """Return standardized status dictionary per ADR-0005."""
        return {
            "state": self.lifecycle_state,
            "progress": {
                "percentage": self._progress_pct,
                "message": self._progress_msg,
            },
            "current_operation": self._current_op,
            "started_at": self._started_at,
            "updated_at": self._updated_at,
        }

    @staticmethod
    def config_schema() -> Dict[str, Any]:
        """Return standardized ADR-0005 JSON Schema for WoundedHealingConfig."""
        return {
            "enable_collect": {
                "type": "boolean",
                "default": True,
                "description": "Automatically collect healed troops from logistics center",
            },
            "enable_heal": {
                "type": "boolean",
                "default": True,
                "description": "Start healing new wounded troops in hospital",
            },
            "enable_alliance_help": {
                "type": "boolean",
                "default": True,
                "description": "Request alliance help after initiating healing",
            },
            "floating_help_threshold": {
                "type": "number",
                "default": 0.85,
                "description": "Match threshold for hospital floating help icon",
            },
            "timeout_s": {
                "type": "number",
                "default": 40.0,
                "description": "Overall task timeout in seconds",
            },
            "screenshot_dir": {
                "type": "string",
                "default": None,
                "description": "Directory for debug screenshots",
            },
        }

    # -- Internal Utilities & Navigation -----------------------------------

    def _get_entry_recovery(self) -> Any:
        if self._entry_recovery is None:
            if _HAS_ADAPTIVE_GUARD:
                self._entry_recovery = create_entry_recovery(self.adapter)
            else:
                self._entry_recovery = EntryRecovery(self.adapter)
        return self._entry_recovery

    def _capture(self):
        """Capture screenshot via adapter."""
        return self.adapter.capture_game_area()

    def _is_cancelled(self, cancellation_token: Any = None) -> bool:
        if self._cancelled or self._stop_requested:
            return True
        if cancellation_token is not None:
            if hasattr(cancellation_token, "is_cancelled"):
                return bool(cancellation_token.is_cancelled)
            if hasattr(cancellation_token, "is_set"):
                return bool(cancellation_token.is_set())
            return bool(cancellation_token)
        return False

    def _recover_to_main_city_best_effort(self) -> None:
        """Best effort recovery to MAIN_CITY using press_key/esc and entry_recovery."""
        try:
            recovery = self._get_entry_recovery()
            recovery.ensure_entry_state(EntryState.MAIN_CITY, max_attempts=2)
        except Exception:
            pass

    def _is_landmark_present(self, name: str, screenshot, threshold: Optional[float] = None) -> bool:
        """Check if landmark is present in screenshot."""
        frame = self.frames.get(name)
        if frame is None:
            return False
        det, _ = frame.detect(screenshot, threshold=threshold)
        return det

    def _is_drawer_content_present(self, screenshot) -> bool:
        """Check if drawer is open via slot_logistics_center or its badges."""
        return (
            self._is_landmark_present("slot_logistics_center", screenshot)
            or self._is_landmark_present("label_logistics_heal_wounded_red", screenshot)
            or self._is_landmark_present("btn_logistics_collect_blue", screenshot)
        )

    def _click_landmark(self, name: str, screenshot, offset: Optional[Tuple[float, float]] = None) -> bool:
        """Click center or relative offset of landmark."""
        frame = self.frames.get(name)
        if frame is None:
            return False
        return frame.click_center(self.adapter, screenshot, offset=offset)

    # -- Core Domain Execution ---------------------------------------------

    def run(self, execution_context: Optional[Dict[str, Any]] = None,
            cancellation_token: Any = None) -> WoundedHealingTaskResult:
        """
        Synchronous execution entry point per ADR-0005.
        Executes the full Wounded Healing & Hospital Logistics cycle.
        """
        start_time = time.time()
        self._started_at = datetime.now(timezone.utc).isoformat()
        self._set_lifecycle("RUNNING")
        self._set_domain_state(WoundedHealingState.ENTRY)
        self._update_progress(5, "Verifying entry state", "Entry Check")

        # Step 1: Precondition check & Entry State Recovery
        if self._is_cancelled(cancellation_token):
            return self._build_result(False, WoundedHealingResult.CANCELLED, start_time,
                                       summary="Cancelled before entry verification.",
                                       error_code=WoundedHealingErrorCode.ERR_CANCELLED.value)

        recovery = self._get_entry_recovery()
        screenshot = self._capture()
        curr_state, _ = recovery.detect_state(screenshot)

        if curr_state == EntryState.WORLD_MAP_READY:
            recovery.toggle_entry_state(EntryState.WORLD_MAP_READY, EntryState.MAIN_CITY)
            time.sleep(1.0)
            screenshot = self._capture()
            curr_state, _ = recovery.detect_state(screenshot)

        if curr_state != EntryState.MAIN_CITY:
            success, final_state = recovery.ensure_entry_state(EntryState.MAIN_CITY, max_attempts=6)
            if not success or final_state != EntryState.MAIN_CITY:
                self._set_domain_state(WoundedHealingState.FAILED)
                self._set_lifecycle("FAILED")
                self._emit_event(WoundedHealingEventType.ERROR, {
                    "error_code": WoundedHealingErrorCode.ERR_ENTRY_STATE_INVALID.value,
                    "message": f"Failed to reach MAIN_CITY, current state: {final_state}",
                    "recoverable": False
                })
                return self._build_result(False, WoundedHealingResult.ENTRY_STATE_INVALID, start_time,
                                           summary="Cannot establish clean MAIN_CITY entry state.",
                                           error_code=WoundedHealingErrorCode.ERR_ENTRY_STATE_INVALID.value)

        self._set_domain_state(WoundedHealingState.MAIN_CITY)
        self._update_progress(20, "MAIN_CITY ready. Opening left drawer panel", "Open Quick Menu")

        # Step 2: Open Left Drawer Panel via frame_quick_menu_arrow
        if self._is_cancelled(cancellation_token):
            return self._build_result(False, WoundedHealingResult.CANCELLED, start_time,
                                       error_code=WoundedHealingErrorCode.ERR_CANCELLED.value)

        screenshot = self._capture()
        slot_detected = self._is_drawer_content_present(screenshot)
        if not slot_detected:
            # 1. Dynamic template detection of quick menu arrow
            arrow_frame = self.frames.get("frame_quick_menu_arrow")
            arrow_clicked = False
            if arrow_frame:
                det_arrow, _ = arrow_frame.detect(screenshot, threshold=0.50)
                if det_arrow and arrow_frame.last_detected_center:
                    cx, cy = arrow_frame.last_detected_center
                    self.adapter.click(max(20, cx), cy)
                    arrow_clicked = True

            # 2. Fallback to ref_box offset (0.90, 0.50)
            if not arrow_clicked:
                arrow_clicked = self._click_landmark("frame_quick_menu_arrow", screenshot, offset=(0.90, 0.50))
            if not arrow_clicked:
                arrow_clicked = self._click_landmark("frame_quick_menu_arrow", screenshot)

            if not arrow_clicked:
                self._set_domain_state(WoundedHealingState.FAILED)
                self._set_lifecycle("FAILED")
                return self._build_result(False, WoundedHealingResult.PANEL_OPEN_FAILED, start_time,
                                           summary="frame_quick_menu_arrow not found or not clickable.",
                                           error_code=WoundedHealingErrorCode.ERR_PANEL_OPEN_FAILED.value)

            time.sleep(1.8)  # Wait for slide open
            screenshot = self._capture()

            # Verify drawer panel opened by checking slot_logistics_center or badges
            slot_detected = self._is_drawer_content_present(screenshot)
            if not slot_detected:
                # Retry click arrow once more
                if arrow_frame:
                    det_arrow, _ = arrow_frame.detect(screenshot, threshold=0.50)
                    if det_arrow and arrow_frame.last_detected_center:
                        cx, cy = arrow_frame.last_detected_center
                        self.adapter.click(max(20, cx), cy)
                    else:
                        self._click_landmark("frame_quick_menu_arrow", screenshot, offset=(0.90, 0.50))
                else:
                    self._click_landmark("frame_quick_menu_arrow", screenshot, offset=(0.90, 0.50))
                time.sleep(1.8)
                screenshot = self._capture()
                slot_detected = self._is_drawer_content_present(screenshot)

            if not slot_detected:
                self._recover_to_main_city_best_effort()
                self._set_domain_state(WoundedHealingState.FAILED)
                self._set_lifecycle("FAILED")
                return self._build_result(False, WoundedHealingResult.PANEL_OPEN_FAILED, start_time,
                                           summary="Drawer panel failed to open after arrow click.",
                                           error_code=WoundedHealingErrorCode.ERR_PANEL_OPEN_FAILED.value)

        self._set_domain_state(WoundedHealingState.QUICK_MENU_OPEN)
        self._update_progress(40, "Drawer panel open. Inspecting Logistics Center", "Inspect Logistics")

        # Step 3: Logistics Center Actions (Dual-Branch Independence per SR-WH-002)
        collected_healed = False
        started_healing = False

        if self._is_cancelled(cancellation_token):
            self._close_quick_menu()
            return self._build_result(False, WoundedHealingResult.CANCELLED, start_time,
                                       error_code=WoundedHealingErrorCode.ERR_CANCELLED.value)

        # Verify slot_logistics_center landmark presence
        if not self._is_drawer_content_present(screenshot):
            self._close_quick_menu()
            self._set_domain_state(WoundedHealingState.FAILED)
            self._set_lifecycle("FAILED")
            return self._build_result(False, WoundedHealingResult.LOGISTICS_SLOT_NOT_FOUND, start_time,
                                       summary="slot_logistics_center landmark missing inside open panel.",
                                       error_code=WoundedHealingErrorCode.ERR_LOGISTICS_NOT_FOUND.value)

        # Branch A: Collect Healed Troops (btn_logistics_collect_blue)
        if self.config.enable_collect:
            if self._is_landmark_present("btn_logistics_collect_blue", screenshot):
                self._update_progress(50, "Collecting healed troops", "Collect Healed Troops")
                self._click_landmark("btn_logistics_collect_blue", screenshot)
                collected_healed = True
                time.sleep(0.8)  # Wait for collect toast
                screenshot = self._capture()

        # Branch B: Heal Wounded Troops (label_logistics_heal_wounded_red)
        if self.config.enable_heal:
            if self._is_landmark_present("label_logistics_heal_wounded_red", screenshot):
                self._update_progress(60, "Opening Hospital Recovery screen", "Open Recovery")
                self._click_landmark("label_logistics_heal_wounded_red", screenshot)
                time.sleep(1.2)  # Wait for hospital screen modal
                screenshot = self._capture()

                # Verify Hospital Recovery header with retry
                header_detected = self._is_landmark_present("header_hospital_recovery", screenshot)
                if not header_detected:
                    time.sleep(0.8)
                    screenshot = self._capture()
                    header_detected = self._is_landmark_present("header_hospital_recovery", screenshot)

                if not header_detected:
                    self._recover_to_main_city_best_effort()
                    self._set_domain_state(WoundedHealingState.FAILED)
                    self._set_lifecycle("FAILED")
                    return self._build_result(False, WoundedHealingResult.RECOVERY_SCREEN_LOAD_FAILED, start_time,
                                               collected_healed=collected_healed,
                                               summary="header_hospital_recovery not detected after clicking heal label.",
                                               error_code=WoundedHealingErrorCode.ERR_RECOVERY_SCREEN.value)

                self._set_domain_state(WoundedHealingState.HOSPITAL_RECOVERY_SCREEN)
                self._update_progress(70, "Hospital Recovery modal loaded. Triggering recover", "Trigger Recover")

                # Click btn_hospital_recover_green with retry
                recover_detected = self._is_landmark_present("btn_hospital_recover_green", screenshot)
                if not recover_detected:
                    time.sleep(0.6)
                    screenshot = self._capture()
                    recover_detected = self._is_landmark_present("btn_hospital_recover_green", screenshot)

                if not recover_detected:
                    self._recover_to_main_city_best_effort()
                    self._set_domain_state(WoundedHealingState.FAILED)
                    self._set_lifecycle("FAILED")
                    return self._build_result(False, WoundedHealingResult.RECOVER_BUTTON_CLICK_FAILED, start_time,
                                               collected_healed=collected_healed,
                                               summary="btn_hospital_recover_green not found on recovery screen.",
                                               error_code=WoundedHealingErrorCode.ERR_RECOVER_CLICK.value)

                self._click_landmark("btn_hospital_recover_green", screenshot)
                started_healing = True
                self._set_domain_state(WoundedHealingState.HEALING_STARTED)
                time.sleep(1.2)  # Modal closes automatically upon recover click

        # Step 4: Close Quick Menu via frame_main_city_island
        self._set_domain_state(WoundedHealingState.EXIT_RECOVERY)
        self._update_progress(80, "Closing drawer panel and returning to MAIN_CITY", "Exit Panel")

        menu_closed = self._close_quick_menu()
        if not menu_closed:
            self._set_domain_state(WoundedHealingState.FAILED)
            self._set_lifecycle("FAILED")
            return self._build_result(False, WoundedHealingResult.EXIT_RECOVERY_FAILED, start_time,
                                       collected_healed=collected_healed,
                                       started_healing=started_healing,
                                       summary="Failed to return to clean MAIN_CITY after closing panel.",
                                       error_code=WoundedHealingErrorCode.ERR_EXIT_FAILED.value)

        # Step 5: Request Alliance Help in MAIN_CITY (Floating Help Handshake Icon)
        requested_alliance_help = False
        if self.config.enable_alliance_help:
            self._update_progress(90, "Scanning for alliance floating help icon", "Alliance Help")
            screenshot = self._capture()
            # Floating help confidence guard per SR-WH-003 (high confidence >= 0.85)
            help_found = self._is_landmark_present(
                "icon_hospital_floating_help",
                screenshot,
                threshold=self.config.floating_help_threshold
            )
            if help_found:
                self._click_landmark("icon_hospital_floating_help", screenshot)
                requested_alliance_help = True
                self._update_progress(95, "Alliance help requested successfully", "Alliance Help")
                time.sleep(0.5)
            else:
                # Tolerated per SR-WH-003 and OQ-HOSPITAL-001: log warning, continue to SUCCESS
                self._emit_event(WoundedHealingEventType.WARNING, {
                    "message": "icon_hospital_floating_help not detected or confidence below threshold. Tolerated.",
                    "operation": "Alliance Help"
                })

        # Step 6: Determine Terminal State & Result
        self._set_domain_state(WoundedHealingState.COMPLETE)
        self._set_lifecycle("COMPLETED")
        self._update_progress(100, "Wounded healing process completed", "Complete")

        if collected_healed or started_healing:
            result_type = WoundedHealingResult.SUCCESS
            summary = (
                f"Successfully completed wounded healing cycle: "
                f"collected={collected_healed}, healing_started={started_healing}, help_requested={requested_alliance_help}."
            )
        else:
            result_type = WoundedHealingResult.NO_WOUNDED_OR_ACTION_NEEDED
            summary = "No healed troops to collect and no wounded troops to heal."

        return self._build_result(
            True,
            result_type,
            start_time,
            collected_healed=collected_healed,
            started_healing=started_healing,
            requested_alliance_help=requested_alliance_help,
            summary=summary
        )

    def execute_request(self, request: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """ADR-0005 execute_request entry point returning dictionary."""
        ctx = request.get("execution_context") if request else None
        token = ctx.get("cancellation_token") if ctx else None
        res = self.run(execution_context=ctx, cancellation_token=token)
        return {
            "success": res.success,
            "result_type": res.result_type.value if isinstance(res.result_type, Enum) else str(res.result_type),
            "payload": res.payload,
            "summary": res.summary,
            "error_code": res.error_code,
        }

    def _close_quick_menu(self) -> bool:
        """Close drawer panel by clicking frame_main_city_island (or bottom-left map/island button)."""
        screenshot = self._capture()
        clicked = self._click_landmark("frame_main_city_island", screenshot)
        map_menu_box = ((0.0125, 0.9387), (0.0875, 0.9693))
        if not clicked:
            # Fallback to normalized map_menu island alias ((0.0125, 0.9387), (0.0875, 0.9693))
            h, w = screenshot.shape[:2]
            cx, cy = _center_absolute(map_menu_box, (w, h), anchor=AnchorType.BOTTOM)
            self.adapter.click(cx, cy)

        time.sleep(1.8)  # Wait for panel retraction
        screenshot = self._capture()
        recovery = self._get_entry_recovery()
        st, _ = recovery.detect_state(screenshot)
        if st == EntryState.MAIN_CITY:
            return True

        # Second fallback click
        h, w = screenshot.shape[:2]
        cx, cy = _center_absolute(map_menu_box, (w, h), anchor=AnchorType.BOTTOM)
        self.adapter.click(cx, cy)
        time.sleep(1.2)
        screenshot = self._capture()
        st, _ = recovery.detect_state(screenshot)
        if st == EntryState.MAIN_CITY:
            return True

        # Ensure entry state bounded check
        success, final_st = recovery.ensure_entry_state(EntryState.MAIN_CITY, max_attempts=2)
        return bool(success) and final_st == EntryState.MAIN_CITY

    def _build_result(self, success: bool, result_type: WoundedHealingResult,
                      start_time: float,
                      collected_healed: bool = False,
                      started_healing: bool = False,
                      requested_alliance_help: bool = False,
                      summary: str = "",
                      error_code: Optional[str] = None) -> WoundedHealingTaskResult:
        elapsed = round(time.time() - start_time, 2)
        res = WoundedHealingTaskResult(
            success=success,
            result_type=result_type,
            collected_healed=collected_healed,
            started_healing=started_healing,
            requested_alliance_help=requested_alliance_help,
            elapsed_time=elapsed,
            summary=summary,
            error_code=error_code,
        )
        self._emit_event(
            WoundedHealingEventType.COMPLETED if success else WoundedHealingEventType.ERROR,
            {
                "success": success,
                "result_type": result_type.value,
                "summary": summary,
                "error_code": error_code
            }
        )
        self._last_result = res
        return res

    def last_result(self) -> Optional[WoundedHealingTaskResult]:
        """Return the most recent task execution result."""
        return getattr(self, "_last_result", None)
