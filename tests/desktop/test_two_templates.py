"""The two script templates of a city (until level 12, from level 13), driven through the real pipeline.

Only the phone is replaced: the login, the reading of the level on the map and the tasks themselves.
"""
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import entry_recovery
from monster_auto import MonsterLedger
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_adapter import TaskExecutionResult
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.runtime import engine as engine_module
from aoz_desktop.runtime.engine import ProfileRunner
from aoz_desktop.runtime.run_conditions import RunLedger, run_day
from aoz_desktop.runtime.scheduler import PriorityScheduler, growing_wake
from aoz_desktop.services.default_scripts import (
    DEFAULT_SCRIPTS, EARLY_SCRIPT_ID as EARLY, NEW_ACCOUNT_SCRIPT_ID, STEADY_SCRIPT_ID as STEADY, seed_default_scripts,
)
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService

HOUR = 3600.0
EXPAND, PLAN7 = "city_expansion_task", "seven_day_plan_task"


class Farm:
    """One phone with real services; *results* tells what a task reports, *shown* the level on the map."""

    def __init__(self, tmp_path, monkeypatch):
        self.path = str(tmp_path / "s.enc")
        self.storage = EncryptedLocalStorage(self.path, machine_id="m")
        self.profiles, self.scripts = ProfileService(self.storage), ScriptService(self.storage, TaskRegistry())
        seed_default_scripts(self.scripts)
        self.profile = self.profiles.create_profile(name="P", device_type="PHONE", device_id="p1")
        self.a, self.b = (self.profiles.add_farm_account(self.profile.id, n, f"{n}@x", "gia") for n in "AB")
        self.scheduler = PriorityScheduler()
        self.ran, self.configs, self.results, self.logins, self.told = [], {}, {}, [], []
        self.shown = {}                      # account -> level the map shows; missing = not readable
        farm, states = self, entry_recovery.EntryState

        class Recovery:
            def __init__(self, *_a, **_k): pass
            def capture_screenshot(self): return object()
            def detect_state(self, _s): return states.MAIN_CITY, 1.0
            def is_modal_container_confirmed(self, _s): return False, ""
            def safe_return_to_target(self, target_state, **_k): return True, target_state, "OK"
            def ensure_entry_state(self, target_state, **_k): return True, target_state

        class Task:
            def __init__(self, task_key, **_k): self.task_key = task_key

            def execute(self, config):
                farm.ran.append(self.task_key)
                farm.configs[self.task_key] = config
                made = farm.results.get(self.task_key, {})
                made = made() if callable(made) else made
                return TaskExecutionResult(**{"task_key": self.task_key, "success": True, "status": "COMPLETED",
                                              "result_type": "SUCCESS", "summary": "ok", "elapsed_seconds": 0.0, **made})

        monkeypatch.setattr(entry_recovery, "EntryRecovery", Recovery)
        monkeypatch.setattr(engine_module, "UnifiedTaskAdapter", Task)
        monkeypatch.setattr(engine_module, "save_debug_frame", lambda *a: None)
        monkeypatch.setattr(engine_module.time, "sleep", lambda s: None)
        self.runner = self.make_runner()

    def make_runner(self):
        r = ProfileRunner(profile_id=self.profile.id, profile_service=self.profiles, script_service=self.scripts,
                          scheduler=self.scheduler, startup_orchestrator=MagicMock(), device_adapter_factory=lambda _p: object())
        r._startup_orchestrator.wait_out_maintenance.return_value = False
        r._device_adapter = object()
        r.FULL_VISIT_S = 0.0                 # every run is the whole script; see test_short_visit_and_waiting
        r._resource_safe_point = lambda *_a, **_k: None
        r._reopen_game_if_closed = lambda *_a, **_k: False
        r._daily_job_due = lambda *_a: False
        r._challenge_first = lambda *_a: None
        r._tell_user = lambda title, message: self.told.append((title, message))

        def login(_profile, account_id, *_a):
            self.logins.append(account_id)
            r._current_account_id = r._verified_account_id = r._name_read = account_id
            return True

        def on_map(account_id, _capture):
            if account_id in self.shown:
                r._note_city_level(account_id, self.shown[account_id])

        r._ensure_account, r._read_city_level_on_map = login, on_map
        return r

    def assign(self, *script_ids):
        for order, sid in enumerate(script_ids):
            self.profiles.set_profile_script_toggle(self.profile.id, sid, True, order)

    def level(self, level, account=None, confirmed=True, at=None):
        """What earlier runs found out about the city."""
        saved = self.storage.get_account((account or self.a).id)
        saved.city_level, saved.city_level_at = level, at or time.time() - HOUR
        if confirmed:
            saved.city_stage = {"level": level, "seen": level, "seen_run": 1.0}
        self.storage.save_account(saved)

    def run(self, script_id, account=None, priority=0):
        self.runner._cycle_deferred = False
        self.ran.clear()
        self.logins.clear()
        start = len(self.runner.task_history)
        done = self.runner._execute_script_pipeline_locked(self.profile, (account or self.a).id, script_id, priority)
        self.why = {t["task_key"]: t["reason"] for t in self.runner.task_history[start:] if t["status"] == "SKIPPED"}
        return done

    def due(self, script_id, account=None):
        """Minutes from now until the next run of this script; None = not in the schedule."""
        found = [q.due_timestamp for q in self.scheduler._queue
                 if (q.account_id, q.script_id) == ((account or self.a).id, script_id)]
        assert len(found) < 2
        return round((found[0] - time.time()) / 60) if found else None

    def key(self, script_id, account=None):
        return self.profile.id, (account or self.a).id, script_id

    def wake(self, script_id, building=None, gather=None, account=None):
        now, key = time.time(), self.key(script_id, account)
        if building is not None:
            self.scheduler._building_wakes[key] = now + building * 60
        if gather is not None:
            self.scheduler._gather_wakes[key] = now + gather * 60


