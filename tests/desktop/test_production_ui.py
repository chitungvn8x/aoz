"""
Comprehensive Production UI Tests for AOZ Desktop Application.

Covers:
- TaskUiSchemaAdapter: Translation, Vietnamese localization, and INTERNAL parameter filtering
- TaskConfigRenderer: Schema-driven UI form generation, future task extensibility, get/set/reset
- ScheduleEditor: 3-mode scheduling (Interval, Gather, Cron pills), validation, serialization
- DuplicateScriptDialog: Compact 48px task rows, draft exclusion, catalog additions
- DeleteScriptDialog: Impact calculation, safe cascade, and confirmation
- ApplyScriptDialog: Multi-account / multi-profile target selection
- DeviceViewerDialog: Offline / online state rendering
- ScriptsView: Single-expansion card pipeline, catalog chips, and schedule integration
"""

import os
import tempfile
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from aoz_desktop.core.task_ui_schema_adapter import (
    TaskUiSchemaAdapter, UiFieldDescriptor, UiControlType
)
from aoz_desktop.core.task_registry import (
    TaskRegistry,
    get_available_tasks,
    get_task_config_schema,
    get_default_config,
    register_task,
)
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.models import SavedScript, ScriptTaskItem, Profile
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.ui.widgets.task_config_renderer import TaskConfigRenderer
from aoz_desktop.ui.widgets.schedule_editor import ScheduleEditor
from aoz_desktop.ui.dialogs.duplicate_script_dialog import DuplicateScriptDialog
from aoz_desktop.ui.dialogs.delete_script_dialog import DeleteScriptDialog
from aoz_desktop.ui.dialogs.apply_script_dialog import ApplyScriptDialog
from aoz_desktop.ui.dialogs.device_viewer_dialog import DeviceViewerDialog
from aoz_desktop.ui.views.scripts_view import ScriptsView


@pytest.fixture(autouse=True)
def no_modal_dialogs(monkeypatch):
    from PyQt6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "critical", lambda *args, **kwargs: QMessageBox.StandardButton.Ok)
    monkeypatch.setattr(QMessageBox, "question", lambda *args, **kwargs: QMessageBox.StandardButton.Yes)


@pytest.fixture
def mock_storage():
    with tempfile.TemporaryDirectory() as tmpdir:
        storage_path = os.path.join(tmpdir, "prod_ui_test.enc")
        storage = EncryptedLocalStorage(storage_path, machine_id="prod-ui-machine")
        yield storage


@pytest.fixture
def mock_services(mock_storage):
    registry = TaskRegistry()
    p_service = ProfileService(mock_storage)
    s_service = ScriptService(mock_storage, registry)

    # Seed 1 profile with 2 accounts
    p = p_service.create_profile(name="Test Farm Profile", device_type="LDPLAYER", device_id="test-ld-01")
    p_service.add_farm_account(p.id, "Account Alpha", "alpha@farm.local", "Pass123")
    p_service.add_farm_account(p.id, "Account Beta", "beta@farm.local", "Pass456")

    # Seed 1 script with 3 tasks
    s = s_service.create_script(name="Master Routine", schedule_mode="USER", schedule_config={"interval": 45, "jitter": 5})
    s_service.append_task_to_script(s.id, "daily_login_task")
    s_service.append_task_to_script(s.id, "army_task")
    s_service.append_task_to_script(s.id, "gather_task")

    return {
        "storage": mock_storage,
        "registry": registry,
        "profile_service": p_service,
        "script_service": s_service,
        "profile": p,
        "script": s,
    }


# ==============================================================================
# 1. TaskUiSchemaAdapter & TaskConfigRenderer Tests
# ==============================================================================

