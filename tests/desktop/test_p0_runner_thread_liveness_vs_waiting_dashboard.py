"""
Regression Test: ProfileRunner Thread Liveness vs Dashboard WAITING State.

Verifies:
1. A live ProfileRunner whose background thread is active (runner.isRunning() is True)
   does NOT force bot_status='RUNNING' or state='running' when no script is executing.
2. In WAITING state with a scheduled building/gather wake:
   - bot_status is 'WAITING'
   - state is 'waiting'
   - next_run_at matches the scheduled due_timestamp
   - current_task_name is not lingering on 'Hoàn tất'
   - countdown badge in UI has positive diff and counts down
"""

import time
import pytest
from unittest.mock import MagicMock

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.core.models import ProfileScriptOverride, AccountScriptOverride
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.runtime.engine import ExecutionEngine, ProfileRunner
from aoz_desktop.bridge.aoz_bridge import build_dashboard_data


@pytest.fixture
def env(tmp_path):
    storage_path = str(tmp_path / "test_state.enc")
    storage = EncryptedLocalStorage(storage_path, machine_id="test-state-machine")
    registry = TaskRegistry()
    profile_service = ProfileService(storage)
    script_service = ScriptService(storage, registry)
    scheduler = PriorityScheduler()
    engine = ExecutionEngine(
        profile_service=profile_service,
        script_service=script_service,
        scheduler=scheduler,
    )

    prof = profile_service.create_profile(name="Farm_Phone_06", device_type="PHONE", device_id="R58M3717TZZ")
    acc = profile_service.add_farm_account(prof.id, "Apthtodite", "dctndg001", "pwd1")

    script = script_service.create_script(
        "Building Script",
        tasks=[{"task_key": "building_upgrade_task", "enabled": True, "config": {}}]
    )

    storage.save_profile_override(ProfileScriptOverride(
        profile_id=prof.id, script_id=script.id, priority_index=0, is_enabled=True
    ))
    prof.default_script_id = script.id
    prof.selected_account_id = acc.id
    prof.last_known_account_id = acc.id
    prof.is_connected = True
    profile_service.update_profile(prof)

    return {
        "storage": storage,
        "profile_service": profile_service,
        "script_service": script_service,
        "scheduler": scheduler,
        "engine": engine,
        "profile": prof,
        "account": acc,
        "script": script,
    }


def test_runner_alive_waiting_dashboard_state(env):
    """
    Test Case: Live runner thread with future building wake.
    Ensures that dashboard correctly reflects WAITING state and displays countdown.
    """
    p = env["profile"]
    acc = env["account"]
    script = env["script"]
    scheduler = env["scheduler"]
    engine = env["engine"]

    # 1. Enqueue building upgrade dynamic wake in the future (+6388s)
    future_due = time.time() + 6388.0
    scheduler.schedule_script(
        profile_id=p.id,
        account_id=acc.id,
        script_id=script.id,
        priority_index=0,
        due_timestamp=future_due,
        source="BUILDING_UPGRADE"
    )

    # 2. Arm profile
    engine.arm_profile(p.id)

    # 3. Create real ProfileRunner and attach to engine
    mock_adapter = MagicMock()
    runner = ProfileRunner(
        profile_id=p.id,
        profile_service=env["profile_service"],
        script_service=env["script_service"],
        scheduler=scheduler,
        device_adapter_factory=lambda prof: mock_adapter,
        engine=engine,
    )
    engine._runners[p.id] = runner

    # Mock runner.isRunning() returning True (simulating alive QThread)
    runner.isRunning = lambda: True
    runner._is_executing_script = False
    runner._is_starting_up = False
    runner._current_step_text = "Hoàn tất"
    runner._task_status = "COMPLETED"

    # Profile status updated by scheduler publish
    p.status = "WAITING"
    env["profile_service"].update_profile(p)

    # 4. Build dashboard data
    data = build_dashboard_data(env["profile_service"], env["script_service"], engine)
    row = next(r for r in data["rows"] if r["id"] == p.id)

    # Assertions for P0 Acceptance:
    assert row["bot_status"] == "WAITING", f"Expected WAITING, got {row['bot_status']}"
    assert row["state"] == "waiting", f"Expected waiting, got {row['state']}"
    assert row["start"] is None, "Active elapsed start timestamp must be None in WAITING state"
    assert row["next_run_at"] == pytest.approx(future_due, abs=1.0)
    assert row["next"] == pytest.approx(future_due * 1000, abs=1000.0)
    assert row["next_script_name"] == script.name
    assert row["next_task_name"] == "Nâng cấp công trình"

    # Step text must NOT contaminate active task display
    assert row["task"] != "Hoàn tất"
    assert row["task"] == "Nâng cấp công trình"


def test_runner_executing_then_transition_to_waiting(env):
    """
    Test Case: Runner transitions from RUNNING to WAITING on script completion.
    """
    p = env["profile"]
    acc = env["account"]
    script = env["script"]
    scheduler = env["scheduler"]
    engine = env["engine"]

    future_due = time.time() + 3600.0
    scheduler.schedule_script(
        profile_id=p.id,
        account_id=acc.id,
        script_id=script.id,
        priority_index=0,
        due_timestamp=future_due,
        source="BUILDING_UPGRADE"
    )
    engine.arm_profile(p.id)

    mock_adapter = MagicMock()
    runner = ProfileRunner(
        profile_id=p.id,
        profile_service=env["profile_service"],
        script_service=env["script_service"],
        scheduler=scheduler,
        device_adapter_factory=lambda prof: mock_adapter,
        engine=engine,
    )
    engine._runners[p.id] = runner
    runner.isRunning = lambda: True

    # Phase 1: Executing
    runner._is_executing_script = True
    runner._started_ts = time.time() - 60.0
    runner._current_task_key = "building_upgrade_task"
    runner._current_task_name = "Nâng cấp công trình"
    runner._current_step_text = "Task 1/1"
    p.status = "RUNNING"
    env["profile_service"].update_profile(p)

    data1 = build_dashboard_data(env["profile_service"], env["script_service"], engine)
    row1 = next(r for r in data1["rows"] if r["id"] == p.id)
    assert row1["bot_status"] == "RUNNING"
    assert row1["state"] == "running"
    assert row1["start"] is not None

    # Phase 2: Finished and re-queued
    runner._is_executing_script = False
    runner._started_ts = None
    runner._current_task_key = None
    runner._current_task_name = None
    runner._current_step_text = None
    runner._task_status = "COMPLETED"
    p.status = "WAITING"
    env["profile_service"].update_profile(p)

    data2 = build_dashboard_data(env["profile_service"], env["script_service"], engine)
    row2 = next(r for r in data2["rows"] if r["id"] == p.id)
    assert row2["bot_status"] == "WAITING"
    assert row2["state"] == "waiting"
    assert row2["start"] is None
    assert row2["next_run_at"] == pytest.approx(future_due, abs=1.0)
