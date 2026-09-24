"""
Offline unit tests for live_validation_collection (Army Troop Collection live validation).

Covers (user-approved scenarios):
  (a) ready=0 detection-only path -> PASS_DETECTION_ONLY, open+verify+close, no collect clicks
  (b) one ready -> one collect click -> ready=0 -> close -> PASS
  (c) two facilities ready -> two collect clicks ("bam het") -> PASS
  (d) budget enforcement no spare: only arrow + collects + close targets allowed,
      click/ESC/swipe/capture budgets strictly enforced, forbidden targets blocked
  (e) 3 positive thu-nhan boxes (barracks col1 + mech row1col3 + mech row2col3)
      -> 3 collect clicks, one per matched box center -> PASS
Plus entry fail-closed: UNKNOWN -> exactly 1 ESC -> still UNKNOWN -> FAIL, zero clicks.
"""

import os
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from army_task import (
    ArmyTask, ArmyConfig, _strip_absolute, _center_absolute,
    COLLECT_REF_BOXES,
)
from entry_recovery import EntryState
from live_validation_collection import (
    SafetyAuditedAdapter,
    SafetyViolation,
    run_controlled_collection,
    MAX_CLICKS,
    MAX_COLLECTS,
    MAX_ESC,
    MAX_SWIPE,
    MAX_CAPTURES,
    ALLOWED_CLICK_FRAMES,
    FORBIDDEN_CLICK_FRAMES,
    MAP_MENU_BOX,
)

W, H = 400, 652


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
        self.seq = [list(s) for s in seq]
        self.i = 0

    def __call__(self, ss):
        v = self.seq[min(self.i, len(self.seq) - 1)]
        self.i += 1
        return list(v)


def _stub(frame, det, score):
    frame.detect = lambda ss, *a, **k: (det, score)


def _derive_targets(ready_seq):
    """One positive thu-nhan target per ready facility (measured box columns:
    barracks -> row1 col1 COLLECT_REF_BOXES[0], mech -> row1 col3 [2])."""
    out = []
    for step in ready_seq:
        step_targets = []
        for fac in step:
            box = COLLECT_REF_BOXES[2] if fac == "mech" else COLLECT_REF_BOXES[0]
            score = 0.0949 if fac == "mech" else 0.0714
            step_targets.append({"box": box, "score": score, "facility": fac})
        out.append(step_targets)
    return out


def make_task(base, ready_seq, slot_idle=False, header=True, barracks=True, mech=False,
              targets_seq=None):
    task = ArmyTask(base, config=ArmyConfig(use_resources=False))
    task.screenshot_dir = None
    _stub(task.frames["frame_recruit_panel_header"], header, 0.05 if header else 1.0)
    _stub(task.frames["frame_barracks_label"], barracks, 0.05 if barracks else 1.0)
    _stub(task.frames["frame_mech_workshop_label"], mech, 0.05 if mech else 1.0)
    _stub(task.frames["frame_slot_idle"], slot_idle, 0.05 if slot_idle else 1.0)
    _stub(task.frames["frame_resource_popup"], False, 1.0)
    task.detect_ready_slots = ScriptedList(ready_seq)
    if targets_seq is None:
        targets_seq = _derive_targets(ready_seq)
    task.detect_collect_targets = ScriptedList(targets_seq)
    return task


def run_flow(ready_seq, entry_states=None, **task_kw):
    base = MockBaseAdapter()
    task = make_task(base, ready_seq, **task_kw)
    er = FakeEntryRecovery(entry_states or [EntryState.MAIN_CITY])
    debug_dir = tempfile.mkdtemp(prefix="army_col_")
    report = run_controlled_collection(
        base, debug_dir=debug_dir, sleep_fn=lambda s: None,
        task=task, entry_recovery=er,
    )
    return report, base, task, er, debug_dir


def arrow_xy(task):
    f = task.frames["frame_quick_menu_arrow"]
    return _strip_absolute(f.ref_box, (0.90, 0.50), (W, H))


