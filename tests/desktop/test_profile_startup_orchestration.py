"""
test_profile_startup_orchestration.py - Comprehensive Unit & Integration Test Suite
for AOZ Profile Startup Orchestration (LDPlayer & Phone Farm).

Verifies 9 mandatory offline scenarios:
A. LDPlayer OFF -> start LDPlayer -> ADB ONLINE -> launch game -> login -> EntryRecovery -> ready.
B. LDPlayer ONLINE, game chưa chạy -> chỉ launch game.
C. LDPlayer ONLINE, game đã chạy -> không restart.
D. Game đang ở Login -> login trực tiếp (FLOW_2_DIRECT_LOGIN).
E. Startup timeout -> fail an toàn (Profile stop, không chạy script).
F. Login fail -> không chạy Script.
G. EntryRecovery fail -> không chạy Script.
H. Phone Farm non-regression -> phone không gọi ldconsole.
I. Multi-profile isolation -> 1 profile fail không ảnh hưởng profile khác.
"""

from __future__ import annotations

import logging
import os
import sys
import tempfile
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import MagicMock, patch, call

import numpy as np
import pytest

from aoz_desktop.core.models import Profile, FarmAccount
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.core.device_descriptor import DeviceDescriptor, DeviceKind, ConnectionState
from aoz_desktop.services.device_discovery_service import DeviceDiscoveryService
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.runtime.engine import ProfileRunner, ExecutionEngine
from aoz_desktop.runtime.profile_startup_orchestrator import (
    ProfileStartupOrchestrator,
    StartupResult,
    PRIORITY_GAME_PACKAGES,
    DEFAULT_WAIT_SCREEN_READY_TIMEOUT_S,
)
from entry_recovery import EntryState, EntryRecovery
from switch_account_task import SwitchAccountTaskResult, SwitchAccountResult


class MockDeviceAdapter:
    """Mock device adapter for testing startup orchestration."""

    def __init__(self, serial: str = "emulator-5554", width: int = 400, height: int = 652):
        self.serial = serial
        self.width = width
        self.height = height
        self.connected = False
        self.shell_commands: List[str] = []
        self.shell_responses: Dict[str, str] = {}
        self.clicks: List[Tuple[int, int]] = []
        self.screenshots: List[np.ndarray] = []

    def connect(self):
        self.connected = True

    def run_shell(self, command: str) -> str:
        self.shell_commands.append(command)
        for pattern, resp in self.shell_responses.items():
            if pattern in command:
                return resp
        return ""

    def capture_screenshot(self) -> np.ndarray:
        if self.screenshots:
            return self.screenshots.pop(0)
        return np.zeros((self.height, self.width, 3), dtype=np.uint8)

    def capture_game_area(self) -> np.ndarray:
        return self.capture_screenshot()

    def click(self, x: int, y: int) -> None:
        self.clicks.append((x, y))

    def input_text(self, text: str) -> None:
        pass

    def android_input_text(self, text: str) -> None:
        pass

    def android_keyevent(self, keycode: int) -> None:
        pass


@pytest.fixture
def temp_environment(qapp):
    with tempfile.TemporaryDirectory() as tmp_dir:
        storage_path = os.path.join(tmp_dir, "test_startup.enc")
        storage = EncryptedLocalStorage(storage_path, machine_id="test-mac-startup")
        p_service = ProfileService(storage)
        registry = TaskRegistry()
        s_service = ScriptService(storage, registry)
        scheduler = PriorityScheduler()

        yield storage, p_service, s_service, scheduler


# ==============================================================================
# 1. ORCHESTRATOR UNIT TESTS (Scenarios A through H)
# ==============================================================================

