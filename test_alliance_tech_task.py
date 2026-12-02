"""
test_alliance_tech_task.py - Unit test suite for AllianceTechTask.

Tests offline functionality, ADR-0005 contract compliance, safety rules,
and fail-closed behavior using mock adapters and mock entry recovery.
"""

import os
import sys
import unittest
from unittest.mock import MagicMock, patch

import numpy as np

# Ensure scratch directory and AOZ directory are on sys.path
SCRATCH_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRATCH_DIR not in sys.path:
    sys.path.insert(0, SCRATCH_DIR)

from alliance_tech_task import (
    AllianceTechConfig,
    AllianceTechErrorCode,
    AllianceTechEventType,
    AllianceTechResult,
    AllianceTechState,
    AllianceTechTask,
    AllianceTechTaskResult,
    AllianceTechTemplate,
    EntryState,
)


class MockAdapter:
    """Mock emulator adapter tracking clicks and key events."""

    def __init__(self):
        self.clicks = []
        self.keys = []

    def click(self, x: int, y: int) -> None:
        self.clicks.append((x, y))

    def press_key(self, key: str) -> None:
        self.keys.append(key)

    def android_keyevent(self, code: int) -> None:
        if code == 4:
            self.keys.append("esc")
        else:
            self.keys.append(str(code))

    def send_key(self, key: str) -> None:
        if key in ("{ESC}", "ESC", "esc"):
            self.keys.append("esc")
        else:
            self.keys.append(key)


