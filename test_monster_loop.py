"""
Unit tests for MonsterTask Slice 3: Multi-Dispatch Loop Orchestration.
(task_id: MONSTER-LOOP-DISPATCH-001)

Tests cover:
1. test_loop_max_dispatches_stops: Stops cleanly when max_dispatches reached.
2. test_loop_out_of_mobility_stops: Halts immediately on OUT_OF_MOBILITY.
3. test_loop_queue_full_waits_for_return_and_continues: Waits for fleet return on QUEUE_FULL, then resumes.
4. test_loop_no_troops_zero_fleets_stops: Terminates when NO_TROOPS hit with 0 active fleets.
5. test_loop_ratio_sequence_with_fleet_count_3: Verifies current_fleet_index advances 1 -> 2 -> 3.
6. test_loop_terminal_error_aborts: Aborts immediately on unrecoverable errors (e.g. MONSTER_NOT_FOUND).
7. test_loop_queue_full_timeout_stops: Terminates when wait_for_fleet_return times out.
"""

import os
import sys
import time
from unittest.mock import MagicMock, patch
import cv2
import numpy as np
import pytest

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from monster_task import (
    MonsterTask,
    MonsterConfig,
    MonsterResult,
    MonsterGameState,
    MonsterLoopResult,
)
from fleet_tracker import FleetTracker


class MockAdapter:
    """Mock adapter simulating LDPlayerAdapter interactions."""

    def __init__(self):
        self.clicks = []
        self.keys = []
        self.swipes = []
        self.is_mock = True

    def capture_game_area(self):
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def click(self, x, y):
        self.clicks.append((int(x), int(y)))

    def send_key(self, key):
        self.keys.append(str(key))

    def swipe(self, x1, y1, x2, y2, duration_ms=300):
        self.swipes.append((int(x1), int(y1), int(x2), int(y2), duration_ms))

    def android_long_press(self, x, y, duration_ms=1800):
        pass

    def android_input_text(self, text):
        pass

    def android_keyevent(self, keycode):
        pass


def test_loop_max_dispatches_stops():
    """1. Stops cleanly when max_dispatches is reached."""
    print("Test 1: Loop stops at max_dispatches")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8, max_dispatches=2)
    task = MonsterTask(adapter, config)

    with patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
         patch.object(task, "run_dispatch", return_value=MonsterResult.SUCCESS) as mock_disp, \
         patch("time.sleep"):
        res = task.run_loop()

        ok_disp = (mock_disp.call_count == 2)
        ok_total = (res.total_dispatches == 2)
        ok_term = (res.terminal_reason == MonsterResult.SUCCESS)

    print(f"  dispatch call count: {mock_disp.call_count} (expected 2)")
    print(f"  total_dispatches: {res.total_dispatches} (expected 2)")
    print(f"  terminal_reason:  {res.terminal_reason} (expected SUCCESS)")

    ok = ok_disp and ok_total and ok_term
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    assert ok


def test_loop_out_of_mobility_stops():
    """2. Halts immediately on OUT_OF_MOBILITY."""
    print("Test 2: Loop halts immediately on OUT_OF_MOBILITY")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8, max_dispatches=5)
    task = MonsterTask(adapter, config)
    task.fleet_tracker = MagicMock(spec=FleetTracker)

    dispatch_sequence = [MonsterResult.SUCCESS, MonsterResult.OUT_OF_MOBILITY]
    with patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
         patch.object(task.fleet_tracker, "wait_for_all_fleets_return", return_value=(True, 0)), \
         patch.object(task, "run_dispatch", side_effect=dispatch_sequence) as mock_disp, \
         patch("time.sleep"):
        res = task.run_loop()

        ok_disp = (mock_disp.call_count == 2)
        ok_total = (res.total_dispatches == 1)
        ok_term = (res.terminal_reason == MonsterResult.OUT_OF_MOBILITY)

    print(f"  dispatch call count: {mock_disp.call_count} (expected 2)")
    print(f"  total_dispatches: {res.total_dispatches} (expected 1)")
    print(f"  terminal_reason:  {res.terminal_reason} (expected OUT_OF_MOBILITY)")

    ok = ok_disp and ok_total and ok_term
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    assert ok


