"""Phone 2, 2026-12-31: the game opens on "Máy chủ đang bảo trì" with a countdown. The bot leaves the game, waits
for the end and opens it again, as often as the notice comes back, and never blocks the phone for it."""
import os
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

pytest.importorskip("winrt.windows.media.ocr")

import maintenance  # noqa: E402
from aoz_desktop.bridge.aoz_bridge import build_dashboard_data  # noqa: E402
from aoz_desktop.runtime import profile_startup_orchestrator as boot  # noqa: E402
from tests.desktop.test_game_closed_and_switch_retry import farm, orchestration_environment  # noqa: E402,F401
from tests.desktop.test_startup_frozen_game_restart import _profile  # noqa: E402

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


def frame(name):
    img = cv2.imread(os.path.join(FIXTURES, name))
    assert img is not None, name
    return img


NOTICE = "maintenance/notice_1943.png"


# -- reading the notice ----------------------------------------------------------------------------
@pytest.mark.parametrize("name,left", [
    (NOTICE, 19 * 60 + 43), ("maintenance/notice_1748.png", 17 * 60 + 48), ("maintenance/notice_1716.png", 17 * 60 + 16)])
@pytest.mark.parametrize("size", [(400, 822), (400, 844), (540, 1110)])
def test_countdown_and_button_are_read(name, left, size):
    notice = maintenance.read_maintenance(cv2.resize(frame(name), size, interpolation=cv2.INTER_AREA))
    assert notice.left_s == left
    x, y = notice.exit_button
    assert abs(x / size[0] - .5) < .02 and abs(y / size[1] - .615) < .01


def test_a_covered_digit_is_not_guessed():
    img = frame(NOTICE)
    img[345:385, 185:195] = 30
    notice = maintenance.read_maintenance(img)
    assert notice is not None and notice.left_s is None


@pytest.mark.parametrize("name", [
    "city_expansion/rescue.jpg", "officers/city_note10.jpg", "troop_check/city_s10.png", "event_banner_center.jpg"])
def test_other_screens_are_not_maintenance(name):
    assert maintenance.read_maintenance(frame(name)) is None


@pytest.mark.parametrize("picture", [None, MagicMock(), np.zeros((80, 60, 3), np.uint8)])
def test_unusable_pictures_are_not_maintenance(picture):
    assert maintenance.read_maintenance(picture) is None


# -- waiting ---------------------------------------------------------------------------------------
class Phone:
    """Shows the notice for *rounds* starts of the game, then the city."""
    serial = "SERIAL1"

    def __init__(self, clock, rounds=1, countdown=60, exits=True):
        self.clock, self.rounds, self.exits, self.countdown = clock, rounds, exits, countdown
        self.running, self.taps, self.shell, self.launched_at = True, [], [], []
        self.end = clock.now + countdown         # of the countdown on screen
        self.city = np.full((822, 400, 3), 90, np.uint8)
        self.notice = frame(NOTICE)

    def capture_screenshot(self):
        assert self.running, "nobody may look at the game while it is closed"
        return self.notice if self.rounds > 0 else self.city

    def click(self, x, y):
        self.taps.append((x, y))
        self.running = not self.exits

    def run_shell(self, cmd):
        self.shell.append(cmd)
        if "force-stop" in cmd:
            self.running = False
        return ""


@pytest.fixture
def world(monkeypatch):
    clock = SimpleNamespace(now=1_000_000.0)
    stop = threading.Event()
    monkeypatch.setattr(boot.time, "time", lambda: clock.now)
    events = []
    orch = boot.ProfileStartupOrchestrator(
        discovery_service=MagicMock(), poll_interval=1.0, stop_event=stop,
        sleep_fn=lambda s: setattr(clock, "now", clock.now + s),
        event_callback=lambda evt, data: events.append((evt, data)))
    phone = Phone(clock)

    def reopen(adapter, serial=None, timeout_s=45.0):
        phone.running, phone.rounds = True, phone.rounds - 1
        phone.launched_at.append(clock.now)
        phone.end = clock.now + (phone.countdown or 0)
        return True

    def read(img, below):                    # the countdown runs with the test's clock
        return None if phone.countdown is None else max(0, int(phone.end - clock.now))

    monkeypatch.setattr(orch, "ensure_game_running", reopen)
    monkeypatch.setattr(orch, "is_game_running", lambda *a, **k: "com.camelgames.aoz.vn" if phone.running else None)
    monkeypatch.setattr(orch, "check_game_screen_state",
                        lambda adapter, screenshot=None: "IN_GAME" if screenshot is phone.city else "UNKNOWN")
    monkeypatch.setattr(maintenance, "_read_clock", read)
    return SimpleNamespace(orch=orch, phone=phone, clock=clock, stop=stop, events=events, start=clock.now)


def test_leaves_the_game_and_opens_it_after_the_countdown(world):
    state, _ = world.orch.wait_for_game_screen_ready(world.phone)
    assert state == "IN_GAME"
    assert len(world.phone.taps) == 1 and not any("force-stop" in c for c in world.phone.shell)
    assert len(world.phone.launched_at) == 1
    waited = world.phone.launched_at[0] - world.start
    assert 60 + boot.MAINTENANCE_BUFFER_S - 1 <= waited <= 60 + boot.MAINTENANCE_BUFFER_S + 5
    kinds = [d["until"] for e, d in world.events if e == "MAINTENANCE"]
    assert kinds[0] > world.start and kinds[-1] is None


