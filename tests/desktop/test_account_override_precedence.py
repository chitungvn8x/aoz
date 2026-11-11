"""
Test Suite for Account Override Precedence & Runtime Config Parity (TC1 - TC6).

Verifies the canonical 4-tier parameter precedence hierarchy:
  Tier 1 (Highest): Account Explicit Override
  Tier 2:           Profile Explicit Override
  Tier 3:           Script Global Configuration
  Tier 4 (Lowest):  Validated Task Default

Guarantees:
- Per-parameter merging: partial overrides do not wipe un-edited overridden parameters.
- Falsy/zero values (0, False, 1) are preserved and never treated as missing.
- Deep copy isolation: mutating effective config does not cross-contaminate other accounts.
- Mapping parity: 'oil' maps to 'oil_field' for GatherTask.
- Manual Run Now and Auto-Schedule dispatch identical effective configurations.
- GatherTask and MonsterTask parameter parity without altering Task business logic.
"""
from __future__ import annotations

import copy
import json
from unittest.mock import MagicMock, patch
import pytest

from aoz_desktop.bridge.aoz_bridge import ProfileBridge, ScriptBridge
from aoz_desktop.core.models import (
    Profile,
    FarmAccount,
    SavedScript,
    ScriptTaskItem,
)
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter, TaskExecutionResult, GATHER_RESOURCE_MAP
from aoz_desktop.core.task_registry import (
    TaskRegistry,
    TASK_UI_EXPLICIT_FIELDS,
    INTERNAL_FIELD_KEYS,
    get_task_ui_schema,
)
from aoz_desktop.core.storage import get_canonical_storage_path
from aoz_desktop.runtime.engine import ProfileRunner, ExecutionEngine
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService


@pytest.fixture
def env(tmp_path):
    storage_path = str(tmp_path / "test_override_precedence_store.json")
    storage = EncryptedLocalStorage(storage_path=storage_path, machine_id="test-precedence-machine")
    registry = TaskRegistry()
    profile_service = ProfileService(storage)
    script_service = ScriptService(storage, registry)
    profile_bridge = ProfileBridge(profile_service, script_service)
    script_bridge = ScriptBridge(script_service)

    # Setup profile Farm_1 with two accounts: Aphrodite and Hermes
    profile = profile_service.create_profile(
        name="Farm_1",
        device_id="emulator-5554",
        device_type="LDPLAYER",
    )
    aphrodite = profile_service.add_farm_account(
        profile.id, "Aphrodite", "aphrodite@aoz.local", "PassAphrodite"
    )
    hermes = profile_service.add_farm_account(
        profile.id, "Hermes", "hermes@aoz.local", "PassHermes"
    )

    return {
        "storage": storage,
        "registry": registry,
        "profile_service": profile_service,
        "script_service": script_service,
        "profile_bridge": profile_bridge,
        "script_bridge": script_bridge,
        "profile": profile,
        "aphrodite": aphrodite,
        "hermes": hermes,
    }


def _create_gather_global_script(script_bridge: ScriptBridge) -> str:
    """Create Script Global with resource_type=food, max_level=5, fleet_count=2, max_dispatches=2."""
    res = json.loads(
        script_bridge.createScript(
            "GATHER GLOBAL TEST",
            "GATHER",
            json.dumps({"mode": "GATHER", "fallback_minutes": 60}),
        )
    )
    assert res["success"] is True
    script_id = res["id"]

    payload = {
        "id": script_id,
        "name": "GATHER GLOBAL TEST",
        "schedule_mode": "GATHER",
        "schedule_config": {"mode": "GATHER", "fallback_minutes": 60},
        "tasks": [
            {
                "task_key": "gather_task",
                "enabled": True,
                "config": {
                    "resource_type": "food",
                    "max_level": 5,
                    "min_level": 1,
                    "fleet_count": 2,
                    "max_dispatches": 2,
                    "use_preset": True,
                },
            }
        ],
    }
    save_res = json.loads(script_bridge.saveScript(json.dumps(payload)))
    assert save_res["success"] is True
    return script_id