def test_loop_queue_full_waits_for_return_and_continues():
    """3. Waits for fleet return on QUEUE_FULL, then resumes and completes max_dispatches."""
    print("Test 3: Loop waits for fleet return on QUEUE_FULL and resumes")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8, max_dispatches=2)
    task = MonsterTask(adapter, config)

    # 1st: SUCCESS, 2nd: QUEUE_FULL (wait succeeds), 3rd: SUCCESS (reaches max=2)
    dispatch_sequence = [MonsterResult.SUCCESS, MonsterResult.QUEUE_FULL, MonsterResult.SUCCESS]

    mock_tracker = MagicMock(spec=FleetTracker)
    mock_tracker.count_active_fleets.return_value = 2
    mock_tracker.wait_for_fleet_return.return_value = (True, 1)
    task.fleet_tracker = mock_tracker

    with patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
         patch.object(task, "run_dispatch", side_effect=dispatch_sequence) as mock_disp, \
         patch("time.sleep"):
        res = task.run_loop()

        ok_disp = (mock_disp.call_count == 3)
        ok_tracker_active = (mock_tracker.count_active_fleets.call_count == 1)
        ok_tracker_wait = (mock_tracker.wait_for_fleet_return.call_count == 1)
        ok_total = (res.total_dispatches == 2)
        ok_term = (res.terminal_reason == MonsterResult.SUCCESS)

    print(f"  dispatch call count: {mock_disp.call_count} (expected 3)")
    print(f"  count_active_fleets called: {mock_tracker.count_active_fleets.call_count} (expected 1)")
    print(f"  wait_for_fleet_return called: {mock_tracker.wait_for_fleet_return.call_count} (expected 1)")
    print(f"  total_dispatches: {res.total_dispatches} (expected 2)")
    print(f"  terminal_reason:  {res.terminal_reason} (expected SUCCESS)")

    ok = ok_disp and ok_tracker_active and ok_tracker_wait and ok_total and ok_term
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    assert ok


def test_loop_no_troops_zero_fleets_stops():
    """4. Terminates when NO_TROOPS is hit with 0 active fleets."""
    print("Test 4: Loop stops when NO_TROOPS and 0 active fleets")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8, max_dispatches=5)
    task = MonsterTask(adapter, config)

    dispatch_sequence = [MonsterResult.SUCCESS, MonsterResult.NO_TROOPS]

    mock_tracker = MagicMock(spec=FleetTracker)
    mock_tracker.count_active_fleets.return_value = 0
    task.fleet_tracker = mock_tracker

    with patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
         patch.object(task, "run_dispatch", side_effect=dispatch_sequence) as mock_disp, \
         patch("time.sleep"):
        res = task.run_loop()

        ok_disp = (mock_disp.call_count == 2)
        ok_no_wait = (mock_tracker.wait_for_fleet_return.call_count == 0)
        ok_total = (res.total_dispatches == 1)
        ok_term = (res.terminal_reason == MonsterResult.NO_TROOPS)

    print(f"  dispatch call count: {mock_disp.call_count} (expected 2)")
    print(f"  wait_for_fleet_return called: {mock_tracker.wait_for_fleet_return.call_count} (expected 0)")
    print(f"  total_dispatches: {res.total_dispatches} (expected 1)")
    print(f"  terminal_reason:  {res.terminal_reason} (expected NO_TROOPS)")

    ok = ok_disp and ok_no_wait and ok_total and ok_term
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    assert ok


def test_loop_ratio_sequence_with_fleet_count_3():
    """5. Verifies current_fleet_index advances 1 -> 2 -> 3 across dispatches."""
    print("Test 5: Loop advances current_fleet_index 1 -> 2 -> 3")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8, max_dispatches=3, fleet_count=3)
    task = MonsterTask(adapter, config)
    task.fleet_tracker = MagicMock(spec=FleetTracker)

    observed_indices = []

    def mock_dispatch():
        observed_indices.append(task.current_fleet_index)
        return MonsterResult.SUCCESS

    with patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
         patch.object(task, "_detect_state", return_value=(MonsterGameState.WORLD_MAP_READY, 0.05)), \
         patch.object(task.fleet_tracker, "count_active_fleets", return_value=0), \
         patch.object(task, "run_dispatch", side_effect=mock_dispatch), \
         patch("time.sleep"):
        res = task.run_loop()

        ok_indices = (observed_indices == [1, 2, 3])
        ok_total = (res.total_dispatches == 3)
        ok_term = (res.terminal_reason == MonsterResult.SUCCESS)

    print(f"  observed fleet indices: {observed_indices} (expected [1, 2, 3])")
    print(f"  total_dispatches:       {res.total_dispatches} (expected 3)")
    print(f"  terminal_reason:        {res.terminal_reason} (expected SUCCESS)")

    ok = ok_indices and ok_total and ok_term
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    assert ok


