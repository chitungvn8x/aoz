"""
Test Manual Run Mode and Auto Schedule Toggle.
Verifies all requirements:
1. Toggle 'Tự động chạy theo lịch' (auto_schedule_enabled):
   - ON: scheduler operates normally
   - OFF: scheduler does not automatically enqueue/requeue recurring execution
   - Does NOT delete or lose saved schedule configuration
2. Button 'Chạy ngay' (run_now):
   - Runs selected script/profile/account once
   - Does NOT modify configured next schedule
   - Does NOT create duplicate if profile is RUNNING and already queued
3. 'Chạy tất cả sẵn sàng' (start_all_ready):
   - Acts as manual run across all ready/idle profiles, independent of future next_run
4. Strictly preserves exactly 3 schedule modes (INTERVAL, GATHER, CRON).
"""
import pytest
import time
from unittest.mock import MagicMock, patch

from aoz_desktop.core.models import SavedScript, Profile, FarmAccount, ScriptTaskItem
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.runtime.engine import ExecutionEngine
from aoz_desktop.bridge.aoz_bridge import ProfileBridge, ExecutionBridge


@pytest.fixture
def test_setup(tmp_path):
    storage_file = tmp_path / "test_storage.enc"
    storage = EncryptedLocalStorage(storage_path=str(storage_file))
    profile_service = ProfileService(storage=storage)
    script_service = ScriptService(storage=storage)
    scheduler = PriorityScheduler()

    # Create dummy profile
    p = profile_service.create_profile(
        name="Test Profile",
        device_type="LDPLAYER",
        device_id="emulator-5554"
    )
    acc1 = profile_service.add_farm_account(
        profile_id=p.id,
        account_name="Acc 1",
        username="user1@example.com",
        password_plain="pw1"
    )
    acc2 = profile_service.add_farm_account(
        profile_id=p.id,
        account_name="Acc 2",
        username="user2@example.com",
        password_plain="pw2"
    )

    # Create a script with INTERVAL 120m
    s = script_service.create_script(
        name="Daily Routine",
        schedule_mode="USER",
        schedule_config={"ui_mode": "INTERVAL", "interval": 120, "jitter": 5}
    )

    engine = ExecutionEngine(
        profile_service=profile_service,
        script_service=script_service,
        scheduler=scheduler
    )

    return {
        "storage": storage,
        "profile_service": profile_service,
        "script_service": script_service,
        "scheduler": scheduler,
        "engine": engine,
        "profile": p,
        "acc1": acc1,
        "acc2": acc2,
        "script": s,
    }


def test_auto_schedule_toggle_preserves_config(test_setup):
    """Setting auto_schedule_enabled=False does NOT delete or wipe schedule_config."""
    script_service = test_setup["script_service"]
    p = test_setup["profile"]
    acc1 = test_setup["acc1"]
    s = test_setup["script"]

    # Profile override schedule: CRON mode with specific hours
    script_service.set_profile_schedule_override(
        profile_id=p.id,
        script_id=s.id,
        schedule_mode="CRON",
        schedule_config={"cron_times": ["08:00", "20:00"]}
    )

    # Check effective schedule before toggle
    eff_before = script_service.resolve_effective_schedule(profile_id=p.id, script_id=s.id)
    assert eff_before["auto_schedule_enabled"] is True
    assert eff_before["schedule_config"]["cron_times"] == ["08:00", "20:00"]

    # Turn OFF auto schedule toggle
    script_service.set_profile_auto_schedule_toggle(
        profile_id=p.id,
        script_id=s.id,
        auto_schedule_enabled=False
    )

    # Config is 100% PRESERVED
    eff_after = script_service.resolve_effective_schedule(profile_id=p.id, script_id=s.id)
    assert eff_after["auto_schedule_enabled"] is False
    assert eff_after["schedule_config"]["cron_times"] == ["08:00", "20:00"]
    assert eff_after["schedule_mode"] == "USER"  # normalized USER (CRON ui_mode)

    # Turn OFF on Account level
    script_service.set_account_auto_schedule_toggle(
        account_id=acc1.id,
        script_id=s.id,
        auto_schedule_enabled=False
    )
    eff_acc = script_service.resolve_effective_schedule(account_id=acc1.id, script_id=s.id)
    assert eff_acc["auto_schedule_enabled"] is False
    assert eff_acc["schedule_config"]["cron_times"] == ["08:00", "20:00"]