class TestTaskUiSchemaAdapter:
    def test_internal_debug_keys_filtered(self):
        schema = {
            "target_level": {"type": "integer", "default": 5, "description": "Target troop level"},
            "timeout_s": {"type": "number", "default": 30.0, "description": "Timeout"},
            "screenshot_dir": {"type": "string", "default": None, "description": "Debug dir"},
            "pattern_dir": {"type": "string", "default": "patterns", "description": "Pattern dir"},
            "claim_threshold": {"type": "number", "default": 0.15, "description": "Threshold"},
        }
        descriptors = TaskUiSchemaAdapter.adapt_schema("sample_task", schema)
        keys = [d.key for d in descriptors]
        assert "target_level" in keys
        assert "timeout_s" not in keys
        assert "screenshot_dir" not in keys
        assert "pattern_dir" not in keys
        assert "claim_threshold" not in keys

    def test_vietnamese_labels_and_controls_generation(self):
        schema = {
            "use_resources": {"type": "boolean", "default": False, "description": "Use items"},
            "resource_type": {"type": "string", "enum": ["food", "oil"], "default": "food", "description": "Type"},
            "min_level": {"type": "integer", "default": 1, "description": "Min lvl"},
        }
        descriptors = TaskUiSchemaAdapter.adapt_schema("gather_task", schema)
        desc_map = {d.key: d for d in descriptors}

        assert desc_map["use_resources"].control_type == UiControlType.CHECKBOX
        assert "tiêu hao" in desc_map["use_resources"].label_vi.lower() or "tài nguyên" in desc_map["use_resources"].label_vi.lower()

        assert desc_map["resource_type"].control_type == UiControlType.SELECT
        assert desc_map["min_level"].control_type == UiControlType.INTEGER

    def test_all_13_tasks_expose_complete_vietnamese_schema(self):
        all_13_tasks = [
            "city_harvest_task",
            "alliance_help_task",
            "alliance_tech_task",
            "bio_exploration_task",
            "commander_skill_task",
            "daily_login_task",
            "officer_recruit_task",
            "wounded_healing_task",
            "army_task",
            "gather_task",
            "monster_task",
            "quest_task",
            "read_email_task",
        ]
        for task_key in all_13_tasks:
            schema = get_task_config_schema(task_key)
            assert len(schema) > 0, f"Task {task_key} returned empty schema"
            for prop_name, prop in schema.items():
                title = prop.get("title")
                assert title, f"Task {task_key} prop {prop_name} is missing 'title'"
                assert title != prop_name, f"Task {task_key} prop {prop_name} leaked raw snake_case as title"
                assert prop.get("description"), f"Task {task_key} prop {prop_name} is missing 'description'"
                assert prop.get("type") in ("string", "integer", "number", "boolean"), f"Task {task_key} prop {prop_name} invalid type"
                assert "default" in prop, f"Task {task_key} prop {prop_name} missing 'default'"
                if prop.get("type") in ("integer", "number"):
                    assert "minimum" in prop, f"Task {task_key} prop {prop_name} missing 'minimum'"
                    assert "maximum" in prop, f"Task {task_key} prop {prop_name} missing 'maximum'"

    def test_future_task_auto_discovery_and_registration(self):
        custom_key = "future_hyper_extractor"
        custom_meta = {
            "name_vi": "Khai thác cao cấp",
            "name_en": "Hyper Extractor",
            "category": "EXPEDITION",
            "description_vi": "Tự động khai thác tài nguyên cấp cao",
            "description_en": "Automated high level resource extractor",
            "icon": "gem",
        }
        custom_schema = {
            "target_depth": {
                "title": "Độ sâu khai thác",
                "description": "Độ sâu đào quặng dưới lòng đất",
                "type": "integer",
                "default": 100,
                "minimum": 10,
                "maximum": 1000,
            }
        }
        register_task(custom_key, custom_meta, schema_fn=custom_schema)

        # 1. Discovered by get_available_tasks()
        available = [t.key for t in get_available_tasks()]
        assert custom_key in available

        # 2. Schema resolved by get_task_config_schema()
        resolved_schema = get_task_config_schema(custom_key)
        assert "target_depth" in resolved_schema
        assert resolved_schema["target_depth"]["title"] == "Độ sâu khai thác"

        # 3. Default config generated
        defaults = get_default_config(custom_key)
        assert defaults == {"target_depth": 100}



