"""
Unit tests for AOZ Desktop Application Core Module.

Covers:
- models.py: Profile, FarmAccount, ScriptTaskItem, SavedScript, TaskConfigOverride, AccountScriptOverride
- task_registry.py: Metadata catalog, dynamic schema reflection, fallback schemas, default configs
- storage.py: Key derivation, password encryption, CRUD operations, disk persistence, cascade deletions
"""

import os
import shutil
import tempfile
import unittest
from pathlib import Path

from cryptography.fernet import InvalidToken

from aoz_desktop.core.models import (
    AccountScriptOverride,
    DeviceType,
    FarmAccount,
    Profile,
    ProfileStatus,
    SavedScript,
    ScheduleMode,
    ScriptTaskItem,
    TaskConfigOverride,
)
from aoz_desktop.core.task_registry import (
    get_available_tasks,
    get_default_config,
    get_task_config_schema,
    TaskMetadata,
    TaskRegistry,
)
from aoz_desktop.core.storage import (
    EncryptedLocalStorage,
    derive_encryption_key,
    get_hardware_machine_id,
)


class TestDesktopModels(unittest.TestCase):
    """Test suite for core Pydantic data models."""

    def test_profile_creation_and_defaults(self):
        profile = Profile(
            name="LD-01",
            device_type="LDPLAYER",
            device_id="emulator-5554",
            resolution="720x1280",
            dpi=240,
        )
        self.assertIsNotNone(profile.id)
        self.assertEqual(profile.name, "LD-01")
        self.assertEqual(profile.device_type, "LDPLAYER")
        self.assertEqual(profile.status, "IDLE")
        self.assertTrue(profile.enabled)
        self.assertFalse(profile.is_connected)

    def test_profile_resolution_normalization(self):
        # Tuple resolution
        p1 = Profile(
            name="Phone-01",
            device_type="PHONE",
            device_id="R58M123456",
            resolution=(540, 1110),
            dpi=160,
        )
        self.assertEqual(p1.resolution, "540x1110")

        # Dict resolution
        p2 = Profile(
            name="Phone-02",
            device_type="PHONE",
            device_id="R58M123457",
            resolution={"width": 400, "height": 822},
            dpi=160,
        )
        self.assertEqual(p2.resolution, "400x822")

        # String resolution
        p3 = Profile(
            name="LD-02",
            device_type="LDPLAYER",
            device_id="emulator-5556",
            resolution=" 720x1280 ",
            dpi=240,
        )
        self.assertEqual(p3.resolution, "720x1280")

    def test_profile_serialization_roundtrip(self):
        p = Profile(
            name="TestProfile",
            device_type="LDPLAYER",
            device_id="emulator-5554",
            resolution="720x1280",
            dpi=320,
            status="READY",
            enabled=False,
            is_connected=True,
        )
        d = p.to_dict()
        self.assertEqual(d["status"], "READY")
        self.assertFalse(d["enabled"])
        self.assertTrue(d["is_connected"])

        p_from_dict = Profile.from_dict(d)
        self.assertEqual(p_from_dict.id, p.id)
        self.assertEqual(p_from_dict.name, p.name)

        json_str = p.to_json()
        p_from_json = Profile.from_json(json_str)
        self.assertEqual(p_from_json.id, p.id)
        self.assertEqual(p_from_json.status, "READY")

    def test_farm_account_model(self):
        account = FarmAccount(
            profile_id="prof-123",
            account_name="MainFarm",
            username="player_farm_01@game.local",
            encrypted_password="cipher_token_abc",
        )
        self.assertIsNotNone(account.id)
        self.assertEqual(account.profile_id, "prof-123")
        self.assertTrue(account.is_active)

        data = account.to_dict()
        acc_restored = FarmAccount.from_dict(data)
        self.assertEqual(acc_restored.encrypted_password, "cipher_token_abc")

    def test_script_and_task_items(self):
        task1 = ScriptTaskItem(
            task_key="city_harvest_task",
            enabled=True,
            config={"max_stabilize_attempts": 8},
        )
        task2 = ScriptTaskItem(
            task_key="gather_task",
            enabled=False,
            custom_schedule={"wake_interval_s": 3600},
            config={"resource_type": "oil", "max_level": 5},
        )
        script = SavedScript(
            name="DailyRoutine",
            schedule_mode="GATHER",
            schedule_config={"loop_delay_s": 60},
            tasks=[task1, task2],
        )
        self.assertEqual(len(script.tasks), 2)
        self.assertEqual(script.schedule_mode, "GATHER")

        s_dict = script.to_dict()
        s_restored = SavedScript.from_dict(s_dict)
        self.assertEqual(len(s_restored.tasks), 2)
        self.assertEqual(s_restored.tasks[0].task_key, "city_harvest_task")
        self.assertFalse(s_restored.tasks[1].enabled)

    def test_task_config_override_alias(self):
        # Support 'config'
        ovr1 = TaskConfigOverride(enabled=True, config={"timeout_s": 15})
        self.assertEqual(ovr1.config["timeout_s"], 15)

        # Support 'config_override' alias seamlessly
        ovr2 = TaskConfigOverride.from_dict(
            {"enabled": False, "config_override": {"timeout_s": 25}}
        )
        self.assertFalse(ovr2.enabled)
        self.assertEqual(ovr2.config["timeout_s"], 25)

    def test_account_script_override_model(self):
        override = AccountScriptOverride(
            account_id="acc-01",
            script_id="scr-01",
            enabled=True,
            priority_index=2,
            task_overrides={
                "city_harvest_task": TaskConfigOverride(
                    enabled=False, config={"timeout_s": 10}
                ),
                "gather_task": {
                    "enabled": True,
                    "config_override": {"resource_type": "iron"},
                },
            },
        )
        self.assertEqual(override.priority_index, 2)
        self.assertIn("city_harvest_task", override.task_overrides)
        self.assertIn("gather_task", override.task_overrides)
        self.assertEqual(
            override.task_overrides["gather_task"].config["resource_type"], "iron"
        )


