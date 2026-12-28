"""Alliance gifts, Z coins, officer training and research: checkboxes, order, due check, routes and form description."""
import sys
from types import SimpleNamespace
from unittest.mock import patch

import pytest

pytest.importorskip("winrt.windows.media.ocr")

import daily_config
from aoz_desktop.core import task_registry as registry
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from tests.desktop.test_daily_jobs import Jobs, cycle, farm, run  # noqa: F401

NEW = {"enable_tech_research": ("tech_research", "TechResearch", "ResearchLedger"),
       "enable_officer_training": ("officer_training", "OfficerTraining", "OfficerTrainingLedger"),
       "enable_z_coin_shop": ("z_coin_shop", "ZCoinShop", "ZCoinLedger"),
       "enable_alliance_gifts": ("alliance_gifts", "AllianceGifts", "AllianceLedger")}
ORDER = ["alliance_gifts", "z_coin_shop", "officer_training", "tech_research"]
ALL_ON = {key: True for key in NEW}


class NewJobs(Jobs):
    def __init__(self, broken=""):
        super().__init__()
        self.args = {}

        def fake(module):
            def build(_adapter, *args, **kw):
                self.args[module] = args, kw

                def work():
                    self.ran.append(module)
                    if module == broken:
                        raise RuntimeError("boom")
                    return SimpleNamespace(summary=f"{module} xong")
                return SimpleNamespace(run=work)
            return build
        self.patches += tuple(patch(f"{module}.{cls}", fake(module)) for module, cls, _ in NEW.values())


def test_all_off_by_default():
    config = registry.get_default_config("quest_task")
    assert not any(config[k] for k in NEW) and config["research_branch"] == "resources"
    assert not config["z_sell_purple"] and not config["z_buy_orange"] and not config["z_buy_equipment"] and config["z_equipment"] == [] and not config["research_use_speedups"]
    jobs = NewJobs()
    run(config, jobs)
    assert jobs.ran == ["claim"]


def test_order_and_arguments():
    jobs = NewJobs()
    res = run({**ALL_ON, "research_branch": "military"}, jobs)
    assert jobs.ran == ORDER + ["claim"] and all(f"{m} xong" in res.summary for m in ORDER)
    assert jobs.args["tech_research"][0][0]["research_branch"] == "military"
    assert callable(jobs.args["alliance_gifts"][1]["go_to_alliance"])
    for module in ORDER[1:]:
        assert callable(jobs.args[module][1]["go_to_start"])


def test_one_error_does_not_stop_the_others():
    jobs = NewJobs("z_coin_shop")
    res = run(ALL_ON, jobs)
    assert res.success and jobs.ran == ORDER + ["claim"] and "Giao dịch xu Z lỗi: boom" in res.summary


def test_missing_module_is_skipped(farm):  # noqa: F811
    with patch.dict(sys.modules, {"z_coin_shop": None}):
        ledgers = farm.runner._daily_job_ledgers("acc1", ALL_ON)
        assert "_z_coin_ledger" not in ledgers and "_research_ledger" in ledgers
        with patch("tech_research.TechResearch", lambda *a, **k: SimpleNamespace(run=lambda: SimpleNamespace(summary="ok"))):
            assert run({"enable_z_coin_shop": True, "enable_tech_research": True}, Jobs()).success


@pytest.mark.parametrize("key", list(NEW))
def test_runs_before_the_monsters_when_due(farm, key):  # noqa: F811
    module, _, ledger = NEW[key]
    farm.script.tasks[1].config = {key: True}
    farm.storage.save_script(farm.script)
    for due, wanted in ((True, [module, "monster", "claim"]), (False, ["monster", "claim"])):
        jobs = NewJobs()
        with patch(f"{module}.{ledger}.is_due", lambda *a, **k: due):
            cycle(farm, jobs)
        assert jobs.ran == wanted


def test_busy_lab_costs_nothing(farm):  # noqa: F811
    farm.script.tasks[1].config = {"enable_tech_research": True}
    farm.storage.save_script(farm.script)
    farm.runner._daily_job_ledgers("acc1", {"enable_tech_research": True})["_research_ledger"].mark_busy(7200)
    with patch.object(farm.runner, "_execute_single_task_with_recovery") as execute:
        farm.runner._run_daily_jobs_first(farm.profile, "acc1", farm.script.id, 0, farm.script.tasks)
    execute.assert_not_called()


