"""
DeviceDescriptor -- Application Integration Contract DTO.

Authoritative data contract for device discovery results.

This is a pure data container owned by the Application Integration layer.
It defines the interface boundary between:
  - Device discovery (Worker domain: DeviceDiscoveryService, LDPlayerAdapter, PhoneFarmAdapter)
  - Application layer consumers (ProfileService, ProfilesView, DeviceAdapterFactory)

CONTRACT RULES:
  - Workers populate DeviceDescriptor from real discovery data. No mocks, no hardcoded IDs.
  - Application layers consume DeviceDescriptor exclusively through this contract.
  - No adapter internals (subprocess handles, Win32 HWNDs) cross this boundary.
  - ConnectionState must progress deterministically per the defined transitions.
  - resolution uses canonical format "WIDTHxHEIGHT" (e.g. "540x960"), always portrait-normalised.
  - to_profile_args() keys must match ProfileService.create_profile() parameters exactly.

ADR Reference: ADR-0005 (Programmatic Task Contract)
Owner: Application Integration Agent
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, Optional


class DeviceKind(str, Enum):
    """Canonical classification of the physical device type."""
    LDPLAYER = "LDPLAYER"
    PHONE = "PHONE"


class ConnectionState(str, Enum):
    """
    Deterministic connection lifecycle for a discovered device.

    Valid transitions (must not skip states):
        DISCOVERED -> CONNECTING -> CONNECTED -> HEALTH_CHECK -> READY
                                                              -> NEEDS_FIX
                              -> OFFLINE
                              -> UNAUTHORIZED
                              -> ERROR
    """
    DISCOVERED = "DISCOVERED"
    CONNECTING = "CONNECTING"
    CONNECTED = "CONNECTED"
    HEALTH_CHECK = "HEALTH_CHECK"
    READY = "READY"
    NEEDS_FIX = "NEEDS_FIX"
    OFFLINE = "OFFLINE"
    UNAUTHORIZED = "UNAUTHORIZED"
    ERROR = "ERROR"


@dataclass
class DeviceDescriptor:
    """
    Unified device descriptor -- authoritative contract DTO for device discovery results.

    Produced by: DeviceDiscoveryService (Worker domain).
    Consumed by: ProfilesView, ProfileService, DeviceAdapterFactory (application layer).

    All fields sourced from real device enumeration. No hardcoded or fabricated values.
    Import-safe: zero side effects, no external runtime dependencies.
    """

    # Required identity fields
    device_id: str
    device_kind: DeviceKind
    display_name: str

    # ADB identity
    serial: Optional[str] = None
    adb_state: Optional[str] = None  # "device" | "offline" | "unauthorized" | None

    # LDPlayer-specific
    instance_index: Optional[int] = None
    instance_name: Optional[str] = None
    is_running: bool = False

    # Connection lifecycle
    connection_state: ConnectionState = ConnectionState.DISCOVERED

    # Display / hardware
    resolution: Optional[str] = None   # "WIDTHxHEIGHT" e.g. "540x960"
    dpi: Optional[int] = None
    orientation: Optional[str] = None  # "portrait" | "landscape"

    # Game context (health-check phase only -- do NOT populate during discovery)
    game_package_present: Optional[bool] = None
    capabilities: Dict[str, bool] = field(default_factory=dict)

    # Extension metadata (diagnostic use only -- app layers must not depend on these)
    metadata: Dict[str, Any] = field(default_factory=dict)

    @property
    def is_physical_phone(self) -> bool:
        """True when this descriptor represents a real hardware phone."""
        return self.device_kind == DeviceKind.PHONE

    @property
    def is_emulator(self) -> bool:
        """True when this descriptor represents an LDPlayer emulator instance."""
        return self.device_kind == DeviceKind.LDPLAYER

    @property
    def is_adb_connected(self) -> bool:
        """True when ADB reports state='device' (fully authorised)."""
        return self.adb_state == "device"

    @property
    def resolved_resolution(self) -> str:
        """Resolution string or '540x960' default. Always safe to call."""
        return self.resolution or "540x960"

    def to_profile_args(self) -> Dict[str, Any]:
        """
        Convert to keyword arguments for ProfileService.create_profile().

        CONTRACT -- caller must also provide 'name' separately.
        Keys returned here must match ProfileService.create_profile() parameter names exactly.
        If ProfileService.create_profile() signature changes, update this method first.
        """
        return {
            "device_type": self.device_kind.value,      # "LDPLAYER" or "PHONE"
            "device_id": self.device_id,
            "resolution": self.resolved_resolution,     # str -- Profile validator accepts
            "dpi": self.dpi or 240,
        }

    def __repr__(self) -> str:
        return (
            f"DeviceDescriptor({self.device_kind.value} {self.display_name!r} "
            f"serial={self.serial!r} state={self.connection_state.value})"
        )
