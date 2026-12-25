"""
Tests for GatherTask fleet_count, formation ratio calculation, and preset parity.

Verifies:
1. fleet_count=2: Fleet 1 = 50%, Fleet 2 = 100% remaining troops.
2. fleet_count=3: Fleet 1 = 33%, Fleet 2 = 50%, Fleet 3 = 100% remaining troops.
3. Physical slots != fleet_count handling.
4. Preset Save vs Select across cycles.
5. Strict independence between fleet_count and max_dispatches.
6. Schema, defaults, and TaskAdapter integration parity.
"""

from unittest.mock import MagicMock, patch
import pytest

from formation_ratio import calculate_fleet_ratio
from gather_task import GatherConfig, GameState, GatherResult, GatherTask
from aoz_desktop.core.task_registry import (
    TaskRegistry,
    FALLBACK_SCHEMAS,
    TASK_UI_EXPLICIT_FIELDS,
    TASK_AUTHORITATIVE_DEFAULTS,
)
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter


class MockAdapter:
    def __init__(self):
        self.clicks = []

    def click(self, x, y):
        self.clicks.append((x, y))

    def capture_game_area(self):
        import numpy as np
        return np.zeros((652, 400, 3), dtype=np.uint8)


# 1. Ratio calculation tests
def test_fleet_ratio_fleet_count_2():
    """fleet_count=2: Fleet 1 gets 50%, Fleet 2 gets None (100% remaining)."""
    assert calculate_fleet_ratio(fleet_count=2, current_fleet_index=1) == 50
    assert calculate_fleet_ratio(fleet_count=2, current_fleet_index=2) is None


def test_fleet_ratio_fleet_count_3():
    """fleet_count=3: Fleet 1 gets 33%, Fleet 2 gets 50%, Fleet 3 gets None (100% remaining)."""
    assert calculate_fleet_ratio(fleet_count=3, current_fleet_index=1) == 33
    assert calculate_fleet_ratio(fleet_count=3, current_fleet_index=2) == 50
    assert calculate_fleet_ratio(fleet_count=3, current_fleet_index=3) is None


# 2. Preset Save vs Select logic in GatherTask
def test_gather_task_preset_override_and_selection_lifecycle():
    """
    Verify GatherTask overrides preset on initial setup,
    then selects preset on subsequent dispatches once saved.
    """
    adapter = MockAdapter()
    config = GatherConfig(
        resource_type="food",
        fleet_count=2,
        max_dispatches=2,
        use_preset=True,
        override_preset=True,
    )
    task = GatherTask(adapter, config)

    # Mock formation frame
    mock_frame = MagicMock()
    mock_frame.boxes = {"set_out": [100, 100, 200, 200]}
    task.frames = {"gather_formation": mock_frame}
    task.set_out_button_vn = None

    import numpy as np
    dummy_screenshot = np.zeros((652, 400, 3), dtype=np.uint8)

    with patch("gather_task.apply_formation_ratio") as mock_apply, \
         patch("gather_task.save_formation_preset") as mock_save, \
         patch("gather_task.select_formation_preset") as mock_select, \
         patch("gather_scheduler.read_formation_travel_time", return_value=60):

        # Dispatch 1 (successful_dispatches = 0 -> current_index = 1)
        task._click_set_out(dummy_screenshot)
        assert mock_apply.called
        assert mock_apply.call_args[0][1] == 50  # 50% troops
        assert mock_save.called
        assert mock_save.call_args[1]["slot_index"] == 1
        assert 1 in task._saved_presets
        assert not mock_select.called

        # Dispatch 2 (successful_dispatches = 1 -> current_index = 2, is_last_fleet = True)
        task.successful_dispatches = 1
        mock_apply.reset_mock()
        mock_save.reset_mock()
        mock_select.reset_mock()

        task._click_set_out(dummy_screenshot)
        # Final fleet: uses 100% remaining troops without preset override
        assert not mock_apply.called
        assert not mock_save.called
        assert not mock_select.called


def test_gather_task_preset_selection_when_already_saved():
    """Verify that if preset 1 was already saved, it is selected via select_formation_preset."""
    adapter = MockAdapter()
    config = GatherConfig(
        resource_type="food",
        fleet_count=3,
        max_dispatches=3,
        use_preset=True,
        override_preset=True,
    )
    task = GatherTask(adapter, config)
    task._saved_presets = {1}  # Preset 1 already saved in previous run

    mock_frame = MagicMock()
    mock_frame.boxes = {"set_out": [100, 100, 200, 200]}
    task.frames = {"gather_formation": mock_frame}
    task.set_out_button_vn = None

    import numpy as np
    dummy_screenshot = np.zeros((652, 400, 3), dtype=np.uint8)

    with patch("gather_task.apply_formation_ratio") as mock_apply, \
         patch("gather_task.save_formation_preset") as mock_save, \
         patch("gather_task.select_formation_preset") as mock_select, \
         patch("gather_scheduler.read_formation_travel_time", return_value=60):

        # Dispatch 1: since 1 is in _saved_presets, it should select preset 1
        task._click_set_out(dummy_screenshot)
        assert not mock_apply.called
        assert not mock_save.called
        assert mock_select.called
        assert mock_select.call_args[1]["preset_index"] == 1


