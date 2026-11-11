"""Gate 1 A-J: real services/scheduler/runner, fake hardware and clock only."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from aoz_desktop.bridge.aoz_bridge import build_dashboard_data
from aoz_desktop.core.models import ScriptTaskItem
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.runtime.engine import ExecutionEngine, ProfileRunner
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService


@pytest.fixture
def env(tmp_path, monkeypatch):
    clock = [1_000_000.0]
    monkeypatch.setattr("time.time", lambda: clock[0])
    st = EncryptedLocalStorage(storage_path=str(tmp_path / "p0.enc"), machine_id="gate1")
    ps, ss = ProfileService(st), ScriptService(st)
    p = ps.create_profile("Profile 01", "PHONE", "offline-01")
    p.is_connected = True
    ps.update_profile(p)
    a = ps.add_farm_account(p.id, "Account A", "a", "fake")
    b = ps.add_farm_account(p.id, "Account B", "b", "fake")
    scripts = []
    for i in (1, 2):
        s = ss.create_script(f"Script {i}", schedule_config={"interval_minutes": i * 10},
                             tasks=[ScriptTaskItem(task_key=f"task_{i}a"),
                                    ScriptTaskItem(task_key=f"task_{i}b")])
        ss.set_profile_script_toggle(p.id, s.id, True, priority_index=i)
        scripts.append(s)
    q = PriorityScheduler()
    engine = ExecutionEngine(ps, ss, q, device_adapter_factory=lambda p: pytest.fail("Hardware forbidden"))
    monkeypatch.setattr(ProfileRunner, "start", lambda self: None)
    engine.start_profile(p.id, force_run=True)
    return SimpleNamespace(st=st, ps=ps, ss=ss, p=p, a=a, b=b, scripts=scripts,
                           q=q, engine=engine, clock=clock, monkeypatch=monkeypatch)


def run_offline(e, hook=None, real_tasks=False):
    runner = e.engine._runners[e.p.id]
    runner._stop_event.clear()
    trace, statuses = [], []
    runner._startup_orchestrator = SimpleNamespace(orchestrate_startup=lambda **kwargs:
        SimpleNamespace(success=True, account_id=e.a.id, adapter=object()))
    runner._resource_safe_point = lambda *args, **kwargs: None
    runner.status_changed.connect(lambda pid, status: statuses.append(status))

    def switch(profile, account):
        if runner._current_account_id != account:
            trace.append(("SWITCH", account))
        return True

    def task(profile, account, script, priority, key):
        trace.append((account, script, key))
        if hook:
            hook(runner, trace)
        return True

    runner._switch_to_account_if_needed = switch
    if not real_tasks:
        runner._execute_single_task_with_recovery = task
    runner._wait_for_work = lambda **kwargs: runner.request_stop()
    runner._run_loop()
    return trace, statuses


def tasks(trace):
    return [row for row in trace if len(row) == 3]


def test_A_B_C_D_scripts_tasks_accounts_and_countdown(env):
    e = env
    e.ss.set_account_auto_schedule_toggle(e.a.id, e.scripts[0].id, False)
    trace, statuses = run_offline(e)
    expected = [(a.id, s.id, t.task_key) for a in (e.a, e.b)
                for s in e.scripts for t in s.tasks]
    assert tasks(trace) == expected
    assert trace[4] == ("SWITCH", e.b.id)
    assert statuses.count("WAITING") == 1
    assert statuses[-2] == "WAITING"
    assert e.engine.is_armed(e.p.id)
    print("TRACE:", " -> ".join(str(row) for row in trace), "-> COUNTDOWN", e.q.peek_next_script())


def test_E_overdue_fixed_time_waits_for_current_account(env):
    e = env
    e.q.clear()
    now = e.clock[0]
    for i, s in enumerate(e.scripts):
        e.q.schedule_script(e.p.id, e.a.id, s.id, i, now)
    e.q.schedule_script(e.p.id, e.b.id, e.scripts[0].id, 0, now + 30)
    e.ss.set_account_schedule_override(e.b.id, e.scripts[0].id, "USER",
                                      {"ui_mode": "CRON", "cron_times": ["23:59"]})
    def advance(runner, trace):
        e.clock[0] += 20
    trace, _ = run_offline(e, advance)
    assert [r[:2] for r in tasks(trace)] == [(e.a.id, s.id) for s in e.scripts for _ in range(2)] + [(e.b.id, e.scripts[0].id)] * 2
    next_b = [i for i in e.q._queue if i.account_id == e.b.id][0]
    assert next_b.due_timestamp > e.clock[0]


def test_F_device_ownership_and_independent_profiles(env):
    e = env
    p2 = e.ps.create_profile("Profile 02", "PHONE", "offline-02")
    c = e.ps.add_farm_account(p2.id, "C", "c", "fake")
    e.ss.set_profile_script_toggle(p2.id, e.scripts[1].id, True)
    assert e.engine.start_profile(p2.id, force_run=True)
    item = e.q.pop_due_script(p2.id)
    assert (item.profile_id, item.account_id, item.script_id) == (p2.id, c.id, e.scripts[1].id)
    assert not e.ss.is_script_assigned_enabled(e.p.id, c.id, item.script_id)
    e.engine._runners[e.p.id].isRunning = lambda: True
    # Simulate an existing duplicated device binding without calling device discovery.
    p2.device_id = e.p.device_id
    e.ps.update_profile(p2)
    assert not e.engine.start_profile(p2.id, force_run=True)
    assert not e.engine.run_now(p2.id, e.scripts[1].id, c.id)
    p2.device_id = "offline-02"
    e.ps.update_profile(p2)
    assert e.engine.start_profile(p2.id, force_run=True)


def test_G_countdown_identity_and_minimum_cadence(env):
    e = env
    run_offline(e)
    next_item = e.q.peek_next_script()
    assert next_item.due_timestamp == 1_000_600
    assert next_item.script_id == e.scripts[0].id
    assert e.q.get_effective_next_wake(e.p.id) == 1_000_600
    rows = build_dashboard_data(e.ps, e.ss, e.engine)["rows"]
    row = next(r for r in rows if r["profile_id"] == e.p.id)
    assert row["next_run_at"] == next_item.due_timestamp
    assert row["next_account_id"] == next_item.account_id
    assert row["next_script_name"] == "Script 1"
    # Script execution time must not shift interval cadence.
    e.clock[0] += 750
    it = e.q.pop_due_script(e.p.id)
    e.q.requeue_after_completion(it.profile_id, it.account_id, it.script_id,
                               schedule_config={"interval_minutes": 10})
    assert next(i for i in e.q._queue if i.account_id == it.account_id and i.script_id == it.script_id).due_timestamp in (1_001_200, 1_001_350)


def test_H_stop_resume_preserves_queue_and_completed_task_offset(env):
    e = env
    def stop_mid_script(runner, trace):
        if len(tasks(trace)) == 2:
            runner.request_stop()
    trace, _ = run_offline(e, stop_mid_script)
    assert len(e.q._queue) == 4
    assert len({(i.profile_id, i.account_id, i.script_id) for i in e.q._queue}) == 4
    assert e.engine.stop_profile(e.p.id)
    assert len(e.q._queue) == 4
    e.engine.start_profile(e.p.id)
    rest, _ = run_offline(e)
    assert tasks(rest)[0][2] == "task_1b"  # interrupted task resumes; completed task_1a is preserved
    assert len(tasks(rest)) == 7


def test_H_pause_and_startup_offline_preserve_due_jobs(env):
    e = env
    runner = e.engine._runners[e.p.id]
    before = list(e.q._queue)
    e.engine.disarm_profile(e.p.id)
    assert list(e.q._queue) == before
    runner._startup_orchestrator = SimpleNamespace(orchestrate_startup=lambda **kw:
        SimpleNamespace(success=False, message="offline", stage="CONNECT"))
    runner._run_loop()
    assert list(e.q._queue) == before
    assert e.ps.get_profile(e.p.id).status == "BLOCKED"


def test_H_pause_finishes_current_script_then_resume_drains_remaining_jobs(env):
    e = env
    def pause(runner, trace):
        if len(tasks(trace)) == 1:
            e.engine.disarm_profile(e.p.id)
    trace, _ = run_offline(e, pause)
    assert len(tasks(trace)) == 2
    assert len(e.q._queue) == 4
    e.engine.arm_profile(e.p.id)
    rest, _ = run_offline(e)
    assert len(tasks(rest)) == 6
    assert tasks(rest)[0][1] == e.scripts[1].id


def test_H_unexpected_dispatch_exception_preserves_job(env):
    e = env
    def fail(runner, trace):
        raise RuntimeError("offline simulated disconnect")
    run_offline(e, fail)
    assert len(e.q._queue) == 4
    assert e.ps.get_profile(e.p.id).status == "BLOCKED"
    assert e.q.has_queued_item(e.p.id, e.a.id, e.scripts[0].id)


@pytest.mark.parametrize("change", ["disabled", "deleted", "unassigned", "foreign", "inactive"])
def test_I_invalid_pending_scripts_never_dispatch(env, change):
    e = env
    s = e.scripts[0]
    if change == "disabled":
        e.ss.set_profile_script_toggle(e.p.id, s.id, False)
    elif change == "deleted":
        e.ss.delete_script(s.id)
    elif change == "unassigned":
        e.ps.delete_profile_override(e.p.id, s.id)
    elif change == "foreign":
        a = e.st.get_account(e.a.id)
        a.profile_id = "foreign"
        e.st.save_account(a)
    else:
        a = e.st.get_account(e.a.id)
        a.is_active = False
        e.st.save_account(a)
    trace, _ = run_offline(e)
    if change in ("foreign", "inactive"):
        assert all(r[0] != e.a.id for r in tasks(trace))
    else:
        assert all(r[1] != s.id for r in tasks(trace))


def test_J_effective_config_precedence_and_profile_order(env):
    e = env
    s = e.scripts[0]
    s.tasks[0].config = {"marker": "script", "zero": 10}
    e.ss.update_script(s)
    key = s.tasks[0].task_key
    e.ss.set_profile_task_override(e.p.id, s.id, key, config_override={"marker": "profile"})
    e.ss.set_account_task_override(e.a.id, s.id, key, config_override={"marker": "account", "zero": 0})
    state = e.ss.resolve_effective_task_state(e.a.id, s.id, key, e.p.id)
    assert state["config"]["marker"] == "account"
    assert state["config"]["zero"] == 0
    other = e.ss.resolve_effective_task_state(e.b.id, s.id, key, e.p.id)
    assert other["config"]["marker"] == "profile"
    e.ss.set_profile_schedule_override(e.p.id, s.id, "USER", {"interval_minutes": 20})
    e.ss.set_account_schedule_override(e.a.id, s.id, "USER", {"interval_minutes": 5})
    assert e.ss.resolve_effective_schedule(e.p.id, e.a.id, s.id)["source"] == "ACCOUNT"
    assert e.ss.resolve_effective_schedule(e.p.id, e.b.id, s.id)["source"] == "PROFILE"
    e.ss.set_profile_script_toggle(e.p.id, s.id, False)
    e.ss.set_account_script_toggle(e.a.id, s.id, True)
    assert not e.ss.is_script_assigned_enabled(e.p.id, e.a.id, s.id)
    assert not e.ss.is_script_assigned_enabled(e.p.id, e.b.id, s.id)
    e.ss.set_profile_script_toggle(e.p.id, s.id, True)
    assert e.ss.is_script_assigned_enabled(e.p.id, e.a.id, s.id)
    e.ss.set_account_script_toggle(e.a.id, e.scripts[1].id, True, priority_index=-99)
    e.q.clear()
    e.engine.start_profile(e.p.id, force_run=True)
    assert [e.q.pop_due_script(e.p.id).script_id for _ in range(2)] == [s.id for s in e.scripts]


def test_G_mixed_auto_schedule_countdown_uses_remaining_script(env):
    e = env
    for a in (e.a, e.b):
        e.ss.set_account_auto_schedule_toggle(a.id, e.scripts[0].id, False)
    run_offline(e)
    row = build_dashboard_data(e.ps, e.ss, e.engine)["rows"][0]
    assert row["next_script_name"] == "Script 2"
    assert row["next_run_at"] == 1_001_200
    assert row["is_auto_scheduled"] is True


def test_initialization_excludes_global_scripts_and_preserves_profile_order(env):
    e = env
    e.ss.create_script("Global only")
    e.q.clear()
    e.engine.start_profile(e.p.id, force_run=True)
    assert len(e.q._queue) == 4
    assert [e.q.pop_due_script(e.p.id).script_id for _ in range(2)] == [s.id for s in e.scripts]


def test_A_one_account_two_due_scripts_with_disabled_task(env):
    e = env
    e.q.cancel_profile_items(e.p.id)
    for i, s in enumerate(e.scripts):
        e.q.schedule_script(e.p.id, e.a.id, s.id, i)
    e.ss.set_account_task_override(e.a.id, e.scripts[0].id, "task_1b", enabled=False)
    trace, statuses = run_offline(e)
    assert [r[2] for r in tasks(trace)] == ["task_1a", "task_2a", "task_2b"]
    assert statuses.count("WAITING") == 1


def test_H_retry_uses_same_account_and_finishes_remaining_tasks(env):
    e = env
    from aoz_desktop.core.task_adapter import TaskExecutionResult
    runner = e.engine._runners[e.p.id]
    runner._device_adapter = object()
    runner._resource_safe_point = lambda *args, **kw: None
    calls = []
    def adapter_factory(task_key, **kwargs):
        def execute(cfg):
            calls.append((task_key, dict(cfg)))
            return TaskExecutionResult(task_key, len(calls) > 1, "SUCCESS", "TEST", "offline")
        return SimpleNamespace(execute=execute)
    e.monkeypatch.setattr("aoz_desktop.runtime.engine.UnifiedTaskAdapter", adapter_factory)
    e.monkeypatch.setattr("aoz_desktop.runtime.engine.time.sleep", lambda _: None)
    trace, statuses = run_offline(e, real_tasks=True)
    assert len(calls) == 9  # eight tasks plus one retry; sibling tasks still finish
    assert calls[0] == calls[1]
    assert [key for key, _ in calls[2:]] == ["task_1b", "task_2a", "task_2b", "task_1a", "task_1b", "task_2a", "task_2b"]
    assert len(e.q._queue) == 4
    assert statuses.count("WAITING") == 1


def test_C_real_account_switch_contract_with_fake_task(env):
    e = env
    runner = e.engine._runners[e.p.id]
    runner._current_account_id = e.a.id
    runner._resource_safe_point = lambda *args, **kw: None
    fake_switch = MagicMock()
    fake_switch.return_value.run.return_value = SimpleNamespace(success=True)
    e.monkeypatch.setattr("switch_account_task.SwitchAccountTask", fake_switch)
    assert runner._switch_to_account_if_needed(e.p, e.b.id)
    cfg = fake_switch.call_args.kwargs["config"]
    assert cfg.target_account_id == e.b.id
    assert cfg.current_account_id == e.a.id
    assert cfg.username == "b"
    assert runner._current_account_id == e.b.id
    assert e.ps.get_profile(e.p.id).last_known_account_id == e.b.id


def test_F_second_profile_runs_only_own_account_and_assigned_script(env):
    e = env
    p2 = e.ps.create_profile("Profile 02", "PHONE", "offline-02")
    c = e.ps.add_farm_account(p2.id, "C", "c", "fake")
    e.ss.set_profile_script_toggle(p2.id, e.scripts[1].id, True)
    e.engine.start_profile(p2.id, force_run=True)
    other = SimpleNamespace(**{**vars(e), "p": p2, "a": c})
    trace, _ = run_offline(other)
    assert tasks(trace) == [(c.id, e.scripts[1].id, t.task_key) for t in e.scripts[1].tasks]
    assert len([i for i in e.q._queue if i.profile_id == e.p.id]) == 4


def test_fixed_daily_initial_schedule_is_not_dispatched_early(env):
    e = env
    e.q.clear()
    for s in e.scripts:
        e.ss.set_profile_schedule_override(e.p.id, s.id, "USER", {"cron_times": ["23:59"]})
    e.engine.start_profile(e.p.id)
    assert len(e.q._queue) == 4
    assert e.q.pop_due_script(e.p.id) is None


def test_scheduler_equal_due_replacement_does_not_remove_sibling_jobs():
    q = PriorityScheduler()
    q.schedule_script("p", "a", "s", due_timestamp=100)
    q.schedule_script("p", "b", "s", due_timestamp=100)
    q.schedule_script("p", "a", "s", due_timestamp=200)
    assert len(q._queue) == 2
    assert q.pop_due_script("p", 100).account_id == "b"
    assert q.peek_next_script("p").account_id == "a"