class TestStartupOrchestratorUnit:
    """Unit tests for individual methods of ProfileStartupOrchestrator."""

    def test_case_a_ldplayer_off_cold_start_to_ready(self, temp_environment):
        """Scenario A: LDPlayer OFF -> start LDPlayer -> ADB ONLINE -> launch game -> login -> EntryRecovery -> ready."""
        storage, p_service, s_service, scheduler = temp_environment

        prof = p_service.create_profile(name="Emu 0", device_type="LDPLAYER", device_id="0")
        acc = p_service.add_farm_account(prof.id, "Main Acc", "player1@aoz.local", "mypassword123")

        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        # Initially not running, then running
        desc_stopped = DeviceDescriptor(
            device_id="0",
            device_kind=DeviceKind.LDPLAYER,
            display_name="Emu 0",
            serial="emulator-5554",
            instance_index=0,
            instance_name="Emu 0",
            is_running=False,
            adb_state=None,
        )
        mock_discovery.discover_ldplayer_instances.return_value = [desc_stopped]
        mock_discovery._get_ldconsole.return_value = r"C:\fake\ldconsole.exe"
        # First check None (offline), subsequent checks return "device"
        mock_discovery._check_adb_state.side_effect = [None, "device"]

        mock_adapter = MockDeviceAdapter(serial="emulator-5554")
        # Game initially not running, then running after monkey
        mock_adapter.shell_responses = {
            "pm list packages": "package:com.camelgames.aoz.vn",
            "pidof com.camelgames.aoz.vn": "54321",
        }

        orchestrator = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
            poll_interval=0.01,
        )

        with patch("subprocess.run") as mock_subproc, \
             patch.object(orchestrator, "is_game_running", side_effect=[None, "com.camelgames.aoz.vn"]), \
             patch.object(orchestrator, "check_game_screen_state", side_effect=["LOGIN_SCREEN"]), \
             patch("switch_account_task.SwitchAccountTask.run") as mock_sw_run, \
             patch("entry_recovery.EntryRecovery.ensure_entry_state") as mock_entry_state:

            # Make subprocess.run return running for isrunning checks
            def fake_subprocess_run(cmd, *args, **kwargs):
                mock_res = MagicMock()
                mock_res.returncode = 0
                if "isrunning" in cmd:
                    mock_res.stdout = "running"
                else:
                    mock_res.stdout = ""
                mock_res.stderr = ""
                return mock_res

            mock_subproc.side_effect = fake_subprocess_run

            mock_sw_run.return_value = SwitchAccountTaskResult(
                success=True,
                result_type="SUCCESS",
                payload={"flow": "FLOW_2_DIRECT_LOGIN"},
                summary="Logged in successfully",
            )
            mock_entry_state.return_value = (True, EntryState.MAIN_CITY)

            res = orchestrator.orchestrate_startup(profile=prof, adapter=mock_adapter, target_account_id=acc.id)

            assert res.success is True
            assert res.stage == "COMPLETED"
            # Verify ldconsole launch was called with index 0
            assert mock_subproc.call_count >= 1
            first_cmd = mock_subproc.call_args_list[0][0][0]
            assert "launch" in first_cmd
            assert "--index" in first_cmd and "0" in first_cmd
            # Verify intrusive isrunning was NOT called
            assert not any("isrunning" in call_args[0][0] for call_args in mock_subproc.call_args_list)
            # Verify game was launched via monkey
            assert any("monkey" in cmd and "com.camelgames.aoz.vn" in cmd for cmd in mock_adapter.shell_commands)
            # Verify login was executed
            assert mock_sw_run.called
            # Verify entry recovery was executed
            assert mock_entry_state.called

    def test_case_b_ldplayer_online_game_not_running(self, temp_environment):
        """Scenario B: LDPlayer ONLINE, game chưa chạy -> chỉ launch game, không start LDPlayer."""
        storage, p_service, s_service, scheduler = temp_environment

        prof = p_service.create_profile(name="Emu 1", device_type="LDPLAYER", device_id="1")
        acc = p_service.add_farm_account(prof.id, "Acc 1", "user1@aoz.local", "pwd1")

        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        desc_running = DeviceDescriptor(
            device_id="1",
            device_kind=DeviceKind.LDPLAYER,
            display_name="Emu 1",
            serial="emulator-5556",
            instance_index=1,
            instance_name="Emu 1",
            is_running=True,
            adb_state="device",
        )
        mock_discovery.discover_ldplayer_instances.return_value = [desc_running]
        mock_discovery._check_adb_state.return_value = "device"

        mock_adapter = MockDeviceAdapter(serial="emulator-5556")
        mock_adapter.shell_responses = {
            "pm list packages": "package:com.camelgames.aoz.vn",
            "pidof com.camelgames.aoz.vn": "8877",
        }

        orchestrator = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
            poll_interval=0.01,
        )

        with patch("subprocess.run") as mock_subproc, \
             patch.object(orchestrator, "check_game_screen_state", return_value="IN_GAME"), \
             patch("switch_account_task.SwitchAccountTask.run") as mock_sw_run, \
             patch("entry_recovery.EntryRecovery.ensure_entry_state") as mock_entry_state:

            mock_entry_state.return_value = (True, EntryState.MAIN_CITY)

            # First is_game_running returns None (not running), after launch returns pkg
            with patch.object(orchestrator, "is_game_running", side_effect=[None, "com.camelgames.aoz.vn"]):
                res = orchestrator.orchestrate_startup(profile=prof, adapter=mock_adapter, target_account_id=acc.id)

            assert res.success is True
            # LDPlayer already online -> subprocess.run (ldconsole launch) NEVER called
            assert not mock_subproc.called
            # Game was launched via monkey
            assert any("monkey" in cmd for cmd in mock_adapter.shell_commands)
            # Already IN_GAME -> login skipped
            assert not mock_sw_run.called
            assert mock_entry_state.called

    def test_case_c_ldplayer_online_game_already_running_no_restart(self, temp_environment):
        """Scenario C: LDPlayer ONLINE, game đã chạy -> không restart game, không khởi động LDPlayer."""
        storage, p_service, s_service, scheduler = temp_environment

        prof = p_service.create_profile(name="Emu Active", device_type="LDPLAYER", device_id="emulator-5554")
        acc = p_service.add_farm_account(prof.id, "Acc Active", "user_active@aoz.local", "pwd_act")

        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        desc_online = DeviceDescriptor(
            device_id="emulator-5554",
            device_kind=DeviceKind.LDPLAYER,
            display_name="Emu Active",
            serial="emulator-5554",
            instance_index=0,
            instance_name="Emu Active",
            is_running=True,
            adb_state="device",
        )
        mock_discovery.discover_ldplayer_instances.return_value = [desc_online]
        mock_discovery._check_adb_state.return_value = "device"

        mock_adapter = MockDeviceAdapter(serial="emulator-5554")
        # Game process already running!
        mock_adapter.shell_responses = {
            "pidof com.camelgames.aoz.vn": "99999",
        }

        orchestrator = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
            poll_interval=0.01,
        )

        with patch("subprocess.run") as mock_subproc, \
             patch.object(orchestrator, "check_game_screen_state", return_value="IN_GAME"), \
             patch("switch_account_task.SwitchAccountTask.run") as mock_sw_run, \
             patch("entry_recovery.EntryRecovery.ensure_entry_state") as mock_entry_state:

            mock_entry_state.return_value = (True, EntryState.MAIN_CITY)

            res = orchestrator.orchestrate_startup(profile=prof, adapter=mock_adapter, target_account_id=acc.id)

            assert res.success is True
            # Zero ldconsole launches
            assert not mock_subproc.called
            # Zero game launches / monkeys (NO RESTART)
            assert not any("monkey" in cmd for cmd in mock_adapter.shell_commands)
            # Login not needed
            assert not mock_sw_run.called

    def test_case_d_game_at_login_screen_direct_login(self, temp_environment):
        """Scenario D: Game đang ở Login Screen -> dùng shared routine (FLOW_2_DIRECT_LOGIN) đăng nhập tài khoản đầu tiên."""
        storage, p_service, s_service, scheduler = temp_environment

        prof = p_service.create_profile(name="Emu Login", device_type="LDPLAYER", device_id="0")
        acc = p_service.add_farm_account(prof.id, "Target Acc", "first_account@aoz.local", "plain_password_xyz")

        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        desc_online = DeviceDescriptor(
            device_id="0",
            device_kind=DeviceKind.LDPLAYER,
            display_name="Emu Login",
            serial="emulator-5554",
            instance_index=0,
            is_running=True,
            adb_state="device",
        )
        mock_discovery.discover_ldplayer_instances.return_value = [desc_online]
        mock_discovery._check_adb_state.return_value = "device"

        mock_adapter = MockDeviceAdapter(serial="emulator-5554")
        mock_adapter.shell_responses = {
            "pidof com.camelgames.aoz.vn": "11223",
        }

        orchestrator = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
            poll_interval=0.01,
        )

        with patch.object(orchestrator, "check_game_screen_state", return_value="LOGIN_SCREEN"), \
             patch("switch_account_task.SwitchAccountTask.run") as mock_sw_run, \
             patch("entry_recovery.EntryRecovery.ensure_entry_state") as mock_entry_state:

            mock_sw_run.return_value = SwitchAccountTaskResult(
                success=True,
                result_type="SUCCESS",
                payload={"flow": "FLOW_2_DIRECT_LOGIN"},
                summary="Direct login succeeded",
            )
            mock_entry_state.return_value = (True, EntryState.MAIN_CITY)

            res = orchestrator.orchestrate_startup(profile=prof, adapter=mock_adapter, target_account_id=acc.id)

            assert res.success is True
            assert mock_sw_run.called
            # Verify profile persistent last_known_account_id was updated
            updated_prof = p_service.get_profile(prof.id)
            assert updated_prof.last_known_account_id == acc.id

    def test_case_e_startup_timeout_safe_fail(self, temp_environment):
        """Scenario E: Startup timeout (LDPlayer ko len adb) -> fail an toan voi stage='LDPLAYER'."""
        storage, p_service, s_service, scheduler = temp_environment

        prof = p_service.create_profile(name="Broken Emu", device_type="LDPLAYER", device_id="99")
        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        mock_discovery.discover_ldplayer_instances.return_value = []
        mock_discovery._get_ldconsole.return_value = r"C:\fake\ldconsole.exe"
        # ADB never comes online
        mock_discovery._check_adb_state.return_value = None

        orchestrator = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
            poll_interval=0.01,
        )

        with patch("subprocess.run"):
            res = orchestrator.orchestrate_startup(profile=prof, adapter=MockDeviceAdapter(), timeout_s=0.05)

        assert res.success is False
        assert res.stage == "LDPLAYER"
        assert res.error_code == "ERR_LDPLAYER_STARTUP_FAILED"

    def test_case_f_login_fail_returns_failure(self, temp_environment):
        """Scenario F: Login that bai -> orchestrator bao loi ro rang stage='LOGIN'."""
        storage, p_service, s_service, scheduler = temp_environment

        prof = p_service.create_profile(name="Fail Login Emu", device_type="LDPLAYER", device_id="0")
        acc = p_service.add_farm_account(prof.id, "Banned Acc", "banned@aoz.local", "wrong_pass")

        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        desc_online = DeviceDescriptor(
            device_id="0",
            device_kind=DeviceKind.LDPLAYER,
            display_name="Fail Login Emu",
            serial="emulator-5554",
            instance_index=0,
            is_running=True,
            adb_state="device",
        )
        mock_discovery.discover_ldplayer_instances.return_value = [desc_online]
        mock_discovery._check_adb_state.return_value = "device"

        mock_adapter = MockDeviceAdapter(serial="emulator-5554")
        mock_adapter.shell_responses = {"pidof com.camelgames.aoz.vn": "5566"}

        orchestrator = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
            poll_interval=0.01,
        )

        with patch.object(orchestrator, "check_game_screen_state", return_value="LOGIN_SCREEN"), \
             patch("switch_account_task.SwitchAccountTask.run") as mock_sw_run:

            mock_sw_run.return_value = SwitchAccountTaskResult(
                success=False,
                result_type="LOGIN_FAILED",
                payload={},
                summary="Invalid credentials or network timeout",
                error_code="ERR-SW-LOGIN-FAILED",
            )

            res = orchestrator.orchestrate_startup(profile=prof, adapter=mock_adapter, target_account_id=acc.id)

        assert res.success is False
        assert res.stage == "LOGIN"
        assert res.error_code == "ERR_INITIAL_LOGIN_FAILED"

    def test_case_g_entry_recovery_fail_returns_failure(self, temp_environment):
        """Scenario G: EntryRecovery that bai -> orchestrator bao loi stage='ENTRY_RECOVERY'."""
        storage, p_service, s_service, scheduler = temp_environment

        prof = p_service.create_profile(name="Recovery Fail Emu", device_type="LDPLAYER", device_id="0")
        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        desc_online = DeviceDescriptor(
            device_id="0",
            device_kind=DeviceKind.LDPLAYER,
            display_name="Recovery Fail Emu",
            serial="emulator-5554",
            instance_index=0,
            is_running=True,
            adb_state="device",
        )
        mock_discovery.discover_ldplayer_instances.return_value = [desc_online]
        mock_discovery._check_adb_state.return_value = "device"

        mock_adapter = MockDeviceAdapter(serial="emulator-5554")
        mock_adapter.shell_responses = {"pidof com.camelgames.aoz.vn": "7788"}

        orchestrator = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
            poll_interval=0.01,
        )

        with patch.object(orchestrator, "check_game_screen_state", return_value="IN_GAME"), \
             patch("entry_recovery.EntryRecovery.ensure_entry_state") as mock_entry_state:

            mock_entry_state.return_value = (False, EntryState.UNKNOWN)

            res = orchestrator.orchestrate_startup(profile=prof, adapter=mock_adapter)

        assert res.success is False
        assert res.stage == "ENTRY_RECOVERY"
        assert res.error_code == "ERR_ENTRY_RECOVERY_FAILED"

    def test_case_h_phone_farm_non_regression_zero_ldconsole_calls(self, temp_environment):
        """Scenario H: Phone Farm non-regression -> device_type == 'PHONE' tuyệt đối không gọi ldconsole."""
        storage, p_service, s_service, scheduler = temp_environment

        prof = p_service.create_profile(name="Samsung Note10+", device_type="PHONE", device_id="R58M1234567")
        acc = p_service.add_farm_account(prof.id, "Phone Farm 1", "phone1@aoz.local", "phonepwd")

        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        mock_discovery._check_adb_state.return_value = "device"

        mock_adapter = MockDeviceAdapter(serial="R58M1234567")
        mock_adapter.shell_responses = {
            "pidof com.camelgames.aoz.vn": "44332",
        }

        orchestrator = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
            poll_interval=0.01,
        )

        with patch("subprocess.run") as mock_subproc, \
             patch.object(orchestrator, "check_game_screen_state", return_value="IN_GAME"), \
             patch("entry_recovery.EntryRecovery.ensure_entry_state") as mock_entry_state:

            mock_entry_state.return_value = (True, EntryState.MAIN_CITY)

            res = orchestrator.orchestrate_startup(profile=prof, adapter=mock_adapter, target_account_id=acc.id)

            assert res.success is True
            # ZERO calls to ldconsole discovery or launch
            assert not mock_discovery.discover_ldplayer_instances.called
            assert not mock_discovery._get_ldconsole.called
            assert not mock_subproc.called


