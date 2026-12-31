"""Vong doi cua Khai pha va Xay dung: xong han thi khong chay lai, xong ca hai thi tat kich ban cho rieng tai khoan."""
import json
import time
from unittest.mock import MagicMock, patch

import pytest

from aoz_desktop.bridge.aoz_bridge import ProfileBridge
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.runtime.engine import ProfileRunner
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.services import profile_service as module
from aoz_desktop.services.default_scripts import NEW_ACCOUNT_SCRIPT_ID, seed_default_scripts
from aoz_desktop.services.phone_alert_service import PhoneAlertService
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService

EXPAND, DEVELOP = "city_expansion_task", "city_development_task"
HOUR = 3600.0
EMPTY = {"icons": 0, "views": 23}


class Clock:
    now = 1_800_000_000.0

    def time(self):
        return self.now

    def __getattr__(self, name):
        return getattr(time, name)


@pytest.fixture
def clock(monkeypatch):
    c = Clock()
    monkeypatch.setattr(module, "time", c)
    return c


@pytest.fixture
def env(tmp_path):
    storage = EncryptedLocalStorage(str(tmp_path / "s.enc"), machine_id="m")
    profiles, scripts = ProfileService(storage), ScriptService(storage, TaskRegistry())
    seed_default_scripts(scripts)
    profile = profiles.create_profile(name="P", device_type="LDPLAYER", device_id="emu-1")
    accounts = [profiles.add_farm_account(profile.id, n, f"{n}@x", "gia") for n in ("A", "B")]
    profiles.set_profile_script_toggle(profile.id, NEW_ACCOUNT_SCRIPT_ID, True, 0)
    return storage, profiles, scripts, profile, accounts


def record(env, key, result="COMPLETED", ok=True, wake=None, **payload):
    return env[1].record_city_progress(env[4][0].id, key, ok, result, payload, wake)


def expanded(env, wake=None):
    return record(env, EXPAND, "TARGET_LEVEL_REACHED", wake=wake, target_reached=True, target_pressed=True,
                  hall_building=wake is not None)


def due(env):
    return env[1].city_development_due(env[4][0].id)


def done(env, key):
    return env[1].city_task_done(env[4][0].id, key)


def finish_all(env, clock):
    expanded(env)
    for _ in range(3):
        events = record(env, DEVELOP, **EMPTY)
        clock.now += 3 * HOUR
    return events


def test_expansion_is_reported_once_and_survives_a_restart(env, tmp_path):
    assert expanded(env) == ["expansion_done"] and expanded(env) == []
    again = ProfileService(EncryptedLocalStorage(str(tmp_path / "s.enc"), machine_id="m"))
    assert again.city_task_done(env[4][0].id, EXPAND) and not again.city_task_done(env[4][1].id, EXPAND)


def test_cities_finished_before_the_last_plot_counted_are_looked_at_once_more(env, clock):
    a = env[4][0]
    a.city_progress = {"expansion_done": True, "hall_done_at": clock.now - HOUR, "development_due": False,
                       "development_done": True, "hall_building": False}
    env[0].save_account(a)
    assert not done(env, EXPAND)
    record(env, EXPAND, "OUT_OF_SPEEDUPS", hall_building=True)
    assert not done(env, EXPAND) and done(env, DEVELOP)
    events = record(env, EXPAND, "TARGET_LEVEL_REACHED", target_reached=True, battles_won=1)
    assert events == ["expansion_done"] and done(env, EXPAND)
    assert not done(env, DEVELOP) and due(env), "the new land has icons again"
    env[1].restart_city_task(a.id, EXPAND)
    assert not done(env, EXPAND)


def test_missing_plan_never_finishes_but_is_told_once_per_episode(env):
    assert record(env, EXPAND, "NO_RESCUE_PLAN") == ["no_plan"]
    assert record(env, EXPAND, "NO_RESCUE_PLAN") == []
    record(env, EXPAND, "OUT_OF_SPEEDUPS")
    assert record(env, EXPAND, "NO_RESCUE_PLAN") == ["no_plan"] and not done(env, EXPAND)


