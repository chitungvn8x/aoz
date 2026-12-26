"""Ruins and black market inside the daily quest task: checkboxes, order in the script, errors, stop."""
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

pytest.importorskip("winrt.windows.media.ocr")

import black_market as bm
import daily_job as dj
import ruins_exploration as rx
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from aoz_desktop.core.task_registry import get_default_config, get_task_ui_schema
from quest_task import QuestResult


class Jobs:
    """Stands in for the three classes and notes who ran, in order."""

    def __init__(self, ruins_error=None):
        self.ran, self.ruins_kw, self.market_kw = [], None, None

        def ruins(_adapter, ledger=None, **kw):
            self.ruins_kw = kw

            def run():
                self.ran.append("ruins")
                if ruins_error:
                    raise ruins_error
                if ledger:
                    ledger.mark_done()
                return rx.RuinsResult(True, 5, "5 lượt")
            return SimpleNamespace(run=run)

        def market(_adapter, ledger=None, **kw):
            self.market_kw = kw

            def run():
                self.ran.append("market")
                if ledger:
                    ledger.mark_visit(None)
                return bm.MarketResult(True, 1, 0, 0, None, "bán 1")
            return SimpleNamespace(run=run)

        def quest(*_a):
            def run():
                self.ran.append("claim")
                return QuestResult.GROWTH_COMPLETE, None
            return SimpleNamespace(run=run)

        self.patches = (patch("ruins_exploration.RuinsExploration", ruins), patch("black_market.BlackMarket", market),
                        patch("quest_task.QuestTask", quest))

    def __enter__(self):
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *_):
        for p in self.patches:
            p.stop()


BOTH = {"enable_ruins_exploration": True, "enable_black_market": True, "market_speedup": True}


def run(cfg, jobs, check_cancelled=lambda: None):
    with jobs:
        return UnifiedTaskAdapter("quest_task", SimpleNamespace(check_cancelled=check_cancelled)).execute(cfg)


def test_off_by_default():
    jobs = Jobs()
    assert run(get_default_config("quest_task"), jobs).success and jobs.ran == ["claim"]
    schema = get_task_ui_schema("quest_task")
    assert not schema["enable_ruins_exploration"]["default"] and not schema["enable_black_market"]["default"]
    assert schema["ruins_max_power_ratio"]["default"] == 1.5


def test_ruins_then_market_then_rewards():
    jobs = Jobs()
    res = run({**BOTH, "ruins_max_power_ratio": 2, "market_commander_xp": False,
               "market_speedup_build": False}, jobs)
    assert res.success and jobs.ran == ["ruins", "market", "claim"]
    assert jobs.ruins_kw["max_power_ratio"] == 2.0 and jobs.market_kw["items"] == ("speedup", "speedup_heal")
    assert "5 lượt" in res.summary and "bán 1" in res.summary


@pytest.mark.parametrize("value", ["abc", None, 0, 99])
def test_bad_ratio_falls_back(value):
    jobs = Jobs()
    run({**BOTH, "ruins_max_power_ratio": value}, jobs)
    assert jobs.ruins_kw["max_power_ratio"] == 1.5


def test_error_in_ruins_does_not_stop_the_rest():
    jobs = Jobs(RuntimeError("boom"))
    res = run(BOTH, jobs)
    assert res.success and jobs.ran == ["ruins", "market", "claim"] and "boom" in res.summary


def test_user_stop_is_not_swallowed():
    def cancelled():
        raise InterruptedError("stop")
    jobs = Jobs()
    assert not run(BOTH, jobs, cancelled).success and jobs.ran == ["ruins"]


@pytest.fixture
def farm(tmp_path):
    """A real runner whose script is Monster, Quest, Gather."""
    from aoz_desktop.core.storage import EncryptedLocalStorage
    from aoz_desktop.runtime.engine import ProfileRunner
    from aoz_desktop.runtime.scheduler import PriorityScheduler
    from aoz_desktop.services.profile_service import ProfileService
    from aoz_desktop.services.script_service import ScriptService
    storage = EncryptedLocalStorage(str(tmp_path / "s.enc"))
    scripts = ScriptService(storage)
    script = scripts.create_script("Ngay")
    for key in ("monster_task", "quest_task", "gather_task"):
        scripts.append_task_to_script(script.id, key)
    script = scripts.get_script(script.id)
    script.tasks[1].config = dict(BOTH)
    storage.save_script(script)
    device = MagicMock()
    device.check_cancelled.return_value = None
    runner = ProfileRunner(profile_id="p1", profile_service=ProfileService(storage), script_service=scripts,
                           scheduler=PriorityScheduler(), device_adapter_factory=lambda _: device)
    runner._device_adapter = device
    runner._resource_safe_point = lambda *a, **k: None
    runner._total_steps = 3
    return SimpleNamespace(runner=runner, script=script, storage=storage, scripts=scripts,
                           profile=SimpleNamespace(id="p1", name="P1", status="READY"))


def cycle(farm, jobs, account="acc1"):
    """What the script loop does: the daily jobs first, later the quest step in its own place."""
    from entry_recovery import EntryState
    with jobs, patch("entry_recovery.EntryRecovery") as recovery:
        recovery.return_value.detect_state.return_value = (EntryState.MAIN_CITY, .99)
        recovery.return_value.is_modal_container_confirmed.return_value = (False, "")
        recovery.return_value.safe_return_to_target.return_value = (True, EntryState.MAIN_CITY, "ok")
        farm.runner._daily_jobs_phase = None
        farm.runner._run_daily_jobs_first(farm.profile, account, farm.script.id, 0, farm.script.tasks)
        jobs.ran.append("monster")
        assert farm.runner._execute_single_task_with_recovery(farm.profile, account, farm.script.id, 0, "quest_task")


def test_jobs_run_before_monsters_and_only_once_a_day(farm):
    jobs = Jobs()
    cycle(farm, jobs)
    assert jobs.ran == ["ruins", "market", "monster", "claim"]
    cycle(farm, jobs)
    assert jobs.ran[4:] == ["monster", "claim"]           # nothing due any more
    cycle(farm, jobs, "acc2")
    assert jobs.ran[6:] == ["ruins", "market", "monster", "claim"]


def test_failed_ruins_wait_for_the_next_cycle(farm):
    jobs = Jobs(RuntimeError("boom"))
    cycle(farm, jobs)
    assert jobs.ran == ["ruins", "market", "monster", "claim"]      # not again once the monsters are out
    cycle(farm, jobs)
    assert jobs.ran[4:] == ["ruins", "monster", "claim"]


def test_disabled_quest_step_runs_no_jobs(farm):
    state = {"enabled": False}
    with patch.object(farm.runner.script_service, "resolve_effective_task_state", return_value=state), \
            patch.object(farm.runner, "_execute_single_task_with_recovery") as execute:
        farm.runner._run_daily_jobs_first(farm.profile, "acc1", farm.script.id, 0, farm.script.tasks)
    execute.assert_not_called()


# -- shared base ---------------------------------------------------------
def test_read_int():
    assert dj.read_int("V 38850") == 38850 and dj.read_int("1,058,410") == 1058410
    assert dj.read_int("5/90") is None and dj.read_int("abc") is None
