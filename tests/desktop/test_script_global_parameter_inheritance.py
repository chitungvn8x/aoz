"""
Test Suite for Global Script Parameter Inheritance and 4-Tier Precedence Contract.

Verifies the canonical 4-tier parameter precedence order across Service, Bridge, UI, and Runtime:
  Tier 1: Account Explicit Override
  Tier 2: Profile Explicit Override
  Tier 3: Script Global Configuration
  Tier 4: Validated Task Default

Covers all 9 mandatory verification scenarios using isolated tmp_path storage fixtures:
1. Create a Script Global with non-default task parameters (monster_task: configured_level=8, max_dispatches=1, fleet_count=2, use_preset=True).
2. Assign that Script to a Profile (profile_farm_1) -> Profile inherits Global parameters.
3. Account under that Profile without explicit override (Hermes) -> inherits Global parameters (configured_level=8, max_dispatches=1, etc.), NOT task defaults (configured_level=1, max_dispatches=0).
4. Assign Script directly to an Account without override -> inherits Global parameters (override_config == {}, has_config_override is False).
5. Update a parameter in Script Global (configured_level: 8 -> 10) -> all un-overridden Profiles and Accounts immediately reflect configured_level=10.
6. Set an Account explicit override on a single key (max_dispatches=2) -> configured_level remains inherited from Global (10) while max_dispatches is overridden (2); updating Global configured_level: 10 -> 9 updates Account's effective configured_level to 9 while preserving max_dispatches=2.
7. Reset Account task override (resetAccountTaskOverride) -> Account reverts to inheriting Global/Profile parameters (max_dispatches=1, has_config_override=False, badge_source='Kế thừa Kịch bản').
8. Profile-level task override (setProfileTaskOverride) -> overrides Script Global for all accounts in Profile unless Account has explicit override; resetProfileTaskOverride reverts to Script Global.
9. Runtime ProfileRunner._execute_single_task_with_recovery passes the exact effective config (get_effective_task_config) into UnifiedTaskAdapter.execute.
"""
from __future__ import annotations

import json
import threading
from unittest.mock import MagicMock
import pytest

from aoz_desktop.bridge.aoz_bridge import ProfileBridge, ScriptBridge
from aoz_desktop.core.models import (
    SavedScript,
    ScriptTaskItem,
    Profile,
    FarmAccount,
)
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_adapter import TaskExecutionResult
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.runtime.engine import ProfileRunner
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService


@pytest.fixture
def isolated_env(tmp_path):
    storage_path = str(tmp_path / "isolated_inheritance_store.json")
    storage = EncryptedLocalStorage(storage_path=storage_path, machine_id="test-inheritance-machine")
    registry = TaskRegistry()
    profile_service = ProfileService(storage)
    script_service = ScriptService(storage, registry)
    profile_bridge = ProfileBridge(profile_service, script_service)
    script_bridge = ScriptBridge(script_service)

    # Create Profile Farm_1 and two accounts: Aphrodite & Hermes
    profile_farm_1 = profile_service.create_profile(
        name="Farm_1",
        device_id="emulator-5554",
        device_type="LDPLAYER",
    )
    aphrodite = profile_service.add_farm_account(
        profile_farm_1.id, "Aphrodite", "aphrodite@aoz.local", "SecretAphrodite"
    )
    hermes = profile_service.add_farm_account(
        profile_farm_1.id, "Hermes", "hermes@aoz.local", "SecretHermes"
    )

    return {
        "storage": storage,
        "registry": registry,
        "profile_service": profile_service,
        "script_service": script_service,
        "profile_bridge": profile_bridge,
        "script_bridge": script_bridge,
        "profile": profile_farm_1,
        "aphrodite": aphrodite,
        "hermes": hermes,
    }


