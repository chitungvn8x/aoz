"""Farm log of 2026-12-25: the game closed itself on phone 03, and one failed login blocked the phone."""
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

import entry_recovery
from aoz_desktop.core.task_adapter import TaskExecutionResult
from aoz_desktop.runtime import engine as engine_module
from aoz_desktop.runtime.engine import get_profile_blocked_reason
from device_adapter import CancellableDeviceAdapter, GameClosedError
from phone_farm_adapter import PhoneFarmAdapter
from tests.desktop.test_scheduler_e2e_mock import _make_runner, orchestration_environment  # noqa: F401

GAME = "com.camelgames.aoz.vn"
HOME = "com.sec.android.app.launcher"


def focus(package, activity="Main"):
    return (f"  mCurrentFocus=Window{{af10 u0 {package}/{package}.{activity}}}\n"
            f"  mFocusedApp=ActivityRecord{{99 u0 {package}/.{activity} t12}}")


# -- reading what is on screen ------------------------------------------------
def phone(windows, running=True):
    adapter = PhoneFarmAdapter.__new__(PhoneFarmAdapter)
    adapter.sent = []
    adapter._shell_out = lambda *a: windows if "dumpsys" in a[0] else ("123" if running else "")
    adapter._run_adb_cmd = lambda cmd, **k: adapter.sent.append(cmd)
    return adapter


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr("phone_farm_adapter.time.sleep", lambda s: None)


@pytest.mark.parametrize("windows,running,closed", [
    (focus(GAME), True, None),
    (focus(HOME), True, HOME),
    (focus(HOME), False, HOME),
    (focus("com.android.vending"), True, None),                 # payment sheet on top of the game
    (focus("com.android.vending"), False, "com.android.vending"),
    (focus("com.google.android.youtube"), False, "com.google.android.youtube"),
    (focus("com.zing.zalo"), True, "com.zing.zalo"),
    ("  mCurrentFocus=Window{1 u0 NotificationShade}\n" + focus(HOME).splitlines()[1], False, None),
    ("  mCurrentFocus=null\n" + focus(GAME).splitlines()[1], True, None),
    (f"  mCurrentFocus=Window{{1 u0 Application Error: {GAME}}}", True, "android"),
    ("", True, None),
])
def test_what_counts_as_closed(windows, running, closed):
    assert phone(windows, running).game_closed() == closed


def test_a_short_change_of_window_is_not_a_closed_game():
    adapter = phone("")
    seen = iter([focus(HOME), focus(GAME)])
    adapter._shell_out = lambda *a: next(seen) if "dumpsys" in a[0] else "123"
    assert adapter.game_closed() is None


def test_esc_on_the_home_screen_stops_the_task_and_is_not_sent():
    adapter = phone(focus(HOME))
    adapter.watch_game = True
    with pytest.raises(GameClosedError):
        try:
            CancellableDeviceAdapter(adapter).send_key("{ESC}")
        except Exception:                      # what the tasks do everywhere
            pytest.fail("a task would have swallowed it")
    assert adapter.sent == []


def test_outside_a_task_nothing_is_checked():
    adapter = phone(focus(HOME))
    adapter.send_key("{ESC}")
    assert adapter.sent == [["shell", "input", "keyevent", "4"]]


def test_a_task_that_only_looks_notices_it_too():
    adapter = phone(focus(HOME))
    adapter.watch_game = True
    adapter._game_checked_at = time.monotonic() - 16
    with pytest.raises(GameClosedError):
        adapter.capture()


# -- the runner -----------------------------------------------------------------
class Device:
    """Phone whose game can close; reopened only by the startup orchestrator."""
    serial, watch_game = "x", False

    def __init__(self):
        self.closed = None

    def game_closed(self):
        return self.closed