def test_loop_terminal_error_aborts():
    """6. Aborts immediately on unrecoverable errors (e.g. MONSTER_NOT_FOUND)."""
    print("Test 6: Loop aborts on unrecoverable errors")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8, max_dispatches=5)
    task = MonsterTask(adapter, config)

    with patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
         patch.object(task, "run_dispatch", return_value=MonsterResult.MONSTER_NOT_FOUND), \
         patch("time.sleep"):
        res = task.run_loop()

        ok_total = (res.total_dispatches == 0)
        ok_term = (res.terminal_reason == MonsterResult.MONSTER_NOT_FOUND)

    print(f"  total_dispatches: {res.total_dispatches} (expected 0)")
    print(f"  terminal_reason:  {res.terminal_reason} (expected MONSTER_NOT_FOUND)")

    ok = ok_total and ok_term
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    assert ok


def test_loop_queue_full_timeout_stops():
    """7. Terminates when wait_for_fleet_return times out."""
    print("Test 7: Loop stops on fleet return timeout")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8, max_dispatches=5)
    task = MonsterTask(adapter, config)

    mock_tracker = MagicMock(spec=FleetTracker)
    mock_tracker.count_active_fleets.return_value = 2
    mock_tracker.wait_for_fleet_return.return_value = (False, 2)  # Timeout
    task.fleet_tracker = mock_tracker

    with patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
         patch.object(task, "run_dispatch", return_value=MonsterResult.QUEUE_FULL), \
         patch("time.sleep"):
        res = task.run_loop()

        ok_total = (res.total_dispatches == 0)
        ok_term = (res.terminal_reason == MonsterResult.QUEUE_FULL)

    print(f"  total_dispatches: {res.total_dispatches} (expected 0)")
    print(f"  terminal_reason:  {res.terminal_reason} (expected QUEUE_FULL)")

    ok = ok_total and ok_term
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    assert ok


def test_loop_dynamic_s_free_dispatch():
    """8. Verifies dynamic S_free calculation based on free fleet slots."""
    print("Test 8: Loop dynamic S_free calculation")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8, max_dispatches=2, fleet_count=3)
    task = MonsterTask(adapter, config)

    mock_tracker = MagicMock(spec=FleetTracker)
    # Start count x2: 1 march on the map (fleet_count caps ALL marches)
    # 1st dispatch: 1 active -> S_free = max(1, 3 - 1) = 2
    # 2nd dispatch: 2 active -> S_free = max(1, 3 - 2) = 1
    mock_tracker.count_active_fleets.side_effect = [1, 1, 1, 1, 2, 2]
    task.fleet_tracker = mock_tracker

    observed_s_free = []

    def mock_dispatch():
        observed_s_free.append(task.current_remaining_fleets)
        return MonsterResult.SUCCESS

    with patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
         patch.object(task, "_detect_state", return_value=(MonsterGameState.WORLD_MAP_READY, 0.05)), \
         patch.object(task, "run_dispatch", side_effect=mock_dispatch), \
         patch("time.sleep"):
        res = task.run_loop()

    ok_s_free = (observed_s_free == [2, 1])
    ok_total = (res.total_dispatches == 2)
    ok_term = (res.terminal_reason == MonsterResult.SUCCESS)
    print(f"  observed S_free: {observed_s_free} (expected [2, 1])")
    print(f"  total_dispatches: {res.total_dispatches} (expected 2)")
    print(f"  terminal_reason:  {res.terminal_reason} (expected SUCCESS)")

    ok = ok_s_free and ok_total and ok_term
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    assert ok


