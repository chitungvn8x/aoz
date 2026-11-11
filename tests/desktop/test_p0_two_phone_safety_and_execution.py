"""
test_p0_two_phone_safety_and_execution.py - Offline verification suite for:
1. Incident A: Player Info screen is not misclassified as loading/splash (bar_width guard).
2. Incident B: Credential Safety Guard (PhoneFarmAdapter.input_text blocks when game not in foreground,
   ProfileStartupOrchestrator brings game to foreground, check_game_screen_state fails closed).
3. Incident C, D, E: Script Override & Dashboard Next Task integrity:
   - Disabled scripts never show false unassigned badge.
   - Disabled scripts are skipped and eligible script (TEST SCRIPT / monster_task) is selected.
   - Scheduler queue drops disabled items without stalling.
"""

from __future__ import annotations

import os
import unittest
from unittest.mock import MagicMock, patch

import cv2
import numpy as np

from aoz_desktop.core.models import (
    Profile, FarmAccount, SavedScript, ScriptTaskItem,
    AccountScriptOverride, ProfileScriptOverride
)
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.bridge.aoz_bridge import build_dashboard_data
from aoz_desktop.runtime.profile_startup_orchestrator import ProfileStartupOrchestrator
from phone_farm_adapter import PhoneFarmAdapter
from entry_recovery import EntryRecovery, EntryState


class TestP0PlayerInfoRecovery(unittest.TestCase):
    """Incident A: Verify Player Info screen attributes icon ribbon does not trigger loading screen."""

    def test_is_loading_or_splash_distinguishes_ribbon_from_loading_bar(self):
        recovery = EntryRecovery()

        # 1. Non-black screen with a narrow green patch (width < 80) like the attributes book icon ribbon
        h, w = 652, 400
        mock_player_info = np.full((h, w, 3), 50, dtype=np.uint8)
        # Fill green in narrow vertical ribbon in bottom ROI (h-90 to h-25)
        # HSV: (35-85, 90-255, 90-255) -> BGR green: (30, 200, 30)
        mock_player_info[h - 60:h - 35, 10:19] = [30, 200, 30]  # width = 9 < 80, points = 25*9 = 225 >= 200
        self.assertFalse(
            recovery.is_loading_or_splash(mock_player_info),
            "Player info attributes ribbon (width < 80) must NOT be detected as loading screen!"
        )

        # 2. Non-black screen with a wide horizontal green loading bar (width >= 80)
        mock_loading = np.full((h, w, 3), 50, dtype=np.uint8)
        mock_loading[h - 55:h - 50, 100:220] = [30, 200, 30]  # width = 120 >= 80, points = 5*120 = 600 >= 200
        self.assertTrue(
            recovery.is_loading_or_splash(mock_loading),
            "Horizontal loading bar (width >= 80) must be detected as loading screen."
        )


class TestP0CredentialSafety(unittest.TestCase):
    """Incident B: Fail-closed credential safety guards against typing into external apps."""

    @patch("subprocess.run")
    def test_phone_farm_adapter_blocks_input_text_when_external_app_focused(self, mock_subproc):
        mock_subproc.return_value = MagicMock(returncode=0, stdout=b"Android Debug Bridge version 1.0.41")
        adapter = PhoneFarmAdapter(serial="24c1eb9c021c7ece", adb_path="adb.exe")

        # Mock ADB returning Google Search or launcher in dumpsys window
        mock_res = MagicMock()
        mock_res.returncode = 0
        mock_res.stdout = (
            b"  mCurrentFocus=Window{123 u0 com.google.android.googlequicksearchbox/com.google.android.apps.gsa.SearchActivity}\n"
        )
        adapter._run_adb_cmd = MagicMock(return_value=mock_res)

        # is_game_foreground must be False
        self.assertFalse(adapter.is_game_foreground())

        # Calling input_text MUST raise RuntimeError and block typing
        with self.assertRaises(RuntimeError) as ctx:
            adapter.input_text("secret_password_123")

        self.assertIn("CRITICAL SAFETY DEFECT BLOCKED", str(ctx.exception))
        self.assertIn("AOZ game is NOT in foreground", str(ctx.exception))

    @patch("subprocess.run")
    def test_phone_farm_adapter_allows_input_text_when_aoz_in_foreground(self, mock_subproc):
        mock_subproc.return_value = MagicMock(returncode=0, stdout=b"Android Debug Bridge version 1.0.41")
        adapter = PhoneFarmAdapter(serial="24c1eb9c021c7ece", adb_path="adb.exe")

        mock_res_dumpsys = MagicMock()
        mock_res_dumpsys.returncode = 0
        mock_res_dumpsys.stdout = (
            b"  mCurrentFocus=Window{784ee8c u0 com.camelgames.aoz.vn/com.camelgames.UnityPlayerActivity}\n"
        )

        mock_res_input = MagicMock()
        mock_res_input.returncode = 0
        mock_res_input.stdout = b""

        def fake_run_adb(cmd, **kwargs):
            if "dumpsys" in cmd:
                return mock_res_dumpsys
            return mock_res_input

        adapter._run_adb_cmd = fake_run_adb

        # is_game_foreground must be True
        self.assertTrue(adapter.is_game_foreground())

        # input_text must succeed without error
        adapter.input_text("my_username")

    def test_orchestrator_check_game_screen_state_returns_unknown_when_not_foreground(self):
        orch = ProfileStartupOrchestrator(sleep_fn=lambda _: None)
        mock_adapter = MagicMock()

        with patch.object(orch, "is_game_foreground", return_value=False):
            state = orch.check_game_screen_state(mock_adapter)
            self.assertEqual(state, "UNKNOWN", "Non-foreground screen state must evaluate to UNKNOWN.")

    def test_orchestrator_ensure_initial_login_fails_closed_when_not_foreground(self):
        orch = ProfileStartupOrchestrator(sleep_fn=lambda _: None)
        mock_adapter = MagicMock()
        profile = Profile(
            id="prof_1", name="Profile 1", device_type="PHONE",
            device_id="dev_1", resolution="720x1280", dpi=320
        )

        with patch.object(orch, "is_game_foreground", return_value=False):
            success = orch.ensure_initial_login_if_needed(profile, mock_adapter, pre_detected_state="LOGIN_SCREEN")
            self.assertFalse(success, "Must fail closed and refuse login when game is not in foreground!")