class TestAllianceTechTask(unittest.TestCase):
    """Offline unit test suite for AllianceTechTask covering all branches."""

    def setUp(self):
        overlay = patch.object(AllianceTechTask, '_cleanup_overlay_present', lambda *a: True)
        overlay.start()
        self.addCleanup(overlay.stop)
        self.adapter = MockAdapter()
        self.mock_recovery = MagicMock()
        self.dummy_screen = np.zeros((652, 400, 3), dtype=np.uint8)

        # Default recovery behavior: game is already at MAIN_CITY
        self.mock_recovery.capture_screenshot.return_value = self.dummy_screen
        self.mock_recovery.ensure_entry_state.return_value = (True, EntryState.MAIN_CITY)
        self.mock_recovery.detect_state.return_value = (EntryState.MAIN_CITY, 0.05)
        self.mock_recovery.press_esc.side_effect = lambda: self.adapter.press_key("esc")
        self.mock_recovery.click.side_effect = lambda x, y: self.adapter.click(x, y)

        self.config = AllianceTechConfig(
            max_individual_donations=4,
            accept_quick_donate=True,
            timeout_s=10.0,
            pattern_dir="patterns",
        )

    def test_happy_path_with_recommended_star_and_quick_donate(self):
        """
        Happy path:
        1. MAIN_CITY verified.
        2. Drawer opened via arrow.
        3. Slot has donation chances (> 0).
        4. Star tech found and clicked.
        5. Detail modal opens.
        6. Donate click triggers quick donate 12x popup.
        7. Green confirmation button clicked.
        8. Modals closed via ESC, panel closed via island -> SUCCESS.
        """
        task = AllianceTechTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        click_count = [0]

        def mock_detect(name, screenshot, threshold=None, search_roi=True):
            if name == "frame_quick_menu_arrow":
                return True, 0.95, (10, 250), (0, 240, 20, 260)
            if name == "slot_alliance_donation":
                return True, 0.95, (200, 380), (170, 370, 230, 390)
            if name == "badge_donation_zero_chances":
                return False, 0.10, None, None
            if name == "header_alliance_tech":
                return True, 0.95, (200, 20), (130, 5, 270, 30)
            if name == "icon_tech_recommended_star":
                return True, 0.95, (45, 145), (35, 135, 55, 155)
            if name == "header_tech_donation_detail":
                return True, 0.95, (200, 160), (160, 150, 240, 180)
            if name == "popup_tech_cooldown_reset":
                return False, 0.10, None, None
            if name == "btn_alliance_donate_blue":
                return True, 0.95, (120, 420), (60, 400, 180, 430)
            if name == "btn_quick_donate_confirm_green":
                # Quick donate appears after 1st click
                if click_count[0] >= 1:
                    return True, 0.95, (100, 360), (30, 345, 160, 380)
                return False, 0.10, None, None
            if name == "frame_main_city_island":
                return True, 0.95, (40, 620), (10, 600, 70, 640)
            return False, 0.0, None, None

        def wrapped_click(x, y):
            self.adapter.click(x, y)
            if (x, y) == (120, 420):
                click_count[0] += 1

        task._detect_template = mock_detect
        task._click = wrapped_click

        result = task.run()

        self.assertEqual(result, AllianceTechResult.SUCCESS)
        self.assertEqual(task.status()["state"], AllianceTechState.COMPLETE.value)
        self.assertEqual(task.last_result().payload["target_type"], "RECOMMENDED_STAR")
        self.assertTrue(task.last_result().payload["quick_donate_accepted"])
        self.assertEqual(task.last_result().payload["chances_donated"], 13)  # 1 individual + 12 quick
        self.assertIn("esc", self.adapter.keys)
        self.assertFalse(task.is_running())

    def test_zero_chances_clean_exit(self):
        """
        Zero chances guard:
        1. MAIN_CITY verified.
        2. Drawer opened.
        3. badge_donation_zero_chances detected.
        4. Closes drawer via island icon immediately.
        5. Terminates cleanly with NO_CHANCES_REMAINING without opening tech screen.
        """
        task = AllianceTechTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        def mock_detect(name, screenshot, threshold=None, search_roi=True):
            if name == "frame_quick_menu_arrow":
                return True, 0.95, (10, 250), (0, 240, 20, 260)
            if name == "slot_alliance_donation":
                return True, 0.95, (200, 380), (170, 370, 230, 390)
            if name == "badge_donation_zero_chances":
                return True, 0.95, (200, 430), (170, 420, 230, 440)
            if name == "frame_main_city_island":
                return True, 0.95, (40, 620), (10, 600, 70, 640)
            return False, 0.0, None, None

        task._detect_template = mock_detect

        result = task.run()

        self.assertEqual(result, AllianceTechResult.SKIPPED_NO_DONATION)
        self.assertEqual(task.status()["state"], AllianceTechState.COMPLETE.value)
        self.assertTrue(task.last_result().success)
        self.assertEqual(task.last_result().payload["chances_donated"], 0)
        # Island icon was clicked to close panel
        self.assertIn((40, 620), self.adapter.clicks)

    def test_fallback_to_top_item_when_no_star(self):
        """
        Fallback anchor:
        When icon_tech_recommended_star is NOT found, top_item_donation_tech
        is detected and its center is clicked.
        """
        task = AllianceTechTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        def mock_detect(name, screenshot, threshold=None, search_roi=True):
            if name == "frame_quick_menu_arrow":
                return True, 0.95, (10, 250), (0, 240, 20, 260)
            if name == "slot_alliance_donation":
                return True, 0.95, (200, 380), (170, 370, 230, 390)
            if name == "badge_donation_zero_chances":
                return False, 0.10, None, None
            if name == "header_alliance_tech":
                return True, 0.95, (200, 20), (130, 5, 270, 30)
            if name == "icon_tech_recommended_star":
                # No star found
                return False, 0.10, None, None
            if name == "top_item_donation_tech":
                # Fallback item found at center (200, 165)
                return True, 0.92, (200, 165), (40, 134, 360, 198)
            if name == "header_tech_donation_detail":
                return True, 0.95, (200, 160), (160, 150, 240, 180)
            if name == "popup_tech_cooldown_reset":
                return False, 0.10, None, None
            if name == "btn_alliance_donate_blue":
                # Return button once then disappears
                if len(self.adapter.clicks) < 5:
                    return True, 0.95, (120, 420), (60, 400, 180, 430)
                return False, 0.10, None, None
            if name == "btn_quick_donate_confirm_green":
                return False, 0.10, None, None
            if name == "frame_main_city_island":
                return True, 0.95, (40, 620), (10, 600, 70, 640)
            return False, 0.0, None, None

        task._detect_template = mock_detect

        result = task.run()

        self.assertEqual(result, AllianceTechResult.SUCCESS)
        self.assertEqual(task.last_result().payload["target_type"], "TOP_ITEM_FALLBACK")
        # Center of top_item_donation_tech was clicked
        self.assertIn((200, 165), self.adapter.clicks)

    def test_cooldown_popup_dismissed_strictly_by_esc(self):
        """
        Cooldown Gold Guard (SR-AT-005):
        When popup_tech_cooldown_reset appears, task sends ESC strictly.
        Zero button clicks on the popup.
        """
        task = AllianceTechTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        click_count = [0]

        def mock_detect(name, screenshot, threshold=None, search_roi=True):
            if name == "frame_quick_menu_arrow":
                return True, 0.95, (10, 250), (0, 240, 20, 260)
            if name == "slot_alliance_donation":
                return True, 0.95, (200, 380), (170, 370, 230, 390)
            if name == "badge_donation_zero_chances":
                return False, 0.10, None, None
            if name == "header_alliance_tech":
                return True, 0.95, (200, 20), (130, 5, 270, 30)
            if name == "icon_tech_recommended_star":
                return True, 0.95, (45, 145), (35, 135, 55, 155)
            if name == "header_tech_donation_detail":
                return True, 0.95, (200, 160), (160, 150, 240, 180)
            if name == "btn_quick_donate_confirm_green":
                return False, 0.10, None, None
            if name == "popup_tech_cooldown_reset":
                # Cooldown popup appears after 2 clicks
                if click_count[0] >= 2:
                    return True, 0.95, (200, 200), (120, 180, 280, 220)
                return False, 0.10, None, None
            if name == "btn_alliance_donate_blue":
                return True, 0.95, (120, 420), (60, 400, 180, 430)
            if name == "frame_main_city_island":
                return True, 0.95, (40, 620), (10, 600, 70, 640)
            return False, 0.0, None, None

        def wrapped_click(x, y):
            self.adapter.click(x, y)
            if (x, y) == (120, 420):
                click_count[0] += 1

        task._detect_template = mock_detect
        task._click = wrapped_click

        result = task.run()

        self.assertEqual(result, AllianceTechResult.SUCCESS)
        self.assertTrue(task.last_result().payload["cooldown_reached"])
        self.assertEqual(task.last_result().payload["chances_donated"], 2)
        # ESC sent for cooldown dismiss + detail modal + tech screen
        esc_count = self.adapter.keys.count("esc")
        self.assertGreaterEqual(esc_count, 3)

    def test_normal_four_clicks_without_popup(self):
        """
        Donation ceiling (SR-AT-004):
        Bypasses after 4 clicks when no popups appear.
        """
        task = AllianceTechTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        def mock_detect(name, screenshot, threshold=None, search_roi=True):
            if name == "frame_quick_menu_arrow":
                return True, 0.95, (10, 250), (0, 240, 20, 260)
            if name == "slot_alliance_donation":
                return True, 0.95, (200, 380), (170, 370, 230, 390)
            if name == "badge_donation_zero_chances":
                return False, 0.10, None, None
            if name == "header_alliance_tech":
                return True, 0.95, (200, 20), (130, 5, 270, 30)
            if name == "icon_tech_recommended_star":
                return True, 0.95, (45, 145), (35, 135, 55, 155)
            if name == "header_tech_donation_detail":
                return True, 0.95, (200, 160), (160, 150, 240, 180)
            if name == "popup_tech_cooldown_reset":
                return False, 0.10, None, None
            if name == "btn_quick_donate_confirm_green":
                return False, 0.10, None, None
            if name == "btn_alliance_donate_blue":
                return True, 0.95, (120, 420), (60, 400, 180, 430)
            if name == "frame_main_city_island":
                return True, 0.95, (40, 620), (10, 600, 70, 640)
            return False, 0.0, None, None

        task._detect_template = mock_detect

        result = task.run()

        self.assertEqual(result, AllianceTechResult.SUCCESS)
        self.assertEqual(task.last_result().payload["chances_donated"], 4)
        blue_clicks = [c for c in self.adapter.clicks if c == (120, 420)]
        self.assertEqual(len(blue_clicks), 4)

    def test_fail_closed_invalid_entry_state(self):
        """Fail-closed on invalid entry state."""
        self.mock_recovery.ensure_entry_state.return_value = (False, EntryState.UNKNOWN)

        task = AllianceTechTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, AllianceTechResult.ENTRY_STATE_INVALID)
        self.assertEqual(task.status()["state"], AllianceTechState.FAILED.value)
        self.assertEqual(task.status()["error_code"], AllianceTechErrorCode.ERR_ENTRY_STATE_INVALID.value)

    def test_panel_open_failed(self):
        """Fails closed when quick menu arrow cannot be located."""
        task = AllianceTechTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        # Arrow not detected
        task._detect_template = lambda *args, **kwargs: (False, 0.1, None, None)

        result = task.run()

        self.assertEqual(result, AllianceTechResult.PANEL_OPEN_FAILED)
        self.assertEqual(task.status()["error_code"], AllianceTechErrorCode.ERR_PANEL_OPEN_FAILED.value)

    def test_donation_slot_not_found(self):
        """Fails closed when donation slot is missing in panel."""
        task = AllianceTechTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        def mock_detect(name, screenshot, threshold=None, search_roi=True):
            if name == "frame_quick_menu_arrow":
                return True, 0.95, (10, 250), (0, 240, 20, 260)
            return False, 0.0, None, None

        task._detect_template = mock_detect

        result = task.run()

        self.assertEqual(result, AllianceTechResult.DONATION_SLOT_NOT_FOUND)
        self.assertEqual(task.status()["error_code"], AllianceTechErrorCode.ERR_DONATION_SLOT.value)

    def test_tech_screen_load_failed(self):
        """Fails closed when tech screen does not load after clicking slot."""
        task = AllianceTechTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        def mock_detect(name, screenshot, threshold=None, search_roi=True):
            if name == "frame_quick_menu_arrow":
                return True, 0.95, (10, 250), (0, 240, 20, 260)
            if name == "slot_alliance_donation":
                return True, 0.95, (200, 380), (170, 370, 230, 390)
            if name == "badge_donation_zero_chances":
                return False, 0.10, None, None
            # header_alliance_tech not found
            return False, 0.0, None, None

        task._detect_template = mock_detect

        result = task.run()

        self.assertEqual(result, AllianceTechResult.TECH_SCREEN_LOAD_FAILED)
        self.assertEqual(task.status()["error_code"], AllianceTechErrorCode.ERR_TECH_SCREEN.value)

    def test_donation_target_not_found(self):
        """Fails closed when neither star nor top item is found."""
        task = AllianceTechTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        def mock_detect(name, screenshot, threshold=None, search_roi=True):
            if name == "frame_quick_menu_arrow":
                return True, 0.95, (10, 250), (0, 240, 20, 260)
            if name == "slot_alliance_donation":
                return True, 0.95, (200, 380), (170, 370, 230, 390)
            if name == "badge_donation_zero_chances":
                return False, 0.10, None, None
            if name == "header_alliance_tech":
                return True, 0.95, (200, 20), (130, 5, 270, 30)
            # Both star and top item absent
            return False, 0.0, None, None

        task._detect_template = mock_detect

        result = task.run()

        self.assertEqual(result, AllianceTechResult.DONATION_TARGET_NOT_FOUND)
        self.assertEqual(task.status()["error_code"], AllianceTechErrorCode.ERR_TARGET_NOT_FOUND.value)

    def test_cancellation_token_handling(self):
        """Cancellation token stops task gracefully."""
        task = AllianceTechTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        # Cancel immediately
        cancel_token = MagicMock(return_value=True)
        result = task.run(cancel_token=cancel_token)

        self.assertEqual(result, AllianceTechResult.CANCELLED)
        self.assertEqual(task.status()["lifecycle"], "CANCELLED")

    def test_adr_0005_contract_compliance(self):
        """Verifies schema, status, dataclass and lifecycle adherence."""
        schema = AllianceTechTask.config_schema()
        self.assertIn("max_individual_donations", schema)
        self.assertIn("accept_quick_donate", schema)
        self.assertIn("timeout_s", schema)

        task = AllianceTechTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
        )
        self.assertEqual(task.lifecycle_state, "CREATED")
        st = task.status()
        self.assertIn("lifecycle", st)
        self.assertIn("last_result", st)
        self.assertIn("error_code", st)
        self.assertFalse(task.is_running())

    def test_events_and_callbacks(self):
        """Verifies state_change, progress and event streaming."""
        state_changes = []
        progress_steps = []
        events = []

        task = AllianceTechTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
            on_state_change=lambda old, new: state_changes.append((old, new)),
            on_progress=lambda step, msg: progress_steps.append((step, msg)),
            on_event=lambda evt: events.append(evt),
        )

        def mock_detect(name, screenshot, threshold=None, search_roi=True):
            if name == "frame_quick_menu_arrow":
                return True, 0.95, (10, 250), (0, 240, 20, 260)
            if name == "slot_alliance_donation":
                return True, 0.95, (200, 380), (170, 370, 230, 390)
            if name == "badge_donation_zero_chances":
                return True, 0.95, (200, 430), (170, 420, 230, 440)
            if name == "frame_main_city_island":
                return True, 0.95, (40, 620), (10, 600, 70, 640)
            return False, 0.0, None, None

        task._detect_template = mock_detect
        result = task.run()

        self.assertEqual(result, AllianceTechResult.SKIPPED_NO_DONATION)
        self.assertGreater(len(state_changes), 0)
        self.assertGreater(len(progress_steps), 0)
        self.assertGreater(len(events), 0)
        event_types = [e["event_type"] for e in events]
        self.assertIn(AllianceTechEventType.COMPLETED.value, event_types)


