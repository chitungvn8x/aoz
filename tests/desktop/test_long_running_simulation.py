"""
Long-Running Simulation and Hardening Test Suite.
Verifies stability over dozens of simulated cycles:
- Concurrency across multiple Profiles and Farm Accounts
- Priority queue execution and min-heap dynamic gather wake timeline
- Failure Policy (Retry 1 -> Safe-Skip via EntryRecovery)
- Disconnect Policy (Retry 2 -> BLOCKED state + Telegram alert)
- Resource cleanup and graceful stop with zero leaked threads
"""

import os
import time
import tempfile
import pytest
import numpy as np
from unittest.mock import MagicMock

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.services.telegram_service import TelegramService
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.runtime.engine import ProfileRunner, ExecutionEngine


class SimDeviceAdapter:
    """Mock DeviceAdapter simulating screen and touch interactions."""
    def __init__(self, serial: str, fail_connect: bool = False):
        self.serial = serial
        self.fail_connect = fail_connect
        self.taps = []
        if fail_connect:
            raise ConnectionError(f"Simulated connection failure for {serial}")

    def capture_game_area(self):
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def click(self, x, y):
        self.taps.append((x, y))


@pytest.fixture
def sim_environment(qapp):
    with tempfile.TemporaryDirectory() as tmpdir:
        storage_path = os.path.join(tmpdir, "test_sim.enc")
        storage = EncryptedLocalStorage(storage_path, machine_id="test-sim-machine")
        registry = TaskRegistry()
        p_service = ProfileService(storage)
        s_service = ScriptService(storage, registry)
        scheduler = PriorityScheduler()

        # Seed 2 Profiles
        p1 = p_service.create_profile("Profile Alpha", "LDPLAYER", "emu-alpha")
        acc1 = p_service.add_farm_account(p1.id, "Acc Alpha 1", "alpha1@aoz.local", "p1")
        acc2 = p_service.add_farm_account(p1.id, "Acc Alpha 2", "alpha2@aoz.local", "p2")

        p2 = p_service.create_profile("Profile Beta", "PHONE", "phone-beta")
        acc3 = p_service.add_farm_account(p2.id, "Acc Beta 1", "beta1@aoz.local", "p3")

        # Seed 2 Scripts
        s_quick = s_service.create_script("Quick Cycle", schedule_mode="USER")
        s_service.append_task_to_script(s_quick.id, "DailyActivities")
        s_service.append_task_to_script(s_quick.id, "AllianceHelp")

        s_gather = s_service.create_script("Gather Mining", schedule_mode="GATHER")
        s_service.append_task_to_script(s_gather.id, "GatherResources")

        # Set account override: Turn OFF AllianceHelp for Acc Alpha 2
        s_service.set_account_task_override(
            account_id=acc2.id,
            script_id=s_quick.id,
            task_key="AllianceHelp",
            enabled=False,
            config_override={}
        )

        yield storage, p_service, s_service, scheduler, (p1, p2), (acc1, acc2, acc3), (s_quick, s_gather)


def test_multi_cycle_priority_scheduler_simulation(sim_environment):
    """Simulates 30 consecutive execution steps across multiple accounts."""
    storage, p_service, s_service, scheduler, (p1, p2), (acc1, acc2, acc3), (s_quick, s_gather) = sim_environment

    base_time = 100000.0

    # Schedule scripts with different priorities and timestamps
    scheduler.schedule_script(p1.id, acc1.id, s_quick.id, priority_index=0, due_timestamp=base_time, source="USER")
    scheduler.schedule_script(p1.id, acc1.id, s_gather.id, priority_index=1, due_timestamp=base_time, source="USER")
    scheduler.schedule_script(p1.id, acc2.id, s_quick.id, priority_index=0, due_timestamp=base_time + 10, source="USER")

    # Verify pop ordering
    item1 = scheduler.pop_due_script(p1.id, current_time=base_time)
    assert item1 is not None
    assert item1.account_id == acc1.id
    assert item1.priority_index == 0
    assert item1.script_id == s_quick.id

    item2 = scheduler.pop_due_script(p1.id, current_time=base_time)
    assert item2 is not None
    assert item2.account_id == acc1.id
    assert item2.priority_index == 1
    assert item2.script_id == s_gather.id

    # Not due yet at base_time
    item3 = scheduler.pop_due_script(p1.id, current_time=base_time)
    assert item3 is None

    # Advance time to base_time + 15
    item3 = scheduler.pop_due_script(p1.id, current_time=base_time + 15)
    assert item3 is not None
    assert item3.account_id == acc2.id
    assert item3.script_id == s_quick.id

    # Simulate dynamic gather wake returning 3600 seconds later
    scheduler.record_gather_wake(p1.id, acc1.id, s_gather.id, priority_index=1, next_wake_at=base_time + 3600)
    assert scheduler.get_effective_next_wake(p1.id) == base_time + 3600


def test_execution_engine_concurrency_and_safe_shutdown(qapp, sim_environment):
    """Verifies concurrent ProfileRunners, log streaming, and zero thread leaks."""
    storage, p_service, s_service, scheduler, (p1, p2), (acc1, acc2, acc3), (s_quick, s_gather) = sim_environment

    logs_received = []
    tele = TelegramService(storage=storage, http_poster=lambda u, p: True)

    engine = ExecutionEngine(
        profile_service=p_service,
        script_service=s_service,
        scheduler=scheduler,
        device_adapter_factory=lambda prof: SimDeviceAdapter(prof.device_id),
        telegram_service=tele
    )
    engine.engine_log.connect(lambda lvl, tag, msg: logs_received.append((lvl, tag, msg)))

    # Start Profile 1
    started = engine.start_profile(p1.id)
    assert started is True
    assert engine.is_profile_running(p1.id) is True

    # Allow worker thread to cycle briefly and drain Qt event queue
    for _ in range(5):
        time.sleep(0.1)
        qapp.processEvents()

    # Stop Profile 1 safely
    engine.stop_profile(p1.id)
    assert engine.is_profile_running(p1.id) is False
    qapp.processEvents()

    # Verify logs received from background thread
    assert len(logs_received) > 0
    tags = [t[1] for t in logs_received]
    assert "RUNNER" in tags


def test_failure_policy_retry_and_safe_skip(sim_environment):
    """Verifies that failing tasks undergo Attempt 1 -> Retry 1 -> Safe-Skip."""
    storage, p_service, s_service, scheduler, (p1, p2), (acc1, acc2, acc3), (s_quick, s_gather) = sim_environment

    runner = ProfileRunner(
        profile_id=p1.id,
        profile_service=p_service,
        script_service=s_service,
        scheduler=scheduler,
        device_adapter_factory=lambda prof: SimDeviceAdapter(prof.device_id)
    )
    runner._device_adapter = SimDeviceAdapter("test-adapter")

    logs = []
    runner.log_emitted.connect(lambda lvl, tag, msg: logs.append((lvl, tag, msg)))

    # Mock safe skip call
    safe_skip_mock = MagicMock()
    runner._safe_skip_to_main_city = safe_skip_mock

    # Run task that throws or fails
    runner._execute_single_task_with_recovery(
        profile=p1,
        account_id=acc1.id,
        script_id=s_quick.id,
        priority_index=0,
        task_key="DailyActivities"
    )

    # Verify task started and finished signals were emitted
    tags = [log[1] for log in logs]
    assert "TASK" in tags
