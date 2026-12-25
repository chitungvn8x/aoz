"""Lich duoc luu ra file; mo lai app thi nguoi dung chon chay tiep lich cu hoac chay lich moi."""
import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from aoz_desktop.core.models import (  # noqa: E402
    FarmAccount, Profile, ProfileScriptOverride, SavedScript, ScriptTaskItem)
from aoz_desktop.core.storage import EncryptedLocalStorage  # noqa: E402
from aoz_desktop.runtime import engine as eng  # noqa: E402
from aoz_desktop.runtime.schedule_store import ScheduleStore  # noqa: E402
from aoz_desktop.runtime.scheduler import PriorityScheduler  # noqa: E402
from aoz_desktop.services.profile_service import ProfileService  # noqa: E402
from aoz_desktop.services.script_service import ScriptService  # noqa: E402

HOUR = 3600


class App:
    """Mot lan mo app: engine that, chi thay luong chay may bang danh sach."""

    def __init__(self, folder, monkeypatch, online=("p1", "p2")):
        self.storage = EncryptedLocalStorage(storage_path=str(folder / "s.enc"), machine_id="test-sched")
        self.scheduler = PriorityScheduler()
        self.file = folder / "schedule_state.json"
        self.scheduler.attach_store(ScheduleStore(self.file))
        self.engine = eng.ExecutionEngine(ProfileService(self.storage), ScriptService(self.storage), self.scheduler)
        self.started = []
        monkeypatch.setattr(self.engine, "_launch_runner", lambda pid: self.started.append(pid) or True)
        monkeypatch.setattr(self.engine, "_online_serials", lambda: set(online))

    def rows(self, **kw):
        return [(r["account"], r["overdue"]) for r in self.engine.saved_schedule(**kw)]

    def due(self):
        return {(i.account_id, i.source): i.due_timestamp for i in self.scheduler._queue}


@pytest.fixture
def open_app(tmp_path, monkeypatch):
    app = App(tmp_path, monkeypatch)
    for phone in ("p1", "p2"):
        app.storage.save_profile(Profile(id=phone, name=phone, device_type="PHONE", device_id=phone,
                                         resolution="1080x2280", dpi=420))
        for n in ("a", "b"):
            app.storage.save_account(FarmAccount(
                id=phone + n, profile_id=phone, account_name=phone + n, username=phone + n,
                encrypted_password=app.storage.encrypt_password("x")))
        app.storage.save_profile_override(ProfileScriptOverride(profile_id=phone, script_id="s", enabled=True))
    app.storage.save_script(SavedScript(id="s", name="Script", auto_schedule_enabled=True,
                                        tasks=[ScriptTaskItem(task_key="harvest_task", enabled=True)]))
    return lambda **kw: App(tmp_path, monkeypatch, **kw)


def test_schedule_survives_a_restart_and_waits_for_the_choice(open_app):
    first, now = open_app(), time.time()
    first.scheduler.record_building_wake("p1", "p1a", "s", 0, now + 2 * HOUR)
    first.scheduler.record_gather_wake("p2", "p2a", "s", 0, now + HOUR)
    second = open_app()
    assert second.rows() == [("p2a", False), ("p1a", False)] and not second.scheduler._queue and not second.started
    assert open_app().rows() == second.rows()                     # "De sau": lan mo sau van con
    assert second.engine.resume_schedule()["started"] == ["p2", "p1"] or set(second.started) == {"p1", "p2"}
    assert second.due() == {("p1a", "BUILDING_UPGRADE"): now + 2 * HOUR, ("p2a", "GATHER"): now + HOUR}
    assert second.scheduler._building_wakes[("p1", "p1a", "s")] == now + 2 * HOUR
    assert len(open_app().rows()) == 2                             # tat lai sau khi chay tiep van con lich


def test_missed_and_interrupted_work_runs_at_once(open_app, monkeypatch):
    first, now = open_app(), time.time()
    first.scheduler.schedule_script("p1", "p1b", "s", -1, now - 5, "MANUAL")
    first.scheduler.record_building_wake("p1", "p1a", "s", 0, now + HOUR)
    item = first.scheduler.pop_due_script("p1")                    # dang chay p1b thi tat app
    first.scheduler.record_building_wake("p1", "p1b", "s", item.priority_index, now + 2 * HOUR)
    monkeypatch.setattr(time, "time", lambda: now + 1.5 * HOUR)
    second = open_app()
    assert dict(second.rows()) == {"p1b": True, "p1a": True}
    second.engine.resume_schedule()
    order = [second.scheduler.pop_due_script("p1").account_id for _ in range(2)]
    assert order == ["p1b", "p1a"] and second.scheduler.pop_due_script("p1") is None
    assert second.due() == {("p1b", "BUILDING_UPGRADE"): now + 2 * HOUR}


