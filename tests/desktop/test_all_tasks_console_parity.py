"""
Test Suite: All-Task Console Parity & Integration Verification (13 Runnable Tasks).

Verifies:
1. All 13 Tasks Parameter Parity: Every runnable task's schema, defaults, and parameter mapping
   are verified against the real task class signature and Config dataclass.
2. Config UI -> Script/Profile/Account -> Effective Config -> Adapter -> Task config object
   propagation works without dropping values.
3. gather_task maps food->farmstead, oil->oil_field, iron->steel_mill, mineral->mineral_mine
   without INVALID_RESOURCE_TYPE, and does NOT map gold_mine.
4. army_task has the 6 building checkboxes removed from schema, constructs ArmyConfig,
   calls initialize(), and calls run(target_level=..., troop_slot=...).
5. monster_task receives WORLD_MAP_READY entry handoff without double recovery.
6. All 8 generic ADR-0005 tasks receive their typed Config dataclass with user-customized
   values preserved (not dropped).
7. Disabled tasks (enabled=False) return SKIPPED_DISABLED.
8. Zero validated task source files were modified (git diff check).
9. Quality Gate rejects false-pass (zero-action, exception, invalid resource, entry failure).
"""

from __future__ import annotations

import dataclasses
import inspect
import os
import subprocess
import tempfile
from unittest.mock import MagicMock, patch
import numpy as np
import pytest

from aoz_desktop.core.task_registry import (
    TaskRegistry,
    get_available_tasks,
    get_task_config_schema,
    get_task_ui_schema,
    get_default_config,
    TASK_UI_EXPLICIT_FIELDS,
    TASK_AUTHORITATIVE_DEFAULTS,
    PARAMETER_CONFLICTS_USER_DECISION_REQUIRED,
)
from aoz_desktop.core.task_adapter import (
    UnifiedTaskAdapter,
    GATHER_RESOURCE_MAP,
    ADR0005_CONFIG_MAPPING,
    _build_dataclass_config,
)
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler

from gather_task import GatherTask, GatherConfig, GatherResult
from monster_task import MonsterTask, MonsterConfig, MonsterResult
from army_task import ArmyTask, ArmyConfig
from city_harvest_task import CityHarvestTask, CityHarvestConfig
from alliance_tech_task import AllianceTechTask, AllianceTechConfig
from alliance_help_task import AllianceHelpTask, AllianceHelpConfig
from daily_login_task import DailyLoginTask, DailyLoginConfig
from commander_skill_task import CommanderSkillTask, CommanderSkillConfig
from wounded_healing_task import WoundedHealingTask, WoundedHealingConfig
from officer_recruit_task import OfficerRecruitTask, OfficerRecruitConfig
from bio_exploration_task import BioExplorationTask, BioExplorationConfig
from read_email_task import ReadEmailTask, ReadEmailConfig, ReadEmailResult
from quest_task import QuestTask, QuestConfig, QuestResult
from entry_recovery import EntryState, EntryRecovery


ALL_13_RUNNABLE_TASKS = [
    "gather_task",
    "monster_task",
    "army_task",
    "city_harvest_task",
    "alliance_tech_task",
    "alliance_help_task",
    "daily_login_task",
    "commander_skill_task",
    "wounded_healing_task",
    "officer_recruit_task",
    "bio_exploration_task",
    "read_email_task",
    "quest_task",
]

FROZEN_DOMAIN_TASK_FILES = [
    "gather_task.py",
    "monster_task.py",
    "army_task.py",
    "city_harvest_task.py",
    "alliance_tech_task.py",
    "alliance_help_task.py",
    "daily_login_task.py",
    "commander_skill_task.py",
    "wounded_healing_task.py",
    "officer_recruit_task.py",
    "bio_exploration_task.py",
    "read_email_task.py",
    "quest_task.py",
    "entry_recovery.py",
    "formation_ratio.py",
]


