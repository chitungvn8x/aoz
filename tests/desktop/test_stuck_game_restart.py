"""Farm night of 2026-12-26: a screen ESC does not leave blocked phone 04 for six hours. Restart the game first."""
import entry_recovery
import pytest

from aoz_desktop.core.task_adapter import TaskExecutionResult
from aoz_desktop.runtime import engine as engine_module
from tests.desktop.test_game_closed_and_switch_retry import farm, orchestration_environment  # noqa: F401


@pytest.fixture
def stuck(farm, monkeypatch):  # noqa: F811
    """farm.sticks: task -> results of its runs; the screen is stuck after each run listed there."""
    farm.device.game_closed = lambda: None                # the game itself keeps running
    farm.sticks, farm.reason = {}, "MAX_STEPS_EXCEEDED"
    states = entry_recovery.EntryState

    class Task:
        def __init__(self, task_key, **_k):
            self.task_key = task_key

        def execute(self, _c):
            farm.runs.append(self.task_key)
            left = farm.sticks.get(self.task_key)
            ok = left.pop(0) if left else None
            if ok is not None:
                farm.device.closed = "stuck"
            good = ok is not False
            return TaskExecutionResult(task_key=self.task_key, success=good, status="COMPLETED" if good else "FAILED",
                                       result_type="SUCCESS" if good else "STUCK", summary="x", elapsed_seconds=0.0)

    monkeypatch.setattr(engine_module, "UnifiedTaskAdapter", Task)
    monkeypatch.setattr(entry_recovery.EntryRecovery, "safe_return_to_target", lambda self, target_state, **_k: (
        (False, states.UNKNOWN, farm.reason) if farm.device.closed else (True, target_state, "OK")))
    farm.restarts = farm.runner._startup_orchestrator.restart_game
    return farm


def test_failed_task_on_a_stuck_screen_restarts_the_game_and_goes_on(stuck):
    stuck.sticks["quest_task"] = [False]
    assert stuck.run() is True
    assert stuck.restarts.call_count == 1 and stuck.opened == [stuck.one.id]
    assert stuck.runs[-1] == "read_email_task" and stuck.status() != "BLOCKED"


def test_finished_task_that_cannot_get_back_to_the_city(stuck):
    stuck.sticks["quest_task"] = [True]
    assert stuck.run() is True
    assert stuck.restarts.call_count == 1
    assert [t["status"] for t in stuck.runner.task_history] == ["SUCCESS", "SUCCESS"]


@pytest.mark.parametrize("reason", ["PROTECTED_STATE: LOGIN_SCREEN", "PROTECTED_STATE: PURCHASE_OR_RESOURCE_CONFIRM"])
def test_login_and_purchase_screens_are_left_by_a_restart_too(stuck, reason):
    stuck.sticks["quest_task"], stuck.reason = [True], reason
    assert stuck.run() is True
    assert stuck.restarts.call_count == 1 and stuck.status() != "BLOCKED"


def test_stop_by_the_user_is_not_a_stuck_screen(stuck):
    assert stuck.runner._restart_stuck_game(stuck.profile, stuck.one.id, "USER_STOP_REQUESTED") is False
    assert stuck.restarts.call_count == 0


def test_still_stuck_after_the_restart_blocks(stuck):
    stuck.sticks["quest_task"] = [True]
    stuck.runner._startup_orchestrator.orchestrate_startup.side_effect = (
        lambda **k: type("R", (), {"success": False, "message": "login"})())
    stuck.run()
    assert stuck.restarts.call_count == 1 and stuck.status() == "BLOCKED"


def test_stuck_screens_are_limited_per_step_not_per_hour(stuck):
    import time
    stuck.runner._game_reopens = [time.time()] * 3
    stuck.sticks["quest_task"], stuck.sticks["read_email_task"] = [True], [True]
    assert stuck.run() is True
    assert stuck.restarts.call_count == 2 and stuck.status() != "BLOCKED"


# -- phones 02 and 03 on the morning of 2026-12-26 ---------------------------------------
def test_stuck_before_the_step_restarts_and_runs_that_step(stuck):
    stuck.device.closed = "stuck"
    assert stuck.run() is True
    assert stuck.restarts.call_count == 1 and stuck.runs == ["quest_task", "read_email_task"]


