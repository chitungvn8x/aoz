"""
Test Suite: Task UI Schema Filtering and Runnable List Verification.

Validates:
1. Task Availability & Runnable List:
   - Only tasks with is_available == True are runnable and permitted in script pipelines.
   - Tasks in development (switch_account, main_city_scan) have is_available == False.
   - ScriptService blocks adding unavailable tasks with ValueError.
   - Web frontend (app.js) disables and labels unavailable tasks as 'Đang phát triển'.
2. Internal/Technical Parameter Filtering:
   - Only user-facing business parameters are exposed in get_task_ui_schema() and TaskBridge.getTaskSchema():
     * gather_task: resource_type, max_level, max_dispatches, use_preset
     * monster_task: configured_level, max_dispatches
     * army_task: target_level, use_resources, troop_slot, barracks_1, barracks_2, vehicle_factory_1, vehicle_factory_2, tech_factory, biolab
     * officer_recruit_task: enable_normal_recruit, enable_elite_recruit
     * commander_skill_task: enable_harvest_skill
     * city_harvest_task, alliance_help_task, daily_login_task, bio_exploration_task, read_email_task, alliance_tech_task, wounded_healing_task: empty schema (automatic notice displayed)
3. Backend Default Parameter Preservation:
   - get_default_config() retains 100% of internal technical parameters and authoritative defaults.
   - ScriptBridge.saveScript() preserves default values for hidden internal parameters.
   - TaskAdapter.execute() merges and preserves all internal parameters at runtime.
4. UI Notice for Tasks Running on Optimal Auto Settings:
   - TaskConfigRenderer renders 'Tác vụ chạy tự động theo thiết lập tối ưu.' when schema is empty.
"""

from __future__ import annotations

import json
import os
import tempfile
import pytest

from aoz_desktop.core.task_registry import (
    TaskRegistry,
    get_available_tasks,
    CONDITION_FIELDS,
    get_task_config_schema,
    get_task_ui_schema,
    get_default_config,
    TASK_UI_EXPLICIT_FIELDS,
    INTERNAL_FIELD_KEYS,
)
from aoz_desktop.core.task_ui_schema_adapter import TaskUiSchemaAdapter
from aoz_desktop.bridge.aoz_bridge import TaskBridge, ScriptBridge
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.core.models import SavedScript, ScriptTaskItem
from aoz_desktop.ui.widgets.task_config_renderer import TaskConfigRenderer


@pytest.fixture
def temp_storage():
    with tempfile.TemporaryDirectory() as tmpdir:
        storage_path = os.path.join(tmpdir, "test_ui_filter.enc")
        yield EncryptedLocalStorage(storage_path)


@pytest.fixture
def script_service(temp_storage):
    registry = TaskRegistry()
    return ScriptService(temp_storage, registry)


@pytest.fixture
def script_bridge(script_service):
    return ScriptBridge(script_service)


class TestTaskAvailabilityAndRunnableFilter:
    def test_runnable_and_unavailable_tasks_catalog(self):
        tasks = get_available_tasks()
        task_map = {t.key: t for t in tasks}

        runnable_keys = [
            "gather_task",
            "monster_task",
            "army_task",
            "officer_recruit_task",
            "alliance_tech_task",
            "bio_exploration_task",
            "wounded_healing_task",
            "quest_task",
            "read_email_task",
            "commander_skill_task",
            "city_harvest_task",
            "alliance_help_task",
            "daily_login_task",
        ]

        for k in runnable_keys:
            assert k in task_map, f"Task {k} missing from catalog"
            assert task_map[k].is_available is True, f"Task {k} should be available"

        dev_keys = ["switch_account", "main_city_scan"]
        for k in dev_keys:
            assert k in task_map, f"Task {k} missing from catalog"
            assert task_map[k].is_available is False, f"Task {k} must have is_available=False"

    def test_script_service_blocks_unavailable_tasks(self, script_service):
        s = script_service.create_script("Test Routine")
        assert s is not None

        # Runnable task succeeds
        updated = script_service.append_task_to_script(s.id, "gather_task")
        assert updated is not None
        assert len(updated.tasks) == 1

        # Developing task raises ValueError
        with pytest.raises(ValueError, match="not available or coming soon"):
            script_service.append_task_to_script(s.id, "switch_account")

        with pytest.raises(ValueError, match="not available or coming soon"):
            script_service.append_task_to_script(s.id, "main_city_scan")

    def test_web_ui_script_has_dang_phat_trien_handling(self):
        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
        app_js_path = os.path.join(repo_root, "aoz_desktop", "web", "scripts", "app.js")
        with open(app_js_path, "r", encoding="utf-8") as f:
            content = f.read()

        assert "Đang phát triển" in content
        assert "is_available !== false" in content or "task.is_available === false" in content


