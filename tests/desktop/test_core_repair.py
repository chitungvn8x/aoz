"""
Unit tests for AOZ Desktop Core Repair.
Covers:
- Resolution parsing (safe parsing, fallback)
- DeviceDescriptor DTO contract
- DeviceAdapterFactory routing
- Profile model resolution normalization and validation
- Mock seed gate (AOZ_DEV_MODE gating)
"""
import os
import pytest
from unittest.mock import MagicMock, patch

from aoz_desktop.core.device_descriptor import DeviceDescriptor, DeviceKind, ConnectionState
from aoz_desktop.core.models import Profile
from aoz_desktop.services.device_factory import DeviceAdapterFactory
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.ui.views.profiles_view import _parse_resolution


class TestResolutionParsing:
    def test_parse_resolution_standard(self):
        assert _parse_resolution("540x960") == "540 × 960"
        assert _parse_resolution("720x1280") == "720 × 1280"
        assert _parse_resolution("1080X1920") == "1080 × 1920"

    def test_parse_resolution_empty_or_whitespace(self):
        assert _parse_resolution("") == "Chưa rõ"
        assert _parse_resolution("   ") == "Chưa rõ"
        assert _parse_resolution(None) == "Chưa rõ"

    def test_parse_resolution_fallback_non_standard(self):
        assert _parse_resolution("auto") == "auto"


class TestDeviceDescriptorDTO:
    def test_ldplayer_descriptor(self):
        desc = DeviceDescriptor(
            device_id="LDPlayer-1",
            device_kind=DeviceKind.LDPLAYER,
            display_name="Farm 1",
            serial="emulator-5554",
            adb_state="device",
            instance_index=0,
            instance_name="LDPlayer-1",
            is_running=True,
            resolution="540x960",
            dpi=240,
        )
        assert desc.is_emulator is True
        assert desc.is_physical_phone is False
        assert desc.is_adb_connected is True
        assert desc.resolved_resolution == "540x960"
        
        args = desc.to_profile_args()
        assert args == {
            "device_type": "LDPLAYER",
            "device_id": "LDPlayer-1",
            "resolution": "540x960",
            "dpi": 240,
        }
        assert "Farm 1" in repr(desc)
        assert "emulator-5554" in repr(desc)

    def test_phone_descriptor(self):
        desc = DeviceDescriptor(
            device_id="R58M123456",
            device_kind=DeviceKind.PHONE,
            display_name="Galaxy S10",
            serial="R58M123456",
            adb_state="device",
            resolution="1080x1920",
            dpi=420,
        )
        assert desc.is_emulator is False
        assert desc.is_physical_phone is True
        assert desc.is_adb_connected is True
        assert desc.resolved_resolution == "1080x1920"

        args = desc.to_profile_args()
        assert args["device_type"] == "PHONE"
        assert args["device_id"] == "R58M123456"

    def test_descriptor_default_resolution(self):
        desc = DeviceDescriptor(
            device_id="phone-01",
            device_kind=DeviceKind.PHONE,
            display_name="Phone 1",
        )
        assert desc.resolved_resolution == "540x960"
        assert desc.to_profile_args()["resolution"] == "540x960"
        assert desc.to_profile_args()["dpi"] == 240