# ==============================================================================
# 2. RUNTIME RUNNER INTEGRATION & ISOLATION TESTS (Scenarios E, F, G, I in ProfileRunner)
# ==============================================================================

class TestProfileRunnerStartupIntegration:
    """Tests ProfileRunner behavior when startup succeeds or fails."""

    def test_startup_failure_marks_profile_blocked_and_skips_scripts(self, temp_environment):
        """Rule Verification: Startup fail -> ProfileRunner marks profile BLOCKED and stops immediately without running scripts."""
        storage, p_service, s_service, scheduler = temp_environment

        prof = p_service.create_profile(name="Blocked Runner Profile", device_type="LDPLAYER", device_id="0")
        acc = p_service.add_farm_account(prof.id, "Acc A", "userA@aoz.local", "pwdA")
        script = s_service.create_script("Farm Daily Routine")
        s_service.append_task_to_script(script.id, "DailyActivities")
        scheduler.schedule_script(prof.id, acc.id, script.id, priority_index=0)

        mock_orchestrator = MagicMock(spec=ProfileStartupOrchestrator)
        mock_orchestrator.orchestrate_startup.return_value = StartupResult(
            success=False,
            stage="LDPLAYER",
            message="LDPlayer failed to boot.",
            error_code="ERR_LDPLAYER_STARTUP_FAILED",
        )

        runner = ProfileRunner(
            profile_id=prof.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            device_adapter_factory=lambda _: MockDeviceAdapter(),
            startup_orchestrator=mock_orchestrator,
        )

        blocked_reasons = []
        runner.profile_blocked.connect(lambda pid, reason: blocked_reasons.append((pid, reason)))

        with patch.object(runner, "_execute_script_pipeline") as mock_pipeline:
            # Run the runner loop synchronously in test thread
            runner._run_loop()

            # Pipeline was NEVER called
            assert not mock_pipeline.called

        # Profile marked BLOCKED
        updated_prof = p_service.get_profile(prof.id)
        assert updated_prof.status == "BLOCKED"
        assert len(blocked_reasons) == 1
        assert "LDPlayer" in blocked_reasons[0][1]

    def test_case_i_multi_profile_isolation(self, temp_environment):
        """Scenario I: Multi-profile isolation -> Profile 1 fails startup, Profile 2 succeeds and executes scripts."""
        storage, p_service, s_service, scheduler = temp_environment

        # Profile 1 (Failing Profile)
        prof1 = p_service.create_profile(name="Profile 1 (Fail)", device_type="LDPLAYER", device_id="0")
        acc1 = p_service.add_farm_account(prof1.id, "Acc 1", "u1@aoz.local", "p1")
        script1 = s_service.create_script("Routine 1")
        s_service.append_task_to_script(script1.id, "DailyActivities")
        scheduler.schedule_script(prof1.id, acc1.id, script1.id, priority_index=0)

        # Profile 2 (Healthy Profile)
        prof2 = p_service.create_profile(name="Profile 2 (Pass)", device_type="LDPLAYER", device_id="1")
        acc2 = p_service.add_farm_account(prof2.id, "Acc 2", "u2@aoz.local", "p2")
        script2 = s_service.create_script("Routine 2")
        s_service.append_task_to_script(script2.id, "DailyActivities")
        scheduler.schedule_script(prof2.id, acc2.id, script2.id, priority_index=0)

        # Mock Orchestrator 1 (Fails at LDPlayer)
        mock_orch1 = MagicMock(spec=ProfileStartupOrchestrator)
        mock_orch1.orchestrate_startup.return_value = StartupResult(
            success=False,
            stage="LDPLAYER",
            message="Profile 1 boot timeout",
        )

        # Mock Orchestrator 2 (Succeeds)
        mock_orch2 = MagicMock(spec=ProfileStartupOrchestrator)
        mock_adapter2 = MockDeviceAdapter(serial="emulator-5556")
        mock_orch2.orchestrate_startup.return_value = StartupResult(
            success=True,
            stage="COMPLETED",
            message="Profile 2 ready",
            adapter=mock_adapter2,
            account_id=acc2.id,
        )

        runner1 = ProfileRunner(
            profile_id=prof1.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            device_adapter_factory=lambda _: MockDeviceAdapter(),
            startup_orchestrator=mock_orch1,
        )

        runner2 = ProfileRunner(
            profile_id=prof2.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            device_adapter_factory=lambda _: mock_adapter2,
            startup_orchestrator=mock_orch2,
        )

        tasks_run_p1 = []
        tasks_run_p2 = []

        with patch.object(runner1, "_execute_script_pipeline", side_effect=lambda p, a, s, pr: tasks_run_p1.append(s)), \
             patch.object(runner2, "_execute_script_pipeline", side_effect=lambda p, a, s, pr: (tasks_run_p2.append(s), runner2.request_stop())):

            # Run Runner 1 -> Fails at startup
            runner1._run_loop()

            # Run Runner 2 -> Passes startup and pops due script
            runner2._run_loop()

        # Profile 1 is BLOCKED, 0 tasks run
        assert p_service.get_profile(prof1.id).status == "BLOCKED"
        assert len(tasks_run_p1) == 0

        # Profile 2 executed successfully, unaffected by Profile 1
        assert p_service.get_profile(prof2.id).status == "IDLE"  # stopped gracefully
        assert len(tasks_run_p2) == 1
        assert tasks_run_p2[0] == script2.id

    def test_post_game_launch_wait_unknown_then_in_game(self, temp_environment):
        """Test post game launch wait handles transient UNKNOWN then transitions to IN_GAME."""
        storage, p_service, s_service, scheduler = temp_environment
        prof = p_service.create_profile(name="Emu PostWait", device_type="LDPLAYER", device_id="0")
        mock_adapter = MockDeviceAdapter()

        orchestrator = ProfileStartupOrchestrator(
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
            poll_interval=0.01,
        )

        with patch.object(orchestrator, "check_game_screen_state", side_effect=["UNKNOWN", "UNKNOWN", "IN_GAME"]):
            state, sc = orchestrator.wait_for_game_screen_ready(mock_adapter, timeout_s=5.0)
            assert state == "IN_GAME"

    def test_post_game_launch_wait_unknown_then_login_screen(self, temp_environment):
        """Test post game launch wait handles transient UNKNOWN then transitions to LOGIN_SCREEN."""
        storage, p_service, s_service, scheduler = temp_environment
        prof = p_service.create_profile(name="Emu LoginWait", device_type="LDPLAYER", device_id="0")
        mock_adapter = MockDeviceAdapter()

        orchestrator = ProfileStartupOrchestrator(
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
            poll_interval=0.01,
        )

        with patch.object(orchestrator, "check_game_screen_state", side_effect=["UNKNOWN", "UNKNOWN", "LOGIN_SCREEN"]):
            state, sc = orchestrator.wait_for_game_screen_ready(mock_adapter, timeout_s=5.0)
            assert state == "LOGIN_SCREEN"

    def test_post_game_launch_wait_persistent_unknown_fails_login(self, temp_environment):
        """Test persistent UNKNOWN state past timeout fails initial login check."""
        storage, p_service, s_service, scheduler = temp_environment
        prof = p_service.create_profile(name="Emu FailWait", device_type="LDPLAYER", device_id="0")
        mock_adapter = MockDeviceAdapter()

        orchestrator = ProfileStartupOrchestrator(
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
            poll_interval=0.01,
        )

        with patch.object(orchestrator, "check_game_screen_state", return_value="UNKNOWN"):
            success = orchestrator.ensure_initial_login_if_needed(prof, mock_adapter, timeout_s=0.05)
            assert success is False

    def test_wait_screen_ready_hard_gate_unknown_blocks_entry_recovery(self, temp_environment):
        """Hard Gate: UNKNOWN state (Camel Games splash/loading) past timeout fails at WAIT_SCREEN_READY and NEVER calls EntryRecovery."""
        storage, p_service, s_service, scheduler = temp_environment
        prof = p_service.create_profile(name="Emu SplashWait", device_type="LDPLAYER", device_id="0")
        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        desc_online = DeviceDescriptor(
            device_id="0",
            device_kind=DeviceKind.LDPLAYER,
            display_name="Emu SplashWait",
            serial="emulator-5554",
            instance_index=0,
            is_running=True,
            adb_state="device",
        )
        mock_discovery.discover_ldplayer_instances.return_value = [desc_online]
        mock_discovery._check_adb_state.return_value = "device"

        mock_adapter = MockDeviceAdapter(serial="emulator-5554")
        mock_adapter.shell_responses = {"pidof com.camelgames.aoz.vn": "1234"}

        orchestrator = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
            poll_interval=0.01,
        )

        with patch.object(orchestrator, "check_game_screen_state", return_value="UNKNOWN"), \
             patch("entry_recovery.EntryRecovery.ensure_entry_state") as mock_entry_state:

            res = orchestrator.orchestrate_startup(profile=prof, adapter=mock_adapter, timeout_s=0.05)

            # 1. Must fail at WAIT_SCREEN_READY stage
            assert res.success is False
            assert res.stage == "WAIT_SCREEN_READY"
            assert res.error_code == "ERR_SCREEN_NOT_READY"

            # 2. EntryRecovery must NEVER have been called!
            assert not mock_entry_state.called

    def test_wait_screen_ready_splash_unknown_then_recognized_hands_off_entry_recovery(self, temp_environment):
        """Camel Games splash -> UNKNOWN multiple rounds -> transitions to IN_GAME -> cleanly hands off to EntryRecovery."""
        storage, p_service, s_service, scheduler = temp_environment
        prof = p_service.create_profile(name="Emu SplashToGame", device_type="LDPLAYER", device_id="0")
        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        desc_online = DeviceDescriptor(
            device_id="0",
            device_kind=DeviceKind.LDPLAYER,
            display_name="Emu SplashToGame",
            serial="emulator-5554",
            instance_index=0,
            is_running=True,
            adb_state="device",
        )
        mock_discovery.discover_ldplayer_instances.return_value = [desc_online]
        mock_discovery._check_adb_state.return_value = "device"

        mock_adapter = MockDeviceAdapter(serial="emulator-5554")
        mock_adapter.shell_responses = {"pidof com.camelgames.aoz.vn": "1234"}

        orchestrator = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
            poll_interval=0.01,
        )

        with patch.object(orchestrator, "check_game_screen_state", side_effect=["UNKNOWN", "UNKNOWN", "UNKNOWN", "IN_GAME"]), \
             patch("entry_recovery.EntryRecovery.ensure_entry_state") as mock_entry_state:

            mock_entry_state.return_value = (True, EntryState.MAIN_CITY)

            res = orchestrator.orchestrate_startup(profile=prof, adapter=mock_adapter, timeout_s=5.0)

            # Must succeed completely
            assert res.success is True
            assert res.stage == "COMPLETED"

            # EntryRecovery was called exactly once after recognized state
            assert mock_entry_state.called

    def test_check_game_screen_state_unknown_does_not_infer_ingame_from_close_x_or_modal(self, temp_environment):
        """
        Verify check_game_screen_state strictly relies on detect_state (MAIN_CITY / WORLD_MAP_READY)
        and NEVER infers IN_GAME from Close X or modal detection when detect_state is UNKNOWN.
        """
        storage, p_service, _, _ = temp_environment
        orchestrator = ProfileStartupOrchestrator(
            discovery_service=MagicMock(spec=DeviceDiscoveryService),
            storage=storage,
            profile_service=p_service,
        )

        mock_adapter = MagicMock()
        mock_adapter.screencap.return_value = np.zeros((100, 100, 3), dtype=np.uint8)

        # Mock EntryRecovery
        with patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_recovery_cls:
            mock_rec_inst = MagicMock()
            # detect_state returns UNKNOWN
            mock_rec_inst.detect_state.return_value = (EntryState.UNKNOWN, "UNKNOWN")
            # Even if Close X or modal handler would match if called:
            mock_rec_inst.find_close_x_button.return_value = (50, 50)
            mock_rec_inst.handle_login_reward_or_modal.return_value = True
            mock_recovery_cls.return_value = mock_rec_inst

            state = orchestrator.check_game_screen_state(mock_adapter)
            # MUST be UNKNOWN, not IN_GAME
            assert state == "UNKNOWN"

            # Check that MAIN_CITY correctly returns IN_GAME
            mock_rec_inst.detect_state.return_value = (EntryState.MAIN_CITY, "MAIN_CITY")
            state_city = orchestrator.check_game_screen_state(mock_adapter)
            assert state_city == "IN_GAME"

            # Check that WORLD_MAP_READY correctly returns IN_GAME
            mock_rec_inst.detect_state.return_value = (EntryState.WORLD_MAP_READY, "WORLD_MAP_READY")
            state_world = orchestrator.check_game_screen_state(mock_adapter)
            assert state_world == "IN_GAME"


