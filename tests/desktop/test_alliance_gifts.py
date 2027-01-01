"""Le vat lien minh: replayed on the recording of 2026-12-28 (S10+) and city frames of phone 4 (Note10+). Names and chat are masked."""
import os

import cv2
import numpy as np
import pytest

pytest.importorskip("winrt.windows.media.ocr")

import alliance_gifts as ag
from alliance_gifts import GIFTS, RANKS, TASKS, Page
from screen_text import read_text

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "alliance_gifts")
ESC = "ESC"


@pytest.fixture(autouse=True)
def screenshots_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr("elite_monster._HERE", str(tmp_path))


def frame(name):
    img = cv2.imread(os.path.join(FIX, name + ".jpg"))
    assert img is not None, name
    return img


def game_area(name):
    img = frame(name)
    return img[39:] if img.shape[0] == 844 else img


class Store:
    def __init__(self):
        self.data = {}

    def load_raw_setting(self, key, default=None):
        return self.data.get(key, default)

    def save_raw_setting(self, key, value):
        self.data[key] = value


BUBBLE, ALL, TOP_GIFT, OK = (125, 468), (200, 813), (353, 185), (200, 469)
STATION, CHEST = (196, 393), (382, 59)
TAB2, TAB3 = (206, 105), (341, 105)
# man hinh: (anh, {cho bam: man hinh ke}, man hinh sau ESC)
CITY = {
    "c1": ("city_tasks", {BUBBLE: "t"}, None), "t": ("tasks_ready", {ALL: "tr"}, "c2"), "tr": ("reward", {}, "td"),
    "td": ("tasks_done", {}, "c2"), "c2": ("city_gifts", {BUBBLE: "g1"}, None)}
LIST = {
    "g1": ("gifts_first", {TOP_GIFT: "g2"}, "c3"), "g2": ("gifts_opened", {TOP_GIFT: "q"}, "c3"),
    "q": ("quick", {OK: "gr"}, "g2"), "gr": ("reward", {}, "ge"), "ge": ("gifts_empty", {}, "c3")}
RANK = {
    "c3": ("city_station", {STATION: "r1"}, None),
    "r1": ("rank1_ready", {CHEST: "r1r"}, "end"), "r1r": ("reward", {}, "r1d"), "r1d": ("rank1_taken", {TAB2: "r2"}, "end"),
    "r2": ("rank2_ready", {CHEST: "r2r"}, "end"), "r2r": ("reward", {}, "r2d"), "r2d": ("rank2_taken", {TAB3: "r3"}, "end"),
    "r3": ("rank3_ready", {CHEST: "r3r"}, "end"), "r3r": ("reward", {}, "r3d"), "r3d": ("rank3_taken", {}, "end"),
    "end": ("city_none", {}, None)}


class Game:
    def __init__(self, states, start):
        self.states, self.at, self.log, self.time = states, start, [], 0.0

    def capture_game_area(self):
        return frame(self.states[self.at][0])

    def click(self, x, y):
        spots = self.states[self.at][1]
        for (sx, sy), to in spots.items():
            if abs(x - sx) <= 14 and abs(y - sy) <= 14:
                return self._go(to)
        raise AssertionError(f"{self.at}: bam nham cho ({x},{y})")

    def send_key(self, key):
        to = self.states[self.at][2]
        assert to, f"{self.at}: khong duoc ESC"
        self._go(to)

    def swipe(self, *a, **k):
        raise AssertionError("khong duoc keo")

    def _go(self, to):
        self.log.append(f"{self.at}>{to}")
        self.at = to


def play(states, start, ledger=None, **kw):
    game = Game(states, start)

    def sleep(seconds):
        game.time += seconds
    job = ag.AllianceGifts(game, ledger, sleep_fn=sleep, clock=lambda: game.time, **kw)
    return game, job.run()


@pytest.mark.parametrize("name,page", [
    ("city_tasks", Page.HOME), ("city_none_note10", Page.HOME), ("tasks_ready", Page.TASKS), ("tasks_done", Page.TASKS),
    ("gifts_first", Page.GIFTS), ("gifts_empty", Page.GIFTS), ("quick", Page.CONFIRM), ("reward", Page.REWARD),
    ("profile", Page.PROFILE), ("rank1_ready", Page.RANKING), ("rank3_taken", Page.RANKING)])
