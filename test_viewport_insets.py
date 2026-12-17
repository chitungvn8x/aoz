"""Tests for automatic black-bar (viewport inset) handling on physical phones."""
import threading

import numpy as np
import pytest

import roi_adapter
from roi_adapter import (
    AnchorType,
    adapt_box_pixel,
    adapt_point_pixel,
    clear_viewport_insets,
    detect_viewport_insets,
    get_viewport_insets,
    set_viewport_insets,
)


@pytest.fixture(autouse=True)
def _clean_insets():
    clear_viewport_insets()
    yield
    clear_viewport_insets()


def _frame(h=2280, w=1080, top=0, bottom=0, value=90):
    img = np.full((h, w, 3), value, dtype=np.uint8)
    img[:top] = 0
    if bottom:
        img[h - bottom:] = 0
    return img


# --- detection -------------------------------------------------------------

def test_detect_s10_cutout_bar():
    assert detect_viewport_insets(_frame(top=107)) == (107, 0)


def test_detect_no_bar():
    assert detect_viewport_insets(_frame()) == (0, 0)


def test_detect_top_and_bottom_bars():
    assert detect_viewport_insets(_frame(top=53, bottom=40)) == (53, 40)


def test_detect_all_black_is_unreliable():
    assert detect_viewport_insets(_frame(value=0)) is None


def test_detect_oversized_bar_is_unreliable():
    # Half-black transition frame must not be mistaken for a letterbox.
    assert detect_viewport_insets(_frame(top=1000)) is None


def test_detect_dark_but_not_black_ui_is_not_a_bar():
    img = _frame()
    img[:200] = 25  # dark game UI, not pure black
    assert detect_viewport_insets(img) == (0, 0)


# --- legacy defaults stay identical -----------------------------------------

def test_legacy_defaults_without_measurement():
    assert get_viewport_insets(844) == (39, 0)
    assert get_viewport_insets(822) == (0, 0)
    assert get_viewport_insets(652) == (0, 0)


def test_legacy_box_mapping_unchanged_for_844():
    box = ((0.1, 0.1), (0.2, 0.15))
    legacy_top = ((40, 65 + 39), (80, 97 + 39))
    assert adapt_box_pixel(box, 400, 844, anchor=AnchorType.TOP) == legacy_top
    set_viewport_insets(844, 39, 0)  # measured value equal to legacy
    assert adapt_box_pixel(box, 400, 844, anchor=AnchorType.TOP) == legacy_top


# --- measured insets drive TOP / BOTTOM anchors -------------------------------

def test_measured_top_inset_shifts_top_anchor():
    box = ((0.1, 0.1), (0.2, 0.15))
    set_viewport_insets(822, 19, 0)
    assert adapt_box_pixel(box, 400, 822, anchor=AnchorType.TOP) == ((40, 65 + 19), (80, 97 + 19))
    assert adapt_point_pixel((50, 100), 400, 822, anchor=AnchorType.TOP) == (50, 119)


def test_measured_zero_inset_removes_legacy_shift():
    box = ((0.1, 0.1), (0.2, 0.15))
    set_viewport_insets(844, 0, 0)
    assert adapt_box_pixel(box, 400, 844, anchor=AnchorType.TOP) == ((40, 65), (80, 97))


def test_measured_bottom_inset_shifts_bottom_anchor():
    box = ((0.1, 0.9), (0.2, 0.95))
    before = adapt_box_pixel(box, 400, 844, anchor=AnchorType.BOTTOM)
    set_viewport_insets(844, 39, 30)
    after = adapt_box_pixel(box, 400, 844, anchor=AnchorType.BOTTOM)
    assert after[0][1] == before[0][1] - 30 and after[1][1] == before[1][1] - 30
    assert adapt_point_pixel((50, 600), 400, 844, anchor=AnchorType.BOTTOM) == (50, 600 + 192 - 30)


def test_center_anchor_unchanged_by_insets():
    box = ((0.3, 0.45), (0.7, 0.55))
    before = adapt_box_pixel(box, 400, 844, anchor=AnchorType.CENTER)
    set_viewport_insets(844, 10, 10)
    assert adapt_box_pixel(box, 400, 844, anchor=AnchorType.CENTER) == before


def test_insets_are_thread_local():
    set_viewport_insets(844, 5, 0)
    seen = {}

    def worker():
        seen["other"] = get_viewport_insets(844)

    t = threading.Thread(target=worker)
    t.start()
    t.join()
    assert get_viewport_insets(844) == (5, 0)
    assert seen["other"] == (39, 0)


# --- PhoneFarmAdapter integration --------------------------------------------

class _FakePhone:
    """Minimal PhoneFarmAdapter instance without adb."""

    def __new__(cls, frames):
        from phone_farm_adapter import PhoneFarmAdapter

        adapter = PhoneFarmAdapter.__new__(PhoneFarmAdapter)
        adapter.serial = "TEST"
        adapter.target_width = 400
        adapter.scale = 1.0
        adapter.norm_height = None
        adapter.raw_width = adapter.raw_height = None
        adapter._last_raw_screenshot = adapter._last_norm_screenshot = None
        adapter.viewport_insets = None
        adapter._pending_viewport_insets = None
        it = iter(frames)

        def capture_raw():
            img = next(it)
            adapter.raw_height, adapter.raw_width = img.shape[:2]
            return img

        adapter.capture_raw = capture_raw
        return adapter


def test_adapter_measures_s10_bar_as_legacy_39():
    phone = _FakePhone([_frame(top=107)])
    out = phone.capture()
    assert out.shape[:2] == (844, 400)
    assert phone.viewport_insets == (39, 0)
    assert get_viewport_insets(844) == (39, 0)


def test_adapter_ignores_single_glitch_and_accepts_confirmed_change():
    phone = _FakePhone([
        _frame(top=107),
        _frame(top=200),   # one-off transition frame
        _frame(top=107),
        _frame(top=0),
        _frame(top=0),     # confirmed change (cutout setting switched)
        _frame(value=0),   # all-black loading frame keeps value
    ])
    phone.capture()
    assert phone.viewport_insets == (39, 0)
    phone.capture()
    assert phone.viewport_insets == (39, 0)
    phone.capture()
    assert phone.viewport_insets == (39, 0)
    phone.capture()
    assert phone.viewport_insets == (39, 0)
    phone.capture()
    assert phone.viewport_insets == (0, 0)
    assert get_viewport_insets(844) == (0, 0)
    phone.capture()
    assert phone.viewport_insets == (0, 0)
