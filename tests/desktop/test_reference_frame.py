"""Moi man hinh mau cua Mau 3 phai doc duoc nhu nhau tren S10+ va Note10+, qua bo chuyen doi chung (roi_adapter)."""
import glob
import importlib
import inspect
import os
import re
import sys

import cv2
import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import account_creation_task as ac  # noqa: E402
import city_expansion_task as ce  # noqa: E402
import roi_adapter  # noqa: E402
from aoz_desktop.core.task_registry import TASK_CLASS_MAPPING  # noqa: E402
from screen_text import read_text  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
FRAMES = sorted(p for d in ("account_creation", "city_expansion", "revival_plan")
                for p in glob.glob(os.path.join(FIX, d, "*.[pj][np]g")))


class Phone:
    """Dien thoai gia: mep tren/duoi den `top`/`bottom`, phan game cao `content`, noi dung lay tu anh S10+."""

    def __init__(self, img, top=0, content=822, bottom=0, lower=0):
        game = img[39:]
        game = np.vstack([np.repeat(game[:1], lower, axis=0), game])
        game = np.vstack([game, np.repeat(game[-1:], max(0, content - len(game)), axis=0)])[:content]
        self.img = np.vstack([np.zeros((top, 400, 3), np.uint8), game, np.zeros((bottom, 400, 3), np.uint8)])
        self.top, self.bottom, self.did = top, bottom, []

    def capture(self):
        roi_adapter.set_viewport_insets(len(self.img), self.top, self.bottom)      # nhu PhoneFarmAdapter
        return self.img

    def click(self, x, y):
        self.did.append((x, y))

    def swipe(self, *args):
        self.did.append(args)


@pytest.fixture(autouse=True)
def clean_insets():
    roi_adapter.clear_viewport_insets()
    yield
    roi_adapter.clear_viewport_insets()


def test_s10_frames_pass_through_unchanged():
    for path in FRAMES:
        phone = Phone(cv2.imread(path), top=39, content=805)
        view = roi_adapter.ReferenceFrame(phone)
        assert view.capture() is phone.img
        view.click(200, 578)
        view.swipe(1, 200, 3, 400, 700)
        assert phone.did == [(200, 578), (1, 200, 3, 400, 700)]


@pytest.mark.parametrize("top,content,bottom", [(0, 822, 0), (0, 805, 0), (20, 822, 0), (39, 805, 30), (50, 800, 0)])
def test_any_bar_height_gives_the_same_picture_and_taps(top, content, bottom):
    source = cv2.imread(os.path.join(FIX, "account_creation", "page_unlinked.png"))
    phone = Phone(source, top, content, bottom)
    view = roi_adapter.ReferenceFrame(phone)
    img = view.capture()
    common = min(content, 805)
    assert len(img) == 39 + content and not img[:39].any()
    assert np.array_equal(img[39:39 + common], source[39:39 + common])
    assert roi_adapter.get_viewport_insets(len(img)) == (39, 0)
    view.click(200, 578)
    x, y = phone.did[0]
    assert np.array_equal(phone.img[y], img[578]) and y == 578 - 39 + top
    view.click(200, 5000)
    view.click(200, 0)
    assert all(0 <= y < len(phone.img) for _, y in phone.did)


def test_other_layouts_are_left_alone_and_reported(caplog):
    phone = Phone(np.zeros((844, 400, 3), np.uint8), content=652)
    view = roi_adapter.ReferenceFrame(phone)
    assert view.capture() is phone.img and view.capture() is phone.img
    assert len([r for r in caplog.records if "bo cuc chuan" in r.message]) == 1


# Man hinh cao hon 17 px: phan neo tren giu nguyen cho, hop thoai o giua ha 8 px, nut sat day ha 17 px.
LOWER = {"lost.png": 8, "dev_clear_lost.png": 8, "up_free.jpg": 17}


def seen(img):
    text = read_text(img)
    return ac.classify_new(text) or ce.recognise(img)[1]


@pytest.mark.parametrize("path", FRAMES, ids=lambda p: "/".join(p.replace("\\", "/").split("/")[-2:]))
def test_note10_reads_every_sample_like_the_s10(path):
    s10 = cv2.imread(path)
    note = roi_adapter.ReferenceFrame(Phone(s10, lower=LOWER.get(os.path.basename(path), 0))).capture()
    assert seen(note) == seen(s10)


def test_login_and_free_rename_on_the_note10():
    page, rename = (roi_adapter.ReferenceFrame(Phone(cv2.imread(os.path.join(FIX, "account_creation", n)))).capture()
                    for n in ("page_unlinked.png", "rename_free.png"))
    assert ac.shown_login(page) == "tester22" and ac.rename_is_free(rename) is True


@pytest.mark.parametrize("lower", [0, 8, 17])
def test_refusal_is_read_wherever_the_note10_shows_it(lower):
    def shot(name):
        img = cv2.imread(os.path.join(FIX, "account_creation", name))
        return roi_adapter.ReferenceFrame(Phone(img, lower=lower)).capture()
    assert ac.shows_limit(shot("limit.png"))
    assert not any(ac.shows_limit(shot(n)) for n in ("page_unlinked.png", "confirm.png", "register.png"))


# Doc man hinh bang nhan dien hinh, khong co vi tri co dinh; da chay that tren ca S10+ va Note10+ (2026-12-17).
IMAGE_ONLY = {"city_harvest_task"}


@pytest.mark.parametrize("key", sorted(TASK_CLASS_MAPPING))
def test_every_task_goes_through_the_converter(key):
    module, name = TASK_CLASS_MAPPING[key]
    cls = getattr(importlib.import_module(module), name)
    if issubclass(cls, ce.CityExpansionTask):
        assert isinstance(cls(Phone(np.zeros((844, 400, 3), np.uint8))).adapter, roi_adapter.ReferenceFrame)
        return
    source = inspect.getsource(sys.modules[cls.__module__])
    assert key in IMAGE_ONLY or re.search(r"roi_adapter|GatherFrame", source), \
        f"{key}: dung adapt_box_pixel hoac ReferenceFrame, neu khong se lech tren dong may khac"