class _MockPsutilProcess:
    """Mock psutil Process for deterministic unit testing."""

    def __init__(self, pid: int, name: str, cmdline: List[str]):
        self.pid = pid
        self._name = name
        self._cmdline = cmdline
        self.info = {
            "pid": pid,
            "name": name,
            "cmdline": cmdline,
        }
        self.kill_mock = MagicMock()

    def kill(self):
        self.kill_mock()

    def name(self):
        return self._name

    def cmdline(self):
        return self._cmdline


class TestTargetedLdPlayerPreLaunchCleanup:
    """
    Unit tests for SAFE TARGETED LDPLAYER PRE-LAUNCH CLEANUP.

    Verifies:
    - Test A: Target instance (index 0) with orphan Ld9BoxHeadless (--comment leidian0) -> kills ONLY PID of leidian0, never Ld9BoxSVC or leidian1.
    - Test B: Target instance (index 0) when another instance (index 1 / leidian1) is running -> leidian1 untouched.
    - Test C: No orphan -> no cleanup, launches normally.
    - Test D: Orphan dnplayer.exe (index=0) -> kills index 0, preserves index 1.
    - Test E: Ambiguous / unverified process -> safe abort without killing.
    - Test F: VM lock release wait only triggered when orphan killed.
    """

    def test_case_a_orphan_ld9boxheadless_target_leidian0_killed_svc_and_leidian1_preserved(self, temp_environment):
        """
        Test A: Target instance (index 0) has orphan Ld9BoxHeadless (comment leidian0).
        Strict Safety: Only kills PID of leidian0. NEVER kills Ld9BoxSVC or leidian1.
        """
        storage, p_service, _, _ = temp_environment
        prof = p_service.create_profile(name="Farm 0", device_type="LDPLAYER", device_id="0")

        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        desc = DeviceDescriptor(
            device_id="0",
            device_kind=DeviceKind.LDPLAYER,
            display_name="Farm 0",
            serial="emulator-5554",
            instance_index=0,
            instance_name="Farm 0",
            is_running=False,
            adb_state=None,
        )
        mock_discovery.discover_ldplayer_instances.return_value = [desc]
        mock_discovery._get_ldconsole.return_value = r"C:\fake\ldconsole.exe"
        mock_discovery._check_adb_state.side_effect = ["device"]

        sleep_calls: List[float] = []
        orchestrator = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda s: sleep_calls.append(s),
            vm_lock_wait_s=1.5,
        )

        proc_svc = _MockPsutilProcess(1000, "Ld9BoxSVC.exe", [r"C:\LDPlayer\Ld9BoxSVC.exe"])
        proc_leidian0 = _MockPsutilProcess(
            1001,
            "Ld9BoxHeadless.exe",
            [r"C:\LDPlayer\Ld9BoxHeadless.exe", "--comment", "leidian0", "--startvm", "uuid-farm-0"],
        )
        proc_leidian1 = _MockPsutilProcess(
            1002,
            "Ld9BoxHeadless.exe",
            [r"C:\LDPlayer\Ld9BoxHeadless.exe", "--comment", "leidian1", "--startvm", "uuid-farm-1"],
        )

        mock_processes = [proc_svc, proc_leidian0, proc_leidian1]

        with patch("psutil.process_iter", return_value=mock_processes), \
             patch("subprocess.run") as mock_subproc:

            mock_res = MagicMock()
            mock_res.returncode = 0
            mock_res.stdout = ""
            mock_res.stderr = ""
            mock_subproc.return_value = mock_res

            # 1. Direct test of cleanup method
            killed = orchestrator.cleanup_target_ldplayer_orphans(instance_index=0, instance_name="Farm 0")
            assert killed == [1001]
            proc_leidian0.kill_mock.assert_called_once()
            proc_svc.kill_mock.assert_not_called()
            proc_leidian1.kill_mock.assert_not_called()
            assert 1.5 in sleep_calls  # VM lock wait triggered

            # Reset mocks for end-to-end ensure_ldplayer_running verification
            proc_leidian0.kill_mock.reset_mock()
            proc_svc.kill_mock.reset_mock()
            proc_leidian1.kill_mock.reset_mock()

            ok = orchestrator.ensure_ldplayer_running(prof)
            assert ok is True
            proc_leidian0.kill_mock.assert_called_once()
            proc_svc.kill_mock.assert_not_called()
            proc_leidian1.kill_mock.assert_not_called()

            # Ensure ldconsole launch was invoked
            assert mock_subproc.called
            first_cmd = mock_subproc.call_args_list[0][0][0]
            assert "launch" in first_cmd
            assert "--index" in first_cmd and "0" in first_cmd

    def test_case_b_other_instance_leidian1_running_completely_untouched(self, temp_environment):
        """
        Test B: Target instance (index 0) when another instance (index 1 / leidian1) is running.
        Strict Safety: leidian1 processes (headless & dnplayer) are completely UNTOUCHED.
        """
        storage, p_service, _, _ = temp_environment
        prof = p_service.create_profile(name="Farm 0", device_type="LDPLAYER", device_id="0")

        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        desc = DeviceDescriptor(
            device_id="0",
            device_kind=DeviceKind.LDPLAYER,
            display_name="Farm 0",
            serial="emulator-5554",
            instance_index=0,
            instance_name="Farm 0",
            is_running=False,
            adb_state=None,
        )
        mock_discovery.discover_ldplayer_instances.return_value = [desc]
        mock_discovery._get_ldconsole.return_value = r"C:\fake\ldconsole.exe"
        mock_discovery._check_adb_state.side_effect = ["device"]

        orchestrator = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
        )

        proc_svc = _MockPsutilProcess(2000, "Ld9BoxSVC.exe", [r"C:\LDPlayer\Ld9BoxSVC.exe"])
        proc_leidian1_headless = _MockPsutilProcess(
            2001,
            "Ld9BoxHeadless.exe",
            [r"C:\LDPlayer\Ld9BoxHeadless.exe", "--comment", "leidian1", "--startvm", "uuid-1"],
        )
        proc_leidian1_dn = _MockPsutilProcess(
            2002,
            "dnplayer.exe",
            [r"C:\LDPlayer\dnplayer.exe", "index=1"],
        )

        mock_processes = [proc_svc, proc_leidian1_headless, proc_leidian1_dn]

        with patch("psutil.process_iter", return_value=mock_processes), \
             patch("subprocess.run") as mock_subproc:

            mock_res = MagicMock()
            mock_res.returncode = 0
            mock_res.stdout = ""
            mock_subproc.return_value = mock_res

            # Clean for target index 0
            killed = orchestrator.cleanup_target_ldplayer_orphans(instance_index=0, instance_name="Farm 0")
            assert killed == []

            # Absolutely nothing must be killed
            proc_svc.kill_mock.assert_not_called()
            proc_leidian1_headless.kill_mock.assert_not_called()
            proc_leidian1_dn.kill_mock.assert_not_called()

            # End-to-end launch
            ok = orchestrator.ensure_ldplayer_running(prof)
            assert ok is True
            proc_svc.kill_mock.assert_not_called()
            proc_leidian1_headless.kill_mock.assert_not_called()
            proc_leidian1_dn.kill_mock.assert_not_called()

    def test_case_c_no_orphans_launches_normally(self, temp_environment):
        """
        Test C: No orphan processes exist.
        Normal launch proceeds without any terminations or unnecessary delays.
        """
        storage, p_service, _, _ = temp_environment
        prof = p_service.create_profile(name="Farm 0", device_type="LDPLAYER", device_id="0")

        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        desc = DeviceDescriptor(
            device_id="0",
            device_kind=DeviceKind.LDPLAYER,
            display_name="Farm 0",
            serial="emulator-5554",
            instance_index=0,
            instance_name="Farm 0",
            is_running=False,
            adb_state=None,
        )
        mock_discovery.discover_ldplayer_instances.return_value = [desc]
        mock_discovery._get_ldconsole.return_value = r"C:\fake\ldconsole.exe"
        mock_discovery._check_adb_state.side_effect = ["device"]

        sleep_calls: List[float] = []
        orchestrator = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda s: sleep_calls.append(s),
            vm_lock_wait_s=1.0,
        )

        proc_chrome = _MockPsutilProcess(3000, "chrome.exe", ["chrome.exe"])
        proc_svc = _MockPsutilProcess(1000, "Ld9BoxSVC.exe", [r"C:\LDPlayer\Ld9BoxSVC.exe"])

        with patch("psutil.process_iter", return_value=[proc_chrome, proc_svc]), \
             patch("subprocess.run") as mock_subproc:

            mock_res = MagicMock()
            mock_res.returncode = 0
            mock_res.stdout = ""
            mock_subproc.return_value = mock_res

            ok = orchestrator.ensure_ldplayer_running(prof)
            assert ok is True

            proc_chrome.kill_mock.assert_not_called()
            proc_svc.kill_mock.assert_not_called()
            # Lock wait sleep must NOT have been called since 0 orphans were killed
            assert 1.0 not in sleep_calls
            # Launch command was issued directly
            assert mock_subproc.called
            assert "launch" in mock_subproc.call_args_list[0][0][0]

    def test_case_d_orphan_dnplayer_killed_specifically(self, temp_environment):
        """
        Test D: Target instance (index 0) has orphan dnplayer.exe (index=0).
        Strict Safety: Only dnplayer.exe index=0 is killed; index 1 dnplayer is preserved.
        """
        storage, p_service, _, _ = temp_environment
        orchestrator = ProfileStartupOrchestrator(
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
        )

        proc_dn0 = _MockPsutilProcess(4001, "dnplayer.exe", [r"C:\LDPlayer\dnplayer.exe", "index=0"])
        proc_dn1 = _MockPsutilProcess(4002, "dnplayer.exe", [r"C:\LDPlayer\dnplayer.exe", "index=1"])

        with patch("psutil.process_iter", return_value=[proc_dn0, proc_dn1]):
            killed = orchestrator.cleanup_target_ldplayer_orphans(instance_index=0)
            assert killed == [4001]
            proc_dn0.kill_mock.assert_called_once()
            proc_dn1.kill_mock.assert_not_called()

    def test_case_e_indeterminate_instance_or_no_index_aborts_safely(self, temp_environment):
        """
        Test E: Indeterminate instance (index is None or commandline is bare dnplayer).
        Strict Safety: Aborts without killing anything.
        """
        storage, p_service, _, _ = temp_environment
        orchestrator = ProfileStartupOrchestrator(
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
        )

        proc_bare_dn = _MockPsutilProcess(5001, "dnplayer.exe", [r"C:\LDPlayer\dnplayer.exe"])

        with patch("psutil.process_iter", return_value=[proc_bare_dn]):
            # 1. Bare dnplayer with known target index -> cannot verify belonging -> DO NOT KILL
            killed = orchestrator.cleanup_target_ldplayer_orphans(instance_index=0)
            assert killed == []
            proc_bare_dn.kill_mock.assert_not_called()

            # 2. None index -> cannot verify belonging -> DO NOT KILL
            killed_none = orchestrator.cleanup_target_ldplayer_orphans(instance_index=None)
            assert killed_none == []
            proc_bare_dn.kill_mock.assert_not_called()

    def test_case_f_boundary_protection_against_index_prefix(self, temp_environment):
        """
        Test F: Index boundary protection (e.g. index 0 vs index 01 or index 1 vs index 10).
        Ensures regex does not falsely match substrings.
        """
        storage, p_service, _, _ = temp_environment
        orchestrator = ProfileStartupOrchestrator(
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
        )

        proc_10 = _MockPsutilProcess(
            6001,
            "Ld9BoxHeadless.exe",
            [r"C:\LDPlayer\Ld9BoxHeadless.exe", "--comment", "leidian10"],
        )
        proc_1 = _MockPsutilProcess(
            6002,
            "Ld9BoxHeadless.exe",
            [r"C:\LDPlayer\Ld9BoxHeadless.exe", "--comment", "leidian1"],
        )

        with patch("psutil.process_iter", return_value=[proc_10, proc_1]):
            # Target index 1: must match proc_1, but NEVER proc_10
            killed = orchestrator.cleanup_target_ldplayer_orphans(instance_index=1)
            assert killed == [6002]
            proc_1.kill_mock.assert_called_once()
            proc_10.kill_mock.assert_not_called()


