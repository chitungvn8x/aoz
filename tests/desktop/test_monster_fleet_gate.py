"""
Monster run_loop: fleet_count caps ALL marches on the World Map (monster +
other tasks such as gather), counted as visible bars + "X Nhiều hơn".

- No fleet is dispatched before the on-map count is known.
- At start, on_map >= fleet_count -> end at once (QUEUE_FULL), no click.
- Otherwise send only fleet_count - on_map fleets (troops split evenly over
  those free fleets); before each further dispatch wait (march_timeout) until
  the total drops below fleet_count.

Regression for the 2026-12-17 farm run: gather fleets held the queues and the
monster task kept trying to dispatch, then stood still until TIMEOUT.
"""

from itertools import chain, repeat
from unittest.mock import MagicMock, patch

import numpy as np

from monster_task import MonsterConfig, MonsterGameState, MonsterResult, MonsterTask


class _Dev:
    def capture_game_area(self):
        return np.zeros((822, 400, 3), dtype=np.uint8)

    def click(self, x, y):
        pass

    def send_key(self, key):
        pass


def _task(fleet_count=2, max_dispatches=None, march_timeout=600.0):
    cfg = MonsterConfig(configured_level=8, fleet_count=fleet_count,
                        max_dispatches=max_dispatches, march_timeout=march_timeout)
    task = MonsterTask(_Dev(), cfg)
    task._ensure_world_map = MagicMock(return_value=(True, MonsterGameState.WORLD_MAP_READY))
    task._detect_state = MagicMock(return_value=(MonsterGameState.WORLD_MAP_READY, 0.0))
    task._press_esc = MagicMock()
    return task


def _run(task):
    with patch("monster_task.time.sleep"):
        return task.run_loop(max_dispatches=None)


def test_marches_on_map_equal_fleet_count_ends_without_any_action():
    task = _task(fleet_count=3)
    tracker = MagicMock()
    tracker.count_active_fleets.return_value = 3  # 2 bars + "1 Nhiều hơn", all gather
    task.fleet_tracker = tracker
    task.run_dispatch = MagicMock()

    res = _run(task)

    assert res.terminal_reason == MonsterResult.QUEUE_FULL
    assert res.total_dispatches == 0
    assert res.start_active_fleets == 3
    task.run_dispatch.assert_not_called()
    tracker.wait_for_fleet_return.assert_not_called()


def test_marches_on_map_above_fleet_count_ends_without_any_action():
    task = _task(fleet_count=2)
    tracker = MagicMock()
    tracker.count_active_fleets.return_value = 3
    task.fleet_tracker = tracker
    task.run_dispatch = MagicMock()

    res = _run(task)

    assert res.terminal_reason == MonsterResult.QUEUE_FULL
    task.run_dispatch.assert_not_called()


def test_sends_only_free_fleets_with_even_split_then_waits_on_total():
    # fleet_count=3, 1 gather march on the map -> 2 free fleets: 50% then 100%.
    task = _task(fleet_count=3)
    tracker = MagicMock()
    # start x2 (1), gate#1 x2 (1), gate#2 x2 (2), gate#3 (3 -> full, wait)
    tracker.count_active_fleets.side_effect = chain([1, 1, 1, 1, 2, 2], repeat(3))
    clock = [0.0]

    def _wait(adapter, initial_count, timeout, **kwargs):
        clock[0] += timeout
        return False, 3

    tracker.wait_for_fleet_return.side_effect = _wait
    task.fleet_tracker = tracker
    task._fleet_wait_extension = MagicMock(side_effect=[60.0, 0.0])
    free_at_dispatch = []

    def _dispatch():
        free_at_dispatch.append(task.current_remaining_fleets)
        return MonsterResult.SUCCESS

    task.run_dispatch = MagicMock(side_effect=_dispatch)

    with patch("monster_task.time.monotonic", lambda: clock[0]):
        res = _run(task)

    assert free_at_dispatch == [2, 1]
    assert res.total_dispatches == 2
    assert res.start_active_fleets == 1
    # Total on map reached fleet_count -> waits for any march to return.
    assert tracker.wait_for_fleet_return.call_args.kwargs["initial_count"] == 3
    # march_timeout ran out with our fleets still out -> extended once.
    assert tracker.wait_for_fleet_return.call_count == 2
    assert res.terminal_reason == MonsterResult.TIMEOUT


