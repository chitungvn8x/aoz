"""An account registered elsewhere and never played: login lands in the opening battles (Note10+, 2026-12-25)."""
import os
from types import SimpleNamespace
from unittest.mock import MagicMock

import cv2
import pytest

pytest.importorskip("winrt.windows.media.ocr")

import account_creation_task as ac  # noqa: E402
import switch_account_task  # noqa: E402
from aoz_desktop.runtime.profile_startup_orchestrator import ProfileStartupOrchestrator  # noqa: E402
from tests.desktop.test_game_closed_and_switch_retry import farm, orchestration_environment  # noqa: E402,F401

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def frame(name):
    folder, file = name.split("/")
    path = os.path.join(FIX, folder, file)
    img = cv2.imread(path)
    assert img is not None, name
    return img


# -- what counts as the opening ---------------------------------------------------
@pytest.mark.parametrize("name", ["map1", "boss", "won", "lost", "officer", "battle", "repair", "plaza", "wake", "waking"])
def test_opening_screens(name):
    assert ac.is_opening(frame(f"account_creation/{name}.png"))


@pytest.mark.parametrize("name", [
    "account_creation/city.png", "account_creation/info.png", "account_creation/page.png",
    "account_creation/login.png", "account_creation/register.png",
    "city_expansion/city.jpg", "city_expansion/after_world.jpg", "city_expansion/menu.jpg", "city_expansion/offer.jpg",
    "city_expansion/dev_event.jpg", "city_expansion/reward.jpg", "city_expansion/reward_group.jpg"])
def test_screens_of_a_played_account(name):
    assert not ac.is_opening(frame(name))


def test_a_dialog_counts_only_when_the_caller_says_so():
    img = frame("account_creation/dialog.png")
    assert (ac.is_opening(img), ac.is_opening(img, dialog_counts=True)) == (False, True)


@pytest.mark.parametrize("answers,tries,expected", [
    ([1, 1], 2, True), ([1, 0], 2, False), ([0], 2, False), ([0, 1, 1], 4, True), ([1, 0, 1, 0], 4, False)])
def test_two_pictures_in_a_row_are_needed(monkeypatch, answers, tries, expected):
    left = list(answers)
    monkeypatch.setattr(ac, "is_opening", lambda *_a: bool(left.pop(0)))
    phone = SimpleNamespace(capture=lambda: frame("account_creation/map1.png"))
    assert ac.opening_on_screen(phone, tries=tries, wait=lambda s: None) is expected


# -- the runner ---------------------------------------------------------------------
@pytest.fixture
def opening(farm, monkeypatch):  # noqa: F811
    """opening.shown: what the phone shows at each check; opening.result: what playing the opening returns."""
    seen = SimpleNamespace(shown=[], played=[], result=True, states=[])
    monkeypatch.setattr(ac, "opening_on_screen", lambda *a, **k: seen.shown.pop(0) if seen.shown else False)

    def play(_profile, acc, state, *_rest):
        seen.played.append((acc.id, state))
        return seen.result

    farm.runner._create_account = play
    # The other account of the phone has a city: an opening on screen can only be the one of farm.one.
    storage = farm.runner.profile_service.storage
    other = storage.get_account(farm.two.id)
    other.resource_snapshot = {"food": 1}
    storage.save_account(other)
    monkeypatch.setattr(farm.runner.profile_service, "advance_account_creation",
                        lambda account_id, state: seen.states.append(state), raising=False)
    return seen


def ran_before(farm, value):  # noqa: F811
    storage = farm.runner.profile_service.storage
    account = storage.get_account(farm.one.id)
    account.resource_snapshot = {"food": 1} if value else None
    storage.save_account(account)


def test_new_account_plays_the_opening_and_then_its_script(farm, opening):  # noqa: F811
    ran_before(farm, False)
    farm.answers[:] = [False, True]
    opening.shown[:] = [False, True]                 # not before the login, but after it
    assert farm.run() is True
    assert opening.played == [(farm.one.id, "OPENING")] and opening.states == ["OPENING"]
    assert farm.logins == [farm.one.id, farm.one.id] and farm.runs == ["quest_task", "read_email_task"]