def test_finished_work_is_not_repeated(open_app):
    first, now = open_app(), time.time()
    first.scheduler.schedule_script("p1", "p1a", "s", -1, now - 5, "MANUAL")
    first.scheduler.pop_due_script("p1")
    first.scheduler.record_building_wake("p1", "p1a", "s", 0, now + HOUR)
    first.scheduler.finish("p1")
    assert open_app().rows() == [("p1a", False)]


def test_new_schedule_drops_the_old_times_and_runs_every_account(open_app):
    first, now = open_app(), time.time()
    first.scheduler.record_building_wake("p1", "p1a", "s", 0, now + HOUR)
    second = open_app()
    second.engine.start_new_schedule()
    assert set(second.started) == {"p1", "p2"} and len(second.scheduler._queue) == 4
    assert all(due <= time.time() for due in second.due().values())
    assert all(overdue for _, overdue in open_app().rows())


def test_run_now_on_one_account_keeps_the_other_old_times(open_app, monkeypatch):
    first, now = open_app(), time.time()
    first.scheduler.record_building_wake("p1", "p1a", "s", 0, now + HOUR)
    first.scheduler.record_building_wake("p1", "p1b", "s", 0, now + 2 * HOUR)
    second = open_app()
    second.scheduler.schedule_script("p1", "p1a", "s", -1, now, "MANUAL")
    assert dict(open_app().rows()) == {"p1a": True, "p1b": False}


def test_unplugged_phone_keeps_its_schedule(open_app):
    first, now = open_app(), time.time()
    for a in ("p1a", "p2a"):
        first.scheduler.record_building_wake(a[:2], a, "s", 0, now + HOUR)
    second = open_app(online=["p1"])
    assert second.engine.resume_schedule() == {"started": ["p1"], "offline": ["p2"], "blocked": []}
    assert second.started == ["p1"] and len(open_app().rows()) == 2


def test_blocked_profile_must_pass_its_check(open_app, monkeypatch):
    first = open_app()
    first.scheduler.record_building_wake("p1", "p1a", "s", 0, time.time() + HOUR)
    second = open_app()
    profile = second.storage.get_profile("p1")
    profile.status = "BLOCKED"
    second.storage.save_profile(profile)
    monkeypatch.setattr(second.engine, "revalidate_blocked_profile", lambda pid: (False, "x"))
    assert second.engine.resume_schedule()["blocked"] == ["p1"] and not second.started and second.rows()


def test_stopped_profiles_offer_the_choice_and_running_ones_do_not(open_app, monkeypatch):
    app = open_app()
    for a in ("p1a", "p2a"):
        app.scheduler.record_building_wake(a[:2], a, "s", 0, time.time() + HOUR)
    monkeypatch.setattr(app.engine, "is_profile_running", lambda pid: pid == "p1")
    assert app.rows() == [("p2a", False)] and app.rows(device_type="LDPLAYER") == []
    app.engine.start_new_schedule("PHONE")
    assert app.started == ["p2"] and app.scheduler.has_queued_item("p1", "p1a", "s")


def test_entries_that_no_longer_exist_are_hidden(open_app):
    first = open_app()
    for a in ("p1a", "p1b"):
        first.scheduler.record_building_wake("p1", a, "s", 0, time.time() + HOUR)
    first.storage.delete_account("p1a")
    assert open_app().rows() == [("p1b", False)]


@pytest.mark.parametrize("content", ["", "[]", "{}", '{"entries": [{"profile_id": "p1"}, 5, null]}'])
def test_a_bad_file_means_no_old_schedule(open_app, tmp_path, content):
    (tmp_path / "schedule_state.json").write_text(content)
    app = open_app()
    assert app.rows() == []
    app.scheduler.record_building_wake("p1", "p1a", "s", 0, time.time() + HOUR)
    assert len(json.loads(app.file.read_text(encoding="utf-8"))["entries"]) == 1