def test_loop_out_of_mobility_cleans_up_all_fleets():
    """9. Verifies wait_for_all_fleets_return is called upon OUT_OF_MOBILITY after dispatches."""
    print("Test 9: Loop calls wait_for_all_fleets_return on OUT_OF_MOBILITY after dispatches")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8, max_dispatches=5)
    task = MonsterTask(adapter, config)

    mock_tracker = MagicMock(spec=FleetTracker)
    mock_tracker.wait_for_all_fleets_return.return_value = (True, 0)
    task.fleet_tracker = mock_tracker

    dispatch_sequence = [MonsterResult.SUCCESS, MonsterResult.OUT_OF_MOBILITY]
    with patch.object(task, "run_dispatch", side_effect=dispatch_sequence) as mock_disp, \
         patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)) as mock_ensure, \
         patch("time.sleep"):
        res = task.run_loop()

    ok_cleanup = (mock_tracker.wait_for_all_fleets_return.call_count == 1)
    ok_ensure = (mock_ensure.call_count >= 1)
    ok_term = (res.terminal_reason == MonsterResult.OUT_OF_MOBILITY)
    print(f"  wait_for_all_fleets_return called: {mock_tracker.wait_for_all_fleets_return.call_count} (expected 1)")
    print(f"  _ensure_world_map called: {mock_ensure.call_count} (expected >= 1)")
    print(f"  terminal_reason: {res.terminal_reason} (expected OUT_OF_MOBILITY)")

    ok = ok_cleanup and ok_ensure and ok_term
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    assert ok


def test_loop_first_dispatch_out_of_mobility_no_wait():
    """10. Verifies no wait on first dispatch OUT_OF_MOBILITY."""
    print("Test 10: Loop does not wait for fleet return on first dispatch OUT_OF_MOBILITY")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8, max_dispatches=5)
    task = MonsterTask(adapter, config)

    mock_tracker = MagicMock(spec=FleetTracker)
    task.fleet_tracker = mock_tracker

    with patch.object(task, "run_dispatch", return_value=MonsterResult.OUT_OF_MOBILITY), \
         patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)) as mock_ensure, \
         patch("time.sleep"):
        res = task.run_loop()

    ok_no_wait = (mock_tracker.wait_for_all_fleets_return.call_count == 0)
    ok_term = (res.terminal_reason == MonsterResult.OUT_OF_MOBILITY)
    ok_total = (res.total_dispatches == 0)
    ok = ok_no_wait and ok_term and ok_total
    print(f"  wait_for_all_fleets_return call count: {mock_tracker.wait_for_all_fleets_return.call_count} (expected 0)")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    assert ok


def test_loop_first_dispatch_queue_full_no_wait():
    """11. Verifies no wait on first dispatch QUEUE_FULL."""
    print("Test 11: Loop does not wait on first dispatch QUEUE_FULL")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8, max_dispatches=5)
    task = MonsterTask(adapter, config)

    mock_tracker = MagicMock(spec=FleetTracker)
    task.fleet_tracker = mock_tracker

    with patch.object(task, "run_dispatch", return_value=MonsterResult.QUEUE_FULL), \
         patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)) as mock_ensure, \
         patch("time.sleep"):
        res = task.run_loop()

    ok_no_wait = (mock_tracker.wait_for_fleet_return.call_count == 0)
    ok_term = (res.terminal_reason == MonsterResult.QUEUE_FULL)
    ok_total = (res.total_dispatches == 0)
    ok = ok_no_wait and ok_term and ok_total
    print(f"  wait_for_fleet_return call count: {mock_tracker.wait_for_fleet_return.call_count} (expected 0)")
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    assert ok


@pytest.mark.parametrize("card_opens_before_retry", [False, True])
def test_entity_retry_relocalizes_arrow_and_clicks_only_verified_attack(card_opens_before_retry):
    adapter = MockAdapter()
    task = MonsterTask(adapter, MonsterConfig())
    task._last_arrow_info = (200, 250, 24)
    attack_results = [(False, 1.0, (200, 438)),
                      (card_opens_before_retry, 0.01, (200, 438)),
                      (True, 0.01, (200, 438))]
    with patch.object(task, "_detect_cyan_arrow_location", return_value=(True, 0.01, 220, 280, 22)) as arrow, \
         patch.object(task, "_detect_state", return_value=(MonsterGameState.UNKNOWN, 1.0)), \
         patch.object(task, "_detect_monster_attack_button", side_effect=attack_results), \
         patch.object(task, "_detect_queue_full", return_value=True), \
         patch.object(task, "_handle_queue_full", return_value=MonsterResult.QUEUE_FULL), \
         patch("monster_task.time.time", side_effect=[0, 0, 3, 4, 4, 5, 5]), \
         patch("monster_task.time.sleep"):
        assert task._handle_attack_and_march() == MonsterResult.QUEUE_FULL

    expected = [(200, 317), (200, 317)]  # panel, then monster
    if not card_opens_before_retry:
        expected.append((220, 341))  # same depth below the arrow as the first tap
        arrow.assert_called_once()
    else:
        arrow.assert_not_called()
    assert adapter.clicks == expected + [(200, 438)]


