"""Two fleets of the farm never head for the same mine."""

from types import SimpleNamespace

import numpy as np
import pytest

import gather_task as gt
from gather_task import GameState, GatherResult, GatherTask
from monster_claims import MINE_DISPATCHED_TTL_S, MonsterClaimRegistry

A, B, C = ("659", "614"), ("667", "632"), ("698", "573")


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


@pytest.fixture
def claims(monkeypatch):
    clock = Clock()
    registry = MonsterClaimRegistry(clock=clock, dispatched_ttl_s=MINE_DISPATCHED_TTL_S, own_dispatches_block=True)
    registry.clock = clock
    monkeypatch.setattr(gt, "MINE_CLAIMS", registry)
    monkeypatch.setattr(gt.time, "sleep", lambda s: None)
    monkeypatch.setattr(gt, "read_map_coords", lambda frame, panel_open: frame)
    return registry


def make_task(mines, serial="phone_b", level=5, menu_open=True):
    """A task whose search ends on *mines* in turn; None = nothing found.

    The fake frames are the coordinates themselves.
    """
    task = GatherTask.__new__(GatherTask)
    task.adapter = SimpleNamespace(serial=serial)
    task.config = SimpleNamespace(min_level=1, max_level=level)
    task.current_level = level
    task.scan_pass = 1
    task.now = mines[0]
    task.queue = list(mines[1:])
    task.log = []

    def go(_):
        task.log.append(("go", task.current_level))
        task.now = task.queue.pop(0) if task.queue else task.now
        return True

    task._capture_screenshot = lambda: task.now
    task._detect_resource_search_base_internal = lambda s: (True, 0.1)
    task._click_go = go
    task._click_level_decrease = lambda s: task.log.append(("minus",)) or True
    task._detect_state = lambda s: GameState.RESOURCE_SEARCH_FAILED if s is None else GameState.RESOURCE_ACTION_MENU
    task._handle_resource_found = lambda: task.log.append(("gather", task.now)) or (True, GameState.GATHER_FORMATION)
    task._handle_formation = lambda: (True, GameState.WORLD_MAP_READY)
    task._handle_queue_full = lambda: (True, GatherResult.QUEUE_FULL)
    task._ensure_world_map = lambda: (True, GameState.WORLD_MAP_READY)
    return task


def test_free_mine_is_gathered_without_searching_again(claims):
    task = make_task([A])
    assert task._gather_unclaimed() == (True, None)
    assert task.log == [("gather", A)]
    assert claims.claim("phone_a", A) is False


def test_claimed_mine_is_searched_again_at_the_same_level(claims):
    claims.claim("phone_a", A)
    task = make_task([A, A, B])
    assert task._gather_unclaimed() == (True, None)
    assert task.log == [("go", 5), ("go", 5), ("gather", B)]


def test_three_repeats_then_one_level_lower(claims):
    claims.claim("phone_a", A)
    task = make_task([A, A, A, A, C])
    assert task._gather_unclaimed() == (True, None)
    assert task.log == [("go", 5)] * 3 + [("minus",), ("go", 4), ("gather", C)]


def test_lower_level_without_mines_goes_further_down(claims):
    claims.claim("phone_a", A)
    task = make_task([A, None, None, C], level=5)
    assert task._gather_unclaimed() == (True, None)
    assert task.log == [("go", 5), ("minus",), ("go", 4), ("minus",), ("go", 3), ("gather", C)]


def test_no_mine_left_ends_the_pass_without_a_dispatch(claims):
    claims.claim("phone_a", A)
    task = make_task([A] + [None] * 9, level=2)
    assert task._gather_unclaimed() == (False, None)
    assert not any(step[0] == "gather" for step in task.log)


def test_every_level_taken_gathers_anyway(claims):
    claims.claim("phone_a", A)
    task = make_task([A], level=2)
    assert task._gather_unclaimed() == (True, None)
    assert task.log[-1] == ("gather", A)


def test_unreadable_coordinates_do_not_block(claims, monkeypatch):
    monkeypatch.setattr(gt, "read_map_coords", lambda frame, panel_open: None)
    task = make_task([A])
    assert task._gather_unclaimed() == (True, None)


@pytest.mark.parametrize("state, result", [
    (GameState.QUEUE_FULL, GatherResult.QUEUE_FULL),
    (GameState.NO_TROOPS_AVAILABLE, GatherResult.NO_TROOPS_AVAILABLE),
    (GameState.UNKNOWN, GatherResult.TRANSITION_FAILED),
])
def test_mine_is_freed_when_no_fleet_left(claims, state, result):
    task = make_task([A])
    task._handle_formation = lambda: (False, state)
    assert task._gather_unclaimed() == (False, result)
    assert claims.claim("phone_a", A) is True


def test_mine_is_freed_on_stop(claims):
    task = make_task([A])

    def stop():
        raise RuntimeError("stop")

    task._handle_formation = stop
    with pytest.raises(RuntimeError):
        task._gather_unclaimed()
    assert claims.claim("phone_a", A) is True


def test_next_account_on_the_same_phone_avoids_the_mine_too(claims):
    assert make_task([A], serial="p")._gather_unclaimed() == (True, None)
    second = make_task([A, B], serial="p")
    second._gather_unclaimed()
    assert second.log[-1] == ("gather", B)


def test_claim_ends_after_ten_minutes(claims):
    make_task([A], serial="p")._gather_unclaimed()
    claims.clock.now = 599
    assert claims.claim("q", A) is False
    claims.clock.now = 601
    assert claims.claim("q", A) is True


def test_moving_camera_is_not_taken_as_the_result(claims):
    task = make_task([A])
    frames = iter([A, ("660", "620"), B, B])
    task._capture_screenshot = lambda: next(frames)
    assert task._search_again() == B
