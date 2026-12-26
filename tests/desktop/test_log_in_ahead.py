"""Before sleeping the phone logs into the account that runs next (user request 2026-12-26)."""
import time

import pytest

from aoz_desktop.runtime.scheduler import PriorityScheduler
from tests.desktop.test_game_closed_and_switch_retry import HOME, farm, no_waiting  # noqa: F401
from tests.desktop.test_scheduler_e2e_mock import orchestration_environment  # noqa: F401


@pytest.fixture
def idle(farm, monkeypatch):  # noqa: F811
    """Account one just ran; nothing is queued yet."""
    runner, storage = farm.runner, farm.env["profiles"].storage
    real = storage.get_account

    def get_account(account_id):
        acc = real(account_id)
        if acc:
            acc.resource_snapshot = None if account_id in farm.never_ran else {"food": 1}
            acc.creation_state = farm.creation.get(account_id, "")
        return acc

    farm.never_ran, farm.creation, farm.name_read = set(), {}, True
    monkeypatch.setattr(storage, "get_account", get_account)
    inner = runner._switch_to_account_if_needed

    def switch(profile, account_id):
        farm.shown = (runner._is_starting_up, runner._current_task_name, profile.status)
        ok = inner(profile, account_id)
        if ok:
            runner._verified_account_id = runner._current_account_id = account_id
            runner._name_read = account_id if farm.name_read else None
        return ok

    runner._switch_to_account_if_needed = switch
    runner._verified_account_id = runner._current_account_id = runner._name_read = farm.one.id
    farm.env["scheduler"].clear()
    farm.plan_run = lambda acc, wait, which=farm.script: farm.env["scheduler"].schedule_script(
        farm.profile.id, acc.id, which.id, 0, time.time() + wait)
    farm.look = lambda: runner._log_in_ahead(farm.profile)
    return farm


def test_logs_into_the_next_account_once(idle):
    idle.plan_run(idle.one, 7200)
    idle.plan_run(idle.two, 3600)
    for _ in range(3):
        idle.look()
    assert idle.logins == [idle.two.id]
    assert idle.shown == (True, "Đăng nhập sẵn tài khoản kế tiếp", "RUNNING")
    assert idle.runner._is_starting_up is False and idle.runner._current_task_name is None
    assert idle.runs == [] and len(idle.due()) == 2


def test_stays_when_the_same_account_runs_next(idle):
    idle.plan_run(idle.one, 600)
    idle.plan_run(idle.two, 3600)
    idle.look()
    assert idle.logins == []


def test_a_changed_schedule_changes_the_account(idle):
    idle.plan_run(idle.two, 3600)
    idle.look()
    idle.plan_run(idle.one, 600)
    idle.look()
    assert idle.logins == [idle.two.id, idle.one.id]


def test_failed_login_does_not_block_and_is_not_repeated(idle):
    idle.answers[:] = [False]
    idle.plan_run(idle.two, 3600)
    idle.look()
    idle.look()
    assert idle.logins == [idle.two.id] and idle.status() != "BLOCKED"
    assert idle.runner._switch_retry == {} and idle.runner._verified_account_id is None
    assert idle.run(idle.two) is True        # the due time logs in as before


@pytest.mark.parametrize("which", ["one", "two"])
def test_waking_does_not_read_the_city_name_again(idle, which):
    acc = getattr(idle, which)
    idle.plan_run(acc, 3600)
    idle.look()
    before = list(idle.logins)
    assert idle.run(acc) is True
    assert idle.logins == before and idle.runs
    assert idle.run(acc) is True             # only the first script after the sleep
    assert idle.logins == before + [acc.id]


def test_waking_checks_again_when_the_name_was_not_read(idle):
    idle.name_read = False
    idle.plan_run(idle.two, 3600)
    idle.look()
    idle.run(idle.two)
    assert idle.logins == [idle.two.id] * 2


def test_waking_checks_again_when_the_game_closed(idle):
    idle.plan_run(idle.two, 3600)
    idle.look()
    idle.device.closed = HOME
    assert idle.run(idle.two) is True
    assert idle.opened == [idle.two.id] and idle.logins == [idle.two.id] * 2