def test_no_dispatch_before_on_map_count_is_known():
    # Never at WORLD_MAP_READY -> count unknown -> must not dispatch.
    task = _task(fleet_count=2, march_timeout=0.001)
    task._detect_state = MagicMock(return_value=(MonsterGameState.UNKNOWN, 0.0))
    tracker = MagicMock()
    task.fleet_tracker = tracker
    task.run_dispatch = MagicMock()

    res = _run(task)

    task.run_dispatch.assert_not_called()
    tracker.count_active_fleets.assert_not_called()
    assert res.total_dispatches == 0
    assert res.terminal_reason == MonsterResult.TIMEOUT


def test_queue_full_popup_on_first_dispatch_ends_immediately():
    # Safety net: fleet_count above the account's real queue count.
    task = _task(fleet_count=4)
    tracker = MagicMock()
    tracker.count_active_fleets.return_value = 3
    task.fleet_tracker = tracker
    task.run_dispatch = MagicMock(return_value=MonsterResult.QUEUE_FULL)

    res = _run(task)

    assert task.run_dispatch.call_count == 1
    assert res.terminal_reason == MonsterResult.QUEUE_FULL
    assert res.total_dispatches == 0
    assert res.start_active_fleets == 3
    tracker.wait_for_fleet_return.assert_not_called()


def test_adapter_reports_start_occupancy_without_extra_parameter():
    from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
    from monster_task import MonsterLoopResult

    adapter = UnifiedTaskAdapter("monster_task", _Dev())
    mock_task = MagicMock()
    mock_task.run_loop.return_value = MonsterLoopResult(
        total_dispatches=0, terminal_reason=MonsterResult.QUEUE_FULL, start_active_fleets=3)
    with patch("monster_task.MonsterTask", return_value=mock_task) as cls:
        res = adapter._run_monster_task({"configured_level": 8, "fleet_count": 3,
                                         "max_dispatches": 0,
                                         "_max_dispatches_explicit": True})
    cfg = cls.call_args[0][1]
    assert cfg.fleet_count == 3
    assert not hasattr(cfg, "march_queue_slots")
    assert res.success is True
    assert res.telemetry["start_active_fleets"] == 3
    assert "marches_on_map_at_start=3" in res.summary


# --- Vietnamese "queue full" popup ("Tất cả đạo quân xuất chinh đã đạt giới hạn.") ---
# The legacy frame_queue_full template is the English client's text, so on the
# VN client the popup was never recognised and the task re-searched/re-clicked
# Attack as a "misclick" (Note10+ live run 2026-12-18).

def _popup_frame(height, y, scale=1.0):
    import cv2
    task = _task()
    tmpl = task.queue_full_vn_template
    assert tmpl is not None, "patterns/Monster/queue_full_popup_vn.png missing"
    if scale != 1.0:
        tmpl = cv2.resize(tmpl, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    sc = np.full((height, 400, 3), 30, dtype=np.uint8)
    th, tw = tmpl.shape[:2]
    x = (400 - tw) // 2
    sc[y:y + th, x:x + tw] = tmpl
    return task, sc


def test_vn_queue_full_popup_detected_on_note10_layout():
    task, sc = _popup_frame(822, 359)
    assert task._detect_queue_full(sc) is True


def test_vn_queue_full_popup_detected_on_taller_screen_and_open_animation():
    task, sc = _popup_frame(844, 380)
    assert task._detect_queue_full(sc) is True
    task, sc = _popup_frame(822, 365, scale=0.93)
    assert task._detect_queue_full(sc) is True


def test_vn_queue_full_popup_not_detected_without_popup():
    task = _task()
    assert task._detect_queue_full(np.full((822, 400, 3), 30, dtype=np.uint8)) is False
    rng = np.random.default_rng(0)
    assert task._detect_queue_full(rng.integers(0, 255, (822, 400, 3), dtype=np.uint8)) is False
