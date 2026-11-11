"""
WebEngine Bridge & Presentation Layer Unit Tests

Verifies bidirectional QWebChannel bridge, task dynamic discovery,
security constraints (no plaintext passwords emitted), and offline asset integrity.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import pytest

from aoz_desktop.bridge.aoz_bridge import (
    ProfileBridge,
    ScriptBridge,
    TaskBridge,
    ExecutionBridge,
)
from aoz_desktop.core.models import SavedScript
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.core.task_registry import TaskRegistry


@pytest.fixture
def temp_storage():
    temp_dir = tempfile.mkdtemp(prefix="aoz_test_storage_")
    storage = EncryptedLocalStorage(storage_path=os.path.join(temp_dir, "test_store.json"))
    yield storage
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def profile_service(temp_storage):
    return ProfileService(temp_storage)


@pytest.fixture
def script_service(temp_storage):
    return ScriptService(temp_storage)


class TestProfileBridge:
    def test_get_profiles_empty(self, profile_service):
        bridge = ProfileBridge(profile_service)
        result = json.loads(bridge.getProfiles())
        assert isinstance(result, list)
        assert len(result) == 0

    def test_create_and_get_profile(self, profile_service):
        bridge = ProfileBridge(profile_service)
        data = {
            "name": "Farm_LD_01",
            "device_type": "LDPLAYER",
            "device_id": "emulator-5554",
            "resolution": "540x960",
            "dpi": 240,
        }
        res_create = json.loads(bridge.createProfile(json.dumps(data)))
        assert res_create["success"] is True
        profile_id = res_create["id"]

        # Get all profiles
        profiles = json.loads(bridge.getProfiles())
        assert len(profiles) == 1
        assert profiles[0]["name"] == "Farm_LD_01"
        assert profiles[0]["device_id"] == "emulator-5554"

        # Add farm account
        res_acc = json.loads(bridge.addFarmAccount(
            profile_id=profile_id,
            account_name="Account_North",
            username="player1@aoz.local",
            password_plain="SecretPass123"
        ))
        assert res_acc["success"] is True

        # Verify getProfile does NOT expose password
        detail = json.loads(bridge.getProfile(profile_id))
        assert detail["id"] == profile_id
        assert len(detail["accounts"]) == 1
        acc = detail["accounts"][0]
        assert acc["account_name"] == "Account_North"
        assert acc["username"] == "player1@aoz.local"
        assert acc["has_password"] is True
        assert "password" not in acc
        assert "password_plain" not in acc
        assert "encrypted_password" not in acc

    def test_delete_profile(self, profile_service):
        bridge = ProfileBridge(profile_service)
        p = profile_service.create_profile(name="To_Delete", device_id="dev-1")
        
        # Test safe deletion on existing profile
        res_del_raw = bridge.deleteProfileSafe(p.id)
        res_del = json.loads(res_del_raw)
        assert res_del["success"] is True
        assert res_del["status"] == "DELETED"

        # Calling deleteProfileSafe again should return ALREADY_ABSENT
        res_absent_raw = bridge.deleteProfileSafe(p.id)
        res_absent = json.loads(res_absent_raw)
        assert res_absent["success"] is True
        assert res_absent["status"] == "ALREADY_ABSENT"

        # Idempotent legacy delete
        assert bridge.deleteProfile(p.id) is True
        profiles = json.loads(bridge.getProfiles())
        assert len(profiles) == 0

    def test_delete_profile_blocked_when_running(self, profile_service):
        bridge = ProfileBridge(profile_service)
        p = profile_service.create_profile(name="Running_Profile", device_id="dev-run")
        p.status = "RUNNING"
        profile_service.update_profile(p)

        res_del_raw = bridge.deleteProfileSafe(p.id)
        res_del = json.loads(res_del_raw)
        assert res_del["success"] is False
        assert res_del["status"] == "BLOCKED"
        assert "ĐANG CHẠY" in res_del["reason"]

    def test_delete_farm_account_safe(self, profile_service):
        bridge = ProfileBridge(profile_service)
        p = profile_service.create_profile(name="Prof_Acc", device_id="dev-acc")
        acc = profile_service.add_farm_account(p.id, "Farm_A1", "u1", "p1")

        res_del = json.loads(bridge.deleteFarmAccountSafe(acc.id))
        assert res_del["success"] is True
        assert res_del["status"] == "DELETED"

        # Calling again should return ALREADY_ABSENT
        res_absent = json.loads(bridge.deleteFarmAccountSafe(acc.id))
        assert res_absent["success"] is True
        assert res_absent["status"] == "ALREADY_ABSENT"

        # Idempotent legacy delete
        assert bridge.deleteFarmAccount(acc.id) is True

    def test_clone_ldplayer_instance(self, profile_service):
        bridge = ProfileBridge(profile_service)
        p = profile_service.create_profile(name="Source_LD", device_type="LDPLAYER", device_id="source-inst")
        res_raw = bridge.cloneLdplayerInstance(p.id, "Target_LD")
        res = json.loads(res_raw)
        assert res["success"] is True
        assert res["status"] == "CLONING"

    def test_assign_profile_and_account_script(self, profile_service):
        bridge = ProfileBridge(profile_service)
        p = profile_service.create_profile(name="Source_LD", device_type="LDPLAYER", device_id="source-inst")
        acc = profile_service.add_farm_account(p.id, "Farm_01", "user1", "pass1")
        s = profile_service.storage.save_script(SavedScript(name="Auto Gather", schedule_mode="USER"))

        # Test assignProfileScript
        res_prof = json.loads(bridge.assignProfileScript(p.id, s.id))
        assert res_prof["success"] is True
        assert res_prof["status"] == "ASSIGNED"
        ovr = profile_service.storage.get_profile_override(p.id, s.id)
        assert ovr is not None
        assert ovr.enabled is True

        # Test getProfile includes profile_scripts
        p_detail = json.loads(bridge.getProfile(p.id))
        assert "profile_scripts" in p_detail
        assert len(p_detail["profile_scripts"]) == 1
        assert p_detail["profile_scripts"][0]["script_id"] == s.id
        assert p_detail["profile_scripts"][0]["name"] == "Auto Gather"

        # Test removeProfileDefaultScript
        res_remove = json.loads(bridge.removeProfileDefaultScript(p.id, s.id))
        assert res_remove["success"] is True
        p_detail_after = json.loads(bridge.getProfile(p.id))
        assert len(p_detail_after["profile_scripts"]) == 0

        # Test assignAccountScript
        res_acc = json.loads(bridge.assignAccountScript(acc.id, "script-002"))
        assert res_acc["success"] is True
        assert res_acc["status"] == "ASSIGNED"
        acc_ovr = profile_service.storage.get_override(acc.id, "script-002")
        assert acc_ovr is not None
        assert acc_ovr.enabled is True


class TestScriptBridge:
    def test_create_and_get_script(self, script_service):
        bridge = ScriptBridge(script_service)
        res_create = json.loads(bridge.createScript("Cycle Daily", "INTERVAL"))
        assert res_create["success"] is True
        script_id = res_create["id"]

        scripts = json.loads(bridge.getScripts())
        assert len(scripts) == 1
        assert scripts[0]["name"] == "Cycle Daily"

        detail = json.loads(bridge.getScript(script_id))
        assert detail["name"] == "Cycle Daily"
        assert detail["schedule_mode"] == "USER"

    def test_save_script_tasks(self, script_service):
        bridge = ScriptBridge(script_service)
        s = script_service.create_script("Cycle Daily", "USER")
        update_data = {
            "id": s.id,
            "name": "Cycle Daily Updated",
            "schedule_mode": "GATHER",
            "schedule_config": {"gather_buffer_seconds": 90},
            "tasks": [
                {"task_key": "city_harvest_task", "enabled": True, "config": {}},
                {"task_key": "gather_task", "enabled": True, "config": {"gather_mode": "OIL"}}
            ]
        }
        res_save = json.loads(bridge.saveScript(json.dumps(update_data)))
        assert res_save["success"] is True

        detail = json.loads(bridge.getScript(s.id))
        assert detail["name"] == "Cycle Daily Updated"
        assert detail["schedule_mode"] == "GATHER"
        assert len(detail["tasks"]) == 2
        assert detail["tasks"][1]["task_key"] == "gather_task"

    def test_duplicate_script(self, script_service):
        bridge = ScriptBridge(script_service)
        s = script_service.create_script("Base Script", "USER")
        script_service.append_task_to_script(s.id, "city_harvest_task")
        script_service.append_task_to_script(s.id, "gather_task")

        # Duplicate with only city_harvest_task
        selected_tasks = json.dumps(["city_harvest_task"])
        res_dup = json.loads(bridge.duplicateScript(s.id, "Dup Script", selected_tasks))
        assert res_dup["success"] is True
        dup_id = res_dup["id"]

        dup_detail = json.loads(bridge.getScript(dup_id))
        assert dup_detail["name"] == "Dup Script"
        assert len(dup_detail["tasks"]) == 1
        assert dup_detail["tasks"][0]["task_key"] == "city_harvest_task"

    def test_resolve_effective_schedule(self, script_service, profile_service):
        bridge = ScriptBridge(script_service)
        p = profile_service.create_profile(name="Prof_Sched", device_id="dev-sched-01")
        acc = profile_service.add_farm_account(p.id, "Acc_Sched", "u1", "p1")
        s = script_service.create_script("Sched_Script", "USER")
        res_raw = bridge.resolveEffectiveSchedule(p.id, acc.id, s.id)
        res = json.loads(res_raw)
        assert "schedule_mode" in res
        assert "schedule_config" in res
        assert "source" in res

    def test_script_usage_and_delete_protection(self, script_service, profile_service):
        bridge = ScriptBridge(script_service)
        s = script_service.create_script("In_Use_Script", "USER")
        p = profile_service.create_profile(name="Usage_Prof", device_id="dev-usage-01")
        acc = profile_service.add_farm_account(p.id, "Usage_Acc", "u2", "p2")
        script_service.set_account_script_toggle(acc.id, s.id, enabled=True)

        # Check usage
        usage_raw = bridge.getScriptUsage(s.id)
        usage = json.loads(usage_raw)
        assert usage.get("in_use") is True
        assert usage.get("account_count") >= 1

        # Normal delete should fail due to safety check
        assert bridge.deleteScript(s.id) is False

        # deleteScriptSafe should succeed on existing script
        res_safe_raw = bridge.deleteScriptSafe(s.id)
        res_safe = json.loads(res_safe_raw)
        assert res_safe["success"] is True
        assert res_safe["status"] == "DELETED"
        assert res_safe["script_id"] == s.id

        # Calling deleteScriptSafe again on already deleted script should return ALREADY_ABSENT idempotently
        res_absent_raw = bridge.deleteScriptSafe(s.id)
        res_absent = json.loads(res_absent_raw)
        assert res_absent["success"] is True
        assert res_absent["status"] == "ALREADY_ABSENT"
        assert res_absent["script_id"] == s.id

        # Calling forceDeleteScript on non-existent script should be idempotent and return True
        assert bridge.forceDeleteScript(s.id) is True


class TestTaskBridge:
    def test_task_registry_metadata(self):
        bridge = TaskBridge()
        tasks = json.loads(bridge.getAvailableTasks())
        assert len(tasks) >= 13

        keys = [t["key"] for t in tasks]
        assert "city_harvest_task" in keys
        assert "gather_task" in keys
        assert "alliance_help_task" in keys
        assert "bio_exploration_task" in keys

    def test_task_schema_and_default_config(self):
        bridge = TaskBridge()
        schema = json.loads(bridge.getTaskSchema("gather_task"))
        assert isinstance(schema, dict)
        assert len(schema) > 0

        default_cfg = json.loads(bridge.getDefaultConfig("gather_task"))
        assert isinstance(default_cfg, dict)


class TestExecutionBridge:
    def test_start_and_stop_run(self):
        bridge = ExecutionBridge()
        status_before = json.loads(bridge.getEngineStatus())
        assert status_before["is_running"] is False

        bridge.startRunAll()
        status_running = json.loads(bridge.getEngineStatus())
        assert status_running["is_running"] is True

        bridge.stopAll()
        status_stopped = json.loads(bridge.getEngineStatus())
        assert status_stopped["is_running"] is False

    def test_execution_bridge_queue_and_scheduler_entries(self):
        bridge = ExecutionBridge()
        q = json.loads(bridge.getQueue())
        entries = json.loads(bridge.getSchedulerEntries())
        assert isinstance(q, list)
        assert isinstance(entries, list)

    def test_start_run_all_scoped_and_phone(self):
        from unittest.mock import MagicMock
        mock_engine = MagicMock()
        bridge = ExecutionBridge(engine=mock_engine)

        bridge.startRunAllScoped("PHONE")
        mock_engine.start_all_ready.assert_called_with(force_run=True, device_type="PHONE")
        status = json.loads(bridge.getEngineStatus())
        assert status["is_running"] is True

        mock_engine.reset_mock()
        bridge.startRunAllPhone()
        mock_engine.start_all_ready.assert_called_with(force_run=True, device_type="PHONE")


class TestOfflineWebAssetsIntegrity:
    def test_assets_exist(self):
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "aoz_desktop", "web"))
        assert os.path.isdir(base_dir)

        index_html = os.path.join(base_dir, "index.html")
        app_css = os.path.join(base_dir, "styles", "app.css")
        app_js = os.path.join(base_dir, "scripts", "app.js")
        qwebchannel_js = os.path.join(base_dir, "scripts", "qwebchannel.js")
        schedule_editor_js = os.path.join(base_dir, "scripts", "schedule_editor.js")
        task_config_renderer_js = os.path.join(base_dir, "scripts", "task_config_renderer.js")

        assert os.path.isfile(index_html)
        assert os.path.isfile(app_css)
        assert os.path.isfile(app_js)
        assert os.path.isfile(qwebchannel_js)
        assert os.path.isfile(schedule_editor_js)
        assert os.path.isfile(task_config_renderer_js)

    def test_no_external_cdn_in_html(self):
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "aoz_desktop", "web"))
        index_html = os.path.join(base_dir, "index.html")
        with open(index_html, "r", encoding="utf-8") as f:
            content = f.read()

        assert "fonts.googleapis.com" not in content, "External Google Fonts CDN link must be removed for offline operation"
        assert "fonts.gstatic.com" not in content, "External Google Fonts CDN link must be removed for offline operation"
        assert "http://" not in content, "No external HTTP links allowed in bundled offline HTML"