class TestDeviceAdapterFactory:
    def test_create_for_profile_phone(self):
        profile = MagicMock(device_type="PHONE", device_id="phone-serial-123")
        with patch("phone_farm_adapter.PhoneFarmAdapter") as MockPhoneAdapter:
            MockPhoneAdapter.return_value = MagicMock()
            adapter = DeviceAdapterFactory.create_for_profile(profile)
            MockPhoneAdapter.assert_called_once_with(serial="phone-serial-123")
            assert adapter == MockPhoneAdapter.return_value

    def test_create_for_profile_ldplayer_named_instance(self):
        profile = MagicMock(device_type="LDPLAYER", device_id="Instance_1")
        with patch("ldplayer_adapter.LDPlayerAdapter") as MockLDAdapter:
            MockLDAdapter.return_value = MagicMock()
            adapter = DeviceAdapterFactory.create_for_profile(profile)
            MockLDAdapter.assert_called_once_with(window_title="Instance_1", serial=None)
            assert adapter == MockLDAdapter.return_value

    def test_create_for_profile_ldplayer_emulator_serial(self):
        profile = MagicMock(device_type="LDPLAYER", device_id="emulator-5554")
        with patch("ldplayer_adapter.LDPlayerAdapter") as MockLDAdapter:
            MockLDAdapter.return_value = MagicMock()
            adapter = DeviceAdapterFactory.create_for_profile(profile)
            MockLDAdapter.assert_called_once_with(window_title=None, serial="emulator-5554")

    def test_create_for_profile_unknown_type(self):
        profile = MagicMock(device_type="UNKNOWN", device_id="xyz")
        with pytest.raises(ValueError, match="Unknown device_type"):
            DeviceAdapterFactory.create_for_profile(profile)

    def test_create_for_descriptor_phone(self):
        desc = DeviceDescriptor(
            device_id="phone-123",
            device_kind=DeviceKind.PHONE,
            display_name="Phone 1",
            serial="phone-123",
        )
        with patch("phone_farm_adapter.PhoneFarmAdapter") as MockPhoneAdapter:
            MockPhoneAdapter.return_value = MagicMock()
            adapter = DeviceAdapterFactory.create_for_descriptor(desc)
            MockPhoneAdapter.assert_called_once_with(serial="phone-123")

    def test_create_for_descriptor_ldplayer(self):
        desc = DeviceDescriptor(
            device_id="LDPlayer-2",
            device_kind=DeviceKind.LDPLAYER,
            display_name="Farm 2",
            instance_name="LDPlayer-2",
        )
        with patch("ldplayer_adapter.LDPlayerAdapter") as MockLDAdapter:
            MockLDAdapter.return_value = MagicMock()
            adapter = DeviceAdapterFactory.create_for_descriptor(desc)
            MockLDAdapter.assert_called_once_with(window_title="LDPlayer-2")


class TestProfileModelAndServiceValidation:
    def test_profile_resolution_normalization(self):
        p1 = Profile(
            name="Tuple_Res",
            device_type="LDPLAYER",
            device_id="instance-0",
            resolution=(540, 960),
            dpi=240,
        )
        assert p1.resolution == "540x960"

        p2 = Profile(
            name="Dict_Res",
            device_type="PHONE",
            device_id="phone-0",
            resolution={"width": 720, "height": 1280},
            dpi=320,
        )
        assert p2.resolution == "720x1280"

    def test_create_profile_requires_device_id(self):
        mock_storage = MagicMock()
        service = ProfileService(mock_storage)
        with pytest.raises(ValueError, match="device_id must be provided explicitly"):
            service.create_profile(name="NoDevice", device_id="")

    def test_create_profile_valid(self):
        mock_storage = MagicMock()
        mock_storage.get_device.return_value = None
        mock_storage.save_profile.side_effect = lambda p: p
        service = ProfileService(mock_storage)
        p = service.create_profile(
            name="Farm 1",
            device_type="PHONE",
            device_id="SERIAL123",
            resolution="720x1280",
            dpi=320,
        )
        assert p.name == "Farm 1"
        assert p.device_id == "SERIAL123"
        assert p.resolution == "720x1280"
        assert p.dpi == 320


class TestMockSeedGate:
    def test_ensure_initial_seeds_disabled_by_default(self, monkeypatch):
        monkeypatch.delenv("AOZ_DEV_MODE", raising=False)
        mock_win = MagicMock()

        from aoz_desktop.ui.main_window import MainWindow
        MainWindow.ensure_initial_seeds(mock_win)

        mock_win.profile_service.list_profiles.assert_not_called()
        mock_win.profile_service.create_profile.assert_not_called()
        mock_win.script_service.create_script.assert_not_called()

    def test_ensure_initial_seeds_enabled_when_dev_mode(self, monkeypatch):
        monkeypatch.setenv("AOZ_DEV_MODE", "1")
        mock_win = MagicMock()
        mock_win.profile_service.list_profiles.return_value = []
        mock_win.script_service.list_scripts.return_value = []

        from aoz_desktop.ui.main_window import MainWindow
        MainWindow.ensure_initial_seeds(mock_win)

        mock_win.profile_service.create_profile.assert_called_once()
        mock_win.script_service.create_script.assert_called_once()
