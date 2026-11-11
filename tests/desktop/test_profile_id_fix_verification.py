"""
Verification Test Suite for Profile ID Resolution & Strict Target Account Fix.
Covers all acceptance criteria specified in TASK FIX-PROFILE-ID-AND-TARGET-ACCOUNT-001.
"""
import copy
import time
from unittest.mock import MagicMock
import pytest

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.core.models import (
    Profile,
    FarmAccount,
    SavedScript,
    ScriptTaskItem,
    TaskConfigOverride,
    AccountScriptOverride,
)
from aoz_desktop.runtime.engine import ExecutionEngine
from gather_scheduler import parse_time_to_seconds


@pytest.fixture
def test_setup(tmp_path):
    storage_path = str(tmp_path / "test_store.json")
    storage = EncryptedLocalStorage(storage_path=storage_path, machine_id="test-machine")
    registry = TaskRegistry()
    profile_service = ProfileService(storage)
    script_service = ScriptService(storage, registry)

    # Create Profile Farm_1
    prof1 = profile_service.create_profile(
        name="Profile 01",
        device_id="emulator-5554",
        device_type="LDPLAYER",
    )
    # Give it id='profile_farm_1' for exact match with production
    prof1.id = "profile_farm_1"
    storage.save_profile(prof1)

    # Create Farm_Phone_01 for cross-profile test
    prof2 = profile_service.create_profile(
        name="Farm_Phone_01",
        device_id="246928cdd11c7ece",
        device_type="PHONE",
    )
    prof2.id = "profile_farm_phone_01"
    storage.save_profile(prof2)

    # Create Accounts
    aphrodite = FarmAccount(
        id="34fd88b2-ba2a-45e2-8838-00329bbd38f3",
        profile_id="profile_farm_1",
        account_name="Aphrodite",
        username="aphrodite",
        encrypted_password="enc",
        is_active=True,
    )
    storage.save_account(aphrodite)

    hermes = FarmAccount(
        id="hermes-uuid-1234",
        profile_id="profile_farm_1",
        account_name="Hermes",
        username="hermes",
        encrypted_password="enc",
        is_active=True,
    )
    storage.save_account(hermes)

    # Create Script with Gather Task default max_level=1
    script = SavedScript(
        id="script_single_task",
        name="Single Task Script",
        schedule_mode="GATHER",
        schedule_config={"mode": "GATHER", "fallback_minutes": 60},
        tasks=[
            ScriptTaskItem(
                task_key="gather_task",
                enabled=True,
                config={"max_level": 1, "resource_type": "food", "fleet_count": 1},
            )
        ],
    )
    storage.save_script(script)

    return {
        "storage": storage,
        "script_service": script_service,
        "profile_service": profile_service,
        "prof1": prof1,
        "prof2": prof2,
        "aphrodite": aphrodite,
        "hermes": hermes,
        "script": script,
    }


def test_normalize_profile_id(test_setup):
    ss: ScriptService = test_setup["script_service"]
    assert ss.normalize_profile_id("Farm_1") == "profile_farm_1"
    assert ss.normalize_profile_id("Profile 01") == "profile_farm_1"
    assert ss.normalize_profile_id("emulator-5554") == "profile_farm_1"
    assert ss.normalize_profile_id("Farm_Phone_01") == "profile_farm_phone_01"
    assert ss.normalize_profile_id("profile_farm_1") == "profile_farm_1"
    assert ss.normalize_profile_id("Unknown_Non_Existent") == "Unknown_Non_Existent"


def test_aphrodite_max_level_2_resolution(test_setup):
    ss: ScriptService = test_setup["script_service"]
    storage = test_setup["storage"]
    aphrodite_id = test_setup["aphrodite"].id

    # Set override max_level = 2 for Aphrodite
    ovr = AccountScriptOverride(
        account_id=aphrodite_id,
        script_id="script_single_task",
        task_overrides={
            "gather_task": TaskConfigOverride(
                enabled=True,
                config={"max_level": 2, "resource_type": "oil", "fleet_count": 3},
            )
        },
    )
    storage.save_override(ovr)

    # 1. Resolve with profile_id='Farm_1'
    res = ss.resolve_effective_task_state(
        account_id=aphrodite_id,
        script_id="script_single_task",
        task_key="gather_task",
        profile_id="Farm_1",
    )
    assert res["config"]["max_level"] == 2
    assert res["config"]["resource_type"] == "oil"
    assert res["config"]["fleet_count"] == 3
    assert res["source"] == "ACCOUNT"

    # 2. Toggle Level 2 -> 1 -> 2
    # Set to 1
    ovr.task_overrides["gather_task"].config["max_level"] = 1
    storage.save_override(ovr)
    res_lvl1 = ss.resolve_effective_task_state(
        account_id=aphrodite_id,
        script_id="script_single_task",
        task_key="gather_task",
        profile_id="Farm_1",
    )
    assert res_lvl1["config"]["max_level"] == 1

    # Set back to 2
    ovr.task_overrides["gather_task"].config["max_level"] = 2
    storage.save_override(ovr)
    res_lvl2 = ss.resolve_effective_task_state(
        account_id=aphrodite_id,
        script_id="script_single_task",
        task_key="gather_task",
        profile_id="Farm_1",
    )
    assert res_lvl2["config"]["max_level"] == 2


