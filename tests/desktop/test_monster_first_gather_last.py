"""
Scripts with Monster and Gather: Monster runs first, Gather last, the other
tasks run while the monster fleets are out, and Gather starts with an equal
share of all troops although the last monster fleet is not home yet.
"""

import os
import tempfile
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

import entry_recovery
import monster_task as mt
from aoz_desktop.core.models import ScriptTaskItem
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.runtime.engine import ProfileRunner
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService, pin_monster_and_gather
from gather_share import GatherSharePlan, is_gather_row
from gather_task import GameState, GatherConfig, GatherResult
from monster_task import MonsterConfig, MonsterGameState, MonsterResult, MonsterTask


# ------------------------------------------------------------------- order

@pytest.mark.parametrize("keys,expected", [
    (["quest_task", "gather_task", "monster_task", "army_task"],
     ["monster_task", "quest_task", "army_task", "gather_task"]),
    (["quest_task", "monster_task", "army_task"], ["quest_task", "monster_task", "army_task"]),
    (["gather_task", "quest_task"], ["gather_task", "quest_task"]),
])
def test_pinned_order(keys, expected):
    items = [ScriptTaskItem(task_key=k) for k in keys]
    assert [t.task_key for t in pin_monster_and_gather(items)] == expected


# ------------------------------------------------------------------ shares

def _run_plan(plan, home_after_wait):
    """Percentages typed, with the marker "wait" where a monster fleet is awaited."""
    out = []
    while plan.sent < plan.slots:
        if plan.must_wait():
            out.append("wait")
            plan.fleets_home(home_after_wait)
            continue
        out.append(plan.percent())
        plan.fleet_sent()
    return out


@pytest.mark.parametrize("monster,pending,slots,free,expected", [
    (2, 1, 3, 2, [67, "wait", 50, 100]),
    (2, 1, 2, 1, [100, "wait", 100]),
    (3, 1, 3, 2, [50, 100, "wait", 100]),
    (2, 0, 3, 3, [33, 50, 100]),
    (2, 1, 1, 0, ["wait", 100]),      # two gather fleets of an earlier run still out
])
def test_every_gather_fleet_gets_an_equal_share(monster, pending, slots, free, expected):
    assert _run_plan(GatherSharePlan(monster, pending, slots, free), 1) == expected


def test_troops_at_home_are_split_when_the_monster_fleet_never_returns():
    plan = GatherSharePlan(2, 1, 3, 2)
    plan.gave_up = True
    assert not plan.must_wait() and plan.percent() == 50
    plan.fleet_sent()
    assert plan.percent() == 100


@pytest.mark.parametrize("text,seconds,gather", [
    ("Thuuiap (ien hanh) | 02.47.43", 10063, True),
    ("Tutiap (ien hanh)", None, True),
    ("Thu thap (Tren duong)", 60, True),
    ("Cong (Quay ve) | 01.04", 64, False),
    ("(enduong | 01.09 | Coib", 69, False),
])
def test_gather_rows_are_told_from_monster_rows(text, seconds, gather):
    assert is_gather_row({"text": text, "seconds": seconds, "gathering": False}) is gather


# ------------------------------------------------------------------ engine

KEYS = ["quest_task", "gather_task", "monster_task", "army_task", "read_email_task"]


@pytest.fixture
def run_script(qapp):
    with tempfile.TemporaryDirectory() as tmp:
        storage = EncryptedLocalStorage(os.path.join(tmp, "s.enc"), machine_id="t")
        profiles, registry = ProfileService(storage), TaskRegistry()
        scripts, scheduler = ScriptService(storage, registry), PriorityScheduler()
        prof = profiles.create_profile(name="P", device_type="PHONE", device_id="x1")
        acc = profiles.add_farm_account(prof.id, "A", "a@aoz.local", "pwd")

        def run(on_task, keys=KEYS, disabled=()):
            script = scripts.create_script("S")
            for k in keys:
                scripts.append_task_to_script(script.id, k)
            for t in scripts.get_script(script.id).tasks:
                t.enabled = t.task_key not in disabled
            runner = ProfileRunner(prof.id, profiles, scripts, scheduler)
            runner._switch_to_account_if_needed = lambda *a: True
            scripts.is_script_assigned_enabled = lambda *a: True
            ran = []

            def execute(profile, account_id, script_id, priority, task_key):
                ran.append(task_key)
                on_task(runner, profile, task_key)
                return True

            runner._execute_single_task_with_recovery = execute
            runner._execute_script_pipeline_locked(profiles.get_profile(prof.id), acc.id, script.id, 0)
            return ran

        yield run


