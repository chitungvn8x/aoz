"""
Offline unit tests for ArmyTask with mock adapter.
Covers IDLE/READY/TRAINING inference, Level reset, strip offsets,
use_resources branch, RESOURCE_REQUIRED_NOT_ALLOWED, ESC, UNKNOWN, fail-closed.
"""

import os
import sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from army_task import (
    ArmyTask, ArmyConfig, ArmyState, ArmyResultType, ArmyErrorCode,
    LEVEL_STRIP_OFFSETS, TROOP_ODD_OFFSETS, TROOP_EVEN_OFFSETS,
    _strip_absolute, _ref_center, _center_absolute,
)


# ---------------------------------------------------------------------------
# Mock adapter
# ---------------------------------------------------------------------------

class MockAdapter:
    def __init__(self, w=400, h=652):
        self.click_log = []
        self.key_log = []
        self.w = w
        self.h = h
        self._screenshot = np.zeros((h, w, 3), dtype=np.uint8)

    def capture_game_area(self):
        return self._screenshot

    def click(self, x, y):
        self.click_log.append((int(x), int(y)))

    def send_key(self, key):
        self.key_log.append(key)

    def focus(self):
        pass


def make_task(use_resources=False, target_level=1, troop_slot=1):
    cfg = ArmyConfig(use_resources=use_resources, target_level=target_level, troop_slot=troop_slot)
    adapter = MockAdapter()
    task = ArmyTask(adapter, config=cfg)
    # Silence screenshot saving
    task.screenshot_dir = None
    # ensure lifecycle ready
    task.lifecycle_state = "READY"
    return task, adapter


# ---------------------------------------------------------------------------
# Helpers to mock detection
# ---------------------------------------------------------------------------

def mock_is_present(task, present_map):
    """present_map: dict frame_name -> bool"""
    orig = task._is_present
    def _mock(name, screenshot):
        if name in present_map:
            return present_map[name]
        return False
    task._is_present = _mock
    return orig

def mock_detect_state(task, state):
    task._detect_state = lambda ss: state

def mock_capture(task, screenshot=None):
    if screenshot is None:
        screenshot = np.zeros((652, 400, 3), dtype=np.uint8)
    task._capture = lambda: screenshot


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_training_inference_strict():
    print("test_training_inference_strict")
    task, _ = make_task()
    # TRAINING when all strict conditions met
    assert task.infer_training(True, True, False, False, False, False) == "TRAINING"
    # Any violation -> UNKNOWN
    assert task.infer_training(False, True, False, False, False, False) == "UNKNOWN"  # facility not certain
    assert task.infer_training(True, False, False, False, False, False) == "UNKNOWN"  # slot not normal
    assert task.infer_training(True, True, True, False, False, False) == "UNKNOWN"   # idle present
    assert task.infer_training(True, True, False, True, False, False) == "UNKNOWN"    # ready present
    assert task.infer_training(True, True, False, False, True, False) == "UNKNOWN"    # popup present
    assert task.infer_training(True, True, False, False, False, True) == "UNKNOWN"    # overlay present
    print("  PASS")


def test_idle_composite_detection():
    print("test_idle_composite_detection")
    task, _ = make_task()
    ss = np.zeros((652, 400, 3), dtype=np.uint8)
    # barracks idle = barracks_label + slot_idle
    mock_is_present(task, {
        "frame_barracks_label": True,
        "frame_mech_workshop_label": False,
        "frame_slot_idle": True,
    })
    result = task.detect_idle_slots(ss)
    assert "barracks" in result

    # mech idle
    mock_is_present(task, {
        "frame_barracks_label": False,
        "frame_mech_workshop_label": True,
        "frame_slot_idle": True,
    })
    result = task.detect_idle_slots(ss)
    assert "mech" in result

    # no idle when facility missing
    mock_is_present(task, {
        "frame_barracks_label": False,
        "frame_mech_workshop_label": False,
        "frame_slot_idle": True,
    })
    result = task.detect_idle_slots(ss)
    assert result == []

    # no idle when slot not idle (training inferred later)
    mock_is_present(task, {
        "frame_barracks_label": True,
        "frame_slot_idle": False,
    })
    result = task.detect_idle_slots(ss)
    assert result == []
    print("  PASS")


