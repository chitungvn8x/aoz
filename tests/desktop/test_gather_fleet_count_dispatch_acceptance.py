"""
Test Suite for Gather Fleet Count Dispatch Loop Acceptance Criteria.

Verifies:
1. fleet_count=3, 0 active fleets -> max 3 dispatches.
2. fleet_count=3, 1 active fleet -> max 2 additional dispatches.
3. fleet_count=2, 0 active fleets -> max 2 dispatches.
4. fleet_count=3, 3 active fleets -> 0 dispatches (QUEUE_FULL).
5. Legacy max_dispatches=2 in storage/config does NOT throttle fleet_count=3 to 2 dispatches.
6. Handoff to dynamic scheduler when dispatches complete.
7. Troop division ratios for 3 fleets: 33% -> 50% remaining -> 100% remaining.
8. Proper termination on NO_TROOPS_AVAILABLE, RESOURCE_NOT_FOUND, and QUEUE_FULL.
"""
import time
from unittest.mock import MagicMock, patch
import numpy as np
import pytest

from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from gather_task import GatherTask, GatherConfig, GameState, GatherResult, calculate_fleet_ratio


class MockAdapter:
    def __init__(self):
        self.clicks = []
        self._target = self

    def click(self, x, y):
        self.clicks.append((x, y))

    def capture_game_area(self):
        return np.zeros((652, 400, 3), dtype=np.uint8)


def test_acceptance_fleet_count_3_zero_active_fleets():
    """fleet_count=3, 0 xe đang đi -> tối đa 3 lượt xuất."""
    adapter = UnifiedTaskAdapter("gather_task", MockAdapter())

    with patch("gather_task.GatherTask") as MockGather, \
         patch("fleet_tracker.FleetTracker") as MockTracker:
        MockTracker.return_value.count_active_fleets.return_value = 0
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.last_travel_time_seconds = 60
        mock_instance.run.return_value = GatherResult.TEST_LIMIT_REACHED
        mock_instance.dispatched_fleets = [
            {"fleet_index": 1, "travel_time": 60, "dispatch_timestamp": time.time()},
            {"fleet_index": 2, "travel_time": 60, "dispatch_timestamp": time.time()},
            {"fleet_index": 3, "travel_time": 60, "dispatch_timestamp": time.time()},
        ]
        MockGather.return_value = mock_instance

        # Even if legacy max_dispatches=2 is present in config
        cfg = {"resource_type": "oil", "max_level": 1, "fleet_count": 3, "max_dispatches": 2, "estimated_gather_time": "01:00:00"}
        res = adapter.execute(cfg)

        assert res.success is True
        g_cfg: GatherConfig = MockGather.call_args[0][1]
        assert g_cfg.fleet_count == 3
        assert g_cfg.max_dispatches == 3  # MUST be 3, NOT throttled to 2


def test_acceptance_fleet_count_3_one_active_fleet():
    """fleet_count=3, 1 xe đang đi -> tối đa 2 lượt xuất thêm."""
    adapter = UnifiedTaskAdapter("gather_task", MockAdapter())

    with patch("gather_task.GatherTask") as MockGather, \
         patch("fleet_tracker.FleetTracker") as MockTracker:
        MockTracker.return_value.count_active_fleets.return_value = 1
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.last_travel_time_seconds = 60
        mock_instance.run.return_value = GatherResult.TEST_LIMIT_REACHED
        mock_instance.dispatched_fleets = [
            {"fleet_index": 1, "travel_time": 60, "dispatch_timestamp": time.time()},
            {"fleet_index": 2, "travel_time": 60, "dispatch_timestamp": time.time()},
        ]
        MockGather.return_value = mock_instance

        cfg = {"resource_type": "oil", "max_level": 1, "fleet_count": 3, "max_dispatches": 2, "estimated_gather_time": "01:00:00"}
        res = adapter.execute(cfg)

        assert res.success is True
        g_cfg: GatherConfig = MockGather.call_args[0][1]
        assert g_cfg.fleet_count == 3
        assert g_cfg.max_dispatches == 2  # 3 - 1 = 2 additional slots


