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
import numpy as np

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

    with patch.object(task, "run_dispatch", return_value=MonsterResult.SUCCESS) as mock_disp, \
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
    return ok


def test_loop_out_of_mobility_stops():
    """2. Halts immediately on OUT_OF_MOBILITY."""
    print("Test 2: Loop halts immediately on OUT_OF_MOBILITY")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8, max_dispatches=5)
    task = MonsterTask(adapter, config)

    dispatch_sequence = [MonsterResult.SUCCESS, MonsterResult.OUT_OF_MOBILITY]
    with patch.object(task, "run_dispatch", side_effect=dispatch_sequence) as mock_disp, \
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
    return ok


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

    with patch.object(task, "run_dispatch", side_effect=dispatch_sequence) as mock_disp, \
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
    return ok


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

    with patch.object(task, "run_dispatch", side_effect=dispatch_sequence) as mock_disp, \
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
    return ok


def test_loop_ratio_sequence_with_fleet_count_3():
    """5. Verifies current_fleet_index advances 1 -> 2 -> 3 across dispatches."""
    print("Test 5: Loop advances current_fleet_index 1 -> 2 -> 3")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8, max_dispatches=3, fleet_count=3)
    task = MonsterTask(adapter, config)

    observed_indices = []

    def mock_dispatch():
        observed_indices.append(task.current_fleet_index)
        return MonsterResult.SUCCESS

    with patch.object(task, "run_dispatch", side_effect=mock_dispatch), \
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
    return ok


def test_loop_terminal_error_aborts():
    """6. Aborts immediately on unrecoverable errors (e.g. MONSTER_NOT_FOUND)."""
    print("Test 6: Loop aborts on unrecoverable errors")
    print("-" * 60)
    adapter = MockAdapter()
    config = MonsterConfig(configured_level=8, max_dispatches=5)
    task = MonsterTask(adapter, config)

    with patch.object(task, "run_dispatch", return_value=MonsterResult.MONSTER_NOT_FOUND), \
         patch("time.sleep"):
        res = task.run_loop()

        ok_total = (res.total_dispatches == 0)
        ok_term = (res.terminal_reason == MonsterResult.MONSTER_NOT_FOUND)

    print(f"  total_dispatches: {res.total_dispatches} (expected 0)")
    print(f"  terminal_reason:  {res.terminal_reason} (expected MONSTER_NOT_FOUND)")

    ok = ok_total and ok_term
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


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

    with patch.object(task, "run_dispatch", return_value=MonsterResult.QUEUE_FULL), \
         patch("time.sleep"):
        res = task.run_loop()

        ok_total = (res.total_dispatches == 0)
        ok_term = (res.terminal_reason == MonsterResult.QUEUE_FULL)

    print(f"  total_dispatches: {res.total_dispatches} (expected 0)")
    print(f"  terminal_reason:  {res.terminal_reason} (expected QUEUE_FULL)")

    ok = ok_total and ok_term
    print(f"  Status: {'PASS' if ok else 'FAIL'}")
    return ok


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
    ]

    results = []
    for name, fn in tests:
        try:
            passed = fn()
            results.append((name, passed))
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

