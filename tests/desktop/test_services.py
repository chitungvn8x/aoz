"""
Unit tests for ProfileService and ScriptService.
"""

import tempfile
import os
import pytest
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService


@pytest.fixture
def temp_storage():
    with tempfile.TemporaryDirectory() as tmpdir:
        storage_path = os.path.join(tmpdir, "test_services.enc")
        storage = EncryptedLocalStorage(storage_path, machine_id="test-machine-12345")
        yield storage


def test_profile_service_crud_and_accounts(temp_storage):
    service = ProfileService(temp_storage)
    
    # Create profile
    p1 = service.create_profile(name="Farm LD 01", device_type="LDPLAYER", device_id="emulator-5554")
    assert p1.name == "Farm LD 01"
    assert p1.status == "IDLE"
    assert len(service.list_profiles()) == 1
    
    # Add account with password
    acc = service.add_farm_account(
        profile_id=p1.id,
        account_name="North Farm",
        username="north@aoz.local",
        password_plain="Secret123"
    )
    assert acc.account_name == "North Farm"
    assert acc.encrypted_password != "Secret123"
    assert temp_storage.decrypt_password(acc.encrypted_password) == "Secret123"
    
    # Update account
    updated_acc = service.update_farm_account(
        account_id=acc.id,
        account_name="North Farm Renamed",
        new_password_plain="NewSecret456"
    )
    assert updated_acc.account_name == "North Farm Renamed"
    assert temp_storage.decrypt_password(updated_acc.encrypted_password) == "NewSecret456"
    
    # Cascade delete
    service.delete_profile(p1.id)
    assert len(service.list_profiles()) == 0
    assert len(service.list_accounts_for_profile(p1.id)) == 0


def test_script_service_lifecycle_and_reordering(temp_storage):
    registry = TaskRegistry()
    service = ScriptService(temp_storage, registry)
    
    # Create script
    s1 = service.create_script(name="Master Daily", schedule_mode="USER")
    assert s1.name == "Master Daily"
    assert len(s1.tasks) == 0
    
    # Append tasks
    service.append_task_to_script(s1.id, "DailyActivities")
    service.append_task_to_script(s1.id, "TrainTroops", {"use_resource": True})
    service.append_task_to_script(s1.id, "GatherResources")
    
    loaded = service.get_script(s1.id)
    assert len(loaded.tasks) == 3
    assert loaded.tasks[0].task_key == "DailyActivities"
    assert loaded.tasks[1].task_key == "TrainTroops"
    assert loaded.tasks[1].config["use_resource"] is True
    assert loaded.tasks[2].task_key == "GatherResources"
    
    # Reorder tasks
    reordered = service.reorder_tasks(s1.id, ["GatherResources", "DailyActivities", "TrainTroops"])
    assert [t.task_key for t in reordered.tasks] == ["GatherResources", "DailyActivities", "TrainTroops"]
    # TrainTroops retains config
    assert reordered.tasks[2].config["use_resource"] is True
    
    # Duplicate script
    copy_s = service.duplicate_script(s1.id, "Master Daily Clone")
    assert copy_s.name == "Master Daily Clone"
    assert len(copy_s.tasks) == 3
    assert copy_s.tasks[0].task_key == "GatherResources"


def test_script_service_account_override_and_live_inheritance(temp_storage):
    registry = TaskRegistry()
    service = ScriptService(temp_storage, registry)
    
    s = service.create_script(name="Gather Routine")
    service.append_task_to_script(s.id, "GatherResources", {"resource_type": "oil_field", "fleet_count": 3})
    
    # Default without override
    cfg_default = service.get_effective_task_config("acc_1", s.id, "GatherResources")
    assert cfg_default["resource_type"] == "oil_field"
    assert cfg_default["fleet_count"] == 3
    
    # Set override for acc_1: resource_type -> food
    service.set_account_task_override(
        account_id="acc_1",
        script_id=s.id,
        task_key="GatherResources",
        config_override={"resource_type": "farmstead"}
    )
    
    cfg_overridden = service.get_effective_task_config("acc_1", s.id, "GatherResources")
    assert cfg_overridden["resource_type"] == "farmstead"  # Overridden!
    assert cfg_overridden["fleet_count"] == 3             # Live inheritance from script!
    
    # Another account acc_2 still gets script default
    cfg_acc2 = service.get_effective_task_config("acc_2", s.id, "GatherResources")
    assert cfg_acc2["resource_type"] == "oil_field"
    
    # Reset override for acc_1
    service.reset_account_task_override("acc_1", s.id, "GatherResources")
    cfg_reset = service.get_effective_task_config("acc_1", s.id, "GatherResources")
    assert cfg_reset["resource_type"] == "oil_field"


