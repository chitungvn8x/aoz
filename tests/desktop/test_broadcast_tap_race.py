"""The system broadcast can end between the picture and the tap; the tap then opened the event page behind it."""
import os

import cv2
import numpy as np
import pytest

import fleet_tracker as ft
from tests.desktop.test_broadcast_covers_march_list import _note_map

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


class Phone:
    def __init__(self, *frames, after_tap=None, behind=None):
        self.frames, self.after_tap, self.behind = list(frames), after_tap, behind
        self.taps, self.keys = [], []

    def capture_game_area(self):
        return (self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]).copy()

    def click(self, x, y):
        self.taps.append((x, y))
        if len(self.taps) == 1:
            self.frames = [self.after_tap]
        else:                                    # the X of the advert
            self.frames = [self.behind]

    def send_key(self, key):
        self.keys.append(key)
        self.frames = [self.behind]


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(ft.time, "sleep", lambda s: None)


def test_broadcast_gone_on_the_fresh_picture_is_not_tapped():
    phone = Phone(_note_map(False))
    assert ft.close_broadcast(phone, _note_map(True)) is True          # the caller looks again
    assert phone.taps == []


def test_slow_screenshot_waits_instead_of_tapping(monkeypatch):
    phone = Phone(_note_map(True))
    clock = iter([0.0, 6.0])
    monkeypatch.setattr(ft.time, "monotonic", lambda: next(clock))
    assert ft.close_broadcast(phone, _note_map(True)) is True
    assert phone.taps == []


def test_no_picture_no_tap():
    phone = Phone(_note_map(True))
    phone.capture_game_area = lambda: None
    assert ft.close_broadcast(phone, _note_map(True)) is False and phone.taps == []


def test_good_tap_does_nothing_else():
    phone = Phone(_note_map(True), after_tap=_note_map(False))
    assert ft.close_broadcast(phone, _note_map(True)) is True
    assert len(phone.taps) == 1 and phone.keys == []


@pytest.mark.parametrize("page", ["daily_jobs_event_advert.png", "event_boss/formation.jpg"])
def test_page_opened_by_the_tap_is_closed(page):
    pytest.importorskip("winrt.windows.media.ocr")
    opened = cv2.imread(os.path.join(FIX, page))
    phone = Phone(_note_map(True), after_tap=cv2.resize(opened, (400, 822)), behind=_note_map(False))
    assert ft.close_broadcast(phone, _note_map(True)) is True
    assert len(phone.taps) + len(phone.keys) == 2                      # the tap and one closing action
    assert np.array_equal(phone.capture_game_area(), _note_map(False))


def test_no_esc_when_the_menu_of_the_map_shows():
    """The top bar can change on the map itself; ESC there would open the quit dialog."""
    pytest.importorskip("winrt.windows.media.ocr")
    real = cv2.imread(os.path.join(FIX, "event_boss", "map.jpg"))
    phone = Phone(_note_map(True), after_tap=real, behind=real)
    assert ft.close_broadcast(phone, _note_map(True)) is True
    assert len(phone.taps) == 1 and phone.keys == []
