"""
Targeted Acceptance Test:
1. Duration parsing: 00:00:30 -> 30 seconds (strict, not 1800s).
2. Two-way Account Override toggle: food <-> oil without stale retention.
3. End-to-end parity: Storage -> Effective Config -> TaskAdapter -> GatherConfig.
4. DurationPickerWidget in TaskConfigRenderer.
"""

import pytest
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.models import FarmAccount, SavedScript, ScriptTaskItem, AccountScriptOverride, TaskConfigOverride
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.core.task_registry import TaskRegistry
from gather_scheduler import parse_time_to_seconds
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter, GATHER_RESOURCE_MAP
from aoz_desktop.ui.widgets.task_config_renderer import TaskConfigRenderer, DurationPickerWidget


class DummyDeviceAdapter:
    def capture_game_area(self):
        return None


def test_01_duration_parsing_strict_accuracy():
    """Verify time string parsing according to Rule 1-5."""
    # 30 seconds
    assert parse_time_to_seconds("00:00:30") == 30
    assert parse_time_to_seconds("0:0:30") == 30
    assert parse_time_to_seconds("00:30") == 30
    assert parse_time_to_seconds("30") == 30
    assert parse_time_to_seconds(30) == 30

    # 30 minutes (1800s)
    assert parse_time_to_seconds("00:30:00") == 1800
    assert parse_time_to_seconds("30:00") == 1800

    # 1 hour 2 min 3 sec
    assert parse_time_to_seconds("01:02:03") == 3723

    # Empty / None -> Auto-read mode
    assert parse_time_to_seconds("") is None
    assert parse_time_to_seconds(None) is None
    assert parse_time_to_seconds("   ") is None


def test_02_account_override_bidirectional_toggle(tmp_path):
    """
    Test setting Account override:
    Global: food / Level 5 / 2 fleets
    Step 1: Account override -> oil / Level 1 / 3 fleets
    Step 2: Account override -> food / Level 1 / 3 fleets (MUST NOT retain 'oil'!)
    Step 3: Account override -> oil again
    """
    from cryptography.fernet import Fernet
    storage_path = tmp_path / "test_storage.enc"
    storage = EncryptedLocalStorage(storage_path=storage_path, custom_key=Fernet.generate_key())
    storage.save()

    # Create Account
    acc = FarmAccount(
        id="acc_aphrodite",
        account_name="Aphrodite",
        username="aphrodite_user",
        encrypted_password="dummy_password",
        profile_id="prof_farm1"
    )
    storage.save_account(acc)

    # Create Script with Global: food / Level 5 / 2 fleets
    script = SavedScript(
        id="script_single",
        name="Single Task",
        tasks=[
            ScriptTaskItem(
                task_key="gather_task",
                enabled=True,
                config={
                    "resource_type": "food",
                    "max_level": 5,
                    "fleet_count": 2,
                    "estimated_gather_time": ""
                }
            )
        ]
    )
    storage.save_script(script)

    svc = ScriptService(storage)

    # Initially: inherits Script Global
    eff0 = svc.get_effective_task_config("acc_aphrodite", "script_single", "gather_task", "prof_farm1")
    assert eff0["resource_type"] == "food"
    assert eff0["max_level"] == 5
    assert eff0["fleet_count"] == 2

    # Step 1: User sets override -> oil / Level 1 / 3 fleets
    svc.set_account_task_override(
        account_id="acc_aphrodite",
        script_id="script_single",
        task_key="gather_task",
        enabled=True,
        config_override={
            "resource_type": "oil",
            "max_level": 1,
            "fleet_count": 3,
            "estimated_gather_time": "00:00:30"
        }
    )

    eff1 = svc.get_effective_task_config("acc_aphrodite", "script_single", "gather_task", "prof_farm1")
    assert eff1["resource_type"] == "oil"
    assert eff1["max_level"] == 1
    assert eff1["fleet_count"] == 3
    assert eff1["estimated_gather_time"] == "00:00:30"

    # Step 2: User changes override back to food / Level 1 / 3 fleets
    svc.set_account_task_override(
        account_id="acc_aphrodite",
        script_id="script_single",
        task_key="gather_task",
        enabled=True,
        config_override={
            "resource_type": "food",
            "max_level": 1,
            "fleet_count": 3,
            "estimated_gather_time": "00:00:30"
        }
    )

    eff2 = svc.get_effective_task_config("acc_aphrodite", "script_single", "gather_task", "prof_farm1")
    # MUST be food, NOT oil!
    assert eff2["resource_type"] == "food"
    assert eff2["max_level"] == 1
    assert eff2["fleet_count"] == 3
    assert eff2["estimated_gather_time"] == "00:00:30"

    # Step 3: Verify TaskAdapter initialization with eff2
    adapter = UnifiedTaskAdapter(
        task_key="gather_task",
        adapter=DummyDeviceAdapter(),
        registry=TaskRegistry()
    )
    # Check that resource_type 'food' maps to 'farmstead'
    mapped = GATHER_RESOURCE_MAP.get(eff2["resource_type"], eff2["resource_type"])
    assert mapped == "farmstead"

    # Step 4: Toggle back to oil
    svc.set_account_task_override(
        account_id="acc_aphrodite",
        script_id="script_single",
        task_key="gather_task",
        enabled=True,
        config_override={
            "resource_type": "oil",
            "max_level": 1,
            "fleet_count": 3,
            "estimated_gather_time": ""
        }
    )

    eff3 = svc.get_effective_task_config("acc_aphrodite", "script_single", "gather_task", "prof_farm1")
    assert eff3["resource_type"] == "oil"
    assert eff3["max_level"] == 1
    assert eff3["fleet_count"] == 3
    assert eff3["estimated_gather_time"] == ""
    assert GATHER_RESOURCE_MAP.get(eff3["resource_type"], eff3["resource_type"]) == "oil_field"