def test_a_wake_recorded_during_run_now_is_one_normal_item():
    s, now = PriorityScheduler(), time.time()
    s.schedule_script("p", "a", "s", -1, now, "MANUAL")
    item = s.pop_due_script("p")
    s.record_building_wake("p", "a", "s", item.priority_index, now + HOUR)
    s.requeue_after_completion("p", "a", "s", 0, schedule_mode="GATHER", source="MANUAL")
    assert [(i.priority_index, i.due_timestamp) for i in s._queue] == [(0, now + HOUR)]
    s.schedule_script("p", "a", "s", -1, now, "MANUAL")            # "Chay ngay" trong luc cho van chay
    assert s.pop_due_script("p") is not None and len(s._queue) == 1


@pytest.mark.parametrize("priority", [-1, 0])
def test_a_refused_account_waits_instead_of_looping(open_app, monkeypatch, priority):
    app, now, runs = open_app(), time.time(), []
    app.scheduler.schedule_script("p1", "p1a", "s", priority, now - 5, "MANUAL")
    runner = eng.ProfileRunner("p1", app.engine.profile_service, app.engine.script_service, app.scheduler)
    monkeypatch.setattr(runner._startup_orchestrator, "orchestrate_startup", lambda **kw: type(
        "R", (), dict(success=True, account_id="p1a", adapter=object(), message=""))())
    monkeypatch.setattr(runner, "_resource_safe_point", lambda *a, **k: None)
    polls = []
    monkeypatch.setattr(runner, "_wait_for_work", lambda timeout=1.0: polls.append(1) or runner._stop_event.set())

    def pipeline(profile, account, script, prio):
        runs.append(account)
        runner._defer_cycle(account, script, prio, now + HOUR)
        if len(runs) > 3:
            runner._stop_event.set()

    monkeypatch.setattr(runner, "_execute_script_pipeline", pipeline)
    runner._run_loop()
    assert runs == ["p1a"] and app.due() == {("p1a", "BUILDING_UPGRADE"): now + HOUR}


def test_accounts_without_a_schedule_run_only_when_picked(open_app):
    """2026-12-25: tai khoan moi them bi lich cu bo qua ma khong bao gi."""
    first, now = open_app(), time.time()
    first.scheduler.record_building_wake("p1", "p1a", "s", 0, now + HOUR)
    old = first.storage.get_account("p2a")
    old.creation_state = "CREATED"
    first.storage.save_account(old)
    second = open_app()
    rows = {r["account"]: r["never_ran"] for r in second.engine.unscheduled_accounts()}
    assert rows == {"p1b": True, "p2a": False, "p2b": True} and second.rows() == [("p1a", False)]
    assert second.engine.unscheduled_accounts("LDPLAYER") == []
    assert second.engine.resume_schedule(extra_accounts={"p1b", "p2b", "gone"})["started"] == ["p1", "p2"]
    assert set(second.due()) == {("p1a", "BUILDING_UPGRADE"), ("p1b", "MANUAL"), ("p2b", "MANUAL")}
    assert second.due()[("p1a", "BUILDING_UPGRADE")] == now + HOUR            # gio cu giu nguyen
    assert second.scheduler.pop_due_script("p1").account_id == "p1b"
    assert [r["account"] for r in open_app().engine.unscheduled_accounts()] == ["p2a"]


def test_a_new_account_on_an_unplugged_phone_is_offered_again(open_app):
    first = open_app()
    first.scheduler.record_building_wake("p1", "p1a", "s", 0, time.time() + HOUR)
    second = open_app(online=["p1"])
    second.engine.resume_schedule(extra_accounts={"p2a"})
    assert second.started == ["p1"] and "p2a" in [r["account"] for r in second.engine.unscheduled_accounts()]


def test_bridge_lists_and_passes_the_picked_accounts(open_app):
    from aoz_desktop.bridge.aoz_bridge import ExecutionBridge
    app = open_app()
    bridge = ExecutionBridge(engine=app.engine)
    assert json.loads(bridge.getSavedSchedule("")) == []                     # khong co lich cu: chay tat ca nhu thuong
    app.scheduler.record_building_wake("p1", "p1a", "s", 0, time.time() + HOUR)
    rows = json.loads(bridge.getSavedSchedule(""))
    assert [r["account"] for r in rows if r.get("unscheduled")] == ["p1b", "p2a", "p2b"]
    assert json.loads(bridge.resumeSchedule("", '["p2b"]'))["started"] == ["p1", "p2"]