class TestQuickMenuCleanupRegression(unittest.TestCase):
    """MAIN_CITY can remain visible behind an open drawer or tech overlay."""

    def setUp(self):
        self.adapter = MockAdapter()
        self.recovery = MagicMock()
        self.screen = np.zeros((822, 400, 3), dtype=np.uint8)
        self.recovery.capture_screenshot.return_value = self.screen
        self.recovery.detect_state.return_value = (EntryState.MAIN_CITY, 0.95)
        self.recovery.ensure_entry_state.return_value = (True, EntryState.MAIN_CITY)
        self.sleep = MagicMock()
        self.task = AllianceTechTask(
            adapter=self.adapter, entry_recovery=self.recovery, sleep_fn=self.sleep,
        )
        self.task._cleanup_overlay_present = MagicMock(return_value=False)
        self.matches = {}
        self.task._detect_template = MagicMock(side_effect=lambda name, *a, **kw:
            self.matches.get(name, (False, 0.0, None, None)))

    def test_close_drawer_when_city_detector_and_overlay_detector_miss_it(self):
        self.matches["frame_main_city_island"] = (True, 0.95, (40, 785), None)
        self.task._close_quick_menu()
        self.assertEqual(self.adapter.clicks, [(40, 785)])
        self.sleep.assert_called_once_with(1.5)
        self.recovery.press_esc.assert_not_called()

    def test_close_drawer_uses_phone_anchor_when_island_template_missing(self):
        self.task._close_quick_menu()
        self.assertEqual(self.adapter.clicks, [(40, int(0.9548 * 822))])
        self.sleep.assert_called_once_with(1.5)

    def test_esc_closes_drawer_via_island_without_back(self):
        self.matches["slot_alliance_donation"] = (True, 0.95, (200, 465), None)
        self.task._press_esc()
        self.assertEqual(self.adapter.clicks, [(40, 784)])
        self.recovery.press_esc.assert_not_called()
        self.assertEqual(self.adapter.keys, [])

    def test_tech_overlay_is_dismissed_even_when_city_detector_matches(self):
        for name in ("header_alliance_tech", "header_tech_donation_detail",
                     "popup_tech_cooldown_reset", "btn_quick_donate_confirm_green"):
            with self.subTest(name=name):
                self.matches.clear()
                self.matches[name] = (True, 0.95, (200, 150), None)
                self.task._press_esc()
        self.assertEqual(self.recovery.press_esc.call_count, 4)
        self.assertEqual(self.adapter.clicks, [])

    def test_clean_city_does_not_receive_esc(self):
        self.task._press_esc()
        self.recovery.press_esc.assert_not_called()
        self.assertEqual(self.adapter.clicks, [])

    def test_zero_text_fallback_skips_slot_when_historical_badge_misses(self):
        self.matches.update({
            "frame_quick_menu_arrow": (True, 0.95, (10, 335), None),
            "slot_alliance_donation": (True, 0.95, (200, 465), None),
        })
        with patch("drawer_early_exit.inspect_status", return_value={"state": "ZERO"}):
            self.assertEqual(self.task.run(), AllianceTechResult.SKIPPED_NO_DONATION)
        self.assertEqual(self.adapter.clicks, [(10, 335), (40, 784)])
        self.recovery.press_esc.assert_not_called()
        self.assertEqual(self.adapter.keys, [])

    def test_zero_chances_exits_with_only_open_and_close_clicks(self):
        self.matches.update({
            "frame_quick_menu_arrow": (True, 0.95, (10, 335), None),
            "slot_alliance_donation": (True, 0.95, (200, 465), None),
            "badge_donation_zero_chances": (True, 0.95, (200, 515), None),
        })
        self.assertEqual(self.task.run(), AllianceTechResult.SKIPPED_NO_DONATION)
        self.assertEqual(self.adapter.clicks, [(10, 335), (40, 784)])
        self.recovery.press_esc.assert_not_called()
        self.assertEqual(self.adapter.keys, [])
        self.assertEqual(self.task.last_result().payload["chances_donated"], 0)


class TestAllianceTechTemplateMatching(unittest.TestCase):
    """Offline unit test verifying OpenCV template matching with synthetic image patches."""

    def test_synthetic_template_detection(self):
        # Create a synthetic 400x652 screenshot
        screen = np.full((652, 400, 3), 50, dtype=np.uint8)

        # Create a synthetic pattern 20x20
        pattern_img = np.full((20, 20, 3), 200, dtype=np.uint8)
        pattern_img[5:15, 5:15] = 255

        # Paste pattern at (x=100, y=200)
        screen[200:220, 100:120] = pattern_img

        tmpl = AllianceTechTemplate(
            name="test_tmpl",
            image=pattern_img,
            ref_box=((0.20, 0.25), (0.35, 0.40)),  # roughly x: 80-140, y: 163-260
            click_box=((0.25, 0.30), (0.30, 0.35)),
            default_threshold=0.80,
        )

        matched, score, center, box = tmpl.detect(screen, search_roi=True)
        self.assertTrue(matched)
        self.assertGreaterEqual(score, 0.99)
        self.assertEqual(box, (100, 200, 120, 220))


if __name__ == "__main__":
    unittest.main()
