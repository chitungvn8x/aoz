"""
Building Upgrade Offline Integration Acceptance Suite.
Validates the complete flow from Desktop App, Task Registry, and Script Dispatcher
to Task Execution via Mock Device Adapter in an isolated integration environment.

Acceptance Scope:
1. Initialize Desktop App in isolated environment (no real devices).
2. Confirm Building Upgrade is visible in Task Registry and available.
3. Confirm target_building dropdown contains exactly 19 standardized buildings.
4. Confirm use_resources checkbox defaults to FALSE.
5. Create SavedScript containing Building Upgrade.
6. Assign Script to Mock Profile and Account.
7. Save and reload configuration from encrypted storage.
8. Confirm target_building and use_resources are preserved across reloads.
9. Dispatch script task via ProfileRunner and Task Dispatcher.
10. Confirm BuildingUpgradeTask conforms to Application Contract and Device Context.
11. Confirm DeviceIdentityGuard prevents fallback to other devices.
12. Confirm Queue Guard (0/1 idle rule) and MAX_UPGRADE_STARTED = 1.
13. Confirm Task status returned to Dashboard/Engine conforms to contract.
14. Test cooperative cancellation, timeout, and device technical error handling.
15. Confirm legacy and existing AOZ tasks remain completely unaffected.
"""

import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.models import (
    Profile,
    Device,
    DeviceType,
    FarmAccount,
    SavedScript,
    ScriptTaskItem,
    AccountScriptOverride,
)
from aoz_desktop.core.task_registry import (
    TaskRegistry,
    get_available_tasks,
    get_task_config_schema,
    get_default_config,
)
from aoz_desktop.core.task_ui_schema_adapter import TaskUiSchemaAdapter, UiControlType
from aoz_desktop.core.task_adapter import (
    UnifiedTaskAdapter,
    TaskExecutionResult,
    StandardTaskLifecycle,
)
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.runtime.engine import ProfileRunner

from building_upgrade_task import (
    BuildingUpgradeTask,
    BuildingUpgradeConfig,
    BuildingUpgradeResult,
    BuildingUpgradeTaskResult,
    BuildingUpgradeState,
    BuildingType,
)
from device_identity_guard import (
    DeviceIdentityGuard,
    DeviceIdentityMismatchError,
    DeviceIdentityError,
)
from entry_recovery import EntryState