@pytest.mark.parametrize("height", [652, 822])
@pytest.mark.parametrize("template_name", ["monster_attack_button.png", "monster_attack_button_vn.png"])
def test_attack_button_matches_in_center_anchored_action_menu(height, template_name):
    task = MonsterTask(MockAdapter(), MonsterConfig())
    template = cv2.imread(os.path.join("patterns", "Monster", template_name))
    assert template is not None
    th, tw = template.shape[:2]
    frame = np.zeros((height, 400, 3), dtype=np.uint8)
    center = (200, 438 + (height - 652) // 2)
    x, y = center[0] - tw // 2, center[1] - th // 2
    frame[y:y + th, x:x + tw] = template
    matched, _, detected = task._detect_monster_attack_button(frame)
    assert matched and detected == center

    frame[:] = 0
    frame[:th, x:x + tw] = template
    assert not task._detect_monster_attack_button(frame)[0]


if __name__ == "__main__":
    print("=" * 60)
    print("MONSTER MULTI-DISPATCH LOOP TEST SUITE (Slice 3)")
    print("=" * 60)
    print()

    tests = [
        ("test_loop_max_dispatches_stops", test_loop_max_dispatches_stops),
        ("test_loop_out_of_mobility_stops", test_loop_out_of_mobility_stops),
        ("test_loop_queue_full_waits_for_return_and_continues", test_loop_queue_full_waits_for_return_and_continues),
        ("test_loop_no_troops_zero_fleets_stops", test_loop_no_troops_zero_fleets_stops),
        ("test_loop_ratio_sequence_with_fleet_count_3", test_loop_ratio_sequence_with_fleet_count_3),
        ("test_loop_terminal_error_aborts", test_loop_terminal_error_aborts),
        ("test_loop_queue_full_timeout_stops", test_loop_queue_full_timeout_stops),
        ("test_loop_dynamic_s_free_dispatch", test_loop_dynamic_s_free_dispatch),
        ("test_loop_out_of_mobility_cleans_up_all_fleets", test_loop_out_of_mobility_cleans_up_all_fleets),
        ("test_loop_first_dispatch_out_of_mobility_no_wait", test_loop_first_dispatch_out_of_mobility_no_wait),
        ("test_loop_first_dispatch_queue_full_no_wait", test_loop_first_dispatch_queue_full_no_wait),
    ]

    results = []
    for name, fn in tests:
        try:
            fn()
            results.append((name, True))
        except Exception as e:
            print(f"  EXCEPTION: {e}")
            results.append((name, False))
        print()

    print("=" * 60)
    print("TEST SUMMARY")
    print("=" * 60)
    total = len(results)
    passed_count = sum(1 for _, p in results if p)
    for name, p in results:
        status = "PASS" if p else "FAIL"
        print(f"  {name}: {status}")

    print()
    print(f"Result: {passed_count}/{total} tests passed")
    print(f"Overall: {'ALL PASSED' if passed_count == total else 'SOME FAILED'}")
    sys.exit(0 if passed_count == total else 1)



def test_mobility_header_ocr_parses_remaining_and_top_anchor(monkeypatch):
    task = MonsterTask(MockAdapter(), MonsterConfig())
    class Reader:
        def __init__(self, text): self.text = text
        def readtext(self, image, **kwargs):
            assert image.shape[0] == 126  # 42px baseline fallback header scaled 3x
            assert kwargs["allowlist"] == "0123456789/"
            return [self.text]
    calls = []
    original = task.roi_adapter.adapt_box_pixel
    def adapt(box, w, h, anchor=None):
        calls.append((box, w, h, anchor))
        return original(box, w, h, anchor=anchor)
    monkeypatch.setattr(task.roi_adapter, "adapt_box_pixel", adapt)
    task.wheel_templates = []
    task.wheel_template = None
    task._mobility_ocr_reader = Reader("10/5")
    assert task._detect_out_of_mobility(np.zeros((822, 400, 3), np.uint8)) == (True, "mobility_under_10")
    assert calls[0][2] == 822
    assert calls[0][3].value == "TOP"
    task._mobility_ocr_reader = Reader("10/80")
    assert task._detect_out_of_mobility(np.zeros((822, 400, 3), np.uint8)) == (False, "ok")


@pytest.mark.parametrize("oom_at", ["early", "pre_setout"])
def test_attack_mobility_gate_blocks_set_out(oom_at):
    task = MonsterTask(MockAdapter(), MonsterConfig())
    task._last_arrow_info = (200, 250, 20)
    mobility = [(True, "mobility_under_10")] if oom_at == "early" else [(False, "ok"), (True, "mobility_under_10")]
    with patch.object(task, "_detect_monster_attack_button", return_value=(True, 0.01, (200, 438))), \
         patch.object(task, "_detect_formation_screen", return_value=(True, 0.01, (200, 500))), \
         patch.object(task, "_detect_queue_full", return_value=False), \
         patch.object(task, "_detect_out_of_mobility", side_effect=mobility) as detect_oom, \
         patch.object(task, "_click_set_out") as click_set_out, \
         patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)) as ensure, \
         patch("monster_task.time.sleep"):
        assert task._handle_attack_and_march() == MonsterResult.OUT_OF_MOBILITY
    click_set_out.assert_not_called()
    assert "{ESC}" in task.adapter.keys
    ensure.assert_called_once()
    assert detect_oom.call_count == (1 if oom_at == "early" else 2)


