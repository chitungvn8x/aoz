"""
Offline unit tests for live_validation_full (COLLECT + RECRUIT + CLOSE).

Covers (user-approved scenarios):
  (a) Phase1 multi-collect then phase2 recruit path (mock sequence)
  (b) Stabilize: click tab2 (Level 2) BEFORE configured level select
  (c) Even level -> frame_troop_type_strip_even, troop_cell_index 1 -> 2nd cell
  (d) Popup use_resources False -> no confirm click; True -> confirm once
  (e) Retry once when slot still idle; fail-closed after 2nd fail
  (f) Budget: no spare; ESC not used for close (map_menu only)
  (g) Detection-only: ready=0 at start; idle=0 after collect -> skip recruit -> close PASS
  (h) 4-slot grid: constants/geometry, per-slot counts 2->1->0, off-grid excluded,
      recruit order r1c1->r1c2->r1c3->r2c1 with grid box centers, retry-once per slot
  (i) ensure_panel hierarchy (BUG1): ENTRY+header/idle -> proceed no re-arrow;
      true ENTRY no evidence -> arrow open; DETAIL -> one ESC to panel
  (j) multi-collect clicks EXACTLY N targets when N badges match (BUG2 no regression)
  (k) real debug/army_full/02_panel.png: r1c1+r2c1 thu-nhan (r2c1 box was
      missing -> only 1 collected; box now in COLLECT_REF_BOXES)
  (l) collect settle re-scan after targets=[] catches late badge before
      declaring done ([b1],[],[b1,b2],... -> 3 clicks, documented)
  (m) phase2 label missing (toast) + known grid slot -> recruit proceeds;
      unknown/off-grid box -> never a recruit slot (fail-closed)
  (n) post-confirm navigation resolver (LIVE FAIL 14_after_confirm_r1c1:
      back=True recruit=False TRAINING Detail) -> ONE ESC -> panel ->
      continue next slot; already panel -> no ESC; neither after 1 ESC ->
      fail-closed; entry gate still requires back+recruit
"""

import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from army_task import (
    ArmyTask, ArmyConfig, ArmyState, _strip_absolute, _center_absolute,
    LEVEL_STRIP_OFFSETS, TROOP_EVEN_OFFSETS, TROOP_ODD_OFFSETS,
    COLLECT_REF_BOXES, COLLECT_MATCH_THRESHOLD,
    SLOT_IDLE_REF_BOXES, SLOT_IDLE_SLOT_IDS, SLOT_IDLE_FACILITY,
    SLOT_IDLE_RECRUIT_ORDER, SLOT_IDLE_Y1_MIN, SLOT_IDLE_Y1_MAX,
    SLOT_IDLE_ROW2_Y1_MIN, SLOT_IDLE_MECH_X1_MIN, SLOT_IDLE_MATCH_THRESHOLD,
    facility_from_box, slot_idle_slot_id,
)
from entry_recovery import EntryState
from live_validation_full import (
    SafetyAuditedAdapter,
    SafetyViolation,
    run_full_flow,
    parse_args,
    resolve_config,
    detect_idle_multi,
    count_idle_by_facility,
    count_idle_by_slot,
    idle_slots_of,
    _slot_id_of,
    _troop_frame_and_offset,
    _ensure_panel,
    _panel_open_ok,
    _panel_header_ok,
    _resolve_to_panel,
    _detail_back_present,
    _verify_detail_open,
    _StopFlow,
    SLOT_IDLE_REF_BOXES,
    MAX_CLICKS,
    MAX_ESC,
    MAX_CAPTURES,
    MAX_SWIPE,
    MAX_COLLECTS,
    MAX_SLOTS,
    ALLOWED_CLICK_FRAMES,
    FORBIDDEN_CLICK_FRAMES,
    MAP_MENU_BOX,
    TROOP_CELL_INDEX_DEFAULT,
    _CLICK_FORMULA,
    _ESC_FORMULA,
)

W, H = 400, 652

BARRACKS_BOX = SLOT_IDLE_REF_BOXES[0]
BARRACKS_BOX2 = SLOT_IDLE_REF_BOXES[1]
MECH_BOX = SLOT_IDLE_REF_BOXES[2]
MECH_BOX2 = SLOT_IDLE_REF_BOXES[3]
ALL_SLOT_BOXES = list(SLOT_IDLE_REF_BOXES)


class MockBaseAdapter:
    def __init__(self):
        self._hwnd = 12345
        self.click_log = []
        self.key_log = []
        self._img = np.zeros((H, W, 3), dtype=np.uint8)

    def capture_game_area(self):
        return self._img

    def click(self, x, y):
        self.click_log.append((int(x), int(y)))

    def send_key(self, key):
        self.key_log.append(key)

    def game_to_screen(self, x, y):
        return (x, y)


class _PanelTaskAdapter(MockBaseAdapter):
    """Adapter for direct _ensure_panel tests (same interface as MockBase)."""
    pass


class FakeEntryRecovery:
    def __init__(self, states=None):
        self.states = list(states or [EntryState.MAIN_CITY])
        self.i = 0
        self.toggles = []
        self.detect_calls = 0

    def detect_state(self, screenshot):
        st = self.states[min(self.i, len(self.states) - 1)]
        self.i += 1
        self.detect_calls += 1
        return (st, 0.05)

    def toggle_entry_state(self, current, target, **kw):
        self.toggles.append((current, target))
        return True


class ScriptedList:
    def __init__(self, seq):
        self.seq = [list(s) if isinstance(s, list) else s for s in seq]
        self.i = 0

    def __call__(self, ss=None):
        v = self.seq[min(self.i, len(self.seq) - 1)]
        self.i += 1
        if isinstance(v, list):
            return list(v)
        return v


class ScriptedHits:
    """Returns copies of scripted idle-hit lists (for detect_idle_multi patch)."""

    def __init__(self, seq):
        self.seq = [list(s) for s in seq]
        self.i = 0

    def __call__(self, task, screenshot):
        if not self.seq:
            return []
        v = self.seq[min(self.i, len(self.seq) - 1)]
        self.i += 1
        return [dict(h) for h in v]


def _stub(frame, det, score=None):
    s = score if score is not None else (0.05 if det else 1.0)
    frame.detect = lambda ss, *a, **k: (det, s)


class UIContext:
    """Drives frame detects / _detect_state from click+key side effects.

    recruit_gone models the live post-recruit Detail screen: once recruiting
    starts (popup confirmed, or recruit clicked with no popup) the slot is
    TRAINING and frame_recruit_button disappears while
    frame_detail_back_button stays (measured 14_after_confirm_r1c1.png:
    back 0.0408 True / recruit 0.6348 False / header 1.0000 NOT). Reset when
    leaving Detail (ESC->panel) or re-entering a slot.
    auto_panel_after_confirm simulates the game auto-returning to the panel
    after popup Confirm (resolver must then use NO ESC).
    """

    def __init__(self, popup_after_recruit=False, auto_panel_after_confirm=False):
        self.phase = "ENTRY"  # ENTRY | PANEL | DETAIL
        self.popup = False
        self.popup_after_recruit = popup_after_recruit
        self.auto_panel_after_confirm = auto_panel_after_confirm
        self.recruit_gone = False
        self.confirm_seen = 0

    def on_click(self, target):
        if target == "frame_quick_menu_arrow":
            self.phase = "PANEL"
        elif target == "frame_slot_idle":
            self.phase = "DETAIL"
            self.popup = False
            self.recruit_gone = False
        elif target == "frame_recruit_button":
            self.phase = "DETAIL"
            self.popup = bool(self.popup_after_recruit)
            if not self.popup:
                self.recruit_gone = True  # recruit started immediately -> TRAINING
        elif target == "frame_resource_popup_confirm":
            self.confirm_seen += 1
            self.popup = False
            self.recruit_gone = True  # resources paid -> slot TRAINING
            self.phase = "PANEL" if self.auto_panel_after_confirm else "DETAIL"
        elif target == "map_menu":
            self.phase = "ENTRY"
            self.popup = False
            self.recruit_gone = False

    def on_key(self, key):
        if key == "{ESC}":
            if self.popup:
                self.popup = False
                self.phase = "DETAIL"
            elif self.phase == "DETAIL":
                self.phase = "PANEL"
                self.recruit_gone = False  # next Detail entry shows recruit again


class TracingAdapter(MockBaseAdapter):
    def __init__(self, ui: UIContext):
        super().__init__()
        self.ui = ui

    def click(self, x, y):
        # target inferred later by SafetyAuditedAdapter; record raw
        super().click(x, y)

    def send_key(self, key):
        super().send_key(key)
        self.ui.on_key(key)


