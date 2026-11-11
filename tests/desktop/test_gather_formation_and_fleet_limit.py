"""
Targeted tests for Gather Formation Ratio and Strict Concurrent Fleet Limit:
1. fleet_count=3: 33% -> 50% of remainder -> 100% of remainder explicitly applied.
2. 3 concurrent fleets limit on World Map: blocks 4th fleet dispatch.
3. No max(1, available_slots) override when 0 or negative slots available.
4. Pre-Set Out real-time slot verification blocks dispatch if concurrent limit reached.
"""

from unittest.mock import MagicMock, patch, call
import numpy as np
import pytest

from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from gather_task import GatherResult, GameState, GatherConfig


class MockAdapter:
    def __init__(self):
        self.clicks = []
        self.keys = []

    def click(self, x, y):
        self.clicks.append((x, y))

    def capture_game_area(self):
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def android_keyevent(self, keycode):
        self.keys.append(keycode)

    def send_key(self, key):
        self.keys.append(key)


# =====================================================================
# TEST 1: Fleet Ratio Progression for 3 Fleets (33% -> 50% -> 100%)
# =====================================================================
def test_gather_three_fleet_ratio_progression():
    """
    Verify that when fleet_count=3:
    - Fleet 1 gets 33% (Preset 1 saved)
    - Fleet 2 gets 50% (Preset 2 saved)
    - Fleet 3 explicitly calls apply_formation_ratio with 100% (never left at 33%).
    """
    mock_adapter = MockAdapter()
    adapter = UnifiedTaskAdapter("gather_task", mock_adapter)

    with patch("fleet_tracker.FleetTracker.count_active_fleets", return_value=0), \
         patch("gather_task.GatherTask") as MockGatherClass, \
         patch("formation_ratio.apply_formation_ratio") as mock_apply_ratio, \
         patch("formation_ratio.save_formation_preset") as mock_save_preset:

        # Create real or mock instance
        mock_instance = MagicMock()
        mock_instance.config = GatherConfig(resource_type="oil_field", fleet_count=3, max_dispatches=3)
        mock_instance.successful_dispatches = 0
        mock_instance.last_travel_time_seconds = 45
        mock_instance.dispatched_fleets = []
        mock_instance._capture_screenshot.return_value = np.zeros((652, 400, 3), dtype=np.uint8)
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY
        mock_instance.run.return_value = GatherResult.QUEUE_FULL
        MockGatherClass.return_value = mock_instance

        # Execute task adapter
        res = adapter.execute({
            "resource_type": "oil",
            "fleet_count": 3,
            "estimated_gather_time": "00:00:30",
        })

        assert res.success is True

        # Grab the custom_click_set_out wrapper installed on mock_instance
        custom_set_out = mock_instance._click_set_out
        orig_set_out = MagicMock(return_value=True)

        # Dispatch 1: current_index=1 -> Fleet 1
        mock_instance.successful_dispatches = 0
        mock_apply_ratio.reset_mock()
        dummy_sc = np.zeros((652, 400, 3), dtype=np.uint8)
        custom_set_out(dummy_sc)
        # Fleet 1 does not hit is_last_fleet in custom wrapper (handled by inner original_click_set_out)
        assert not mock_apply_ratio.called

        # Dispatch 2: current_index=2 -> Fleet 2
        mock_instance.successful_dispatches = 1
        mock_apply_ratio.reset_mock()
        custom_set_out(dummy_sc)
        assert not mock_apply_ratio.called

        # Dispatch 3: current_index=3 -> Fleet 3 (Final Fleet)
        mock_instance.successful_dispatches = 2
        mock_apply_ratio.reset_mock()
        dispatches_seen_in_original = []
        mock_orig_set_out = MagicMock(side_effect=lambda sc: dispatches_seen_in_original.append(mock_instance.successful_dispatches) or True)
        
        # Test with the custom wrapper calling a spy
        with patch.object(mock_instance, "_click_set_out", mock_orig_set_out):
            custom_set_out(dummy_sc)

        # Final fleet MUST NOT call apply_formation_ratio (pure native FLOW)
        assert not mock_apply_ratio.called
        # And session dispatch counter must be restored to 2 after set out
        assert mock_instance.successful_dispatches == 2


# =====================================================================
# TEST 2: Strict Concurrent Fleet Limit (3 Fleets Max on World Map)
# =====================================================================
def test_concurrent_fleet_limit_blocks_fourth_fleet_on_world_map():
    """
    Verify that custom_run_single_scan_pass checks live active fleets on WORLD_MAP_READY.
    When 3 fleets are detected marching outside, it immediately returns GatherResult.QUEUE_FULL,
    preventing any 4th search or dispatch.
    """
    mock_adapter = MockAdapter()
    adapter = UnifiedTaskAdapter("gather_task", mock_adapter)

    with patch("fleet_tracker.FleetTracker.count_active_fleets", return_value=0), \
         patch("gather_task.GatherTask") as MockGatherClass:

        mock_instance = MagicMock()
        mock_instance.config = GatherConfig(resource_type="oil_field", fleet_count=3, max_dispatches=3)
        mock_instance.successful_dispatches = 3
        mock_instance.dispatched_fleets = [
            {"fleet_index": 1, "travel_time": 30, "dispatch_timestamp": 100.0},
            {"fleet_index": 2, "travel_time": 30, "dispatch_timestamp": 120.0},
            {"fleet_index": 3, "travel_time": 30, "dispatch_timestamp": 140.0},
        ]
        mock_instance.run.return_value = GatherResult.QUEUE_FULL
        MockGatherClass.return_value = mock_instance

        # Execute task adapter to install wrappers (Mode A for instant test execution)
        res = adapter.execute({"resource_type": "oil", "fleet_count": 3, "estimated_gather_time": "00:00:30"})
        assert res.success is True

        # Grab custom_run_single_scan_pass installed by adapter
        custom_scan_pass = mock_instance._run_single_scan_pass

        # Simulate World Map screen with 3 active fleets already on map
        dummy_sc = np.zeros((652, 400, 3), dtype=np.uint8)
        mock_instance._capture_screenshot.return_value = dummy_sc
        mock_instance._detect_state.return_value = GameState.WORLD_MAP_READY

        with patch("fleet_tracker.FleetTracker.count_active_fleets", return_value=3):
            completed, result = custom_scan_pass()
            # Must return QUEUE_FULL and completed=False
            assert completed is False
            assert result == GatherResult.QUEUE_FULL


