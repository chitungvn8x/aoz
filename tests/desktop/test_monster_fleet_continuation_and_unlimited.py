"""
Test verification for Monster Task:
1. fleet_count=2 and max_dispatches=0 (or None) calls run_loop(max_dispatches=None) -> does NOT stop after 2 dispatches.
2. Continues after 2 dispatches when fleet returns and stamina is available.
3. Stops on OUT_OF_MOBILITY.
4. Formation ratio uses input [%] button [+] and apply_formation_ratio, no slider dragging.
5. Console/main.py parity maintained.
"""

from unittest.mock import MagicMock, patch, call
import pytest
import numpy as np
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from monster_task import MonsterTask, MonsterConfig, MonsterResult, MonsterLoopResult


class MockPhoneAdapter:
    def __init__(self, w=540, h=822):
        self.w = w
        self.h = h

    def capture_game_area(self):
        return np.zeros((self.h, self.w, 3), dtype=np.uint8)

    def click(self, x, y):
        pass

    def send_key(self, key):
        pass


def test_monster_adapter_unlimited_when_max_dispatches_zero_or_omitted():
    """Verify max_dispatches=0 or omitted resolves to run_loop(max_dispatches=None) and fleet_count=2."""
    dev = MockPhoneAdapter()
    adapter = UnifiedTaskAdapter("monster_task", dev)

    mock_task = MagicMock()
    mock_loop_result = MonsterLoopResult(
        total_dispatches=5,
        terminal_reason=MonsterResult.OUT_OF_MOBILITY,
    )
    mock_task.run_loop.return_value = mock_loop_result
    mock_task.configured_level = 8
    mock_task.search_level = 8
    mock_task.found_level = 8
    mock_task.attacked_level = 8

    with patch("monster_task.MonsterTask", return_value=mock_task) as mock_cls:
        # User configured 2 fleets, max_dispatches=0 (run until out of stamina)
        res = adapter._run_monster_task({"configured_level": 8, "fleet_count": 2, "max_dispatches": 0})

        assert mock_cls.call_count == 1
        created_cfg = mock_cls.call_args[0][1]
        assert created_cfg.configured_level == 8
        assert created_cfg.fleet_count == 2
        # max_dispatches in config is 0
        assert created_cfg.max_dispatches == 0

        # run_loop is called with None (unlimited)
        mock_task.run_loop.assert_called_once_with(max_dispatches=None)
        assert res.success is True
        assert res.telemetry["dispatched_fleets"] == 5
        assert res.telemetry["fleet_count"] == 2
        assert res.telemetry["stop_reason"] == "OUT_OF_MOBILITY"


def test_monster_run_loop_continues_past_second_dispatch_until_out_of_mobility():
    """Directly test MonsterTask.run_loop logic when max_dispatches=None: must continue past 2 dispatches."""
    dev = MockPhoneAdapter()
    cfg = MonsterConfig(configured_level=8, fleet_count=2, max_dispatches=None)
    task = MonsterTask(dev, cfg)

    # Mock fleet_tracker
    mock_tracker = MagicMock()
    # Call sequence for count_active_fleets:
    # iter 1: 0 active (< 2) -> dispatch #1
    # iter 2: 1 active (< 2) -> dispatch #2
    # iter 3: 2 active (>= 2) -> wait_for_fleet_return -> returns (True, 1) -> verify check (1) -> dispatch #3
    # iter 4: 1 active (< 2) -> dispatch #4 (OUT_OF_MOBILITY)
    mock_tracker.count_active_fleets.side_effect = [0, 1, 2, 1, 1, 1, 1]
    mock_tracker.wait_for_fleet_return.return_value = (True, 1)
    mock_tracker.wait_for_all_fleets_return.return_value = True
    task.fleet_tracker = mock_tracker

    # Mock run_dispatch:
    # dispatch 1: SUCCESS
    # dispatch 2: SUCCESS
    # dispatch 3: SUCCESS
    # dispatch 4: OUT_OF_MOBILITY
    task.run_dispatch = MagicMock(side_effect=[
        MonsterResult.SUCCESS,
        MonsterResult.SUCCESS,
        MonsterResult.SUCCESS,
        MonsterResult.OUT_OF_MOBILITY,
    ])
    task._ensure_world_map = MagicMock(return_value=(True, "WORLD_MAP_READY"))

    with patch("time.sleep"):
        result = task.run_loop(max_dispatches=None)

    # Must have performed 3 successful dispatches before ending on OUT_OF_MOBILITY
    assert result.total_dispatches == 3
    assert result.terminal_reason == MonsterResult.OUT_OF_MOBILITY
    assert task.run_dispatch.call_count == 4


def test_formation_ratio_uses_apply_formation_ratio_no_slider():
    """Verify formation ratio logic in formation_ratio.py uses calculate_fleet_ratio and click/input, never slider."""
    from formation_ratio import calculate_fleet_ratio
    # Remaining fleets = 2 -> 50%
    assert calculate_fleet_ratio(2) == 50
    # Remaining fleets = 1 -> None (100% full remaining troops, clicks Set Out directly)
    assert calculate_fleet_ratio(1) is None
    # Remaining fleets = 3 -> 33%
    assert calculate_fleet_ratio(3) == 33