def test_schedule_mode_normalization():
    from aoz_desktop.services.script_service import normalize_schedule

    # Interval UI mode
    mode1, cfg1 = normalize_schedule("INTERVAL", {"interval": 45, "jitter": 3})
    assert mode1 == "USER"
    assert cfg1["ui_mode"] == "INTERVAL"
    assert cfg1["interval"] == 45

    # Cron UI mode
    mode2, cfg2 = normalize_schedule("CRON", {"cron_times": ["07:30", "19:00"]})
    assert mode2 == "USER"
    assert cfg2["ui_mode"] == "CRON"
    assert cfg2["cron_times"] == ["07:30", "19:00"]

    # Gather mode
    mode3, cfg3 = normalize_schedule("GATHER", {"fallback_wait": 60})
    assert mode3 == "GATHER"
    assert cfg3["ui_mode"] == "GATHER"

    # Canonical USER mode with mode inside config
    mode4, cfg4 = normalize_schedule("USER", {"mode": "CRON", "cron_times": ["12:00"]})
    assert mode4 == "USER"
    assert cfg4["ui_mode"] == "CRON"


def test_effective_schedule_resolution_precedence(temp_storage):
    p_service = ProfileService(temp_storage)
    s_service = ScriptService(temp_storage)

    # Setup Profile & Farm Account
    prof = p_service.create_profile(name="Test Device", device_type="LDPLAYER", device_id="emulator-5554")
    acc = p_service.add_farm_account(
        profile_id=prof.id,
        account_name="Account Alpha",
        username="alpha@aoz.local",
        password_plain="Pass123"
    )

    # 1. Script default only
    script = s_service.create_script(
        name="Daily Farming",
        schedule_mode="INTERVAL",
        schedule_config={"interval": 60, "jitter": 5}
    )
    assert script.schedule_mode == "USER"

    sched_res1 = s_service.resolve_effective_schedule(acc.id, script.id)
    assert sched_res1["source"] == "SCRIPT"
    assert sched_res1["schedule_mode"] == "USER"
    assert sched_res1["schedule_config"]["ui_mode"] == "INTERVAL"
    assert sched_res1["schedule_config"]["interval"] == 60

    # 2. Profile override takes precedence over script default
    p_service.set_profile_schedule_override(
        profile_id=prof.id,
        script_id=script.id,
        schedule_mode="CRON",
        schedule_config={"cron_times": ["08:00", "20:00"]}
    )

    sched_res2 = s_service.resolve_effective_schedule(acc.id, script.id)
    assert sched_res2["source"] == "PROFILE"
    assert sched_res2["schedule_mode"] == "USER"
    assert sched_res2["schedule_config"]["ui_mode"] == "CRON"
    assert sched_res2["schedule_config"]["cron_times"] == ["08:00", "20:00"]

    # Also verify ProfileService.resolve_effective_schedule gives same result
    sched_res2_p = p_service.resolve_effective_schedule(acc.id, script.id)
    assert sched_res2_p == sched_res2

    # 3. Account override takes precedence over profile override and script default
    s_service.set_account_schedule_override(
        account_id=acc.id,
        script_id=script.id,
        schedule_mode="GATHER",
        schedule_config={"fallback_wait": 45}
    )

    sched_res3 = s_service.resolve_effective_schedule(acc.id, script.id)
    assert sched_res3["source"] == "ACCOUNT"
    assert sched_res3["schedule_mode"] == "GATHER"
    assert sched_res3["schedule_config"]["fallback_wait"] == 45

    # 4. Reset account override -> cascades back to PROFILE
    s_service.reset_account_schedule_override(acc.id, script.id)
    sched_res4 = s_service.resolve_effective_schedule(acc.id, script.id)
    assert sched_res4["source"] == "PROFILE"
    assert sched_res4["schedule_config"]["ui_mode"] == "CRON"

    # 5. Reset profile override -> cascades back to SCRIPT default
    p_service.reset_profile_schedule_override(prof.id, script.id)
    sched_res5 = s_service.resolve_effective_schedule(acc.id, script.id)
    assert sched_res5["source"] == "SCRIPT"
    assert sched_res5["schedule_config"]["interval"] == 60


