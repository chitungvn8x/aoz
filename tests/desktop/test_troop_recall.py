"""Calling the gather fleets home before the ruins: the skill, the ruins hook, the schedule."""
from types import SimpleNamespace
from unittest.mock import patch

import pytest

pytest.importorskip("winrt.windows.media.ocr")

import ruins_exploration as rx
import troop_recall as tr
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from tests.desktop.test_daily_jobs import BOTH, Jobs, cycle, farm  # noqa: F401
from tests.desktop.test_event_boss import Game
from tests.desktop.test_ruins_exploration import FakeGame, Store, play


def recall(game, counts, stop=lambda: False):
    """counts: fleets out at each look; the last one repeats."""
    told, left = [], list(counts)
    job = tr.TroopRecall(game, on_recall=lambda: told.append(1), sleep_fn=lambda s: None, should_stop=stop,
                         count_fleets=lambda: left.pop(0) if len(left) > 1 else left[0])
    status = job.call_home()
    assert not game.exit_dialog and game.sent == 0
    return status, told


def test_fleets_come_home():
    game = Game()
    assert recall(game, [3, 3, 0]) == (tr.RECALLED, [1]) and game.recalls == 1 and game.page == "map"


@pytest.mark.parametrize("out,status", [(0, tr.HOME), (None, tr.UNKNOWN)])
def test_skill_is_not_wasted(out, status):
    game = Game()
    assert recall(game, [out]) == (status, []) and game.taps == []


@pytest.mark.parametrize("skill", ["none", "cooling"])
def test_no_skill_or_cooling_does_not_wait(skill):
    game = Game(skill=skill)
    assert recall(game, [2]) == (tr.NOT_POSSIBLE, []) and game.recalls == 0 and game.page == "map"


def test_old_times_are_kept_when_nobody_comes_home(tmp_path, monkeypatch):
    monkeypatch.setattr("elite_monster._HERE", str(tmp_path))
    assert recall(Game(), [2]) == (tr.NOT_POSSIBLE, [])


def test_stop_after_the_skill_still_voids_the_old_times():
    game = Game()
    assert recall(game, [2], stop=lambda: game.recalls > 0) == (tr.STOPPED, [1])


# -- inside the ruins ----------------------------------------------------
def test_ruins_call_home_once_on_the_map_before_the_first_march():
    game, seen = FakeGame(), []
    result, _ = play(game, call_home=lambda: seen.append((game.page, len(game.sent))))
    assert seen == [("map", 0)] and result.done and len(game.sent) >= 3


def test_no_turns_left_calls_nobody():
    seen = []
    play(FakeGame(left=0), call_home=lambda: seen.append(1))
    assert seen == []


def test_error_in_the_call_does_not_stop_the_ruins():
    def boom():
        raise RuntimeError("boom")
    assert play(FakeGame(), call_home=boom)[0].done


def test_once_a_day():
    now = [1_800_000_000.0]
    ledger = rx.RuinsLedger(Store(), "a", clock=lambda: now[0])
    told, made = [], []

    class Fake:
        def __init__(self, _adapter, on_recall, **_):
            self.on_recall = on_recall

        def call_home(self):
            made.append(1)
            self.on_recall()
    adapter = UnifiedTaskAdapter("quest_task", SimpleNamespace(check_cancelled=lambda: None))
    adapter._go_to_map = lambda: True
    hook = lambda **cfg: adapter._troops_home_hook(cfg, ledger, lambda: False)
    assert hook() is None                                    # Gather does not follow
    with patch("troop_recall.TroopRecall", Fake):
        hook(_on_recall=lambda: told.append(1))()
    assert (made, told) == ([1], [1]) and hook(_on_recall=print) is None
    now[0] += 86400
    assert hook(_on_recall=print) is not None


# -- engine and schedule --------------------------------------------------
@pytest.mark.parametrize("gather_on", [True, False])
def test_new_gather_time_replaces_the_old_one(farm, gather_on):  # noqa: F811
    import time
    now, sch, sid = time.time(), farm.runner.scheduler, farm.script.id
    farm.runner._script_tasks = list(farm.script.tasks)
    real = farm.runner.script_service.resolve_effective_task_state
    sch.record_gather_wake("p1", "acc1", sid, 0, now + 9000)
    sch.record_building_wake("p1", "acc1", sid, 0, now + 20000)
    jobs = Jobs()
    with patch.object(farm.runner.script_service, "resolve_effective_task_state",
                      side_effect=lambda **k: {"enabled": gather_on} if k["task_key"] == "gather_task" else real(**k)):
        cycle(farm, jobs)
    hook = jobs.ruins_kw["call_home"]
    if not gather_on:
        assert hook is None and sch.get_gather_wake("p1", "acc1", sid) == now + 9000
        return
    with patch("troop_recall.TroopRecall", lambda _a, on_recall, **_: SimpleNamespace(call_home=on_recall)), \
            patch.object(UnifiedTaskAdapter, "_go_to_map", return_value=True):
        hook()
    assert sch.get_gather_wake("p1", "acc1", sid) is None
    done = lambda: sch.requeue_after_completion("p1", "acc1", sid, schedule_mode="GATHER")
    done()
    due = lambda: [q.due_timestamp for q in sch._queue if q.script_id == sid]
    assert due() == [now + 20000]                            # Gather failed: the construction still wakes the phone
    sch.record_gather_wake("p1", "acc1", sid, 0, now + 5000)
    done()
    assert due() == [now + 5000]


def test_gather_before_the_quest_step_does_not_count(farm):  # noqa: F811
    r = farm.runner
    r._script_tasks = [farm.script.tasks[2], farm.script.tasks[1]]
    r._current_step_index, r._daily_jobs_phase = 2, None
    assert not r._gathers_later("acc1", farm.script.id)
    r._daily_jobs_phase = "_jobs_only"                       # jobs run before every step
    assert r._gathers_later("acc1", farm.script.id)