def test_opening_already_on_screen_is_played_before_any_login(farm, opening):  # noqa: F811
    ran_before(farm, False)
    opening.shown[:] = [True]
    assert farm.run() is True
    assert len(opening.played) == 1 and farm.logins == [farm.one.id]


def test_paused_opening_stops_the_script_without_a_second_login(farm, opening):  # noqa: F811
    ran_before(farm, False)
    farm.answers[:] = [False]
    opening.shown[:], opening.result = [False, True], False
    farm.run()
    assert farm.logins == [farm.one.id] and farm.runs == [] and len(opening.played) == 1


def test_account_that_ran_before_is_checked_only_after_a_failed_login(farm, opening):  # noqa: F811
    ran_before(farm, True)
    opening.shown[:] = [True]
    assert farm.run() is True
    assert opening.played == [] and opening.shown == [True]


def test_account_with_a_city_gets_a_restart_before_the_opening_is_believed(farm, opening):  # noqa: F811
    """Phone 03, 2026-12-26: 'Apple' had played for weeks, its login step stopped on a screen with a battle ring."""
    ran_before(farm, True)
    farm.answers[:] = [False, True]
    opening.shown[:] = [True, True]
    assert farm.run() is True
    assert opening.played == [] and farm.runner._startup_orchestrator.restart_game.call_count == 1


def test_account_with_a_city_still_in_the_opening_after_the_restart(farm, opening):  # noqa: F811
    ran_before(farm, True)
    farm.answers[:] = [False, False, True]
    opening.shown[:] = [True]
    assert farm.run() is True
    assert len(opening.played) == 1


def test_ordinary_failed_login_is_retried_as_before(farm, opening):  # noqa: F811
    ran_before(farm, True)
    farm.answers[:] = [False, True]
    assert farm.run() is True
    assert opening.played == [] and farm.logins == [farm.one.id, farm.one.id]


# -- login step and app start ---------------------------------------------------------
def test_login_step_leaves_the_opening_alone(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(switch_account_task.time, "time", lambda: clock[0])
    monkeypatch.setattr(ac, "opening_on_screen", lambda *a, **k: True)
    task = switch_account_task.SwitchAccountTask.__new__(switch_account_task.SwitchAccountTask)
    task.adapter, task.entry_recovery, task.config = MagicMock(), None, MagicMock(poll_interval_s=1.0)
    task._cancel_requested = task._stop_requested = False
    task._sleep = lambda s=0: clock.__setitem__(0, clock[0] + max(s, 1))
    task._capture_screen = lambda *a, **k: None
    assert task._verify_logged_in_state(timeout_s=120) is False
    assert clock[0] < 20 and not task.adapter.click.called


@pytest.mark.parametrize("state", ["UNKNOWN", "IN_GAME_OBSTRUCTED", "LOGIN_SCREEN"])
@pytest.mark.parametrize("shown", [True, False])
def test_app_start_accepts_the_opening(monkeypatch, state, shown):
    monkeypatch.setattr(ac, "opening_on_screen", lambda *a, **k: shown)
    boot = ProfileStartupOrchestrator.__new__(ProfileStartupOrchestrator)
    boot.sleep_fn, boot.storage, boot.profile_service = (lambda s: None), None, None
    boot._emit = lambda *a, **k: None
    boot._is_cancelled = lambda: False
    boot.wait_for_game_screen_ready = lambda *a, **k: (state, None)
    boot.ensure_initial_login_if_needed = lambda *a, **k: False
    boot.ensure_entry_ready = lambda *a, **k: False
    boot.check_game_screen_state = lambda *a, **k: 'UNKNOWN'
    boot._timed_stage = lambda _name, fn, *a, **k: fn(*a, **k)
    failure = boot._run_screen_and_entry_stages(
        SimpleNamespace(id="p", name="P"), MagicMock(), "a", 1, True, None, 1, 1)
    assert (failure is None) is shown