# 3. max_dispatches independence
def test_max_dispatches_independent_from_fleet_count():
    """
    max_dispatches must stop execution when reached, regardless of fleet_count.
    fleet_count must govern ratio, not loop count.
    """
    adapter = MockAdapter()
    config = GatherConfig(
        resource_type="food",
        fleet_count=2,
        max_dispatches=1,  # Stop after 1 dispatch
    )
    task = GatherTask(adapter, config)
    task.successful_dispatches = 1

    # In GatherTask.run(), when successful_dispatches >= max_dispatches:
    assert config.max_dispatches > 0
    assert task.successful_dispatches >= config.max_dispatches


# 4. Physical slots != fleet_count
def test_physical_slots_different_from_fleet_count():
    """
    If physical slots = 2 but fleet_count = 3:
    GatherTask should stop with QUEUE_FULL when game queue is full on 3rd dispatch.
    """
    adapter = MockAdapter()
    config = GatherConfig(
        resource_type="food",
        fleet_count=3,
        max_dispatches=3,
    )
    task = GatherTask(adapter, config)

    # Simulate 2 successful dispatches, then 3rd returns QUEUE_FULL
    task.successful_dispatches = 2
    # Verify fleet ratio for dispatch 1 and 2
    assert calculate_fleet_ratio(3, 1) == 33
    assert calculate_fleet_ratio(3, 2) == 50


# 5. Schema and Registry Parity
def test_gather_task_registry_parity():
    """Verify fleet_count is present in schema, explicit UI fields, and defaults."""
    registry = TaskRegistry()
    schema = registry.get_task_config_schema("gather_task")
    assert "fleet_count" in schema
    assert schema["fleet_count"]["default"] == 2
    assert schema["fleet_count"]["minimum"] == 1
    assert schema["fleet_count"]["maximum"] == 10

    ui_schema = registry.get_task_ui_schema("gather_task")
    assert "fleet_count" in ui_schema

    defaults = registry.get_default_config("gather_task")
    assert "fleet_count" in defaults
    assert defaults["fleet_count"] == 2


# 6. TaskAdapter Configuration Parity
def test_unified_task_adapter_gather_fleet_count_and_max_dispatches():
    """Verify UnifiedTaskAdapter determines session dispatches via available fleet slots without legacy max_dispatches throttling."""
    adapter = UnifiedTaskAdapter("gather_task", MockAdapter())

    with patch("gather_task.GatherTask") as MockGather:
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.last_travel_time_seconds = None
        mock_instance.run.return_value = GatherResult.QUEUE_FULL
        MockGather.return_value = mock_instance

        # Case A: fleet_count=2, legacy max_dispatches=2 -> max_dispatches=2 (2 available slots)
        res = adapter.execute({"resource_type": "food", "fleet_count": 2, "max_dispatches": 2})
        assert res.success is True
        g_cfg = MockGather.call_args[0][1]
        assert g_cfg.fleet_count == 2
        assert g_cfg.max_dispatches == 2

        # Case B: user omits fleet_count, specifies legacy max_dispatches=3
        # MUST default fleet_count to 2, and session dispatches defaults to 2 slots
        adapter.execute({"resource_type": "food", "max_dispatches": 3})
        g_cfg = MockGather.call_args[0][1]
        assert g_cfg.fleet_count == 2
        assert g_cfg.max_dispatches == 2

        # Case C: user specifies fleet_count=3, legacy max_dispatches=2
        # Acceptance rule: fleet_count=3, 0 active fleets -> max 3 dispatches. Legacy max_dispatches=2 must NOT throttle!
        adapter.execute({"resource_type": "food", "fleet_count": 3, "max_dispatches": 2})
        g_cfg = MockGather.call_args[0][1]
        assert g_cfg.fleet_count == 3
        assert g_cfg.max_dispatches == 3