def test_other_tasks_run_once_while_fleets_are_out_and_gather_is_last(run_script):
    answers = []

    def on_task(runner, profile, key):
        if key == "monster_task":
            for _ in range(5):
                answers.append(runner._run_while_waiting(0.0))
            assert runner._current_task_key == "monster_task"

    ran = run_script(on_task)
    assert ran == ["monster_task", "quest_task", "army_task", "read_email_task", "gather_task"]
    assert answers == [True, True, True, False, False]


def test_tasks_not_reached_while_waiting_run_after_monster(run_script):
    ran = run_script(lambda r, p, k: k == "monster_task" and r._run_while_waiting(0.0))
    assert ran == ["monster_task", "quest_task", "army_task", "read_email_task", "gather_task"]


def test_long_wait_runs_all_small_tasks_in_one_go(run_script):
    answers = []
    run_script(lambda r, p, k: k == "monster_task" and answers.extend(
        [r._run_while_waiting(500.0), r._run_while_waiting(500.0)]))
    assert answers == [True, False]


def test_disabled_task_is_not_run_while_waiting(run_script):
    ran = run_script(lambda r, p, k: k == "monster_task" and r._run_while_waiting(500.0),
                     disabled=("army_task",))
    assert ran == ["monster_task", "quest_task", "read_email_task", "gather_task"]


def test_blocked_or_stopped_during_a_small_task_stops_everything(run_script):
    answers = []

    def on_task(runner, profile, key):
        if key == "monster_task":
            answers.append(runner._run_while_waiting(500.0))
        if key == "quest_task":
            runner._stop_event.set()

    assert run_script(on_task) == ["monster_task", "quest_task"]
    assert answers == [None]


def test_script_without_gather_keeps_its_order_and_runs_nothing_early(run_script):
    hooks = []
    ran = run_script(lambda r, p, k: hooks.append(r._run_while_waiting),
                     keys=["quest_task", "monster_task", "army_task"])
    assert ran == ["quest_task", "monster_task", "army_task"]
    assert hooks == [None, None, None]


# ------------------------------------------------------------ monster loop

class _Clock:
    now = 0.0

    def __call__(self):
        return self.now


def _loop(monkeypatch, hook, mobility=4, row=("Cong (Quay ve) | 01.30", 90)):
    clock, home = _Clock(), []  # home = return times of the fleets sent
    dev = SimpleNamespace(serial="me", capture_game_area=lambda: np.zeros((822, 400, 3), np.uint8))
    task = MonsterTask(dev, MonsterConfig(configured_level=8, fleet_count=2, march_timeout=120.0,
                                          max_dispatches=0, wait_home_at_end=False))
    task._detect_state = MagicMock(return_value=(MonsterGameState.WORLD_MAP_READY, 0.0))
    task._ensure_world_map = MagicMock(return_value=(True, MonsterGameState.WORLD_MAP_READY))
    monkeypatch.setattr(mt.time, "monotonic", clock)
    monkeypatch.setattr(mt.time, "sleep", lambda s: setattr(clock, "now", clock.now + s))
    monkeypatch.setattr(mt, "read_march_rows",
                        lambda s, ocr_reader=None: [{"text": row[0], "seconds": row[1], "gathering": False}])
    task.fleet_tracker = MagicMock()
    task.fleet_tracker.count_active_fleets.side_effect = lambda sc: sum(t > clock.now for t in home)

    def wait(*a, **k):
        clock.now = min(t for t in home if t > clock.now)
        return True, sum(t > clock.now for t in home)

    task.fleet_tracker.wait_for_fleet_return.side_effect = wait
    sent_at = []

    def dispatch():
        if len(sent_at) >= mobility:
            return MonsterResult.OUT_OF_MOBILITY
        sent_at.append(clock.now)
        home.append(clock.now + 100)
        return MonsterResult.SUCCESS

    task.run_dispatch = dispatch
    task.run_while_waiting = hook and (lambda s: hook(clock, s))
    return task, task.run_loop(max_dispatches=None), sent_at