def test_ready_composite_detection():
    print("test_ready_composite_detection")
    task, _ = make_task()
    ss = np.zeros((652, 400, 3), dtype=np.uint8)
    mock_is_present(task, {
        "frame_barracks_label": True,
        "frame_collect_button": True,
        "frame_mech_workshop_label": False,
    })
    assert "barracks" in task.detect_ready_slots(ss)
    mock_is_present(task, {
        "frame_mech_workshop_label": True,
        "frame_collect_button": True,
        "frame_barracks_label": False,
    })
    assert "mech" in task.detect_ready_slots(ss)
    mock_is_present(task, {
        "frame_collect_button": False,
        "frame_barracks_label": True,
    })
    assert task.detect_ready_slots(ss) == []
    print("  PASS")


def test_level_reset_fail_closed_strip_not_detected():
    print("test_level_reset_fail_closed_strip_not_detected")
    task, adapter = make_task(target_level=3)
    ss = np.zeros((652, 400, 3), dtype=np.uint8)
    mock_is_present(task, {"frame_level_tab_strip": False})
    mock_capture(task, ss)
    ok, err = task._select_level(3, screenshot=ss)
    assert not ok
    assert err == ArmyErrorCode.ERR_STRIP_NOT_DETECTED.value
    assert len(adapter.click_log) == 0
    print("  PASS")


def test_level_reset_success_flow():
    print("test_level_reset_success_flow")
    task, adapter = make_task(target_level=4)
    ss = np.zeros((652, 400, 3), dtype=np.uint8)
    mock_is_present(task, {"frame_level_tab_strip": True})
    # capture returns same ss twice; we mock _capture to track
    call = [0]
    def fake_capture():
        call[0] += 1
        return ss
    task._capture = fake_capture
    # need to mock _is_present still true for re-detect
    ok, err = task._select_level(4)
    assert ok, err
    assert err is None
    # should have clicked Level2 anchor then Level4 target = 2 clicks
    assert len(adapter.click_log) == 2
    # verify offsets: first click Level2 (0.4144,0.5714), second Level4 (0.9116,0.5714)
    # compute expected
    ref = task.frames["frame_level_tab_strip"].ref_box
    w, h = 400, 652
    exp_l2 = _strip_absolute(ref, LEVEL_STRIP_OFFSETS[2], (w, h))
    exp_l4 = _strip_absolute(ref, LEVEL_STRIP_OFFSETS[4], (w, h))
    assert adapter.click_log[0] == exp_l2
    assert adapter.click_log[1] == exp_l4
    print("  PASS")


