"""Quang cao tien that bat len sau khi dang nhap (S10+, 2026-12-23): chi dong bang dau X."""
import os
import sys

import cv2
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
pytest.importorskip("winrt.windows.media.ocr")

from entry_recovery import EntryRecovery, EntryState  # noqa: E402

FIX = os.path.join(ROOT, "tests", "desktop", "fixtures")


def image(*parts):
    img = cv2.imread(os.path.join(FIX, *parts))
    assert img is not None, parts
    return img


class Phone:
    def __init__(self):
        self.screen, self.taps = image("paid_offer_after_login.jpg"), []

    def capture_screenshot(self):
        return self.screen

    def click(self, x, y):
        self.taps.append((x, y))
        if abs(x - 361) <= 8 and abs(y - 191) <= 8:
            self.screen = image("city_expansion", "after_base.jpg")

    def android_keyevent(self, code):
        self.taps.append(("key", code))          # quang cao nay khong phan ung voi ESC


def recovery(phone):
    return EntryRecovery(adapter=phone, pattern_dir=os.path.join(ROOT, "patterns"), sleep_fn=lambda s: None)


@pytest.mark.parametrize("way", ["safe_return_to_target", "ensure_entry_state", "dismiss_all_popups"])
def test_offer_is_closed_by_its_x_only(way):
    phone = Phone()
    rec = recovery(phone)
    if way == "dismiss_all_popups":
        result = rec.dismiss_all_popups()
    else:
        result = getattr(rec, way)(target_state=EntryState.MAIN_CITY)
    assert result[0] and len(phone.taps) == 1 and phone.taps[0][0] != "key", phone.taps


@pytest.mark.parametrize("name", ["after_base.jpg", "after_world.jpg", "up_paid.png", "rescue.png"])
def test_other_screens_are_not_taken_for_an_offer(name):
    path = name if os.path.exists(os.path.join(FIX, "city_expansion", name)) else name.rsplit(".", 1)[0] + ".jpg"
    phone = Phone()
    assert not recovery(phone).handle_paid_offer(image("city_expansion", path)) and not phone.taps


# -- quang cao su kien nen video, khong co dau X ------------------------------
ADVERTS = ["event_banner_video.jpg", "event_banner_center.jpg", "event_banner_menu.jpg"]


class AdvertPhone(Phone):
    def __init__(self, name):
        super().__init__()
        self.screen = image(name)

    def android_keyevent(self, code):
        self.taps.append(("key", code))
        self.screen = image("city_expansion", "after_base.jpg")


@pytest.mark.parametrize("way", ["safe_return_to_target", "ensure_entry_state", "dismiss_all_popups"])
@pytest.mark.parametrize("name", ADVERTS)
def test_event_advert_is_closed_with_one_esc(way, name):
    phone = AdvertPhone(name)
    rec = recovery(phone)
    if way == "dismiss_all_popups":
        result = rec.dismiss_all_popups()
    else:
        result = getattr(rec, way)(target_state=EntryState.MAIN_CITY)
    assert result[0] and phone.taps == [("key", 4)], phone.taps


def test_expansion_reads_the_advert_and_nothing_else_as_a_banner():
    import glob
    import city_expansion_task as expansion
    assert all(expansion.recognise(image(name))[1] == expansion.Screen.BANNER for name in ADVERTS)
    assert expansion.Screen.BANNER in expansion.CityExpansionTask.__dict__["_handlers"](
        expansion.CityExpansionTask.__new__(expansion.CityExpansionTask))
    others = [p for p in glob.glob(os.path.join(FIX, "**", "*.*"), recursive=True)
              if p.endswith((".jpg", ".png")) and "event_banner" not in p]
    wrong = []
    for path in others:
        img = cv2.imread(path)
        if img is not None and 390 <= img.shape[1] <= 410 and img.shape[0] >= 600 and expansion.find_banner_button(img):
            wrong.append(os.path.basename(path))
    assert len(others) > 20 and not wrong, wrong
