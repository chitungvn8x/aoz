"""When the 7-day challenge is fought: after the ruins, or at the start of the run; recall only when gathering follows."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest

pytest.importorskip("winrt.windows.media.ocr")

from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from ruins_exploration import RuinsLedger
from seven_day_plan_task import ChallengeLedger
from tests.desktop.test_daily_jobs import BOTH, Jobs, farm  # noqa: F401


class Plan:
    """Stands in for SevenDayPlanTask and notes each run in jobs.ran."""

    def __init__(self, jobs, act=None):
        self.jobs, self.act, self.configs = jobs, act, []

    def __call__(self, _adapter, config=None, **_):
        def run():
            self.jobs.ran.append("fight" if config.fight_first else "plan")
            self.configs.append(config)
            if self.act:
                self.act(config)
        return SimpleNamespace(run=run, cancel=lambda: None,
                               last_result=lambda: SimpleNamespace(success=True, result_type="COMPLETED", summary="danh"))


def build(farm, *keys, quest=None):  # noqa: F811
    script = farm.scripts.create_script("Tifa")
    for key in keys:
        farm.scripts.append_task_to_script(script.id, key)
    script = farm.scripts.get_script(script.id)
    for task in script.tasks:
        if task.task_key == "quest_task":
            task.config = dict(quest or {})
    farm.storage.save_script(script)
    farm.runner._total_steps = len(script.tasks)
    return script


def cycle(farm, script, jobs, act=None):  # noqa: F811
    """The start of a script run, then the 7-day step and the quest step in their places."""
    from entry_recovery import EntryState
    plan, r = Plan(jobs, act), farm.runner
    with jobs, patch("entry_recovery.EntryRecovery") as recovery, patch("seven_day_plan_task.SevenDayPlanTask", plan), \
            patch.object(UnifiedTaskAdapter, "_go_to_map", return_value=True):
        recovery.return_value.detect_state.return_value = (EntryState.MAIN_CITY, .99)
        recovery.return_value.is_modal_container_confirmed.return_value = (False, "")
        recovery.return_value.safe_return_to_target.return_value = (True, EntryState.MAIN_CITY, "ok")
        r._daily_jobs_phase, r._challenge_tried, r._current_step_index = None, False, 0
        r._script_tasks = list(script.tasks)
        r._run_challenge_first(farm.profile, "acc1", script.id, 0)
        r._run_daily_jobs_first(farm.profile, "acc1", script.id, 0, script.tasks)
        for step, task in enumerate(script.tasks, 1):
            r._current_step_index = step
            if task.task_key in ("seven_day_plan_task", "quest_task"):
                assert r._execute_single_task_with_recovery(farm.profile, "acc1", script.id, 0, task.task_key)
            else:
                jobs.ran.append(task.task_key)
    return plan


def books(farm):  # noqa: F811
    return ChallengeLedger(farm.storage, "acc1"), RuinsLedger(farm.storage, "acc1")


ALL = ("monster_task", "seven_day_plan_task", "quest_task", "gather_task")


def test_right_after_the_ruins(farm):  # noqa: F811
    jobs = Jobs()
    plan = cycle(farm, build(farm, *ALL, quest=BOTH), jobs, lambda c: c.fight_first and c.challenge_ledger.note_loss())
    assert jobs.ran == ["ruins", "fight", "market", "monster_task", "plan", "claim", "gather_task"]
    assert plan.configs[0].call_home is not None and plan.configs[1].call_home is None


def test_quest_as_the_first_step(farm):  # noqa: F811
    jobs = Jobs()
    cycle(farm, build(farm, "quest_task", "seven_day_plan_task", quest=BOTH), jobs)
    assert jobs.ran == ["ruins", "fight", "market", "claim", "plan"]


def test_ruins_already_used_the_recall(farm):  # noqa: F811
    challenge, ruins = books(farm)
    ruins.note_recall()
    jobs = Jobs()
    script = build(farm, *ALL, quest=BOTH)
    plan = cycle(farm, script, jobs)
    assert jobs.ran[:2] == ["ruins", "fight"] and plan.configs[0].call_home is None
    jobs = Jobs()                                    # later run: ruins done, recall used, fleets are gathering
    cycle(farm, script, jobs)
    assert "fight" not in jobs.ran and challenge.is_due()


@pytest.mark.parametrize("gather", [True, False])
def test_without_ruins_the_fights_open_the_run(farm, gather):  # noqa: F811
    keys = ("monster_task", "seven_day_plan_task") + (("gather_task",) if gather else ())
    jobs, script = Jobs(), build(farm, *keys)
    seen = []

    def act(config):
        if config.fight_first and config.call_home:
            seen.append(config.call_home())
            config.challenge_ledger.note_loss()
    farm.runner.scheduler.record_gather_wake("p1", "acc1", script.id, 0, 4e9)
    with patch("troop_recall.TroopRecall", lambda _a, on_recall, **_: SimpleNamespace(
            call_home=lambda: on_recall() or "RECALLED")):
        cycle(farm, script, jobs, act)
    assert jobs.ran[:3] == ["fight", "monster_task", "plan"]
    challenge, ruins = books(farm)
    assert seen == (["RECALLED"] if gather else []) and ruins.recalled_today() is gather
    wake = farm.runner.scheduler.get_gather_wake("p1", "acc1", script.id)
    assert (wake is None) is gather                  # the schedule is computed again after the recall


def test_quest_without_due_jobs_does_not_repeat_the_fights(farm):  # noqa: F811
    jobs = Jobs()
    cycle(farm, build(farm, "monster_task", "seven_day_plan_task", "quest_task"), jobs)
    assert jobs.ran == ["fight", "monster_task", "plan", "claim"]


@pytest.mark.parametrize("why", ["lost", "over", "no_step"])
def test_nothing_to_fight_costs_nothing(farm, why):  # noqa: F811
    challenge, _ = books(farm)
    keys = ALL
    if why == "lost":
        challenge.note_loss()
    elif why == "over":
        challenge.note_event(False)
    else:
        keys = ("monster_task", "quest_task", "gather_task")
    jobs = Jobs()
    cycle(farm, build(farm, *keys, quest=BOTH), jobs)
    assert "fight" not in jobs.ran and jobs.ran[:2] == ["ruins", "market"]


@pytest.mark.parametrize("quest", [None, BOTH])
def test_error_does_not_stop_the_script(farm, quest):  # noqa: F811
    def boom(config):
        if config.fight_first:
            raise RuntimeError("boom")
    jobs = Jobs()
    cycle(farm, build(farm, *ALL, quest=quest), jobs, boom)
    assert jobs.ran.count("fight") == 1 and jobs.ran[-2:] == ["claim", "gather_task"] and farm.profile.status == "READY"


def test_stop_during_the_fights_is_not_swallowed():
    def cancelled():
        raise InterruptedError("stop")
    from tests.desktop.test_seven_day_extra import Storage
    jobs = Jobs()
    first = {"challenge_ledger": ChallengeLedger(Storage(), "a"), "_ruins_ledger": RuinsLedger(Storage(), "a")}
    with jobs, patch("seven_day_plan_task.SevenDayPlanTask", Plan(jobs)):
        for key in ("quest_task", "seven_day_plan_task"):
            res = UnifiedTaskAdapter(key, SimpleNamespace(check_cancelled=cancelled)).execute({"_challenge_first": first})
            assert not res.success
    assert jobs.ran == ["fight", "fight"]