def test_strip_offsets_relative_calculation():
    print("test_strip_offsets_relative_calculation")
    # Level strip 362x28 ref_box ((0.0225,0.0015),(0.9275,0.0445))
    level_ref = ((0.0225, 0.0015), (0.9275, 0.0445))
    # Troop odd 104x45 ((0.365,0.704),(0.625,0.773))
    odd_ref = ((0.365, 0.704), (0.625, 0.773))
    # Troop even 102x45 ((0.3675,0.7025),(0.6225,0.7715))
    even_ref = ((0.3675, 0.7025), (0.6225, 0.7715))
    w, h = 400, 652
    # verify center calc inside ref_box
    # Level offsets inside strip -> absolute normalized must lie inside ref_box
    for lvl, off in LEVEL_STRIP_OFFSETS.items():
        ax = level_ref[0][0] + (level_ref[1][0] - level_ref[0][0]) * off[0]
        ay = level_ref[0][1] + (level_ref[1][1] - level_ref[0][1]) * off[1]
        assert level_ref[0][0] <= ax <= level_ref[1][0], f"Level {lvl} x out of strip"
        assert level_ref[0][1] <= ay <= level_ref[1][1], f"Level {lvl} y out of strip"
    for slot, off in TROOP_ODD_OFFSETS.items():
        ax = odd_ref[0][0] + (odd_ref[1][0] - odd_ref[0][0]) * off[0]
        ay = odd_ref[0][1] + (odd_ref[1][1] - odd_ref[0][1]) * off[1]
        assert odd_ref[0][0] <= ax <= odd_ref[1][0]
        assert odd_ref[0][1] <= ay <= odd_ref[1][1]
    for slot, off in TROOP_EVEN_OFFSETS.items():
        ax = even_ref[0][0] + (even_ref[1][0] - even_ref[0][0]) * off[0]
        ay = even_ref[0][1] + (even_ref[1][1] - even_ref[0][1]) * off[1]
        assert even_ref[0][0] <= ax <= even_ref[1][0]
        assert even_ref[0][1] <= ay <= even_ref[1][1]
    # verify _strip_absolute matches manual
    assert _strip_absolute(level_ref, (0.4144, 0.5714), (w, h)) == _strip_absolute(level_ref, LEVEL_STRIP_OFFSETS[2], (w, h))
    print("  PASS")


def test_troop_selection_parity():
    print("test_troop_selection_parity")
    task, adapter = make_task()
    ss = np.zeros((652, 400, 3), dtype=np.uint8)
    # odd level -> odd strip required
    mock_is_present(task, {"frame_troop_type_strip_odd": True, "frame_troop_type_strip_even": False})
    ok, err = task._select_troop_type(level=1, slot=1, screenshot=ss)
    assert ok
    assert len(adapter.click_log) == 1
    odd_ref = task.frames["frame_troop_type_strip_odd"].ref_box
    exp = _strip_absolute(odd_ref, TROOP_ODD_OFFSETS[1], (400, 652))
    assert adapter.click_log[0] == exp

    # even level -> even strip required, odd present but even level should fail if even strip missing
    adapter.click_log.clear()
    mock_is_present(task, {"frame_troop_type_strip_odd": True, "frame_troop_type_strip_even": False})
    ok2, err2 = task._select_troop_type(level=2, slot=1, screenshot=ss)
    assert not ok2
    assert err2 == ArmyErrorCode.ERR_STRIP_NOT_DETECTED.value
    assert len(adapter.click_log) == 0

    # even level success
    adapter.click_log.clear()
    mock_is_present(task, {"frame_troop_type_strip_odd": False, "frame_troop_type_strip_even": True})
    ok3, err3 = task._select_troop_type(level=2, slot=2, screenshot=ss)
    assert ok3
    even_ref = task.frames["frame_troop_type_strip_even"].ref_box
    exp2 = _strip_absolute(even_ref, TROOP_EVEN_OFFSETS[2], (400, 652))
    assert adapter.click_log[0] == exp2
    print("  PASS")


def test_use_resources_false_terminates():
    print("test_use_resources_false_terminates")
    task, adapter = make_task(use_resources=False)
    ss = np.zeros((652, 400, 3), dtype=np.uint8)
    mock_is_present(task, {"frame_resource_popup": True, "frame_resource_popup_confirm": True})
    mock_capture(task, ss)
    action, err = task._handle_resource_popup(screenshot=ss)
    assert action == "terminated"
    assert err == ArmyErrorCode.ERR_RESOURCE_REQUIRED_NOT_ALLOWED.value
    assert task.resource_terminated is True
    assert "{ESC}" in adapter.key_log
    print("  PASS")