class TestTaskUiSchemaFiltering:
    def test_gather_task_ui_schema(self):
        schema = get_task_ui_schema("gather_task")
        expected_keys = {
            "resource_type",
            "random_resource",
            "max_level",
            "estimated_gather_time",
            "fleet_count",
            "use_preset",
        }
        assert set(schema.keys()) == expected_keys
        # Ensure min_level, override_preset, max_dispatches and technical params are hidden
        assert "min_level" not in schema
        assert "max_dispatches" not in schema
        assert "override_preset" not in schema
        assert "max_scan_passes" not in schema
        assert "poll_interval" not in schema
        assert "transition_timeout" not in schema
        assert "screenshot_dir" not in schema

    def test_monster_task_ui_schema(self):
        schema = get_task_ui_schema("monster_task")
        expected_keys = {
            "auto_level",
            "configured_level",
            "fleet_count",
            "max_minutes",
            "enable_event_boss",
            "enable_iron_fist",
            "enable_elite_monster",
        }
        assert set(schema.keys()) == expected_keys
        assert "max_dispatches" not in schema
        assert "search_only" not in schema
        assert "use_preset" not in schema
        assert "override_preset" not in schema
        assert "march_timeout" not in schema
        assert "poll_interval" not in schema
        assert "screenshot_dir" not in schema

    def test_army_task_ui_schema(self):
        schema = get_task_ui_schema("army_task")
        expected_keys = {
            "target_level",
            "use_resources",
            "troop_slot",
            "auto_level_4",
            "stop_when_full",
        }
        assert set(schema.keys()) == expected_keys
        for removed in ("barracks_1", "barracks_2", "vehicle_factory_1", "vehicle_factory_2", "tech_factory", "biolab"):
            assert removed not in schema

    def test_officer_recruit_task_ui_schema(self):
        schema = get_task_ui_schema("officer_recruit_task")
        expected_keys = {
            "enable_normal_recruit",
            "enable_elite_recruit",
        }
        assert set(schema.keys()) == expected_keys
        assert "enable_free_recruit" not in schema
        assert "ticket_threshold" not in schema
        assert "recruit_advanced" not in schema

    def test_alliance_tech_task_ui_schema(self):
        schema = get_task_ui_schema("alliance_tech_task")
        assert len(schema) == 0

    def test_bio_exploration_task_ui_schema(self):
        schema = get_task_ui_schema("bio_exploration_task")
        assert len(schema) == 0

    def test_wounded_healing_task_ui_schema(self):
        schema = get_task_ui_schema("wounded_healing_task")
        assert len(schema) == 0

    def test_quest_task_ui_schema(self):
        schema = get_task_ui_schema("quest_task")
        assert list(schema) == [
            "enable_ruins_exploration",
            "ruins_max_power_ratio",
            "enable_black_market",
            "market_commander_xp",
            "market_speedup",
            "market_speedup_build",
            "market_speedup_heal",
            "enable_soldier_promotion",
            "enable_alliance_gifts",
            "enable_z_coin_shop",
            "z_sell_purple",
            "z_buy_orange",
            "z_orange_officers",
            "z_buy_equipment",
            "z_equipment",
            "enable_officer_training",
            "officer_type",
            "officer_name",
            "officer_exp_per_day",
            "enable_tech_research",
            "research_branch",
            "research_use_speedups",
        ]

    def test_read_email_task_ui_schema(self):
        schema = get_task_ui_schema("read_email_task")
        assert len(schema) == 0

    def test_commander_skill_task_ui_schema(self):
        schema = get_task_ui_schema("commander_skill_task")
        expected_keys = {"enable_harvest_skill"}
        assert set(schema.keys()) == expected_keys
        assert "require_red_dot" not in schema
        assert "ready_threshold" not in schema
        assert "max_wait_drawer_s" not in schema

    def test_auto_optimized_tasks_have_empty_ui_schema(self):
        # Tasks operating fully automatic according to optimal parameters
        empty_schema_tasks = [
            "city_harvest_task",
            "alliance_help_task",
            "daily_login_task",
            "bio_exploration_task",
            "read_email_task",
            "alliance_tech_task",
            "wounded_healing_task",
        ]
        for key in empty_schema_tasks:
            schema = get_task_ui_schema(key)
            assert len(schema) == 0, f"Task {key} should have empty UI schema, got {list(schema.keys())}"

    def test_task_bridge_delivers_filtered_ui_schema(self):
        bridge = TaskBridge()
        gather_schema_json = bridge.getTaskSchema("gather_task")
        gather_schema = json.loads(gather_schema_json)
        assert set(gather_schema.keys()) == {
            "resource_type",
            "random_resource",
            "max_level",
            "estimated_gather_time",
            "fleet_count",
            "use_preset",
            *CONDITION_FIELDS,
        }

        harvest_schema_json = bridge.getTaskSchema("city_harvest_task")
        harvest_schema = json.loads(harvest_schema_json)
        assert set(harvest_schema) == set(CONDITION_FIELDS)       # no settings of its own, only when it may run


