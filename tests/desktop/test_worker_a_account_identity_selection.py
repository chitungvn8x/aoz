"""
Unit and integration tests for Worker A: Account Selection, Identity Proof, and Switch Safety.
Covers TC10, TC11, TC12 root causes:
1. profile_startup_orchestrator honors explicit target_account_id on warm start.
2. In-game account identity verification via player info screen.
3. SwitchAccountTask invoked when active in-game account does not match target.
4. run_now preserves existing recurring items in scheduler queue (Decision 2A).
"""

import time
import pytest
from unittest.mock import MagicMock, patch

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.models import (
    Profile, FarmAccount, SavedScript, ScriptTaskItem, ProfileScriptOverride
)
from aoz_desktop.runtime.scheduler import ScheduledItem
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.profile_startup_orchestrator import ProfileStartupOrchestrator
from aoz_desktop.runtime.engine import ProfileRunner, ExecutionEngine


@pytest.fixture
def worker_a_env(tmp_path):
    storage_path = str(tmp_path / "test_worker_a_storage.enc")
    storage = EncryptedLocalStorage(storage_path=storage_path, machine_id="test-worker-a")
    prof_svc = ProfileService(storage)
    script_svc = ScriptService(storage)

    p1 = Profile(
        id="phone_01",
        name="Farm_Phone_01",
        device_type="PHONE",
        device_id="246928cdd11c7ece",
        resolution="1080x2280",
        dpi=420,
        last_known_account_id="acc_a1",
        selected_account_id="acc_a3",
    )
    storage.save_profile(p1)

    a1 = FarmAccount(
        id="acc_a1",
        profile_id="phone_01",
        account_name="Aphrodite",
        username="user_aphrodite",
        encrypted_password=storage.encrypt_password("pw1"),
    )
    a2 = FarmAccount(
        id="acc_a2",
        profile_id="phone_01",
        account_name="Hermes",
        username="user_hermes",
        encrypted_password=storage.encrypt_password("pw2"),
    )
    a3 = FarmAccount(
        id="acc_a3",
        profile_id="phone_01",
        account_name="Ares",
        username="user_ares",
        encrypted_password=storage.encrypt_password("pw3"),
    )
    storage.save_account(a1)
    storage.save_account(a2)
    storage.save_account(a3)

    sc = SavedScript(
        id="script_daily",
        name="Daily Tasks",
        tasks=[ScriptTaskItem(task_key="harvest_task", enabled=True)],
        auto_schedule_enabled=True,
    )
    storage.save_script(sc)
    storage.save_profile_override(ProfileScriptOverride(profile_id="phone_01", script_id="script_daily", enabled=True))

    return {
        "storage": storage,
        "prof_svc": prof_svc,
        "script_svc": script_svc,
        "profile": p1,
        "accounts": [a1, a2, a3],
        "script": sc,
    }


def test_startup_orchestrator_honors_explicit_target_account(worker_a_env):
    """TC10: When target_account_id is explicitly passed (A3 Ares), orchestrator must not force last_known_account_id (A1)."""
    storage = worker_a_env["storage"]
    prof_svc = worker_a_env["prof_svc"]

    mock_adapter = MagicMock()
    mock_adapter.connect.return_value = True

    orch = ProfileStartupOrchestrator(
        storage=storage,
        profile_service=prof_svc,
        device_adapter_factory=lambda prof: mock_adapter,
        wait_screen_ready_timeout_s=1.0,
    )

    with patch.object(orch, "ensure_game_running", return_value=True), \
         patch.object(orch, "wait_for_game_screen_ready", return_value=(True, "IN_GAME")):
        res = orch.orchestrate_startup(
            profile=worker_a_env["profile"],
            adapter=mock_adapter,
            target_account_id="acc_a3",
            require_main_city=False,
        )
        assert res.success is True
        assert res.account_id == "acc_a3", f"Expected acc_a3, got {res.account_id}"


def test_switch_to_account_verifies_in_game_identity(worker_a_env):
    """TC12: When game is logged into A3, but target is A1, runner must verify in-game identity and initiate switch."""
    storage = worker_a_env["storage"]
    prof_svc = worker_a_env["prof_svc"]
    script_svc = worker_a_env["script_svc"]

    mock_engine = MagicMock()
    mock_engine.scheduler = MagicMock()

    runner = ProfileRunner(
        profile_id="phone_01",
        profile_service=prof_svc,
        script_service=script_svc,
        scheduler=mock_engine.scheduler,
        engine=mock_engine,
    )
    runner._device_adapter = MagicMock()

    # Case 1: In-game account is Aphrodite, target is Aphrodite -> verification succeeds, switch bypassed
    with patch.object(runner, "_verify_in_game_account_identity", return_value=True):
        ok = runner._switch_to_account_if_needed(worker_a_env["profile"], "acc_a1")
        assert ok is True
        assert runner._verified_account_id == "acc_a1"

    # Reset verification
    runner._verified_account_id = None

    # Case 2: In-game account is Ares (A3), but target is Aphrodite (A1) -> mismatch detected, calls SwitchAccountTask
    with patch.object(runner, "_verify_in_game_account_identity", return_value=False), \
         patch("switch_account_task.SwitchAccountTask") as MockSwitchTask:
        mock_task_inst = MagicMock()
        mock_task_inst.run.return_value = MagicMock(success=True, summary="Switch OK", error_code="")
        MockSwitchTask.return_value = mock_task_inst

        ok = runner._switch_to_account_if_needed(worker_a_env["profile"], "acc_a1")
        assert ok is True
        assert runner._verified_account_id == "acc_a1"
        assert MockSwitchTask.called


def test_run_now_preserves_existing_recurring_queue_items(worker_a_env):
    """Decision 2A: run_now on A3 must NOT delete existing recurring items for A1 in queue."""
    storage = worker_a_env["storage"]
    prof_svc = worker_a_env["prof_svc"]
    script_svc = worker_a_env["script_svc"]

    engine = ExecutionEngine(
        profile_service=prof_svc,
        script_service=script_svc,
        device_adapter_factory=lambda prof: MagicMock(),
    )

    # Schedule recurring auto item for acc_a1
    now = time.time()
    engine.scheduler.schedule_script(
        profile_id="phone_01",
        account_id="acc_a1",
        script_id="script_daily",
        priority_index=0,
        due_timestamp=now + 120.0,
        source="INTERVAL",
    )
    assert len(engine.scheduler._queue) == 1

    # Call run_now on acc_a3
    with patch.object(engine, "_device_available", return_value=True):
        mock_runner = MagicMock()
        mock_runner._is_executing_script = False
        mock_runner._is_starting_up = False
        mock_runner.isRunning.return_value = True
        mock_runner.wake = MagicMock()
        engine._runners["phone_01"] = mock_runner

        res = engine.run_now(profile_id="phone_01", script_id="script_daily", account_id="acc_a3")
        assert res is True

        # Verify queue still retains the recurring item for acc_a1!
        q = engine.scheduler._queue
        a1_items = [it for it in q if it.account_id == "acc_a1"]
        assert len(a1_items) == 1, "Decision 2A violation: recurring A1 item was removed on Run Now!"
        a3_manual_items = [it for it in q if it.account_id == "acc_a3" and it.source == "MANUAL"]
        assert len(a3_manual_items) == 1, "Expected manual A3 item in queue"