def make_task(base, ui, ready_seq=None, targets_seq=None, labels_visible=True):
    task = ArmyTask(base, config=ArmyConfig(use_resources=False, target_level=2,
                                            troop_slot=2))
    task.screenshot_dir = None
    task.lifecycle_state = "READY"

    def is_present(name, ss=None):
        if name == "frame_recruit_panel_header":
            return ui.phase == "PANEL"
        if name == "frame_detail_back_button":
            return ui.phase == "DETAIL"
        if name == "frame_recruit_button":
            # gone while the slot is TRAINING (recruit_gone) on Detail
            return ui.phase == "DETAIL" and not ui.recruit_gone
        if name == "frame_resource_popup":
            return bool(ui.popup)
        if name == "frame_resource_popup_confirm":
            return bool(ui.popup)
        if name in ("frame_barracks_label", "frame_mech_workshop_label"):
            # labels_visible=False simulates the post-collect golden toast
            # covering BOTH facility labels (measured 0.89-1.00) while the
            # panel/cards remain visible.
            return labels_visible and ui.phase == "PANEL"
        if name == "frame_slot_idle":
            return ui.phase == "PANEL"
        if name in ("frame_level_tab_strip", "frame_troop_type_strip_even",
                    "frame_troop_type_strip_odd"):
            return ui.phase == "DETAIL"
        return False

    task._is_present = is_present

    def detect_state(ss):
        if ui.popup:
            return ArmyState.RECRUIT_RESOURCE_POPUP
        if ui.phase == "DETAIL":
            task._facility_context = task._facility_context or "barracks"
            return ArmyState.ARMY_DETAIL_OPEN
        if ui.phase == "PANEL":
            return ArmyState.ARMY_MENU_OPEN
        return ArmyState.ENTRY

    task._detect_state = detect_state

    # frame.detect used by _panel_header_ok / _verify_detail_open helpers
    def f_header(ss, *a, **k):
        return (ui.phase == "PANEL", 0.05 if ui.phase == "PANEL" else 1.0)

    def f_back(ss, *a, **k):
        return (ui.phase == "DETAIL", 0.05 if ui.phase == "DETAIL" else 1.0)

    def f_recruit(ss, *a, **k):
        det = ui.phase == "DETAIL" and not ui.recruit_gone
        return (det, 0.05 if det else 1.0)

    def f_popup(ss, *a, **k):
        return (bool(ui.popup), 0.05 if ui.popup else 1.0)

    def f_confirm(ss, *a, **k):
        return (bool(ui.popup), 0.05 if ui.popup else 1.0)

    def f_barracks(ss, *a, **k):
        return (labels_visible and ui.phase == "PANEL",
                0.05 if ui.phase == "PANEL" else 1.0)

    def f_mech(ss, *a, **k):
        return (labels_visible and ui.phase == "PANEL",
                0.05 if ui.phase == "PANEL" else 1.0)

    task.frames["frame_recruit_panel_header"].detect = f_header
    task.frames["frame_detail_back_button"].detect = f_back
    task.frames["frame_recruit_button"].detect = f_recruit
    task.frames["frame_resource_popup"].detect = f_popup
    task.frames["frame_resource_popup_confirm"].detect = f_confirm
    task.frames["frame_barracks_label"].detect = f_barracks
    task.frames["frame_mech_workshop_label"].detect = f_mech
    # level/troop presence for any residual checks
    _stub(task.frames["frame_level_tab_strip"], True)
    _stub(task.frames["frame_troop_type_strip_even"], True)
    _stub(task.frames["frame_troop_type_strip_odd"], True)
    _stub(task.frames["frame_slot_idle"], True)
    _stub(task.frames["frame_quick_menu_arrow"], True)

    if ready_seq is not None:
        task.detect_ready_slots = ScriptedList(ready_seq)
    if targets_seq is not None:
        task.detect_collect_targets = ScriptedList(targets_seq)
    return task


def run_flow(ready_seq=None, targets_seq=None, idle_seq=None,
             entry_states=None, popup_after_recruit=False,
             use_resources=False, target_level=2, troop_cell_index=1,
             collect_enabled=True, labels_visible=True,
             auto_panel_after_confirm=False):
    """Run run_full_flow with scripted detections. idle_seq: list of hit-lists."""
    ui = UIContext(popup_after_recruit=popup_after_recruit,
                   auto_panel_after_confirm=auto_panel_after_confirm)
    base = TracingAdapter(ui)
    task = make_task(
        base, ui,
        ready_seq=ready_seq if ready_seq is not None else [[]],
        targets_seq=targets_seq if targets_seq is not None else [[]],
        labels_visible=labels_visible,
    )
    er = FakeEntryRecovery(entry_states or [EntryState.MAIN_CITY])
    debug_dir = tempfile.mkdtemp(prefix="army_full_")

    # Patch detect_idle_multi in module (also used by helpers)
    import live_validation_full as lvf
    idle_script = ScriptedHits(idle_seq if idle_seq is not None else [[]])
    original_idle = lvf.detect_idle_multi
    lvf.detect_idle_multi = lambda task_, ss: idle_script(task_, ss)

    # Wrap adapter click to advance UI by target
    original_safety_click = SafetyAuditedAdapter.click

    def tracked_click(self, x, y, target=None):
        tgt = target
        if tgt is None and abs(int(x) - MAP_MENU_BOX and int(x) - 20) <= 4:
            tgt = "map_menu"
        # determine target via same rules as safety (simplified)
        if tgt is None:
            # match by known positions is handled inside safety; pre-label via coords
            # SafetyAuditedAdapter will raise if unlabeled — pass through target
            pass
        # Call original but capture target from safety path
        # We intercept by wrapping base after safety logs
        before = len(self.clicks)
        result = original_safety_click(self, x, y, target=target)
        if len(self.clicks) > before:
            ui.on_click(self.clicks[before]["target"])
        return result

    try:
        SafetyAuditedAdapter.click = tracked_click
        report = lvf.run_full_flow(
            base,
            debug_dir=debug_dir,
            sleep_fn=lambda s: None,
            task=task,
            entry_recovery=er,
            use_resources=use_resources,
            target_level=target_level,
            troop_cell_index=troop_cell_index,
        )
    finally:
        SafetyAuditedAdapter.click = original_safety_click
        lvf.detect_idle_multi = original_idle
    return report, base, task, er, ui, debug_dir


def arrow_xy(task):
    f = task.frames["frame_quick_menu_arrow"]
    return _strip_absolute(f.ref_box, (0.90, 0.50), (W, H))


def box_xy(box):
    return _center_absolute(box, (W, H))


def map_menu_xy():
    return _center_absolute(MAP_MENU_BOX, (W, H))


def level_xy(offset):
    f_box = ((0.0225, 0.0015), (0.9275, 0.0445))
    return _strip_absolute(f_box, offset, (W, H))


def troop_even_xy(offset):
    f_box = ((0.3675, 0.7025), (0.6225, 0.7715))
    return _strip_absolute(f_box, offset, (W, H))


def recruit_xy():
    return _center_absolute(((0.6075, 0.9356), (0.93, 0.9908)), (W, H))


def confirm_xy():
    return _center_absolute(((0.35, 0.7132), (0.655, 0.7745)), (W, H))


def hit(box, facility, score=0.05):
    return {"box": box, "score": score, "facility": facility}


def slot_hit(slot_id, score=0.05):
    """Grid hit with explicit slot identity (as detect_idle_slot_hits emits)."""
    return {
        "slot": slot_id,
        "box": SLOT_IDLE_REF_BOXES[SLOT_IDLE_SLOT_IDS.index(slot_id)],
        "score": score,
        "facility": SLOT_IDLE_FACILITY[slot_id],
    }


def all4_hits():
    return [slot_hit(sid) for sid in SLOT_IDLE_SLOT_IDS]


def drop_slot(hits, slot_id):
    return [h for h in hits if _slot_id_of(h) != slot_id]


def idle_seq_single_barracks_recruit(n_trail=5):
    """Calls: _count_panel after panel, _count_panel after collect,
    phase2 pre-slot, recheck success, barracks-exit, mech-exit, finals..."""
    return [
        [hit(BARRACKS_BOX, "barracks")],
        [hit(BARRACKS_BOX, "barracks")],
        [hit(BARRACKS_BOX, "barracks")],
        [],
    ] + [[] for _ in range(n_trail)]


class TestBudgets(unittest.TestCase):
    def test_budget_constants(self):
        self.assertEqual(MAX_COLLECTS, 8)
        self.assertEqual(MAX_SLOTS, 4)
        self.assertEqual(MAX_CLICKS, 32)
        self.assertEqual(MAX_ESC, 9)
        self.assertEqual(MAX_CAPTURES, 24)
        self.assertEqual(MAX_SWIPE, 0)
        self.assertEqual(TROOP_CELL_INDEX_DEFAULT, 1)
        self.assertIn("32", _CLICK_FORMULA)
        self.assertIn("9", _ESC_FORMULA)

    def test_allowed_and_forbidden(self):
        self.assertEqual(
            ALLOWED_CLICK_FRAMES,
            {
                "frame_quick_menu_arrow",
                "frame_collect_button",
                "frame_slot_idle",
                "frame_level_tab_strip",
                "frame_troop_type_strip_even",
                "frame_troop_type_strip_odd",
                "frame_recruit_button",
                "frame_resource_popup_confirm",
                "map_menu",
            },
        )
        self.assertIn("frame_detail_back_button", FORBIDDEN_CLICK_FRAMES)
        self.assertNotIn("map_menu", FORBIDDEN_CLICK_FRAMES)

    def test_click_budget_no_spare(self):
        a = SafetyAuditedAdapter(MockBaseAdapter())
        for _ in range(MAX_CLICKS):
            a.click(20, 622, target="map_menu")
        self.assertEqual(len(a.clicks), MAX_CLICKS)
        with self.assertRaises(SafetyViolation):
            a.click(20, 622, target="map_menu")

    def test_forbidden_blocked(self):
        a = SafetyAuditedAdapter(MockBaseAdapter())
        for name in FORBIDDEN_CLICK_FRAMES:
            with self.assertRaises(SafetyViolation):
                a.click(10, 10, target=name)
        with self.assertRaises(SafetyViolation):
            a.click(10, 10)  # unlabeled

    def test_esc_budget(self):
        a = SafetyAuditedAdapter(MockBaseAdapter())
        for _ in range(MAX_ESC):
            a.send_key("{ESC}")
        with self.assertRaises(SafetyViolation):
            a.send_key("{ESC}")
        with self.assertRaises(SafetyViolation):
            a.send_key("{ENTER}")

    def test_swipe_forbidden(self):
        a = SafetyAuditedAdapter(MockBaseAdapter())
        with self.assertRaises(SafetyViolation):
            a.swipe(1, 2, 3, 4)

    def test_capture_budget(self):
        a = SafetyAuditedAdapter(MockBaseAdapter())
        for _ in range(MAX_CAPTURES):
            a.capture_game_area()
        with self.assertRaises(SafetyViolation):
            a.capture_game_area()


class TestConfig(unittest.TestCase):
    def test_cli_env_overrides(self):
        args = parse_args(["--use-resources", "--level", "3", "--troop-cell", "0"])
        ur, lvl, cell = resolve_config(args, env={})
        self.assertTrue(ur)
        self.assertEqual(lvl, 3)
        self.assertEqual(cell, 0)

        args = parse_args([])
        ur, lvl, cell = resolve_config(args, env={
            "ARMY_USE_RESOURCES": "true",
            "ARMY_TARGET_LEVEL": "4",
            "ARMY_TROOP_CELL": "1",
        })
        self.assertTrue(ur)
        self.assertEqual(lvl, 4)
        self.assertEqual(cell, 1)

        args = parse_args([])
        ur, lvl, cell = resolve_config(args, env={})
        self.assertFalse(ur)
        self.assertEqual(lvl, 2)
        self.assertEqual(cell, 1)

    def test_no_use_resources_flag_wins(self):
        args = parse_args(["--use-resources", "--no-use-resources"])
        ur, lvl, cell = resolve_config(args, env={"ARMY_USE_RESOURCES": "true"})
        self.assertFalse(ur)


