"""After a login the bot plays only when the city name was read; the few cases without a name keep working."""
import os
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import cv2
import pytest

import entry_recovery
import switch_account_task
from aoz_desktop.runtime import engine as em
from aoz_desktop.runtime.engine import get_profile_blocked_reason
from tests.desktop.test_game_closed_and_switch_retry import HOME, farm, orchestration_environment  # noqa: F401

OK, WRONG, UNREAD = em.IDENTITY_MATCH, em.IDENTITY_MISMATCH, em.IDENTITY_UNAVAILABLE


@pytest.fixture
def login(farm, monkeypatch):  # noqa: F811
    """The real switch step; login.reads: what each look at the city name gives (the last one repeats)."""
    runner = farm.runner
    del runner._switch_to_account_if_needed                 # the fake of the farm fixture
    state = SimpleNamespace(reads=[UNREAD], looks=0, switches=0, unnamed=False, opening=False, farm=farm, runner=runner)

    def look(_profile, _account_id):
        state.looks += 1
        runner._unnamed_city = state.unnamed
        return state.reads.pop(0) if len(state.reads) > 1 else state.reads[0]

    def switch(**_k):
        state.switches += 1
        return SimpleNamespace(run=lambda: SimpleNamespace(success=True, summary="", error_code=""))

    monkeypatch.setattr(runner, "_verify_in_game_account_identity", look)
    monkeypatch.setattr(switch_account_task, "SwitchAccountTask", switch)
    monkeypatch.setattr(runner, "_opening_shown", lambda dialog_counts, tries=2: state.opening)
    storage = runner.profile_service.storage
    monkeypatch.setattr(storage, "get_account_password", lambda _id: "x", raising=False)
    state.go = lambda: runner._switch_to_account_if_needed(farm.profile, farm.one.id)
    return state


def test_unread_name_is_not_accepted(login):
    assert login.go() is False
    assert login.runner._switch_retryable and login.looks == 4 and login.switches == 1
    assert login.runner._verified_account_id is None and login.runner._name_read is None


@pytest.mark.parametrize("reads,looks", [([UNREAD, OK], 2), ([UNREAD, UNREAD, OK], 3), ([UNREAD, UNREAD, UNREAD, OK], 4)])
def test_name_read_in_a_later_look(login, reads, looks):
    login.reads = reads
    assert login.go() is True
    assert login.looks == looks and login.runner._name_read == login.farm.one.id


def test_script_does_not_run_and_the_phone_is_blocked_only_after_the_usual_rounds(login):
    farm = login.farm  # noqa: F811
    for _ in range(3):
        assert farm.status() != "BLOCKED"
        farm.run()
        if farm.one.id in farm.runner._switch_retry:
            farm.runner._switch_retry[farm.one.id]["at"] = 0
    assert farm.runs == [] and farm.status() == "BLOCKED"
    assert farm.runner._startup_orchestrator.restart_game.call_count >= 1
    assert "không đọc được đúng tên thành phố" in get_profile_blocked_reason(farm.profile.id)


@pytest.mark.parametrize("priority", [0, -1])
def test_real_loop_ends_by_itself_when_the_name_is_never_read(login, monkeypatch, priority):
    """The loop waits between the rounds, then blocks the phone and stops: no endless waiting, also for 'Chạy ngay'."""
    farm, runner = login.farm, login.runner  # noqa: F811
    scheduler, waits = farm.env["scheduler"], []
    scheduler._queue.clear()
    scheduler.schedule_script(farm.profile.id, farm.one.id, farm.script.id, priority, time.time() - 1,
                              "MANUAL" if priority < 0 else "USER")
    runner.SWITCH_RETRY_S = .05
    runner.engine = None
    runner._startup_orchestrator.orchestrate_startup.side_effect = lambda **_k: SimpleNamespace(
        success=True, message="", account_id=farm.one.id, adapter=farm.device)

    def wait(timeout=1.0):
        waits.append(timeout)
        assert len(waits) < 200, "the loop never ends"
        threading.Event().wait(.01)

    monkeypatch.setattr(runner, "_wait_for_work", wait)
    runner._run_loop()
    assert farm.runs == [] and farm.status() == "BLOCKED" and login.switches == 4 and waits


def test_new_city_with_the_default_name_goes_on(login):
    login.unnamed = True
    account = login.runner.profile_service.storage.get_account(login.farm.one.id)
    account.resource_snapshot = None
    assert login.go() is True
    assert login.runner._name_read is None                  # so no resources or level are saved under this name
    account.resource_snapshot = {"food": 1}                 # its name was read before: this is another character
    assert login.go() is False


def test_opening_battles_are_left_to_the_caller(login):
    login.opening = True
    assert login.go() is False and login.runner._switch_retryable
    assert login.looks == 3                                 # no last look on top of the battles


def test_name_confirmed_before_the_sleep_is_not_read_again(login):
    login.runner._ahead_confirmed = login.farm.one.id
    assert login.farm.run() is True and login.looks == 0


def test_reopened_game_without_a_confirmed_name_runs_nothing_more(login):
    farm = login.farm  # noqa: F811
    farm.plan["quest_task"] = [HOME]
    login.reads = [OK, UNREAD]
    farm.run()
    assert farm.runs == ["quest_task"] and farm.status() == "BLOCKED"
    assert farm.runner._startup_orchestrator.restart_game.call_count == 1      # one restart, then blocked


def test_reopened_game_is_restarted_once_when_the_name_is_unread(login):
    farm = login.farm  # noqa: F811
    farm.plan["quest_task"] = [HOME]
    login.reads = [OK] + [UNREAD] * 4 + [OK]
    assert farm.run() is True and farm.status() != "BLOCKED"
    assert farm.runs == ["quest_task", "quest_task", "read_email_task"]


def test_second_reading_of_a_name_with_accents():
    pytest.importorskip("winrt.windows.media.ocr")
    from roi_adapter import set_viewport_insets
    info = cv2.imread(os.path.join(os.path.dirname(__file__), "fixtures", "account_creation", "info.png"))
    set_viewport_insets(info.shape[0], 39, 0)
    from screen_text import read_text
    name = read_text(info, (.30, .115, .80, .17), 3).line_texts()[0][0]
    assert em.city_name_shown(info, name, ["Khác"])
    assert not em.city_name_shown(info, name + "x", [])
    assert not em.city_name_shown(info, name, [name])       # a sibling that reads the same proves nothing
