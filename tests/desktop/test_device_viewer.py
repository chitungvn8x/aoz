"""Live screen popup: one device at a time, view-only until unlocked, never on the UI thread."""
import json
import logging
import subprocess
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

from aoz_desktop.bridge import device_viewer
from aoz_desktop.bridge.device_viewer import DeviceViewer, to_pixels


def picture(value=90, width=1080, height=2280):
    return np.full((height, width, 3), value, np.uint8)


class FakeAdapter:
    def __init__(self, profile):
        self.profile, self.commands, self.shots = profile, [], 0
        self.now = self.most = 0
        self.error = None
        self.hold = None

    def set_stop_event(self, event):
        self.stop = event

    def _ensure_connected(self):
        return 5037

    def capture_raw(self):
        self.now += 1
        self.most = max(self.most, self.now)
        self.shots += 1
        self.thread = threading.current_thread()
        try:
            if self.hold:
                self.hold.wait(5)
            time.sleep(0.01)
            if self.error:
                raise self.error
            return picture()
        finally:
            self.now -= 1

    def _run_adb_cmd(self, command, retry_on_disconnect=True):
        assert retry_on_disconnect is False
        self.commands.append(command)
        return SimpleNamespace(returncode=0)


class Farm:
    def __init__(self):
        self.profiles = {p: SimpleNamespace(id=p, name="May " + p, device_id="serial-" + p) for p in "ab"}
        self.adapters = {p: FakeAdapter(self.profiles[p]) for p in "ab"}
        self.runners, self.frames, self.states = {}, [], []
        self.viewer = DeviceViewer(self.profiles.get, lambda p: self.adapters[p.id], self.runners.get,
                                   self.frames.append, self.states.append)

    def bot(self, profile_id, busy=True):
        self.runners[profile_id] = SimpleNamespace(
            isRunning=lambda: True, _is_executing_script=busy, _is_starting_up=False,
            _device_adapter=SimpleNamespace(_last_raw_screenshot=picture(10)))
        return self.runners[profile_id]