@pytest.fixture
def farm(tmp_path, monkeypatch):
    return Farm(tmp_path, monkeypatch)


def wakes_at(minutes, **more):
    return lambda: {"next_wake_at": time.time() + minutes * 60, **more}


# -- the templates themselves ---------------------------------------------------------------------------------------
def test_the_new_templates_and_nothing_else_changed(farm):
    early, steady = farm.scripts.get_script(EARLY), farm.scripts.get_script(STEADY)
    assert (early.name, early.level_from, early.level_to, early.monster_first) == ("Mẫu đầu - Cấp 1 đến 12", 1, 12, False)
    assert (steady.name, steady.level_from, steady.level_to, steady.monster_first) == ("Mẫu sau - Từ cấp 13", 13, 0, True)
    assert [t.task_key for t in early.tasks] == [
        "city_expansion_task", "seven_day_plan_task", "read_email_task", "quest_task", "city_development_task",
        "city_harvest_task", "wounded_healing_task", "alliance_help_task", "army_task", "monster_task", "gather_task"]
    assert [t.task_key for t in steady.tasks] == [
        "monster_task", "city_harvest_task", "alliance_tech_task", "commander_skill_task", "wounded_healing_task",
        "army_task", "alliance_help_task", "quest_task", "read_email_task", "officer_recruit_task", "bio_exploration_task",
        "building_upgrade_task", "gather_task"]
    config = {t.task_key: t.config for t in early.tasks}
    monster = config["monster_task"]
    assert [monster[k] for k in ("auto_level", "cond_from_level", "cond_max_runs", "cond_min_hours", "cond_rest_hours")] \
        == [True, 8, 2, 6, 4]
    assert (config["army_task"]["target_level"], config["army_task"]["cond_from_level"]) == (0, 8)
    assert config["city_harvest_task"]["cond_min_hours"] == 4
    assert all(not s.get("level_from") and s.get("monster_first", True) for s in DEFAULT_SCRIPTS[:3])


def test_they_are_added_once_to_a_storage_that_has_the_first_three(farm):
    storage = farm.storage
    mine = farm.scripts.get_script(NEW_ACCOUNT_SCRIPT_ID)
    mine.name = "Của tôi"
    storage.save_script(mine)
    for sid in (EARLY, STEADY):
        storage.delete_script(sid)
    storage.save_raw_setting("default_scripts_seeded", [s["id"] for s in DEFAULT_SCRIPTS[:3]])
    assert seed_default_scripts(farm.scripts) is True and seed_default_scripts(farm.scripts) is False
    assert farm.scripts.get_script(NEW_ACCOUNT_SCRIPT_ID).name == "Của tôi"
    farm.scripts.delete_script(EARLY)
    assert seed_default_scripts(farm.scripts) is False and farm.scripts.get_script(EARLY) is None
    assert not farm.scripts.is_script_assigned_enabled(farm.profile.id, farm.a.id, STEADY)       # not assigned by itself


