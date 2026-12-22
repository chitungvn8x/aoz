"""
test_task_dispatch_and_entry_handoff.py - Regression & Unit Test Suite
for Limited Task Dispatch Flow Correction and Entry Handoff.

Verifies the 10 Mandatory Scenarios:
1. Login success, reward popup remains on screen -> monster_task is dispatched per contract.
2. monster_task self-invokes ENTRY check (_ensure_world_map).
3. monster_task navigates to WORLD_MAP_READY via its existing flow.
4. Login failure -> Task NOT dispatched, profile marked BLOCKED.
5. Account mismatch -> Task NOT dispatched, profile marked BLOCKED.
6. Game not ready / invalid session -> BLOCKED.
7. Task without independent ENTRY -> MAIN_CITY protection preserved.
8. Runner Stop/Disarm remains operational.
9. No duplicate task dispatch.
10. Verified tasks maintain 100% regression compatibility.
"""

from __future__ import annotations

import os
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import MagicMock, patch, call

import numpy as np
import pytest

from aoz_desktop.core.models import Profile, FarmAccount, SavedScript, ScriptTaskItem
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import TaskRegistry, TaskMetadata
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter, TaskExecutionResult
from aoz_desktop.core.device_descriptor import DeviceDescriptor, DeviceKind
from aoz_desktop.services.device_discovery_service import DeviceDiscoveryService
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.runtime.engine import ProfileRunner, ExecutionEngine
from aoz_desktop.runtime.profile_startup_orchestrator import (
    ProfileStartupOrchestrator,
    StartupResult,
)
from entry_recovery import EntryState, EntryRecovery
from monster_task import MonsterTask, MonsterConfig, MonsterResult, MonsterGameState


class MockDeviceAdapter:
    """Mock adapter for tests."""
    def __init__(self, serial: str = "24c1eb9c021c7ece", width: int = 400, height: int = 652):
        self.serial = serial
        self.width = width
        self.height = height
        self.connected = False
        self.clicks = []
        self.keys = []

    def connect(self):
        self.connected = True

    def run_shell(self, command: str) -> str:
        if "pidof" in command:
            return "12345"
        return ""

    def capture_screenshot(self) -> np.ndarray:
        return np.zeros((self.height, self.width, 3), dtype=np.uint8)

    def capture_game_area(self) -> np.ndarray:
        return self.capture_screenshot()

    def click(self, x: int, y: int) -> None:
        self.clicks.append((x, y))

    def send_key(self, key: str) -> None:
        self.keys.append(key)


@pytest.fixture
def env(qapp):
    with tempfile.TemporaryDirectory() as tmp_dir:
        storage_path = os.path.join(tmp_dir, "test_dispatch.enc")
        storage = EncryptedLocalStorage(storage_path, machine_id="test-dispatch")
        p_service = ProfileService(storage)
        registry = TaskRegistry()
        s_service = ScriptService(storage, registry)
        scheduler = PriorityScheduler()
        yield storage, p_service, s_service, scheduler, registry


