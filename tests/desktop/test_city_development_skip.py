"""Xay dung khu khai pha dung sau Khai pha thanh pho: bo qua khi khai pha khong mo them gi moi."""
from unittest.mock import MagicMock, patch

import pytest

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_adapter import TaskExecutionResult
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.runtime.engine import ProfileRunner
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService

EXPAND, DEVELOP = "city_expansion_task", "city_development_task"


@pytest.fixture
def env(tmp_path):
    storage = EncryptedLocalStorage(str(tmp_path / "s.enc"), machine_id="m")
    profiles, scripts = ProfileService(storage), ScriptService(storage, TaskRegistry())
    profile = profiles.create_profile(name="P", device_type="LDPLAYER", device_id="emu-1")
    account = profiles.add_farm_account(profile.id, "A", "a@x", "gia")
    return storage, profiles, scripts, profile, account


def record(env, key=EXPAND, result="OUT_OF_SPEEDUPS", ok=True, **payload):
    env[1].record_city_progress(env[4].id, key, ok, result, payload)
    return env[1].city_development_due(env[4].id)


def developed(env):
    assert record(env, DEVELOP, "COMPLETED") is False


def test_first_time_is_always_due_and_finishing_clears_it(env):
    assert env[1].city_development_due(env[4].id)
    assert record(env, DEVELOP, "TIME_LIMIT")                    # chua lam het: lan sau lam tiep
    assert record(env, DEVELOP, "INSUFFICIENT_RESOURCES")
    developed(env)


@pytest.mark.parametrize("payload,due", [
    ({}, False), ({"speedups_used": 3}, False),
    ({"upgrades": 2, "free_finishes": 1}, False),                # chi nang cong trinh phu thuoc
    ({"upgrades": 1, "hall_building": True}, False),             # Chu thanh moi bat dau nang
    ({"free_finishes": 1, "hall_upgraded": 1}, True),
    ({"battles_skipped": 1}, True), ({"battles_won": 1}, True)])
def test_only_a_finished_hall_or_new_land_makes_it_due(env, payload, due):
    developed(env)
    assert record(env, **payload) is due


def test_hall_that_finishes_between_two_runs_is_noticed(env):
    developed(env)
    assert not record(env, upgrades=1, hall_building=True)
    assert not record(env, speedups_used=1, hall_building=True)          # van dang nang
    assert not record(env, result="STUCK", ok=False)
    assert record(env, upgrades=1)                                       # doi xay da lam viec khac
    developed(env)
    assert not record(env)                                               # khong tinh lai lan nua


def test_state_survives_a_restart(env, tmp_path):
    developed(env)
    again = ProfileService(EncryptedLocalStorage(str(tmp_path / "s.enc"), machine_id="m"))
    assert not again.city_development_due(env[4].id)


def run_script(env, keys, expansion_payload):
    """Chay lan luot cac task qua engine that, chi thay phan bam man hinh."""
    from entry_recovery import EntryState
    _, profiles, scripts, profile, account = env
    script = scripts.create_script("S")
    for key in keys:
        scripts.append_task_to_script(script.id, key)
    runner = ProfileRunner(profile_id=profile.id, profile_service=profiles, script_service=scripts,
                           scheduler=PriorityScheduler(), device_adapter_factory=lambda _: MagicMock())
    runner._device_adapter = MagicMock()
    ran = []

    def adapter(task_key, **_):
        ran.append(task_key)
        res = TaskExecutionResult(task_key, True, "COMPLETED", "COMPLETED", "x",
                                  telemetry=expansion_payload if task_key == EXPAND else {})
        if task_key == EXPAND:
            res.result_type = "OUT_OF_SPEEDUPS"
        return MagicMock(execute=MagicMock(return_value=res))

    with patch("entry_recovery.EntryRecovery") as recovery, \
            patch("aoz_desktop.runtime.engine.UnifiedTaskAdapter", side_effect=adapter):
        rec = recovery.return_value
        rec.detect_state.return_value = (EntryState.MAIN_CITY, 0.01)
        rec.is_modal_container_confirmed.return_value = (False, "")
        rec.safe_return_to_target.return_value = (True, EntryState.MAIN_CITY, "OK")
        for key in keys:
            assert runner._execute_single_task_with_recovery(profile, account.id, script.id, 0, key)
    return ran, runner


