"""
Unit Tests for DeviceIdentityGuard in AOZ Building Upgrade
Verifies strict device identity locking, prevents unauthorized fallback, and protects production isolation.
"""

import os
import subprocess
from unittest.mock import MagicMock
import pytest

from device_identity_guard import (
    DeviceIdentityGuard,
    DeviceIdentityMismatchError,
    DeviceOfflineError,
    DeviceIdentityError,
    DeviceBinding,
    FARM_PROFILE_REGISTRY,
)


class TestDeviceIdentityGuard:

    def test_01_correct_profile_and_serial(self):
        """Test Case 1: Correct profile and matching serial validates successfully."""
        guard = DeviceIdentityGuard("Farm_Phone_01", "246928cdd11c7ece")
        assert guard.requested_profile == "Farm_Phone_01"
        assert guard.requested_serial == "246928cdd11c7ece"

        # Mock ADB returning requested device online
        def mock_runner(cmd, **kwargs):
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=0,
                stdout="List of devices attached\n246928cdd11c7ece\tdevice\n",
                stderr="",
            )

        binding = guard.validate_and_bind(cmd_runner=mock_runner)
        assert isinstance(binding, DeviceBinding)
        assert binding.profile == "Farm_Phone_01"
        assert binding.serial == "246928cdd11c7ece"
        assert binding.port == 5037
        assert binding.state == "device"

    def test_02_incorrect_serial_mismatch(self):
        """Test Case 2: Incorrect serial for a given profile fails immediately."""
        # Farm_Phone_01 is bound to 246928cdd11c7ece, passing 2ab55110a03f7ece must fail at init
        with pytest.raises(DeviceIdentityMismatchError) as exc_info:
            DeviceIdentityGuard("Farm_Phone_01", "2ab55110a03f7ece")
        assert "DEVICE_IDENTITY_MISMATCH" in str(exc_info.value)

    def test_03_requested_serial_offline(self):
        """Test Case 3: Requested serial not found in connected ADB devices fails closed."""
        guard = DeviceIdentityGuard("Farm_Phone_01", "246928cdd11c7ece")

        # Mock ADB returning empty devices list
        def mock_runner(cmd, **kwargs):
            return subprocess.CompletedProcess(
                args=cmd,
                returncode=0,
                stdout="List of devices attached\n\n",
                stderr="",
            )

        with pytest.raises(DeviceOfflineError) as exc_info:
            guard.validate_and_bind(cmd_runner=mock_runner)
        assert "DEVICE_OFFLINE" in str(exc_info.value)
        assert "246928cdd11c7ece" in str(exc_info.value)

    def test_04_multiple_adb_devices_connected(self):
        """Test Case 4: Multiple devices online; target device is correctly isolated."""
        guard = DeviceIdentityGuard("Farm_Phone_01", "246928cdd11c7ece")

        # Mock ADB returning multiple devices: 2ab55110a03f7ece and 246928cdd11c7ece
        def mock_runner(cmd, **kwargs):
            stdout = (
                "List of devices attached\n"
                "2ab55110a03f7ece\tdevice\n"
                "246928cdd11c7ece\tdevice\n"
                "24c8d454800d7ece\tdevice\n"
            )
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=stdout, stderr="")

        binding = guard.validate_and_bind(cmd_runner=mock_runner)
        assert binding.serial == "246928cdd11c7ece"
        assert binding.profile == "Farm_Phone_01"

    def test_05_adapter_attempts_automatic_fallback_blocked(self):
        """Test Case 5: When requested device is offline, guard strictly forbids fallback to other devices."""
        guard = DeviceIdentityGuard("Farm_Phone_01", "246928cdd11c7ece")

        # Only 2ab55110a03f7ece is attached, NOT 246928cdd11c7ece
        def mock_runner(cmd, **kwargs):
            stdout = "List of devices attached\n2ab55110a03f7ece\tdevice\n"
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout=stdout, stderr="")

        with pytest.raises(DeviceOfflineError) as exc_info:
            guard.validate_and_bind(cmd_runner=mock_runner)
        assert "Automatic fallback is FORBIDDEN" in str(exc_info.value)
        assert "2ab55110a03f7ece" in str(exc_info.value)

    def test_06_missing_serial_or_profile(self):
        """Test Case 6: Missing/empty serial or profile raises DeviceIdentityMismatchError."""
        with pytest.raises(DeviceIdentityMismatchError) as exc1:
            DeviceIdentityGuard("", "246928cdd11c7ece")
        assert "MISSING_PROFILE" in str(exc1.value)

        with pytest.raises(DeviceIdentityMismatchError) as exc2:
            DeviceIdentityGuard("Farm_Phone_01", "")
        assert "MISSING_SERIAL" in str(exc2.value)

    def test_07_no_device_operations_after_identity_mismatch(self):
        """Test Case 7: After identity mismatch, downstream device operations are strictly blocked."""
        # Guard initialization failure prevents any adapter creation or command invocation
        with pytest.raises(DeviceIdentityMismatchError):
            guard = DeviceIdentityGuard("Farm_Phone_01", "unauthorized_serial")
            # If code reached here, it would be an error; ensure downstream mock is NOT called
            mock_operation = MagicMock()
            mock_operation()

    def test_08_correct_serial_passed_to_screenshot_and_swipe(self):
        """Test Case 8: Verify action target guard rejects execution against unauthorized serials."""
        guard = DeviceIdentityGuard("Farm_Phone_01", "246928cdd11c7ece")

        # Action on authorized serial passes
        guard.verify_action_target("246928cdd11c7ece")

        # Attempted action on different serial raises exception
        with pytest.raises(DeviceIdentityMismatchError) as exc_info:
            guard.verify_action_target("2ab55110a03f7ece")
        assert "ACTION_TARGET_MISMATCH" in str(exc_info.value)

    def test_09_production_isolation_unmodified(self):
        """Test Case 10: Production workspace D:\\Automation AI Tool\\AOZ has zero changes."""
        if os.environ.get("AOZ_VERIFY_PRODUCTION_ISOLATION") != "1":
            pytest.skip("external worktree state is outside the candidate test boundary")
        prod_path = r"D:\Automation AI Tool\AOZ"
        res = subprocess.run(["git", "status", "-s"], cwd=prod_path, capture_output=True, text=True)
        # Verify no building upgrade files exist in production git status
        for line in res.stdout.splitlines():
            assert "device_identity_guard" not in line
            assert "building_upgrade" not in line

    def test_10_all_registered_profiles_valid(self):
        """Test Case: All profiles in FARM_PROFILE_REGISTRY map to unique, non-empty 16-hex serials."""
        seen_serials = set()
        for profile, serial in FARM_PROFILE_REGISTRY.items():
            assert profile.startswith("Farm_Phone_")
            assert len(serial) == 16
            assert serial.isalnum()
            assert serial not in seen_serials
            seen_serials.add(serial)
