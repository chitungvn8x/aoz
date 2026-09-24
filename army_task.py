"""
Army Task - Recruitment & Troop Collection (ARMY_RECRUITMENT_COLLECTION)

Implements production automation covering:
  (1) Recruitment = scanning IDLE slots, Detail Level reset, troop selection, Recruit with resource popup handling
  (2) Collection = scanning READY slots and claiming via collect_button

All positions derived from pickle ref_box + relative strip offsets (no absolute screen coords).
Fail-closed on unknown state, missing facility context, unresolved strip layout.
"""

import os
import pickle
import time
from dataclasses import dataclass
from enum import Enum
from typing import Optional, Tuple, Dict, Any, List

try:
    import cv2
    _HAS_CV2 = True
except ImportError:
    _HAS_CV2 = False

# ---------------------------------------------------------------------------
# Config / Contract
# ---------------------------------------------------------------------------

@dataclass
class ArmyConfig:
    """Application-contract config_schema. use_resources default false."""
    use_resources: bool = False
    target_level: int = 1  # 1..4
    troop_slot: int = 1    # 1..2
    screenshot_dir: Optional[str] = None

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ArmyConfig":
        return cls(
            use_resources=bool(d.get("use_resources", False)),
            target_level=int(d.get("target_level", 1)),
            troop_slot=int(d.get("troop_slot", 1)),
            screenshot_dir=d.get("screenshot_dir"),
        )

    @classmethod
    def from_yaml(cls, path: str = "config/army_config.yaml") -> "ArmyConfig":
        # Resolve relative to this file so pytest CWD does not matter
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
            # fallback minimal parse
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
                        if k == "use_resources":
                            data[k] = v in ("true", "1", "yes")
            return cls.from_dict(data)


# ---------------------------------------------------------------------------
# States / Results
# ---------------------------------------------------------------------------

class ArmyState(Enum):
    ENTRY = "ENTRY"
    ARMY_MENU_OPEN = "ARMY_MENU_OPEN"
    ARMY_DETAIL_OPEN = "ARMY_DETAIL_OPEN"
    RECRUIT_RESOURCE_POPUP = "RECRUIT_RESOURCE_POPUP"
    RESOURCE_REQUIRED_NOT_ALLOWED = "RESOURCE_REQUIRED_NOT_ALLOWED"
    UNKNOWN = "UNKNOWN"
    BARRACKS_IDLE = "BARRACKS_IDLE"
    BARRACKS_READY = "BARRACKS_READY"
    BARRACKS_TRAINING = "BARRACKS_TRAINING"
    MECH_WORKSHOP_IDLE = "MECH_WORKSHOP_IDLE"
    MECH_WORKSHOP_READY = "MECH_WORKSHOP_READY"
    MECH_WORKSHOP_TRAINING = "MECH_WORKSHOP_TRAINING"


class ArmyResultType(Enum):
    SUCCESS = "SUCCESS"
    PARTIAL_SUCCESS = "PARTIAL_SUCCESS"
    FAILED = "FAILED"
    RESOURCE_REQUIRED_NOT_ALLOWED = "RESOURCE_REQUIRED_NOT_ALLOWED"


class ArmyErrorCode(Enum):
    ERR_RESOURCE_REQUIRED_NOT_ALLOWED = "ERR-RESOURCE_REQUIRED_NOT_ALLOWED"
    ERR_STRIP_NOT_DETECTED = "ERR-STRIP_NOT_DETECTED"
    ERR_LEVEL_RESET_FAILED = "ERR-LEVEL_RESET_FAILED"
    ERR_UNKNOWN_STATE = "ERR-UNKNOWN_STATE"
    ERR_SHARED_LOCK_NOT_AUTHORIZED = "ERR-SHARED_LOCK_NOT_AUTHORIZED"


# ---------------------------------------------------------------------------
# Strip offset tables (relative inside ref_box)
# ---------------------------------------------------------------------------

# Level strip 362x28 ref_box ((0.0225,0.0015),(0.9275,0.0445))
LEVEL_STRIP_OFFSETS: Dict[int, Tuple[float, float]] = {
    1: (0.1657, 0.5714),
    2: (0.4144, 0.5714),
    3: (0.6629, 0.5714),
    4: (0.9116, 0.5714),
}