class TestTroopOffset(unittest.TestCase):
    def test_even_cell1_is_second_cell(self):
        name, off = _troop_frame_and_offset(2, 1)
        self.assertEqual(name, "frame_troop_type_strip_even")
        self.assertEqual(off, TROOP_EVEN_OFFSETS[2])  # 2nd cell key

    def test_odd_level_uses_odd_strip(self):
        name, off = _troop_frame_and_offset(3, 1)
        self.assertEqual(name, "frame_troop_type_strip_odd")
        self.assertEqual(off, TROOP_ODD_OFFSETS[2])

    def test_cell0_first(self):
        name, off = _troop_frame_and_offset(2, 0)
        self.assertEqual(off, TROOP_EVEN_OFFSETS[1])


class TestIdleMulti(unittest.TestCase):
    def test_count_by_facility(self):
        hits = [hit(BARRACKS_BOX, "barracks"), hit(BARRACKS_BOX2, "barracks"),
                hit(MECH_BOX, "mech")]
        counts = count_idle_by_facility(hits)
        self.assertEqual(counts, {"barracks": 2, "mech": 1})

    def test_count_by_slot_and_idle_slots_order(self):
        hits = [slot_hit("r2c1"), slot_hit("r1c3"), slot_hit("r1c2"),
                slot_hit("r1c1")]  # shuffled input
        counts = count_idle_by_slot(hits)
        self.assertEqual(counts, {"r1c1": 1, "r1c2": 1, "r1c3": 1, "r2c1": 1})
        self.assertEqual(idle_slots_of(hits), list(SLOT_IDLE_SLOT_IDS))
        # facility counts 2/2 from slot identity
        self.assertEqual(count_idle_by_facility(hits),
                         {"barracks": 2, "mech": 2})
        # 2 -> 1 -> 0 progression per facility
        h = all4_hits()
        self.assertEqual(count_idle_by_facility(h), {"barracks": 2, "mech": 2})
        h = drop_slot(h, "r1c1")
        self.assertEqual(count_idle_by_facility(h), {"barracks": 1, "mech": 2})
        self.assertEqual(idle_slots_of(h), ["r1c2", "r1c3", "r2c1"])
        h = drop_slot(h, "r1c2")
        self.assertEqual(count_idle_by_facility(h), {"barracks": 0, "mech": 2})
        h = drop_slot(h, "r1c3")
        self.assertEqual(count_idle_by_facility(h), {"barracks": 0, "mech": 1})
        h = drop_slot(h, "r2c1")
        self.assertEqual(count_idle_by_facility(h), {"barracks": 0, "mech": 0})
        self.assertEqual(idle_slots_of(h), [])

    def test_off_grid_hit_excluded(self):
        """r2c3 promo-card match (or any off-grid box) never becomes a slot."""
        off = {"box": ((0.4625, 0.3651), (0.5675, 0.3912)),
               "score": 0.0752, "facility": "mech"}  # measured off-grid r2c3
        self.assertIsNone(slot_idle_slot_id(off["box"]))
        self.assertIsNone(_slot_id_of(off))
        counts = count_idle_by_slot([off])
        self.assertEqual(counts, {sid: 0 for sid in SLOT_IDLE_SLOT_IDS})
        self.assertEqual(idle_slots_of([off]), [])
        # grid + off-grid: only the grid slot counts
        mixed = [slot_hit("r1c1"), off]
        self.assertEqual(idle_slots_of(mixed), ["r1c1"])
        self.assertEqual(count_idle_by_facility(mixed), {"barracks": 1, "mech": 0})

    def test_grid_geometry_constants(self):
        self.assertEqual(len(SLOT_IDLE_REF_BOXES), 4)
        self.assertEqual(SLOT_IDLE_SLOT_IDS, ("r1c1", "r1c2", "r1c3", "r2c1"))
        self.assertEqual(SLOT_IDLE_RECRUIT_ORDER, ("r1c1", "r1c2", "r1c3", "r2c1"))
        self.assertEqual(SLOT_IDLE_FACILITY, {
            "r1c1": "barracks", "r1c2": "barracks",
            "r1c3": "mech", "r2c1": "mech",
        })
        # col pitch measured (79px then 78px on 400x652 -> 0.1975 / 0.195),
        # row pitch 0.115
        x = [b[0][0] for b in SLOT_IDLE_REF_BOXES[:3]]
        self.assertAlmostEqual(x[1] - x[0], 0.1975, places=9)
        self.assertAlmostEqual(x[2] - x[1], 0.195, places=9)
        self.assertAlmostEqual(x[2] - x[1], 0.1975, delta=0.005)
        y = [b[0][1] for b in SLOT_IDLE_REF_BOXES]
        self.assertAlmostEqual(y[3] - y[0], 0.115, places=3)
        self.assertEqual(SLOT_IDLE_REF_BOXES[3][0][0], SLOT_IDLE_REF_BOXES[0][0][0])
        # gates
        self.assertEqual(SLOT_IDLE_Y1_MIN, 0.24)
        self.assertEqual(SLOT_IDLE_Y1_MAX, 0.40)
        self.assertEqual(SLOT_IDLE_ROW2_Y1_MIN, 0.30)
        self.assertEqual(SLOT_IDLE_MECH_X1_MIN, 0.4)
        self.assertEqual(SLOT_IDLE_MATCH_THRESHOLD, 0.16)
        for box in SLOT_IDLE_REF_BOXES:
            self.assertTrue(SLOT_IDLE_Y1_MIN <= box[0][1] <= SLOT_IDLE_Y1_MAX)
            self.assertEqual(facility_from_box(box),
                             SLOT_IDLE_FACILITY[slot_idle_slot_id(box)])
        # collect attribution unchanged (r2c3 mech via y1 gate)
        self.assertEqual(facility_from_box(COLLECT_REF_BOXES[0]), "barracks")
        self.assertEqual(facility_from_box(COLLECT_REF_BOXES[3]), "mech")