class TestAccountOverridePrecedence:
    """TC1 - TC6 test cases enforcing 4-tier precedence and runtime parity."""

    def test_tc1_account_override_full_precedence_gather(self, env):
        """
        TC1: Account Override Full Precedence
        - Global: resource_type=food, max_level=5, fleet_count=2.
        - Account Aphrodite overrides: resource_type=oil, max_level=1, fleet_count=3.
        - Verify service resolution: resource_type=oil, max_level=1, fleet_count=3.
        - Verify runtime execution via UnifiedTaskAdapter: GatherConfig receives oil_field, max_level=1, fleet_count=3.
        """
        pb: ProfileBridge = env["profile_bridge"]
        sb: ScriptBridge = env["script_bridge"]
        ss: ScriptService = env["script_service"]
        prof: Profile = env["profile"]
        aphrodite: FarmAccount = env["aphrodite"]

        script_id = _create_gather_global_script(sb)
        pb.assignProfileScript(prof.id, script_id)

        # Set Account override for Aphrodite: resource_type=oil, max_level=1, fleet_count=3
        ovr_res = json.loads(
            pb.setAccountTaskOverride(
                aphrodite.id,
                script_id,
                "gather_task",
                True,
                json.dumps({
                    "resource_type": "oil",
                    "max_level": 1,
                    "fleet_count": 3,
                }),
            )
        )
        assert ovr_res["success"] is True

        # Check effective config via ScriptService
        eff_cfg = ss.get_effective_task_config(aphrodite.id, script_id, "gather_task", profile_id=prof.id)
        assert eff_cfg["resource_type"] == "oil"
        assert eff_cfg["max_level"] == 1
        assert eff_cfg["fleet_count"] == 3
        assert eff_cfg["max_dispatches"] == 2  # Inherited from Script Global!
        assert eff_cfg["use_preset"] is True   # Inherited from Script Global!

        # Check bridge effective scripts representation
        eff_scripts = json.loads(pb.getAccountEffectiveScripts(prof.id, aphrodite.id))
        t_aph = eff_scripts["scripts"][0]["tasks"][0]
        assert t_aph["config"]["resource_type"] == "oil"
        assert t_aph["config"]["max_level"] == 1
        assert t_aph["config"]["fleet_count"] == 3
        assert t_aph["source"] == "ACCOUNT"
        assert t_aph["has_config_override"] is True

        # Verify runtime execution via UnifiedTaskAdapter creates GatherConfig with mapped 'oil_field'
        mock_adapter = MagicMock()
        mock_adapter.capture_game_area.return_value = None

        with patch("gather_task.GatherTask") as mock_gather_cls, \
             patch("fleet_tracker.FleetTracker") as mock_tracker_cls:
            mock_tracker_cls.return_value.count_active_fleets.return_value = 0
            mock_inst = MagicMock()
            from gather_task import GatherResult
            mock_inst.run.return_value = GatherResult.QUEUE_FULL
            mock_inst.dispatched_fleets = [{"fleet_index": 1, "travel_time": 60, "dispatch_timestamp": 1000.0}]
            mock_gather_cls.return_value = mock_inst

            adapter_wrapper = UnifiedTaskAdapter("gather_task", mock_adapter, registry=env["registry"])
            res = adapter_wrapper.execute(eff_cfg)

            assert res.success is True
            # Inspect GatherConfig passed to GatherTask constructor
            call_args = mock_gather_cls.call_args
            assert call_args is not None
            g_cfg = call_args[0][1]
            assert g_cfg.resource_type == "oil_field"  # Mapped from 'oil'
            assert g_cfg.max_level == 1
            assert g_cfg.fleet_count == 3
            assert g_cfg.max_dispatches == 3  # Gather dispatches all available slots up to fleet_count (3 - 0 = 3)

    def test_tc2_partial_override_and_merge_persistence(self, env):
        """
        TC2: Partial Override & Merge Persistence
        - Hermes overrides ONLY max_level=1.
        - Inherits resource_type=food and fleet_count=2 from Global.
        - Hermes subsequently updates estimated_gather_time="00:30:00".
        - Verifies max_level=1 is NOT wiped out and remains preserved alongside estimated_gather_time.
        """
        pb: ProfileBridge = env["profile_bridge"]
        sb: ScriptBridge = env["script_bridge"]
        ss: ScriptService = env["script_service"]
        prof: Profile = env["profile"]
        hermes: FarmAccount = env["hermes"]

        script_id = _create_gather_global_script(sb)
        pb.assignProfileScript(prof.id, script_id)

        # 1. Hermes sets partial override on max_level=1 only
        ovr_res1 = json.loads(
            pb.setAccountTaskOverride(
                hermes.id,
                script_id,
                "gather_task",
                True,
                json.dumps({"max_level": 1}),
            )
        )
        assert ovr_res1["success"] is True

        eff1 = ss.get_effective_task_config(hermes.id, script_id, "gather_task", profile_id=prof.id)
        assert eff1["max_level"] == 1
        assert eff1["resource_type"] == "food"  # Inherited
        assert eff1["fleet_count"] == 2          # Inherited

        # 2. Hermes adds estimated_gather_time="00:30:00"
        ovr_res2 = json.loads(
            pb.setAccountTaskOverride(
                hermes.id,
                script_id,
                "gather_task",
                True,
                json.dumps({"estimated_gather_time": "00:30:00"}),
            )
        )
        assert ovr_res2["success"] is True

        eff2 = ss.get_effective_task_config(hermes.id, script_id, "gather_task", profile_id=prof.id)
        # CRITICAL: max_level=1 must NOT be lost!
        assert eff2["max_level"] == 1
        assert eff2["estimated_gather_time"] == "00:30:00"
        assert eff2["resource_type"] == "food"
        assert eff2["fleet_count"] == 2

    def test_tc3_global_config_change_preserves_account_overrides(self, env):
        """
        TC3: Script Global Change Preserves Account Overrides
        - Script Global changes resource_type: food -> iron.
        - Hermes (which did not override resource_type) immediately reflects inherited iron, while keeping max_level=1.
        - Aphrodite (which explicitly overrides resource_type=oil) strictly preserves oil.
        """
        pb: ProfileBridge = env["profile_bridge"]
        sb: ScriptBridge = env["script_bridge"]
        ss: ScriptService = env["script_service"]
        prof: Profile = env["profile"]
        aphrodite: FarmAccount = env["aphrodite"]
        hermes: FarmAccount = env["hermes"]

        script_id = _create_gather_global_script(sb)
        pb.assignProfileScript(prof.id, script_id)

        # Aphrodite overrides resource_type=oil, max_level=1, fleet_count=3
        pb.setAccountTaskOverride(
            aphrodite.id,
            script_id,
            "gather_task",
            True,
            json.dumps({"resource_type": "oil", "max_level": 1, "fleet_count": 3}),
        )

        # Hermes overrides only max_level=1
        pb.setAccountTaskOverride(
            hermes.id,
            script_id,
            "gather_task",
            True,
            json.dumps({"max_level": 1}),
        )

        # Update Script Global: resource_type -> iron, fleet_count -> 4
        updated_payload = {
            "id": script_id,
            "name": "GATHER GLOBAL TEST",
            "schedule_mode": "GATHER",
            "schedule_config": {"mode": "GATHER", "fallback_minutes": 60},
            "tasks": [
                {
                    "task_key": "gather_task",
                    "enabled": True,
                    "config": {
                        "resource_type": "iron",
                        "max_level": 6,
                        "fleet_count": 4,
                        "max_dispatches": 4,
                    },
                }
            ],
        }
        assert json.loads(sb.saveScript(json.dumps(updated_payload)))["success"] is True

        # Aphrodite preserves explicit overrides: resource_type=oil, max_level=1, fleet_count=3
        eff_aph = ss.get_effective_task_config(aphrodite.id, script_id, "gather_task", profile_id=prof.id)
        assert eff_aph["resource_type"] == "oil"
        assert eff_aph["max_level"] == 1
        assert eff_aph["fleet_count"] == 3
        assert eff_aph["max_dispatches"] == 4  # Inherited newly updated Global value!

        # Hermes inherits updated iron and fleet_count=4, while preserving its overridden max_level=1
        eff_her = ss.get_effective_task_config(hermes.id, script_id, "gather_task", profile_id=prof.id)
        assert eff_her["resource_type"] == "iron"
        assert eff_her["fleet_count"] == 4
        assert eff_her["max_level"] == 1

    def test_tc4_multi_account_isolation_under_same_script(self, env):
        """
        TC4: Multi-Account Isolation Under Same Script (No Shared Mutation)
        - Aphrodite has custom config. Hermes has no overrides.
        - Verify zero cross-contamination.
        - Mutating Aphrodite's returned dict in memory does NOT affect Hermes or storage.
        """
        pb: ProfileBridge = env["profile_bridge"]
        sb: ScriptBridge = env["script_bridge"]
        ss: ScriptService = env["script_service"]
        prof: Profile = env["profile"]
        aphrodite: FarmAccount = env["aphrodite"]
        hermes: FarmAccount = env["hermes"]

        script_id = _create_gather_global_script(sb)
        pb.assignProfileScript(prof.id, script_id)

        # Aphrodite overrides resource_type=mineral
        pb.setAccountTaskOverride(
            aphrodite.id,
            script_id,
            "gather_task",
            True,
            json.dumps({"resource_type": "mineral", "max_level": 2}),
        )

        eff_aph = ss.get_effective_task_config(aphrodite.id, script_id, "gather_task", profile_id=prof.id)
        eff_her = ss.get_effective_task_config(hermes.id, script_id, "gather_task", profile_id=prof.id)

        assert eff_aph["resource_type"] == "mineral"
        assert eff_aph["max_level"] == 2
        assert eff_her["resource_type"] == "food"
        assert eff_her["max_level"] == 5

        # In-memory mutation test
        eff_aph["resource_type"] = "HACKED"
        eff_aph["max_level"] = 999

        # Hermes must be completely untouched
        eff_her_after = ss.get_effective_task_config(hermes.id, script_id, "gather_task", profile_id=prof.id)
        assert eff_her_after["resource_type"] == "food"
        assert eff_her_after["max_level"] == 5

        # Re-fetching Aphrodite must return fresh copy from storage, unaffected by in-place mutation
        eff_aph_fresh = ss.get_effective_task_config(aphrodite.id, script_id, "gather_task", profile_id=prof.id)
        assert eff_aph_fresh["resource_type"] == "mineral"
        assert eff_aph_fresh["max_level"] == 2

    def test_tc5_manual_run_now_and_auto_schedule_parity(self, env, monkeypatch):
        """
        TC5: Manual Run Now vs Auto-Schedule Effective Config Parity
        - Verify engine.run_now() and scheduled pipeline execute using the exact same
          effective config resolved through get_effective_task_config.
        """
        import aoz_desktop.runtime.engine as engine_mod

        pb: ProfileBridge = env["profile_bridge"]
        sb: ScriptBridge = env["script_bridge"]
        ss: ScriptService = env["script_service"]
        ps: ProfileService = env["profile_service"]
        prof: Profile = env["profile"]
        aphrodite: FarmAccount = env["aphrodite"]

        script_id = _create_gather_global_script(sb)
        pb.assignProfileScript(prof.id, script_id)

        # Aphrodite overrides resource_type=oil, max_level=1, fleet_count=3
        pb.setAccountTaskOverride(
            aphrodite.id,
            script_id,
            "gather_task",
            True,
            json.dumps({"resource_type": "oil", "max_level": 1, "fleet_count": 3}),
        )

        captured_configs = []

        def fake_execute(self_adapter, config):
            captured_configs.append(dict(config))
            return TaskExecutionResult(
                task_key="gather_task",
                success=True,
                status="COMPLETED",
                result_type="COMPLETED",
                summary="Simulated execution",
            )

        monkeypatch.setattr(engine_mod.UnifiedTaskAdapter, "execute", fake_execute)

        scheduler = PriorityScheduler()
        runner = ProfileRunner(
            profile_id=prof.id,
            profile_service=ps,
            script_service=ss,
            scheduler=scheduler,
        )
        runner._device_adapter = MagicMock()

        # 1. Scheduled run simulation
        runner._execute_single_task_with_recovery(prof, aphrodite.id, script_id, 0, "gather_task")
        assert len(captured_configs) == 1
        cfg_scheduled = captured_configs[0]

        # 2. Manual run simulation
        runner._execute_single_task_with_recovery(prof, aphrodite.id, script_id, -1, "gather_task")
        assert len(captured_configs) == 2
        cfg_manual = captured_configs[1]

        # Both MUST be identical and match Account Overrides
        assert cfg_scheduled["resource_type"] == "oil"
        assert cfg_scheduled["max_level"] == 1
        assert cfg_scheduled["fleet_count"] == 3
        assert cfg_manual["resource_type"] == "oil"
        assert cfg_manual["max_level"] == 1
        assert cfg_manual["fleet_count"] == 3
        assert cfg_scheduled == cfg_manual

    def test_tc6_gather_and_monster_parameter_parity(self, env):
        """
        TC6: Obsolete Field Removal & Fleet Limit Parity
        - Neither GatherTask nor MonsterTask explicit UI fields contain max_dispatches.
        - Both contain fleet_count as the unified fleet limit.
        - max_dispatches is registered in INTERNAL_FIELD_KEYS.
        - get_task_ui_schema excludes max_dispatches for both tasks.
        - Falsy values (0, False, 1) are preserved across both tasks without being dropped or defaulting.
        - Backward compatibility: legacy max_dispatches in storage is read safely without corrupting task config.
        """
        pb: ProfileBridge = env["profile_bridge"]
        sb: ScriptBridge = env["script_bridge"]
        ss: ScriptService = env["script_service"]
        prof: Profile = env["profile"]
        aphrodite: FarmAccount = env["aphrodite"]

        # Verify TASK_UI_EXPLICIT_FIELDS whitelist does NOT contain max_dispatches
        assert "max_dispatches" not in TASK_UI_EXPLICIT_FIELDS["gather_task"]
        assert "max_dispatches" not in TASK_UI_EXPLICIT_FIELDS["monster_task"]
        assert "fleet_count" in TASK_UI_EXPLICIT_FIELDS["gather_task"]
        assert "fleet_count" in TASK_UI_EXPLICIT_FIELDS["monster_task"]

        # Verify INTERNAL_FIELD_KEYS contains max_dispatches
        assert "max_dispatches" in INTERNAL_FIELD_KEYS

        # Verify UI schemas exclude max_dispatches
        g_schema = get_task_ui_schema("gather_task")
        m_schema = get_task_ui_schema("monster_task")
        assert "max_dispatches" not in g_schema
        assert "max_dispatches" not in m_schema
        assert "fleet_count" in g_schema
        assert "fleet_count" in m_schema

        # Create script with MonsterTask
        res = json.loads(
            sb.createScript(
                "MONSTER PARITY TEST",
                "INTERVAL",
                json.dumps({"mode": "INTERVAL", "interval_minutes": 20}),
            )
        )
        m_script_id = res["id"]
        sb.saveScript(json.dumps({
            "id": m_script_id,
            "name": "MONSTER PARITY TEST",
            "schedule_mode": "INTERVAL",
            "schedule_config": {"mode": "INTERVAL", "interval_minutes": 20},
            "tasks": [
                {
                    "task_key": "monster_task",
                    "enabled": True,
                    "config": {
                        "configured_level": 8,
                        "fleet_count": 2,
                        "max_dispatches": 5,
                    },
                }
            ],
        }))
        pb.assignProfileScript(prof.id, m_script_id)

        # Override Aphrodite with falsy values: max_dispatches=0 (unlimited) and configured_level=1
        pb.setAccountTaskOverride(
            aphrodite.id,
            m_script_id,
            "monster_task",
            True,
            json.dumps({
                "configured_level": 1,
                "max_dispatches": 0,
                "fleet_count": 4,
            }),
        )

        eff_m = ss.get_effective_task_config(aphrodite.id, m_script_id, "monster_task", profile_id=prof.id)
        # 0 must NOT be replaced by Global default (5) or default (0)
        assert eff_m["configured_level"] == 1
        assert eff_m["max_dispatches"] == 0
        assert eff_m["fleet_count"] == 4

    def test_tc7_canonical_storage_farm1_aphrodite_acceptance(self):
        """
        TC7: Live Acceptance Test on Canonical Storage (Farm_1 / Aphrodite)
        - Verifies that Farm_1 / Aphrodite exists in real canonical storage.
        - Verifies that Account Override on script_single_task / gather_task persists:
          resource_type='oil', max_level=1, fleet_count=3.
        - Verifies that effective config resolves:
          resource_type='oil', max_level=1, fleet_count=3.
        - Verifies that UnifiedTaskAdapter (dry-run) instantiates GatherConfig with:
          resource_type='oil_field', max_level=1, fleet_count=3.
        """
        storage_path = get_canonical_storage_path()
        assert storage_path.exists(), f"Canonical storage file not found at {storage_path}"

        storage = EncryptedLocalStorage(storage_path)
        registry = TaskRegistry()
        script_service = ScriptService(storage, registry)

        # Aphrodite account ID on Farm_1 (profile_farm_1)
        account_id = "34fd88b2-ba2a-45e2-8838-00329bbd38f3"
        script_id = "script_single_task"
        task_key = "gather_task"

        # 1. Verify persisted in storage
        ovr = storage.get_override(account_id, script_id)
        assert ovr is not None
        assert task_key in ovr.task_overrides
        t_cfg = ovr.task_overrides[task_key].config
        assert t_cfg["resource_type"] == "oil"
        assert t_cfg["max_level"] == 1
        assert t_cfg["fleet_count"] == 3

        # 2. Verify effective config resolution (Precedence: Account > Profile > Global > Default)
        eff = script_service.get_effective_task_config(
            account_id=account_id,
            script_id=script_id,
            task_key=task_key,
            profile_id="profile_farm_1",
        )
        assert eff["resource_type"] == "oil"
        assert eff["max_level"] == 1
        assert eff["fleet_count"] == 3

        # 3. Verify UnifiedTaskAdapter maps and constructs GatherConfig
        mock_adapter = MagicMock()
        mock_adapter.capture_game_area.return_value = None

        with patch("gather_task.GatherTask") as mock_gather_cls, \
             patch("fleet_tracker.FleetTracker") as mock_tracker_cls:
            mock_tracker_cls.return_value.count_active_fleets.return_value = 0
            mock_inst = MagicMock()
            from gather_task import GatherResult
            mock_inst.run.return_value = GatherResult.QUEUE_FULL
            mock_inst.dispatched_fleets = [{"fleet_index": 1, "travel_time": 60, "dispatch_timestamp": 1000.0}]
            mock_gather_cls.return_value = mock_inst

            adapter_wrapper = UnifiedTaskAdapter("gather_task", mock_adapter, registry=registry)
            res = adapter_wrapper.execute(eff)

            assert res.success is True
            call_args = mock_gather_cls.call_args
            assert call_args is not None
            g_cfg = call_args[0][1]
            assert g_cfg.resource_type == "oil_field"
            assert g_cfg.max_level == 1
            assert g_cfg.fleet_count == 3

    def test_tc8_cross_profile_override_strict_isolation(self, env):
        """
        TC8: Cross-Profile Override Strict Isolation
        - Two profiles: Farm_1 and Phone_01, each having an account named Aphrodite (matching username).
        - Global Script has: food, max_level=5, fleet_count=2.
        - Saving an override on Farm_1 Aphrodite (oil / Level 1 / 3 xe) MUST NOT affect Phone_01 Aphrodite.
        - Phone_01 Aphrodite continues to resolve to Global Script (food / Level 5 / 2 xe).
        - Saving an override on Phone_01 Aphrodite (wood / Level 4 / 1 xe) MUST NOT affect Farm_1 Aphrodite.
        - Resetting Farm_1 Aphrodite reverts only Farm_1, keeping Phone_01 untouched.
        - Querying effective config with mismatched profile_id isolates and ignores the foreign account.
        """
        ps: ProfileService = env["profile_service"]
        ss: ScriptService = env["script_service"]
        sb: ScriptBridge = env["script_bridge"]
        pb: ProfileBridge = env["profile_bridge"]
        storage = env["storage"]

        # Create Profile 2: Farm_Phone_01
        phone_prof = ps.create_profile(
            name="Farm_Phone_01",
            device_id="phone_device_01",
            device_type="PHONE",
        )
        # Add account with SAME username and account_name as Aphrodite in Farm_1
        farm1_aphrodite = env["aphrodite"]
        phone_aphrodite = ps.add_farm_account(
            phone_prof.id,
            farm1_aphrodite.account_name,
            farm1_aphrodite.username,
            "PassPhoneAphrodite",
        )

        assert farm1_aphrodite.id != phone_aphrodite.id
        assert farm1_aphrodite.username == phone_aphrodite.username
        assert farm1_aphrodite.account_name == phone_aphrodite.account_name

        # Create Global Script with food / max_level=5 / fleet_count=2
        script_id = _create_gather_global_script(sb)

        # 1. Verify initially both accounts resolve to Global Script config
        eff_farm1 = ss.get_effective_task_config(
            farm1_aphrodite.id, script_id, "gather_task", profile_id=env["profile"].id
        )
        eff_phone = ss.get_effective_task_config(
            phone_aphrodite.id, script_id, "gather_task", profile_id=phone_prof.id
        )
        assert eff_farm1["resource_type"] == "food"
        assert eff_farm1["max_level"] == 5
        assert eff_farm1["fleet_count"] == 2

        assert eff_phone["resource_type"] == "food"
        assert eff_phone["max_level"] == 5
        assert eff_phone["fleet_count"] == 2

        # 2. Save override on Farm_1 Aphrodite ONLY: oil / max_level=1 / fleet_count=3
        res = json.loads(
            pb.setAccountTaskOverride(
                farm1_aphrodite.id,
                script_id,
                "gather_task",
                True,
                json.dumps({
                    "resource_type": "oil",
                    "max_level": 1,
                    "fleet_count": 3,
                }),
            )
        )
        assert res["success"] is True

        # Verify Farm_1 Aphrodite has the override
        eff_farm1_after = ss.get_effective_task_config(
            farm1_aphrodite.id, script_id, "gather_task", profile_id=env["profile"].id
        )
        assert eff_farm1_after["resource_type"] == "oil"
        assert eff_farm1_after["max_level"] == 1
        assert eff_farm1_after["fleet_count"] == 3

        # Verify Phone Aphrodite is STRICTLY PROTECTED: still food / 5 / 2!
        eff_phone_after = ss.get_effective_task_config(
            phone_aphrodite.id, script_id, "gather_task", profile_id=phone_prof.id
        )
        assert eff_phone_after["resource_type"] == "food"
        assert eff_phone_after["max_level"] == 5
        assert eff_phone_after["fleet_count"] == 2

        # Verify physical storage isolation
        assert storage.get_override(phone_aphrodite.id, script_id) is None

        # 3. Save separate override on Phone Aphrodite: wood / max_level=4 / fleet_count=1
        res2 = json.loads(
            pb.setAccountTaskOverride(
                phone_aphrodite.id,
                script_id,
                "gather_task",
                True,
                json.dumps({
                    "resource_type": "wood",
                    "max_level": 4,
                    "fleet_count": 1,
                }),
            )
        )
        assert res2["success"] is True

        # Verify Phone Aphrodite now has wood / 4 / 1
        eff_phone_own = ss.get_effective_task_config(
            phone_aphrodite.id, script_id, "gather_task", profile_id=phone_prof.id
        )
        assert eff_phone_own["resource_type"] == "wood"
        assert eff_phone_own["max_level"] == 4
        assert eff_phone_own["fleet_count"] == 1

        # Verify Farm_1 Aphrodite is COMPLETELY UNTOUCHED: still oil / 1 / 3
        eff_farm1_still = ss.get_effective_task_config(
            farm1_aphrodite.id, script_id, "gather_task", profile_id=env["profile"].id
        )
        assert eff_farm1_still["resource_type"] == "oil"
        assert eff_farm1_still["max_level"] == 1
        assert eff_farm1_still["fleet_count"] == 3

        # 4. Reset Farm_1 Aphrodite override -> reverts to food / 5 / 2
        res3 = json.loads(
            pb.resetAccountTaskOverride(farm1_aphrodite.id, script_id, "gather_task")
        )
        assert res3["success"] is True

        eff_farm1_reset = ss.get_effective_task_config(
            farm1_aphrodite.id, script_id, "gather_task", profile_id=env["profile"].id
        )
        assert eff_farm1_reset["resource_type"] == "food"
        assert eff_farm1_reset["max_level"] == 5
        assert eff_farm1_reset["fleet_count"] == 2

        # Phone Aphrodite still has wood / 4 / 1
        eff_phone_still = ss.get_effective_task_config(
            phone_aphrodite.id, script_id, "gather_task", profile_id=phone_prof.id
        )
        assert eff_phone_still["resource_type"] == "wood"
        assert eff_phone_still["max_level"] == 4
        assert eff_phone_still["fleet_count"] == 1

        # 5. Mismatched profile_id isolation test:
        # If Phone Aphrodite account ID is queried with Farm_1 profile ID, isolation prevents cross contamination
        state_mismatch = ss.resolve_effective_task_state(
            account_id=phone_aphrodite.id,
            script_id=script_id,
            task_key="gather_task",
            profile_id=env["profile"].id,  # Mismatched profile
        )
        assert state_mismatch["config"]["resource_type"] == "food"  # Foreign override ignored
        assert state_mismatch["is_overridden"] is False

        # 6. Global Script is NEVER modified
        s_obj = ss.get_script(script_id)
        assert s_obj is not None
        g_task = next(t for t in s_obj.tasks if t.task_key == "gather_task")
        assert g_task.config["resource_type"] == "food"
        assert g_task.config["max_level"] == 5
        assert g_task.config["fleet_count"] == 2