def test_use_resources_true_continues():
    print("test_use_resources_true_continues")
    task, adapter = make_task(use_resources=True)
    ss = np.zeros((652, 400, 3), dtype=np.uint8)
    mock_is_present(task, {"frame_resource_popup": True, "frame_resource_popup_confirm": True})
    mock_capture(task, ss)
    action, err = task._handle_resource_popup(screenshot=ss)
    assert action == "continue"
    assert err is None
    assert not task.resource_terminated
    # should have clicked confirm, not ESC
    assert len(adapter.click_log) == 1
    assert "{ESC}" not in adapter.key_log
    # verify confirm click uses ref_box center
    ref = task.frames["frame_resource_popup_confirm"].ref_box
    exp = _center_absolute(ref, (400, 652))
    assert adapter.click_log[0] == exp
    print("  PASS")


def test_no_popup_continues():
    print("test_no_popup_continues")
    task, adapter = make_task(use_resources=False)
    ss = np.zeros((652, 400, 3), dtype=np.uint8)
    mock_is_present(task, {"frame_resource_popup": False})
    action, err = task._handle_resource_popup(screenshot=ss)
    assert action == "continue"
    assert err is None
    assert len(adapter.click_log) == 0
    assert len(adapter.key_log) == 0
    print("  PASS")


def test_popup_true_no_confirm_fail_closed():
    print("test_popup_true_no_confirm_fail_closed")
    task, adapter = make_task(use_resources=True)
    ss = np.zeros((652, 400, 3), dtype=np.uint8)
    mock_is_present(task, {"frame_resource_popup": True, "frame_resource_popup_confirm": False})
    action, err = task._handle_resource_popup(screenshot=ss)
    assert action == "fail_closed"
    assert len(adapter.click_log) == 0
    print("  PASS")


def test_esc_on_detail_and_unknown():
    print("test_esc_on_detail_and_unknown")
    task, adapter = make_task()
    # UNKNOWN when facility context lost in detail
    ss = np.zeros((652, 400, 3), dtype=np.uint8)
    task._facility_context = None
    # mock back_button present but no context -> UNKNOWN
    mock_is_present(task, {
        "frame_resource_popup": False,
        "frame_detail_back_button": True,
        "frame_recruit_panel_header": False,
        "frame_quick_menu_arrow": True,
    })
    # Need frames for detect: patch ArmyFrame.detect to use mock_is_present
    # Instead directly test _detect_state with mocked _is_present
    # We'll override _detect_state logic by mocking frame.detect per code path
    # Simpler: set frames detect manually
    for name, present in [("frame_resource_popup", False), ("frame_detail_back_button", True), ("frame_recruit_panel_header", False), ("frame_quick_menu_arrow", True)]:
        f = task.frames.get(name)
        if f:
            f.detect = lambda ss, p=present: (p, 0.05 if p else 1.0)
    # Also need back_button frame present
    state = task._detect_state(ss)
    assert state == ArmyState.UNKNOWN
    # With facility context set, should be DETAIL
    task._facility_context = "barracks"
    state2 = task._detect_state(ss)
    assert state2 == ArmyState.ARMY_DETAIL_OPEN
    # ESC presses
    adapter.key_log.clear()
    task._press_esc()
    assert "{ESC}" in adapter.key_log
    print("  PASS")


def test_level2_re_detect_fail_closed():
    print("test_level2_re_detect_fail_closed")
    task, adapter = make_task()
    ss = np.zeros((652, 400, 3), dtype=np.uint8)
    # first detect true, second false
    call = [0]
    def is_present_seq(name, ss):
        if name == "frame_level_tab_strip":
            call[0] += 1
            return call[0] == 1  # first true, second false
        return False
    task._is_present = is_present_seq
    ok, err = task._select_level(1)
    assert not ok
    assert err == ArmyErrorCode.ERR_STRIP_NOT_DETECTED.value
    print("  PASS")