def test_level_range_and_monster_place_go_through_the_script_service(farm):
    from aoz_desktop.core.models import ScriptTaskItem
    tasks = [ScriptTaskItem(task_key=k) for k in ("quest_task", "gather_task", "monster_task", "army_task")]
    made = farm.scripts.create_script("X", tasks=list(tasks), level_from=5, level_to=9, monster_first=False)
    assert [t.task_key for t in made.tasks] == ["quest_task", "monster_task", "army_task", "gather_task"]
    copy = farm.scripts.duplicate_script(made.id, "Y")
    assert (copy.level_from, copy.level_to, copy.monster_first) == (5, 9, False)
    copy.level_to, copy.monster_first = 0, True
    copy = farm.scripts.update_script(copy)
    again = ScriptService(EncryptedLocalStorage(farm.path, machine_id="m")).get_script(copy.id)
    assert (again.level_from, again.level_to, again.tasks[0].task_key) == (5, 0, "monster_task")
    with pytest.raises(ValueError):
        farm.scripts.create_script("Z", level_from=9, level_to=5)


def test_conditions_are_kept_on_all_three_tiers_and_zero_clears_them(farm):
    farm.assign(EARLY)
    read = lambda: farm.scripts.get_effective_task_config(farm.a.id, EARLY, "monster_task", farm.profile.id)["cond_max_runs"]
    assert read() == 2
    farm.scripts.set_profile_task_override(farm.profile.id, EARLY, "monster_task", config_override={"cond_max_runs": 3})
    assert read() == 3
    farm.scripts.set_account_task_override(farm.a.id, EARLY, "monster_task", config_override={"cond_max_runs": 0})
    assert read() == 0
    farm.level(9)
    RunLedger(farm.storage, farm.a.id).success("monster_task")
    farm.scripts.set_account_task_override(farm.a.id, EARLY, "monster_task", config_override={"cond_min_hours": 0})
    farm.run(EARLY)
    assert "monster_task" in farm.ran


# -- conditions in the pipeline --------------------------------------------------------------------------------------
def test_level_conditions_skip_with_a_reason_and_are_not_passed_on(farm):
    farm.assign(EARLY)
    farm.level(7)
    assert farm.run(EARLY) is True
    assert farm.why["monster_task"] == farm.why["army_task"] == "Chờ cấp 8, hiện cấp 7"
    assert "monster_task" not in farm.ran and farm.ran[0] == EXPAND and farm.ran[-1] == "gather_task"
    farm.level(8)
    farm.run(EARLY)
    assert "monster_task" in farm.ran and farm.ran.index("monster_task") > farm.ran.index(EXPAND)
    assert not [k for config in farm.configs.values() for k in config if k.startswith("cond_")]


def test_unknown_level_keeps_the_level_tasks_out(farm):
    farm.assign(EARLY)
    farm.run(EARLY)
    assert farm.why["monster_task"] == "Chờ đọc được cấp thành phố" and EXPAND in farm.ran


def test_two_good_monster_runs_a_day_failed_and_empty_ones_do_not_count(farm):
    farm.assign(EARLY)
    farm.level(9)
    book = RunLedger(farm.storage, farm.a.id)
    farm.results["monster_task"] = {"telemetry": {"dispatched_fleets": 0}}
    farm.run(EARLY)
    assert book.record("monster_task") == {}
    farm.results["monster_task"] = {"success": False, "status": "FAILED", "result_type": "FAILED"}
    farm.run(EARLY)
    assert book.record("monster_task")["fails"] == 1
    farm.results["monster_task"] = {"telemetry": {"dispatched_fleets": 2}}
    farm.run(EARLY)
    assert book.record("monster_task")["runs"] == 1
    farm.run(EARLY)
    assert "cách nhau 6 giờ" in farm.why["monster_task"]
    farm.storage.save_raw_setting(f"task_runs:{farm.a.id}", {"monster_task": {
        "day": run_day(time.time()), "runs": 2, "last_ok": time.time() - 7 * HOUR}})
    farm.run(EARLY)
    assert farm.why["monster_task"] == "Đã đủ 2/2 lượt hôm nay"


def test_three_failures_rest_four_hours(farm):
    farm.assign(EARLY)
    farm.level(9)
    farm.results["monster_task"] = {"success": False, "status": "FAILED", "result_type": "FAILED"}
    for _ in range(3):
        farm.run(EARLY)
        assert "monster_task" in farm.ran
    farm.run(EARLY)
    assert "sau 3 lần hỏng" in farm.why["monster_task"] and "monster_task" not in farm.ran


def test_bubbles_collected_by_city_development_replace_the_harvest(farm):
    farm.assign(EARLY)
    farm.level(5)
    farm.results["city_development_task"] = {"telemetry": {"harvested": True}}
    farm.run(EARLY)
    assert "city_development_task" in farm.ran and "cách nhau 4 giờ" in farm.why["city_harvest_task"]
    farm.storage.save_raw_setting(f"task_runs:{farm.a.id}", {"city_harvest_task": {"last_ok": time.time() - 4.1 * HOUR}})
    farm.results["city_development_task"] = {}
    farm.run(EARLY)
    assert "city_harvest_task" in farm.ran