def test_press_is_remembered_until_a_run_says_otherwise(env):
    record(env, EXPAND, "TIME_LIMIT", target_pressed=True)
    record(env, EXPAND, "FAILED", ok=False)                              # lan chay hong khong bao gi ca
    assert env[1].city_progress(env[4][0].id)["target_pressed"]
    record(env, EXPAND, "OUT_OF_SPEEDUPS", target_pressed=False)
    assert "target_pressed" not in env[1].city_progress(env[4][0].id)


def test_development_ends_after_three_empty_runs_over_six_hours(env, clock):
    expanded(env)
    assert record(env, DEVELOP, **EMPTY) == [] and not due(env)          # cho 3 gio roi moi quet lai
    clock.now += 3 * HOUR
    assert due(env) and record(env, DEVELOP, **EMPTY) == []
    clock.now += 3 * HOUR
    assert due(env) and record(env, DEVELOP, **EMPTY) == ["development_done"] and done(env, DEVELOP)


def test_three_quick_empty_runs_are_not_enough(env, clock):
    expanded(env)
    for _ in range(4):
        clock.now += 60
        assert record(env, DEVELOP, **EMPTY) == []


@pytest.mark.parametrize("payload", [{"icons": 1, "views": 23}, {"icons": 1, "views": 23, "built": 1}, {"icons": 0, "views": 3}])
def test_an_icon_or_a_short_scan_starts_the_count_again(env, clock, payload):
    expanded(env)
    record(env, DEVELOP, **EMPTY)
    clock.now += 3 * HOUR
    record(env, DEVELOP, **payload)
    for _ in range(2):
        clock.now += 3 * HOUR
        assert record(env, DEVELOP, **EMPTY) == []
    clock.now += 3 * HOUR
    assert record(env, DEVELOP, **EMPTY) == ["development_done"]


def test_empty_runs_do_not_count_before_the_hall_is_finished(env, clock):
    assert record(env, DEVELOP, **EMPTY) == []
    expanded(env, wake=clock.now + 10 * HOUR)
    for _ in range(3):
        clock.now += 3 * HOUR
        assert record(env, DEVELOP, **EMPTY) == [] and not due(env)
    clock.now += 2 * HOUR
    assert due(env)
    assert not env[1].city_progress(env[4][0].id).get("empty_runs")


def test_three_days_without_progress_is_told_once(env, clock):
    expanded(env)
    stuck = {"icons": 2, "views": 23, "clear_lost": 2}
    events = []
    for _ in range(30):
        events += record(env, DEVELOP, **stuck)
        clock.now += 3 * HOUR
    assert events == ["development_stalled"] and not done(env, DEVELOP)
    record(env, DEVELOP, icons=2, views=23, cleared=1)
    assert record(env, DEVELOP, **stuck) == []


def runner_for(env, alerts=None):
    _, profiles, scripts, profile, _ = env
    return ProfileRunner(profile_id=profile.id, profile_service=profiles, script_service=scripts,
                         scheduler=PriorityScheduler(), device_adapter_factory=lambda _: MagicMock(),
                         telegram_service=alerts)


def cycle(env, runner, account=None, script_id=NEW_ACCOUNT_SCRIPT_ID):
    ran = []

    def execute(_p, _a, _s, _i, key):
        ran.append(key)
        runner.task_history.append({"task_key": key, "status": "SUCCESS", "result_type": "COMPLETED"})
        return True

    with patch.object(runner, "_run_account_creation_if_needed", return_value=None), \
            patch.object(runner, "_switch_to_account_if_needed", return_value=True), \
            patch.object(runner, "_execute_single_task_with_recovery", side_effect=execute):
        runner._execute_script_pipeline(env[3], (account or env[4][0]).id, script_id, 0)
    return ran