class TestFullFlow(unittest.TestCase):
    def test_phase1_multi_collect_then_phase2_recruit(self):
        """Multi-collect (2 badges) then one barracks recruit -> close PASS."""
        ready_seq = [["barracks", "mech"], ["mech"], []]
        targets_seq = [
            [
                {"box": COLLECT_REF_BOXES[0], "score": 0.07, "facility": "barracks"},
                {"box": COLLECT_REF_BOXES[2], "score": 0.09, "facility": "mech"},
            ],
            [{"box": COLLECT_REF_BOXES[2], "score": 0.09, "facility": "mech"}],
            [],
        ]
        # idle: 3x barracks hits (panel inventories + pre-slot), then empty after recruit
        idle_seq = idle_seq_single_barracks_recruit()
        report, base, task, er, ui, dd = run_flow(
            ready_seq=ready_seq,
            targets_seq=targets_seq,
            idle_seq=idle_seq,
        )
        self.assertEqual(report.overall, "PASS", report.reason)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.collected, 2)
        self.assertEqual(report.collect_clicks, 2)
        self.assertEqual(report.recruited, 1)
        self.assertTrue(report.panel_open)
        self.assertTrue(report.close_verified)
        self.assertFalse(report.detection_only)
        targets = [c["target"] for c in report.clicks]
        # arrow + 2 collect + slot + level + troop + recruit + map_menu
        self.assertEqual(
            targets,
            [
                "frame_quick_menu_arrow",
                "frame_collect_button",
                "frame_collect_button",
                "frame_slot_idle",
                "frame_level_tab_strip",
                "frame_troop_type_strip_even",
                "frame_recruit_button",
                "map_menu",
            ],
        )
        self.assertEqual(report.level_stabilize_clicks, 1)
        self.assertEqual(report.level_target_skipped, 1)
        self.assertEqual(report.level_target_clicks, 0)
        self.assertEqual(report.troop_clicks, 1)
        self.assertEqual(report.escs_used, 1)  # detail -> panel after no popup
        # ESC never for close: last action is map_menu
        self.assertEqual(targets[-1], "map_menu")
        self.assertEqual(base.key_log.count("{ESC}"), 1)
        self.assertEqual(len(report.clicks), len(base.click_log))

    def test_stabilize_tab2_before_level_select(self):
        """Always click Level-2 tab first; level=2 skips second click."""
        idle_seq = idle_seq_single_barracks_recruit()
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=idle_seq,
            target_level=2,
        )
        self.assertEqual(report.overall, "PASS", report.reason)
        self.assertEqual(report.level_stabilize_clicks, 1)
        self.assertEqual(report.level_target_skipped, 1)
        level_clicks = [c for c in report.clicks if c["target"] == "frame_level_tab_strip"]
        self.assertEqual(len(level_clicks), 1)  # only stabilize, no re-click
        expect = level_xy(LEVEL_STRIP_OFFSETS[2])
        self.assertEqual((level_clicks[0]["x"], level_clicks[0]["y"]), expect)

    def test_level3_two_level_clicks_stabilize_then_target(self):
        idle_seq = idle_seq_single_barracks_recruit()
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=idle_seq,
            target_level=3,
        )
        self.assertEqual(report.overall, "PASS", report.reason)
        self.assertEqual(report.level_stabilize_clicks, 1)
        self.assertEqual(report.level_target_clicks, 1)
        level_clicks = [c for c in report.clicks if c["target"] == "frame_level_tab_strip"]
        self.assertEqual(len(level_clicks), 2)
        self.assertEqual(
            (level_clicks[0]["x"], level_clicks[0]["y"]),
            level_xy(LEVEL_STRIP_OFFSETS[2]),
        )
        self.assertEqual(
            (level_clicks[1]["x"], level_clicks[1]["y"]),
            level_xy(LEVEL_STRIP_OFFSETS[3]),
        )
        # odd level -> odd strip
        troop_clicks = [c for c in report.clicks
                        if c["target"] in ("frame_troop_type_strip_even",
                                           "frame_troop_type_strip_odd")]
        self.assertEqual(len(troop_clicks), 1)
        self.assertEqual(troop_clicks[0]["target"], "frame_troop_type_strip_odd")

    def test_even_level_even_strip_cell_index_1(self):
        idle_seq = idle_seq_single_barracks_recruit()
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=idle_seq,
            target_level=2,
            troop_cell_index=1,
        )
        self.assertEqual(report.overall, "PASS", report.reason)
        troop_clicks = [c for c in report.clicks
                        if c["target"] == "frame_troop_type_strip_even"]
        self.assertEqual(len(troop_clicks), 1)
        expect = troop_even_xy(TROOP_EVEN_OFFSETS[2])
        self.assertEqual((troop_clicks[0]["x"], troop_clicks[0]["y"]), expect)

    def test_popup_use_resources_false_no_confirm(self):
        idle_seq = idle_seq_single_barracks_recruit()
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=idle_seq,
            popup_after_recruit=True,
            use_resources=False,
        )
        self.assertEqual(report.overall, "PASS", report.reason)
        self.assertEqual(report.popup_confirms, 0)
        self.assertNotIn("frame_resource_popup_confirm",
                         [c["target"] for c in report.clicks])
        self.assertGreaterEqual(report.popup_dismiss_escs, 1)
        # ESC used for popup + detail->panel; never map via ESC for close
        self.assertEqual(report.clicks[-1]["target"], "map_menu")

    def test_popup_use_resources_true_confirm_once(self):
        idle_seq = idle_seq_single_barracks_recruit()
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=idle_seq,
            popup_after_recruit=True,
            use_resources=True,
        )
        self.assertEqual(report.overall, "PASS", report.reason)
        self.assertEqual(report.popup_confirms, 1)
        confirms = [c for c in report.clicks
                    if c["target"] == "frame_resource_popup_confirm"]
        self.assertEqual(len(confirms), 1)
        self.assertEqual(
            (confirms[0]["x"], confirms[0]["y"]),
            confirm_xy(),
        )
        self.assertEqual(report.clicks[-1]["target"], "map_menu")

    def test_post_confirm_recruit_gone_esc_then_next_slot(self):
        """LIVE FAIL repro (debug/army_full/14_after_confirm_r1c1.png):
        after popup Confirm the screen STAYS Detail - back=0.0408 True,
        recruit=0.6348 False (slot TRAINING, recruit gone), header=1.0000
        NOT. Old gate (back AND recruit) fail-closed 'After popup confirm
        not DETAIL/panel' with 0 ESC, stranding the loop on r1c1.
        Resolver: ONE ESC -> panel -> CONTINUE to next slot (r1c2)."""
        two = [slot_hit("r1c1"), slot_hit("r1c2")]
        after1 = [slot_hit("r1c2")]
        idle_seq = [
            two,      # phase1 panel inventory
            two,      # after collect
            two,      # pre r1c1
            after1,   # recheck r1c1 cleared -> recruited
            after1,   # pre r1c2
            [],       # recheck r1c2 cleared
            [],       # final
        ]
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=idle_seq,
            popup_after_recruit=True,
            use_resources=True,
        )
        self.assertEqual(report.overall, "PASS", report.reason)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.recruited, 2)
        self.assertEqual([s["slot"] for s in report.recruit_slots],
                         ["r1c1", "r1c2"])
        self.assertEqual(report.popup_confirms, 2)
        # exactly ONE resolver ESC per slot detail->panel; none on entry
        self.assertEqual(report.escs_used, 2)
        self.assertEqual(base.key_log.count("{ESC}"), 2)
        # post-ESC panel captures saved for both slots (debug contract)
        self.assertTrue(os.path.exists(
            os.path.join(dd, "14_after_esc_panel_r1c1.png")))
        self.assertTrue(os.path.exists(
            os.path.join(dd, "14_after_esc_panel_r1c2.png")))
        # confirm capture exists (the PNG the diagnosis was made from)
        self.assertTrue(os.path.exists(
            os.path.join(dd, "14_after_confirm_r1c1.png")))
        # entry gate before each recruit still saw recruit (2 entries)
        self.assertEqual(
            [c["target"] for c in report.clicks].count("frame_recruit_button"), 2)
        self.assertEqual(report.clicks[-1]["target"], "map_menu")
        self.assertTrue(report.close_verified)
        self.assertLessEqual(len(report.clicks), MAX_CLICKS)
        self.assertLessEqual(report.escs_used, MAX_ESC)

    def test_post_confirm_already_panel_no_esc(self):
        """Game auto-returns to panel after Confirm -> resolver branch 2:
        panel evidence (header OR idle_multi) -> already panel -> NO ESC."""
        idle_seq = [
            [slot_hit("r1c1")],  # phase1 panel inventory
            [slot_hit("r1c1")],  # after collect
            [slot_hit("r1c1")],  # pre r1c1
            [],                  # recheck r1c1 cleared
            [],                  # final
        ]
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=idle_seq,
            popup_after_recruit=True,
            use_resources=True,
            auto_panel_after_confirm=True,
        )
        self.assertEqual(report.overall, "PASS", report.reason)
        self.assertEqual(report.recruited, 1)
        self.assertEqual(report.popup_confirms, 1)
        self.assertEqual(report.escs_used, 0,
                         "already panel after confirm -> no ESC")
        self.assertEqual(base.key_log, [])
        self.assertEqual(report.clicks[-1]["target"], "map_menu")
        self.assertTrue(report.close_verified)

    def test_retry_once_then_success(self):
        """Slot still idle after first recruit attempt -> 1 retry then success."""
        # Calls: panel_count, after_collect, pre-slot, recheck a1 STILL IDLE,
        # recheck a2 cleared, barracks-exit, mech-exit, finals...
        idle_seq = [
            [hit(BARRACKS_BOX, "barracks")],
            [hit(BARRACKS_BOX, "barracks")],
            [hit(BARRACKS_BOX, "barracks")],
            [hit(BARRACKS_BOX, "barracks")],  # attempt1 recheck still idle
            [],  # attempt2 recheck cleared
            [], [], [], [],
        ]
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=idle_seq,
        )
        self.assertEqual(report.overall, "PASS", report.reason)
        self.assertEqual(report.retries_used, 1)
        self.assertEqual(report.recruited, 1)
        slot_clicks = [c for c in report.clicks if c["target"] == "frame_slot_idle"]
        self.assertEqual(len(slot_clicks), 2)
        # full slot sequence twice: slot+level+troop+recruit each attempt
        self.assertEqual(
            [c["target"] for c in report.clicks].count("frame_level_tab_strip"), 2)
        self.assertEqual(
            [c["target"] for c in report.clicks].count("frame_recruit_button"), 2)

    def test_fail_after_second_still_idle(self):
        """Still idle after retry -> fail-closed STOP."""
        always_idle = [
            [hit(BARRACKS_BOX, "barracks")] for _ in range(20)
        ]
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=always_idle,
        )
        self.assertEqual(report.overall, "FAIL")
        self.assertEqual(report.exit_code, 1)
        self.assertIn("still idle after 1 retry", report.reason)
        self.assertEqual(report.retries_used, 1)
        self.assertEqual(report.recruited, 0)
        # no close if stopped before phase3
        self.assertNotIn("map_menu", [c["target"] for c in report.clicks])
        self.assertLessEqual(len(report.clicks), MAX_CLICKS)

    def test_budget_no_spare_and_esc_not_for_close(self):
        idle_seq = idle_seq_single_barracks_recruit()
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=idle_seq,
        )
        self.assertEqual(report.overall, "PASS")
        self.assertLessEqual(len(report.clicks), MAX_CLICKS)
        self.assertLessEqual(report.escs_used, MAX_ESC)
        self.assertLessEqual(report.captures_used, MAX_CAPTURES)
        self.assertEqual(report.clicks[-1]["target"], "map_menu")
        # ESC never used to close panel
        self.assertEqual(base.key_log.count("{ESC}"), report.escs_used)
        # close uses map_menu coordinates
        last = report.clicks[-1]
        self.assertEqual((last["x"], last["y"]), map_menu_xy())
        for c in report.clicks:
            self.assertIn(c["target"], ALLOWED_CLICK_FRAMES)

    def test_detection_only_ready_zero_and_idle_zero(self):
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=[[], [], [], [], []],
        )
        self.assertEqual(report.overall, "PASS_DETECTION_ONLY")
        self.assertEqual(report.exit_code, 0)
        self.assertTrue(report.detection_only)
        self.assertEqual(report.collected, 0)
        self.assertEqual(report.recruited, 0)
        targets = [c["target"] for c in report.clicks]
        self.assertEqual(targets, ["frame_quick_menu_arrow", "map_menu"])
        self.assertEqual(report.escs_used, 0)
        self.assertTrue(report.close_verified)

    def test_idle_zero_after_collect_skip_recruit(self):
        ready_seq = [["barracks"], []]
        targets_seq = [
            [{"box": COLLECT_REF_BOXES[0], "score": 0.07, "facility": "barracks"}],
            [],
        ]
        report, base, task, er, ui, dd = run_flow(
            ready_seq=ready_seq,
            targets_seq=targets_seq,
            idle_seq=[[], [], [], [], []],
        )
        self.assertEqual(report.overall, "PASS")
        self.assertEqual(report.collected, 1)
        self.assertEqual(report.recruited, 0)
        targets = [c["target"] for c in report.clicks]
        self.assertEqual(
            targets,
            ["frame_quick_menu_arrow", "frame_collect_button", "map_menu"],
        )
        self.assertNotIn("frame_slot_idle", targets)
        self.assertNotIn("frame_recruit_button", targets)
        self.assertEqual(report.escs_used, 0)

    def test_entry_unknown_single_esc_then_fail(self):
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=[[]],
            entry_states=[EntryState.UNKNOWN, EntryState.UNKNOWN],
        )
        self.assertEqual(report.exit_code, 1)
        self.assertEqual(report.overall, "FAIL")
        self.assertIn("MAIN_CITY", report.reason)
        self.assertEqual(report.escs_used, 1)
        self.assertEqual(base.key_log, ["{ESC}"])
        self.assertEqual(len(base.click_log), 0)

    def test_barracks_before_mech_order(self):
        # Calls: panel_count, after_collect, pre-barracks, barracks-recheck,
        # barracks-exit (still mech present), pre-mech, mech-recheck, exits...
        idle_seq = [
            [hit(BARRACKS_BOX, "barracks"), hit(MECH_BOX, "mech")],
            [hit(BARRACKS_BOX, "barracks"), hit(MECH_BOX, "mech")],
            [hit(BARRACKS_BOX, "barracks"), hit(MECH_BOX, "mech")],
            [hit(MECH_BOX, "mech")],  # barracks recheck: barracks gone
            [hit(MECH_BOX, "mech")],  # barracks next while: no barracks hit -> break
            [hit(MECH_BOX, "mech")],  # pre-mech
            [],  # mech recheck cleared
            [], [], [],  # exits + finals
        ]
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=idle_seq,
        )
        self.assertEqual(report.overall, "PASS", report.reason)
        self.assertEqual(report.recruited, 2)
        facs = [s["facility"] for s in report.recruit_slots]
        self.assertEqual(facs, ["barracks", "mech"])
        slot_index = [i for i, c in enumerate(report.clicks)
                      if c["target"] == "frame_slot_idle"]
        self.assertEqual(len(slot_index), 2)

    def test_recruit_order_all_four_slots(self):
        """4-slot identity recruit: r1c1 -> r1c2 -> r1c3 -> r2c1, counts 2/2 -> 0/0."""
        a, b, c, d = ALL_SLOT_BOXES
        all4 = all4_hits()
        after_r1c1 = drop_slot(all4, "r1c1")
        after_r1c2 = drop_slot(after_r1c1, "r1c2")
        after_r1c3 = drop_slot(after_r1c2, "r1c3")
        # detect calls: panel, after-collect,
        # per slot: pre + recheck, then ONE merged final
        idle_seq = [
            all4,          # phase1 panel inventory
            all4,          # after collect
            all4,          # pre r1c1
            after_r1c1,    # recheck r1c1 cleared
            after_r1c1,    # pre r1c2
            after_r1c2,    # recheck r1c2 cleared
            after_r1c2,    # pre r1c3
            after_r1c3,    # recheck r1c3 cleared
            after_r1c3,    # pre r2c1
            [],            # recheck r2c1 cleared
            [],            # final merged detect
        ]
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=idle_seq,
        )
        self.assertEqual(report.overall, "PASS", report.reason)
        self.assertEqual(report.recruited, 4)
        self.assertEqual([s["slot"] for s in report.recruit_slots],
                         ["r1c1", "r1c2", "r1c3", "r2c1"])
        self.assertEqual([s["facility"] for s in report.recruit_slots],
                         ["barracks", "barracks", "mech", "mech"])
        self.assertEqual([s["box"] for s in report.recruit_slots],
                         [a, b, c, d])
        # slot clicks at each grid box center, in recruit order
        slot_clicks = [c for c in report.clicks if c["target"] == "frame_slot_idle"]
        self.assertEqual(len(slot_clicks), 4)
        self.assertEqual([(c["x"], c["y"]) for c in slot_clicks],
                         [box_xy(box) for box in ALL_SLOT_BOXES])
        # counts: start 2 barracks + 2 mech -> final 0/0
        self.assertEqual(report.initial_idle_counts, {"barracks": 2, "mech": 2})
        self.assertEqual(report.initial_idle_slots, list(SLOT_IDLE_SLOT_IDS))
        self.assertEqual(report.final_idle_counts, {"barracks": 0, "mech": 0})
        self.assertEqual(report.final_idle_slots, [])
        # budgets within formula
        self.assertLessEqual(len(report.clicks), MAX_CLICKS)
        self.assertLessEqual(report.escs_used, MAX_ESC)
        self.assertLessEqual(report.captures_used, MAX_CAPTURES)
        # 4 slots x (slot+level+troop+recruit) + arrow + map_menu; level=2 skips
        self.assertEqual(
            [c["target"] for c in report.clicks].count("frame_slot_idle"), 4)
        self.assertEqual(
            [c["target"] for c in report.clicks].count("frame_level_tab_strip"), 4)
        self.assertEqual(
            [c["target"] for c in report.clicks].count("frame_troop_type_strip_even"), 4)
        self.assertEqual(
            [c["target"] for c in report.clicks].count("frame_recruit_button"), 4)
        self.assertEqual(report.clicks[-1]["target"], "map_menu")
        self.assertEqual(report.escs_used, 4)  # detail->panel once per slot

    def test_retry_once_second_slot(self):
        """r1c2 still idle after attempt1 -> one retry, then continue r1c3/r2c1."""
        all4 = all4_hits()
        after_r1c1 = drop_slot(all4, "r1c1")
        after_r1c2 = drop_slot(after_r1c1, "r1c2")
        after_r1c3 = drop_slot(after_r1c2, "r1c3")
        idle_seq = [
            all4,          # phase1
            all4,          # after collect
            all4,          # pre r1c1
            after_r1c1,    # recheck r1c1 ok
            after_r1c1,    # pre r1c2
            after_r1c1,    # recheck r1c2 attempt1 STILL idle -> retry
            after_r1c2,    # recheck r1c2 attempt2 cleared
            after_r1c2,    # pre r1c3
            after_r1c3,    # recheck r1c3 cleared
            after_r1c3,    # pre r2c1
            [],            # recheck r2c1 cleared
            [],            # final
        ]
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=idle_seq,
        )
        self.assertEqual(report.overall, "PASS", report.reason)
        self.assertEqual(report.recruited, 4)
        self.assertEqual(report.retries_used, 1)
        # r1c2 clicked twice (attempt1 + attempt2), others once
        slot_clicks = [c for c in report.clicks if c["target"] == "frame_slot_idle"]
        self.assertEqual(len(slot_clicks), 5)
        r1c2_center = box_xy(ALL_SLOT_BOXES[1])
        self.assertEqual(
            [(c["x"], c["y"]) for c in slot_clicks].count(r1c2_center), 2)
        self.assertEqual([s["slot"] for s in report.recruit_slots],
                         ["r1c1", "r1c2", "r1c3", "r2c1"])
        # full slot sequence runs twice for r1c2
        self.assertEqual(
            [c["target"] for c in report.clicks].count("frame_recruit_button"), 5)
        self.assertEqual(report.final_idle_counts, {"barracks": 0, "mech": 0})
        self.assertEqual(report.final_idle_slots, [])

    def test_fail_after_second_still_idle_mentions_slot(self):
        """Retry exhausted on r1c1 -> reason names the slot, fail-closed."""
        always = [all4_hits() for _ in range(20)]
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=always,
        )
        self.assertEqual(report.overall, "FAIL")
        self.assertIn("still idle after 1 retry", report.reason)
        self.assertIn("r1c1", report.reason)
        self.assertEqual(report.retries_used, 1)
        self.assertEqual(report.recruited, 0)
        self.assertNotIn("map_menu", [c["target"] for c in report.clicks])

    def test_multi_collect_three_badges_clicks_exactly_three(self):
        """BUG2 guard: N positive thu-nhan boxes -> exactly N collect clicks
        (one per matched box center), then ready=0 -> close PASS."""
        t_barracks = {"box": COLLECT_REF_BOXES[0], "score": 0.0714,
                      "facility": "barracks"}
        t_mech1 = {"box": COLLECT_REF_BOXES[2], "score": 0.0949,
                   "facility": "mech"}
        t_mech2 = {"box": COLLECT_REF_BOXES[3], "score": 0.1574,
                   "facility": "mech"}
        ready_seq = [
            ["barracks", "mech"],  # initial
            ["mech"],              # after barracks collect
            ["mech"],              # after mech row1 collect (row2 badge remains)
            [],                    # after mech row2 collect
            [],                    # final stable
        ]
        targets_seq = [
            [t_barracks, t_mech1, t_mech2],
            [t_mech1, t_mech2],
            [t_mech2],
            [],
            [],                    # final_targets check
        ]
        # idle=0 after collect -> skip recruit, still close PASS
        idle_seq = [[] for _ in range(8)]
        report, base, task, er, ui, dd = run_flow(
            ready_seq=ready_seq,
            targets_seq=targets_seq,
            idle_seq=idle_seq,
        )
        self.assertEqual(report.overall, "PASS", report.reason)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.collected, 3)
        self.assertEqual(report.collect_clicks, 3)
        self.assertEqual(report.failed_facilities, [])
        self.assertEqual(report.ready_final, [])
        collect_clicks = [c for c in report.clicks
                          if c["target"] == "frame_collect_button"]
        self.assertEqual(len(collect_clicks), 3)
        # exactly the 3 positively-matched box centers, reading order
        self.assertEqual(
            [(c["x"], c["y"]) for c in collect_clicks],
            [box_xy(COLLECT_REF_BOXES[0]), box_xy(COLLECT_REF_BOXES[2]),
             box_xy(COLLECT_REF_BOXES[3])],
        )
        # no recruit clicks, close via map_menu only
        self.assertNotIn("frame_slot_idle", [c["target"] for c in report.clicks])
        self.assertEqual(report.clicks[-1]["target"], "map_menu")
        self.assertEqual(report.recruited, 0)

    def test_multi_collect_one_badge_clicks_exactly_one(self):
        """Live BUG2 run: only 1 positive box -> exactly 1 collect click
        (not forced to 3); ready clears -> close PASS."""
        t_barracks = {"box": COLLECT_REF_BOXES[0], "score": 0.0714,
                      "facility": "barracks"}
        ready_seq = [["barracks"], [], []]
        targets_seq = [[t_barracks], [], []]
        report, base, task, er, ui, dd = run_flow(
            ready_seq=ready_seq,
            targets_seq=targets_seq,
            idle_seq=[[] for _ in range(8)],
        )
        self.assertEqual(report.overall, "PASS", report.reason)
        self.assertEqual(report.collected, 1)
        self.assertEqual(report.collect_clicks, 1)
        collect_clicks = [c for c in report.clicks
                          if c["target"] == "frame_collect_button"]
        self.assertEqual(len(collect_clicks), 1)
        self.assertEqual((collect_clicks[0]["x"], collect_clicks[0]["y"]),
                         box_xy(COLLECT_REF_BOXES[0]))
        self.assertEqual(report.clicks[-1]["target"], "map_menu")

    def test_collect_settle_rescan_catches_late_badge(self):
        """Settle re-scan after targets=[] catches a late badge BEFORE the
        loop declares done (user mock: [b1], [], [b1,b2] -> 3 clicks).

        ScriptedList semantics: sequence below is
        [[b1], [], [b1,b2], [b2], []] - the trailing [b2],[] are required
        for termination (ScriptedList repeats its LAST value, so a bare
        [[b1],[],[b1,b2]] prefix would repeat [b1,b2] forever and hit
        MAX_COLLECTS by design). Trace with settle rescan:
          iter1 detect [b1] -> click b1
          iter2 detect []   -> settle 1.5s re-scan [b1,b2] -> continue
          iter3 (carried)   -> click b1 (positive on rescan shot)
          iter4 detect [b2] -> click b2 (late badge caught)
          iter5 detect []   -> settle re-scan [] -> done; stable [] -> PASS
        => exactly 3 collect clicks at [b1, b1, b2] centers.
        """
        t1 = {"box": COLLECT_REF_BOXES[0], "score": 0.0714,
              "facility": "barracks"}
        t2 = {"box": COLLECT_REF_BOXES[3], "score": 0.1062,
              "facility": "mech"}
        ready_seq = [["barracks"], ["mech"], ["mech"], [], []]
        targets_seq = [[t1], [], [t1, t2], [t2], []]
        report, base, task, er, ui, dd = run_flow(
            ready_seq=ready_seq,
            targets_seq=targets_seq,
            idle_seq=[[] for _ in range(8)],
        )
        self.assertEqual(report.overall, "PASS", report.reason)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.collected, 3)
        self.assertEqual(report.collect_clicks, 3)
        self.assertEqual(report.failed_facilities, [])
        self.assertEqual(report.ready_final, [])
        collect_clicks = [c for c in report.clicks
                          if c["target"] == "frame_collect_button"]
        self.assertEqual(len(collect_clicks), 3)
        self.assertEqual(
            [(c["x"], c["y"]) for c in collect_clicks],
            [box_xy(COLLECT_REF_BOXES[0]), box_xy(COLLECT_REF_BOXES[0]),
             box_xy(COLLECT_REF_BOXES[3])],
            "late r2c1 badge from settle re-scan must be clicked",
        )
        # settle re-scan debug capture exists (toast-fade window)
        self.assertTrue(
            os.path.exists(os.path.join(dd, "03_settle_rescan_1.png")),
            "settle re-scan must re-capture after toast-fade wait")
        self.assertEqual(report.clicks[-1]["target"], "map_menu")

    def test_phase2_label_missing_known_grid_slot_still_recruits(self):
        """LIVE FAIL repro: post-collect toast covers BOTH facility labels
        (measured 0.8886/0.9551 on 03_after_collect_01) while slot-idle
        cards still match. Known grid box identity + positive idle hit must
        proceed to recruit (label is OR evidence) - the old hard gate
        stopped with 'barracks label missing ... ambiguous attribution'."""
        idle_seq = idle_seq_single_barracks_recruit()
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=idle_seq,
            labels_visible=False,
        )
        self.assertEqual(report.overall, "PASS", report.reason)
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.recruited, 1)
        self.assertEqual(report.collect_clicks, 0)
        targets = [c["target"] for c in report.clicks]
        self.assertIn("frame_slot_idle", targets)
        self.assertEqual(report.clicks[-1]["target"], "map_menu")
        self.assertTrue(report.close_verified)

    def test_phase2_unknown_box_without_label_fail_closed(self):
        """Unknown/off-grid box (no slot identity) + missing label ->
        never treated as a recruit slot (fail-closed by detect_idle_multi's
        off-grid exclusion: the hit matches no slot_id, phase2 skips it)."""
        off_grid = ((0.5, 0.5), (0.66, 0.527))
        weird = [{"box": off_grid, "score": 0.05, "facility": "barracks"}]
        # every detect returns ONLY the unknown box -> no slot ever idle
        idle_seq = [list(weird) for _ in range(12)]
        report, base, task, er, ui, dd = run_flow(
            ready_seq=[[]],
            targets_seq=[[]],
            idle_seq=idle_seq,
            labels_visible=False,
        )
        # navigation still closes, but nothing is recruited/clicked as slot
        self.assertIn(report.overall, ("PASS", "PASS_DETECTION_ONLY"),
                      report.reason)
        self.assertEqual(report.recruited, 0)
        self.assertNotIn("frame_slot_idle", [c["target"] for c in report.clicks])
        self.assertNotIn("frame_recruit_button",
                         [c["target"] for c in report.clicks])


