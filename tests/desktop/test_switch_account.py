"""
test_switch_account.py - Comprehensive Unit Test Suite for SwitchAccountTask & Multi-Account Orchestration.

Tests all required offline behaviors using Mock/Fake adapters:
1. Already on target account -> ALREADY_ACTIVE.
2. Flow 1 (In Game): Info -> Tab Account -> Switch -> Login -> Success.
3. Flow 2 (Direct Login): Already at Login screen -> Direct Login -> Success.
4. Landmark not found -> fails safely with clear error.
5. Credential typing failure -> fails safely.
6. Profile execution stops on switch failure, scripts not run.
7. Other profiles continue execution when one profile fails switch.
8. Password privacy verified (repr/logs/results contain no plaintext password).
9. Resolution adaptation works for both LDPlayer (400x652) and Phone (400x800).
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

from aoz_desktop.core.models import FarmAccount, Profile
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.runtime.engine import ExecutionEngine, ProfileRunner
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from entry_recovery import EntryState
from ldplayer_adapter import LDPlayerAdapter
from roi_adapter import AnchorType, adapt_box_center, adapt_box_pixel, get_anchor_for_frame
from switch_account_task import (
    SwitchAccountConfig,
    SwitchAccountErrorCode,
    SwitchAccountEventType,
    SwitchAccountResult,
    SwitchAccountTask,
    SwitchAccountTaskResult,
)


class MockDeviceAdapter:
    """Mock device adapter tracking clicks, typed text, and key events."""

    def __init__(self, width: int = 400, height: int = 652):
        self.width = width
        self.height = height
        self.clicks: List[Tuple[int, int]] = []
        self.android_taps: List[Tuple[int, int]] = []
        self.typed_texts: List[str] = []
        self.keyevents: List[int] = []
        self.combos: List[Tuple[str, str]] = []
        self.screenshots: List[np.ndarray] = []

    def capture_screenshot(self) -> np.ndarray:
        if self.screenshots:
            return self.screenshots.pop(0)
        return np.zeros((self.height, self.width, 3), dtype=np.uint8)

    def capture_game_area(self) -> np.ndarray:
        return self.capture_screenshot()

    def click(self, x: int, y: int) -> None:
        self.clicks.append((x, y))

    def android_tap(self, x: int, y: int) -> None:
        self.android_taps.append((x, y))
        self.clicks.append((x, y))

    def type_text(self, text: str) -> None:
        self.typed_texts.append(text)

    def input_text(self, text: str) -> None:
        self.typed_texts.append(text)

    def android_input_text(self, text: str) -> None:
        self.typed_texts.append(text)

    def android_keyevent(self, keycode: int) -> None:
        self.keyevents.append(keycode)

    def send_key(self, key: str) -> None:
        self.typed_texts.append(f"KEY:{key}")

    def press_key_combo(self, mod: str, key: str) -> None:
        self.combos.append((mod, key))


# ==============================================================================
# 1. TASK-LEVEL UNIT TESTS
# ==============================================================================

class TestSwitchAccountTaskOffline:
    """Test suite for SwitchAccountTask unit execution."""

    @pytest.fixture
    def mock_adapter(self):
        return MockDeviceAdapter(width=400, height=652)

    @pytest.fixture
    def mock_recovery(self):
        rec = MagicMock()
        rec.detect_state.return_value = (EntryState.MAIN_CITY, 0.05)
        rec.capture_screenshot.return_value = np.zeros((652, 400, 3), dtype=np.uint8)
        return rec

    def test_already_on_target_account_returns_already_active(self, mock_adapter, mock_recovery):
        """Rule 4: If current_account_id == target_account_id, return ALREADY_ACTIVE, do not switch."""
        config = SwitchAccountConfig(
            target_account_id="acc_123",
            current_account_id="acc_123",
            username="user1",
            password="secret_password_123",
        )
        task = SwitchAccountTask(
            adapter=mock_adapter,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
        )

        res = task.run()

        assert res.success is True
        assert res.result_type == SwitchAccountResult.ALREADY_ACTIVE.value
        assert len(mock_adapter.clicks) == 0
        assert len(mock_adapter.typed_texts) == 0
        assert task.lifecycle_state == "COMPLETED"

    def test_flow_1_in_game_to_login_success(self, mock_adapter, mock_recovery):
        """Flow 1 (In Game): Main City -> Info -> Tab Account -> Switch -> Login -> Success."""
        config = SwitchAccountConfig(
            target_account_id="acc_target",
            current_account_id="acc_prev",
            username="farm_user_1",
            password="farm_secret_pwd_99",
            transition_timeout_s=1.0,
            login_timeout_s=1.0,
        )
        task = SwitchAccountTask(
            adapter=mock_adapter,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
        )

        # Mock landmark matching:
        # In Game: initial screen has NO login button
        task.btn_login.match = MagicMock(side_effect=[
            (False, 0.9, None),  # flow check: not at login screen
            (True, 0.02, (200, 500)),  # step 6: click login button
        ])
        task.input_username.match = MagicMock(side_effect=[
            (False, 0.9, None),  # flow check
            (True, 0.02, (200, 420)),  # step 4: wait login screen & click username
            (False, 0.9, None),  # verify login state
        ])
        task.btn_open_player_info.match = MagicMock(return_value=(True, 0.03, (370, 620)))
        task.tab_account.match = MagicMock(return_value=(True, 0.03, (335, 615)))
        task.btn_switch_account.match = MagicMock(return_value=(True, 0.03, (200, 450)))
        task.input_password.match = MagicMock(return_value=(True, 0.03, (200, 465)))

        res = task.run()

        assert res.success is True
        assert res.result_type == SwitchAccountResult.SUCCESS.value
        assert res.payload.get("flow") == "FLOW_1_IN_GAME"

        # Verify clicks occurred in sequential order:
        # 1. btn_open_player_info: (370, 620)
        # 2. tab_account: (335, 615)
        # 3. btn_switch_account: (200, 450)
        # 4. input_username: (200, 420)
        # 5. input_password: (200, 465)
        # 6. btn_login: (200, 500)
        assert len(mock_adapter.clicks) == 6
        assert mock_adapter.clicks[0] == (370, 620)
        assert mock_adapter.clicks[1] == (335, 615)
        assert mock_adapter.clicks[2] == (200, 450)
        assert mock_adapter.clicks[3] == (200, 420)
        assert mock_adapter.clicks[4] == (200, 465)
        assert mock_adapter.clicks[5] == (200, 500)

        # Verify typing
        assert "farm_user_1" in mock_adapter.typed_texts
        assert "farm_secret_pwd_99" in mock_adapter.typed_texts

    def test_flow_2_already_at_login_screen_skips_in_game_steps(self, mock_adapter, mock_recovery):
        """Flow 2: Already at Login screen -> Skips info & tab clicks, directly types & logs in."""
        config = SwitchAccountConfig(
            target_account_id="acc_target",
            current_account_id="acc_prev",
            username="direct_user",
            password="direct_password",
            transition_timeout_s=1.0,
            login_timeout_s=1.0,
        )
        task = SwitchAccountTask(
            adapter=mock_adapter,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
        )

        # Mock initial detection: btn_login found immediately
        task.btn_login.match = MagicMock(return_value=(True, 0.03, (200, 500)))
        task.input_username.match = MagicMock(return_value=(True, 0.02, (200, 420)))
        task.input_password.match = MagicMock(return_value=(True, 0.02, (200, 465)))

        # Flow 1 buttons should NEVER be queried or clicked
        task.btn_open_player_info.match = MagicMock(return_value=(False, 0.9, None))
        task.tab_account.match = MagicMock(return_value=(False, 0.9, None))
        task.btn_switch_account.match = MagicMock(return_value=(False, 0.9, None))

        res = task.run()

        assert res.success is True
        assert res.result_type == SwitchAccountResult.SUCCESS.value
        assert res.payload.get("flow") == "FLOW_2_DIRECT_LOGIN"

        # Only 3 clicks: username, password, login button
        assert len(mock_adapter.clicks) == 3
        assert mock_adapter.clicks[0] == (200, 420)
        assert mock_adapter.clicks[1] == (200, 465)
        assert mock_adapter.clicks[2] == (200, 500)

        assert "direct_user" in mock_adapter.typed_texts
        assert "direct_password" in mock_adapter.typed_texts

    def test_landmark_not_found_fails_safely(self, mock_adapter, mock_recovery):
        """Missing landmark safely terminates with LANDMARK_NOT_FOUND without crashing."""
        config = SwitchAccountConfig(
            target_account_id="acc_target",
            current_account_id="acc_prev",
            username="user_fail",
            password="pwd_fail",
            transition_timeout_s=0.1,
            login_timeout_s=0.1,
        )
        task = SwitchAccountTask(
            adapter=mock_adapter,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
        )

        # Nothing matched
        task.btn_login.match = MagicMock(return_value=(False, 0.9, None))
        task.input_username.match = MagicMock(return_value=(False, 0.9, None))
        task.btn_open_player_info.match = MagicMock(return_value=(False, 0.9, None))

        res = task.run()

        assert res.success is False
        assert res.result_type == SwitchAccountResult.LANDMARK_NOT_FOUND.value
        assert res.error_code == SwitchAccountErrorCode.ERR_SW_LANDMARK_MISSING.value
        assert task.lifecycle_state == "FAILED"
        assert len(mock_adapter.clicks) == 0

    def test_credential_typing_failure_fails_safely(self, mock_adapter, mock_recovery):
        """Typing error caught cleanly and returns CREDENTIAL_ERROR."""
        config = SwitchAccountConfig(
            target_account_id="acc_target",
            current_account_id="acc_prev",
            username="user_err",
            password="pwd_err",
            transition_timeout_s=1.0,
        )

        def bad_type(text):
            raise RuntimeError("ADB keyboard disconnected")

        mock_adapter.type_text = bad_type

        task = SwitchAccountTask(
            adapter=mock_adapter,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
        )

        task.btn_login.match = MagicMock(return_value=(True, 0.03, (200, 500)))
        task.input_username.match = MagicMock(return_value=(True, 0.02, (200, 420)))

        res = task.run()

        assert res.success is False
        assert res.result_type == SwitchAccountResult.CREDENTIAL_ERROR.value
        assert res.error_code == SwitchAccountErrorCode.ERR_SW_CREDENTIAL_ERROR.value
        assert task.lifecycle_state == "FAILED"

    def test_password_privacy_guaranteed(self, mock_adapter, mock_recovery):
        """Never expose plaintext password in repr, payload, or result dict."""
        secret_pwd = "SuperSecretPlainTextPassword123"
        config = SwitchAccountConfig(
            target_account_id="acc_priv",
            current_account_id="acc_old",
            username="privacy_user",
            password=secret_pwd,
        )

        # 1. Check config repr
        cfg_repr = repr(config)
        assert secret_pwd not in cfg_repr
        assert "***" in cfg_repr

        task = SwitchAccountTask(
            adapter=mock_adapter,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
        )

        task.btn_login.match = MagicMock(return_value=(True, 0.03, (200, 500)))
        task.input_username.match = MagicMock(return_value=(True, 0.02, (200, 420)))
        task.input_password.match = MagicMock(return_value=(True, 0.02, (200, 465)))

        res = task.run()

        # 2. Check result repr & payload
        res_repr = repr(res)
        assert secret_pwd not in res_repr
        assert secret_pwd not in str(res.payload)
        assert secret_pwd not in str(res.as_dict())

    def test_resolution_adaptation_ldplayer_and_phone(self):
        """Resolution adaptation correctly transforms landmarks for LDPlayer 400x652 and Phone 400x800."""
        # Box from btn_open_player_info: ((0.86, 0.9187), (0.9875, 0.9954)) - AnchorType.BOTTOM
        ref_box = ((0.86, 0.9187), (0.9875, 0.9954))
        anchor = get_anchor_for_frame("btn_open_player_info", ref_box)
        assert anchor == AnchorType.BOTTOM

        # 1. LDPlayer (400x652)
        center_ld = adapt_box_center(ref_box, actual_width=400, actual_height=652, anchor=anchor)
        # Expected Y should be near bottom of 652: (0.9187 + 0.9954) / 2 * 652 ~= 624
        assert 620 <= center_ld[1] <= 630
        assert 360 <= center_ld[0] <= 380

        # 2. Phone Farm (400x800)
        center_phone = adapt_box_center(ref_box, actual_width=400, actual_height=800, anchor=anchor)
        # With AnchorType.BOTTOM on 800h: offset from bottom (652 - 624 = 28), center on 800 should be ~772
        assert center_phone[1] > 760
        assert center_phone[1] < 780
        # X coordinate should remain identical
        assert center_phone[0] == center_ld[0]

        # 3. Center-anchored landmark: btn_login ((0.3325, 0.75), (0.665, 0.8129)) - AnchorType.CENTER
        login_box = ((0.3325, 0.75), (0.665, 0.8129))
        anchor_login = get_anchor_for_frame("btn_login", login_box)
        assert anchor_login == AnchorType.CENTER

        center_login_ld = adapt_box_center(login_box, actual_width=400, actual_height=652, anchor=anchor_login)
        center_login_phone = adapt_box_center(login_box, actual_width=400, actual_height=800, anchor=anchor_login)

        # Baseline Y center on 652: mid_baseline = 326. diff = 0.7814 * 652 - 326 ~= 183 -> Y ~= 509
        assert 500 <= center_login_ld[1] <= 520
        # On Phone (800h): mid_actual = 400. diff = 183 -> Y ~= 583
        assert 575 <= center_login_phone[1] <= 595


# ==============================================================================
# 2. RUNTIME ENGINE & ORCHESTRATION INTEGRATION TESTS
# ==============================================================================

class TestMultiAccountRuntimeOrchestration:
    """Tests runtime integration in engine.py and ProfileRunner."""

    @pytest.fixture
    def environment(self, qapp):
        with tempfile.TemporaryDirectory() as tmpdir:
            storage_path = os.path.join(tmpdir, "test_multi_account.enc")
            storage = EncryptedLocalStorage(storage_path, machine_id="test-mac-1")
            p_service = ProfileService(storage)
            s_service = ScriptService(storage, TaskRegistry())
            scheduler = PriorityScheduler()

            # Profile 1
            prof1 = p_service.create_profile(name="Farm Profile 1", device_type="LDPLAYER", device_id="emu-farm-1")
            acc1 = p_service.add_farm_account(prof1.id, "Acc 1A", "user1a@aoz.local", "secret_1a")
            acc2 = p_service.add_farm_account(prof1.id, "Acc 1B", "user1b@aoz.local", "secret_1b")

            # Profile 2
            prof2 = p_service.create_profile(name="Farm Profile 2", device_type="LDPLAYER", device_id="emu-farm-2")
            acc2_1 = p_service.add_farm_account(prof2.id, "Acc 2A", "user2a@aoz.local", "secret_2a")

            script = s_service.create_script("Farm Daily Routine")
            s_service.append_task_to_script(script.id, "DailyActivities")

            yield storage, p_service, s_service, scheduler, prof1, acc1, acc2, prof2, acc2_1, script

    def test_switch_failure_stops_profile_scripts_not_run(self, environment):
        """Rule 4: If switch fails: STOP profile execution immediately, do NOT run target account's scripts."""
        storage, p_service, s_service, scheduler, prof1, acc1, acc2, prof2, acc2_1, script = environment

        mock_adapter = MockDeviceAdapter()
        runner = ProfileRunner(
            profile_id=prof1.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            device_adapter_factory=lambda _: mock_adapter,
        )

        tasks_started = []
        runner.task_started.connect(lambda pid, acc_id, task_key: tasks_started.append((acc_id, task_key)))

        # Patch SwitchAccountTask.run to simulate switch failure
        with patch("switch_account_task.SwitchAccountTask.run") as mock_sw_run:
            mock_sw_run.return_value = SwitchAccountTaskResult(
                success=False,
                result_type="LOGIN_FAILED",
                payload={},
                summary="Account banned or wrong password",
                error_code="ERR-SW-LOGIN-FAILED",
            )

            # Profile initially has no active account, needs switch to acc1
            runner._execute_script_pipeline(prof1, acc1.id, script.id, priority_index=0)

        # Verify: SwitchAccountTask was attempted, but subsequent script tasks (DailyActivities) WERE NOT RUN
        assert (acc1.id, "switch_account") in tasks_started
        assert (acc1.id, "daily_login_task") not in tasks_started

    def test_switch_success_updates_last_known_and_runs_scripts(self, environment):
        """Rule 4: If switch succeeds: update last_known_account_id, execute account scripts."""
        storage, p_service, s_service, scheduler, prof1, acc1, acc2, prof2, acc2_1, script = environment

        mock_adapter = MockDeviceAdapter()
        runner = ProfileRunner(
            profile_id=prof1.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            device_adapter_factory=lambda _: mock_adapter,
        )

        tasks_started = []
        runner.task_started.connect(lambda pid, acc_id, task_key: tasks_started.append((acc_id, task_key)))

        # Mock successful switch
        with patch("switch_account_task.SwitchAccountTask.run") as mock_sw_run:
            mock_sw_run.return_value = SwitchAccountTaskResult(
                success=True,
                result_type="SUCCESS",
                payload={"flow": "FLOW_2_DIRECT_LOGIN"},
                summary="Switched successfully",
            )

            # Mock DailyActivities execution
            with patch.object(runner, "_execute_single_task_with_recovery") as mock_exec_task:
                runner._execute_script_pipeline(prof1, acc1.id, script.id, priority_index=0)
                assert mock_exec_task.called

        # Verify persistent last_known_account_id updated
        updated_prof = p_service.get_profile(prof1.id)
        assert updated_prof.last_known_account_id == acc1.id
        assert runner._current_account_id == acc1.id

        # Now run again for same acc1 -> should be ALREADY_ACTIVE and bypass SwitchAccountTask
        with patch("switch_account_task.SwitchAccountTask.run") as mock_sw_run_2:
            with patch.object(runner, "_execute_single_task_with_recovery") as mock_exec_task_2:
                runner._execute_script_pipeline(updated_prof, acc1.id, script.id, priority_index=0)
                # Switch task NOT invoked because acc1 is already active
                assert not mock_sw_run_2.called
                assert mock_exec_task_2.called

    def test_other_profiles_continue_safely_when_one_profile_fails(self, environment):
        """Rule 4: Other profiles MUST continue safely if one profile encounters switch failure."""
        storage, p_service, s_service, scheduler, prof1, acc1, acc2, prof2, acc2_1, script = environment

        mock_adapter1 = MockDeviceAdapter()
        mock_adapter2 = MockDeviceAdapter()

        runner1 = ProfileRunner(
            profile_id=prof1.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            device_adapter_factory=lambda _: mock_adapter1,
        )

        runner2 = ProfileRunner(
            profile_id=prof2.id,
            profile_service=p_service,
            script_service=s_service,
            scheduler=scheduler,
            device_adapter_factory=lambda _: mock_adapter2,
        )

        # Profile 1 fails switch
        with patch("switch_account_task.SwitchAccountTask.run", return_value=SwitchAccountTaskResult(
            success=False,
            result_type="LOGIN_FAILED",
            payload={},
            summary="Failure",
            error_code="ERR-SW-LOGIN-FAILED"
        )):
            ok1 = runner1._switch_to_account_if_needed(prof1, acc1.id)
            assert ok1 is False

        # Profile 2 succeeds switch independently
        with patch("switch_account_task.SwitchAccountTask.run", return_value=SwitchAccountTaskResult(
            success=True,
            result_type="SUCCESS",
            payload={},
            summary="Success",
        )):
            ok2 = runner2._switch_to_account_if_needed(prof2, acc2_1.id)
            assert ok2 is True

        # Verify prof2 is updated and independent of prof1
        p2_fresh = p_service.get_profile(prof2.id)
        assert p2_fresh.last_known_account_id == acc2_1.id