def enabled(env, account, script_id=NEW_ACCOUNT_SCRIPT_ID):
    return env[2].is_script_assigned_enabled(env[3].id, account.id, script_id)


def alerts():
    a = MagicMock()
    a.should_alert.return_value = False
    return a


def test_finished_starter_script_is_switched_off_for_this_account_only(env, clock):
    a, b = env[4]
    runner, phone = runner_for(env), alerts()
    runner.telegram_service = phone
    cycle(env, runner)
    assert enabled(env, a) and runner.scheduler.has_queued_item(env[3].id, a.id, NEW_ACCOUNT_SCRIPT_ID)
    phone.milestone.assert_not_called()
    assert finish_all(env, clock) == ["development_done"]
    cycle(env, runner)
    assert not enabled(env, a) and enabled(env, b)
    assert not runner.scheduler.has_queued_item(env[3].id, a.id, NEW_ACCOUNT_SCRIPT_ID)
    assert env[2].get_script(NEW_ACCOUNT_SCRIPT_ID) is not None
    (title, text), = [c.args for c in phone.milestone.call_args_list]
    assert title.startswith("A: đã xong Mẫu 3") and "gán kịch bản" in text


def test_the_next_script_takes_over(env, clock):
    a = env[4][0]
    follow = env[2].create_script("Farm hằng ngày")
    env[2].append_task_to_script(follow.id, "quest_task")
    env[1].set_profile_script_toggle(env[3].id, follow.id, True, 1)
    runner = runner_for(env, alerts())
    finish_all(env, clock)
    cycle(env, runner)
    assert runner.scheduler.has_queued_item(env[3].id, a.id, follow.id)
    assert "Farm hằng ngày" in runner.telegram_service.milestone.call_args.args[1]


def test_next_script_without_automatic_schedule_is_pointed_out(env, clock):
    a = env[4][0]
    follow = env[2].create_script("Farm tay")
    env[2].append_task_to_script(follow.id, "quest_task")
    env[1].set_profile_script_toggle(env[3].id, follow.id, True, 1)
    runner = runner_for(env, alerts())
    finish_all(env, clock)
    with patch.object(env[2], "resolve_effective_schedule", return_value={"auto_schedule_enabled": False}):
        cycle(env, runner)
    assert not runner.scheduler.has_queued_item(env[3].id, a.id, follow.id)
    assert "đang tắt lịch tự động" in runner.telegram_service.milestone.call_args.args[1]


def test_script_with_other_work_is_never_switched_off(env, clock):
    a = env[4][0]
    env[2].append_task_to_script(NEW_ACCOUNT_SCRIPT_ID, "alliance_help_task")
    finish_all(env, clock)
    cycle(env, runner_for(env))
    assert enabled(env, a)


def test_script_switched_on_again_by_hand_stays_on(env, clock):
    a = env[4][0]
    runner = runner_for(env, alerts())
    finish_all(env, clock)
    cycle(env, runner)
    env[2].set_account_script_toggle(a.id, NEW_ACCOUNT_SCRIPT_ID, True)
    cycle(env, runner)
    assert enabled(env, a) and runner.telegram_service.milestone.call_count == 1


def test_finished_tasks_are_skipped_without_touching_the_phone(env, clock):
    runner = runner_for(env)
    finish_all(env, clock)
    for key in (EXPAND, DEVELOP):
        assert runner._execute_single_task_with_recovery_impl(env[3], env[4][0].id, NEW_ACCOUNT_SCRIPT_ID, 0, key)
        assert runner.task_history[-1]["status"] == "SKIPPED" and "xong hẳn" in runner.task_history[-1]["reason"]


