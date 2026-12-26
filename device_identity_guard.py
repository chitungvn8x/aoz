"""
Device Identity Guard for AOZ Building Upgrade
Enforces strict profile-to-serial verification and prevents unauthorized ADB device selection or fallback.
"""

import os
import subprocess
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from adb_tools import find_adb


class DeviceIdentityError(Exception):
    """Base error for device identity failures."""
    pass


class DeviceIdentityMismatchError(DeviceIdentityError):
    """Raised when profile does not own serial or connected device does not match requested."""
    pass


class DeviceOfflineError(DeviceIdentityError):
    """Raised when requested device serial is offline or not found in ADB."""
    pass


class AmbiguousDeviceError(DeviceIdentityError):
    """Raised when device selection is ambiguous or unauthorized fallback is detected."""
    pass


# Authoritative Profile-to-Serial Ownership Registry for Phone Farm
# Based on verified device inventory from Phone Farm baseline
FARM_PROFILE_REGISTRY: Dict[str, str] = {
    "Farm_Phone_01": "246928cdd11c7ece",
    "Farm_Phone_02": "24c8d454800d7ece",
    "Farm_Phone_03": "24c1eb9c021c7ece",
    "Farm_Phone_04": "2ab55110a03f7ece",
    "Farm_Phone_05": "2879386b21057ece",
}


@dataclass(frozen=True)
class DeviceBinding:
    profile: str
    serial: str
    port: int
    state: str = "device"


class DeviceIdentityGuard:
    """
    Task-local security guard preventing wrong-device execution.
    Guarantees:
    1. Exact profile-to-serial ownership match against FARM_PROFILE_REGISTRY.
    2. Strict validation that requested serial is connected and in 'device' state.
    3. Zero tolerance for automatic device substitution or fallback.
    4. Immediate failure BEFORE any screenshot, touch, or game interaction.
    """

    def __init__(
        self,
        requested_profile: str,
        requested_serial: str,
        adb_path: Optional[str] = None,
        ports: Optional[List[int]] = None,
        registry: Optional[Dict[str, str]] = None,
    ):
        if not requested_profile or not str(requested_profile).strip():
            raise DeviceIdentityMismatchError("MISSING_PROFILE: requested_profile cannot be empty")
        if not requested_serial or not str(requested_serial).strip():
            raise DeviceIdentityMismatchError("MISSING_SERIAL: requested_serial cannot be empty")

        self.requested_profile = str(requested_profile).strip()
        self.requested_serial = str(requested_serial).strip()
        self.adb_path = os.path.abspath(adb_path or find_adb() or "adb.exe")
        self.ports = ports or [5037, 5038]
        self.registry = registry if registry is not None else FARM_PROFILE_REGISTRY

        # Ownership verification: profile must map to the exact serial
        self._verify_profile_ownership()

    def _verify_profile_ownership(self) -> None:
        """Verifies that requested_profile is registered and matches requested_serial."""
        if self.requested_profile not in self.registry:
            raise DeviceIdentityMismatchError(
                f"UNKNOWN_PROFILE: Profile '{self.requested_profile}' is not in the authorized device registry."
            )
        expected_serial = self.registry[self.requested_profile]
        if expected_serial != self.requested_serial:
            raise DeviceIdentityMismatchError(
                f"DEVICE_IDENTITY_MISMATCH: Profile '{self.requested_profile}' is bound to serial '{expected_serial}', "
                f"but caller requested serial '{self.requested_serial}'. Unauthorized binding rejected."
            )

    def query_connected_devices(
        self,
        cmd_runner: Optional[Callable[[List[str]], subprocess.CompletedProcess]] = None,
    ) -> Dict[str, Dict[str, str]]:
        """
        Scans ADB ports to find all connected devices and their states.
        Returns: {serial: {"port": port, "state": state}}
        """
        runner = cmd_runner or subprocess.run
        connected: Dict[str, Dict[str, str]] = {}

        for port in self.ports:
            cmd = [self.adb_path, "-P", str(port), "devices"]
            try:
                res = runner(cmd, capture_output=True, text=True, timeout=5)
                if res.returncode == 0:
                    for line in res.stdout.splitlines():
                        parts = line.strip().split()
                        if len(parts) >= 2 and not parts[0].startswith("*") and "list" not in parts[0].lower():
                            s, st = parts[0], parts[1]
                            if s not in connected:
                                connected[s] = {"port": port, "state": st}
            except Exception:
                continue

        return connected

    def validate_and_bind(
        self,
        cmd_runner: Optional[Callable[[List[str]], subprocess.CompletedProcess]] = None,
    ) -> DeviceBinding:
        """
        Validates that the requested device is present, online, and uniquely bound.
        Fails closed with DeviceIdentityError if device is offline or wrong device is connected.
        NEVER allows fallback to other connected devices.
        """
        connected = self.query_connected_devices(cmd_runner=cmd_runner)

        # Check if requested serial is present
        if self.requested_serial not in connected:
            other_serials = list(connected.keys())
            raise DeviceOfflineError(
                f"DEVICE_OFFLINE: Requested serial '{self.requested_serial}' ({self.requested_profile}) is not connected. "
                f"Other devices online: {other_serials}. Automatic fallback is FORBIDDEN."
            )

        info = connected[self.requested_serial]
        state = info.get("state", "unknown")
        if state != "device":
            raise DeviceIdentityError(
                f"DEVICE_NOT_READY: Requested device '{self.requested_serial}' is in state '{state}' (expected 'device')."
            )

        return DeviceBinding(
            profile=self.requested_profile,
            serial=self.requested_serial,
            port=info["port"],
            state="device",
        )

    def verify_action_target(self, target_serial: str) -> None:
        """
        Asserts that any outgoing command or action targets ONLY the validated serial.
        """
        if str(target_serial).strip() != self.requested_serial:
            raise DeviceIdentityMismatchError(
                f"ACTION_TARGET_MISMATCH: Forbidden attempt to execute action on serial '{target_serial}', "
                f"guarded session is strictly locked to '{self.requested_serial}' ({self.requested_profile})."
            )