class TestWaitScreenReadyConfigurableTimeout:
    """
    Targeted Offline Tests for Configurable WAIT_SCREEN_READY Timeout and Hard Gate.
    Verifies:
    - TEST A: Default timeout is 120.0s, configurable at orchestrator & runner level.
    - TEST B: Early exit when LOGIN appears before timeout.
    - TEST C: Early exit when MAIN_CITY appears before timeout.
    - TEST D: Early exit when WORLD_MAP_READY appears before timeout.
    - TEST E: UNKNOWN continues polling, no premature handoff to EntryRecovery.
    - TEST F: Remaining UNKNOWN until timeout fails safe with ERR_SCREEN_NOT_READY.
    - TEST G: No retry of startup after timeout.
    - TEST H: Screenshot capture & detector behavior preserved.
    """

    def test_case_a_default_and_custom_timeout_configuration(self, temp_environment):
        """TEST A: Default WAIT_SCREEN_READY timeout is 150.0s and configurable."""
        storage, p_service, s_service, scheduler = temp_environment

        # 1. Constant definition
        assert DEFAULT_WAIT_SCREEN_READY_TIMEOUT_S == 150.0

        # 2. Default ProfileStartupOrchestrator instance
        orch_default = ProfileStartupOrchestrator(storage=storage, profile_service=p_service)
        assert orch_default.wait_screen_ready_timeout_s == 150.0

        # 3. Custom timeout ProfileStartupOrchestrator instance
        orch_custom = ProfileStartupOrchestrator(
            storage=storage,
            profile_service=p_service,
            wait_screen_ready_timeout_s=60.0,
        )
        assert orch_custom.wait_screen_ready_timeout_s == 60.0

        # 4. ProfileRunner inherits default 150.0s
        prof = p_service.create_profile(name="TestDefaultTimeout", device_type="LDPLAYER", device_id="0")
        runner_default = ProfileRunner(
            profile_id=prof.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
        )
        assert runner_default._startup_orchestrator.wait_screen_ready_timeout_s == 150.0

        # 5. ProfileRunner with custom timeout
        runner_custom = ProfileRunner(
            profile_id=prof.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            wait_screen_ready_timeout_s=75.0,
        )
        assert runner_custom._startup_orchestrator.wait_screen_ready_timeout_s == 75.0

    def test_case_b_early_exit_when_login_appears_before_timeout(self, temp_environment):
        """TEST B: If LOGIN appears before timeout, exit immediately (early exit)."""
        storage, p_service, _, _ = temp_environment
        sleep_calls = []

        orchestrator = ProfileStartupOrchestrator(
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda s: sleep_calls.append(s),
            poll_interval=1.0,
        )

        mock_adapter = MockDeviceAdapter()
        # First attempt UNKNOWN, second attempt LOGIN_SCREEN, third UNKNOWN (should not reach 3rd)
        with patch.object(orchestrator, "check_game_screen_state", side_effect=["UNKNOWN", "LOGIN_SCREEN", "UNKNOWN"]):
            state, sc = orchestrator.wait_for_game_screen_ready(mock_adapter)

            assert state == "LOGIN_SCREEN"
            # Exactly 1 sleep between attempt 1 and attempt 2; exited immediately at 2nd check!
            assert len(sleep_calls) == 1
            assert sleep_calls == [1.0]

    def test_case_c_early_exit_when_main_city_appears_before_timeout(self, temp_environment):
        """TEST C: If MAIN_CITY appears before timeout, exit immediately (early exit)."""
        storage, p_service, _, _ = temp_environment
        sleep_calls = []

        orchestrator = ProfileStartupOrchestrator(
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda s: sleep_calls.append(s),
            poll_interval=1.0,
        )

        mock_adapter = MockDeviceAdapter()
        fake_frame = np.ones((652, 400, 3), dtype=np.uint8)

        with patch.object(orchestrator, "_capture_screenshot", return_value=fake_frame), \
             patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_recovery_cls:

            mock_rec_inst = MagicMock()
            mock_rec_inst.detect_state.return_value = (EntryState.MAIN_CITY, "MAIN_CITY")
            mock_recovery_cls.return_value = mock_rec_inst

            state, sc = orchestrator.wait_for_game_screen_ready(mock_adapter)

            assert state == "IN_GAME"
            # Exited on first attempt -> 0 sleep calls
            assert len(sleep_calls) == 0

    def test_case_d_early_exit_when_world_map_ready_appears_before_timeout(self, temp_environment):
        """TEST D: If WORLD_MAP_READY appears before timeout, exit immediately (early exit)."""
        storage, p_service, _, _ = temp_environment
        sleep_calls = []

        orchestrator = ProfileStartupOrchestrator(
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda s: sleep_calls.append(s),
            poll_interval=1.0,
        )

        mock_adapter = MockDeviceAdapter()
        fake_frame = np.ones((652, 400, 3), dtype=np.uint8)

        with patch.object(orchestrator, "_capture_screenshot", return_value=fake_frame), \
             patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_recovery_cls:

            mock_rec_inst = MagicMock()
            mock_rec_inst.detect_state.return_value = (EntryState.WORLD_MAP_READY, "WORLD_MAP_READY")
            mock_recovery_cls.return_value = mock_rec_inst

            state, sc = orchestrator.wait_for_game_screen_ready(mock_adapter)

            assert state == "IN_GAME"
            assert len(sleep_calls) == 0

    def test_case_e_unknown_continues_polling_no_premature_handoff(self, temp_environment):
        """TEST E: UNKNOWN continues polling, does NOT hand off prematurely to EntryRecovery."""
        storage, p_service, _, _ = temp_environment
        prof = p_service.create_profile(name="TestPollingHandoff", device_type="LDPLAYER", device_id="0")

        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        desc_online = DeviceDescriptor(
            device_id="0",
            device_kind=DeviceKind.LDPLAYER,
            display_name="TestPollingHandoff",
            serial="emulator-5554",
            instance_index=0,
            is_running=True,
            adb_state="device",
        )
        mock_discovery.discover_ldplayer_instances.return_value = [desc_online]
        mock_discovery._check_adb_state.return_value = "device"

        mock_adapter = MockDeviceAdapter(serial="emulator-5554")
        mock_adapter.shell_responses = {"pidof com.camelgames.aoz.vn": "1234"}

        sleep_count = 0
        def counting_sleep(_):
            nonlocal sleep_count
            sleep_count += 1

        orchestrator = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=counting_sleep,
            poll_interval=0.01,
        )

        # UNKNOWN x 3, then IN_GAME
        states = ["UNKNOWN", "UNKNOWN", "UNKNOWN", "IN_GAME"]
        with patch.object(orchestrator, "check_game_screen_state", side_effect=states), \
             patch("entry_recovery.EntryRecovery.ensure_entry_state") as mock_ensure_entry:

            mock_ensure_entry.return_value = (True, EntryState.MAIN_CITY)

            res = orchestrator.orchestrate_startup(profile=prof, adapter=mock_adapter, timeout_s=5.0)

            assert res.success is True
            assert res.stage == "COMPLETED"
            # 3 polls before IN_GAME
            assert sleep_count == 3
            # EntryRecovery called exactly once AFTER reaching recognized state
            assert mock_ensure_entry.call_count == 1

    def test_case_f_unknown_until_timeout_fails_safe_at_hard_gate(self, temp_environment):
        """TEST F: If screen remains UNKNOWN until timeout, fails safe with ERR_SCREEN_NOT_READY (Hard Gate)."""
        storage, p_service, _, _ = temp_environment
        prof = p_service.create_profile(name="TestTimeoutFailsSafe", device_type="LDPLAYER", device_id="0")

        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        desc_online = DeviceDescriptor(
            device_id="0",
            device_kind=DeviceKind.LDPLAYER,
            display_name="TestTimeoutFailsSafe",
            serial="emulator-5554",
            instance_index=0,
            is_running=True,
            adb_state="device",
        )
        mock_discovery.discover_ldplayer_instances.return_value = [desc_online]
        mock_discovery._check_adb_state.return_value = "device"

        mock_adapter = MockDeviceAdapter(serial="emulator-5554")
        mock_adapter.shell_responses = {"pidof com.camelgames.aoz.vn": "1234"}

        # Simulate mocked time advancing past default 150s
        time_seq = [0.0] * 10 + [50.0, 100.0, 155.0]
        time_idx = 0
        def fake_time():
            nonlocal time_idx
            if time_idx < len(time_seq):
                val = time_seq[time_idx]
                time_idx += 1
                return val
            # Clock keeps advancing so the post-restart wait also times out.
            time_idx += 1
            return 200.0 + 100.0 * time_idx

        orchestrator = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
            poll_interval=1.0,
        )

        with patch("time.time", side_effect=fake_time), \
             patch.object(orchestrator, "check_game_screen_state", return_value="UNKNOWN"), \
             patch.object(orchestrator, "restart_game", return_value=True) as mock_restart, \
             patch("entry_recovery.EntryRecovery.ensure_entry_state") as mock_ensure_entry:

            res = orchestrator.orchestrate_startup(profile=prof, adapter=mock_adapter)
            # One-shot frozen-game recovery: restart once, then still fail safe.
            mock_restart.assert_called_once()

            # Hard Gate: Must fail safe
            assert res.success is False
            assert res.stage == "WAIT_SCREEN_READY"
            assert res.error_code == "ERR_SCREEN_NOT_READY"
            assert "150.0s" in res.message
            # EntryRecovery must NEVER be invoked!
            mock_ensure_entry.assert_not_called()

    def test_case_g_no_retry_after_timeout(self, temp_environment):
        """TEST G: No retry of startup orchestration after timeout failure."""
        storage, p_service, s_service, scheduler = temp_environment
        prof = p_service.create_profile(name="TestNoRetry", device_type="LDPLAYER", device_id="0")

        mock_orchestrator = MagicMock(spec=ProfileStartupOrchestrator)
        mock_orchestrator.orchestrate_startup.return_value = StartupResult(
            success=False,
            stage="WAIT_SCREEN_READY",
            message="Game screen remained UNKNOWN",
            error_code="ERR_SCREEN_NOT_READY",
        )

        runner = ProfileRunner(
            profile_id=prof.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            startup_orchestrator=mock_orchestrator,
        )

        # Run loop
        runner._run_loop()

        # Orchestrate startup must be called exactly ONCE (no retry loops)
        assert mock_orchestrator.orchestrate_startup.call_count == 1

        # Profile state must be marked BLOCKED
        updated_prof = p_service.get_profile(prof.id)
        assert updated_prof.status == "BLOCKED"

        # No scheduled scripts popped or processed
        assert scheduler.pop_due_script(prof.id) is None

    def test_case_h_capture_and_detector_behavior_preserved(self, temp_environment):
        """TEST H: Behavior of capture screenshot and screen detector is preserved."""
        storage, p_service, _, _ = temp_environment
        orchestrator = ProfileStartupOrchestrator(
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
        )

        mock_adapter = MagicMock()

        # 1. Capture returns None -> UNKNOWN
        mock_adapter.capture_screenshot.return_value = None
        assert orchestrator.check_game_screen_state(mock_adapter) == "UNKNOWN"

        # 2. Capture returns dummy image, neither entry nor login match -> UNKNOWN
        fake_frame = np.zeros((652, 400, 3), dtype=np.uint8)
        mock_adapter.capture_screenshot.return_value = fake_frame
        with patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_recovery_cls:
            mock_rec_inst = MagicMock()
            mock_rec_inst.detect_state.return_value = (EntryState.UNKNOWN, "UNKNOWN")
            mock_recovery_cls.return_value = mock_rec_inst

            assert orchestrator.check_game_screen_state(mock_adapter) == "UNKNOWN"

            # 3. EntryRecovery detects MAIN_CITY -> IN_GAME
            mock_rec_inst.detect_state.return_value = (EntryState.MAIN_CITY, "MAIN_CITY")
            assert orchestrator.check_game_screen_state(mock_adapter) == "IN_GAME"

            # 4. EntryRecovery detects WORLD_MAP_READY -> IN_GAME
            mock_rec_inst.detect_state.return_value = (EntryState.WORLD_MAP_READY, "WORLD_MAP_READY")
            assert orchestrator.check_game_screen_state(mock_adapter) == "IN_GAME"

        # 5. Login Screen Landmark match -> LOGIN_SCREEN
        mock_lm = MagicMock()
        mock_lm.return_value.match.return_value = (True, (10, 10), 0.95)
        with patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_recovery_cls, \
             patch("switch_account_task.LandmarkPattern", mock_lm):
            mock_recovery_cls.return_value.detect_state.return_value = (EntryState.UNKNOWN, "UNKNOWN")
            assert orchestrator.check_game_screen_state(mock_adapter) == "LOGIN_SCREEN"