class TestTaskRegistry(unittest.TestCase):
    """Test suite for task registry, schema introspection, and defaults."""

    def test_get_available_tasks_catalog(self):
        tasks = get_available_tasks()
        expected_keys = [
            "gather_task", "monster_task", "quest_task", "city_harvest_task",
            "alliance_help_task", "commander_skill_task", "army_task",
            "read_email_task", "officer_recruit_task", "bio_exploration_task",
            "alliance_tech_task", "building_upgrade_task", "wounded_healing_task",
            "city_expansion_task", "city_development_task",
            "revival_plan_task", "seven_day_plan_task",
        ]
        self.assertEqual([t.key for t in tasks], expected_keys)
        self.assertEqual(len(tasks), 17)
        self.assertTrue(all(t.is_available and t.user_addable for t in tasks))

        registry = TaskRegistry()
        self.assertFalse(registry.get_task_metadata("switch_account_task").user_addable)
        self.assertFalse(registry.get_task_metadata("daily_login_task").user_addable)
        self.assertEqual(registry.normalize_key("switch_account"), "switch_account_task")
        self.assertEqual(registry.normalize_key("building_upgrade"), "building_upgrade_task")

        for t in tasks:
            self.assertTrue(bool(t.key))
            self.assertTrue(bool(t.name_vi))
            self.assertTrue(bool(t.name_en))
            self.assertTrue(bool(t.category))
            self.assertTrue(bool(t.description_vi))
            self.assertTrue(bool(t.description_en))
            self.assertTrue(bool(t.icon))

    def test_phone_supported_flags(self):
        tasks_map = {t.key: t for t in get_available_tasks()}
        # City harvest taps resource bubbles on phones (shake only on emulators)
        self.assertTrue(tasks_map["city_harvest_task"].phone_supported)

        # Others like gather, monster, army, tech, etc. support phone
        self.assertTrue(tasks_map["gather_task"].phone_supported)
        self.assertTrue(tasks_map["monster_task"].phone_supported)
        self.assertTrue(tasks_map["army_task"].phone_supported)
        self.assertTrue(tasks_map["read_email_task"].phone_supported)

    def test_dynamic_config_schema_reflection(self):
        # Tasks with dynamic config_schema() staticmethod
        harvest_schema = get_task_config_schema("city_harvest_task")
        self.assertIn("max_stabilize_attempts", harvest_schema)
        self.assertIn("post_shake_delay_s", harvest_schema)

        alliance_schema = get_task_config_schema("alliance_help_task")
        self.assertIn("max_verify_attempts", alliance_schema)

        army_schema = get_task_config_schema("army_task")
        self.assertIn("use_resources", army_schema)

    def test_fallback_config_schemas(self):
        # Legacy tasks without dynamic schema should cleanly fallback
        gather_schema = get_task_config_schema("gather_task")
        self.assertIn("resource_type", gather_schema)
        self.assertIn("max_level", gather_schema)
        self.assertEqual(gather_schema["resource_type"]["default"], "food")

        monster_schema = get_task_config_schema("monster_task")
        self.assertIn("configured_level", monster_schema)
        self.assertEqual(monster_schema["configured_level"]["default"], 8)

        email_schema = get_task_config_schema("read_email_task")
        self.assertIn("transition_timeout", email_schema)

        wounded_schema = get_task_config_schema("wounded_healing_task")
        self.assertIn("enable_heal", wounded_schema)
        self.assertTrue(wounded_schema["enable_heal"]["default"])

    def test_get_default_config_generation(self):
        harvest_def = get_default_config("city_harvest_task")
        self.assertEqual(harvest_def["max_stabilize_attempts"], 6)
        self.assertEqual(harvest_def["timeout_s"], 30.0)

        gather_def = get_default_config("gather_task")
        self.assertEqual(gather_def["resource_type"], "food")
        self.assertEqual(gather_def["max_level"], 6)
        self.assertTrue(gather_def["use_preset"])

        monster_def = get_default_config("monster_task")
        self.assertEqual(monster_def["configured_level"], 8)
        self.assertFalse(monster_def["search_only"])