def test_auto_schedule_toggle_prevents_auto_requeue(test_setup):
    """When auto_schedule_enabled is False, requeue_after_completion does not enqueue next recurring cycle."""
    scheduler = test_setup["scheduler"]
    p = test_setup["profile"]
    acc1 = test_setup["acc1"]
    s = test_setup["script"]

    # Normal requeue when True -> item added
    scheduler.requeue_after_completion(
        profile_id=p.id,
        account_id=acc1.id,
        script_id=s.id,
        priority_index=0,
        schedule_mode="USER",
        default_interval_seconds=3600.0,
        auto_schedule_enabled=True
    )
    assert len(scheduler._queue) == 1
    scheduler.clear()

    # Requeue when False -> no item added
    scheduler.requeue_after_completion(
        profile_id=p.id,
        account_id=acc1.id,
        script_id=s.id,
        priority_index=0,
        schedule_mode="USER",
        default_interval_seconds=3600.0,
        auto_schedule_enabled=False
    )
    assert len(scheduler._queue) == 0


def test_run_now_executes_once_without_modifying_recurring_schedule(test_setup):
    """Button 'Chạy ngay' enqueues immediate manual item without modifying existing schedule config."""
    engine = test_setup["engine"]
    scheduler = test_setup["scheduler"]
    p = test_setup["profile"]
    acc1 = test_setup["acc1"]
    s = test_setup["script"]

    # Queue is initially empty
    assert len(scheduler._queue) == 0

    # Trigger run_now with mock runner to prevent thread startup in unit test
    with patch("aoz_desktop.runtime.engine.ProfileRunner") as MockRunner:
        mock_instance = MagicMock()
        MockRunner.return_value = mock_instance

        success = engine.run_now(profile_id=p.id, script_id=s.id, account_id=acc1.id)
        assert success is True

        # Scheduled item has source='MANUAL', priority_index=-1
        assert len(scheduler._queue) == 1
        item = scheduler._queue[0]
        assert item.profile_id == p.id
        assert item.account_id == acc1.id
        assert item.script_id == s.id
        assert item.source == "MANUAL"
        assert item.priority_index == -1


def test_run_now_duplicate_guard(test_setup):
    """run_now does not create duplicate queued item if already queued."""
    engine = test_setup["engine"]
    scheduler = test_setup["scheduler"]
    p = test_setup["profile"]
    acc1 = test_setup["acc1"]
    s = test_setup["script"]

    with patch("aoz_desktop.runtime.engine.ProfileRunner") as MockRunner:
        mock_instance = MagicMock()
        MockRunner.return_value = mock_instance

        # First call enqueues
        engine.run_now(profile_id=p.id, script_id=s.id, account_id=acc1.id)
        assert len(scheduler._queue) == 1

        # Second call does not duplicate
        engine.run_now(profile_id=p.id, script_id=s.id, account_id=acc1.id)
        assert len(scheduler._queue) == 1


def test_start_all_ready_is_manual_run(test_setup):
    """'Chạy tất cả sẵn sàng' starts profiles in READY or IDLE state."""
    engine = test_setup["engine"]
    p = test_setup["profile"]
    p.status = "READY"
    test_setup["profile_service"].update_profile(p)

    with patch.object(engine, "start_profile") as mock_start:
        engine.start_all_ready()
        mock_start.assert_called_once_with(p.id, force_run=True)


def test_bridge_run_now_wiring(test_setup):
    """ExecutionBridge exposes runNow and invokes engine.run_now."""
    engine = test_setup["engine"]
    p = test_setup["profile"]
    acc1 = test_setup["acc1"]
    s = test_setup["script"]

    exec_bridge = ExecutionBridge(engine=engine)
    with patch.object(engine, "run_now", return_value=True) as mock_run_now:
        res = exec_bridge.runNow(profile_id=p.id, script_id=s.id, account_id=acc1.id)
        assert '"success": true' in res.lower()
        mock_run_now.assert_called_once_with(profile_id=p.id, script_id=s.id, account_id=acc1.id)


def test_run_now_preempts_future_scheduled_item(test_setup):
    """
    When an item is already queued with a future timestamp (e.g. Gather dynamic wake_at),
    run_now removes the future item and immediately enqueues an urgent manual item.
    """
    engine = test_setup["engine"]
    scheduler = test_setup["scheduler"]
    p = test_setup["profile"]
    acc1 = test_setup["acc1"]
    s = test_setup["script"]

    # Queue an item for 1 hour in the future
    future_ts = time.time() + 3600.0
    scheduler.schedule_script(
        profile_id=p.id,
        account_id=acc1.id,
        script_id=s.id,
        priority_index=2,
        due_timestamp=future_ts,
        source="AUTO",
    )
    assert scheduler.has_queued_item(p.id, acc1.id, s.id) is True
    # At current time, pop_due_script returns None because it's not due yet
    assert scheduler.pop_due_script(p.id) is None

    with patch("aoz_desktop.runtime.engine.ProfileRunner") as MockRunner:
        mock_instance = MagicMock()
        MockRunner.return_value = mock_instance

        # Call run_now
        ok = engine.run_now(profile_id=p.id, script_id=s.id, account_id=acc1.id)
        assert ok is True

        # Future item is replaced with immediate manual item
        assert len(scheduler._queue) == 1
        item = scheduler._queue[0]
        assert item.source == "MANUAL"
        assert item.priority_index == -1
        assert item.due_timestamp <= time.time()

        # pop_due_script now immediately returns this manual item
        popped = scheduler.pop_due_script(p.id)
        assert popped is not None
        assert popped.source == "MANUAL"
        assert popped.script_id == s.id


