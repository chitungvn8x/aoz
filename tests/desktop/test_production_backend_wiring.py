"""
Comprehensive Production Backend Wiring & Regression Test Suite.

Verifies:
1. TestNoMockDataInProductionHtml: Zero hardcoded mock entities or schedules in index.html, empty states configured.
2. TestFutureTaskDynamicDiscovery: Dynamic task registry extensibility, metadata, schema reflection, bridge serialization.
3. TestScriptCrudPersistence: Cross-session encrypted persistence for scripts, task sequencing, and configs.
4. TestScheduleInheritancePrecedence: 3-tier schedule inheritance (ACCOUNT -> PROFILE -> SCRIPT) and fallback resolution.
5. TestCredentialSecurity: Strict zero plaintext password leakage across all bridges and JSON payloads.
6. TestScriptUsageSafeDelete: Reference-counting protection for scripts in use, safe block vs force delete cascade.
7. TestOfflineAssetIntegrity: Complete offline boot guarantee, zero CDN dependencies, relative local scripts and stylesheets.
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
from typing import Generator
from bs4 import BeautifulSoup
import pytest

from aoz_desktop.core.models import (
    SavedScript,
    ScriptTaskItem,
    AccountScriptOverride,
    ProfileScriptOverride,
    TaskConfigOverride,
)
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import (
    TaskRegistry,
    TaskMetadata,
    TASK_METADATA_CATALOG,
    TASK_CLASS_MAPPING,
    DYNAMIC_SCHEMA_PROVIDERS,
    FALLBACK_SCHEMAS,
)
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.bridge.aoz_bridge import (
    ProfileBridge,
    ScriptBridge,
    TaskBridge,
)


@pytest.fixture
def temp_storage() -> Generator[EncryptedLocalStorage, None, None]:
    temp_dir = tempfile.mkdtemp(prefix="aoz_wiring_test_")
    storage_path = os.path.join(temp_dir, "wiring_storage.enc")
    storage = EncryptedLocalStorage(storage_path=storage_path, machine_id="test-wiring-machine")
    yield storage
    shutil.rmtree(temp_dir, ignore_errors=True)


@pytest.fixture
def profile_service(temp_storage: EncryptedLocalStorage) -> ProfileService:
    return ProfileService(temp_storage)


@pytest.fixture
def script_service(temp_storage: EncryptedLocalStorage) -> ScriptService:
    return ScriptService(temp_storage)


@pytest.fixture
def web_dir() -> str:
    return os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "..", "aoz_desktop", "web")
    )


@pytest.fixture
def index_html_content(web_dir: str) -> str:
    html_path = os.path.join(web_dir, "index.html")
    assert os.path.isfile(html_path), f"index.html must exist at {html_path}"
    with open(html_path, "r", encoding="utf-8") as f:
        return f.read()


@pytest.fixture
def isolated_task_registry() -> Generator[TaskRegistry, None, None]:
    catalog_backup = list(TASK_METADATA_CATALOG)
    mapping_backup = dict(TASK_CLASS_MAPPING)
    dyn_providers_backup = dict(DYNAMIC_SCHEMA_PROVIDERS)
    fallback_backup = dict(FALLBACK_SCHEMAS)
    registry = TaskRegistry()
    try:
        yield registry
    finally:
        TASK_METADATA_CATALOG.clear()
        TASK_METADATA_CATALOG.extend(catalog_backup)
        TASK_CLASS_MAPPING.clear()
        TASK_CLASS_MAPPING.update(mapping_backup)
        DYNAMIC_SCHEMA_PROVIDERS.clear()
        DYNAMIC_SCHEMA_PROVIDERS.update(dyn_providers_backup)
        FALLBACK_SCHEMAS.clear()
        FALLBACK_SCHEMAS.update(fallback_backup)


# ==============================================================================
# 1. TestNoMockDataInProductionHtml
# ==============================================================================
class TestNoMockDataInProductionHtml:
    """Verifies complete eradication of hardcoded mock records and presence of empty states."""

    FORBIDDEN_MOCK_NAMES = [
        "Farm_1",
        "Farm_2",
        "Farm_3",
        "Farm_A01",
        "Farm_A02",
        "Farm_North",
        "Farm_Support",
    ]

    FORBIDDEN_SCHEDULE_TIMES = [
        "10:30",
        "10:45",
        "11:15",
    ]

    def test_forbidden_mock_names_not_in_html(self, index_html_content: str):
        for mock_name in self.FORBIDDEN_MOCK_NAMES:
            assert mock_name not in index_html_content, (
                f"Forbidden mock name '{mock_name}' found in production index.html"
            )

    def test_forbidden_schedule_times_not_in_html(self, index_html_content: str):
        for sched_time in self.FORBIDDEN_SCHEDULE_TIMES:
            assert sched_time not in index_html_content, (
                f"Forbidden hardcoded static schedule time '{sched_time}' found in production index.html"
            )

    def test_empty_states_exist_in_html(self, index_html_content: str):
        soup = BeautifulSoup(index_html_content, "html.parser")

        # 1. #overview-profiles-tbody
        elem_overview_profiles = soup.find(id="overview-profiles-tbody")
        assert elem_overview_profiles is not None, "Missing #overview-profiles-tbody in index.html"
        assert elem_overview_profiles.find(id="overview-empty-row") is not None, (
            "Missing #overview-empty-row placeholder in #overview-profiles-tbody"
        )
        assert len(elem_overview_profiles.find_all("tr", class_="profile-row")) == 0

        # 2. #overview-scheduler-tbody
        elem_overview_sched = soup.find(id="overview-scheduler-tbody")
        assert elem_overview_sched is not None, "Missing #overview-scheduler-tbody in index.html"
        assert elem_overview_sched.find(id="scheduler-empty-row") is not None, (
            "Missing #scheduler-empty-row placeholder in #overview-scheduler-tbody"
        )
        assert len(elem_overview_sched.find_all("tr", class_="scheduler-row")) == 0

        # 3. #profiles-master-list
        elem_profiles_master = soup.find(id="profiles-master-list")
        assert elem_profiles_master is not None, "Missing #profiles-master-list in index.html"
        assert elem_profiles_master.find(id="profiles-master-empty") is not None, (
            "Missing #profiles-master-empty placeholder in #profiles-master-list"
        )
        assert len(elem_profiles_master.find_all(class_="profile-card")) == 0

        # 4. #farm-accounts-tbody
        elem_farm_accounts = soup.find(id="farm-accounts-tbody")
        assert elem_farm_accounts is not None, "Missing #farm-accounts-tbody in index.html"
        assert elem_farm_accounts.find(id="farm-accounts-empty-row") is not None, (
            "Missing #farm-accounts-empty-row placeholder in #farm-accounts-tbody"
        )
        assert len(elem_farm_accounts.find_all("tr", class_="farm-account-row")) == 0

        # 5. #studio-script-list
        elem_studio_scripts = soup.find(id="studio-script-list")
        assert elem_studio_scripts is not None, "Missing #studio-script-list in index.html"
        assert elem_studio_scripts.find(id="studio-scripts-empty") is not None, (
            "Missing #studio-scripts-empty placeholder in #studio-script-list"
        )
        assert len(elem_studio_scripts.find_all(class_="script-item")) == 0

        # 6. #available-tasks-grid
        elem_tasks_grid = soup.find(id="available-tasks-grid")
        assert elem_tasks_grid is not None, "Missing #available-tasks-grid in index.html"
        assert len(elem_tasks_grid.find_all(class_="task-card")) == 0

        # 7. #log-table-tbody
        elem_log_tbody = soup.find(id="log-table-tbody")
        assert elem_log_tbody is not None, "Missing #log-table-tbody in index.html"
        assert elem_log_tbody.find(id="log-empty-row") is not None, (
            "Missing #log-empty-row placeholder in #log-table-tbody"
        )
        assert len(elem_log_tbody.find_all("tr", class_="log-entry-row")) == 0


# ==============================================================================
# 2. TestFutureTaskDynamicDiscovery
# ==============================================================================
class TestFutureTaskDynamicDiscovery:
    """Verifies dynamic task registration, metadata retrieval, schema reflection, and bridge serialization."""

    def test_dynamic_task_registration_and_discovery(self, isolated_task_registry: TaskRegistry):
        reg = isolated_task_registry
        custom_key = "hyper_rally_task"

        meta = TaskMetadata(
            key=custom_key,
            name_vi="Tập hợp Siêu cấp",
            name_en="Hyper Rally Task",
            category="WAR",
            description_vi="Tác vụ tự động triệu tập quân viễn chinh siêu cấp",
            description_en="Automated hyper rally expedition task",
            icon="swords",
            supports_dynamic_wake=True,
            phone_supported=True,
            is_available=True,
        )

        custom_schema = {
            "rally_target": {
                "title": "Mục tiêu tập hợp",
                "type": "string",
                "default": "elite_zombie",
                "enum": ["elite_zombie", "ruins_boss", "doomsday_walker"],
            },
            "fleet_size": {
                "title": "Quy mô quân đội",
                "type": "integer",
                "default": 100000,
                "minimum": 1000,
                "maximum": 500000,
            },
            "auto_join_guild": {
                "title": "Tự động tham gia rally bang",
                "type": "boolean",
                "default": True,
            },
        }

        # 1. Register task dynamically via register_task
        reg.register_task(
            task_key=custom_key,
            metadata=meta,
            schema_fn=custom_schema,
        )

        # 2. Verify get_available_tasks() immediately includes the new task
        available_tasks = reg.get_available_tasks()
        task_entry = next((t for t in available_tasks if t.key == custom_key), None)
        assert task_entry is not None, "Dynamically registered task not found in get_available_tasks()"
        assert task_entry.name_vi == "Tập hợp Siêu cấp"
        assert task_entry.category == "WAR"
        assert task_entry.supports_dynamic_wake is True
        assert task_entry.phone_supported is True

        # 3. Verify get_task_config_schema returns its schema
        schema = reg.get_task_config_schema(custom_key)
        assert isinstance(schema, dict)
        assert "rally_target" in schema
        assert schema["rally_target"]["default"] == "elite_zombie"
        assert "fleet_size" in schema
        assert schema["fleet_size"]["default"] == 100000
        assert "auto_join_guild" in schema
        assert schema["auto_join_guild"]["default"] is True

        # 4. Verify get_default_config returns its default config
        default_cfg = reg.get_default_config(custom_key)
        assert isinstance(default_cfg, dict)
        assert default_cfg["rally_target"] == "elite_zombie"
        assert default_cfg["fleet_size"] == 100000
        assert default_cfg["auto_join_guild"] is True

        # 5. Verify TaskBridge.getAvailableTasks() and TaskBridge.getTaskSchema() serialize properly
        bridge = TaskBridge(reg)
        available_json = bridge.getAvailableTasks()
        available_list = json.loads(available_json)
        bridge_task = next((t for t in available_list if t["key"] == custom_key), None)
        assert bridge_task is not None
        assert bridge_task["name_vi"] == "Tập hợp Siêu cấp"
        assert bridge_task["category"] == "WAR"

        schema_json = bridge.getTaskSchema(custom_key)
        bridge_schema = json.loads(schema_json)
        assert "rally_target" in bridge_schema
        assert bridge_schema["rally_target"]["default"] == "elite_zombie"

        default_cfg_json = bridge.getDefaultConfig(custom_key)
        bridge_cfg = json.loads(default_cfg_json)
        assert bridge_cfg["fleet_size"] == 100000


# ==============================================================================
# 3. TestScriptCrudPersistence
# ==============================================================================
class TestScriptCrudPersistence:
    """Verifies script CRUD persistence across EncryptedLocalStorage reinitialization."""

    def test_script_crud_cross_session_persistence(self, temp_storage: EncryptedLocalStorage):
        storage_path = temp_storage.storage_path
        machine_id = "test-wiring-machine"

        # Phase 1: Initialize service and create complex script
        reg = TaskRegistry()
        service1 = ScriptService(temp_storage, reg)

        tasks = [
            ScriptTaskItem(
                task_key="city_harvest_task",
                enabled=True,
                config={"collect_fuel": True, "collect_crops": True},
            ),
            ScriptTaskItem(
                task_key="gather_task",
                enabled=True,
                config={"resource_type": "oil", "max_dispatches": 4, "min_level": 3},
            ),
            ScriptTaskItem(
                task_key="alliance_help_task",
                enabled=False,
                config={"auto_thank": True},
            ),
        ]

        custom_schedule_config = {
            "mode": "INTERVAL",
            "interval_minutes": 45,
            "jitter_percent": 10,
            "ui_mode": "INTERVAL",
        }

        created = service1.create_script(
            name="Master Automation Cycle",
            schedule_mode="USER",
            schedule_config=custom_schedule_config,
            tasks=tasks,
            script_id="script_master_persist_01",
        )

        assert created.id == "script_master_persist_01"
        assert len(created.tasks) == 3

        # Phase 2: Tear down service and reinitialize EncryptedLocalStorage from disk
        del service1
        del temp_storage

        reloaded_storage = EncryptedLocalStorage(storage_path=storage_path, machine_id=machine_id)
        service2 = ScriptService(reloaded_storage, reg)

        loaded_script = service2.get_script("script_master_persist_01")
        assert loaded_script is not None, "Script failed to reload from encrypted disk storage!"

        # Assert script properties and schedules reload 100% identically
        assert loaded_script.id == "script_master_persist_01"
        assert loaded_script.name == "Master Automation Cycle"
        assert loaded_script.schedule_mode == "USER"
        assert loaded_script.schedule_config.get("interval_minutes") == 45
        assert loaded_script.schedule_config.get("jitter_percent") == 10

        # Assert task sequence and individual configurations reload 100% identically
        assert len(loaded_script.tasks) == 3
        t0, t1, t2 = loaded_script.tasks

        assert t0.task_key == "city_harvest_task"
        assert t0.enabled is True
        assert t0.config["collect_fuel"] is True
        assert t0.config["collect_crops"] is True

        assert t1.task_key == "gather_task"
        assert t1.enabled is True
        assert t1.config["resource_type"] == "oil"
        assert t1.config["max_dispatches"] == 4
        assert t1.config["min_level"] == 3

        assert t2.task_key == "alliance_help_task"
        assert t2.enabled is False
        assert t2.config["auto_thank"] is True


# ==============================================================================
# 4. TestScheduleInheritancePrecedence
# ==============================================================================
class TestScheduleInheritancePrecedence:
    """Verifies 3-tier schedule inheritance: ACCOUNT -> PROFILE -> SCRIPT."""

    def test_schedule_inheritance_precedence(
        self, script_service: ScriptService, profile_service: ProfileService
    ):
        # 1. Base Setup: Profile, Account, Script (mode GATHER)
        prof = profile_service.create_profile(
            name="Precedence LD Profile",
            device_type="LDPLAYER",
            device_id="emulator-5564",
        )
        acc = profile_service.add_farm_account(
            profile_id=prof.id,
            account_name="Farm Account Alpha",
            username="alpha@aoz.local",
            password_plain="AlphaPass123",
        )
        script = script_service.create_script(
            name="Default Gather Script",
            schedule_mode="GATHER",
            schedule_config={"gather_buffer_seconds": 60},
        )

        # 2. Profile override: USER mode, interval_minutes 120
        script_service.set_profile_schedule_override(
            profile_id=prof.id,
            script_id=script.id,
            schedule_mode="USER",
            schedule_config={"interval_minutes": 120},
        )

        # 3. Account override: USER mode, interval_minutes 30
        script_service.set_account_schedule_override(
            account_id=acc.id,
            script_id=script.id,
            schedule_mode="USER",
            schedule_config={"interval_minutes": 30},
        )

        # Assertion 1: Account override takes precedence -> interval 30, source 'ACCOUNT'
        sched_acc = script_service.resolve_effective_schedule(prof.id, acc.id, script.id)
        assert sched_acc["source"] == "ACCOUNT"
        assert sched_acc["schedule_config"]["interval_minutes"] == 30

        # Assertion 2: If account override deleted -> profile override takes precedence -> interval 120, source 'PROFILE'
        script_service.storage.delete_override(acc.id, script.id)
        sched_prof = script_service.resolve_effective_schedule(prof.id, acc.id, script.id)
        assert sched_prof["source"] == "PROFILE"
        assert sched_prof["schedule_config"]["interval_minutes"] == 120

        # Assertion 3: If profile override deleted -> script default applies -> mode 'GATHER', source 'SCRIPT'
        script_service.delete_profile_override(prof.id, script.id)
        sched_script = script_service.resolve_effective_schedule(prof.id, acc.id, script.id)
        assert sched_script["source"] == "SCRIPT"
        assert sched_script["schedule_mode"] == "GATHER"

    def test_bridge_schedule_inheritance_resolution(
        self, script_service: ScriptService, profile_service: ProfileService
    ):
        bridge = ScriptBridge(script_service)
        prof = profile_service.create_profile(name="Bridge Sched Profile", device_id="dev-bs-01")
        acc = profile_service.add_farm_account(prof.id, "Bridge Sched Account", "bs_user", "pass")
        script = script_service.create_script(name="Bridge Sched Script", schedule_mode="GATHER")

        # 1. Default -> SCRIPT
        raw_res1 = bridge.resolveEffectiveSchedule(prof.id, acc.id, script.id)
        res1 = json.loads(raw_res1)
        assert res1["source"] == "SCRIPT"
        assert res1["schedule_mode"] == "GATHER"

        # 2. Add profile override -> PROFILE
        script_service.set_profile_schedule_override(
            prof.id, script.id, schedule_mode="USER", schedule_config={"interval_minutes": 120}
        )
        raw_res2 = bridge.resolveEffectiveSchedule(prof.id, acc.id, script.id)
        res2 = json.loads(raw_res2)
        assert res2["source"] == "PROFILE"
        assert res2["schedule_config"]["interval_minutes"] == 120

        # 3. Add account override -> ACCOUNT
        script_service.set_account_schedule_override(
            acc.id, script.id, schedule_mode="USER", schedule_config={"interval_minutes": 30}
        )
        raw_res3 = bridge.resolveEffectiveSchedule(prof.id, acc.id, script.id)
        res3 = json.loads(raw_res3)
        assert res3["source"] == "ACCOUNT"
        assert res3["schedule_config"]["interval_minutes"] == 30


# ==============================================================================
# 5. TestCredentialSecurity
# ==============================================================================
class TestCredentialSecurity:
    """Verifies zero plaintext password leakage across all bridges and JSON payloads."""

    def test_plaintext_password_never_exposed(self, profile_service: ProfileService):
        bridge = ProfileBridge(profile_service)
        plaintext_pw = "UltraSecretPassword#2026!"

        # Create profile and farm account with plaintext password
        p = profile_service.create_profile(
            name="Secure Profile LD",
            device_type="LDPLAYER",
            device_id="emulator-5572",
        )
        acc = profile_service.add_farm_account(
            profile_id=p.id,
            account_name="Vault Account",
            username="vault@aoz.local",
            password_plain=plaintext_pw,
        )

        # 1. Call ProfileBridge.getProfile(profile_id)
        profile_json = bridge.getProfile(p.id)
        # Assert plaintext password DOES NOT appear anywhere in the JSON string
        assert plaintext_pw not in profile_json, (
            "CRITICAL SECURITY LEAK: Plaintext password found in ProfileBridge.getProfile JSON output!"
        )

        # Parse JSON response
        detail = json.loads(profile_json)
        assert "accounts" in detail
        assert len(detail["accounts"]) == 1
        account_dict = detail["accounts"][0]

        # Assert has_password is True and credentialConfigured is True
        assert account_dict["has_password"] is True
        assert account_dict["credentialConfigured"] is True

        # Assert plaintext password DOES NOT appear anywhere in the account dictionary
        assert "password" not in account_dict
        assert "password_plain" not in account_dict
        assert "encrypted_password" not in account_dict

        # 2. Call ProfileBridge.getProfiles()
        profiles_json = bridge.getProfiles()
        # Assert no password data is present in getProfiles()
        assert plaintext_pw not in profiles_json, (
            "CRITICAL SECURITY LEAK: Plaintext password found in ProfileBridge.getProfiles JSON output!"
        )
        assert "password" not in profiles_json
        assert "encrypted_password" not in profiles_json

        # 3. Verify internal storage retains valid password decryptable only via storage
        assert profile_service.storage.get_account_password(acc.id) == plaintext_pw
        assert profile_service.storage.decrypt_password(acc.encrypted_password) == plaintext_pw


# ==============================================================================
# 6. TestScriptUsageSafeDelete
# ==============================================================================
class TestScriptUsageSafeDelete:
    """Verifies safe deletion protection for active scripts and cascade cleanup on force delete."""

    def test_script_usage_safe_delete_and_force_delete(
        self, script_service: ScriptService, profile_service: ProfileService
    ):
        bridge = ScriptBridge(script_service)

        # Create script
        s = script_service.create_script(
            name="Active War Script",
            schedule_mode="USER",
        )
        prof = profile_service.create_profile(
            name="War Runner Profile",
            device_type="LDPLAYER",
            device_id="emulator-5582",
        )
        acc = profile_service.add_farm_account(
            profile_id=prof.id,
            account_name="War Account",
            username="warrior@aoz.local",
            password_plain="WarPass789",
        )

        # Assign to account override
        script_service.set_account_script_toggle(acc.id, s.id, enabled=True)

        # 1. Verify ScriptBridge.getScriptUsage reports in_use is True
        usage_json = bridge.getScriptUsage(s.id)
        usage = json.loads(usage_json)
        assert usage.get("in_use") is True
        assert usage.get("account_count", 0) >= 1

        # 2. Call ScriptBridge.deleteScript(script_id) -> must return False (safe protection)
        delete_ok = bridge.deleteScript(s.id)
        assert delete_ok is False, "deleteScript must return False when script is in active use!"
        assert script_service.get_script(s.id) is not None, "Script must not be deleted when in use"

        # 3. Call ScriptBridge.forceDeleteScript(script_id) -> must return True and clean up overrides
        force_ok = bridge.forceDeleteScript(s.id)
        assert force_ok is True, "forceDeleteScript must return True!"
        assert script_service.get_script(s.id) is None, "Script must be removed after force delete"

        # Verify overrides are cleanly purged
        remaining_acc_overrides = script_service.storage.list_overrides(script_id=s.id)
        assert len(remaining_acc_overrides) == 0, "Account overrides must be cascaded on force delete"

        remaining_prof_overrides = script_service.storage.list_profile_overrides(script_id=s.id)
        assert len(remaining_prof_overrides) == 0, "Profile overrides must be cascaded on force delete"

    def test_script_usage_profile_override_protection(
        self, script_service: ScriptService, profile_service: ProfileService
    ):
        bridge = ScriptBridge(script_service)
        s = script_service.create_script(name="Profile Bound Script", schedule_mode="USER")
        prof = profile_service.create_profile(name="Bound Profile", device_id="emulator-5590")

        # Assign via profile schedule override
        script_service.set_profile_schedule_override(
            prof.id, s.id, schedule_mode="USER", schedule_config={"interval_minutes": 60}
        )

        # 1. Verify usage detects profile reference
        usage = json.loads(bridge.getScriptUsage(s.id))
        assert usage.get("in_use") is True
        assert usage.get("profile_count", 0) >= 1

        # 2. Safe delete blocked
        assert bridge.deleteScript(s.id) is False
        assert script_service.get_script(s.id) is not None

        # 3. Force delete succeeds
        assert bridge.forceDeleteScript(s.id) is True
        assert script_service.get_script(s.id) is None
        assert len(script_service.storage.list_profile_overrides(script_id=s.id)) == 0


# ==============================================================================
# 7. TestOfflineAssetIntegrity
# ==============================================================================
class TestOfflineAssetIntegrity:
    """Verifies 100% offline self-containment with zero external network dependencies."""

    def test_offline_asset_integrity(self, index_html_content: str, web_dir: str):
        soup = BeautifulSoup(index_html_content, "html.parser")

        # Required local boot scripts
        required_scripts = [
            "qwebchannel.js",
            "app.js",
            "task_config_renderer.js",
            "schedule_editor.js",
            "prototype_base.js",
        ]

        found_script_srcs = [
            s.get("src") for s in soup.find_all("script") if s.get("src")
        ]

        for req in required_scripts:
            matching = [src for src in found_script_srcs if req in src]
            assert len(matching) > 0, f"Required offline script '{req}' missing from index.html"

        # Assert NO external http:// or https:// CDNs or scripts are required to boot
        for s in soup.find_all("script"):
            src = s.get("src")
            if src:
                assert not src.startswith("http://"), f"External HTTP script detected: {src}"
                assert not src.startswith("https://"), f"External HTTPS script detected: {src}"
                assert not src.startswith("//"), f"Protocol-relative script detected: {src}"
                local_path = os.path.normpath(os.path.join(web_dir, src))
                assert os.path.isfile(local_path), f"Local script file does not exist: {local_path}"

        # Check all stylesheet links
        for link in soup.find_all("link"):
            href = link.get("href")
            if href:
                assert not href.startswith("http://"), f"External HTTP stylesheet detected: {href}"
                assert not href.startswith("https://"), f"External HTTPS stylesheet detected: {href}"
                assert not href.startswith("//"), f"Protocol-relative stylesheet detected: {href}"
                local_path = os.path.normpath(os.path.join(web_dir, href))
                assert os.path.isfile(local_path), f"Local stylesheet file does not exist: {local_path}"

        # Explicit check for known external CDN services
        assert "fonts.googleapis.com" not in index_html_content
        assert "fonts.gstatic.com" not in index_html_content
        assert "cdnjs.cloudflare.com" not in index_html_content
        assert "cdn.jsdelivr.net" not in index_html_content
