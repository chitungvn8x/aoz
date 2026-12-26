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


def test_protected_screen_is_not_restarted(stuck):
    stuck.sticks["quest_task"], stuck.reason = [True], "PROTECTED_STATE: LOGIN_SCREEN"
    stuck.run()
    assert stuck.restarts.call_count == 0 and stuck.status() == "BLOCKED"


def test_still_stuck_after_the_restart_blocks(stuck):
    stuck.sticks["quest_task"] = [True]
    stuck.runner._startup_orchestrator.orchestrate_startup.side_effect = (
        lambda **k: type("R", (), {"success": False, "message": "login"})())
    stuck.run()
    assert stuck.restarts.call_count == 1 and stuck.status() == "BLOCKED"


def test_the_hourly_limit_is_shared(stuck):
    import time
    stuck.runner._game_reopens = [time.time()] * 3
    stuck.sticks["quest_task"] = [True]
    stuck.run()
    assert stuck.restarts.call_count == 0 and stuck.status() == "BLOCKED"