class TestEncryptedLocalStorage(unittest.TestCase):
    """Test suite for AES-256 encrypted local storage engine."""

    def setUp(self):
        self.test_dir = tempfile.mkdtemp(prefix="aoz_test_storage_")
        self.storage_file = os.path.join(self.test_dir, "test_store.enc")
        self.custom_key = derive_encryption_key(machine_id="TEST_MACHINE_12345")

    def tearDown(self):
        if os.path.exists(self.test_dir):
            shutil.rmtree(self.test_dir, ignore_errors=True)

    def test_hardware_machine_id_generation(self):
        mach_id = get_hardware_machine_id()
        self.assertIsInstance(mach_id, str)
        self.assertTrue(len(mach_id) > 5)

        key1 = derive_encryption_key()
        key2 = derive_encryption_key()
        self.assertEqual(key1, key2, "Derived key from hardware should be deterministic")

    def test_password_encryption_and_decryption(self):
        store = EncryptedLocalStorage(
            storage_path=self.storage_file, custom_key=self.custom_key
        )
        plain = "MySecretPassword!@#123"
        encrypted = store.encrypt_password(plain)

        self.assertNotEqual(plain, encrypted)
        self.assertTrue(len(encrypted) > 20)

        decrypted = store.decrypt_password(encrypted)
        self.assertEqual(plain, decrypted)

    def test_profile_crud_and_cascade(self):
        store = EncryptedLocalStorage(
            storage_path=self.storage_file, custom_key=self.custom_key
        )
        p1 = Profile(
            name="LD-Instance-01",
            device_type="LDPLAYER",
            device_id="emulator-5554",
            resolution="720x1280",
            dpi=240,
        )
        store.save_profile(p1)

        retrieved = store.get_profile(p1.id)
        self.assertIsNotNone(retrieved)
        self.assertEqual(retrieved.name, "LD-Instance-01")

        # Create account attached to profile
        acc = store.create_account(
            profile_id=p1.id,
            account_name="AccountA",
            username="user_a",
            plain_password="password_a",
        )
        self.assertEqual(len(store.list_accounts(profile_id=p1.id)), 1)

        # Deleting profile should cascade delete attached account
        deleted = store.delete_profile(p1.id)
        self.assertTrue(deleted)
        self.assertIsNone(store.get_profile(p1.id))
        self.assertIsNone(store.get_account(acc.id))

    def test_farm_account_crud_and_password_privacy(self):
        store = EncryptedLocalStorage(
            storage_path=self.storage_file, custom_key=self.custom_key
        )
        acc = store.create_account(
            profile_id="prof-dummy",
            account_name="Farm01",
            username="player1@farm.net",
            plain_password="VerySecurePassword99$",
        )

        self.assertNotEqual(acc.encrypted_password, "VerySecurePassword99$")

        decrypted = store.get_account_password(acc.id)
        self.assertEqual(decrypted, "VerySecurePassword99$")

        # Filter by profile
        self.assertEqual(len(store.list_accounts(profile_id="prof-dummy")), 1)
        self.assertEqual(len(store.list_accounts(profile_id="non-existent")), 0)

        # Delete account
        self.assertTrue(store.delete_account(acc.id))
        self.assertIsNone(store.get_account(acc.id))

    def test_saved_script_and_overrides_crud(self):
        store = EncryptedLocalStorage(
            storage_path=self.storage_file, custom_key=self.custom_key
        )
        script = SavedScript(
            name="FullFarmLoop",
            schedule_mode="USER",
            tasks=[
                ScriptTaskItem(task_key="city_harvest_task"),
                ScriptTaskItem(task_key="alliance_help_task"),
            ],
        )
        store.save_script(script)

        retrieved = store.get_script(script.id)
        self.assertIsNotNone(retrieved)
        self.assertEqual(len(retrieved.tasks), 2)

        # Add override
        ovr = AccountScriptOverride(
            account_id="acc-test-1",
            script_id=script.id,
            priority_index=1,
            task_overrides={
                "city_harvest_task": TaskConfigOverride(
                    enabled=False, config={"timeout_s": 12}
                )
            },
        )
        store.save_override(ovr)

        ret_ovr = store.get_override("acc-test-1", script.id)
        self.assertIsNotNone(ret_ovr)
        self.assertFalse(ret_ovr.task_overrides["city_harvest_task"].enabled)

        # Filter overrides
        self.assertEqual(len(store.list_overrides(account_id="acc-test-1")), 1)
        self.assertEqual(len(store.list_overrides(account_id="acc-unknown")), 0)

        # Delete script should cascade delete its override
        store.delete_script(script.id)
        self.assertIsNone(store.get_script(script.id))
        self.assertIsNone(store.get_override("acc-test-1", script.id))

    def test_disk_encryption_and_cross_session_persistence(self):
        plain_secret = "Confidential_Password_456"
        plain_username = "secret_commander_999"

        # Session 1: Write data to disk
        store1 = EncryptedLocalStorage(
            storage_path=self.storage_file, custom_key=self.custom_key
        )
        p = Profile(
            name="Session1-Profile",
            device_type="PHONE",
            device_id="R58M99999",
            resolution="540x1110",
            dpi=160,
        )
        store1.save_profile(p)
        acc = store1.create_account(
            profile_id=p.id,
            account_name="SecretAccount",
            username=plain_username,
            plain_password=plain_secret,
        )
        store1.save()

        self.assertTrue(os.path.exists(self.storage_file))

        # Inspect raw bytes on disk - ensure no plaintext leak
        with open(self.storage_file, "rb") as f:
            raw_bytes = f.read()

        raw_str = raw_bytes.decode("latin1", errors="ignore")
        self.assertNotIn(plain_secret, raw_str, "Plaintext password leaked on disk!")
        self.assertNotIn(plain_username, raw_str, "Plaintext username leaked on disk!")
        self.assertNotIn("Session1-Profile", raw_str, "Profile name leaked on disk!")

        # Session 2: Reload from disk with same key
        store2 = EncryptedLocalStorage(
            storage_path=self.storage_file, custom_key=self.custom_key
        )
        loaded_p = store2.get_profile(p.id)
        self.assertIsNotNone(loaded_p)
        self.assertEqual(loaded_p.name, "Session1-Profile")

        loaded_acc = store2.get_account(acc.id)
        self.assertIsNotNone(loaded_acc)
        self.assertEqual(loaded_acc.username, plain_username)
        self.assertEqual(store2.get_account_password(acc.id), plain_secret)

        # Session 3: Tampered or invalid key should fail decryption
        wrong_key = derive_encryption_key(machine_id="DIFFERENT_MACHINE_XYZ")
        with self.assertRaises(InvalidToken):
            EncryptedLocalStorage(
                storage_path=self.storage_file, custom_key=wrong_key
            )


if __name__ == "__main__":
    unittest.main()
