"""Offline checks for the adapter's Monster -> Gather fleet return barrier."""

import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from monster_task import MonsterResult


@pytest.fixture
def handoff():
    registry = MagicMock()
    registry.normalize_key.return_value = "monster_task"
    with (
        patch("monster_task.MonsterTask") as monster_cls,
        patch("fleet_tracker.FleetTracker") as tracker_cls,
        patch("entry_recovery.EntryRecovery"),
    ):
        adapter = UnifiedTaskAdapter("monster_task", MagicMock(), registry=registry)
        adapter._start_time = time.time()
        monster = monster_cls.return_value
        monster.run.return_value = MonsterResult.SUCCESS
        monster.run_loop.return_value = SimpleNamespace(
            terminal_reason=MonsterResult.SUCCESS, total_dispatches=1
        )
        tracker = tracker_cls.return_value
        tracker.wait_for_all_fleets_return.return_value = (True, 0)
        yield adapter, monster, tracker


def test_monster_handoff_barrier_success(handoff):
    adapter, monster, tracker = handoff

    result = adapter._run_monster_task({"march_timeout": 42, "poll_interval": 0.25})

    monster.run_loop.assert_called_once_with(max_dispatches=None)
    assert result.success is True
    assert result.status == "COMPLETED"
    assert result.result_type == "SUCCESS"
    assert result.telemetry["dispatched_fleets"] == 1
    tracker.wait_for_all_fleets_return.assert_called_once()
    args, kwargs = tracker.wait_for_all_fleets_return.call_args
    assert args == (adapter.device_adapter,)
    assert kwargs["timeout"] == 42.0
    assert kwargs["poll_interval"] == 0.25
    assert kwargs["cancel_check"]() is False


def test_monster_handoff_barrier_zero_dispatches_skips_wait(handoff):
    adapter, monster, tracker = handoff
    monster.run.return_value = MonsterResult.OUT_OF_MOBILITY

    result = adapter._run_monster_task(
        {"continuous_mode": False, "fleet_count": 1, "max_dispatches": 1}
    )

    monster.run.assert_called_once_with()
    monster.run_loop.assert_not_called()
    tracker.wait_for_all_fleets_return.assert_not_called()
    assert result.success is True
    assert result.result_type == "OUT_OF_MOBILITY"
    assert result.telemetry["dispatched_fleets"] == 0


def test_monster_handoff_barrier_timeout_fail_closed(handoff):
    adapter, _, tracker = handoff
    tracker.wait_for_all_fleets_return.return_value = (False, 1)

    result = adapter._run_monster_task({})

    tracker.wait_for_all_fleets_return.assert_called_once()
    kwargs = tracker.wait_for_all_fleets_return.call_args.kwargs
    assert kwargs["timeout"] == 300.0
    assert kwargs["poll_interval"] == 5.0
    assert result.success is False
    assert result.status == "FAILED"
    assert result.result_type == "TIMEOUT"
    assert result.telemetry["dispatched_fleets"] == 0
    assert result.telemetry["march_dispatched"] is False


def test_monster_handoff_barrier_cancellation_cooperative(handoff):
    adapter, _, tracker = handoff

    def cooperative_wait(device, *, timeout, poll_interval, cancel_check):
        assert cancel_check() is False
        adapter._stop_event.set()
        assert cancel_check() is True
        adapter._stop_event.clear()
        adapter._cancel_event.set()
        assert cancel_check() is True
        adapter._cancel_event.clear()
        adapter._stop_event.set()
        return False, 1

    tracker.wait_for_all_fleets_return.side_effect = cooperative_wait

    result = adapter._run_monster_task({})

    tracker.wait_for_all_fleets_return.assert_called_once()
    assert adapter._stop_event.is_set()
    assert result.success is False
    assert result.status == "FAILED"
    assert result.result_type == "TIMEOUT"