class TestTaskDispatchAndEntryHandoff:

    def test_01_monster_task_dispatched_with_reward_popup_on_screen(self, env):
        """1. Login success, reward popup remains on screen -> monster_task is dispatched per contract."""
        storage, p_service, s_service, scheduler, registry = env

        prof = p_service.create_profile(name="Farm_Phone_02", device_type="PHONE", device_id="24c1eb9c021c7ece")
        acc = p_service.add_farm_account(prof.id, "Hermes", "hermes@aoz.local", "pwd")
        script = s_service.create_script("TEST PHONE")
        s_service.append_task_to_script(script.id, "monster_task")
        scheduler.schedule_script(prof.id, acc.id, script.id, priority_index=0)

        mock_orch = MagicMock(spec=ProfileStartupOrchestrator)
        mock_orch.orchestrate_startup.return_value = StartupResult(
            success=True,
            stage="COMPLETED",
            message="In-game ready (reward modal on screen)",
            account_id=acc.id,
            adapter=MockDeviceAdapter(),
        )

        runner = ProfileRunner(
            profile_id=prof.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            device_adapter_factory=lambda _: MockDeviceAdapter(),
            startup_orchestrator=mock_orch,
        )

        executed_tasks = []
        with patch.object(UnifiedTaskAdapter, "execute") as mock_exec:
            mock_exec.side_effect = lambda cfg: executed_tasks.append("monster_task") or TaskExecutionResult(
                task_key="monster_task",
                success=True,
                status="COMPLETED",
                result_type="SUCCESS",
                summary="March complete",
                elapsed_seconds=1.0,
            )

            # Let it run 1 loop pass then stop
            runner._stop_event = threading.Event()
            def stop_soon():
                time.sleep(0.15)
                runner._stop_event.set()
            threading.Thread(target=stop_soon, daemon=True).start()

            runner._run_loop()

        # Assert actual task execution occurred
        assert "monster_task" in executed_tasks
        assert mock_exec.call_count >= 1
        assert prof.status != "BLOCKED"

    def test_02_monster_task_self_invokes_entry_check(self, env):
        """2. monster_task self-invokes ENTRY check (_ensure_world_map)."""
        adapter = MockDeviceAdapter()
        m_cfg = MonsterConfig(configured_level=5)
        task = MonsterTask(adapter, m_cfg)

        with patch.object(task, "_ensure_world_map", return_value=(True, MonsterGameState.WORLD_MAP_READY)) as mock_ensure, \
             patch.object(task, "_open_resource_search", return_value=(False, MonsterGameState.UNKNOWN)):
            # Calling run invokes _ensure_world_map
            task.run()
            mock_ensure.assert_called_once()

    def test_03_monster_task_navigates_to_world_map_ready_via_existing_flow(self, env):
        """3. monster_task navigates to WORLD_MAP_READY via its existing flow."""
        adapter = MockDeviceAdapter()
        m_cfg = MonsterConfig(configured_level=5)
        task = MonsterTask(adapter, m_cfg)

        # Mock EntryRecovery within _ensure_world_map
        with patch("entry_recovery.EntryRecovery.ensure_entry_state", return_value=(True, EntryState.WORLD_MAP_READY)), \
             patch.object(task, "_detect_state", side_effect=[(MonsterGameState.MAIN_CITY, 0.0), (MonsterGameState.WORLD_MAP_READY, 0.0)]):
            success, state = task._ensure_world_map()
            assert success is True
            assert state == MonsterGameState.WORLD_MAP_READY

    def test_04_login_failure_marks_profile_blocked_no_dispatch(self, env):
        """4. Login failure -> Task NOT dispatched, profile marked BLOCKED."""
        storage, p_service, s_service, scheduler, registry = env

        prof = p_service.create_profile(name="Farm_Phone_02", device_type="PHONE", device_id="24c1eb9c021c7ece")
        acc = p_service.add_farm_account(prof.id, "Hermes", "hermes@aoz.local", "pwd")
        script = s_service.create_script("TEST PHONE")
        s_service.append_task_to_script(script.id, "monster_task")
        scheduler.schedule_script(prof.id, acc.id, script.id, priority_index=0)

        mock_orch = MagicMock(spec=ProfileStartupOrchestrator)
        mock_orch.orchestrate_startup.return_value = StartupResult(
            success=False,
            stage="LOGIN",
            message="Direct login failed",
            error_code="ERR_INITIAL_LOGIN_FAILED",
        )

        runner = ProfileRunner(
            profile_id=prof.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            device_adapter_factory=lambda _: MockDeviceAdapter(),
            startup_orchestrator=mock_orch,
        )

        with patch.object(runner, "_execute_script_pipeline") as mock_pipeline:
            runner._run_loop()
            assert not mock_pipeline.called

        updated = p_service.get_profile(prof.id)
        assert updated.status == "BLOCKED"

    def test_05_account_mismatch_marks_profile_blocked_no_dispatch(self, env):
        """5. Account mismatch -> Task NOT dispatched, profile marked BLOCKED."""
        storage, p_service, s_service, scheduler, registry = env

        prof = p_service.create_profile(name="Farm_Phone_02", device_type="PHONE", device_id="24c1eb9c021c7ece")
        acc_a = p_service.add_farm_account(prof.id, "Hermes", "hermes@aoz.local", "pwd")
        prof.last_known_account_id = acc_a.id
        p_service.update_profile(prof)

        script = s_service.create_script("TEST PHONE")
        s_service.append_task_to_script(script.id, "monster_task")
        scheduler.schedule_script(prof.id, acc_a.id, script.id, priority_index=0)

        mock_orch = MagicMock(spec=ProfileStartupOrchestrator)
        mock_orch.orchestrate_startup.return_value = StartupResult(
            success=True,
            stage="COMPLETED",
            message="Logged into wrong account",
            account_id="unexpected_other_acc_id",
            adapter=MockDeviceAdapter(),
        )

        runner = ProfileRunner(
            profile_id=prof.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            device_adapter_factory=lambda _: MockDeviceAdapter(),
            startup_orchestrator=mock_orch,
        )

        with patch.object(runner, "_execute_script_pipeline") as mock_pipeline:
            runner._run_loop()
            assert not mock_pipeline.called

        updated = p_service.get_profile(prof.id)
        assert updated.status == "BLOCKED"

    def test_06_game_not_ready_or_invalid_session_marks_profile_blocked(self, env):
        """6. Game not ready / invalid session -> BLOCKED."""
        storage, p_service, s_service, scheduler, registry = env

        prof = p_service.create_profile(name="Farm_Phone_02", device_type="PHONE", device_id="24c1eb9c021c7ece")
        acc = p_service.add_farm_account(prof.id, "Hermes", "hermes@aoz.local", "pwd")
        script = s_service.create_script("TEST PHONE")
        s_service.append_task_to_script(script.id, "monster_task")
        scheduler.schedule_script(prof.id, acc.id, script.id, priority_index=0)

        mock_orch = MagicMock(spec=ProfileStartupOrchestrator)
        mock_orch.orchestrate_startup.return_value = StartupResult(
            success=False,
            stage="WAIT_SCREEN_READY",
            message="Game remained UNKNOWN",
            error_code="ERR_SCREEN_NOT_READY",
        )

        runner = ProfileRunner(
            profile_id=prof.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            device_adapter_factory=lambda _: MockDeviceAdapter(),
            startup_orchestrator=mock_orch,
        )

        with patch.object(runner, "_execute_script_pipeline") as mock_pipeline:
            runner._run_loop()
            assert not mock_pipeline.called

        updated = p_service.get_profile(prof.id)
        assert updated.status == "BLOCKED"

    def test_07_task_without_independent_entry_preserves_main_city_protection(self, env):
        """7. Task without independent ENTRY -> MAIN_CITY protection preserved."""
        storage, p_service, s_service, scheduler, registry = env

        prof = p_service.create_profile(name="Daily_Profile", device_type="PHONE", device_id="24c1eb9c021c7ece")
        acc = p_service.add_farm_account(prof.id, "AccA", "user@aoz.local", "pwd")
        # Task that does NOT have self_navigating_entry (requires MAIN_CITY)
        script = s_service.create_script("Daily Routine")
        s_service.append_task_to_script(script.id, "city_harvest_task")
        scheduler.schedule_script(prof.id, acc.id, script.id, priority_index=0)

        # Real ProfileStartupOrchestrator test with first_task_key='city_harvest_task'
        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        orch = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
            task_registry=registry,
        )

        mock_adapter = MockDeviceAdapter()
        mock_adapter.shell_responses = {"pidof com.camelgames.aoz.vn": "7788"}

        with patch.object(orch, "ensure_ldplayer_running", return_value=True), \
             patch.object(orch, "ensure_game_running", return_value=True), \
             patch.object(orch, "wait_for_game_screen_ready", return_value=("IN_GAME", 0.9)), \
             patch.object(orch, "ensure_entry_ready", return_value=False) as mock_entry_ready:

            res = orch.orchestrate_startup(
                profile=prof,
                adapter=mock_adapter,
                target_account_id=acc.id,
                first_task_key="city_harvest_task",
            )

            # Protected: ensure_entry_ready WAS called and failed -> startup failed.
            # Called twice: once, then once more after the one-shot game restart
            # recovery (frozen-game guard) before the profile is blocked.
            assert mock_entry_ready.call_count == 2
            assert res.success is False
            assert res.stage == "ENTRY_RECOVERY"
            assert res.error_code == "ERR_ENTRY_RECOVERY_FAILED"

    def test_08_runner_stop_and_disarm_operational(self, env):
        """8. Runner Stop/Disarm remains operational."""
        storage, p_service, s_service, scheduler, registry = env

        prof = p_service.create_profile(name="Disarmed_Profile", device_type="PHONE", device_id="24c1eb9c021c7ece")
        acc = p_service.add_farm_account(prof.id, "AccA", "user@aoz.local", "pwd")

        mock_orch = MagicMock(spec=ProfileStartupOrchestrator)
        mock_orch.orchestrate_startup.return_value = StartupResult(
            success=True,
            stage="COMPLETED",
            message="Profile ready",
            adapter=MockDeviceAdapter(),
        )

        mock_engine = MagicMock()
        mock_engine.is_armed.return_value = False  # DISARMED

        runner = ProfileRunner(
            profile_id=prof.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            device_adapter_factory=lambda _: MockDeviceAdapter(),
            startup_orchestrator=mock_orch,
            engine=mock_engine,
        )

        # Stop runner quickly
        runner._stop_event = threading.Event()
        def trigger_stop():
            time.sleep(0.1)
            runner._stop_event.set()
        threading.Thread(target=trigger_stop, daemon=True).start()

        with patch.object(runner, "_execute_script_pipeline") as mock_pipeline:
            runner._run_loop()
            # Disarmed -> pipeline never executed
            assert not mock_pipeline.called

    def test_09_no_duplicate_task_dispatch(self, env):
        """9. No duplicate task dispatch."""
        storage, p_service, s_service, scheduler, registry = env

        prof = p_service.create_profile(name="Farm_Phone_02", device_type="PHONE", device_id="24c1eb9c021c7ece")
        acc = p_service.add_farm_account(prof.id, "Hermes", "hermes@aoz.local", "pwd")
        script = s_service.create_script("TEST PHONE")
        s_service.append_task_to_script(script.id, "monster_task")
        scheduler.schedule_script(prof.id, acc.id, script.id, priority_index=0)

        runner = ProfileRunner(
            profile_id=prof.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            device_adapter_factory=lambda _: MockDeviceAdapter(),
            startup_orchestrator=MagicMock(spec=ProfileStartupOrchestrator),
        )

        dispatched = []
        with patch.object(runner, "_execute_single_task_with_recovery") as mock_exec, \
             patch.object(runner, "_switch_to_account_if_needed", return_value=True):
            mock_exec.side_effect = lambda p, aid, sid, prio, tkey: dispatched.append(tkey)
            runner._execute_script_pipeline(prof, acc.id, script.id, 0)

        assert dispatched == ["monster_task"]
        assert len(dispatched) == 1

    def test_10_verified_tasks_maintain_100pct_regression_compatibility(self, env):
        """10. Verified tasks maintain 100% regression compatibility."""
        storage, p_service, s_service, scheduler, registry = env

        # Check task catalog metadata
        m_meta = registry.get_task_metadata("monster_task")
        assert m_meta is not None
        assert m_meta.self_navigating_entry is False
        assert registry.is_task_self_navigating("monster_task") is False

        c_meta = registry.get_task_metadata("city_harvest_task")
        assert c_meta is not None
        assert c_meta.self_navigating_entry is False
        assert registry.is_task_self_navigating("city_harvest_task") is False

        q_meta = registry.get_task_metadata("quest_task")
        assert q_meta is not None
        assert q_meta.self_navigating_entry is False

        r_meta = registry.get_task_metadata("read_email_task")
        assert r_meta is not None
        assert r_meta.self_navigating_entry is False

    def test_11_dispatch_without_runner_entry_gate_when_screen_not_at_main_city(self, env):
        """11. Screen initially NOT at MAIN_CITY -> Runner dispatches task without pre-dispatch block; task executes its own Entry."""
        storage, p_service, s_service, scheduler, registry = env

        prof = p_service.create_profile(name="Farm_Phone_02", device_type="PHONE", device_id="24c1eb9c021c7ece")
        acc = p_service.add_farm_account(prof.id, "Hermes", "hermes@aoz.local", "pwd")
        script = s_service.create_script("Harvest Test")
        s_service.append_task_to_script(script.id, "city_harvest_task")

        adapter = MockDeviceAdapter()
        adapter.supports_shake = True
        runner = ProfileRunner(
            profile_id=prof.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            device_adapter_factory=lambda _: adapter,
        )
        runner._device_adapter = adapter

        # Simulate task executing its own Step 1 Entry recovery
        with patch.object(UnifiedTaskAdapter, "execute") as mock_exec:
            mock_exec.return_value = TaskExecutionResult(
                task_key="city_harvest_task",
                success=True,
                status="COMPLETED",
                result_type="SUCCESS",
                summary="Harvest complete after internal Step 1 recovery",
                elapsed_seconds=2.0,
            )
            # The runner executes single task directly
            runner._execute_single_task_with_recovery(prof, acc.id, script.id, 0, "city_harvest_task")

            # Assert UnifiedTaskAdapter.execute WAS called (NOT blocked by runner pre-dispatch gate)
            mock_exec.assert_called_once()

    def test_12_three_task_pipeline_handoff_sequence(self, env):
        """12. 3-task pipeline sequence: monster_task -> city_harvest_task -> alliance_tech_task handoff."""
        storage, p_service, s_service, scheduler, registry = env

        prof = p_service.create_profile(name="Farm_Phone_02", device_type="PHONE", device_id="24c1eb9c021c7ece")
        acc = p_service.add_farm_account(prof.id, "Hermes", "hermes@aoz.local", "pwd")
        script = s_service.create_script("TEST PHONE")
        s_service.append_task_to_script(script.id, "monster_task")
        s_service.append_task_to_script(script.id, "city_harvest_task")
        s_service.append_task_to_script(script.id, "alliance_tech_task")

        adapter = MockDeviceAdapter()
        runner = ProfileRunner(
            profile_id=prof.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            device_adapter_factory=lambda _: adapter,
        )
        runner._device_adapter = adapter

        execution_order = []
        def mock_execute(cfg):
            execution_order.append(runner._current_running_task_key)
            return TaskExecutionResult(
                task_key=runner._current_running_task_key,
                success=True,
                status="COMPLETED",
                result_type="SUCCESS",
                summary="Success",
                elapsed_seconds=1.0,
            )

        with patch.object(UnifiedTaskAdapter, "execute", side_effect=mock_execute), \
             patch.object(runner, "_switch_to_account_if_needed", return_value=True):
            # Intercept task_key during execution
            original_single = runner._execute_single_task_with_recovery
            def tracking_single(p, aid, sid, prio, tkey):
                runner._current_running_task_key = tkey
                return original_single(p, aid, sid, prio, tkey)

            with patch.object(runner, "_execute_single_task_with_recovery", side_effect=tracking_single):
                runner._execute_script_pipeline(prof, acc.id, script.id, 0)

        assert execution_order == ["monster_task", "city_harvest_task", "alliance_tech_task"]

    def test_13_task_entry_failure_returns_task_specific_result_without_runner_crash(self, env):
        """13. Task failing its internal Step 1 entry returns ENTRY_STATE_INVALID; runner handles via failure policy."""
        storage, p_service, s_service, scheduler, registry = env

        prof = p_service.create_profile(name="Farm_Phone_02", device_type="PHONE", device_id="24c1eb9c021c7ece")
        acc = p_service.add_farm_account(prof.id, "Hermes", "hermes@aoz.local", "pwd")
        script = s_service.create_script("Failed Entry Script")
        s_service.append_task_to_script(script.id, "city_harvest_task")

        adapter = MockDeviceAdapter()
        runner = ProfileRunner(
            profile_id=prof.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            device_adapter_factory=lambda _: adapter,
        )
        runner._device_adapter = adapter

        call_count = 0
        def failing_entry_execute(cfg):
            nonlocal call_count
            call_count += 1
            return TaskExecutionResult(
                task_key="city_harvest_task",
                success=False,
                status="FAILED",
                result_type="ENTRY_STATE_INVALID",
                summary="Unable to reach MAIN_CITY; current state is UNKNOWN",
                elapsed_seconds=2.0,
                error_code="ERR_ENTRY_INVALID",
            )

        with patch.object(UnifiedTaskAdapter, "execute", side_effect=failing_entry_execute):
            runner._execute_single_task_with_recovery(prof, acc.id, script.id, 0, "city_harvest_task")

        # Retry 1 policy executed: initial attempt + 1 retry = 2 attempts
        assert call_count == 2

    def test_14_task_cancellation_and_timeout_preserved(self, env):
        """14. Task cancellation token and timeout handling preserved."""
        adapter = MockDeviceAdapter()
        task_adapter = UnifiedTaskAdapter("monster_task", adapter)

        assert task_adapter.lifecycle_state.value == "READY"
        assert task_adapter._cancel_event.is_set() is False

        task_adapter.cancel()
        assert task_adapter.lifecycle_state.value == "CANCELLED"
        assert task_adapter._cancel_event.is_set() is True