class TestCheckGameScreenStateAndLandmarkContract:
    """
    Dedicated tests verifying the LandmarkPattern programmatic contract in check_game_screen_state
    and wait_for_game_screen_ready timeout lifecycle (150s default).
    """

    def test_landmark_pattern_class_contract(self):
        """TEST A: switch_account_task exposes LandmarkPattern and NOT SwitchAccountLandmark."""
        import switch_account_task
        assert hasattr(switch_account_task, "LandmarkPattern")
        assert not hasattr(switch_account_task, "SwitchAccountLandmark")
        assert isinstance(switch_account_task.LandmarkPattern, type)

    def test_check_game_screen_state_uses_landmark_pattern(self):
        """TEST A: check_game_screen_state instantiates LandmarkPattern for btn_login and input_username."""
        orchestrator = ProfileStartupOrchestrator(sleep_fn=lambda _: None)
        mock_adapter = MagicMock()
        mock_adapter.capture_screenshot.return_value = np.zeros((652, 400, 3), dtype=np.uint8)

        created_patterns = []

        def fake_landmark_init(name, *args, **kwargs):
            created_patterns.append(name)
            mock_obj = MagicMock()
            mock_obj.match.return_value = (False, 0.0, None)
            return mock_obj

        with patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_rec, \
             patch("switch_account_task.LandmarkPattern", side_effect=fake_landmark_init):
            mock_rec.return_value.detect_state.return_value = (EntryState.UNKNOWN, "UNKNOWN")
            res = orchestrator.check_game_screen_state(mock_adapter)

            assert res == "UNKNOWN"
            assert "btn_login" in created_patterns
            assert "input_username" in created_patterns

    def test_login_screen_when_btn_login_matches(self):
        """TEST B: Valid login frame where btn_login matches -> returns LOGIN_SCREEN."""
        orchestrator = ProfileStartupOrchestrator(sleep_fn=lambda _: None)
        mock_adapter = MagicMock()
        mock_adapter.capture_screenshot.return_value = np.zeros((652, 400, 3), dtype=np.uint8)

        def mock_landmark_factory(name, *args, **kwargs):
            mock_obj = MagicMock()
            if name == "btn_login":
                mock_obj.match.return_value = (True, 0.95, (200, 500))
            else:
                mock_obj.match.return_value = (False, 0.1, None)
            return mock_obj

        with patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_rec, \
             patch("switch_account_task.LandmarkPattern", side_effect=mock_landmark_factory):
            mock_rec.return_value.detect_state.return_value = (EntryState.UNKNOWN, "UNKNOWN")
            assert orchestrator.check_game_screen_state(mock_adapter) == "LOGIN_SCREEN"

    def test_login_screen_when_input_username_matches(self):
        """TEST B: Valid login frame where input_username matches -> returns LOGIN_SCREEN."""
        orchestrator = ProfileStartupOrchestrator(sleep_fn=lambda _: None)
        mock_adapter = MagicMock()
        mock_adapter.capture_screenshot.return_value = np.zeros((652, 400, 3), dtype=np.uint8)

        def mock_landmark_factory(name, *args, **kwargs):
            mock_obj = MagicMock()
            if name == "input_username":
                mock_obj.match.return_value = (True, 0.92, (200, 400))
            else:
                mock_obj.match.return_value = (False, 0.1, None)
            return mock_obj

        with patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_rec, \
             patch("switch_account_task.LandmarkPattern", side_effect=mock_landmark_factory):
            mock_rec.return_value.detect_state.return_value = (EntryState.UNKNOWN, "UNKNOWN")
            assert orchestrator.check_game_screen_state(mock_adapter) == "LOGIN_SCREEN"

    def test_login_screen_when_mock_match_returns_boolean_true(self):
        """TEST B: Mock match returning boolean True (scalar) -> returns LOGIN_SCREEN."""
        orchestrator = ProfileStartupOrchestrator(sleep_fn=lambda _: None)
        mock_adapter = MagicMock()
        mock_adapter.capture_screenshot.return_value = np.zeros((652, 400, 3), dtype=np.uint8)

        mock_pattern = MagicMock()
        mock_pattern.return_value.match.return_value = True

        with patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_rec, \
             patch("switch_account_task.LandmarkPattern", mock_pattern):
            mock_rec.return_value.detect_state.return_value = (EntryState.UNKNOWN, "UNKNOWN")
            assert orchestrator.check_game_screen_state(mock_adapter) == "LOGIN_SCREEN"

    def test_in_game_when_main_city(self):
        """TEST C: Valid MAIN_CITY frame -> returns IN_GAME."""
        orchestrator = ProfileStartupOrchestrator(sleep_fn=lambda _: None)
        mock_adapter = MagicMock()
        mock_adapter.capture_screenshot.return_value = np.zeros((652, 400, 3), dtype=np.uint8)

        with patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_rec:
            mock_rec.return_value.detect_state.return_value = (EntryState.MAIN_CITY, "MAIN_CITY")
            assert orchestrator.check_game_screen_state(mock_adapter) == "IN_GAME"

    def test_in_game_when_world_map_ready(self):
        """TEST D: Valid WORLD_MAP_READY frame -> returns IN_GAME."""
        orchestrator = ProfileStartupOrchestrator(sleep_fn=lambda _: None)
        mock_adapter = MagicMock()
        mock_adapter.capture_screenshot.return_value = np.zeros((652, 400, 3), dtype=np.uint8)

        with patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_rec:
            mock_rec.return_value.detect_state.return_value = (EntryState.WORLD_MAP_READY, "WORLD_MAP_READY")
            assert orchestrator.check_game_screen_state(mock_adapter) == "IN_GAME"

    def test_actual_unknown_splash_screen(self):
        """TEST E: Actual unknown/splash -> returns UNKNOWN."""
        orchestrator = ProfileStartupOrchestrator(sleep_fn=lambda _: None)
        mock_adapter = MagicMock()
        mock_adapter.capture_screenshot.return_value = np.zeros((652, 400, 3), dtype=np.uint8)

        mock_pattern = MagicMock()
        mock_pattern.return_value.match.return_value = (False, 0.05, None)

        with patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_rec, \
             patch("switch_account_task.LandmarkPattern", mock_pattern):
            mock_rec.return_value.detect_state.return_value = (EntryState.UNKNOWN, "UNKNOWN")
            assert orchestrator.check_game_screen_state(mock_adapter) == "UNKNOWN"

    def test_landmark_error_is_logged_and_fails_safe_to_unknown(self, caplog):
        """TEST F: Programming / matching error is logged with warning/error and fails safe to UNKNOWN."""
        orchestrator = ProfileStartupOrchestrator(sleep_fn=lambda _: None)
        mock_adapter = MagicMock()
        mock_adapter.capture_screenshot.return_value = np.zeros((652, 400, 3), dtype=np.uint8)

        with patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_rec, \
             patch("switch_account_task.LandmarkPattern", side_effect=RuntimeError("Corrupted pattern template")):
            mock_rec.return_value.detect_state.return_value = (EntryState.UNKNOWN, "UNKNOWN")

            with caplog.at_level(logging.WARNING):
                state = orchestrator.check_game_screen_state(mock_adapter)

            # 1. State must fail-safe to UNKNOWN (not silently become valid IN_GAME or LOGIN_SCREEN)
            assert state == "UNKNOWN"

            # 2. Must log warning with failure details (not silently swallowed)
            assert any(
                "Login screen landmark check error: Corrupted pattern template" in r.message
                and r.levelno >= logging.WARNING
                for r in caplog.records
            )


