"""A system broadcast over the march list must read as "unknown", never as 0 fleets."""

import os
import sys
from unittest.mock import MagicMock

import cv2
import numpy as np
import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path.insert(0, ROOT)

import fleet_tracker as ft

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def _note_map(broadcast):
    """Real Note10+ map with 2 marches; the real broadcast pasted where the game draws it."""
    frame = np.zeros((822, 400, 3), np.uint8)
    frame[:260] = cv2.imread(os.path.join(FIX, "march_list_note10.png"))
    if broadcast:
        frame[104:168, 60:346] = cv2.imread(os.path.join(FIX, "broadcast_note10.png"))[4:68, 60:346]
    return frame


def test_covered_list_is_unknown_not_zero():
    tracker = ft.FleetTracker()
    assert tracker.count_active_fleets(_note_map(False)) == 2
    assert tracker.detect_visible_bars(_note_map(True)) == 0  # what sent the third fleet
    assert tracker.count_active_fleets(_note_map(True)) is None


def test_broadcast_above_the_list_on_s10_does_not_matter(monkeypatch):
    frame = np.zeros((844, 400, 3), np.uint8)
    frame[:300] = cv2.imread(os.path.join(FIX, "broadcast_s10.png"))
    monkeypatch.setattr(ft, "_strip_top_inset", lambda sc: sc[39:])
    assert ft.FleetTracker().count_active_fleets(frame) == 1


def _tracker(counts):
    tracker = ft.FleetTracker.__new__(ft.FleetTracker)
    tracker.count_active_fleets = MagicMock(side_effect=counts)
    return tracker


def test_waiting_for_a_return_ignores_covered_looks():
    dev = MagicMock(spec=["capture_game_area"])
    dev.capture_game_area.return_value = np.zeros((822, 400, 3), np.uint8)
    out = _tracker([2, None, None, None, 2, 1, None, 1, 1]).wait_for_fleet_return(
        dev, 2, timeout=60, sleep_fn=lambda s: None)
    assert out == (True, 1)
    assert _tracker([None, 1, None, 0, None, 0, 0]).wait_for_all_fleets_return(
        dev, timeout=60, sleep_fn=lambda s: None) == (True, 0)


def test_count_waits_until_the_broadcast_is_gone(monkeypatch):
    sleeps = []
    monkeypatch.setattr(ft.time, "sleep", sleeps.append)
    frames = iter(["b", "c"])
    assert ft.count_when_visible(_tracker([None, None, 2]), lambda: next(frames), first="a") == (2, "c")
    assert sleeps == [2.0, 2.0]
    assert ft.count_when_visible(_tracker([None]), lambda: "b", first="a", timeout=0)[0] is None
    assert ft.count_when_visible(_tracker([]), lambda: "b", check=lambda f: False)[0] is None


def test_the_close_button_is_tapped_and_the_list_counted_again(monkeypatch):
    monkeypatch.setattr(ft.time, "sleep", lambda s: None)
    screen = [_note_map(True)]
    dev = MagicMock(spec=["capture_game_area", "click"])
    dev.capture_game_area.side_effect = lambda: screen[0]
    dev.click.side_effect = lambda x, y: screen.__setitem__(0, _note_map(False))
    assert ft.count_when_visible(ft.FleetTracker(), dev.capture_game_area, adapter=dev)[0] == 2
    dev.click.assert_called_once()
    x, y = dev.click.call_args.args
    assert abs(x - 330) <= 3 and abs(y - 150) <= 3
    assert not ft.close_broadcast(dev, _note_map(False))  # no banner: never tap the map

    # Same while waiting for a fleet: closed once, then nothing has "returned".
    screen[0] = _note_map(True)
    looks = []
    assert ft.FleetTracker().wait_for_fleet_return(
        dev, 2, timeout=60, sleep_fn=looks.append, cancel_check=lambda: len(looks) >= 4) == (False, 2)
    assert dev.click.call_count == 2 and looks[:2] == [5.0, 1.0]


def test_monster_loop_closes_it_before_sending(monkeypatch):
    import monster_task as mt
    screen, sent = [_note_map(True)], []
    dev = MagicMock(spec=["capture_game_area", "click"])
    dev.capture_game_area.side_effect = lambda: screen[0]
    dev.click.side_effect = lambda x, y: screen.__setitem__(0, _note_map(False))
    task = mt.MonsterTask(dev, mt.MonsterConfig(configured_level=8, fleet_count=3))
    task._ensure_world_map = MagicMock(return_value=(True, mt.MonsterGameState.WORLD_MAP_READY))
    task._detect_state = MagicMock(return_value=(mt.MonsterGameState.WORLD_MAP_READY, 1.0))
    task.run_dispatch = lambda: sent.append(task.current_remaining_fleets) or mt.MonsterResult.SUCCESS
    monkeypatch.setattr(mt.time, "sleep", lambda s: None)
    result = task.run_loop(max_dispatches=1)
    assert result.start_active_fleets == 2 and sent == [1]
    dev.click.assert_called_once()


def test_monster_loop_sends_nothing_while_covered(monkeypatch):
    import monster_task as mt
    task = mt.MonsterTask(MagicMock(), mt.MonsterConfig(configured_level=8, fleet_count=2))
    task._ensure_world_map = MagicMock(return_value=(True, mt.MonsterGameState.WORLD_MAP_READY))
    task._detect_state = MagicMock(return_value=(mt.MonsterGameState.WORLD_MAP_READY, 1.0))
    task._recent_screenshot = MagicMock(return_value=None)
    task._observe_total_marches = MagicMock(return_value=0)
    looks, sent = iter([0, 1, None, None, None, 2, 1]), []
    seen = []
    task.fleet_tracker = MagicMock()
    task.fleet_tracker.count_active_fleets.side_effect = lambda sc: seen.append(next(looks)) or seen[-1]
    task.fleet_tracker.wait_for_fleet_return.return_value = (True, 1)
    task.run_dispatch = lambda: sent.append(seen[-1]) or mt.MonsterResult.SUCCESS
    monkeypatch.setattr(mt.time, "sleep", lambda s: None)
    assert task.run_loop(max_dispatches=3).total_dispatches == 3
    assert sent == [0, 1, 1]
