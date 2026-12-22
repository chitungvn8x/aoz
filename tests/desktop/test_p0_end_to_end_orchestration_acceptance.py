# -*- coding: utf-8 -*-
"""
test_p0_end_to_end_orchestration_acceptance.py

Master End-to-End Orchestration Acceptance Suite for AOZ P0 Self-Healing Recovery.
Covers 10 mandatory acceptance scenarios:
  - Scenario A: Normal Task Chain (Entry -> Task A -> Exit -> Task B Entry -> Task B -> Exit -> Completion)
  - Scenario B: Task Failed (Non-safety/bounded failure -> safe recovery -> next eligible Task, not falsely BLOCKED)
  - Scenario C: Stop / Run All (Mid-task user stop -> unverified screen -> Run All safe revalidation -> clean resume)
  - Scenario D: UNKNOWN Recoverable (Safe overlay context -> bounded recovery -> valid ENTRY -> continue)
  - Scenario E: UNKNOWN Unsafe (No evidence -> zero blind ESC actions -> BLOCKED -> exact reason recorded)
  - Scenario F: BLOCKED Self-Healing Revalidation (Profile BLOCKED -> screen returns to valid -> restored to READY)
  - Scenario G: Persistent BLOCKED Containment (Unrecoverable -> safe containment, no infinite loop, truthful connection)
  - Scenario H: GUI Data Contracts & Badge Truthfulness (No ReferenceError, truthful badges, revalidateProfile slot)
  - Scenario I: Scheduler Precedence & Independent Queues (TC09/TC11/TC32 precedence and multi-account isolation)
  - Scenario J: HARD FREEZE Task Integrity (SHA256 digests identical against approved baseline)
"""

import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import MagicMock, patch

import numpy as np

WORKSPACE = Path(__file__).resolve().parent.parent.parent
if str(WORKSPACE) not in sys.path:
    sys.path.insert(0, str(WORKSPACE))

from aoz_desktop.core.models import Profile, FarmAccount, SavedScript, Device, ScriptTaskItem
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler, ScheduledItem
from aoz_desktop.runtime.engine import (
    ProfileRunner,
    ExecutionEngine,
    get_profile_blocked_reason,
    set_profile_blocked_reason,
    clear_profile_blocked_reason
)
from entry_recovery import EntryRecovery, EntryState
from device_adapter import DeviceAdapter
from aoz_desktop.core.task_adapter import (
    UnifiedTaskAdapter,
    TaskExecutionResult,
)


class MockHardwareAdapter(DeviceAdapter):
    """Mock hardware adapter simulating device interaction and screen states."""

    def __init__(self, initial_state: EntryState = EntryState.MAIN_CITY):
        self.actions: List[str] = []
        self._connected: bool = True
        self.current_entry_state: EntryState = initial_state
        self._foreground_app: str = "com.camelgames.aoz.vn"
        self._screen: np.ndarray = np.ones((800, 400, 3), dtype=np.uint8) * 128

    def connect(self) -> bool:
        self.actions.append("connect")
        return self._connected

    def is_connected(self) -> bool:
        return self._connected

    def capture(self) -> np.ndarray:
        self.check_cancelled()
        self.actions.append("capture")
        return self._screen.copy()

    def capture_game_area(self) -> np.ndarray:
        return self.capture()

    def capture_screenshot(self) -> np.ndarray:
        return self.capture()

    def click(self, norm_x: int, norm_y: int):
        self.check_cancelled()
        self.actions.append(f"click:{norm_x},{norm_y}")

    def send_key(self, key: str):
        self.check_cancelled()
        self.actions.append(f"key:{key}")

    def android_keyevent(self, keycode: int):
        self.check_cancelled()
        self.actions.append(f"keyevent:{keycode}")

    def capture_raw(self) -> np.ndarray:
        self.check_cancelled()
        self.actions.append("capture_raw")
        return self._screen.copy()

    def swipe(self, x1, y1, x2, y2, duration_ms=500):
        self.check_cancelled()
        self.actions.append(f"swipe:{x1},{y1}->{x2},{y2}")

    def input_text(self, text: str):
        self.check_cancelled()
        self.actions.append(f"text:{text}")

    def get_scale(self) -> float:
        return 0.5

    def get_normalized_dimensions(self):
        return (400, 800)

    def get_device_dimensions(self):
        return (800, 1600)

    def is_game_running(self) -> bool:
        return True

    def is_app_running(self, pkg: str) -> bool:
        return pkg == self._foreground_app

    def shell(self, cmd: str) -> str:
        self.actions.append(f"shell:{cmd}")
        if "dumpsys window" in cmd or "mCurrentFocus" in cmd:
            return f"mCurrentFocus=Window{{xyz u0 {self._foreground_app}}}"
        return ""


