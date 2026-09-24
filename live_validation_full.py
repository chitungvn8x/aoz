"""
AOZ Army FULL flow (COLLECT all + RECRUIT all idle + CLOSE) - Controlled Live Validation
Worktree: AOZ_MIMO_ARMY (L0). One script only. No shared-lock edits.

Safety budget (hardcoded; print exact formula):
  MAX_COLLECTS = 8
  MAX_SLOTS    = 4   (max 2 barracks + 2 mech buildings)
  MAX_CLICKS   = 32  = 1 arrow + 8 collect + 4 slots*(1 slot_idle + 2 level
                      stabilize/select + 1 troop + 1 recruit = 5) + 1 map_menu
                      + 2 slack  => 1+8+20+1+2 = 32
                      (level=2 console: skip 2nd level re-click => actual <= 28)
  MAX_ESC      = 9   = 1 entry UNKNOWN + 4 detail->panel + up to 4 popup-False
                      extra (popup ESC + detail ESC worst-case per slot) => 1+4+4=9
                      (user suggested 8; formula uses worst-case 9)
  MAX_CAPTURES = 24
  MAX_SWIPE    = 0
  NO spare clicks (strict).

Allowed click targets:
  frame_quick_menu_arrow, frame_collect_button, frame_slot_idle,
  frame_level_tab_strip, frame_troop_type_strip_even, frame_troop_type_strip_odd,
  frame_recruit_button, frame_resource_popup_confirm (only if use_resources=True),
  map_menu (20,622)
Forbidden: anything else. collect forbidden in phase 2; recruit forbidden in phase 1;
  ESC forbidden for close panel (map_menu only).

  Entry: adaptive create_entry_recovery -> MAIN_CITY (1 ESC max if UNKNOWN).
  Open: click frame_quick_menu_arrow offset (0.90,0.50) -> verify frame_recruit_panel_header.
  Panel-open evidence hierarchy (BUG1 fix): panel_header (thr 0.15) >>
    multi idle/collect card hits >> entry_recovery. Post-collect
    "Chiến lực tăng lên" toast overlays the gear header (measured
    0.2494/0.5283 on 03_after_collect_01 / 03_collect_stable) while cards
    below still match; entry_recovery then falsely claims ENTRY/MAIN_CITY
    (right side of panel capture still shows city, adaptive ~0.169 <= 0.20).
    _detect_state and _ensure_panel/_panel_open_ok both honor header >>
    content before ENTRY so pre_phase2 never false-fails with panel open.
    ensure_panel: panel evidence -> proceed (no re-arrow/ESC); DETAIL ->
    one ESC; true ENTRY no evidence -> arrow re-open; else STOP.

PHASE 1 COLLECT (no ESC, no close): loop detect_collect_targets until ready=0
  (exact click count = targets, never extra; one click per iteration from the
  CURRENT screenshot - fail-closed). Post-click settle COLLECT_POST_CLICK_S
  (1.2s) for toast fade before the ready re-detect. When pending targets hit
  0: bounded COLLECT_SETTLE_RESCAN (COLLECT_SETTLE_S=1.5s, max
  COLLECT_SETTLE_RESCAN_MAX) re-captures and re-detects BEFORE declaring
  done - a late badge appearing after ready went [] (new claim / toast fade)
  continues the loop instead of exiting early. Final stable re-detect at
  COLLECT_SETTLE_S; any remaining target there is fail-closed STOP.

PHASE 2 RECRUIT (4-slot grid, barracks boxes first then mech; max 4 cards):
  User-authoritative layout = army_task.SLOT_IDLE_REF_BOXES (exactly 4):
    r1c1 barracks, r1c2 barracks, r1c3 mech, r2c1 mech
    (row2 mech = Xưởng cơ giới at FIRST column of row 2)
  Measured via full-image matchTemplate with
  patterns/Army/frame_slot_idle.png (TM_SQDIFF_NORMED <= 0.16):
    r1c1 ((0.035,0.2531),(0.2025,0.2761)) score 0.0012 (03_after_collect_01,
         02_after_arrow; px 14,165)
    r1c2 ((0.2325,0.2531),(0.4,0.2761))    score 0.0648 (all captures; px 93,165)
    r1c3 ((0.4275,0.2531),(0.595,0.2761))  MEASURED px 171,165 score 0.0642 -
         pre-existing idle ("Đang nhận rồi" on Xưởng cơ giới row1 col3) present
         BEFORE collect on debug/army_full/02_panel.png. The old derived box
         started at px 172 (col pitch 0.1975) and scored 0.1827 > 0.16 -> the
         card was invisible to detect_idle (expected 3 recruits, got 2).
         Negative gate with the fixed box: entry 0.5356, close 0.5030,
         detail/popup/confirm >= 0.4144 (all stay >= 0.20).
    r2c1 ((0.035,0.3681),(0.2025,0.3911))  DERIVED row pitch 0.115 (75px from
         r2c3 hit y=240 vs row1 y=165 + collect 0.3651-0.25); measured idle
         0.0206/0.0785 on army_full 03_after_collect_02..
  Off-grid idle matches at row2 are NOT recruitment slots -> excluded:
  row2 col3 (0.0752) = "Thăng chức binh sĩ" card (old "mech col3 r2" note
  mis-attributed it) and row2 col2 (0.0787) = "Xưởng công nghệ" card; both
  show the same yellow bar on every army_full capture.
  Attribute: r1c1/r1c2 -> barracks, r1c3/r2c1 -> mech (x1/y1 gating;
  r2 = y1 > 0.30). Per-slot idle: each of the 4 boxes independently
  idle/not; facility idle count = sum of its boxes (2->1->0 per facility).
  Recruit order: r1c1 -> r1c2 -> r1c3 -> r2c1 (by box identity, not just
  facility name); retry-once per slot while still idle; only click a box
  that positively matches idle on the CURRENT screenshot (fail-closed).
  Attribution: known grid box identity + positive idle hit on THAT box is
  sufficient - facility label is OR evidence (post-collect toast covers the
  labels while cards match); label only required for ambiguous/unknown
  boxes (legacy path; those are excluded upstream by detect_idle_multi's
  off-grid filter). If measurement fails/ambiguous for a needed slot -> fail-closed STOP (no invented PNGs).

  Per idle slot:
    1. Click correct slot_idle box for facility/position.
    2. Verify ARM_YDETAIL_OPEN (frame_detail_back_button + frame_recruit_button).
    3. Level (Q11/Q12): FIRST click level tab index 1 (Level 2) via
       LEVEL_STRIP_OFFSETS[2] inside frame_level_tab_strip.ref_box to stabilize.
       Then if target_level tab != tab2, click configured tab; else SKIP re-click
       (console level=2 documents skip). even level -> frame_troop_type_strip_even;
       odd -> frame_troop_type_strip_odd. Troop cells: 0-based cell index 1 =>
       2nd cell => offset key 2 (measured centers ~0.22/0.79 match keys 1/2).
     4. Click frame_recruit_button once.
     5. Resource popup + post-recruit navigation via _resolve_to_panel.
        Live fix: after a successful recruit the Detail screen KEEPS
        frame_detail_back_button while frame_recruit_button disappears/
        greys (slot now TRAINING) - measured 14_after_confirm_r1c1.png
        back=0.0408 True / recruit=0.6348 False / header=1.0000 NOT /
        popup=0.8638 gone. The OLD gate required back AND recruit ->
        fail-closed 'After popup confirm not DETAIL/panel' with 0 ESC,
        stranding the loop on Detail. ENTERING Detail still requires
        back+recruit (_verify_detail_open at slot entry); LEAVING after
        confirm must not.
        - No popup: resolver on the post-recruit capture.
        - Popup + use_resources=True: click frame_resource_popup_confirm
          once, resolver on 14_after_confirm_*.
        - Popup + use_resources=False: ONE ESC dismisses popup (never
          confirm), resolver on the post-dismiss capture. May land Detail
          or panel -> same resolver.
        Resolver branches (never ESC on panel):
          DETAIL (back detected) -> ONE ESC -> wait -> capture -> expect
            panel (header OR idle_multi evidence); else fail-closed STOP.
          panel evidence (header OK or idle_multi>0) -> already panel,
            NO ESC.
          neither -> at most ONE probe ESC -> re-check panel/DETAIL
            (DETAIL re-enters the ONE-ESC branch); still neither ->
            fail-closed STOP.
     6. Re-detect idle (~0.5s): still idle same slot -> RETRY once max; still idle -> STOP.
    7. barracks empty -> mech. No idle -> PHASE 3.

PHASE 3 CLOSE: map_menu (20,622) -> verify MAIN_CITY via entry_recovery -> PASS.

ArmyConfig: use_resources CLI/env overridable (default False); target_level=2;
  troop_cell_index=1 (0-based -> 2nd cell) for console.

DEBUG: debug/army_full/ PNGs + click overlays per action.
Exit code: 0 on PASS / PASS_DETECTION_ONLY, 1 on FAIL.
"""

