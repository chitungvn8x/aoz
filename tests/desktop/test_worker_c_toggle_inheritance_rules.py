import os
import pytest
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.models import (
    Profile, FarmAccount, SavedScript, ScriptTaskItem,
    ProfileScriptOverride, AccountScriptOverride, TaskConfigOverride
)
from aoz_desktop.services.script_service import ScriptService


@pytest.fixture
def test_env(tmp_path):
    storage_path = str(tmp_path / "test_storage.enc")
    storage = EncryptedLocalStorage(storage_path=storage_path, machine_id="test-worker-c")
    service = ScriptService(storage)

    # Setup profile
    profile = Profile(
        id="prof_01",
        name="Test_Profile",
        device_type="PHONE",
        device_id="device_01",
        resolution="1080x2280",
        dpi=420,
    )
    storage.save_profile(profile)

    # Setup accounts
    acc1 = FarmAccount(
        id="acc_01",
        profile_id="prof_01",
        account_name="Account_1",
        username="user1",
        encrypted_password="pw1",
    )
    acc2 = FarmAccount(
        id="acc_02",
        profile_id="prof_01",
        account_name="Account_2",
        username="user2",
        encrypted_password="pw2",
    )
    storage.save_account(acc1)
    storage.save_account(acc2)

    # Setup Script with Gather and Harvest tasks
    script_gather = SavedScript(
        id="script_gather_dynamic",
        name="Gather Dynamic Script",
        schedule_mode="GATHER",
        schedule_config={"fallback_minutes": 60},
        auto_schedule_enabled=True,
        tasks=[
            ScriptTaskItem(task_key="harvest_task", enabled=True),
            ScriptTaskItem(task_key="gather_task", enabled=True),
        ]
    )
    storage.save_script(script_gather)

    # Setup Script with Interval schedule
    script_interval = SavedScript(
        id="script_interval",
        name="Interval Script",
        schedule_mode="USER",
        schedule_config={"interval": 120, "ui_mode": "INTERVAL"},
        auto_schedule_enabled=True,
        tasks=[
            ScriptTaskItem(task_key="harvest_task", enabled=True),
        ]
    )
    storage.save_script(script_interval)

    return {
        "storage": storage,
        "service": service,
        "profile": profile,
        "acc1": acc1,
        "acc2": acc2,
        "script_gather": script_gather,
        "script_interval": script_interval,
    }


def test_rule_3_parent_assignment_off_blocks_child(test_env):
    """Parent Assignment OFF -> Child Assignment effective OFF."""
    service = test_env["service"]
    storage = test_env["storage"]

    # Profile assignment explicitly disabled
    prof_ovr = ProfileScriptOverride(
        profile_id="prof_01",
        script_id="script_interval",
        enabled=False,
    )
    storage.save_profile_override(prof_ovr)

    # Account override tries to enable it
    acc_ovr = AccountScriptOverride(
        account_id="acc_01",
        script_id="script_interval",
        enabled=True,
    )
    storage.save_override(acc_ovr)

    # Child MUST be effective OFF
    assert service.is_script_assigned_enabled("prof_01", "acc_01", "script_interval") is False


def test_rule_3_profile_auto_off_blocks_child_auto(test_env):
    """Profile AUTO OFF -> Child cannot be auto scheduled."""
    service = test_env["service"]
    storage = test_env["storage"]

    prof_ovr = ProfileScriptOverride(
        profile_id="prof_01",
        script_id="script_interval",
        enabled=True,
        auto_schedule_enabled=False,  # Profile AUTO is OFF
    )
    storage.save_profile_override(prof_ovr)

    acc_ovr = AccountScriptOverride(
        account_id="acc_01",
        script_id="script_interval",
        enabled=True,
        auto_schedule_enabled=True,  # Account AUTO tries to be ON
    )
    storage.save_override(acc_ovr)

    sched = service.resolve_effective_schedule("prof_01", "acc_01", "script_interval")
    assert sched["auto_schedule_enabled"] is False


def test_rule_4_all_tasks_off_makes_script_unrunnable(test_env):
    """If all tasks of a script are disabled on an account, script is unrunnable."""
    service = test_env["service"]
    storage = test_env["storage"]

    prof_ovr = ProfileScriptOverride(
        profile_id="prof_01",
        script_id="script_interval",
        enabled=True,
        auto_schedule_enabled=True,
    )
    storage.save_profile_override(prof_ovr)

    # Turn off the only task (harvest_task) on acc_01
    acc_ovr = AccountScriptOverride(
        account_id="acc_01",
        script_id="script_interval",
        enabled=True,
        task_overrides={
            "harvest_task": TaskConfigOverride(enabled=False, config={})
        }
    )
    storage.save_override(acc_ovr)

    assert service.has_runnable_tasks("acc_01", "script_interval", "prof_01") is False
    assert service.is_script_assigned_enabled("prof_01", "acc_01", "script_interval") is False

    sched = service.resolve_effective_schedule("prof_01", "acc_01", "script_interval")
    assert sched["auto_schedule_enabled"] is False


def test_rule_5_gather_schedule_fallback_when_gather_off(test_env):
    """When Gather Task is OFF, schedule falls back from GATHER to 60m interval (if global is also GATHER)."""
    service = test_env["service"]
    storage = test_env["storage"]

    prof_ovr = ProfileScriptOverride(
        profile_id="prof_01",
        script_id="script_gather_dynamic",
        enabled=True,
        auto_schedule_enabled=True,
    )
    storage.save_profile_override(prof_ovr)

    # acc_01 disables gather_task, keeps harvest_task enabled
    acc_ovr1 = AccountScriptOverride(
        account_id="acc_01",
        script_id="script_gather_dynamic",
        enabled=True,
        task_overrides={
            "gather_task": TaskConfigOverride(enabled=False, config={}),
            "harvest_task": TaskConfigOverride(enabled=True, config={}),
        }
    )
    storage.save_override(acc_ovr1)

    # acc_02 keeps gather_task enabled
    acc_ovr2 = AccountScriptOverride(
        account_id="acc_02",
        script_id="script_gather_dynamic",
        enabled=True,
    )
    storage.save_override(acc_ovr2)

    # acc_01 has runnable tasks (harvest_task is on)
    assert service.has_runnable_tasks("acc_01", "script_gather_dynamic", "prof_01") is True
    assert service.has_gather_task_enabled("acc_01", "script_gather_dynamic", "prof_01") is False

    # acc_01 fallback schedule: should be USER mode with ui_mode INTERVAL and 60 mins
    sched1 = service.resolve_effective_schedule("prof_01", "acc_01", "script_gather_dynamic")
    assert sched1["schedule_mode"] == "USER"
    assert sched1["schedule_config"].get("ui_mode") == "INTERVAL"
    assert sched1["schedule_config"].get("interval") == 60
    assert sched1["schedule_config"].get("jitter") == 5

    # acc_02 still has gather_task enabled -> preserves GATHER
    assert service.has_gather_task_enabled("acc_02", "script_gather_dynamic", "prof_01") is True
    sched2 = service.resolve_effective_schedule("prof_01", "acc_02", "script_gather_dynamic")
    assert sched2["schedule_mode"] == "GATHER"