class TestEnsurePanel(unittest.TestCase):
    """BUG1 ensure_panel hierarchy: panel_header >> panel content >> ENTRY."""

    @staticmethod
    def _phase_header(ui, fail_score=1.0, ok_score=0.05):
        """Header detect that succeeds only once ui.phase reaches PANEL."""
        def detect(ss, *a, **k):
            if ui.phase == "PANEL":
                return True, ok_score
            return False, fail_score
        return detect

    def _panel_task(self, ui, state=ArmyState.ENTRY):
        base = TracingAdapter(ui)
        task = make_task(base, ui)

        def _state(ss):
            if ui.phase == "PANEL":
                return ArmyState.ARMY_MENU_OPEN
            if ui.phase == "DETAIL":
                return ArmyState.ARMY_DETAIL_OPEN
            return state
        task._detect_state = _state
        # bridge SafetyAuditedAdapter -> base so arrow/ESC update ui.phase
        return task

    def _run_ensure(self, task, ui, state=ArmyState.ENTRY):
        """Wrap base clicks/keys so UIContext phase advances, call _ensure_panel."""
        base = task.adapter
        adapter = SafetyAuditedAdapter(base)
        # route safety-logged actions back into UIContext
        orig_click = SafetyAuditedAdapter.click
        orig_key = SafetyAuditedAdapter.send_key

        def tracked_click(self, x, y, target=None):
            r = orig_click(self, x, y, target=target)
            if self.clicks and target:
                ui.on_click(target)
            elif self.clicks and abs(int(x) - 20) <= 4 and abs(int(y) - 622) <= 4:
                ui.on_click("map_menu")
            return r

        def tracked_key(self, key):
            r = orig_key(self, key)
            ui.on_key(key)
            return r

        debug_dir = tempfile.mkdtemp(prefix="ensure_panel_")
        try:
            SafetyAuditedAdapter.click = tracked_click
            SafetyAuditedAdapter.send_key = tracked_key
            out = _ensure_panel(task, adapter, base._img, lambda s: None,
                                debug_dir, "test")
        finally:
            SafetyAuditedAdapter.click = orig_click
            SafetyAuditedAdapter.send_key = orig_key
        return out, adapter, debug_dir

    def test_entry_state_but_header_detected_proceeds_no_arrow_no_esc(self):
        """state=ENTRY (entry_recovery false positive) but header detects
        -> proceed to recruit WITHOUT re-arrow and WITHOUT ESC."""
        ui = UIContext()
        ui.phase = "ENTRY"  # _detect_state mocked to ENTRY below
        task = self._panel_task(ui, state=ArmyState.ENTRY)
        # header positively detects despite ENTRY state claim
        task.frames["frame_recruit_panel_header"].detect = \
            lambda ss, *a, **k: (True, 0.05)
        out, adapter, _ = self._run_ensure(task, ui, ArmyState.ENTRY)
        self.assertIs(out, task.adapter._img)
        self.assertEqual(len(adapter.clicks), 0, "must not re-arrow")
        self.assertEqual(len(adapter.escs), 0, "must not ESC on panel")
        ok, evidence = _panel_open_ok(task, out)
        self.assertTrue(ok)
        self.assertEqual(evidence, "header")

    def test_entry_state_idle_content_proceeds_no_arrow_no_esc(self):
        """BUG1 live repro: header occluded (toast score>0.15) but multi idle
        card hits present -> treat as panel, proceed, NO re-arrow/ESC."""
        ui = UIContext()
        ui.phase = "ENTRY"
        task = self._panel_task(ui, state=ArmyState.ENTRY)
        # header fails (toast covers gear) like 03_after_collect_01 score 0.2494
        task.frames["frame_recruit_panel_header"].detect = \
            lambda ss, *a, **k: (False, 0.2494)
        # multi idle present (r1c1+r1c2 on real toast captures)
        task.detect_idle_slot_hits = lambda s: [slot_hit("r1c1"),
                                                slot_hit("r1c2")]
        task.detect_collect_targets = lambda s: []
        out, adapter, _ = self._run_ensure(task, ui, ArmyState.ENTRY)
        self.assertIs(out, task.adapter._img)
        self.assertEqual(len(adapter.clicks), 0, "idle content => no re-arrow")
        self.assertEqual(len(adapter.escs), 0)
        ok, evidence = _panel_open_ok(task, out)
        self.assertTrue(ok, evidence)
        self.assertTrue(evidence.startswith("idle_multi"), evidence)

    def test_entry_state_collect_content_proceeds_no_arrow(self):
        """Panel content via multi collect badges (header+idle both fail)."""
        ui = UIContext()
        ui.phase = "ENTRY"
        task = self._panel_task(ui, state=ArmyState.ENTRY)
        task.frames["frame_recruit_panel_header"].detect = \
            lambda ss, *a, **k: (False, 1.0)
        task.detect_idle_slot_hits = lambda s: []
        task.detect_collect_targets = lambda s: [
            {"box": COLLECT_REF_BOXES[0], "score": 0.0714,
             "facility": "barracks"},
        ]
        out, adapter, _ = self._run_ensure(task, ui, ArmyState.ENTRY)
        self.assertIs(out, task.adapter._img)
        self.assertEqual(len(adapter.clicks), 0)
        self.assertEqual(len(adapter.escs), 0)
        ok, evidence = _panel_open_ok(task, out)
        self.assertTrue(ok, evidence)
        self.assertTrue(evidence.startswith("collect_multi"), evidence)

    def test_true_entry_no_header_no_content_opens_via_arrow(self):
        """True ENTRY (no header, no idle, no collect) -> one arrow click
        opens panel; no ESC."""
        ui = UIContext()
        ui.phase = "ENTRY"
        task = self._panel_task(ui, state=ArmyState.ENTRY)
        # header fails on ENTRY, detects after arrow (ui.phase -> PANEL)
        task.frames["frame_recruit_panel_header"].detect = \
            self._phase_header(ui)
        task.detect_idle_slot_hits = lambda s: []
        task.detect_collect_targets = lambda s: []
        out, adapter, _ = self._run_ensure(task, ui, ArmyState.ENTRY)
        self.assertEqual(len(adapter.clicks), 1)
        self.assertEqual(adapter.clicks[0]["target"], "frame_quick_menu_arrow")
        self.assertEqual(len(adapter.escs), 0)
        self.assertEqual(ui.phase, "PANEL")
        self.assertEqual(out.shape, (H, W, 3))

    def test_detail_esc_to_panel(self):
        """On DETAIL -> exactly ONE ESC back to panel; no arrow click."""
        ui = UIContext()
        ui.phase = "DETAIL"
        task = self._panel_task(ui, state=ArmyState.ARMY_DETAIL_OPEN)
        task._facility_context = "barracks"
        # header fails on DETAIL, detects after ESC (ui.phase -> PANEL)
        task.frames["frame_recruit_panel_header"].detect = \
            self._phase_header(ui)
        task.frames["frame_detail_back_button"].detect = \
            lambda ss, *a, **k: (ui.phase == "DETAIL", 0.05)
        task.detect_idle_slot_hits = lambda s: []
        task.detect_collect_targets = lambda s: []
        out, adapter, _ = self._run_ensure(task, ui,
                                           ArmyState.ARMY_DETAIL_OPEN)
        self.assertEqual(len(adapter.escs), 1, "exactly one ESC detail->panel")
        self.assertEqual(len(adapter.clicks), 0, "no arrow on DETAIL")
        self.assertEqual(ui.phase, "PANEL")
        # returned screenshot is panel (header detects after ESC)
        self.assertTrue(_panel_header_ok(task, out))

    def test_panel_already_open_state_menu_returns_immediately(self):
        """Normal path: state=ARMY_MENU_OPEN + header -> zero actions."""
        ui = UIContext()
        ui.phase = "PANEL"
        task = self._panel_task(ui, state=ArmyState.ARMY_MENU_OPEN)
        out, adapter, _ = self._run_ensure(task, ui, ArmyState.ARMY_MENU_OPEN)
        self.assertIs(out, task.adapter._img)
        self.assertEqual(len(adapter.clicks), 0)
        self.assertEqual(len(adapter.escs), 0)