@pytest.fixture
def farm(orchestration_environment, monkeypatch):  # noqa: F811
    env = orchestration_environment
    device = Device()
    states = entry_recovery.EntryState

    class Recovery:
        def __init__(self, *_a, **_k):
            pass

        def capture_screenshot(self):
            return object()

        def detect_state(self, _s):
            return (states.UNKNOWN if device.closed else states.MAIN_CITY), 1.0

        def is_modal_container_confirmed(self, _s):
            return False, ""

        def safe_return_to_target(self, target_state, **_k):
            return (False, states.UNKNOWN, "NO_VISUAL_PROGRESS") if device.closed else (True, target_state, "OK")

        def ensure_entry_state(self, target_state, **_k):
            return not device.closed, states.UNKNOWN if device.closed else target_state

    plan, runs = {}, []                      # task -> one step per run: None = success, else what covers the game

    class Task:
        def __init__(self, task_key, **_k):
            self.task_key = task_key

        def execute(self, _c):
            runs.append(self.task_key)
            assert device.watch_game is True
            steps = plan.get(self.task_key) or [None]
            step = steps.pop(0) if self.task_key in plan and plan[self.task_key] else None
            if step:
                device.closed = step
                raise GameClosedError(step)
            return TaskExecutionResult(task_key=self.task_key, success=True, status="COMPLETED",
                                       result_type="SUCCESS", summary="ok", elapsed_seconds=0.0)

    monkeypatch.setattr(entry_recovery, "EntryRecovery", Recovery)
    monkeypatch.setattr(engine_module, "UnifiedTaskAdapter", Task)
    monkeypatch.setattr(engine_module, "save_debug_frame", lambda *a: None)
    monkeypatch.setattr(engine_module.time, "sleep", lambda s: None)
    runner = _make_runner(env)
    runner._device_adapter = device
    runner._stop_event = SimpleNamespace(on=False)
    stop = runner._stop_event
    stop.is_set, stop.wait = (lambda: stop.on), (lambda s=None: stop.on)
    stop.set = lambda: setattr(stop, "on", True)
    opened = []

    def startup(**kwargs):
        opened.append(kwargs["target_account_id"])
        device.closed = None
        return SimpleNamespace(success=True, message="")

    runner._startup_orchestrator = MagicMock()
    runner._startup_orchestrator.orchestrate_startup.side_effect = startup
    logins, answers = [], []                 # answers: False = failed login, default True

    def switch(_profile, account_id):
        logins.append(account_id)
        ok = answers.pop(0) if answers else True
        runner._switch_retryable = not ok
        return ok

    runner._switch_to_account_if_needed = switch
    profile, (one, two) = env["profile"], env["accounts"]
    script = env["scripts_by_order"][0]

    def run(account=one, priority=0, which=script):
        runner._cycle_deferred = False
        return runner._execute_script_pipeline_locked(profile, account.id, which.id, priority)

    return SimpleNamespace(env=env, runner=runner, device=device, plan=plan, runs=runs, opened=opened, run=run,
                           logins=logins, answers=answers, one=one, two=two, script=script, stop=stop,
                           status=lambda: env["profiles"].get_profile(profile.id).status, profile=profile,
                           due=lambda: {(q.account_id, q.script_id): q.due_timestamp for q in env["scheduler"]._queue})


def test_game_closed_inside_a_task_is_reopened_and_the_task_runs_again(farm):
    farm.plan["quest_task"] = [HOME]
    assert farm.run() is True
    assert farm.opened == [farm.one.id]
    assert farm.runs == ["quest_task", "quest_task", "read_email_task"]
    assert [t["status"] for t in farm.runner.task_history] == ["SUCCESS", "SUCCESS"]
    assert farm.status() != "BLOCKED" and farm.device.watch_game is False


def test_game_closed_in_both_tries_goes_on_with_the_next_task(farm):
    farm.plan["quest_task"] = [HOME, HOME]
    assert farm.run() is True
    assert farm.runs == ["quest_task", "quest_task", "read_email_task"]
    assert [t["status"] for t in farm.runner.task_history] == ["FAILED", "SUCCESS"]


def test_game_closed_before_the_script_starts(farm):
    farm.device.closed = HOME
    assert farm.run() is True
    assert farm.opened == [farm.one.id]


def test_android_error_box_restarts_the_game(farm):
    farm.plan["quest_task"] = ["android"]
    assert farm.run() is True
    assert farm.runner._startup_orchestrator.restart_game.call_count == 1


def test_fourth_time_within_an_hour_blocks_with_the_reason(farm):
    farm.plan["quest_task"] = [HOME, HOME]
    farm.plan["read_email_task"] = [HOME, HOME]
    farm.run()
    assert len(farm.opened) == 3
    assert farm.status() == "BLOCKED"
    assert "đã mở lại 3 lần" in get_profile_blocked_reason(farm.profile.id)