def test_loop_works_elsewhere_then_sends_the_next_fleet(monkeypatch):
    asked = []

    def hook(clock, seconds):
        asked.append(seconds)
        if len(asked) > 1:
            return False
        clock.now += 101
        return True

    task, result, sent_at = _loop(monkeypatch, hook)
    assert result.terminal_reason == MonsterResult.OUT_OF_MOBILITY and result.total_dispatches == 4
    assert asked[0] == 90 and sent_at[2] < 110
    assert task.run_while_waiting is None         # nothing left: not asked again
    task.fleet_tracker.wait_for_all_fleets_return.assert_not_called()


def test_loop_stays_when_a_fleet_is_almost_home(monkeypatch):
    hook = MagicMock()
    _loop(monkeypatch, hook, row=("Cong (Quay ve) | 00.15", 15))
    hook.assert_not_called()


def test_outbound_fleet_counts_the_way_back(monkeypatch):
    asked = []
    _loop(monkeypatch, lambda c, s: asked.append(s) or False, row=("Cong (enduong | 00.40", 40))
    assert asked[0] == 80


def test_loop_stops_when_told_to(monkeypatch):
    _, result, _ = _loop(monkeypatch, lambda c, s: None)
    assert result.terminal_reason == MonsterResult.STOPPED


# ---------------------------------------------------------- gather adapter

def _gather(rows, counts, returns, plan_size=2, fleet_count=3, vehicles=3, counted=None):
    """Run the gather adapter; the fake task sends fleets as GatherTask.run does."""
    typed, waits, looks = [], [], []
    dev = SimpleNamespace(serial="me", click=lambda *a: None,
                          capture_game_area=lambda: np.zeros((822, 400, 3), np.uint8))
    inst = MagicMock()
    inst.config = GatherConfig(resource_type="oil_field", fleet_count=fleet_count, max_dispatches=fleet_count)
    inst.successful_dispatches, inst.dispatched_fleets = 0, []
    inst._detect_state.return_value = GameState.WORLD_MAP_READY
    inst._open_resource_search = lambda: (True, GameState.RESOURCE_SEARCH_BASE)
    seen = []
    inst._click_set_out = lambda sc: seen.append(inst.successful_dispatches) or True

    def make(adapter, cfg):
        inst.config = cfg
        return inst

    def run():
        while inst.successful_dispatches < inst.config.max_dispatches:
            typed.append(None)
            if not inst._open_resource_search()[0]:
                typed.pop()
                return GatherResult.TRANSITION_FAILED
            if not inst._click_set_out(None):
                return GatherResult.TRANSITION_FAILED
            inst.successful_dispatches += 1
        return GatherResult.TEST_LIMIT_REACHED

    inst.run = run

    def wait(self, adapter, initial_count, timeout, **k):
        waits.append(initial_count)
        return returns.pop(0) if returns else (False, initial_count)

    def ratio(adapter, pct):
        typed[-1] = pct
        return True

    with patch("gather_task.GatherTask", side_effect=make), \
         patch("fleet_tracker.read_march_rows", return_value=rows), \
         patch("fleet_tracker.FleetTracker.count_active_fleets", return_value=counts), \
         patch("fleet_tracker.FleetTracker.wait_for_fleet_return", wait), \
         patch("formation_ratio.apply_formation_ratio", ratio), \
         patch("aoz_desktop.core.debug_frames.save_debug_frame"), \
         patch.object(entry_recovery.EntryRecovery, "ensure_entry_state", lambda self, target, **k: (True, target)), \
         patch("vehicle_count.count_vehicles", lambda army: looks.append(1) or counted), \
         patch("gather_share.MONSTER_WAIT_CEILING_S", 300.0 if returns else 0.0):
        res = UnifiedTaskAdapter("gather_task", dev).execute({
            "resource_type": "oil", "fleet_count": fleet_count, "estimated_gather_time": "01:00:00",
            "_monster_plan_size": plan_size, "_vehicles": vehicles})
    assert len(looks) == int(vehicles is None and fleet_count > 1)      # one look at most, none when it is known
    return res, typed, waits, seen