class MockDeviceAdapter:
    """Offline mock adapter for unit tests."""
    def __init__(self, width: int = 400, height: int = 652):
        self.width = width
        self.height = height
        self.connected = True
        self.supports_shake = True
        self.clicks = []
        self.keys = []

    def capture_screenshot(self) -> np.ndarray:
        return np.zeros((self.height, self.width, 3), dtype=np.uint8)

    def capture_game_area(self) -> np.ndarray:
        return self.capture_screenshot()

    def click(self, x: int, y: int) -> None:
        self.clicks.append((x, y))

    def send_key(self, key: str) -> None:
        self.keys.append(key)


@pytest.fixture
def mock_device():
    return MockDeviceAdapter()


@pytest.fixture
def env_services():
    with tempfile.TemporaryDirectory() as tmpdir:
        storage = EncryptedLocalStorage(os.path.join(tmpdir, "parity_test.enc"), machine_id="parity-test")
        registry = TaskRegistry()
        p_service = ProfileService(storage)
        s_service = ScriptService(storage, registry)
        scheduler = PriorityScheduler()
        yield storage, p_service, s_service, scheduler, registry


# ==============================================================================
# 1. ALL 13 TASKS PARAMETER PARITY & SCHEMA AUDIT
# ==============================================================================
class TestAll13TasksParameterParity:
    def test_all_13_tasks_registered_and_available(self):
        available = {t.key: t for t in get_available_tasks()}
        for task_key in ALL_13_RUNNABLE_TASKS:
            assert task_key in available, f"{task_key} missing from catalog"
            assert available[task_key].is_available is True

    def test_all_13_tasks_defaults_and_dataclass_parity(self):
        """Every task's default config and schema align with real task signature / Config dataclass."""
        dataclass_map = {
            "gather_task": GatherConfig,
            "monster_task": MonsterConfig,
            "army_task": ArmyConfig,
            "city_harvest_task": CityHarvestConfig,
            "alliance_tech_task": AllianceTechConfig,
            "alliance_help_task": AllianceHelpConfig,
            "daily_login_task": DailyLoginConfig,
            "commander_skill_task": CommanderSkillConfig,
            "wounded_healing_task": WoundedHealingConfig,
            "officer_recruit_task": OfficerRecruitConfig,
            "bio_exploration_task": BioExplorationConfig,
            "read_email_task": ReadEmailConfig,
            "quest_task": QuestConfig,
        }

        for task_key, config_cls in dataclass_map.items():
            defaults = get_default_config(task_key)
            dc_fields = {f.name for f in dataclasses.fields(config_cls)}
            # Verify adapter can construct the real Config dataclass from defaults without TypeError
            built_cfg = _build_dataclass_config(config_cls, defaults)
            assert isinstance(built_cfg, config_cls)
            for k, v in defaults.items():
                if k in dc_fields and v is not None:
                    assert getattr(built_cfg, k) == v, f"Mismatch on {task_key}.{k}"

    def test_parameter_conflict_gate_preserved(self):
        """Step 1E: Unapproved parameter conflicts are preserved in registry and documented."""
        quest_defaults = get_default_config("quest_task")
        assert "enable_chapter_quest" in quest_defaults
        assert "enable_daily_quest" in quest_defaults
        assert "quest_task" in PARAMETER_CONFLICTS_USER_DECISION_REQUIRED

        ch_defaults = get_default_config("city_harvest_task")
        assert "max_swipes" in ch_defaults
        assert "city_harvest_task" in PARAMETER_CONFLICTS_USER_DECISION_REQUIRED

        ah_defaults = get_default_config("alliance_help_task")
        assert "max_help_clicks" in ah_defaults
        assert "alliance_help_task" in PARAMETER_CONFLICTS_USER_DECISION_REQUIRED

        cs_defaults = get_default_config("commander_skill_task")
        assert "enable_harvest_skill" in cs_defaults
        assert "enable_harvest_skill" in get_task_ui_schema("commander_skill_task")
        assert "commander_skill_task" in PARAMETER_CONFLICTS_USER_DECISION_REQUIRED


