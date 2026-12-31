"""
Script Service: Manages Saved Scripts, Tasks Pipeline, Ordering, and Account Overrides.
Acts as intermediary between Desktop UI and EncryptedLocalStorage.
"""

import copy
import threading
from contextlib import contextmanager
from typing import List, Optional, Dict, Any, Tuple
from aoz_desktop.core.models import (
    SavedScript,
    ScriptTaskItem,
    AccountScriptOverride,
    ProfileScriptOverride,
    TaskConfigOverride,
)
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.services.default_scripts import DEFAULT_SCRIPT_IDS


MONSTER_TASK = "monster_task"
GATHER_TASK = "gather_task"


def has_monster_and_gather(tasks: Optional[List[Any]], normalize=lambda key: key) -> bool:
    """True when a script attacks monsters and gathers."""
    keys = {normalize(getattr(t, "task_key", None)) for t in tasks or []}
    return MONSTER_TASK in keys and GATHER_TASK in keys


def pin_monster_and_gather(tasks: Optional[List[Any]], normalize=lambda key: key, monster_first: bool = True) -> List[Any]:
    """Monster first and Gather last when a script has both; else unchanged.

    monster_first False: Monster keeps its place (a young city builds first), only Gather goes last.

    The other tasks keep their order: they run while monster fleets are out,
    and gather marches must not take the slots before that is over.
    """
    tasks = list(tasks or [])
    if not has_monster_and_gather(tasks, normalize):
        return tasks
    rank = {MONSTER_TASK: 0 if monster_first else 1, GATHER_TASK: 2}
    return sorted(tasks, key=lambda t: rank.get(normalize(t.task_key), 1))


def normalize_schedule(
    schedule_mode: Optional[str] = None,
    schedule_config: Optional[Dict[str, Any]] = None,
) -> Tuple[str, Dict[str, Any]]:
    """
    Normalize schedule into canonical model mode and preserve UI sub-mode.

    Rules:
    - Canonical modes in models: 'USER' (covers Interval & Cron) and 'GATHER'.
    - Preserve specific UI sub-mode ('INTERVAL' vs 'CRON') inside schedule_config['ui_mode'].
    """
    cfg = dict(schedule_config) if schedule_config is not None else {}
    raw_mode = (schedule_mode or cfg.get("mode") or "USER").upper()

    if raw_mode in ("INTERVAL", "CRON"):
        canonical_mode = "USER"
        ui_mode = raw_mode
    elif raw_mode in ("GATHER", "AUTO", "AUTO_SCHEDULE"):
        canonical_mode = "GATHER"
        ui_mode = "GATHER"
    elif raw_mode == "USER":
        canonical_mode = "USER"
        existing_ui = cfg.get("ui_mode") or cfg.get("mode")
        if existing_ui and str(existing_ui).upper() in ("INTERVAL", "CRON"):
            ui_mode = str(existing_ui).upper()
        elif "cron_times" in cfg and cfg.get("cron_times"):
            ui_mode = "CRON"
        else:
            ui_mode = "INTERVAL"
    else:
        canonical_mode = "USER"
        ui_mode = "INTERVAL"

    cfg["ui_mode"] = ui_mode
    return canonical_mode, cfg