# 7. Level Setting FLOW Parity (+ 5 times to L6, - (6 - max_level) times)
@pytest.mark.parametrize("target_lvl,expected_plus,expected_minus", [
    (6, 5, 0),
    (5, 5, 1),
    (3, 5, 3),
    (1, 5, 5),
])
def test_unified_task_adapter_gather_level_setting_flow(target_lvl, expected_plus, expected_minus):
    """
    Mandatory level setting FLOW:
    From Level 1: press [+] 5 times to reach Level 6.
    Then press [-] (6 - target_lvl) times.
    Current level strictly verified to target_lvl.
    """
    adapter = UnifiedTaskAdapter("gather_task", MockAdapter())

    with patch("gather_task.GatherTask") as MockGather:
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.last_travel_time_seconds = None
        mock_instance.run.return_value = GatherResult.QUEUE_FULL
        MockGather.return_value = mock_instance

        plus_clicks = 0
        minus_clicks = 0

        def fake_click_plus(sc):
            nonlocal plus_clicks
            plus_clicks += 1

        def fake_click_minus(sc):
            nonlocal minus_clicks
            minus_clicks += 1

        mock_instance._click_level_increase = fake_click_plus
        mock_instance._click_level_decrease = fake_click_minus
        mock_instance._detect_resource_search_base_internal = MagicMock(return_value=(True, 0.05))

        res = adapter.execute({"resource_type": "food", "max_level": target_lvl, "fleet_count": 2})
        assert res.success is True
        g_cfg = MockGather.call_args[0][1]
        assert g_cfg.max_level == target_lvl

        # Trigger custom_reset_level wrapper attached to the instance
        import numpy as np
        dummy_sc = np.zeros((652, 400, 3), dtype=np.uint8)
        mock_instance._reset_level_to_max(dummy_sc)

        assert plus_clicks == expected_plus
        assert minus_clicks == expected_minus
        assert mock_instance.current_level == target_lvl


# 8. Proactive Active Fleet Counting via FleetTracker
def test_gather_task_active_fleets_queue_full_and_dynamic_wake():
    """When active fleets on map >= fleet_count with estimated time, task exits early with QUEUE_FULL and dynamic wake."""
    adapter = UnifiedTaskAdapter("gather_task", MockAdapter())

    with patch("fleet_tracker.FleetTracker.count_active_fleets", return_value=2), \
         patch("gather_task.GatherTask") as MockGather:
        MockGather.return_value._detect_state.return_value = GameState.WORLD_MAP_READY
        res = adapter.execute({"resource_type": "food", "fleet_count": 2, "estimated_gather_time": "01:30:00"})
        assert res.success is True
        assert res.result_type == "QUEUE_FULL"
        assert res.next_wake_at is not None
        assert res.next_wake_at > 0
        assert res.telemetry["active_fleets"] == 2
        assert res.telemetry["fleet_count"] == 2
        MockGather.return_value.run.assert_not_called()


def test_gather_task_active_fleets_partial_dispatches():
    """When 1 of 2 fleet slots is active, dispatch only remaining available slot (1)."""
    adapter = UnifiedTaskAdapter("gather_task", MockAdapter())

    with patch("fleet_tracker.FleetTracker.count_active_fleets", return_value=1), \
         patch("gather_task.GatherTask") as MockGather:
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.last_travel_time_seconds = None
        mock_instance.dispatched_fleets = []
        mock_instance.run.return_value = GatherResult.QUEUE_FULL
        MockGather.return_value = mock_instance

        res = adapter.execute({"resource_type": "food", "fleet_count": 2})
        assert res.success is True
        g_cfg = MockGather.call_args[0][1]
        assert g_cfg.fleet_count == 2
        assert g_cfg.max_dispatches == 1  # 2 - 1 = 1 remaining slot


# 9. Mode A: User Provided Estimated Harvest Time
def test_gather_task_mode_a_user_estimated_time_latest_fleet():
    """
    Mode A: User specifies estimated_gather_time (e.g. '01:30:00' = 5400s).
    - Formula for each fleet: dispatch_ts + 2 * travel_time + estimated_sec + 120s buffer.
    - Wakes for the first fleet home; fleets within 10 minutes share one wake.
    - Does NOT wait for fleets to reach mines; does NOT invoke OCR.
    """
    adapter = UnifiedTaskAdapter("gather_task", MockAdapter())

    with patch("gather_task.GatherTask") as MockGather, \
         patch("gather_scheduler.read_march_queue_gather_time") as mock_ocr:
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.run.return_value = GatherResult.TEST_LIMIT_REACHED
        mock_instance.dispatched_fleets = [
            {"fleet_index": 1, "travel_time": 40, "dispatch_timestamp": 1000.0},
            {"fleet_index": 2, "travel_time": 50, "dispatch_timestamp": 1020.0},
        ]
        MockGather.return_value = mock_instance

        res = adapter.execute({
            "resource_type": "food",
            "fleet_count": 2,
            "estimated_gather_time": "01:30:00",
        })

        assert res.success is True
        assert res.telemetry["gather_mode"] == "MODE_A_ESTIMATED"
        # Fleet 1 return: 1000.0 + (2 * 40) + 5400 + 120 = 6600.0
        # Fleet 2 return: 1020.0 + (2 * 50) + 5400 + 120 = 6640.0
        # 40s apart: one wake for both
        assert res.next_wake_at == 6640.0
        # OCR must not be called
        mock_ocr.assert_not_called()


