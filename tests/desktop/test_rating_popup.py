"""Popup "rate this game" with the red "Từ chối tàn nhẫn" (Farm_Phone_05, 2026-12-26). ESC does not close it."""
import os

import cv2
import numpy as np
import pytest

from city_expansion_task import CityExpansionTask
from entry_recovery import EntryRecovery, EntryState
from rating_popup import find_rating_refuse

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
FIX = os.path.join(ROOT, "tests", "desktop", "fixtures")
RED = (120, 567)


def popup():
    return cv2.imread(os.path.join(FIX, "rating_popup.png"))


def near_red(tap):
    return abs(tap[0] - RED[0]) < 40 and abs(tap[1] - RED[1]) < 10


class Phone:
    def __init__(self):
        self.screen, self.taps = popup(), []

    def capture_screenshot(self):
        return self.screen

    capture = capture_screenshot

    def click(self, x, y):
        self.taps.append((x, y))
        if near_red((x, y)):
            self.screen = cv2.imread(os.path.join(FIX, "city_expansion", "after_base.jpg"))

    def android_keyevent(self, code):
        self.taps.append(("key", code))


def test_red_button_is_found_also_on_a_taller_phone_and_after_jpeg():
    img = popup()
    assert near_red(find_rating_refuse(img))
    x, y = find_rating_refuse(cv2.copyMakeBorder(img, 11, 11, 0, 0, cv2.BORDER_CONSTANT))   # S10+: 844 high
    assert near_red((x, y - 11))
    jpeg = cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])[1], 1)
    assert near_red(find_rating_refuse(jpeg))


def test_red_alone_is_not_enough():
    img = popup()
    img[565:610, 200:350] = (160, 175, 180)      # no green button
    assert find_rating_refuse(img) is None
    assert find_rating_refuse(None) is None and find_rating_refuse(np.zeros((300, 400, 3), np.uint8)) is None


def test_no_other_known_screen_is_taken_for_it():
    seen = 0
    for folder, _dirs, files in os.walk(FIX):
        for name in files:
            img = cv2.imread(os.path.join(folder, name)) if name.endswith((".jpg", ".png")) else None
            if img is None or name == "rating_popup.png" or img.shape[0] < img.shape[1]:
                continue
            img = cv2.resize(img, (400, round(img.shape[0] * 400 / img.shape[1])))
            seen += 1
            assert find_rating_refuse(img) is None, name
    assert seen > 50


@pytest.mark.parametrize("way", ["safe_return_to_target", "ensure_entry_state", "dismiss_all_popups"])
def test_recovery_refuses_once_and_goes_on(way):
    phone = Phone()
    rec = EntryRecovery(adapter=phone, pattern_dir=os.path.join(ROOT, "patterns"), sleep_fn=lambda s: None)
    args = {} if way == "dismiss_all_popups" else {"target_state": EntryState.MAIN_CITY}
    assert getattr(rec, way)(**args)[0]
    assert len(phone.taps) == 1 and near_red(phone.taps[0])


def test_expansion_task_refuses_it_at_once():
    phone = Phone()
    task = CityExpansionTask(phone, sleep_fn=lambda s: None)
    task._on_unknown(popup(), None)
    assert len(phone.taps) == 1 and near_red(phone.taps[0])
