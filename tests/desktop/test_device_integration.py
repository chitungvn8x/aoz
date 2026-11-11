"""
Device Integration Unit Tests (Worker D).

Audits and verifies:
1. Real device enumeration for LDPlayer instances and Phone Farm devices via DeviceDiscoveryService.
2. DeviceDescriptor accuracy, portrait resolution normalization, empty device handling.
3. DeviceAdapterFactory:
   - instantiation of PhoneFarmAdapter and LDPlayerAdapter
   - safe connection test returning {"success": bool, "status": "READY" | "BLOCKED", ...}
   - reconnect logic
   - capture_screenshot_base64 returning valid data URL
   - clone_ldplayer_instance handling (success vs BACKEND_GAP per Section 31)
4. Integration with ProfileBridge and DeviceBridge.
"""
from __future__ import annotations

import base64
import json
import subprocess
from unittest.mock import MagicMock, patch
import numpy as np
import pytest

from aoz_desktop.core.device_descriptor import ConnectionState, DeviceDescriptor, DeviceKind
from aoz_desktop.services.device_discovery_service import DeviceDiscoveryService, _find_adb, _find_ldconsole
from aoz_desktop.services.device_factory import DeviceAdapterFactory


class TestDeviceDiscoveryService:
    def test_find_ldconsole_and_adb_helpers(self):
        # Even if not installed on arbitrary test machines, functions must return Optional[str] safely without throwing
        ld = _find_ldconsole()
        adb = _find_adb()
        assert ld is None or isinstance(ld, str)
        assert adb is None or isinstance(adb, str)

    def test_discover_ldplayer_instances_parsing(self):
        svc = DeviceDiscoveryService()
        sample_list2_output = (
            "0,Farm_Alpha,1001,1002,1,501,502,400,652,120\n"
            "1,Farm_Beta,0,0,0,-1,-1,960,540,240\n"
            "2,Farm_Gamma,0,0,0,-1,-1,0,0,0\n"
        )
        with patch.object(svc, "_get_ldconsole", return_value=r"C:\fake\ldconsole.exe"), \
             patch("subprocess.run") as mock_run, \
             patch.object(svc, "_get_all_adb_states", return_value={"emulator-5554": "device"}), \
             patch.object(svc, "_check_adb_state") as mock_check_adb:

            mock_run.return_value = MagicMock(returncode=0, stdout=sample_list2_output, stderr="")
            mock_check_adb.side_effect = lambda serial, port=5037: "device" if "5554" in serial else None

            descriptors = svc.discover_ldplayer_instances()
            assert len(descriptors) == 3

            # Instance 0 (Running, connected via ADB)
            d0 = descriptors[0]
            assert d0.device_id == "Farm_Alpha"
            assert d0.device_kind == DeviceKind.LDPLAYER
            assert d0.serial == "emulator-5554"
            assert d0.is_running is True
            assert d0.connection_state == ConnectionState.CONNECTED
            assert d0.resolution == "400x652"
            assert d0.dpi == 120

            # Instance 1 (Stopped, orientation normalized from 960x540 to 540x960 portrait)
            d1 = descriptors[1]
            assert d1.device_id == "Farm_Beta"
            assert d1.is_running is False
            assert d1.connection_state == ConnectionState.DISCOVERED
            assert d1.resolution == "540x960"
            assert d1.dpi == 240

            # Instance 2 (Invalid resolution 0x0)
            d2 = descriptors[2]
            assert d2.device_id == "Farm_Gamma"
            assert d2.resolution is None

    def test_discover_ldplayer_missing_console_returns_empty(self):
        svc = DeviceDiscoveryService()
        with patch.object(svc, "_get_ldconsole", return_value=None):
            assert svc.discover_ldplayer_instances() == []

    def test_discover_ldplayer_failed_command_returns_empty(self):
        svc = DeviceDiscoveryService()
        with patch.object(svc, "_get_ldconsole", return_value=r"C:\fake\ldconsole.exe"), \
             patch("subprocess.run", side_effect=subprocess.SubprocessError("Failed")):
            assert svc.discover_ldplayer_instances() == []

    def test_discover_phone_devices_parsing(self):
        svc = DeviceDiscoveryService()
        adb_output_5037 = (
            "List of devices attached\n"
            "R58M109XYZ\tdevice\n"
            "emulator-5554\tdevice\n"  # Should be filtered out from phone list
        )
        adb_output_5038 = (
            "List of devices attached\n"
            "R58M109XYZ\tdevice\n"  # Duplicate serial across ports should be deduplicated
            "R58M200ABC\toffline\n"
        )

        def mock_subprocess_run(cmd, *args, **kwargs):
            if "-P" in cmd and "devices" in cmd:
                port = cmd[cmd.index("-P") + 1]
                if port == "5037":
                    return MagicMock(returncode=0, stdout=adb_output_5037)
                elif port == "5038":
                    return MagicMock(returncode=0, stdout=adb_output_5038)
            elif "wm" in cmd and "size" in cmd:
                return MagicMock(returncode=0, stdout="Physical size: 1080x2280\n")
            elif "wm" in cmd and "density" in cmd:
                return MagicMock(returncode=0, stdout="Physical density: 420\n")
            elif "getprop" in cmd:
                return MagicMock(returncode=0, stdout="SM-N975F\n")
            return MagicMock(returncode=1, stdout="", stderr="error")

        with patch.object(svc, "_get_adb", return_value=r"C:\fake\adb.exe"), \
             patch("subprocess.run", side_effect=mock_subprocess_run):

            phones = svc.discover_phone_devices()
            assert len(phones) == 2

            # Device 1: online phone
            p1 = next(p for p in phones if p.serial == "R58M109XYZ")
            assert p1.device_kind == DeviceKind.PHONE
            assert p1.display_name == "SM-N975F"
            assert p1.connection_state == ConnectionState.CONNECTED
            assert p1.resolution == "1080x2280"
            assert p1.dpi == 420

            # Device 2: offline phone
            p2 = next(p for p in phones if p.serial == "R58M200ABC")
            assert p2.device_kind == DeviceKind.PHONE
            assert p2.connection_state == ConnectionState.OFFLINE

            # Emulators must NEVER be included in phone devices
            assert not any("emulator" in p.serial for p in phones)

    def test_discover_phone_devices_empty_or_missing_adb(self):
        svc = DeviceDiscoveryService()
        with patch.object(svc, "_get_adb", return_value=None):
            assert svc.discover_phone_devices() == []

    def test_discover_all_returns_empty_when_no_devices_found(self):
        svc = DeviceDiscoveryService()
        with patch.object(svc, "discover_ldplayer_instances", return_value=[]), \
             patch.object(svc, "discover_phone_devices", return_value=[]):
            result = svc.discover_all()
            assert result == []
            assert isinstance(result, list)


