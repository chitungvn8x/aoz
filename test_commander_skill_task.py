"""
test_commander_skill_task.py - Unit test suite for CommanderSkillTask.

Tests offline functionality, ADR-0005 contract compliance, safety rules,
cooldown termination, and fail-closed behavior using mock adapters and mock recovery.
"""

from dataclasses import dataclass
import os
import time
import unittest
from unittest.mock import MagicMock, call

import cv2
import numpy as np

from commander_skill_task import (
    CommanderSkillConfig,
    CommanderSkillErrorCode,
    CommanderSkillEventType,
    CommanderSkillResult,
    CommanderSkillState,
    CommanderSkillTask,
    CommanderSkillTaskResult,
    PatternLandmark,
)
from entry_recovery import EntryState


class MockAdapter:
    """Mock LDPlayer adapter recording clicks, keyevents, and screenshots."""

    def __init__(self):
        self.clicks = []
        self.keyevents = []
        self.keys = []

    def click(self, x: int, y: int) -> None:
        self.clicks.append((int(x), int(y)))

    def android_keyevent(self, keycode: int) -> None:
        self.keyevents.append(int(keycode))

    def send_key(self, key: str) -> None:
        self.keys.append(key)


class TestCommanderSkillTask(unittest.TestCase):
    """Test suite covering all operational paths, contract facets, and safety rules."""

    def setUp(self):
        self.adapter = MockAdapter()
        self.mock_recovery = MagicMock()
        self.dummy_screen = np.zeros((652, 400, 3), dtype=np.uint8)

        # Default recovery behavior: already at clean MAIN_CITY
        self.mock_recovery.capture_screenshot.return_value = self.dummy_screen
        self.mock_recovery.ensure_entry_state.return_value = (True, EntryState.MAIN_CITY)
        self.mock_recovery.detect_state.return_value = (EntryState.MAIN_CITY, 0.05)
        self.mock_recovery.find_close_x_button.return_value = None
        self.mock_recovery.handle_login_reward_or_modal.return_value = False
        self.mock_recovery.handle_exit_game_modal.return_value = False

        self.config = CommanderSkillConfig(
            max_stabilize_attempts=2,
            ready_threshold=0.15,
            title_threshold=0.15,
            harvest_threshold=0.15,
            use_btn_threshold=0.15,
            congrats_threshold=0.15,
            max_wait_drawer_s=0.1,
            max_wait_congrats_s=0.1,
            post_click_delay_s=0.01,
            timeout_s=5.0,
            require_red_dot=True,
        )

        # Create synthetic landmark templates for testing
        self.fake_ready_img = np.zeros((46, 43, 3), dtype=np.uint8)
        # Add red pixels to top-right
        self.fake_ready_img[2:10, 30:40, 2] = 200  # Red channel high
        self.fake_ready_img[2:10, 30:40, 0] = 20   # Blue channel low
        self.fake_ready_img[2:10, 30:40, 1] = 20   # Green channel low

        self.fake_title_img = np.full((28, 92, 3), 100, dtype=np.uint8)
        self.fake_harvest_img = np.full((63, 61, 3), 120, dtype=np.uint8)
        self.fake_use_img = np.full((30, 100, 3), 140, dtype=np.uint8)
        self.fake_congrats_img = np.full((27, 228, 3), 160, dtype=np.uint8)

    def _setup_mock_landmarks(self, task: CommanderSkillTask):
        """Inject mock PatternLandmarks into task."""
        task.landmarks = {
            "btn_commander_skill_ready": PatternLandmark(
                name="btn_commander_skill_ready",
                pattern=self.fake_ready_img,
                ref_box=((0.88, 0.7592), (0.9875, 0.8298)),
                click_coords=(0.93375, 0.7945),
            ),
            "title_commander_skills": PatternLandmark(
                name="title_commander_skills",
                pattern=self.fake_title_img,
                ref_box=((0.385, 0.6702), (0.615, 0.7132)),
                click_coords=(0.5, 0.6917),
            ),
            "icon_skill_harvest": PatternLandmark(
                name="icon_skill_harvest",
                pattern=self.fake_harvest_img,
                ref_box=((0.0675, 0.7485), (0.22, 0.8451)),
                click_coords=(0.14375, 0.7968),
            ),
            "btn_skill_use": PatternLandmark(
                name="btn_skill_use",
                pattern=self.fake_use_img,
                ref_box=((0.6975, 0.4647), (0.9475, 0.5107)),
                click_coords=(0.8225, 0.4877),
            ),
            "header_congrats_vi": PatternLandmark(
                name="header_congrats_vi",
                pattern=self.fake_congrats_img,
                ref_box=((0.2025, 0.25), (0.7725, 0.2914)),
                click_coords=(0.4875, 0.2707),
            ),
        }

    def _create_full_screen(self) -> np.ndarray:
        """Create screen with all landmarks pasted at their ref_box locations."""
        canvas = np.zeros((652, 400, 3), dtype=np.uint8)
        # Paste ready
        canvas[494:494+46, 352:352+43] = self.fake_ready_img
        # Paste title
        canvas[436:436+28, 154:154+92] = self.fake_title_img
        # Paste harvest
        canvas[488:488+63, 27:27+61] = self.fake_harvest_img
        # Paste use
        canvas[302:302+30, 279:279+100] = self.fake_use_img
        # Paste congrats
        canvas[163:163+27, 81:81+228] = self.fake_congrats_img
        return canvas

    def test_happy_path_skill_activated(self):
        """Scenario 1: Happy path - ready -> open drawer -> select harvest -> use -> congrats -> close -> MAIN_CITY."""
        sleep_calls = []
        sleep_before_first_esc = []
        use_click_sleep_index = []
        def track_sleep(seconds):
            sleep_calls.append(seconds)

        def record_first_esc(*args, **kwargs):
            sleep_before_first_esc.extend(sleep_calls[use_click_sleep_index[0]:])

        self.mock_recovery.press_esc.side_effect = record_first_esc
        task = CommanderSkillTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=track_sleep,
        )
        self._setup_mock_landmarks(task)
        original_click = task._click
        use_point = task.landmarks["btn_skill_use"].click_coords
        def track_click(x, y):
            original_click(x, y)
            if (x, y) == (int(use_point[0] * 400), int(use_point[1] * 652)):
                use_click_sleep_index.append(len(sleep_calls))
        task._click = track_click

        full_screen = self._create_full_screen()
        self.mock_recovery.capture_screenshot.return_value = full_screen

        result = task.run()

        self.assertEqual(result, CommanderSkillResult.SKILL_ACTIVATED)
        self.assertEqual(task.status()["state"], CommanderSkillState.COMPLETE.value)
        self.assertEqual(task.status()["result"], CommanderSkillResult.SKILL_ACTIVATED.value)
        self.assertEqual(task.lifecycle_state, "COMPLETED")
        self.assertTrue(task.last_result().success)

        # Verify clicks were issued: ready button, harvest icon, use button
        self.assertGreaterEqual(len(self.adapter.clicks), 3)

        # Use must remain visible for at least two seconds before the first ESC.
        self.assertGreaterEqual(sum(sleep_before_first_esc), 2.0)
        # The mock recovery reports MAIN_CITY after ESC #1, so ESC #2 is skipped.
        self.assertEqual(self.mock_recovery.press_esc.call_count, 1)

    def test_ready_threshold_default_is_042(self):
        self.assertEqual(CommanderSkillConfig().ready_threshold, 0.42)
        self.assertEqual(CommanderSkillTask.config_schema()["ready_threshold"]["default"], 0.42)

    def test_skill_on_cooldown_not_ready(self):
        """Scenario 2: Skill is on cooldown (button not found or on cooldown) -> immediate finish with SKILL_ON_COOLDOWN."""
        task = CommanderSkillTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self._setup_mock_landmarks(task)

        # Blank screen -> ready button not found
        blank_screen = np.zeros((652, 400, 3), dtype=np.uint8)
        self.mock_recovery.capture_screenshot.return_value = blank_screen

        result = task.run()

        self.assertEqual(result, CommanderSkillResult.SKILL_ON_COOLDOWN)
        self.assertEqual(task.status()["state"], CommanderSkillState.COMPLETE.value)
        self.assertEqual(task.status()["result"], CommanderSkillResult.SKILL_ON_COOLDOWN.value)
        self.assertEqual(task.lifecycle_state, "COMPLETED")
        self.assertTrue(task.last_result().success)
        # 0 clicks on game buttons
        self.assertEqual(len(self.adapter.clicks), 0)

    def test_skill_on_cooldown_missing_red_dot(self):
        """Scenario 3: Ready button shape matches but red notification dot is missing -> SKILL_ON_COOLDOWN."""
        task = CommanderSkillTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self._setup_mock_landmarks(task)

        # Create screen with button that has NO red dot
        canvas = np.zeros((652, 400, 3), dtype=np.uint8)
        ready_no_red = np.zeros((46, 43, 3), dtype=np.uint8)
        canvas[494:494+46, 352:352+43] = ready_no_red
        self.mock_recovery.capture_screenshot.return_value = canvas

        result = task.run()

        self.assertEqual(result, CommanderSkillResult.SKILL_ON_COOLDOWN)
        self.assertEqual(len(self.adapter.clicks), 0)

    def test_phone_cooldown_state_confirms_activation_without_congrats(self):
        """Phone UI may show badge removal plus timer instead of Congrats."""
        task = CommanderSkillTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        title = MagicMock()
        title.match.return_value = (True, 0.26, (202, 603))
        harvest = MagicMock()
        harvest.pattern = np.zeros((63, 61, 3), dtype=np.uint8)
        harvest.match.return_value = (True, 0.35, (53, 676))
        task.landmarks["title_commander_skills"] = title
        task.landmarks["icon_skill_harvest"] = harvest

        phone_screen = np.zeros((822, 400, 3), dtype=np.uint8)
        phone_screen[704:714, 20:80] = 150  # synthetic cooldown text

        self.assertTrue(task._check_harvest_cooldown_started(phone_screen))

    def test_phone_ready_badge_rejects_cooldown_confirmation(self):
        """A still-ready red badge must never be accepted as post-use cooldown."""
        task = CommanderSkillTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        title = MagicMock()
        title.match.return_value = (True, 0.26, (202, 603))
        harvest = MagicMock()
        harvest.pattern = np.zeros((63, 61, 3), dtype=np.uint8)
        harvest.match.return_value = (True, 0.16, (53, 676))
        task.landmarks["title_commander_skills"] = title
        task.landmarks["icon_skill_harvest"] = harvest

        phone_screen = np.zeros((822, 400, 3), dtype=np.uint8)
        phone_screen[704:714, 20:80] = 150
        phone_screen[647:655, 68:76, 2] = 220  # ready badge remains

        self.assertFalse(task._check_harvest_cooldown_started(phone_screen))

    def test_other_skill_ready_but_harvest_timer_returns_cooldown(self):
        """Global ready badge must not cause a cooled-down Harvest click."""
        task = CommanderSkillTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self._setup_mock_landmarks(task)
        full_screen = self._create_full_screen()
        self.mock_recovery.capture_screenshot.return_value = full_screen
        task.landmarks["icon_skill_harvest"].match = MagicMock(
            return_value=(False, 0.35, (53, 518))
        )
        task._check_harvest_cooldown_started = MagicMock(return_value=True)

        result = task.run()

        self.assertEqual(result, CommanderSkillResult.SKILL_ON_COOLDOWN)
        self.assertEqual(len(self.adapter.clicks), 1)  # open drawer only
        self.assertEqual(self.mock_recovery.press_esc.call_count, 1)

    def test_drawer_open_failed(self):
        """Scenario 4: Ready button clicked, but drawer title never appears -> DRAWER_OPEN_FAILED."""
        task = CommanderSkillTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self._setup_mock_landmarks(task)

        # Screen only has ready button, never shows title
        canvas = np.zeros((652, 400, 3), dtype=np.uint8)
        canvas[494:494+46, 352:352+43] = self.fake_ready_img
        self.mock_recovery.capture_screenshot.return_value = canvas

        result = task.run()

        self.assertEqual(result, CommanderSkillResult.DRAWER_OPEN_FAILED)
        self.assertEqual(task.status()["state"], CommanderSkillState.FAILED.value)
        self.assertEqual(task.lifecycle_state, "FAILED")
        self.assertFalse(task.last_result().success)
        self.assertEqual(task.last_result().error_code, CommanderSkillErrorCode.ERR_CS_DRAWER_OPEN_FAILED.value)
        # Should have attempted cleanup ESC
        self.assertGreaterEqual(self.mock_recovery.press_esc.call_count, 1)

    def test_harvest_skill_not_found(self):
        """Scenario 5: Drawer opens, but icon_skill_harvest is not found -> SKILL_NOT_FOUND."""
        task = CommanderSkillTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self._setup_mock_landmarks(task)

        # Screen has ready button and title, but NO harvest icon
        canvas = np.zeros((652, 400, 3), dtype=np.uint8)
        canvas[494:494+46, 352:352+43] = self.fake_ready_img
        canvas[436:436+28, 154:154+92] = self.fake_title_img
        self.mock_recovery.capture_screenshot.return_value = canvas

        result = task.run()

        self.assertEqual(result, CommanderSkillResult.SKILL_NOT_FOUND)
        self.assertEqual(task.lifecycle_state, "FAILED")
        self.assertEqual(task.last_result().error_code, CommanderSkillErrorCode.ERR_CS_SKILL_NOT_FOUND.value)
        self.assertGreaterEqual(self.mock_recovery.press_esc.call_count, 1)

    def test_use_button_not_available(self):
        """Scenario 6: Harvest skill selected, but Use button is missing or disabled -> USE_BUTTON_NOT_AVAILABLE."""
        task = CommanderSkillTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self._setup_mock_landmarks(task)

        # Screen has ready, title, harvest, but NO use button
        canvas = np.zeros((652, 400, 3), dtype=np.uint8)
        canvas[494:494+46, 352:352+43] = self.fake_ready_img
        canvas[436:436+28, 154:154+92] = self.fake_title_img
        canvas[488:488+63, 27:27+61] = self.fake_harvest_img
        self.mock_recovery.capture_screenshot.return_value = canvas

        result = task.run()

        self.assertEqual(result, CommanderSkillResult.USE_BUTTON_NOT_AVAILABLE)
        self.assertEqual(task.lifecycle_state, "FAILED")
        self.assertEqual(task.last_result().error_code, CommanderSkillErrorCode.ERR_CS_USE_BUTTON_NOT_AVAILABLE.value)

    def test_diamond_safety_guard_fail_closed(self):
        """Scenario 7: Safety invariant SR-CS-001: Diamond/recharge prompt detected -> fail-closed, NO gold/diamonds spent."""
        task = CommanderSkillTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self._setup_mock_landmarks(task)

        # Drawer opened and harvest selected, but close X modal detected (recharge/diamond purchase prompt)
        canvas = self._create_full_screen()
        self.mock_recovery.capture_screenshot.return_value = canvas
        self.mock_recovery.find_close_x_button.return_value = (350, 100)

        # Temporarily make congrats_vi not match so diamond prompt check detects it
        task.landmarks["header_congrats_vi"].match = MagicMock(return_value=(False, 1.0, (0, 0)))

        result = task.run()

        # Per SR-CS-001: MUST fail-closed or cancel immediately, returning SKILL_ON_COOLDOWN without spending diamonds
        self.assertEqual(result, CommanderSkillResult.SKILL_ON_COOLDOWN)
        # Verify ESC was pressed to dismiss modal
        self.assertGreaterEqual(self.mock_recovery.press_esc.call_count, 1)

    def test_entry_recovery_stabilization_failed(self):
        """Scenario 8: Initial screen cannot be stabilized to MAIN_CITY -> ENTRY_RECOVERY_FAILED."""
        self.mock_recovery.ensure_entry_state.return_value = (False, EntryState.UNKNOWN)
        self.mock_recovery.detect_state.return_value = (EntryState.UNKNOWN, 1.0)

        task = CommanderSkillTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self._setup_mock_landmarks(task)

        result = task.run()

        self.assertEqual(result, CommanderSkillResult.ENTRY_RECOVERY_FAILED)
        self.assertEqual(task.lifecycle_state, "FAILED")
        self.assertEqual(task.last_result().error_code, CommanderSkillErrorCode.ERR_CS_ENTRY_RECOVERY_FAILED.value)

    def test_final_main_city_recovery_failed(self):
        """Scenario 9: Skill activated, but UI fails to return to MAIN_CITY -> ENTRY_RECOVERY_FAILED."""
        task = CommanderSkillTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self._setup_mock_landmarks(task)

        full_screen = self._create_full_screen()
        self.mock_recovery.capture_screenshot.return_value = full_screen

        # First call to ensure_entry_state succeeds (initial), second call fails (final)
        self.mock_recovery.ensure_entry_state.side_effect = [
            (True, EntryState.MAIN_CITY),
            (False, EntryState.UNKNOWN),
        ]

        result = task.run()

        self.assertEqual(result, CommanderSkillResult.ENTRY_RECOVERY_FAILED)
        self.assertEqual(task.lifecycle_state, "FAILED")

    def test_cancellation(self):
        """Scenario 10: Task cancellation mid-flight -> CANCELLED."""
        task = CommanderSkillTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self._setup_mock_landmarks(task)

        # Cancel immediately before or during checking
        def cancel_hook(*args, **kwargs):
            task.cancel()
            return self._create_full_screen()

        self.mock_recovery.capture_screenshot.side_effect = cancel_hook

        result = task.run()

        self.assertEqual(result, CommanderSkillResult.CANCELLED)
        self.assertEqual(task.lifecycle_state, "CANCELLED")

    def test_application_contract_facets(self):
        """Scenario 11: Comprehensive verification of ADR-0005 contract facets."""
        # 1. Config schema facet
        schema = CommanderSkillTask.config_schema()
        self.assertIn("pattern_dir", schema)
        self.assertIn("ready_threshold", schema)
        self.assertIn("require_red_dot", schema)

        # 2. Lifecycle states and events facet
        events_received = []
        state_changes = []
        progress_updates = []

        task = CommanderSkillTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
            on_event=lambda e: events_received.append(e),
            on_state_change=lambda o, n: state_changes.append((o, n)),
            on_progress=lambda s, m: progress_updates.append((s, m)),
        )
        self._setup_mock_landmarks(task)

        # Initial lifecycle
        self.assertEqual(task.lifecycle_state, "READY")
        self.assertFalse(task.is_running())

        # Status check
        status = task.status()
        self.assertIn("lifecycle", status)
        self.assertIn("lifecycle_history", status)
        self.assertIn("progress_pct", status)

        # Run task
        self.mock_recovery.capture_screenshot.return_value = self._create_full_screen()
        result = task.run()

        self.assertEqual(result, CommanderSkillResult.SKILL_ACTIVATED)
        self.assertFalse(task.is_running())

        # Verify events
        event_types = [e["event_type"] for e in events_received]
        self.assertIn(CommanderSkillEventType.STATE_CHANGED.value, event_types)
        self.assertIn(CommanderSkillEventType.PROGRESS_UPDATED.value, event_types)
        self.assertIn(CommanderSkillEventType.COMPLETED.value, event_types)

        # Verify state changes
        self.assertGreater(len(state_changes), 0)
        self.assertGreater(len(progress_updates), 0)

        # Verify structured result
        last_res = task.last_result()
        self.assertIsNotNone(last_res)
        self.assertTrue(last_res.success)
        self.assertEqual(last_res.result_type, CommanderSkillResult.SKILL_ACTIVATED.value)
        self.assertIn("elapsed_time", last_res.payload)

    def test_pause_and_resume(self):
        """Scenario 12: Pause and resume transitions."""
        task = CommanderSkillTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        task._is_running = True
        task.lifecycle_state = "RUNNING"

        task.pause()
        self.assertEqual(task.lifecycle_state, "PAUSED")

        task.resume()
        self.assertEqual(task.lifecycle_state, "RUNNING")


if __name__ == "__main__":
    unittest.main()
