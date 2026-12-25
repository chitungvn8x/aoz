"""
Unit tests for UnifiedTaskAdapter (ADR-0005 bridging).
"""

from types import SimpleNamespace
from unittest.mock import MagicMock, patch
import pytest
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter, StandardTaskLifecycle, TaskExecutionResult


class MockDeviceAdapter:
    def capture_game_area(self):
        import numpy as np
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def click(self, x, y):
        pass


@pytest.fixture
def mock_adapter():
    return MockDeviceAdapter()


def test_adapter_initialization_modern_task(mock_adapter):
    adapter = UnifiedTaskAdapter("city_harvest_task", mock_adapter)
    assert adapter.canonical_key == "city_harvest_task"
    assert adapter.lifecycle_state == StandardTaskLifecycle.READY
    schema = adapter.config_schema()
    assert isinstance(schema, dict)


def test_adapter_initialization_legacy_task(mock_adapter):
    adapter = UnifiedTaskAdapter("gather_task", mock_adapter)
    assert adapter.canonical_key == "gather_task"
    assert adapter.lifecycle_state == StandardTaskLifecycle.READY
    schema = adapter.config_schema()
    assert "resource_type" in schema


def test_adapter_alias_normalization(mock_adapter):
    adapter = UnifiedTaskAdapter("GatherResources", mock_adapter)
    assert adapter.canonical_key == "gather_task"

    adapter2 = UnifiedTaskAdapter("TrainTroops", mock_adapter)
    assert adapter2.canonical_key == "army_task"


def test_adapter_cancel_and_stop(mock_adapter):
    adapter = UnifiedTaskAdapter("gather_task", mock_adapter)
    st = adapter.status()
    assert st["cancelled"] is False

    adapter.cancel()
    assert adapter.lifecycle_state == StandardTaskLifecycle.CANCELLED
    st2 = adapter.status()
    assert st2["cancelled"] is True


def test_adapter_gather_dynamic_wake_mock(mock_adapter):
    adapter = UnifiedTaskAdapter("gather_task", mock_adapter)

    with patch("gather_task.GatherTask") as MockGather, \
         patch("fleet_tracker.FleetTracker") as MockTracker:
        mock_instance = MagicMock()
        mock_instance.last_travel_time_seconds = 75  # 75s travel time
        mock_instance.dispatched_fleets = None
        from gather_task import GatherResult, GameState
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.run.return_value = GatherResult.QUEUE_FULL
        MockGather.return_value = mock_instance
        MockTracker.return_value.count_active_fleets.return_value = 0

        res = adapter.execute({"resource_type": "oil_field", "fleet_count": 3, "estimated_gather_time": "01:30:00"})

        assert res.success is True
        assert res.result_type == "QUEUE_FULL"
        assert res.next_wake_at is not None
        # Verify next_wake_at is in the future
        import time
        assert res.next_wake_at > time.time()
        assert adapter.last_result() == res


def test_monster_task_configuration_parity(mock_adapter):
    """Verify UnifiedTaskAdapter propagates full legacy configuration to MonsterConfig."""
    adapter = UnifiedTaskAdapter("monster_task", mock_adapter)

    with patch("monster_task.MonsterTask") as MockMonster:
        mock_instance = MagicMock()
        from monster_task import MonsterResult
        mock_instance.run.return_value = MonsterResult.SUCCESS
        MockMonster.return_value = mock_instance

        custom_cfg = {
            "configured_level": 7,
            "fleet_count": 2,
            "max_dispatches": 3,
            "march_timeout": 150.0,
            "poll_interval": 3.5,
            "use_preset": True,
            "override_preset": True,
            "screenshot_dir": "debug/custom_monsters",
        }
        res = adapter.execute(custom_cfg)

        assert res.success is True
        assert MockMonster.called
        # Check constructor arguments: (device_adapter, config)
        call_args = MockMonster.call_args[0]
        assert getattr(call_args[0], "_target", call_args[0]) is mock_adapter  # Exact-device binding intact
        m_cfg = call_args[1]
        assert m_cfg.configured_level == 7
        assert m_cfg.fleet_count == 2
        assert m_cfg.max_dispatches == 3
        assert m_cfg.march_timeout == 150.0
        assert m_cfg.poll_interval == 3.5
        assert m_cfg.use_preset is True
        assert m_cfg.override_preset is True
        assert m_cfg.screenshot_dir == "debug/custom_monsters"


