"""
Two phones must not drive to the same monster, and the monster task must not
stop with mobility left just because march_timeout is shorter than a round trip.
"""

import os
import threading
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

import monster_task as mt
from monster_claims import (
    DISPATCHED_TTL_S, PENDING_TTL_S, MonsterClaimRegistry, read_map_coords, same_monster,
)
from monster_task import MonsterConfig, MonsterGameState, MonsterResult, MonsterTask

FOUND = (MonsterGameState.MONSTER_SEARCH_FOUND, 0.05)
NOT_FOUND = (MonsterGameState.MONSTER_SEARCH_BASE, 0.05)
A, B, C = ("693", "585"), ("661", "588"), ("712", "615")


class _Clock:
    now = 0.0

    def __call__(self):
        return self.now


class _Dev:
    serial = "me"

    def capture_game_area(self):
        return np.zeros((822, 400, 3), dtype=np.uint8)

    def click(self, x, y):
        pass

    def send_key(self, key):
        pass


# ---------------------------------------------------------------- registry

def test_other_phone_is_refused_until_release():
    reg = MonsterClaimRegistry()
    assert reg.claim("p1", A)
    assert not reg.claim("p2", A)
    reg.release("p1")
    assert reg.claim("p2", A)


def test_dispatched_claim_survives_release_and_expires():
    clock = _Clock()
    reg = MonsterClaimRegistry(clock)
    assert reg.claim("p1", A)
    reg.confirm("p1")
    reg.release("p1")
    clock.now = DISPATCHED_TTL_S - 1
    assert not reg.claim("p2", A)
    clock.now = DISPATCHED_TTL_S + 1
    assert reg.claim("p2", A)


def test_abandoned_claim_expires():
    clock = _Clock()
    reg = MonsterClaimRegistry(clock)
    reg.claim("p1", A)
    clock.now = PENDING_TTL_S + 1
    assert reg.claim("p2", A)


def test_new_pending_claim_replaces_the_old_one_but_not_a_dispatched_one():
    reg = MonsterClaimRegistry()
    reg.claim("p1", A)
    reg.claim("p1", B)
    assert reg.claim("p2", A)
    reg.confirm("p1")
    reg.claim("p1", C)
    assert not reg.claim("p2", B)


def test_same_phone_is_not_blocked_by_its_own_fleet():
    reg = MonsterClaimRegistry()
    reg.claim("p1", A)
    reg.confirm("p1")
    assert reg.claim("p1", A)


