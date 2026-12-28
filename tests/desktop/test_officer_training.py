"""Boi duong si quan: replayed on frames of phone 4 (Note10+, 2026-12-28) and the S10+ (2026-12-23). Names and chat are masked."""
import itertools
import json
import os

import cv2
import numpy as np
import pytest

pytest.importorskip("winrt.windows.media.ocr")

import officer_training as ot
from daily_job import CardOutcome
from officer_training import Page, VALUES

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "officers")
SHEET = cv2.imread(os.path.join(os.path.dirname(ot.__file__), "patterns", "Gather", "fill_digits.png"), 0)
CATALOG = ot.load_officers()
BY_ID = {o["id"]: o for o in CATALOG["officers"]}


@pytest.fixture(autouse=True)
def screenshots_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr("elite_monster._HERE", str(tmp_path))


def frame(name):
    for ext in (".png", ".jpg"):
        path = os.path.join(FIX, name + ext)
        if os.path.exists(path):
            return cv2.imread(path)
    raise FileNotFoundError(name)


def look(name):
    from types import SimpleNamespace
    return ot.OfficerTraining(SimpleNamespace(capture_game_area=lambda: frame(name)), {})._look()


@pytest.mark.parametrize("name,page", [
    ("city_note10", Page.HOME), ("city_s10", Page.HOME), ("zone0_s10", Page.HOME), ("zone1_s10", Page.HOME),
    ("ring_note10", Page.RING), ("ring_s10", Page.RING), ("card_note10", Page.UNKNOWN), ("stars_s10", Page.STARS),
    ("brown_note10", Page.OFFICERS), ("ginger_note10", Page.OFFICERS), ("layla_s10", Page.OFFICERS),
    ("upgrade_note10", Page.UPGRADE), ("upgrade_one_s10", Page.UPGRADE), ("upgrade_empty_s10", Page.UPGRADE)])
def test_pages(name, page):
    assert ot.classify(*look(name)) == page


@pytest.mark.parametrize("name,spot", [
    ("city_note10", (205, 361)), ("city_s10", (205, 354)), ("ring_note10", (205, 361)), ("zone1_s10", (333, 462)),
    ("zone0_s10", None), ("brown_note10", None), ("card_note10", None)])
def test_command_center(name, spot):
    got = ot.find_center(frame(name))
    assert (got is None) == (spot is None)
    if spot:
        assert abs(got[0] - spot[0]) <= 6 and abs(got[1] - spot[1]) <= 6


@pytest.mark.parametrize("name,spot", [("ring_note10", (160, 432)), ("ring_s10", (158, 434))])
def test_officers_button_of_the_ring(name, spot):
    got = ot.find_officers_button(*look(name))
    assert abs(got[0] - spot[0]) <= 8 and abs(got[1] - spot[1]) <= 8


@pytest.mark.parametrize("name,counts,stock,color", [
    ("upgrade_note10", (0, 0, 0), (4, 3, 0), "gray"), ("upgrade_one_note10", (0, 1, 0), (4, 2, 0), "green"),
    ("upgrade_after_note10", (0, 0, 0), (4, 2, 0), "gray"), ("upgrade_s10", (0, 0, 0), (1, 0, 0), "gray"),
    ("upgrade_one_s10", (1, 0, 0), (0, 0, 0), "green"), ("upgrade_empty_s10", (0, 0, 0), (0, 0, 0), "gray")])
def test_upgrade_table(name, counts, stock, color):
    img = frame(name)
    rows = ot.find_rows(img)
    assert sorted(rows, key=rows.get) == [500, 1000, 3000]
    assert tuple(ot.read_number(img, ot.COUNT_X, rows[v]) for v in VALUES) == counts
    assert tuple(ot.read_number(img, ot.STOCK_X, rows[v] + 18) for v in VALUES) == stock
    assert ot.button_color(img, ot.confirm_button(img), (20, 7)) == color
    assert [ot.button_lit(img, ot.MINUS_X, rows[v]) for v in VALUES] == [c > 0 for c in counts]
    assert [ot.button_lit(img, ot.PLUS_X, rows[v]) for v in VALUES] == [s > 0 for s in stock]


