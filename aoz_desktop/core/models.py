"""
AOZ Desktop Application Core Models.

Defines Pydantic data models for Profiles, Farm Accounts, Saved Scripts,
and Task Overrides with full serialization/deserialization support.
"""

from __future__ import annotations

import json
import uuid
from enum import Enum
from typing import Any, Dict, List, Literal, Optional, Tuple, Union
from pydantic import BaseModel, Field, field_validator, model_validator


class DeviceType(str, Enum):
    LDPLAYER = "LDPLAYER"
    PHONE = "PHONE"


class DeviceStatus(str, Enum):
    ONLINE = "ONLINE"
    OFFLINE = "OFFLINE"


class ProfileStatus(str, Enum):
    READY = "READY"
    RUNNING = "RUNNING"
    BLOCKED = "BLOCKED"
    IDLE = "IDLE"
    OFFLINE = "OFFLINE"
    WAITING = "WAITING"
    STOPPING = "STOPPING"
    STOP_FAILED = "STOP_FAILED"


class ScheduleMode(str, Enum):
    USER = "USER"
    GATHER = "GATHER"


class SerializableBaseModel(BaseModel):
    """Base model offering ergonomic serialization and deserialization helpers."""

    model_config = {
        "extra": "ignore",
        "populate_by_name": True,
        "use_enum_values": True,
    }

    def to_dict(self) -> Dict[str, Any]:
        """Serialize model instance to standard Python dictionary."""
        return self.model_dump()

    @classmethod
    def from_dict(cls, data: Dict[str, Any]):
        """Deserialize model instance from standard Python dictionary."""
        return cls.model_validate(data)

    def to_json(self, indent: Optional[int] = None) -> str:
        """Serialize model instance to formatted or compact JSON string."""
        return self.model_dump_json(indent=indent)

    @classmethod
    def from_json(cls, json_str: str):
        """Deserialize model instance from JSON string."""
        return cls.model_validate_json(json_str)


class Device(SerializableBaseModel):
    """
    Persistent Device Inventory Entity.
    Represents an independent physical phone or LDPlayer emulator instance.
    Relationship with Profile: 1 Device binds to at most 0..1 Profile (1 : 0..1).
    """

    device_id: str = Field(
        ...,
        description="Canonical unique identifier (Serial for Phone; ldplayer:{name} or serial for LDPlayer)",
    )
    device_type: Literal["LDPLAYER", "PHONE"]
    display_name: str = Field(
        ...,
        description="Human-readable name on UI (e.g. 'Farm_1' or 'Samsung Note 10+')",
    )
    model: Optional[str] = Field(
        default=None,
        description="Hardware model string from getprop ro.product.model",
    )
    serial: Optional[str] = Field(
        default=None,
        description="ADB Serial string",
    )
    resolution: Optional[str] = Field(
        default=None,
        description="Portrait normalized resolution 'WIDTHxHEIGHT' (e.g. '540x960')",
    )
    dpi: Optional[int] = Field(default=None, description="Screen DPI")
    status: Literal["ONLINE", "OFFLINE"] = Field(default="OFFLINE")
    profile_id: Optional[str] = Field(
        default=None,
        description="Bound Profile ID (Nullable; 1:0..1 constraint)",
    )
    last_seen: Optional[str] = Field(
        default=None,
        description="ISO 8601 UTC timestamp of last discovery/heartbeat",
    )
    metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Diagnostic / hardware metadata",
    )

    @field_validator("resolution", mode="before")
    @classmethod
    def normalize_resolution(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        if isinstance(v, (tuple, list)) and len(v) == 2:
            return f"{v[0]}x{v[1]}"
        if isinstance(v, dict) and "width" in v and "height" in v:
            return f"{v['width']}x{v['height']}"
        return str(v).strip()

    @property
    def is_assigned(self) -> bool:
        """True if the device is bound to an active Profile."""
        return self.profile_id is not None

    @property
    def is_online(self) -> bool:
        return self.status == "ONLINE"


class Profile(SerializableBaseModel):
    """Represents an emulator instance or connected physical device profile."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    device_type: Literal["LDPLAYER", "PHONE"]
    device_id: str
    resolution: str
    dpi: int
    enabled: bool = True
    is_connected: bool = False
    status: Literal["READY", "RUNNING", "BLOCKED", "IDLE", "OFFLINE", "WAITING", "STOPPING", "STOP_FAILED"] = "IDLE"
    last_known_account_id: Optional[str] = Field(default=None, description="ID of the last successfully logged in FarmAccount")
    selected_account_id: Optional[str] = Field(default=None, description="Explicitly selected target FarmAccount ID on Dashboard")
    default_script_id: Optional[str] = Field(default=None, description="Default script ID for profile")

    @field_validator("resolution", mode="before")
    @classmethod
    def normalize_resolution(cls, v: Any) -> str:
        """Accepts tuple (w, h), dict {'width': w, 'height': h} or string 'WxH'."""
        if isinstance(v, (tuple, list)) and len(v) == 2:
            return f"{v[0]}x{v[1]}"
        if isinstance(v, dict) and "width" in v and "height" in v:
            return f"{v['width']}x{v['height']}"
        return str(v).strip()


class FarmAccount(SerializableBaseModel):
    """Represents a game account bound to a specific hardware or emulator profile."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    profile_id: str
    account_name: str
    username: str
    encrypted_password: str
    is_active: bool = True
    server: Optional[str] = Field(default=None, description="Game server identifier (e.g. 'S-102')")
    coord_x: Optional[str] = Field(default=None, description="World map coordinate X (e.g. '328')")
    coord_y: Optional[str] = Field(default=None, description="World map coordinate Y (e.g. '741')")
    coords_at: float = Field(default=0.0, description="Unix time the bot last read these coordinates in game; 0 = typed in by the user")
    alliance: Optional[str] = Field(default=None, description="Alliance tag read on the player page, '' = in no alliance, None = not read yet")
    alliance_at: float = Field(default=0.0, description="Unix time of the last reading of alliance")
    alliance_join: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Alliance the user wants this city to join: tag ('' = quick join), state PENDING / REQUESTED / JOINED / NOT_FOUND / FAILED, "
                    "message, at, tries (see ProfileService.request_alliance_join)",
    )
    assigned_script_id: Optional[str] = Field(default=None, description="Optional account-specific script override ID")
    creation_state: Literal["", "PENDING", "OPENING", "CREATED"] = Field(
        default="",
        description="PENDING: not created in game yet; OPENING: registered, tutorial unfinished; CREATED: locked forever",
    )
    city_progress: Optional[Dict[str, Any]] = Field(
        default=None,
        description="development_due: new land or Main Hall level since City Development last finished; hall_building: upgrade still running; "
                    "expansion_done + last_plot / development_done: finished for good (see ProfileService.record_city_progress)",
    )
    city_level: Optional[int] = Field(default=None, description="Main Hall level read in game; None = not read yet")
    city_level_at: float = Field(default=0.0, description="Unix time of the last reading of city_level")
    city_stage: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Which script template this city uses: level (confirmed in two runs, never falls), seen, seen_run, ... (see services/stages.py)",
    )
    troop_check: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Read in the garage: total troops, fleets, capacity of one fleet, at; recheck_at: garage upgrade done (see troop_check)",
    )
    resource_snapshot: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Account/profile-owned resource snapshot: city_resources, field_status, raw_ocr and freshness metadata; unavailable values remain None",
    )


