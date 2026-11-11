"""
test_bio_exploration_task.py - Unit test suite for BioExplorationTask.

Comprehensive offline testing covering:
1. Happy path: Radar found -> open panel -> Purple selected -> dispatch explore -> animation -> claim -> close congrats -> return to MAIN_CITY.
2. No exploration available: Radar icon not found -> clean early exit NO_EXPLORATION_AVAILABLE.
3. Old reward claiming: btn_bio_claim_reward present upon opening panel -> claimed and congrats dismissed before exploration rounds.
4. Free refresh logic: Refreshes when only Blue/Green present and 'Miễn phí' button is available -> selects Purple once refreshed.
5. STRICT SAFETY GUARD: When free refresh runs out (no 'Miễn phí' button), NEVER clicks refresh (no gold/diamond spend) -> selects highest tier (Blue > Green).
6. Fail-closed panel open failure: Radar clicked but panel fails to open -> PANEL_OPEN_FAILED, ERR-BE-PANEL_OPEN_FAILED.
7. All slots busy: No explore buttons available -> ALL_SLOTS_BUSY.
8. Cooperative cancellation: Task cancelled mid-execution -> CANCELLED.
9. Entry recovery failure: Unable to achieve or restore MAIN_CITY -> ENTRY_RECOVERY_FAILED.
10. ADR-0005 contract validation: 10 lifecycle states, config_schema, event streaming, status(), last_result().
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, call

import numpy as np

# Ensure scratch and repo roots are in sys.path
SCRATCH_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_DIR = r"D:\Automation AI Tool\AOZ_BIOCHEMICAL"
if SCRATCH_DIR not in sys.path:
    sys.path.insert(0, SCRATCH_DIR)
if REPO_DIR not in sys.path:
    sys.path.insert(0, REPO_DIR)

from bio_exploration_task import (
    BioExplorationConfig,
    BioExplorationErrorCode,
    BioExplorationEventType,
    BioExplorationResult,
    BioExplorationState,
    BioExplorationTask,
    BioExplorationTaskResult,
)
from entry_recovery import EntryState


class MockAdapter:
    """Mock LDPlayer adapter recording clicks, keyevents, and calls."""

    def __init__(self):
        self.clicks = []
        self.keyevents = []
        self.keys = []

    def click(self, x: int, y: int) -> None:
        self.clicks.append((x, y))

    def android_keyevent(self, keycode: int) -> None:
        self.keyevents.append(keycode)

    def send_key(self, key: str) -> None:
        self.keys.append(key)


class TestBioExplorationTask(unittest.TestCase):
    """Test suite for BioExplorationTask."""

    def setUp(self):
        self.adapter = MockAdapter()
        self.mock_recovery = MagicMock()
        self.dummy_screen = np.zeros((652, 400, 3), dtype=np.uint8)

        self.mock_recovery.capture_screenshot.return_value = self.dummy_screen
        self.mock_recovery.ensure_entry_state.return_value = (True, EntryState.MAIN_CITY)
        self.mock_recovery.dismiss_all_popups.return_value = None

        self.config = BioExplorationConfig(
            max_stabilize_attempts=2,
            max_exploration_rounds=1,
            max_refresh_attempts=3,
            mining_animation_delay_s=0.01,
            post_click_delay_s=0.01,
            pattern_dir=os.path.join(REPO_DIR, "patterns", "NewTasks"),
            timeout_s=5.0,
        )

    def test_no_exploration_available_when_radar_absent(self):
        """Scenario 2: When floating radar is not on screen, exit with NO_EXPLORATION_AVAILABLE safely."""
        task = BioExplorationTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        # Mock _detect_pattern to return False for radar
        task._detect_pattern = MagicMock(return_value=(False, 1.0))

        result = task.run()

        self.assertEqual(result, BioExplorationResult.NO_EXPLORATION_AVAILABLE)
        self.assertEqual(task.status()["state"], BioExplorationState.COMPLETE.value)
        self.assertEqual(task.lifecycle_state, "COMPLETED")
        self.assertTrue(task.last_result().success)
        # Should not click anything or send ESC
        self.assertEqual(len(self.adapter.clicks), 0)
        self.assertEqual(len(self.adapter.keyevents), 0)

    def test_happy_path_purple_immediate_dispatch(self):
        """Scenario 1: Radar found -> panel opens -> slot 0 has Purple -> explore -> mining -> claim -> close."""
        task = BioExplorationTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        def mock_detect_pattern(name, screen, threshold=None):
            if name == "icon_bio_radar_floating":
                return True, 0.05
            if name == "title_bio_exploration":
                return True, 0.05
            if name == "btn_bio_claim_reward":
                return False, 1.0  # No old rewards
            if name == "title_bio_mining":
                return True, 0.05
            if name == "header_congrats_vi":
                return True, 0.05
            return False, 1.0

        task._detect_pattern = MagicMock(side_effect=mock_detect_pattern)
        task._is_slot_explorable = MagicMock(return_value=True)

        def mock_detect_tier(screen, slot_idx):
            if slot_idx == 0:
                return BioExplorationTask.TIER_PURPLE, 0.02
            elif slot_idx == 1:
                return BioExplorationTask.TIER_GREEN, 0.04
            else:
                return BioExplorationTask.TIER_BLUE, 0.03

        task._detect_slot_tier = MagicMock(side_effect=mock_detect_tier)

        result = task.run()

        self.assertEqual(result, BioExplorationResult.EXPLORATION_DISPATCHED)
        self.assertEqual(task.status()["state"], BioExplorationState.COMPLETE.value)
        self.assertEqual(task.lifecycle_state, "COMPLETED")
        self.assertTrue(task.last_result().success)

        # Verify clicks:
        # 1. Radar click
        # 2. Explore slot 0 click
        # 3. Mining claim click
        self.assertGreaterEqual(len(self.adapter.clicks), 3)

        # Verify ESC sent for congrats popup and final close panel
        self.assertGreaterEqual(self.mock_recovery.press_esc.call_count, 2)

    def test_old_reward_claimed_before_exploration(self):
        """Scenario 3: Old reward present on exploration panel -> claimed before exploration starts."""
        task = BioExplorationTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        claim_counts = [0]

        def mock_detect_pattern(name, screen, threshold=None):
            if name == "icon_bio_radar_floating":
                return True, 0.05
            if name == "title_bio_exploration":
                return True, 0.05
            if name == "btn_bio_claim_reward":
                claim_counts[0] += 1
                return True, 0.05
            if name == "header_congrats_vi":
                return True, 0.05
            return False, 1.0

        task._detect_pattern = MagicMock(side_effect=mock_detect_pattern)
        task._is_slot_explorable = MagicMock(return_value=True)
        task._detect_slot_tier = MagicMock(return_value=(BioExplorationTask.TIER_PURPLE, 0.02))

        result = task.run()

        self.assertEqual(result, BioExplorationResult.EXPLORATION_DISPATCHED)
        self.assertTrue(task.last_result().success)
        # claim reward checked at least twice (old claim + mining claim)
        self.assertGreaterEqual(claim_counts[0], 2)

    def test_free_refresh_finds_purple(self):
        """Scenario 4: Initially no Purple -> Free refresh clicked -> Purple appears on round 2 -> dispatched."""
        task = BioExplorationTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        refresh_called = [0]

        def mock_detect_pattern(name, screen, threshold=None):
            if name == "icon_bio_radar_floating":
                return True, 0.05
            if name == "title_bio_exploration":
                return True, 0.05
            if name == "btn_bio_claim_reward":
                return False, 1.0
            if name == "btn_bio_refresh_free":
                return True, 0.05  # Free refresh button visible
            if name == "title_bio_mining":
                return True, 0.05
            if name == "header_congrats_vi":
                return True, 0.05
            return False, 1.0

        task._detect_pattern = MagicMock(side_effect=mock_detect_pattern)
        task._is_slot_explorable = MagicMock(return_value=True)

        def mock_detect_tier(screen, slot_idx):
            if refresh_called[0] == 0:
                # First check: only Green and Blue
                return BioExplorationTask.TIER_GREEN, 0.05
            else:
                # After refresh: slot 1 has Purple!
                if slot_idx == 1:
                    return BioExplorationTask.TIER_PURPLE, 0.02
                return BioExplorationTask.TIER_BLUE, 0.05

        def mock_click_box(box, screen):
            if box == task.patterns["btn_bio_refresh_free"].ref_box:
                refresh_called[0] += 1
            task.adapter.click(100, 100)

        task._detect_slot_tier = MagicMock(side_effect=mock_detect_tier)
        task._click_box = MagicMock(side_effect=mock_click_box)

        result = task.run()

        self.assertEqual(result, BioExplorationResult.EXPLORATION_DISPATCHED)
        self.assertEqual(refresh_called[0], 1)
        self.assertTrue(task.last_result().success)

    def test_strict_safety_guard_no_free_refresh_selects_highest_tier(self):
        """Scenario 5: STRICT SAFETY RULE: When 'Miễn phí' is absent, NEVER click refresh -> pick Blue > Green."""
        task = BioExplorationTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        clicked_boxes = []

        def mock_detect_pattern(name, screen, threshold=None):
            if name == "icon_bio_radar_floating":
                return True, 0.05
            if name == "title_bio_exploration":
                return True, 0.05
            if name == "btn_bio_claim_reward":
                return False, 1.0
            if name == "btn_bio_refresh_free":
                # ABSENT (showing Gold/Diamonds instead of 'Miễn phí')
                return False, 1.0
            if name == "title_bio_mining":
                return True, 0.05
            if name == "header_congrats_vi":
                return True, 0.05
            return False, 1.0

        task._detect_pattern = MagicMock(side_effect=mock_detect_pattern)
        task._is_slot_explorable = MagicMock(return_value=True)

        # Slot 0 has Green, Slot 1 has Blue, Slot 2 has Green
        def mock_detect_tier(screen, slot_idx):
            if slot_idx == 1:
                return BioExplorationTask.TIER_BLUE, 0.02
            return BioExplorationTask.TIER_GREEN, 0.04

        def mock_click_box(box, screen):
            clicked_boxes.append(box)

        task._detect_slot_tier = MagicMock(side_effect=mock_detect_tier)
        task._click_box = MagicMock(side_effect=mock_click_box)

        result = task.run()

        self.assertEqual(result, BioExplorationResult.EXPLORATION_DISPATCHED)
        # Verify btn_bio_refresh_free was NEVER clicked!
        ref_refresh = task.patterns["btn_bio_refresh_free"].ref_box
        self.assertNotIn(ref_refresh, clicked_boxes)

        # Verify that slot 1 (Blue) was selected for explore!
        slot_1_explore = task.SLOT_EXPLORE_BOXES[1]
        self.assertIn(slot_1_explore, clicked_boxes)

    def test_panel_open_failed_fails_closed(self):
        """Scenario 6: Radar clicked but exploration panel does not open -> PANEL_OPEN_FAILED."""
        task = BioExplorationTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        def mock_detect_pattern(name, screen, threshold=None):
            if name == "icon_bio_radar_floating":
                return True, 0.05
            if name == "title_bio_exploration":
                return False, 1.0  # Never opens
            return False, 1.0

        task._detect_pattern = MagicMock(side_effect=mock_detect_pattern)

        result = task.run()

        self.assertEqual(result, BioExplorationResult.PANEL_OPEN_FAILED)
        self.assertEqual(task.status()["state"], BioExplorationState.FAILED.value)
        self.assertEqual(task.lifecycle_state, "FAILED")
        self.assertFalse(task.last_result().success)
        self.assertEqual(
            task.last_result().error_code,
            BioExplorationErrorCode.ERR_PANEL_OPEN_FAILED.value,
        )

    def test_all_slots_busy_terminates_safely(self):
        """Scenario 7: Exploration panel opens but no slot is explorable -> ALL_SLOTS_BUSY."""
        task = BioExplorationTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        def mock_detect_pattern(name, screen, threshold=None):
            if name == "icon_bio_radar_floating":
                return True, 0.05
            if name == "title_bio_exploration":
                return True, 0.05
            return False, 1.0

        task._detect_pattern = MagicMock(side_effect=mock_detect_pattern)
        # All slots busy
        task._is_slot_explorable = MagicMock(return_value=False)

        result = task.run()

        self.assertEqual(result, BioExplorationResult.ALL_SLOTS_BUSY)
        self.assertTrue(task.last_result().success)
        self.assertEqual(task.lifecycle_state, "COMPLETED")

    def test_cooperative_cancellation(self):
        """Scenario 8: Cancellation requested mid-execution -> CANCELLED."""
        task = BioExplorationTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        def cancel_on_radar(*args, **kwargs):
            task.cancel()
            return True, 0.05

        task._detect_pattern = MagicMock(side_effect=cancel_on_radar)

        result = task.run()

        self.assertEqual(result, BioExplorationResult.CANCELLED)
        self.assertEqual(task.lifecycle_state, "CANCELLED")
        self.assertFalse(task.last_result().success)

    def test_entry_recovery_failure(self):
        """Scenario 9: Cannot achieve MAIN_CITY entry state -> ENTRY_RECOVERY_FAILED."""
        self.mock_recovery.ensure_entry_state.return_value = (False, EntryState.UNKNOWN)

        task = BioExplorationTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, BioExplorationResult.ENTRY_RECOVERY_FAILED)
        self.assertEqual(task.lifecycle_state, "FAILED")
        self.assertFalse(task.last_result().success)
        self.assertEqual(
            task.last_result().error_code,
            BioExplorationErrorCode.ERR_ENTRY_RECOVERY_FAILED.value,
        )

    def test_adr0005_contract_compliance(self):
        """Scenario 10: Contract schema, lifecycle history, event emission."""
        events_received = []

        def on_event(evt):
            events_received.append(evt)

        task = BioExplorationTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
            on_event=on_event,
        )

        # 1. Config schema
        schema = BioExplorationTask.config_schema()
        self.assertIn("max_exploration_rounds", schema)
        self.assertIn("max_refresh_attempts", schema)
        self.assertIn("mining_animation_delay_s", schema)

        # 2. Initial lifecycle
        self.assertEqual(task.lifecycle_state, "READY")

        # 3. Quick run
        task._detect_pattern = MagicMock(return_value=(False, 1.0))
        result = task.run()

        # 4. Status snapshot
        st = task.status()
        self.assertEqual(st["result"], BioExplorationResult.NO_EXPLORATION_AVAILABLE.value)
        self.assertEqual(st["lifecycle"], "COMPLETED")
        self.assertFalse(st["is_running"])

        # 5. Last result
        last = task.last_result()
        self.assertIsNotNone(last)
        self.assertTrue(last.success)
        self.assertEqual(last.result_type, BioExplorationResult.NO_EXPLORATION_AVAILABLE.value)

        # 6. Events emitted
        event_types = [e["event_type"] for e in events_received]
        self.assertIn(BioExplorationEventType.STATE_CHANGED.value, event_types)
        self.assertIn(BioExplorationEventType.COMPLETED.value, event_types)

    def test_detect_slot_tier_multi_item_purple_color_profile(self):
        """Verify that a purple reward item in the second position of a row is detected as PURPLE."""
        task = BioExplorationTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        # Create synthetic screen (652, 400, 3)
        screen = np.zeros((652, 400, 3), dtype=np.uint8)
        # In slot 0: Row y in [0.3206..0.3926] -> [209..256]
        # Primary tier item box (x: [0.13..0.245] -> [52..98]): Purple
        y1, y2 = int(0.3206 * 652), int(0.3926 * 652)
        screen[y1:y2, 52:98] = [180, 50, 160]  # Purple primary item

        tier, score = task._detect_slot_tier(screen, 0)
        self.assertEqual(tier, BioExplorationTask.TIER_PURPLE)

    def test_detect_slot_tier_blue_fallback(self):
        """Verify that when no purple is present, blue item in a row is detected as BLUE."""
        task = BioExplorationTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        screen = np.zeros((652, 400, 3), dtype=np.uint8)
        y1, y2 = int(0.5107 * 652), int(0.5813 * 652)
        # Blue item in BGR: [180, 120, 50]
        screen[y1:y2, 44:98] = [180, 120, 50]

        tier, score = task._detect_slot_tier(screen, 1)
        self.assertEqual(tier, BioExplorationTask.TIER_BLUE)

    def test_refreshes_up_to_3_times_before_falling_back_to_blue(self):
        """Verify that when no purple is found, exactly 3 free refreshes are executed before picking Blue > Green."""
        task = BioExplorationTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        refresh_clicks = [0]

        def mock_detect_pattern(name, screen, threshold=None):
            if name == "icon_bio_radar_floating":
                return True, 0.05
            if name == "title_bio_exploration":
                return True, 0.05
            if name == "btn_bio_claim_reward":
                return False, 1.0
            if name == "btn_bio_refresh_free":
                return True, 0.05
            if name == "title_bio_mining":
                return True, 0.05
            if name == "header_congrats_vi":
                return True, 0.05
            return False, 1.0

        def mock_detect_tier(screen, slot_idx):
            # Only Green and Blue available, never Purple
            if slot_idx == 2:
                return BioExplorationTask.TIER_BLUE, 0.05
            return BioExplorationTask.TIER_GREEN, 0.05

        def mock_click_box(box, screen):
            if box == task.patterns["btn_bio_refresh_free"].ref_box:
                refresh_clicks[0] += 1

        task._detect_pattern = MagicMock(side_effect=mock_detect_pattern)
        task._is_slot_explorable = MagicMock(return_value=True)
        task._detect_slot_tier = MagicMock(side_effect=mock_detect_tier)
        task._click_box = MagicMock(side_effect=mock_click_box)

        result = task.run()

        self.assertEqual(result, BioExplorationResult.EXPLORATION_DISPATCHED)
        # Exactly 3 refreshes must be used!
        self.assertEqual(refresh_clicks[0], 3)
        self.assertTrue(task.last_result().success)

    def test_premium_spend_prompt_aborts_without_prompt_interaction(self):
        """A diamond prompt is terminal and is never confirmed or dismissed."""
        task = BioExplorationTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        def mock_detect_pattern(name, screen, threshold=None):
            visible = {
                "icon_bio_radar_floating",
                "title_bio_exploration",
                "title_bio_mining",
                "prompt_bio_diamond_spend",
            }
            return (name in visible, 0.05 if name in visible else 1.0)

        task._detect_pattern = MagicMock(side_effect=mock_detect_pattern)
        task._is_slot_explorable = MagicMock(return_value=True)
        task._detect_slot_tier = MagicMock(
            return_value=(BioExplorationTask.TIER_PURPLE, 0.02)
        )

        result = task.run()

        self.assertEqual(result, BioExplorationResult.PREMIUM_SPEND_BLOCKED)
        self.assertEqual(
            task.last_result().error_code,
            BioExplorationErrorCode.ERR_PREMIUM_SPEND_BLOCKED.value,
        )
        # Only the radar and selected free exploration action were clicked.
        self.assertEqual(len(self.adapter.clicks), 2)
        self.mock_recovery.press_esc.assert_not_called()

    def test_panel_retraction_uses_close_landmark_without_esc(self):
        """Drawer retraction uses the detected Close-X and never a blind coordinate/ESC."""
        task = BioExplorationTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self.mock_recovery.find_close_x_button.return_value = (351, 77)

        self.assertTrue(task._close_exploration_panel())

        self.mock_recovery.find_close_x_button.assert_called_once_with(self.dummy_screen)
        self.mock_recovery.click.assert_called_once_with(351, 77)
        self.mock_recovery.press_esc.assert_not_called()
        self.assertEqual(self.adapter.clicks, [])

    def test_config_rejects_unsafe_values(self):
        """Strong configuration validation rejects negative limits and invalid thresholds."""
        with self.assertRaises(ValueError):
            BioExplorationConfig(max_refresh_attempts=-1)
        with self.assertRaises(ValueError):
            BioExplorationConfig(threshold=1.01)


if __name__ == "__main__":
    unittest.main()