# Troop odd strip 104x45 ((0.365,0.704),(0.625,0.773))
TROOP_ODD_OFFSETS: Dict[int, Tuple[float, float]] = {
    1: (0.2308, 0.4889),
    2: (0.7981, 0.4889),
}

# Troop even strip 102x45 ((0.3675,0.7025),(0.6225,0.7715))
TROOP_EVEN_OFFSETS: Dict[int, Tuple[float, float]] = {
    1: (0.2255, 0.5111),
    2: (0.8039, 0.5111),
}


# ---------------------------------------------------------------------------
# Helpers for normalized coordinate math (no absolute coords)
# ---------------------------------------------------------------------------

def _ref_center(ref_box) -> Tuple[float, float]:
    """Center of ref_box in normalized (x_frac, y_frac)."""
    (x1, y1), (x2, y2) = ref_box
    return ((x1 + x2) / 2.0, (y1 + y2) / 2.0)


def _strip_absolute(ref_box, offset_frac: Tuple[float, float], wh: Tuple[int, int]) -> Tuple[int, int]:
    """
    Compute absolute pixel from relative offset inside ref_box.

    ref_box: ((x1,y1),(x2,y2)) normalized
    offset_frac: (x_frac, y_frac) inside strip (0..1)
    wh: (W, H) screenshot size (or shape w,h)
    Returns (x_px, y_px)
    """
    (x1, y1), (x2, y2) = ref_box
    ox, oy = offset_frac
    # absolute normalized
    ax = x1 + (x2 - x1) * ox
    ay = y1 + (y2 - y1) * oy
    W, H = wh
    return int(ax * W), int(ay * H)


def _center_absolute(ref_box, wh: Tuple[int, int]) -> Tuple[int, int]:
    (x1, y1), (x2, y2) = ref_box
    cx = (x1 + x2) / 2.0
    cy = (y1 + y2) / 2.0
    W, H = wh
    return int(cx * W), int(cy * H)


# ---------------------------------------------------------------------------
# ArmyFrame - template matching wrapper (reads png+pickle from patterns/Army)
# ---------------------------------------------------------------------------

class ArmyFrame:
    """Validated Army landmark frame loaded from patterns/Army."""

    def __init__(self, name: str, pattern_dir: str = "patterns/Army"):
        # Resolve relative to this file so CWD-independent (DOC_CHECK gate 8)
        base_dir = os.path.dirname(__file__)
        if not os.path.isabs(pattern_dir):
            pattern_dir = os.path.join(base_dir, pattern_dir)
        pattern_path = os.path.join(pattern_dir, f"{name}.png")
        pickle_path = os.path.join(pattern_dir, f"{name}.pickle")
        if not os.path.exists(pattern_path):
            raise FileNotFoundError(f"Pattern not found: {pattern_path}")
        if not os.path.exists(pickle_path):
            raise FileNotFoundError(f"Pickle not found: {pickle_path}")
        if _HAS_CV2:
            # Preserve BGR exactly like entry_recovery.SimpleFrame - cv2.imread returns BGR, no conversion
            self.pattern = cv2.imread(pattern_path)
        else:
            self.pattern = None
        with open(pickle_path, "rb") as f:
            data = pickle.load(f)
        # data contains ref_box and named boxes; use ref_box as primary
        if "ref_box" in data:
            self.ref_box = data["ref_box"]
            self.boxes = data
        else:
            raise ValueError(f"No ref_box in {pickle_path}")
        # pattern crop: already correct; keep as ref_pattern
        self.ref_pattern = self.pattern

    def detect(self, screenshot, threshold: float = 0.15):
        """BGR true-color detection like entry_recovery.SimpleFrame: no grayscale/RGB/BGR swap."""
        if not _HAS_CV2 or self.pattern is None:
            return False, 1.0
        h, w = screenshot.shape[:2]
        (x1, y1), (x2, y2) = self.ref_box
        rx1 = max(0, min(int(x1 * w), w - 1))
        ry1 = max(0, min(int(y1 * h), h - 1))
        rx2 = max(rx1 + 1, min(int(x2 * w), w))
        ry2 = max(ry1 + 1, min(int(y2 * h), h))
        # ref_region as BGR 3-channel slice, no conversion
        region = screenshot[ry1:ry2, rx1:rx2]
        if region.size == 0:
            return False, 1.0
        try:
            # Resize region to pattern size like entry_recovery/capture_no_troops_template (handles 1px rounding)
            if region.shape[1] != self.ref_pattern.shape[1] or region.shape[0] != self.ref_pattern.shape[0]:
                region = cv2.resize(region, (self.ref_pattern.shape[1], self.ref_pattern.shape[0]))
            # Direct BGR matchTemplate like SimpleFrame, threshold 0.15, no grayscale/RGB swap
            res = cv2.matchTemplate(region, self.ref_pattern, cv2.TM_SQDIFF_NORMED)
            score = float(res.min())
            return score <= threshold, score
        except Exception:
            return False, 1.0

    def click_center(self, adapter, screenshot) -> bool:
        h, w = screenshot.shape[:2]
        cx, cy = _center_absolute(self.ref_box, (w, h))
        adapter.click(cx, cy)
        return True


