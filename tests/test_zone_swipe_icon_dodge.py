"""ZoneNavigator retries a swipe that a world icon swallowed (seen live on Phone 07)."""

import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from building_upgrade_task import BuildingUpgradeConfig, BuildingUpgradeTask, LandmarkStore, ZoneNavigator, ZoneSwipeStep


class PannableAdapter:
    def __init__(self, swallow_first=0, stuck=False):
        rng = np.random.default_rng(1)
        canvas = cv2.GaussianBlur(rng.integers(0, 255, (3000, 3000, 3), dtype=np.uint8), (0, 0), 3)
        self.canvas = cv2.normalize(canvas, None, 0, 255, cv2.NORM_MINMAX)
        self.offset = [1000, 1000]
        self.swallow_first = swallow_first
        self.stuck = stuck
        self.swipes = []

    def capture_game_area(self):
        x, y = self.offset
        return self.canvas[y:y + 844, x:x + 400].copy()

    def swipe(self, x1, y1, x2, y2, duration_ms=480):
        self.swipes.append((x1, y1, x2, y2))
        if self.stuck or self.swallow_first > 0:
            self.swallow_first -= 1
            return
        self.offset[0] += x1 - x2
        self.offset[1] += y1 - y2


LANDMARKS = os.path.join("screenshots", "building_upgrade")


def _nav(adapter, verify=True):
    return ZoneNavigator(
        adapter,
        LandmarkStore(LANDMARKS),
        sleep_fn=lambda _: None,
        verify_swipes=verify,
    )


def test_swallowed_swipe_is_retried_with_shifted_start():
    adapter = PannableAdapter(swallow_first=1)
    nav = _nav(adapter)
    nav.execute_swipe_step(ZoneSwipeStep(step=1, direction="LEFT", distance=180), 400, 844)
    assert len(adapter.swipes) == 2
    assert adapter.swipes[0][1] != adapter.swipes[1][1]
    assert adapter.offset == [1180, 1000]


def test_moving_swipe_is_not_retried():
    adapter = PannableAdapter()
    nav = _nav(adapter)
    nav.execute_swipe_step(ZoneSwipeStep(step=1, direction="UP", distance=150), 400, 844)
    assert len(adapter.swipes) == 1


def test_stuck_camera_gives_up_after_all_offsets():
    adapter = PannableAdapter(stuck=True)
    nav = _nav(adapter)
    nav.execute_swipe_step(ZoneSwipeStep(step=1, direction="LEFT", distance=180), 400, 844)
    assert len(adapter.swipes) == 2             # one retry: twice in vain means the edge of the city


def test_verification_off_by_default_keeps_single_swipe():
    adapter = PannableAdapter(swallow_first=1)
    nav = ZoneNavigator(adapter, LandmarkStore(LANDMARKS), sleep_fn=lambda _: None)
    nav.execute_swipe_step(ZoneSwipeStep(step=1, direction="LEFT", distance=180), 400, 844)
    assert len(adapter.swipes) == 1


def test_auto_enabled_only_for_phone_farm_adapter():
    class PhoneFarmAdapter(PannableAdapter):
        pass

    cfg = dict(target_building="building_farm", landmark_dir=LANDMARKS)
    phone = BuildingUpgradeTask(adapter=PhoneFarmAdapter(), config=BuildingUpgradeConfig(**cfg))
    other = BuildingUpgradeTask(adapter=PannableAdapter(), config=BuildingUpgradeConfig(**cfg))
    forced = BuildingUpgradeTask(adapter=PannableAdapter(), config=BuildingUpgradeConfig(verify_zone_swipes=True, **cfg))
    assert phone.navigator.verify_swipes is True
    assert other.navigator.verify_swipes is False
    assert forced.navigator.verify_swipes is True


def test_zone06_route_is_three_steps():
    nav = ZoneNavigator(object(), LandmarkStore(LANDMARKS), sleep_fn=lambda _: None)
    steps = [(s.direction, s.distance) for s in nav.zones["ZONE_06_RESOURCE_B"].swipe_sequence]
    assert steps == [("UP", 150), ("LEFT", 180), ("LEFT", 180)]
