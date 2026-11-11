from unittest.mock import MagicMock, patch

from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from monster_task import MonsterConfig, MonsterLoopResult, MonsterResult, MonsterTask


def test_run_loop_config_zero_is_unlimited_until_out_of_mobility():
    task = MonsterTask(MagicMock(), MonsterConfig(configured_level=8, max_dispatches=0, fleet_count=None))
    task.run_dispatch = MagicMock(
        side_effect=[MonsterResult.SUCCESS, MonsterResult.SUCCESS, MonsterResult.OUT_OF_MOBILITY]
    )
    task._ensure_world_map = MagicMock(return_value=(True, "WORLD_MAP_READY"))
    task.fleet_tracker = MagicMock()

    with patch("monster_task.time.sleep"):
        result = task.run_loop(max_dispatches=None)

    assert task.run_dispatch.call_count == 3
    assert result.total_dispatches == 2
    assert result.terminal_reason == MonsterResult.OUT_OF_MOBILITY


def test_unified_adapter_zero_limit_does_not_report_immediate_zero_dispatches():
    device = MagicMock()
    adapter = UnifiedTaskAdapter("monster_task", device)
    task = MagicMock()
    task.run_loop.return_value = MonsterLoopResult(
        total_dispatches=2,
        terminal_reason=MonsterResult.OUT_OF_MOBILITY,
    )
    task.configured_level = 8
    task.search_level = 8
    task.found_level = 8
    task.attacked_level = 8

    with patch("monster_task.MonsterTask", return_value=task) as monster_cls:
        result = adapter.execute(
            {"configured_level": 8, "fleet_count": 2, "max_dispatches": 0}
        )

    config = monster_cls.call_args.args[1]
    assert config.configured_level == 8
    assert config.fleet_count == 2
    assert config.max_dispatches == 0
    task.run_loop.assert_called_once_with(max_dispatches=None)
    assert result.success is True
    assert result.telemetry["dispatched_fleets"] == 2