def test_config_default_false():
    print("test_config_default_false")
    cfg = ArmyConfig()
    assert cfg.use_resources is False
    cfg2 = ArmyConfig.from_dict({})
    assert cfg2.use_resources is False
    # yaml file default - resolve relative to this file for CWD independence
    path = os.path.join(os.path.dirname(__file__), "config/army_config.yaml")
    if os.path.exists(path):
        cfg3 = ArmyConfig.from_yaml(path)
        assert cfg3.use_resources is False
    # schema
    schema = ArmyTask.config_schema()
    assert schema["use_resources"]["default"] is False
    print("  PASS")


def test_no_absolute_coords_in_task():
    print("test_no_absolute_coords_in_task")
    with open(os.path.join(os.path.dirname(__file__), "army_task.py"), "r", encoding="utf-8") as f:
        content = f.read()
    # Ensure no raw adapter.click with literal numbers like click(200, 300) etc
    import re
    # find adapter.click(x, y) where x,y are integer literals without int() or variable
    # We allow clicks via _strip_absolute / _center_absolute wrappers. Direct literal click is forbidden.
    # Search for pattern adapter.click( <number> , <number> )
    pattern = re.compile(r"adapter\.click\s*\(\s*\d+\s*,\s*\d+\s*\)")
    matches = pattern.findall(content)
    assert len(matches) == 0, f"Found absolute coords clicks: {matches}"
    # Also forbid hardcoded screen coords like (200, 265) except in offsets? Check for literal coordinates > 10 that look absolute
    # Ensure level offsets are defined as floats <1, not absolute
    assert "0.4144" in content
    assert "0.9116" in content
    print("  PASS")


def test_collection_loop():
    print("test_collection_loop")
    task, adapter = make_task()
    ss = np.zeros((652, 400, 3), dtype=np.uint8)
    # mock entire run_collection flow by stubbing _open_army_menu etc? Instead test _click_collect + detect_ready
    mock_is_present(task, {"frame_barracks_label": True, "frame_collect_button": True, "frame_recruit_panel_header": True})
    # need detail back false, popup false
    # Mock _detect_state to be ARMY_MENU_OPEN
    task._detect_state = lambda ss: ArmyState.ARMY_MENU_OPEN
    # patch _is_present for header etc
    orig_present = task._is_present
    def present(name, ss):
        if name in ("frame_barracks_label", "frame_collect_button", "frame_recruit_panel_header"):
            return True
        if name in ("frame_resource_popup", "frame_detail_back_button"):
            return False
        return False
    task._is_present = present
    mock_capture(task, ss)
    # Need frames to have ref_box; already loaded
    ok = task._click_collect("barracks")
    assert ok
    assert len(adapter.click_log) == 1
    exp = _center_absolute(task.frames["frame_collect_button"].ref_box, (400, 652))
    assert adapter.click_log[0] == exp
    print("  PASS")


# Run all when executed directly
if __name__ == "__main__":
    tests = [
        test_training_inference_strict,
        test_idle_composite_detection,
        test_ready_composite_detection,
        test_level_reset_fail_closed_strip_not_detected,
        test_level_reset_success_flow,
        test_strip_offsets_relative_calculation,
        test_troop_selection_parity,
        test_use_resources_false_terminates,
        test_use_resources_true_continues,
        test_no_popup_continues,
        test_popup_true_no_confirm_fail_closed,
        test_esc_on_detail_and_unknown,
        test_level2_re_detect_fail_closed,
        test_config_default_false,
        test_no_absolute_coords_in_task,
        test_collection_loop,
    ]
    failed = []
    for t in tests:
        try:
            t()
        except AssertionError as e:
            print(f"  FAIL: {e}")
            failed.append(t.__name__)
        except Exception as e:
            print(f"  ERROR: {e}")
            import traceback; traceback.print_exc()
            failed.append(t.__name__)
    print("\n" + "="*60)
    if failed:
        print(f"FAILED: {failed}")
        sys.exit(1)
    else:
        print(f"All {len(tests)} tests PASS")
        sys.exit(0)