def shown(img):
    """Moi si quan trong danh sach ma khung hinh nay duoc nhan la dung."""
    return [i for i, o in BY_ID.items() if ot.shows_officer(img, o, CATALOG["officers"])]


@pytest.mark.parametrize("name,right", [
    ("brown_note10", "tien_si_brown"), ("brown_after_note10", "tien_si_brown"), ("ginger_note10", "ginger"), ("layla_s10", "layla"),
    ("name_medici_s10", "medici_f"), ("name_morgan_s10", "thieu_tuong_morgan"), ("name_saki_s10", "saki"),
    ("name_lorraine_s10", "lorraine_v"), ("name_bray_s10", "canh_sat_truong_bray"), ("name_cattie_s10", "cattie"),
    ("name_tifa_s10", "zt_tifa"), ("name_brown_s10", "tien_si_brown"), ("strip_locked_s10", "emily")])
def test_only_the_right_name_is_accepted(name, right):
    assert shown(frame(name)) == [right]


def test_all_35_real_names_match_exactly_one_entry():
    sheet, ids = frame("names_35_s10"), [i for i in BY_ID if i != "emily"]
    assert sheet.shape[0] == 46 * len(ids) == 46 * 35
    for k, who in enumerate(ids):
        img = np.zeros((805, 400, 3), np.uint8)
        img[54:100, 40:210] = sheet[46 * k:46 * (k + 1)]
        assert shown(img) == [who]
        noisy = np.clip(img + np.random.default_rng(k).normal(0, 6, img.shape), 0, 255).astype(np.uint8)
        score, got = ot.match_name(noisy)
        assert got == who, (who, got, score)


def test_f_and_i_medici_are_never_mixed_up():
    for who, other, k in (("medici_f", "medici_1", 1), ("medici_1", "medici_f", 2)):
        img = np.zeros((805, 400, 3), np.uint8)
        img[54:100, 40:210] = frame("names_35_s10")[46 * k:46 * (k + 1)]
        for blur in (0, .5, .9):
            seen = cv2.GaussianBlur(img, (0, 0), blur) if blur else img
            assert not ot.shows_officer(seen, BY_ID[other], CATALOG["officers"])
            assert ot.shows_officer(seen, BY_ID[who], CATALOG["officers"])


def test_officer_added_by_hand_is_read_as_text(monkeypatch):
    monkeypatch.setattr(ot, "_NAMES", {k: v for k, v in ot._name_pictures().items() if k != "ginger"})
    assert shown(frame("ginger_note10")) == ["ginger"] and shown(frame("name_saki_s10")) == ["saki"]


def test_names_that_look_alike_are_refused():
    assert not ot.is_officer(["ayla"], "Layla", ["Layla", "Kayla"])         # chu dau bi nhan 18+ che: khong doan
    assert ot.is_officer(["Layla"], "Layla", ["Layla", "Kayla"])
    assert not ot.is_officer([""], "Layla", []) and not ot.is_officer(["Ginger"], "Layla", [])


def test_tab_and_strip():
    assert ot.is_tab(ot.tab_labels(frame("brown_note10")), "Nội chính")
    assert ot.is_tab(ot.tab_labels(frame("layla_s10")), "Đặc luyện")
    assert not ot.is_tab(ot.tab_labels(frame("layla_s10")), "Nội chính")
    assert [owned for _, owned in ot.strip_cards(frame("brown_note10"))] == [True, True, True, False]
    assert [owned for _, owned in ot.strip_cards(frame("layla_s10"))] == [True, False, False, False]


def test_plus_is_not_the_star_arrow():
    for name in ("brown_note10", "layla_s10"):
        img = frame(name)
        x, y = ot.find_plus(img)
        assert x == 368 and abs(y - (img.shape[0] - 112)) <= 3
        img[-126:-96, 340:] = 0                                             # khong con nut "+": khong lay mui ten thay
        assert ot.find_plus(img) is None