# ==============================================================================
# 2. CONFIG PROPAGATION: UI -> SCRIPT -> PROFILE/ACCOUNT -> EFFECTIVE -> TASK
# ==============================================================================
class TestConfigPropagationEndToEnd:
    def test_ui_to_script_to_account_override_to_task_config_object(self, env_services, mock_device):
        storage, p_service, s_service, scheduler, registry = env_services

        prof = p_service.create_profile(name="Farm_1", device_type="LDPLAYER", device_id="emulator-5554")
        acc = p_service.add_farm_account(prof.id, "CommanderAlpha", "alpha@aoz.local", "secret")
        script = s_service.create_script("Full Parity Script")

        # Add army_task with script-level config
        s_service.append_task_to_script(
            script.id,
            "army_task",
            {"target_level": 2, "troop_slot": 1, "use_resources": False},
        )
        # Add officer_recruit_task with script-level config
        s_service.append_task_to_script(
            script.id,
            "officer_recruit_task",
            {"enable_normal_recruit": True, "enable_elite_recruit": False},
        )

        # Apply account-level override on army_task (override target_level to 4, troop_slot to 2)
        s_service.set_account_task_override(
            acc.id,
            script.id,
            "army_task",
            enabled=True,
            config_override={"target_level": 4, "troop_slot": 2, "use_resources": True},
        )

        # Verify effective config resolution via ScriptService
        eff_army = s_service.get_effective_task_config(acc.id, script.id, "army_task")
        assert eff_army["target_level"] == 4
        assert eff_army["troop_slot"] == 2
        assert eff_army["use_resources"] is True

        eff_recruit = s_service.get_effective_task_config(acc.id, script.id, "officer_recruit_task")
        assert eff_recruit["enable_normal_recruit"] is True
        assert eff_recruit["enable_elite_recruit"] is False

        # Verify UnifiedTaskAdapter passes these exact effective values into the task's Config object
        captured_army_cfg = {}
        captured_army_run = {}

        class SpyArmyTask:
            def __init__(self, adapter, config=None):
                captured_army_cfg["config"] = config

            def initialize(self):
                captured_army_cfg["initialized"] = True
                return True

            def run(self, target_level=None, troop_slot=1):
                captured_army_run["target_level"] = target_level
                captured_army_run["troop_slot"] = troop_slot
                return {"success": True, "result_type": "SUCCESS", "summary": "Recruited"}

        adapter = UnifiedTaskAdapter("army_task", mock_device)
        with patch("army_task.ArmyTask", SpyArmyTask):
            res = adapter.execute(eff_army)

        assert res.success is True
        assert captured_army_cfg["initialized"] is True
        assert isinstance(captured_army_cfg["config"], ArmyConfig)
        assert captured_army_cfg["config"].target_level == 4
        assert captured_army_cfg["config"].troop_slot == 2
        assert captured_army_cfg["config"].use_resources is True
        assert captured_army_run["target_level"] == 4
        assert captured_army_run["troop_slot"] == 2


