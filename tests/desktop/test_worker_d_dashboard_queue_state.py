"""
Unit and integration tests for Worker D: Dashboard State, Combobox Retention, and Task Display.
Covers TC09, TC10 UI root causes:
1. build_dashboard_data retains user-selected account in WAITING state (does not overwrite with next_account_id).
2. build_dashboard_data correctly skips disabled tasks when resolving next_task_name.
3. build_dashboard_data does not display stale task_history[-1] as active running task.
4. getAccountEffectiveScripts enforces Parent Assignment OFF -> Child effective OFF.
"""

import time
import pytest
from unittest.mock import MagicMock

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.models import (
    Profile, FarmAccount, SavedScript, ScriptTaskItem,
    ProfileScriptOverride, AccountScriptOverride, TaskConfigOverride
)
from aoz_desktop.runtime.scheduler import ScheduledItem
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.bridge.aoz_bridge import build_dashboard_data, ProfileBridge


@pytest.fixture
def worker_d_env(tmp_path):
    storage_path = str(tmp_path / "test_worker_d_storage.enc")
    storage = EncryptedLocalStorage(storage_path=storage_path, machine_id="test-worker-d")
    prof_svc = ProfileService(storage)
    script_svc = ScriptService(storage)

    p1 = Profile(
        id="phone_01",
        name="Farm_Phone_01",
        device_type="PHONE",
        device_id="246928cdd11c7ece",
        resolution="1080x2280",
        dpi=420,
        is_connected=True,
        last_known_account_id="acc_a1",
        selected_account_id="acc_a3",  # User explicitly selected Ares
    )
    storage.save_profile(p1)

    a1 = FarmAccount(
        id="acc_a1",
        profile_id="phone_01",
        account_name="Aphrodite",
        username="user_aphrodite",
        encrypted_password="pw1",
    )
    a2 = FarmAccount(
        id="acc_a2",
        profile_id="phone_01",
        account_name="Hermes",
        username="user_hermes",
        encrypted_password="pw2",
    )
    a3 = FarmAccount(
        id="acc_a3",
        profile_id="phone_01",
        account_name="Ares",
        username="user_ares",
        encrypted_password="pw3",
    )
    storage.save_account(a1)
    storage.save_account(a2)
    storage.save_account(a3)

    sc = SavedScript(
        id="script_daily",
        name="Daily Tasks",
        tasks=[
            ScriptTaskItem(task_key="harvest_task", enabled=True),
            ScriptTaskItem(task_key="gather_task", enabled=True),
        ],
        auto_schedule_enabled=True,
    )
    storage.save_script(sc)

    return {
        "storage": storage,
        "prof_svc": prof_svc,
        "script_svc": script_svc,
        "profile": p1,
        "accounts": [a1, a2, a3],
        "script": sc,
    }


def test_dashboard_combobox_retains_selected_account_in_waiting_state(worker_d_env):
    """TC10: When bot is WAITING and next_account_id is A1, target_acc must remain A3 if user selected A3."""
    storage = worker_d_env["storage"]
    prof_svc = worker_d_env["prof_svc"]
    script_svc = worker_d_env["script_svc"]

    mock_engine = MagicMock()
    mock_engine.is_armed.return_value = True
    mock_engine.get_active_runners.return_value = {}

    # Next item due in queue is acc_a1 (Aphrodite)
    due_item = ScheduledItem(
        profile_id="phone_01",
        account_id="acc_a1",
        script_id="script_daily",
        priority_index=0,
        due_timestamp=time.time() + 60.0,
        source="INTERVAL",
    )
    mock_engine.scheduler._queue = [due_item]
    mock_engine.scheduler.get_queue.return_value = [due_item]

    data = build_dashboard_data(prof_svc, script_svc, mock_engine)
    row = data["rows"][0]

    assert row["state"] == "waiting"
    assert row["selected_account_id"] == "acc_a3", f"Expected acc_a3, got {row['selected_account_id']}"
    assert row["active_account_name"] == "Ares", f"Expected Ares, got {row['active_account_name']}"


def test_next_task_name_skips_disabled_task(worker_d_env):
    """TC09: When harvest_task is disabled for next account, next_task_name must show gather_task, not harvest_task."""
    storage = worker_d_env["storage"]
    prof_svc = worker_d_env["prof_svc"]
    script_svc = worker_d_env["script_svc"]

    # Disable harvest_task for acc_a1
    storage.save_override(AccountScriptOverride(
        account_id="acc_a1",
        script_id="script_daily",
        task_overrides={
            "harvest_task": TaskConfigOverride(enabled=False),
        }
    ))

    mock_engine = MagicMock()
    mock_engine.is_armed.return_value = True
    mock_engine.get_active_runners.return_value = {}

    due_item = ScheduledItem(
        profile_id="phone_01",
        account_id="acc_a1",
        script_id="script_daily",
        priority_index=0,
        due_timestamp=time.time() + 60.0,
        source="INTERVAL",
    )
    mock_engine.scheduler._queue = [due_item]
    mock_engine.scheduler.get_queue.return_value = [due_item]

    data = build_dashboard_data(prof_svc, script_svc, mock_engine)
    row = data["rows"][0]

    assert row["next_task_name"] != "Thu hoạch tài nguyên", "TC09 bug: next_task displayed disabled task!"
    assert "Thu gom" in row["next_task_name"] or "gather" in row["next_task_name"].lower()


def test_current_task_does_not_display_stale_history_when_idle(worker_d_env):
    """TC09: When runner has completed execution, current_task must not linger as old task."""
    storage = worker_d_env["storage"]
    prof_svc = worker_d_env["prof_svc"]
    script_svc = worker_d_env["script_svc"]

    mock_engine = MagicMock()
    mock_engine.is_armed.return_value = False

    mock_runner = MagicMock()
    mock_runner._is_executing_script = False
    mock_runner._is_starting_up = False
    mock_runner._current_task_key = None
    mock_runner._current_task_name = None
    mock_runner.task_history = [{"task_name": "Thu gom tài nguyên", "success": True}]
    mock_engine.get_active_runners.return_value = {"phone_01": mock_runner}
    mock_engine.scheduler.get_queue.return_value = []

    data = build_dashboard_data(prof_svc, script_svc, mock_engine)
    row = data["rows"][0]

    assert row["current_task_name"] == "—", f"Expected '—', got {row['current_task_name']}"


def test_get_account_effective_scripts_enforces_parent_toggle(worker_d_env):
    """Rule 3: Parent Profile Assignment OFF -> Child Account Assignment effective OFF."""
    storage = worker_d_env["storage"]
    prof_svc = worker_d_env["prof_svc"]
    script_svc = worker_d_env["script_svc"]

    # Profile override sets script_daily to disabled
    storage.save_profile_override(ProfileScriptOverride(
        profile_id="phone_01",
        script_id="script_daily",
        enabled=False,
    ))

    # Account override attempts to enable it
    storage.save_override(AccountScriptOverride(
        account_id="acc_a1",
        script_id="script_daily",
        enabled=True,
    ))

    import json
    bridge = ProfileBridge(prof_svc, script_svc)
    res_raw = bridge.getAccountEffectiveScripts("phone_01", "acc_a1")
    res = json.loads(res_raw)

    assert res["success"] is True
    script_data = next((s for s in res["scripts"] if s["script_id"] == "script_daily"), None)
    assert script_data is not None
    assert script_data["enabled"] is False, "Rule 3 violation: child script was enabled when parent is OFF!"
