"""Mock end-to-end coverage for desktop scheduler orchestration.

The tests keep the production scheduler and ProfileRunner pipeline intact while
mocking device vision, account switching, and gameplay task execution.
"""

import os
import tempfile
import time
from unittest.mock import MagicMock

import pytest

import entry_recovery
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_adapter import TaskExecutionResult
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.runtime import engine as engine_module
from aoz_desktop.runtime.engine import ProfileRunner, get_profile_blocked_reason
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService


@pytest.fixture
def orchestration_environment(qapp):
    with tempfile.TemporaryDirectory() as tmpdir:
        storage = EncryptedLocalStorage(
            os.path.join(tmpdir, "scheduler-e2e.enc"),
            machine_id="scheduler-e2e-machine",
        )
        profiles = ProfileService(storage)
        scripts = ScriptService(storage, TaskRegistry())
        scheduler = PriorityScheduler()

        profile = profiles.create_profile(
            name="E2E Phone", device_type="PHONE", device_id="e2e-phone-01"
        )
        profile.status = "READY"
        profiles.update_profile(profile)
        account_1 = profiles.add_farm_account(
            profile.id, "Account 1", "account1@example.test", "secret-1"
        )
        account_2 = profiles.add_farm_account(
            profile.id, "Account 2", "account2@example.test", "secret-2"
        )

        script_1 = scripts.create_script(
            "Morning", schedule_config={"interval_minutes": 30}
        )
        scripts.append_task_to_script(script_1.id, "quest_task")
        scripts.append_task_to_script(script_1.id, "read_email_task")
        script_2 = scripts.create_script(
            "City", schedule_config={"interval_minutes": 45}
        )
        scripts.append_task_to_script(script_2.id, "city_harvest_task")

        profiles.set_profile_script_toggle(profile.id, script_1.id, True, 0)
        profiles.set_profile_script_toggle(profile.id, script_2.id, True, 1)
        for account in (account_1, account_2):
            scripts.set_account_script_toggle(account.id, script_1.id, True, 0)
            scripts.set_account_script_toggle(account.id, script_2.id, True, 1)

        yield {
            "storage": storage,
            "profiles": profiles,
            "scripts": scripts,
            "scheduler": scheduler,
            "profile": profile,
            "accounts": (account_1, account_2),
            "scripts_by_order": (script_1, script_2),
        }


def _make_runner(env):
    runner = ProfileRunner(
        profile_id=env["profile"].id,
        profile_service=env["profiles"],
        script_service=env["scripts"],
        scheduler=env["scheduler"],
        device_adapter_factory=lambda _profile: object(),
    )
    runner._device_adapter = object()
    runner._resource_safe_point = lambda *_args, **_kwargs: None
    runner.engine = MagicMock()
    runner.engine.is_armed.return_value = True
    return runner