import argparse
import os
import sys
import time
import traceback
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

try:
    import ctypes
    hdesk = ctypes.windll.user32.OpenDesktopW("Default", 0, False, 0x01FF)
    if hdesk:
        ctypes.windll.user32.SetThreadDesktop(hdesk)
except Exception as e:
    print(f"[Warn] SetThreadDesktop failed: {e}")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2

from army_task import (
    ArmyTask, ArmyConfig, _strip_absolute, _center_absolute,
    LEVEL_STRIP_OFFSETS, TROOP_ODD_OFFSETS, TROOP_EVEN_OFFSETS,
    COLLECT_MATCH_THRESHOLD,
    # 4-slot idle grid (single source of truth in army_task)
    SLOT_IDLE_REF_BOXES, SLOT_IDLE_SLOT_IDS, SLOT_IDLE_FACILITY,
    SLOT_IDLE_RECRUIT_ORDER, SLOT_IDLE_MECH_X1_MIN, SLOT_IDLE_ROW2_Y1_MIN,
    SLOT_IDLE_Y1_MIN, SLOT_IDLE_Y1_MAX, SLOT_IDLE_MATCH_THRESHOLD,
    facility_from_box, slot_idle_slot_id,
)
from entry_recovery import EntryState
from adaptive_entry_guard import create_entry_recovery

THRESHOLD = 0.15

# --- Budgets (Q13 formula, hardcoded) -------------------------------------
MAX_COLLECTS = 8
MAX_SLOTS = 4
_CLICK_FORMULA = (
    "MAX_CLICKS = 1 arrow + 8 collect + 4 slots*(1 slot + 2 level + 1 troop "
    "+ 1 recruit) + 1 map_menu + 2 slack = 1+8+20+1+2 = 32 "
    "(level=2 skips 2nd level click => actual <= 28)"
)
MAX_CLICKS = 32
_ESC_FORMULA = (
    "MAX_ESC = 1 entry + 4 detail->panel + 4 popup-False extra = 9 "
    "(user suggested 8; worst-case popup-False on all 4 needs 2 ESC/slot)"
)
MAX_ESC = 9
MAX_CAPTURES = 24
MAX_SWIPE = 0

# --- Collect settle / toast-fade timing ------------------------------------
# Post-collect "Chiến lực tăng lên" toast covers the panel header AND both
# facility labels (measured header 0.2570/0.5215, barracks 0.8886/0.9949,
# mech 0.9551/1.0000 on debug/army_full/03_after_collect_01 and
# 03_collect_stable) while slot-idle boxes and thu-nhan badges below the
# toast still match. Wait for the fade before ready/label re-checks.
COLLECT_SETTLE_S = 1.5          # toast fade before stable / settle re-scan
COLLECT_POST_CLICK_S = 1.2      # toast fade after each collect click (was 0.8)
COLLECT_SETTLE_RESCAN_MAX = 2   # bounded late-badge settle re-scans per run

MAP_MENU_BOX = ((0.0125, 0.9387), (0.0875, 0.9693))
MAP_MENU_POINT = (20, 622)

# --- Multi slot_idle boxes: 4-slot grid (see army_task.SLOT_IDLE_REF_BOXES) -
# Measured on debug/army_live/02_after_arrow.png + debug/army_collection
# 02_panel.png / 03_after_collect_01.png with patterns/Army/frame_slot_idle.png
# (TM_SQDIFF_NORMED <= 0.16): r1c1 0.0012, r1c2 0.0648, r1c3 0.0642 (px 171,
# pre-existing idle on army_full/02_panel; box was 1px off before) measured;
# r2c1 derived from card grid pitch (row 0.115) then measured 0.0206/0.0785.
# Re-exported here for backward-compatible imports (tests import from this
# module); values live in army_task.py.
# SLOT_IDLE_REF_BOXES / _SLOT_IDS / _FACILITY / _RECRUIT_ORDER / gates are
# imported from army_task above.

# Measured level tab centers on debug/army_live/03_detail.png (tab2 active brighter):
#   tab1 px(68,16)  tab2 px(159,16)  tab3 px(248,16)  tab4 px(338,16)
# = LEVEL_STRIP_OFFSETS inside frame_level_tab_strip.ref_box (geometry OK).
# frame_level_tab_strip.png content does NOT match detail tabs (score ~0.52);
# clicks use ref_box+offsets after ARM_YDETAIL_OPEN verify (fail-closed on state).
LEVEL_TAB_STABILIZE_INDEX = 0  # 0-based: Level 2 tab (LEVEL_STRIP_OFFSETS key 2)
# Measured troop even-strip cell centers on 03_detail (Hough circles):
#   cell0 frac x~0.22 (key 1), cell1 frac x~0.79 (key 2) -> 2 visible cells.
# troop_cell_index (0-based) 1 => 2nd cell => offset key 2.
TROOP_CELL_INDEX_DEFAULT = 1  # 0-based; maps to offset dict key = index+1

ALLOWED_CLICK_FRAMES = {
    "frame_quick_menu_arrow",
    "frame_collect_button",
    "frame_slot_idle",
    "frame_level_tab_strip",
    "frame_troop_type_strip_even",
    "frame_troop_type_strip_odd",
    "frame_recruit_button",
    "frame_resource_popup_confirm",
    "map_menu",
}
FORBIDDEN_CLICK_FRAMES = {
    "frame_detail_back_button",
    "frame_detail_back",
    "frame_barracks_label",
    "frame_mech_workshop_label",
    "frame_recruit_panel_header",
    "frame_resource_popup",
}


class SafetyViolation(Exception):
    pass