# -- tinh so the ------------------------------------------------------------------
def test_plan_prefers_big_cards():
    assert ot.plan_cards(4000, {3000: 9, 1000: 9, 500: 9}) == {3000: 1, 1000: 1, 500: 0}
    assert ot.plan_cards(4000, {3000: 0, 1000: 9, 500: 9}) == {3000: 0, 1000: 4, 500: 0}
    assert ot.plan_cards(4000, {3000: 0, 1000: 3, 500: 9}) == {3000: 0, 1000: 3, 500: 2}
    assert ot.plan_cards(2500, {3000: 5, 1000: 1, 500: 1}) == {3000: 0, 1000: 1, 500: 1}
    assert ot.plan_cards(4000, {3000: None, 1000: 9}) == {3000: 1, 1000: 1}


def test_plan_is_the_largest_sum_that_never_exceeds():
    for amount, a, b, c in itertools.product(range(0, 9001, 500), range(4), range(5), range(5)):
        total = sum(v * n for v, n in ot.plan_cards(amount, {3000: a, 1000: b, 500: c}).items())
        best = max(s for x in range(a + 1) for y in range(b + 1) for z in range(c + 1)
                   if (s := 3000 * x + 1000 * y + 500 * z) <= amount)
        assert total == best


@pytest.mark.parametrize("value,amount", [(None, 1000), ("4000", 4000), (4200, 4000), ("", 1000), (499, 0), (-5, 0),
                                          ("abc", 0), (3500.0, 3500), (float("inf"), 0)])
def test_amount_from_the_settings(value, amount):
    assert ot.wanted_amount({"officer_exp_per_day": value}) == amount


# -- choi lai ca viec -----------------------------------------------------------------
class Store:
    def __init__(self):
        self.data = {}

    def load_raw_setting(self, key, default=None):
        return json.loads(json.dumps(self.data.get(key, default)))

    def save_raw_setting(self, key, value):
        self.data[key] = value


BLUE_PLUS = frame("upgrade_note10")[640 - 14:640 + 15, 293:322]
GRAY_PLUS = frame("upgrade_note10")[496 - 14:496 + 15, 293:322]
BLUE_MINUS = frame("upgrade_one_note10")[568 - 14:568 + 15, 92:121]
GRAY_MINUS = frame("upgrade_note10")[496 - 14:496 + 15, 92:121]
GREEN = frame("upgrade_one_note10")[424:450, 316:376]
ROWS = {500: 496, 1000: 568, 3000: 640}


def draw(img, number, x, y):
    """Viet so bang chinh mau chu cua game."""
    text = str(number)
    big = np.hstack([SHEET[:, int(c) * 25:(int(c) + 1) * 25] for c in text])
    small = cv2.resize(big, (round(25 * len(text) / 4), 10), interpolation=cv2.INTER_AREA).astype(int)
    small = np.clip((small - 40) * 1.6, 0, 255).astype(np.uint8)
    x0, y0 = round(x - small.shape[1] / 2), y - 5
    img[y - 7:y + 8, x - 14:x + 15] = np.median(img[y - 7:y + 8, x - 14:x + 15].reshape(-1, 3), axis=0) * .6
    spot = img[y0:y0 + 10, x0:x0 + small.shape[1]]
    np.maximum(spot, small[..., None], out=spot)