def _create_monster_global_script(script_service: ScriptService, script_bridge: ScriptBridge) -> str:
    """Create Script Global with non-default monster_task parameters via ScriptBridge."""
    create_res = json.loads(
        script_bridge.createScript(
            "MONSTER GLOBAL INHERITANCE TEST",
            "INTERVAL",
            json.dumps({"mode": "INTERVAL", "interval_minutes": 30}),
        )
    )
    assert create_res["success"] is True
    script_id = create_res["id"]

    payload = {
        "id": script_id,
        "name": "MONSTER GLOBAL INHERITANCE TEST",
        "schedule_mode": "INTERVAL",
        "schedule_config": {"mode": "INTERVAL", "interval_minutes": 30},
        "tasks": [
            {
                "task_key": "monster_task",
                "enabled": True,
                "custom_schedule": None,
                "config": {
                    "configured_level": 8,
                    "max_dispatches": 1,
                    "fleet_count": 2,
                    "search_only": False,
                    "use_preset": True,
                    "override_preset": True,
                },
            }
        ],
    }
    res = json.loads(script_bridge.saveScript(json.dumps(payload)))
    assert res["success"] is True
    return res["id"]


class TestGlobalScriptParameterInheritance:
    def test_scenario_1_2_3_script_to_profile_to_account_inheritance(self, isolated_env):
        """
        Scenarios 1, 2, 3:
        - Create Script Global with configured_level=8, max_dispatches=1, fleet_count=2, use_preset=True.
        - Assign Script to Profile -> Profile inherits Global parameters.
        - Account under Profile without explicit override (Hermes) -> inherits Global parameters, NOT task defaults.
        """
        pb: ProfileBridge = isolated_env["profile_bridge"]
        sb: ScriptBridge = isolated_env["script_bridge"]
        ss: ScriptService = isolated_env["script_service"]
        prof: Profile = isolated_env["profile"]
        hermes: FarmAccount = isolated_env["hermes"]

        # 1. Create Script Global
        script_id = _create_monster_global_script(ss, sb)
        script_data = json.loads(sb.getScript(script_id))
        assert script_data["tasks"][0]["config"]["configured_level"] == 8
        assert script_data["tasks"][0]["config"]["max_dispatches"] == 1
        assert script_data["tasks"][0]["config"]["fleet_count"] == 2
        assert script_data["tasks"][0]["config"]["use_preset"] is True

        # 2. Assign Script to Profile
        assign_res = json.loads(pb.assignProfileScript(prof.id, script_id))
        assert assign_res["success"] is True

        prof_data = json.loads(pb.getProfile(prof.id))
        prof_scripts = prof_data["profile_scripts"]
        assert len(prof_scripts) == 1
        prof_monster_task = next(t for t in prof_scripts[0]["tasks"] if t["task_key"] == "monster_task")
        assert prof_monster_task["config"]["configured_level"] == 8
        assert prof_monster_task["config"]["max_dispatches"] == 1
        assert prof_monster_task["config"]["fleet_count"] == 2
        assert prof_monster_task["config"]["use_preset"] is True
        assert prof_monster_task["has_config_override"] is False
        assert prof_monster_task["badge_source"] == "K\u1ebf th\u1eeba K\u1ecbch b\u1ea3n"

        # 3. Account under Profile without explicit override (Hermes) inherits Global parameters
        eff = json.loads(pb.getAccountEffectiveScripts(prof.id, hermes.id))
        assert eff["success"] is True
        hermes_script = next(s for s in eff["scripts"] if s["script_id"] == script_id)
        hermes_task = next(t for t in hermes_script["tasks"] if t["task_key"] == "monster_task")

        assert hermes_task["config"]["configured_level"] == 8
        assert hermes_task["config"]["max_dispatches"] == 1
        assert hermes_task["config"]["fleet_count"] == 2
        assert hermes_task["config"]["use_preset"] is True
        assert hermes_task["override_config"] == {}
        assert hermes_task["has_config_override"] is False
        assert hermes_task["source"] == "SCRIPT"
        assert hermes_task["badge_source"] == "K\u1ebf th\u1eeba K\u1ecbch b\u1ea3n"

        # Service-level runtime resolution matches Bridge 100%
        runtime_cfg = ss.get_effective_task_config(hermes.id, script_id, "monster_task", profile_id=prof.id)
        assert runtime_cfg == hermes_task["config"]
        assert runtime_cfg["configured_level"] == 8
        assert runtime_cfg["max_dispatches"] == 1

    def test_scenario_4_direct_account_assignment_inherits_global_parameters(self, isolated_env):
        """
        Scenario 4:
        - Assign Script directly to an Account without override -> inherits Global parameters.
        """
        pb: ProfileBridge = isolated_env["profile_bridge"]
        sb: ScriptBridge = isolated_env["script_bridge"]
        ss: ScriptService = isolated_env["script_service"]
        prof: Profile = isolated_env["profile"]
        aphrodite: FarmAccount = isolated_env["aphrodite"]

        script_id = _create_monster_global_script(ss, sb)

        # Assign directly to Aphrodite (not assigned to Profile)
        res = json.loads(pb.assignAccountScript(aphrodite.id, script_id))
        assert res["success"] is True

        eff = json.loads(pb.getAccountEffectiveScripts(prof.id, aphrodite.id))
        s_item = next(s for s in eff["scripts"] if s["script_id"] == script_id)
        assert s_item["is_inherited"] is False
        assert s_item["origin_badge"] == "Ri\u00eang t\u00e0i kho\u1ea3n"

        t_item = next(t for t in s_item["tasks"] if t["task_key"] == "monster_task")
        assert t_item["config"]["configured_level"] == 8
        assert t_item["config"]["max_dispatches"] == 1
        assert t_item["config"]["fleet_count"] == 2
        assert t_item["config"]["use_preset"] is True
        assert t_item["override_config"] == {}
        assert t_item["has_config_override"] is False
        assert t_item["badge_source"] == "K\u1ebf th\u1eeba K\u1ecbch b\u1ea3n"

    def test_scenario_5_6_7_live_global_propagation_partial_override_and_reset(self, isolated_env):
        """
        Scenarios 5, 6, 7:
        - Scenario 5: Update Global parameter (configured_level: 8 -> 10) -> all un-overridden Profiles & Accounts immediately reflect 10.
        - Scenario 6: Set Account explicit override on a single key (max_dispatches=2) -> configured_level remains inherited from Global (10) while max_dispatches is 2; updating Global configured_level: 10 -> 9 updates Account's effective configured_level to 9 while preserving max_dispatches=2.
        - Scenario 7: Reset Account task override -> Account reverts to inheriting Global parameters (max_dispatches=1, configured_level=9).
        """
        pb: ProfileBridge = isolated_env["profile_bridge"]
        sb: ScriptBridge = isolated_env["script_bridge"]
        ss: ScriptService = isolated_env["script_service"]
        prof: Profile = isolated_env["profile"]
        aphrodite: FarmAccount = isolated_env["aphrodite"]
        hermes: FarmAccount = isolated_env["hermes"]

        script_id = _create_monster_global_script(ss, sb)
        pb.assignProfileScript(prof.id, script_id)

        # Scenario 5: Update Global configured_level from 8 -> 10
        updated_payload = {
            "id": script_id,
            "name": "MONSTER GLOBAL INHERITANCE TEST",
            "schedule_mode": "INTERVAL",
            "schedule_config": {"mode": "INTERVAL", "interval_minutes": 30},
            "tasks": [
                {
                    "task_key": "monster_task",
                    "enabled": True,
                    "custom_schedule": None,
                    "config": {
                        "configured_level": 10,
                        "max_dispatches": 1,
                        "fleet_count": 2,
                        "search_only": False,
                        "use_preset": True,
                        "override_preset": True,
                    },
                }
            ],
        }
        assert json.loads(sb.saveScript(json.dumps(updated_payload)))["success"] is True

        # Both Profile and Accounts immediately reflect configured_level=10
        prof_data = json.loads(pb.getProfile(prof.id))
        assert prof_data["profile_scripts"][0]["tasks"][0]["config"]["configured_level"] == 10

        for acc in (aphrodite, hermes):
            eff = json.loads(pb.getAccountEffectiveScripts(prof.id, acc.id))
            t_cfg = eff["scripts"][0]["tasks"][0]["config"]
            assert t_cfg["configured_level"] == 10
            assert t_cfg["max_dispatches"] == 1
            assert ss.get_effective_task_config(acc.id, script_id, "monster_task", profile_id=prof.id)["configured_level"] == 10

        # Scenario 6: Aphrodite overrides ONLY max_dispatches=2
        ovr_res = json.loads(
            pb.setAccountTaskOverride(
                aphrodite.id,
                script_id,
                "monster_task",
                True,
                json.dumps({"max_dispatches": 2}),
            )
        )
        assert ovr_res["success"] is True

        eff_aph = json.loads(pb.getAccountEffectiveScripts(prof.id, aphrodite.id))
        t_aph = eff_aph["scripts"][0]["tasks"][0]
        assert t_aph["config"]["configured_level"] == 10  # still inherited from Global!
        assert t_aph["config"]["max_dispatches"] == 2     # overridden on Account!
        assert t_aph["override_config"] == {"max_dispatches": 2}
        assert t_aph["has_config_override"] is True
        assert t_aph["badge_source"] == "T\u00f9y ch\u1ec9nh"

        # Now update Global configured_level from 10 -> 9
        updated_payload["tasks"][0]["config"]["configured_level"] = 9
        assert json.loads(sb.saveScript(json.dumps(updated_payload)))["success"] is True

        # Aphrodite gets new Global configured_level=9 while keeping max_dispatches=2!
        eff_aph_after = json.loads(pb.getAccountEffectiveScripts(prof.id, aphrodite.id))
        t_aph_after = eff_aph_after["scripts"][0]["tasks"][0]
        assert t_aph_after["config"]["configured_level"] == 9
        assert t_aph_after["config"]["max_dispatches"] == 2
        assert ss.get_effective_task_config(aphrodite.id, script_id, "monster_task", profile_id=prof.id)["configured_level"] == 9
        assert ss.get_effective_task_config(aphrodite.id, script_id, "monster_task", profile_id=prof.id)["max_dispatches"] == 2

        # Scenario 7: Reset Aphrodite task override -> reverts to Global (max_dispatches=1, configured_level=9)
        reset_res = json.loads(pb.resetAccountTaskOverride(aphrodite.id, script_id, "monster_task"))
        assert reset_res["success"] is True

        eff_aph_reset = json.loads(pb.getAccountEffectiveScripts(prof.id, aphrodite.id))
        t_aph_reset = eff_aph_reset["scripts"][0]["tasks"][0]
        assert t_aph_reset["config"]["configured_level"] == 9
        assert t_aph_reset["config"]["max_dispatches"] == 1
        assert t_aph_reset["override_config"] == {}
        assert t_aph_reset["has_config_override"] is False
        assert t_aph_reset["badge_source"] == "K\u1ebf th\u1eeba K\u1ecbch b\u1ea3n"

    def test_scenario_8_four_tier_precedence_with_profile_task_override(self, isolated_env):
        """
        Scenario 8:
        - Verify full 4-tier precedence:
          Account Explicit Override > Profile Explicit Override > Script Global Config > Task Default.
        """
        pb: ProfileBridge = isolated_env["profile_bridge"]
        sb: ScriptBridge = isolated_env["script_bridge"]
        ss: ScriptService = isolated_env["script_service"]
        prof: Profile = isolated_env["profile"]
        aphrodite: FarmAccount = isolated_env["aphrodite"]
        hermes: FarmAccount = isolated_env["hermes"]

        script_id = _create_monster_global_script(ss, sb)
        pb.assignProfileScript(prof.id, script_id)

        # Tier 2: Set Profile-level task override (configured_level=12, fleet_count=3)
        prof_ovr_res = json.loads(
            pb.setProfileTaskOverride(
                prof.id,
                script_id,
                "monster_task",
                True,
                json.dumps({"configured_level": 12, "fleet_count": 3}),
            )
        )
        assert prof_ovr_res["success"] is True

        # Hermes (no Account override) inherits Profile override (12, fleet_count=3) + Script Global (max_dispatches=1) + Default (march_timeout=120)
        eff_hermes = json.loads(pb.getAccountEffectiveScripts(prof.id, hermes.id))
        t_hermes = eff_hermes["scripts"][0]["tasks"][0]
        assert t_hermes["config"]["configured_level"] == 12
        assert t_hermes["config"]["fleet_count"] == 3
        assert t_hermes["config"]["max_dispatches"] == 1
        assert t_hermes["config"]["march_timeout"] == 120
        assert t_hermes["source"] == "PROFILE"
        assert t_hermes["badge_source"] == "K\u1ebf th\u1eeba Profile"

        # Tier 1: Aphrodite sets Account override on configured_level=15
        pb.setAccountTaskOverride(
            aphrodite.id,
            script_id,
            "monster_task",
            True,
            json.dumps({"configured_level": 15}),
        )
        eff_aph = json.loads(pb.getAccountEffectiveScripts(prof.id, aphrodite.id))
        t_aph = eff_aph["scripts"][0]["tasks"][0]
        assert t_aph["config"]["configured_level"] == 15  # Tier 1: Account Override
        assert t_aph["config"]["fleet_count"] == 3        # Tier 2: Profile Override
        assert t_aph["config"]["max_dispatches"] == 1     # Tier 3: Script Global
        assert t_aph["config"]["march_timeout"] == 120    # Tier 4: Task Default
        assert t_aph["source"] == "ACCOUNT"
        assert t_aph["badge_source"] == "T\u00f9y ch\u1ec9nh"

        # Reset Profile task override -> Hermes reverts to Script Global (configured_level=8, fleet_count=2)
        assert json.loads(pb.resetProfileTaskOverride(prof.id, script_id, "monster_task"))["success"] is True
        eff_hermes_after = json.loads(pb.getAccountEffectiveScripts(prof.id, hermes.id))
        t_hermes_after = eff_hermes_after["scripts"][0]["tasks"][0]
        assert t_hermes_after["config"]["configured_level"] == 8
        assert t_hermes_after["config"]["fleet_count"] == 2
        assert t_hermes_after["badge_source"] == "K\u1ebf th\u1eeba K\u1ecbch b\u1ea3n"

    def test_scenario_9_runtime_profile_runner_receives_exact_effective_config(self, isolated_env, monkeypatch):
        """
        Scenario 9:
        - Runtime ProfileRunner._execute_single_task_with_recovery resolves and passes the exact
          effective config (get_effective_task_config with profile_id) to UnifiedTaskAdapter.execute.
        """
        import aoz_desktop.runtime.engine as engine_mod

        pb: ProfileBridge = isolated_env["profile_bridge"]
        sb: ScriptBridge = isolated_env["script_bridge"]
        ss: ScriptService = isolated_env["script_service"]
        ps: ProfileService = isolated_env["profile_service"]
        prof: Profile = isolated_env["profile"]
        aphrodite: FarmAccount = isolated_env["aphrodite"]
        hermes: FarmAccount = isolated_env["hermes"]

        script_id = _create_monster_global_script(ss, sb)
        pb.assignProfileScript(prof.id, script_id)

        # Aphrodite overrides max_dispatches=2; Hermes has no overrides (inherits Global max_dispatches=1, configured_level=8)
        pb.setAccountTaskOverride(
            aphrodite.id,
            script_id,
            "monster_task",
            True,
            json.dumps({"max_dispatches": 2}),
        )

        captured_configs = []

        def fake_execute(self_adapter, config):
            captured_configs.append(dict(config))
            return TaskExecutionResult(
                task_key="monster_task",
                success=True,
                status="COMPLETED",
                result_type="COMPLETED",
                summary="Simulated success",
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

        # Execute for Hermes (un-overridden -> must receive Global configured_level=8, max_dispatches=1)
        runner._execute_single_task_with_recovery(
            prof, hermes.id, script_id, 0, "monster_task"
        )
        assert len(captured_configs) == 1
        assert captured_configs[0]["configured_level"] == 8
        assert captured_configs[0]["max_dispatches"] == 1
        assert captured_configs[0]["fleet_count"] == 2
        assert captured_configs[0]["use_preset"] is True

        # Execute for Aphrodite (partial override -> must receive Global configured_level=8 + Account max_dispatches=2)
        runner._execute_single_task_with_recovery(
            prof, aphrodite.id, script_id, 0, "monster_task"
        )
        assert len(captured_configs) == 2
        assert captured_configs[1]["configured_level"] == 8
        assert captured_configs[1]["max_dispatches"] == 2
        assert captured_configs[1]["fleet_count"] == 2
        assert captured_configs[1]["use_preset"] is True