def test_engine_skips_development_without_touching_the_phone(env):
    assert run_script(env, [EXPAND, DEVELOP], {})[0] == [EXPAND, DEVELOP]        # lan dau: chay
    ran, runner = run_script(env, [EXPAND, DEVELOP], {"upgrades": 1, "hall_building": True})
    assert ran == [EXPAND] and runner.task_history[-1]["status"] == "SKIPPED"
    assert run_script(env, [EXPAND, DEVELOP], {"battles_skipped": 2})[0] == [EXPAND, DEVELOP]


def test_development_alone_or_before_expansion_always_runs(env):
    developed(env)
    assert run_script(env, [DEVELOP], {})[0] == [DEVELOP]
    assert run_script(env, [DEVELOP, EXPAND], {})[0] == [DEVELOP, EXPAND]


def test_adapter_hands_the_payload_to_the_engine():
    import city_expansion_task as ce
    from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
    done = ce.CityExpansionTaskResult(True, "OUT_OF_SPEEDUPS", "x", {"battles_skipped": 2})
    with patch.object(ce.CityExpansionTask, "run", return_value=ce.CityExpansionResult.OUT_OF_SPEEDUPS), \
            patch.object(ce.CityExpansionTask, "last_result", return_value=done):
        assert UnifiedTaskAdapter(EXPAND, MagicMock()).execute({}).telemetry == {"battles_skipped": 2}


def run_cycle(env, tasks, expansion_result="OUT_OF_SPEEDUPS", failing=(), cycles=1):
    """Chay ca script qua vong lap that cua engine, chi thay phan thuc hien tung task."""
    _, profiles, scripts, profile, account = env
    script = scripts.create_script("S")
    for key, enabled in tasks:
        scripts.append_task_to_script(script.id, key)
        script.tasks[-1].enabled = enabled
    scheduler = PriorityScheduler()
    runner = ProfileRunner(profile_id=profile.id, profile_service=profiles, script_service=scripts,
                           scheduler=scheduler, device_adapter_factory=lambda _: MagicMock())
    ran, ignored = [], []

    def execute(_profile, _account, _script, _priority, key):
        ran.append(key)
        ok = key not in failing
        runner.task_history.append({"task_key": key, "status": "SUCCESS" if ok else "FAILED",
                                    "result_type": expansion_result if key == EXPAND else "COMPLETED"})
        return ok

    with patch.object(runner, "_run_account_creation_if_needed", return_value=None), \
            patch.object(runner, "_switch_to_account_if_needed", return_value=True), \
            patch.object(runner, "_execute_single_task_with_recovery", side_effect=execute), \
            patch.object(scheduler, "requeue_after_completion",
                         side_effect=lambda **kw: ignored.append(kw["ignore_building_wake"])):
        for _ in range(cycles):
            runner._execute_script_pipeline(profile, account.id, script.id, 0)
    return ran, ignored


MAIL, QUEST = "read_email_task", "quest_task"
NEW_ACCOUNT = [(EXPAND, True), (MAIL, True), (QUEST, True), (DEVELOP, True)]


def test_expansion_runs_once_more_after_the_rewards(env):
    assert run_cycle(env, NEW_ACCOUNT)[0] == [EXPAND, MAIL, QUEST, EXPAND, DEVELOP]
    assert run_cycle(env, NEW_ACCOUNT, failing={QUEST})[0] == [EXPAND, MAIL, QUEST, EXPAND, DEVELOP]


@pytest.mark.parametrize("tasks,options", [
    (NEW_ACCOUNT, {"expansion_result": "COMPLETED"}),            # khong thieu tang toc
    (NEW_ACCOUNT, {"failing": {MAIL, QUEST}}),                   # khong nhan duoc gi
    ([(MAIL, True), (QUEST, True), (EXPAND, True)], {}),         # thuong nam truoc khai pha
    ([(EXPAND, True), (DEVELOP, True)], {})])
def test_expansion_is_not_repeated_without_a_reason(env, tasks, options):
    assert run_cycle(env, tasks, **options)[0] == [k for k, _ in tasks]


def test_disabled_steps_do_not_count(env):
    assert run_cycle(env, [(EXPAND, True), (MAIL, True), (QUEST, False)])[0] == [EXPAND, MAIL, EXPAND]
    assert run_cycle(env, [(EXPAND, False), (MAIL, True)])[0] == [MAIL]


def test_construction_time_is_kept_from_the_second_cycle_only_with_expansion(env):
    assert run_cycle(env, NEW_ACCOUNT, cycles=3)[1] == [False, False, False]
    assert run_cycle(env, [(MAIL, True)], cycles=3)[1] == [False, True, True]


def test_repeating_expansion_does_not_forget_new_land(env):
    developed(env)
    assert record(env, battles_won=1)
    assert record(env)                                           # lan chay lai khong mo them gi