def test_monster_ledger_only_with_the_automatic_level(farm, monkeypatch):
    import sys
    made = MagicMock()
    monkeypatch.setitem(sys.modules, "monster_auto", SimpleNamespace(MonsterLedger=lambda storage, account: (made, account)))
    farm.assign(EARLY)
    farm.level(9)
    farm.run(EARLY)
    assert farm.configs["monster_task"]["_monster_ledger"] == (made, farm.a.id)
    farm.scripts.set_account_task_override(farm.a.id, EARLY, "monster_task", config_override={
        "auto_level": False, "cond_min_hours": 0, "cond_max_runs": 0})
    farm.run(EARLY)
    assert "_monster_ledger" not in farm.configs["monster_task"]


def test_recruiting_waits_while_the_main_building_lacks_resources(farm):
    farm.assign(EARLY)
    farm.level(9)
    farm.results[EXPAND] = {"result_type": "INSUFFICIENT_RESOURCES"}
    farm.run(EARLY)
    assert "thiếu tài nguyên" in farm.why["army_task"]
    farm.results[EXPAND] = {"result_type": "OUT_OF_SPEEDUPS"}
    farm.run(EARLY)
    assert "army_task" in farm.ran


def script_of(farm, *tasks, **more):
    from aoz_desktop.core.models import ScriptTaskItem
    made = farm.scripts.create_script("Của tôi", tasks=[ScriptTaskItem(task_key=k, config=c) for k, c in tasks], **more)
    farm.assign(made.id)
    return made


def test_a_script_without_conditions_runs_every_time(farm):
    mine = script_of(farm, ("quest_task", {}), ("read_email_task", {}), schedule_config={"interval_minutes": 30})
    farm.level(9, confirmed=False)
    for _ in range(3):
        assert farm.run(mine.id) is True
        assert farm.ran == ["quest_task", "read_email_task"] and farm.due(mine.id) == 30
    assert farm.storage.get_account(farm.a.id).city_stage is None


def test_when_every_step_is_left_out_the_script_sleeps_until_the_first_may_run(farm):
    mine = script_of(farm, ("quest_task", {"cond_min_hours": 5}), ("read_email_task", {"cond_min_hours": 3}),
                     schedule_config={"interval_minutes": 5})
    farm.run(mine.id)
    assert farm.ran == ["quest_task", "read_email_task"] and farm.due(mine.id) == 5
    farm.run(mine.id)
    assert farm.ran == [] and farm.due(mine.id) == 180


def test_only_level_conditions_left_out_look_again_after_hours_not_at_once(farm):
    mine = script_of(farm, ("quest_task", {"cond_from_level": 20}), schedule_config={"interval_minutes": 5})
    farm.level(9, confirmed=False)
    farm.run(mine.id)
    assert farm.ran == [] and farm.due(mine.id) == 180


def test_steps_run_while_monster_fleets_are_out_obey_the_conditions(farm):
    mine = script_of(farm, ("monster_task", {}), ("quest_task", {"cond_from_level": 20}), ("read_email_task", {}),
                     ("gather_task", {}))
    farm.level(9, confirmed=False)
    seen = []

    def fight():
        go = farm.configs["monster_task"]["_run_while_waiting"]
        seen.extend([go(60), go(60)])
        return {}
    farm.results["monster_task"] = fight
    farm.run(mine.id)
    assert seen == [True, False] and farm.ran == ["monster_task", "read_email_task", "gather_task"]
    assert farm.why == {"quest_task": "Chờ cấp 20, hiện cấp 9"}


def test_daily_jobs_and_early_fights_obey_the_conditions(farm):
    mine = script_of(farm, ("army_task", {}), ("quest_task", {"cond_from_level": 20}), (PLAN7, {"cond_from_level": 20}))
    farm.level(9, confirmed=False)
    del farm.runner._daily_job_due, farm.runner._challenge_first
    farm.runner._daily_job_due = lambda *_a: True
    farm.run(mine.id)
    assert farm.ran == ["army_task"]
    assert ProfileRunner._challenge_first(farm.runner, farm.a.id, mine.id) is None


# -- which template is on turn -----------------------------------------------------------------------------------------
def test_young_city_uses_the_first_template_without_a_login_for_the_second(farm):
    farm.assign(EARLY, STEADY)
    farm.level(9)
    assert not farm.run(STEADY) and farm.logins == [] and farm.ran == []
    assert farm.runner._cycle_deferred and farm.due(STEADY) == 180 and farm.due(EARLY) == 0
    assert farm.run(EARLY) is True and EXPAND in farm.ran
    assert farm.profiles.script_wait_reason(farm.profile.id, farm.a.id, STEADY) == "Chờ cấp 13, hiện cấp 9"
    assert farm.profiles.script_wait_reason(farm.profile.id, farm.a.id, EARLY) is None
    assert farm.profiles.stage_view(farm.a.id) == {"stage": "EARLY", "level": 9, "text": "Mẫu đầu, thành phố cấp 9"}