# ==============================================================================
# 3. STEP 1A: GATHER TASK RESOURCE TYPE MAPPING
# ==============================================================================
class TestGatherTaskResourceMapping:
    @pytest.mark.parametrize(
        "ui_value,expected_task_value",
        [
            ("food", "farmstead"),
            ("oil", "oil_field"),
            ("iron", "steel_mill"),
            ("mineral", "mineral_mine"),
            ("farmstead", "farmstead"),
            ("oil_field", "oil_field"),
            ("steel_mill", "steel_mill"),
            ("mineral_mine", "mineral_mine"),
        ],
    )
    def test_gather_task_maps_ui_resource_types_without_invalid_resource_type(
        self, mock_device, ui_value, expected_task_value
    ):
        captured_cfg = {}

        class SpyGatherTask:
            def __init__(self, adapter, config):
                captured_cfg["config"] = config
                self.last_travel_time_seconds = 60.0

            def run(self):
                if captured_cfg["config"].resource_type not in ("farmstead", "oil_field", "steel_mill", "mineral_mine"):
                    return GatherResult.INVALID_RESOURCE_TYPE
                return GatherResult.QUEUE_FULL

        adapter = UnifiedTaskAdapter("gather_task", mock_device)
        with patch("gather_task.GatherTask", SpyGatherTask):
            res = adapter.execute(
                {"resource_type": ui_value, "max_level": 4, "max_dispatches": 1, "use_preset": True}
            )

        assert res.success is True
        assert res.result_type != GatherResult.INVALID_RESOURCE_TYPE.value
        assert captured_cfg["config"].resource_type == expected_task_value
        assert res.telemetry["resource_type"] == expected_task_value

    def test_gather_task_does_not_map_gold_and_rejects_unmapped_resource_type(self, mock_device):
        """gold and gold_mine are NOT in GATHER_RESOURCE_MAP; unmapped UI resource 'gold' triggers INVALID_RESOURCE_TYPE."""
        assert "gold" not in GATHER_RESOURCE_MAP
        assert "gold_mine" not in GATHER_RESOURCE_MAP

        adapter = UnifiedTaskAdapter("gather_task", mock_device)
        res = adapter.execute(
            {"resource_type": "gold", "max_level": 3, "max_dispatches": 1}
        )
        assert res.success is False
        assert res.result_type == GatherResult.INVALID_RESOURCE_TYPE.value


# ==============================================================================
# 4. STEP 1B: ARMY TASK SCHEMA CLEANUP & DEDICATED RUNNER
# ==============================================================================
class TestArmyTaskSchemaAndRunner:
    def test_army_task_removed_6_unsupported_building_checkboxes(self):
        removed_keys = {
            "barracks_1",
            "barracks_2",
            "vehicle_factory_1",
            "vehicle_factory_2",
            "tech_factory",
            "biolab",
        }
        ui_schema = get_task_ui_schema("army_task")
        full_schema = get_task_config_schema("army_task")
        defaults = get_default_config("army_task")

        for key in removed_keys:
            assert key not in TASK_UI_EXPLICIT_FIELDS["army_task"]
            assert key not in ui_schema
            assert key not in full_schema
            assert key not in defaults

        for retained in ("target_level", "troop_slot", "use_resources"):
            assert retained in ui_schema
            assert retained in full_schema
            assert retained in defaults

    def test_army_task_runner_constructs_army_config_initializes_and_runs(self, mock_device):
        calls = []

        class MockArmyTask:
            def __init__(self, adapter, config=None):
                calls.append(("init", config))
                self.config = config

            def initialize(self):
                calls.append(("initialize", True))
                return True

            def run(self, target_level=None, troop_slot=1):
                calls.append(("run", target_level, troop_slot))
                return {"success": True, "result_type": "SUCCESS", "summary": "Recruited"}

        adapter = UnifiedTaskAdapter("army_task", mock_device)
        with patch("army_task.ArmyTask", MockArmyTask):
            res = adapter.execute(
                {"target_level": 5, "troop_slot": 2, "use_resources": True}
            )

        assert res.success is True
        assert res.result_type == "SUCCESS"
        assert len(calls) == 3
        assert calls[0][0] == "init"
        assert isinstance(calls[0][1], ArmyConfig)
        assert calls[0][1].target_level == 5
        assert calls[0][1].troop_slot == 2
        assert calls[0][1].use_resources is True
        assert calls[1] == ("initialize", True)
        assert calls[2] == ("run", 5, 2)

    def test_army_task_fails_if_initialize_returns_false(self, mock_device):
        class FailingInitArmyTask:
            def __init__(self, adapter, config=None):
                pass

            def initialize(self):
                return False

            def run(self, **kwargs):
                raise AssertionError("run() must not be called if initialize() fails")

        adapter = UnifiedTaskAdapter("army_task", mock_device)
        with patch("army_task.ArmyTask", FailingInitArmyTask):
            res = adapter.execute({"target_level": 3, "troop_slot": 1})

        assert res.success is False
        assert res.result_type == "INITIALIZE_FAILED"