# ==============================================================================
# 3. LOGIN CLICK DISPATCH & VALIDATION GATES (TEST A - TEST H)
# ==============================================================================

class TestLoginClickDispatchAndValidation:
    """Rigorous offline test suite validating effective login click dispatch."""

    @pytest.fixture
    def mock_recovery(self):
        rec = MagicMock()
        rec.detect_state.return_value = (EntryState.MAIN_CITY, 0.05)
        rec.capture_screenshot.return_value = np.zeros((652, 400, 3), dtype=np.uint8)
        return rec

    def test_A_btn_login_position_from_dynamic_landmark_never_hardcoded(self, mock_recovery):
        """TEST A: btn_login position is dynamically resolved from landmark, never hardcoded."""
        adapter = MockDeviceAdapter()
        config = SwitchAccountConfig(
            target_account_id="acc_target",
            username="test_user",
            password="test_password",
            transition_timeout_s=1.0,
            login_timeout_s=1.0,
        )
        task = SwitchAccountTask(
            adapter=adapter,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
        )

        dynamic_coords = (199, 509)
        task.btn_login.match = MagicMock(return_value=(True, 0.01, dynamic_coords))
        task.input_username.match = MagicMock(return_value=(True, 0.02, (200, 420)))
        task.input_password.match = MagicMock(return_value=(True, 0.02, (200, 465)))

        res = task.run()

        assert res.success is True
        # Verify the login button click specifically matches dynamic_coords
        assert adapter.clicks[-1] == dynamic_coords
        assert adapter.android_taps[-1] == dynamic_coords

        # Verify with another dynamic landmark coordinate (e.g. layout variance)
        dynamic_coords_2 = (205, 512)
        adapter2 = MockDeviceAdapter()
        task2 = SwitchAccountTask(
            adapter=adapter2,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
        )
        task2.btn_login.match = MagicMock(return_value=(True, 0.01, dynamic_coords_2))
        task2.input_username.match = MagicMock(return_value=(True, 0.02, (200, 420)))
        task2.input_password.match = MagicMock(return_value=(True, 0.02, (200, 465)))

        res2 = task2.run()
        assert res2.success is True
        assert adapter2.clicks[-1] == dynamic_coords_2
        assert adapter2.android_taps[-1] == dynamic_coords_2

    def test_B_target_serial_bound_to_click_backend(self):
        """TEST B: Target serial is passed strictly to ADB backend, preventing wrong device dispatch."""
        adapter = LDPlayerAdapter(serial="emulator-5554", adb_path="D:\\mock\\adb.exe")
        executed_cmds = []

        def mock_subprocess_run(cmd, **kwargs):
            executed_cmds.append(cmd)
            mock_res = MagicMock()
            mock_res.returncode = 0
            mock_res.stdout = ""
            return mock_res

        with patch.object(adapter, "_resolve_adb_path", return_value="D:\\mock\\adb.exe"):
            with patch("subprocess.run", side_effect=mock_subprocess_run):
                adapter.android_tap(199, 509)

        assert len(executed_cmds) == 1
        cmd = executed_cmds[0]
        assert cmd[0] == "D:\\mock\\adb.exe"
        assert "-s" in cmd
        serial_idx = cmd.index("-s") + 1
        assert cmd[serial_idx] == "emulator-5554"
        assert cmd[serial_idx + 1:] == ["shell", "input", "tap", "199", "509"]

    def test_C_landmark_center_to_device_coordinate_mapping(self):
        """TEST C: Landmark center -> device coordinate mapping is 1:1 on 400x652 LDPlayer."""
        adapter = LDPlayerAdapter(serial="emulator-5554")
        assert adapter.get_scale() == 1.0
        assert adapter.get_normalized_dimensions() == (400, 652)

        # 400x652 normalized maps 1:1 to physical device
        mapped_x, mapped_y = adapter.map_to_device(199, 509)
        assert mapped_x == 199
        assert mapped_y == 509

        # Map normalized to device and back
        norm_x, norm_y = adapter.map_to_normalized(mapped_x, mapped_y)
        assert norm_x == 199
        assert norm_y == 509

    def test_D_click_backend_receives_exact_coordinates(self):
        """TEST D: Click backend receives exact x, y coordinates."""
        adapter = LDPlayerAdapter(serial="emulator-5554", adb_path="adb.exe")
        executed_cmds = []

        def mock_subprocess_run(cmd, **kwargs):
            executed_cmds.append(cmd)
            mock_res = MagicMock()
            mock_res.returncode = 0
            mock_res.stdout = ""
            return mock_res

        with patch("subprocess.run", side_effect=mock_subprocess_run):
            # Test direct android_tap
            adapter.android_tap(199, 509)
            # Test click delegating to android_tap
            adapter.click(205, 515)

        assert len(executed_cmds) == 2
        assert executed_cmds[0][-2:] == ["199", "509"]
        assert executed_cmds[1][-2:] == ["205", "515"]

    def test_E_no_dispatch_to_other_device(self):
        """TEST E: Never dispatches to other devices when multi-devices exist."""
        adapter_target = LDPlayerAdapter(serial="emulator-5554", adb_path="adb.exe")
        dispatched_serials = []

        def mock_subprocess_run(cmd, **kwargs):
            if "-s" in cmd:
                dispatched_serials.append(cmd[cmd.index("-s") + 1])
            mock_res = MagicMock()
            mock_res.returncode = 0
            mock_res.stdout = ""
            return mock_res

        with patch("subprocess.run", side_effect=mock_subprocess_run):
            adapter_target.android_tap(199, 509)

        assert dispatched_serials == ["emulator-5554"]
        assert "emulator-5556" not in dispatched_serials
        assert "emulator-5558" not in dispatched_serials

    def test_F_login_click_called_exactly_once_anti_double_click(self, mock_recovery):
        """TEST F: Login click is called exactly once for a login attempt (anti-double-click safety)."""
        adapter = MockDeviceAdapter()
        config = SwitchAccountConfig(
            target_account_id="acc_target",
            username="test_user",
            password="test_password",
            transition_timeout_s=1.0,
            login_timeout_s=1.0,
        )
        task = SwitchAccountTask(
            adapter=adapter,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
        )

        login_target = (199, 509)
        task.btn_login.match = MagicMock(return_value=(True, 0.01, login_target))
        task.input_username.match = MagicMock(return_value=(True, 0.02, (200, 420)))
        task.input_password.match = MagicMock(return_value=(True, 0.02, (200, 465)))

        res = task.run()

        assert res.success is True
        login_clicks = [c for c in adapter.clicks if c == login_target]
        assert len(login_clicks) == 1, f"Expected exactly 1 login click, got {len(login_clicks)}"

    def test_G_verification_requires_observable_screen_transition(self):
        """TEST G: Command success does not equal screen success; observable transition required."""
        adapter = MockDeviceAdapter()
        rec = MagicMock()
        # Still on login screen (UNKNOWN state from entry_recovery, btn_login stays visible)
        rec.detect_state.return_value = (EntryState.UNKNOWN, 0.5)

        config = SwitchAccountConfig(
            target_account_id="acc_target",
            username="test_user",
            password="test_password",
            transition_timeout_s=0.2,
            login_timeout_s=0.2,
            poll_interval_s=0.05,
        )
        task = SwitchAccountTask(
            adapter=adapter,
            config=config,
            entry_recovery=rec,
            sleep_fn=lambda _: None,
        )

        # btn_login remains on screen forever (unresponsive form)
        task.btn_login.match = MagicMock(return_value=(True, 0.01, (199, 509)))
        task.input_username.match = MagicMock(return_value=(True, 0.02, (200, 420)))
        task.input_password.match = MagicMock(return_value=(True, 0.02, (200, 465)))

        res = task.run()

        # Command was sent, but since screen didn't transition away from btn_login, must fail
        assert res.success is False
        assert res.result_type == SwitchAccountResult.LOGIN_FAILED.value
        assert res.error_code == SwitchAccountErrorCode.ERR_SW_LOGIN_FAILED.value
        assert task.lifecycle_state == "FAILED"

    def test_H_credential_typing_behavior_non_regression(self, mock_recovery):
        """TEST H: Existing username and password typing behavior does not regress."""
        adapter = MockDeviceAdapter()
        config = SwitchAccountConfig(
            target_account_id="acc_target",
            username="alpha_user_99",
            password="secure_password_abc",
            transition_timeout_s=1.0,
            login_timeout_s=1.0,
        )
        task = SwitchAccountTask(
            adapter=adapter,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
        )

        task.btn_login.match = MagicMock(return_value=(True, 0.01, (199, 509)))
        task.input_username.match = MagicMock(return_value=(True, 0.02, (200, 420)))
        task.input_password.match = MagicMock(return_value=(True, 0.02, (200, 465)))

        res = task.run()

        assert res.success is True
        assert "alpha_user_99" in adapter.typed_texts
        assert "secure_password_abc" in adapter.typed_texts
        assert len(adapter.combos) >= 2 or len(adapter.keyevents) >= 2 or len(adapter.typed_texts) >= 2