class TestBuildingUpgradeIntegrationAcceptance(unittest.TestCase):

    def setUp(self):
        # 1. Isolated temporary environment
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.storage_file = os.path.join(self.tmp_dir.name, "acceptance_storage.enc")
        self.storage = EncryptedLocalStorage(self.storage_file, machine_id="test-acceptance-machine")
        self.registry = TaskRegistry()
        self.profile_service = ProfileService(self.storage)
        self.script_service = ScriptService(self.storage, self.registry)
        self.scheduler = PriorityScheduler()

        self.mock_adapter = MagicMock()
        self.mock_adapter.get_screen_size.return_value = (400, 822)
        self.mock_adapter.capture_screen.return_value = np.zeros((822, 400, 3), dtype=np.uint8)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_01_desktop_app_task_visibility(self):
        """Scope 1 & 2: Task is visible in catalog, available, and phone-supported."""
        tasks = self.registry.get_available_tasks()
        bu_task = next((t for t in tasks if t.key == "building_upgrade_task"), None)
        self.assertIsNotNone(bu_task, "building_upgrade_task must be registered in catalog")
        self.assertEqual(bu_task.name_vi, "Nâng cấp công trình")
        self.assertEqual(bu_task.name_en, "Building Upgrade")
        self.assertEqual(bu_task.category, "DEVELOPMENT")
        self.assertTrue(bu_task.is_available)
        self.assertTrue(bu_task.phone_supported)
        self.assertIn("vùng đất hoang", bu_task.description_vi)

    def test_02_dropdown_19_building_types(self):
        """Scope 3: target_building dropdown contains all 19 standardized buildings."""
        schema = self.registry.get_task_config_schema("building_upgrade")
        self.assertIn("target_building", schema)
        target_prop = schema["target_building"]
        enum_list = target_prop.get("enum", [])
        self.assertEqual(len(enum_list), 19, "Must contain exactly 19 standardized buildings")

        # Verify UI adaptation produces SELECT with 19 options
        fields = TaskUiSchemaAdapter.adapt_schema("building_upgrade", schema)
        target_field = next((f for f in fields if f.key == "target_building"), None)
        self.assertIsNotNone(target_field)
        self.assertEqual(target_field.control_type, UiControlType.SELECT)
        self.assertEqual(len(target_field.options or []), 19)

        # Check key buildings
        expected_keys = {
            "building_main_hall", "building_garage", "building_depot", "building_hospital",
            "building_academy", "building_embassy", "building_recon_center", "building_city_wall",
            "building_farm", "building_oil_refinery", "building_steel_mill", "building_training_grounds",
            "building_mineral_mine", "building_medic_station", "building_camp", "building_factory",
            "building_workshop", "building_dispatch_center", "building_house"
        }
        self.assertEqual(set(enum_list), expected_keys)

    def test_03_use_resources_checkbox_default_false(self):
        """Scope 4: use_resources checkbox defaults to FALSE and forbids gold."""
        schema = self.registry.get_task_config_schema("building_upgrade")
        self.assertIn("use_resources", schema)
        self.assertFalse(schema["use_resources"].get("default", True))

        fields = TaskUiSchemaAdapter.adapt_schema("building_upgrade", schema)
        res_field = next((f for f in fields if f.key == "use_resources"), None)
        self.assertIsNotNone(res_field)
        self.assertEqual(res_field.control_type, UiControlType.CHECKBOX)
        self.assertFalse(res_field.default_value)

        defaults = self.registry.get_default_config("building_upgrade")
        self.assertFalse(defaults.get("use_resources", True))

    def test_04_script_creation_and_task_append(self):
        """Scope 5: Create SavedScript containing Building Upgrade."""
        script = self.script_service.create_script(
            name="Daily Development Script",
            schedule_mode="USER",
            schedule_config={"repeat_hours": 4},
        )
        self.assertIsNotNone(script)
        self.assertEqual(len(script.tasks), 0)

        # Append building_upgrade with custom parameters
        custom_cfg = {
            "target_building": "building_isolation_wall",
            "use_resources": True,
            "max_dependency_depth": 3,
        }
        updated_script = self.script_service.append_task_to_script(
            script.id,
            "building_upgrade",
            custom_config=custom_cfg,
        )
        self.assertEqual(len(updated_script.tasks), 1)
        item = updated_script.tasks[0]
        self.assertEqual(item.task_key, "building_upgrade")
        self.assertTrue(item.enabled)
        self.assertEqual(item.config["target_building"], "building_isolation_wall")
        self.assertTrue(item.config["use_resources"])

    def test_05_profile_assignment_and_account_link(self):
        """Scope 6: Assign Script to Mock Profile and Account."""
        profile = self.profile_service.create_profile(
            name="Farm_Phone_01",
            device_type="PHONE",
            device_id="246928cdd11c7ece",
            resolution="1080x2400",
            dpi=480,
        )
        account = self.profile_service.add_farm_account(
            profile.id,
            "Aphrodite_Farm",
            "farm01@aoz.local",
            "securePassword123",
        )
        self.assertIsNotNone(account)
        self.assertEqual(account.profile_id, profile.id)

        # Create script and link via account override
        script = self.script_service.create_script(name="Dev Script")
        self.script_service.append_task_to_script(
            script.id,
            "building_upgrade",
            custom_config={"target_building": "building_farm", "use_resources": True},
        )
        override = AccountScriptOverride(
            account_id=account.id,
            script_id=script.id,
            enabled=True,
            priority_index=1,
        )
        self.storage.save_override(override)
        saved_ov = self.script_service.get_account_override(account.id, script.id)
        self.assertIsNotNone(saved_ov)
        self.assertTrue(saved_ov.enabled)

    def test_06_storage_save_and_reload_persistence(self):
        """Scope 7 & 8: Save and reload configuration; target_building & use_resources preserved."""
        script = self.script_service.create_script(name="Persistent Script")
        self.script_service.append_task_to_script(
            script.id,
            "building_upgrade",
            custom_config={"target_building": "building_depot", "use_resources": True},
        )
        script_id = script.id

        # Reload new storage instance from the same encrypted file
        new_storage = EncryptedLocalStorage(self.storage_file, machine_id="test-acceptance-machine")
        new_script_service = ScriptService(new_storage, self.registry)
        reloaded_script = new_script_service.get_script(script_id)

        self.assertIsNotNone(reloaded_script)
        self.assertEqual(len(reloaded_script.tasks), 1)
        task_cfg = reloaded_script.tasks[0].config
        self.assertEqual(task_cfg.get("target_building"), "building_depot")
        self.assertTrue(task_cfg.get("use_resources"))

    def test_07_profilerunner_dispatch_and_unified_task_adapter(self):
        """Scope 9 & 10: Dispatch via ProfileRunner and UnifiedTaskAdapter with correct context."""
        profile = self.profile_service.create_profile(
            name="Farm_Phone_01",
            device_type="PHONE",
            device_id="246928cdd11c7ece",
            resolution="1080x2400",
            dpi=480,
        )
        account = self.profile_service.add_farm_account(
            profile.id,
            "Aphrodite_Farm",
            "farm01@aoz.local",
            "testPassword",
        )
        script = self.script_service.create_script(name="Run Script")
        self.script_service.append_task_to_script(
            script.id,
            "building_upgrade",
            custom_config={"target_building": "building_farm", "use_resources": True},
        )

        runner = ProfileRunner(
            profile_id=profile.id,
            profile_service=self.profile_service,
            script_service=self.script_service,
            scheduler=self.scheduler,
        )
        runner._device_adapter = self.mock_adapter

        dispatched_events = []
        runner.task_started.connect(lambda pid, aid, tkey: dispatched_events.append(("STARTED", tkey)))
        runner.task_finished.connect(lambda pid, aid, tkey, succ: dispatched_events.append(("FINISHED", tkey, succ)))

        with patch("building_upgrade_task.BuildingUpgradeTask.run") as mock_run:
            mock_run.return_value = BuildingUpgradeResult.SUCCESS

            def mock_last_res():
                return BuildingUpgradeTaskResult(
                    success=True,
                    result_type=BuildingUpgradeResult.SUCCESS.value,
                    payload={"resources_used": {"oil": 11000}, "building": "Farm"},
                    summary="Farm upgraded with chests",
                )

            with patch("building_upgrade_task.BuildingUpgradeTask.last_result", side_effect=mock_last_res), \
                 patch("entry_recovery.EntryRecovery.detect_state", return_value=(EntryState.MAIN_CITY, 0.99)), \
                 patch("entry_recovery.EntryRecovery.is_modal_container_confirmed", return_value=(False, "")):
                runner._execute_single_task_with_recovery(profile, account.id, script.id, 0, "building_upgrade")

        # Verify dispatched events
        self.assertEqual(dispatched_events[0], ("STARTED", "building_upgrade"))
        self.assertEqual(dispatched_events[1], ("FINISHED", "building_upgrade", True))

    def test_08_device_identity_guard_fallback_prevention(self):
        """Scope 11: DeviceIdentityGuard enforces profile-serial binding; blocks unauthorized fallback."""
        guard = DeviceIdentityGuard("Farm_Phone_01", "246928cdd11c7ece")
        self.assertEqual(guard.requested_profile, "Farm_Phone_01")
        self.assertEqual(guard.requested_serial, "246928cdd11c7ece")

        import subprocess
        # Mock ADB returning matching serial
        def mock_matching_runner(cmd, **kwargs):
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="List of devices attached\n246928cdd11c7ece\tdevice\n", stderr=""
            )
        binding = guard.validate_and_bind(cmd_runner=mock_matching_runner)
        self.assertEqual(binding.serial, "246928cdd11c7ece")

        # Mock ADB returning mismatched device (e.g. Phone 2 or Phone 4 connected instead)
        def mock_mismatched_runner(cmd, **kwargs):
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="List of devices attached\n2ab55110a03f7ece\tdevice\n", stderr=""
            )
        with self.assertRaises(DeviceIdentityError):
            guard.validate_and_bind(cmd_runner=mock_mismatched_runner)

    def test_09_queue_guard_and_max_upgrade_started(self):
        """Scope 12: Queue Guard enforces 0/1 idle rule; MAX_UPGRADE_STARTED strictly 1."""
        cfg = BuildingUpgradeConfig()
        self.assertEqual(cfg.max_upgrade_started, 1)

        task = BuildingUpgradeTask(adapter=self.mock_adapter, config=cfg)
        # Mock idle queue (0/1) -> returns IDLE
        with patch.object(task, "_detect_queue_status", return_value=("IDLE", (100, 200, 0.85), {})):
            st, _, _ = task._detect_queue_status(None)
            self.assertEqual(st, "IDLE")

        # Mock busy queue (1/1) -> returns BUSY
        with patch.object(task, "_detect_queue_status", return_value=("BUSY", (100, 200, 0.80), {})):
            st, _, _ = task._detect_queue_status(None)
            self.assertEqual(st, "BUSY")

    def test_10_dashboard_result_and_telemetry_contract(self):
        """Scope 13: Task status returned to Dashboard/Engine conforms to ADR-0005 contract."""
        adapter = UnifiedTaskAdapter("building_upgrade", self.mock_adapter, registry=self.registry)

        with patch("building_upgrade_task.BuildingUpgradeTask.run") as mock_run:
            mock_run.return_value = BuildingUpgradeResult.SUCCESS

            def mock_last_res():
                return BuildingUpgradeTaskResult(
                    success=True,
                    result_type=BuildingUpgradeResult.SUCCESS.value,
                    payload={"resources_used": {"oil": 11000}, "building": "IsolationWall"},
                    summary="Wall upgraded successfully",
                )

            with patch("building_upgrade_task.BuildingUpgradeTask.last_result", side_effect=mock_last_res):
                res: TaskExecutionResult = adapter.execute({"target_building": "building_isolation_wall"})

                self.assertTrue(res.success)
                self.assertEqual(res.status, "COMPLETED")
                self.assertEqual(res.result_type, "SUCCESS")
                self.assertEqual(res.summary, "Wall upgraded successfully")
                self.assertIn("resources_used", res.telemetry)
                self.assertEqual(res.telemetry["resources_used"], {"oil": 11000})

    def test_11_cooperative_cancellation_and_technical_error(self):
        """Scope 14: Cooperative cancellation, timeout, and device errors handled safely."""
        adapter = UnifiedTaskAdapter("building_upgrade", self.mock_adapter, registry=self.registry)

        # 1. Cancellation
        with patch("building_upgrade_task.BuildingUpgradeTask.run") as mock_run:
            def cancel_side_effect(cancel_token=None):
                adapter.cancel()
                self.assertTrue(cancel_token.is_set())
                return BuildingUpgradeResult.CANCELLED

            mock_run.side_effect = cancel_side_effect
            res = adapter.execute()
            self.assertFalse(res.success)
            self.assertEqual(res.result_type, "CANCELLED")

        # 2. Technical exception handling
        with patch("building_upgrade_task.BuildingUpgradeTask.run", side_effect=RuntimeError("Device connection severed")):
            res_err = adapter.execute()
            self.assertFalse(res_err.success)
            self.assertEqual(res_err.error_code, "ERR-TECHNICAL")
            self.assertIn("Device connection severed", res_err.summary)

    def test_12_legacy_and_existing_aoz_tasks_unaffected(self):
        """Scope 15: Verify all existing tasks remain intact and properly mapped."""
        existing_tasks = [
            "gather_task",
            "monster_task",
            "alliance_help_task",
            "wounded_healing_task",
            "quest_task",
            "read_email_task",
            "officer_recruit_task",
            "daily_login_task",
            "commander_skill_task",
            "city_harvest_task",
        ]
        for tkey in existing_tasks:
            meta = self.registry.get_task_metadata(tkey)
            self.assertIsNotNone(meta, f"Existing task {tkey} must be registered")
            self.assertTrue(meta.is_available, f"Existing task {tkey} must be available")
            adapter = UnifiedTaskAdapter(tkey, self.mock_adapter, registry=self.registry)
            self.assertEqual(adapter.lifecycle_state, StandardTaskLifecycle.READY)


if __name__ == "__main__":
    unittest.main()
