"""
Army Task - Recruitment & Troop Collection (ARMY_RECRUITMENT_COLLECTION)

Implements production automation covering:
  (1) Recruitment = scanning IDLE slots, Detail Level reset, troop selection, Recruit with resource popup handling
  (2) Collection = scanning READY slots and claiming via collect_button

All positions derived from pickle ref_box + relative strip offsets (no absolute screen coords).
Fail-closed on unknown state, missing facility context, unresolved strip layout.
"""

import os
import re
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

from entry_recovery import EntryState
from adaptive_entry_guard import AdaptiveEntryRecovery, create_entry_recovery
from roi_adapter import adapt_box_pixel, adapt_box_center, get_anchor_for_frame, AnchorType

# ---------------------------------------------------------------------------
# Config / Contract
# ---------------------------------------------------------------------------

def _as_bool(value: Any) -> bool:
    return value.strip().lower() in ("true", "1", "yes") if isinstance(value, str) else bool(value)


@dataclass
class ArmyConfig:
    """Application-contract config_schema. use_resources default false."""
    use_resources: bool = False
    target_level: int = 1  # 1..4; 0 = the highest level open in each building (up to 4)
    troop_slot: int = 1    # 1..2
    auto_level_4: bool = False   # each building trains Lv.4 once its Lv.4 tab is open (building Lv.10)
    collect_only: bool = False
    stop_when_full: bool = True   # no recruiting while troops_full
    troops_full: bool = False     # set by the engine: troop_check found enough troops for every fleet
    screenshot_dir: Optional[str] = None

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ArmyConfig":
        return cls(
            use_resources=bool(d.get("use_resources", False)),
            target_level=int(d.get("target_level", 1)),
            troop_slot=int(d.get("troop_slot", 1)),
            auto_level_4=_as_bool(d.get("auto_level_4", False)),
            collect_only=bool(d.get("collect_only", False)),
            stop_when_full=_as_bool(d.get("stop_when_full", True)),
            troops_full=_as_bool(d.get("troops_full", False)),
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
    COLLECTION_NOT_VERIFIED = "COLLECTION_NOT_VERIFIED"
    RESOURCE_REQUIRED_NOT_ALLOWED = "RESOURCE_REQUIRED_NOT_ALLOWED"


class ArmyErrorCode(Enum):
    ERR_RESOURCE_REQUIRED_NOT_ALLOWED = "ERR-RESOURCE_REQUIRED_NOT_ALLOWED"
    ERR_STRIP_NOT_DETECTED = "ERR-STRIP_NOT_DETECTED"
    ERR_LEVEL_RESET_FAILED = "ERR-LEVEL_RESET_FAILED"
    ERR_UNKNOWN_STATE = "ERR-UNKNOWN_STATE"
    ERR_SHARED_LOCK_NOT_AUTHORIZED = "ERR-SHARED_LOCK_NOT_AUTHORIZED"
    ERR_COLLECTION_NOT_VERIFIED = "ERR-COLLECTION-NOT-VERIFIED"


class ArmySlotState(Enum):
    """Collection readiness of one of the four supported training slots."""

    READY = "READY"
    NOT_READY = "NOT_READY"
    UNKNOWN = "UNKNOWN"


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

# frame_collect_button search boxes: the thu-nhan badge shifts per facility
# column AND per row (same pattern PNG). Pickle ref_box = barracks col2
# (captured landmark). All measured on debug/army_collection/02_panel.png via
# full-image matchTemplate (TM_SQDIFF_NORMED):
#   row1 col1 green "Thu nhận"  0.0714 at ((0.0675,0.25),(0.1725,0.2761))
#   row1 col2 (pickle)          0.3393 -> yellow "Đang nhận rồi..." (in
#                                progress, NOT thu-nhan; box kept for when it
#                                turns green thu-nhan on a later run)
#   row1 col3 green "Thu nhận"  0.0949 at ((0.4625,0.25),(0.5675,0.2761));
#     B<->R swapped 0.1259 at same spot (WORSE) -> NO color swap adopted.
#   row2 col3 is "Thăng chức binh sĩ" (soldier promotion), so it is excluded
#     even when its green action badge visually resembles Thu nhận.
#   militia "Lượt miễn phí"     0.2093 (green text but NOT a thu-nhan)
#   vehicle row "Đang nhận rồi" 0.33-0.47 (yellow in-progress, NOT thu-nhan;
#     excluded fail-closed - no vehicle facility label landmark either)
#   entry/close/detail negatives >= 0.33 at every box (fail-closed).
#   row2 col1 (mech card, grid-aligned badge pos px (27,238,69,255) =
#     ((0.0675,0.3651),(0.1725,0.3912))): previously 0.5093 "Chưa xây
#     dựng" on army_collection captures (still 0.4758 there -> no hit),
#     but on debug/army_full run it was BUILT (lv11) and showed a green
#     thu-nhan: 0.1062 on 02_panel AND 03_after_collect_01 AND
#     03_collect_stable (native 42x17, no resize). This run only 1 of 2
#     visible badges was collected because the box was missing from the
#     table -> ADDED (measured positive; army_collection 0.4758 /
#     entry/close >=0.45 stay fail-closed non-hits).
COLLECT_REF_BOXES: Tuple[Tuple[Tuple[float, float], Tuple[float, float]], ...] = (
    ((0.0675, 0.25), (0.1725, 0.2761)),   # row1 col1 barracks
    ((0.265, 0.25), (0.37, 0.2761)),      # row1 col2 barracks (pickle ref_box)
    ((0.4625, 0.25), (0.5675, 0.2761)),   # row1 col3 mech workshop (measured)
    ((0.0675, 0.3651), (0.1725, 0.3912)), # row2 col1 mech (measured 0.1062 army_full)
)
COLLECT_SLOT_IDS: Tuple[str, ...] = ("r1c1", "r1c2", "r1c3", "r2c1")
SLOT_NAMES: Dict[str, str] = {
    "r1c1": "Doanh trại dũng sĩ 1",
    "r1c2": "Doanh trại dũng sĩ 2",
    "r1c3": "Xưởng cơ giới 1",
    "r2c1": "Xưởng cơ giới 2",
}
COLLECT_SLOT_FACILITY: Dict[str, str] = {
    "r1c1": "barracks",
    "r1c2": "barracks",
    "r1c3": "mech",
    "r2c1": "mech",
}
# Boxes with x1 >= this bound are the mech column (col3 x1 = 0.4625).
# Facility attribution uses facility_from_box() (same 4-slot grid as
# slot-idle: y1>0.30 => row2 mech e.g. row2 col1/col3 badges, else
# x1>=0.4 => col3 mech) - identical results for every box currently in
# COLLECT_REF_BOXES (r2c1/r2c3 mech via the y1 gate despite x1 < 0.4).
COLLECT_MECH_X1_MIN = 0.4
# Collect-specific threshold for the four in-scope training slots. The
# promotion action at r2c3 is absent from the ROI table, independently of its
# score. ArmyFrame.detect()/detect_all() defaults stay 0.15 for compatibility.
COLLECT_MATCH_THRESHOLD = 0.16
COLLECT_PHONE_MATCH_THRESHOLD = 0.20
# Kept per-slot so Phone captures can be calibrated independently without
# widening every collection ROI. TM_SQDIFF_NORMED is a lower-is-better score.
COLLECT_MATCH_THRESHOLDS: Dict[str, float] = {
    slot_id: COLLECT_MATCH_THRESHOLD for slot_id in COLLECT_SLOT_IDS
}
COLLECT_PHONE_MATCH_THRESHOLDS: Dict[str, float] = {
    slot_id: COLLECT_PHONE_MATCH_THRESHOLD for slot_id in COLLECT_SLOT_IDS
}


_TAB_LOCK = None


def open_troop_level(img) -> Optional[int]:
    """Highest troop level (1-4) this building can train, from the padlocks on the level tabs; None when unreadable.

    The padlock of level n hangs left of its tab: 235 px for Lv.3, 322 px for Lv.4 on a 400 px wide frame.
    """
    global _TAB_LOCK
    if _TAB_LOCK is None:
        _TAB_LOCK = cv2.imread(os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns", "Army", "tab_lock.png"))
    if img is None or _TAB_LOCK is None or img.ndim != 3 or img.shape[1] != 400:
        return None
    th, tw = _TAB_LOCK.shape[:2]
    for level, x in ((2, 148), (3, 234), (4, 321)):
        strip = img[0:62, x - 6:x + tw + 6]
        if strip.shape[0] >= th and cv2.matchTemplate(strip, _TAB_LOCK, cv2.TM_CCOEFF_NORMED).max() >= .75:
            return level - 1
    return 4


def collect_match_threshold(slot_id: str, screenshot, adapter=None) -> float:
    """Resolve the collect threshold without widening the LDPlayer baseline."""
    height = screenshot.shape[0] if hasattr(screenshot, "shape") else None
    is_phone_adapter = (
        adapter is not None
        and adapter.__class__.__name__ == "PhoneFarmAdapter"
    )
    thresholds = (
        COLLECT_PHONE_MATCH_THRESHOLDS
        if height != 652 or is_phone_adapter
        else COLLECT_MATCH_THRESHOLDS
    )
    return thresholds.get(
        slot_id,
        COLLECT_PHONE_MATCH_THRESHOLD
        if thresholds is COLLECT_PHONE_MATCH_THRESHOLDS
        else COLLECT_MATCH_THRESHOLD,
    )

# ---------------------------------------------------------------------------
# Slot-idle 4-card grid (user-authoritative army panel layout)
# ---------------------------------------------------------------------------
# Layout (exactly 4 recruitment building SLOTS):
#   Row 1: [barracks r1c1] [barracks r1c2] [mech r1c3]
#   Row 2: [mech r2c1]  (Xuong co khi at FIRST column of row 2)
# Measured with full-image matchTemplate patterns/Army/frame_slot_idle.png
# (TM_SQDIFF_NORMED <= 0.16) on 400x652 debug captures:
#   r1c1 px (14,165,81,180) score 0.0012 on 03_after_collect_01 +
#        02_after_arrow (0.3399 on 02_panel - that shot r1c1 shows thu-nhan)
#   r1c2 px (93,165,160,180) score 0.0648 on all three captures
#   r1c3 px (171,165,238,180) MEASURED full-image 0.0642 (pre-existing idle).
#        Was DERIVED as px 172 (col pitch 0.1975 from r1c1/r1c2 hits); the
#        1px x-error made the box score 0.1827 > 0.16 and MISSED a real idle
#        card that was present BEFORE collect on debug/army_full/02_panel.png
#        ("Dang nhan roi" on Xưởng cơ giới row1 col3) -> run collected 2 and
#        recruited 2 while 3 were expected. Column x1 measured 14/93/171 px
#        = 0.035/0.2325/0.4275 (pitch 79px then 78px). Score with the fixed
#        box: 0.0642 on every army_full panel capture (02_panel,
#        03_after_collect_01/02, 03_settle_rescan_1, 03_collect_stable,
#        14_after_esc_panel_r1c2/r2c1) and 0.0664 on army_collection
#        03_after_collect_02..04; entry/close/detail negatives stay >= 0.41.
#   r2c1 px (14,240,81,255) DERIVED - row pitch 75px = 0.115 measured from
#        r2c3 idle hit y=240 vs row1 y=165 and collect row pitch
#        (0.3651-0.25); measured idle 0.0206/0.0785 on army_full captures
# NOTE: off-grid idle matches at row2 are NOT recruitment slots and stay
# excluded: row2 col2 "Xưởng công nghệ" px (93,240) 0.0787 and row2 col3
# "Thăng chức binh sĩ" px (171,240) 0.0752 (the earlier "mech col3 r2"
# note mis-attributed the latter; row2 mech is col1). Both show the same
# yellow bar on every army_full capture -> outside the user 4-slot layout.
SLOT_IDLE_REF_BOXES: Tuple[Tuple[Tuple[float, float], Tuple[float, float]], ...] = (
    ((0.035, 0.2531), (0.2025, 0.2761)),   # r1c1 barracks (measured 0.0012)
    ((0.2325, 0.2531), (0.4, 0.2761)),     # r1c2 barracks (measured 0.0648)
    ((0.4275, 0.2531), (0.595, 0.2761)),    # r1c3 mech      (measured px 171)
    ((0.035, 0.3681), (0.2025, 0.3911)),   # r2c1 mech      (derived row pitch)
)
# Slot identity per box index + facility attribution per user layout.
SLOT_IDLE_SLOT_IDS: Tuple[str, ...] = ("r1c1", "r1c2", "r1c3", "r2c1")
SLOT_IDLE_FACILITY: Dict[str, str] = {
    "r1c1": "barracks",
    "r1c2": "barracks",
    "r1c3": "mech",
    "r2c1": "mech",
}
# Recruit order: all barracks boxes (r1c1 then r1c2) then mech (r1c3 then r2c1).
SLOT_IDLE_RECRUIT_ORDER: Tuple[str, ...] = SLOT_IDLE_SLOT_IDS
# Boxes with x1 >= this bound in row1 are the mech column (r1c3 x1 = 0.4275).
SLOT_IDLE_MECH_X1_MIN = 0.4
# y1 > this bound => row 2 (row2 mech is col1, so x1 gating alone is not
# enough for row2 - the single row2 slot r2c1 is mech).
SLOT_IDLE_ROW2_Y1_MIN = 0.30
# Chiêu-mộ section vertical gate (row1 y1 = 0.2531, row2 y1 = 0.3681).
SLOT_IDLE_Y1_MIN, SLOT_IDLE_Y1_MAX = 0.24, 0.40
SLOT_IDLE_MATCH_THRESHOLD = 0.16


def facility_from_box(box) -> str:
    """Grid facility attribution shared by slot-idle AND collect boxes.

    x1/y1 gating on the 4-slot card grid: y1 > 0.30 => row 2 (row2 mech is
    col1); else x1 >= 0.4 => mech
    col3, otherwise barracks col1/col2. Results for the existing
    COLLECT_REF_BOXES are unchanged (r2c3 stays mech).
    """
    (x1, y1), _ = box
    if y1 > SLOT_IDLE_ROW2_Y1_MIN:
        return "mech"
    return "mech" if x1 >= SLOT_IDLE_MECH_X1_MIN else "barracks"


def slot_idle_slot_id(box) -> Optional[str]:
    """Box identity -> slot id (r1c1/r1c2/r1c3/r2c1); None if off-grid."""
    key = (tuple(box[0]), tuple(box[1]))
    for slot_id, b in zip(SLOT_IDLE_SLOT_IDS, SLOT_IDLE_REF_BOXES):
        if (tuple(b[0]), tuple(b[1])) == key:
            return slot_id
    return None


def collect_slot_id(box) -> Optional[str]:
    """Return the supported training-slot id for a collect ROI."""
    key = (tuple(box[0]), tuple(box[1]))
    for slot_id, candidate in zip(COLLECT_SLOT_IDS, COLLECT_REF_BOXES):
        if (tuple(candidate[0]), tuple(candidate[1])) == key:
            return slot_id
    return None


# ---------------------------------------------------------------------------
# Helpers for normalized coordinate math (no absolute coords)
# ---------------------------------------------------------------------------

def _ref_center(ref_box) -> Tuple[float, float]:
    """Center of ref_box in normalized (x_frac, y_frac)."""
    (x1, y1), (x2, y2) = ref_box
    return ((x1 + x2) / 2.0, (y1 + y2) / 2.0)


def _strip_absolute(ref_box, offset_frac: Tuple[float, float], wh: Tuple[int, int], anchor: Optional[AnchorType] = None) -> Tuple[int, int]:
    """
    Compute absolute pixel from relative offset inside ref_box.

    ref_box: ((x1,y1),(x2,y2)) normalized
    offset_frac: (x_frac, y_frac) inside strip (0..1)
    wh: (W, H) screenshot size (or shape w,h)
    Returns (x_px, y_px)
    """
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


def _center_absolute(ref_box, wh: Tuple[int, int], anchor: Optional[AnchorType] = None) -> Tuple[int, int]:
    W, H = wh
    if H == 652:
        (x1, y1), (x2, y2) = ref_box
        cx = (x1 + x2) / 2.0
        cy = (y1 + y2) / 2.0
        return int(cx * W), int(cy * H)
    else:
        return adapt_box_center(ref_box, W, H, anchor=anchor)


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
        self.name = name
        if "ref_box" in data:
            self.ref_box = data["ref_box"]
            self.boxes = data
        else:
            raise ValueError(f"No ref_box in {pickle_path}")
        self.anchor = get_anchor_for_frame(self.name, self.ref_box)
        # pattern crop: already correct; keep as ref_pattern
        self.ref_pattern = self.pattern
        # Multi-position search (frame_collect_button only): thu-nhan badge
        # sits at a different column per facility; alt boxes from COLLECT_REF_BOXES.
        # frame_slot_idle deliberately keeps ref_box-only detect(): the multi-box
        # 4-slot grid is exposed via ArmyTask.detect_idle_slot_hits() instead,
        # so callers that click frame.ref_box (live_validation_army) can never
        # receive a score from one slot and click another slot's center.
        self.alt_ref_boxes: List[Tuple[Tuple[float, float], Tuple[float, float]]] = []
        if name == "frame_collect_button":
            self.alt_ref_boxes = [b for b in COLLECT_REF_BOXES if b != self.ref_box]
        # Box that last positively matched (set by detect, cleared on miss).
        # click_center prefers it so collect clicks land on the real thu-nhan.
        self.matched_ref_box: Optional[Tuple[Tuple[float, float], Tuple[float, float]]] = None

    def _match_box(self, screenshot, box, threshold: float) -> Tuple[bool, float]:
        """Crop region around normalized box, match with tolerance for slight shift & color order."""
        if not _HAS_CV2 or self.pattern is None:
            return False, 1.0
        h, w = screenshot.shape[:2]
        if h == 652:
            (x1, y1), (x2, y2) = box
            rx1 = max(0, min(int(x1 * w), w - 1))
            ry1 = max(0, min(int(y1 * h), h - 1))
            rx2 = max(rx1 + 1, min(int(x2 * w), w))
            ry2 = max(ry1 + 1, min(int(y2 * h), h))
            pw = max(6, int(0.015 * w))
            ph = max(6, int(0.015 * h))
        else:
            anchor = getattr(self, "anchor", None) or get_anchor_for_frame(getattr(self, "name", ""), box)
            ((rx1, ry1), (rx2, ry2)) = adapt_box_pixel(box, w, h, anchor=anchor)
            pw = max(20, int(0.015 * w))
            ph = max(20, int(0.015 * h))

        pat = self.ref_pattern
        if pat is None:
            return False, 1.0

        best_score = 1.0
        best_center = None

        # 1. Padded search window around box (allows +/- 8-12px shift on emulator)
        sx1 = max(0, rx1 - pw)
        sy1 = max(0, ry1 - ph)
        sx2 = min(w, rx2 + pw)
        sy2 = min(h, ry2 + ph)
        search_region = screenshot[sy1:sy2, sx1:sx2]

        if search_region.size > 0 and search_region.shape[0] >= pat.shape[0] and search_region.shape[1] >= pat.shape[1]:
            try:
                res1 = cv2.matchTemplate(search_region, pat, cv2.TM_SQDIFF_NORMED)
                min_v, _, min_l, _ = cv2.minMaxLoc(res1)
                if min_v < best_score:
                    best_score = float(min_v)
                    best_center = (sx1 + min_l[0] + pat.shape[1] // 2, sy1 + min_l[1] + pat.shape[0] // 2)
                if len(pat.shape) == 3 and pat.shape[2] == 3:
                    res2 = cv2.matchTemplate(search_region, pat[:, :, ::-1], cv2.TM_SQDIFF_NORMED)
                    min_v2, _, min_l2, _ = cv2.minMaxLoc(res2)
                    if min_v2 < best_score:
                        best_score = float(min_v2)
                        best_center = (sx1 + min_l2[0] + pat.shape[1] // 2, sy1 + min_l2[1] + pat.shape[0] // 2)
            except Exception:
                pass

        # 2. Resized exact crop fallback (backward compatible with small synthetic screenshots)
        region = screenshot[ry1:ry2, rx1:rx2]
        if region.size > 0:
            try:
                reg_resized = region
                if reg_resized.shape[1] != pat.shape[1] or reg_resized.shape[0] != pat.shape[0]:
                    reg_resized = cv2.resize(reg_resized, (pat.shape[1], pat.shape[0]))
                res_crop1 = cv2.matchTemplate(reg_resized, pat, cv2.TM_SQDIFF_NORMED)
                min_c1 = float(res_crop1.min())
                if min_c1 < best_score:
                    best_score = min_c1
                    best_center = (rx1 + rx2) // 2, (ry1 + ry2) // 2
                if len(pat.shape) == 3 and pat.shape[2] == 3:
                    res_crop2 = cv2.matchTemplate(reg_resized, pat[:, :, ::-1], cv2.TM_SQDIFF_NORMED)
                    min_c2 = float(res_crop2.min())
                    if min_c2 < best_score:
                        best_score = min_c2
                        best_center = (rx1 + rx2) // 2, (ry1 + ry2) // 2
            except Exception:
                pass

        if best_score <= threshold:
            self.last_match_center = best_center
            return True, best_score
        else:
            self.last_match_center = None
            return False, best_score

    def detect(self, screenshot, threshold: float = 0.15):
        """BGR true-color detection like entry_recovery.SimpleFrame: no grayscale/RGB/BGR swap.
        Primary ref_box tried first, then alt boxes (barracks/mech columns/rows) in order,
        returns on FIRST hit (backward compatible). Threshold default stays 0.15.
        On miss matched_ref_box is cleared (fail-closed: never claim ready /
        never click thu-nhan without a positive detect on THIS screenshot).
        """
        det, score = self._match_box(screenshot, self.ref_box, threshold)
        if det:
            self.matched_ref_box = self.ref_box
            return True, score
        best = score
        for box in self.alt_ref_boxes:
            d2, s2 = self._match_box(screenshot, box, threshold)
            if d2:
                self.matched_ref_box = box
                return True, s2
            if s2 < best:
                best = s2
        self.matched_ref_box = None
        return False, best

    def detect_all(self, screenshot, threshold: float = 0.15
                   ) -> List[Tuple[Tuple[Tuple[float, float], Tuple[float, float]], float]]:
        """Match ALL boxes in (ref_box + alt_ref_boxes) at <= threshold.

        Returns ordered list of (box, score) positives (ref_box first, then
        alt order). Does NOT mutate matched_ref_box (pure query) - the panel
        can show several thu-nhan badges at once (barracks col + mech col +
        second recruit row); callers that must click all of them use this
        instead of detect() first-hit short-circuit. Fail-closed: only boxes
        positively matching on THIS screenshot are returned.
        """
        hits: List[Tuple[Tuple[Tuple[float, float], Tuple[float, float]], float]] = []
        seen = set()
        boxes = [self.ref_box] + [b for b in self.alt_ref_boxes if b != self.ref_box]
        for box in boxes:
            key = (tuple(box[0]), tuple(box[1]))
            if key in seen:
                continue
            seen.add(key)
            det, score = self._match_box(screenshot, box, threshold)
            if det:
                hits.append((box, score))
        return hits

    def click_center(self, adapter, screenshot) -> bool:
        h, w = screenshot.shape[:2]
        box = self.matched_ref_box if self.matched_ref_box is not None else self.ref_box
        if h == 652:
            cx, cy = _center_absolute(box, (w, h))
        else:
            anchor = getattr(self, "anchor", None) or get_anchor_for_frame(getattr(self, "name", ""), box)
            cx, cy = adapt_box_center(box, w, h, anchor=anchor)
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
        self._last_result: Optional[ArmyTaskResult] = None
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
        self.troop_ledger = None      # troop_check.TroopLedger, set by the adapter
        self.check_troops = None      # goes to the garage and updates the ledger
        self._level_4_too_dear = False
        self._chosen_level: Optional[int] = None
        self.resource_terminated = False
        self.training_slots: List[Dict[str, Any]] = []
        self._facility_context: Optional[str] = None  # "barracks" | "mech"
        self._last_collection_slot_states: Dict[str, ArmySlotState] = {}
        self._last_collect_targets: List[Dict[str, Any]] = []
        self._collection_last_error: Optional[str] = None
        self._skipped_slots: List[str] = []           # slots nobody could read, left alone in this run

        # shared entry-recovery (MAIN_CITY origin) - lazy, cached
        self._entry_recovery: Optional[AdaptiveEntryRecovery] = None
        self._entry_substate: Optional[str] = None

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
        self._last_collection_slot_states.clear()
        self._last_collect_targets.clear()
        self._collection_last_error = None
        self._skipped_slots.clear()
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

    @staticmethod
    def _panel_heading_read(screenshot) -> bool:
        """The two label pictures are small and also match bare city ground (S10+ with the garage in view,
        Farm_Phone_05 2026-12-29), so one heading of the panel must be readable as well."""
        from screen_text import read_text
        text = read_text(screenshot, (0, .15, .65, .65))
        return any(text.find(heading, threshold=.75) for heading in ("chieu mo binh si", "quan ly noi chinh"))

    def _panel_content_present(self, screenshot) -> bool:
        """Panel content evidence when header landmark fails (e.g. transient
        'Chiến lực tăng lên' toast overlays the gear header after collect).

        True when the multi-box 4-slot idle grid OR multi-box thu-nhan collect
        detectors positively match on THIS screenshot. Those card regions sit
        below the toast and only render while the army panel is open — so they
        are valid ARMY_MENU_OPEN evidence and must beat entry_recovery (the
        right side of a panel-open capture still shows Main City, which
        falsely returns MAIN_CITY / ENTRY). Fail-closed: only positive hits
        on the current screenshot count.
        """
        try:
            if self.detect_idle_slot_hits(screenshot):
                return True
            if self.detect_collect_targets(screenshot):
                return True
            if self._is_present("frame_barracks_label", screenshot) and self._is_present("frame_mech_workshop_label", screenshot):
                return self._panel_heading_read(screenshot)
        except Exception:
            return False
        return False

    def _detect_state(self, screenshot) -> ArmyState:
        """
        Detect current state with priority. Fail-closed returns UNKNOWN.
        Priority: RECRUIT_RESOURCE_POPUP > ARMY_DETAIL_OPEN > ARMY_MENU_OPEN
        (header OR panel content) > ENTRY > UNKNOWN.
        ENTRY is defined by EntryRecovery (MAIN_CITY / WORLD_MAP_READY), NOT by
        frame_quick_menu_arrow (arrow is a click target only - its score can be
        > thr 0.15 while clearly at Main City, which caused false UNKNOWN).
        panel_header >> panel content (idle/collect multi) >> entry_recovery:
        a post-collect toast can cover the gear header (score 0.25-0.53 > 0.15)
        while cards remain visible — entry_recovery must NOT win in that case.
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
        # panel content fallback (header occluded by collect toast/banner):
        # multi idle/collect card hits prove the panel is still open and must
        # be checked BEFORE entry_recovery (right side still shows MAIN_CITY).
        if self._panel_content_present(screenshot):
            return ArmyState.ARMY_MENU_OPEN
        # entry via shared EntryRecovery (MAIN_CITY / WORLD_MAP_READY)
        try:
            er_state, _ = self._get_entry_recovery().detect_state(screenshot)
        except Exception:
            er_state = EntryState.UNKNOWN
        if er_state in (EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY):
            self._entry_substate = er_state.value
            return ArmyState.ENTRY
        return ArmyState.UNKNOWN

    def _get_entry_recovery(self) -> AdaptiveEntryRecovery:
        """Lazy-build (and cache) the shared entry recovery for this task.

        Uses adaptive_entry_guard.create_entry_recovery (channel-order-tolerant
        detect; RAM-only B<->R candidate, pattern files untouched). detect_state /
        ensure_entry_state / toggle_entry_state are inherited from EntryRecovery.
        """
        if self._entry_recovery is None:
            self._entry_recovery = create_entry_recovery(
                adapter=self.adapter,
                capture_fn=self._capture,
                sleep_fn=time.sleep,
            )
            # ArmyTask does not load Gather entry frames; let the recovery
            # load its own from patterns/Gather via its constructor pattern_dir.
        return self._entry_recovery

    def _ensure_army_entry(self, screenshot=None) -> bool:
        """
        Entry guard for ArmyTask (origin = MAIN_CITY island).

        Mirrors gather_task._ensure_world_map / monster_task._ensure_world_map:
        detect first; MAIN_CITY -> ok; WORLD_MAP_READY -> toggle (20,622) ->
        re-detect; UNKNOWN -> EntryRecovery.ensure_entry_state(MAIN_CITY, max_attempts=3).
        Fail-closed: returns False if not MAIN_CITY after bounded attempts.
        Any ESC used goes through self.adapter (safety-audited in live_validation).
        """
        recovery = self._get_entry_recovery()
        ss = screenshot if screenshot is not None else self._capture()
        state, _ = recovery.detect_state(ss)

        if state == EntryState.MAIN_CITY:
            self._entry_substate = "MAIN_CITY"
            return True

        if state == EntryState.WORLD_MAP_READY:
            # toggle map_menu island alias (20,622) -> MAIN_CITY, then re-detect
            recovery.toggle_entry_state(EntryState.WORLD_MAP_READY, EntryState.MAIN_CITY)
            ss2 = self._capture()
            state2, _ = recovery.detect_state(ss2)
            if state2 == EntryState.MAIN_CITY:
                self._entry_substate = "MAIN_CITY"
                return True
            # toggle failed -> fall through to bounded recovery below

        # UNKNOWN (or toggle failed): bounded recovery (ESC + Close-X fallback)
        success, final_state = recovery.ensure_entry_state(
            EntryState.MAIN_CITY, max_attempts=3
        )
        if success and final_state == EntryState.MAIN_CITY:
            self._entry_substate = "MAIN_CITY"
            return True
        # fail-closed: verify once more; only MAIN_CITY counts
        ss3 = self._capture()
        state3, _ = recovery.detect_state(ss3)
        self._entry_substate = state3.value
        return state3 == EntryState.MAIN_CITY

    def _recover_to_main_city_best_effort(self) -> bool:
        """
        Best-effort return to MAIN_CITY after a result has been determined
        (terminal / fail-closed paths). Never raises; preserves result codes.
        """
        try:
            recovery = self._get_entry_recovery()
            army_state = self._detect_state(self._capture())
            if army_state in (ArmyState.ARMY_MENU_OPEN, ArmyState.ARMY_DETAIL_OPEN,
                              ArmyState.RECRUIT_RESOURCE_POPUP):
                # _close_army_menu verifies MAIN_CITY via EntryRecovery
                # (incl. bounded ensure_entry_state(MAIN_CITY, max_attempts=2) fallback)
                return self._close_army_menu()
            ok, final_state = recovery.ensure_entry_state(
                EntryState.MAIN_CITY, max_attempts=2
            )
            self._entry_substate = final_state.value
            return bool(ok)
        except Exception as e:
            print(f"[ArmyTask] best-effort MAIN_CITY recovery skipped: {e}")
            return False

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
        anchor = getattr(frame, "anchor", None) or get_anchor_for_frame(frame_name, frame.ref_box)
        x, y = _strip_absolute(frame.ref_box, offset, (w, h), anchor=anchor)
        self.adapter.click(x, y)
        return True

    # -- composite detectors -----------------------------------------------

    def _is_present(self, frame_name: str, screenshot) -> bool:
        f = self.frames.get(frame_name)
        if f is None:
            return False
        det, _ = f.detect(screenshot)
        if det:
            return True
        # Detail screen dynamic strip fallback:
        # In live game, level strip and troop strip have dynamic contents (highlighted
        # active tab, different facility icons, lock badges) which exceed standard 0.15
        # template matching threshold (~0.45-0.75). When positively on Detail screen
        # (back button or recruit button detected), the strip at ref_box is confirmed present.
        if frame_name in ("frame_level_tab_strip", "frame_troop_type_strip_odd", "frame_troop_type_strip_even"):
            back_f = self.frames.get("frame_detail_back_button")
            rec_f = self.frames.get("frame_recruit_button")
            if (back_f and back_f.detect(screenshot)[0]) or (rec_f and rec_f.detect(screenshot)[0]):
                return True
        return False

    def detect_idle_slot_hits(self, screenshot) -> List[Dict[str, Any]]:
        """Per-slot idle detection over the 4-card SLOT_IDLE_REF_BOXES grid.

        Each of the 4 boxes is tested independently on THIS screenshot at
        SLOT_IDLE_MATCH_THRESHOLD (0.16) with x1/y1 section gating; facility
        attribution comes from the grid (r1c1/r1c2 barracks, r1c3/r2c1 mech).
        Returns ordered hits (recruit order r1c1, r1c2, r1c3, r2c1), each
        {"slot", "box", "score", "facility"}. Fail-closed: only boxes
        positively matching on the CURRENT screenshot are returned.
        """
        frame = self.frames.get("frame_slot_idle")
        if frame is None or getattr(frame, "pattern", None) is None:
            return []
        hits: List[Dict[str, Any]] = []
        for slot_id, box in zip(SLOT_IDLE_SLOT_IDS, SLOT_IDLE_REF_BOXES):
            y1n = box[0][1]
            if not (SLOT_IDLE_Y1_MIN <= y1n <= SLOT_IDLE_Y1_MAX):
                continue
            det, score = frame._match_box(screenshot, box, SLOT_IDLE_MATCH_THRESHOLD)
            print(f"[ArmyTask] Idle scan {slot_id} ({SLOT_IDLE_FACILITY[slot_id]}): det={det}, score={score:.4f} (thr={SLOT_IDLE_MATCH_THRESHOLD})")
            if not det:
                continue
            hit = {
                "slot": slot_id,
                "box": box,
                "score": float(score),
                "facility": SLOT_IDLE_FACILITY[slot_id],
            }
            if getattr(frame, "last_match_center", None) is not None:
                hit["center"] = frame.last_match_center
            hits.append(hit)
        return hits

    def detect_idle_slots(self, screenshot) -> List[str]:
        """
        Composite detection per facility over the 4-slot grid (multi-box like
        COLLECT_REF_BOXES). Returns facility ids with >= 1 positively-idle
        slot, in fixed order [barracks, mech].
        Grid path (real multi-box hits): facility attribution comes from the
        SLOT_IDLE grid box identity (r1c1/r1c2 barracks, r1c3/r2c1 mech) +
        the positive idle match on THAT box - sufficient by itself. The
        facility label is OR evidence only (a post-collect toast can cover
        the label region, measured 0.89-1.00 on debug/army_full
        03_after_collect_01/03_collect_stable while idle boxes still hit);
        it is NOT required when box identity is known.
        When no real multi-box hit is found (mocked _is_present / stubbed
        detect on synthetic screenshots), falls back to the original
        label-gated behavior (any label + pattern presence) so existing
        offline tests keep working - the legacy path has NO box identity,
        so the label remains the only attribution evidence there.
        """
        hits = self.detect_idle_slot_hits(screenshot)
        if hits:
            return [fac for fac in ("barracks", "mech")
                    if any(h["facility"] == fac for h in hits)]
        # Legacy/mocked path: no real 4-box hit on this screenshot.
        if not self._is_present("frame_slot_idle", screenshot):
            return []
        result = []
        if self._is_present("frame_barracks_label", screenshot):
            result.append("barracks")
        if self._is_present("frame_mech_workshop_label", screenshot):
            result.append("mech")
        return result

    def detect_collect_targets(self, screenshot) -> List[Dict[str, Any]]:
        """Return positive collect landmarks for the four training slots.

        Each target includes the actual template-match center in device image
        coordinates. r2c3 is deliberately excluded because it is promotion.
        """
        frame = self.frames.get("frame_collect_button")
        if frame is None or getattr(frame, "pattern", None) is None:
            self._last_collect_targets = []
            return []
        targets: List[Dict[str, Any]] = []
        for slot_id, box in zip(COLLECT_SLOT_IDS, COLLECT_REF_BOXES):
            facility = COLLECT_SLOT_FACILITY[slot_id]
            threshold = collect_match_threshold(slot_id, screenshot, self.adapter)
            detected, score = frame._match_box(screenshot, box, threshold)
            print(
                f"[ArmyTask] Facility {facility} slot {slot_id}: "
                f"collect_score={score:.4f} (threshold={threshold}) ROI={box}"
            )
            match_center = getattr(frame, "last_match_center", None)
            if not detected or match_center is None:
                continue
            targets.append({
                "slot": slot_id,
                "box": box,
                "score": float(score),
                "threshold": threshold,
                "facility": facility,
                "match_center": tuple(match_center),
            })
        targets.sort(key=lambda t: (t["box"][0][1], t["box"][0][0]))
        self._last_collect_targets = list(targets)
        return targets

    def detect_ready_slots(self, screenshot) -> List[str]:
        """Return facilities with positive READY slots.

        Per-slot UNKNOWN values remain available in
        ``_last_collection_slot_states`` and are handled as a collection
        failure by ``run_collection``; they are never collapsed to NOT_READY.
        """
        states = self.detect_collection_slot_states(screenshot)
        return [facility for facility in ("barracks", "mech")
                if any(states[slot_id] == ArmySlotState.READY
                       and COLLECT_SLOT_FACILITY[slot_id] == facility
                       for slot_id in COLLECT_SLOT_IDS)]

    def detect_training_slot_hits(self, screenshot) -> List[str]:
        """Return slot ids backed by explicit training-countdown evidence.

        A Phone adapter may provide ``detect_army_training_countdown``.  The
        built-in fallback conservatively recognizes the colon/digit structure
        inside the slot status strip; merely missing collect/idle is never
        enough to call a slot NOT_READY.
        """
        result: List[str] = []
        detector = getattr(self.adapter, "detect_army_training_countdown", None)
        if callable(detector):
            try:
                detected = detector(screenshot, tuple(COLLECT_SLOT_IDS))
                if isinstance(detected, str):
                    detected = [detected]
                result.extend(slot_id for slot_id in (detected or [])
                              if slot_id in COLLECT_SLOT_IDS)
            except Exception as exc:
                print(f"[ArmyTask] countdown detection unavailable: {exc}")
        for slot_id, box in zip(COLLECT_SLOT_IDS, SLOT_IDLE_REF_BOXES):
            if slot_id not in result and (
                self._has_countdown_evidence(screenshot, box)
                or self._has_phone_countdown(screenshot, box)
            ):
                result.append(slot_id)
        return result

    @staticmethod
    def _has_phone_countdown(screenshot, box) -> bool:
        """Recognise a white ``07:21`` / ``01:07:21`` timer on tall phone screens.

        On phones the timer sits up to 14 px above the anchored idle box and its
        colon dots are too faint for the brightness mask, so running trainings
        were reported UNKNOWN and the whole task failed (Farm_Phone_02,
        2026-12-23). Evidence required: a short row of white glyphs of digit
        height, with clear space on both sides and a colon inside it. The other
        captions are coloured ("Thu nhan", "Dang nhan roi") or much wider
        ("Chua xay dung").
        """
        if not _HAS_CV2 or screenshot is None or getattr(screenshot, "ndim", 0) != 3:
            return False
        h, w = screenshot.shape[:2]
        if h == 652:
            return False
        (x1, y1), (x2, _) = adapt_box_pixel(box, w, h, anchor=AnchorType.CENTER)
        roi = screenshot[max(0, y1 - 14):y1 + 14, x1:x2 + 2]
        if roi.shape[0] < 20 or roi.shape[1] < 40:
            return False
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY).astype(int)
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, (0, 0, 150), (179, 60, 255))
        _, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
        glyphs = [tuple(int(v) for v in st[:4]) for st in stats[1:] if 7 <= st[3] <= 10 and st[2] <= 16]
        for _, top, _, _ in glyphs:
            row = [g for g in glyphs if abs(g[1] - top) <= 1]
            left = min(g[0] for g in row)
            right = max(g[0] + g[2] for g in row)
            bottom = max(g[1] + g[3] for g in row)
            if len(row) < 2 or not 20 <= right - left <= 46:
                continue
            line = mask[top:bottom]
            if left < 6 or line[:, :left].any() or line[:, right:].any():
                continue
            for x in range(left + 6, right - 6):
                column = gray[top:bottom, x]
                upper, lower = int(column[2:5].max()), int(column[-3:].max())
                faint = int(column[4:6].min())
                if (min(upper, lower) >= 95 and int(column[0]) <= 75
                        and faint <= min(upper, lower) - 25):
                    return True
        return False

    @staticmethod
    def _reads_countdown(screenshot, slot_id: str) -> bool:
        """Read the caption of a slot the shape checks missed: ``15:12:41`` with touching digits (S10+ 2026-12-29),
        or ``Chưa xây dựng``: a second building a young city does not have yet, so there is nothing to collect."""
        if not _HAS_CV2 or screenshot is None or getattr(screenshot, "ndim", 0) != 3 or screenshot.shape[0] == 652:
            return False
        from screen_text import dark_on_white, read_text
        h, w = screenshot.shape[:2]
        box = dict(zip(COLLECT_SLOT_IDS, SLOT_IDLE_REF_BOXES))[slot_id]
        (x1, y1), (x2, _) = adapt_box_pixel(box, w, h, anchor=AnchorType.CENTER)
        for middle in (13, 20, 4, -5):         # the caption sits lower on the S10+ and higher on the Note10+
            strip = screenshot[max(0, y1 + middle - 10):y1 + middle + 10, max(0, x1 - 6):x2 + 14]
            if strip.shape[0] < 20 or strip.shape[1] < 40:
                continue
            for floor in (120, 90):
                picture = cv2.copyMakeBorder(dark_on_white(strip, floor, 2), 14, 14, 20, 20, cv2.BORDER_CONSTANT, value=(255, 255, 255))
                for scale in (2, 2.5, 3, 3.5):
                    caption = read_text(picture, None, scale)
                    if caption.find("chua xay dung", threshold=.75):
                        return True
                    for line, _box in caption.line_texts():
                        text = line.replace(" ", "").replace("O", "0").replace("o", "0").replace("A", "4")
                        if re.fullmatch(r"\d{1,2}:\d{2}([:.]?\d{2})?", text):
                            return True
        return False

    @staticmethod
    def _has_countdown_evidence(screenshot, box) -> bool:
        """Conservative visual check for a timer such as ``46:13``.

        It requires digit-like foreground components plus two small vertically
        aligned colon dots in the expected status ROI. This avoids classifying
        an arbitrary non-match as training while remaining resolution-safe for
        400x652 and CENTER-anchored 400x822 captures.
        """
        if not _HAS_CV2 or screenshot is None or not hasattr(screenshot, "shape"):
            return False
        h, w = screenshot.shape[:2]
        (x1, y1), (x2, y2) = adapt_box_pixel(
            box, w, h, anchor=AnchorType.CENTER
        )
        roi = screenshot[y1:y2, x1:x2]
        if roi.size == 0 or roi.shape[0] < 5 or roi.shape[1] < 12:
            return False
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        yellow = cv2.inRange(hsv, (12, 70, 120), (45, 255, 255))
        pale = cv2.inRange(hsv, (0, 0, 165), (179, 105, 255))
        mask = cv2.bitwise_or(yellow, pale)
        count, _, stats, centers = cv2.connectedComponentsWithStats(mask, 8)
        components = []
        for index in range(1, count):
            x, y, cw, ch, area = stats[index]
            if 1 <= area <= 80 and cw <= 12 and ch <= roi.shape[0]:
                components.append((x, y, cw, ch, area, centers[index]))
        if len(components) < 5:
            return False
        span = max(c[0] + c[2] for c in components) - min(c[0] for c in components)
        if span < max(12, roi.shape[1] // 4):
            return False
        dots = [c for c in components
                if c[4] <= 16 and c[2] <= 4 and c[3] <= 4]
        for i, first in enumerate(dots):
            fx, fy = first[5]
            for second in dots[i + 1:]:
                sx, sy = second[5]
                if abs(float(fx) - float(sx)) <= 2.0 and 2.0 <= abs(float(fy) - float(sy)) <= 9.0:
                    return True
        return False

    def detect_collection_slot_states(self, screenshot) -> Dict[str, ArmySlotState]:
        """Classify every supported slot from positive UI evidence."""
        targets = self.detect_collect_targets(screenshot)
        ready_ids = {target["slot"] for target in targets}
        idle_ids = {
            hit.get("slot") or slot_idle_slot_id(hit["box"])
            for hit in self.detect_idle_slot_hits(screenshot)
        }
        training_ids = set(self.detect_training_slot_hits(screenshot))
        states: Dict[str, ArmySlotState] = {}
        for slot_id in COLLECT_SLOT_IDS:
            if slot_id in ready_ids:
                states[slot_id] = ArmySlotState.READY
            elif slot_id in idle_ids or slot_id in training_ids or self._reads_countdown(screenshot, slot_id):
                states[slot_id] = ArmySlotState.NOT_READY
            else:
                states[slot_id] = ArmySlotState.UNKNOWN
        self._last_collection_slot_states = states
        return states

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
        for _ in range(3):                   # one look during an animation ended 25 runs on 2027-01-01
            if state != ArmyState.UNKNOWN or self._check_cancel():
                break
            time.sleep(1.0)
            screenshot = self._capture()
            state = self._detect_state(screenshot)
        if state == ArmyState.ARMY_MENU_OPEN:
            return True
        if state == ArmyState.ARMY_DETAIL_OPEN:
            self._press_esc()
            time.sleep(0.8)
            screenshot = self._capture()
            state = self._detect_state(screenshot)
            if state == ArmyState.ARMY_MENU_OPEN:
                return True
        if state != ArmyState.ENTRY:
            return False
        ok = self._click_strip_offset("frame_quick_menu_arrow", (0.90, 0.50), screenshot)
        if not ok:
            return False
        time.sleep(1.0)
        # verify ARMY_MENU_OPEN (gear header or panel content, retry up to 4 times for animation)
        for _ in range(4):
            screenshot2 = self._capture()
            state2 = self._detect_state(screenshot2)
            if state2 == ArmyState.ARMY_MENU_OPEN:
                return True
            time.sleep(0.5)
        return False

    def _click_slot_idle(self, facility: str) -> bool:
        """Click the first positively-idle slot box for this facility.

        Iterates the 4-slot grid in recruit order (barracks r1c1 -> r1c2,
        mech r1c3 -> r2c1) and clicks the FIRST box that matches
        frame_slot_idle on the CURRENT screenshot (fail-closed: never clicks
        a slot without a positive multi-box hit on this shot). Preserves
        facility context and verifies DETAIL open.
        Attribution: a known grid box identity (r1c1/r1c2/r1c3/r2c1 from
        SLOT_IDLE_REF_BOXES) + the positive idle hit ON THAT BOX is
        sufficient; the facility label is OR evidence (post-collect toast
        can cover the label region while the card still matches). The label
        is required ONLY for an ambiguous/unknown box (legacy path with no
        grid identity) - then missing label -> fail-closed False.
        """
        screenshot = self._capture()
        # verify ARMY_MENU_OPEN
        state = self._detect_state(screenshot)
        if state != ArmyState.ARMY_MENU_OPEN:
            return False
        # multi-box: first idle hit for THIS facility in grid/recruit order
        hits = [h for h in self.detect_idle_slot_hits(screenshot)
                if h["facility"] == facility]
        if not hits:
            return False
        order = {sid: i for i, sid in enumerate(SLOT_IDLE_SLOT_IDS)}
        hits.sort(key=lambda h: order.get(
            h.get("slot") or slot_idle_slot_id(h["box"]) or "", len(order)))
        hit = hits[0]
        slot_id = hit.get("slot") or slot_idle_slot_id(hit["box"])
        label_frame = "frame_barracks_label" if facility == "barracks" else "frame_mech_workshop_label"
        label_present = self._is_present(label_frame, screenshot)
        if slot_id is None and not label_present:
            # ambiguous box identity AND no label -> fail-closed
            return False
        # known grid identity + positive idle hit -> sufficient; label (when
        # present) is OR evidence only (post-collect toast can hide it).
        h_px, w_px = screenshot.shape[:2]
        if h_px != 652 and "center" in hit:
            cx, cy = hit["center"]
        else:
            cx, cy = _center_absolute(hit["box"], (w_px, h_px), anchor=AnchorType.CENTER)
        self.adapter.click(cx, cy)
        self._facility_context = facility
        time.sleep(0.8)
        # verify detail open (retry up to 3 times for animation)
        for _ in range(3):
            ss2 = self._capture()
            st2 = self._detect_state(ss2)
            if st2 == ArmyState.ARMY_DETAIL_OPEN:
                return True
            time.sleep(0.5)
        return False

    def _level_for(self, wanted: int, screenshot) -> int:
        """Level to train in the open building: never a locked one, and Lv.4 as soon as it is open when asked for."""
        limit = open_troop_level(screenshot)
        if limit is None or wanted > 4:
            return wanted
        return 4 if limit == 4 and _as_bool(self.config.auto_level_4) and not self._level_4_too_dear else min(wanted, limit)

    def _select_level(self, target_level: int, screenshot=None) -> Tuple[bool, Optional[str]]:
        """
        Level reset protocol: click Level2 tab anchor first, re-detect, then click target level tab.
        Strictly fail-closed if strip not detected.
        """
        if target_level not in LEVEL_STRIP_OFFSETS:
            return False, ArmyErrorCode.ERR_UNKNOWN_STATE.value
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
        target_level = self._chosen_level = self._level_for(target_level, ss2)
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

    def _click_collect(self, facility: str, slot_id: Optional[str] = None) -> bool:
        """Click a verified collect landmark and verify its postcondition.

        The click always uses ``match_center`` from the current screenshot.
        There is intentionally no nominal-ROI-center fallback, even when the
        landmark shifted within the padded Phone search window.
        """
        self._collection_last_error = None
        ss = self._capture()
        state = self._detect_state(ss)
        if state != ArmyState.ARMY_MENU_OPEN:
            return False
        targets = [t for t in self.detect_collect_targets(ss)
                   if t.get("facility") == facility
                   and (slot_id is None or t.get("slot") == slot_id)]
        if not targets:
            return False
        target = targets[0]
        target_slot = target.get("slot") or collect_slot_id(target.get("box"))
        center = target.get("match_center")
        threshold = target.get(
            "threshold",
            collect_match_threshold(target_slot, ss, self.adapter),
        )
        if (target_slot not in COLLECT_SLOT_IDS or center is None
                or float(target.get("score", 1.0)) > float(threshold)):
            return False
        cx, cy = int(center[0]), int(center[1])
        h, w = ss.shape[:2]
        if not (0 <= cx < w and 0 <= cy < h):
            return False
        self.adapter.click(cx, cy)

        for _ in range(3):
            time.sleep(0.8)
            post = self._capture()
            if self._detect_state(post) != ArmyState.ARMY_MENU_OPEN:
                continue
            remaining = self.detect_collect_targets(post)
            idle_slots = {
                hit.get("slot") or slot_idle_slot_id(hit["box"])
                for hit in self.detect_idle_slot_hits(post)
            }
            if (target_slot in idle_slots
                    or not any(t.get("slot") == target_slot for t in remaining)):
                return True

        self._collection_last_error = ArmyErrorCode.ERR_COLLECTION_NOT_VERIFIED.value
        return False

    def _close_army_menu(self) -> bool:
        """Close via map_menu island alias (20,622) derived from patterns/Gather frame_main_city_map_menu click box ((0.0125,0.9387),(0.0875,0.9693)). Panel needs 1.8s to fully retract. Fallback second click same position. Verify via EntryRecovery.detect_state == MAIN_CITY (NOT frame_quick_menu_arrow)."""
        map_menu_box = ((0.0125, 0.9387), (0.0875, 0.9693))
        recovery = self._get_entry_recovery()
        # first attempt: compute click via normalized box center
        ss0 = self._capture()
        h0, w0 = ss0.shape[:2]
        x, y = _center_absolute(map_menu_box, (w0, h0), anchor=AnchorType.BOTTOM)
        self.adapter.click(x, y)
        time.sleep(1.8)  # panel retract fully per user note (island alias)
        ss = self._capture()
        st, _ = recovery.detect_state(ss)
        if st == EntryState.MAIN_CITY and not self._drawer_open(ss):
            self._entry_substate = "MAIN_CITY"
            return True
        # fallback: second click same position (world_map fallback is same alias; world_map uses same island click in practice)
        h, w = ss.shape[:2]
        x2, y2 = _center_absolute(map_menu_box, (w, h), anchor=AnchorType.BOTTOM)
        self.adapter.click(x2, y2)
        time.sleep(1.2)
        ss2 = self._capture()
        st2, _ = recovery.detect_state(ss2)
        if st2 == EntryState.MAIN_CITY and not self._drawer_open(ss2):
            self._entry_substate = "MAIN_CITY"
            return True
        # still not MAIN_CITY -> one final bounded ensure_entry_state
        success, final_state = recovery.ensure_entry_state(
            EntryState.MAIN_CITY, max_attempts=2
        )
        self._entry_substate = final_state.value
        closed = bool(success) and final_state == EntryState.MAIN_CITY
        last = self._capture() if closed else None
        if last is not None and self._drawer_open(last):       # phone 4, 2027-01-01: left open, covered the next task's button
            self.adapter.click(x2, y2)
            time.sleep(1.8)
        return closed

    def _drawer_open(self, screenshot) -> bool:
        """EntryRecovery calls the city with the open drawer MAIN_CITY too."""
        header = self.frames.get("frame_recruit_panel_header")
        return bool(header is not None and header.detect(screenshot)[0]) or self._panel_content_present(screenshot)

    # -- high level flows --------------------------------------------------

    def run_recruitment(self, target_level: Optional[int] = None, troop_slot: Optional[int] = None, close_menu_on_exit: bool = True) -> ArmyTaskResult:
        """
        Recruitment loop: iterates IDLE slots until none or RESOURCE_REQUIRED_NOT_ALLOWED.
        Uses Level reset + troop strip selection + resource popup branch.
        """
        lvl = target_level if target_level is not None else self.config.target_level
        slot = troop_slot if troop_slot is not None else self.config.troop_slot

        # ensure menu open
        if not self._open_army_menu():
            self._recover_to_main_city_best_effort()
            return self._build_result(False, ArmyResultType.FAILED.value, error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value)

        recruited = 0
        wanted = lvl
        best = wanted == 0
        while True:
            if self._check_cancel() or recruited >= 2 * len(SLOT_IDLE_SLOT_IDS):   # a slot that stays idle after a press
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
                self._recover_to_main_city_best_effort()
                return self._build_result(False, ArmyResultType.FAILED.value, error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value)

            # Level, troop type, recruit; a level that cannot be paid for gives way to a cheaper one:
            # the next one down with target_level 0, the level the user chose when auto Lv.4 was too dear.
            ask, self._level_4_too_dear = 4 if best else wanted, False
            while True:
                self._chosen_level = None
                ok, err = self._select_level(ask)
                lvl = self._chosen_level or ask
                if ok:
                    ok, err = self._select_troop_type(lvl, slot)
                if ok and not self._click_recruit():
                    ok, err = False, ArmyErrorCode.ERR_UNKNOWN_STATE.value
                action, err_code = self._handle_resource_popup() if ok else ("failed", err)
                cheaper = lvl - 1 if best else wanted
                if action == "failed":
                    from aoz_desktop.core.debug_frames import save_debug_frame
                    save_debug_frame(self._capture(), "", "army_task", f"level{lvl}_not_recruited")
                # "failed" too: Lv.4 has no recruit button in some open cities (Fig and Apricot, 2027-01-02).
                if action not in ("terminated", "failed") or not 0 < cheaper < lvl:
                    break
                self.resource_terminated, self._level_4_too_dear, ask = False, True, cheaper
                time.sleep(0.5)
            if action in ("failed", "fail_closed"):
                self._press_esc()
                self._recover_to_main_city_best_effort()
                return self._build_result(False, ArmyResultType.FAILED.value, error_code=err_code)
            if action == "terminated":
                # terminated RESOURCE_REQUIRED_NOT_ALLOWED - best-effort return to
                # MAIN_CITY (result code preserved; recovery after result determined)
                self._recover_to_main_city_best_effort()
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
            # Multi-box 4-slot idle (any of r1c1/r1c2/r1c3/r2c1) OR legacy
            # single-box presence - training requires NO idle anywhere.
            idle_present = (bool(self.detect_idle_slot_hits(ss_after))
                            or self._is_present("frame_slot_idle", ss_after))
            # Multi-box thu-nhan too (e.g. only row2-col3 badge, score 0.1574
            # > legacy 0.15 single-box detect) OR legacy single-box detect.
            ready_present = (bool(self.detect_collect_targets(ss_after))
                             or self._is_present("frame_collect_button", ss_after))
            popup_present = self._is_present("frame_resource_popup", ss_after)
            inferred = self.infer_training(facility_certain, slot_normal, idle_present, ready_present, popup_present)
            # Recruit button clicked and confirmed without resource popup termination:
            recruited += 1
            self.recruited_count = recruited
            self.training_slots.append({"facility": facility, "level": lvl, "slot": slot})

        # close menu
        if close_menu_on_exit:
            self._close_army_menu()
        if self.resource_terminated:
            return self._build_result(False, ArmyResultType.RESOURCE_REQUIRED_NOT_ALLOWED.value, error_code=ArmyErrorCode.ERR_RESOURCE_REQUIRED_NOT_ALLOWED.value)
        return self._build_result(True, ArmyResultType.SUCCESS.value)

    COLLECTION_UNKNOWN_RESCANS = 2
    # The point ribbon of an event slides over the status line of the whole top row after a claim. Farm,
    # 2027-01-02: gone 4 to 7.5 s later, when the bot had given up after 4.5 s. One look takes 1.5 to 2 s.
    COLLECTION_RIBBON_RESCANS = 8
    TOP_ROW_SLOTS = frozenset({"r1c1", "r1c2", "r1c3"})

    def run_collection(self, close_menu_on_exit: bool = True, again: bool = False) -> ArmyTaskResult:
        """Troop Collection: per READY slot click collect_button -> IDLE until none LEFT.

        again: a second pass of the same run, its claims are added to the first ones.
        """
        if not self._open_army_menu():
            self._recover_to_main_city_best_effort()
            return self._build_result(False, ArmyResultType.FAILED.value, error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value)
        collected = self.collected_count if again else 0
        unknown_rescans = 0
        self._skipped_slots = []
        while True:
            if self._check_cancel():
                return self._build_result(
                    False, ArmyResultType.FAILED.value,
                    error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value,
                )
            ss = self._capture()
            state = self._detect_state(ss)
            if state != ArmyState.ARMY_MENU_OPEN:
                self._recover_to_main_city_best_effort()
                return self._build_result(
                    False, ArmyResultType.FAILED.value,
                    error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value,
                )
            slot_states = self.detect_collection_slot_states(ss)
            ready_slot = next(
                (slot_id for slot_id in COLLECT_SLOT_IDS
                 if slot_states[slot_id] == ArmySlotState.READY),
                None,
            )
            if ready_slot is None:
                unknown_slots = [slot_id for slot_id, slot_state in slot_states.items()
                                 if slot_state == ArmySlotState.UNKNOWN]
                if unknown_slots:
                    print(f"[ArmyTask] Collection UNKNOWN slots: {unknown_slots}")
                    # Right after a claim the reward toast hides the top row for
                    # a moment (Farm_Phone_03, 2026-12-23): read again first.
                    covered = self.TOP_ROW_SLOTS <= set(unknown_slots) < set(COLLECT_SLOT_IDS)
                    if unknown_rescans < (self.COLLECTION_RIBBON_RESCANS if covered else self.COLLECTION_UNKNOWN_RESCANS):
                        unknown_rescans += 1
                        time.sleep(1.0)
                        continue
                    if len(unknown_slots) < len(COLLECT_SLOT_IDS):
                        self._skip_slots(unknown_slots, ss)       # one odd slot does not stop the others
                        break
                    self._recover_to_main_city_best_effort()
                    return self._build_result(
                        False,
                        ArmyResultType.FAILED.value,
                        error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value,
                    )
                break
            facility = COLLECT_SLOT_FACILITY[ready_slot]
            ok = self._click_collect(facility, slot_id=ready_slot)
            if not ok:
                self._recover_to_main_city_best_effort()
                if self._collection_last_error == ArmyErrorCode.ERR_COLLECTION_NOT_VERIFIED.value:
                    return self._build_result(
                        False,
                        ArmyResultType.COLLECTION_NOT_VERIFIED.value,
                        error_code=ArmyErrorCode.ERR_COLLECTION_NOT_VERIFIED.value,
                    )
                return self._build_result(
                    False,
                    ArmyResultType.FAILED.value,
                    error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value,
                )
            collected += 1
            self.collected_count = collected
            unknown_rescans = 0
        if close_menu_on_exit:
            self._close_army_menu()
        return self._build_result(True, (ArmyResultType.PARTIAL_SUCCESS if self._skipped_slots else ArmyResultType.SUCCESS).value)

    def _skip_slots(self, slots: List[str], screenshot) -> None:
        self._skipped_slots = list(slots)
        from aoz_desktop.core.debug_frames import save_debug_frame
        save_debug_frame(screenshot, "", "army_task", "unknown_slot_" + "_".join(slots))

    def _skipped_text(self) -> str:
        names = ", ".join(SLOT_NAMES[slot_id] for slot_id in self._skipped_slots)
        return f", bỏ qua ô không nhận ra: {names}" if names else ""

    def run(self, target_level: Optional[int] = None, troop_slot: Optional[int] = None) -> ArmyTaskResult:
        """
        Unified run: collection first, then recruitment.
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

        # Entry guard: detect WHERE the game is first; recover to MAIN_CITY
        # origin (bounded EntryRecovery) or fail-closed before any action.
        if not self._ensure_army_entry():
            self.lifecycle_state = "FAILED"
            return self._build_result(
                False, ArmyResultType.FAILED.value,
                error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value,
            )

        # 1. Collection phase FIRST: collect all ready troops (keep menu open)
        col_result = self.run_collection(close_menu_on_exit=False)

        # Collection is a safety gate. UNKNOWN or an unverified click must not
        # be swallowed into recruitment/COMPLETED.
        if not col_result.success:
            self.lifecycle_state = "FAILED"
            self._last_result = col_result
            return col_result

        if self.config.collect_only:
            self._close_army_menu()
            self.lifecycle_state = "COMPLETED"
            self._last_result = col_result
            return col_result

        enough, checked = _as_bool(self.config.troops_full), False
        if (_as_bool(self.config.stop_when_full) and self.troop_ledger is not None and callable(self.check_troops)
                and self.troop_ledger.is_due(self.collected_count)):
            checked = True
            self._close_army_menu()
            self.check_troops()
            enough = self.troop_ledger.enough()
            if self._check_cancel() or not self._ensure_army_entry():
                self.lifecycle_state = "FAILED"
                self._last_result = self._build_result(False, ArmyResultType.FAILED.value,
                                                       error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value)
                return self._last_result
            if self._skipped_slots:                  # a minute has passed: what covered them is gone
                col_result = self.run_collection(close_menu_on_exit=enough, again=True)
                if not col_result.success:
                    self.lifecycle_state = "FAILED"
                    self._last_result = col_result
                    return col_result
        if _as_bool(self.config.stop_when_full) and enough:
            if not checked:                          # after a check the menu is closed already
                self._close_army_menu()
            self.lifecycle_state = "COMPLETED"
            col_result.summary = (f"Đã đủ quân cho các xe: thu {self.collected_count} lượt lính huấn luyện xong, "
                                  "không tuyển thêm. Xem lại ở Xưởng xe sau 7 ngày hoặc khi Xưởng xe lên cấp."
                                  + self._skipped_text())
            self._last_result = col_result
            return col_result

        # 2. Recruitment phase SECOND: recruit all idle facilities (including freshly collected)
        rec_result = self.run_recruitment(target_level=target_level, troop_slot=troop_slot, close_menu_on_exit=True)

        total_recruited = self.recruited_count
        total_collected = self.collected_count
        summary = f"Recruited {total_recruited}, Collected {total_collected}" + self._skipped_text()
        if self.resource_terminated:
            summary += " , terminated RESOURCE_REQUIRED_NOT_ALLOWED"

        if rec_result.result_type == ArmyResultType.RESOURCE_REQUIRED_NOT_ALLOWED.value:
            self.lifecycle_state = "COMPLETED"
            return ArmyTaskResult(
                success=False,
                result_type=ArmyResultType.RESOURCE_REQUIRED_NOT_ALLOWED.value,
                recruited_count=total_recruited,
                collected_count=total_collected,
                resource_terminated=True,
                training_slots=list(self.training_slots),
                summary=summary,
                error_code=ArmyErrorCode.ERR_RESOURCE_REQUIRED_NOT_ALLOWED.value,
            )

        success = (total_recruited > 0 or total_collected > 0) or (col_result.success and rec_result.success)
        self.lifecycle_state = "COMPLETED" if success else "FAILED"
        res = ArmyTaskResult(
            success=success,
            result_type=ArmyResultType.SUCCESS.value if (col_result.success and rec_result.success and not self._skipped_slots) else ArmyResultType.PARTIAL_SUCCESS.value,
            recruited_count=total_recruited,
            collected_count=total_collected,
            resource_terminated=self.resource_terminated,
            training_slots=list(self.training_slots),
            summary=summary,
            error_code=rec_result.error_code or col_result.error_code,
        )
        self._last_result = res
        return res

    def _build_result(self, success: bool, result_type: str, error_code: Optional[str] = None) -> ArmyTaskResult:
        return ArmyTaskResult(
            success=success,
            result_type=result_type,
            recruited_count=self.recruited_count,
            collected_count=self.collected_count,
            resource_terminated=self.resource_terminated,
            training_slots=list(self.training_slots),
            summary=f"Recruited {self.recruited_count}, Collected {self.collected_count}" + (f", terminated {result_type}" if self.resource_terminated else "") + self._skipped_text(),
            error_code=error_code,
        )

    def last_result(self) -> Optional[ArmyTaskResult]:
        """Return the result of the last execution."""
        return self._last_result

    def status(self) -> Dict[str, Any]:
        """Return standardized status telemetry conforming to ADR-0005."""
        return {
            "state": self.lifecycle_state,
            "progress": {
                "recruited_count": self.recruited_count,
                "collected_count": self.collected_count,
            },
            "training_slots": list(self.training_slots),
            "cancelled": self._cancelled,
            "stopped": self._stopped,
        }

    # -- config schema exposure ---------------------------------------------

    @staticmethod
    def config_schema() -> Dict[str, Any]:
        return {
            "target_level": {"type": "integer", "default": 1, "minimum": 0, "maximum": 6, "enum": [0, 1, 2, 3, 4, 5, 6], "description": ""},
            "troop_slot": {"type": "integer", "default": 1, "minimum": 1, "maximum": 2, "enum": [1, 2], "description": ""},
            "use_resources": {"type": "boolean", "default": False, "description": ""},
            "auto_level_4": {"type": "boolean", "default": False, "description": ""},
        }
