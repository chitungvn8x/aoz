"""Closing the app while phones wait for their schedule must not lock them."""

import pytest

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.runtime.engine import ExecutionEngine
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService

STATES = ("WAITING", "RUNNING", "STOPPING", "STOP_FAILED", "BLOCKED", "READY")


@pytest.fixture
def reopened(tmp_path):
    """Engine of a new session on the storage the previous one left behind."""
    path = str(tmp_path / "s.enc")
    before = ProfileService(EncryptedLocalStorage(path, machine_id="t"))
    for state in STATES:
        p = before.create_profile(name=state, device_type="PHONE", device_id=state)
        before.add_farm_account(p.id, "a", f"{state}@aoz.local", "x")
        p.status = state
        before.update_profile(p)
    storage = EncryptedLocalStorage(path, machine_id="t")
    engine = ExecutionEngine(ProfileService(storage), ScriptService(storage, TaskRegistry()))
    engine.revalidate_blocked_profile = lambda pid: (False, "still blocked")
    engine.started = []
    engine.start_profile = lambda pid, force_run=False: engine.started.append(pid)
    return engine


def states(engine):
    return {p.name: p.status for p in engine.profile_service.list_profiles()}


def test_leftover_run_states_are_cleared(reopened):
    reopened.reset_stale_run_states()
    assert states(reopened) == {"WAITING": "IDLE", "RUNNING": "IDLE", "STOPPING": "IDLE",
                                "STOP_FAILED": "IDLE", "BLOCKED": "BLOCKED", "READY": "READY"}
    assert reopened.started == []  # nothing starts by itself


def test_live_worker_keeps_its_state(reopened):
    reopened.is_profile_running = lambda pid: True
    assert reopened.reset_stale_run_states() == []


def test_run_all_starts_phones_with_a_leftover_state(reopened):
    reopened.start_all_ready()
    names = {reopened.profile_service.get_profile(pid).name for pid in reopened.started}
    assert names == set(STATES) - {"BLOCKED"}


def test_run_all_leaves_live_workers_alone(reopened):
    reopened.is_profile_running = lambda pid: True
    reopened.start_all_ready()
    assert reopened.started == []