class TestResolveToPanel(unittest.TestCase):
    """Post-confirm navigation resolver (LIVE FAIL 14_after_confirm_r1c1).

    Measured on debug/army_full/14_after_confirm_r1c1.png after popup
    Confirm: back=0.0408 True, recruit=0.6348 False (TRAINING - recruit
    gone/greyed), panel header=1.0000 NOT, popup=0.8638 gone. The old
    gate (_verify_detail_open = back AND recruit) fail-closed 'After
    popup confirm not DETAIL/panel' with 0 ESC used. Entering Detail
    still requires back+recruit; leaving after confirm must not.
    """

    class _Screens:
        def __init__(self, seq):
            self.seq = list(seq)
            self.i = 0

        def cur(self):
            return self.seq[min(self.i, len(self.seq) - 1)]

        def advance(self):
            self.i += 1

    def _stub(self, seq):
        """Task+adapter harness: each scripted dict is one screen state
        (back/header/recruit/idle/collect booleans); every ESC advances to
        the next screen (last repeats)."""
        scr = TestResolveToPanel._Screens(seq)

        class AdvAdapter(MockBaseAdapter):
            def send_key(self, key):
                super().send_key(key)
                if key == "{ESC}":
                    scr.advance()

        base = AdvAdapter()
        task = ArmyTask(base, config=ArmyConfig(screenshot_dir=None))
        task.screenshot_dir = None

        def _det(key):
            def detect(ss, *a, **k):
                d = bool(scr.cur().get(key, False))
                return (d, 0.05 if d else 1.0)
            return detect

        task.frames["frame_detail_back_button"].detect = _det("back")
        task.frames["frame_recruit_panel_header"].detect = _det("header")
        task.frames["frame_recruit_button"].detect = _det("recruit")
        task.detect_idle_slot_hits = lambda ss: list(
            scr.cur().get("idle", []))
        task.detect_collect_targets = lambda ss: list(
            scr.cur().get("collect", []))
        adapter = SafetyAuditedAdapter(base)
        self._last = (task, adapter, base, scr)
        return task, adapter, base, scr

    def _resolve(self, seq):
        task, adapter, base, scr = self._stub(seq)
        debug_dir = tempfile.mkdtemp(prefix="resolve_panel_")
        out = _resolve_to_panel(task, adapter, base._img, lambda s: None,
                                debug_dir, "t")
        return out, adapter, base, scr, debug_dir

    def test_post_confirm_back_true_recruit_false_one_esc_to_panel(self):
        """back=True recruit=False (TRAINING Detail) -> exactly ONE ESC ->
        panel evidence -> return. recruit_button NOT required to leave."""
        out, adapter, base, scr, dd = self._resolve([
            {"back": True, "recruit": False, "header": False},  # after confirm
            {"back": False, "recruit": False, "header": True},  # panel after ESC
        ])
        self.assertEqual(len(adapter.escs), 1)
        self.assertEqual(base.key_log, ["{ESC}"])
        self.assertEqual(adapter.captures, 1, "one capture after the ESC")
        self.assertEqual(scr.i, 1, "ESC advanced to the panel screen")
        self.assertTrue(os.path.exists(os.path.join(dd, "t.png")),
                        "post-ESC panel capture must be saved for debug")

    def test_already_panel_no_esc_no_capture(self):
        """Panel evidence present at entry -> return immediately, NO ESC."""
        out, adapter, base, scr, dd = self._resolve([
            {"back": False, "header": True},
        ])
        self.assertEqual(len(adapter.escs), 0)
        self.assertEqual(base.key_log, [])
        self.assertEqual(adapter.captures, 0)
        self.assertIs(out, base._img)

    def test_neither_after_one_esc_fail_closed(self):
        """Both missing, one probe ESC, still neither -> fail-closed STOP
        with EXACTLY 1 ESC consumed (at most 1 probe)."""
        with self.assertRaises(_StopFlow) as cm:
            self._resolve([
                {"back": False, "header": False, "idle": [], "collect": []},
                {"back": False, "header": False, "idle": [], "collect": []},
            ])
        self.assertIn("Neither panel nor DETAIL after 1 ESC",
                      str(cm.exception))
        task, adapter, base, scr = self._last
        self.assertEqual(len(adapter.escs), 1)
        self.assertEqual(scr.i, 1)

    def test_detail_esc_panel_via_idle_multi_when_header_occluded(self):
        """After the ESC, panel evidence hierarchy: header occluded (toast)
        but idle_multi card hits present -> accepted (header OR idle)."""
        out, adapter, base, scr, dd = self._resolve([
            {"back": True, "header": False},
            {"back": False, "header": False, "idle": [slot_hit("r1c1")]},
        ])
        self.assertEqual(len(adapter.escs), 1)
        self.assertEqual(adapter.captures, 1)

    def test_probe_esc_landing_on_detail_gets_one_esc_to_panel(self):
        """Branch 3: neither -> 1 probe ESC -> DETAIL re-enters branch 1
        (its own ONE ESC) -> panel. Probe budget is still at most 1."""
        out, adapter, base, scr, dd = self._resolve([
            {"back": False, "header": False, "idle": [], "collect": []},
            {"back": True, "header": False},
            {"back": False, "header": True},
        ])
        self.assertEqual(len(adapter.escs), 2)
        self.assertEqual(scr.i, 2)

    def test_detail_esc_not_panel_fail_closed(self):
        """Branch 1: ONE ESC from Detail but capture is neither panel nor
        follow-up -> fail-closed (no second blind ESC)."""
        with self.assertRaises(_StopFlow) as cm:
            self._resolve([
                {"back": True, "recruit": False, "header": False},
                {"back": False, "header": False, "idle": [], "collect": []},
            ])
        self.assertIn("Not panel after detail ESC", str(cm.exception))
        task, adapter, base, scr = self._last
        self.assertEqual(len(adapter.escs), 1)

    def test_entry_gate_still_requires_recruit(self):
        """ENTERING Detail verification unchanged: back AND recruit.
        The LEAVING gate (resolver) must not use this."""
        task, adapter, base, scr = self._stub([
            {"back": True, "recruit": False, "header": False},
        ])
        self.assertTrue(_detail_back_present(task, base._img))
        self.assertFalse(_verify_detail_open(task, base._img),
                         "entry gate must still fail-closed without recruit")
        task2, adapter2, base2, scr2 = self._stub([
            {"back": True, "recruit": True, "header": False},
        ])
        self.assertTrue(_verify_detail_open(task2, base2._img))