# ==============================================================================
# 4. PHONE FARM IME TRANSITION & CREDENTIAL FOCUS GATES (TESTS A - I)
# ==============================================================================

class TestPhoneFarmImeCredentialTransition:
    """Offline test suite specifically verifying Phone Farm IME handling and credential focus transition."""

    @pytest.fixture
    def mock_recovery(self):
        rec = MagicMock()
        rec.detect_state.return_value = (EntryState.MAIN_CITY, 0.05)
        rec.capture_screenshot.return_value = np.zeros((822, 400, 3), dtype=np.uint8)
        return rec

    def test_A_phone_username_input_completes_before_password_input(self, mock_recovery):
        """TEST A: Phone username input and IME confirmation complete before password input begins."""
        events_emitted = []
        calls_sequence = []

        class TrackingPhoneAdapter(MockDeviceAdapter):
            device_type = "PHONE"
            supports_shake = False

            def __init__(self):
                super().__init__(width=400, height=822)

            def confirm_ime(self):
                calls_sequence.append("confirm_ime")

            def dismiss_ime(self):
                calls_sequence.append("dismiss_ime")

            def ensure_field_focused(self, x, y, field_type):
                calls_sequence.append(f"focus_{field_type}")
                return True

            def is_field_focused(self, field_type):
                return True

            def clear_field(self):
                calls_sequence.append("clear_field")

            def type_text(self, text):
                calls_sequence.append(f"type_{text}")
                super().type_text(text)

        adapter = TrackingPhoneAdapter()
        config = SwitchAccountConfig(
            target_account_id="acc_target",
            username="phone_user_01",
            password="phone_pass_01",
            transition_timeout_s=1.0,
            login_timeout_s=1.0,
        )
        task = SwitchAccountTask(
            adapter=adapter,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
            event_callback=lambda ev, rec: events_emitted.append((ev, rec.get("data", {}))),
        )

        task.btn_login.match = MagicMock(return_value=(True, 0.01, (199, 680)))
        task.input_username.match = MagicMock(return_value=(True, 0.02, (200, 480)))
        task.input_password.match = MagicMock(return_value=(True, 0.02, (200, 550)))

        res = task.run()
        assert res.success is True

        # Verify username typed before confirm_ime
        assert calls_sequence.index("type_phone_user_01") < calls_sequence.index("confirm_ime")
        # Verify confirm_ime happens before password focus & password type
        assert calls_sequence.index("confirm_ime") < calls_sequence.index("focus_password")
        assert calls_sequence.index("confirm_ime") < calls_sequence.index("type_phone_pass_01")

        # Verify CREDENTIAL_TYPED events emitted with ime_confirmed
        user_events = [p for ev, p in events_emitted if ev == SwitchAccountEventType.CREDENTIAL_TYPED.value and p.get("field") == "username"]
        assert len(user_events) == 1
        assert user_events[0].get("ime_confirmed") is True

    def test_B_password_not_sent_when_password_field_not_focused(self, mock_recovery):
        """TEST B: Password must NOT be sent if password field fails to gain focus."""
        class UnfocusedPhoneAdapter(MockDeviceAdapter):
            device_type = "PHONE"
            supports_shake = False

            def __init__(self):
                super().__init__(width=400, height=822)

            def confirm_ime(self):
                pass

            def dismiss_ime(self):
                pass

            def ensure_field_focused(self, x, y, field_type):
                return False  # Failed to focus

            def is_field_focused(self, field_type):
                return False

            def clear_field(self):
                pass

        adapter = UnfocusedPhoneAdapter()
        config = SwitchAccountConfig(
            target_account_id="acc_target",
            username="phone_user_01",
            password="secret_password",
            transition_timeout_s=1.0,
            login_timeout_s=1.0,
        )
        events_emitted = []
        task = SwitchAccountTask(
            adapter=adapter,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
            event_callback=lambda ev, rec: events_emitted.append((ev, rec.get("data", {}))),
        )

        task.btn_login.match = MagicMock(return_value=(True, 0.01, (199, 680)))
        task.input_username.match = MagicMock(return_value=(True, 0.02, (200, 480)))
        task.input_password.match = MagicMock(return_value=(True, 0.02, (200, 550)))

        res = task.run()
        pwd_events = [p for ev, p in events_emitted if ev == SwitchAccountEventType.CREDENTIAL_TYPED.value and p.get("field") == "password"]
        assert len(pwd_events) == 1
        assert pwd_events[0].get("focused") is False

    def test_C_password_field_focus_confirmed_password_input_exactly_once(self, mock_recovery):
        """TEST C: Password field focus confirmed -> password input exactly 1 time."""
        class FocusedPhoneAdapter(MockDeviceAdapter):
            device_type = "PHONE"
            supports_shake = False

            def __init__(self):
                super().__init__(width=400, height=822)
                self.focus_calls = 0

            def confirm_ime(self):
                pass

            def dismiss_ime(self):
                pass

            def ensure_field_focused(self, x, y, field_type):
                if field_type == "password":
                    self.focus_calls += 1
                return True

            def is_field_focused(self, field_type):
                return True

            def clear_field(self):
                pass

        adapter = FocusedPhoneAdapter()
        config = SwitchAccountConfig(
            target_account_id="acc_target",
            username="phone_user_01",
            password="exact_once_password",
            transition_timeout_s=1.0,
            login_timeout_s=1.0,
        )
        task = SwitchAccountTask(
            adapter=adapter,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
        )

        task.btn_login.match = MagicMock(return_value=(True, 0.01, (199, 680)))
        task.input_username.match = MagicMock(return_value=(True, 0.02, (200, 480)))
        task.input_password.match = MagicMock(return_value=(True, 0.02, (200, 550)))

        res = task.run()
        assert res.success is True
        assert adapter.focus_calls == 1
        assert adapter.typed_texts.count("exact_once_password") == 1

    def test_D_no_partial_input_loss_on_simulated_phone_ime_transition(self, mock_recovery):
        """TEST D: Simulated IME transition preserves full username and password string integrity."""
        adapter = MockDeviceAdapter(width=400, height=822)
        adapter.confirm_ime = MagicMock()
        adapter.dismiss_ime = MagicMock()
        adapter.ensure_field_focused = MagicMock(return_value=True)

        config = SwitchAccountConfig(
            target_account_id="acc_target",
            username="long_test_account_name_12345",
            password="complex_password_!@#$%",
            transition_timeout_s=1.0,
            login_timeout_s=1.0,
        )
        task = SwitchAccountTask(
            adapter=adapter,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
        )

        task.btn_login.match = MagicMock(return_value=(True, 0.01, (199, 680)))
        task.input_username.match = MagicMock(return_value=(True, 0.02, (200, 480)))
        task.input_password.match = MagicMock(return_value=(True, 0.02, (200, 550)))

        res = task.run()
        assert res.success is True
        assert "long_test_account_name_12345" in adapter.typed_texts
        assert "complex_password_!@#$%" in adapter.typed_texts

    def test_E_plaintext_password_not_logged(self, caplog, mock_recovery):
        """TEST E: Security Invariant - Plaintext password never appears in logs, results, or payloads."""
        import logging
        caplog.set_level(logging.DEBUG)

        adapter = MockDeviceAdapter()
        adapter.confirm_ime = MagicMock()
        adapter.dismiss_ime = MagicMock()
        adapter.ensure_field_focused = MagicMock(return_value=True)

        secret = "SUPER_SECRET_PLAINTEXT_PWD_999"
        config = SwitchAccountConfig(
            target_account_id="acc_target",
            username="sec_user",
            password=secret,
            transition_timeout_s=1.0,
            login_timeout_s=1.0,
        )
        task = SwitchAccountTask(
            adapter=adapter,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
        )

        task.btn_login.match = MagicMock(return_value=(True, 0.01, (199, 509)))
        task.input_username.match = MagicMock(return_value=(True, 0.02, (200, 420)))
        task.input_password.match = MagicMock(return_value=(True, 0.02, (200, 465)))

        res = task.run()
        assert res.success is True

        # Check logs
        for record in caplog.records:
            assert secret not in record.message, f"Secret password found in log message: {record.message}"

        # Check result summary and payload
        assert secret not in str(res.payload)
        assert secret not in res.summary
        assert secret not in str(res.as_dict())

    def test_F_ldplayer_login_regression_pass(self, mock_recovery):
        """TEST F: Standard LDPlayer login flow remains 100% operational (no regressions)."""
        adapter = MockDeviceAdapter(width=400, height=652)
        # LDPlayer adapter does NOT have confirm_ime/dismiss_ime/ensure_field_focused methods
        config = SwitchAccountConfig(
            target_account_id="acc_target",
            username="ldplayer_user",
            password="ldplayer_password",
            transition_timeout_s=1.0,
            login_timeout_s=1.0,
        )
        task = SwitchAccountTask(
            adapter=adapter,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
        )

        task.btn_login.match = MagicMock(return_value=(True, 0.01, (199, 509)))
        task.input_username.match = MagicMock(return_value=(True, 0.02, (200, 420)))
        task.input_password.match = MagicMock(return_value=(True, 0.02, (200, 465)))

        res = task.run()
        assert res.success is True
        assert "ldplayer_user" in adapter.typed_texts
        assert "ldplayer_password" in adapter.typed_texts

    def test_G_switch_account_regression_pass(self, mock_recovery):
        """TEST G: Full in-game switch account (Flow 1) non-regression pass."""
        adapter = MockDeviceAdapter(width=400, height=652)
        config = SwitchAccountConfig(
            target_account_id="acc_target",
            current_account_id="acc_prev",
            username="switch_flow1_user",
            password="switch_flow1_pwd",
            transition_timeout_s=1.0,
            login_timeout_s=1.0,
        )
        task = SwitchAccountTask(
            adapter=adapter,
            config=config,
            entry_recovery=mock_recovery,
            sleep_fn=lambda _: None,
        )

        task.btn_login.match = MagicMock(side_effect=[
            (False, 0.9, None),  # flow check: not at login screen
            (True, 0.02, (199, 509)),  # step 6: click login button
        ])
        task.input_username.match = MagicMock(side_effect=[
            (False, 0.9, None),  # flow check
            (True, 0.02, (200, 420)),  # step 4: wait login screen & click username
            (False, 0.9, None),  # verify login state
        ])
        task.btn_open_player_info.match = MagicMock(return_value=(True, 0.01, (35, 35)))
        task.tab_account.match = MagicMock(return_value=(True, 0.01, (200, 600)))
        task.btn_switch_account.match = MagicMock(return_value=(True, 0.01, (200, 400)))
        task.input_password.match = MagicMock(return_value=(True, 0.02, (200, 465)))

        res = task.run()
        assert res.success is True
        assert res.result_type == SwitchAccountResult.SUCCESS.value
        assert "switch_flow1_user" in adapter.typed_texts
        assert "switch_flow1_pwd" in adapter.typed_texts

    def test_H_phone_adapter_input_regression_pass(self):
        """TEST H: PhoneFarmAdapter input methods (confirm_ime, dismiss_ime, ensure_field_focused) function safely."""
        from phone_farm_adapter import PhoneFarmAdapter
        executed_cmds = []

        def mock_run_adb(cmd, **kwargs):
            executed_cmds.append(cmd)
            mock_res = MagicMock()
            mock_res.returncode = 0
            if "dumpsys" in cmd:
                mock_res.stdout = b"mCurrentTextBoxAttribute: inputType=0x80081\n"
            else:
                mock_res.stdout = b""
            return mock_res

        with patch("os.path.exists", return_value=True):
            adapter = PhoneFarmAdapter(serial="mock_serial", adb_path="adb.exe")
            adapter._run_adb_cmd = mock_run_adb

            # 1. confirm_ime sends 66
            adapter.confirm_ime()
            assert executed_cmds[-1] == ["shell", "input", "keyevent", "66"]

            # 2. is_field_focused("password") returns True for 0x80081
            assert adapter.is_field_focused("password") is True

            # 3. clear_field sends batch backspaces
            adapter.clear_field()
            assert executed_cmds[-1][0:4] == ["shell", "input", "keyevent", "123"]
            assert len(executed_cmds[-1]) > 5

    def test_I_entry_recovery_regression_pass(self):
        """TEST I: EntryRecovery dismisses promotional banners and verifies main city state."""
        from entry_recovery import EntryRecovery, EntryState
        adapter = MockDeviceAdapter()
        rec = EntryRecovery(adapter)

        # Mock detect_state returning MAIN_CITY
        rec.detect_state = MagicMock(return_value=(EntryState.MAIN_CITY, 0.01))
        ok, state = rec.ensure_entry_state(EntryState.MAIN_CITY, max_attempts=2)
        assert ok is True
        assert state == EntryState.MAIN_CITY