def test_gather_task_configuration_parity(mock_adapter):
    """Verify UnifiedTaskAdapter propagates full configuration to GatherConfig."""
    adapter = UnifiedTaskAdapter("gather_task", mock_adapter)

    with patch("gather_task.GatherTask") as MockGather, \
         patch("fleet_tracker.FleetTracker") as MockTracker:
        mock_instance = MagicMock()
        mock_instance.last_travel_time_seconds = None
        mock_instance.dispatched_fleets = None
        from gather_task import GatherResult, GameState
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.run.return_value = GatherResult.QUEUE_FULL
        MockGather.return_value = mock_instance
        MockTracker.return_value.count_active_fleets.return_value = 0

        custom_cfg = {
            "resource_type": "steel_mill",
            "max_scan_passes": 4,
            "min_level": 2,
            "max_level": 5,
            "fleet_count": 4,
            "max_dispatches": 2,
            "poll_interval": 1.0,
            "transition_timeout": 15.0,
            "screenshot_dir": "debug/custom_gather",
            "use_preset": False,
            "override_preset": False,
        }
        res = adapter.execute(custom_cfg)

        assert res.success is True
        call_args = MockGather.call_args[0]
        assert getattr(call_args[0], "_target", call_args[0]) is mock_adapter  # Exact-device binding intact
        g_cfg = call_args[1]
        assert g_cfg.resource_type == "steel_mill"
        assert g_cfg.max_scan_passes == 4
        assert g_cfg.min_level == 2
        assert g_cfg.max_level == 5
        assert g_cfg.fleet_count == 4
        assert g_cfg.max_dispatches == 4
        assert g_cfg.poll_interval == 1.0
        assert g_cfg.transition_timeout == 15.0
        assert g_cfg.screenshot_dir == "debug/custom_gather"
        assert g_cfg.use_preset is False
        assert g_cfg.override_preset is False


def test_exact_device_binding_intact(mock_adapter):
    """Verify device_adapter instance wraps the raw adapter without dropping connection."""
    for key in ["monster_task", "gather_task", "read_email_task", "quest_task"]:
        adapter = UnifiedTaskAdapter(key, mock_adapter)
        assert getattr(adapter.device_adapter, "_target", adapter.device_adapter) is mock_adapter

def test_read_email_execute_with_real_task_handles_last_result_attribute(mock_adapter):
    from read_email_task import ReadEmailResult, ReadEmailTask

    adapter = UnifiedTaskAdapter("read_email_task", mock_adapter)
    with patch.object(ReadEmailTask, "_load_frames", lambda self: None), patch.object(
        ReadEmailTask, "run", lambda self: ReadEmailResult.NO_UNREAD_MAIL
    ):
        result = adapter.execute({})

    assert result.success is True
    assert result.status == "COMPLETED"
    assert result.result_type == ReadEmailResult.NO_UNREAD_MAIL.value
    assert result.telemetry == {"outcome_class": "EXPECTED_NO_ACTION"}


def test_read_email_execute_accepts_congratulations_reward(mock_adapter):
    from read_email_task import ReadEmailResult

    adapter = UnifiedTaskAdapter("read_email_task", mock_adapter)

    with patch("read_email_task.ReadEmailTask") as MockReadEmail:
        MockReadEmail.return_value.run.return_value = (
            ReadEmailResult.CONGRATULATIONS_REWARD_REACHED
        )
        result = adapter.execute({})

    assert result.success is True
    assert result.status == "COMPLETED"
    assert result.result_type == ReadEmailResult.CONGRATULATIONS_REWARD_REACHED.value
    assert result.telemetry == {"outcome_class": "ACTION_COMPLETED"}


@pytest.mark.parametrize("result_name", ["NO_UNREAD_MAIL", "NO_REWARD_MAIL"])
def test_read_email_execute_classifies_expected_no_action(mock_adapter, result_name):
    from read_email_task import ReadEmailResult

    adapter = UnifiedTaskAdapter("read_email_task", mock_adapter)
    with patch("read_email_task.ReadEmailTask") as MockReadEmail:
        MockReadEmail.return_value.run.return_value = getattr(ReadEmailResult, result_name)
        result = adapter.execute({})

    assert result.success is True
    assert result.status == "COMPLETED"
    assert result.result_type == result_name
    assert result.telemetry == {"outcome_class": "EXPECTED_NO_ACTION"}