class ScriptService:
    """Service layer for Saved Scripts, Task Reordering, and Account Overrides."""

    _seen = threading.local()       # task states of the reading_once block of this thread

    def __init__(self, storage: EncryptedLocalStorage, registry: Optional[TaskRegistry] = None):
        self.storage = storage
        self.registry = registry or TaskRegistry()

    def list_scripts(self) -> List[SavedScript]:
        """Return all saved scripts."""
        return [self._pinned(s) for s in self.storage.list_scripts()]

    def _pinned(self, script: Optional[SavedScript]) -> Optional[SavedScript]:
        """Script in the order of pin_monster_and_gather (scripts saved earlier too)."""
        if script is not None and isinstance(getattr(script, "tasks", None), list):
            ordered = pin_monster_and_gather(script.tasks, self.registry.normalize_key,
                                             getattr(script, "monster_first", True) is not False)
            if [id(t) for t in ordered] != [id(t) for t in script.tasks]:
                script.tasks = ordered
        return script

    def _save(self, script: SavedScript) -> SavedScript:
        return self.storage.save_script(self._pinned(script))

    def get_script(self, script_id: str) -> Optional[SavedScript]:
        """Get script by ID."""
        return self._pinned(self.storage.get_script(script_id))

    def has_runnable_tasks(self, account_id: str, script_id: str, profile_id: Optional[str] = None) -> bool:
        """
        Rule 4: Returns True if the script has at least one effective enabled task for this account.
        If all tasks are disabled or script has no tasks, returns False.
        """
        if not account_id or not script_id:
            return True
        script = self.get_script(script_id)
        if not script or not script.tasks:
            return False
        tasks_map = self.get_effective_script_overrides(profile_id, account_id, script_id)
        if not tasks_map:
            return any(getattr(t, "enabled", True) for t in script.tasks)
        return any(t_state.get("enabled", True) for t_state in tasks_map.values())

    def is_gather_task(self, task_key: Optional[str]) -> bool:
        """
        Check whether task_key maps to an authoritative task in TaskRegistry with is_gather_march=True.
        Strictly avoids naive substring matching.
        """
        if not task_key or not isinstance(task_key, str):
            return False
        if not self.registry:
            return False
        meta = self.registry.get_task_metadata(task_key)
        return bool(meta and getattr(meta, "is_gather_march", False) is True)

    def has_gather_task(self, tasks: Optional[List[Any]]) -> bool:
        """
        Authoring eligibility: True if the task list contains at least one authoritative GatherTask.
        Does not check account-level enablement (that is effective runtime eligibility).
        """
        if not tasks or not isinstance(tasks, list):
            return False
        for t in tasks:
            t_key = getattr(t, "task_key", None) if not isinstance(t, dict) else t.get("task_key")
            if self.is_gather_task(t_key):
                return True
        return False

    def is_auto_schedule_task(self, task_key: Optional[str]) -> bool:
        """Return whether a task can provide a dynamic full-script rerun ETA."""
        if self.is_gather_task(task_key):
            return True
        if task_key in ("building_upgrade_task", "building_upgrade"):
            return True
        if not task_key or not self.registry:
            return False
        meta = self.registry.get_task_metadata(task_key)
        return bool(
            meta
            and (
                getattr(meta, "is_auto_schedule_task", False) is True
                or getattr(meta, "provides_dynamic_eta", False) is True
            )
        )

    def has_auto_schedule_task(self, tasks: Optional[List[Any]]) -> bool:
        """Authoring eligibility for unified Gather/Building Auto Schedule."""
        if not tasks or not isinstance(tasks, list):
            return False
        return any(
            self.is_auto_schedule_task(
                getattr(task, "task_key", None)
                if not isinstance(task, dict)
                else task.get("task_key") or task.get("key") or task.get("id")
            )
            for task in tasks
        )

    def has_auto_schedule_task_enabled(
        self, account_id: str, script_id: str, profile_id: Optional[str] = None
    ) -> bool:
        """Return whether this account has an enabled dynamic ETA provider."""
        if not account_id or not script_id:
            return True
        script = self.get_script(script_id)
        if not script or not script.tasks:
            return False
        tasks_map = self.get_effective_script_overrides(profile_id, account_id, script_id)
        for task in script.tasks:
            task_key = getattr(task, "task_key", "") or ""
            if not self.is_auto_schedule_task(task_key):
                continue
            task_state = tasks_map.get(task_key) if tasks_map else None
            if task_state is not None:
                if task_state.get("enabled", True):
                    return True
            elif getattr(task, "enabled", True):
                return True
        return False

    def has_gather_task_enabled(self, account_id: str, script_id: str, profile_id: Optional[str] = None) -> bool:
        """
        Rule 5: Returns True if the script has an enabled Gather task for this account.
        """
        if not account_id or not script_id:
            return True
        script = self.get_script(script_id)
        if not script or not script.tasks:
            return False
        tasks_map = self.get_effective_script_overrides(profile_id, account_id, script_id)
        for t in script.tasks:
            t_key = getattr(t, "task_key", "") or ""
            if self.is_gather_task(t_key):
                t_state = tasks_map.get(t.task_key) if tasks_map else None
                if t_state is not None:
                    if t_state.get("enabled", True):
                        return True
                elif getattr(t, "enabled", True):
                    return True
        return False

    def is_script_assigned_enabled(self, profile_id: str, account_id: str, script_id: str) -> bool:
        """Fail closed on stale assignments, foreign account identities, parent-off, or empty tasks."""
        account = self.storage.get_account(account_id)
        if not account or not account.is_active or account.profile_id != profile_id or not self.get_script(script_id):
            return False

        assignment = self.get_profile_override(profile_id, script_id)
        prof_overrides = self.storage.list_profile_overrides(profile_id=profile_id) if hasattr(self.storage, "list_profile_overrides") else []
        if prof_overrides and assignment is None:
            return False
        # Rule 3 (Parent/Child): Parent Assignment OFF -> Child Assignment effective OFF
        if assignment is not None and assignment.enabled is False:
            return False

        override = self.get_account_override(account_id, script_id)
        # A profile without assignments runs every saved script; the shipped
        # starter scripts are the exception and wait for an explicit assignment.
        if script_id in DEFAULT_SCRIPT_IDS and assignment is None and override is None:
            assigned_ids = str(getattr(account, "assigned_script_id", None) or "").split(",")
            if script_id not in {s.strip() for s in assigned_ids}:
                return False

        if override is not None and getattr(override, "enabled", None) is not None:
            if not override.enabled:
                return False
        elif assignment is not None:
            if not assignment.enabled:
                return False

        # Rule 4: If all tasks are disabled for this account, script has no runnable tasks
        if not self.has_runnable_tasks(account_id, script_id, profile_id):
            return False

        return True

    def create_script(
        self,
        name: str,
        schedule_mode: str = "USER",
        schedule_config: Optional[Dict[str, Any]] = None,
        tasks: Optional[List[ScriptTaskItem]] = None,
        script_id: Optional[str] = None,
        level_from: int = 0,
        level_to: int = 0,
        monster_first: bool = True,
    ) -> SavedScript:
        """Create and persist a new automation script with authoring eligibility enforcement."""
        norm_mode, norm_cfg = normalize_schedule(
            schedule_mode=schedule_mode,
            schedule_config=schedule_config or {"repeat_hours": 6}
        )
        task_list = tasks or []
        if norm_mode == "GATHER" and not self.has_auto_schedule_task(task_list):
            raise ValueError("Chế độ Theo đoàn quân yêu cầu kịch bản phải có ít nhất một tác vụ Thu gom tài nguyên.")

        script = SavedScript(
            id=script_id or f"script_{name.lower().replace(' ', '_')}",
            name=name,
            schedule_mode=norm_mode,
            schedule_config=norm_cfg,
            tasks=task_list,
            level_from=level_from,
            level_to=level_to,
            monster_first=monster_first,
        )
        self._check_levels(script)
        return self._save(script)

    @staticmethod
    def _check_levels(script: SavedScript) -> None:
        low, high = getattr(script, "level_from", 0), getattr(script, "level_to", 0)
        if isinstance(low, int) and isinstance(high, int) and 0 < high < low:
            raise ValueError(f"Khoảng cấp của kịch bản không đúng: từ cấp {low} đến cấp {high}.")

    def update_script(self, script: SavedScript) -> SavedScript:
        """Save modifications to an existing script with authoring eligibility enforcement."""
        mode, _ = normalize_schedule(
            getattr(script, "schedule_mode", None), getattr(script, "schedule_config", None)
        )
        if mode == "GATHER":
            if not self.has_auto_schedule_task(getattr(script, "tasks", [])):
                raise ValueError("Chế độ Theo đoàn quân yêu cầu kịch bản phải có ít nhất một tác vụ Thu gom tài nguyên.")
        self._check_levels(script)
        return self._save(script)

    def delete_script(self, script_id: str) -> bool:
        """Delete script and cascade its account overrides."""
        return self.storage.delete_script(script_id)

    def duplicate_script(self, script_id: str, new_name: Optional[str] = None) -> Optional[SavedScript]:
        """Create a duplicate clone of an existing script."""
        src = self.get_script(script_id)
        if not src:
            return None
        
        target_name = new_name or f"{src.name} Copy"
        new_id = f"script_{target_name.lower().replace(' ', '_')}_{src.tasks.__len__()}"
        
        cloned_tasks = [
            ScriptTaskItem(
                task_key=t.task_key,
                enabled=t.enabled,
                custom_schedule=dict(t.custom_schedule) if t.custom_schedule else None,
                config=dict(t.config)
            )
            for t in src.tasks
        ]
        
        new_script = SavedScript(
            id=new_id,
            name=target_name,
            schedule_mode=src.schedule_mode,
            schedule_config=dict(src.schedule_config),
            level_from=src.level_from,
            level_to=src.level_to,
            monster_first=src.monster_first,
            tasks=cloned_tasks
        )
        return self._save(new_script)

    def append_task_to_script(
        self,
        script_id: str,
        task_key: str,
        custom_config: Optional[Dict[str, Any]] = None
    ) -> Optional[SavedScript]:
        """Append a task to the script pipeline with default or custom config."""
        script = self.get_script(script_id)
        if not script:
            return None
        
        # Verify task is available in TaskRegistry
        meta = self.registry.get_task_metadata(task_key)
        if not meta or not meta.is_available:
            raise ValueError(f"Task '{task_key}' is not available or coming soon.")
        
        default_cfg = self.registry.get_default_config(task_key)
        if custom_config:
            default_cfg.update(custom_config)
        
        script.tasks.append(
            ScriptTaskItem(
                task_key=task_key,
                enabled=True,
                config=default_cfg
            )
        )
        return self._save(script)

    def remove_task_from_script(self, script_id: str, task_index: int) -> Optional[SavedScript]:
        """Remove task at specific index with automatic Gather schedule demotion."""
        script = self.get_script(script_id)
        if not script or task_index < 0 or task_index >= len(script.tasks):
            return None
        
        script.tasks.pop(task_index)

        # Option A: When last GatherTask is removed from a GATHER script, auto-demote to INTERVAL 60±5m
        if (getattr(script, "schedule_mode", "") or "").upper() in {"GATHER", "AUTO", "AUTO_SCHEDULE"} and not self.has_auto_schedule_task(script.tasks):
            norm_mode, norm_cfg = normalize_schedule(
                schedule_mode="INTERVAL",
                schedule_config={"mode": "INTERVAL", "interval": 60, "jitter": 5, "interval_minutes": 60, "jitter_minutes": 5}
            )
            script.schedule_mode = norm_mode
            script.schedule_config = norm_cfg

        return self._save(script)

    def reorder_tasks(self, script_id: str, new_task_keys: List[str]) -> Optional[SavedScript]:
        """
        Reorder tasks in script to match the provided ordered task_keys.
        Maintains task configuration while reordering.
        """
        script = self.get_script(script_id)
        if not script:
            return None
        
        # Map current tasks by key (handle duplicates by list queue)
        task_pool: Dict[str, List[ScriptTaskItem]] = {}
        for t in script.tasks:
            task_pool.setdefault(t.task_key, []).append(t)
        
        reordered: List[ScriptTaskItem] = []
        for key in new_task_keys:
            if key in task_pool and task_pool[key]:
                reordered.append(task_pool[key].pop(0))
            else:
                # New task added via reordering list
                default_cfg = self.registry.get_default_config(key)
                reordered.append(ScriptTaskItem(task_key=key, enabled=True, config=default_cfg))
        
        script.tasks = reordered
        return self._save(script)

    # --- Account Override Management ---

    def get_account_override(self, account_id: str, script_id: str) -> Optional[AccountScriptOverride]:
        """Retrieve override for an account on a specific script."""
        return self.storage.get_override(account_id, script_id)

    def set_account_script_toggle(
        self,
        account_id: str,
        script_id: str,
        enabled: bool,
        priority_index: Optional[int] = None
    ) -> AccountScriptOverride:
        """Enable or disable a script specifically for an account."""
        override = self.storage.get_override(account_id, script_id)
        if not override:
            override = AccountScriptOverride(
                account_id=account_id,
                script_id=script_id,
                enabled=enabled,
                priority_index=priority_index if priority_index is not None else 0,
                task_overrides={}
            )
        else:
            override.enabled = enabled
            if priority_index is not None:
                override.priority_index = priority_index
        return self.storage.save_override(override)

    def set_account_task_override(
        self,
        account_id: str,
        script_id: str,
        task_key: str,
        enabled: Optional[bool] = None,
        config_override: Optional[Dict[str, Any]] = None
    ) -> AccountScriptOverride:
        """
        Set custom override for a specific task under an account's assigned script.
        """
        override = self.storage.get_override(account_id, script_id)
        if not override:
            override = AccountScriptOverride(
                account_id=account_id,
                script_id=script_id,
                enabled=True,
                priority_index=0,
                task_overrides={}
            )
        
        current_t_override = override.task_overrides.get(task_key)
        new_enabled = enabled if enabled is not None else (current_t_override.enabled if current_t_override else True)
        
        # Merge per-parameter with existing override config without wiping unedited overrides
        current_cfg = (
            copy.deepcopy(current_t_override.config)
            if (current_t_override and current_t_override.config)
            else {}
        )
        if config_override is not None:
            for k, v in config_override.items():
                if v is None:
                    current_cfg.pop(k, None)
                else:
                    current_cfg[k] = v
        new_config = current_cfg
        
        override.task_overrides[task_key] = TaskConfigOverride(
            enabled=new_enabled,
            config=new_config
        )
        return self.storage.save_override(override)

    def reset_account_task_override(
        self,
        account_id: str,
        script_id: str,
        task_key: str
    ) -> Optional[AccountScriptOverride]:
        """
        Remove account override for a task so it reverts to Live Inheritance from Script default.
        """
        override = self.storage.get_override(account_id, script_id)
        if override and task_key in override.task_overrides:
            del override.task_overrides[task_key]
            return self.storage.save_override(override)
        return override

    def normalize_profile_id(self, profile_id: Optional[str]) -> Optional[str]:
        """
        Maps a profile identifier, profile name, or device ID/name (e.g. 'Farm_1', 'Profile 01', 'emulator-5554')
        to canonical profile.id ('profile_farm_1') using storage profiles and devices.
        Returns the canonical profile id if resolved, or the original profile_id if not found.
        """
        if not profile_id or not isinstance(profile_id, str):
            return profile_id

        pid_clean = profile_id.strip()
        if not pid_clean:
            return profile_id

        # 1. Direct lookup by profile.id
        if hasattr(self.storage, "get_profile"):
            try:
                p = self.storage.get_profile(pid_clean)
                if p:
                    return p.id
            except Exception:
                pass

        pid_lower = pid_clean.lower()

        # 2. Match against storage profiles (by id, name, device_id, or synthetic prefix)
        if hasattr(self.storage, "list_profiles"):
            try:
                for prof in self.storage.list_profiles():
                    if prof.id.lower() == pid_lower:
                        return prof.id
                    if getattr(prof, "name", None) and prof.name.strip().lower() == pid_lower:
                        return prof.id
                    if getattr(prof, "device_id", None) and prof.device_id.strip().lower() == pid_lower:
                        return prof.id
                    if prof.id.lower() == f"profile_{pid_lower}":
                        return prof.id
            except Exception:
                pass

        # 3. Match against storage devices (by display_name or device_id)
        if hasattr(self.storage, "list_devices"):
            try:
                for dev in self.storage.list_devices():
                    dev_disp = getattr(dev, "display_name", None)
                    dev_id = getattr(dev, "device_id", None)
                    dev_prof = getattr(dev, "profile_id", None)
                    if dev_disp and dev_disp.strip().lower() == pid_lower and dev_prof:
                        return dev_prof
                    if dev_id and dev_id.strip().lower() == pid_lower and dev_prof:
                        return dev_prof
            except Exception:
                pass

        return pid_clean

    @contextmanager
    def reading_once(self):
        """Inside this block, on this thread, each task state is worked out only once. For reading only."""
        outer = getattr(self._seen, "states", None)
        self._seen.states = {} if outer is None else outer
        try:
            yield
        finally:
            self._seen.states = outer

    def resolve_effective_task_state(
        self,
        account_id: Optional[str],
        script_id: str,
        task_key: str,
        profile_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Config and enabled state of a task for one account, see _work_out_task_state."""
        states = getattr(self._seen, "states", None)
        if states is None:
            return self._work_out_task_state(account_id, script_id, task_key, profile_id)
        key = (account_id, script_id, task_key, profile_id)
        if key not in states:
            states[key] = self._work_out_task_state(account_id, script_id, task_key, profile_id)
        return states[key]

    def _work_out_task_state(
        self,
        account_id: Optional[str],
        script_id: str,
        task_key: str,
        profile_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Canonical 4-Tier Task Parameter & Enabled State Resolution:
          Tier 1 (Highest): Account Explicit Override (AccountScriptOverride.task_overrides[task_key])
          Tier 2:           Profile Explicit Override (ProfileScriptOverride.task_overrides[task_key])
          Tier 3:           Script Global Configuration (SavedScript.tasks[i].config)
          Tier 4 (Lowest):  Validated Task Default (TaskRegistry.get_default_config(task_key))
        """
        # Resolve profile_id from account if not explicitly provided, and enforce strict profile isolation
        normalized_profile_id = self.normalize_profile_id(profile_id) if profile_id else None
        if account_id and hasattr(self.storage, "get_account"):
            acc_obj = self.storage.get_account(account_id)
            if acc_obj and getattr(acc_obj, "profile_id", None):
                acc_profile_id = self.normalize_profile_id(acc_obj.profile_id) or acc_obj.profile_id
                if not normalized_profile_id:
                    normalized_profile_id = acc_profile_id
                    profile_id = acc_profile_id
                elif normalized_profile_id == acc_profile_id:
                    profile_id = normalized_profile_id
                else:
                    # Target profile differs from account profile: check if target profile exists in storage
                    target_profile = self.storage.get_profile(normalized_profile_id) if hasattr(self.storage, "get_profile") else None
                    if target_profile:
                        # Truly another existing profile; enforce strict cross-profile isolation
                        account_id = None
                        profile_id = normalized_profile_id
                    else:
                        # Target profile does not exist (resolution failed); DO NOT fallback to Script Global
                        # Keep account_id and use account_profile_id
                        profile_id = acc_profile_id
        elif normalized_profile_id:
            profile_id = normalized_profile_id

        # Tier 4: Validated Task Default
        default_cfg: Dict[str, Any] = copy.deepcopy(dict(self.registry.get_default_config(task_key) or {}))

        # Tier 3: Script Global Configuration
        script = self.get_script(script_id)
        script_task: Optional[ScriptTaskItem] = None
        if script and script.tasks:
            for t in script.tasks:
                if t.task_key == task_key:
                    script_task = t
                    break

        script_cfg: Dict[str, Any] = copy.deepcopy(dict(script_task.config)) if (script_task and script_task.config) else {}
        script_enabled: bool = script_task.enabled if script_task is not None else True

        global_cfg: Dict[str, Any] = copy.deepcopy(default_cfg)
        if script_cfg:
            global_cfg.update({k: v for k, v in script_cfg.items() if v is not None})

        # Tier 2: Profile Explicit Override
        prof_ovr = self.storage.get_profile_override(profile_id, script_id) if profile_id else None
        prof_t_ovr = (
            prof_ovr.task_overrides.get(task_key)
            if (prof_ovr and getattr(prof_ovr, "task_overrides", None))
            else None
        )
        prof_cfg: Dict[str, Any] = copy.deepcopy(dict(prof_t_ovr.config)) if (prof_t_ovr and prof_t_ovr.config) else {}

        # Inherited config for an account is Tier 4 + Tier 3 + Tier 2
        inherited_cfg: Dict[str, Any] = copy.deepcopy(global_cfg)
        if prof_cfg:
            inherited_cfg.update({k: v for k, v in prof_cfg.items() if v is not None})

        # Tier 1: Account Explicit Override (strictly bounded to this account_id)
        acc_ovr = self.storage.get_override(account_id, script_id) if account_id else None
        acc_t_ovr = (
            acc_ovr.task_overrides.get(task_key)
            if (acc_ovr and getattr(acc_ovr, "task_overrides", None))
            else None
        )
        acc_cfg: Dict[str, Any] = copy.deepcopy(dict(acc_t_ovr.config)) if (acc_t_ovr and acc_t_ovr.config) else {}
        acc_enabled: Optional[bool] = acc_t_ovr.enabled if (acc_t_ovr is not None and getattr(acc_t_ovr, "enabled", None) is not None) else None

        effective_cfg: Dict[str, Any] = copy.deepcopy(inherited_cfg)
        if acc_cfg:
            effective_cfg.update({k: v for k, v in acc_cfg.items() if v is not None})

        # Effective enabled state: Account Explicit > Profile Explicit > Script Global
        if acc_enabled is not None:
            effective_enabled = bool(acc_enabled)
        elif prof_t_ovr is not None and getattr(prof_t_ovr, "enabled", None) is not None:
            effective_enabled = bool(prof_t_ovr.enabled)
        else:
            effective_enabled = bool(script_enabled)

        has_account_cfg = bool(acc_cfg)
        has_profile_cfg = bool(prof_cfg)

        if has_account_cfg:
            source = "ACCOUNT"
            badge_source = "Tùy chỉnh"
        elif has_profile_cfg:
            source = "PROFILE"
            badge_source = "Kế thừa Profile"
        elif bool(script_cfg):
            source = "SCRIPT"
            badge_source = "Kế thừa Kịch bản"
        else:
            source = "DEFAULT"
            badge_source = "Kế thừa Kịch bản"

        return {
            "task_key": task_key,
            "enabled": effective_enabled,
            "is_overridden": (acc_t_ovr is not None),
            "has_config_override": has_account_cfg,
            "has_profile_config_override": has_profile_cfg,
            "config": copy.deepcopy(effective_cfg),
            "base_config": copy.deepcopy(inherited_cfg),
            "inherited_config": copy.deepcopy(inherited_cfg),
            "global_config": copy.deepcopy(global_cfg),
            "profile_override_config": copy.deepcopy(prof_cfg),
            "override_config": copy.deepcopy(acc_cfg),
            "source": source,
            "badge_source": badge_source,
        }

    def get_effective_task_config(
        self,
        account_id: str,
        script_id: str,
        task_key: str,
        profile_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Live Inheritance resolution across all 4 tiers:
        Account Explicit Override > Profile Explicit Override > Script Global Configuration > Validated Task Default.
        """
        state = self.resolve_effective_task_state(
            account_id=account_id,
            script_id=script_id,
            task_key=task_key,
            profile_id=profile_id,
        )
        return copy.deepcopy(state["config"])

    def get_effective_script_overrides(
        self,
        profile_id: Optional[str],
        account_id: Optional[str],
        script_id: str
    ) -> Dict[str, Any]:
        """
        Resolve effective overrides for all tasks in a script while preserving account overrides
        when profile_id is passed as profile name or device name.
        """
        script = self.get_script(script_id)
        if not script or not script.tasks:
            return {}
        result: Dict[str, Any] = {}
        for t in script.tasks:
            result[t.task_key] = self.resolve_effective_task_state(
                account_id=account_id,
                script_id=script_id,
                task_key=t.task_key,
                profile_id=profile_id,
            )
        return result

    def set_account_schedule_override(
        self,
        account_id: str,
        script_id: str,
        schedule_mode: str,
        schedule_config: Optional[Dict[str, Any]] = None
    ) -> AccountScriptOverride:
        """Set custom schedule override for an account on a specific script."""
        norm_mode, norm_cfg = normalize_schedule(schedule_mode, schedule_config)
        override = self.storage.get_override(account_id, script_id)
        if not override:
            override = AccountScriptOverride(
                account_id=account_id,
                script_id=script_id,
                enabled=True,
                priority_index=0,
                schedule_mode=norm_mode,
                schedule_config=norm_cfg,
                task_overrides={}
            )
        else:
            override.schedule_mode = norm_mode
            override.schedule_config = norm_cfg
        return self.storage.save_override(override)

    def reset_account_schedule_override(
        self,
        account_id: str,
        script_id: str
    ) -> Optional[AccountScriptOverride]:
        """Reset account-specific schedule override so it reverts to Profile/Script inheritance."""
        override = self.storage.get_override(account_id, script_id)
        if override:
            override.schedule_mode = None
            override.schedule_config = None
            return self.storage.save_override(override)
        return override

    def set_account_auto_schedule_toggle(
        self,
        account_id: str,
        script_id: str,
        auto_schedule_enabled: bool
    ) -> AccountScriptOverride:
        """Toggle automatic schedule trigger for an account without touching schedule config."""
        override = self.storage.get_override(account_id, script_id)
        if not override:
            override = AccountScriptOverride(
                account_id=account_id,
                script_id=script_id,
                enabled=True,
                priority_index=0,
                auto_schedule_enabled=auto_schedule_enabled,
                task_overrides={}
            )
        else:
            override.auto_schedule_enabled = auto_schedule_enabled
        return self.storage.save_override(override)

    # --- Profile Override Management ---

    def get_profile_override(self, profile_id: str, script_id: str) -> Optional[ProfileScriptOverride]:
        """Retrieve override for a profile on a specific script."""
        return self.storage.get_profile_override(profile_id, script_id)

    def set_profile_script_toggle(
        self,
        profile_id: str,
        script_id: str,
        enabled: bool,
        priority_index: Optional[int] = None
    ) -> ProfileScriptOverride:
        """Enable or disable a script specifically for a profile."""
        override = self.storage.get_profile_override(profile_id, script_id)
        if not override:
            override = ProfileScriptOverride(
                profile_id=profile_id,
                script_id=script_id,
                enabled=enabled,
                priority_index=priority_index if priority_index is not None else 0,
                task_overrides={}
            )
        else:
            override.enabled = enabled
            if priority_index is not None:
                override.priority_index = priority_index
        return self.storage.save_profile_override(override)

    def set_profile_auto_schedule_toggle(
        self,
        profile_id: str,
        script_id: str,
        auto_schedule_enabled: bool,
    ) -> ProfileScriptOverride:
        """Toggle automatic schedule trigger for a profile without touching schedule config."""
        override = self.storage.get_profile_override(profile_id, script_id)
        if not override:
            override = ProfileScriptOverride(
                profile_id=profile_id,
                script_id=script_id,
                enabled=True,
                priority_index=0,
                auto_schedule_enabled=auto_schedule_enabled,
                task_overrides={}
            )
        else:
            override.auto_schedule_enabled = auto_schedule_enabled
        return self.storage.save_profile_override(override)

    # The two switches the user presses: a script and its schedule go on and off together.

    def switch_profile_script(self, profile_id: str, script_id: str, enabled: bool) -> ProfileScriptOverride:
        """For the whole phone. Accounts with a switch of their own keep it."""
        self.set_profile_script_toggle(profile_id, script_id, enabled)
        return self.set_profile_auto_schedule_toggle(profile_id, script_id, enabled)

    def switch_account_script(self, account_id: str, script_id: str, enabled: bool) -> AccountScriptOverride:
        """For one account, in one step: a phone switch that is still off is opened, too, and nothing starts
        on the other accounts because of that."""
        account = self.storage.get_account(account_id)
        phone = self.storage.get_profile_override(account.profile_id, script_id) if account else None
        order = phone.priority_index if phone else None
        if enabled and phone and (phone.enabled is False or phone.auto_schedule_enabled is False):
            for other in self.storage.list_accounts(account.profile_id):
                if other.id == account_id:
                    continue
                own = self.storage.get_override(other.id, script_id)
                if phone.enabled is False:
                    if own is None or own.enabled is not False:
                        self._switch_account(other.id, script_id, False, order)
                elif own is None or (own.enabled is not False and own.auto_schedule_enabled is not False):
                    self._switch_account(other.id, script_id, True, order, schedule=False)
            self.switch_profile_script(account.profile_id, script_id, True)
        return self._switch_account(account_id, script_id, enabled, order)

    def _switch_account(self, account_id: str, script_id: str, enabled: bool, order: Optional[int],
                        schedule: Optional[bool] = None) -> AccountScriptOverride:
        known = self.storage.get_override(account_id, script_id)
        self.set_account_script_toggle(account_id, script_id, enabled, priority_index=None if known else order)
        return self.set_account_auto_schedule_toggle(account_id, script_id, enabled if schedule is None else schedule)

    def set_profile_schedule_override(
        self,
        profile_id: str,
        script_id: str,
        schedule_mode: str,
        schedule_config: Optional[Dict[str, Any]] = None
    ) -> ProfileScriptOverride:
        """Set custom schedule override for a profile on a specific script."""
        norm_mode, norm_cfg = normalize_schedule(schedule_mode, schedule_config)
        override = self.storage.get_profile_override(profile_id, script_id)
        if not override:
            override = ProfileScriptOverride(
                profile_id=profile_id,
                script_id=script_id,
                enabled=True,
                priority_index=0,
                schedule_mode=norm_mode,
                schedule_config=norm_cfg,
                task_overrides={}
            )
        else:
            override.schedule_mode = norm_mode
            override.schedule_config = norm_cfg
        return self.storage.save_profile_override(override)

    def reset_profile_schedule_override(
        self,
        profile_id: str,
        script_id: str
    ) -> Optional[ProfileScriptOverride]:
        """Reset profile schedule override so it falls back to script default."""
        override = self.storage.get_profile_override(profile_id, script_id)
        if not override:
            return None
        override.schedule_mode = None
        override.schedule_config = None
        return self.storage.save_profile_override(override)

    def set_profile_task_override(
        self,
        profile_id: str,
        script_id: str,
        task_key: str,
        enabled: Optional[bool] = None,
        config_override: Optional[Dict[str, Any]] = None,
    ) -> ProfileScriptOverride:
        """
        Set custom override for a specific task under a profile's assigned script.
        """
        override = self.storage.get_profile_override(profile_id, script_id)
        if not override:
            override = ProfileScriptOverride(
                profile_id=profile_id,
                script_id=script_id,
                enabled=True,
                priority_index=0,
                task_overrides={},
            )

        current_t_override = override.task_overrides.get(task_key)
        new_enabled = (
            enabled
            if enabled is not None
            else (current_t_override.enabled if current_t_override else True)
        )
        current_cfg = (
            copy.deepcopy(current_t_override.config)
            if (current_t_override and current_t_override.config)
            else {}
        )
        if config_override is not None:
            for k, v in config_override.items():
                if v is None:
                    current_cfg.pop(k, None)
                else:
                    current_cfg[k] = v
        new_config = current_cfg

        override.task_overrides[task_key] = TaskConfigOverride(
            enabled=new_enabled,
            config=new_config,
        )
        return self.storage.save_profile_override(override)

    def reset_profile_task_override(
        self,
        profile_id: str,
        script_id: str,
        task_key: str,
    ) -> Optional[ProfileScriptOverride]:
        """
        Remove profile override for a task so it reverts to Live Inheritance from Script Global.
        """
        override = self.storage.get_profile_override(profile_id, script_id)
        if not override:
            return None

        if task_key in override.task_overrides:
            del override.task_overrides[task_key]
            return self.storage.save_profile_override(override)
        return override

    def delete_profile_override(self, profile_id: str, script_id: str) -> bool:
        """Delete profile override entirely."""
        return self.storage.delete_profile_override(profile_id, script_id)

    # --- Effective Schedule Resolution (Section 22) ---

    def resolve_effective_schedule(
        self,
        profile_id: Optional[str] = None,
        account_id: Optional[str] = None,
        script_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Canonical Effective Schedule Resolution (Section 22).

        Supports both 2-arg (account_id, script_id) and 3-arg (profile_id, account_id, script_id).
        Rules:
        effective_schedule = account_override ?? profile_override ?? script_default

        Returns dict containing:
        {
            "schedule_mode": mode,
            "schedule_config": config,
            "auto_schedule_enabled": bool,
            "source": "ACCOUNT" | "PROFILE" | "SCRIPT"
        }
        """
        # Handle 2-arg call: resolve_effective_schedule(account_id, script_id)
        if script_id is None and account_id is not None:
            script_id = account_id
            account_id = profile_id
            profile_id = None

        script_id = script_id or ""

        # Pre-fetch profile_id from account if missing, and enforce strict profile isolation
        normalized_profile_id = self.normalize_profile_id(profile_id) if profile_id else None
        if account_id and hasattr(self.storage, "get_account"):
            acc_obj = self.storage.get_account(account_id)
            if acc_obj and getattr(acc_obj, "profile_id", None):
                acc_profile_id = self.normalize_profile_id(acc_obj.profile_id) or acc_obj.profile_id
                if not normalized_profile_id:
                    normalized_profile_id = acc_profile_id
                    profile_id = acc_profile_id
                elif normalized_profile_id == acc_profile_id:
                    profile_id = normalized_profile_id
                else:
                    target_profile = self.storage.get_profile(normalized_profile_id) if hasattr(self.storage, "get_profile") else None
                    if target_profile:
                        # Account belongs to another profile; ignore to maintain strict cross-profile isolation
                        account_id = None
                        profile_id = normalized_profile_id
                    else:
                        profile_id = acc_profile_id
        elif normalized_profile_id:
            profile_id = normalized_profile_id

        acc_override = self.storage.get_override(account_id, script_id) if account_id else None
        prof_override = self.storage.get_profile_override(profile_id, script_id) if profile_id else None
        script = self.storage.get_script(script_id)

        global_mode = normalize_schedule(
            getattr(script, "schedule_mode", None),
            getattr(script, "schedule_config", None),
        )[0] if script else None
        profile_mode = normalize_schedule(
            prof_override.schedule_mode, prof_override.schedule_config
        )[0] if prof_override and (
            prof_override.schedule_mode is not None or prof_override.schedule_config is not None
        ) else None
        account_mode = normalize_schedule(
            acc_override.schedule_mode, acc_override.schedule_config
        )[0] if acc_override and (
            acc_override.schedule_mode is not None or acc_override.schedule_config is not None
        ) else None

        # Determine auto_schedule_enabled hierarchy with Parent/Child precedence (Rule 3 & Rule 4):
        # 1. Profile assignment OFF -> auto_schedule_enabled = False
        # 2. Profile auto_schedule_enabled False -> child cannot be auto scheduled
        # 3. All tasks OFF on account -> auto_schedule_enabled = False
        eff_auto_sched = True
        if prof_override and prof_override.enabled is False:
            eff_auto_sched = False
        elif prof_override and prof_override.auto_schedule_enabled is False:
            eff_auto_sched = False
        elif acc_override and acc_override.auto_schedule_enabled is not None:
            eff_auto_sched = acc_override.auto_schedule_enabled
        elif prof_override and prof_override.auto_schedule_enabled is not None:
            eff_auto_sched = prof_override.auto_schedule_enabled
        elif script:
            eff_auto_sched = getattr(script, "auto_schedule_enabled", True)

        if account_id and not self.has_runnable_tasks(account_id, script_id, profile_id):
            eff_auto_sched = False

        # 1. Check account schedule override (strictly bounded to this account_id)
        if acc_override and (acc_override.schedule_mode is not None or acc_override.schedule_config is not None):
            norm_mode, norm_cfg = normalize_schedule(acc_override.schedule_mode, acc_override.schedule_config)
            source = "ACCOUNT"
        # 2. Check profile schedule override
        elif prof_override and (prof_override.schedule_mode is not None or prof_override.schedule_config is not None):
            norm_mode, norm_cfg = normalize_schedule(prof_override.schedule_mode, prof_override.schedule_config)
            source = "PROFILE"
        # 3. Check script default
        elif script:
            norm_mode, norm_cfg = normalize_schedule(script.schedule_mode, script.schedule_config)
            source = "SCRIPT"
        else:
            # Fallback if script not found in storage
            norm_mode, norm_cfg = normalize_schedule("USER", {"interval": 30})
            source = "SCRIPT"

        reason = f"{source.lower()}_schedule_selected"

        # Rule 5 (Unified Auto Schedule Fallback):
        # Keep inherited Auto mode when Gather OR Building Upgrade can provide an ETA.
        if norm_mode == "GATHER" and account_id:
            if not self.has_auto_schedule_task_enabled(account_id, script_id, profile_id):
                # Fallback to Global Script schedule if global is non-GATHER
                if script and global_mode != "GATHER":
                    norm_mode, norm_cfg = normalize_schedule(script.schedule_mode, script.schedule_config)
                    source = "SCRIPT"
                    reason = "auto_mode_has_no_enabled_dynamic_eta_task_fallback_to_script"
                else:
                    # If global is also Gather Dynamic, fallback strictly to Interval 60 +/- 5 min
                    norm_mode, norm_cfg = normalize_schedule("INTERVAL", {"interval": 60, "jitter": 5, "interval_minutes": 60})
                    source = "SCRIPT"
                    reason = "auto_mode_has_no_enabled_dynamic_eta_task_fallback_to_interval"
            else:
                reason = "auto_mode_has_enabled_dynamic_eta_task"

        return {
            "schedule_mode": norm_mode,
            "schedule_config": norm_cfg,
            "auto_schedule_enabled": eff_auto_sched,
            "source": source,
            "global_mode": global_mode,
            "profile_mode": profile_mode,
            "account_mode": account_mode,
            "effective_mode": norm_mode,
            "effective_mode_source": source,
            "reason": reason,
        }

    # --- Script Usage Calculation ---

    def get_script_usage(self, script_id: str) -> Dict[str, Any]:
        """
        Calculate all profiles and accounts currently using or referencing the script.
        Returns counts and target names for impact evaluation.
        """
        affected_accounts_map: Dict[str, Dict[str, Any]] = {}
        affected_profiles_map: Dict[str, Dict[str, Any]] = {}

        # 1. Accounts with explicit account overrides
        acc_overrides = self.storage.list_overrides(script_id=script_id)
        for ovr in acc_overrides:
            acc = self.storage.get_account(ovr.account_id)
            if acc:
                prof = self.storage.get_profile(acc.profile_id)
                pname = prof.name if prof else "Chưa rõ"
                affected_accounts_map[acc.id] = {
                    "id": acc.id,
                    "name": acc.account_name,
                    "account_name": acc.account_name,
                    "profile_id": acc.profile_id,
                    "profile_name": pname,
                }
                if prof:
                    affected_profiles_map[prof.id] = {
                        "id": prof.id,
                        "name": prof.name,
                        "profile_name": prof.name,
                    }

        # 2. Profiles with explicit profile overrides
        prof_overrides = self.storage.list_profile_overrides(script_id=script_id)
        for povr in prof_overrides:
            prof = self.storage.get_profile(povr.profile_id)
            if prof:
                affected_profiles_map[prof.id] = {
                    "id": prof.id,
                    "name": prof.name,
                    "profile_name": prof.name,
                }
                profile_accounts = self.storage.list_accounts(profile_id=prof.id)
                for pacc in profile_accounts:
                    if pacc.id not in affected_accounts_map:
                        affected_accounts_map[pacc.id] = {
                            "id": pacc.id,
                            "name": pacc.account_name,
                            "account_name": pacc.account_name,
                            "profile_id": prof.id,
                            "profile_name": prof.name,
                        }

        profiles_list = list(affected_profiles_map.values())
        accounts_list = list(affected_accounts_map.values())
        in_use = (len(profiles_list) > 0 or len(accounts_list) > 0)

        return {
            "in_use": in_use,
            "profile_count": len(profiles_list),
            "account_count": len(accounts_list),
            "profiles_count": len(profiles_list),
            "accounts_count": len(accounts_list),
            "profiles": profiles_list,
            "accounts": accounts_list,
            "profile_names": [p["name"] for p in profiles_list],
            "account_names": [a["name"] for a in accounts_list],
        }

