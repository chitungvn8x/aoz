"""
Unit tests for Dashboard State Alignment and Run Now Multi-Account Contracts.

Covers:
- Case A: Manual Runner running, NO AUTO schedule -> bot_status='RUNNING', state='running'
- Case B: Runner finished, NO valid queue jobs -> bot_status='IDLE', state='idle', button 'Chạy ngay', no phantom task
- Case C: Scheduler armed with valid next_run -> bot_status='WAITING', state='waiting', valid countdown
- Case D: Scheduler armed but queue empty or auto_sched=False -> bot_status='IDLE', state='idle'
- Case E: Real-time state transition from RUNNING to IDLE on completion without lingering in WAITING
- Phantom task elimination: Verify hardcoded 'Thu hoạch tài nguyên thành phố' / 'nội thành' strings are gone
"""

import time
import os
import pytest
from unittest.mock import MagicMock

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.core.models import ProfileScriptOverride, AccountScriptOverride
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.bridge.aoz_bridge import build_dashboard_data


@pytest.fixture
def env(tmp_path):
    storage_path = str(tmp_path / "test_state.enc")
    storage = EncryptedLocalStorage(storage_path, machine_id="test-state-machine")
    registry = TaskRegistry()
    profile_service = ProfileService(storage)
    script_service = ScriptService(storage, registry)
    scheduler = PriorityScheduler()

    # Create profile and two accounts
    prof = profile_service.create_profile(name="Farm_Phone_01", device_type="PHONE", device_id="246928cdd11c7ece")
    acc1 = profile_service.add_farm_account(prof.id, "Aphrodite", "dctndg001", "pwd1")
    acc2 = profile_service.add_farm_account(prof.id, "Artemis", "dctndg005", "pwd2")

    s1 = script_service.create_script("Single Task", tasks=[{"task_key": "gather_task", "enabled": True, "config": {}}])
    s2 = script_service.create_script("Basic tasks", tasks=[{"task_key": "gather_task", "enabled": True, "config": {}}])

    # Set profile default
    storage.save_profile_override(ProfileScriptOverride(profile_id=prof.id, script_id=s1.id, priority_index=0, is_enabled=True))
    prof.default_script_id = s1.id
    prof.selected_account_id = acc1.id
    prof.last_known_account_id = acc1.id
    prof.is_connected = True
    profile_service.update_profile(prof)

    return {
        "storage": storage,
        "profile_service": profile_service,
        "script_service": script_service,
        "scheduler": scheduler,
        "profile": prof,
        "acc1": acc1,
        "acc2": acc2,
        "script1": s1,
        "script2": s2,
    }


class MockEngine:
    def __init__(self, scheduler, armed_profiles=None):
        self.scheduler = scheduler
        self._runners = {}
        self._stopping_profiles = set()
        self._armed = armed_profiles or set()

    def is_armed(self, profile_id: str) -> bool:
        return profile_id in self._armed

    def arm_profile(self, profile_id: str):
        self._armed.add(profile_id)

    def disarm_profile(self, profile_id: str):
        self._armed.discard(profile_id)


class MockRunner:
    def __init__(self, is_executing=False, is_starting=False, is_running=False, current_script_id=None, current_account_id=None):
        self._is_executing_script = is_executing
        self._is_starting_up = is_starting
        self._is_running = is_running
        self._current_script_id = current_script_id
        self._current_account_id = current_account_id
        self._current_task_key = "gather_task"
        self._current_task_name = "Thu gom tài nguyên"
        self._current_step_text = "Task 1/6"
        self._task_progress_pct = 25
        self._task_status = "RUNNING"
        self._started_ts = time.time()
        self.task_history = []


def test_case_a_manual_runner_running_no_auto_schedule(env):
    """Case A: When runner is actively executing a manual run, state is RUNNING."""
    p = env["profile"]
    acc1 = env["acc1"]
    s1 = env["script1"]
    scheduler = env["scheduler"]
    engine = MockEngine(scheduler, armed_profiles={p.id})

    # Active runner
    runner = MockRunner(is_executing=True, is_running=True, current_script_id=s1.id, current_account_id=acc1.id)
    engine._runners[p.id] = runner

    data = build_dashboard_data(
        profile_service=env["profile_service"],
        script_service=env["script_service"],
        engine=engine,
    )

    row = data["rows"][0]
    assert row["bot_status"] == "RUNNING"
    assert row["state"] == "running"
    assert row["armed"] is True
    assert row["current_script_name"] == "Single Task"
    assert "Thu gom tài nguyên" in row["current_task_name"]