def test_a_longer_maintenance_repeats_the_same(world):
    world.phone.rounds = 4
    state, _ = world.orch.wait_for_game_screen_ready(world.phone)
    assert state == "IN_GAME" and len(world.phone.taps) == 4 and len(world.phone.launched_at) == 4


@pytest.mark.parametrize("countdown", [None, 0])
def test_without_a_usable_countdown_it_looks_again_later(world, countdown):
    world.phone.countdown = countdown
    world.phone.end = world.clock.now
    state, _ = world.orch.wait_for_game_screen_ready(world.phone)
    assert state == "IN_GAME"
    assert abs(world.phone.launched_at[0] - world.start - boot.MAINTENANCE_UNREAD_S) <= 10


def test_a_countdown_that_does_not_run_is_not_trusted(world, monkeypatch):
    readings = iter([9 * 3600, 60, 60])
    monkeypatch.setattr(maintenance, "_read_clock", lambda img, below: next(readings))
    world.orch.wait_for_game_screen_ready(world.phone)
    assert abs(world.phone.launched_at[0] - world.start - boot.MAINTENANCE_UNREAD_S) <= 10


def test_a_game_that_ignores_the_button_is_stopped(world):
    world.phone.exits = False
    state, _ = world.orch.wait_for_game_screen_ready(world.phone)
    assert state == "IN_GAME" and any("force-stop" in c for c in world.phone.shell)


def test_stop_ends_the_wait_at_once(world):
    world.phone.countdown = 5 * 3600
    world.phone.end = world.clock.now + 5 * 3600
    sleep = world.orch.sleep_fn

    def sleep_then_stop(s):
        sleep(s)
        if world.clock.now > world.start + 100:
            world.stop.set()

    world.orch.sleep_fn = sleep_then_stop
    state, _ = world.orch.wait_for_game_screen_ready(world.phone)
    assert state == "CANCELLED" and world.phone.launched_at == [] and world.clock.now < world.start + 105


def test_entry_recovery_does_not_touch_the_notice(world):
    with patch.object(boot.EntryRecovery, "ensure_entry_state") as recover, \
            patch.object(boot.EntryRecovery, "safe_return_to_target") as back:
        assert world.orch.ensure_entry_ready(world.phone) is False
    recover.assert_not_called()
    back.assert_not_called()


def test_a_notice_that_comes_late_does_not_use_up_the_restart(world):
    failed = boot.StartupResult(success=False, stage="ENTRY_RECOVERY", message="x", error_code="ERR_ENTRY_RECOVERY_FAILED")
    world.phone.rounds = 4                   # the start itself opens the game once
    answers = [failed, failed, failed, None]
    with patch.object(world.orch, "ensure_ldplayer_running", return_value=True), \
            patch.object(world.orch, "_run_screen_and_entry_stages", side_effect=answers), \
            patch.object(world.orch, "_recover_failed_startup") as restart:
        res = world.orch.orchestrate_startup(_profile(), adapter=world.phone)
    assert res.success and len(world.phone.launched_at) == 4
    restart.assert_not_called()


# -- the runner ------------------------------------------------------------------------------------
def test_failed_login_during_maintenance_starts_over_without_blocking(farm):  # noqa: F811
    waits = [True]                           # the notice is there after both failed logins
    farm.runner._startup_orchestrator.wait_out_maintenance = lambda *a: waits.pop(0) if waits else None
    farm.answers[:] = [False, False]         # the login and its immediate second try
    assert not farm.run()
    assert farm.profile.status != "BLOCKED" and farm.runner._switch_retry == {}
    queued = farm.runner.scheduler.peek_next_script(farm.runner.profile_id)
    assert queued.account_id == farm.one.id


def test_a_stuck_step_on_the_notice_may_restart_again(farm):  # noqa: F811
    runner = farm.runner
    runner._device_adapter = SimpleNamespace(game_closed=lambda: None)
    runner._reopen_game_if_closed = lambda *a, **k: True
    runner._step_restarted = True
    runner._startup_orchestrator.wait_out_maintenance = lambda *a: None
    assert not runner._restart_stuck_game(farm.profile, farm.one.id, "x")
    runner._game_problem = ""
    runner._startup_orchestrator.wait_out_maintenance = lambda *a: True
    assert runner._restart_stuck_game(farm.profile, farm.one.id, "x")


def test_the_dashboard_says_when_the_game_is_opened_again(farm):  # noqa: F811
    runner = farm.runner
    said = []
    runner.log_emitted.connect(lambda level, tag, msg: said.append(msg))
    runner._on_startup_event("MAINTENANCE", {"until": 1798700592.0, "left_s": 900})
    assert runner._maintenance_until == 1798700592.0 and "bảo trì" in said[-1]
    runner._on_startup_event("MAINTENANCE", {"until": None})
    assert runner._maintenance_until is None
