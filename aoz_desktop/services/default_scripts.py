"""
Starter scripts shipped with the app.

Ready-made scripts are added once per storage so a first-time user has a
working reference:
  - tasks with a daily limit or a cooldown,
  - tasks that can simply be re-checked on every run,
  - growing a new account,
  - a pair for the whole life of a city: until level 12, and from level 13 (see services/stages.py).

They are ordinary scripts (editable, removable, assignable). Until the user
assigns one it never runs: see ScriptService.is_script_assigned_enabled.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

from aoz_desktop.core.models import SavedScript, ScriptTaskItem

logger = logging.getLogger(__name__)

SEEDED_SETTING_KEY = "default_scripts_seeded"
MIGRATED_SETTING_KEY = "default_scripts_migrated"
EARLY_MONSTER_MINUTES = 15      # a young city, mostly with one vehicle, took 25 minutes on average to use up its mobility

DAILY_LIMITED_SCRIPT_ID = "default_daily_limited"
CONTINUOUS_SCRIPT_ID = "default_continuous"
NEW_ACCOUNT_SCRIPT_ID = "default_new_account"
EARLY_SCRIPT_ID = "default_early"
STEADY_SCRIPT_ID = "default_steady"
DEFAULT_SCRIPT_IDS = frozenset({DAILY_LIMITED_SCRIPT_ID, CONTINUOUS_SCRIPT_ID, NEW_ACCOUNT_SCRIPT_ID,
                                EARLY_SCRIPT_ID, STEADY_SCRIPT_ID})

DEFAULT_SCRIPTS: List[Dict[str, Any]] = [
    {
        "id": DAILY_LIMITED_SCRIPT_ID,
        "name": "Mẫu 1 - Việc giới hạn trong ngày",
        "schedule_mode": "USER",
        # Two cycles (8h10) outlast the 8h commander skill cooldown, and 5-6
        # runs a day cover the 3 free recruits (one per run). No jitter: it
        # could bring two cycles under 8h.
        # Script Studio reads the *_minutes keys, the other screens the short ones.
        "schedule_config": {
            "mode": "INTERVAL", "ui_mode": "INTERVAL",
            "interval": 245, "interval_minutes": 245,
            "jitter": 0, "jitter_minutes": 0,
        },
        "tasks": [
            ("commander_skill_task", {}),
            ("officer_recruit_task", {"enable_elite_recruit": False}),
            ("bio_exploration_task", {}),
        ],
    },
    {
        "id": CONTINUOUS_SCRIPT_ID,
        "name": "Mẫu 2 - Chạy liên tục",
        "schedule_mode": "GATHER",
        # The web UI reads fallback_minutes, the legacy UI fallback_wait.
        "schedule_config": {
            "mode": "GATHER", "ui_mode": "GATHER",
            "fallback_minutes": 60, "fallback_wait": 60,
        },
        # Monster first and Gather last is required by ScriptService.
        "tasks": [
            ("monster_task", {"configured_level": 8, "fleet_count": 2}),
            ("city_harvest_task", {}),
            ("army_task", {"target_level": 1, "use_resources": False}),
            ("wounded_healing_task", {}),
            ("alliance_help_task", {}),
            ("alliance_tech_task", {}),
            ("quest_task", {}),
            ("read_email_task", {}),
            ("gather_task", {"resource_type": "food", "max_level": 6, "fleet_count": 2}),
        ],
    },
    {
        "id": NEW_ACCOUNT_SCRIPT_ID,
        "name": "Mẫu 3 - Tài khoản mới",
        # Auto Schedule: comes back when the running construction can be finished for free.
        "schedule_mode": "GATHER",
        "schedule_config": {
            "mode": "GATHER", "ui_mode": "GATHER",
            "fallback_minutes": 60, "fallback_wait": 60,
        },
        # The engine repeats City Expansion once after the reward tasks when it ran out of
        # speed-ups, and skips City Development while nothing new was opened.
        "tasks": [
            ("city_expansion_task", {}),
            ("seven_day_plan_task", {}),
            ("read_email_task", {}),
            ("quest_task", {}),
            ("city_development_task", {}),
        ],
    },
    {
        "id": EARLY_SCRIPT_ID,
        "name": "Mẫu đầu - Cấp 1 đến 12",
        "level_from": 1, "level_to": 12, "monster_first": False,
        "schedule_mode": "GATHER",
        "schedule_config": {
            "mode": "GATHER", "ui_mode": "GATHER",
            "fallback_minutes": 60, "fallback_wait": 60,
        },
        # Building comes first and decides when the script runs; whatever sends troops away comes last.
        "tasks": [
            ("city_expansion_task", {}),
            ("seven_day_plan_task", {}),
            ("read_email_task", {}),
            ("quest_task", {}),
            ("city_development_task", {}),
            # City Development collects on its way and counts as a harvest, so this is only the replacement.
            ("city_harvest_task", {"cond_min_hours": 4}),
            ("wounded_healing_task", {}),
            ("alliance_help_task", {}),
            ("army_task", {"target_level": 0, "cond_from_level": 8}),
            ("monster_task", {"auto_level": True, "cond_from_level": 8, "cond_max_runs": 2, "cond_min_hours": 6,
                              "cond_rest_hours": 4, "max_minutes": EARLY_MONSTER_MINUTES}),
            # Below level 15 a random pick can only be food or oil (gather_task.RESOURCE_CITY_LEVEL).
            ("gather_task", {"random_resource": True, "max_level": 6, "fleet_count": 2}),
        ],
    },
    {
        "id": STEADY_SCRIPT_ID,
        "name": "Mẫu sau - Từ cấp 13",
        "level_from": 13,
        "schedule_mode": "GATHER",
        "schedule_config": {
            "mode": "GATHER", "ui_mode": "GATHER",
            "fallback_minutes": 60, "fallback_wait": 60,
        },
        # The tasks of the farm's own script "Các công việc thường trực", in its order.
        "tasks": [
            ("monster_task", {"auto_level": True}),
            ("city_harvest_task", {}),
            ("alliance_tech_task", {}),
            ("commander_skill_task", {}),
            ("wounded_healing_task", {}),
            ("army_task", {"target_level": 0}),
            ("alliance_help_task", {}),
            ("quest_task", {"enable_ruins_exploration": True, "enable_black_market": True, "enable_soldier_promotion": True,
                            "enable_alliance_gifts": True, "enable_officer_training": True, "enable_tech_research": True}),
            ("read_email_task", {}),
            ("officer_recruit_task", {"enable_elite_recruit": False}),
            ("bio_exploration_task", {}),
            ("building_upgrade_task", {}),
            ("gather_task", {"random_resource": True, "max_level": 5, "fleet_count": 3}),
        ],
    },
]


def _drop_revival_plan(storage) -> None:
    """2026-12-28: the user took the revival plan out of script 3. Remove it once from storages seeded earlier."""
    script = storage.get_script(NEW_ACCOUNT_SCRIPT_ID)
    if script is None:
        return
    kept = [t for t in script.tasks if t.task_key != "revival_plan_task"]
    if len(kept) != len(script.tasks):
        script.tasks = kept
        storage.save_script(script)


def _limit_early_monsters(storage) -> None:
    """2027-01-02: the first template stops after 15 minutes of monsters. A number the user has set stays."""
    script = storage.get_script(EARLY_SCRIPT_ID)
    steps = [t for t in (script.tasks if script else []) if t.task_key == "monster_task" and "max_minutes" not in (t.config or {})]
    for step in steps:
        step.config = {**(step.config or {}), "max_minutes": EARLY_MONSTER_MINUTES}
    if steps:
        storage.save_script(script)


# Each runs once per storage, so a user who changes it back keeps that.
MIGRATIONS = {"new_account_without_revival_plan": _drop_revival_plan, "early_monster_minutes": _limit_early_monsters}


def migrate_default_scripts(script_service) -> None:
    storage = script_service.storage
    try:
        done = list(storage.load_raw_setting(MIGRATED_SETTING_KEY) or [])
        pending = [name for name in MIGRATIONS if name not in done]
        if not pending:
            return
        for name in pending:
            MIGRATIONS[name](storage)
        storage.save_raw_setting(MIGRATED_SETTING_KEY, done + pending)
    except Exception:
        logger.exception("Could not update the default scripts")


def seed_default_scripts(script_service) -> bool:
    """Add the starter scripts once; edited or deleted ones are never restored.

    Returns True when they were added by this call.
    """
    migrate_default_scripts(script_service)
    storage = script_service.storage
    seeded = storage.load_raw_setting(SEEDED_SETTING_KEY)
    if seeded is True:                          # written before the third script existed
        seeded = [DAILY_LIMITED_SCRIPT_ID, CONTINUOUS_SCRIPT_ID]
    seeded = list(seeded or [])
    missing = [spec for spec in DEFAULT_SCRIPTS if spec["id"] not in seeded]
    if not missing:
        return False
    try:
        for spec in missing:
            if storage.get_script(spec["id"]):
                continue
            tasks = []
            for task_key, overrides in spec["tasks"]:
                config = dict(script_service.registry.get_default_config(task_key) or {})
                config.update(overrides)
                tasks.append(ScriptTaskItem(task_key=task_key, config=config))
            storage.save_script(SavedScript(
                id=spec["id"],
                name=spec["name"],
                schedule_mode=spec["schedule_mode"],
                schedule_config=dict(spec["schedule_config"]),
                level_from=spec.get("level_from", 0),
                level_to=spec.get("level_to", 0),
                monster_first=spec.get("monster_first", True),
                tasks=tasks,
            ))
        storage.save_raw_setting(SEEDED_SETTING_KEY, seeded + [spec["id"] for spec in missing])
    except Exception:
        # Starter content must never stop the app from opening.
        logger.exception("Could not add the default scripts")
        return False
    return True