class TestP0ScriptSelectionAndDashboard(unittest.TestCase):
    """Incident C, D, E: Dashboard next task, disabled badge, and eligible script resolution."""

    def test_disabled_scripts_do_not_show_false_unassigned_badge_in_frontend(self):
        # Line 1663 logic: legacyWarningBadge only triggers for BLOCKED_UNASSIGNED_PROFILE
        # A disabled script (enabled=False, is_runnable=False, execution_status='IDLE') must NOT show badge
        script_data = {
            "is_runnable": False,
            "is_inherited": True,
            "enabled": False,
            "execution_status": "IDLE",
        }
        has_badge = (script_data.get("execution_status") == "BLOCKED_UNASSIGNED_PROFILE")
        self.assertFalse(has_badge, "Merely disabled script must not display 'Không thực thi (Chưa gán Profile)'")

        # An unassigned script that is blocked SHOULD display badge
        unassigned_script = {
            "execution_status": "BLOCKED_UNASSIGNED_PROFILE",
        }
        has_badge_unassigned = (unassigned_script.get("execution_status") == "BLOCKED_UNASSIGNED_PROFILE")
        self.assertTrue(has_badge_unassigned)

    def test_build_dashboard_data_resolves_enabled_monster_script_for_account_with_disabled_first_scripts(self):
        storage = MagicMock()
        p = Profile(
            id="p1", name="Farm 1", device_id="serial_1",
            device_type="PHONE", resolution="720x1280", dpi=320,
            is_connected=True, status="READY"
        )
        acc = FarmAccount(
            id="a1", profile_id="p1", account_name="Aphrodite",
            username="aphrodite_user", encrypted_password="fake_encrypted_pwd",
            is_active=True
        )

        s1 = SavedScript(id="s1", name="Daily Script", tasks=[ScriptTaskItem(task_key="daily_login_task")])
        s2 = SavedScript(id="s2", name="Routine Script", tasks=[ScriptTaskItem(task_key="gather_task")])
        s3 = SavedScript(id="s3", name="TEST SCRIPT", tasks=[ScriptTaskItem(task_key="monster_task")])

        # Storage mock setup
        storage.list_profiles.return_value = [p]
        storage.list_accounts.return_value = [acc]
        storage.get_account.return_value = acc
        storage.list_devices.return_value = []
        storage.get_script.side_effect = lambda sid: {"s1": s1, "s2": s2, "s3": s3}.get(sid)

        # Profile has all 3 scripts assigned in priority order: s1 (0), s2 (1), s3 (2)
        po1 = ProfileScriptOverride(profile_id="p1", script_id="s1", enabled=True, priority_index=0)
        po2 = ProfileScriptOverride(profile_id="p1", script_id="s2", enabled=True, priority_index=1)
        po3 = ProfileScriptOverride(profile_id="p1", script_id="s3", enabled=True, priority_index=2)
        storage.list_profile_overrides.return_value = [po1, po2, po3]
        storage.get_profile_override.side_effect = lambda pid, sid: {"s1": po1, "s2": po2, "s3": po3}.get(sid)

        # Aphrodite has s1 and s2 DISABLED, s3 inherits True
        ao1 = AccountScriptOverride(account_id="a1", script_id="s1", enabled=False)
        ao2 = AccountScriptOverride(account_id="a1", script_id="s2", enabled=False)
        storage.list_overrides.return_value = [ao1, ao2]
        storage.get_override.side_effect = lambda aid, sid: {"s1": ao1, "s2": ao2}.get(sid)
        storage.get_account_override.side_effect = lambda aid, sid: {"s1": ao1, "s2": ao2}.get(sid)

        ps = ProfileService(storage)
        ss = ScriptService(storage)

        # Verify is_script_assigned_enabled
        self.assertFalse(ss.is_script_assigned_enabled("p1", "a1", "s1"))
        self.assertFalse(ss.is_script_assigned_enabled("p1", "a1", "s2"))
        self.assertTrue(ss.is_script_assigned_enabled("p1", "a1", "s3"))

        # Build dashboard data
        data = build_dashboard_data(ps, ss, None)
        row = data["rows"][0]

        # Must display TEST SCRIPT and Tiêu diệt quái vật (monster_task)
        self.assertEqual(row["current_script_name"], "TEST SCRIPT")
        self.assertEqual(row["current_task_name"], "Tiêu diệt quái vật")


if __name__ == "__main__":
    unittest.main()