def test_unconfirmed_press_reaches_the_next_run(env):
    from entry_recovery import EntryState
    from aoz_desktop.core.task_adapter import TaskExecutionResult
    record(env, EXPAND, "TIME_LIMIT", target_pressed=True)
    runner, given = runner_for(env, alerts()), []
    runner._device_adapter = MagicMock()

    def execute(config, *_, **__):
        given.append(config)
        return TaskExecutionResult(EXPAND, True, "COMPLETED", "TARGET_LEVEL_REACHED", "x", telemetry={"target_reached": True})

    with patch("entry_recovery.EntryRecovery") as recovery, \
            patch("aoz_desktop.runtime.engine.UnifiedTaskAdapter", return_value=MagicMock(execute=execute)):
        rec = recovery.return_value
        rec.detect_state.return_value = (EntryState.MAIN_CITY, 0.01)
        rec.is_modal_container_confirmed.return_value = (False, "")
        rec.safe_return_to_target.return_value = (True, EntryState.MAIN_CITY, "OK")
        assert runner._execute_single_task_with_recovery(env[3], env[4][0].id, NEW_ACCOUNT_SCRIPT_ID, 0, EXPAND)
    assert given[0]["target_pressed"] is True and done(env, EXPAND)
    assert runner.telegram_service.milestone.call_args.args[0] == "A: khai phá xong"


def test_run_again_button(env, clock):
    storage, profiles, scripts, profile, (a, _) = env
    runner = runner_for(env)
    finish_all(env, clock)
    cycle(env, runner)
    engine = MagicMock(scheduler=runner.scheduler)
    engine.is_armed.return_value = True
    bridge = ProfileBridge(profiles, script_service=scripts, engine=engine)

    def finished():
        rows = json.loads(bridge.getAccountEffectiveScripts(profile.id, a.id))["scripts"]
        return [t["task_key"] for s in rows for t in s["tasks"] if t["finished"]]

    assert finished() == [EXPAND, DEVELOP]
    assert json.loads(bridge.restartCityTask(a.id, NEW_ACCOUNT_SCRIPT_ID, DEVELOP)) == {"success": True, "scheduled": True}
    assert finished() == [EXPAND] and enabled(env, a) and due(env)
    assert json.loads(bridge.restartCityTask(a.id, NEW_ACCOUNT_SCRIPT_ID, EXPAND))["success"] and finished() == []
    assert not json.loads(bridge.restartCityTask(a.id, NEW_ACCOUNT_SCRIPT_ID, "quest_task"))["success"]
    assert not json.loads(bridge.restartCityTask(a.id, "other", EXPAND))["success"]


def test_milestone_needs_only_the_main_switch():
    sent = []
    service = PhoneAlertService(publish=lambda p: (sent.append(p) or True, ""))
    assert not service.milestone("t", "m")
    service.enabled, service.topic = True, "x"
    assert service.milestone("t", "m")
    service._queue.join()
    assert sent[0]["title"] == "t" and sent[0]["message"].startswith("m")


def test_side_job_times_are_kept_until_they_pass(env, clock):
    record(env, EXPAND, "INSUFFICIENT_RESOURCES", side_job_until=clock.now + HOUR, side_wait_until=0.0)
    state = env[1].city_progress(env[4][0].id)
    assert state["side_job_until"] == clock.now + HOUR and "side_wait_until" not in state
    clock.now += 2 * HOUR
    record(env, EXPAND, "OUT_OF_SPEEDUPS", side_job_until=clock.now - HOUR)
    assert "side_job_until" not in env[1].city_progress(env[4][0].id)


def test_tap_points_are_kept_for_the_next_run(env):
    points = {"building_recon_center>building_oil_refinery": 2}
    record(env, EXPAND, "OUT_OF_SPEEDUPS", tap_points=points)
    assert env[1].city_progress(env[4][0].id)["tap_points"] == points
    record(env, EXPAND, "OUT_OF_SPEEDUPS", tap_points={})
    assert "tap_points" not in env[1].city_progress(env[4][0].id)