def test_seven_day_plan_gets_its_challenge_ledger(farm):  # noqa: F811
    from seven_day_plan_task import ChallengeLedger, SevenDayPlanConfig
    seen = {}

    class Task:
        def __init__(self, _adapter, config=None):
            seen["ledger"] = config.challenge_ledger

        def run(self):
            return SimpleNamespace(value="DONE")
    farm.scripts.append_task_to_script(farm.script.id, "seven_day_plan_task")
    farm.script.tasks = farm.scripts.get_script(farm.script.id).tasks
    from entry_recovery import EntryState
    with patch("seven_day_plan_task.SevenDayPlanTask", Task), patch("entry_recovery.EntryRecovery") as recovery:
        recovery.return_value.detect_state.return_value = (EntryState.MAIN_CITY, .99)
        recovery.return_value.is_modal_container_confirmed.return_value = (False, "")
        recovery.return_value.safe_return_to_target.return_value = (True, EntryState.MAIN_CITY, "ok")
        farm.runner._execute_single_task_with_recovery(farm.profile, "acc1", farm.script.id, 0, "seven_day_plan_task")
    assert isinstance(seen["ledger"], ChallengeLedger) and SevenDayPlanConfig().challenge_ledger is None


@pytest.mark.parametrize("name, swipes", [
    ("_go_to_gate", [("UP", 250), ("RIGHT", 80)]), ("_go_to_science", [("LEFT", 170), ("DOWN", 50)]),
    ("_go_to_alliance", [("LEFT", 230)]), ("_go_to_command", [("RIGHT", 150), ("UP", 50)]),
    ("_go_to_distribution", [("LEFT", 260), ("LEFT", 90), ("UP", 300)])])
def test_camera_routes(name, swipes):
    done = []

    class City:
        def __init__(self, adapter):
            self.navigator = SimpleNamespace(execute_swipe_step=lambda s: done.append((s.direction, s.distance)))

        def reset_to_main_zone(self):
            return True
    with patch("building_upgrade_task.BuildingUpgradeTask", City):
        assert getattr(UnifiedTaskAdapter("quest_task", None), name)()
    assert done == swipes


# -- form --------------------------------------------------------------------
def test_form_groups_follow_their_job():
    schema = registry.get_task_ui_schema("quest_task")
    keys = list(schema)
    for key, prop in schema.items():
        parent = prop.get("visible_if")
        assert not parent or (parent in keys and keys.index(parent) < keys.index(key))
    assert schema["research_branch"]["widget"] == "radio" and len(schema["research_branch"]["enum"]) == 4
    assert schema["z_orange_officers"]["visible_if"] == "z_buy_orange"


def test_officer_lists_come_from_the_files():
    files = {"officers.json": {"types": [{"id": "a", "name": "Nội chính"}, {"id": "b", "name": "Chiến lược"}],
                               "officers": [{"id": "x", "name": "X", "type": "b"}, {"id": "y", "name": "Y", "type": "b"}]},
             "z_orange_officers.json": [{"id": "tifa", "name": "Tifa"}],
             "z_equipment.json": [{"id": "mu", "name": "Mũ"}]}
    with patch.object(daily_config, "load_json", lambda name, default: files[name]):
        schema = registry.get_task_ui_schema("quest_task")
    assert schema["officer_type"]["default"] == "b" and schema["officer_name"]["default"] == "x"
    assert schema["officer_name"]["options_by_parent"] == {"field": "officer_type", "values": {"a": [], "b": ["x", "y"]}}
    assert schema["z_orange_officers"]["enum_titles"] == {"tifa": "Tifa"}
    assert schema["z_equipment"]["enum_titles"] == {"mu": "Mũ"} and schema["z_equipment"]["visible_if"] == "z_buy_equipment"


def test_missing_files_leave_empty_lists():
    with patch.object(daily_config, "load_json", lambda name, default: default):
        schema = registry.get_task_ui_schema("quest_task")
    assert schema["officer_name"]["enum"] == [] and schema["z_orange_officers"]["enum"] == [] and schema["z_equipment"]["enum"] == []


def test_config_helpers():
    cfg = {"a": "true", "b": "9000", "c": "x, y", "d": None, "e": ["p", 3]}
    assert daily_config.ticked(cfg, "a") and not daily_config.ticked(cfg, "d") and not daily_config.ticked(None, "a")
    assert daily_config.number(cfg, "b", 1, 0, 500) == 500 and daily_config.number(cfg, "c", 7, 0, 9) == 7
    assert daily_config.names(cfg, "c") == ["x", "y"] and daily_config.names(cfg, "e") == ["p", "3"]
    assert daily_config.text(cfg, "a", "z", ("z",)) == "z" and daily_config.load_json("khong_co.json", []) == []