def test_attack_mobility_gate_fails_closed_when_counter_unreadable():
    task = MonsterTask(MockAdapter(), MonsterConfig())
    task._last_arrow_info = (200, 250, 20)
    with patch.object(task, "_detect_monster_attack_button", return_value=(True, 0.01, (200, 438))), \
         patch.object(task, "_detect_formation_screen", return_value=(True, 0.01, (200, 500))), \
         patch.object(task, "_detect_queue_full", return_value=False), \
         patch.object(task, "_detect_out_of_mobility", return_value=(False, "not_detected")) as detect_oom, \
         patch.object(task, "_click_set_out") as click_set_out, \
         patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)) as ensure, \
         patch("monster_task.time.sleep"):
        assert task._handle_attack_and_march() == MonsterResult.TRANSITION_FAILED
    click_set_out.assert_not_called()
    assert "{ESC}" in task.adapter.keys
    ensure.assert_called_once()
    assert detect_oom.call_count == 3  # Step 5b gets two fresh captures, then fails closed


def test_red_mobility_counter_uses_red_channel():
    task = MonsterTask(MockAdapter(), MonsterConfig())
    task.wheel_templates = []
    task.wheel_template = None
    screenshot = np.zeros((822, 400, 3), np.uint8)
    # The fallback header ROI is near x=245..340, y=70..126 on this screen.
    screenshot[80:86, 260:300, 2] = 220
    assert cv2.cvtColor(screenshot[70:126, 245:340], cv2.COLOR_BGR2GRAY).max() < 80
    class RedReader:
        def readtext(self, image, **kwargs):
            return ["10/9"] if image.max() > 150 else []
    task._mobility_ocr_reader = RedReader()
    assert task._detect_out_of_mobility(screenshot) == (True, "mobility_under_10")


@pytest.mark.parametrize("result", [(True, "mobility_under_10"), (False, "not_detected")])
def test_step5b_mobility_gate_blocks_formation_edits(result):
    task = MonsterTask(MockAdapter(), MonsterConfig(fleet_count=2, use_preset=True, override_preset=True))
    task._last_arrow_info = (200, 250, 20)
    with patch.object(task, "_detect_monster_attack_button", return_value=(True, 0.01, (200, 438))), \
         patch.object(task, "_detect_formation_screen", return_value=(True, 0.01, (200, 500))), \
         patch.object(task, "_detect_queue_full", return_value=False), \
         patch.object(task, "_detect_out_of_mobility", return_value=result), \
         patch("monster_task.apply_formation_ratio") as ratio, \
         patch("monster_task.save_formation_preset") as save, \
         patch("monster_task.select_formation_preset") as select, \
         patch.object(task, "_click_set_out") as set_out, \
         patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
         patch("monster_task.time.sleep"):
        expected = MonsterResult.OUT_OF_MOBILITY if result[0] else MonsterResult.TRANSITION_FAILED
        assert task._handle_attack_and_march() == expected
    ratio.assert_not_called()
    save.assert_not_called()
    select.assert_not_called()
    set_out.assert_not_called()