def test_pages(name, page):
    assert ag.classify(read_text(game_area(name))) == page


@pytest.mark.parametrize("name,part", [
    ("city_tasks", TASKS), ("city_gifts", GIFTS), ("city_none", None), ("city_tasks_note10", TASKS),
    ("city_gifts_note10", GIFTS), ("city_none_note10", None)])
def test_only_the_bubble_of_the_alliance_building_counts(name, part):
    """Toa nha phia sau co bong bong do y het (city_tasks, city_none_note10): khong duoc nham."""
    img = game_area(name)
    building = ag.find_building(img)
    got, spot = ag.find_bubble(img, building)
    assert got == part
    if spot:
        assert abs(spot[0] - building[0]) <= 10 and 24 <= building[1] - spot[1] <= 38


@pytest.mark.parametrize("name,ready", [
    ("city_tasks", True), ("city_gifts", True), ("city_station", True), ("city_none", False),
    ("city_tasks_note10", True), ("city_gifts_note10", True), ("city_none_note10", True)])
def test_gift_box_on_the_statistics_station(name, ready):
    img = game_area(name)
    station = ag.find_station(img)
    assert station and bool(ag.find_station_gift(img, station)) is ready


def test_no_box_on_the_station_is_normal():
    game, result = play(RANK, "end")
    assert result.status == "DONE" and set(result.parts.values()) == {"NONE"} and game.log == []


def test_station_box_that_opens_something_else_is_left_and_skipped():
    for other in ("profile", "blank"):
        states = {"c3": ("city_station", {STATION: "x"}, None), "x": (other, {}, "end"), "end": ("city_none", {}, None)}
        game = Game(states, "c3")
        game.capture_game_area = lambda: np.full((844, 400, 3), 30, np.uint8) if states[game.at][0] == "blank" else frame(states[game.at][0])
        ledger = ag.AllianceLedger(Store(), "a")
        result = ag.AllianceGifts(game, ledger, sleep_fn=lambda s: None, clock=lambda: 0.0).run()
        assert result.status == "DONE" and result.parts[RANKS] == "NONE" and "Bảng xếp hạng" in result.summary
        assert game.log == ["c3>x", "x>end"]


def test_camera_is_aimed_again_when_only_the_ranking_is_left():
    ledger = ag.AllianceLedger(Store(), "a")
    ledger.note(TASKS, True)
    ledger.note(GIFTS, True)
    went = []
    game, result = play(RANK, "c3", ledger, go_to_alliance=lambda: went.append(1))
    assert went == [1] and result.parts == {RANKS: "CLAIMED"}


def test_top_gift_and_empty_list():
    assert ag.find_gift(game_area("gifts_first"))[1] < 160
    assert ag.find_gift(game_area("gifts_top_gray"))[1] > 200          # goi dau vua mo, dang xam
    assert ag.find_gift(game_area("gifts_empty")) is None and ag.list_is_empty(game_area("gifts_empty"))
    assert not ag.list_is_empty(game_area("gifts_first"))


@pytest.mark.parametrize("tab", [1, 2, 3])
def test_ranking_tab_and_chest(tab):
    for state in ("ready", "taken"):
        img = game_area(f"rank{tab}_{state}")
        assert ag.active_tab(img) == tab - 1 and ag.chest_ready(img) is (state == "ready")


def test_whole_job_like_the_recording():
    store = Store()
    ledger = ag.AllianceLedger(store, "acc")
    went = []
    game, result = play({**CITY, **LIST, **RANK}, "c1", ledger, go_to_alliance=lambda: went.append(1))
    assert result.status == "DONE" and result.parts == {TASKS: "CLAIMED", GIFTS: "CLAIMED", RANKS: "CLAIMED"}, game.log
    assert game.at == "end" and went == [1] and not ledger.is_due()
    assert "q>gr" in game.log and [s for s in game.log if s.endswith("r")] == ["t>tr", "q>gr", "r1>r1r", "r2>r2r", "r3>r3r"]