def test_unknown_level_is_read_at_the_start_and_unreadable_means_first_template(farm):
    farm.assign(EARLY, STEADY)
    farm.shown[farm.a.id] = 6
    farm.run(EARLY)
    assert farm.storage.get_account(farm.a.id).city_level == 6 and EXPAND in farm.ran
    assert farm.run(EARLY, farm.b) is True and EXPAND in farm.ran              # B cannot be read
    assert not farm.run(STEADY, farm.b) and farm.ran == []
    assert farm.profiles.stage_view(farm.b.id)["text"] == "Mẫu đầu, chưa đọc được cấp"


def test_stop_while_the_level_is_read_blocks_nothing(farm):
    farm.assign(EARLY, STEADY)

    def stopped(*_a):
        raise InterruptedError
    farm.runner._read_city_level_on_map = stopped
    assert not farm.run(EARLY) and farm.ran == [] and not farm.runner._cycle_deferred


def test_scripts_of_the_user_get_the_missing_level_read_too(farm):
    mine = script_of(farm, ("quest_task", {}))
    farm.shown[farm.a.id] = 11
    farm.run(mine.id)
    assert farm.storage.get_account(farm.a.id).city_level == 11 and farm.ran == ["quest_task"]


def test_level_13_must_be_seen_in_two_runs_and_the_change_comes_at_the_end(farm):
    farm.assign(EARLY, STEADY)
    farm.level(12)
    gather = {}

    def sent():
        farm.runner._note_city_level(farm.a.id, 13)              # the hall is seen in the middle of the run
        gather["at"] = time.time() + 5 * HOUR
        return {"next_wake_at": gather["at"], "telemetry": {"fleets_out": 2, "fleet_count": 2, "fleets": ["f"]}}
    farm.results["gather_task"] = sent
    farm.run(EARLY)
    assert farm.ran[-1] == "gather_task" and farm.told == []
    assert farm.profiles.stage_view(farm.a.id)["text"] == "Mẫu đầu, thành phố cấp 13 (chờ đọc lại ở một lượt nữa)"
    assert farm.profiles.script_wait_reason(farm.profile.id, farm.a.id, STEADY) == "Đã thấy cấp 13, chờ đọc lại ở một lượt nữa"

    farm.results[EXPAND] = {"telemetry": {"target_reached": True}}      # the last plot is taken in this run
    assert farm.run(EARLY) is True and len(farm.ran) > 5          # the second run is still a whole one of the first template
    assert farm.due(STEADY) == 0 and farm.due(EARLY) == 180
    assert farm.scheduler.get_gather_wake(*farm.key(STEADY)) == gather["at"]
    assert farm.scheduler.get_gather_wake(*farm.key(EARLY)) is None
    assert farm.runner._gather_memory == {(farm.a.id, STEADY): {"refills": 0, "fleets": ["f"]}}
    assert [title for title, _ in farm.told] == ["A: khai phá xong", "A: chuyển sang 'Mẫu sau - Từ cấp 13'"]
    assert farm.profiles.stage_view(farm.a.id)["stage"] == "STEADY"

    farm.run(STEADY)
    assert "alliance_tech_task" in farm.ran
    assert not farm.run(EARLY) and farm.ran == []                  # one way only
    assert farm.profiles.script_wait_reason(farm.profile.id, farm.a.id, EARLY) == "Chỉ chạy đến cấp 12, hiện cấp 13"


def test_the_last_plot_holds_the_first_template_at_13(farm):
    """Main Hall 13 opens one more plot; the second template has no City Expansion."""
    farm.assign(EARLY, STEADY)
    farm.level(12)
    farm.results[EXPAND] = lambda: farm.runner._note_city_level(farm.a.id, 13) or {"telemetry": {"hall_level": 13}}
    farm.run(EARLY)
    farm.run(EARLY)
    stages = farm.profiles.stages
    assert stages.confirmed_level(farm.a.id) == 13 and farm.told == [] and farm.due(STEADY) is None
    assert farm.profiles.stage_view(farm.a.id) == {
        "stage": "EARLY", "level": 13, "text": "Mẫu đầu, thành phố cấp 13 (chờ khai phá xong khu đất cuối)"}
    assert farm.profiles.script_wait_reason(farm.profile.id, farm.a.id, STEADY) == "Chờ khai phá xong khu đất cuối"
    assert not farm.run(STEADY) and farm.ran == []
    farm.results[EXPAND] = {"telemetry": {"target_reached": True, "battles_won": 1}}
    assert farm.run(EARLY) is True and "city_development_task" in farm.ran
    assert [title for title, _ in farm.told if "chuyển sang" in title] == ["A: chuyển sang 'Mẫu sau - Từ cấp 13'"]
    assert farm.due(STEADY) == 0 and farm.profiles.stage_view(farm.a.id)["stage"] == "STEADY"
    farm.run(STEADY)
    assert "alliance_tech_task" in farm.ran and not farm.run(EARLY)
    assert sum("chuyển sang" in title for title, _ in farm.told) == 1