def test_march_timeout_default_is_600_seconds():
    assert MonsterConfig().march_timeout == 600.0


def test_loop_ensures_world_map_before_fleet_gate():
    task = MonsterTask(MockAdapter(), MonsterConfig(max_dispatches=1, fleet_count=2))
    with patch.object(task, "_ensure_world_map", return_value=(False, MonsterGameState.MAIN_CITY)) as ensure, \
         patch.object(task, "run_dispatch") as dispatch:
        result = task.run_loop()
    ensure.assert_called_once()
    dispatch.assert_not_called()
    assert result.terminal_reason == MonsterResult.MAIN_CITY_UNREACHABLE
    assert task._in_run_loop is False


def test_run_loop_sets_level_once_across_dispatches_but_standalone_sets_it():
    adapter = MockAdapter()
    task = MonsterTask(adapter, MonsterConfig(configured_level=8, max_dispatches=3))
    task.fleet_tracker = MagicMock(spec=FleetTracker)
    task.fleet_tracker.wait_for_all_fleets_return.return_value = (True, 0)
    attack_results = [MonsterResult.SUCCESS, MonsterResult.OUT_OF_MOBILITY]
    with patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
         patch.object(task, "_open_resource_search", return_value=(True, MonsterGameState.MONSTER_SEARCH_BASE)), \
         patch.object(task, "_verify_monster_search_base", return_value=(True, 0.01)), \
         patch.object(task, "_set_level", return_value=True) as set_level, \
         patch.object(task, "_verify_exact_search_level", return_value=True), \
         patch.object(task, "_scan_level", return_value=(MonsterGameState.MONSTER_SEARCH_FOUND, 0.01)), \
         patch.object(task, "_handle_attack_and_march", side_effect=attack_results), \
         patch("time.sleep"):
        result = task.run_loop()
    assert result.total_dispatches == 1
    assert result.terminal_reason == MonsterResult.OUT_OF_MOBILITY
    assert set_level.call_count == 1

    standalone = MonsterTask(adapter, MonsterConfig(configured_level=8))
    with patch.object(standalone, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
         patch.object(standalone, "_open_resource_search", return_value=(True, MonsterGameState.MONSTER_SEARCH_BASE)), \
         patch.object(standalone, "_verify_monster_search_base", return_value=(True, 0.01)), \
         patch.object(standalone, "_set_level", return_value=True) as standalone_set, \
         patch.object(standalone, "_verify_exact_search_level", return_value=True), \
         patch.object(standalone, "_scan_level", return_value=(MonsterGameState.MONSTER_SEARCH_FOUND, 0.01)), \
         patch.object(standalone, "_handle_attack_and_march", return_value=MonsterResult.SUCCESS):
        assert standalone.run() == MonsterResult.SUCCESS
    standalone_set.assert_called_once_with(8)


def test_initial_entity_click_uses_28_offset_and_fast_waits():
    task = MonsterTask(MockAdapter(), MonsterConfig())
    task._last_arrow_info = (200, 250, 20)
    sleeps = []
    with patch.object(task, "_detect_monster_attack_button", return_value=(True, 0.01, (200, 438))), \
         patch.object(task, "_calculate_monster_entity_point", wraps=task._calculate_monster_entity_point) as point, \
         patch.object(task, "_detect_queue_full", return_value=True), \
         patch.object(task, "_handle_queue_full", return_value=MonsterResult.QUEUE_FULL), \
         patch("monster_task.time.sleep", side_effect=sleeps.append):
        assert task._handle_attack_and_march() == MonsterResult.QUEUE_FULL
    assert point.call_args.kwargs["offset_multiplier"] == 2.8
    assert task.adapter.clicks[:2] == [(200, 306), (200, 306)]
    assert sleeps[:2] == [0.4, 0.6]


def test_attack_landmark_miss_escapes_and_run_retries_same_level():
    adapter = MockAdapter()
    task = MonsterTask(adapter, MonsterConfig(configured_level=8))
    task._last_arrow_info = (200, 250, 20)
    with patch.object(task, "_detect_monster_attack_button", return_value=(False, 1.0, (0, 0))), \
         patch.object(task, "_detect_cyan_arrow_location", return_value=(False, 1.0, 0, 0, 0)), \
         patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)) as ensure, \
         patch("monster_task.time.sleep"):
        assert task._handle_attack_and_march() == MonsterResult.TRANSITION_FAILED
    assert "{ESC}" in adapter.keys
    ensure.assert_called_once()

    task = MonsterTask(adapter, MonsterConfig(configured_level=8))
    attack = MagicMock(side_effect=[MonsterResult.TRANSITION_FAILED, MonsterResult.SUCCESS])
    with patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)), \
         patch.object(task, "_open_resource_search", return_value=(True, MonsterGameState.MONSTER_SEARCH_BASE)), \
         patch.object(task, "_verify_monster_search_base", return_value=(True, 0.01)), \
         patch.object(task, "_set_level", return_value=True), \
         patch.object(task, "_verify_exact_search_level", return_value=True), \
         patch.object(task, "_scan_level", return_value=(MonsterGameState.MONSTER_SEARCH_FOUND, 0.01)), \
         patch.object(task, "_handle_attack_and_march", attack), \
         patch("monster_task.time.sleep"):
        assert task.run() == MonsterResult.SUCCESS
    assert attack.call_count == 2
    assert task.current_level == task.configured_level == 8
    assert task.search_level == task.configured_level == 8