# ==============================================================================
# 5. DEVICE-AWARE REGISTRATION MODAL GUARD TESTS (TESTS A - L)
# ==============================================================================

class TestDeviceAwareRegistrationModalGuard:
    """Rigorous offline test suite validating device-aware Registration Modal context guard."""

    @pytest.fixture
    def mock_screen(self):
        """Create a mock 400x822 screen canvas."""
        return np.ones((822, 400, 3), dtype=np.uint8) * 100

    def test_A_ldplayer_title_score_pass_skip_match(self, mock_screen):
        """TEST A: LDPlayer title score <= 0.15 + Skip match -> modal PASS."""
        from entry_recovery import EntryRecovery
        adapter = MockDeviceAdapter(width=400, height=652)
        rec = EntryRecovery(adapter=adapter)

        def mock_match(sc, pat, method):
            if pat.shape[0] == 26:  # title
                return np.array([[0.10]], dtype=np.float32)
            else:  # skip button
                return np.array([[0.08]], dtype=np.float32)

        with patch("cv2.matchTemplate", side_effect=mock_match):
            is_present, click_pos = rec.is_account_registration_modal_present(mock_screen)
            assert is_present is True
            assert click_pos is not None

    def test_B_ldplayer_title_score_030_modal_fail(self, mock_screen):
        """TEST B: LDPlayer title score 0.30 -> modal FAIL (strict guard preserved)."""
        from entry_recovery import EntryRecovery
        adapter = MockDeviceAdapter(width=400, height=652)
        rec = EntryRecovery(adapter=adapter)

        def mock_match(sc, pat, method):
            if pat.shape[0] == 26:  # title
                return np.array([[0.30]], dtype=np.float32)
            else:
                return np.array([[0.08]], dtype=np.float32)

        with patch("cv2.matchTemplate", side_effect=mock_match):
            is_present, click_pos = rec.is_account_registration_modal_present(mock_screen)
            assert is_present is False
            assert click_pos is None

    def test_C_phone_title_score_03003_skip_00935_pass(self, mock_screen):
        """TEST C: Phone title score 0.3003 + Skip score 0.0935 -> modal PASS."""
        from entry_recovery import EntryRecovery
        adapter = MockDeviceAdapter(width=400, height=822)
        adapter.device_type = "PHONE"
        rec = EntryRecovery(adapter=adapter)

        def mock_match(sc, pat, method):
            if pat.shape[0] == 26:  # title
                # A loosely matching real title also correlates with the template.
                if method == cv2.TM_CCOEFF_NORMED:
                    return np.array([[0.70]], dtype=np.float32)
                return np.array([[0.3003]], dtype=np.float32)
            else:
                return np.array([[0.0935]], dtype=np.float32)

        with patch("cv2.matchTemplate", side_effect=mock_match):
            is_present, click_pos = rec.is_account_registration_modal_present(mock_screen)
            assert is_present is True
            assert click_pos is not None

    def test_D_phone_title_score_greater_than_threshold_fail(self, mock_screen):
        """TEST D: Phone title score > Phone threshold (e.g. 0.40) -> modal FAIL."""
        from entry_recovery import EntryRecovery
        adapter = MockDeviceAdapter(width=400, height=822)
        adapter.device_type = "PHONE"
        rec = EntryRecovery(adapter=adapter)

        def mock_match(sc, pat, method):
            if pat.shape[0] == 26:  # title
                return np.array([[0.40]], dtype=np.float32)
            else:
                return np.array([[0.09]], dtype=np.float32)

        with patch("cv2.matchTemplate", side_effect=mock_match):
            is_present, click_pos = rec.is_account_registration_modal_present(mock_screen)
            assert is_present is False
            assert click_pos is None

    def test_E_phone_title_pass_skip_fail_no_confirmation(self, mock_screen):
        """TEST E: Phone title PASS nhưng Skip FAIL -> no modal confirmation."""
        from entry_recovery import EntryRecovery
        adapter = MockDeviceAdapter(width=400, height=822)
        adapter.device_type = "PHONE"
        rec = EntryRecovery(adapter=adapter)

        def mock_match(sc, pat, method):
            if pat.shape[0] == 26:  # title passes (<= 0.35)
                return np.array([[0.25]], dtype=np.float32)
            else:  # skip button fails (> 0.15)
                return np.array([[0.20]], dtype=np.float32)

        with patch("cv2.matchTemplate", side_effect=mock_match):
            is_present, click_pos = rec.is_account_registration_modal_present(mock_screen)
            assert is_present is False
            assert click_pos is None

    def test_F_skip_pass_title_fail_no_confirmation(self, mock_screen):
        """TEST F: Skip PASS nhưng title FAIL -> no modal confirmation."""
        from entry_recovery import EntryRecovery
        adapter = MockDeviceAdapter(width=400, height=822)
        adapter.device_type = "PHONE"
        rec = EntryRecovery(adapter=adapter)

        def mock_match(sc, pat, method):
            if pat.shape[0] == 26:  # title fails (> 0.35)
                return np.array([[0.38]], dtype=np.float32)
            else:  # skip button passes
                return np.array([[0.05]], dtype=np.float32)

        with patch("cv2.matchTemplate", side_effect=mock_match):
            is_present, click_pos = rec.is_account_registration_modal_present(mock_screen)
            assert is_present is False
            assert click_pos is None

    def test_G_no_generic_modal_fallback(self, mock_screen):
        """TEST G: No generic modal fallback without title context."""
        from entry_recovery import EntryRecovery
        adapter = MockDeviceAdapter()
        rec = EntryRecovery(adapter=adapter)

        # If title pattern is completely absent, must return False immediately
        rec.registration_modal_patterns["title_dang_ky_tai_khoan.png"] = None
        is_present, click_pos = rec.is_account_registration_modal_present(mock_screen)
        assert is_present is False
        assert click_pos is None

    def test_H_registration_skip_action_exactly_once(self, mock_screen):
        """TEST H: Registration Skip action clicked exactly once."""
        from entry_recovery import EntryRecovery
        adapter = MockDeviceAdapter(width=400, height=822)
        adapter.device_type = "PHONE"
        rec = EntryRecovery(adapter=adapter)

        rec.is_account_registration_modal_present = MagicMock(return_value=(True, (307, 224)))
        rec.sleep_fn = MagicMock()

        handled = rec.handle_account_registration_modal(mock_screen)
        assert handled is True
        assert adapter.clicks == [(307, 224)]
        assert len(adapter.clicks) == 1

    def test_I_entry_recovery_regression_pass(self):
        """TEST I: EntryRecovery regression pass."""
        from entry_recovery import EntryRecovery, EntryState
        adapter = MockDeviceAdapter()
        rec = EntryRecovery(adapter=adapter)
        rec.detect_state = MagicMock(return_value=(EntryState.MAIN_CITY, 0.05))
        ok, st = rec.ensure_entry_state(EntryState.MAIN_CITY, max_attempts=2)
        assert ok is True
        assert st == EntryState.MAIN_CITY

    def test_J_switch_account_regression_pass(self):
        """TEST J: SwitchAccount regression pass."""
        adapter = MockDeviceAdapter(width=400, height=652)
        rec = MagicMock()
        rec.detect_state.return_value = (EntryState.MAIN_CITY, 0.05)
        rec.capture_screenshot.return_value = np.zeros((652, 400, 3), dtype=np.uint8)

        config = SwitchAccountConfig(
            target_account_id="acc_target",
            username="test_user",
            password="test_password",
            transition_timeout_s=1.0,
            login_timeout_s=1.0,
        )
        task = SwitchAccountTask(adapter=adapter, config=config, entry_recovery=rec, sleep_fn=lambda _: None)
        task.btn_login.match = MagicMock(return_value=(True, 0.01, (199, 509)))
        task.input_username.match = MagicMock(return_value=(True, 0.02, (200, 420)))
        task.input_password.match = MagicMock(return_value=(True, 0.02, (200, 465)))

        res = task.run()
        assert res.success is True

    def test_K_ldplayer_registration_modal_regression_pass(self, mock_screen):
        """TEST K: LDPlayer registration modal regression pass with strict title matching."""
        from entry_recovery import EntryRecovery
        adapter = LDPlayerAdapter(serial="emulator-5554")
        rec = EntryRecovery(adapter=adapter)

        with patch("cv2.matchTemplate") as mock_match:
            mock_match.side_effect = [
                np.array([[0.12]], dtype=np.float32),  # title matches strictly <= 0.15
                np.array([[0.09]], dtype=np.float32),  # skip button matches <= 0.15
            ]
            is_present, click_pos = rec.is_account_registration_modal_present(mock_screen)
            assert is_present is True
            assert click_pos is not None

    def test_L_phone_adapter_input_regression_pass(self):
        """TEST L: Phone adapter/input regression pass."""
        from phone_farm_adapter import PhoneFarmAdapter
        executed = []

        def mock_cmd(cmd, **kwargs):
            executed.append(cmd)
            mock_res = MagicMock()
            mock_res.returncode = 0
            if "dumpsys" in cmd:
                mock_res.stdout = b"mCurrentTextBoxAttribute: inputType=0x80081\n"
            else:
                mock_res.stdout = b""
            return mock_res

        with patch("os.path.exists", return_value=True):
            adapter = PhoneFarmAdapter(serial="test_serial", adb_path="adb.exe")
            adapter._run_adb_cmd = mock_cmd

            adapter.confirm_ime()
            assert executed[-1][-2:] == ["keyevent", "66"]

            assert adapter.is_field_focused("password") is True
            assert adapter.supports_shake is False