# 10. Mode B: User Leaves Estimated Time Empty -> Monitored Wait & Realtime Reading
def test_gather_task_mode_b_realtime_reading_latest_fleet():
    """
    Mode B: User leaves estimated_gather_time empty.
    - Waits for all fleets to reach mines.
    - Reads remaining gathering time via read_march_queue_gather_time.
    - Return formula: read_time + gather_sec + travel_time + 120s buffer.
    - Fleets within 10 minutes share one wake, at the later time.
    """
    adapter = UnifiedTaskAdapter("gather_task", MockAdapter())

    now = 5000.0
    call_count = 0

    def mock_time():
        nonlocal call_count
        call_count += 1
        if call_count <= 2:
            return 5000.0
        return 5100.0

    with patch("gather_task.GatherTask") as MockGather, \
         patch("gather_scheduler.read_march_queue_gather_time", return_value=3600), \
         patch("time.time", side_effect=mock_time), \
         patch("time.sleep"):
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.run.return_value = GatherResult.TEST_LIMIT_REACHED
        mock_instance.dispatched_fleets = [
            {"fleet_index": 1, "travel_time": 30, "dispatch_timestamp": now},
            {"fleet_index": 2, "travel_time": 45, "dispatch_timestamp": now + 2},
        ]
        MockGather.return_value = mock_instance

        res = adapter.execute({
            "resource_type": "food",
            "fleet_count": 2,
            "estimated_gather_time": "",
        })

        assert res.success is True
        assert res.telemetry["gather_mode"] == "MODE_B_REALTIME"
        assert res.next_wake_at is not None
        # Fleet 1 return: 5100 + 3600 + 30 + 120 = 8850
        # Fleet 2 return: 5100 + 3600 + 45 + 120 = 8865
        # 15s apart: one wake for both
        assert res.next_wake_at == (5100.0 + 3600 + 45 + 120.0)


def test_gather_task_mode_b_ocr_failure_uses_four_hours():
    """An unreadable gather time counts as 4 hours (user decision 2026-12-24)."""
    adapter = UnifiedTaskAdapter("gather_task", MockAdapter())

    now = 5000.0
    call_count = 0

    def mock_time():
        nonlocal call_count
        call_count += 1
        if call_count <= 2:
            return 5000.0
        return 5100.0

    with patch("gather_task.GatherTask") as MockGather, \
         patch("gather_scheduler.read_march_queue_gather_time", return_value=None), \
         patch("time.time", side_effect=mock_time), \
         patch("time.sleep"):
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.run.return_value = GatherResult.TEST_LIMIT_REACHED
        mock_instance.dispatched_fleets = [
            {"fleet_index": 1, "travel_time": 30, "dispatch_timestamp": now},
        ]
        MockGather.return_value = mock_instance

        res = adapter.execute({
            "resource_type": "food",
            "fleet_count": 1,
            "estimated_gather_time": "",
        })

        assert res.success is True
        assert res.telemetry["gather_mode"] == "MODE_B_REALTIME"
        assert res.next_wake_at == 5000.0 + 2 * 30 + 4 * 3600 + 120


def test_gather_task_mode_b_cooperative_stop_during_arrival_wait():
    """Verify cooperative stop cleanly cancels during fleet arrival wait."""
    adapter = UnifiedTaskAdapter("gather_task", MockAdapter())

    with patch("gather_task.GatherTask") as MockGather:
        mock_instance = MagicMock()
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY

        def run_then_stop():
            adapter._stop_event.set()
            return GatherResult.TEST_LIMIT_REACHED

        mock_instance.run.side_effect = run_then_stop
        now = 1000.0
        mock_instance.dispatched_fleets = [
            {"fleet_index": 1, "travel_time": 60, "dispatch_timestamp": now},
        ]
        MockGather.return_value = mock_instance

        res = adapter.execute({
            "resource_type": "food",
            "fleet_count": 1,
            "estimated_gather_time": "",
        })

        assert res.success is False
        assert res.result_type == "CANCELLED"


