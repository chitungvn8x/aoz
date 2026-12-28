"""
test_city_harvest_bubbles.py - Offline tests for the CityHarvest tap_bubbles strategy.

A simulated city (large textured canvas + pannable camera) renders the real
bubble templates from patterns/CityHarvest. Tapping a bubble removes every
bubble of that resource type, as observed live on Phone 07.
"""

import os
import unittest
from unittest.mock import MagicMock

import cv2
import numpy as np

from city_harvest_bubbles import REGION_ROUTES, BubbleDetector, CityCamera, ui_exclusion_boxes
from city_harvest_task import (
    CityHarvestConfig,
    CityHarvestErrorCode,
    CityHarvestResult,
    CityHarvestState,
    CityHarvestTask,
)
from entry_recovery import EntryState

TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns", "CityHarvest")
SCREEN_W, SCREEN_H = 400, 844
PAN_GAIN = 3  # simulated camera moves 3x the drag distance
MAIN_OFFSET = (800, 800)


def _route_offset(region):
    x, y = MAIN_OFFSET
    for direction, dist in REGION_ROUTES[region]:
        if direction == "LEFT":
            x += dist * PAN_GAIN
        elif direction == "RIGHT":
            x -= dist * PAN_GAIN
        elif direction == "UP":
            y += dist * PAN_GAIN
        else:
            y -= dist * PAN_GAIN
    return x, y


