import time
from unittest.mock import MagicMock, patch

import pytest

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_adapter import TaskExecutionResult, UnifiedTaskAdapter
from aoz_desktop.runtime.engine import ExecutionEngine, ProfileRunner
from aoz_desktop.runtime.profile_startup_orchestrator import StartupResult
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService


@pytest.fixture
def disarmed_env(tmp_path):
    storage = EncryptedLocalStorage(
        storage_path=tmp_path / "run_now_disarmed.enc",
        machine_id="run-now-disarmed-test",
    )
    profile_service = ProfileService(storage)
    script_service = ScriptService(storage)
    scheduler = PriorityScheduler()
    profile = profile_service.create_profile(
        name="Farm_Phone_02",
        device_type="PHONE",
        device_id="offline-test-device",
    )
    account = profile_service.add_farm_account(
        profile.id,
        "Hermes",
        "hermes@test.local",
        "test-only",
    )
    script = script_service.create_script("Single Monster")
    script_service.append_task_to_script(script.id, "monster_task")
    script_service.set_account_auto_schedule_toggle(
        account.id,
        script.id,
        auto_schedule_enabled=False,
    )
    engine = ExecutionEngine(
        profile_service=profile_service,
        script_service=script_service,
        scheduler=scheduler,
    )
    return profile_service, script_service, scheduler, engine, profile, account, script


def _success_result():
    return TaskExecutionResult(
        task_key="monster_task",
        success=True,
        status="COMPLETED",
        result_type="SUCCESS",
        summary="offline test success",
    )


def _wait_until(predicate, timeout=2.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return bool(predicate())


def test_single_run_completion_disarms_and_persists_idle(disarmed_env):
    profile_service, script_service, scheduler, engine, profile, account, script = disarmed_env
    runner = ProfileRunner(
        profile_id=profile.id,
        profile_service=profile_service,
        script_service=script_service,
        scheduler=scheduler,
        engine=engine,
    )
    runner._current_account_id = account.id
    engine.arm_profile(profile.id)
    profile.status = "RUNNING"
    profile_service.update_profile(profile)

    status_events = []
    runner.status_changed.connect(lambda pid, status: status_events.append((pid, status)))

    with patch.object(UnifiedTaskAdapter, "execute", return_value=_success_result()), patch.object(
        profile_service, "update_profile", wraps=profile_service.update_profile
    ) as update_profile:
        runner._execute_script_pipeline(profile, account.id, script.id, -1)

    assert engine.is_armed(profile.id) is False
    assert profile.status == "IDLE"
    assert profile_service.get_profile(profile.id).status == "IDLE"
    assert (profile.id, "IDLE") in status_events
    assert any(call.args[0].status == "IDLE" for call in update_profile.call_args_list)


def test_run_now_wakes_disarmed_runner_executes_manual_item_and_returns_idle(disarmed_env):
    profile_service, script_service, scheduler, engine, profile, account, script = disarmed_env
    adapter = MagicMock()
    startup = MagicMock()
    startup.orchestrate_startup.return_value = StartupResult(
        success=True,
        stage="COMPLETED",
        message="offline ready",
        adapter=adapter,
        account_id=account.id,
    )
    runner = ProfileRunner(
        profile_id=profile.id,
        profile_service=profile_service,
        script_service=script_service,
        scheduler=scheduler,
        startup_orchestrator=startup,
        engine=engine,
    )
    engine._runners[profile.id] = runner

    profile.status = "RUNNING"  # stale state left by the historical defect
    profile_service.update_profile(profile)
    runner.start()
    assert _wait_until(runner.isRunning)
    assert _wait_until(lambda: startup.orchestrate_startup.call_count == 1)
    assert engine.is_armed(profile.id) is False

    try:
        with patch.object(UnifiedTaskAdapter, "execute", return_value=_success_result()) as execute:
            assert engine.run_now(profile.id, script.id, account.id) is True
            assert engine.is_armed(profile.id) is True
            assert _wait_until(lambda: execute.call_count == 1)
            assert _wait_until(lambda: profile_service.get_profile(profile.id).status == "IDLE")

        assert scheduler.has_queued_item(profile.id, account.id, script.id) is False
        assert engine.is_armed(profile.id) is False
        assert profile_service.get_profile(profile.id).status == "IDLE"
    finally:
        runner.request_stop()
        runner.wait(2000)