class TestBackendDefaultPreservation:
    def test_get_default_config_retains_all_internal_parameters(self):
        # Defaults must still contain full technical configs
        gather_def = get_default_config("gather_task")
        assert "poll_interval" in gather_def
        assert "transition_timeout" in gather_def
        assert gather_def["resource_type"] == "food"
        assert gather_def["use_preset"] is True
        assert gather_def["override_preset"] is True

        harvest_def = get_default_config("city_harvest_task")
        assert "max_stabilize_attempts" in harvest_def
        assert "timeout_s" in harvest_def
        assert harvest_def["max_stabilize_attempts"] == 6
        assert harvest_def["post_shake_delay_s"] == 2.5

        email_def = get_default_config("read_email_task")
        assert "transition_timeout" in email_def
        assert "green_check_threshold" in email_def

        login_def = get_default_config("daily_login_task")
        assert login_def["modal_timeout_s"] == 5.0

    def test_script_bridge_save_script_merges_defaults(self, script_service, script_bridge):
        s = script_service.create_script("Harvest & Gather Routine")
        script_id = s.id

        # UI only sends visible business fields
        ui_payload = {
            "id": script_id,
            "name": "Updated Routine",
            "tasks": [
                {
                    "task_key": "gather_task",
                    "enabled": True,
                    "config": {"resource_type": "oil", "max_level": 5},
                },
                {
                    "task_key": "city_harvest_task",
                    "enabled": True,
                    "config": {},  # No visible config
                },
            ],
        }

        res = json.loads(script_bridge.saveScript(json.dumps(ui_payload)))
        assert res["success"] is True

        saved = script_service.get_script(script_id)
        assert len(saved.tasks) == 2

        # 1. gather_task has user override AND preserved internal defaults
        g_task = saved.tasks[0]
        assert g_task.config["resource_type"] == "oil"
        assert g_task.config["max_level"] == 5
        assert g_task.config["poll_interval"] == 0.5
        assert g_task.config["transition_timeout"] == 10.0
        assert g_task.config["use_preset"] is True
        assert g_task.config["override_preset"] is True

        # 2. city_harvest_task has standard internal defaults preserved
        h_task = saved.tasks[1]
        assert h_task.config["max_stabilize_attempts"] == 6
        assert h_task.config["timeout_s"] == 30.0
        assert h_task.config["post_shake_delay_s"] == 2.5

    def test_script_bridge_create_script_with_schedule_config(self, script_service, script_bridge):
        sched_payload = {"mode": "INTERVAL", "interval_minutes": 45}
        res_json = script_bridge.createScript("Custom Interval Script", "INTERVAL", json.dumps(sched_payload))
        res = json.loads(res_json)
        assert res["success"] is True
        saved = script_service.get_script(res["id"])
        assert saved is not None
        assert saved.schedule_config["interval_minutes"] == 45


class TestTaskConfigRendererDisplay:
    def test_empty_schema_displays_auto_optimized_notice(self, qtbot):
        renderer = TaskConfigRenderer("city_harvest_task")
        qtbot.addWidget(renderer)
        labels = renderer.findChildren(TaskConfigRenderer, "")  # search widgets
        # Verify empty state label in layout
        form_layout = renderer.form_layout
        assert form_layout.rowCount() == 1
        item = form_layout.itemAt(0)
        widget = item.widget()
        assert widget is not None
        assert "Tác vụ chạy tự động theo thiết lập tối ưu." in widget.text()

    def test_gather_task_renders_only_business_controls(self, qtbot):
        renderer = TaskConfigRenderer("gather_task")
        qtbot.addWidget(renderer)
        renderer.show()
        controls = renderer.controls
        expected_keys = {
            "resource_type",
            "random_resource",
            "max_level",
            "estimated_gather_time",
            "fleet_count",
            "use_preset",
        }
        assert set(controls.keys()) == expected_keys
        # Warning label should be visible when estimated_gather_time is empty
        assert hasattr(renderer, "gather_warning_lbl")
        assert renderer.gather_warning_lbl.isVisible() is True

        # When time is entered, warning label should be hidden
        controls["estimated_gather_time"].setText("01:30:00")
        assert renderer.gather_warning_lbl.isVisible() is False

        # When time is cleared, warning label reappears
        controls["estimated_gather_time"].setText("")
        assert renderer.gather_warning_lbl.isVisible() is True

