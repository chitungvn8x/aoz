"""
Test Suite for Device Scan, Profile Creation Sync, Modal Deletion Bindings, and Modal Rendering.

Validates:
1. ProfileBridge.scanDevices() returns valid JSON array (both empty and populated cases).
2. index.html:
   - Device scan button triggers AOZApp.scanDevices().
   - 'Xóa vĩnh viễn' button in modal-confirm-delete-profile calls AOZApp.executeDeleteCurrentProfile().
   - 'Xóa' button in modal-confirm-delete-account calls AOZApp.executeDeleteFarmAccount().
3. app.js:
   - createProfileFromSelectedDevice calls loadProfiles immediately after successful creation.
4. app.css:
   - .modal-overlay does NOT contain backdrop-filter: blur (which triggers flickering in QtWebEngine).
   - Modal animation does NOT contain scale transforms that cause blur/flickering.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
from unittest.mock import MagicMock, patch
import pytest

from aoz_desktop.bridge.aoz_bridge import ProfileBridge
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.core.device_descriptor import DeviceDescriptor, DeviceKind, ConnectionState


@pytest.fixture
def temp_storage():
    temp_dir = tempfile.mkdtemp(prefix="aoz_dev_sync_test_")
    storage_path = os.path.join(temp_dir, "test_dev_sync_store.json")
    storage = EncryptedLocalStorage(storage_path=storage_path)
    yield storage
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def profile_service(temp_storage):
    return ProfileService(temp_storage)


@pytest.fixture
def profile_bridge(profile_service):
    return ProfileBridge(profile_service)


def test_profile_bridge_scan_devices_returns_json_array(profile_bridge):
    """Test 1A: scanDevices returns a valid JSON array when no devices are connected."""
    with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[]):
        res_raw = profile_bridge.scanDevices()
        res = json.loads(res_raw)
        assert isinstance(res, list)
        assert len(res) == 0


def test_profile_bridge_scan_devices_populated(profile_bridge):
    """Test 1B: scanDevices returns populated list of descriptors with expected fields."""
    mock_descriptor = DeviceDescriptor(
        device_id="emulator-5554",
        device_kind=DeviceKind.LDPLAYER,
        display_name="LDPlayer-1",
        serial="emulator-5554",
        adb_state="device",
        instance_name="LDPlayer-1",
        is_running=True,
        resolution="540x960",
        dpi=240,
        connection_state=ConnectionState.READY,
    )
    with patch.object(profile_bridge.discovery_service, "discover_all", return_value=[mock_descriptor]):
        res_raw = profile_bridge.scanDevices()
        res = json.loads(res_raw)
        assert isinstance(res, list)
        assert len(res) == 1
        item = res[0]
        assert item["device_id"] == "emulator-5554"
        assert item["device_kind"] == "LDPLAYER"
        assert item["display_name"] == "LDPlayer-1"
        assert item["instance_name"] == "LDPlayer-1"
        assert item["is_running"] is True
        assert item["resolution"] == "540x960"
        assert item["dpi"] == 240
        assert item["connection_state"] == "READY"


def test_index_html_modal_button_bindings():
    """Test 2: index.html has correct bindings for scanDevices, delete profile, and delete account."""
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    index_html_path = os.path.join(repo_root, "aoz_desktop", "web", "index.html")

    with open(index_html_path, "r", encoding="utf-8") as f:
        html = f.read()

    # 1. Device scan trigger
    assert "AOZApp.scanDevices()" in html

    # 2. modal-confirm-delete-profile binds to executeDeleteCurrentProfile
    assert 'id="modal-confirm-delete-profile"' in html
    assert 'AOZApp.executeDeleteCurrentProfile()' in html

    # 3. modal-confirm-delete-account binds to executeDeleteFarmAccount
    assert 'id="modal-confirm-delete-account"' in html
    assert 'AOZApp.executeDeleteFarmAccount()' in html


def test_app_js_create_profile_sync_flow():
    """Test 3: app.js createProfileFromSelectedDevice calls loadProfiles immediately upon success."""
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    app_js_path = os.path.join(repo_root, "aoz_desktop", "web", "scripts", "app.js")

    with open(app_js_path, "r", encoding="utf-8") as f:
        js = f.read()

    assert "createProfileFromSelectedDevice" in js
    # Confirm it updates selectedProfileId and calls loadProfiles(res.id)
    assert "this.selectedProfileId = res.id;" in js
    assert "this.loadProfiles(res.id);" in js


def test_app_css_flicker_free_modal_styles():
    """Test 4: app.css modal-overlay has no backdrop-filter blur and no scaling animation causing flicker."""
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    app_css_path = os.path.join(repo_root, "aoz_desktop", "web", "styles", "app.css")

    with open(app_css_path, "r", encoding="utf-8") as f:
        css = f.read()

    # Must NOT have backdrop-filter: blur anywhere in modal styling
    assert "backdrop-filter" not in css

    # fadeIn animation must only animate opacity, without scale transforms
    assert "@keyframes fadeIn" in css
    # Ensure fadeIn does not use transform: scale(...)
    fade_in_block = css[css.find("@keyframes fadeIn"):css.find("@keyframes fadeIn") + 120]
    assert "scale" not in fade_in_block