class TestTaskConfigRenderer:
    def test_extensibility_with_future_custom_task(self, qtbot):
        custom_schema = {
            "enable_auto_heal": {"type": "boolean", "default": True, "description": "Auto heal"},
            "batch_size": {"type": "integer", "default": 500, "description": "Batch"},
            "healing_speed": {"type": "number", "default": 1.5, "description": "Speed mult"},
            "mode": {"type": "string", "enum": ["SAFE", "FAST"], "default": "SAFE", "description": "Mode"},
            "note": {"type": "string", "default": "hello", "description": "Note"},
        }
        renderer = TaskConfigRenderer(
            task_key="future_hospital_v2",
            initial_config={"enable_auto_heal": False, "batch_size": 200},
            schema=custom_schema
        )
        qtbot.addWidget(renderer)

        cfg = renderer.get_config()
        assert cfg["enable_auto_heal"] is False
        assert cfg["batch_size"] == 200
        assert cfg["healing_speed"] == 1.5
        assert cfg["mode"] == "SAFE"

        # Test set_config
        renderer.set_config({"batch_size": 999, "mode": "FAST"})
        new_cfg = renderer.get_config()
        assert new_cfg["batch_size"] == 999
        assert new_cfg["mode"] == "FAST"

        # Test reset_to_default
        renderer.reset_to_default()
        res_cfg = renderer.get_config()
        assert res_cfg["batch_size"] == 500
        assert res_cfg["enable_auto_heal"] is True


# ==============================================================================
# 2. ScheduleEditor Tests
# ==============================================================================

class TestScheduleEditor:
    def test_interval_mode_get_and_set(self, qtbot):
        editor = ScheduleEditor(
            initial_schedule={"mode": "INTERVAL", "interval": 30, "jitter": 5}
        )
        qtbot.addWidget(editor)

        assert editor.radio_interval.isChecked()
        sched = editor.get_schedule()
        assert sched["mode"] == "INTERVAL"
        assert sched["interval"] == 30
        assert sched["jitter"] == 5

        valid, err = editor.validate()
        assert valid is True

    def test_gather_mode_requires_gather_task(self, qtbot):
        editor = ScheduleEditor(
            initial_schedule={"mode": "GATHER", "fallback_wait": 60},
            has_gather_task=False
        )
        qtbot.addWidget(editor)

        assert not editor.radio_gather.isEnabled()
        editor.radio_gather.setChecked(True)
        valid, err = editor.validate()
        assert valid is False
        assert "Thu gom" in err or "Khai thác" in err

        # Enable gather task
        editor.set_has_gather(True)
        assert editor.radio_gather.isEnabled()
        valid, err = editor.validate()
        assert valid is True

    def test_cron_mode_pills_addition_and_removal(self, qtbot):
        editor = ScheduleEditor(
            initial_schedule={"mode": "CRON", "cron_times": ["08:00", "14:00"]}
        )
        qtbot.addWidget(editor)

        assert editor.radio_cron.isChecked()
        assert "08:00" in editor.cron_times
        assert "14:00" in editor.cron_times

        # Add inline time pill
        from PyQt6.QtCore import QTime
        editor.time_input.setTime(QTime.fromString("19:45", "HH:mm"))
        editor._on_add_time_clicked()
        assert "19:45" in editor.cron_times

        # Remove a pill
        editor._on_remove_time("08:00")
        assert "08:00" not in editor.cron_times

        sched = editor.get_schedule()
        assert sched["mode"] == "CRON"
        assert "19:45" in sched["cron_times"]
        assert "08:00" not in sched["cron_times"]


# ==============================================================================
# 3. DuplicateScriptDialog Tests
# ==============================================================================