class TestMessySubscreenStartupRecovery:
    """
    Tests for Gap 1 & Gap 2:
    - Gap 1: Foreground non-splash UNKNOWN in-game subscreens (Alliance, Mail, Bag, Event, Settings)
      do not stall for 150s in WAIT_SCREEN_READY; after bounded splash grace they transition to IN_GAME_OBSTRUCTED.
    - Gap 1 safety: LOADING_OR_SPLASH and non-foreground UNKNOWN continue polling up to timeout_s.
    - Gap 2: ensure_entry_ready does not suppress recovery on non-modal UNKNOWN subscreens;
      it invokes safe_return_to_target(max_steps=6) and bounded ESC fallback while respecting protected states.
    - End-to-end: messy UNKNOWN in-game subscreen -> IN_GAME_OBSTRUCTED -> EntryRecovery -> MAIN_CITY.
    """

    def test_gap1_foreground_non_splash_unknown_returns_in_game_obstructed_quickly(self):
        """Foreground non-splash UNKNOWN promotes to IN_GAME_OBSTRUCTED after 3 polls (no 150s stall)."""
        sleep_calls: List[float] = []
        orchestrator = ProfileStartupOrchestrator(
            sleep_fn=lambda s: sleep_calls.append(s),
            poll_interval=1.0,
        )
        mock_adapter = MockDeviceAdapter()
        textured_subscreen = np.full((652, 400, 3), 120, dtype=np.uint8)
        mock_adapter.capture_screenshot = MagicMock(return_value=textured_subscreen)

        with patch.object(orchestrator, "is_game_foreground", return_value=True), \
             patch.object(orchestrator, "check_game_screen_state", return_value="UNKNOWN"), \
             patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_rec_cls:
            mock_rec = MagicMock()
            mock_rec.is_loading_or_splash.return_value = False
            mock_rec._is_protected_state.return_value = (False, "NOT_PROTECTED")
            mock_rec_cls.return_value = mock_rec

            state, sc = orchestrator.wait_for_game_screen_ready(mock_adapter, timeout_s=150.0)

        assert state == "IN_GAME_OBSTRUCTED"
        assert sc is textured_subscreen
        # 3 polls -> 2 sleeps (breaks on 3rd poll before sleeping)
        assert len(sleep_calls) == 2

    def test_gap1_loading_or_splash_keeps_full_wait_and_returns_unknown_on_timeout(self):
        """LOADING_OR_SPLASH must NOT prematurely promote to IN_GAME_OBSTRUCTED."""
        orchestrator = ProfileStartupOrchestrator(
            sleep_fn=lambda _: None,
            poll_interval=0.01,
        )
        mock_adapter = MockDeviceAdapter()
        dark_splash = np.full((652, 400, 3), 2, dtype=np.uint8)
        mock_adapter.capture_screenshot = MagicMock(return_value=dark_splash)

        with patch.object(orchestrator, "is_game_foreground", return_value=True), \
             patch.object(orchestrator, "check_game_screen_state", return_value="UNKNOWN"), \
             patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_rec_cls:
            mock_rec = MagicMock()
            mock_rec.is_loading_or_splash.return_value = True
            mock_rec_cls.return_value = mock_rec

            state, _ = orchestrator.wait_for_game_screen_ready(mock_adapter, timeout_s=0.05)

        assert state == "UNKNOWN"

    def test_gap1_non_foreground_keeps_full_wait_and_returns_unknown_on_timeout(self):
        """Non-foreground UNKNOWN must NOT promote to IN_GAME_OBSTRUCTED."""
        orchestrator = ProfileStartupOrchestrator(
            sleep_fn=lambda _: None,
            poll_interval=0.01,
        )
        mock_adapter = MockDeviceAdapter()
        textured_other_app = np.full((652, 400, 3), 120, dtype=np.uint8)
        mock_adapter.capture_screenshot = MagicMock(return_value=textured_other_app)

        with patch.object(orchestrator, "is_game_foreground", return_value=False), \
             patch.object(orchestrator, "check_game_screen_state", return_value="UNKNOWN"):
            state, _ = orchestrator.wait_for_game_screen_ready(mock_adapter, timeout_s=0.05)

        assert state == "UNKNOWN"

    def test_gap2_ensure_entry_ready_recovers_non_modal_unknown_via_safe_return(self):
        """Non-modal UNKNOWN subscreen (no modal/close_x/overlay) still runs safe_return_to_target(max_steps=6)."""
        orchestrator = ProfileStartupOrchestrator(sleep_fn=lambda _: None)
        mock_adapter = MockDeviceAdapter()
        subscreen = np.full((652, 400, 3), 120, dtype=np.uint8)

        with patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_rec_cls:
            mock_rec = MagicMock()
            mock_rec.capture_screenshot.return_value = subscreen
            mock_rec.is_login_screen_present.return_value = False
            mock_rec._is_protected_state.return_value = (False, "NOT_PROTECTED")
            mock_rec.is_modal_container_confirmed.return_value = (False, "")
            mock_rec.find_contextual_close_x.return_value = None
            mock_rec.has_overlay_evidence.return_value = False
            mock_rec.ensure_entry_state.return_value = (False, EntryState.UNKNOWN)
            mock_rec.safe_return_to_target.return_value = (True, EntryState.MAIN_CITY, "REACHED_TARGET")
            mock_rec_cls.return_value = mock_rec

            ok = orchestrator.ensure_entry_ready(mock_adapter, timeout_s=5.0)

        assert ok is True
        mock_rec.safe_return_to_target.assert_called_once_with(
            target_state=EntryState.MAIN_CITY,
            navigation_context={"phase": "STARTUP_RECOVERY", "has_overlay_evidence": True},
            max_steps=6,
        )

    def test_gap2_ensure_entry_ready_falls_back_to_bounded_esc_when_safe_return_exceeds(self):
        """When safe_return_to_target returns False on non-modal subscreen, bounded ensure_entry_state(allow_esc=True) recovers."""
        orchestrator = ProfileStartupOrchestrator(sleep_fn=lambda _: None)
        mock_adapter = MockDeviceAdapter()
        subscreen = np.full((652, 400, 3), 120, dtype=np.uint8)

        with patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_rec_cls:
            mock_rec = MagicMock()
            mock_rec.capture_screenshot.return_value = subscreen
            mock_rec.is_login_screen_present.return_value = False
            mock_rec._is_protected_state.return_value = (False, "NOT_PROTECTED")
            mock_rec.is_modal_container_confirmed.return_value = (False, "")
            mock_rec.find_contextual_close_x.return_value = None
            mock_rec.has_overlay_evidence.return_value = False
            mock_rec.ensure_entry_state.side_effect = [
                (False, EntryState.UNKNOWN),
                (True, EntryState.MAIN_CITY),
            ]
            mock_rec.safe_return_to_target.return_value = (False, EntryState.UNKNOWN, "MAX_STEPS_EXCEEDED")
            mock_rec_cls.return_value = mock_rec

            ok = orchestrator.ensure_entry_ready(mock_adapter, timeout_s=5.0)

        assert ok is True
        assert mock_rec.ensure_entry_state.call_count == 2
        second_call = mock_rec.ensure_entry_state.call_args_list[1]
        assert second_call.kwargs["allow_esc"] is True
        assert second_call.kwargs["allow_task_esc_fallback"] is True
        assert second_call.kwargs["target_state"] == EntryState.MAIN_CITY

    def test_gap2_ensure_entry_ready_suppresses_esc_on_purchase_or_resource_protected_state(self):
        """Hard-protected PURCHASE/RESOURCE confirmation must suppress safe_return_to_target and ESC."""
        orchestrator = ProfileStartupOrchestrator(sleep_fn=lambda _: None)
        mock_adapter = MockDeviceAdapter()
        protected_sc = np.full((652, 400, 3), 120, dtype=np.uint8)

        with patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_rec_cls:
            mock_rec = MagicMock()
            mock_rec.capture_screenshot.return_value = protected_sc
            mock_rec.is_login_screen_present.return_value = False
            mock_rec._is_protected_state.return_value = (True, "PURCHASE_OR_RESOURCE_CONFIRM")
            mock_rec.ensure_entry_state.return_value = (False, EntryState.UNKNOWN)
            mock_rec_cls.return_value = mock_rec

            ok = orchestrator.ensure_entry_ready(mock_adapter, timeout_s=0.05)

        assert ok is False
        mock_rec.safe_return_to_target.assert_not_called()
        # Only allow_esc=False checks were attempted (never allow_esc=True)
        assert mock_rec.ensure_entry_state.call_count >= 1
        assert all(c.kwargs.get("allow_esc") is False for c in mock_rec.ensure_entry_state.call_args_list)

    def test_end_to_end_messy_unknown_subscreen_recovers_to_main_city(self, temp_environment):
        """End-to-end: messy UNKNOWN subscreen -> IN_GAME_OBSTRUCTED -> EntryRecovery -> MAIN_CITY -> COMPLETED."""
        storage, p_service, _, _ = temp_environment
        prof = p_service.create_profile(name="MessySubscreenE2E", device_type="LDPLAYER", device_id="0")

        mock_discovery = MagicMock(spec=DeviceDiscoveryService)
        desc_online = DeviceDescriptor(
            device_id="0",
            device_kind=DeviceKind.LDPLAYER,
            display_name="MessySubscreenE2E",
            serial="emulator-5554",
            instance_index=0,
            is_running=True,
            adb_state="device",
        )
        mock_discovery.discover_ldplayer_instances.return_value = [desc_online]
        mock_discovery._check_adb_state.return_value = "device"

        mock_adapter = MockDeviceAdapter(serial="emulator-5554")
        mock_adapter.shell_responses = {"pidof com.camelgames.aoz.vn": "1234"}
        messy_subscreen = np.full((652, 400, 3), 120, dtype=np.uint8)
        mock_adapter.capture_screenshot = MagicMock(return_value=messy_subscreen)

        orchestrator = ProfileStartupOrchestrator(
            discovery_service=mock_discovery,
            storage=storage,
            profile_service=p_service,
            sleep_fn=lambda _: None,
            poll_interval=0.01,
        )

        with patch.object(orchestrator, "is_game_foreground", return_value=True), \
             patch.object(orchestrator, "check_game_screen_state", return_value="UNKNOWN"), \
             patch("aoz_desktop.runtime.profile_startup_orchestrator.EntryRecovery") as mock_rec_cls:
            mock_rec = MagicMock()
            mock_rec.is_loading_or_splash.return_value = False
            mock_rec._is_protected_state.return_value = (False, "NOT_PROTECTED")
            mock_rec.is_login_screen_present.return_value = False
            mock_rec.capture_screenshot.return_value = messy_subscreen
            mock_rec.is_modal_container_confirmed.return_value = (False, "")
            mock_rec.find_contextual_close_x.return_value = None
            mock_rec.has_overlay_evidence.return_value = False
            mock_rec.ensure_entry_state.side_effect = [
                (False, EntryState.UNKNOWN),
                (True, EntryState.MAIN_CITY),
            ]
            mock_rec.safe_return_to_target.return_value = (False, EntryState.UNKNOWN, "MAX_STEPS_EXCEEDED")
            mock_rec_cls.return_value = mock_rec

            res = orchestrator.orchestrate_startup(profile=prof, adapter=mock_adapter, timeout_s=10.0)

        assert res.success is True
        assert res.stage == "COMPLETED"