def test_acceptance_fleet_count_2_zero_active_fleets():
    """fleet_count=2, 0 xe đang đi -> tối đa 2 lượt xuất."""
    adapter = UnifiedTaskAdapter("gather_task", MockAdapter())

    with patch("gather_task.GatherTask") as MockGather, \
         patch("fleet_tracker.FleetTracker") as MockTracker:
        MockTracker.return_value.count_active_fleets.return_value = 0
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.last_travel_time_seconds = 60
        mock_instance.run.return_value = GatherResult.TEST_LIMIT_REACHED
        MockGather.return_value = mock_instance

        cfg = {"resource_type": "food", "max_level": 5, "fleet_count": 2, "estimated_gather_time": "01:00:00"}
        res = adapter.execute(cfg)

        assert res.success is True
        g_cfg: GatherConfig = MockGather.call_args[0][1]
        assert g_cfg.fleet_count == 2
        assert g_cfg.max_dispatches == 2


def test_acceptance_all_fleets_active_no_additional_dispatches():
    """Có 3 xe đang đi (fleet_count=3) -> không xuất thêm, chuyển ngay dynamic wake."""
    adapter = UnifiedTaskAdapter("gather_task", MockAdapter())

    with patch("gather_task.GatherTask") as MockGather, \
         patch("fleet_tracker.FleetTracker") as MockTracker:
        MockGather.return_value._detect_state.return_value = GameState.WORLD_MAP_READY
        MockTracker.return_value.count_active_fleets.return_value = 3

        cfg = {"resource_type": "oil", "max_level": 1, "fleet_count": 3, "estimated_gather_time": "01:00:00"}
        res = adapter.execute(cfg)

        assert res.success is True
        assert res.result_type == "QUEUE_FULL"
        MockGather.return_value.run.assert_not_called()
        assert res.next_wake_at is not None
        assert res.next_wake_at > time.time()


def test_acceptance_legacy_max_dispatches_never_throttles_gather():
    """max_dispatches=2 cũ không được âm thầm giới hạn Gather còn 2 lượt khi fleet_count=3."""
    adapter = UnifiedTaskAdapter("gather_task", MockAdapter())

    with patch("gather_task.GatherTask") as MockGather, \
         patch("fleet_tracker.FleetTracker") as MockTracker:
        MockTracker.return_value.count_active_fleets.return_value = 0
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.last_travel_time_seconds = 45
        mock_instance.run.return_value = GatherResult.TEST_LIMIT_REACHED
        MockGather.return_value = mock_instance

        # Even with explicit max_dispatches: 2
        cfg = {"resource_type": "oil", "max_level": 1, "fleet_count": 3, "max_dispatches": 2, "estimated_gather_time": "01:00:00"}
        res = adapter.execute(cfg)

        g_cfg: GatherConfig = MockGather.call_args[0][1]
        assert g_cfg.max_dispatches == 3  # Ignored legacy 2, granted 3 slots!


def test_acceptance_troop_ratio_three_fleets():
    """Tỷ lệ chia quân 3 xe: 33% -> 50% còn lại -> 100% còn lại."""
    # Fleet 1 of 3: 33%
    assert calculate_fleet_ratio(3, 1) == 33
    # Fleet 2 of 3: 50%
    assert calculate_fleet_ratio(3, 2) == 50
    # Fleet 3 of 3: None (100% remaining troops)
    assert calculate_fleet_ratio(3, 3) is None


def test_acceptance_termination_conditions():
    """Kiểm tra chính xác điều kiện dừng khi hết quân, không có mỏ hoặc Queue Full."""
    for term_res in [GatherResult.NO_TROOPS_AVAILABLE, GatherResult.RESOURCE_NOT_FOUND, GatherResult.QUEUE_FULL]:
        adapter = UnifiedTaskAdapter("gather_task", MockAdapter())
        with patch("gather_task.GatherTask") as MockGather:
            mock_inst = MagicMock()
            mock_inst._detect_state.return_value = GameState.WORLD_MAP_READY
            mock_inst.last_travel_time_seconds = None
            mock_inst.run.return_value = term_res
            MockGather.return_value = mock_inst

            res = adapter.execute({"resource_type": "oil", "fleet_count": 3, "estimated_gather_time": "01:00:00"})
            assert res.result_type == term_res.value
            if term_res == GatherResult.QUEUE_FULL:
                assert res.success is True
            else:
                assert res.success is False
