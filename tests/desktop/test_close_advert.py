"""The purple event page that covers the city or the map (phone 4, 2026-12-27): the daily jobs close it and go on."""
import os

import cv2
import pytest

pytest.importorskip("winrt.windows.media.ocr")

import black_market as bm
import troop_recall as tr
from daily_job import CardOutcome, DailyJob, close_advert

HERE = os.path.join(os.path.dirname(__file__), "fixtures")


def frame(*parts):
    img = cv2.imread(os.path.join(HERE, *parts))
    assert img is not None, parts
    return img


ADVERT = frame("daily_jobs_event_advert.png")
MAP = frame("event_boss", "map.jpg")
CITY = frame("black_market", "city.png")


class Phone:
    """The advert is on top; one ESC closes it. ESC on the page behind would open the quit dialog."""

    def __init__(self, behind, advert=True):
        self.behind, self.advert, self.escs, self.taps = behind, advert, 0, []

    def capture_game_area(self):
        return (ADVERT if self.advert else self.behind).copy()

    def send_key(self, _):
        self.escs += 1
        self.advert = False

    def click(self, x, y):
        self.taps.append((x, y))

    def swipe(self, *_):
        pass


def make(cls, phone, tmp_path, **kwargs):
    return cls(phone, sleep_fn=lambda s: None, screenshot_dir=str(tmp_path), **kwargs)


def test_only_the_advert_is_closed(tmp_path):
    for page in (MAP, CITY, frame("event_boss", "boss_10.jpg"), frame("black_market", "sell.png")):
        phone = Phone(page, advert=False)
        assert not close_advert(make(DailyJob, phone, tmp_path), page) and phone.escs == 0 and phone.taps == []


def test_quest_card_is_opened_after_the_advert(tmp_path):
    phone = Phone(frame("black_market", "quest_card.png"))
    assert make(DailyJob, phone, tmp_path).open_card(bm.CARD_TITLE) == CardOutcome.OPENED
    assert phone.escs == 1 and len(phone.taps) == 1


def test_market_reaches_the_city_after_the_advert(tmp_path):
    phone = Phone(CITY)
    job = make(bm.BlackMarket, phone, tmp_path)
    job._deadline = float("inf")
    assert job._to_city() and phone.escs == 1


@pytest.mark.parametrize("out", [0, 2])
def test_an_advert_is_not_counted_as_all_fleets_home(out, tmp_path, monkeypatch):
    phone = Phone(MAP)
    job = make(tr.TroopRecall, phone, tmp_path)
    monkeypatch.setattr(job, "_count_once", lambda: 0 if phone.advert else out)
    assert job._count_on_map() == out and phone.escs == 1


def test_unknown_page_gives_no_count_and_no_esc(tmp_path, monkeypatch):
    phone = Phone(frame("event_boss", "formation.jpg"), advert=False)
    job = make(tr.TroopRecall, phone, tmp_path)
    monkeypatch.setattr(job, "_count_once", lambda: 0)
    assert job._count_on_map() is None and phone.escs == 0