class _StopFlow(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _stop(reason: str):
    print(f"  [Fail-closed] {reason}")
    raise _StopFlow(reason)


class SafetyAuditedAdapter:
    """Budget-enforcing wrapper (pattern from live_validation_collection)."""

    def __init__(self, base):
        self.base = base
        self.clicks: List[Dict[str, Any]] = []
        self.escs: List[Dict[str, Any]] = []
        self.swipes: List[Dict[str, Any]] = []
        self.captures = 0
        self._hwnd = getattr(base, "_hwnd", None)

    def capture_game_area(self):
        if self.captures >= MAX_CAPTURES:
            raise SafetyViolation(f"Capture budget exceeded ({MAX_CAPTURES})")
        self.captures += 1
        print(f"[Capture #{self.captures}] capturing game area...")
        img = self.base.capture_game_area()
        print(f"  -> raw shape {img.shape} dtype {img.dtype}")
        return img

    def click(self, x, y, target=None):
        tgt = target
        if tgt is None:
            if abs(int(x) - MAP_MENU_POINT[0]) <= 4 and abs(int(y) - MAP_MENU_POINT[1]) <= 4:
                tgt = "map_menu"
            else:
                raise SafetyViolation(
                    f"Unlabeled click target at ({int(x)},{int(y)}) - "
                    f"only {sorted(ALLOWED_CLICK_FRAMES)} allowed"
                )
        if tgt in FORBIDDEN_CLICK_FRAMES:
            raise SafetyViolation(f"Forbidden click target {tgt}")
        if tgt not in ALLOWED_CLICK_FRAMES:
            raise SafetyViolation(
                f"Click target {tgt} not in ALLOWED_CLICK_FRAMES {sorted(ALLOWED_CLICK_FRAMES)}"
            )
        if len(self.clicks) >= MAX_CLICKS:
            raise SafetyViolation(f"Click budget exceeded ({MAX_CLICKS})")
        self.clicks.append({"x": int(x), "y": int(y), "target": tgt, "t": time.time()})
        print(f"[Safety] Click #{len(self.clicks)} target={tgt} at ({int(x)},{int(y)})")
        return self.base.click(int(x), int(y))

    def send_key(self, key):
        if key == "{ESC}":
            if len(self.escs) >= MAX_ESC:
                raise SafetyViolation(f"ESC budget exceeded ({MAX_ESC})")
            self.escs.append({"key": key, "t": time.time()})
            print(f"[Safety] ESC #{len(self.escs)}")
            return self.base.send_key(key)
        raise SafetyViolation(f"Forbidden key {key}")

    def swipe(self, *a, **kw):
        raise SafetyViolation("Swipe forbidden (budget 0)")

    def game_to_screen(self, x, y):
        return self.base.game_to_screen(x, y)

    @property
    def hwnd(self):
        return getattr(self.base, "_hwnd", None)


@dataclass
class FullReport:
    overall: str = "FAIL"
    reason: str = ""
    exit_code: int = 1
    panel_open: bool = False
    close_verified: bool = False
    detection_only: bool = False
    initial_ready: List[str] = field(default_factory=list)
    ready_final: List[str] = field(default_factory=list)
    initial_idle_counts: Dict[str, int] = field(default_factory=dict)
    final_idle_counts: Dict[str, int] = field(default_factory=dict)
    initial_idle_slots: List[str] = field(default_factory=list)
    final_idle_slots: List[str] = field(default_factory=list)
    idle_list: List[str] = field(default_factory=list)
    training_list: List[str] = field(default_factory=list)
    collected: int = 0
    collect_clicks: int = 0
    recruited: int = 0
    recruit_slots: List[Dict[str, Any]] = field(default_factory=list)
    retries_used: int = 0
    failed_facilities: List[str] = field(default_factory=list)
    level_stabilize_clicks: int = 0
    level_target_clicks: int = 0
    level_target_skipped: int = 0
    troop_clicks: int = 0
    popup_confirms: int = 0
    popup_dismiss_escs: int = 0
    clicks: List[Dict[str, Any]] = field(default_factory=list)
    escs_used: int = 0
    captures_used: int = 0
    terminal_state: str = "UNKNOWN"
    safety_violation: Optional[str] = None
    use_resources: bool = False
    target_level: int = 2
    troop_cell_index: int = 1


def save_debug(img_bgr, path):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        cv2.imwrite(path, img_bgr)
        print(f"  saved {path}")
    except Exception as e:
        print(f"  save failed {path}: {e}")


def save_click_debug(img_bgr, path, x, y):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        overlay = img_bgr.copy()
        cx, cy = int(x), int(y)
        cv2.circle(overlay, (cx, cy), 8, (0, 0, 255), 2)
        try:
            cv2.drawMarker(overlay, (cx, cy), (0, 0, 255), markerType=cv2.MARKER_CROSS,
                           markerSize=16, thickness=2)
        except Exception:
            cv2.line(overlay, (cx - 8, cy), (cx + 8, cy), (0, 0, 255), 2)
            cv2.line(overlay, (cx, cy - 8), (cx, cy + 8), (0, 0, 255), 2)
        cv2.imwrite(path, overlay)
        print(f"  saved click-debug overlay {path} (click at ({cx},{cy}))")
    except Exception as e:
        print(f"  save click-debug failed {path}: {e}")


def _match_box(screenshot, pattern, box, threshold: float) -> Tuple[bool, float]:
    if pattern is None:
        return False, 1.0
    h, w = screenshot.shape[:2]
    (x1, y1), (x2, y2) = box
    rx1 = max(0, min(int(x1 * w), w - 1))
    ry1 = max(0, min(int(y1 * h), h - 1))
    rx2 = max(rx1 + 1, min(int(x2 * w), w))
    ry2 = max(ry1 + 1, min(int(y2 * h), h))
    region = screenshot[ry1:ry2, rx1:rx2]
    if region.size == 0:
        return False, 1.0
    try:
        if region.shape[1] != pattern.shape[1] or region.shape[0] != pattern.shape[0]:
            region = cv2.resize(region, (pattern.shape[1], pattern.shape[0]))
        res = cv2.matchTemplate(region, pattern, cv2.TM_SQDIFF_NORMED)
        score = float(res.min())
        return score <= threshold, score
    except Exception:
        return False, 1.0


def _slot_id_of(h: Dict[str, Any]) -> Optional[str]:
    """Slot identity of a hit: explicit 'slot' key or box identity vs grid."""
    sid = h.get("slot")
    if sid:
        return sid
    return slot_idle_slot_id(h["box"])


def detect_idle_multi(task, screenshot) -> List[Dict[str, Any]]:
    """Multi-box slot_idle positives over the 4-slot grid (Q8).

    Delegates to ArmyTask.detect_idle_slot_hits (SLOT_IDLE_REF_BOXES,
    thr <= 0.16) then re-attributes facility from the grid:
    r1c1/r1c2 -> barracks, r1c3/r2c1 -> mech (x1/y1 gating; r2 = y1 > 0.30).
    Chiêu-mộ section gate applied. Fail-closed: only boxes positively
    matching THIS screenshot. Sorted in recruit order r1c1, r1c2, r1c3, r2c1.
    """
    getter = getattr(task, "detect_idle_slot_hits", None)
    raw = getter(screenshot) if callable(getter) else []
    hits: List[Dict[str, Any]] = []
    for h in raw:
        box = h["box"]
        y1n = box[0][1]
        if not (SLOT_IDLE_Y1_MIN <= y1n <= SLOT_IDLE_Y1_MAX):
            continue
        slot_id = _slot_id_of(h)
        if slot_id is None:
            continue  # off-grid (e.g. r2c3 promo card) -> never a recruit slot
        facility = SLOT_IDLE_FACILITY.get(slot_id) or h.get("facility") \
            or facility_from_box(box)
        hits.append({"slot": slot_id, "box": box,
                     "score": float(h["score"]), "facility": facility})
    order = {sid: i for i, sid in enumerate(SLOT_IDLE_SLOT_IDS)}
    hits.sort(key=lambda h: order.get(h["slot"], len(order)))
    return hits


def count_idle_by_facility(hits: List[Dict[str, Any]]) -> Dict[str, int]:
    """Facility idle count = sum of that facility's grid slot boxes only."""
    counts = {"barracks": 0, "mech": 0}
    for h in hits:
        sid = _slot_id_of(h)
        if sid is None:
            continue  # off-grid never counts toward a facility
        fac = SLOT_IDLE_FACILITY.get(sid) or h.get("facility")
        if fac in counts:
            counts[fac] += 1
    return counts


def count_idle_by_slot(hits: List[Dict[str, Any]]) -> Dict[str, int]:
    """Per-slot idle count: each of the 4 grid boxes independently 0/1."""
    counts = {sid: 0 for sid in SLOT_IDLE_SLOT_IDS}
    for h in hits:
        sid = _slot_id_of(h)
        if sid in counts:
            counts[sid] = 1
    return counts


def idle_slots_of(hits: List[Dict[str, Any]]) -> List[str]:
    """Idle slot ids in recruit order (r1c1, r1c2, r1c3, r2c1)."""
    return [sid for sid, n in count_idle_by_slot(hits).items() if n]


def _count_panel(task, bgr, ready_list):
    hits = detect_idle_multi(task, bgr)
    idle_list = sorted({h["facility"] for h in hits},
                       key=lambda f: 0 if f == "barracks" else 1)
    training_list = []
    for fac, label_frame in (("barracks", "frame_barracks_label"),
                             ("mech", "frame_mech_workshop_label")):
        fac_present = task._is_present(label_frame, bgr)
        slot_normal = task._is_present("frame_recruit_panel_header", bgr)
        idle_present = fac in idle_list
        ready_present = fac in ready_list
        popup_present = task._is_present("frame_resource_popup", bgr)
        inf = task.infer_training(fac_present, slot_normal, idle_present,
                                  ready_present, popup_present, False)
        print(f"  infer_training {fac}: fac={fac_present} slot_normal={slot_normal} "
              f"idle={idle_present} ready={ready_present} popup={popup_present} => {inf}")
        if inf == "TRAINING":
            training_list.append(fac)
    return hits, idle_list, training_list


def _verify_detail_open(task, bgr) -> bool:
    back = task._is_present("frame_detail_back_button", bgr)
    recruit = task._is_present("frame_recruit_button", bgr)
    print(f"  ARM_YDETAIL_OPEN check: back_button={back} recruit_button={recruit}")
    return bool(back and recruit)


def _panel_header_ok(task, bgr) -> bool:
    f = task.frames.get("frame_recruit_panel_header")
    if f is None:
        return False
    det, score = f.detect(bgr)
    print(f"  panel header detect score={score:.4f} -> {'OK' if det else 'NOT'}")
    return bool(det)


def _panel_open_ok(task, bgr) -> Tuple[bool, str]:
    """Panel-open evidence: header (thr 0.15) OR multi idle/collect card hits.

    Hierarchy: panel_header >> panel content >> caller entry_recovery.
    A post-collect 'Chiến lực tăng lên' toast can cover the gear header
    (measured scores 0.2494 / 0.5283 on debug/army_full/03_after_collect_01
    and 03_collect_stable) while slot-idle / thu-nhan card regions below the
    toast still match — those prove ARMY_MENU_OPEN. entry_recovery must not
    win here: the right side of a panel-open capture still shows Main City
    (adaptive MAIN_CITY ~0.169 <= 0.20), which previously false-claimed ENTRY
    and fail-closed pre_phase2. Returns (ok, evidence_tag).
    """
    if _panel_header_ok(task, bgr):
        return True, "header"
    idle = detect_idle_multi(task, bgr)
    if idle:
        return True, f"idle_multi={len(idle)}"
    try:
        targets = task.detect_collect_targets(bgr)
    except Exception:
        targets = []
    if targets:
        return True, f"collect_multi={len(targets)}"
    return False, "none"


def _detail_back_present(task, bgr) -> bool:
    """frame_detail_back_button on THIS screenshot (recruit NOT required).

    After a successful recruit the slot is TRAINING: the Detail screen keeps
    the back button while frame_recruit_button disappears/greys (measured
    debug/army_full/14_after_confirm_r1c1.png: back 0.0408 True, recruit
    0.6348 False > 0.15, panel header 1.0000 NOT). Fail-closed: only a
    positive landmark detect on the current capture counts.
    """
    f = task.frames.get("frame_detail_back_button")
    if f is None:
        return False
    try:
        return bool(f.detect(bgr)[0])
    except Exception:
        return False


def _resolve_to_panel(task, adapter, bgr, sleep_fn, debug_dir, tag) -> Any:
    """Post-recruit / post-popup-confirm navigation back to the army panel.

    Live fail this replaces (debug/army_full/14_after_confirm_r1c1.png):
    after popup Confirm the screen is STILL Detail - back_button=0.0408
    True, recruit_button=0.6348 False (slot now TRAINING - recruit gone),
    panel header=1.0000 NOT, popup=0.8638 gone. The old gate
    (_verify_detail_open = back AND recruit) fail-closed
    'After popup confirm not DETAIL/panel' with 0 ESC used, stranding the
    loop on Detail so r1c2/r1c3/r2c1 never ran. ENTERING Detail still
    requires back+recruit (_verify_detail_open at slot entry); LEAVING
    after confirm must not.

    Branches (fail-closed; NEVER ESC when already on panel):
      1. back detected -> still DETAIL -> ONE ESC -> wait -> capture ->
         expect panel evidence (header OR idle_multi/collect); else STOP.
      2. panel evidence (header OK or idle_multi>0 / collect_multi) ->
         already panel -> return, NO ESC.
      3. neither -> at most ONE probe ESC -> re-check panel/DETAIL
         (DETAIL re-enters branch 1 with its own ONE ESC); still neither
         -> fail-closed STOP.
    """
    probed = False
    while True:
        if _detail_back_present(task, bgr):
            print(f"  DETAIL back present [{tag}] (recruit not required) "
                  f"-> ONE ESC to panel")
            if len(adapter.escs) >= MAX_ESC:
                _stop(f"ESC budget exhausted detail->panel [{tag}]")
            adapter.send_key("{ESC}")
            sleep_fn(0.5)
            bgr = adapter.capture_game_area()
            save_debug(bgr, os.path.join(debug_dir, f"{tag}.png"))
            ok, evidence = _panel_open_ok(task, bgr)
            if not ok:
                _stop(f"Not panel after detail ESC [{tag}]")
            print(f"  panel after detail ESC via {evidence} [{tag}]")
            return bgr
        ok, evidence = _panel_open_ok(task, bgr)
        if ok:
            print(f"  already panel via {evidence} [{tag}] -> no ESC")
            return bgr
        if probed:
            _stop(f"Neither panel nor DETAIL after 1 ESC [{tag}]")
        probed = True
        if len(adapter.escs) >= MAX_ESC:
            _stop(f"ESC budget exhausted [{tag}]")
        adapter.send_key("{ESC}")
        sleep_fn(0.5)
        bgr = adapter.capture_game_area()
        save_debug(bgr, os.path.join(debug_dir, f"{tag}_probe.png"))


def _troop_frame_and_offset(target_level: int, cell_index: int
                            ) -> Tuple[str, Tuple[float, float]]:
    is_odd = (target_level % 2 == 1)
    frame_name = "frame_troop_type_strip_odd" if is_odd else "frame_troop_type_strip_even"
    offsets = TROOP_ODD_OFFSETS if is_odd else TROOP_EVEN_OFFSETS
    key = cell_index + 1  # 0-based cell -> 1-based offset key
    if key not in offsets:
        raise ValueError(f"troop cell key {key} not in {sorted(offsets)}")
    return frame_name, offsets[key]


def _print_summary(report: FullReport, debug_dir: str):
    print("\n" + "=" * 70)
    print("ARMY FULL FLOW LIVE VALIDATION SUMMARY")
    print("=" * 70)
    print(f"Panel open verified: {report.panel_open}")
    print(f"Close verified (ENTRY MAIN_CITY): {report.close_verified}")
    print(f"Detection only: {report.detection_only}")
    print(f"Ready start={report.initial_ready} final={report.ready_final}")
    print(f"Idle start counts={report.initial_idle_counts} final={report.final_idle_counts}")
    print(f"Idle slots start={report.initial_idle_slots} final={report.final_idle_slots}")
    print(f"Collected={report.collected} (clicks={report.collect_clicks})  "
          f"Recruited={report.recruited} slots={report.recruit_slots}")
    print(f"Level stabilize={report.level_stabilize_clicks} target_clicks={report.level_target_clicks} "
          f"skipped={report.level_target_skipped} troop={report.troop_clicks} "
          f"popup_confirms={report.popup_confirms} popup_esc={report.popup_dismiss_escs}")
    print(f"Retries={report.retries_used}  Failed facilities={report.failed_facilities}  "
          f"Training={report.training_list}")
    click_desc = ", ".join(f"#{i+1}:{c['target']}({c['x']},{c['y']})"
                           for i, c in enumerate(report.clicks)) or "(none)"
    print(f"Clicks: {len(report.clicks)}/{MAX_CLICKS}  ESC: {report.escs_used}/{MAX_ESC}  "
          f"Captures: {report.captures_used}/{MAX_CAPTURES}  Swipes: 0/{MAX_SWIPE}")
    print(f"Click log: {click_desc}")
    print(f"use_resources={report.use_resources} target_level={report.target_level} "
          f"troop_cell_index={report.troop_cell_index}")
    print(f"Terminal: {report.terminal_state}")
    print(f"Overall: {report.overall}")
    print(f"Reason: {report.reason}")
    print(f"Exit code: {report.exit_code}")
    print(f"Budget formulas: {_CLICK_FORMULA}")
    print(f"                {_ESC_FORMULA}")
    print("LDPlayer interaction safe: "
          + ("NO (safety violation)" if report.safety_violation else
             "YES (budgets respected, forbidden clicks avoided, fail-closed applied)"))
    print(f"Debug screenshots: {debug_dir}/")
    print("=" * 70)
    try:
        with open(os.path.join(debug_dir, "army_full_report.txt"), "w",
                  encoding="utf-8") as f:
            f.write(
                f"Overall: {report.overall}\n"
                f"Reason: {report.reason}\n"
                f"Panel open: {report.panel_open}\n"
                f"Close verified: {report.close_verified}\n"
                f"Detection only: {report.detection_only}\n"
                f"Ready start: {report.initial_ready}\n"
                f"Ready final: {report.ready_final}\n"
                f"Idle start: {report.initial_idle_counts}\n"
                f"Idle final: {report.final_idle_counts}\n"
                f"Idle slots start: {report.initial_idle_slots}\n"
                f"Idle slots final: {report.final_idle_slots}\n"
                f"Collected: {report.collected}\n"
                f"Recruited: {report.recruited}\n"
                f"Recruit slots: {report.recruit_slots}\n"
                f"Retries: {report.retries_used}\n"
                f"Failed facilities: {report.failed_facilities}\n"
                f"Level stabilize/target/skip: {report.level_stabilize_clicks}/"
                f"{report.level_target_clicks}/{report.level_target_skipped}\n"
                f"Troop clicks: {report.troop_clicks}\n"
                f"Popup confirms: {report.popup_confirms}\n"
                f"Popup ESC: {report.popup_dismiss_escs}\n"
                f"Clicks: {len(report.clicks)}/{MAX_CLICKS}\n"
                f"ESC: {report.escs_used}/{MAX_ESC}\n"
                f"Captures: {report.captures_used}/{MAX_CAPTURES}\n"
                f"Terminal: {report.terminal_state}\n"
                f"use_resources: {report.use_resources}\n"
                f"target_level: {report.target_level}\n"
                f"troop_cell_index: {report.troop_cell_index}\n"
                f"Exit code: {report.exit_code}\n"
            )
    except Exception as e:
        print(f"  report file write failed: {e}")


def _ensure_panel(task, adapter, bgr, sleep_fn, debug_dir, tag) -> Any:
    """Ensure army panel is open; never ESC when already on panel.

    Evidence hierarchy (panel_header >> panel content >> entry state):
      1. DETAIL (state ARMY_DETAIL_OPEN or detail back-button present) ->
         ONE ESC -> panel (budget-checked). Never ESC on panel.
      2. Panel evidence (frame_recruit_panel_header thr 0.15 OR multi idle /
         multi collect card hits) -> already panel, return immediately.
         Covers state=ENTRY with header/idle detected (post-collect toast
         hides the gear header while cards remain): proceed to recruit with
         NO re-arrow and NO ESC.
      3. True ENTRY/UNKNOWN with NO panel evidence -> open via
         frame_quick_menu_arrow offset (0.90,0.50), then re-verify.
      4. Otherwise fail-closed STOP (popup / ambiguous).
    """
    state = task._detect_state(bgr)
    print(f"  state before ensure_panel [{tag}]: {state.value}")
    # DETAIL first so we never mistake a detail screen for panel content
    back_det = False
    f_back = task.frames.get("frame_detail_back_button")
    if f_back is not None:
        try:
            back_det = bool(f_back.detect(bgr)[0])
        except Exception:
            back_det = False
    if state.value == "ARMY_DETAIL_OPEN" or back_det:
        if len(adapter.escs) >= MAX_ESC:
            _stop(f"ESC budget exhausted before detail->panel [{tag}]")
        adapter.send_key("{ESC}")
        sleep_fn(0.5)
        bgr2 = adapter.capture_game_area()
        save_debug(bgr2, os.path.join(debug_dir, f"{tag}_after_esc_panel.png"))
        ok2, ev2 = _panel_open_ok(task, bgr2)
        if not ok2:
            st = task._detect_state(bgr2)
            if st.value != "ARMY_MENU_OPEN":
                _stop(f"Not panel after detail ESC [{tag}] (state={st.value})")
        else:
            print(f"  panel after detail ESC via {ev2} [{tag}]")
        return bgr2
    ok, evidence = _panel_open_ok(task, bgr)
    if ok:
        print(f"  panel open via {evidence} [{tag}] (state={state.value}) "
              f"-> proceed (no re-arrow, no ESC)")
        return bgr
    # True ENTRY (no header, no idle/collect, no detail): open via arrow
    if state.value in ("ENTRY", "UNKNOWN", "MAIN_CITY"):
        arrow_frame = task.frames.get("frame_quick_menu_arrow")
        if arrow_frame is None:
            _stop(f"frame_quick_menu_arrow missing [{tag}]")
        h, w = bgr.shape[:2]
        ax, ay = _strip_absolute(arrow_frame.ref_box, (0.90, 0.50), (w, h))
        print(f"  true ENTRY no panel evidence [{tag}] -> arrow ({ax},{ay})")
        if len(adapter.clicks) >= MAX_CLICKS:
            _stop(f"Click budget exhausted for arrow reopen ({tag})")
        adapter.click(ax, ay, target="frame_quick_menu_arrow")
        sleep_fn(1.0)
        bgr2 = adapter.capture_game_area()
        save_debug(bgr2, os.path.join(debug_dir, f"{tag}_after_arrow.png"))
        ok2, ev2 = _panel_open_ok(task, bgr2)
        if not ok2:
            st = task._detect_state(bgr2)
            _stop(f"Panel not open after arrow [{tag}] "
                  f"(state={st.value} evidence={ev2})")
        print(f"  panel open after arrow via {ev2} [{tag}]")
        return bgr2
    _stop(f"Not on panel/detail [{tag}] (state={state.value})")


def run_full_flow(
    base_adapter,
    debug_dir: Optional[str] = None,
    sleep_fn=None,
    task: Optional[ArmyTask] = None,
    entry_recovery=None,
    use_resources: bool = False,
    target_level: int = 2,
    troop_cell_index: int = TROOP_CELL_INDEX_DEFAULT,
) -> FullReport:
    sleep_fn = sleep_fn if sleep_fn is not None else time.sleep
    if debug_dir is None:
        debug_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "debug", "army_full")
    os.makedirs(debug_dir, exist_ok=True)

    adapter = SafetyAuditedAdapter(base_adapter)
    report = FullReport(
        use_resources=use_resources,
        target_level=target_level,
        troop_cell_index=troop_cell_index,
    )
    detection_only = False

    try:
        if task is None:
            cfg = ArmyConfig(use_resources=use_resources, target_level=target_level,
                             troop_slot=troop_cell_index + 1, screenshot_dir=debug_dir)
            task = ArmyTask(adapter, config=cfg)
        task.screenshot_dir = None
        task.adapter = adapter
        task.config.use_resources = bool(use_resources)
        task.config.target_level = int(target_level)

        if entry_recovery is None:
            entry_recovery = create_entry_recovery(
                adapter=adapter,
                capture_fn=adapter.capture_game_area,
                sleep_fn=sleep_fn,
                pattern_dir=os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns"),
            )

        missing = [k for k, v in task.frames.items() if v is None]
        if missing:
            _stop(f"Missing landmarks: {missing}")

        print("=" * 70)
        print("AOZ ARMY FULL FLOW - COLLECT + RECRUIT + CLOSE (SAFE)")
        print("=" * 70)
        print(_CLICK_FORMULA)
        print(_ESC_FORMULA)
        print(f"Budget: {MAX_CLICKS} clicks, {MAX_ESC} ESC, {MAX_CAPTURES} captures, "
              f"{MAX_SWIPE} swipe")
        print(f"Allowed: {sorted(ALLOWED_CLICK_FRAMES)}")
        print(f"Forbidden: {sorted(FORBIDDEN_CLICK_FRAMES)}")
        print(f"Config: use_resources={use_resources} target_level={target_level} "
              f"troop_cell_index={troop_cell_index}")
        print()

        # --- Step 1: Entry -----------------------------------------------
        print("[Step 1] Entry via entry_recovery (confirm MAIN_CITY, 1 ESC max if UNKNOWN)")
        bgr = adapter.capture_game_area()
        save_debug(bgr, os.path.join(debug_dir, "01_entry.png"))
        er_state, er_score = entry_recovery.detect_state(bgr)
        report.terminal_state = er_state.value
        print(f"[Step 1] ENTRY: {er_state.value} score={er_score:.4f}")

        if er_state == EntryState.WORLD_MAP_READY:
            print("[Step 1] WORLD_MAP_READY -> toggle to MAIN_CITY")
            if len(adapter.clicks) + 3 > MAX_CLICKS:
                _stop(f"Click budget cannot cover toggle+arrow+close -> STOP")
            entry_recovery.toggle_entry_state(EntryState.WORLD_MAP_READY, EntryState.MAIN_CITY)
            bgr = adapter.capture_game_area()
            save_debug(bgr, os.path.join(debug_dir, "01a_after_toggle_main_city.png"))
            er_state, er_score = entry_recovery.detect_state(bgr)
            report.terminal_state = er_state.value
            print(f"[Step 1] after toggle ENTRY: {er_state.value} score={er_score:.4f}")

        if er_state == EntryState.UNKNOWN:
            if len(adapter.escs) >= MAX_ESC:
                _stop(f"UNKNOWN and ESC budget exhausted ({len(adapter.escs)}/{MAX_ESC})")
            print("[Step 1] UNKNOWN -> 1 ESC recovery, re-detect")
            adapter.send_key("{ESC}")
            sleep_fn(1.0)
            bgr = adapter.capture_game_area()
            save_debug(bgr, os.path.join(debug_dir, "01b_after_esc.png"))
            er_state, er_score = entry_recovery.detect_state(bgr)
            report.terminal_state = er_state.value
            print(f"[Step 1] after ESC ENTRY: {er_state.value} score={er_score:.4f}")

        if er_state != EntryState.MAIN_CITY:
            _stop(f"Entry not MAIN_CITY after bounded recovery (got {er_state.value})")
        print(f"[Step 1] ENTRY confirmed MAIN_CITY score={er_score:.4f}")

        # --- Step 2: Open panel ------------------------------------------
        print("\n[Step 2] Click frame_quick_menu_arrow (0.90,0.50) -> verify panel header")
        arrow_frame = task.frames["frame_quick_menu_arrow"]
        if arrow_frame is None:
            _stop("frame_quick_menu_arrow missing")
        h1, w1 = bgr.shape[:2]
        ax, ay = _strip_absolute(arrow_frame.ref_box, (0.90, 0.50), (w1, h1))
        print(f"  arrow ref_box {arrow_frame.ref_box} -> ({ax},{ay}) in {w1}x{h1}")
        if len(adapter.clicks) >= MAX_CLICKS:
            _stop(f"Click budget exhausted before arrow ({len(adapter.clicks)}/{MAX_CLICKS})")
        adapter.click(ax, ay, target="frame_quick_menu_arrow")
        sleep_fn(1.0)
        bgr = adapter.capture_game_area()
        save_debug(bgr, os.path.join(debug_dir, "02_panel.png"))
        save_click_debug(bgr, os.path.join(debug_dir, "02_panel_click_debug.png"), ax, ay)
        if not _panel_header_ok(task, bgr):
            _stop("Panel NOT open (frame_recruit_panel_header missing)")
        report.panel_open = True
        print("[Step 2] Panel open verified")

        # --- PHASE 1: COLLECT --------------------------------------------
        print("\n[PHASE 1] COLLECT all (no ESC, no close, stay on panel)")
        ready = list(task.detect_ready_slots(bgr))
        hits0, idle_list0, training_list0 = _count_panel(task, bgr, ready)
        report.initial_ready = list(ready)
        report.idle_list = list(idle_list0)
        report.training_list = list(training_list0)
        report.initial_idle_counts = count_idle_by_facility(hits0)
        report.initial_idle_slots = idle_slots_of(hits0)
        print(f"  start: ready={ready} idle_counts={report.initial_idle_counts} "
              f"idle_slots={report.initial_idle_slots} training={training_list0}")

        if not ready:
            print(f"  ready=0 at start -> skip collect "
                  f"(stable re-detect after {COLLECT_SETTLE_S}s settle still 0)")
            sleep_fn(COLLECT_SETTLE_S)
            bgr = adapter.capture_game_area()
            save_debug(bgr, os.path.join(debug_dir, "03_collect_stable.png"))
            ready2 = list(task.detect_ready_slots(bgr))
            report.ready_final = list(ready2)
            if ready2:
                _stop(f"ready became non-zero on stable re-detect: {ready2}")
        else:
            attempts: Dict[str, int] = {}
            failed_facilities: List[str] = []
            collect_n = 0
            settle_rescans = 0
            targets: List[Dict[str, Any]] = []
            while True:
                # Re-detect from the CURRENT screenshot whenever targets are
                # empty (after a click the previous shot is stale - fail-closed:
                # never click a box without a positive match on this shot).
                # A non-empty `targets` list carried over from the settle
                # re-scan IS from the current screenshot -> click directly.
                if not targets:
                    targets = task.detect_collect_targets(bgr)
                pending = [t for t in targets
                           if t["facility"] not in failed_facilities]
                if not pending:
                    if targets:
                        print("  remaining targets on failed facilities -> stop")
                        break
                    # Settle re-scan: ready hit [] but a late badge may appear
                    # (new claim finishing / toast fade revealing the panel).
                    # Re-capture after COLLECT_SETTLE_S and re-detect BEFORE
                    # declaring done; bounded to avoid endless settle loops.
                    if settle_rescans >= COLLECT_SETTLE_RESCAN_MAX:
                        break
                    settle_rescans += 1
                    print(f"  ready/targets=0 -> settle {COLLECT_SETTLE_S}s "
                          f"re-scan {settle_rescans}/{COLLECT_SETTLE_RESCAN_MAX} "
                          f"for late badge")
                    sleep_fn(COLLECT_SETTLE_S)
                    bgr = adapter.capture_game_area()
                    save_debug(bgr, os.path.join(
                        debug_dir, f"03_settle_rescan_{settle_rescans}.png"))
                    targets = task.detect_collect_targets(bgr)
                    if targets:
                        print(f"  settle re-scan found {len(targets)} late "
                              f"target(s) -> continue collecting")
                        continue
                    break
                if collect_n >= MAX_COLLECTS:
                    print(f"  MAX_COLLECTS {MAX_COLLECTS} reached")
                    break
                if len(adapter.clicks) + 3 > MAX_CLICKS:
                    print(f"  click budget reserve for slots+close ({len(adapter.clicks)})")
                    break
                collect_frame = task.frames["frame_collect_button"]
                if collect_frame is None:
                    _stop("frame_collect_button missing")
                tgt = pending[0]
                fac = tgt["facility"]
                ph, pw = bgr.shape[:2]
                cx, cy = _center_absolute(tgt["box"], (pw, ph))
                ready_before = list(ready)
                collect_n += 1
                adapter.click(cx, cy, target="frame_collect_button")
                sleep_fn(COLLECT_POST_CLICK_S)
                bgr = adapter.capture_game_area()
                save_debug(bgr, os.path.join(debug_dir, f"03_after_collect_{collect_n:02d}.png"))
                save_click_debug(bgr, os.path.join(debug_dir,
                                                   f"03_after_collect_{collect_n:02d}_click_debug.png"),
                                 cx, cy)
                ready = list(task.detect_ready_slots(bgr))
                report.collect_clicks = collect_n
                reduced = fac not in ready
                print(f"  collect #{collect_n} fac={fac} box={tgt['box']} "
                      f"score={tgt['score']:.4f} ready {ready_before}->{ready} "
                      f"-> {'reduced' if reduced else 'NOT reduced'}")
                if reduced:
                    report.collected += 1
                    attempts[fac] = 0
                else:
                    attempts[fac] = attempts.get(fac, 0) + 1
                    if attempts[fac] >= 2:
                        failed_facilities.append(fac)
                        print(f"  facility {fac} not reduced after 2 attempts -> failed")
                # screenshot changed -> force full re-detect next iteration
                targets = []
            report.failed_facilities = list(failed_facilities)
            sleep_fn(COLLECT_SETTLE_S)
            bgr = adapter.capture_game_area()
            save_debug(bgr, os.path.join(debug_dir, "03_collect_stable.png"))
            final_targets = task.detect_collect_targets(bgr)
            ready = list(task.detect_ready_slots(bgr))
            report.ready_final = list(ready)
            if final_targets or ready:
                _stop(f"Collect not stable ready=0 (targets={len(final_targets)} ready={ready} "
                      f"failed={failed_facilities})")
            if failed_facilities:
                _stop(f"failed_facilities={failed_facilities} -> fail-closed")
            report.collected = collect_n
            print(f"  collect done: collected={report.collected}")

        # Stay on panel; refresh idle inventory
        hits, idle_list, training_list = _count_panel(task, bgr, report.ready_final)
        report.idle_list = list(idle_list)
        report.training_list = list(training_list)
        idle_counts = count_idle_by_facility(hits)
        report.initial_idle_counts = dict(idle_counts) if report.initial_idle_counts == {} else report.initial_idle_counts
        # refresh start counts if we never set them properly from empty ready path
        if not report.initial_idle_counts:
            report.initial_idle_counts = dict(idle_counts)
        if not report.initial_idle_slots:
            report.initial_idle_slots = idle_slots_of(hits)
        report.final_idle_slots = idle_slots_of(hits)
        report.final_idle_counts = dict(idle_counts)
        print(f"  after collect: idle_counts={idle_counts} "
              f"idle_slots={report.final_idle_slots} idle_list={idle_list}")

        # --- PHASE 2: RECRUIT --------------------------------------------
        print("\n[PHASE 2] RECRUIT idle slots (4-slot grid r1c1 -> r1c2 -> r1c3 -> r2c1)")
        recruited = 0
        slot_order = list(SLOT_IDLE_RECRUIT_ORDER)
        slot_box_of = {sid: box for sid, box in zip(SLOT_IDLE_SLOT_IDS,
                                                     SLOT_IDLE_REF_BOXES)}

        if not idle_list and not hits:
            print("  idle=0 after collect -> skip recruit")
        else:
            # Always route through _ensure_panel: it no-ops when panel evidence
            # exists (header OR multi idle/collect) even if _detect_state false-
            # claims ENTRY (post-collect toast hides gear header). Only true
            # ENTRY (no evidence) re-opens via arrow; DETAIL gets one ESC.
            bgr = _ensure_panel(task, adapter, bgr, sleep_fn, debug_dir,
                                "pre_phase2")

            for slot_id in slot_order:
                facility = SLOT_IDLE_FACILITY[slot_id]
                slot_box = slot_box_of[slot_id]
                if len(adapter.clicks) + 6 > MAX_CLICKS:
                    _stop(f"Click budget reserve exhausted before slot {slot_id} "
                          f"({len(adapter.clicks)}/{MAX_CLICKS})")
                # Re-detect idle for THIS slot (box identity) on current panel shot
                bgr = _ensure_panel(task, adapter, bgr, sleep_fn, debug_dir,
                                    f"pre_{slot_id}")
                hits = detect_idle_multi(task, bgr)
                idle_counts = count_idle_by_facility(hits)
                report.final_idle_counts = dict(idle_counts)
                report.final_idle_slots = idle_slots_of(hits)
                hit = next((h for h in hits if _slot_id_of(h) == slot_id), None)
                print(f"  slot={slot_id} facility={facility} idle_hits={len(hits)} "
                      f"counts={idle_counts} slots={report.final_idle_slots}")
                if hit is None:
                    print(f"  slot {slot_id} not idle on current screenshot "
                          f"(fail-closed) -> next slot")
                    continue

                ph, pw = bgr.shape[:2]
                sx, sy = _center_absolute(slot_box, (pw, ph))
                label_frame = ("frame_barracks_label" if facility == "barracks"
                               else "frame_mech_workshop_label")
                # Attribution gate (grid identity OR label):
                # `hit` matched _slot_id_of(h) == slot_id, so its box IS a
                # known SLOT_IDLE grid box (r1c1/r1c2/r1c3/r2c1) that
                # positively matched idle on THIS screenshot - sufficient
                # attribution by itself. The facility label is OR evidence
                # only: the post-collect toast covers both labels (measured
                # 0.89-1.00 on 03_after_collect_01 / 03_collect_stable)
                # while the idle card below still matches. Unknown/ambiguous
                # boxes never reach this gate: detect_idle_multi excludes
                # off-grid hits (fail-closed by exclusion), and the legacy
                # label-required path lives in ArmyTask._click_slot_idle
                # (unknown box + missing label -> False).
                label_present = task._is_present(label_frame, bgr)
                if not label_present:
                    print(f"  note: {facility} label missing (toast?) but "
                          f"slot {slot_id} grid identity + idle hit "
                          f"score={hit['score']:.4f} -> proceed "
                          f"(label is OR evidence)")
                print(f"  slot click {slot_id} facility={facility} box={slot_box} "
                      f"score={hit['score']:.4f} center=({sx},{sy}) "
                      f"label_present={label_present}")

                slot_attempts = 0
                slot_done = False
                while slot_attempts < 2:
                    slot_attempts += 1
                    if slot_attempts > 1:
                        report.retries_used += 1
                        print(f"  RETRY slot attempt {slot_attempts} for {slot_id}")

                    # Fail-closed: click only THIS slot's grid box, which
                    # positively matched idle on the CURRENT screenshot
                    # (verified above, or by the recheck granting this retry).
                    adapter.click(sx, sy, target="frame_slot_idle")
                    sleep_fn(0.8)
                    bgr_d = adapter.capture_game_area()
                    save_debug(bgr_d, os.path.join(
                        debug_dir, f"10_detail_{slot_id}_a{slot_attempts}.png"))
                    save_click_debug(bgr_d, os.path.join(
                        debug_dir, f"10_detail_{slot_id}_a{slot_attempts}_click_debug.png"),
                                     sx, sy)
                    task._facility_context = facility
                    if not _verify_detail_open(task, bgr_d):
                        _stop(f"ARM_YDETAIL_OPEN not verified for {slot_id} "
                              f"attempt {slot_attempts}")
                    print(f"  ARM_YDETAIL_OPEN verified ({slot_id}/{facility})")

                    # Level stabilize: ALWAYS click tab index 1 (Level 2) first
                    level_frame = task.frames["frame_level_tab_strip"]
                    if level_frame is None:
                        _stop("frame_level_tab_strip missing")
                    stabilize_off = LEVEL_STRIP_OFFSETS[2]
                    lx, ly = _strip_absolute(level_frame.ref_box, stabilize_off, (pw, ph))
                    print(f"  [Level stabilize] tab2 offset {stabilize_off} -> ({lx},{ly})")
                    adapter.click(lx, ly, target="frame_level_tab_strip")
                    report.level_stabilize_clicks += 1
                    sleep_fn(0.4)
                    save_click_debug(bgr_d, os.path.join(
                        debug_dir, f"11_level_stabilize_{slot_id}.png"), lx, ly)

                    # Configured level tab (skip if already stabilized tab2)
                    target_off = LEVEL_STRIP_OFFSETS.get(int(target_level))
                    if target_off is None:
                        _stop(f"target_level {target_level} not in LEVEL_STRIP_OFFSETS")
                    if target_off == stabilize_off:
                        report.level_target_skipped += 1
                        print(f"  [Level target] level={target_level} == stabilize tab2 "
                              f"-> SKIP re-click (documented)")
                    else:
                        tx, ty = _strip_absolute(level_frame.ref_box, target_off, (pw, ph))
                        adapter.click(tx, ty, target="frame_level_tab_strip")
                        report.level_target_clicks += 1
                        sleep_fn(0.3)
                        save_click_debug(bgr_d, os.path.join(
                            debug_dir, f"11_level_target_{slot_id}.png"), tx, ty)

                    # Troop cell (even/odd by level parity; 0-based cell index)
                    troop_name, troop_off = _troop_frame_and_offset(
                        int(target_level), int(troop_cell_index))
                    troop_frame = task.frames.get(troop_name)
                    if troop_frame is None:
                        _stop(f"{troop_name} missing")
                    ux, uy = _strip_absolute(troop_frame.ref_box, troop_off, (pw, ph))
                    print(f"  [Troop] {troop_name} cell_idx={troop_cell_index} "
                          f"offset={troop_off} -> ({ux},{uy})")
                    adapter.click(ux, uy, target=troop_name)
                    report.troop_clicks += 1
                    sleep_fn(0.3)
                    save_click_debug(bgr_d, os.path.join(
                        debug_dir, f"12_troop_{slot_id}.png"), ux, uy)

                    # Recruit once
                    recruit_frame = task.frames["frame_recruit_button"]
                    if recruit_frame is None:
                        _stop("frame_recruit_button missing")
                    rx, ry = _center_absolute(recruit_frame.ref_box, (pw, ph))
                    if not task._is_present("frame_recruit_button", bgr_d):
                        _stop("frame_recruit_button not present before click")
                    adapter.click(rx, ry, target="frame_recruit_button")
                    sleep_fn(0.6)
                    save_click_debug(bgr_d, os.path.join(
                        debug_dir, f"13_recruit_{slot_id}.png"), rx, ry)
                    bgr_r = adapter.capture_game_area()
                    save_debug(bgr_r, os.path.join(
                        debug_dir, f"13_after_recruit_{slot_id}_a{slot_attempts}.png"))

                    # Resource popup handling
                    popup = task._is_present("frame_resource_popup", bgr_r)
                    if popup:
                        print(f"  resource popup present, use_resources={use_resources}")
                        if use_resources:
                            conf_frame = task.frames["frame_resource_popup_confirm"]
                            if conf_frame is None:
                                _stop("frame_resource_popup_confirm missing")
                            if not task._is_present("frame_resource_popup_confirm", bgr_r):
                                _stop("popup present but confirm not identified (use_resources=True)")
                            ccx, ccy = _center_absolute(conf_frame.ref_box, (pw, ph))
                            adapter.click(ccx, ccy, target="frame_resource_popup_confirm")
                            report.popup_confirms += 1
                            sleep_fn(0.5)
                            save_click_debug(bgr_r, os.path.join(
                                debug_dir, f"14_popup_confirm_{slot_id}.png"), ccx, ccy)
                            bgr_r = adapter.capture_game_area()
                            save_debug(bgr_r, os.path.join(
                                debug_dir, f"14_after_confirm_{slot_id}.png"))
                            # Post-confirm: back may be True while recruit is
                            # gone (TRAINING) - do NOT require recruit_button.
                            bgr = _resolve_to_panel(
                                task, adapter, bgr_r, sleep_fn, debug_dir,
                                f"14_after_esc_panel_{slot_id}")
                        else:
                            # use_resources=False: ONE ESC dismisses popup, never confirm
                            if len(adapter.escs) >= MAX_ESC:
                                _stop("ESC budget exhausted for popup dismiss")
                            adapter.send_key("{ESC}")
                            report.popup_dismiss_escs += 1
                            sleep_fn(0.5)
                            bgr = adapter.capture_game_area()
                            save_debug(bgr, os.path.join(
                                debug_dir, f"14_after_popup_esc_{slot_id}.png"))
                            # Dismiss may land Detail (recruit may be gone if
                            # a prior attempt started training) or panel ->
                            # same navigation resolver as the confirm path.
                            bgr = _resolve_to_panel(
                                task, adapter, bgr, sleep_fn, debug_dir,
                                f"14_after_detail_esc_{slot_id}")
                    else:
                        # No popup: post-recruit navigation via the same
                        # resolver (DETAIL back persists with recruit gone ->
                        # ONE ESC; already panel -> no ESC; else <=1 probe).
                        st = task._detect_state(bgr_r)
                        print(f"  no popup, state after recruit={st.value}")
                        bgr = _resolve_to_panel(
                            task, adapter, bgr_r, sleep_fn, debug_dir,
                            f"14_after_esc_panel_{slot_id}")

                    # Re-detect idle for THIS slot (box identity, fail-closed)
                    sleep_fn(0.5)
                    bgr = _ensure_panel(task, adapter, bgr, sleep_fn,
                                        debug_dir, f"recheck_{slot_id}")
                    hits2 = detect_idle_multi(task, bgr)
                    still = any(_slot_id_of(h) == slot_id for h in hits2)
                    report.final_idle_counts = count_idle_by_facility(hits2)
                    report.final_idle_slots = idle_slots_of(hits2)
                    print(f"  recheck slot={slot_id}: still_idle={still} "
                          f"counts={report.final_idle_counts} "
                          f"slots={report.final_idle_slots}")
                    if not still:
                        slot_done = True
                        recruited += 1
                        report.recruited += 1
                        report.recruit_slots.append({
                            "slot": slot_id,
                            "facility": facility,
                            "box": slot_box,
                            "attempt": slot_attempts,
                            "level": target_level,
                            "troop_cell_index": troop_cell_index,
                        })
                        print(f"  slot RECRUITED ({slot_id}/{facility}) "
                              f"{len(report.recruit_slots)}/{MAX_SLOTS}")
                        break
                    if slot_attempts >= 2:
                        _stop(f"Slot still idle after 1 retry for {slot_id} "
                              f"box={slot_box} -> fail-closed STOP")
                if not slot_done:
                    _stop(f"Slot loop ended without success for {slot_id}")

            final_hits = detect_idle_multi(task, bgr)
            report.final_idle_counts = count_idle_by_facility(final_hits)
            report.final_idle_slots = idle_slots_of(final_hits)
            if final_hits:
                # leftover idle after visiting all 4 slots is reported only
                # (each slot was fail-closed skipped or already recruited)
                remaining = count_idle_by_facility(final_hits)
                print(f"  final idle remaining: {remaining} "
                      f"slots={report.final_idle_slots} "
                      f"recruited={len(report.recruit_slots)}/{MAX_SLOTS}")

        if report.collected == 0 and report.recruited == 0:
            detection_only = True
        report.detection_only = detection_only

        # --- PHASE 3: CLOSE ----------------------------------------------
        print("\n[PHASE 3] CLOSE via map_menu (20,622) -> verify MAIN_CITY (never ESC)")
        if len(adapter.clicks) + 1 > MAX_CLICKS:
            _stop(f"No click budget for close ({len(adapter.clicks)}/{MAX_CLICKS})")
        bgr = _ensure_panel(task, adapter, bgr, sleep_fn, debug_dir, "pre_close")
        h0, w0 = bgr.shape[:2]
        mx, my = _center_absolute(MAP_MENU_BOX, (w0, h0))
        print(f"  map_menu ({mx},{my}) from box {MAP_MENU_BOX} in {w0}x{h0} => (20,622)")
        adapter.click(mx, my, target="map_menu")
        sleep_fn(1.8)
        bgr_c = adapter.capture_game_area()
        save_debug(bgr_c, os.path.join(debug_dir, "04_close.png"))
        save_click_debug(bgr_c, os.path.join(debug_dir, "04_close_click_debug.png"), mx, my)
        er5, er5_score = entry_recovery.detect_state(bgr_c)
        report.terminal_state = er5.value
        print(f"[Close] entry_recovery => {er5.value} score={er5_score:.4f}")
        if er5 == EntryState.MAIN_CITY:
            report.close_verified = True
        else:
            print("  not MAIN_CITY after first map_menu -> allow ONE 2nd map_menu if budget")
            if len(adapter.clicks) >= MAX_CLICKS:
                _stop(f"No budget for 2nd map_menu ({len(adapter.clicks)}/{MAX_CLICKS})")
            h2, w2 = bgr_c.shape[:2]
            mx2, my2 = _center_absolute(MAP_MENU_BOX, (w2, h2))
            adapter.click(mx2, my2, target="map_menu")
            sleep_fn(1.2)
            bgr_c2 = adapter.capture_game_area()
            save_debug(bgr_c2, os.path.join(debug_dir, "04_close_retry.png"))
            save_click_debug(bgr_c2, os.path.join(debug_dir,
                                                  "04_close_retry_click_debug.png"), mx2, my2)
            er6, er6_score = entry_recovery.detect_state(bgr_c2)
            report.terminal_state = er6.value
            print(f"[Close retry] entry_recovery => {er6.value} score={er6_score:.4f}")
            if er6 == EntryState.MAIN_CITY:
                report.close_verified = True
            else:
                _stop(f"Close not MAIN_CITY after 2nd map_menu ({er6.value})")

        if not report.close_verified:
            _stop("Close not verified MAIN_CITY")
        if detection_only:
            report.overall = "PASS_DETECTION_ONLY"
            report.reason = (f"Navigation PASS_DETECTION_ONLY: collected={report.collected} "
                             f"recruited={report.recruited} ready0/idle0 path")
        else:
            report.overall = "PASS"
            report.reason = (f"Collected {report.collected}, recruited {report.recruited}, "
                             f"panel open + close verified MAIN_CITY")

    except SafetyViolation as e:
        report.overall = "FAIL"
        report.safety_violation = str(e)
        report.reason = f"Safety violation: {e}"
        print(f"\n[SAFETY VIOLATION] {e}")
        traceback.print_exc()
    except _StopFlow as st:
        report.overall = "FAIL"
        report.reason = st.reason
    except Exception as e:
        report.overall = "FAIL"
        report.reason = f"Exception: {e}"
        print(f"\n[EXCEPTION] {e}")
        traceback.print_exc()
    finally:
        report.clicks = [dict(c) for c in adapter.clicks]
        report.escs_used = len(adapter.escs)
        report.captures_used = adapter.captures

    report.exit_code = 0 if report.overall in ("PASS", "PASS_DETECTION_ONLY") else 1
    _print_summary(report, debug_dir)
    return report


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Army full flow live validation (collect+recruit+close)")
    p.add_argument("--use-resources", action="store_true", default=None,
                   help="Click resource popup confirm (default False)")
    p.add_argument("--no-use-resources", action="store_true",
                   help="Force use_resources=False")
    p.add_argument("--level", type=int, default=None,
                   help="target_level 1..4 (default 2)")
    p.add_argument("--troop-cell", type=int, default=None,
                   help="0-based troop cell index (default 1 = 2nd cell)")
    return p.parse_args(argv)


