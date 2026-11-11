"""
AOZ Desktop Core Module.

Contains application entities, task registry reflection, and encrypted local storage.
"""

from .models import (
    DeviceType,
    ProfileStatus,
    ScheduleMode,
    SerializableBaseModel,
    Profile,
    FarmAccount,
    ScriptTaskItem,
    SavedScript,
    TaskConfigOverride,
    AccountScriptOverride,
)

from .task_registry import (
    TaskMetadata,
    TASK_METADATA_CATALOG,
    get_available_tasks,
    get_task_config_schema,
    get_task_ui_schema,
    has_user_parameters,
    get_default_config,
    register_task,
    TaskRegistry,
)

from .storage import (
    EncryptedLocalStorage,
    derive_encryption_key,
    get_hardware_machine_id,
)

__all__ = [
    "DeviceType",
    "ProfileStatus",
    "ScheduleMode",
    "SerializableBaseModel",
    "Profile",
    "FarmAccount",
    "ScriptTaskItem",
    "SavedScript",
    "TaskConfigOverride",
    "AccountScriptOverride",
    "TaskMetadata",
    "TASK_METADATA_CATALOG",
    "get_available_tasks",
    "get_task_config_schema",
    "get_task_ui_schema",
    "has_user_parameters",
    "get_default_config",
    "register_task",
    "TaskRegistry",
    "EncryptedLocalStorage",
    "derive_encryption_key",
    "get_hardware_machine_id",
]