class SimulatedCity:
    """Phone-like adapter: capture_game_area / swipe / click in normalized space."""

    supports_shake = False

    def __init__(self, bubbles, stuck=False, swallow_swipes=0, tap_collects=True):
        rng = np.random.default_rng(0)
        noise = rng.integers(0, 255, (3200, 3200, 3), dtype=np.uint8)
        blurred = cv2.GaussianBlur(noise, (0, 0), 3)
        self.canvas = cv2.normalize(blurred, None, 0, 255, cv2.NORM_MINMAX)
        self.templates = BubbleDetector(template_dir=TEMPLATE_DIR).templates
        self.bubbles = list(bubbles)  # (type, world_x, world_y)
        self.offset = list(MAIN_OFFSET)
        self.stuck = stuck
        self.swallow_swipes = swallow_swipes
        self.tap_collects = tap_collects
        self.swipes = []
        self.clicks = []

    def reset_camera(self):
        self.offset = list(MAIN_OFFSET)
        return True

    def capture_game_area(self):
        ox, oy = self.offset
        view = self.canvas[oy:oy + SCREEN_H, ox:ox + SCREEN_W].copy()
        for rtype, wx, wy in self.bubbles:
            tpl = self.templates[rtype][0]
            th, tw = tpl.shape[:2]
            x0, y0 = int(wx - ox - tw // 2), int(wy - oy - th // 2)
            if 0 <= x0 and 0 <= y0 and x0 + tw <= SCREEN_W and y0 + th <= SCREEN_H:
                view[y0:y0 + th, x0:x0 + tw] = tpl
        return view

    def swipe(self, x1, y1, x2, y2, duration_ms=500):
        self.swipes.append((x1, y1, x2, y2))
        if self.stuck:
            return
        if self.swallow_swipes > 0:
            self.swallow_swipes -= 1
            return
        self.offset[0] += (x1 - x2) * PAN_GAIN
        self.offset[1] += (y1 - y2) * PAN_GAIN

    def click(self, x, y):
        self.clicks.append((x, y))
        wx, wy = self.offset[0] + x, self.offset[1] + y
        for rtype, bx, by in self.bubbles:
            if (bx - wx) ** 2 + (by - wy) ** 2 <= 12 ** 2:
                if self.tap_collects:
                    self.bubbles = [b for b in self.bubbles if b[0] != rtype]
                return


def at_region(region, sx, sy):
    """World position that shows at screen (sx, sy) when the camera is on region."""
    ox, oy = _route_offset(region)
    return ox + sx, oy + sy


class TestCityHarvestBubbles(unittest.TestCase):
    def setUp(self):
        self.recovery = MagicMock()
        self.recovery.capture_screenshot.return_value = np.zeros((SCREEN_H, SCREEN_W, 3), np.uint8)
        self.recovery.ensure_entry_state.return_value = (True, EntryState.MAIN_CITY)
        self.recovery.detect_state.return_value = (EntryState.MAIN_CITY, 0.05)
        self.recovery.find_close_x_button.return_value = None
        self.recovery.is_exit_game_modal_present.return_value = (False, None)
        self.recovery.handle_login_reward_or_modal.return_value = False
        self.config = CityHarvestConfig(max_stabilize_attempts=3, timeout_s=5.0, post_tap_delay_s=0.0, city_level=10)

    def make_task(self, city, reset_fn=None):
        self.resets = 0

        def _reset():
            self.resets += 1
            return city.reset_camera()

        return CityHarvestTask(
            adapter=city,
            config=self.config,
            entry_recovery=self.recovery,
            sleep_fn=lambda _: None,
            camera_reset_fn=reset_fn or _reset,
            bubble_detector=BubbleDetector(template_dir=TEMPLATE_DIR),
        )

    def test_regions_do_not_overlap_in_simulation(self):
        a, b = _route_offset("RESOURCE_A"), _route_offset("RESOURCE_B")
        self.assertGreater(abs(a[1] - b[1]), 0)

    def test_auto_on_phone_taps_one_bubble_per_type_in_region_a(self):
        city = SimulatedCity([
            ("food", *at_region("RESOURCE_A", 200, 500)),
            ("food", *at_region("RESOURCE_A", 260, 560)),
            ("oil", *at_region("RESOURCE_A", 150, 400)),
            ("steel", *at_region("RESOURCE_A", 250, 600)),
        ])
        task = self.make_task(city)
        result = task.run()

        self.assertEqual(result, CityHarvestResult.SUCCESS, task.status()["error"])
        st = task.status()
        self.assertEqual(st["strategy"], "tap_bubbles")
        self.assertEqual(st["state"], CityHarvestState.COMPLETE.value)
        report = st["harvest_report"]
        self.assertEqual(report["harvested_types"], ["food", "oil", "steel"])
        self.assertEqual(report["harvested_count"], 3)
        self.assertTrue(report["resources_gained"])
        self.assertEqual(report["regions_visited"], ["RESOURCE_A"])  # B skipped: nothing left
        self.assertEqual(len(city.clicks), 3)  # one tap per type, not per bubble
        self.assertEqual(self.resets, 1)
        self.assertEqual(task.last_result().payload["harvested_count"], 3)

    def test_type_only_in_region_b_is_collected_there(self):
        city = SimulatedCity([
            ("food", *at_region("RESOURCE_A", 200, 500)),
            ("oil", *at_region("RESOURCE_B", 220, 420)),
        ])
        task = self.make_task(city)
        result = task.run()

        self.assertEqual(result, CityHarvestResult.SUCCESS, task.status()["error"])
        report = task.status()["harvest_report"]
        self.assertEqual(report["harvest_details"]["food"]["region"], "RESOURCE_A")
        self.assertEqual(report["harvest_details"]["oil"]["region"], "RESOURCE_B")
        self.assertEqual(report["regions_visited"], ["RESOURCE_A", "RESOURCE_B"])
        self.assertEqual(report["not_found_types"], ["steel"])
        self.assertEqual(self.resets, 2)

    def test_nothing_to_harvest_is_success_with_zero_count(self):
        city = SimulatedCity([])
        task = self.make_task(city)
        result = task.run()

        self.assertEqual(result, CityHarvestResult.SUCCESS)
        report = task.status()["harvest_report"]
        self.assertEqual(report["harvested_count"], 0)
        self.assertFalse(report["resources_gained"])
        self.assertEqual(city.clicks, [])
        self.assertEqual(report["locked_types"], ["mineral"])

    def test_swallowed_drag_is_retried_with_shifted_start(self):
        city = SimulatedCity([("food", *at_region("RESOURCE_A", 200, 500))], swallow_swipes=1)
        task = self.make_task(city)
        result = task.run()

        self.assertEqual(result, CityHarvestResult.SUCCESS, task.status()["error"])
        # region A route + 1 retry, then region B (oil/steel still missing)
        expected = len(REGION_ROUTES["RESOURCE_A"]) + 1 + len(REGION_ROUTES["RESOURCE_B"])
        self.assertEqual(len(city.swipes), expected)
        first, retry = city.swipes[0], city.swipes[1]
        self.assertNotEqual(first[1], retry[1])  # same direction, different start row
        self.assertEqual(task.status()["harvest_report"]["harvested_types"], ["food"])

    def test_world_input_stuck_fails_with_restart_hint(self):
        city = SimulatedCity([("food", *at_region("RESOURCE_A", 200, 500))], stuck=True)
        task = self.make_task(city)
        result = task.run()

        self.assertEqual(result, CityHarvestResult.WORLD_INPUT_STUCK)
        st = task.status()
        self.assertEqual(st["error_code"], CityHarvestErrorCode.ERR_WORLD_INPUT_STUCK.value)
        self.assertEqual(st["recovery_action"], "RESTART_GAME_AND_RETRY")
        self.assertEqual(city.clicks, [])
        self.assertEqual(len(city.swipes), 5)  # every start offset tried once, then stop

    def test_camera_reset_failure(self):
        city = SimulatedCity([("food", *at_region("RESOURCE_A", 200, 500))])
        task = self.make_task(city, reset_fn=lambda: False)
        result = task.run()

        self.assertEqual(result, CityHarvestResult.CAMERA_RESET_FAILED)
        self.assertEqual(task.status()["error_code"], CityHarvestErrorCode.ERR_CAMERA_RESET_FAILED.value)
        self.assertEqual(city.swipes, [])

    def test_tap_that_does_not_collect_fails_closed(self):
        city = SimulatedCity([("food", *at_region("RESOURCE_A", 200, 500))], tap_collects=False)
        task = self.make_task(city)
        result = task.run()

        self.assertEqual(result, CityHarvestResult.BUBBLE_TAP_FAILED)
        self.assertEqual(task.status()["error_code"], CityHarvestErrorCode.ERR_BUBBLE_TAP_FAILED.value)

    def _popup_after_first_tap(self, city, dismissable):
        """First tap opens a full-screen promo that hides every bubble."""
        orig_click, orig_capture = city.click, city.capture_game_area
        city.popup = False

        def click(x, y):
            orig_click(x, y)
            if len(city.clicks) == 1:
                city.popup = True

        def capture():
            return np.zeros((SCREEN_H, SCREEN_W, 3), np.uint8) if city.popup else orig_capture()

        def detect_state(_):
            return (EntryState.UNKNOWN, 0.0) if city.popup else (EntryState.MAIN_CITY, 0.05)

        def esc():
            city.escs += 1
            if dismissable:
                city.popup = False

        city.escs = 0
        city.click, city.capture_game_area = click, capture
        self.recovery.detect_state.side_effect = detect_state
        self.recovery.press_esc.side_effect = esc

    def test_popup_hiding_bubbles_is_not_counted_as_collected(self):
        # The tap opens a promo but does NOT collect: bubbles are back after dismissal.
        city = SimulatedCity([("food", *at_region("RESOURCE_A", 200, 500))], tap_collects=False)
        self._popup_after_first_tap(city, dismissable=True)
        task = self.make_task(city)
        result = task.run()

        self.assertEqual(result, CityHarvestResult.BUBBLE_TAP_FAILED)
        self.assertNotIn("food", task.status()["harvest_report"].get("harvested_types", []))

    def test_popup_after_collecting_tap_is_dismissed_and_counted(self):
        city = SimulatedCity([("food", *at_region("RESOURCE_A", 200, 500))])
        self._popup_after_first_tap(city, dismissable=True)
        task = self.make_task(city)
        result = task.run()

        self.assertEqual(result, CityHarvestResult.SUCCESS, task.status()["error"])
        details = task.status()["harvest_report"]["harvest_details"]["food"]
        self.assertEqual(details["popup_dismissed"], EntryState.UNKNOWN.value)
        self.assertEqual(city.escs, 1)
        self.recovery.handle_exit_game_modal.assert_not_called()

    def test_popup_that_cannot_be_dismissed_stops_immediately(self):
        city = SimulatedCity([
            ("food", *at_region("RESOURCE_A", 200, 500)),
            ("food", *at_region("RESOURCE_A", 260, 560)),
        ])
        self._popup_after_first_tap(city, dismissable=False)
        task = self.make_task(city)
        result = task.run()

        self.assertEqual(result, CityHarvestResult.BUBBLE_TAP_FAILED)
        self.assertEqual(len(city.clicks), 1)  # no second tap into an unknown screen
        self.assertEqual(city.escs, 1)  # exactly one ESC, never a second
        self.assertIn("one ESC did not", task.status()["error"])

    def test_esc_that_opens_exit_dialog_answers_no(self):
        city = SimulatedCity([("food", *at_region("RESOURCE_A", 200, 500))])
        self._popup_after_first_tap(city, dismissable=True)
        self.recovery.is_exit_game_modal_present.return_value = (True, (150, 500))
        task = self.make_task(city)
        result = task.run()

        self.assertEqual(result, CityHarvestResult.SUCCESS, task.status()["error"])
        self.recovery.handle_exit_game_modal.assert_called_once()
        self.assertEqual(city.escs, 1)

    def test_shake_strategy_still_used_when_device_supports_it(self):
        class Emulator(SimulatedCity):
            supports_shake = True

            def __init__(self):
                super().__init__([])
                self.shakes = 0

            def shake(self):
                self.shakes += 1
                return True

        emu = Emulator()
        task = self.make_task(emu)
        self.config.post_shake_delay_s = 0.0
        result = task.run()

        self.assertEqual(result, CityHarvestResult.SUCCESS)
        self.assertEqual(emu.shakes, 1)
        self.assertEqual(emu.swipes, [])
        self.assertEqual(task.status()["strategy"], "shake")

    def test_forced_tap_strategy_on_emulator(self):
        city = SimulatedCity([("steel", *at_region("RESOURCE_A", 250, 600))])
        city.supports_shake = True
        self.config.harvest_strategy = "tap_bubbles"
        task = self.make_task(city)
        result = task.run()

        self.assertEqual(result, CityHarvestResult.SUCCESS, task.status()["error"])
        self.assertEqual(task.status()["strategy"], "tap_bubbles")

    def test_invalid_strategy_is_technical_failure(self):
        self.config.harvest_strategy = "dance"
        task = self.make_task(SimulatedCity([]))
        self.assertEqual(task.run(), CityHarvestResult.TECHNICAL_FAILURE)

    def test_bubble_tap_timeout_uses_bubble_timeout(self):
        self.config.timeout_s = 30.0
        self.config.bubble_timeout_s = 180.0
        task = self.make_task(SimulatedCity([]))
        task._strategy_used = "tap_bubbles"
        self.assertEqual(task._effective_timeout_s(), 180.0)
        task._strategy_used = "shake"
        self.assertEqual(task._effective_timeout_s(), 30.0)


class TestBubbleDetector(unittest.TestCase):
    def test_templates_exist_for_every_type(self):
        det = BubbleDetector(template_dir=TEMPLATE_DIR)
        self.assertEqual(det.detectable_types, ["food", "oil", "steel", "mineral"])

    def test_hud_matches_are_ignored(self):
        city = SimulatedCity([])
        det = BubbleDetector(template_dir=TEMPLATE_DIR)
        screen = city.capture_game_area()
        tpl = det.templates["oil"][0]
        th, tw = tpl.shape[:2]
        screen[40:40 + th, 200:200 + tw] = tpl          # top resource bar
        screen[SCREEN_H - 40:SCREEN_H - 40 + th, 200:200 + tw] = tpl  # bottom nav
        screen[420:420 + th, 200:200 + tw] = tpl         # map area
        found = det.detect(screen)
        self.assertEqual(len(found["oil"]), 1)
        self.assertAlmostEqual(found["oil"][0].y, 420 + th / 2.0, delta=2)

    def test_exclusion_boxes_follow_screen_height(self):
        tall = ui_exclusion_boxes(400, 844)[-1]
        short = ui_exclusion_boxes(400, 822)[-1]
        self.assertEqual(tall[1] - short[1], 22)

    def test_camera_drag_reports_no_move_when_stuck(self):
        city = SimulatedCity([], stuck=True)
        cam = CityCamera(city, reset_fn=city.reset_camera, sleep_fn=lambda _: None)
        self.assertFalse(cam.drag("LEFT", 180))
        ok, failure = cam.go_to_region("RESOURCE_A")
        self.assertFalse(ok)
        self.assertEqual(failure, "CAMERA_STUCK")


if __name__ == "__main__":
    unittest.main()