def test_read_email_execute_classifies_failure(mock_adapter):
    from read_email_task import ReadEmailResult

    adapter = UnifiedTaskAdapter("read_email_task", mock_adapter)
    with patch("read_email_task.ReadEmailTask") as MockReadEmail:
        MockReadEmail.return_value.run.return_value = ReadEmailResult.TECHNICAL_FAILURE
        result = adapter.execute({})

    assert result.success is False
    assert result.status == "FAILED"
    assert result.result_type == ReadEmailResult.TECHNICAL_FAILURE.value
    assert result.telemetry == {"outcome_class": "FAILED"}


def test_read_email_preserves_non_recoverable_postflight_failure(mock_adapter):
    from read_email_task import ReadEmailResult

    adapter = UnifiedTaskAdapter("read_email_task", mock_adapter)
    with patch("read_email_task.ReadEmailTask") as MockReadEmail:
        task = MockReadEmail.return_value
        task.run.return_value = ReadEmailResult.TECHNICAL_FAILURE
        task.last_result.return_value = SimpleNamespace(
            error_code="ERR-READ-EMAIL-TECHNICAL-FAILURE",
            recoverable=False,
            recovery_action="INSPECT_DIAGNOSTICS",
        )
        result = adapter.execute({})

    assert result.success is False
    assert result.result_type == ReadEmailResult.TECHNICAL_FAILURE.value
    assert result.error_code == "ERR-READ-EMAIL-TECHNICAL-FAILURE"


@pytest.mark.parametrize(
    "quest_result,expected_success",
    [
        ("SUCCESS_MAIN_CITY", True),
        ("SUCCESS_WORLD_MAP", True),
        ("GROWTH_COMPLETE", True),
        ("NO_QUEST_REWARD_AVAILABLE", True),
        ("DAILY_NO_REWARD", True),
        ("TRANSITION_FAILED", False),
    ],
)
def test_quest_task_valid_results_and_tuple_unwrapping(quest_result, expected_success):
    from quest_task import QuestResult

    mock_adapter = MagicMock()
    adapter = UnifiedTaskAdapter("quest_task", mock_adapter)
    member = getattr(QuestResult, quest_result)

    with patch("quest_task.QuestTask") as MockQuest:
        MockQuest.return_value.run.return_value = (member, None)
        result = adapter.execute({})

    assert result.success is expected_success
    assert result.status == ("COMPLETED" if expected_success else "FAILED")
    assert result.result_type == member.value


def test_adr0005_building_upgrade_receives_typed_config():
    from building_upgrade_task import BuildingUpgradeConfig

    mock_adapter = MagicMock()
    captured = {}

    class FakeBuildingUpgradeTask:
        def __init__(self, adapter, config=None):
            captured["adapter"] = adapter
            captured["config"] = config

        def run(self):
            return True

        def last_result(self):
            return SimpleNamespace(success=True, result_type="SUCCESS", summary="Upgraded", error_code=None)

    adapter = UnifiedTaskAdapter("building_upgrade_task", mock_adapter)
    with patch("building_upgrade_task.BuildingUpgradeTask", FakeBuildingUpgradeTask):
        result = adapter.execute({
            "target_building": "building_main_hall",
            "use_resources": True,
            "dependency_policy": "AUTO_UPGRADE_DEPENDENCY",
            "unknown_extra_key": "ignored",
        })

    assert result.success is True
    assert captured["adapter"] is mock_adapter
    cfg_obj = captured["config"]
    assert isinstance(cfg_obj, BuildingUpgradeConfig)
    assert cfg_obj.target_building == "building_main_hall"
    assert cfg_obj.use_resources is True
    assert cfg_obj.dependency_policy == "AUTO_UPGRADE_DEPENDENCY"