@pytest.mark.parametrize("change", ["days", "switched off", "level 14", "never expanded"])
def test_the_last_plot_never_holds_a_city_for_good(farm, change):
    farm.assign(EARLY, STEADY)
    farm.level(13)
    account = farm.storage.get_account(farm.a.id)
    account.city_progress = {"hall_building": False, "expansion_done": True}
    account.city_stage = {**account.city_stage, "level_at": time.time() - HOUR}
    farm.storage.save_account(account)
    assert farm.profiles.stage_view(farm.a.id)["stage"] == "EARLY"
    farm.profiles.stages.released(farm.profile.id, farm.a.id)
    if change == "switched off":
        farm.scripts.set_profile_task_override(farm.profile.id, EARLY, EXPAND, enabled=False)
    else:
        account = farm.storage.get_account(farm.a.id)
        if change == "days":
            account.city_stage = {**account.city_stage, "level_at": time.time() - 73 * HOUR}
        elif change == "level 14":
            account.city_stage = {**account.city_stage, "level": 14}
        else:
            account.city_progress = {"copy_floors": {"building_farm": 9}}
        farm.storage.save_account(account)
    assert farm.profiles.stage_view(farm.a.id)["stage"] == "STEADY"
    assert not farm.run(EARLY) and farm.due(STEADY) == 0
    farm.run(STEADY)
    assert "alliance_tech_task" in farm.ran


def test_a_level_read_twice_in_one_run_counts_once(farm):
    farm.assign(EARLY, STEADY)
    farm.level(12)
    farm.runner._run_from = 0
    stages = farm.profiles.stages
    account = farm.storage.get_account(farm.a.id)
    account.city_level, account.city_level_at = 13, time.time()
    farm.storage.save_account(account)
    assert not stages.see_level(farm.a.id, 5.0) and not stages.see_level(farm.a.id, 5.0)
    assert stages.see_level(farm.a.id, 6.0) and stages.confirmed_level(farm.a.id) == 13


def test_one_misread_level_never_moves_a_city(farm):
    farm.assign(EARLY, STEADY)
    farm.level(9)
    stages = farm.profiles.stages
    for run, level in enumerate((14, 9, 14, 10), 1):
        account = farm.storage.get_account(farm.a.id)
        account.city_level, account.city_level_at = level, time.time()
        farm.storage.save_account(account)
        stages.see_level(farm.a.id, float(run))
    assert stages.confirmed_level(farm.a.id) == 10


def test_stage_is_kept_after_a_restart_and_forgotten_with_another_login(farm):
    farm.assign(EARLY, STEADY)
    farm.level(13)
    RunLedger(farm.storage, farm.a.id).success("monster_task")
    MonsterLedger(farm.storage, farm.a.id).put(2, {"level": 18, "won_level": 18})
    farm.profiles.record_city_progress(farm.a.id, "city_expansion_task", True, "ALL_DONE", {"target_reached": True}, None)
    assert farm.profiles.city_progress(farm.a.id)
    again = ProfileService(EncryptedLocalStorage(farm.path, machine_id="m"))
    assert again.stage_view(farm.a.id)["stage"] == "STEADY"
    farm.profiles.update_farm_account(farm.a.id, account_name="A2", username="a@x")
    assert farm.profiles.stage_view(farm.a.id)["stage"] == "STEADY"
    farm.profiles.update_farm_account(farm.a.id, username="khac@x")
    assert farm.profiles.stage_view(farm.a.id)["stage"] == "EARLY"
    assert RunLedger(farm.storage, farm.a.id).record("monster_task") == {}
    assert MonsterLedger(farm.storage, farm.a.id).won_level() == 0 and farm.profiles.city_progress(farm.a.id) == {}


def test_grown_account_with_a_known_level_starts_in_the_second_template(farm):
    farm.assign(EARLY, STEADY)
    farm.level(17, confirmed=False)
    farm.shown[farm.a.id] = 17
    assert not farm.run(EARLY) and farm.ran == []
    assert farm.due(STEADY) == 0 and farm.due(EARLY) == 180 and farm.told == []
    farm.run(STEADY)
    assert "alliance_tech_task" in farm.ran and PLAN7 not in farm.ran