def test_complete_multi_account_multi_script_orchestration(
    orchestration_environment, monkeypatch
):
    env = orchestration_environment
    scheduler = env["scheduler"]
    profile = env["profile"]
    account_1, account_2 = env["accounts"]
    script_1, script_2 = env["scripts_by_order"]
    due_at = time.time() + 60.0

    for account in (account_1, account_2):
        scheduler.schedule_script(
            profile.id, account.id, script_1.id, 0, due_at, "USER"
        )
        scheduler.schedule_script(
            profile.id, account.id, script_2.id, 1, due_at, "USER"
        )

    # Nothing dispatches before the due timestamp.
    assert scheduler.pop_due_script(profile.id, current_time=due_at - 0.001) is None

    recovery_checks = []

    class MockEntryRecovery:
        def __init__(self, *_args, **_kwargs):
            pass

        def capture_screenshot(self):
            return object()

        def detect_state(self, _screen):
            recovery_checks.append("MAIN_CITY")
            return entry_recovery.EntryState.MAIN_CITY, 1.0

        def is_modal_container_confirmed(self, _screen):
            return False, ""

        def safe_return_to_target(self, target_state, **_kwargs):
            return True, target_state, "MOCK_RECOVERED"

    class MockTaskAdapter:
        def __init__(self, task_key, **_kwargs):
            self.task_key = task_key

        def execute(self, _config):
            return TaskExecutionResult(
                task_key=self.task_key,
                success=True,
                status="COMPLETED",
                result_type="SUCCESS",
                summary=f"{self.task_key} completed",
                elapsed_seconds=0.01,
                telemetry={"mock": True, "task_key": self.task_key},
            )

    monkeypatch.setattr(entry_recovery, "EntryRecovery", MockEntryRecovery)
    monkeypatch.setattr(engine_module, "UnifiedTaskAdapter", MockTaskAdapter)

    runner = _make_runner(env)
    switch_confirmations = []

    def confirm_account_switch(_profile, account_id):
        switch_confirmations.append(account_id)
        runner._current_account_id = account_id
        return True

    runner._switch_to_account_if_needed = confirm_account_switch

    dispatched = []
    for _ in range(4):
        item = scheduler.pop_due_script(profile.id, current_time=due_at)
        assert item is not None
        dispatched.append((item.account_id, item.script_id))
        assert runner._execute_script_pipeline_locked(
            profile, item.account_id, item.script_id, item.priority_index
        ) is True

    # Script priority is exhausted for one account before moving to the next.
    assert dispatched == [
        (account_1.id, script_1.id),
        (account_1.id, script_2.id),
        (account_2.id, script_1.id),
        (account_2.id, script_2.id),
    ]
    assert switch_confirmations == [item[0] for item in dispatched]

    # EntryRecovery verified every task boundary and structured task results
    # propagated into runner history and script-level completion results.
    assert len(recovery_checks) == 12  # entry + exit for six task executions
    assert [item["task_key"] for item in runner.task_history] == [
        "quest_task", "read_email_task", "city_harvest_task",
        "quest_task", "read_email_task", "city_harvest_task",
    ]
    assert all(item["result_type"] == "SUCCESS" for item in runner.task_history)
    assert all(item["telemetry"]["mock"] is True for item in runner.task_history)
    assert len(runner.script_history) == 4
    assert all(item["status"] == "COMPLETED" for item in runner.script_history)

    # Completion schedules exactly one future run for every account/script.
    assert len(scheduler._queue) == 4
    assert all(item.due_timestamp > time.time() for item in scheduler._queue)
    assert scheduler.pop_due_script(profile.id, current_time=time.time()) is None


def test_account_switch_failure_is_fail_closed(orchestration_environment):
    env = orchestration_environment
    profile = env["profile"]
    account = env["accounts"][0]
    script = env["scripts_by_order"][0]
    runner = _make_runner(env)
    runner._switch_to_account_if_needed = lambda *_args: False
    runner._execute_single_task_with_recovery = MagicMock(
        side_effect=AssertionError("gameplay task must not run after switch failure")
    )

    result = runner._execute_script_pipeline_locked(
        profile, account.id, script.id, priority_index=0
    )

    assert result is None
    assert env["profiles"].get_profile(profile.id).status == "BLOCKED"
    assert "[ERR_ACCOUNT_SWITCH_FAILED]" in get_profile_blocked_reason(profile.id)
    runner._execute_single_task_with_recovery.assert_not_called()


def test_restart_recovery_deduplicates_pending_dispatch(orchestration_environment):
    env = orchestration_environment
    scheduler = env["scheduler"]
    profile = env["profile"]
    account = env["accounts"][0]
    script = env["scripts_by_order"][0]
    due_at = time.time() + 5.0

    # Startup recovery may discover the same logical pending work again. The
    # production scheduler replaces it rather than creating a second dispatch.
    scheduler.schedule_script(profile.id, account.id, script.id, 0, due_at, "USER")
    _make_runner(env)
    scheduler.schedule_script(profile.id, account.id, script.id, 0, due_at, "USER")

    matches = [
        item for item in scheduler._queue
        if (item.profile_id, item.account_id, item.script_id)
        == (profile.id, account.id, script.id)
    ]
    assert len(matches) == 1
    assert scheduler.pop_due_script(profile.id, current_time=due_at) is not None
    assert scheduler.pop_due_script(profile.id, current_time=due_at) is None