class ScriptTaskItem(SerializableBaseModel):
    """A single executable task entry inside a saved script routine."""

    task_key: str
    enabled: bool = True
    custom_schedule: Optional[Dict[str, Any]] = None
    config: Dict[str, Any] = Field(default_factory=dict)


class SavedScript(SerializableBaseModel):
    """Defines an ordered pipeline of tasks with automated scheduling rules."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    name: str
    schedule_mode: Literal["USER", "GATHER"] = "USER"
    schedule_config: Dict[str, Any] = Field(default_factory=dict)
    auto_schedule_enabled: bool = True
    level_from: int = Field(default=0, ge=0, description="City level from which the script runs; 0 = no limit")
    level_to: int = Field(default=0, ge=0, description="City level up to which the script runs; 0 = no limit")
    monster_first: bool = Field(default=True, description="False: Monster keeps its place in the script; Gather stays last")
    tasks: List[ScriptTaskItem] = Field(default_factory=list)


class TaskConfigOverride(SerializableBaseModel):
    """Overrides execution configuration or enabled state for a specific task in an account."""

    enabled: bool = True
    config: Dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def handle_config_override_alias(cls, data: Any) -> Any:
        """Allow both 'config' and 'config_override' keys seamlessly."""
        if isinstance(data, dict):
            if "config_override" in data and "config" not in data:
                data = dict(data)
                data["config"] = data.pop("config_override")
        return data


class AccountScriptOverride(SerializableBaseModel):
    """Account-specific execution overrides for a given saved script."""

    account_id: str
    script_id: str
    enabled: bool = True
    priority_index: int = 0
    auto_schedule_enabled: Optional[bool] = None
    schedule_mode: Optional[str] = None
    schedule_config: Optional[Dict[str, Any]] = None
    task_overrides: Dict[str, TaskConfigOverride] = Field(default_factory=dict)


class ProfileScriptOverride(SerializableBaseModel):
    """Profile-level execution and schedule overrides for a given saved script."""

    profile_id: str
    script_id: str
    enabled: bool = True
    priority_index: int = 0
    auto_schedule_enabled: Optional[bool] = None
    schedule_mode: Optional[str] = None
    schedule_config: Optional[Dict[str, Any]] = None
    task_overrides: Dict[str, TaskConfigOverride] = Field(default_factory=dict)

    @property
    def is_enabled(self) -> bool:
        return self.enabled