def test_ensure_world_map_unknown_tries_esc_before_recovery():
    task = MonsterTask(MockAdapter(), MonsterConfig())
    recovery = MagicMock()
    recovery.handle_exit_game_modal.return_value = False
    recovery.handle_alliance_guide.return_value = False
    screens = [object(), object(), object()]
    with patch("monster_task.EntryRecovery", return_value=recovery), \
         patch.object(task, "_capture_screenshot", side_effect=screens), \
         patch.object(task, "_detect_state", side_effect=[(MonsterGameState.UNKNOWN, 1.0),
                                                           (MonsterGameState.WORLD_MAP_READY, 0.01)]), \
         patch.object(task, "_press_esc") as esc, patch("monster_task.time.sleep"):
        assert task._ensure_world_map() == (True, MonsterGameState.WORLD_MAP_READY)
    esc.assert_called_once()
    recovery.dismiss_all_popups.assert_not_called()


def test_ensure_world_map_unknown_falls_back_to_popup_dismissal():
    task = MonsterTask(MockAdapter(), MonsterConfig())
    recovery = MagicMock()
    recovery.handle_exit_game_modal.return_value = False
    recovery.handle_alliance_guide.return_value = False
    screens = [object(), object(), object(), object()]
    with patch("monster_task.EntryRecovery", return_value=recovery), \
         patch.object(task, "_capture_screenshot", side_effect=screens), \
         patch.object(task, "_detect_state", side_effect=[(MonsterGameState.UNKNOWN, 1.0),
                                                           (MonsterGameState.UNKNOWN, 1.0),
                                                           (MonsterGameState.WORLD_MAP_READY, 0.01)]), \
         patch.object(task, "_press_esc"), patch("monster_task.time.sleep"):
        assert task._ensure_world_map() == (True, MonsterGameState.WORLD_MAP_READY)
    recovery.dismiss_all_popups.assert_called_once_with(max_attempts=4, try_esc_on_unknown=True)
    recovery.find_close_x_button.assert_not_called()


def test_run_loop_recovers_after_two_unknown_fleet_observations():
    task = MonsterTask(MockAdapter(), MonsterConfig(max_dispatches=1, fleet_count=2, march_timeout=10))
    task.fleet_tracker = MagicMock(spec=FleetTracker)
    task.fleet_tracker.count_active_fleets.return_value = 0
    with patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)) as ensure, \
         patch.object(task, "_capture_screenshot", return_value=np.zeros((652, 400, 3), dtype=np.uint8)), \
         patch.object(task, "_detect_state", side_effect=[(MonsterGameState.WORLD_MAP_READY, 0.01),  # start count
                                                           (MonsterGameState.WORLD_MAP_READY, 0.01),  # start count
                                                           (MonsterGameState.UNKNOWN, 1.0),
                                                           (MonsterGameState.UNKNOWN, 1.0),
                                                           (MonsterGameState.WORLD_MAP_READY, 0.01),
                                                           (MonsterGameState.WORLD_MAP_READY, 0.01)]), \
         patch.object(task, "run_dispatch", return_value=MonsterResult.SUCCESS), \
         patch("monster_task.time.sleep"):
        result = task.run_loop()
    assert ensure.call_count == 2  # initial entry and recovery after two UNKNOWN observations
    assert result.terminal_reason == MonsterResult.SUCCESS
