"""Regression coverage for the parameterless Alliance Science desktop UI."""

from pathlib import Path

from alliance_tech_task import AllianceTechConfig
from aoz_desktop.core.task_registry import (
    TASK_CONFIG_SCHEMAS,
    TaskRegistry,
    get_task_ui_schema,
    has_user_parameters,
)


def test_alliance_science_has_empty_ui_schema() -> None:
    assert get_task_ui_schema("alliance_tech_task") == {}


def test_alliance_science_is_declaratively_parameterless() -> None:
    assert has_user_parameters("alliance_tech_task") is False
    assert TaskRegistry().has_user_parameters("alliance_tech_task") is False


def test_parameterized_tasks_remain_configurable() -> None:
    assert has_user_parameters("gather_task") is True
    assert has_user_parameters("monster_task") is True


def test_alliance_science_internal_schema_is_preserved() -> None:
    schema = TASK_CONFIG_SCHEMAS["alliance_tech_task"]
    assert "max_individual_donations" in schema
    assert "accept_quick_donate" in schema


def test_alliance_science_runtime_defaults_are_preserved() -> None:
    config = AllianceTechConfig()
    assert config.max_individual_donations == 4
    assert config.accept_quick_donate is True


def test_available_task_metadata_exposes_parameter_capability() -> None:
    tasks = {task.key: task for task in TaskRegistry().get_available_tasks()}
    assert tasks["alliance_tech_task"].has_user_parameters is False
    assert tasks["gather_task"].has_user_parameters is True
    assert tasks["monster_task"].has_user_parameters is True


def test_web_ui_uses_declarative_parameterless_contract() -> None:
    root = Path(__file__).resolve().parents[2]
    renderer = (root / "aoz_desktop/web/scripts/task_config_renderer.js").read_text(encoding="utf-8")
    app = (root / "aoz_desktop/web/scripts/app.js").read_text(encoding="utf-8")
    html = (root / "aoz_desktop/web/index.html").read_text(encoding="utf-8")

    assert "hasUserParameters: function(schema)" in renderer
    assert "'max_individual_donations', 'accept_quick_donate'" in renderer
    assert 'id="col3-task-automatic-card"' in html
    assert "this.taskHasUserParameters(taskKey, schema)" in app
    assert "badgeEl.innerText = 'Tự động'" in app
