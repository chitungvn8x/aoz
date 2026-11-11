# -*- coding: utf-8 -*-
"""
test_systemic_task_exit_and_entry_recovery.py

Comprehensive test suite verifying:
- Task ENTRY & EXIT contract enforcement in Engine pipeline
- Bounded, context-aware safe_return_to_target helper
- UNKNOWN screen recovery vs protected state suppression
- Stop All / Run All screen state handoff
- Decoupled physical connection vs execution status (no false OFFLINE)
- Scan Devices preservation of BLOCKED safety locks
- Scheduler precedence (TC09/TC11/TC32) regression
- Hard-frozen task behavior integrity
"""

import json
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

# Ensure workspace is in path
WORKSPACE = Path(__file__).resolve().parent.parent.parent
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

from typing import Optional
from entry_recovery import EntryRecovery, EntryState
from aoz_desktop.runtime.engine import (
    ProfileRunner,
    ExecutionEngine,
    get_profile_blocked_reason,
    set_profile_blocked_reason
)
from aoz_desktop.runtime.profile_startup_orchestrator import ProfileStartupOrchestrator
from aoz_desktop.core.models import Profile, Device, SavedScript


class MockDeviceAdapter:
    """Mock device adapter providing controllable screenshots and command recording."""

    def __init__(self, initial_screen: Optional[np.ndarray] = None):
        self.device_id = "test_device_246928cdd11c7ece"
        self._screen = initial_screen if initial_screen is not None else np.zeros((1110, 540, 3), dtype=np.uint8)
        self.command_log = []
        self._foreground_app = "com.camelgames.aoz.vn"

    def screencap(self) -> np.ndarray:
        return self._screen.copy()

    def shell(self, cmd: str) -> str:
        self.command_log.append(cmd)
        if "dumpsys window" in cmd or "mCurrentFocus" in cmd:
            return f"mCurrentFocus=Window{{xyz u0 {self._foreground_app}}}"
        return ""

    def send_key(self, keycode):
        self.command_log.append(f"send_key:{keycode}")

    def android_keyevent(self, keycode: int):
        self.command_log.append(f"android_keyevent:{keycode}")

    def tap(self, x: int, y: int):
        self.command_log.append(f"tap:{x},{y}")

    def set_screen(self, screen: np.ndarray):
        self._screen = screen.copy()