def box_xy(box_index):
    """Center of COLLECT_REF_BOXES[box_index] in MockBaseAdapter pixels."""
    return _center_absolute(COLLECT_REF_BOXES[box_index], (W, H))


def map_menu_xy():
    return _center_absolute(MAP_MENU_BOX, (W, H))


class TestSafetyBudgets(unittest.TestCase):
    def test_budget_constants(self):
        self.assertEqual(MAX_COLLECTS, 8)
        self.assertEqual(MAX_CLICKS, 10)
        self.assertEqual(MAX_ESC, 1)
        self.assertEqual(MAX_SWIPE, 0)
        self.assertEqual(MAX_CAPTURES, 8)
        self.assertEqual(
            ALLOWED_CLICK_FRAMES,
            {"frame_quick_menu_arrow", "frame_collect_button", "map_menu"},
        )
        self.assertIn("frame_slot_idle", FORBIDDEN_CLICK_FRAMES)
        self.assertIn("frame_detail_back_button", FORBIDDEN_CLICK_FRAMES)
        self.assertIn("frame_recruit_button", FORBIDDEN_CLICK_FRAMES)
        self.assertIn("frame_resource_popup_confirm", FORBIDDEN_CLICK_FRAMES)

    def test_click_budget_no_spare(self):
        a = SafetyAuditedAdapter(MockBaseAdapter())
        for _ in range(MAX_CLICKS):
            a.click(20, 622, target="map_menu")
        self.assertEqual(len(a.clicks), MAX_CLICKS)
        with self.assertRaises(SafetyViolation):
            a.click(20, 622, target="map_menu")

    def test_forbidden_target_blocked(self):
        a = SafetyAuditedAdapter(MockBaseAdapter())
        for name in FORBIDDEN_CLICK_FRAMES:
            with self.assertRaises(SafetyViolation):
                a.click(100, 100, target=name)
        self.assertEqual(len(a.clicks), 0)

    def test_unlabeled_click_blocked(self):
        a = SafetyAuditedAdapter(MockBaseAdapter())
        with self.assertRaises(SafetyViolation):
            a.click(100, 100)
        self.assertEqual(len(a.clicks), 0)

    def test_map_menu_inferred_at_20_622(self):
        a = SafetyAuditedAdapter(MockBaseAdapter())
        a.click(20, 622)
        self.assertEqual(a.clicks[0]["target"], "map_menu")

    def test_esc_budget_single(self):
        a = SafetyAuditedAdapter(MockBaseAdapter())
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
        self.assertEqual(a.captures, MAX_CAPTURES)
        with self.assertRaises(SafetyViolation):
            a.capture_game_area()


