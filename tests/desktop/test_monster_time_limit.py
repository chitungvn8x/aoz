"""Time limit of the Monster task (user 2027-01-02): a young city with one vehicle took 25 minutes to use up its mobility."""
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from monster_task import MonsterConfig, MonsterGameState, MonsterResult, MonsterTask


class _Dev:
    def capture_game_area(self):
        return np.zeros((822, 400, 3), dtype=np.uint8)

    def click(self, x, y):
        pass

    def send_key(self, key):
        pass


def play(max_minutes, trip=180.0, fights=10, wait_home=False, side_jobs=None):
    """One vehicle that is away for *trip* seconds each time; mobility for *fights* fights."""
    clock, home_at = [1000.0], [0.0]
    task = MonsterTask(_Dev(), MonsterConfig(configured_level=8, fleet_count=1, max_dispatches=0,
                                             max_minutes=max_minutes, wait_home_at_end=wait_home))
    task._ensure_world_map = MagicMock(return_value=(True, MonsterGameState.WORLD_MAP_READY))
    task._detect_state = MagicMock(return_value=(MonsterGameState.WORLD_MAP_READY, 0.0))
    task._seconds_until_fleet_home = lambda *a: max(0.0, home_at[0] - clock[0])
    tracker = task.fleet_tracker = MagicMock()
    tracker.count_active_fleets.side_effect = lambda *a, **k: int(clock[0] < home_at[0])

    def wait(*a, **k):
        clock[0] = max(clock[0], home_at[0])
        return True, 0
    tracker.wait_for_fleet_return.side_effect = wait
    sent = []

    def dispatch():
        if len(sent) >= fights:
            return MonsterResult.OUT_OF_MOBILITY
        clock[0] += 30.0
        home_at[0] = clock[0] + trip
        sent.append(clock[0])
        return MonsterResult.SUCCESS
    task.run_dispatch = dispatch
    if side_jobs:
        def jobs(seconds):
            clock[0] += side_jobs
            return True
        task.run_while_waiting = jobs
    with patch("monster_task.time.sleep", lambda s: clock.__setitem__(0, clock[0] + s)), \
            patch("monster_task.time.monotonic", lambda: clock[0]):
        result = task.run_loop(max_dispatches=None)
    return result, clock[0] - 1000.0, tracker


def test_no_limit_fights_until_the_mobility_is_used_up():
    result, seconds, _ = play(0)
    assert (result.terminal_reason, result.total_dispatches) == (MonsterResult.OUT_OF_MOBILITY, 10)
    assert seconds > 30 * 60


def test_stops_at_the_limit_and_does_not_wait_for_a_fleet_that_comes_home_too_late():
    result, seconds, tracker = play(15)
    assert result.terminal_reason == MonsterResult.TIME_LIMIT
    assert 3 <= result.total_dispatches < 10
    assert 11 * 60 < seconds <= 15 * 60
    tracker.wait_for_all_fleets_return.assert_not_called()       # gathering waits for it


def test_the_first_fleet_always_goes_out():
    result, _, _ = play(1, trip=600.0)
    assert (result.terminal_reason, result.total_dispatches) == (MonsterResult.TIME_LIMIT, 1)


def test_waits_for_the_last_fleet_when_nothing_follows():
    _, _, tracker = play(15, wait_home=True)
    tracker.wait_for_all_fleets_return.assert_called_once()


def test_other_tasks_done_while_waiting_do_not_count():
    result, seconds, _ = play(15, side_jobs=400.0)
    assert (result.terminal_reason, result.total_dispatches) == (MonsterResult.OUT_OF_MOBILITY, 10)
    assert seconds > 60 * 60


@pytest.mark.parametrize("config, limit", [({"max_minutes": 15}, 15), ({"max_minutes": "20"}, 20), ({}, 0), ({"max_minutes": None}, 0)])
def test_adapter_passes_the_limit_on_and_reports_success(config, limit):
    from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
    from monster_task import MonsterLoopResult
    seen = {}

    def loop(self, max_dispatches=None):
        seen["minutes"] = self.config.max_minutes
        return MonsterLoopResult(total_dispatches=4, terminal_reason=MonsterResult.TIME_LIMIT, start_active_fleets=0)
    off = {"enable_event_boss": False, "enable_iron_fist": False, "enable_elite_monster": False, "max_dispatches": 0}
    with patch.object(MonsterTask, "run_loop", loop), \
            patch.object(UnifiedTaskAdapter, "_fleets_of_city", lambda self, n: n):
        result = UnifiedTaskAdapter("monster_task", _Dev()).execute({**off, **config})
    assert seen["minutes"] == limit
    assert result.success and result.result_type == "TIME_LIMIT" and "thể lực còn lại" in result.summary


def test_early_template_has_the_limit_and_older_storages_get_it_once(tmp_path):
    from aoz_desktop.core.storage import EncryptedLocalStorage
    from aoz_desktop.services.default_scripts import (EARLY_MONSTER_MINUTES, EARLY_SCRIPT_ID, STEADY_SCRIPT_ID,
                                                      MIGRATED_SETTING_KEY, seed_default_scripts)
    from aoz_desktop.services.script_service import ScriptService
    scripts = ScriptService(EncryptedLocalStorage(str(tmp_path / "s.enc"), machine_id="m"))
    seed_default_scripts(scripts)

    def monster(script_id):
        script = scripts.storage.get_script(script_id)
        return script, next(t for t in script.tasks if t.task_key == "monster_task")
    assert monster(EARLY_SCRIPT_ID)[1].config["max_minutes"] == EARLY_MONSTER_MINUTES == 15
    assert not monster(STEADY_SCRIPT_ID)[1].config.get("max_minutes")

    script, step = monster(EARLY_SCRIPT_ID)                      # as the farm has it now
    step.config = {k: v for k, v in step.config.items() if k != "max_minutes"}
    scripts.storage.save_script(script)
    scripts.storage.save_raw_setting(MIGRATED_SETTING_KEY, ["new_account_without_revival_plan"])
    seed_default_scripts(scripts)
    script, step = monster(EARLY_SCRIPT_ID)
    assert step.config["max_minutes"] == 15 and step.config["cond_max_runs"] == 2

    step.config = {**step.config, "max_minutes": 0}              # the user wants no limit
    scripts.storage.save_script(script)
    seed_default_scripts(scripts)
    assert monster(EARLY_SCRIPT_ID)[1].config["max_minutes"] == 0