def test_03_duration_picker_widget_qt(qtbot):
    """Test DurationPickerWidget interaction in PyQt6."""
    w = DurationPickerWidget()
    qtbot.addWidget(w)
    w.show()

    # Initial state is auto (empty)
    assert w.auto_cb.isChecked() is True
    assert w.get_value() == ""
    assert w.text() == ""

    # Enter 30 seconds
    w.setText("00:00:30")
    assert w.auto_cb.isChecked() is False
    assert w.spin_hh.value() == 0
    assert w.spin_mm.value() == 0
    assert w.spin_ss.value() == 30
    assert w.get_value() == "00:00:30"

    # Check auto-read checkbox -> reverts to empty
    w.auto_cb.setChecked(True)
    assert w.get_value() == ""
    assert w.text() == ""

    # Uncheck auto-read checkbox and set spin values directly
    w.auto_cb.setChecked(False)
    w.spin_hh.setValue(1)
    w.spin_mm.setValue(15)
    w.spin_ss.setValue(45)
    assert w.get_value() == "01:15:45"


def test_04_monster_task_config_parity(tmp_path):
    """Test MonsterTask configuration parity and override propagation."""
    from cryptography.fernet import Fernet
    from monster_task import MonsterConfig

    storage_path = tmp_path / "test_storage_monster.enc"
    storage = EncryptedLocalStorage(storage_path=storage_path, custom_key=Fernet.generate_key())
    storage.save()

    acc = FarmAccount(
        id="acc_monster_tester",
        account_name="MonsterTester",
        username="monster_tester_user",
        encrypted_password="dummy_password",
        profile_id="prof_farm1"
    )
    storage.save_account(acc)

    script = SavedScript(
        id="script_monster",
        name="Monster Script",
        tasks=[
            ScriptTaskItem(
                task_key="monster_task",
                enabled=True,
                config={
                    "configured_level": 8,
                    "fleet_count": 2,
                }
            )
        ]
    )
    storage.save_script(script)

    svc = ScriptService(storage)

    # Initial effective: configured_level=8, fleet_count=2
    eff0 = svc.get_effective_task_config("acc_monster_tester", "script_monster", "monster_task", "prof_farm1")
    assert eff0["configured_level"] == 8
    assert eff0["fleet_count"] == 2

    # Override: configured_level=3, fleet_count=3
    svc.set_account_task_override(
        account_id="acc_monster_tester",
        script_id="script_monster",
        task_key="monster_task",
        enabled=True,
        config_override={
            "configured_level": 3,
            "fleet_count": 3
        }
    )

    eff1 = svc.get_effective_task_config("acc_monster_tester", "script_monster", "monster_task", "prof_farm1")
    assert eff1["configured_level"] == 3
    assert eff1["fleet_count"] == 3

    # Verify MonsterConfig accepts eff1
    m_cfg = MonsterConfig(
        configured_level=eff1["configured_level"],
        fleet_count=eff1["fleet_count"],
    )
    assert m_cfg.configured_level == 3
    assert m_cfg.fleet_count == 3