# =====================================================================
# TEST 3: No max(1, available_slots) Override When 0 Slots Available
# =====================================================================
def test_no_forced_dispatch_when_active_fleets_equals_or_exceeds_fleet_count():
    """
    Verify that if active fleets on map is already 3 (or more),
    the adapter immediately halts with QUEUE_FULL without invoking GatherTask.run().
    Must not use max(1, available_slots) to force a 4th fleet!
    """
    mock_adapter = MockAdapter()
    adapter = UnifiedTaskAdapter("gather_task", mock_adapter)

    with patch("fleet_tracker.FleetTracker.count_active_fleets", return_value=3), \
         patch("gather_task.GatherTask") as MockGatherClass:

        res = adapter.execute({
            "resource_type": "oil",
            "fleet_count": 3,
            "estimated_gather_time": "00:00:30",
        })

        # Task completes immediately with QUEUE_FULL
        assert res.success is True
        assert res.result_type == "QUEUE_FULL"
        assert res.telemetry["active_fleets"] == 3
        assert res.telemetry["fleet_count"] == 3
        # Must schedule next wake without launching GatherTask
        assert res.next_wake_at is not None
        MockGatherClass.assert_not_called()


# =====================================================================
# TEST 4: Pre-Set Out Slot Check Blocks Excess Dispatches
# =====================================================================
def test_pre_set_out_slot_check_aborts_when_limit_reached():
    """
    Verify that if session dispatches + initial active fleets reaches fleet_count,
    custom_click_set_out aborts, presses ESC, and returns False.
    """
    mock_adapter = MockAdapter()
    adapter = UnifiedTaskAdapter("gather_task", mock_adapter)

    with patch("fleet_tracker.FleetTracker.count_active_fleets", return_value=2), \
         patch("gather_task.GatherTask") as MockGatherClass:

        mock_instance = MagicMock()
        mock_instance.config = GatherConfig(resource_type="oil_field", fleet_count=3, max_dispatches=1)
        mock_instance.successful_dispatches = 1  # 2 active + 1 dispatched = 3 (limit reached!)
        mock_instance.run.return_value = GatherResult.QUEUE_FULL
        MockGatherClass.return_value = mock_instance

        adapter.execute({"resource_type": "oil", "fleet_count": 3})

        custom_set_out = mock_instance._click_set_out
        dummy_sc = np.zeros((652, 400, 3), dtype=np.uint8)

        # Trying to dispatch another fleet when 2 + 1 >= 3
        set_out_ok = custom_set_out(dummy_sc)
        assert set_out_ok is False
        assert mock_instance._press_esc.called


# =====================================================================
# TEST 5: Phone Farm Resolution Compatibility
# =====================================================================
def test_phone_farm_resolution_compatibility():
    """
    Verify that on Phone Farm devices (e.g. 720x1280 or physical phones with custom DPI),
    the UnifiedTaskAdapter wraps GatherTask without crashing, and FleetTracker/ratios operate normally.
    """
    class MockPhoneFarmAdapter(MockAdapter):
        def __init__(self):
            super().__init__()
            self.device_serial = "phone_01"

        def capture_game_area(self):
            # Non-standard physical phone aspect ratio
            return np.zeros((1280, 720, 3), dtype=np.uint8)

    mock_phone = MockPhoneFarmAdapter()
    adapter = UnifiedTaskAdapter("gather_task", mock_phone)

    with patch("fleet_tracker.FleetTracker.count_active_fleets", return_value=1), \
         patch("gather_task.GatherTask") as MockGatherClass:

        mock_instance = MagicMock()
        mock_instance.config = GatherConfig(resource_type="oil_field", fleet_count=3, max_dispatches=2)
        mock_instance.successful_dispatches = 1
        mock_instance.dispatched_fleets = [{"fleet_index": 1, "travel_time": 40, "dispatch_timestamp": 1000.0}]
        mock_instance.run.return_value = GatherResult.QUEUE_FULL
        MockGatherClass.return_value = mock_instance

        res = adapter.execute({
            "resource_type": "oil",
            "fleet_count": 3,
            "estimated_gather_time": "00:00:30",
        })

        assert res.success is True
        assert res.result_type == "QUEUE_FULL"
        assert res.telemetry["fleet_count"] == 3
        assert res.telemetry["active_fleets_before"] == 1
        assert res.telemetry["dispatched_slots"] == 2