class TestRealPanelCollectDiagnostics(unittest.TestCase):
    """Offline diagnosis on real debug PNGs (skip if captures absent).

    debug/ is gitignored and regenerated by every live run, so the current
    game state may simply not show the badges these diagnoses were written
    against (measured this morning: army_full r2c1 badge 0.3005 > 0.16,
    r1c3 idle bar 0.3059 > 0.16). Every test here therefore:
      * hard-asserts the game-state independent properties first (grid
        attribution, multi-box completeness, claimed badge never reappears,
        non-panel screens match nothing);
      * asserts the positive feature only where a raw probe proves the
        feature is in that capture;
      * skips with the measured scores when the feature is absent everywhere,
        instead of failing on a screenshot that simply does not show it.
    """

    def _load(self, *parts):
        import cv2
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "debug", *parts)
        if not os.path.exists(path):
            return None
        return cv2.imread(path)

    def _task(self):
        task = ArmyTask(MockBaseAdapter(),
                        config=ArmyConfig(screenshot_dir=None))
        task.screenshot_dir = None
        return task

    def _score(self, task, screenshot, box):
        """Raw TM_SQDIFF_NORMED score for one COLLECT_REF_BOXES box.

        Feature-presence probe (threshold 1.0 = report only): separates
        "the badge is not in this capture" from "the detector broke".
        """
        frame = task.frames.get("frame_collect_button")
        if frame is None:
            return 1.0
        _, score = frame._match_box(screenshot, box, 1.0)
        return float(score)

    def _measurable(self, task, screenshot):
        """COLLECT_REF_BOXES entries that are actually in this capture."""
        return [b for b in COLLECT_REF_BOXES
                if self._score(task, screenshot, b) <= COLLECT_MATCH_THRESHOLD]

    def _assert_attribution(self, task, screenshot, targets, where):
        """Hard (state independent): complete set + grid facility attribution."""
        measurable = self._measurable(task, screenshot)
        boxes = [t["box"] for t in targets]
        self.assertEqual(set(boxes), set(measurable),
                         f"{where}: must return every measurable badge "
                         f"(no first-hit short-circuit): {targets}")
        for t in targets:
            self.assertLessEqual(t["score"], COLLECT_MATCH_THRESHOLD, t)
            self.assertEqual(facility_from_box(t["box"]), t["facility"], t)
        return boxes

    def test_army_full_02_panel_single_vs_collection_multi(self):
        """BUG2 diagnosis (UPDATED after r2c1 box fix): army_full/02_panel has
        TWO thu-nhan badges - ONE row1 barracks badge + the row2 col1 mech
        badge r2c1 0.1062; which barracks slot carries it is live-state
        dependent (older capture r1c1 0.0714 while r1c2/r1c3 were yellow
        'Đang nhận rồi' ~0.34/0.40; current run r1c1 is busy '46:13' and
        r1c2 carries the green thu-nhan 0.0052 -> measured hits [1],[4]).
        The failed live run collected only 1 because the r2c1 box was missing
        from COLLECT_REF_BOXES (now added -> >=2 targets).
        army_collection/02_panel measured >=2 hits (0.0714+0.0949).

        Live-capture churn: if the current army_full panel no longer shows
        both features (r2c1 badge / row1 barracks badge measurable), the
        >=2 / facility / r2c1 asserts are skipped with the measured scores;
        attribution + completeness are still hard-asserted on every capture.
        """
        task = self._task()
        reasons = []
        checked = 0

        # --- collection panel: multi-badge completeness (always asserted) ----
        col = self._load("army_collection", "02_panel.png")
        if col is not None:
            checked += 1
            targets = task.detect_collect_targets(col)
            self._assert_attribution(task, col, targets, "army_collection/02_panel")
            if self._measurable(task, col):
                self.assertGreaterEqual(
                    len(targets), 2,
                    f"collection panel should show multi badges, got {targets}")
            else:
                reasons.append("army_collection/02_panel.png shows no "
                               "measurable thu-nhan badge")

        # --- army_full panel: BUG2 single-vs-multi ---------------------------
        full = self._load("army_full", "02_panel.png")
        if full is not None:
            checked += 1
            targets = task.detect_collect_targets(full)
            boxes = self._assert_attribution(task, full, targets,
                                             "army_full/02_panel")
            r2c1 = COLLECT_REF_BOXES[3]
            r2c1_ok = self._score(task, full, r2c1) <= COLLECT_MATCH_THRESHOLD
            barracks_ok = any(
                self._score(task, full, b) <= COLLECT_MATCH_THRESHOLD
                for b in (COLLECT_REF_BOXES[0], COLLECT_REF_BOXES[1]))
            if r2c1_ok and barracks_ok:
                self.assertGreaterEqual(len(targets), 2, targets)
                self.assertLessEqual(len(targets), len(COLLECT_REF_BOXES),
                                     targets)
                facilities = {t["facility"] for t in targets}
                self.assertEqual(facilities, {"barracks", "mech"}, targets)
                barracks = [b for b in (COLLECT_REF_BOXES[0],
                                        COLLECT_REF_BOXES[1])
                            if b in boxes]
                # >=1: WHICH/how many barracks badges show thu-nhan at once is
                # live state; completeness above already forbids a miss/extra.
                self.assertGreaterEqual(len(barracks), 1,
                                         f"barracks badge: {targets}")
                self.assertIn(r2c1, boxes, "r2c1 badge")
            else:
                missing = []
                if not r2c1_ok:
                    missing.append(
                        f"r2c1={self._score(task, full, r2c1):.4f}")
                if not barracks_ok:
                    missing.append(
                        "barracks r1c1="
                        f"{self._score(task, full, COLLECT_REF_BOXES[0]):.4f} "
                        "r1c2="
                        f"{self._score(task, full, COLLECT_REF_BOXES[1]):.4f}")
                reasons.append(
                    "army_full/02_panel.png missing feature(s) "
                    + " ".join(missing)
                    + f" > {COLLECT_MATCH_THRESHOLD} (current game state, "
                    "not a detector failure)")

        if checked == 0:
            self.skipTest("no debug/army_full or debug/army_collection panel "
                          "capture present (debug/ regenerated per live run)")
        if reasons:
            self.skipTest("pre-condition feature absent from the current "
                          "live-regenerated captures: " + "; ".join(reasons) +
                          " - attribution/completeness above was still "
                          "hard-asserted")

    def test_army_full_r2c1_persists_after_first_collect(self):
        """r2c1 badge is present on 02_panel AND still present after the
        FIRST collect (03_after_collect_01 = r1c1 claimed) - it was NOT a
        late/new badge (invisible before the box was added). UPDATED for
        the 2/2 collect run (live log PHASE 1 COLLECT 2/2 PASS r1c1+r2c1):
        03_after_collect_02 / 03_collect_stable are captured AFTER the
        second collect claimed r2c1 -> zero targets there is the correct
        end state (Ready final=[]), so r2c1 persistence is only asserted
        while it is still unclaimed.

        Live-capture churn: WHICH badges the current run still shows is game
        state (this morning r2c1 scores 0.3005 on both unclaimed captures ->
        feature absent). So:
          * always hard - attribution/completeness per capture, the collect-#1
            claimed barracks badge is gone right after its collect, and the
            temporal invariant "a badge that disappeared never comes back"
            (this replaces the run-order specific 'gone at stable' asserts,
            which are only true for a 2/2 collect run);
          * gated positives - r2c1 detection on the captures where the badge
            is measurable;
          * skip with measured scores when r2c1 is measurable nowhere.
        """
        task = self._task()
        seq = ("02_panel.png", "03_after_collect_01.png",
               "03_after_collect_02.png", "03_collect_stable.png")
        loaded = []
        for n in seq:
            ss = self._load("army_full", n)
            if ss is not None:
                loaded.append((n, ss))
        if not loaded:
            self.skipTest("debug/army_full captures absent "
                          "(debug/ is gitignored and regenerated by live runs)")

        # --- always hard: attribution + completeness on every capture --------
        boxes_by_name = {}
        for name, ss in loaded:
            targets = task.detect_collect_targets(ss)
            boxes_by_name[name] = self._assert_attribution(
                task, ss, targets, name)

        # --- always hard: collect #1 claimed the run-start barracks badge ----
        if "02_panel.png" in boxes_by_name and "03_after_collect_01.png" in boxes_by_name:
            before = boxes_by_name["02_panel.png"]
            after = boxes_by_name["03_after_collect_01.png"]
            for i in (0, 1):
                if COLLECT_REF_BOXES[i] in before:
                    self.assertNotIn(
                        COLLECT_REF_BOXES[i], after,
                        f"03_after_collect_01: claimed barracks badge [{i}] "
                        f"must not survive its collect: {after}")

        # --- always hard: temporal invariant - claimed/gone never returns ----
        present_ever, gone = set(), set()
        for name, _ in loaded:
            idxs = {i for i, b in enumerate(COLLECT_REF_BOXES)
                    if b in boxes_by_name[name]}
            for i in sorted(gone):
                self.assertNotIn(
                    i, idxs,
                    f"{name}: badge [{i}] already claimed/absent then "
                    f"reappeared: {boxes_by_name[name]}")
            gone = (gone | present_ever) - idxs
            present_ever |= idxs

        # --- gated positives: r2c1 persistence while still unclaimed ---------
        r2c1 = COLLECT_REF_BOXES[3]
        positive_checked = 0
        absent = []
        for name in ("02_panel.png", "03_after_collect_01.png"):
            ss = dict(loaded).get(name)
            if ss is None:
                continue
            score = self._score(task, ss, r2c1)
            if score > COLLECT_MATCH_THRESHOLD:
                absent.append(f"{name} r2c1={score:.4f}")
                continue
            positive_checked += 1
            boxes = boxes_by_name[name]
            self.assertIn(
                r2c1, boxes,
                f"{name}: measurable r2c1 thu-nhan must be detected: {boxes}")
        if positive_checked == 0:
            self.skipTest(
                "pre-condition absent from the current live-regenerated "
                "captures: no r2c1 thu-nhan badge measurable ("
                + (", ".join(absent) or "no unclaimed capture present")
                + f" > {COLLECT_MATCH_THRESHOLD}) - attribution/completeness, "
                "claimed-badge-gone and never-reappears were still "
                "hard-asserted")


    def test_army_full_after_collect_idle_evidence_for_panel(self):
        """BUG1 diagnosis: 03_after_collect_01 / 03_collect_stable have
        header score > 0.15 (toast) but multi idle hits — panel content
        evidence that _detect_state/_ensure_panel must honor."""
        task = self._task()
        task._facility_context = "barracks"
        for name in ("03_after_collect_01.png", "03_collect_stable.png"):
            ss = self._load("army_full", name)
            if ss is None:
                continue
            hdr_ok = _panel_header_ok(task, ss)
            idle = task.detect_idle_slot_hits(ss)
            # panel clearly open via idle cards even when header occluded
            self.assertGreaterEqual(
                len(idle), 1,
                f"{name}: expected idle card evidence on panel capture")
            if not hdr_ok:
                ok, evidence = _panel_open_ok(task, ss)
                self.assertTrue(
                    ok,
                    f"{name}: header failed but idle/collect must prove panel "
                    f"(evidence={evidence})")
                self.assertNotEqual(evidence, "header")


if __name__ == "__main__":
    unittest.main(verbosity=2)