def test_another_account_run_by_hand_is_checked(idle):
    idle.plan_run(idle.two, 3600)
    idle.look()
    idle.run(idle.one, -1)
    idle.run(idle.two)
    assert idle.logins == [idle.two.id, idle.one.id, idle.two.id]


def test_waking_checks_again_after_the_phone_was_switched_off_in_the_app(idle, monkeypatch):
    runner = idle.runner
    idle.plan_run(idle.two, 3600)
    idle.look()
    assert runner._ahead_confirmed == idle.two.id
    start = runner._startup_orchestrator.orchestrate_startup.side_effect

    def startup(**kwargs):
        res = start(**kwargs)
        res.adapter, res.account_id = idle.device, idle.two.id
        return res
    runner._startup_orchestrator.orchestrate_startup.side_effect = startup
    runner.engine.is_armed.return_value = False
    monkeypatch.setattr(runner, "_wait_for_work", lambda timeout=1.0: setattr(idle.stop, "on", True))
    runner._run_loop()
    assert runner._ahead_confirmed is None and runner._verified_account_id is None


def test_an_exception_does_not_end_the_worker(idle):
    def boom(*_a):
        raise RuntimeError("adb")
    idle.runner._switch_to_account_if_needed = boom
    idle.plan_run(idle.two, 3600)
    idle.look()
    assert idle.status() != "BLOCKED" and idle.runner._is_starting_up is False


@pytest.mark.parametrize("why", ["PENDING", "OPENING", "never_ran", "retry", "disabled", "stopped", "due"])
def test_cases_that_wait_for_the_due_time(idle, monkeypatch, why):
    if why in ("PENDING", "OPENING"):
        idle.creation[idle.two.id] = why
    elif why == "never_ran":
        idle.never_ran.add(idle.two.id)
    elif why == "retry":
        idle.runner._switch_retry[idle.two.id] = {"rounds": 1, "at": time.time() + 300}
    elif why == "disabled":
        monkeypatch.setattr(idle.runner.script_service, "is_script_assigned_enabled", lambda *a: False)
    elif why == "stopped":
        idle.stop.on = True
    idle.plan_run(idle.two, -1 if why == "due" else 3600)
    idle.look()
    assert idle.logins == []


def test_a_closed_game_is_opened_first(idle):
    idle.device.closed = HOME
    idle.plan_run(idle.two, 3600)
    idle.look()
    assert idle.opened == [idle.two.id] and idle.logins == [idle.two.id]


def test_the_worker_loop_logs_in_before_it_waits(idle, monkeypatch):
    runner = idle.runner
    start = runner._startup_orchestrator.orchestrate_startup.side_effect

    def startup(**kwargs):
        res = start(**kwargs)
        res.adapter, res.account_id = idle.device, idle.one.id
        return res

    runner._startup_orchestrator.orchestrate_startup.side_effect = startup
    waits = []

    def wait(timeout=1.0):
        waits.append(list(idle.logins))
        if len(waits) == 3:
            idle.stop.on = True
    monkeypatch.setattr(runner, "_wait_for_work", wait)
    idle.plan_run(idle.two, 3600)
    runner._run_loop()
    assert waits == [[idle.two.id]] * 3


@pytest.mark.parametrize("ran_last", ["a", "b", "c", None])
def test_same_choice_as_the_dispatch_when_times_are_equal(ran_last):
    s = PriorityScheduler()
    for acc, script, prio in (("b", "s1", 1), ("a", "s1", 0), ("c", "s2", 0), ("c", "s1", 1)):
        s.schedule_script("p", acc, script, prio, 1000.0)
    s.schedule_script("p", "d", "s1", 0, 2000.0)
    if ran_last:
        s._active_accounts["p"] = ran_last
    ahead = s.peek_next_account("p").account_id
    assert ahead == s.pop_due_script("p", current_time=1000.5).account_id
    assert s.peek_next_account("p", lambda it: it.account_id == "d").account_id == "d"
    assert s.peek_next_account("other") is None