def test_only_one_of_many_threads_gets_the_monster():
    reg, wins = MonsterClaimRegistry(), []
    barrier = threading.Barrier(8)

    def go(i):
        barrier.wait()
        if reg.claim(f"p{i}", A):
            wins.append(i)

    threads = [threading.Thread(target=go, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(wins) == 1


@pytest.mark.parametrize("other,same", [
    (("693", "585"), True),
    (("693", "586"), True),    # one digit misread
    (("693", "5850"), True),   # background read as an extra digit
    (("698", "586"), False),
    (("661", "588"), False),
])
def test_same_monster(other, same):
    assert same_monster(A, other) is same


# ------------------------------------------------------------- coordinates

@pytest.mark.parametrize("panel,y,x_spans", [
    (True, 822 - 208, [(136, 163), (230, 257)]),
    (False, 822 - 126, [(157, 184), (210, 237)]),
])
def test_coordinates_are_read_from_the_bar_of_the_current_layout(panel, y, x_spans):
    frame = np.zeros((822, 400, 3), np.uint8)
    for x0, x1 in x_spans:
        frame[y + 5:y + 17, x0 + 4:x1 - 4] = 255
    seen = []
    reader = MagicMock()
    reader.readtext.side_effect = lambda img, **k: seen.append(img) or ["693"]
    assert read_map_coords(frame, panel, reader) == ("693", "693")
    assert all(img.max() == 255 for img in seen) and len(seen) == 2


@pytest.mark.parametrize("texts", [["", "585"], ["6", "585"], ["693585", "1"]])
def test_unreadable_coordinates_give_none(texts):
    reader = MagicMock()
    reader.readtext.side_effect = [[t] for t in texts]
    assert read_map_coords(np.zeros((822, 400, 3), np.uint8), True, reader) is None


def test_ldplayer_frames_are_skipped_without_ocr():
    reader = MagicMock()
    assert read_map_coords(np.zeros((652, 400, 3), np.uint8), True, reader) is None
    reader.readtext.assert_not_called()


# ----------------------------------------------------- search again / lower

@pytest.fixture
def registry(monkeypatch):
    reg = MonsterClaimRegistry()
    monkeypatch.setattr(mt, "MONSTER_CLAIMS", reg)
    return reg


def _search_task(monkeypatch, found, level=8):
    """found = coordinates of the first find, then of each further search (None = not found)."""
    task = MonsterTask(_Dev(), MonsterConfig(configured_level=level))
    task.search_level = task.current_level = task.found_level = level
    task._last_found_frame = found[0]
    rest = iter(found[1:])

    def scan():
        task._last_found_frame = next(rest)
        task._last_arrow_info = (200, 300, 24) if task._last_found_frame else None
        return FOUND if task._last_found_frame else NOT_FOUND

    task._scan_level = MagicMock(side_effect=scan)
    task._set_level = MagicMock(return_value=True)
    task._wait_for_clean_base = MagicMock(return_value=True)
    task._verify_exact_search_level = MagicMock(return_value=True)
    monkeypatch.setattr(mt, "read_map_coords", lambda frame, panel_open: frame)
    return task


def test_free_monster_needs_no_second_search(monkeypatch, registry):
    task = _search_task(monkeypatch, [A])
    assert task._avoid_claimed_monster()
    task._scan_level.assert_not_called()
    assert not registry.claim("other", A)


def test_claimed_monster_searches_again_once(monkeypatch, registry):
    registry.claim("other", A)
    task = _search_task(monkeypatch, [A, B])
    assert task._avoid_claimed_monster()
    assert task._scan_level.call_count == 1
    task._set_level.assert_not_called()


def test_third_search_is_still_at_the_same_level(monkeypatch, registry):
    registry.claim("other", A)
    task = _search_task(monkeypatch, [A, A, A, B])
    assert task._avoid_claimed_monster()
    assert task._scan_level.call_count == 3
    task._set_level.assert_not_called()


def test_goes_one_level_lower_after_three_searches(monkeypatch, registry):
    registry.claim("other", A)
    task = _search_task(monkeypatch, [A, A, A, A, C])
    task._session_level_set = 8
    assert task._avoid_claimed_monster()
    task._set_level.assert_called_once_with(7)
    assert task.found_level == 7
    # next dispatch must type the configured level in again
    assert task._session_level_set is None and task.configured_level == 8


def test_everything_claimed_attacks_instead_of_giving_up(monkeypatch, registry):
    registry.claim("o1", A)
    registry.claim("o2", C)
    task = _search_task(monkeypatch, [A, A, A, A] + [C] * 5)
    assert task._avoid_claimed_monster()
    assert [c.args[0] for c in task._set_level.call_args_list] == [7, 6, 5, 4, 3]


def test_keeps_going_down_while_the_lower_monster_is_taken_too(monkeypatch, registry):
    # Farm 2026-12-22 17:39:50: phone 05 attacked the level 12 monster of phone 02.
    registry.claim("o1", A)
    registry.claim("o2", C)
    task = _search_task(monkeypatch, [A, A, A, A, C, B])
    assert task._avoid_claimed_monster()
    assert task.found_level == 6
    assert not registry.claim("other", B)


def test_search_stops_going_down_at_level_one(monkeypatch, registry):
    registry.claim("o1", A)
    registry.claim("o2", C)
    task = _search_task(monkeypatch, [A, A, A, A, C, C], level=3)
    assert task._avoid_claimed_monster()
    assert [c.args[0] for c in task._set_level.call_args_list] == [2, 1]


def test_level_one_is_never_lowered(monkeypatch, registry):
    registry.claim("other", A)
    task = _search_task(monkeypatch, [A, A, A, A], level=1)
    assert task._avoid_claimed_monster()
    task._set_level.assert_not_called()


def test_unreadable_coordinates_attack_as_before(monkeypatch, registry):
    task = _search_task(monkeypatch, [None])
    assert task._avoid_claimed_monster()
    task._scan_level.assert_not_called()


@pytest.mark.parametrize("result,free", [
    (MonsterResult.TRANSITION_FAILED, True),
    (MonsterResult.OUT_OF_MOBILITY, True),
])
def test_claim_is_released_when_no_fleet_left(monkeypatch, registry, result, free):
    task = _search_task(monkeypatch, [A])
    task._handle_attack_and_march = MagicMock(return_value=result)
    assert task._attack_unclaimed(False) == result
    assert registry.claim("other", A) is free


def test_claim_is_released_when_the_task_is_stopped(monkeypatch, registry):
    from device_adapter import CancellableDeviceAdapter
    stop = threading.Event()
    task = _search_task(monkeypatch, [A])
    task.adapter = CancellableDeviceAdapter(_Dev(), stop)

    def stopped(wait_march):
        stop.set()
        raise InterruptedError

    task._handle_attack_and_march = MagicMock(side_effect=stopped)
    with pytest.raises(InterruptedError):
        task._attack_unclaimed(False)
    assert registry.claim("other", A)


def _card_task(monkeypatch, coords):
    task = _search_task(monkeypatch, [A])
    task._last_arrow_info = (200, 300, 24)
    task._detect_monster_attack_button = MagicMock(return_value=(True, 0.05, (200, 538)))
    task._ensure_world_map = MagicMock(return_value=(True, MonsterGameState.WORLD_MAP_READY))
    task._press_esc = MagicMock()
    task._detect_queue_full = MagicMock(return_value=True)
    task._handle_queue_full = MagicMock(return_value=MonsterResult.QUEUE_FULL)
    task._read_card_level = MagicMock(return_value=None)
    monkeypatch.setattr(mt, "read_map_coords", lambda frame, panel_open: coords)
    monkeypatch.setattr(mt.time, "sleep", lambda s: None)
    task.adapter.click = MagicMock()
    return task


def test_card_of_a_claimed_monster_is_closed_without_attack(monkeypatch, registry):
    registry.claim("other", A)
    task = _card_task(monkeypatch, A)
    assert task._handle_attack_and_march(False) == MonsterResult.TRANSITION_FAILED
    task._press_esc.assert_called_once()
    assert (200, 538) not in [c.args for c in task.adapter.click.call_args_list]


def test_card_of_a_free_monster_is_attacked(monkeypatch, registry):
    task = _card_task(monkeypatch, B)
    assert task._handle_attack_and_march(False) == MonsterResult.QUEUE_FULL
    assert (200, 538) in [c.args for c in task.adapter.click.call_args_list]


# -------------------------------------------------------------- fleet wait

def _row(seconds, gathering=False, text="Cong (Quay ve)"):
    return {"row": (100, 120), "text": text, "seconds": seconds, "gathering": gathering}


def _wait_task(monkeypatch, rows, state=MonsterGameState.WORLD_MAP_READY):
    task = MonsterTask(_Dev(), MonsterConfig(configured_level=8, fleet_count=2, march_timeout=120.0,
                                            max_dispatches=0))
    task._detect_state = MagicMock(return_value=(state, 0.0))
    monkeypatch.setattr(mt, "read_march_rows", lambda s, ocr_reader=None: rows)
    return task


def test_extension_follows_the_first_fleet_to_come_home(monkeypatch):
    task = _wait_task(monkeypatch, [_row(128), _row(40), _row(5, gathering=True)])
    assert task._fleet_wait_extension(MagicMock(), 120.0) == 55.0


def test_extension_stops_at_the_ceilings(monkeypatch):
    task = _wait_task(monkeypatch, [_row(128)])
    assert task._fleet_wait_extension(MagicMock(), mt.FLEET_WAIT_CEILING_S) == 0
    task = _wait_task(monkeypatch, [_row(None)])
    assert task._fleet_wait_extension(MagicMock(), 120.0) == 30.0
    assert task._fleet_wait_extension(MagicMock(), mt.FLEET_WAIT_CEILING_UNREADABLE_S) == 0


def _loop(monkeypatch, returns_after, rows):
    """Both slots busy after 2 dispatches; a fleet returns *returns_after* s later."""
    clock, sent = _Clock(), []
    task = _wait_task(monkeypatch, rows)
    task._ensure_world_map = MagicMock(return_value=(True, MonsterGameState.WORLD_MAP_READY))
    monkeypatch.setattr(mt.time, "monotonic", clock)
    monkeypatch.setattr(mt.time, "sleep", lambda s: setattr(clock, "now", clock.now + s))

    def busy(_=None):
        if len(sent) < 2:
            return len(sent)
        return 1 if clock.now >= returns_after else 2

    def wait(adapter, initial_count, timeout, **k):
        clock.now += min(timeout, max(5.0, returns_after - clock.now))
        return busy() < initial_count, busy()

    def dispatch():
        if len(sent) == 2:
            return MonsterResult.OUT_OF_MOBILITY
        sent.append(clock.now)
        return MonsterResult.SUCCESS

    task.fleet_tracker = MagicMock()
    task.fleet_tracker.count_active_fleets.side_effect = busy
    task.fleet_tracker.wait_for_fleet_return.side_effect = wait
    task.run_dispatch = MagicMock(side_effect=dispatch)
    return task.run_loop(max_dispatches=None), clock


def test_loop_outlasts_march_timeout_until_the_fleet_is_home(monkeypatch):
    res, _ = _loop(monkeypatch, returns_after=250, rows=[_row(60)])
    assert res.terminal_reason == MonsterResult.OUT_OF_MOBILITY


def test_loop_still_times_out_when_no_fleet_ever_returns(monkeypatch):
    res, clock = _loop(monkeypatch, returns_after=1e9, rows=[_row(60)])
    assert res.terminal_reason == MonsterResult.TIMEOUT
    assert clock.now < mt.FLEET_WAIT_CEILING_S + 60


# --------------------------------------------------------- template colours

@pytest.mark.parametrize("name,hue_ok", [
    ("Monster/monster_attack_button.png", lambda b, g, r: r > b + 30),   # red button
    ("Monster/wheel_icon_exact.png", lambda b, g, r: r > b),             # orange wheel
    ("Monster/speed_up_button.png", lambda b, g, r: g > b),              # olive button
])
def test_templates_are_stored_in_bgr(name, hue_ok):
    b, g, r = cv2.imread(os.path.join("patterns", name)).reshape(-1, 3).mean(0)
    assert hue_ok(b, g, r), (b, g, r)


# ------------------------------------------------- hitting the right monster

def _tap_task(monkeypatch, opened, arrow=(False, 1.0, 200, 265, 24)):
    """opened = whether the card is open on each successive screenshot."""
    task = MonsterTask(_Dev(), MonsterConfig(configured_level=20))
    states = iter(opened)
    task._capture_screenshot = MagicMock(return_value=np.zeros((844, 400, 3), np.uint8))
    task._detect_monster_attack_button = MagicMock(side_effect=lambda s: (next(states), 0.05, (200, 568)))
    task._detect_state = MagicMock(return_value=(MonsterGameState.WORLD_MAP_READY, 0.1))
    task._detect_cyan_arrow_location = MagicMock(return_value=arrow)
    task.adapter.click = MagicMock()
    monkeypatch.setattr(mt.time, "sleep", lambda s: None)
    return task, lambda: [c.args for c in task.adapter.click.call_args_list]


def test_monster_is_tapped_twice_before_the_first_look(monkeypatch):
    task, taps = _tap_task(monkeypatch, [True])
    assert task._open_monster_card(200, 320, 22)[0]
    assert taps() == [(200, 381), (200, 381)]
    assert task._capture_screenshot.call_count == 1


def test_extra_tap_follows_the_arrow_when_the_camera_moved(monkeypatch):
    task, taps = _tap_task(monkeypatch, [False, True], arrow=(True, 0.05, 226, 313, 22))
    assert task._open_monster_card(206, 303, 22)[0]
    assert taps() == [(206, 364), (206, 364), (226, 374)]


def test_extra_tap_ignores_an_arrow_far_away(monkeypatch):
    task, taps = _tap_task(monkeypatch, [False, True], arrow=(True, 0.05, 318, 471, 22))
    task._open_monster_card(200, 320, 22)
    assert taps()[2] == (200, 381)


@pytest.mark.parametrize("text,level", [("Lv.20", 20), ("Lv1", 1), ("", None), ("20", None), ("Lv.123", None)])
def test_card_level_is_read(monkeypatch, text, level):
    reader = MagicMock()
    reader.readtext.return_value = [text] if text else []
    monkeypatch.setattr("gather_scheduler.get_easyocr_reader", lambda: reader)
    assert MonsterTask._read_card_level(np.zeros((844, 400, 3), np.uint8), 200, 568) == level


@pytest.mark.parametrize("level,attacked", [(1, False), (8, True), (None, True)])
def test_card_of_another_level_is_not_attacked(monkeypatch, registry, level, attacked):
    task = _card_task(monkeypatch, B)
    task._read_card_level = MagicMock(return_value=level)
    task._handle_attack_and_march(False)
    assert ((200, 538) in [c.args for c in task.adapter.click.call_args_list]) is attacked


def test_nothing_is_attacked_when_the_new_search_failed(monkeypatch):
    task = MonsterTask(_Dev(), MonsterConfig(configured_level=8))
    ok, bad = (True, MonsterGameState.WORLD_MAP_READY), (False, MonsterGameState.UNKNOWN)
    task._ensure_world_map = MagicMock(side_effect=[ok, bad, bad])
    task._open_resource_search = MagicMock(return_value=(True, MonsterGameState.MONSTER_SEARCH_BASE))
    task._verify_monster_search_base = MagicMock(return_value=(True, 0.1))
    task._verify_exact_search_level = MagicMock(return_value=True)
    task._set_level = MagicMock(return_value=True)
    task._scan_level = MagicMock(return_value=FOUND)
    task._attack_unclaimed = MagicMock(return_value=MonsterResult.TRANSITION_FAILED)
    assert task.run(wait_march=False) == MonsterResult.TRANSITION_FAILED
    assert task._attack_unclaimed.call_count == 1


# ------------------------------------------------ less idle time between fleets

def test_same_screen_is_not_captured_twice(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(mt.time, "monotonic", clock)
    task = MonsterTask(_Dev(), MonsterConfig(configured_level=8))
    task.adapter.capture_game_area = MagicMock(side_effect=lambda: np.zeros((844, 400, 3), np.uint8))
    first = task._recent_screenshot()
    clock.now = 0.2
    assert task._recent_screenshot() is first
    clock.now = 0.4
    assert task._recent_screenshot() is not first
    monkeypatch.setattr(mt.time, "sleep", lambda s: None)
    task._press_esc()
    task._recent_screenshot()
    assert task.adapter.capture_game_area.call_count == 3


def _paced_loop(monkeypatch, counts):
    """Run 2 dispatches with the march counts seen on successive looks; return the sleeps."""
    task = _wait_task(monkeypatch, [])
    task.config.fleet_count = 4
    task._ensure_world_map = MagicMock(return_value=(True, MonsterGameState.WORLD_MAP_READY))
    task._observe_total_marches = MagicMock(return_value=0)
    task.fleet_tracker = MagicMock()
    task.fleet_tracker.count_active_fleets.side_effect = counts
    task.run_dispatch = MagicMock(return_value=MonsterResult.SUCCESS)
    sleeps = []
    monkeypatch.setattr(mt.time, "sleep", sleeps.append)
    assert task.run_loop(max_dispatches=2).total_dispatches == 2
    return sleeps


def test_next_fleet_starts_without_a_pause_when_all_marches_are_seen(monkeypatch):
    assert _paced_loop(monkeypatch, [0, 1]) == []


def test_missing_march_bar_is_looked_at_again_before_sending(monkeypatch):
    assert _paced_loop(monkeypatch, [0, 0, 1]) == [2.0]


# -------------------------------------------------------- faster screenshots

class _Res:
    returncode, stderr = 0, b""

    def __init__(self, out):
        self.stdout = out


@pytest.fixture
def phone(monkeypatch):
    from phone_farm_adapter import PhoneFarmAdapter
    monkeypatch.setattr(PhoneFarmAdapter, "_CAPTURE_COST", {})
    monkeypatch.setattr(PhoneFarmAdapter, "_CAPTURE_COUNT", {})
    dev = PhoneFarmAdapter.__new__(PhoneFarmAdapter)
    dev.serial = "x"
    rng = np.random.default_rng(0)
    dev.image = rng.integers(0, 255, (20, 10, 3), np.uint8)
    dev.raw_supported, dev.calls = True, []

    def adb(args, timeout=10, **k):
        dev.calls.append("png" if "-p" in args else "raw")
        if "-p" in args:
            return _Res(cv2.imencode(".png", dev.image)[1].tobytes())
        if not dev.raw_supported:
            return _Res(b"screencap: unknown error")
        head = np.array([10, 20, 1, 0], "<u4").tobytes()
        return _Res(head + cv2.cvtColor(dev.image, cv2.COLOR_BGR2RGBA).tobytes())

    dev._run_adb_cmd = adb
    return dev


def test_uncompressed_screenshot_has_the_same_pixels_and_is_used_when_faster(phone):
    assert all(np.array_equal(phone.capture_raw(), phone.image) for _ in range(2))
    assert phone.calls == ["png", "raw"]
    phone._CAPTURE_COST["x"] = {"png": 3.5, "raw": 1.2}
    phone.capture_raw()
    assert phone.calls[-1] == "raw"
    phone._CAPTURE_COST["x"] = {"png": 1.0, "raw": 2.0}
    phone.capture_raw()
    assert phone.calls[-1] == "png"


def test_phone_without_uncompressed_support_keeps_png(phone):
    phone.raw_supported = False
    for _ in range(150):
        assert np.array_equal(phone.capture_raw(), phone.image)
    assert phone.calls.count("raw") == 1


def test_after_a_wrong_card_the_tap_goes_lower_until_the_next_run(monkeypatch, registry):
    task = _card_task(monkeypatch, B)
    task._read_card_level = MagicMock(return_value=9)
    task._handle_attack_and_march(False)
    task.adapter.click.reset_mock()
    task._open_monster_card(200, 300, 22)
    assert task.adapter.click.call_args_list[0].args == (200, 379)


def test_returned_fleet_is_replaced_without_another_pause(monkeypatch):
    task = _wait_task(monkeypatch, [])
    task._ensure_world_map = MagicMock(return_value=(True, MonsterGameState.WORLD_MAP_READY))
    task._observe_total_marches = MagicMock(return_value=0)
    task.fleet_tracker = MagicMock()
    task.fleet_tracker.count_active_fleets.side_effect = [0, 1, 2, 1]
    task.fleet_tracker.wait_for_fleet_return.return_value = (True, 1)
    task.run_dispatch = MagicMock(return_value=MonsterResult.SUCCESS)
    sleeps = []
    monkeypatch.setattr(mt.time, "sleep", sleeps.append)
    assert task.run_loop(max_dispatches=3).total_dispatches == 3
    assert sleeps == []


def test_a_returned_fleet_is_confirmed_after_one_second():
    from fleet_tracker import FleetTracker
    tracker = FleetTracker.__new__(FleetTracker)
    tracker.count_active_fleets = MagicMock(side_effect=[2, 1, 1])
    sleeps = []
    assert tracker.wait_for_fleet_return(_Dev(), 2, timeout=60, poll_interval=5.0, sleep_fn=sleeps.append) == (True, 1)
    assert sleeps == [5.0, 5.0, 1.0]