def test_old_reopens_do_not_count(farm):
    farm.runner._game_reopens = [time.time() - 3700] * 3
    farm.plan["quest_task"] = [HOME]
    assert farm.run() is True and len(farm.opened) == 1


def test_game_that_cannot_be_reopened_blocks(farm):
    farm.plan["quest_task"] = [HOME]
    farm.runner._startup_orchestrator.orchestrate_startup.side_effect = (
        lambda **k: SimpleNamespace(success=False, message="login"))
    farm.run()
    assert farm.status() == "BLOCKED"
    assert "mở lại không được" in get_profile_blocked_reason(farm.profile.id)


def test_stop_while_the_game_is_being_reopened_does_not_block(farm):
    def startup(**_k):
        farm.stop.on = True
        raise InterruptedError("stopped")
    farm.device.closed = HOME
    farm.runner._startup_orchestrator.orchestrate_startup.side_effect = startup
    farm.run()
    assert farm.status() != "BLOCKED" and farm.runs == []


def test_stop_by_the_user_does_not_reopen_the_game(farm):
    farm.device.closed = HOME
    farm.stop.on = True
    assert farm.runner._reopen_game_if_closed(farm.profile, farm.one.id) is False
    assert farm.opened == []


def test_a_task_inside_the_monster_task_gives_the_watch_back(farm):
    farm.device.watch_game = True
    farm.runner._execute_single_task_with_recovery(farm.profile, farm.one.id, farm.script.id, 0, "quest_task")
    assert farm.device.watch_game is True


def test_failed_login_is_tried_again_at_once(farm):
    farm.answers[:] = [False]
    assert farm.run() is True
    assert farm.logins == [farm.one.id] * 2
    assert farm.runner._switch_retry == {}


def test_second_failure_waits_and_lets_the_other_account_run(farm):
    farm.answers[:] = [False, False]
    before = time.time()
    assert farm.run() is False or farm.runs == []
    assert farm.status() != "BLOCKED" and farm.runner._cycle_deferred
    assert 295 < farm.due()[(farm.one.id, farm.script.id)] - before < 310
    # another script of the same account does not use up a try
    other = farm.env["scripts_by_order"][1]
    farm.run(which=other)
    assert farm.logins == [farm.one.id] * 2
    assert farm.due()[(farm.one.id, other.id)] == farm.due()[(farm.one.id, farm.script.id)]
    assert farm.run(account=farm.two) is True


def test_known_fleet_and_building_times_survive_the_wait(farm):
    scheduler, key = farm.env["scheduler"], (farm.profile.id, farm.one.id, farm.script.id)
    scheduler._building_wakes[key] = later = time.time() + 5000
    farm.answers[:] = [False, False]
    farm.run()
    assert scheduler._building_wakes[key] == later


def test_later_try_restarts_the_game_and_success_forgets_the_failures(farm):
    farm.answers[:] = [False, False]
    farm.run()
    farm.runner._switch_retry[farm.one.id]["at"] = 0
    assert farm.run() is True
    assert farm.runner._startup_orchestrator.restart_game.call_count == 2      # second and third login
    assert farm.runner._switch_retry == {}


def test_third_failed_round_blocks_after_four_logins(farm):
    farm.answers[:] = [False] * 9
    for _ in range(3):
        farm.run()
        if farm.one.id in farm.runner._switch_retry:
            farm.runner._switch_retry[farm.one.id]["at"] = 0
    assert len(farm.logins) == 4
    assert farm.status() == "BLOCKED"
    assert "ERR_ACCOUNT_SWITCH_FAILED" in get_profile_blocked_reason(farm.profile.id)


def test_run_now_does_not_wait(farm):
    farm.runner._switch_retry[farm.one.id] = {"rounds": 1, "at": time.time() + 300}
    assert farm.run(priority=-1) is True


def test_stop_during_a_login_does_not_block(farm):
    def switch(*_a):
        farm.stop.on = True
        farm.runner._switch_retryable = True
        return False
    farm.runner._switch_to_account_if_needed = switch
    farm.run()
    assert farm.status() != "BLOCKED"