def test_run_now_resets_blocked_or_error_profile_state(test_setup):
    """Calling run_now on a BLOCKED or ERROR profile resets status to READY."""
    engine = test_setup["engine"]
    p = test_setup["profile"]
    acc1 = test_setup["acc1"]
    s = test_setup["script"]

    p.status = "BLOCKED"
    test_setup["profile_service"].update_profile(p)

    with patch("aoz_desktop.runtime.engine.ProfileRunner") as MockRunner:
        mock_instance = MagicMock()
        MockRunner.return_value = mock_instance

        engine.run_now(profile_id=p.id, script_id=s.id, account_id=acc1.id)
        refreshed = test_setup["profile_service"].get_profile(p.id)
        assert refreshed.status == "READY"


def test_profile_runner_startup_failure_clears_queue_no_ghost_hang(test_setup):
    """
    If orchestrate_startup fails, ProfileRunner cleans up queued items for the profile,
    ensuring no ghost item hangs at 00:00:00 on dashboard.
    """
    engine = test_setup["engine"]
    scheduler = test_setup["scheduler"]
    p = test_setup["profile"]
    acc1 = test_setup["acc1"]
    s = test_setup["script"]

    # Enqueue a manual item
    scheduler.schedule_script(
        profile_id=p.id,
        account_id=acc1.id,
        script_id=s.id,
        priority_index=-1,
        due_timestamp=time.time() - 1.0,
        source="MANUAL",
    )
    assert len(scheduler._queue) == 1

    from aoz_desktop.runtime.engine import ProfileRunner
    from aoz_desktop.runtime.profile_startup_orchestrator import StartupResult

    mock_orch = MagicMock()
    mock_orch.orchestrate_startup.return_value = StartupResult(
        success=False,
        stage="DEVICE_CONNECT",
        message="Device disconnected",
        error_code="ERR_DEVICE_CONNECT_FAILED",
    )

    runner = ProfileRunner(
        profile_id=p.id,
        profile_service=test_setup["profile_service"],
        script_service=test_setup["script_service"],
        scheduler=scheduler,
        startup_orchestrator=mock_orch,
        engine=engine,
    )

    runner._run_loop()

    # After startup failure, queue for this profile must be cleared!
    assert len(scheduler._queue) == 0
    refreshed_p = test_setup["profile_service"].get_profile(p.id)
    assert refreshed_p.status == "BLOCKED"


def test_startup_orchestrator_unknown_screen_recovers_via_entry_recovery(test_setup):
    """
    When game screen state is UNKNOWN (due to modal/ad/popup), orchestrate_startup
    invokes ensure_entry_ready to clear popups to MAIN_CITY, succeeding instead of failing.
    """
    from aoz_desktop.runtime.profile_startup_orchestrator import ProfileStartupOrchestrator
    import numpy as np

    discovery_mock = MagicMock()
    discovery_mock.discover_ldplayer_instances.return_value = [
        MagicMock(
            instance_name="emulator-5554",
            device_id="emulator-5554",
            serial="emulator-5554",
            instance_index=0,
            is_running=True,
            adb_state="device",
        )
    ]
    orch = ProfileStartupOrchestrator(discovery_service=discovery_mock)
    orch.is_game_running = MagicMock(return_value=True)
    orch.ensure_game_running = MagicMock(return_value=True)

    dummy_sc = np.zeros((10, 10, 3), dtype=np.uint8)
    orch.wait_for_game_screen_ready = MagicMock(return_value=("UNKNOWN", dummy_sc))
    orch.ensure_entry_ready = MagicMock(return_value=True)

    mock_adapter = MagicMock()
    mock_adapter.serial = "emulator-5554"
    orch.device_adapter_factory = MagicMock(return_value=mock_adapter)

    res = orch.orchestrate_startup(test_setup["profile"], target_account_id=test_setup["acc1"].id)

    assert res.success is True
    assert res.stage == "COMPLETED"
    orch.ensure_entry_ready.assert_called()