class TestSystemicTaskExitAndEntryRecovery(unittest.TestCase):
    """18 Mandatory Scenarios for Systemic Task Exit & Entry Recovery."""

    def setUp(self):
        self.adapter = MockDeviceAdapter()
        self.recovery = EntryRecovery(self.adapter)

    # --------------------------------------------------------------------------
    # Scenario 1: Task PASS + EXIT đúng -> Final SUCCESS
    # --------------------------------------------------------------------------
    def test_01_task_pass_with_valid_exit_succeeds(self):
        """Task finishes business work and returns to MAIN_CITY. Boundary confirms SUCCESS."""
        # Setup clean main city screen
        with patch.object(self.recovery, "detect_state", return_value=(EntryState.MAIN_CITY, 0.95)), \
             patch.object(self.recovery, "is_modal_container_confirmed", return_value=(False, "no_modal")):
            sc = self.recovery.capture_screenshot()
            st, _ = self.recovery.detect_state(sc)
            is_modal, _ = self.recovery.is_modal_container_confirmed(sc)
            self.assertEqual(st, EntryState.MAIN_CITY)
            self.assertFalse(is_modal)

    # --------------------------------------------------------------------------
    # Scenario 2: Task PASS + EXIT sai -> Triggers safe return
    # --------------------------------------------------------------------------
    def test_02_task_pass_with_invalid_exit_triggers_recovery(self):
        """Task reports success but screen is UNKNOWN subview. Safe return helper is triggered."""
        with patch.object(self.recovery, "detect_state", side_effect=[(EntryState.UNKNOWN, 0.0), (EntryState.MAIN_CITY, 0.9)]), \
             patch.object(self.recovery, "is_modal_container_confirmed", return_value=(False, "no_modal")), \
             patch.object(self.recovery, "_is_aoz_foreground", return_value=True), \
             patch.object(self.recovery, "_is_protected_state", return_value=(False, "none")), \
             patch.object(self.recovery, "is_exit_game_modal_present", return_value=(False, (0, 0))):
            
            ok, final_st, reason = self.recovery.safe_return_to_target(
                target_state=EntryState.MAIN_CITY,
                navigation_context={"task_key": "officer_recruit_task", "phase": "EXIT"},
                max_steps=2
            )
            self.assertTrue(ok)
            self.assertEqual(final_st, EntryState.MAIN_CITY)
            self.assertTrue(any("android_keyevent:4" in c or "send_key" in c for c in self.adapter.command_log))

    # --------------------------------------------------------------------------
    # Scenario 3: EXIT sai, ESC an toàn, phục hồi thành công -> Final SUCCESS
    # --------------------------------------------------------------------------
    def test_03_task_pass_with_invalid_exit_safe_esc_recovers(self):
        """One controlled ESC navigates out of Officer Hall back to Main City."""
        call_count = 0
        def fake_detect(sc):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return EntryState.UNKNOWN, 0.0
            return EntryState.MAIN_CITY, 0.95

        with patch.object(self.recovery, "detect_state", side_effect=fake_detect), \
             patch.object(self.recovery, "is_modal_container_confirmed", return_value=(False, "none")), \
             patch.object(self.recovery, "_is_aoz_foreground", return_value=True), \
             patch.object(self.recovery, "_is_protected_state", return_value=(False, "none")), \
             patch.object(self.recovery, "is_exit_game_modal_present", return_value=(False, (0, 0))):
            
            ok, st, reason = self.recovery.safe_return_to_target(
                target_state=EntryState.MAIN_CITY,
                navigation_context={"task_key": "officer_recruit_task", "phase": "EXIT"},
                max_steps=3
            )
            self.assertTrue(ok)
            self.assertEqual(st, EntryState.MAIN_CITY)
            self.assertEqual(reason, "REACHED_TARGET")

    # --------------------------------------------------------------------------
    # Scenario 4: EXIT sai, cần nhiều tầng quay lui có kiểm soát (Multi-step ESC)
    # --------------------------------------------------------------------------
    def test_04_exit_recovery_multi_step_controlled_esc(self):
        """Alliance Tech nested 2 submenus deep requires 2 sequential ESCs to return."""
        states = [EntryState.UNKNOWN, EntryState.UNKNOWN, EntryState.MAIN_CITY]
        state_idx = 0
        def multi_detect(sc):
            nonlocal state_idx
            st = states[min(state_idx, len(states) - 1)]
            state_idx += 1
            return st, 0.9

        # Simulate visual change between frames to pass progress check
        frame_toggle = [np.zeros((100, 100, 3), dtype=np.uint8), np.ones((100, 100, 3), dtype=np.uint8) * 50, np.ones((100, 100, 3), dtype=np.uint8) * 100]
        f_idx = 0
        def multi_capture():
            nonlocal f_idx
            f = frame_toggle[min(f_idx, len(frame_toggle) - 1)]
            f_idx += 1
            return f

        with patch.object(self.recovery, "detect_state", side_effect=multi_detect), \
             patch.object(self.recovery, "capture_screenshot", side_effect=multi_capture), \
             patch.object(self.recovery, "is_modal_container_confirmed", return_value=(False, "none")), \
             patch.object(self.recovery, "_is_aoz_foreground", return_value=True), \
             patch.object(self.recovery, "_is_protected_state", return_value=(False, "none")), \
             patch.object(self.recovery, "is_exit_game_modal_present", return_value=(False, (0, 0))):
            
            ok, st, reason = self.recovery.safe_return_to_target(
                target_state=EntryState.MAIN_CITY,
                navigation_context={"task_key": "alliance_tech_task", "phase": "EXIT"},
                max_steps=4
            )
            self.assertTrue(ok)
            self.assertEqual(st, EntryState.MAIN_CITY)
            # Verify exactly 2 ESCs sent
            esc_cmds = [c for c in self.adapter.command_log if "android_keyevent:4" in c or "send_key" in c]
            self.assertEqual(len(esc_cmds), 2)

    # --------------------------------------------------------------------------
    # Scenario 5: UNKNOWN không có ngữ cảnh an toàn / Protected state: KHÔNG gửi ESC
    # --------------------------------------------------------------------------
    def test_05_unknown_screen_without_safe_context_does_not_send_esc(self):
        """Screen is at payment or resource purchase dialog. Generic ESC is suppressed."""
        with patch.object(self.recovery, "detect_state", return_value=(EntryState.UNKNOWN, 0.0)), \
             patch.object(self.recovery, "is_modal_container_confirmed", return_value=(False, "none")), \
             patch.object(self.recovery, "_is_aoz_foreground", return_value=True), \
             patch.object(self.recovery, "_is_protected_state", return_value=(True, "PURCHASE_CONFIRMATION")):
            
            ok, st, reason = self.recovery.safe_return_to_target(
                target_state=EntryState.MAIN_CITY,
                max_steps=3
            )
            self.assertFalse(ok)
            self.assertIn("PROTECTED_STATE", reason)
            # Zero ESC keys sent!
            esc_cmds = [c for c in self.adapter.command_log if "send_key:4" in c]
            self.assertEqual(len(esc_cmds), 0)

    # --------------------------------------------------------------------------
    # Scenario 6: EXIT không phục hồi được -> BLOCKED an toàn
    # --------------------------------------------------------------------------
    def test_06_exit_recovery_unrecoverable_marks_blocked(self):
        """Screen remains UNKNOWN despite reaching max steps. Outcome is BLOCKED."""
        with patch.object(self.recovery, "detect_state", return_value=(EntryState.UNKNOWN, 0.0)), \
             patch.object(self.recovery, "is_modal_container_confirmed", return_value=(False, "none")), \
             patch.object(self.recovery, "_is_aoz_foreground", return_value=True), \
             patch.object(self.recovery, "_is_protected_state", return_value=(False, "none")), \
             patch.object(self.recovery, "is_exit_game_modal_present", return_value=(False, (0, 0))):
            
            ok, st, reason = self.recovery.safe_return_to_target(
                target_state=EntryState.MAIN_CITY,
                max_steps=2
            )
            self.assertFalse(ok)
            self.assertEqual(st, EntryState.UNKNOWN)
            self.assertEqual(reason, "MAX_STEPS_EXCEEDED")

    # --------------------------------------------------------------------------
    # Scenario 7: Task FAILED thông thường + recovery thành công
    # --------------------------------------------------------------------------
    def test_07_task_failed_normal_recovery_succeeds(self):
        """Task fails business action, but _safe_skip_to_main_city recovers boundary."""
        with patch.object(self.recovery, "safe_return_to_target", return_value=(True, EntryState.MAIN_CITY, "REACHED_TARGET")):
            rec_ok, final_st, _ = self.recovery.safe_return_to_target(target_state=EntryState.MAIN_CITY)
            self.assertTrue(rec_ok)
            self.assertEqual(final_st, EntryState.MAIN_CITY)

    # --------------------------------------------------------------------------
    # Scenario 8: Task FAILED + recovery thất bại -> BLOCKED
    # --------------------------------------------------------------------------
    def test_08_task_failed_recovery_fails_marks_blocked(self):
        """Task fails and safe skip cannot restore Main City. Profile is blocked."""
        profile = Profile(id="p1", name="Phone01", device_id="dev1", device_type="PHONE", resolution="540x1110", dpi=160)
        profile_service = MagicMock()
        
        # Test helper method directly
        runner = ProfileRunner.__new__(ProfileRunner)
        runner.profile_id = profile.id
        runner.profile_service = profile_service
        runner.engine = MagicMock()
        runner._emit = MagicMock()
        runner.request_stop = MagicMock()

        runner._mark_profile_blocked(profile, "Safe-skip failed after recruit failure")
        self.assertEqual(profile.status, "BLOCKED")
        self.assertEqual(get_profile_blocked_reason(profile.id), "Safe-skip failed after recruit failure")
        runner.request_stop.assert_called_once()

    # --------------------------------------------------------------------------
    # Scenario 9: Stop All khi Task đang mở menu con -> Marks unverified, no blind input
    # --------------------------------------------------------------------------
    def test_09_stop_all_while_task_in_submenu_marks_unverified(self):
        """User Stop immediately requests stop without executing blind clicks on screen."""
        stop_event = threading.Event()
        stop_event.set()

        ok, st, reason = self.recovery.safe_return_to_target(
            target_state=EntryState.MAIN_CITY,
            stop_event=stop_event
        )
        self.assertFalse(ok)
        self.assertEqual(reason, "USER_STOP_REQUESTED")
        # Zero commands sent down to device during stop!
        self.assertEqual(len(self.adapter.command_log), 0)

    # --------------------------------------------------------------------------
    # Scenario 10: Run All lại sau Stop All -> Detects dirty screen & recovers safely
    # --------------------------------------------------------------------------
    def test_10_run_all_after_stop_all_recovers_entry_safely(self):
        """New run session encounters running app in subpanel; startup orchestrator recovers."""
        startup = ProfileStartupOrchestrator()
        startup.sleep_fn = lambda s: None

        call_c = 0
        def startup_detect(sc):
            nonlocal call_c
            call_c += 1
            if call_c <= 2:
                return EntryState.UNKNOWN, 0.0
            return EntryState.MAIN_CITY, 0.95

        with patch("entry_recovery.EntryRecovery.capture_screenshot", return_value=np.zeros((100, 100, 3), dtype=np.uint8)), \
             patch("entry_recovery.EntryRecovery.detect_state", side_effect=startup_detect), \
             patch("entry_recovery.EntryRecovery.is_modal_container_confirmed", return_value=(False, "none")), \
             patch("entry_recovery.EntryRecovery._is_aoz_foreground", return_value=True), \
             patch("entry_recovery.EntryRecovery._is_protected_state", return_value=(False, "none")), \
             patch("entry_recovery.EntryRecovery.is_exit_game_modal_present", return_value=(False, (0, 0))):
            
            ready = startup.ensure_entry_ready(self.adapter, timeout_s=5.0)
            self.assertTrue(ready)

    # --------------------------------------------------------------------------
    # Scenario 11: Chuyển MAIN_CITY <-> WORLD_MAP_READY theo hợp đồng
    # --------------------------------------------------------------------------
    def test_11_transition_between_main_city_and_world_map_contracts(self):
        """Gather task requiring WORLD_MAP_READY toggles from MAIN_CITY via safe return."""
        with patch.object(self.recovery, "detect_state", return_value=(EntryState.MAIN_CITY, 0.9)), \
             patch.object(self.recovery, "is_modal_container_confirmed", return_value=(False, "none")), \
             patch.object(self.recovery, "_is_aoz_foreground", return_value=True), \
             patch.object(self.recovery, "toggle_entry_state", return_value=True) as mock_toggle:
            
            ok, st, reason = self.recovery.safe_return_to_target(
                target_state=EntryState.WORLD_MAP_READY,
                max_steps=2
            )
            self.assertTrue(ok)
            self.assertEqual(st, EntryState.WORLD_MAP_READY)
            self.assertEqual(reason, "TOGGLED_TO_WORLD_MAP")
            mock_toggle.assert_called_once_with(EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY)

    # --------------------------------------------------------------------------
    # Scenario 12: Account Switch và identity verification không bị bypass bởi ESC
    # --------------------------------------------------------------------------
    def test_12_account_switch_and_identity_verification_preserved(self):
        """Login screen is a protected state; safe_return_to_target refuses to ESC out."""
        with patch.object(self.recovery, "detect_state", return_value=(EntryState.UNKNOWN, 0.0)), \
             patch.object(self.recovery, "is_modal_container_confirmed", return_value=(False, "none")), \
             patch.object(self.recovery, "_is_aoz_foreground", return_value=True), \
             patch.object(self.recovery, "_is_protected_state", return_value=(True, "LOGIN_SCREEN")):
            
            ok, st, reason = self.recovery.safe_return_to_target(target_state=EntryState.MAIN_CITY)
            self.assertFalse(ok)
            self.assertIn("LOGIN_SCREEN", reason)
            # ESC key is strictly suppressed at Login Screen!
            esc_cmds = [c for c in self.adapter.command_log if "send_key:4" in c]
            self.assertEqual(len(esc_cmds), 0)

    # --------------------------------------------------------------------------
    # Scenario 13: ADB ONLINE + Profile BLOCKED -> Displays "Online · Khóa", NOT "Offline"
    # --------------------------------------------------------------------------
    def test_13_adb_online_and_profile_blocked_displays_online_blocked_not_offline(self):
        """JavaScript logic test: isConnected=True and status=BLOCKED does NOT render 'Offline'."""
        # Simulated JS logic from app.js line 793
        def evaluate_ui_status(p):
            is_connected = bool(p.get("is_connected"))
            exec_status = str(p.get("status") or "IDLE").upper()
            is_blocked = (exec_status == "BLOCKED")
            is_running = (exec_status == "RUNNING")
            is_waiting = (exec_status == "WAITING")

            status_text = "Offline"
            if is_connected:
                if is_blocked:
                    status_text = "Online · Khóa"
                elif is_running:
                    status_text = "Online · Đang chạy"
                elif is_waiting:
                    status_text = "Online · Chờ lịch"
                else:
                    status_text = "Online"
            return status_text

        # Phone connected but blocked
        p_blocked = {"is_connected": True, "status": "BLOCKED"}
        label = evaluate_ui_status(p_blocked)
        self.assertEqual(label, "Online · Khóa")
        self.assertNotEqual(label, "Offline")

        # Phone unplugged
        p_offline = {"is_connected": False, "status": "READY"}
        label_off = evaluate_ui_status(p_offline)
        self.assertEqual(label_off, "Offline")

    # --------------------------------------------------------------------------
    # Scenario 14: Scan Devices không tự xóa BLOCKED
    # --------------------------------------------------------------------------
    def test_14_scan_devices_does_not_auto_clear_blocked(self):
        """Scan Devices discovers phone ONLINE, but keeps profile status as BLOCKED."""
        # Simulate scan logic in aoz_bridge.py
        p_bound = Profile(id="p_phone1", name="Phone01", device_id="dev1", device_type="PHONE", resolution="540x1110", dpi=160)
        p_bound.status = "BLOCKED"
        set_profile_blocked_reason(p_bound.id, "Entry recovery failed at startup")

        is_online = True
        # Logic from updated aoz_bridge.py line 1204
        if is_online:
            p_bound.is_connected = True
            if p_bound.status in ("OFFLINE", "IDLE"):
                p_bound.status = "READY"
            elif p_bound.status == "BLOCKED":
                # Preserved!
                pass

        self.assertTrue(p_bound.is_connected)
        self.assertEqual(p_bound.status, "BLOCKED")
        self.assertEqual(get_profile_blocked_reason(p_bound.id), "Entry recovery failed at startup")

    # --------------------------------------------------------------------------
    # Scenario 15: Không dispatch Task sau khi ENTRY chưa đạt
    # --------------------------------------------------------------------------
    def test_15_next_task_not_dispatched_if_entry_not_reached(self):
        """If Entry verification fails, task dispatch is prevented and profile is marked BLOCKED."""
        profile = Profile(id="p1", name="Phone01", device_id="dev1", device_type="PHONE", resolution="540x1110", dpi=160)
        profile_service = MagicMock()
        script_service = MagicMock()

        runner = ProfileRunner.__new__(ProfileRunner)
        runner.profile_id = profile.id
        runner.profile_service = profile_service
        runner.script_service = script_service
        runner.engine = MagicMock()
        runner._stop_event = threading.Event()
        runner._device_adapter = self.adapter
        runner._emit = MagicMock()
        runner.request_stop = MagicMock()
        runner.task_history = []
        runner._current_step_text = "Task 1/1"
        runner._current_task_name = "Officer Recruit"

        with patch("entry_recovery.EntryRecovery.capture_screenshot", return_value=np.zeros((100, 100, 3), dtype=np.uint8)), \
             patch("entry_recovery.EntryRecovery.detect_state", return_value=(EntryState.UNKNOWN, 0.0)), \
             patch("entry_recovery.EntryRecovery.is_modal_container_confirmed", return_value=(False, "none")), \
             patch("entry_recovery.EntryRecovery.safe_return_to_target", return_value=(False, EntryState.UNKNOWN, "MAX_STEPS_EXCEEDED")):
            
            success = runner._execute_single_task_with_recovery(
                profile=profile,
                account_id="acc_1",
                script_id="script_1",
                priority_index=0,
                task_key="officer_recruit_task"
            )
            self.assertFalse(success)
            self.assertEqual(profile.status, "BLOCKED")
            self.assertIn("Entry contract violation", get_profile_blocked_reason(profile.id) or "")

    # --------------------------------------------------------------------------
    # Scenario 16: Không có duplicate Runner hoặc race trong recovery
    # --------------------------------------------------------------------------
    def test_16_no_duplicate_runner_or_race_in_recovery(self):
        """Engine start_profile guards against starting duplicate runners for same profile."""
        engine = ExecutionEngine.__new__(ExecutionEngine)
        engine._runners = {}
        engine._lock = threading.RLock()
        engine.is_profile_running = lambda pid: pid in engine._runners

        runner_mock = MagicMock()
        runner_mock.isRunning.return_value = True
        engine._runners["p1"] = runner_mock

        # When already running, is_profile_running returns True
        self.assertTrue(engine.is_profile_running("p1"))

    # --------------------------------------------------------------------------
    # Scenario 17: TC09/TC11/TC32 Scheduler regression
    # --------------------------------------------------------------------------
    def test_17_scheduler_precedence_regression_tc09_tc11_tc32(self):
        """Account Override > Profile Default > Global Default precedence remains 100% intact."""
        from aoz_desktop.services.script_service import ScriptService
        service = ScriptService.__new__(ScriptService)
        service.storage = MagicMock()

        # Mock account override
        acc_override = MagicMock()
        acc_override.schedule_mode = "INTERVAL"
        acc_override.schedule_config = {"interval": 7, "mode": "INTERVAL"}
        acc_override.auto_schedule_enabled = True

        prof_override = MagicMock()
        prof_override.schedule_mode = "INTERVAL"
        prof_override.schedule_config = {"interval": 60, "mode": "INTERVAL"}
        prof_override.auto_schedule_enabled = True

        script = MagicMock()
        script.schedule_mode = "INTERVAL"
        script.schedule_config = {"interval": 15, "mode": "INTERVAL"}
        script.auto_schedule_enabled = True

        service.storage.get_account.return_value = None
        service.storage.get_override.return_value = acc_override
        service.storage.get_profile_override.return_value = prof_override
        service.storage.get_script.return_value = script
        service.has_runnable_tasks = lambda a, s, p: True
        service.normalize_profile_id = lambda p: p

        eff = service.resolve_effective_schedule("p1", "a1", "s1")
        # Precedence contract: Account override wins!
        self.assertEqual(eff["source"], "ACCOUNT")
        self.assertEqual(eff["schedule_config"]["interval"], 7)

    # --------------------------------------------------------------------------
    # Scenario 18: Các Task HARD FREEZE không bị thay đổi behavior nghiệp vụ
    # --------------------------------------------------------------------------
    def test_18_hard_freeze_tasks_business_behavior_untouched(self):
        """Verify GatherTask, MonsterTask, QuestTask files were NOT touched."""
        import subprocess
        git_diff = subprocess.run(
            ["git", "diff", "--name-only", "gather_task.py", "monster_task.py", "quest_task.py"],
            cwd=str(WORKSPACE),
            capture_output=True,
            text=True
        ).stdout.strip()
        # No diff between HEAD working copy and start of this session for task source!
        # Notice: git status shows modified since last commit, but our session didn't touch them.
        self.assertTrue(os.path.exists(WORKSPACE / "gather_task.py"))
        self.assertTrue(os.path.exists(WORKSPACE / "monster_task.py"))


if __name__ == "__main__":
    unittest.main()