def test_no_bubble_is_normal_and_ranking_still_runs():
    """Tai khoan chua vao lien minh: khong co bong bong."""
    game, result = play(RANK, "c3")
    assert result.status == "DONE" and result.parts == {TASKS: "NONE", GIFTS: "NONE", RANKS: "CLAIMED"}


def test_few_gifts_without_the_quick_popup():
    states = {**RANK, "c2": ("city_gifts", {BUBBLE: "a"}, None), "a": ("gifts_first", {TOP_GIFT: "b"}, "c3"),
              "b": ("gifts_opened", {TOP_GIFT: "ge"}, "c3"), "ge": ("gifts_empty", {}, "c3")}
    game, result = play(states, "c2")
    assert result.parts == {TASKS: "NONE", GIFTS: "CLAIMED", RANKS: "CLAIMED"} and "b>ge" in game.log


def test_gift_list_that_never_ends_is_bounded():
    states = {**RANK, "c2": ("city_gifts", {BUBBLE: "a"}, None), "a": ("gifts_first", {TOP_GIFT: "a"}, "c3")}
    game, result = play(states, "c2")
    assert result.parts[GIFTS] == "CLAIMED" and game.log.count("a>a") == ag.MAX_GIFT_TAPS and game.at == "end"


def test_broken_part_does_not_stop_the_others():
    """'Nhan toan bo' bam khong an, sau do van nhan le vat va ruong bang xep hang."""
    store = Store()
    ledger = ag.AllianceLedger(store, "acc")
    states = {**CITY, **LIST, **RANK, "t": ("tasks_ready", {ALL: "t"}, "c2")}
    game, result = play(states, "c1", ledger)
    assert result.status == "FAILED" and result.parts == {TASKS: "FAILED", GIFTS: "CLAIMED", RANKS: "CLAIMED"}
    assert ledger.part_due(TASKS) and not ledger.part_due(GIFTS) and not ledger.part_due(RANKS)


def test_building_not_found_still_opens_the_ranking():
    game = Game(RANK, "c3")
    img = frame("city_station")
    img[420:520, 60:175] = 40
    game.capture_game_area = lambda: img if game.at == "c3" else frame(game.states[game.at][0])
    result = ag.AllianceGifts(game, sleep_fn=lambda s: None, clock=lambda: 0.0).run()
    assert result.parts == {TASKS: "NONE", GIFTS: "NONE", RANKS: "CLAIMED"}        # seen again after four hours
    assert "không thấy tòa nhà" in result.summary


def test_quick_claim_with_a_price_is_never_pressed(monkeypatch):
    states = {**LIST, "c2": ("city_gifts", {BUBBLE: "g1"}, None), "c3": ("city_none", {}, None)}
    game = Game(states, "c2")
    priced = frame("quick")
    cv2.putText(priced, "20", (225, 474), cv2.FONT_HERSHEY_SIMPLEX, .5, (255, 255, 255), 1, cv2.LINE_AA)
    game.capture_game_area = lambda: priced.copy() if game.at == "q" else frame(game.states[game.at][0])
    ledger = ag.AllianceLedger(Store(), "a")
    ledger.note(RANKS, True)
    clock = [0.0]
    ag.AllianceGifts(game, ledger, sleep_fn=lambda s: clock.__setitem__(0, clock[0] + s), clock=lambda: clock[0]).run()
    assert "q>gr" not in game.log and "q>g2" in game.log


def test_stop_is_honoured():
    game, result = play({**CITY, **LIST, **RANK}, "c1", should_stop=lambda: True)
    assert result.status == "STOPPED" and game.log == []


def test_ledger_days_and_second_looks():
    now = [1_800_000_000.0]
    ledger = ag.AllianceLedger(Store(), "a", clock=lambda: now[0])
    ledger.note(RANKS, True)
    assert not ledger.part_due(RANKS) and ledger.part_due(TASKS)
    ledger.note(TASKS, False)
    assert not ledger.part_due(TASKS)
    now[0] += ag.EMPTY_AGAIN_S
    assert ledger.part_due(TASKS)
    now[0] += 86400
    assert ledger.part_due(RANKS)
    for _ in range(2):
        ledger.note_failure()
    assert not ledger.is_due()
    now[0] += 86400
    assert ledger.is_due()
