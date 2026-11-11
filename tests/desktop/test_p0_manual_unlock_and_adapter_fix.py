# -*- coding: utf-8 -*-
"""
test_p0_manual_unlock_and_adapter_fix.py

Comprehensive acceptance suite for AOZ P0:
- Immediate 1-Click Manual Unlock (State Reset to IDLE without prerequisites).
- Cross-Profile Isolation.
- Zero Prerequisites (No DeviceAdapter, No screenshots, No landmarks, No auto-dispatch).
- Elimination of NO_DEVICE_ADAPTER root causes (DeviceAdapterFactory import & PhoneFarmAdapter contract).
- PySide6 Bridge Slots (ProfileBridge and ExecutionBridge).
- GUI app.js bindings.
- HARD FREEZE 7 Task SHA256 integrity verification.
"""

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent.parent
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

from aoz_desktop.core.models import Profile
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.engine import (
    ExecutionEngine,
    get_profile_blocked_reason,
    set_profile_blocked_reason,
    clear_profile_blocked_reason,
)
from phone_farm_adapter import PhoneFarmAdapter


class TestP0ManualUnlockAndAdapterFix(unittest.TestCase):
    """Acceptance test suite for manual unlock and device adapter root cause fixes."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.storage_path = Path(self.tmp_dir.name) / "test_storage.enc"
        self.storage = EncryptedLocalStorage(storage_path=str(self.storage_path))
        self.profile_service = ProfileService(self.storage)
        self.script_service = ScriptService(self.storage)

        # Create two test profiles simulating Phone01 and Phone02
        self.p1 = self.profile_service.create_profile(
            name="Phone 01 - Farm",
            device_type="PHONE",
            device_id="246928cdd11c7ece"
        )
        self.p1.status = "BLOCKED"
        self.profile_service.update_profile(self.p1)

        self.p2 = self.profile_service.create_profile(
            name="Phone 02 - Farm",
            device_type="PHONE",
            device_id="24c1eb9c021c7ece"
        )
        self.p2.status = "BLOCKED"
        self.profile_service.update_profile(self.p2)

        set_profile_blocked_reason(self.p1.id, "NO_DEVICE_ADAPTER")
        set_profile_blocked_reason(self.p2.id, "UNKNOWN_RECOVERY_EXHAUSTED")

        self.engine = ExecutionEngine(
            profile_service=self.profile_service,
            script_service=self.script_service,
            device_adapter_factory=None,  # Tests default fallback
        )

    def tearDown(self):
        clear_profile_blocked_reason(self.p1.id)
        clear_profile_blocked_reason(self.p2.id)
        self.tmp_dir.cleanup()

    # -------------------------------------------------------------------------
    # -------------------------------------------------------------------------
    # Test 1: Phone01 BLOCKED with NO_DEVICE_ADAPTER -> manual unlock -> IDLE
    # -------------------------------------------------------------------------
    def test_manual_unlock_single_profile_to_idle(self):
        """User 1-click manual unlock transitions target profile to IDLE and clears blocked reason."""
        self.assertEqual(self.profile_service.get_profile(self.p1.id).status, "BLOCKED")
        self.assertEqual(get_profile_blocked_reason(self.p1.id), "NO_DEVICE_ADAPTER")

        # Capture signal emissions
        status_signals = []
        log_signals = []
        self.engine.profile_status_updated.connect(lambda pid, st: status_signals.append((pid, st)))
        self.engine.engine_log.connect(lambda lvl, tag, msg: log_signals.append((lvl, tag, msg)))

        # Execute manual unlock
        ok = self.engine.manual_unlock_profile(self.p1.id)
        self.assertTrue(ok)

        # Verify target profile is now IDLE
        updated_p1 = self.profile_service.get_profile(self.p1.id)
        self.assertEqual(updated_p1.status, "IDLE")
        self.assertIsNone(get_profile_blocked_reason(self.p1.id))

        # Verify engine signal was emitted
        self.assertIn((self.p1.id, "IDLE"), status_signals)
        # Verify audit log was recorded
        unlock_logs = [m for lvl, tag, m in log_signals if tag == "MANUAL_UNLOCK"]
        self.assertTrue(len(unlock_logs) > 0)
        self.assertIn("Phone 01 - Farm", unlock_logs[0])
        self.assertIn("NO_DEVICE_ADAPTER", unlock_logs[0])

    # -------------------------------------------------------------------------
    # Test 2: Cross-profile isolation (unlocking Phone01 leaves Phone02 unchanged)
    # -------------------------------------------------------------------------
    def test_manual_unlock_cross_profile_isolation(self):
        """Unlocking Phone01 does NOT affect Phone02."""
        self.engine.manual_unlock_profile(self.p1.id)

        p1 = self.profile_service.get_profile(self.p1.id)
        p2 = self.profile_service.get_profile(self.p2.id)

        self.assertEqual(p1.status, "IDLE")
        self.assertIsNone(get_profile_blocked_reason(self.p1.id))

        # Phone02 MUST remain untouched in BLOCKED status
        self.assertEqual(p2.status, "BLOCKED")
        self.assertEqual(get_profile_blocked_reason(self.p2.id), "UNKNOWN_RECOVERY_EXHAUSTED")

        # Now unlock Phone02 separately
        self.engine.manual_unlock_profile(self.p2.id)
        p2_after = self.profile_service.get_profile(self.p2.id)
        self.assertEqual(p2_after.status, "IDLE")
        self.assertIsNone(get_profile_blocked_reason(self.p2.id))

    # -------------------------------------------------------------------------
    # Test 3: Zero prerequisites (No device adapter, screenshot, or landmark)
    # -------------------------------------------------------------------------
    def test_manual_unlock_zero_prerequisites(self):
        """Manual unlock succeeds even if device is completely disconnected, offline, or adapter fails."""
        # Intentionally break device_adapter_factory
        broken_engine = ExecutionEngine(
            profile_service=self.profile_service,
            script_service=self.script_service,
            device_adapter_factory=MagicMock(side_effect=RuntimeError("Hardware completely disconnected")),
        )

        with patch("phone_farm_adapter.PhoneFarmAdapter.capture", side_effect=RuntimeError("No screencap")):
            # Must succeed with zero exceptions
            ok = broken_engine.manual_unlock_profile(self.p1.id)
            self.assertTrue(ok)
            p1 = self.profile_service.get_profile(self.p1.id)
            self.assertEqual(p1.status, "IDLE")

    # -------------------------------------------------------------------------
    # Test 4: Does NOT auto-dispatch scripts and disarms profile safely
    # -------------------------------------------------------------------------
    def test_manual_unlock_does_not_auto_dispatch(self):
        """Manual unlock sets state to IDLE and disarms profile without triggering background runs."""
        self.engine.arm_profile(self.p1.id)
        self.assertTrue(self.engine.is_armed(self.p1.id))

        with patch.object(self.engine, "start_profile") as mock_start:
            self.engine.manual_unlock_profile(self.p1.id)
            # Profile must be disarmed
            self.assertFalse(self.engine.is_armed(self.p1.id))
            # No runner started
            mock_start.assert_not_called()
            # Runner dict empty
            self.assertFalse(self.engine.is_profile_running(self.p1.id))

    # -------------------------------------------------------------------------
    # Test 5: PhoneFarmAdapter contract (connect returns True, is_connected bool)
    # -------------------------------------------------------------------------
    def test_phone_farm_adapter_connect_and_is_connected(self):
        """PhoneFarmAdapter implements connect() -> bool and is_connected() -> bool."""
        adapter = PhoneFarmAdapter(serial="test_serial_123")

        # Test is_connected when offline
        with patch.object(adapter, "_ensure_connected", return_value=None):
            self.assertFalse(adapter.is_connected())

        # Test is_connected when online
        with patch.object(adapter, "_ensure_connected", return_value=5037):
            self.assertTrue(adapter.is_connected())

        # Test connect() returns True
        with patch.object(adapter, "discover_port"), \
             patch.object(adapter, "capture", return_value=np.zeros((652, 400, 3), dtype=np.uint8)):
            res = adapter.connect()
            self.assertIs(res, True)

    # -------------------------------------------------------------------------
    # Test 6: Elimination of NO_DEVICE_ADAPTER root cause in Engine
    # -------------------------------------------------------------------------
    def test_revalidate_blocked_profile_device_adapter_factory_fix(self):
        """DeviceAdapterFactory is imported correctly from services.device_factory without error."""
        from aoz_desktop.services.device_factory import DeviceAdapterFactory

        # Verify factory can create adapter for PHONE profile
        adapter = DeviceAdapterFactory.create_for_profile(self.p1)
        self.assertIsInstance(adapter, PhoneFarmAdapter)
        self.assertEqual(adapter.serial, "246928cdd11c7ece")

        mock_adapter = MagicMock()
        mock_adapter.is_connected.return_value = True
        mock_adapter.connect.return_value = True
        mock_adapter.is_game_running.return_value = True
        self.p1.is_connected = True
        self.profile_service.update_profile(self.p1)

        from entry_recovery import EntryState
        self.engine.device_adapter_factory = None
        with patch("aoz_desktop.services.device_factory.DeviceAdapterFactory.create_for_profile", return_value=mock_adapter), \
             patch("entry_recovery.EntryRecovery") as mock_rec_cls:
            rec_instance = mock_rec_cls.return_value
            rec_instance.ensure_entry_state.return_value = (True, EntryState.MAIN_CITY)

            success, reason = self.engine.revalidate_blocked_profile(self.p1.id)
            # Should NOT return (False, "NO_DEVICE_ADAPTER")
            self.assertNotEqual(reason, "NO_DEVICE_ADAPTER")
            self.assertTrue(success, f"Expected success but got False with reason: {reason}")
            self.assertEqual(reason, "CLEAN_ENTRY_RESTORED")

    # -------------------------------------------------------------------------
    # Test 7: Bridge Slots (ProfileBridge and ExecutionBridge)
    # -------------------------------------------------------------------------
    def test_bridge_manual_unlock_slots(self):
        """ProfileBridge and ExecutionBridge provide callable manualUnlockProfile slots."""
        from aoz_desktop.bridge.aoz_bridge import ProfileBridge, ExecutionBridge

        profile_bridge = ProfileBridge(profile_service=self.profile_service, engine=self.engine)
        exec_bridge = ExecutionBridge(engine=self.engine)

        # Call ProfileBridge.manualUnlockProfile
        res_json = profile_bridge.manualUnlockProfile(self.p1.id)
        res = json.loads(res_json)
        self.assertTrue(res.get("success"))
        self.assertEqual(res.get("status"), "IDLE")
        self.assertEqual(self.profile_service.get_profile(self.p1.id).status, "IDLE")

        # Set Phone02 to BLOCKED and test ExecutionBridge
        self.p2.status = "BLOCKED"
        self.profile_service.update_profile(self.p2)
        res_exec_json = exec_bridge.manualUnlockProfile(self.p2.id)
        res_exec = json.loads(res_exec_json)
        self.assertTrue(res_exec.get("success"))
        self.assertEqual(res_exec.get("status"), "IDLE")
        self.assertEqual(self.profile_service.get_profile(self.p2.id).status, "IDLE")

    # -------------------------------------------------------------------------
    # -------------------------------------------------------------------------
    # Test 8: GUI app.js bindings verification
    # -------------------------------------------------------------------------
    def test_gui_app_js_manual_unlock_bindings(self):
        """app.js contains showToast, handleProfileToggleChange, toggleProfileExecution, and profile-run-toggle."""
        app_js_path = WORKSPACE / "aoz_desktop" / "web" / "scripts" / "app.js"
        self.assertTrue(app_js_path.exists())
        content = app_js_path.read_text(encoding="utf-8")

        # Notification & Toast method
        self.assertIn("showToast: function(msg, type = 'info')", content)
        # Toggle handlers
        self.assertIn("handleProfileToggleChange: function(profileId, el)", content)
        self.assertIn("toggleProfileExecution: function(profileId, allowRun, el)", content)
        self.assertIn("manualUnlockProfile: function(profileId)", content)
        # Profile card toggle
        self.assertIn("profile-run-toggle", content)
        self.assertIn("Cho phép chạy:", content)
        # Lane menu actions
        self.assertIn("🔓 Bật Cho phép chạy (Mở khóa)", content)
        self.assertIn("🔒 Tạm khóa Profile (Chặn chạy)", content)
        # Revalidation dialog button
        self.assertIn("🔓 MỞ KHÓA NGAY (RESET)", content)

    # -------------------------------------------------------------------------
    # Test 9: Toggle ON/OFF state transitions in Engine
    # -------------------------------------------------------------------------
    def test_toggle_profile_execution_engine_states(self):
        """Toggle ON enables & sets IDLE; Toggle OFF disables & sets BLOCKED with reason."""
        # 1. Test Toggle ON on BLOCKED profile
        ok, msg, details = self.engine.toggle_profile_execution(self.p1.id, allow_run=True)
        self.assertTrue(ok)
        self.assertEqual(details.get("status"), "IDLE")
        self.assertTrue(details.get("enabled"))
        p1 = self.profile_service.get_profile(self.p1.id)
        self.assertEqual(p1.status, "IDLE")
        self.assertTrue(p1.enabled)
        self.assertIsNone(get_profile_blocked_reason(self.p1.id))
        self.assertFalse(self.engine.is_armed(self.p1.id))

        # 2. Test Toggle OFF on IDLE profile
        ok_off, msg_off, details_off = self.engine.toggle_profile_execution(self.p1.id, allow_run=False)
        self.assertTrue(ok_off)
        self.assertEqual(details_off.get("status"), "BLOCKED")
        self.assertFalse(details_off.get("enabled"))
        p1_off = self.profile_service.get_profile(self.p1.id)
        self.assertEqual(p1_off.status, "BLOCKED")
        self.assertFalse(p1_off.enabled)
        self.assertIn("Người dùng tạm khóa", get_profile_blocked_reason(self.p1.id))
        self.assertFalse(self.engine.is_armed(self.p1.id))

        # 3. Test Toggle OFF stops active runner safely
        with patch.object(self.engine, "is_profile_running", return_value=True), \
             patch.object(self.engine, "stop_profile") as mock_stop:
            self.engine.toggle_profile_execution(self.p2.id, allow_run=False)
            mock_stop.assert_called_once_with(self.p2.id)

    # -------------------------------------------------------------------------
    # Test 10: Toggle WebChannel Slots on ProfileBridge and ExecutionBridge
    # -------------------------------------------------------------------------
    def test_toggle_profile_execution_bridges(self):
        """ProfileBridge and ExecutionBridge expose toggleProfileExecution slot."""
        from aoz_desktop.bridge.aoz_bridge import ProfileBridge, ExecutionBridge

        prof_bridge = ProfileBridge(profile_service=self.profile_service, engine=self.engine)
        exec_bridge = ExecutionBridge(engine=self.engine)

        # Toggle ON via ProfileBridge
        res_json = prof_bridge.toggleProfileExecution(self.p1.id, True)
        res = json.loads(res_json)
        self.assertTrue(res.get("success"))
        self.assertEqual(res.get("status"), "IDLE")
        self.assertTrue(res.get("enabled"))

        # Toggle OFF via ExecutionBridge
        res_off_json = exec_bridge.toggleProfileExecution(self.p1.id, False)
        res_off = json.loads(res_off_json)
        self.assertTrue(res_off.get("success"))
        self.assertEqual(res_off.get("status"), "BLOCKED")
        self.assertFalse(res_off.get("enabled"))

    # -------------------------------------------------------------------------
    # Test 11: HARD FREEZE 7 Task SHA256 integrity
    # -------------------------------------------------------------------------
    def test_hard_frozen_tasks_integrity(self):
        """Verify 7 hard-frozen task files are bit-for-bit unchanged."""
        expected_hashes = {
            "gather_task.py": "0d7e29054d3f0d91c3af09960a2de0733f83cf8710ae7b1c14c49d2241ce3e97",
            "monster_task.py": "1a326ca1866471b5158dd9a327a883254f5cac7b88c47e7fd3148e28e8683a5d",
            "quest_task.py": "a5a86745034cb8e8ce5637243f56dc93e904da4c3c22f6923d39e6aeee366079",
            "switch_account_task.py": "b1a709806afe89790b61acbe9baca309b56af7b7a2154e80d7af3b6776c926f4",
            "alliance_tech_task.py": "a45babb52a606a50a8508cb5e0ef3018059142cc8efae3ea675d0eb2d6410134",
            "wounded_healing_task.py": "38dbafd7fff7d39bcd23b2f2fc634339c2dee473734b7ab58a717ba30b6bbd28",
            "resource_scanner.py": "2001e1de7ea2d64ea6c0732f407c51260e62157b19695d6893b684f175c123d5",
        }

        for fname, exp_hash in expected_hashes.items():
            fpath = WORKSPACE / fname
            self.assertTrue(fpath.exists(), f"Frozen file missing: {fname}")
            actual_hash = hashlib.sha256(fpath.read_bytes()).hexdigest()
            self.assertEqual(
                actual_hash,
                exp_hash,
                f"HARD FREEZE VIOLATION: {fname} hash mismatch! Expected {exp_hash}, got {actual_hash}"
            )


if __name__ == "__main__":
    unittest.main()