def resolve_config(args=None, env=None):
    env = env if env is not None else os.environ
    if args is None:
        args = parse_args([])
    use_resources = False
    if args.no_use_resources:
        use_resources = False
    elif args.use_resources:
        use_resources = True
    elif env.get("ARMY_USE_RESOURCES"):
        use_resources = env["ARMY_USE_RESOURCES"].strip().lower() in ("1", "true", "yes")
    level = args.level
    if level is None:
        level = int(env.get("ARMY_TARGET_LEVEL", "2"))
    cell = args.troop_cell
    if cell is None:
        cell = int(env.get("ARMY_TROOP_CELL", str(TROOP_CELL_INDEX_DEFAULT)))
    return use_resources, level, cell


def main():
    args = parse_args()
    use_resources, level, cell = resolve_config(args)
    print("=" * 70)
    print("AOZ ARMY FULL FLOW - LIVE VALIDATION (SAFE)")
    print("=" * 70)
    print(_CLICK_FORMULA)
    print(_ESC_FORMULA)
    print(f"Budget: {MAX_CLICKS} clicks, {MAX_ESC} ESC, {MAX_CAPTURES} captures")
    print(f"Allowed: {sorted(ALLOWED_CLICK_FRAMES)}")
    print(f"Forbidden: {sorted(FORBIDDEN_CLICK_FRAMES)}")
    print(f"Config: use_resources={use_resources} level={level} troop_cell={cell}")
    print()

    debug_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "debug", "army_full")
    os.makedirs(debug_dir, exist_ok=True)

    print("[Init] Connecting LDPlayerAdapter (title .*Farm_1.*)...")
    from ldplayer_adapter import LDPlayerAdapter
    base_adapter = LDPlayerAdapter()
    try:
        base_adapter.connect()
    except Exception as e:
        print(f"[FATAL] connect failed: {e}")
        traceback.print_exc()
        sys.exit(2)
    print(f"[Init] Connected hwnd={base_adapter._hwnd}")

    report = run_full_flow(
        base_adapter,
        debug_dir=debug_dir,
        use_resources=use_resources,
        target_level=level,
        troop_cell_index=cell,
    )
    sys.exit(report.exit_code)


if __name__ == "__main__":
    main()