def test_hermes_unaffected(test_setup):
    ss: ScriptService = test_setup["script_service"]
    hermes_id = test_setup["hermes"].id
    res = ss.resolve_effective_task_state(
        account_id=hermes_id,
        script_id="script_single_task",
        task_key="gather_task",
        profile_id="Farm_1",
    )
    # Hermes has no override, should resolve Script Global (max_level == 1)
    assert res["config"]["max_level"] == 1
    assert res["source"] == "SCRIPT"


def test_cross_profile_isolation(test_setup):
    ss: ScriptService = test_setup["script_service"]
    storage = test_setup["storage"]
    aphrodite_id = test_setup["aphrodite"].id

    # Set override max_level = 2 for Aphrodite
    ovr = AccountScriptOverride(
        account_id=aphrodite_id,
        script_id="script_single_task",
        task_overrides={
            "gather_task": TaskConfigOverride(
                enabled=True,
                config={"max_level": 2, "resource_type": "oil", "fleet_count": 3},
            )
        },
    )
    storage.save_override(ovr)

    # Calling with Farm_Phone_01 (truly another existing profile)
    res = ss.resolve_effective_task_state(
        account_id=aphrodite_id,
        script_id="script_single_task",
        task_key="gather_task",
        profile_id="Farm_Phone_01",
    )
    # Must NOT inherit Aphrodite's override
    assert res["source"] != "ACCOUNT"
    assert res["config"]["max_level"] != 2


def test_get_effective_script_overrides(test_setup):
    ss: ScriptService = test_setup["script_service"]
    storage = test_setup["storage"]
    aphrodite_id = test_setup["aphrodite"].id

    ovr = AccountScriptOverride(
        account_id=aphrodite_id,
        script_id="script_single_task",
        task_overrides={
            "gather_task": TaskConfigOverride(
                enabled=True,
                config={"max_level": 2, "resource_type": "oil", "fleet_count": 3},
            )
        },
    )
    storage.save_override(ovr)

    overrides = ss.get_effective_script_overrides(
        profile_id="Farm_1",
        account_id=aphrodite_id,
        script_id="script_single_task",
    )
    assert "gather_task" in overrides
    assert overrides["gather_task"]["config"]["max_level"] == 2


def test_engine_run_now_fail_closed(test_setup):
    storage = test_setup["storage"]
    prof1: Profile = test_setup["prof1"]
    ps: ProfileService = test_setup["profile_service"]
    ss: ScriptService = test_setup["script_service"]

    # Clear selected_account_id on profile
    prof1.selected_account_id = None
    storage.save_profile(prof1)

    engine = ExecutionEngine(
        profile_service=ps,
        script_service=ss,
    )

    # Case 1: RunNow with NO account_id and NO selected_account_id -> FAIL-CLOSED
    result = engine.run_now(profile_id=prof1.id, script_id="script_single_task", account_id=None)
    assert result is False, "Expected FAIL-CLOSED (False) when account_id is not specified and selected_account_id is None"

    # Case 2: RunNow with account_id not in profile -> returns False
    result_invalid = engine.run_now(profile_id=prof1.id, script_id="script_single_task", account_id="invalid-account-id")
    assert result_invalid is False

    # Case 3: RunNow with valid account_id -> succeeds
    aphrodite_id = test_setup["aphrodite"].id
    result_valid = engine.run_now(profile_id=prof1.id, script_id="script_single_task", account_id=aphrodite_id)
    assert result_valid is True
    # Verify selected_account_id is synced to Aphrodite
    updated_prof = ps.get_profile(prof1.id)
    assert updated_prof.selected_account_id == aphrodite_id


def test_estimated_gather_time_parsing():
    assert parse_time_to_seconds("00:00:30") == 30
    assert parse_time_to_seconds("00:30:00") == 1800
    assert parse_time_to_seconds("01:00:00") == 3600