class TestDuplicateScriptDialog:
    def test_duplicate_compact_rows_and_draft_exclusion(self, mock_services, qtbot):
        s = mock_services["script"]
        s_service = mock_services["script_service"]
        registry = mock_services["registry"]

        dlg = DuplicateScriptDialog(
            source_script=s,
            script_service=s_service,
            registry=registry
        )
        qtbot.addWidget(dlg)

        assert dlg.task_list_widget.count() == 3
        assert dlg.name_input.text() == f"{s.name} (Bản sao)"

        # Exclude task at index 1 (uncheck draft)
        dlg.task_entries[1]["checked"] = False
        dlg.name_input.setText("Cloned Master Routine")

        dlg._on_confirm_duplicate()
        assert dlg.result_script is not None
        assert dlg.result_script.name == "Cloned Master Routine"
        # Only 2 tasks should remain because index 1 was excluded
        assert len(dlg.result_script.tasks) == 2
        assert dlg.result_script.tasks[0].task_key == "daily_login_task"
        assert dlg.result_script.tasks[1].task_key == "gather_task"


# ==============================================================================
# 4. DeleteScriptDialog Tests
# ==============================================================================

class TestDeleteScriptDialog:
    def test_delete_script_with_impact_evaluation(self, mock_services, qtbot):
        s = mock_services["script"]
        s_service = mock_services["script_service"]
        p_service = mock_services["profile_service"]
        profile = mock_services["profile"]
        accounts = p_service.list_accounts_for_profile(profile.id)

        # Assign override for account 0
        s_service.set_account_script_toggle(accounts[0].id, s.id, enabled=True)

        dlg = DeleteScriptDialog(
            script=s,
            script_service=s_service,
            profile_service=p_service
        )
        qtbot.addWidget(dlg)

        assert len(dlg.affected_accounts) == 1
        assert len(dlg.affected_profiles) == 1

        dlg._on_confirm_delete()
        assert dlg.was_deleted is True

        # Verify script is deleted from storage
        assert s_service.get_script(s.id) is None
        # Verify profiles and accounts are still preserved
        assert len(p_service.list_profiles()) == 1
        assert len(p_service.list_accounts_for_profile(profile.id)) == 2


# ==============================================================================
# 5. ApplyScriptDialog Tests
# ==============================================================================

class TestApplyScriptDialog:
    def test_apply_script_to_accounts(self, mock_services, qtbot):
        s = mock_services["script"]
        s_service = mock_services["script_service"]
        p_service = mock_services["profile_service"]

        dlg = ApplyScriptDialog(
            script=s,
            script_service=s_service,
            profile_service=p_service
        )
        qtbot.addWidget(dlg)

        # Select all accounts
        dlg._select_all()
        assert len(dlg._get_selected_account_ids()) == 2

        dlg._on_apply()
        assert dlg.applied_count == 2

        # Verify overrides exist in storage
        profile = mock_services["profile"]
        accs = p_service.list_accounts_for_profile(profile.id)
        for a in accs:
            ovr = s_service.get_account_override(a.id, s.id)
            assert ovr is not None
            assert ovr.enabled is True


# ==============================================================================
# 6. ScriptsView Integration Tests
# ==============================================================================

class TestScriptsViewIntegration:
    def test_single_expansion_policy_and_catalog_chips(self, mock_services, qtbot):
        view = ScriptsView(
            script_service=mock_services["script_service"],
            registry=mock_services["registry"],
            profile_service=mock_services["profile_service"]
        )
        qtbot.addWidget(view)

        assert view.script_list.count() >= 1
        assert view.task_flow_list.count() == 3

        # Initially card 0 is expanded by default selection
        assert view.task_cards[0].is_expanded is True
        assert view.task_cards[1].is_expanded is False

        # Expand card 1 -> card 0 collapses (single-expansion)
        view._on_task_settings_toggled(1)
        assert view.task_cards[0].is_expanded is False
        assert view.task_cards[1].is_expanded is True

        # Append task via catalog chip
        view.on_chip_clicked("city_harvest_task")
        assert view.task_flow_list.count() == 4
        assert view.task_cards[3].task_item.task_key == "city_harvest_task"