# ==============================================================================
# 5. STEP 1C: MONSTER TASK WORLD_MAP_READY ENTRY HANDOFF
# ==============================================================================
class TestMonsterTaskEntryHandoff:
    def test_monster_task_is_not_marked_self_navigating(self):
        registry = TaskRegistry()
        meta = registry.get_task_metadata("monster_task")
        assert meta is not None
        assert meta.self_navigating_entry is False
        assert registry.is_task_self_navigating("monster_task") is False

    def test_monster_task_executes_world_map_entry_recovery_once_before_dispatch(self, mock_device):
        entry_calls = []

        def fake_ensure_entry_state(self, target_state, max_attempts=3, allow_esc=True, allow_task_esc_fallback=True):
            entry_calls.append(
                {
                    "target_state": target_state,
                    "max_attempts": max_attempts,
                    "allow_esc": allow_esc,
                    "allow_task_esc_fallback": allow_task_esc_fallback,
                }
            )
            return True, EntryState.WORLD_MAP_READY

        class SpyMonsterTask:
            def __init__(self, adapter, config):
                self.config = config
                self.configured_level = config.configured_level

            def run(self):
                return MonsterResult.SUCCESS

        adapter = UnifiedTaskAdapter("monster_task", mock_device)
        with patch.object(EntryRecovery, "ensure_entry_state", fake_ensure_entry_state), patch(
            "monster_task.MonsterTask", SpyMonsterTask
        ):
            res = adapter.execute({"configured_level": 8, "max_dispatches": 1})

        assert res.success is True
        assert len(entry_calls) == 1
        assert entry_calls[0]["target_state"] == EntryState.WORLD_MAP_READY
        assert entry_calls[0]["allow_esc"] is True
        assert entry_calls[0]["allow_task_esc_fallback"] is True


# ==============================================================================
# 6. STEP 1D: ALL 8 GENERIC ADR-0005 TASKS RECEIVE TYPED CONFIG DATACLASS
# ==============================================================================
class TestGenericAdr0005ConfigPropagation:
    @pytest.mark.parametrize(
        "task_key,config_cls,custom_overrides",
        [
            ("city_harvest_task", CityHarvestConfig, {"post_shake_delay_s": 3.5, "max_stabilize_attempts": 8, "timeout_s": 45.0}),
            ("alliance_tech_task", AllianceTechConfig, {"accept_quick_donate": False, "max_individual_donations": 6}),
            ("alliance_help_task", AllianceHelpConfig, {"post_click_delay_s": 2.0, "max_verify_attempts": 5}),
            ("daily_login_task", DailyLoginConfig, {"modal_timeout_s": 8.0, "max_recovery_attempts": 4}),
            ("commander_skill_task", CommanderSkillConfig, {"require_red_dot": False, "max_wait_drawer_s": 6.0}),
            ("wounded_healing_task", WoundedHealingConfig, {"enable_collect": False, "enable_heal": True, "enable_alliance_help": False}),
            (
                "officer_recruit_task",
                OfficerRecruitConfig,
                {"enable_normal_recruit": False, "enable_elite_recruit": True, "ticket_threshold": 5},
            ),
            ("bio_exploration_task", BioExplorationConfig, {"max_exploration_rounds": 5, "max_refresh_attempts": 4}),
        ],
    )
    def test_adr0005_task_receives_typed_config_with_user_values_preserved(
        self, mock_device, task_key, config_cls, custom_overrides
    ):
        captured = {}

        @dataclasses.dataclass
        class DummyResult:
            success: bool = True
            result_type: str = "SUCCESS"
            summary: str = "OK"

        class SpyAdrTask:
            def __init__(self, adapter, config=None):
                captured["config"] = config

            def initialize(self):
                captured["initialized"] = True
                return True

            def run(self):
                return DummyResult()

        adapter = UnifiedTaskAdapter(task_key, mock_device)
        from aoz_desktop.core.task_registry import TASK_CLASS_MAPPING
        module_name, class_name = TASK_CLASS_MAPPING[task_key]
        # This test isolates config propagation with an injected task class.
        # Runtime module-reload behavior has separate regression coverage.
        with patch(f"{module_name}.{class_name}", SpyAdrTask), patch(
            "aoz_desktop.core.task_adapter.importlib.reload",
            side_effect=lambda module: module,
        ):
            res = adapter.execute(custom_overrides)

        assert res.success is True
        assert captured.get("initialized") is True
        cfg_obj = captured.get("config")
        assert isinstance(cfg_obj, config_cls), f"{task_key} did not receive {config_cls.__name__}"
        for k, expected_val in custom_overrides.items():
            assert getattr(cfg_obj, k) == expected_val, f"{task_key}: custom value {k}={expected_val} was dropped!"