class TestP0EndToEndOrchestrationAcceptance(unittest.TestCase):
    """Comprehensive 10-Scenario Master Acceptance Suite."""

    def setUp(self):
        self.tmpdir = tempfile.TemporaryDirectory()
        self.storage_path = os.path.join(self.tmpdir.name, "test_e2e_acceptance.enc")
        self.storage = EncryptedLocalStorage(storage_path=self.storage_path)
        self.profile_service = ProfileService(storage=self.storage)
        self.script_service = ScriptService(storage=self.storage)
        self.scheduler = PriorityScheduler()

        # Create Phone01
        self.p1 = self.profile_service.create_profile(
            name="Phone01",
            device_type="PHONE",
            device_id="246928cdd11c7ece"
        )
        self.p1.status = "READY"
        self.p1.is_connected = True
        self.profile_service.update_profile(self.p1)
        self.acc1 = self.profile_service.add_farm_account(self.p1.id, "Aphrodite", "aphrodite@farm.com", "pass")
        self.acc2 = self.profile_service.add_farm_account(self.p1.id, "Hermes", "hermes@farm.com", "pass")

        # Create Phone02
        self.p2 = self.profile_service.create_profile(
            name="Phone02",
            device_type="PHONE",
            device_id="24c1eb9c021c7ece"
        )
        self.p2.status = "READY"
        self.p2.is_connected = True
        self.profile_service.update_profile(self.p2)
        self.acc3 = self.profile_service.add_farm_account(self.p2.id, "Artemis", "artemis@farm.com", "pass")
        self.acc4 = self.profile_service.add_farm_account(self.p2.id, "Apollo", "apollo@farm.com", "pass")

        # Create Script with 2 Tasks (Gather + Monster)
        tasks = [
            ScriptTaskItem(task_key="gather_task", enabled=True, priority=1, config={}),
            ScriptTaskItem(task_key="monster_task", enabled=True, priority=2, config={})
        ]
        self.script = self.script_service.create_script(
            name="Standard_Farm_Script",
            tasks=tasks
        )

        # Assign script to Phone01
        self.profile_service.set_profile_script_toggle(self.p1.id, self.script.id, enabled=True)

    def tearDown(self):
        try:
            self.tmpdir.cleanup()
        except Exception:
            pass

    # ==========================================================================
    # SCENARIO A: Normal Task Chain
    # (Entry -> Task A -> Exit -> Task B Entry -> Task B -> Exit -> Completion)
    # ==========================================================================
    def test_scenario_a_normal_task_chain(self):
        """Verify normal task chain verifies ENTRY before and EXIT after each task."""
        mock_adapter = MockHardwareAdapter(initial_state=EntryState.MAIN_CITY)
        events_emitted: List[Tuple[str, Any]] = []

        engine = ExecutionEngine(
            profile_service=self.profile_service,
            script_service=self.script_service,
            scheduler=self.scheduler,
            device_adapter_factory=lambda prof: mock_adapter
        )

        runner = ProfileRunner(
            profile_id=self.p1.id,
            profile_service=self.profile_service,
            script_service=self.script_service,
            scheduler=self.scheduler,
            device_adapter_factory=lambda prof: mock_adapter,
            engine=engine
        )
        runner._device_adapter = mock_adapter

        executed_tasks: List[str] = []

        def mock_execute(task_self, cfg=None):
            t_key = getattr(task_self, "canonical_key", getattr(task_self, "raw_task_key", ""))
            executed_tasks.append(t_key)
            return TaskExecutionResult(
                task_key=t_key,
                success=True,
                status="COMPLETED",
                result_type="SUCCESS",
                summary="Task completed cleanly"
            )

        with patch.object(runner, "_switch_to_account_if_needed", return_value=True), \
             patch.object(UnifiedTaskAdapter, "execute", side_effect=mock_execute, autospec=True), \
             patch.object(EntryRecovery, "detect_state", return_value=(EntryState.WORLD_MAP_READY, 0.95)) as mock_detect_state:
            
            runner._execute_script_pipeline(self.p1, self.acc1.id, self.script.id, priority_index=0)

            # A script holding both keeps monsters first and gathering last.
            self.assertEqual(executed_tasks, ["monster_task", "gather_task"])
            # Verified ENTRY checked before tasks (Step 1) and EXIT checked after tasks (Step 2)
            self.assertGreaterEqual(mock_detect_state.call_count, 4)
            self.assertNotEqual(runner._task_status, "BLOCKED")
            self.assertEqual(get_profile_blocked_reason(self.p1.id), None)

    # ==========================================================================
    # SCENARIO B: Task Failed (Non-safety / Bounded Failure)
    # (Task FAILED -> safe recovery -> next eligible task / clean handoff)
    # ==========================================================================
    def test_scenario_b_task_failed_safe_recovery(self):
        """Task failure triggers safe recovery to MAIN_CITY without falsely locking profile BLOCKED."""
        mock_adapter = MockHardwareAdapter(initial_state=EntryState.MAIN_CITY)
        runner = ProfileRunner(
            profile_id=self.p1.id,
            profile_service=self.profile_service,
            script_service=self.script_service,
            scheduler=self.scheduler,
            device_adapter_factory=lambda prof: mock_adapter
        )
        runner._device_adapter = mock_adapter

        def mock_execute_failure(task_self, cfg=None):
            t_key = getattr(task_self, "canonical_key", getattr(task_self, "raw_task_key", ""))
            if t_key == "gather_task":
                return TaskExecutionResult(
                    task_key=t_key,
                    success=False,
                    status="FAILED",
                    result_type="FAILURE",
                    summary="Tile depleted",
                    error_code="RESOURCE_SEARCH_FAILED"
                )
            return TaskExecutionResult(
                task_key=t_key,
                success=True,
                status="COMPLETED",
                result_type="SUCCESS",
                summary="OK"
            )

        with patch.object(runner, "_switch_to_account_if_needed", return_value=True), \
             patch.object(UnifiedTaskAdapter, "execute", side_effect=mock_execute_failure, autospec=True), \
             patch.object(runner, "_safe_skip_to_main_city", return_value=True) as mock_safe_skip:
            
            runner._execute_script_pipeline(self.p1, self.acc1.id, self.script.id, priority_index=0)

            # GatherTask failed, safe-skip brought game back to MAIN_CITY, monster_task executed!
            mock_safe_skip.assert_called_once()
            self.assertNotEqual(runner._task_status, "BLOCKED")
            p = self.profile_service.get_profile(self.p1.id)
            self.assertNotEqual(p.status, "BLOCKED")

    # ==========================================================================
    # SCENARIO C: Stop / Run All (Mid-task Interruption & Clean Resumption)
    # (User Stop -> runner stops safely -> Run All revalidates entry -> resumes)
    # ==========================================================================
    def test_scenario_c_stop_and_run_all_revalidation(self):
        """User stop halts runner cleanly; Run All revalidates entry and resumes safely."""
        from aoz_desktop.runtime.profile_startup_orchestrator import StartupResult
        mock_adapter = MockHardwareAdapter(initial_state=EntryState.MAIN_CITY)
        ready_result = StartupResult(success=True, stage="COMPLETED", message="Ready", adapter=mock_adapter)

        engine = ExecutionEngine(
            profile_service=self.profile_service,
            script_service=self.script_service,
            scheduler=self.scheduler,
            device_adapter_factory=lambda prof: mock_adapter
        )

        with patch("aoz_desktop.runtime.profile_startup_orchestrator.ProfileStartupOrchestrator.orchestrate_startup", return_value=ready_result):
            # 1. Start profile
            engine.start_profile(self.p1.id, force_run=True)
            self.assertTrue(engine.is_armed(self.p1.id))
            self.assertTrue(engine.is_profile_running(self.p1.id))

            # 2. Stop profile
            stop_ok = engine.stop_profile(self.p1.id)
            self.assertTrue(stop_ok)
            self.assertFalse(engine.is_profile_running(self.p1.id))
            self.assertFalse(engine.is_armed(self.p1.id))

            # Profile is IDLE, ready for Run All
            p = self.profile_service.get_profile(self.p1.id)
            self.assertEqual(p.status, "IDLE")

            # 3. User triggers start_all_ready
            engine.start_all_ready(force_run=True)
            self.assertTrue(engine.is_armed(self.p1.id))
            self.assertTrue(engine.is_profile_running(self.p1.id))

            # Cleanup
            engine.stop_all()

    # ==========================================================================
    # SCENARIO D: UNKNOWN Screen with Tangible Evidence (Recoverable)
    # (Safe overlay context -> bounded recovery -> valid ENTRY -> continue)
    # ==========================================================================
    def test_scenario_d_unknown_recoverable_with_evidence(self):
        """Screen UNKNOWN with tangible overlay evidence recovers via safe_return_to_target."""
        mock_adapter = MockHardwareAdapter(initial_state=EntryState.UNKNOWN)
        recovery = EntryRecovery(adapter=mock_adapter, pattern_dir="patterns")

        # Mock frame with confirmed modal dialog - frame1 has overlay, frame2 has changed after action
        mock_frame1 = np.ones((800, 400, 3), dtype=np.uint8) * 120
        mock_frame2 = np.ones((800, 400, 3), dtype=np.uint8) * 200
        frames = [mock_frame1, mock_frame2]
        call_count = [0]
        def dynamic_capture():
            idx = min(call_count[0], len(frames) - 1)
            call_count[0] += 1
            return frames[idx].copy()

        modal_calls = [0]
        def dynamic_modal(*args, **kwargs):
            modal_calls[0] += 1
            if modal_calls[0] <= 1:
                return (True, "DIM_BACKDROP")
            return (False, "NONE")

        detect_calls = [0]
        def dynamic_detect(*args, **kwargs):
            detect_calls[0] += 1
            if detect_calls[0] <= 1:
                return (EntryState.UNKNOWN, 0.0)
            return (EntryState.MAIN_CITY, 0.95)

        with patch.object(recovery, "capture_screenshot", side_effect=dynamic_capture), \
             patch.object(recovery, "detect_state", side_effect=dynamic_detect), \
             patch.object(recovery, "is_modal_container_confirmed", side_effect=dynamic_modal):

            ok, final_state, reason = recovery.safe_return_to_target(
                target_state=EntryState.MAIN_CITY,
                navigation_context={"phase": "REVALIDATION_RECOVERY", "has_overlay_evidence": True},
                max_steps=2
            )

            self.assertTrue(ok)
            self.assertEqual(final_state, EntryState.MAIN_CITY)
            self.assertEqual(reason, "REACHED_TARGET")

    # ==========================================================================
    # SCENARIO E: UNKNOWN Screen without Evidence (Unsafe -> Blocked)
    # (No evidence -> zero blind actions -> BLOCKED -> exact reason recorded)
    # ==========================================================================
    def test_scenario_e_unknown_unsafe_suppression_and_blocking(self):
        """Screen UNKNOWN without overlay evidence suppresses ESC and marks profile BLOCKED."""
        mock_adapter = MockHardwareAdapter(initial_state=EntryState.UNKNOWN)
        runner = ProfileRunner(
            profile_id=self.p1.id,
            profile_service=self.profile_service,
            script_service=self.script_service,
            scheduler=self.scheduler,
            device_adapter_factory=lambda prof: mock_adapter
        )
        runner._device_adapter = mock_adapter

        # Ensure no modal, no close button, no overlay
        mock_frame = np.ones((800, 400, 3), dtype=np.uint8) * 50

        with patch.object(EntryRecovery, "capture_screenshot", return_value=mock_frame), \
             patch.object(EntryRecovery, "detect_state", return_value=(EntryState.UNKNOWN, 0.0)), \
             patch.object(EntryRecovery, "is_modal_container_confirmed", return_value=(False, "NONE")), \
             patch.object(EntryRecovery, "find_contextual_close_x", return_value=None), \
             patch.object(EntryRecovery, "has_overlay_evidence", return_value=False):

            res = runner._execute_single_task_with_recovery(self.p1, self.acc1.id, self.script.id, 0, "gather_task")

            self.assertFalse(res)
            self.assertEqual(runner._task_status, "BLOCKED")
            p = self.profile_service.get_profile(self.p1.id)
            self.assertEqual(p.status, "BLOCKED")
            reason = get_profile_blocked_reason(self.p1.id)
            self.assertIn("Entry contract violation", str(reason))
            # Zero blind keyevents were sent because overlay evidence was absent!
            keyevents = [a for a in mock_adapter.actions if "key" in a]
            self.assertEqual(len(keyevents), 0)

    # ==========================================================================
    # SCENARIO F: BLOCKED Profile Self-Healing Revalidation (Release to READY)
    # (Profile BLOCKED -> screen returns to valid -> restored to READY/AUTO)
    # ==========================================================================
    def test_scenario_f_blocked_self_healing_revalidation(self):
        """BLOCKED profile revalidates cleanly when screen returns to valid MAIN_CITY."""
        mock_adapter = MockHardwareAdapter(initial_state=EntryState.MAIN_CITY)
        engine = ExecutionEngine(
            profile_service=self.profile_service,
            script_service=self.script_service,
            scheduler=self.scheduler,
            device_adapter_factory=lambda prof: mock_adapter
        )

        # Mark profile BLOCKED
        p = self.profile_service.get_profile(self.p1.id)
        p.status = "BLOCKED"
        set_profile_blocked_reason(self.p1.id, "Previous error")
        self.profile_service.update_profile(p)

        self.assertEqual(p.status, "BLOCKED")
        self.assertEqual(get_profile_blocked_reason(self.p1.id), "Previous error")

        # Perform self-healing revalidation
        with patch.object(EntryRecovery, "ensure_entry_state", return_value=(True, EntryState.MAIN_CITY)):
            ok, msg = engine.revalidate_blocked_profile(self.p1.id)

            self.assertTrue(ok)
            self.assertEqual(msg, "CLEAN_ENTRY_RESTORED")

            # Profile status restored to READY and lock cleared
            p_updated = self.profile_service.get_profile(self.p1.id)
            self.assertEqual(p_updated.status, "READY")
            self.assertIsNone(get_profile_blocked_reason(self.p1.id))

    # ==========================================================================
    # SCENARIO G: Persistent BLOCKED Containment
    # (Unrecoverable -> safe containment, no infinite loop, truthful connection)
    # ==========================================================================
    def test_scenario_g_persistent_blocked_containment(self):
        """Unrecoverable BLOCKED profile remains safely contained with no crash or infinite loop."""
        mock_adapter = MockHardwareAdapter(initial_state=EntryState.UNKNOWN)
        engine = ExecutionEngine(
            profile_service=self.profile_service,
            script_service=self.script_service,
            scheduler=self.scheduler,
            device_adapter_factory=lambda prof: mock_adapter
        )

        p = self.profile_service.get_profile(self.p1.id)
        p.status = "BLOCKED"
        p.is_connected = True
        set_profile_blocked_reason(self.p1.id, "Unrecoverable screen state")
        self.profile_service.update_profile(p)

        with patch.object(EntryRecovery, "ensure_entry_state", return_value=(False, EntryState.UNKNOWN)), \
             patch.object(EntryRecovery, "is_modal_container_confirmed", return_value=(False, "NONE")), \
             patch.object(EntryRecovery, "has_overlay_evidence", return_value=False):

            ok, msg = engine.revalidate_blocked_profile(self.p1.id)

            self.assertFalse(ok)
            self.assertEqual(msg, "NO_DISMISSAL_EVIDENCE")

            # Profile remains BLOCKED
            p_after = self.profile_service.get_profile(self.p1.id)
            self.assertEqual(p_after.status, "BLOCKED")
            self.assertTrue(p_after.is_connected)  # Truthful: physical connection intact!

    # ==========================================================================
    # SCENARIO H: GUI Data Contracts & Badge Truthfulness
    # (No ReferenceError, truthful status badges, revalidateProfile slot)
    # ==========================================================================
    def test_scenario_h_gui_data_contracts_and_bridge_truthfulness(self):
        """Verify bridge data contracts and badge truthfulness (Online · Khóa vs Offline)."""
        from aoz_desktop.bridge.aoz_bridge import ProfileBridge, ExecutionBridge, build_dashboard_data

        engine = ExecutionEngine(
            profile_service=self.profile_service,
            script_service=self.script_service,
            scheduler=self.scheduler
        )
        prof_bridge = ProfileBridge(profile_service=self.profile_service, engine=engine)
        exec_bridge = ExecutionBridge(engine=engine)

        # 1. Connected + BLOCKED profile
        self.p1.status = "BLOCKED"
        self.p1.is_connected = True
        set_profile_blocked_reason(self.p1.id, "Verification failed")
        self.profile_service.update_profile(self.p1)

        dash_data = build_dashboard_data(
            profile_service=self.profile_service,
            script_service=self.script_service,
            engine=engine
        )
        row = dash_data["rows"][0]
        # Must be state="blocked", is_connected=True, NOT offline
        self.assertEqual(row["state"], "blocked")
        self.assertTrue(row["is_connected"])

        # Check getProfiles has blocked_reason and is_connected=True
        profs_json = prof_bridge.getProfiles()
        profs = json.loads(profs_json)
        p_data = next(x for x in profs if x["id"] == self.p1.id)
        self.assertEqual(p_data["status"], "BLOCKED")
        self.assertEqual(p_data["blocked_reason"], "Verification failed")
        self.assertTrue(p_data["is_connected"])
        self.assertEqual(p_data["connection_status"], "ONLINE")

        # 2. Bridge slots available
        self.assertTrue(hasattr(prof_bridge, "revalidateProfile"))
        self.assertTrue(hasattr(exec_bridge, "revalidateProfile"))

        # 3. Calling revalidateProfile from bridge
        with patch.object(engine, "revalidate_blocked_profile", return_value=(True, "CLEAN_ENTRY_RESTORED")):
            res_str = prof_bridge.revalidateProfile(self.p1.id)
            res = json.loads(res_str)
            self.assertTrue(res["success"])
            self.assertEqual(res["message"], "CLEAN_ENTRY_RESTORED")

    # ==========================================================================
    # SCENARIO I: Scheduler Precedence & Independent Queues (TC09/TC11/TC32)
    # ==========================================================================
    def test_scenario_i_scheduler_precedence_and_independent_queues(self):
        """Account Override > Profile Default > Global Default precedence and queue isolation."""
        # Setup overrides
        # Phone01 - Hermes has 7 min interval override
        # Phone02 - Artemis has 7 min interval override
        acc_override = MagicMock()
        acc_override.schedule_mode = "INTERVAL"
        acc_override.schedule_config = {"interval": 7, "mode": "INTERVAL"}
        acc_override.auto_schedule_enabled = True

        prof_override = MagicMock()
        prof_override.schedule_mode = "INTERVAL"
        prof_override.schedule_config = {"interval": 60, "mode": "INTERVAL"}
        prof_override.auto_schedule_enabled = True

        script_def = MagicMock()
        script_def.schedule_mode = "INTERVAL"
        script_def.schedule_config = {"interval": 15, "mode": "INTERVAL"}
        script_def.auto_schedule_enabled = True

        with patch.object(self.storage, "get_account", return_value=None), \
             patch.object(self.storage, "get_override", return_value=acc_override), \
             patch.object(self.storage, "get_profile_override", return_value=prof_override), \
             patch.object(self.storage, "get_script", return_value=script_def):

            eff = self.script_service.resolve_effective_schedule(self.p2.id, self.acc3.id, self.script.id)
            # Account override wins: 7 min (NOT 60 min, NOT 35+ min)
            self.assertEqual(eff["source"], "ACCOUNT")
            self.assertEqual(eff["schedule_config"]["interval"], 7)

        # Schedule items for Phone01 and Phone02
        self.scheduler.schedule_script(self.p1.id, self.acc1.id, self.script.id, priority_index=0, due_timestamp=100.0)
        self.scheduler.schedule_script(self.p2.id, self.acc3.id, self.script.id, priority_index=0, due_timestamp=200.0)

        p1_queue = [item for item in self.scheduler._queue if item.profile_id == self.p1.id]
        p2_queue = [item for item in self.scheduler._queue if item.profile_id == self.p2.id]

        # Independent queues verified
        self.assertEqual(len(p1_queue), 1)
        self.assertEqual(len(p2_queue), 1)
        self.assertEqual(p1_queue[0].account_id, self.acc1.id)
        self.assertEqual(p2_queue[0].account_id, self.acc3.id)

    # ==========================================================================
    # SCENARIO J: HARD FREEZE Task Verification (SHA256 digests)
    # ==========================================================================
    def test_scenario_j_hard_freeze_task_hashes_integrity(self):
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
