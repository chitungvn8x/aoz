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

from entry_recovery import EntryState
from adaptive_entry_guard import AdaptiveEntryRecovery, create_entry_recovery

# ---------------------------------------------------------------------------
# Config / Contract
# ---------------------------------------------------------------------------

@dataclass
class ArmyConfig:
    """Application-contract config_schema. use_resources default false."""
    use_resources: bool = False
    target_level: int = 1  # 1..4
    troop_slot: int = 1    # 1..2
    collect_only: bool = False
    screenshot_dir: Optional[str] = None

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ArmyConfig":
        use_resources = d.get("use_resources", False)
        target_level = d.get("target_level", 1)
        troop_slot = d.get("troop_slot", 1)
        collect_only = d.get("collect_only", False)
        if not isinstance(use_resources, bool):
            raise ValueError("use_resources must be a strict boolean (true or false)")
        if isinstance(target_level, bool) or not isinstance(target_level, int) or target_level not in range(1, 5):
            raise ValueError("target_level must be an integer from 1 through 4")
        if isinstance(troop_slot, bool) or not isinstance(troop_slot, int) or troop_slot not in (1, 2):
            raise ValueError("troop_slot must be integer 1 or 2")
        if not isinstance(collect_only, bool):
            raise ValueError("collect_only must be a strict boolean (true or false)")
        return cls(
            use_resources=use_resources,
            target_level=target_level,
            troop_slot=troop_slot,
            collect_only=collect_only,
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
                            if v not in ("true", "false"):
                                raise ValueError("use_resources must be true or false")
                            data[k] = v == "true"
                        elif k in ("target_level", "troop_slot"):
                            try:
                                data[k] = int(v)
                            except ValueError as exc:
                                raise ValueError(f"{k} must be an integer") from exc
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


class ArmySlotState(Enum):
    """Fail-closed classification for an individual army-panel slot."""
    READY = "READY"
    NOT_READY = "NOT_READY"
    UNKNOWN = "UNKNOWN"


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
    ERR_INVALID_CONFIG = "ERR-INVALID-CONFIG"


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
#   row2 col3 is soldier promotion, not a training facility. It is excluded
#     even when its badge resembles the collection pattern.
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
# Boxes with x1 >= this bound are the mech column (col3 x1 = 0.4625).
# Facility attribution uses facility_from_box() (same 4-slot grid as
# slot-idle: y1>0.30 => row2 mech e.g. row2 col1/col3 badges, else
# x1>=0.4 => col3 mech) - identical results for every box currently in
# COLLECT_REF_BOXES (r2c1 mech is identified by the y1 gate).
COLLECT_MECH_X1_MIN = 0.4
# Collect-specific match threshold: the row2-col3 thu-nhan measures 0.1574
# (helmet/arrow background) while the nearest NON-target green badge measures
# 0.2093 and entry/close negatives >= 0.33. 0.16 admits all THREE real
# thu-nhan badges with >= 0.049 margin to the nearest wrong-click candidate
# (fail-closed preserved). ArmyFrame.detect()/detect_all() defaults stay 0.15
# for backward compatibility; only detect_collect_targets() passes 0.16.
COLLECT_MATCH_THRESHOLD = 0.16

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

    x1/y1 gating on the approved 4-slot card grid: y1 > 0.30 => row2 mech
    r2c1; otherwise x1 >= 0.4 => row1 mech r1c3, else barracks r1c1/r1c2.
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


# ---------------------------------------------------------------------------
# Helpers for normalized coordinate math (no absolute coords)
# ---------------------------------------------------------------------------

ARMY_CANONICAL_WIDTH = 400
ARMY_CANONICAL_HEIGHT = 652
PHONE07_UI_SCALE = 13.0 / 12.0
PHONE07_UI_TOP = 88.0


def _army_canvas_geometry(wh: Tuple[int, int]) -> Tuple[float, float]:
    """Return (Army UI scale, top offset) for the current viewport.

    Army landmarks were authored on 400x652.  Phone 07 uses a measured,
    uniformly scaled overlay layout inside its 400x844 viewport.  This mapping
    preserves the authored geometry instead of stretching by full-screen
    normalized fractions.
    """
    W, H = wh
    if W == 400 and H == 844:
        # Measured on Phone 07: native Army landmarks are uniformly 13/12
        # larger than their 400x652 templates, with the overlay origin at y=88.
        return PHONE07_UI_SCALE, PHONE07_UI_TOP
    if W == ARMY_CANONICAL_WIDTH and H == ARMY_CANONICAL_HEIGHT:
        return 1.0, 0.0
    scale = W / float(ARMY_CANONICAL_WIDTH)
    canvas_h = ARMY_CANONICAL_HEIGHT * scale
    return scale, max(0.0, (H - canvas_h) / 2.0)


def _army_box_pixels(ref_box, wh: Tuple[int, int]) -> Tuple[int, int, int, int]:
    """Map a canonical normalized Army box into the current viewport."""
    (x1, y1), (x2, y2) = ref_box
    W, H = wh
    scale, top = _army_canvas_geometry(wh)
    rx1 = max(0, min(int(x1 * ARMY_CANONICAL_WIDTH * scale), W - 1))
    ry1 = max(0, min(int(top + y1 * ARMY_CANONICAL_HEIGHT * scale), H - 1))
    rx2 = max(rx1 + 1, min(int(x2 * ARMY_CANONICAL_WIDTH * scale), W))
    ry2 = max(ry1 + 1, min(int(top + y2 * ARMY_CANONICAL_HEIGHT * scale), H))
    return rx1, ry1, rx2, ry2


def _phone07_frame_box_pixels(frame_name: str, ref_box) -> Tuple[int, int, int, int]:
    """Frame-aware Phone 07 mapping measured from live 400x844 evidence."""
    (x1, y1), (x2, y2) = ref_box
    scale = PHONE07_UI_SCALE

    if frame_name in ("frame_detail_back_button", "frame_level_tab_strip"):
        # Detail navigation is top-anchored below the 40px system/game inset.
        left = x1 * ARMY_CANONICAL_WIDTH * scale
        right = x2 * ARMY_CANONICAL_WIDTH * scale
        top_offset = 40.0
    elif frame_name in ("frame_troop_type_strip_odd", "frame_troop_type_strip_even"):
        # Troop selectors are scaled around the horizontal center and live in
        # the bottom-anchored detail-control region.
        left = 200.0 + (x1 * ARMY_CANONICAL_WIDTH - 200.0) * scale
        right = 200.0 + (x2 * ARMY_CANONICAL_WIDTH - 200.0) * scale
        top_offset = 137.0
    elif frame_name == "frame_recruit_button":
        # Recruit is right-anchored in the same detail-control region.
        left = 400.0 - (400.0 - x1 * ARMY_CANONICAL_WIDTH) * scale
        right = 400.0 - (400.0 - x2 * ARMY_CANONICAL_WIDTH) * scale
        top_offset = 137.0
    elif frame_name in ("frame_resource_popup", "frame_resource_popup_confirm"):
        # Resource dialog is a centered overlay.  It is detection-only in the
        # strict no-resource flow; confirm is never clicked.
        left = 200.0 + (x1 * ARMY_CANONICAL_WIDTH - 200.0) * scale
        right = 200.0 + (x2 * ARMY_CANONICAL_WIDTH - 200.0) * scale
        top_offset = PHONE07_UI_TOP
    else:
        return _army_box_pixels(ref_box, (400, 844))

    top = top_offset + y1 * ARMY_CANONICAL_HEIGHT * scale
    bottom = top_offset + y2 * ARMY_CANONICAL_HEIGHT * scale
    return (max(0, int(left)), max(0, int(top)),
            min(400, int(right)), min(844, int(bottom)))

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
    # X remains normalized to width; Y remains on the centered 400x652 Army
    # canvas when the physical viewport is taller (e.g. Phone 07 at 400x844).
    ax = x1 + (x2 - x1) * ox
    ay = y1 + (y2 - y1) * oy
    W, H = wh
    scale, top = _army_canvas_geometry(wh)
    return (int(ax * ARMY_CANONICAL_WIDTH * scale),
            int(top + ay * ARMY_CANONICAL_HEIGHT * scale))


def _center_absolute(ref_box, wh: Tuple[int, int]) -> Tuple[int, int]:
    (x1, y1), (x2, y2) = ref_box
    cx = (x1 + x2) / 2.0
    cy = (y1 + y2) / 2.0
    W, H = wh
    scale, top = _army_canvas_geometry(wh)
    return (int(cx * ARMY_CANONICAL_WIDTH * scale),
            int(top + cy * ARMY_CANONICAL_HEIGHT * scale))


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
            self.name = name
            self.ref_box = data["ref_box"]
            self.boxes = data
        else:
            raise ValueError(f"No ref_box in {pickle_path}")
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
        self.matched_pixel_box: Optional[Tuple[int, int, int, int]] = None

    def _match_box(self, screenshot, box, threshold: float) -> Tuple[bool, float]:
        """Crop one normalized box, resize to pattern, BGR TM_SQDIFF_NORMED."""
        if not _HAS_CV2 or self.pattern is None:
            return False, 1.0
        h, w = screenshot.shape[:2]
        rx1, ry1, rx2, ry2 = (_phone07_frame_box_pixels(self.name, box)
                              if (w, h) == (400, 844)
                              else _army_box_pixels(box, (w, h)))
        phone07_layout = (w, h) == (400, 844)
        if phone07_layout:
            # Search only a four-pixel registration margin around the known
            # box.  Phone 07 renders the same landmark at 13/12 scale; matching
            # the scaled pattern avoids destructive downsampling of live text.
            margin = 12 if self.name.startswith(("frame_detail", "frame_level", "frame_troop", "frame_recruit_button")) else 4
            sx1, sy1 = max(0, rx1 - margin), max(0, ry1 - margin)
            sx2, sy2 = min(w, rx2 + margin), min(h, ry2 + margin)
            region = screenshot[sy1:sy2, sx1:sx2]
            target_w = max(1, round(self.ref_pattern.shape[1] * PHONE07_UI_SCALE))
            target_h = max(1, round(self.ref_pattern.shape[0] * PHONE07_UI_SCALE))
            match_pattern = cv2.resize(
                self.ref_pattern, (target_w, target_h), interpolation=cv2.INTER_LINEAR
            )
        else:
            region = screenshot[ry1:ry2, rx1:rx2]
            match_pattern = self.ref_pattern
        if region.size == 0:
            return False, 1.0
        try:
            if not phone07_layout and (region.shape[1] != self.ref_pattern.shape[1]
                                       or region.shape[0] != self.ref_pattern.shape[0]):
                region = cv2.resize(region, (self.ref_pattern.shape[1], self.ref_pattern.shape[0]))
            if region.shape[1] < match_pattern.shape[1] or region.shape[0] < match_pattern.shape[0]:
                return False, 1.0
            res = cv2.matchTemplate(region, match_pattern, cv2.TM_SQDIFF_NORMED)
            min_val, _, min_loc, _ = cv2.minMaxLoc(res)
            score = float(min_val)
            detected = score <= threshold
            if detected:
                if phone07_layout:
                    px1 = sx1 + min_loc[0]
                    py1 = sy1 + min_loc[1]
                    self.matched_pixel_box = (
                        px1, py1,
                        px1 + match_pattern.shape[1],
                        py1 + match_pattern.shape[0],
                    )
                else:
                    self.matched_pixel_box = (rx1, ry1, rx2, ry2)
            return detected, score
        except Exception:
            return False, 1.0

    def detect(self, screenshot, threshold: float = 0.15):
        """BGR true-color detection like entry_recovery.SimpleFrame: no grayscale/RGB/BGR swap.
        Primary ref_box tried first, then alt boxes (barracks/mech columns/rows) in order,
        returns on FIRST hit (backward compatible). Threshold default stays 0.15.
        On miss matched_ref_box is cleared (fail-closed: never claim ready /
        never click thu-nhan without a positive detect on THIS screenshot).
        """
        effective_threshold = threshold
        if screenshot is not None and screenshot.shape[:2] == (844, 400):
            if self.name == "frame_level_tab_strip" and threshold == 0.15:
                # Live Phone 07: selected Level 1 = 0.1812; selected Level 2
                # negative = 0.4145 in the same tightly bounded top-strip ROI.
                effective_threshold = 0.20
            elif self.name in ("frame_troop_type_strip_odd", "frame_troop_type_strip_even") and threshold == 0.15:
                # Account-specific unit glyphs vary inside the stable blue/gray
                # two-selector structure (measured positive <= 0.2454).
                effective_threshold = 0.25
        det, score = self._match_box(screenshot, self.ref_box, effective_threshold)
        if det:
            self.matched_ref_box = self.ref_box
            return True, score
        best = score
        for box in self.alt_ref_boxes:
            d2, s2 = self._match_box(screenshot, box, effective_threshold)
            if d2:
                self.matched_ref_box = box
                return True, s2
            if s2 < best:
                best = s2
        self.matched_ref_box = None
        self.matched_pixel_box = None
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
        if (w, h) == (400, 844) and self.matched_pixel_box is not None:
            x1, y1, x2, y2 = self.matched_pixel_box
            cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        elif (w, h) == (400, 844):
            x1, y1, x2, y2 = _phone07_frame_box_pixels(self.name, box)
            cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
        else:
            cx, cy = _center_absolute(box, (w, h))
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
        self._last_result: Optional[ArmyTaskResult] = None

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
        self._slot_context: Optional[str] = None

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
        config_error = self._config_error()
        if config_error:
            print(f"[ArmyTask] invalid configuration: {config_error}")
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
        self._slot_context = None
        self._cancelled = False
        self._stopped = False
        self._last_result = None
        self.lifecycle_state = "READY"

    def _config_error(self, target_level: Optional[int] = None,
                      troop_slot: Optional[int] = None) -> Optional[str]:
        level = self.config.target_level if target_level is None else target_level
        slot = self.config.troop_slot if troop_slot is None else troop_slot
        if not isinstance(self.config.use_resources, bool):
            return "use_resources must be a strict boolean"
        if isinstance(level, bool) or not isinstance(level, int) or level not in range(1, 5):
            return "target_level must be an integer from 1 through 4"
        if isinstance(slot, bool) or not isinstance(slot, int) or slot not in (1, 2):
            return "troop_slot must be integer 1 or 2"
        return None

    def status(self) -> Dict[str, Any]:
        """Return structured, read-only lifecycle telemetry (ADR-0005)."""
        return {
            "state": self.lifecycle_state,
            "recruited_count": self.recruited_count,
            "collected_count": self.collected_count,
            "resource_terminated": self.resource_terminated,
            "screenshot_count": self.screenshot_count,
            "last_error": self._last_result.error_code if self._last_result else None,
        }

    def last_result(self) -> Optional[ArmyTaskResult]:
        return self._last_result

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
        if (w, h) == (400, 844):
            pixel_box = frame.matched_pixel_box
            if pixel_box is None:
                pixel_box = _phone07_frame_box_pixels(frame_name, frame.ref_box)
            x1, y1, x2, y2 = pixel_box
            x = int(x1 + (x2 - x1) * offset[0])
            y = int(y1 + (y2 - y1) * offset[1])
        else:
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
            if not det:
                continue
            hits.append({
                "slot": slot_id,
                "box": box,
                "score": float(score),
                "facility": SLOT_IDLE_FACILITY[slot_id],
            })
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
        """Ordered list of ALL positive thu-nhan collect targets on screenshot.

        Uses ArmyFrame.detect_all at COLLECT_MATCH_THRESHOLD (0.16, measured
        margin: real badges 0.0714/0.0949/0.1062 vs nearest non-target 0.2093
        and entry/close negatives >= 0.33). Facility attribution via
        facility_from_box() - the SAME 4-slot grid as slot-idle (y1 > 0.30 =>
        row2 mech r2c1; row1 x1 >= 0.4 => col3 mech; else
        barracks col1/col2). Sorted reading-order (row then column).
        Each target: {"box": normalized, "score": float, "facility": str}.
        Fail-closed: only boxes positively matching on THIS screenshot.
        """
        frame = self.frames.get("frame_collect_button")
        if frame is None:
            return []
        hits = frame.detect_all(screenshot, threshold=COLLECT_MATCH_THRESHOLD)
        targets: List[Dict[str, Any]] = []
        for box, score in hits:
            facility = facility_from_box(box)
            targets.append({"box": box, "score": float(score), "facility": facility})
        targets.sort(key=lambda t: (t["box"][0][1], t["box"][0][0]))
        return targets

    def classify_collect_slot(self, screenshot, box) -> ArmySlotState:
        """Classify one of the four approved collection slots."""
        if box not in COLLECT_REF_BOXES:
            return ArmySlotState.UNKNOWN
        if self._detect_state(screenshot) != ArmyState.ARMY_MENU_OPEN:
            return ArmySlotState.UNKNOWN
        boxes = [target["box"] for target in self.detect_collect_targets(screenshot)]
        return ArmySlotState.READY if box in boxes else ArmySlotState.NOT_READY

    def detect_ready_slots(self, screenshot) -> List[str]:
        """Composite READY: multi thu-nhan hits -> facilities (grid identity).

        Uses detect_collect_targets (multi-box, not first-hit-only) so every
        facility with >= 1 positive thu-nhan hit is included. Grid path: each
        target box identity is KNOWN (it came from COLLECT_REF_BOXES) and
        facility_from_box() attributes it on the same 4-slot grid as
        slot-idle - sufficient attribution by itself; the facility label is
        OR evidence only (post-collect toast covers both labels, measured
        0.89-1.00 on debug/army_full 03_after_collect_* while badges still
        match). Fail-closed: only positively-matching boxes on THIS
        screenshot count. Soldier promotion and vehicle/militia badges are
        outside the approved collection slots and are never scanned.
        When no real multi-box hit is found (mocked _is_present / stubbed
        detect on synthetic screenshots), falls back to the original
        label-gated behavior (any label + collect) so existing tests pass -
        the legacy path has no box identity, so the label stays required.
        """
        targets = self.detect_collect_targets(screenshot)
        if targets:
            result: List[str] = []
            for t in targets:
                if t["facility"] not in result:
                    result.append(t["facility"])
            return result
        # Legacy/mocked path: no real collect hit on this screenshot.
        result = []
        has_collect = self._is_present("frame_collect_button", screenshot)
        if not has_collect:
            return []
        frame = self.frames.get("frame_collect_button")
        matched = getattr(frame, "matched_ref_box", None) if frame is not None else None
        if matched is not None:
            if facility_from_box(matched) == "mech":
                if self._is_present("frame_mech_workshop_label", screenshot):
                    result.append("mech")
            else:
                if self._is_present("frame_barracks_label", screenshot):
                    result.append("barracks")
        else:
            if self._is_present("frame_barracks_label", screenshot):
                result.append("barracks")
            if self._is_present("frame_mech_workshop_label", screenshot):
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
        cx, cy = _center_absolute(hit["box"], (w_px, h_px))
        self.adapter.click(cx, cy)
        self._facility_context = facility
        self._slot_context = slot_id
        time.sleep(0.6)
        # verify detail open
        ss2 = self._capture()
        st2 = self._detect_state(ss2)
        return st2 == ArmyState.ARMY_DETAIL_OPEN

    def _select_level(self, target_level: int, screenshot=None) -> Tuple[bool, Optional[str]]:
        """
        Detail Level selection: detect level_tab_strip -> reset to Level 1 ->
        re-detect once -> advance through each level up to the target.
        Returns (success, error_code).
        Fail-closed if the strip is not detected or any step is not clickable.
        """
        if target_level not in (1, 2, 3, 4):
            return False, ArmyErrorCode.ERR_UNKNOWN_STATE.value
        # detect strip
        ss = screenshot if screenshot is not None else self._capture()
        strip_present = self._is_present("frame_level_tab_strip", ss)
        if not strip_present:
            # Phone 07 may enter Detail with Level 2 selected, while the
            # authored strip landmark depicts Level 1 selected.  A positive
            # Detail back landmark plus the exact 400x844 viewport authorizes
            # only the deterministic Level-1 reset click.  The single
            # post-reset re-detection below must then find the Level-1 strip.
            if ss.shape[:2] != (844, 400) or not self._is_present(
                "frame_detail_back_button", ss
            ):
                return False, ArmyErrorCode.ERR_STRIP_NOT_DETECTED.value
        # F2: establish a deterministic baseline at Level 1 first.
        ok = self._click_strip_offset("frame_level_tab_strip", LEVEL_STRIP_OFFSETS[1], ss)
        if not ok:
            return False, ArmyErrorCode.ERR_LEVEL_RESET_FAILED.value
        time.sleep(0.4)
        # re-detect
        ss2 = self._capture()
        if not self._is_present("frame_level_tab_strip", ss2):
            return False, ArmyErrorCode.ERR_STRIP_NOT_DETECTED.value
        # Advance from the known Level-1 baseline one level at a time.  The
        # single re-detection above is the only allowed Level-2 re-detection.
        for level in range(2, target_level + 1):
            if not self._click_strip_offset(
                "frame_level_tab_strip", LEVEL_STRIP_OFFSETS[level], ss2
            ):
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
          no popup -> continue
          popup with either boolean value -> ESC and terminal error
          confirm is never clicked (gold and bag resources are prohibited)
        Returns (next_action, error_code)
          next_action: "continue" | "terminated" | "fail_closed"
        """
        ss = screenshot if screenshot is not None else self._capture()
        popup_present = self._is_present("frame_resource_popup", ss)
        if not popup_present:
            return "continue", None
        # A shortage dialog may spend gold or bag resources. No configuration
        # value authorizes that action; close it and terminate fail-closed.
        self._press_esc()
        self.resource_terminated = True
        return "terminated", ArmyErrorCode.ERR_RESOURCE_REQUIRED_NOT_ALLOWED.value

    def _click_collect(self, facility: str) -> bool:
        """Click collect_button on READY slot composite for this facility.

        Prefers a facility-specific target from detect_collect_targets (multi-
        box: mech has approved r1c3 + r2c1 targets); those boxes
        have KNOWN grid identity so the facility label is OR evidence only
        (post-collect toast covers the labels while badges still match).
        Falls back to first-hit click_center when no real multi-box hit
        (mocked tests / legacy path) - the legacy path has no box identity,
        so the label stays required there (fail-closed).
        """
        ss = self._capture()
        state = self._detect_state(ss)
        if state != ArmyState.ARMY_MENU_OPEN:
            return False
        targets = [t for t in self.detect_collect_targets(ss)
                   if t["facility"] == facility]
        if targets:
            target_box = targets[0]["box"]
            h, w = ss.shape[:2]
            cx, cy = _center_absolute(target_box, (w, h))
            self.adapter.click(cx, cy)
        else:
            # legacy single-box path: label required (no multi-box identity)
            label_frame = "frame_barracks_label" if facility == "barracks" else "frame_mech_workshop_label"
            if not self._is_present(label_frame, ss):
                return False
            if not self._is_present("frame_collect_button", ss):
                return False
            ok = self._click_frame_center("frame_collect_button", ss)
            if not ok:
                return False
            target_box = getattr(self.frames.get("frame_collect_button"), "matched_ref_box", None)
            if target_box is None:
                return False
        time.sleep(0.5)
        after = self._capture()
        if self.classify_collect_slot(after, target_box) != ArmySlotState.NOT_READY:
            return False
        time.sleep(1.5)
        stable = self._capture()
        return self.classify_collect_slot(stable, target_box) == ArmySlotState.NOT_READY

    def _close_army_menu(self) -> bool:
        """Retract via the Note10+ Island Landmark; ESC is forbidden here."""
        recovery = self._get_entry_recovery()
        for delay in (1.8, 1.2):
            self.adapter.click(40, 792)
            time.sleep(delay)
            ss = self._capture()
            st, _ = recovery.detect_state(ss)
            drawer_visible = (self._is_present("frame_recruit_panel_header", ss)
                              or self._panel_content_present(ss)
                              or self._is_present("frame_detail_back_button", ss)
                              or self._is_present("frame_resource_popup", ss))
            if st == EntryState.MAIN_CITY and not drawer_visible:
                self._entry_substate = "MAIN_CITY"
                return True
        return False

    # -- high level flows --------------------------------------------------

    def run_recruitment(self, target_level: Optional[int] = None, troop_slot: Optional[int] = None) -> ArmyTaskResult:
        """
        Recruitment loop: iterates IDLE slots until none or RESOURCE_REQUIRED_NOT_ALLOWED.
        Uses Level reset + troop strip selection + resource popup branch.
        """
        lvl = target_level if target_level is not None else self.config.target_level
        slot = troop_slot if troop_slot is not None else self.config.troop_slot

        config_error = self._config_error(lvl, slot)
        if config_error:
            print(f"[ArmyTask] invalid configuration: {config_error}")
            return self._build_result(False, ArmyResultType.FAILED.value,
                                      ArmyErrorCode.ERR_INVALID_CONFIG.value)

        # ensure menu open
        if not self._open_army_menu():
            self._recover_to_main_city_best_effort()
            return self._build_result(False, ArmyResultType.FAILED.value, error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value)

        recruited = 0
        while True:
            if self._check_cancel():
                break
            ss = self._capture()
            state = self._detect_state(ss)
            if state == ArmyState.UNKNOWN:
                self._recover_to_main_city_best_effort()
                return self._build_result(False, ArmyResultType.FAILED.value,
                                          ArmyErrorCode.ERR_UNKNOWN_STATE.value)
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

            # Level reset + target selection
            ok, err = self._select_level(lvl)
            if not ok:
                # ESC recovery to menu
                self._press_esc()
                self._recover_to_main_city_best_effort()
                return self._build_result(False, ArmyResultType.FAILED.value, error_code=err)

            # Troop selection by parity
            ok2, err2 = self._select_troop_type(lvl, slot)
            if not ok2:
                self._press_esc()
                self._recover_to_main_city_best_effort()
                return self._build_result(False, ArmyResultType.FAILED.value, error_code=err2)

            # Recruit
            if not self._click_recruit():
                self._press_esc()
                self._recover_to_main_city_best_effort()
                return self._build_result(False, ArmyResultType.FAILED.value, error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value)

            # Resource popup branch
            action, err_code = self._handle_resource_popup()
            if action == "fail_closed":
                self._press_esc()
                self._recover_to_main_city_best_effort()
                return self._build_result(False, ArmyResultType.FAILED.value, error_code=err_code)
            if action == "terminated":
                # terminated RESOURCE_REQUIRED_NOT_ALLOWED - best-effort return to
                # MAIN_CITY (result code preserved; recovery after result determined)
                self._recover_to_main_city_best_effort()
                summary = f"Recruited {recruited}, terminated RESOURCE_REQUIRED_NOT_ALLOWED at slot {facility}"
                return self._finalize_result(ArmyTaskResult(
                    success=False,
                    result_type=ArmyResultType.RESOURCE_REQUIRED_NOT_ALLOWED.value,
                    recruited_count=recruited,
                    collected_count=self.collected_count,
                    resource_terminated=True,
                    training_slots=list(self.training_slots),
                    summary=summary,
                    error_code=ArmyErrorCode.ERR_RESOURCE_REQUIRED_NOT_ALLOWED.value,
                ))

            # ESC -> back to menu, infer training
            self._press_esc()
            time.sleep(0.4)
            ss_after = self._capture()
            # Confirm the exact clicked slot left idle/ready state. Other slots
            # may legitimately remain idle and must not invalidate this slot.
            # slot_normal: assume detail back button gone and header present means normal
            facility_certain = self._facility_context is not None
            # after ESC we should be in menu; check slot normal via header present and not popup
            slot_normal = self._is_present("frame_recruit_panel_header", ss_after)
            clicked_slot = self._slot_context
            idle_hits = self.detect_idle_slot_hits(ss_after)
            idle_present = (clicked_slot is None or any(
                hit.get("slot") == clicked_slot for hit in idle_hits))
            ready_targets = self.detect_collect_targets(ss_after)
            ready_present = (clicked_slot is None or any(
                COLLECT_SLOT_IDS[COLLECT_REF_BOXES.index(target["box"])] == clicked_slot
                for target in ready_targets if target["box"] in COLLECT_REF_BOXES))
            popup_present = self._is_present("frame_resource_popup", ss_after)
            inferred = self.infer_training(facility_certain, slot_normal, idle_present, ready_present, popup_present)
            if inferred == "TRAINING":
                recruited += 1
                self.recruited_count = recruited
                self.training_slots.append({"facility": facility, "level": lvl, "slot": slot})
            elif inferred == "UNKNOWN":
                self._recover_to_main_city_best_effort()
                return self._build_result(False, ArmyResultType.FAILED.value,
                                          ArmyErrorCode.ERR_UNKNOWN_STATE.value)

        # close menu; failure to verify retraction is terminal.
        if not self._close_army_menu():
            return self._build_result(False, ArmyResultType.FAILED.value,
                                      ArmyErrorCode.ERR_UNKNOWN_STATE.value)
        if self.resource_terminated:
            return self._build_result(False, ArmyResultType.RESOURCE_REQUIRED_NOT_ALLOWED.value, error_code=ArmyErrorCode.ERR_RESOURCE_REQUIRED_NOT_ALLOWED.value)
        return self._build_result(True, ArmyResultType.SUCCESS.value)

    def run_collection(self) -> ArmyTaskResult:
        """Troop Collection: per READY slot click collect_button -> IDLE until none LEFT."""
        if not self._open_army_menu():
            self._recover_to_main_city_best_effort()
            return self._build_result(False, ArmyResultType.FAILED.value, error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value)
        collected = 0
        while True:
            if self._check_cancel():
                break
            ss = self._capture()
            state = self._detect_state(ss)
            if state == ArmyState.UNKNOWN:
                self._recover_to_main_city_best_effort()
                return self._build_result(False, ArmyResultType.FAILED.value,
                                          ArmyErrorCode.ERR_UNKNOWN_STATE.value)
            if state != ArmyState.ARMY_MENU_OPEN:
                break
            ready = self.detect_ready_slots(ss)
            if not ready:
                break
            facility = ready[0]
            ok = self._click_collect(facility)
            if not ok:
                self._recover_to_main_city_best_effort()
                return self._build_result(False, ArmyResultType.FAILED.value, error_code=ArmyErrorCode.ERR_UNKNOWN_STATE.value)
            collected += 1
            self.collected_count = collected
            time.sleep(0.3)
        if not self._close_army_menu():
            return self._build_result(False, ArmyResultType.FAILED.value,
                                      ArmyErrorCode.ERR_UNKNOWN_STATE.value)
        return self._build_result(True, ArmyResultType.SUCCESS.value)

    def run(self, target_level: Optional[int] = None, troop_slot: Optional[int] = None) -> ArmyTaskResult:
        """
        Unified run: recruitment then collection.
        Entry point for application-contract execute_request: ArmyTask.run
        """
        self.lifecycle_state = "RUNNING"
        config_error = self._config_error(target_level, troop_slot)
        if config_error:
            print(f"[ArmyTask] invalid configuration: {config_error}")
            self.lifecycle_state = "FAILED"
            return self._build_result(False, ArmyResultType.FAILED.value,
                                      ArmyErrorCode.ERR_INVALID_CONFIG.value)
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

        if self.config.collect_only:
            result = self.run_collection()
            self.lifecycle_state = "COMPLETED" if result.success else "FAILED"
            return result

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
        return self._finalize_result(ArmyTaskResult(
            success=col_result.success and rec_result.success,
            result_type=ArmyResultType.SUCCESS.value if (col_result.success and rec_result.success) else ArmyResultType.PARTIAL_SUCCESS.value,
            recruited_count=total_recruited,
            collected_count=total_collected,
            resource_terminated=self.resource_terminated,
            training_slots=list(self.training_slots),
            summary=f"Recruited {total_recruited}, Collected {total_collected}" + (" , terminated RESOURCE_REQUIRED_NOT_ALLOWED" if self.resource_terminated else ""),
        ))

    def _finalize_result(self, result: ArmyTaskResult) -> ArmyTaskResult:
        """Single ADR-0005 terminal-result sink."""
        self._last_result = result
        return result

    def _build_result(self, success: bool, result_type: str, error_code: Optional[str] = None) -> ArmyTaskResult:
        return self._finalize_result(ArmyTaskResult(
            success=success,
            result_type=result_type,
            recruited_count=self.recruited_count,
            collected_count=self.collected_count,
            resource_terminated=self.resource_terminated,
            training_slots=list(self.training_slots),
            summary=f"Recruited {self.recruited_count}, Collected {self.collected_count}" + (f", terminated {result_type}" if self.resource_terminated else ""),
            error_code=error_code,
        ))

    # -- config schema exposure ---------------------------------------------

    @staticmethod
    def config_schema() -> Dict[str, Any]:
        return {
            "use_resources": {"type": "boolean", "default": False, "description": "Su dung tai nguyen - controls resource popup branch"},
            "target_level": {"type": "integer", "default": 1, "minimum": 1, "maximum": 4, "enum": [1, 2, 3, 4], "description": "Level 1..4 only"},
            "troop_slot": {"type": "integer", "default": 1, "description": "Troop slot 1..2"},
            "collect_only": {"type": "boolean", "default": False, "description": "Collect ready troops without recruitment"},
        }