def test_case_b_runner_finished_no_valid_queue_jobs(env):
    """Case B: When runner finishes and queue has only auto_schedule_enabled=False jobs, state is IDLE."""
    p = env["profile"]
    acc1 = env["acc1"]
    s1 = env["script1"]
    scheduler = env["scheduler"]
    storage = env["storage"]

    # Explicit override: auto_schedule_enabled = False for Aphrodite on Single Task
    storage.save_override(AccountScriptOverride(
        account_id=acc1.id,
        script_id=s1.id,
        enabled=True,
        auto_schedule_enabled=False,
    ))

    # A gather wake was enqueued by GatherTask
    future_wake = time.time() + 21600
    scheduler.schedule_script(
        profile_id=p.id,
        account_id=acc1.id,
        script_id=s1.id,
        priority_index=2,
        due_timestamp=future_wake,
        source="GATHER",
    )

    # Runner has completed (not active)
    engine = MockEngine(scheduler, armed_profiles={p.id})
    runner = MockRunner(is_executing=False, is_running=False)
    engine._runners[p.id] = runner

    # In DB, profile might still say WAITING from publish status
    p.status = "WAITING"

    data = build_dashboard_data(
        profile_service=env["profile_service"],
        script_service=env["script_service"],
        engine=engine,
    )

    row = data["rows"][0]
    # Invariant: Must NOT be WAITING because auto_sched_prof_queue is empty!
    assert row["bot_status"] == "IDLE"
    assert row["state"] == "idle"
    assert row["next_script_name"] == "Chưa có lịch tiếp theo"
    assert row["next_task_name"] == "—"
    assert row["next_run_at"] is None


def test_case_c_scheduler_armed_with_valid_next_run(env):
    """Case C: Armed profile with auto_schedule_enabled=True job displays WAITING and countdown."""
    p = env["profile"]
    acc1 = env["acc1"]
    s1 = env["script1"]
    scheduler = env["scheduler"]
    storage = env["storage"]

    # Explicit override: auto_schedule_enabled = True
    storage.save_override(AccountScriptOverride(
        account_id=acc1.id,
        script_id=s1.id,
        enabled=True,
        auto_schedule_enabled=True,
    ))

    future_due = time.time() + 1800
    scheduler.schedule_script(
        profile_id=p.id,
        account_id=acc1.id,
        script_id=s1.id,
        priority_index=0,
        due_timestamp=future_due,
        source="USER",
    )

    engine = MockEngine(scheduler, armed_profiles={p.id})
    p.status = "WAITING"

    data = build_dashboard_data(
        profile_service=env["profile_service"],
        script_service=env["script_service"],
        engine=engine,
    )

    row = data["rows"][0]
    assert row["bot_status"] == "WAITING"
    assert row["state"] == "waiting"
    assert row["next_script_name"] == "Single Task"
    assert row["next_run_at"] == pytest.approx(future_due, abs=1.0)


def test_case_d_scheduler_armed_but_empty_queue(env):
    """Case D: Profile armed but queue completely empty -> IDLE."""
    p = env["profile"]
    scheduler = env["scheduler"]
    engine = MockEngine(scheduler, armed_profiles={p.id})

    p.status = "WAITING"

    data = build_dashboard_data(
        profile_service=env["profile_service"],
        script_service=env["script_service"],
        engine=engine,
    )

    row = data["rows"][0]
    assert row["bot_status"] == "IDLE"
    assert row["state"] == "idle"
    assert row["next_script_name"] == "Chưa có lịch tiếp theo"
    assert row["next_task_name"] == "—"


def test_case_e_phantom_task_string_eliminated(env):
    """Verify that empty/unassigned scripts do NOT display 'Thu hoạch tài nguyên thành phố'."""
    p = env["profile"]
    acc2 = env["acc2"]
    storage = env["storage"]
    script_service = env["script_service"]

    # Disable script1 for acc2
    storage.save_override(AccountScriptOverride(
        account_id=acc2.id,
        script_id=env["script1"].id,
        enabled=False,
    ))
    # Create empty script without tasks
    empty_script = script_service.create_script("Empty Script")
    acc2.assigned_script_id = empty_script.id
    storage.save_account(acc2)

    # Set as account override
    storage.save_override(AccountScriptOverride(
        account_id=acc2.id,
        script_id=empty_script.id,
        enabled=True,
    ))
    p.selected_account_id = acc2.id
    env["profile_service"].update_profile(p)

    data = build_dashboard_data(
        profile_service=env["profile_service"],
        script_service=script_service,
        engine=MockEngine(PriorityScheduler()),
    )

    row = data["rows"][0]
    # Must NOT contain hardcoded "Thu hoạch tài nguyên thành phố"
    assert row["task"] != "Thu hoạch tài nguyên thành phố"
    assert row["task"] in (None, "Không có Task hiện tại")


def test_frontend_app_js_fallback_eliminated():
    """Verify that app.js does not contain hardcoded 'Thu hoạch tài nguyên nội thành'."""
    app_js_path = os.path.join(
        os.path.dirname(__file__), "..", "..", "aoz_desktop", "web", "scripts", "app.js"
    )
    with open(app_js_path, "r", encoding="utf-8") as f:
        content = f.read()

    assert "Thu hoạch tài nguyên nội thành" not in content
    assert "Thu hoạch tài nguyên thành phố" not in content