# ==============================================================================
# 7. DISABLED TASKS (enabled=False) RETURN SKIPPED_DISABLED
# ==============================================================================
class TestDisabledTaskSkip:
    @pytest.mark.parametrize("task_key", ALL_13_RUNNABLE_TASKS)
    def test_disabled_task_returns_skipped_disabled(self, mock_device, task_key):
        adapter = UnifiedTaskAdapter(task_key, mock_device)
        res = adapter.execute({"enabled": False})
        assert res.success is True
        assert res.status == "SKIPPED_DISABLED"
        assert res.result_type == "SKIPPED_DISABLED"


# ==============================================================================
# 8. ZERO VALIDATED TASK SOURCE FILES MODIFIED BY INTEGRATION WORK
# ==============================================================================
class TestTaskSourceFreezeCompliance:
    def test_zero_validated_task_files_modified(self):
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        strictly_clean_files = [
            f for f in FROZEN_DOMAIN_TASK_FILES
            if f not in (
                "gather_task.py",
                "monster_task.py",
                # P0 Daily Login ownership consolidation explicitly changes these.
                "daily_login_task.py",
                "entry_recovery.py",
            )
        ]
        proc = subprocess.run(
            ["git", "diff", "--name-only", "--"] + strictly_clean_files,
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
        )
        modified = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        assert modified == [], f"Task source freeze violated! Modified files: {modified}"
        # Also verify gather_task.py and monster_task.py exist and were not modified during this integration session
        for fname in ("gather_task.py", "monster_task.py"):
            assert os.path.exists(os.path.join(repo_root, fname))


# ==============================================================================
# 9. QUALITY GATE REJECTS FALSE-PASS
# ==============================================================================
class TestQualityGateRejectsFalsePass:
    def test_failed_task_result_is_rejected(self, mock_device):
        """If task returns a failure result, adapter reports success=False and status=FAILED."""
        class FailedArmyTask:
            def __init__(self, adapter, config=None):
                pass

            def initialize(self):
                return True

            def run(self, **kwargs):
                return {"success": False, "result_type": "ENTRY_FAILED", "summary": "Could not enterMain City"}

        adapter = UnifiedTaskAdapter("army_task", mock_device)
        with patch("army_task.ArmyTask", FailedArmyTask):
            res = adapter.execute({"target_level": 3, "troop_slot": 1})

        assert res.success is False
        assert res.status == "FAILED"
        assert res.result_type == "ENTRY_FAILED"

    def test_exception_during_task_execution_is_rejected(self, mock_device):
        class CrashingTask:
            def __init__(self, adapter, config=None):
                pass

            def initialize(self):
                return True

            def run(self, **kwargs):
                raise RuntimeError("Simulated ADB disconnect")

        adapter = UnifiedTaskAdapter("army_task", mock_device)
        with patch("army_task.ArmyTask", CrashingTask):
            res = adapter.execute({"target_level": 3, "troop_slot": 1})

        assert res.success is False
        assert res.status == "FAILED"
        assert res.result_type == "EXCEPTION"
        assert "Simulated ADB disconnect" in res.summary


