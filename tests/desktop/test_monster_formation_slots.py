"""
Monster formation presets per dispatch (user rule, 2026-12-19).

The 2nd fleet used to re-select slot 1 and so left without the Queen titan
(already marching with fleet 1) -> too weak to kill the monster.

plan = fleets sendable at the first dispatch (fleet_count - marches on map;
gather marches carry no titan):
- 1 fleet : 100%.
- 2 fleets: #1 50% + save slot 1; #2 100% (no preset); then repeat.
- >=3     : #1 100/N% + save slot 1; #2 100/(N-1)% + save slot 2; #3+ slot 1.
"""

from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from monster_task import MonsterConfig, MonsterGameState, MonsterResult, MonsterTask


@pytest.mark.parametrize("plan,expected", [
    (1, [("full",), ("full",), ("full",)]),
    (2, [("save", 1, 50), ("full",), ("select", 1), ("full",)]),
    (3, [("save", 1, 33), ("save", 2, 50), ("select", 1), ("select", 1)]),
    (4, [("save", 1, 25), ("save", 2, 33), ("select", 1), ("select", 1), ("select", 1)]),
])
def test_formation_plan(plan, expected):
    got = [MonsterTask.formation_plan(k, plan) for k in range(1, len(expected) + 1)]
    assert got == expected


class _Dev:
    def capture_game_area(self):
        return np.zeros((822, 400, 3), dtype=np.uint8)

    def click(self, x, y):
        pass

    def send_key(self, key):
        pass


def _loop_plan(fleet_count, counts, n_dispatch):
    cfg = MonsterConfig(configured_level=8, fleet_count=fleet_count, max_dispatches=n_dispatch)
    task = MonsterTask(_Dev(), cfg)
    task._ensure_world_map = MagicMock(return_value=(True, MonsterGameState.WORLD_MAP_READY))
    task._detect_state = MagicMock(return_value=(MonsterGameState.WORLD_MAP_READY, 0.0))
    tracker = MagicMock()
    tracker.count_active_fleets.side_effect = counts
    task.fleet_tracker = tracker
    seen = []

    def _dispatch():
        seen.append(MonsterTask.formation_plan(task.current_dispatch_number, task._dispatch_plan_size))
        return MonsterResult.SUCCESS

    task.run_dispatch = MagicMock(side_effect=_dispatch)
    with patch("monster_task.time.sleep"):
        task.run_loop()
    return task, seen


def test_gather_march_on_map_reduces_plan_to_two_fleets_50_50():
    # fleet_count=3 with 1 gather march out -> only 2 sendable: 50% slot 1, then 100%.
    task, seen = _loop_plan(3, [1, 1, 1, 1, 2, 2], 2)
    assert task._dispatch_plan_size == 2
    assert seen == [("save", 1, 50), ("full",)]


def test_three_free_fleets_save_two_slots_then_reuse_slot_1():
    task, seen = _loop_plan(3, [0, 0, 0, 0, 1, 1, 2, 2], 3)
    assert task._dispatch_plan_size == 3
    assert seen == [("save", 1, 33), ("save", 2, 50), ("select", 1)]