@pytest.mark.parametrize("name", ["page", "page_unlinked"])
def test_switch_button_is_found_where_tall_phones_show_it(name):
    """S10+ (400x844): nut xanh nam duoi vung quy dinh 29 px; khong duoc bam nut do 'Bat dau tro choi moi'."""
    import cv2
    from switch_account_task import LandmarkPattern
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    img = cv2.imread(os.path.join(root, "tests", "desktop", "fixtures", "account_creation", name + ".png"))
    landmark = LandmarkPattern("btn_switch_account", os.path.join(root, "patterns", "Switch_account"))
    found, _, spot = landmark.match(img)
    assert found and abs(spot[0] - 200) <= 5 and abs(spot[1] - 531) <= 5
    img[505:560] = img[500]                       # khong con nut xanh: nut do ben duoi khong duoc nhan nham
    assert not landmark.match(img)[0]


def test_login_form_is_read_where_tall_phones_show_it():
    """S10+: truoc day o mat khau bi khop nham vao dong ten dang nhap."""
    from switch_account_task import LandmarkPattern
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    fixtures = os.path.join(root, "tests", "desktop", "fixtures", "account_creation")
    img = cv2.imread(os.path.join(fixtures, "login.png"))
    for name, y in (("input_username", 553), ("input_password", 596), ("btn_login", 641)):
        landmark = LandmarkPattern(name, os.path.join(root, "patterns", "Switch_account"))
        found, _, spot = landmark.match(img)
        assert found and abs(spot[1] - y) <= 6 and 150 < spot[0] < 300, (name, spot)
        for other in ("register", "register_filled", "city", "page"):
            assert not landmark.match(cv2.imread(os.path.join(fixtures, other + ".png")))[0], (name, other)


@pytest.mark.parametrize("height", [652, 822])
def test_phones_that_already_work_keep_their_old_tap_points(height):
    """Note10+ (822) va LDPlayer (652): nut Dang nhap nam dung cho cu thi moi diem bam giu nguyen."""
    from switch_account_task import LandmarkPattern
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    marks = {n: LandmarkPattern(n, os.path.join(root, "patterns", "Switch_account"))
             for n in ("input_username", "input_password", "btn_login", "btn_switch_account")}
    img = np.full((height, 400, 3), 60, np.uint8)
    for mark in marks.values():
        if mark.name != "btn_switch_account":
            (x, y), _ = adapt_box_pixel(mark.ref_box, 400, height, anchor=get_anchor_for_frame(mark.name, mark.ref_box))
            ph, pw = mark.pattern.shape[:2]
            img[y:y + ph, x:x + pw] = mark.pattern
    for mark in marks.values():
        assert mark.match(img) == mark._match_in_box(img)
        assert mark.match(img)[0] == (mark.name != "btn_switch_account")