@pytest.mark.parametrize(
    "ui_resource,expected_canonical",
    [
        ("food", "farmstead"),
        ("oil", "oil_field"),
        ("iron", "steel_mill"),
        ("mineral", "mineral_mine"),
        ("farmstead", "farmstead"),
        ("steel_mill", "steel_mill"),
    ],
)
def test_gather_resource_map_normalizes_ui_values_and_preserves_canonical(
    mock_adapter, ui_resource, expected_canonical
):
    adapter = UnifiedTaskAdapter("gather_task", mock_adapter)
    with patch("gather_task.GatherTask") as MockGather, \
         patch("fleet_tracker.FleetTracker") as MockTracker:
        mock_instance = MagicMock()
        mock_instance.last_travel_time_seconds = None
        mock_instance.dispatched_fleets = None
        from gather_task import GatherResult, GameState
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.run.return_value = GatherResult.QUEUE_FULL
        MockGather.return_value = mock_instance
        MockTracker.return_value.count_active_fleets.return_value = 0

        res = adapter.execute({"resource_type": ui_resource})
        assert res.success is True
        g_cfg = MockGather.call_args[0][1]
        assert g_cfg.resource_type == expected_canonical


def test_march_timeout_schema_default_is_600():
    from aoz_desktop.core.task_registry import GLOBAL_PARAMETER_METADATA, FALLBACK_SCHEMAS
    assert GLOBAL_PARAMETER_METADATA["march_timeout"]["default"] == 600.0
    assert FALLBACK_SCHEMAS["monster_task"]["march_timeout"]["default"] == 600.0


def test_gather_fleet_tracker_slot_deduction(mock_adapter):
    adapter = UnifiedTaskAdapter("gather_task", mock_adapter)
    with patch("gather_task.GatherTask") as MockGather, \
         patch("fleet_tracker.FleetTracker") as MockTracker:
        from gather_task import GatherResult, GameState
        mock_instance = MagicMock()
        mock_instance.last_travel_time_seconds = None
        mock_instance.dispatched_fleets = None
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.run.return_value = GatherResult.QUEUE_FULL
        MockGather.return_value = mock_instance
        MockTracker.return_value.count_active_fleets.return_value = 1

        res = adapter.execute({"resource_type": "food", "fleet_count": 3})

        assert res.success is True
        g_cfg = MockGather.call_args[0][1]
        assert g_cfg.max_dispatches == 2
        assert mock_instance.active_fleets_at_start == 1
        assert res.telemetry["active_fleets_before"] == 1
        assert res.telemetry["dispatched_slots"] == 2


def test_gather_queue_full_early_exit(mock_adapter):
    adapter = UnifiedTaskAdapter("gather_task", mock_adapter)
    with patch("gather_task.GatherTask") as MockGather, \
         patch("fleet_tracker.FleetTracker") as MockTracker:
        from gather_task import GameState
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        MockGather.return_value = mock_instance
        MockTracker.return_value.count_active_fleets.return_value = 3

        res = adapter.execute({"resource_type": "oil", "fleet_count": 3, "estimated_gather_time": "01:00:00"})

        assert res.success is True
        assert res.result_type == "QUEUE_FULL"
        mock_instance.run.assert_not_called()
        assert res.next_wake_at is not None
        assert res.telemetry["active_fleets"] == 3


def test_gather_mode_a_estimated_8h_countdown(mock_adapter):
    adapter = UnifiedTaskAdapter("gather_task", mock_adapter)
    with patch("gather_task.GatherTask") as MockGather, \
         patch("fleet_tracker.FleetTracker") as MockTracker:
        from gather_task import GatherResult, GameState
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.dispatched_fleets = [
            {"fleet_index": 1, "travel_time": 45, "dispatch_timestamp": 1000.0},
        ]
        mock_instance.run.return_value = GatherResult.QUEUE_FULL
        MockGather.return_value = mock_instance
        MockTracker.return_value.count_active_fleets.return_value = 0

        res = adapter.execute({"resource_type": "food", "fleet_count": 1, "estimated_gather_time": "08:00:00"})

        assert res.success is True
        assert res.telemetry["gather_mode"] == "MODE_A_ESTIMATED"
        assert res.telemetry["parsed_estimated_seconds"] == 28800
        # t_disp (1000.0) + 2 * t_travel (90.0) + 28800 + 120.0 = 30010.0
        assert res.next_wake_at == pytest.approx(30010.0)