def until(check, seconds=4.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture
def farm(monkeypatch):
    monkeypatch.setattr(device_viewer, "MIN_GAP_S", 0.02)
    monkeypatch.setattr(device_viewer, "RETRY_S", (0.05,))
    f = Farm()
    yield f
    f.viewer.shutdown()


def live(farm, profile_id="a"):
    session = farm.viewer.open(profile_id)["session"]
    assert until(lambda: any(s["session"] == session and s["state"] == "live" for s in farm.states))
    return session


def test_pictures_keep_coming_off_the_calling_thread_one_at_a_time(farm):
    session = live(farm)
    assert until(lambda: len(farm.frames) >= 3)
    frame = farm.frames[-1]
    assert frame["session"] == session and (frame["width"], frame["height"]) == (1080, 2280)
    assert frame["image"].startswith("data:image/jpeg;base64,") and frame["source"] == "direct"
    assert abs(time.time() * 1000 - frame["shot_at"]) < 3000
    assert farm.adapters["a"].most == 1
    assert farm.adapters["a"].thread is not threading.current_thread()


def test_locked_viewer_sends_nothing(farm):
    session = live(farm)
    for answer in (farm.viewer.tap(session, .5, .5), farm.viewer.drag(session, .5, .5, .5, .9, 300),
                   farm.viewer.back(session)):
        assert answer["success"] is False
    time.sleep(0.1)
    assert farm.adapters["a"].commands == []


def test_unlocked_taps_drags_and_back_use_real_pixels(farm):
    session = live(farm)
    assert farm.viewer.set_control(session, True)["unlocked"]
    assert farm.viewer.tap(session, .5, .25)["success"]
    assert farm.viewer.tap(session, .5, .25, 700)["success"]
    assert farm.viewer.drag(session, 0, 1, 1, 0, 400)["success"]
    assert farm.viewer.back(session)["success"]
    sent = farm.adapters["a"].commands
    assert until(lambda: len(sent) == 4)
    assert sent[0] == ["shell", "input", "tap", "540", "570"]
    assert sent[1] == ["shell", "input", "swipe", "540", "570", "540", "570", "700"]
    assert sent[2] == ["shell", "input", "swipe", "0", "2279", "1079", "0", "400"]
    assert sent[3] == ["shell", "input", "keyevent", "4"]


def test_locking_again_drops_waiting_taps(farm):
    session = live(farm)
    farm.viewer.set_control(session, True)
    gate, adapter = threading.Event(), farm.adapters["a"]
    real = adapter._run_adb_cmd
    adapter._run_adb_cmd = lambda *a, **k: (gate.wait(3), real(*a, **k))[1]
    farm.viewer.tap(session, .1, .1)
    time.sleep(0.05)                              # the first one is on its way
    farm.viewer.tap(session, .2, .2)
    assert farm.viewer.set_control(session, False) == {"success": True, "unlocked": False}
    gate.set()
    time.sleep(0.5)
    assert len(adapter.commands) == 1


def test_taps_that_waited_too_long_are_dropped(farm, monkeypatch):
    session = live(farm)
    farm.viewer.set_control(session, True)
    monkeypatch.setattr(device_viewer, "TAP_MAX_AGE_S", -1)
    farm.viewer.tap(session, .1, .1)
    assert until(lambda: any(s.get("notice") for s in farm.states))
    assert farm.adapters["a"].commands == []


def test_opening_another_device_stops_and_locks_the_first(farm):
    first = live(farm, "a")
    farm.viewer.set_control(first, True)
    second = live(farm, "b")
    shots = farm.adapters["a"].shots
    time.sleep(0.2)
    assert farm.adapters["a"].shots <= shots + 1
    assert farm.viewer.tap(first, .5, .5)["success"] is False
    assert farm.viewer.tap(second, .5, .5)["success"] is False       # the new one starts locked
    assert farm.adapters["a"].commands == farm.adapters["b"].commands == []


def test_reopening_during_a_slow_capture_never_doubles_it(farm):
    adapter = farm.adapters["a"]
    adapter.hold = threading.Event()
    farm.viewer.open("a")
    assert until(lambda: adapter.shots == 1)
    farm.viewer.open("a")
    time.sleep(0.4)
    assert adapter.shots == 1
    adapter.hold.set()
    assert until(lambda: len(farm.frames) >= 1)
    assert adapter.most == 1 and {f["session"] for f in farm.frames} == {2}


def test_close_and_shutdown_end_the_threads(farm):
    session = live(farm)
    farm.viewer.set_control(session, True)
    threads = list(farm.viewer._session.threads)
    assert len(threads) == 2
    farm.viewer.shutdown()
    assert not any(t.is_alive() for t in threads)
    count = len(farm.frames)
    time.sleep(0.1)
    assert len(farm.frames) == count


@pytest.mark.parametrize("error, words", [
    (ConnectionError("serial-a missing"), "Mất kết nối"),
    (subprocess.TimeoutExpired("adb -s serial-a", 12), "quá chậm"),
])
def test_disconnect_shows_a_clear_error_refuses_taps_and_recovers(farm, error, words, caplog):
    caplog.set_level(logging.DEBUG)
    session = live(farm)
    farm.viewer.set_control(session, True)
    farm.adapters["a"].error = error
    assert until(lambda: farm.states[-1]["state"] == "error")
    assert words in farm.states[-1]["message"] and "serial" not in farm.states[-1]["message"]
    assert farm.viewer.tap(session, .5, .5)["success"] is False
    farm.adapters["a"].error = None
    assert until(lambda: farm.states[-1]["state"] == "live")
    assert "serial-a" not in caplog.text


def test_running_bot_lends_its_frames_and_the_phone_is_left_alone(farm):
    runner = farm.bot("a")
    farm.viewer.open("a")
    assert until(lambda: len(farm.frames) == 1)
    assert farm.frames[0]["source"] == "bot" and farm.frames[0]["shot_at"] is None   # age not known
    runner._device_adapter._last_raw_screenshot = picture(20)
    assert until(lambda: len(farm.frames) == 2)
    assert farm.frames[1]["shot_at"]
    time.sleep(0.4)
    assert farm.adapters["a"].shots == 0


def test_silent_bot_is_checked_with_our_own_capture(farm, monkeypatch):
    monkeypatch.setattr(device_viewer, "BOT_SILENT_S", 0.1)
    farm.bot("a")
    farm.viewer.open("a")
    assert until(lambda: farm.adapters["a"].shots == 1)
    time.sleep(0.5)
    assert farm.adapters["a"].shots == 1          # then BUSY_GAP_S of rest


def test_unlock_asks_first_when_the_bot_runs(farm):
    farm.bot("a")
    session = live(farm)
    answer = farm.viewer.set_control(session, True)
    assert answer["needs_confirm"] and not answer["unlocked"]
    assert farm.viewer.tap(session, .5, .5)["success"] is False
    assert farm.viewer.set_control(session, True, True)["unlocked"]
    assert farm.viewer.tap(session, .5, .5)["success"]


def test_bot_starting_after_unlock_locks_again(farm):
    session = live(farm)
    farm.viewer.set_control(session, True)
    farm.bot("a", busy=False)
    assert until(lambda: any(s.get("relocked") for s in farm.states))
    assert farm.viewer.tap(session, .5, .5)["success"] is False


def test_points_outside_the_picture_are_refused(farm):
    assert to_pixels(1, 1, (1080, 2280)) == (1079, 2279)
    for bad in ((-0.01, .5), (.5, 1.01), (float("nan"), .5), (None, .5), ("x", .5)):
        assert to_pixels(*bad, (1080, 2280)) is None
    session = live(farm)
    farm.viewer.set_control(session, True)
    assert farm.viewer.tap(session, 1.2, .5)["success"] is False


def test_bridge_slots_answer_with_json(monkeypatch):
    from aoz_desktop.bridge import aoz_bridge
    profile = SimpleNamespace(id="a", name="May a", device_id="serial-a")
    adapter = FakeAdapter(profile)
    monkeypatch.setattr(aoz_bridge.DeviceAdapterFactory, "create_for_profile", staticmethod(lambda p: adapter))
    bridge = aoz_bridge.DeviceBridge(SimpleNamespace(get_profile={"a": profile}.get))
    try:
        assert json.loads(bridge.openViewer("nobody"))["success"] is False
        session = json.loads(bridge.openViewer("a"))["session"]
        assert until(lambda: adapter.shots >= 1)
        assert json.loads(bridge.viewerTap(session, .5, .5, 0))["success"] is False
        assert json.loads(bridge.viewerBack(session))["success"] is False
        assert json.loads(bridge.viewerSwipe(session, .1, .1, .2, .2, 200))["success"] is False
        assert adapter.commands == []
        bridge.closeViewer(0)
        assert bridge.viewer._session is None
    finally:
        bridge.viewer.shutdown()
