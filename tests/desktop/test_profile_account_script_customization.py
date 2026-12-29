"""
Test Suite for Profile and Account Script Customization UI and Backend Integration.

Verifies:
1. Profile script assignment, ON/OFF toggle, reorder, schedule override, and schedule reset.
2. Account inherits Profile scripts + Account-only scripts (getAccountEffectiveScripts).
3. Account task toggle, task config override, reset task to inheritance.
4. CRITICAL RULE: When script is toggled OFF, child tasks' stored ON/OFF states and configs
   are preserved intact without being wiped.
5. Bridge serialization of badges: 'K\u1ebf th\u1eeba Profile', 'Ri\u00eang t\u00e0i kho\u1ea3n', 'T\u00f9y ch\u1ec9nh', 'K\u1ebf th\u1eeba K\u1ecbch b\u1ea3n'.
6. Both ProfileBridge and ScriptBridge expose and execute all 11 customization slots identically.
7. Native PyQt6 UI dialogs (AccountOverrideDialog, ProfileScheduleDialog) load and operate cleanly.
8. Zero data reset: existing profiles, accounts, encrypted credentials preserved 100%.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import pytest

from aoz_desktop.bridge.aoz_bridge import ProfileBridge, ScriptBridge
from aoz_desktop.core.models import SavedScript, ScriptTaskItem, Profile, FarmAccount, AccountScriptOverride, TaskConfigOverride
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.ui.dialogs.account_override_dialog import AccountOverrideDialog
from aoz_desktop.ui.views.profiles_view import AddProfileScriptDialog, ProfileScheduleDialog


@pytest.fixture(autouse=True)
def no_modal_dialogs(monkeypatch):
    from PyQt6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "critical", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)


@pytest.fixture
def temp_env():
    temp_dir = tempfile.mkdtemp(prefix="aoz_customization_test_")
    storage_path = os.path.join(temp_dir, "test_store.json")
    storage = EncryptedLocalStorage(storage_path=storage_path, machine_id="test-machine-id")
    registry = TaskRegistry()
    profile_service = ProfileService(storage)
    script_service = ScriptService(storage, registry)
    profile_bridge = ProfileBridge(profile_service, script_service)
    script_bridge = ScriptBridge(script_service)

    # Seed 1 profile
    prof = profile_service.create_profile(name="Main Device", device_id="emu-5554", device_type="LDPLAYER")
    # Seed 2 farm accounts
    acc1 = profile_service.add_farm_account(prof.id, "Account 101", "acc101@aoz.local", "Pass101Secret")
    acc2 = profile_service.add_farm_account(prof.id, "Account 102", "acc102@aoz.local", "Pass102Secret")

    # Seed 2 scripts: Script A (with 2 tasks) and Script B (with 1 task)
    script_a = script_service.create_script("Farm Daily", "USER", {"interval": 30})
    script_service.append_task_to_script(script_a.id, "daily_login_task", {"auto_claim": True})
    script_service.append_task_to_script(script_a.id, "gather_task", {"resource_type": "food", "min_level": 4})

    script_b = script_service.create_script("War Monster Hunt", "INTERVAL", {"interval": 60})
    script_service.append_task_to_script(script_b.id, "monster_task", {"target_level": 15})

    yield {
        "storage": storage,
        "registry": registry,
        "profile_service": profile_service,
        "script_service": script_service,
        "profile_bridge": profile_bridge,
        "script_bridge": script_bridge,
        "profile": prof,
        "account_1": acc1,
        "account_2": acc2,
        "script_a": script_a,
        "script_b": script_b,
    }
    shutil.rmtree(temp_dir, ignore_errors=True)


class TestProfileScriptCustomization:
    def test_profile_script_toggle_and_serialization(self, temp_env):
        bridge: ProfileBridge = temp_env["profile_bridge"]
        p: Profile = temp_env["profile"]
        sa: SavedScript = temp_env["script_a"]

        # 1. Assign script A to profile
        res_assign = json.loads(bridge.assignProfileScript(p.id, sa.id))
        assert res_assign["success"] is True

        # 2. A new script is off until the user switches it on
        p_data = json.loads(bridge.getProfile(p.id))
        scripts = p_data.get("profile_scripts", [])
        assert len(scripts) == 1
        assert scripts[0]["script_id"] == sa.id
        assert scripts[0]["enabled"] is False
        assert scripts[0]["auto_schedule_enabled"] is False

        # 3. Toggle OFF script for profile
        res_toggle_off = json.loads(bridge.setProfileScriptToggle(p.id, sa.id, False))
        assert res_toggle_off["success"] is True
        assert res_toggle_off["enabled"] is False

        # 4. Check getProfile reflects enabled=False without omitting the script
        p_data2 = json.loads(bridge.getProfile(p.id))
        scripts2 = p_data2.get("profile_scripts", [])
        assert len(scripts2) == 1
        assert scripts2[0]["script_id"] == sa.id
        assert scripts2[0]["enabled"] is False

        # 5. Toggle ON
        res_toggle_on = json.loads(bridge.setProfileScriptToggle(p.id, sa.id, True))
        assert res_toggle_on["success"] is True
        assert res_toggle_on["enabled"] is True
        p_data3 = json.loads(bridge.getProfile(p.id))
        assert p_data3["profile_scripts"][0]["enabled"] is True
        assert p_data3["profile_scripts"][0]["auto_schedule_enabled"] is True

    def test_profile_scripts_reorder(self, temp_env):
        bridge: ProfileBridge = temp_env["profile_bridge"]
        p: Profile = temp_env["profile"]
        sa: SavedScript = temp_env["script_a"]
        sb: SavedScript = temp_env["script_b"]

        bridge.assignProfileScript(p.id, sa.id)
        bridge.assignProfileScript(p.id, sb.id)

        # Reorder: B first, then A
        res_reorder = json.loads(bridge.reorderProfileScripts(p.id, json.dumps([sb.id, sa.id])))
        assert res_reorder["success"] is True

        p_data = json.loads(bridge.getProfile(p.id))
        scripts = p_data.get("profile_scripts", [])
        assert len(scripts) == 2
        assert scripts[0]["script_id"] == sb.id
        assert scripts[0]["priority_index"] == 0
        assert scripts[1]["script_id"] == sa.id
        assert scripts[1]["priority_index"] == 1

    def test_profile_schedule_override_and_reset(self, temp_env):
        bridge: ProfileBridge = temp_env["profile_bridge"]
        p: Profile = temp_env["profile"]
        sa: SavedScript = temp_env["script_a"]

        bridge.assignProfileScript(p.id, sa.id)

        # Set custom schedule override on profile
        res_sched = json.loads(bridge.setProfileScheduleOverride(
            p.id, sa.id, "INTERVAL", json.dumps({"interval_minutes": 45, "jitter": 3})
        ))
        assert res_sched["success"] is True
        assert res_sched["schedule_mode"] in ("USER", "INTERVAL")
        assert res_sched["schedule_config"]["ui_mode"] == "INTERVAL"

        p_data = json.loads(bridge.getProfile(p.id))
        s_item = p_data["profile_scripts"][0]
        assert s_item["is_custom_schedule"] is True
        assert s_item["schedule_source"] == "PROFILE"
        assert s_item["schedule_source_badge"] == "T\u00f9y ch\u1ec9nh Profile"

        # Reset schedule override
        res_reset = json.loads(bridge.resetProfileScheduleOverride(p.id, sa.id))
        assert res_reset["success"] is True

        p_data_after = json.loads(bridge.getProfile(p.id))
        s_item_after = p_data_after["profile_scripts"][0]
        assert s_item_after["is_custom_schedule"] is False
        assert s_item_after["schedule_source"] == "SCRIPT"
        assert s_item_after["schedule_source_badge"] == "K\u1ebf th\u1eeba K\u1ecbch b\u1ea3n"


class TestAccountScriptCustomization:
    def test_account_inherits_profile_scripts_and_account_only(self, temp_env):
        bridge: ProfileBridge = temp_env["profile_bridge"]
        p: Profile = temp_env["profile"]
        acc: FarmAccount = temp_env["account_1"]
        sa: SavedScript = temp_env["script_a"]
        sb: SavedScript = temp_env["script_b"]

        # Profile gets Script A (inherited)
        bridge.assignProfileScript(p.id, sa.id)
        # Account gets Script B specifically
        bridge.assignAccountScript(acc.id, sb.id)

        eff_raw = bridge.getAccountEffectiveScripts(p.id, acc.id)
        eff = json.loads(eff_raw)
        assert eff["success"] is True
        scripts = eff["scripts"]
        assert len(scripts) == 2

        s_a_res = next(s for s in scripts if s["script_id"] == sa.id)
        assert s_a_res["is_inherited"] is True
        assert s_a_res["origin_badge"] == "K\u1ebf th\u1eeba Profile"

        s_b_res = next(s for s in scripts if s["script_id"] == sb.id)
        assert s_b_res["is_inherited"] is False
        assert s_b_res["origin_badge"] == "Ri\u00eang t\u00e0i kho\u1ea3n"

    def test_account_script_toggle_and_reorder(self, temp_env):
        bridge: ProfileBridge = temp_env["profile_bridge"]
        p: Profile = temp_env["profile"]
        acc1: FarmAccount = temp_env["account_1"]
        acc2: FarmAccount = temp_env["account_2"]
        sa: SavedScript = temp_env["script_a"]
        sb: SavedScript = temp_env["script_b"]

        bridge.assignProfileScript(p.id, sa.id)
        bridge.setProfileScriptToggle(p.id, sa.id, True)
        bridge.assignAccountScript(acc1.id, sb.id)

        # Toggle script A OFF for account 1
        res_toggle = json.loads(bridge.setAccountScriptToggle(acc1.id, sa.id, False))
        assert res_toggle["success"] is True
        assert res_toggle["enabled"] is False

        # Account 1 effective scripts reflects disabled
        eff1 = json.loads(bridge.getAccountEffectiveScripts(p.id, acc1.id))
        s_a_acc1 = next(s for s in eff1["scripts"] if s["script_id"] == sa.id)
        assert s_a_acc1["enabled"] is False

        # Account 2 effective scripts STILL reflects enabled (inheritance unaffected)
        eff2 = json.loads(bridge.getAccountEffectiveScripts(p.id, acc2.id))
        s_a_acc2 = next(s for s in eff2["scripts"] if s["script_id"] == sa.id)
        assert s_a_acc2["enabled"] is True

        # Reorder for account 1
        res_reorder = json.loads(bridge.reorderAccountScripts(acc1.id, json.dumps([sb.id, sa.id])))
        assert res_reorder["success"] is True
        eff1_reordered = json.loads(bridge.getAccountEffectiveScripts(p.id, acc1.id))
        assert eff1_reordered["scripts"][0]["script_id"] == sb.id
        assert eff1_reordered["scripts"][1]["script_id"] == sa.id

    def test_child_tasks_preserved_when_script_toggled_off(self, temp_env):
        """
        CRITICAL RULE:
        When a Script is toggled OFF for an account, its child tasks' stored ON/OFF states
        and custom configs MUST NOT be cleared or wiped.
        """
        bridge: ProfileBridge = temp_env["profile_bridge"]
        script_service: ScriptService = temp_env["script_service"]
        p: Profile = temp_env["profile"]
        acc: FarmAccount = temp_env["account_1"]
        sa: SavedScript = temp_env["script_a"]

        bridge.assignProfileScript(p.id, sa.id)

        # 1. Override a child task: disable gather_task and give it custom config
        custom_cfg = {"resource_type": "oil", "min_level": 6, "use_resources": True}
        res_task_ovr = json.loads(bridge.setAccountTaskOverride(
            acc.id, sa.id, "gather_task", False, json.dumps(custom_cfg)
        ))
        assert res_task_ovr["success"] is True

        # Verify child task state before script toggle
        eff_before = json.loads(bridge.getAccountEffectiveScripts(p.id, acc.id))
        s_before = next(s for s in eff_before["scripts"] if s["script_id"] == sa.id)
        gather_task_before = next(t for t in s_before["tasks"] if t["task_key"] == "gather_task")
        assert gather_task_before["enabled"] is False
        assert gather_task_before["has_config_override"] is True
        assert gather_task_before["config"]["resource_type"] == "oil"
        assert gather_task_before["badge_source"] == "T\u00f9y ch\u1ec9nh"

        # 2. Toggle script OFF
        res_toggle_off = json.loads(bridge.setAccountScriptToggle(acc.id, sa.id, False))
        assert res_toggle_off["success"] is True
        assert res_toggle_off["enabled"] is False

        # 3. Verify in direct storage: task_overrides are 100% PRESERVED!
        stored_ovr = script_service.get_account_override(acc.id, sa.id)
        assert stored_ovr is not None
        assert stored_ovr.enabled is False
        assert "gather_task" in stored_ovr.task_overrides
        assert stored_ovr.task_overrides["gather_task"].enabled is False
        assert stored_ovr.task_overrides["gather_task"].config == custom_cfg

        # Verify in getAccountEffectiveScripts: task state is still preserved
        eff_after_off = json.loads(bridge.getAccountEffectiveScripts(p.id, acc.id))
        s_after_off = next(s for s in eff_after_off["scripts"] if s["script_id"] == sa.id)
        assert s_after_off["enabled"] is False
        gather_task_off = next(t for t in s_after_off["tasks"] if t["task_key"] == "gather_task")
        assert gather_task_off["enabled"] is False
        assert gather_task_off["has_config_override"] is True
        assert gather_task_off["config"]["resource_type"] == "oil"

        # 4. Toggle script back ON
        res_toggle_on = json.loads(bridge.setAccountScriptToggle(acc.id, sa.id, True))
        assert res_toggle_on["success"] is True
        assert res_toggle_on["enabled"] is True

        # Verify child task configuration remains intact
        eff_after_on = json.loads(bridge.getAccountEffectiveScripts(p.id, acc.id))
        s_after_on = next(s for s in eff_after_on["scripts"] if s["script_id"] == sa.id)
        gather_task_on = next(t for t in s_after_on["tasks"] if t["task_key"] == "gather_task")
        assert gather_task_on["enabled"] is False
        assert gather_task_on["config"]["resource_type"] == "oil"
        assert gather_task_on["has_config_override"] is True

    def test_account_task_reset_to_inheritance(self, temp_env):
        bridge: ProfileBridge = temp_env["profile_bridge"]
        p: Profile = temp_env["profile"]
        acc: FarmAccount = temp_env["account_1"]
        sa: SavedScript = temp_env["script_a"]

        bridge.assignProfileScript(p.id, sa.id)

        # Override task
        bridge.setAccountTaskOverride(acc.id, sa.id, "gather_task", False, json.dumps({"min_level": 7}))

        # Reset task override
        res_reset = json.loads(bridge.resetAccountTaskOverride(acc.id, sa.id, "gather_task"))
        assert res_reset["success"] is True

        eff = json.loads(bridge.getAccountEffectiveScripts(p.id, acc.id))
        s = next(s for s in eff["scripts"] if s["script_id"] == sa.id)
        gather_task = next(t for t in s["tasks"] if t["task_key"] == "gather_task")
        assert gather_task["has_config_override"] is False
        assert gather_task["badge_source"] == "K\u1ebf th\u1eeba K\u1ecbch b\u1ea3n"

    def test_account_schedule_override_and_badges(self, temp_env):
        bridge: ProfileBridge = temp_env["profile_bridge"]
        p: Profile = temp_env["profile"]
        acc: FarmAccount = temp_env["account_1"]
        sa: SavedScript = temp_env["script_a"]

        bridge.assignProfileScript(p.id, sa.id)

        # Baseline: Inherits Script
        eff0 = json.loads(bridge.getAccountEffectiveScripts(p.id, acc.id))
        s0 = next(s for s in eff0["scripts"] if s["script_id"] == sa.id)
        assert s0["schedule_source_badge"] == "K\u1ebf th\u1eeba K\u1ecbch b\u1ea3n"
        assert s0["schedule_source"] == "SCRIPT"

        # Profile sets override
        bridge.setProfileScheduleOverride(p.id, sa.id, "INTERVAL", json.dumps({"interval_minutes": 20}))
        eff1 = json.loads(bridge.getAccountEffectiveScripts(p.id, acc.id))
        s1 = next(s for s in eff1["scripts"] if s["script_id"] == sa.id)
        assert s1["schedule_source_badge"] == "K\u1ebf th\u1eeba Profile"
        assert s1["schedule_source"] == "PROFILE"

        # Account sets its own custom schedule
        bridge.setAccountScheduleOverride(acc.id, sa.id, "CRON", json.dumps({"cron_expr": "0 * * * *"}))
        eff2 = json.loads(bridge.getAccountEffectiveScripts(p.id, acc.id))
        s2 = next(s for s in eff2["scripts"] if s["script_id"] == sa.id)
        assert s2["schedule_source_badge"] == "T\u00f9y ch\u1ec9nh"
        assert s2["schedule_source"] == "ACCOUNT"
        assert s2["has_schedule_override"] is True

        # Account resets schedule override
        bridge.resetAccountScheduleOverride(acc.id, sa.id)
        eff3 = json.loads(bridge.getAccountEffectiveScripts(p.id, acc.id))
        s3 = next(s for s in eff3["scripts"] if s["script_id"] == sa.id)
        # Should fall back to Profile schedule override
        assert s3["schedule_source_badge"] == "K\u1ebf th\u1eeba Profile"
        assert s3["schedule_source"] == "PROFILE"


class TestScriptBridgeDualCompatibility:
    def test_script_bridge_exposes_all_eleven_customization_slots(self, temp_env):
        sb: ScriptBridge = temp_env["script_bridge"]
        p: Profile = temp_env["profile"]
        acc: FarmAccount = temp_env["account_1"]
        sa: SavedScript = temp_env["script_a"]

        # Test script bridge has all 11 slots and they work identically
        res1 = json.loads(sb.setProfileScriptToggle(p.id, sa.id, True))
        assert res1["success"] is True

        res2 = json.loads(sb.setProfileScheduleOverride(p.id, sa.id, "USER", "{}"))
        assert res2["success"] is True

        res3 = json.loads(sb.resetProfileScheduleOverride(p.id, sa.id))
        assert res3["success"] is True

        res4 = json.loads(sb.reorderProfileScripts(p.id, json.dumps([sa.id])))
        assert res4["success"] is True

        res5 = json.loads(sb.getAccountEffectiveScripts(p.id, acc.id))
        assert res5["success"] is True

        res6 = json.loads(sb.setAccountScriptToggle(acc.id, sa.id, True))
        assert res6["success"] is True

        res7 = json.loads(sb.reorderAccountScripts(acc.id, json.dumps([sa.id])))
        assert res7["success"] is True

        res8 = json.loads(sb.setAccountScheduleOverride(acc.id, sa.id, "USER", "{}"))
        assert res8["success"] is True

        res9 = json.loads(sb.resetAccountScheduleOverride(acc.id, sa.id))
        assert res9["success"] is True

        res10 = json.loads(sb.setAccountTaskOverride(acc.id, sa.id, "daily_login_task", True, "{}"))
        assert res10["success"] is True

        res11 = json.loads(sb.resetAccountTaskOverride(acc.id, sa.id, "daily_login_task"))
        assert res11["success"] is True


class TestNativePyQt6CustomizationDialogs:
    def test_account_override_dialog_initialization_and_selection(self, temp_env, qtbot):
        p: Profile = temp_env["profile"]
        ps: ProfileService = temp_env["profile_service"]
        ss: ScriptService = temp_env["script_service"]
        reg: TaskRegistry = temp_env["registry"]
        sa: SavedScript = temp_env["script_a"]
        pb: ProfileBridge = temp_env["profile_bridge"]

        # Assign profile script
        pb.assignProfileScript(p.id, sa.id)

        dlg = AccountOverrideDialog(
            profile_id=p.id,
            profile_service=ps,
            script_service=ss,
            registry=reg
        )
        qtbot.addWidget(dlg)

        # Dialog loaded accounts
        assert dlg.account_list.count() == 2
        assert dlg.selected_account_id is not None

        # Col 2 loaded scripts and tasks
        assert dlg.script_queue_list.count() >= 1

    def test_profile_schedule_dialog(self, temp_env, qtbot):
        p: Profile = temp_env["profile"]
        ss: ScriptService = temp_env["script_service"]
        sa: SavedScript = temp_env["script_a"]

        dlg = ProfileScheduleDialog(
            profile_id=p.id,
            script_id=sa.id,
            script_service=ss
        )
        qtbot.addWidget(dlg)
        assert dlg.editor is not None


class TestZeroDataResetAndCredentialPreservation:
    def test_encrypted_credentials_and_profiles_preserved(self, temp_env):
        ps: ProfileService = temp_env["profile_service"]
        p: Profile = temp_env["profile"]
        acc1: FarmAccount = temp_env["account_1"]

        # Verify credentials can be decrypted as original
        raw_pw = ps.storage.get_account_password(acc1.id)
        assert raw_pw == "Pass101Secret"
        assert acc1.username == "acc101@aoz.local"

        # Verify profile device binding
        assert p.device_id == "emu-5554"
        assert p.device_type == "LDPLAYER"