class TestCollectionFlow(unittest.TestCase):

    def test_detection_only_ready_zero(self):
        report, base, task, er, debug_dir = run_flow(
            ready_seq=[[]], slot_idle=True, barracks=True
        )
        self.assertEqual(report.overall, "PASS_DETECTION_ONLY")
        self.assertEqual(report.exit_code, 0)
        self.assertTrue(report.detection_only)
        self.assertTrue(report.panel_open)
        self.assertTrue(report.close_verified)
        self.assertEqual(report.initial_ready, [])
        self.assertEqual(report.idle_list, ["barracks"])
        self.assertEqual(report.training_list, [])
        self.assertEqual(report.collect_clicks, 0)
        self.assertEqual(report.collected, 0)
        targets = [c["target"] for c in report.clicks]
        self.assertEqual(targets, ["frame_quick_menu_arrow", "map_menu"])
        self.assertEqual(base.click_log, [arrow_xy(task), map_menu_xy()])
        self.assertEqual(report.escs_used, 0)
        self.assertEqual(report.captures_used, 3)
        for name in ("01_entry.png", "02_panel.png", "04_close.png",
                     "02_panel_click_debug.png", "04_close_click_debug.png"):
            self.assertTrue(os.path.exists(os.path.join(debug_dir, name)), name)
        self.assertFalse(
            os.path.exists(os.path.join(debug_dir, "03_after_collect_01.png"))
        )

    def test_single_collect_then_close(self):
        report, base, task, er, debug_dir = run_flow(
            ready_seq=[["barracks"], []]
        )
        self.assertEqual(report.overall, "PASS")
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.initial_ready, ["barracks"])
        self.assertEqual(report.collected, 1)
        self.assertEqual(report.collect_clicks, 1)
        self.assertEqual(report.failed_facilities, [])
        self.assertEqual(report.ready_final, [])
        self.assertTrue(report.close_verified)
        targets = [c["target"] for c in report.clicks]
        self.assertEqual(
            targets,
            ["frame_quick_menu_arrow", "frame_collect_button", "map_menu"],
        )
        self.assertEqual(
            base.click_log,
            [arrow_xy(task), box_xy(0), map_menu_xy()],
        )
        self.assertEqual(len(base.click_log), 3)
        self.assertEqual(report.escs_used, 0)
        self.assertEqual(report.captures_used, 4)
        self.assertEqual(report.terminal_state, "MAIN_CITY")
        for name in ("01_entry.png", "02_panel.png", "03_after_collect_01.png",
                     "03_after_collect_01_click_debug.png", "04_close.png",
                     "04_close_click_debug.png"):
            self.assertTrue(os.path.exists(os.path.join(debug_dir, name)), name)

    def test_two_facilities_bam_het(self):
        report, base, task, er, debug_dir = run_flow(
            ready_seq=[["barracks", "mech"], ["mech"], []], mech=True
        )
        self.assertEqual(report.overall, "PASS")
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.initial_ready, ["barracks", "mech"])
        self.assertEqual(report.collected, 2)
        self.assertEqual(report.collect_clicks, 2)
        self.assertEqual(report.failed_facilities, [])
        self.assertEqual(report.ready_final, [])
        targets = [c["target"] for c in report.clicks]
        self.assertEqual(
            targets,
            ["frame_quick_menu_arrow", "frame_collect_button",
             "frame_collect_button", "map_menu"],
        )
        self.assertEqual(
            base.click_log,
            [arrow_xy(task), box_xy(0), box_xy(2), map_menu_xy()],
        )
        self.assertTrue(report.close_verified)
        self.assertEqual(report.escs_used, 0)
        self.assertEqual(report.captures_used, 5)
        self.assertTrue(
            os.path.exists(os.path.join(debug_dir, "03_after_collect_01.png"))
        )
        self.assertTrue(
            os.path.exists(os.path.join(debug_dir, "03_after_collect_02.png"))
        )

    def test_three_collect_targets_three_clicks(self):
        """Live panel repro: 3 thu-nhan badges (barracks col1 + mech row1col3 +
        mech row2col3) -> 3 collect clicks, one per positively-matched box."""
        ready_seq = [["barracks", "mech"], ["mech"], ["mech"], []]
        targets_seq = [
            [
                {"box": COLLECT_REF_BOXES[0], "score": 0.0714, "facility": "barracks"},
                {"box": COLLECT_REF_BOXES[2], "score": 0.0949, "facility": "mech"},
                {"box": COLLECT_REF_BOXES[3], "score": 0.1574, "facility": "mech"},
            ],
            [
                {"box": COLLECT_REF_BOXES[2], "score": 0.0949, "facility": "mech"},
                {"box": COLLECT_REF_BOXES[3], "score": 0.1574, "facility": "mech"},
            ],
            [{"box": COLLECT_REF_BOXES[3], "score": 0.1574, "facility": "mech"}],
            [],
        ]
        report, base, task, er, debug_dir = run_flow(
            ready_seq, mech=True, targets_seq=targets_seq
        )
        self.assertEqual(report.overall, "PASS")
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.initial_ready, ["barracks", "mech"])
        self.assertEqual(report.collect_clicks, 3)
        self.assertEqual(report.collected, 3)
        self.assertEqual(report.failed_facilities, [])
        self.assertEqual(report.ready_final, [])
        self.assertTrue(report.close_verified)
        targets = [c["target"] for c in report.clicks]
        self.assertEqual(
            targets,
            ["frame_quick_menu_arrow", "frame_collect_button",
             "frame_collect_button", "frame_collect_button", "map_menu"],
        )
        # Each click lands on its own positively-matched box center
        # (barracks row1col1, mech row1col3, mech row2col3).
        self.assertEqual(
            base.click_log,
            [arrow_xy(task), box_xy(0), box_xy(2), box_xy(3), map_menu_xy()],
        )
        self.assertLessEqual(report.escs_used, 0)
        self.assertEqual(report.captures_used, 6)  # entry+panel+3 collects+close
        for n in (1, 2, 3):
            self.assertTrue(
                os.path.exists(os.path.join(debug_dir, f"03_after_collect_{n:02d}.png")),
                f"missing 03_after_collect_{n:02d}",
            )

    def test_budget_enforcement_no_spare(self):
        report, base, task, er, debug_dir = run_flow(
            ready_seq=[["barracks", "mech"]], mech=True
        )
        self.assertEqual(report.exit_code, 1)
        self.assertEqual(report.overall, "FAIL")
        self.assertEqual(report.failed_facilities, ["barracks", "mech"])
        self.assertEqual(report.collect_clicks, 4)
        self.assertLessEqual(len(report.clicks), MAX_CLICKS)
        targets = [c["target"] for c in report.clicks]
        self.assertTrue(set(targets) <= ALLOWED_CLICK_FRAMES, targets)
        self.assertNotIn("frame_slot_idle", targets)
        self.assertNotIn("frame_detail_back_button", targets)
        self.assertNotIn("frame_recruit_button", targets)
        self.assertNotIn("frame_resource_popup_confirm", targets)
        self.assertEqual(targets[0], "frame_quick_menu_arrow")
        self.assertTrue(all(t == "frame_collect_button" for t in targets[1:]))
        self.assertEqual(len(base.click_log), 1 + 4)
        self.assertEqual(base.click_log[0], arrow_xy(task))
        # 2x barracks (row1 col1 box) then 2x mech (row1 col3 box) - each
        # facility retried until attempts >= 2 marks it failed.
        self.assertEqual(base.click_log[1:], [box_xy(0), box_xy(0), box_xy(2), box_xy(2)])
        self.assertNotIn(map_menu_xy(), base.click_log)
        self.assertEqual(report.escs_used, 0)
        self.assertLessEqual(report.captures_used, MAX_CAPTURES)

    def test_entry_unknown_single_esc_then_fail(self):
        report, base, task, er, debug_dir = run_flow(
            ready_seq=[[]],
            entry_states=[EntryState.UNKNOWN, EntryState.UNKNOWN],
        )
        self.assertEqual(report.exit_code, 1)
        self.assertEqual(report.overall, "FAIL")
        self.assertIn("MAIN_CITY", report.reason)
        self.assertEqual(report.escs_used, 1)
        self.assertEqual(base.key_log, ["{ESC}"])
        self.assertEqual(len(base.click_log), 0)
        self.assertFalse(report.panel_open)

    def test_entry_world_map_toggle_then_detection_only(self):
        report, base, task, er, debug_dir = run_flow(
            ready_seq=[[]],
            entry_states=[EntryState.WORLD_MAP_READY, EntryState.MAIN_CITY],
            slot_idle=True,
        )
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.overall, "PASS_DETECTION_ONLY")
        self.assertEqual(
            er.toggles,
            [(EntryState.WORLD_MAP_READY, EntryState.MAIN_CITY)],
        )
        targets = [c["target"] for c in report.clicks]
        self.assertEqual(targets, ["frame_quick_menu_arrow", "map_menu"])
        self.assertEqual(report.escs_used, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