class TestDeviceAdapterFactory:
    def test_create_for_profile_phone(self):
        profile = MagicMock(device_type="PHONE", device_id="SERIAL123")
        with patch("phone_farm_adapter.PhoneFarmAdapter") as mock_phone:
            mock_phone.return_value = MagicMock()
            adapter = DeviceAdapterFactory.create_for_profile(profile)
            mock_phone.assert_called_once_with(serial="SERIAL123")
            assert adapter == mock_phone.return_value

    def test_create_for_profile_ldplayer(self):
        profile = MagicMock(device_type="LDPLAYER", device_id="LDPlayer-1")
        with patch("ldplayer_adapter.LDPlayerAdapter") as mock_ld:
            mock_ld.return_value = MagicMock()
            adapter = DeviceAdapterFactory.create_for_profile(profile)
            mock_ld.assert_called_once_with(window_title="LDPlayer-1", serial=None)
            assert adapter == mock_ld.return_value

    def test_test_connection_ready(self):
        profile = MagicMock(name="Farm Phone 1", device_type="PHONE", device_id="SERIAL123")
        mock_adapter = MagicMock()
        mock_adapter.active_port = 5037
        mock_adapter.serial = "SERIAL123"
        mock_adapter.raw_width = 1080
        mock_adapter.raw_height = 2400

        with patch.object(DeviceAdapterFactory, "create_for_profile", return_value=mock_adapter):
            res = DeviceAdapterFactory.test_connection(profile)
            assert res["success"] is True
            assert res["status"] == "READY"
            assert "Kết nối thành công" in res["message"]
            assert res["metadata"]["active_port"] == 5037
            assert res["metadata"]["raw_resolution"] == "1080x2400"
            mock_adapter.connect.assert_called_once()

    def test_test_connection_blocked(self):
        profile = MagicMock(name="Farm LD 99", device_type="LDPLAYER", device_id="Instance_99")
        mock_adapter = MagicMock()
        mock_adapter.connect.side_effect = ConnectionError("Could not find window handle")

        with patch.object(DeviceAdapterFactory, "create_for_profile", return_value=mock_adapter):
            res = DeviceAdapterFactory.test_connection(profile)
            assert res["success"] is False
            assert res["status"] == "BLOCKED"
            assert "Không thể kết nối" in res["message"]
            assert "Could not find window handle" in res["metadata"]["error"]

    def test_reconnect_phone(self):
        profile = MagicMock(name="Farm Phone", device_type="PHONE", device_id="R58M123")
        from phone_farm_adapter import PhoneFarmAdapter
        PhoneFarmAdapter._PORT_CACHE["R58M123"] = 5037

        with patch.object(DeviceAdapterFactory, "test_connection") as mock_test:
            mock_test.return_value = {"success": True, "status": "READY", "message": "OK", "metadata": {}}
            res = DeviceAdapterFactory.reconnect(profile)
            assert res["success"] is True
            assert "R58M123" not in PhoneFarmAdapter._PORT_CACHE
            mock_test.assert_called_once_with(profile)

    def test_capture_screenshot_base64_success(self):
        profile = MagicMock(device_type="LDPLAYER", device_id="Farm_1")
        mock_adapter = MagicMock()
        dummy_img = np.zeros((100, 100, 3), dtype=np.uint8)
        dummy_img[:, :] = (255, 0, 0)
        mock_adapter.capture_screenshot.return_value = dummy_img

        with patch.object(DeviceAdapterFactory, "create_for_profile", return_value=mock_adapter):
            data_url = DeviceAdapterFactory.capture_screenshot_base64(profile)
            assert data_url.startswith("data:image/png;base64,")
            raw_b64 = data_url.split(",", 1)[1]
            png_bytes = base64.b64decode(raw_b64)
            assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"

    def test_clone_ldplayer_instance_success(self):
        with patch("aoz_desktop.services.device_discovery_service._find_ldconsole", return_value=r"C:\fake\ldconsole.exe"), \
             patch("os.path.isfile", return_value=True), \
             patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="Copy success", stderr="")
            res = DeviceAdapterFactory.clone_ldplayer_instance("Farm_1", "Farm_1_Copy")
            assert res["success"] is True
            assert res["status"] == "READY"
            assert "Nhân bản thành công" in res["message"]
            mock_run.assert_called_once_with(
                [r"C:\fake\ldconsole.exe", "copy", "--name", "Farm_1_Copy", "--from", "Farm_1"],
                capture_output=True, text=True, timeout=90, shell=False
            )

    def test_clone_ldplayer_instance_backend_gap_missing_ldconsole(self):
        with patch("aoz_desktop.services.device_discovery_service._find_ldconsole", return_value=None):
            res = DeviceAdapterFactory.clone_ldplayer_instance("Farm_1", "Farm_1_Copy")
            assert res["success"] is False
            assert res["status"] == "BACKEND_GAP"
            assert "Tính năng nhân bản LDPlayer đang được bảo trì an toàn. Vui lòng nhân bản trực tiếp từ LDMultiPlayer." in res["message"]

    def test_clone_ldplayer_instance_backend_gap_on_failure(self):
        with patch("aoz_desktop.services.device_discovery_service._find_ldconsole", return_value=r"C:\fake\ldconsole.exe"), \
             patch("os.path.isfile", return_value=True), \
             patch("subprocess.run") as mock_run:
            mock_run.return_value = MagicMock(returncode=1, stdout="", stderr="Disk full")
            res = DeviceAdapterFactory.clone_ldplayer_instance("Farm_1", "Farm_1_Copy")
            assert res["success"] is False
            assert res["status"] == "BACKEND_GAP"
            assert "Tính năng nhân bản LDPlayer đang được bảo trì an toàn. Vui lòng nhân bản trực tiếp từ LDMultiPlayer." in res["message"]