def test_stuck_before_the_step_again_after_the_restart_blocks(stuck):
    def startup(**_k):                       # the restart works, the step's first screen is still not reached
        return type("R", (), {"success": True, "message": ""})()
    stuck.runner._startup_orchestrator.orchestrate_startup.side_effect = startup
    stuck.device.closed = "stuck"
    stuck.run()
    assert stuck.restarts.call_count == 1 and stuck.runs == [] and stuck.status() == "BLOCKED"


def test_failed_step_runs_again_after_the_restart(stuck):
    stuck.sticks["quest_task"] = [False]
    stuck.run()
    assert stuck.runs == ["quest_task", "quest_task", "read_email_task"]


def test_step_stuck_again_after_its_restart_blocks_with_the_reason(stuck):
    stuck.sticks["quest_task"] = [False, False]
    stuck.run()
    assert stuck.restarts.call_count == 1 and stuck.runs == ["quest_task", "quest_task"]
    assert stuck.status() == "BLOCKED"
    assert "Đã khởi động lại game 1 lần" in engine_module.get_profile_blocked_reason(stuck.profile.id)


def crash(stuck, monkeypatch, times, **result):
    """quest_task raises (or returns *result*) for its first *times* runs."""
    class Task:
        def __init__(self, task_key, **_k):
            self.task_key = task_key

        def execute(self, _c):
            stuck.runs.append(self.task_key)
            bad = self.task_key == "quest_task" and stuck.runs.count("quest_task") <= times
            if bad and not result:
                raise ValueError("boom")
            return TaskExecutionResult(task_key=self.task_key, success=not bad, summary="x", elapsed_seconds=0.0,
                                       **(result if bad else {"status": "COMPLETED", "result_type": "SUCCESS"}))
    monkeypatch.setattr(engine_module, "UnifiedTaskAdapter", Task)


@pytest.mark.parametrize("result", [{}, {"status": "FAILED", "result_type": "ENTRY_RECOVERY_FAILED"}])
@pytest.mark.parametrize("times,blocked", [(1, False), (9, True)])
def test_crashed_step_gets_one_restart(stuck, monkeypatch, result, times, blocked):
    crash(stuck, monkeypatch, times, **result)
    stuck.run()
    assert stuck.restarts.call_count == 1 and stuck.runs.count("quest_task") == 2
    assert (stuck.status() == "BLOCKED") is blocked


def test_safety_stop_is_never_tried_again(stuck, monkeypatch):
    crash(stuck, monkeypatch, 9, status="FAILED", result_type="SAFETY_VIOLATION")
    stuck.run()
    assert stuck.restarts.call_count == 0 and stuck.runs == ["quest_task"] and stuck.status() == "BLOCKED"


def test_a_step_run_inside_another_has_its_own_restart(stuck):
    stuck.runner._step_restarted = True
    stuck.device.closed = "stuck"
    assert stuck.runner._execute_single_task_with_recovery(
        stuck.profile, stuck.one.id, stuck.script.id, 0, "quest_task") is True
    assert stuck.restarts.call_count == 1 and stuck.runner._step_restarted is True


@pytest.mark.parametrize("answers,state,restarts,blocked", [
    (["STUCK", "CREATED"], "OPENING", 1, False),
    (["STUCK", "STUCK"], "OPENING", 1, True),
    (["STUCK"], "PENDING", 0, True),         # not registered yet: a restart could open another guest character
    (["CREDENTIAL_ERROR"], "OPENING", 0, True),
])
def test_stuck_opening_gets_one_restart(stuck, monkeypatch, answers, state, restarts, blocked):
    import account_creation_task as ac
    from types import SimpleNamespace

    class Creation:
        def __init__(self, *_a, **_k):
            pass

        def run(self):
            self.kind = answers.pop(0)

        def last_result(self):
            return SimpleNamespace(result_type=self.kind, success=self.kind == "CREATED", summary="x",
                                   next_wake_at=None, error_code="E")

    monkeypatch.setattr(ac, "AccountCreationTask", Creation)
    acc = stuck.runner.profile_service.storage.get_account(stuck.one.id)
    done = stuck.runner._create_account(stuck.profile, acc, state, stuck.script.id, 0, None)
    assert done is (not blocked) and answers == []
    assert stuck.restarts.call_count == restarts and (stuck.status() == "BLOCKED") is blocked
