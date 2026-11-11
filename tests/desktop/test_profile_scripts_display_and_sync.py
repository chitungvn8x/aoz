"""
Test Suite for Profile Scripts Display and Bidirectional Sync.

Validates:
1. ProfileBridge.getProfile() returns "profile_scripts" key in serialized JSON.
2. assignProfileScript:
   - Assigning a script causes getProfile to return that script in "profile_scripts".
   - Serialized script contains script_id, name, schedule_mode, schedule_config, task_count, priority_index.
3. removeProfileDefaultScript:
   - Removing the script causes getProfile to omit it from "profile_scripts".
   - Emits profilesChanged signal.
4. app.js:
   - Contains definition of renderProfileDefaultScripts.
   - renderProfileDetail calls renderProfileDefaultScripts.
   - renderProfileEmptyDetail calls renderProfileDefaultScripts.
   - Remove button in script item triggers AOZApp.removeScriptFromProfile.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import pytest

from aoz_desktop.bridge.aoz_bridge import ProfileBridge, ScriptBridge
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.core.task_registry import TaskRegistry


@pytest.fixture
def temp_storage():
    temp_dir = tempfile.mkdtemp(prefix="aoz_prof_scripts_test_")
    storage_path = os.path.join(temp_dir, "test_store.json")
    storage = EncryptedLocalStorage(storage_path=storage_path)
    yield storage
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def profile_service(temp_storage):
    return ProfileService(temp_storage)


@pytest.fixture
def script_service(temp_storage):
    return ScriptService(temp_storage, TaskRegistry())


@pytest.fixture
def profile_bridge(profile_service):
    return ProfileBridge(profile_service)


@pytest.fixture
def script_bridge(script_service):
    return ScriptBridge(script_service)


def test_get_profile_returns_profile_scripts_key(profile_service, profile_bridge):
    """Test 1: ProfileBridge.getProfile() includes 'profile_scripts' array in JSON output."""
    p = profile_service.create_profile(name="Test Profile 1", device_id="emu-1")
    raw_json = profile_bridge.getProfile(p.id)
    data = json.loads(raw_json)

    assert "profile_scripts" in data
    assert isinstance(data["profile_scripts"], list)
    assert len(data["profile_scripts"]) == 0


def test_assign_and_remove_profile_default_script(profile_service, script_service, profile_bridge):
    """Test 2: assignProfileScript populates profile_scripts; removeProfileDefaultScript removes it."""
    p = profile_service.create_profile(name="Main Device", device_id="emu-main")
    s = script_service.create_script("Farm Routine A", "USER")

    signals = []
    profile_bridge.profilesChanged.connect(lambda: signals.append(True))

    # 1. Assign script
    res_assign_raw = profile_bridge.assignProfileScript(p.id, s.id)
    res_assign = json.loads(res_assign_raw)
    assert res_assign["success"] is True
    assert res_assign["status"] == "ASSIGNED"
    assert len(signals) == 1

    # 2. Check getProfile reflects the newly assigned script
    data_after_assign = json.loads(profile_bridge.getProfile(p.id))
    scripts = data_after_assign.get("profile_scripts", [])
    assert len(scripts) == 1
    assigned_item = scripts[0]
    assert assigned_item["script_id"] == s.id
    assert assigned_item["name"] == "Farm Routine A"
    assert assigned_item["schedule_mode"] == "USER"
    assert "schedule_config" in assigned_item
    assert "task_count" in assigned_item

    # 3. Remove script via removeProfileDefaultScript
    res_remove_raw = profile_bridge.removeProfileDefaultScript(p.id, s.id)
    res_remove = json.loads(res_remove_raw)
    assert res_remove["success"] is True
    assert res_remove["status"] == "DELETED"
    assert len(signals) == 2

    # 4. Check getProfile no longer lists the script
    data_after_remove = json.loads(profile_bridge.getProfile(p.id))
    assert len(data_after_remove.get("profile_scripts", [])) == 0


def test_app_js_render_profile_default_scripts_integration():
    """Test 3: app.js defines renderProfileDefaultScripts and binds it into profile views."""
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    app_js_path = os.path.join(repo_root, "aoz_desktop", "web", "scripts", "app.js")

    with open(app_js_path, "r", encoding="utf-8") as f:
        js = f.read()

    # Function definition
    assert "renderProfileDefaultScripts: function(scripts)" in js

    # Called in renderProfileDetail
    assert "this.renderProfileDefaultScripts(p.profile_scripts || []);" in js

    # Called in renderProfileEmptyDetail
    assert "this.renderProfileDefaultScripts([]);" in js

    # Remove button triggers AOZApp.removeScriptFromProfile
    assert "AOZApp.removeScriptFromProfile(" in js