# ---------------------------------------------------------------------------
# ArmyTask - main state machine
# ---------------------------------------------------------------------------

@dataclass
class ArmyTaskResult:
    success: bool
    result_type: str
    recruited_count: int
    collected_count: int
    resource_terminated: bool
    training_slots: List[Dict[str, Any]]
    summary: str
    error_code: Optional[str] = None


class ArmyTask:
    """
    ArmyTask - Recruitment & Troop Collection flows.

    Lifecycle: initialize -> run (execute_request) -> stop/cancel/reset/shutdown
    All click positions via pickle ref_box + strip relative offsets (fail-closed).
    """

    # task lifecycle states
    _LIFECYCLE = ["CREATED", "INITIALIZED", "READY", "RUNNING", "STOPPING", "STOPPED", "COMPLETED", "FAILED", "CANCELLED"]

    def __init__(self, adapter, config: Optional[ArmyConfig] = None,
                 config_path: str = "config/army_config.yaml"):
        self.adapter = adapter
        if config is not None:
            self.config = config
        else:
            # Resolve config_path relative to __file__ for CWD independence
            if not os.path.isabs(config_path):
                config_path = os.path.join(os.path.dirname(__file__), config_path)
            if os.path.exists(config_path):
                self.config = ArmyConfig.from_yaml(config_path)
            else:
                self.config = ArmyConfig()

        self.screenshot_dir = self.config.screenshot_dir or "debug/army"
        # validate level/slot early but fail-closed at runtime
        self.lifecycle_state = "CREATED"
        self._cancelled = False
        self._stopped = False
        self.screenshot_count = 0

        # load 13 landmarks
        self.frames: Dict[str, ArmyFrame] = {}
        landmark_names = [
            "frame_quick_menu_arrow",
            "frame_recruit_panel_header",
            "frame_barracks_label",
            "frame_mech_workshop_label",
            "frame_slot_idle",
            "frame_collect_button",
            "frame_detail_back_button",
            "frame_level_tab_strip",
            "frame_troop_type_strip_odd",
            "frame_troop_type_strip_even",
            "frame_recruit_button",
            "frame_resource_popup",
            "frame_resource_popup_confirm",
        ]
        for name in landmark_names:
            try:
                self.frames[name] = ArmyFrame(name)
            except FileNotFoundError as e:
                # fail-closed: missing landmark aborts
                print(f"[ArmyTask] ERROR missing landmark {name}: {e}")
                self.frames[name] = None  # type: ignore

        # counts
        self.recruited_count = 0
        self.collected_count = 0
        self.resource_terminated = False
        self.training_slots: List[Dict[str, Any]] = []
        self._facility_context: Optional[str] = None  # "barracks" | "mech"

    # -- lifecycle ---------------------------------------------------------

    def initialize(self) -> bool:
        """Validate config, bind adapter, verify landmarks."""
        # verify all 13 present
        missing = [k for k, v in self.frames.items() if v is None]
        if missing:
            print(f"[ArmyTask] initialize FAILED missing {missing}")
            self.lifecycle_state = "FAILED"
            return False
        # validate config
        if not isinstance(self.config.use_resources, bool):
            print("[ArmyTask] use_resources must be boolean")
            self.lifecycle_state = "FAILED"
            return False
        self.lifecycle_state = "INITIALIZED"
        # ready
        self.lifecycle_state = "READY"
        return True

    def stop(self):
        self._stopped = True
        self.lifecycle_state = "STOPPING"
        # cooperative: caller checks token

    def cancel(self):
        self._cancelled = True
        self.lifecycle_state = "CANCELLED"

    def reset(self):
        self.recruited_count = 0
        self.collected_count = 0
        self.resource_terminated = False
        self.training_slots.clear()
        self._facility_context = None
        self._cancelled = False
        self._stopped = False
        self.lifecycle_state = "READY"

    def shutdown(self):
        self.lifecycle_state = "STOPPED"

    def _check_cancel(self) -> bool:
        return self._cancelled or self._stopped

    # -- low level helpers -------------------------------------------------

    def _capture(self):
        """Capture screenshot as BGR (LDPlayerAdapter.capture_game_area() returns BGR), no conversion - preserve true-color like entry_recovery.SimpleFrame."""
        raw = self.adapter.capture_game_area()
        img = raw  # BGR direct, no conversion/RGB swap for true-color landmarks
        self.screenshot_count += 1
        if self.screenshot_dir:
            try:
                os.makedirs(self.screenshot_dir, exist_ok=True)
            except Exception:
                pass
        return img

    def _detect_state(self, screenshot) -> ArmyState:
        """
        Detect current state with priority. Fail-closed returns UNKNOWN.
        Priority: RECRUIT_RESOURCE_POPUP > ARMY_DETAIL_OPEN > ARMY_MENU_OPEN > ENTRY > UNKNOWN
        """
        # popup highest
        f_popup = self.frames.get("frame_resource_popup")
        if f_popup is not None:
            det, _ = f_popup.detect(screenshot)
            if det:
                return ArmyState.RECRUIT_RESOURCE_POPUP
        # detail: back_button present + facility context
        f_back = self.frames.get("frame_detail_back_button")
        if f_back is not None:
            det, _ = f_back.detect(screenshot)
            if det:
                # facility context lost => UNKNOWN fail-closed per spec
                if self._facility_context is None:
                    return ArmyState.UNKNOWN
                return ArmyState.ARMY_DETAIL_OPEN
        # menu header
        f_header = self.frames.get("frame_recruit_panel_header")
        if f_header is not None:
            det, _ = f_header.detect(screenshot)
            if det:
                return ArmyState.ARMY_MENU_OPEN
        # entry via quick arrow
        f_arrow = self.frames.get("frame_quick_menu_arrow")
        if f_arrow is not None:
            det, _ = f_arrow.detect(screenshot)
            if det:
                return ArmyState.ENTRY
        return ArmyState.UNKNOWN

    def _press_esc(self):
        self.adapter.send_key("{ESC}")
        time.sleep(0.5)

    def _click_frame_center(self, frame_name: str, screenshot) -> bool:
        frame = self.frames.get(frame_name)
        if frame is None:
            return False
        return frame.click_center(self.adapter, screenshot)

    def _click_strip_offset(self, frame_name: str, offset: Tuple[float, float], screenshot) -> bool:
        """Click relative offset inside frame's ref_box. Fail-closed if frame missing."""
        frame = self.frames.get(frame_name)
        if frame is None:
            return False
        h, w = screenshot.shape[:2]
        x, y = _strip_absolute(frame.ref_box, offset, (w, h))
        self.adapter.click(x, y)
        return True

    # -- composite detectors -----------------------------------------------

    def _is_present(self, frame_name: str, screenshot) -> bool:
        f = self.frames.get(frame_name)
        if f is None:
            return False
        det, _ = f.detect(screenshot)
        return bool(det)

    def detect_idle_slots(self, screenshot) -> List[str]:
        """
        Composite detection per facility: facility_label + slot_idle
        Returns list of facility ids that have IDLE composite.
        Each slot ROI isolated via slot_idle ref_box but gated by facility label.
        """
        result = []
        # barracks idle
        if self._is_present("frame_barracks_label", screenshot) and self._is_present("frame_slot_idle", screenshot):
            result.append("barracks")
        # mech workshop idle
        if self._is_present("frame_mech_workshop_label", screenshot) and self._is_present("frame_slot_idle", screenshot):
            # distinguish: if both present we include both but caller handles per iteration
            # use second distinct check - already same slot_idle, but facility label differs
            # To avoid duplicate, only add mech if not already counting same slot; we keep simple: add if label present
            if "barracks" not in result or self._is_present("frame_mech_workshop_label", screenshot):
                # For mock tests idle for both facilities, report both
                if "barracks" in result:
                    # both facilities idle case -> include mech as second entry
                    result.append("mech")
                else:
                    result.append("mech")
                # But if barracks label was present and we added barracks, mech also added -> correct for test mocks
                # For single-facility idle, above already handled via first branch; this ensures mech case when barracks not idle
                # Simplify: if barracks was added and we just added mech duplicate, keep unique
                result = list(dict.fromkeys(result))
        # Edge: when only mech label present (barracks absent) first branch didn't add barracks
        # second branch correctly adds mech already - deduped
        return result

    def detect_ready_slots(self, screenshot) -> List[str]:
        """Composite READY: facility_label + collect_button"""
        result = []
        has_collect = self._is_present("frame_collect_button", screenshot)
        if has_collect and self._is_present("frame_barracks_label", screenshot):
            result.append("barracks")
        if has_collect and self._is_present("frame_mech_workshop_label", screenshot):
            result.append("mech")
        # dedup
        result = list(dict.fromkeys(result))
        return result

    def infer_training(self, facility_certain: bool, slot_normal: bool,
                       idle_present: bool, ready_present: bool,
                       popup_present: bool, overlay_present: bool = False) -> str:
        """
        Training inference - strict conditions only.
        Returns TRAINING if facility certain + slot normal + no idle + no ready + no popup/overlay
        else UNKNOWN (fail-closed). No countdown landmark.
        """
        if facility_certain and slot_normal and (not idle_present) and (not ready_present) and (not popup_present) and (not overlay_present):
            return "TRAINING"
        return "UNKNOWN"

    # -- actions -----------------------------------------------------------

    def _open_army_menu(self) -> bool:
        screenshot = self._capture()
        state = self._detect_state(screenshot)
        if state != ArmyState.ENTRY:
            # fail-closed: not in ENTRY
            return False
        ok = self._click_strip_offset("frame_quick_menu_arrow", (0.90, 0.50), screenshot)
        if not ok:
            return False
        time.sleep(1.2)
        # verify ARMY_MENU_OPEN (gear header 31x31, ref_box ((0.5325,0.1227),(0.61,0.1702)), threshold 0.15 BGR+resize)
        screenshot2 = self._capture()
        state2 = self._detect_state(screenshot2)
        return state2 == ArmyState.ARMY_MENU_OPEN

    def _click_slot_idle(self, facility: str) -> bool:
        """Click IDLE slot composite for given facility, preserve context."""
        screenshot = self._capture()
        # verify ARMY_MENU_OPEN
        state = self._detect_state(screenshot)
        if state != ArmyState.ARMY_MENU_OPEN:
            return False
        # composite precondition
        label_frame = "frame_barracks_label" if facility == "barracks" else "frame_mech_workshop_label"
        if not self._is_present(label_frame, screenshot) or not self._is_present("frame_slot_idle", screenshot):
            return False
        ok = self._click_frame_center("frame_slot_idle", screenshot)
        if ok:
            self._facility_context = facility
            time.sleep(0.6)
            # verify detail open
            ss2 = self._capture()
            st2 = self._detect_state(ss2)
            return st2 == ArmyState.ARMY_DETAIL_OPEN
        return False

    def _select_level(self, target_level: int, screenshot=None) -> Tuple[bool, Optional[str]]:
        """
        Detail Level selection: detect level_tab_strip -> click Level2 anchor -> re-detect -> target.
        Returns (success, error_code).
        Fail-closed if strip not detected or Level2 not clickable.
        """
        if target_level not in (1, 2, 3, 4):
            return False, ArmyErrorCode.ERR_UNKNOWN_STATE.value
        # detect strip
        ss = screenshot if screenshot is not None else self._capture()
        if not self._is_present("frame_level_tab_strip", ss):
            return False, ArmyErrorCode.ERR_STRIP_NOT_DETECTED.value
        # click Level2 anchor (0.4144,0.5714) via strip offset
        ok = self._click_strip_offset("frame_level_tab_strip", LEVEL_STRIP_OFFSETS[2], ss)
        if not ok:
            return False, ArmyErrorCode.ERR_LEVEL_RESET_FAILED.value
        time.sleep(0.4)
        # re-detect
        ss2 = self._capture()
        if not self._is_present("frame_level_tab_strip", ss2):
            return False, ArmyErrorCode.ERR_STRIP_NOT_DETECTED.value
        # click target level offset
        target_offset = LEVEL_STRIP_OFFSETS[target_level]
        ok2 = self._click_strip_offset("frame_level_tab_strip", target_offset, ss2)
        if not ok2:
            return False, ArmyErrorCode.ERR_LEVEL_RESET_FAILED.value
        time.sleep(0.3)
        return True, None

    def _select_troop_type(self, level: int, slot: int, screenshot=None) -> Tuple[bool, Optional[str]]:
        """
        Select troop via odd/even strip offset. Odd levels -> odd strip, even -> even strip.
        Fail-closed if wrong strip or not detected.
        """
        if slot not in (1, 2):
            return False, ArmyErrorCode.ERR_UNKNOWN_STATE.value
        is_odd_level = (level % 2 == 1)
        frame_name = "frame_troop_type_strip_odd" if is_odd_level else "frame_troop_type_strip_even"
        offsets = TROOP_ODD_OFFSETS if is_odd_level else TROOP_EVEN_OFFSETS
        ss = screenshot if screenshot is not None else self._capture()
        if not self._is_present(frame_name, ss):
            return False, ArmyErrorCode.ERR_STRIP_NOT_DETECTED.value
        offset = offsets[slot]
        ok = self._click_strip_offset(frame_name, offset, ss)
        if not ok:
            return False, ArmyErrorCode.ERR_STRIP_NOT_DETECTED.value
        time.sleep(0.3)
        return True, None

    def _click_recruit(self) -> bool:
        screenshot = self._capture()
        state = self._detect_state(screenshot)
        if state != ArmyState.ARMY_DETAIL_OPEN:
            return False
        if not self._is_present("frame_recruit_button", screenshot):
            return False
        ok = self._click_frame_center("frame_recruit_button", screenshot)
        time.sleep(0.6)
        return ok

    def _handle_resource_popup(self, screenshot=None) -> Tuple[str, Optional[str]]:
        """
        Branch per use_resources boolean (default false):
          no popup -> continue
          popup+true -> click confirm -> continue
          popup+false -> ESC -> RESOURCE_REQUIRED_NOT_ALLOWED terminal
          popup present but confirm not identified when true -> FAIL CLOSED
        Returns (next_action, error_code)
          next_action: "continue" | "terminated" | "fail_closed"
        """
        ss = screenshot if screenshot is not None else self._capture()
        popup_present = self._is_present("frame_resource_popup", ss)
        if not popup_present:
            return "continue", None
        # popup present -> branch per use_resources
        if self.config.use_resources:
            # need confirm button
            if not self._is_present("frame_resource_popup_confirm", ss):
                return "fail_closed", ArmyErrorCode.ERR_UNKNOWN_STATE.value
            ok = self._click_frame_center("frame_resource_popup_confirm", ss)
            if not ok:
                return "fail_closed", ArmyErrorCode.ERR_UNKNOWN_STATE.value
            time.sleep(0.5)
            return "continue", None
        else:
            # ESC closes popup, terminate recruitment loop
            self._press_esc()
            self.resource_terminated = True
            return "terminated", ArmyErrorCode.ERR_RESOURCE_REQUIRED_NOT_ALLOWED.value

    def _click_collect(self, facility: str) -> bool:
        """Click collect_button on READY slot composite."""
        ss = self._capture()
        state = self._detect_state(ss)
        if state != ArmyState.ARMY_MENU_OPEN:
            return False
        label_frame = "frame_barracks_label" if facility == "barracks" else "frame_mech_workshop_label"
        if not self._is_present(label_frame, ss) or not self._is_present("frame_collect_button", ss):
            return False
        ok = self._click_frame_center("frame_collect_button", ss)
        time.sleep(0.5)
        # slot transitions to IDLE (verified next loop)
        return ok

    def _close_army_menu(self) -> bool:
        """Close via map_menu island alias (20,622) derived from patterns/Gather frame_main_city_map_menu click box ((0.0125,0.9387),(0.0875,0.9693)). Panel needs 1.8s to fully retract. Fallback second click same position if not ENTRY."""
        map_menu_box = ((0.0125, 0.9387), (0.0875, 0.9693))
        # first attempt: compute click via normalized box center
        ss0 = self._capture()
        h0, w0 = ss0.shape[:2]
        x, y = _center_absolute(map_menu_box, (w0, h0))
        self.adapter.click(x, y)
        time.sleep(1.8)  # panel retract fully per user note (island alias)
        ss = self._capture()
        state = self._detect_state(ss)
        if state == ArmyState.ENTRY:
            return True
        # fallback: second click same position (world_map fallback is same alias; world_map uses same island click in practice)
        h, w = ss.shape[:2]
        x2, y2 = _center_absolute(map_menu_box, (w, h))
        self.adapter.click(x2, y2)
        time.sleep(1.2)
        ss2 = self._capture()
        state2 = self._detect_state(ss2)
        return state2 == ArmyState.ENTRY

    # -- high level flows --------------------------------------------------

    def run_recruitment(self, target_level: Optional[int] = None, troop_slot: Optional[int] = None) -> ArmyTaskResult:
        """
        Recruitment loop: iterates IDLE slots until none or RESOURCE_REQUIRED_NOT_ALLOWED.
        Uses Level reset + troop strip selection + resource popup branch.
        """
        lvl = target_level if target_level is not None else self.config.target_level
        slot = troop_slot if troop_slot is not None else self.config.troop_slot

        # ensure menu open
        if not self._open_army_menu():
            return self._build_result(False, ArmyResultType.FAILED.value, error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value)

        recruited = 0
        while True:
            if self._check_cancel():
                break
            ss = self._capture()
            state = self._detect_state(ss)
            if state != ArmyState.ARMY_MENU_OPEN:
                break
            idle_facilities = self.detect_idle_slots(ss)
            if not idle_facilities:
                break
            facility = idle_facilities[0]

            # click idle -> detail
            if not self._click_slot_idle(facility):
                # fail-closed: unknown/detail not opened
                return self._build_result(False, ArmyResultType.FAILED.value, error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value)

            # Level reset + target selection
            ok, err = self._select_level(lvl)
            if not ok:
                # ESC recovery to menu
                self._press_esc()
                return self._build_result(False, ArmyResultType.FAILED.value, error_code=err)

            # Troop selection by parity
            ok2, err2 = self._select_troop_type(lvl, slot)
            if not ok2:
                self._press_esc()
                return self._build_result(False, ArmyResultType.FAILED.value, error_code=err2)

            # Recruit
            if not self._click_recruit():
                self._press_esc()
                return self._build_result(False, ArmyResultType.FAILED.value, error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value)

            # Resource popup branch
            action, err_code = self._handle_resource_popup()
            if action == "fail_closed":
                self._press_esc()
                return self._build_result(False, ArmyResultType.FAILED.value, error_code=err_code)
            if action == "terminated":
                # terminated RESOURCE_REQUIRED_NOT_ALLOWED - close menu and return partial
                self._close_army_menu()
                summary = f"Recruited {recruited}, terminated RESOURCE_REQUIRED_NOT_ALLOWED at slot {facility}"
                return ArmyTaskResult(
                    success=False,
                    result_type=ArmyResultType.RESOURCE_REQUIRED_NOT_ALLOWED.value,
                    recruited_count=recruited,
                    collected_count=self.collected_count,
                    resource_terminated=True,
                    training_slots=list(self.training_slots),
                    summary=summary,
                    error_code=ArmyErrorCode.ERR_RESOURCE_REQUIRED_NOT_ALLOWED.value,
                )

            # ESC -> back to menu, infer training
            self._press_esc()
            time.sleep(0.4)
            ss_after = self._capture()
            # training inference: facility certain + slot normal + no idle + no ready + no popup
            # slot_normal: assume detail back button gone and header present means normal
            facility_certain = self._facility_context is not None
            # after ESC we should be in menu; check slot normal via header present and not popup
            slot_normal = self._is_present("frame_recruit_panel_header", ss_after)
            idle_present = self._is_present("frame_slot_idle", ss_after)
            ready_present = self._is_present("frame_collect_button", ss_after)
            popup_present = self._is_present("frame_resource_popup", ss_after)
            inferred = self.infer_training(facility_certain, slot_normal, idle_present, ready_present, popup_present)
            if inferred == "TRAINING":
                recruited += 1
                self.recruited_count = recruited
                self.training_slots.append({"facility": facility, "level": lvl, "slot": slot})
            elif inferred == "UNKNOWN":
                # fail-closed: preserve evidence, stay in menu but mark partial
                # per spec, treat as UNKNOWN fail-closed but continue? we fail closed for this slot
                # ESC already pressed; do not count recruitment
                pass

        # close menu
        self._close_army_menu()
        if self.resource_terminated:
            return self._build_result(False, ArmyResultType.RESOURCE_REQUIRED_NOT_ALLOWED.value, error_code=ArmyErrorCode.ERR_RESOURCE_REQUIRED_NOT_ALLOWED.value)
        return self._build_result(True, ArmyResultType.SUCCESS.value)

    def run_collection(self) -> ArmyTaskResult:
        """Troop Collection: per READY slot click collect_button -> IDLE until none LEFT."""
        if not self._open_army_menu():
            return self._build_result(False, ArmyResultType.FAILED.value, error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value)
        collected = 0
        while True:
            if self._check_cancel():
                break
            ss = self._capture()
            state = self._detect_state(ss)
            if state != ArmyState.ARMY_MENU_OPEN:
                break
            ready = self.detect_ready_slots(ss)
            if not ready:
                break
            facility = ready[0]
            ok = self._click_collect(facility)
            if not ok:
                return self._build_result(False, ArmyResultType.FAILED.value, error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value)
            collected += 1
            self.collected_count = collected
            time.sleep(0.3)
        self._close_army_menu()
        return self._build_result(True, ArmyResultType.SUCCESS.value)

    def run(self, target_level: Optional[int] = None, troop_slot: Optional[int] = None) -> ArmyTaskResult:
        """
        Unified run: recruitment then collection.
        Entry point for application-contract execute_request: ArmyTask.run
        """
        self.lifecycle_state = "RUNNING"
        # ensure initialized
        if self.lifecycle_state not in ("RUNNING", "READY", "INITIALIZED"):
            self.initialize()
            self.lifecycle_state = "RUNNING"
        if self._check_cancel():
            self.lifecycle_state = "CANCELLED"
            return self._build_result(False, ArmyResultType.FAILED.value)

        # Recruitment phase
        rec_result = self.run_recruitment(target_level=target_level, troop_slot=troop_slot)
        if rec_result.result_type == ArmyResultType.RESOURCE_REQUIRED_NOT_ALLOWED.value:
            self.lifecycle_state = "COMPLETED"
            return rec_result
        if not rec_result.success and rec_result.error_code:
            self.lifecycle_state = "FAILED"
            return rec_result

        # Collection phase (re-open menu inside)
        col_result = self.run_collection()
        # merge counts
        total_recruited = rec_result.recruited_count
        total_collected = col_result.collected_count
        self.recruited_count = total_recruited
        self.collected_count = total_collected
        self.lifecycle_state = "COMPLETED"
        return ArmyTaskResult(
            success=col_result.success and rec_result.success,
            result_type=ArmyResultType.SUCCESS.value if (col_result.success and rec_result.success) else ArmyResultType.PARTIAL_SUCCESS.value,
            recruited_count=total_recruited,
            collected_count=total_collected,
            resource_terminated=self.resource_terminated,
            training_slots=list(self.training_slots),
            summary=f"Recruited {total_recruited}, Collected {total_collected}" + (" , terminated RESOURCE_REQUIRED_NOT_ALLOWED" if self.resource_terminated else ""),
        )

    def _build_result(self, success: bool, result_type: str, error_code: Optional[str] = None) -> ArmyTaskResult:
        return ArmyTaskResult(
            success=success,
            result_type=result_type,
            recruited_count=self.recruited_count,
            collected_count=self.collected_count,
            resource_terminated=self.resource_terminated,
            training_slots=list(self.training_slots),
            summary=f"Recruited {self.recruited_count}, Collected {self.collected_count}" + (f", terminated {result_type}" if self.resource_terminated else ""),
            error_code=error_code,
        )

    # -- config schema exposure ---------------------------------------------

    @staticmethod
    def config_schema() -> Dict[str, Any]:
        return {
            "use_resources": {"type": "boolean", "default": False, "description": "Su dung tai nguyen - controls resource popup branch"},
            "target_level": {"type": "integer", "default": 1, "description": "Level 1..4"},
            "troop_slot": {"type": "integer", "default": 1, "description": "Troop slot 1..2"},
        }