MONSTER_ROW = {"text": "Cong (Quay ve) | 01.30", "seconds": 90, "gathering": False}


def test_gather_sends_one_fleet_then_waits_for_the_last_monster_fleet():
    res, typed, waits, seen = _gather([MONSTER_ROW], 1, [(True, 1)])
    assert res.success and typed == [67, 50, None]   # None = 100 %, nothing typed
    assert waits == [2]                              # 1 monster + 1 gather on the map
    assert set(seen) == {2}                          # no preset is selected or saved


@pytest.mark.parametrize("vehicles, counted", [("seen", None), (None, "look")])
@pytest.mark.parametrize("has, wanted, sent", [(1, 3, 1), (2, 3, 2), (3, 3, 3), (3, 2, 2), (1, 1, 1)])
def test_gather_shares_among_the_vehicles_of_the_city(vehicles, counted, has, wanted, sent):
    """Farm, 2027-01-02: 3 set, 1 vehicle there: 33% of the troops left and a refill was planned for 30 min later."""
    res, typed, _, _ = _gather([], 0, [], plan_size=None, fleet_count=wanted,
                               vehicles=has if vehicles else None, counted=has if counted else None)
    assert res.success and len(typed) == sent and res.telemetry["fleet_count"] == sent


def test_gather_keeps_the_setting_when_the_vehicles_are_not_read():
    res, typed, _, _ = _gather([], 0, [], plan_size=None, fleet_count=3, vehicles=None)
    assert res.success and len(typed) == 3


def test_gather_one_vehicle_still_out_with_monsters():
    """The only vehicle is on its way home from a monster: wait for it, then send everything."""
    res, typed, waits, _ = _gather([MONSTER_ROW], 1, [(True, 0)], plan_size=1, vehicles=1)
    assert res.success and typed == [None] and waits == [1]


def test_gather_one_vehicle_already_gathering():
    row = {"text": "Thu thap (Tien hanh) | 02.10.00", "seconds": 7800, "gathering": True}
    res, typed, _, _ = _gather([row], 1, [], plan_size=1, vehicles=1)
    assert res.result_type == "QUEUE_FULL" and typed == [] and not res.telemetry["refill_retry"]


def test_gather_sends_what_it_can_when_the_monster_fleet_stays_away():
    res, typed, _, _ = _gather([MONSTER_ROW], 1, [])
    assert res.success and res.result_type == "QUEUE_FULL"
    assert typed == [67, None]


def test_gather_waits_first_when_no_slot_is_free():
    res, typed, waits, _ = _gather([MONSTER_ROW] * 2, 2, [(True, 1), (True, 1)], fleet_count=2)
    assert res.success and typed == [None, None] and waits == [2, 2]


def test_gather_marches_of_an_earlier_run_are_never_waited_for():
    row = {"text": "Thu thap (Tien hanh) | 02.10.00", "seconds": 7800, "gathering": True}
    res, typed, waits, _ = _gather([row] * 3, 3, [])
    assert res.result_type == "QUEUE_FULL" and typed == [] and waits == []