def test_only_the_second_template_waits_with_a_reason_and_reads_again_now_and_then(farm):
    farm.assign(STEADY)
    farm.shown[farm.a.id] = 9
    for _ in range(2):
        assert not farm.run(STEADY)
        assert farm.ran == [] and farm.logins == [farm.a.id] and farm.due(STEADY) == 180
    assert farm.profiles.script_wait_reason(farm.profile.id, farm.a.id, STEADY) == "Chờ cấp 13, hiện cấp 9"
    farm.shown[farm.a.id] = 12
    farm.run(STEADY)
    farm.shown[farm.a.id] = 13
    assert not farm.run(STEADY) and farm.due(STEADY) == 35
    assert farm.run(STEADY) is True and "alliance_tech_task" in farm.ran


def test_only_the_first_template_at_13_tells_once_and_goes_on(farm):
    farm.assign(EARLY)
    farm.level(13)
    for _ in range(2):
        assert farm.run(EARLY) is True and "read_email_task" in farm.ran
    assert len(farm.told) == 1 and "đã qua cấp 12" in farm.told[0][0]
    assert farm.profiles.script_wait_reason(farm.profile.id, farm.a.id, EARLY) is None


def test_switches_of_the_user_are_respected(farm):
    farm.assign(EARLY, STEADY)
    farm.level(13)
    farm.scripts.switch_account_script(farm.a.id, STEADY, False)
    assert farm.run(EARLY) is True and farm.ran                  # nothing else covers the level any more
    farm.level(9, farm.b)
    farm.scripts.switch_account_script(farm.b.id, EARLY, False)
    farm.shown[farm.b.id] = 9
    assert not farm.run(STEADY, farm.b) and farm.logins == [farm.b.id] and farm.due(EARLY, farm.b) is None
    assert farm.scripts.get_account_override(farm.b.id, EARLY).enabled is False


@pytest.mark.parametrize("state", ["PENDING", "OPENING"])
def test_an_account_still_being_created_only_knows_the_first_template(farm, state):
    farm.assign(EARLY, STEADY)
    farm.level(17)
    account = farm.storage.get_account(farm.a.id)
    account.creation_state = state
    farm.storage.save_account(account)
    made = []
    farm.runner._run_account_creation_if_needed = lambda *_a: made.append(1) or False
    assert not farm.run(STEADY) and made == [] and farm.due(STEADY) == 180
    farm.run(EARLY)
    assert made == [1]
    farm.scripts.switch_profile_script(farm.profile.id, EARLY, False)
    assert not farm.run(STEADY) and made == [1]
    assert farm.profiles.script_wait_reason(farm.profile.id, farm.a.id, STEADY) == "Chờ tạo xong tài khoản"


def test_the_first_template_is_never_retired_like_the_new_account_script(farm):
    farm.assign(EARLY)
    farm.level(12)
    for task in (EXPAND, "city_development_task"):
        farm.profiles.record_city_progress(farm.a.id, task, True, "COMPLETED", {"target_reached": True})
    account = farm.storage.get_account(farm.a.id)
    account.city_progress = {"expansion_done": True, "development_done": True}
    farm.storage.save_account(account)
    for task in ("wounded_healing_task", "city_harvest_task", "alliance_help_task", "army_task", "monster_task", "gather_task"):
        farm.scripts.set_profile_task_override(farm.profile.id, EARLY, task, enabled=False)
    assert not farm.runner._script_finished_for_good(farm.profile, farm.a.id, EARLY)
    farm.run(EARLY)
    assert farm.due(EARLY) is not None and farm.scripts.is_script_assigned_enabled(farm.profile.id, farm.a.id, EARLY)


def test_put_off_entries_do_not_log_the_phone_in_ahead(farm):
    farm.assign(EARLY, STEADY)
    farm.level(9)
    farm.scheduler.schedule_script(*farm.key(STEADY), 1, time.time() + 60)
    assert farm.runner._is_put_off(farm.a.id, STEADY) and not farm.runner._is_put_off(farm.a.id, EARLY)
    farm.runner._log_in_ahead(farm.profile)
    assert farm.runner._ahead_tried is None


# -- the 7-day plan goes on ------------------------------------------------------------------------------------------
def moved_on(farm, days_ago=0.0):
    farm.assign(EARLY, STEADY)
    farm.level(13)
    farm.profiles.stages.carry(farm.a.id, EARLY, time.time() - days_ago * 86400)