def test_gather_mode_b_ocr_countdown(mock_adapter):
    import time
    adapter = UnifiedTaskAdapter("gather_task", mock_adapter)
    with patch("gather_task.GatherTask") as MockGather, \
         patch("fleet_tracker.FleetTracker") as MockTracker, \
         patch("gather_scheduler.read_march_queue_gather_time", return_value=1800) as mock_ocr, \
         patch("time.sleep"):
        from gather_task import GatherResult, GameState
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.dispatched_fleets = [
            {"fleet_index": 1, "travel_time": 30, "dispatch_timestamp": time.time() - 100.0},
        ]
        mock_instance.run.return_value = GatherResult.QUEUE_FULL
        MockGather.return_value = mock_instance
        MockTracker.return_value.count_active_fleets.return_value = 0

        before = time.time()
        res = adapter.execute({"resource_type": "food", "fleet_count": 1, "estimated_gather_time": ""})
        after = time.time()

        assert res.success is True
        assert res.telemetry["gather_mode"] == "MODE_B_REALTIME"
        mock_ocr.assert_called_once()
        # read_time + 1800 + 30 + 120.0
        assert before + 1950.0 <= res.next_wake_at <= after + 1950.0


def test_gather_no_free_slots_reuses_existing_gather_due_at_without_ocr(mock_adapter):
    import time
    adapter = UnifiedTaskAdapter("gather_task", mock_adapter)
    existing_due = time.time() + 7200.0
    with patch("gather_task.GatherTask") as MockGather, \
         patch("fleet_tracker.FleetTracker") as MockTracker, \
         patch("gather_scheduler.read_march_queue_gather_time") as mock_ocr:
        from gather_task import GameState
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        MockGather.return_value = mock_instance
        MockTracker.return_value.count_active_fleets.return_value = 3

        res = adapter.execute({
            "resource_type": "oil",
            "fleet_count": 3,
            "estimated_gather_time": "01:00:00",
            "_existing_gather_due_at": existing_due,
        })

        assert res.success is True
        assert res.result_type == "QUEUE_FULL"
        mock_instance.run.assert_not_called()
        mock_ocr.assert_not_called()
        assert res.next_wake_at == pytest.approx(existing_due)


def test_gather_free_slots_takes_min_of_existing_and_new_due_at(mock_adapter):
    import time
    adapter = UnifiedTaskAdapter("gather_task", mock_adapter)
    with patch("gather_task.GatherTask") as MockGather, \
         patch("fleet_tracker.FleetTracker") as MockTracker:
        from gather_task import GatherResult, GameState
        now = time.time()
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.dispatched_fleets = [
            {"fleet_index": 2, "travel_time": 30, "dispatch_timestamp": now},
        ]
        mock_instance.run.return_value = GatherResult.QUEUE_FULL
        MockGather.return_value = mock_instance
        MockTracker.return_value.count_active_fleets.return_value = 1

        # Case A: new_due_at (now + 60 + 1800 + 120 = now + 1980) < existing_due (now + 7200)
        later_existing = now + 7200.0
        res_a = adapter.execute({
            "resource_type": "food",
            "fleet_count": 2,
            "estimated_gather_time": "00:30:00",
            "_existing_gather_due_at": later_existing,
        })
        assert res_a.success is True
        assert res_a.next_wake_at == pytest.approx(now + 1980.0)

        # Case B: existing_due (now + 900) < new_due_at (now + 1980)
        earlier_existing = now + 900.0
        res_b = adapter.execute({
            "resource_type": "food",
            "fleet_count": 2,
            "estimated_gather_time": "00:30:00",
            "_existing_gather_due_at": earlier_existing,
        })
        assert res_b.success is True
        assert res_b.next_wake_at == pytest.approx(earlier_existing)


def test_gather_mid_run_failure_keeps_existing_due_when_it_is_sooner(mock_adapter):
    import time
    adapter = UnifiedTaskAdapter("gather_task", mock_adapter)
    existing_due = time.time() + 900.0            # sooner than the 30-minute refill try
    with patch("gather_task.GatherTask") as MockGather, \
         patch("fleet_tracker.FleetTracker") as MockTracker:
        from gather_task import GatherResult, GameState
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.dispatched_fleets = []
        mock_instance.last_travel_time_seconds = None
        mock_instance.run.return_value = GatherResult.TRANSITION_FAILED
        MockGather.return_value = mock_instance
        MockTracker.return_value.count_active_fleets.return_value = 1

        res = adapter.execute({
            "resource_type": "food",
            "fleet_count": 2,
            "_existing_gather_due_at": existing_due,
        })

        assert res.success is False
        assert res.next_wake_at == pytest.approx(existing_due)
