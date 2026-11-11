"""
Test Suite for Script Studio, Modal Dropdowns, Scrollbar Styling, and LDPlayer Clone Mechanics.

Validates:
1. aoz_desktop/web/styles/app.css:
   - Modern slim scrollbar rules: ::-webkit-scrollbar and scrollbar-width are defined.
2. aoz_desktop/web/index.html:
   - #select-profile-script and #select-acc-script contain no mock/hardcoded junk options
     ("Chu kỳ Thu gom Tài nguyên", "Chu kỳ Đêm", "Daily Farm Nhẹ").
3. aoz_desktop/bridge/aoz_bridge.py:
   - ProfileBridge exposes assignProfileScript, assignAccountScript, and cloneLdplayerInstance slots.
   - assignProfileScript and assignAccountScript return ASSIGNED status and emit profilesChanged.
4. aoz_desktop/services/device_factory.py:
   - clone_ldplayer_instance treats "don't exist" or "not exist" in output as failure (BACKEND_GAP),
     never false-positive READY.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from unittest.mock import MagicMock, patch
import pytest

from aoz_desktop.bridge.aoz_bridge import ProfileBridge
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.services.device_factory import DeviceAdapterFactory
from aoz_desktop.core.task_registry import TaskRegistry


@pytest.fixture
def temp_storage():
    temp_dir = tempfile.mkdtemp(prefix="aoz_studio_clone_test_")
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


def test_app_css_slim_scrollbars():
    """Test 1: app.css contains slim modern scrollbar styling rules."""
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    app_css_path = os.path.join(repo_root, "aoz_desktop", "web", "styles", "app.css")

    with open(app_css_path, "r", encoding="utf-8") as f:
        css = f.read()

    assert "scrollbar-width: thin;" in css
    assert "::-webkit-scrollbar" in css
    assert "::-webkit-scrollbar-thumb" in css
    assert "::-webkit-scrollbar-track" in css


def test_index_html_clean_script_select_dropdowns():
    """Test 2: index.html script select dropdowns contain no junk hardcoded options."""
    import re
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    index_html_path = os.path.join(repo_root, "aoz_desktop", "web", "index.html")

    with open(index_html_path, "r", encoding="utf-8") as f:
        html = f.read()

    # Extract #select-profile-script block
    match_prof = re.search(r'<select[^>]*id=["\']select-profile-script["\'][^>]*>(.*?)</select>', html, re.DOTALL)
    assert match_prof is not None, "#select-profile-script not found in index.html"
    prof_select_content = match_prof.group(1)

    # Extract #select-acc-script block
    match_acc = re.search(r'<select[^>]*id=["\']select-acc-script["\'][^>]*>(.*?)</select>', html, re.DOTALL)
    assert match_acc is not None, "#select-acc-script not found in index.html"
    acc_select_content = match_acc.group(1)

    # Forbidden junk options inside dropdowns
    forbidden_junk = [
        "Chu kỳ Thu gom Tài nguyên",
        "Chu kỳ Đêm",
        "Daily Farm Nhẹ",
    ]
    for junk in forbidden_junk:
        assert junk not in prof_select_content, f"Hardcoded option '{junk}' found in #select-profile-script!"
        assert junk not in acc_select_content, f"Hardcoded option '{junk}' found in #select-acc-script!"

    # Verify both dropdowns contain only the clean default empty placeholder
    assert "-- Chưa có kịch bản nào --" in prof_select_content
    assert "-- Chưa có kịch bản nào --" in acc_select_content


def test_profile_bridge_assign_and_clone_slots(profile_bridge, profile_service, script_service):
    """Test 3: ProfileBridge exposes assignProfileScript, assignAccountScript, cloneLdplayerInstance."""
    # Check slots exist
    assert hasattr(profile_bridge, "assignProfileScript")
    assert hasattr(profile_bridge, "assignAccountScript")
    assert hasattr(profile_bridge, "cloneLdplayerInstance")

    p = profile_service.create_profile(name="Test Device", device_id="emu-1")
    acc = profile_service.add_farm_account(
        profile_id=p.id,
        account_name="Account 1",
        username="user1@aoz.local",
        password_plain="Pass123"
    )
    s = script_service.create_script("Farming Script", "USER")

    signals = []
    profile_bridge.profilesChanged.connect(lambda: signals.append(True))

    # 1. assignProfileScript
    res_prof_raw = profile_bridge.assignProfileScript(p.id, s.id)
    res_prof = json.loads(res_prof_raw)
    assert res_prof["success"] is True
    assert res_prof["status"] == "ASSIGNED"
    assert len(signals) == 1
    assert profile_service.storage.get_profile_override(p.id, s.id) is not None

    # 2. assignAccountScript
    res_acc_raw = profile_bridge.assignAccountScript(acc.id, s.id)
    res_acc = json.loads(res_acc_raw)
    assert res_acc["success"] is True
    assert res_acc["status"] == "ASSIGNED"
    assert len(signals) == 2
    assert profile_service.storage.get_override(acc.id, s.id) is not None

    # 3. cloneLdplayerInstance returns structured response
    clone_res_raw = profile_bridge.cloneLdplayerInstance(p.id, "Cloned Profile")
    clone_res = json.loads(clone_res_raw)
    assert "success" in clone_res
    assert "status" in clone_res


def test_device_factory_clone_ldplayer_dont_exist_detection():
    """Test 4: clone_ldplayer_instance treats 'don't exist' output as failure / BACKEND_GAP."""
    # Mock ldconsole binary path
    with patch("aoz_desktop.services.device_discovery_service._find_ldconsole", return_value="C:\\Fake\\ldconsole.exe"), \
         patch("os.path.isfile", return_value=True):

        # Case 1: returncode is 0 but output contains "don't exist"
        mock_completed_proc = subprocess.CompletedProcess(
            args=["ldconsole", "copy"],
            returncode=0,
            stdout="The source instance don't exist",
            stderr=""
        )
        with patch("subprocess.run", return_value=mock_completed_proc):
            res = DeviceAdapterFactory.clone_ldplayer_instance("missing_source", "New Clone")
            assert res["success"] is False
            assert res["status"] == "BACKEND_GAP"
            assert "bảo trì an toàn" in res["message"]

        # Case 2: output contains "not exist"
        mock_proc_not_exist = subprocess.CompletedProcess(
            args=["ldconsole", "copy"],
            returncode=0,
            stdout="instance does not exist",
            stderr=""
        )
        with patch("subprocess.run", return_value=mock_proc_not_exist):
            res2 = DeviceAdapterFactory.clone_ldplayer_instance("missing_source", "New Clone")
            assert res2["success"] is False
            assert res2["status"] == "BACKEND_GAP"

        # Case 3: Genuine success without error phrases
        mock_proc_ok = subprocess.CompletedProcess(
            args=["ldconsole", "copy"],
            returncode=0,
            stdout="copy success",
            stderr=""
        )
        with patch("subprocess.run", return_value=mock_proc_ok):
            res_ok = DeviceAdapterFactory.clone_ldplayer_instance("source_0", "New Clone")
            assert res_ok["success"] is True
            assert res_ok["status"] == "READY"
            assert "Nhân bản thành công" in res_ok["message"]