def test_unfinished_7_day_plan_runs_with_the_second_template_before_gathering(farm):
    moved_on(farm)
    farm.run(STEADY)
    assert farm.ran[-2:] == [PLAN7, "gather_task"] and farm.ran.count(PLAN7) == 1
    assert "challenge_ledger" in farm.configs[PLAN7]


@pytest.mark.parametrize("change", ["over", "old", "task_off", "script_off"])
def test_the_7_day_plan_is_not_carried_when(farm, change):
    moved_on(farm, days_ago=9 if change == "old" else 0)
    if change == "over":
        farm.storage.save_raw_setting(f"seven_day_challenge:{farm.a.id}", {"day": "2020-01-01", "gone_days": 2})
    elif change == "task_off":
        farm.scripts.set_account_task_override(farm.a.id, EARLY, PLAN7, enabled=False)
    elif change == "script_off":
        farm.scripts.switch_account_script(farm.a.id, EARLY, False)
    farm.run(STEADY)
    assert PLAN7 not in farm.ran and farm.ran[-1] == "gather_task"


# -- building decides when a growing city wakes up ---------------------------------------------------------------------
@pytest.mark.parametrize("building,gather,expected", [
    (100, None, 100), (None, 50, 50), (None, None, None),
    (8000, 5000, 8000), (8000, 4000, 4000), (4000, 8000, 4000)])
def test_gathering_joins_a_build_run_that_is_less_than_an_hour_away(building, gather, expected):
    assert growing_wake(building, gather) == expected


@pytest.mark.parametrize("building,gather,expected", [(180, 150, 180), (180, 60, 60), (90, 300, 90), (None, 300, 60)])
def test_next_run_of_the_first_template(farm, building, gather, expected):
    farm.assign(EARLY)
    farm.level(9)
    if building:
        farm.results[EXPAND] = wakes_at(building, result_type="OUT_OF_SPEEDUPS")
    farm.results["gather_task"] = wakes_at(gather)
    farm.run(EARLY)
    assert farm.due(EARLY) == expected


def test_short_run_does_what_is_due_and_gathers(farm):
    farm.assign(EARLY)
    farm.level(9)
    farm.wake(EARLY, building=300, gather=-1)
    RunLedger(farm.storage, farm.a.id).success("city_harvest_task")
    farm.results["gather_task"] = wakes_at(120)
    assert farm.run(EARLY) is True
    assert farm.ran == ["monster_task", "gather_task"]
    assert farm.why[EXPAND].startswith("Lượt ngắn") and "cách nhau 4 giờ" in farm.why["city_harvest_task"]
    assert farm.due(EARLY) == 120
    farm.wake(EARLY, building=300, gather=-1)
    farm.run(EARLY, priority=-1)
    assert EXPAND in farm.ran                                       # "run now" is always the whole script


def test_gathering_lets_another_account_build_first(farm):
    farm.assign(EARLY)
    for account in (farm.a, farm.b):
        farm.level(9, account)
    farm.wake(EARLY, building=300, gather=-1)
    farm.scheduler.schedule_script(*farm.key(EARLY, farm.b), 0, time.time() - 1)
    assert not farm.run(EARLY) and farm.logins == [] and farm.due(EARLY) == 10 and farm.runner._cycle_deferred
    assert farm.run(EARLY, farm.b) is True and EXPAND in farm.ran       # the build run itself never waits
    farm.scheduler.schedule_script(*farm.key(EARLY, farm.b), 0, time.time() - 1)
    farm.wake(EARLY, building=300, gather=-1, account=farm.b)
    assert farm.run(EARLY) is True and "gather_task" in farm.ran        # B only gathers, too: nobody waits for it


def test_gathering_put_off_near_the_build_run_joins_it(farm):
    farm.assign(EARLY)
    farm.level(9)
    farm.level(9, farm.b)
    farm.wake(EARLY, building=65, gather=-1)
    farm.scheduler.schedule_script(*farm.key(EARLY, farm.b), 0, time.time() - 1)
    farm.run(EARLY)
    assert farm.due(EARLY) == 65


def test_filler_build_ignores_a_second_template_that_still_waits(farm):
    farm.assign(EARLY, STEADY)
    farm.level(12)
    account = farm.storage.get_account(farm.a.id)
    account.city_progress = {"expansion_done": True, "last_plot": True, "hall_done_at": 0.0}
    farm.storage.save_account(account)
    tasks = farm.scripts.get_script(EARLY).tasks
    assert farm.runner._filler_reason(farm.profile, farm.a.id, EARLY, tasks, []) == {
        "need": {}, "short": [], "filler_buildings": ["mines", "troops"]}
    farm.level(13)
    assert farm.runner._filler_reason(farm.profile, farm.a.id, EARLY, tasks, []) is None