class Game:
    """Cho bam ngoai danh sach duoi day la loi: trong do co nut thang sao va hinh cac the."""

    def __init__(self, stock=(4, 3, 0), at="card", cap=10 ** 9, drop=0, tab=1, dead_confirm=False):
        self.stock, self.counts = dict(zip(VALUES, stock)), dict.fromkeys(VALUES, 0)
        self.at, self.cap, self.drop, self.tab, self.dead_confirm = at, cap, drop, tab, dead_confirm
        self.officer, self.log, self.time, self.given = "brown", [], 0.0, []

    @property
    def total(self):
        return sum(v * n for v, n in self.counts.items())

    def capture_game_area(self):
        if self.at == "officers":
            return frame("layla_s10" if self.tab == 4 else self.officer + "_note10")
        if self.at != "upgrade":
            return frame({"card": "card_note10", "city": "city_note10", "ring": "ring_note10", "stars": "stars_s10"}[self.at])
        img = frame("upgrade_note10")
        for v, y in ROWS.items():
            draw(img, self.counts[v], ot.COUNT_X, y)
            draw(img, self.stock[v] - self.counts[v], ot.STOCK_X, y + 18)
            more = self.stock[v] > self.counts[v] and self.total + v <= self.cap
            img[y - 14:y + 15, 293:322] = BLUE_PLUS if more else GRAY_PLUS
            img[y - 14:y + 15, 92:121] = BLUE_MINUS if self.counts[v] else GRAY_MINUS
        if self.total:
            img[424:450, 316:376] = GREEN
        return img

    def click(self, x, y):
        near = lambda sx, sy, r=14: abs(x - sx) <= r and abs(y - sy) <= r
        self.log.append((self.at, x, y))
        if self.at == "card" and near(196, 507, 30):
            self.at = "city"
        elif self.at == "city" and near(205, 361):
            self.at = "ring"
        elif self.at == "ring" and near(160, 435):
            self.at = "officers"
        elif self.at == "ring" and near(205, 361):
            self.at = "city"
        elif self.at == "officers" and y == 25:
            self.tab = ot.TAB_X.index(x) + 1
        elif self.at == "officers" and y > 740:
            self.officer = {0: "brown", 1: "ginger"}.get(int((x - 5) // 83), self.officer)
        elif self.at == "officers" and near(368, 710 if self.tab != 4 else 693, 10):
            self.at = "upgrade"
        elif self.at == "upgrade" and near(*ot.CONFIRM[:1], 437):
            assert self.total
            if not self.dead_confirm:
                self.given.append((self.officer, self.total))
                self.stock = {v: n - self.counts[v] for v, n in self.stock.items()}
                self.counts = dict.fromkeys(VALUES, 0)
        elif self.at == "upgrade" and x in (ot.PLUS_X, ot.MINUS_X):
            value = next(v for v, sy in ROWS.items() if abs(y - sy) <= 4)
            if self.drop:                                                    # may bo sot mot cu bam
                self.drop -= 1
            elif x == ot.MINUS_X:
                self.counts[value] = max(0, self.counts[value] - 1)
            elif self.counts[value] < self.stock[value] and self.total + value <= self.cap:
                self.counts[value] += 1
        else:
            raise AssertionError(f"{self.at}: bam nham cho ({x},{y})")

    def swipe(self, x0, y0, x1, y1, duration=0):
        assert self.at == "officers" and min(y0, y1) > 740, "chi keo dai si quan"

    def send_key(self, key):
        self.at = {"upgrade": "officers", "stars": "officers", "officers": "city"}[self.at]      # ESC cho khac la loi
        self.counts = dict.fromkeys(VALUES, 0)


def play(game, officer="tien_si_brown", amount=4000, ledger=None, kind="noi_chinh", **kw):
    def sleep(seconds):
        game.time += seconds
    config = {"enable_officer_training": True, "officer_type": kind, "officer_name": officer, "officer_exp_per_day": amount}
    kw.setdefault("clock", lambda: game.time)
    return ot.OfficerTraining(game, config, ledger, officers=CATALOG, sleep_fn=sleep, **kw).run()


CONFIG = {"officer_type": "noi_chinh", "officer_name": "tien_si_brown", "officer_exp_per_day": 4000}


def test_exact_amount_once_a_day():
    now = [1_800_000_000.0]
    ledger = ot.OfficerTrainingLedger(Store(), "a", lambda: now[0])
    game = Game()
    assert ledger.is_due(CONFIG)
    result = play(game, ledger=ledger)
    assert (result.status, result.used, result.cards) == ("DONE", 4000, {3000: 1, 1000: 1}), result.summary
    assert game.given == [("brown", 4000)] and game.at == "city"
    assert "Tiến sĩ Brown đã nhận 4.000" in result.summary and ";" not in result.summary
    assert not ledger.is_due(CONFIG) and ledger.pending() is None
    now[0] += 86400
    assert ledger.is_due(CONFIG)


def test_other_officer_and_lost_taps():
    game = Game(stock=(0, 12, 3), drop=2)
    result = play(game, "ginger", 11500)
    assert (result.status, result.cards) == ("DONE", {1000: 11, 500: 1}), result.summary
    assert game.given == [("ginger", 11500)]


def test_not_enough_cards_uses_the_largest_sum_and_says_so():
    game = Game()
    result = play(game, amount=20000)
    assert game.given == [("brown", 15000)] and result.status == "DONE"
    assert "cài 20.000" in result.summary and "không đủ thẻ" in result.summary


def test_cards_too_big_for_the_amount_are_not_used():
    ledger = ot.OfficerTrainingLedger(Store(), "a")
    game = Game(stock=(4, 0, 0))
    result = play(game, amount=2500, ledger=ledger)
    assert result.status == "NONE" and game.given == [] and game.at == "city"
    assert not ledger.is_due(CONFIG)


def test_game_limit_ends_normally():
    game = Game(stock=(4, 3, 3), cap=3500)
    result = play(game, amount=9000)
    assert result.status == "DONE" and game.given == [("brown", 3500)] and "giới hạn" in result.summary
    game = Game(cap=0)
    result = play(game)
    assert result.status == "NONE" and game.given == [] and "cấp tối đa" in result.summary


def test_missing_officer_uses_nothing():
    ledger = ot.OfficerTrainingLedger(Store(), "a")
    game = Game()
    result = play(game, "medici_1", ledger=ledger)
    assert result.status == "FAILED" and "chưa có sĩ quan I. Medici" in result.summary
    assert game.given == [] and not any(at == "upgrade" for at, *_ in game.log) and game.at == "city"
    config = {**CONFIG, "officer_name": "medici_1"}
    assert ledger.is_due(config)
    ledger.note_failure(config)
    assert not ledger.is_due(config) and ledger.is_due(CONFIG)               # sua cai dat thi thu lai ngay


def test_tab_is_changed_first():
    game = Game(tab=4)
    result = play(game)
    assert result.status == "DONE" and game.tab == 1 and game.given == [("brown", 4000)]


@pytest.mark.parametrize("officer,kind,amount,word", [
    ("", "noi_chinh", 1000, "chưa chọn"), ("layla", "noi_chinh", 1000, "không thuộc loại"), ("tien_si_brown", "noi_chinh", 100, "500")])
def test_bad_settings_touch_nothing(officer, kind, amount, word):
    game = Game()
    result = play(game, officer, amount, kind=kind)
    assert result.status == "FAILED" and word in result.summary and game.log == []


def test_interrupted_after_confirm_is_not_repeated():
    ledger = ot.OfficerTrainingLedger(Store(), "a")
    ledger.note_pressing({3000: 1, 1000: 1, 500: 0}, {3000: 5, 1000: 4, 500: 0})
    game = Game(stock=(4, 3, 0))                                             # da tru: lan bam truoc co hieu luc
    result = play(game, ledger=ledger)
    assert result.status == "DONE" and game.given == [] and "đã dùng 4.000" in result.summary
    assert not ledger.is_due(CONFIG)


def test_interrupted_before_the_game_took_it_starts_over():
    ledger = ot.OfficerTrainingLedger(Store(), "a")
    ledger.note_pressing({3000: 1, 1000: 1, 500: 0}, {3000: 4, 1000: 3, 500: 0})
    game = Game(stock=(4, 3, 0))
    assert play(game, ledger=ledger).status == "DONE" and game.given == [("brown", 4000)]


def test_unclear_interruption_uses_nothing_more():
    ledger = ot.OfficerTrainingLedger(Store(), "a")
    ledger.note_pressing({3000: 1, 1000: 0, 500: 0}, {3000: 9, 1000: 9, 500: 9})
    game = Game()
    result = play(game, ledger=ledger)
    assert result.status == "DONE" and game.given == [] and "không khớp" in result.summary


def test_dead_confirm_is_reported_and_remembered():
    ledger = ot.OfficerTrainingLedger(Store(), "a")
    game = Game(dead_confirm=True)
    result = play(game, ledger=ledger)
    assert result.status == "FAILED" and result.used == 0 and ledger.pending() is not None
    assert sum(at == "upgrade" and x == ot.CONFIRM[0] for at, x, _ in game.log) == 2


def test_star_window_is_only_closed():
    game = Game(at="stars")
    job = ot.OfficerTraining(game, {}, officers=CATALOG, sleep_fn=lambda s: None)
    job._deadline = float("inf")
    job._open_upgrade(BY_ID["tien_si_brown"])
    assert game.at == "upgrade" and [entry[0] for entry in game.log] == ["officers"]


def test_goes_by_the_map_when_the_card_has_no_button(monkeypatch):
    game, moved = Game(at="city"), []
    monkeypatch.setattr(ot.OfficerTraining, "open_card", lambda self, title: CardOutcome.NO_BUTTON)
    assert play(game, go_to_start=lambda: moved.append(1)).status == "DONE" and moved == [1]
    game = Game(at="city")
    assert play(game).status == "FAILED" and game.given == []                # khong co duong nao khac


def test_stop_and_time_limit():
    game = Game()
    assert play(game, should_stop=lambda: len(game.log) >= 5).status == "STOPPED" and game.given == []
    game = Game()
    result = play(game, max_runtime_s=5)
    assert result.status == "FAILED" and "hết thời gian" in result.summary and game.given == []


def test_errors_never_escape():
    class Broken:
        def capture_game_area(self):
            raise OSError("mat ket noi")
    assert ot.OfficerTraining(Broken(), CONFIG, officers=CATALOG, sleep_fn=lambda s: None).run().status == "FAILED"


@pytest.mark.parametrize("fling", [0, 60, 200])
@pytest.mark.parametrize("who", ["tien_si_brown", "medici_f", "bray", "zt_tifa", "medici_1"])
def test_officer_is_found_along_a_scrolled_strip(who, fling):
    who = {"bray": "canh_sat_truong_bray"}.get(who, who)
    game = Strip(fling)
    game.loading = 2                                                         # dai con trong luc moi doi tab
    job = ot.OfficerTraining(game, {}, sleep_fn=lambda s: None)
    job._deadline = float("inf")
    if who == "medici_1":
        with pytest.raises(ot._End) as end:
            job._pick_officer(BY_ID[who])
        assert end.value.status == "FAILED" and "chưa có sĩ quan I. Medici" in end.value.summary and len(game.log) <= 9
    else:
        job._pick_officer(BY_ID[who])
        assert SHOWN[game.chosen] == BY_ID[who]["name"]


def test_locked_officer_that_is_already_on_screen():
    game = Strip()
    game.tab = 3                                                             # Emily: xem duoc, nut "+" xam
    job = ot.OfficerTraining(game, {}, sleep_fn=lambda s: None)
    job._deadline = float("inf")
    assert not ot.can_train(frame("strip_locked_s10")) and ot.can_train(frame("name_saki_s10"))
    with pytest.raises(ot._End) as end:
        job._pick_officer(BY_ID["emily"])
    assert "chưa có sĩ quan Emily" in end.value.summary and game.log == []


def test_officers_file():
    data = ot.load_officers()
    kinds = {t["id"] for t in data["types"]}
    assert kinds and data["officers"] and all(o["type"] in kinds and o["id"] and o["name"] for o in data["officers"])
    assert len({o["id"] for o in data["officers"]}) == len(data["officers"])
    assert len(data["types"]) == 5 and all(o["rarity"] in ("orange", "purple", "blue") for o in data["officers"])
    assert set(ot._name_pictures()) == {o["id"] for o in data["officers"]}
    with open(os.path.join(os.path.dirname(ot.__file__), "z_orange_officers.json"), encoding="utf-8") as fh:
        orange = {o["id"]: o["name"] for o in json.load(fh)}
    assert {o["id"]: o["name"] for o in data["officers"] if o["rarity"] == "orange" and o["id"] != "emily"}.items() <= orange.items()
    assert ot.load_officers("khong_co.json") == {"types": [], "officers": []}


# -- dai si quan dai, dung khung hinh S10+ 28/12 ------------------------------------------
NAMES = ["brown", "medici", "morgan", "saki", "lorraine", "bray", "cattie", "tifa"]
SHOWN = ["Tiến sĩ Brown", "F. Medici", "Thiếu tướng Morgan", "Saki", "Lorraine.V", "Cảnh sát trưởng Bray", "Cattie", "ZT. Tifa"]


def tiles():
    """O si quan that: 4 o dau, 4 o cuoi cua tab Noi chinh, 4 o chua so huu."""
    out = []
    for name, first in (("strip_a", 5), ("strip_b", 69), ("strip_locked", 5)):
        strip = frame(name + "_s10")[-78:]
        out += [cv2.resize(strip[:, round(first + 83.3 * i):round(first + 83.3 * (i + 1))], (83, 78)) for i in range(4)]
    return out


class Strip:
    """Trang si quan co dai 12 o: 8 o da so huu, 4 o chua. fling: keo xong con troi them."""

    def __init__(self, fling=0, slow=2):
        self.fling, self.slow, self.loading = fling, slow, 0
        self.offset, self.chosen, self.tab, self.log = 0, 0, 1, []
        self.cards = np.hstack(tiles())

    def capture_game_area(self):
        label = {1: "brown", 2: "saki", 3: "strip_locked", 4: "cattie", 5: "tifa"}[self.tab]
        if self.tab == 3:
            return frame("strip_locked_s10")
        img = frame(f"name_{NAMES[self.chosen]}_s10")
        img[:50] = frame(f"name_{label}_s10")[:50]
        img[-78:] = 0
        if self.loading:
            self.loading -= 1
            return img
        view = self.cards[:, self.offset:self.offset + 395]
        img[-78:, 5:5 + view.shape[1]] = view
        return img

    def click(self, x, y):
        self.log.append((x, y))
        if y == 25:
            self.tab, self.offset, self.chosen, self.loading = ot.TAB_X.index(x) + 1, 0, 0, self.slow
            return
        assert y == 805 - 45, (x, y)
        index = (x - 5 + self.offset) // 83
        assert index < 8, "khong bam si quan chua so huu"
        self.chosen = index

    def swipe(self, x0, y0, x1, y1, duration=0):
        assert min(y0, y1) > 740
        move = x0 - x1
        move += self.fling if move > 0 else 0
        self.offset = min(max(0, self.offset + move), self.cards.shape[1] - 395)

    def send_key(self, key):
        raise AssertionError("khong duoc ESC")


def test_strip_readiness_and_ownership():
    assert not ot.strip_ready(frame("strip_loading_s10")) and ot.strip_ready(frame("strip_locked_s10"))
    assert ot.strip_ready(frame("layla_s10")) and ot.strip_ready(frame("brown_note10"))
    assert not any(owned for _, owned in ot.strip_cards(frame("strip_locked_s10")))
    for name in ("strip_a", "strip_b", "strip_c"):
        img = np.vstack([np.zeros((715, 400, 3), np.uint8), frame(name + "_s10")])
        cards = ot.strip_cards(img)
        assert len(cards) >= 4 and all(owned for _, owned in cards)


@pytest.mark.parametrize("fling", [0, 60, 200])
def test_tour_visits_every_owned_officer_once(fling, tmp_path):
    from tools import officer_tour as tour
    game, result = Strip(fling), {"tabs": [], "officers": []}

    def save(img, name):
        cv2.imwrite(str(tmp_path / (name + ".png")), img)
        return name + ".png"
    tour.tour(tour.Guard(game, sleep=lambda s: None), save, result, tabs=(1, 3))
    names = [o["name"] for o in result["officers"]]
    assert len(names) == 8 and all(ot.is_officer([got], want, SHOWN) for got, want in zip(names, SHOWN)), names
    assert [t["tab"] for t in result["tabs"]] == [1, 3] and all(o["tab"] == 1 for o in result["officers"])
    assert sum(y != 25 for _, y in game.log) == 8
    tour.name_sheet(str(tmp_path), result)
    assert (tmp_path / "names.png").exists() and (tmp_path / "tab1_08_portrait.png").exists()


# -- tools/officer_tour.py --------------------------------------------------------------
def test_tour_guard():
    from tools import officer_tour as tour
    game = Strip()
    guard = tour.Guard(game, sleep=lambda s: None)
    guard.look()
    for spot in ((368, 693), (368, 653), (27, 693), (340, 100), (20, 25), (375, 25), (200, 400)):
        with pytest.raises(tour.Blocked):
            guard.tap(*spot)
    assert game.log == []


def test_tour_never_presses_back_in_the_city():
    from tools import officer_tour as tour
    with pytest.raises(RuntimeError):
        tour.ensure_page(tour.Guard(Game(at="city"), sleep=lambda s: None))  # ESC o thanh pho lam Game bao KeyError


def test_tour_dry_run():
    from tools import officer_tour as tour
    assert tour.dry_run(os.path.join(FIX, "layla_s10.png"))[0]["name"] == "Layla"