def test_script_usage_calculation(temp_storage):
    p_service = ProfileService(temp_storage)
    s_service = ScriptService(temp_storage)

    p1 = p_service.create_profile(name="Emulator 1", device_type="LDPLAYER", device_id="emulator-5554")
    acc1 = p_service.add_farm_account(p1.id, "Farm 1A", "farm1a@aoz.local", "P1")
    acc2 = p_service.add_farm_account(p1.id, "Farm 1B", "farm1b@aoz.local", "P2")

    p2 = p_service.create_profile(name="Phone 2", device_type="PHONE", device_id="phone_serial_xyz")
    acc3 = p_service.add_farm_account(p2.id, "Farm 2A", "farm2a@aoz.local", "P3")

    s1 = s_service.create_script(name="Gold Mine Script")

    # Initially unused
    usage0 = s_service.get_script_usage(s1.id)
    assert usage0["profile_count"] == 0
    assert usage0["account_count"] == 0
    assert usage0["profile_names"] == []
    assert usage0["account_names"] == []

    # Assign acc1 and acc2 via account overrides
    s_service.set_account_script_toggle(acc1.id, s1.id, enabled=True)
    s_service.set_account_schedule_override(acc2.id, s1.id, schedule_mode="USER", schedule_config={"interval": 15})

    usage1 = s_service.get_script_usage(s1.id)
    assert usage1["account_count"] == 2
    assert usage1["profile_count"] == 1
    assert "Farm 1A" in usage1["account_names"]
    assert "Farm 1B" in usage1["account_names"]
    assert "Emulator 1" in usage1["profile_names"]

    # Assign p2 via profile override
    p_service.set_profile_schedule_override(p2.id, s1.id, schedule_mode="CRON", schedule_config={"cron_times": ["06:00"]})

    usage2 = s_service.get_script_usage(s1.id)
    assert usage2["profile_count"] == 2
    assert usage2["account_count"] == 3
    assert "Phone 2" in usage2["profile_names"]
    assert "Farm 2A" in usage2["account_names"]


def test_overrides_persistence_across_restarts():
    with tempfile.TemporaryDirectory() as tmpdir:
        storage_path = os.path.join(tmpdir, "restart_test.enc")
        storage1 = EncryptedLocalStorage(storage_path, machine_id="restart-key-1234")
        p_svc1 = ProfileService(storage1)
        s_svc1 = ScriptService(storage1)

        prof = p_svc1.create_profile(name="Persistence Profile", device_type="LDPLAYER", device_id="emu-1")
        acc = p_svc1.add_farm_account(prof.id, "Persist Acc", "pacc@aoz.local", "SecretP")
        script = s_svc1.create_script(name="Persist Script", schedule_mode="CRON", schedule_config={"cron_times": ["12:00"]})

        # Save account override & profile override
        s_svc1.set_account_schedule_override(acc.id, script.id, "GATHER", {"fallback_wait": 90})
        p_svc1.set_profile_schedule_override(prof.id, script.id, "INTERVAL", {"interval": 40})

        # Simulate Restart by creating new EncryptedLocalStorage instance from same file
        storage2 = EncryptedLocalStorage(storage_path, machine_id="restart-key-1234")
        p_svc2 = ProfileService(storage2)
        s_svc2 = ScriptService(storage2)

        # Overrides must be present and exact
        acc_ovr = storage2.get_override(acc.id, script.id)
        assert acc_ovr is not None
        assert acc_ovr.schedule_mode == "GATHER"
        assert acc_ovr.schedule_config["fallback_wait"] == 90

        prof_ovr = storage2.get_profile_override(prof.id, script.id)
        assert prof_ovr is not None
        assert prof_ovr.schedule_mode == "USER"
        assert prof_ovr.schedule_config["ui_mode"] == "INTERVAL"
        assert prof_ovr.schedule_config["interval"] == 40

        # Effective schedule resolution on restarted instance
        resolved = s_svc2.resolve_effective_schedule(acc.id, script.id)
        assert resolved["source"] == "ACCOUNT"
        assert resolved["schedule_mode"] == "GATHER"


def test_no_mock_seeds_in_production_storage():
    with tempfile.TemporaryDirectory() as tmpdir:
        storage_path = os.path.join(tmpdir, "prod_clean.enc")
        storage = EncryptedLocalStorage(storage_path, machine_id="prod-key-123")
        p_svc = ProfileService(storage)
        s_svc = ScriptService(storage)

        # Zero profiles, zero accounts, zero scripts
        assert p_svc.list_profiles() == []
        assert s_svc.list_scripts() == []
        assert storage.list_overrides() == []
        assert storage.list_profile_overrides() == []

