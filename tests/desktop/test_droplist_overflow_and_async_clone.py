"""
Test Suite for Modal Droplist Overflow Prevention and Asynchronous LDPlayer Clone.

Validates:
1. CSS:
   - .modal-dialog.modal-sm has overflow: visible.
   - .modal-dialog.modal-sm .modal-body has overflow: visible.
   - .aoz-select-dropdown has z-index: 10000.
2. aoz_select.js:
   - open() calculates bounding client rect and dynamically sets dropup positioning
     (bottom: calc(100% + 4px)) when spaceBelow < dropdownHeight.
3. ProfileBridge:
   - cloneFinished signal exists on ProfileBridge.
   - cloneLdplayerInstance returns immediate JSON with status: "CLONING" without blocking main thread.
   - Background worker executes clone and emits cloneFinished signal with result payload.
4. app.js:
   - cloneFinished signal is connected in setupBridgeSignals.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from unittest.mock import MagicMock, patch
import pytest

from aoz_desktop.bridge.aoz_bridge import ProfileBridge
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService


@pytest.fixture
def temp_storage():
    temp_dir = tempfile.mkdtemp(prefix="aoz_overflow_clone_test_")
    storage_path = os.path.join(temp_dir, "test_store.json")
    storage = EncryptedLocalStorage(storage_path=storage_path)
    yield storage
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def profile_service(temp_storage):
    return ProfileService(temp_storage)


@pytest.fixture
def profile_bridge(profile_service):
    return ProfileBridge(profile_service)


def test_modal_droplist_css_overflow_and_z_index():
    """Test 1: modal-sm has overflow: visible and aoz-select-dropdown has z-index: 10000."""
    import re
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    app_css_path = os.path.join(repo_root, "aoz_desktop", "web", "styles", "app.css")

    with open(app_css_path, "r", encoding="utf-8") as f:
        css = f.read()

    # 1. modal-sm overflow: visible
    match_modal_sm = re.search(r'\.modal-dialog\.modal-sm\s*\{([^}]+)\}', css)
    assert match_modal_sm is not None
    assert "overflow: visible" in match_modal_sm.group(1)

    # 2. modal-sm .modal-body overflow: visible
    match_modal_body = re.search(r'\.modal-dialog\.modal-sm\s+\.modal-body\s*\{([^}]+)\}', css)
    assert match_modal_body is not None
    assert "overflow: visible" in match_modal_body.group(1)

    # 3. aoz-select-dropdown z-index: 10000
    match_dropdown = re.search(r'\.aoz-select-dropdown\s*\{([^}]+)\}', css)
    assert match_dropdown is not None
    assert "z-index: 10000" in match_dropdown.group(1)


def test_aoz_select_js_dropup_calculation():
    """Test 2: aoz_select.js open() calculates spaceBelow and dynamically applies dropup."""
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    js_path = os.path.join(repo_root, "aoz_desktop", "web", "scripts", "aoz_select.js")

    with open(js_path, "r", encoding="utf-8") as f:
        js = f.read()

    # Verify bounding client rect calculation for dropup
    assert "getBoundingClientRect" in js
    assert "spaceBelow" in js
    assert "dropdownHeight" in js
    assert "this.dropdownEl.style.bottom = 'calc(100% + 4px)'" in js


def test_profile_bridge_async_clone_and_signal(profile_bridge, profile_service):
    """Test 3: ProfileBridge cloneLdplayerInstance is non-blocking, returns CLONING, and emits cloneFinished."""
    from PyQt6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication([])

    # Ensure cloneFinished signal exists on ProfileBridge
    assert hasattr(profile_bridge, "cloneFinished")

    p = profile_service.create_profile(
        name="Device Source",
        device_type="LDPLAYER",
        device_id="emulator-5554"
    )

    signals = []
    profile_bridge.cloneFinished.connect(lambda res: signals.append(json.loads(res)))

    mock_clone_result = {
        "success": True,
        "status": "READY",
        "message": "Nhân bản thành công instance 'Device Clone' từ 'emulator-5554'."
    }

    with patch("aoz_desktop.services.device_factory.DeviceAdapterFactory.clone_ldplayer_instance", return_value=mock_clone_result):
        start_time = time.time()
        res_raw = profile_bridge.cloneLdplayerInstance(p.id, "Device Clone")
        elapsed = time.time() - start_time

        # Ensure call returned almost instantaneously (non-blocking)
        assert elapsed < 0.2
        res = json.loads(res_raw)
        assert res["success"] is True
        assert res["status"] == "CLONING"
        assert "trong nền" in res["message"]

        # Wait briefly for background thread worker to finish and process Qt events
        for _ in range(50):
            app.processEvents()
            if signals:
                break
            time.sleep(0.05)

        assert len(signals) == 1
        worker_res = signals[0]
        assert worker_res["success"] is True
        assert worker_res["status"] == "READY"


def test_app_js_connects_clone_finished_signal():
    """Test 4: app.js connects to profile_bridge.cloneFinished in setupBridgeSignals."""
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    app_js_path = os.path.join(repo_root, "aoz_desktop", "web", "scripts", "app.js")

    with open(app_js_path, "r", encoding="utf-8") as f:
        js = f.read()

    assert "setupBridgeSignals" in js
    assert "this.bridges.profile_bridge.cloneFinished" in js
    assert "cloneFinished.connect" in js


def test_profile_bridge_clone_progress_signal(profile_bridge, profile_service):
    """Test 5: ProfileBridge exposes cloneProgress and emits intermediate percentages during clone."""
    from PyQt6.QtCore import QCoreApplication
    app = QCoreApplication.instance() or QCoreApplication([])

    assert hasattr(profile_bridge, "cloneProgress")

    p = profile_service.create_profile(
        name="Device Source Progress",
        device_type="LDPLAYER",
        device_id="emulator-5556"
    )

    progress_events = []
    finish_events = []
    profile_bridge.cloneProgress.connect(lambda pct, msg: progress_events.append((pct, msg)))
    profile_bridge.cloneFinished.connect(lambda res: finish_events.append(json.loads(res)))

    mock_clone_result = {
        "success": True,
        "status": "READY",
        "message": "Nhân bản thành công instance 'Cloned Device'."
    }

    with patch("aoz_desktop.services.device_factory.DeviceAdapterFactory.clone_ldplayer_instance", return_value=mock_clone_result):
        profile_bridge.cloneLdplayerInstance(p.id, "Cloned Device")

        for _ in range(50):
            app.processEvents()
            if finish_events:
                break
            time.sleep(0.05)

        assert len(finish_events) == 1
        assert finish_events[0]["success"] is True
        assert "new_profile_id" in finish_events[0]

        # Verify progress was emitted
        assert len(progress_events) >= 3
        percentages = [pct for pct, msg in progress_events]
        assert 15 in percentages
        assert 35 in percentages
        assert 100 in percentages


def test_index_html_clone_progress_modal():
    """Test 6: index.html defines modal-clone-progress with bar, percent, status and footer."""
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    html_path = os.path.join(repo_root, "aoz_desktop", "web", "index.html")

    with open(html_path, "r", encoding="utf-8") as f:
        html = f.read()

    assert 'id="modal-clone-progress"' in html
    assert 'id="clone-progress-status"' in html
    assert 'id="clone-progress-percent"' in html
    assert 'id="clone-progress-bar"' in html
    assert 'id="clone-progress-hint"' in html
    assert 'id="clone-progress-footer"' in html


def test_app_js_clone_progress_and_instant_sync():
    """Test 7: app.js listens to cloneProgress, updates activeCloningTasks inline, and auto-selects new profile."""
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    app_js_path = os.path.join(repo_root, "aoz_desktop", "web", "scripts", "app.js")

    with open(app_js_path, "r", encoding="utf-8") as f:
        js = f.read()

    assert "updateCloneProgressUI" in js
    assert "this.bridges.profile_bridge.cloneProgress" in js
    assert "activeCloningTasks" in js
    assert "this.selectProfile(targetId)" in js
    assert "Tab đang bị sao chép" in js
    assert "cloning-row" in js


def test_clone_ldplayer_instance_realtime_progress_callback():
    """Test 8: clone_ldplayer_instance emits progress via callback during execution."""
    from aoz_desktop.services.device_factory import DeviceAdapterFactory

    progress_ticks = []
    def on_tick(pct, msg):
        progress_ticks.append((pct, msg))

    mock_completed_proc = subprocess.CompletedProcess(
        args=["ldconsole", "copy"],
        returncode=0,
        stdout="copy success",
        stderr=""
    )

    with patch("aoz_desktop.services.device_discovery_service._find_ldconsole", return_value=r"C:\Fake\ldconsole.exe"), \
         patch("os.path.isfile", return_value=True), \
         patch("subprocess.run", return_value=mock_completed_proc):
        res = DeviceAdapterFactory.clone_ldplayer_instance("src_0", "dest_0", progress_callback=on_tick)
        assert res["success"] is True
        assert res["status"] == "READY"
        assert len(progress_ticks) >= 2
        assert progress_ticks[0][0] == 15
        assert progress_ticks[-1][0] in (90, 100)


def test_clone_ldplayer_instance_ground_truth_success_when_returncode_nonzero():
    """Test 9: LDPlayer clone succeeds when instance exists in discovery even if returncode != 0."""
    from aoz_desktop.services.device_factory import DeviceAdapterFactory
    from aoz_desktop.core.device_descriptor import DeviceDescriptor, DeviceKind

    mock_desc = DeviceDescriptor(
        device_id="ldplayer:Farm_1_Clone_091",
        device_kind=DeviceKind.LDPLAYER,
        display_name="Farm_1_Clone_091",
        instance_name="Farm_1_Clone_091",
        instance_index=3,
        serial="emulator-5560",
    )

    mock_failed_proc = subprocess.CompletedProcess(
        args=["ldconsole", "copy"],
        returncode=4,
        stdout="exit with code 4",
        stderr="warning"
    )

    with patch("aoz_desktop.services.device_discovery_service._find_ldconsole", return_value=r"C:\Fake\ldconsole.exe"), \
         patch("os.path.isfile", return_value=True), \
         patch("subprocess.run", return_value=mock_failed_proc), \
         patch("aoz_desktop.services.device_discovery_service.DeviceDiscoveryService.discover_ldplayer_instances", return_value=[mock_desc]):
        res = DeviceAdapterFactory.clone_ldplayer_instance("Farm_1", "Farm_1_Clone_091")
        assert res["success"] is True
        assert res["status"] == "READY"
        assert res["metadata"]["instance_index"] == 3
        assert res["metadata"]["serial"] == "emulator-5560"




