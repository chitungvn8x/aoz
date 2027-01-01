"""Ke hoach 7 ngay, phan them 2026-12-28: qua tich diem va nhiem vu khieu chien. Game gia dung anh that (Note10+, da che ten)."""
import os
import sys

import cv2
import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
pytest.importorskip("winrt.windows.media.ocr")

import seven_day_plan_task as sd  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "seven_day")
_FRAMES = {}


def frame(name):
    if name not in _FRAMES:
        if name == "gathering":                      # hai xe thu thap + "1 Nhieu hon"
            _FRAMES[name] = cv2.imread(os.path.join(FIX, "map.jpg"))
            _FRAMES[name][100:275, :200] = cv2.imread(os.path.join(FIX, "..", "elite_monster", "map.png"))[100:275, :200]
        elif name == "covered":                      # thong bao he thong de len danh sach hanh quan
            _FRAMES[name] = cv2.imread(os.path.join(FIX, "map.jpg"))
            _FRAMES[name][101:173] = cv2.imread(os.path.join(FIX, "..", "broadcast_note10.png"))
        else:
            _FRAMES[name] = cv2.imread(os.path.join(FIX, name + ".jpg"))
        assert _FRAMES[name] is not None, name
    return _FRAMES[name].copy()


def framed(name):
    return np.vstack([np.zeros((39, 400, 3), np.uint8), frame(name)])


class Storage(dict):
    def load_raw_setting(self, key, default=None):
        return self.get(key, default)

    def save_raw_setting(self, key, value):
        self[key] = value


class Game:
    """Trang thai toi thieu cua game; cham sai cho nao thi test hong ngay."""

    def __init__(self, wins=0, gift=False, points=0, start="city", march=None, levels=99):
        self.now = 1_798_440_000.0
        self.wins, self.gift, self.points, self.page, self.levels = wins, gift, points, start, levels
        self.under, self.sent, self.won, self.foreign = "city", None, False, march
        self.taps, self.fights, self.opened_points = [], 0, 0

    def time(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds

    def _army(self):
        if self.sent is None:
            return None
        gone = self.now - self.sent
        if gone >= 86:
            self.sent, self.gift = None, self.gift or self.won
            return None
        return "march_out" if gone < 43 else "march_back"

    def name(self):
        march = self._army()
        if self.page == "map":
            return march or self.foreign or ("map_gift" if self.gift else "map")
        if self.page == "event":
            return "event_points" if self.points else "event_gift" if self.gift else "event"
        if self.page == "points":
            return f"points{self.points}"
        if self.page == "challenge":
            return "challenge_claim" if self.gift else "challenge_go"
        return self.page

    def capture(self):
        self.now += .5
        img = frame(self.name())
        if self.page == "challenge" and self.levels <= self.fights and not self.gift:
            img[640:, 300:] = 0                      # khong con nut Tiep tuc
        return img

    def click(self, x, y):
        name = self.name()
        self.taps.append((name, x, y))
        near = lambda a, b, r=22: abs(x - a) <= r and abs(y - b) <= r      # noqa: E731
        if self.page in ("city", "map") and near(30, 778, 26):
            self.page = "map" if self.page == "city" else "city"
        elif self.page in ("city", "map") and near(372, 337):
            self.under, self.page = self.page, "event"
        elif self.page == "event" and near(14, 18):
            self.page = self.under
        elif self.page == "event" and self.points and near(321, 426):
            self.page = "points"
        elif self.page == "event" and near(38, 153):
            self.page = "challenge"
        elif self.page == "event" and y < 100:
            pass                                     # tab ngay
        elif self.page == "points":
            assert self.points and (near(131, 263 + 96 * (3 - self.points)) or near(313, 263)), self.taps[-1]
            self.points -= 1
            self.page, self.back = "reward", "points"
        elif self.page == "challenge" and near(14, 18):
            self.page = "event"
        elif self.page == "challenge" and self.gift and near(344, 641):
            self.gift = False
            self.page, self.back = "reward", "challenge"
        elif self.page == "challenge" and not self.gift and near(344, 641):
            self.page = "target"
        elif self.page == "target" and near(200, 533):
            self.page = "formation"
        elif self.page == "formation" and near(327, 792):
            self.page = "reminder"
        elif self.page == "reminder" and near(200, 593, 14):
            self.sent, self.page = self.now, "map"
            self.fights += 1
            self.won = self.fights <= self.wins
        else:
            raise AssertionError(f"cham sai cho: {self.taps[-1]}")

    def press_esc(self):
        self.taps.append((self.name(), "esc", None))
        assert self.page in ("reward", "points"), f"ESC o {self.page}"
        self.page = self.back if self.page == "reward" else "event"

    def swipe(self, *a, **k):
        assert self.page in ("event", "points"), f"keo o {self.page}"


@pytest.fixture
def play(monkeypatch):
    def go(game, ledger=True, storage=None, **config):
        import city_expansion_task as ce
        monkeypatch.setattr(sd, "time", game)
        monkeypatch.setattr(ce, "time", game)
        storage = Storage() if storage is None else storage
        book = sd.ChallengeLedger(storage, "acc", clock=game.time) if ledger else None
        task = sd.SevenDayPlanTask(game, sd.SevenDayPlanConfig(challenge_ledger=book, **config),
                                   entry_recovery=game, sleep_fn=game.sleep)
        task.run()
        return task, task.last_result(), book
    return go


def test_challenge_icon_under_the_guide_hand():
    """Farm 2027-01-01: a blue glow and a pointing hand cover the red ring; the icon was missed on every visit."""
    assert sd.find_challenge_icon(framed("event_hand")) == ((38, 192), False)
    for name in ("map", "challenge_go", "challenge_claim"):
        assert sd.find_challenge_icon(framed(name))[0] is None, name


def test_glowing_cells_are_the_only_ones_taken():
    assert len(sd.find_glowing_cells(framed("points3"))) == 4        # 3 o thuong + VIP 2 da mo
    assert len(sd.find_glowing_cells(framed("points1"))) == 2
    assert sd.find_glowing_cells(framed("points0")) == []            # da tich va con khoa


@pytest.mark.parametrize("name,page", [("points3", sd.Extra.POINTS), ("challenge_go", sd.Extra.CHALLENGE),
                                       ("challenge_claim", sd.Extra.CHALLENGE), ("target", sd.Extra.TARGET),
                                       ("formation", sd.Extra.FORMATION), ("reminder", sd.Extra.REMINDER),
                                       ("event", None), ("map", None), ("city", None)])
def test_pages(name, page):
    assert sd.classify_extra(sd.read_text(framed(name))) == page


def test_point_gifts_are_claimed_and_no_fight_without_a_ledger(play):
    game = Game(points=3)
    task, res, _ = play(game, ledger=False)
    assert res.result_type == "COMPLETED" and game.points == 0
    assert task.stats["points"] == 3 and game.fights == 0 and game.page == "city"


def test_fights_until_the_first_loss_then_not_again_that_day(play):
    game, storage = Game(wins=2), Storage()
    task, res, book = play(game, storage=storage)
    assert res.result_type == "COMPLETED", res.summary
    assert "thang 2 tran, thua" in res.summary and game.fights == 3 and game.page == "city"
    assert task.stats["trophies"] == 2 and not game.gift
    assert not book.is_due()
    play(game, storage=storage)
    assert game.fights == 3
    game.now += 86400
    assert book.is_due()


def test_fights_when_the_guide_hand_covers_the_icon(play, monkeypatch):
    plain = Game.name
    monkeypatch.setattr(Game, "name", lambda self: "event_hand" if plain(self) == "event" else plain(self))
    game = Game(wins=1)
    task, result, book = play(game)
    assert game.fights == 2 and "thang 1 tran, thua tran sau" in result.summary, (result.summary, game.taps[-5:])


def test_strong_army_gets_no_reminder(play, monkeypatch):
    game = Game(wins=1)
    real = game.click

    def click(x, y):
        real(x, y)
        if game.page == "reminder":                  # quan manh hon: game cho di luon
            real(200, 593)
    monkeypatch.setattr(game, "click", click)
    _, res, _ = play(game)
    assert "thang 1 tran, thua" in res.summary and game.fights == 2


def test_waiting_gift_is_claimed_before_the_first_fight(play):
    game = Game(gift=True)
    task, res, _ = play(game)
    assert task.stats["trophies"] == 1 and "thang 0 tran, thua" in res.summary and game.fights == 1


@pytest.mark.parametrize("march,why", [("march_out", "con xe chua ve"), ("gathering", "con xe chua ve"),
                                       ("covered", "khong doc duoc danh sach")])
def test_no_fight_unless_every_fleet_is_home(play, march, why):
    """Xe danh, xe thu thap, danh sach bi che: de luot sau, khong tinh la thua hay loi."""
    game = Game(march=march)
    _, res, book = play(game)
    assert game.fights == 0 and why in res.summary and "de luot sau" in res.summary and game.page == "city"
    assert book.is_due() and set(book._today()) == {"day"}


@pytest.mark.parametrize("wins,said,left", [(9, "thang 1 tran, de luot sau", {"day"}), (0, "thang 0 tran, thua", {"day", "losses"})])
def test_fleets_are_checked_again_before_the_next_level(play, monkeypatch, wins, said, left):
    game = Game(wins=wins)
    army = game._army

    def someone_left():
        was = game.sent
        now = army()
        if was and not now:
            game.foreign = "gathering"
        return now
    monkeypatch.setattr(game, "_army", someone_left)
    task, res, book = play(game)
    assert game.fights == 1 and said in res.summary and set(book._today()) == left
    assert task.stats["trophies"] == min(wins, 1)


def test_broadcast_that_ends_only_delays_the_fight(play, monkeypatch):
    game = Game(march="covered")
    name = game.name

    def until():
        if game.now > 1_798_440_040:
            game.foreign = None
        return name()
    monkeypatch.setattr(game, "name", until)
    _, res, _ = play(game)
    assert game.fights == 1 and "thang 0 tran, thua" in res.summary


def test_last_level_done_ends_the_day(play):
    game = Game(wins=9, levels=1)
    _, res, book = play(game)
    assert game.fights == 1 and "khong con muc tieu" in res.summary and not book.is_due()


def test_stops_at_the_time_budget_and_goes_on_next_time(play):
    game = Game(wins=99)
    _, res, book = play(game, challenge_runtime_s=400)
    assert "het gio" in res.summary and 1 <= game.fights <= 3 and book.is_due() and game.page == "city"


def test_stop_button_is_honoured_during_a_battle(play):
    game = Game(wins=9)
    tasks = []
    original = sd.SevenDayPlanTask._wait_army_home

    def cancel(self):
        self._cancelled = True
        tasks.append(self)
        return original(self)
    sd.SevenDayPlanTask._wait_army_home = cancel
    try:
        _, res, _ = play(game)
    finally:
        sd.SevenDayPlanTask._wait_army_home = original
    assert tasks and res.result_type == "CANCELLED" and game.fights == 1


def test_ledger_stops_after_repeated_failures():
    now = [1_798_440_000.0]
    book = sd.ChallengeLedger(Storage(), "a", clock=lambda: now[0])
    for _ in range(sd.FAILS_PER_DAY):
        assert book.is_due()
        book.note_failure()
    assert not book.is_due()


# -- dau luot chay: goi quan ve roi danh -------------------------------------------------------
class Recall:
    def __init__(self, game, status="RECALLED"):
        self.game, self.status, self.calls = game, status, 0

    def __call__(self):
        self.calls += 1
        assert self.game.page == "map"
        if self.status == "RECALLED":
            self.game.foreign = None
        return self.status


def test_recall_then_fight(play):
    game = Game(wins=1, march="gathering")
    recall = Recall(game)
    _, res, book = play(game, fight_first=True, call_home=recall)
    assert recall.calls == 1 and game.fights == 2 and "thang 1 tran, thua" in res.summary and game.page == "city"
    assert not book.early_due()
    before = len(game.taps)
    play(game, storage=book._storage, fight_first=True, call_home=recall)          # da thua hom nay: khong cham gi
    assert len(game.taps) == before and recall.calls == 1


def test_no_recall_when_everything_is_home(play):
    game = Game()
    recall = Recall(game)
    play(game, fight_first=True, call_home=recall)
    assert recall.calls == 0 and game.fights == 1


def test_no_recall_when_the_challenge_is_finished_or_the_list_is_covered(play):
    for game, said in ((Game(march="gathering", levels=0), "khong con muc tieu"), (Game(march="covered"), "khong doc duoc")):
        recall = Recall(game)
        _, res, _ = play(game, fight_first=True, call_home=recall)
        assert recall.calls == 0 and game.fights == 0 and said in res.summary and game.page == "city"


def test_recall_skill_not_ready(play):
    game, storage = Game(march="gathering"), Storage()
    recall = Recall(game, "NOT_POSSIBLE")
    for _ in range(sd.RECALLS_PER_DAY + 1):
        _, res, book = play(game, storage=storage, fight_first=True, call_home=recall)
        assert res.success and "de luot sau" in res.summary
    assert recall.calls == sd.RECALLS_PER_DAY and game.fights == 0
    assert book.is_due() and not {"losses", "fails"} & set(book._today())


def test_event_over_costs_two_visits_and_no_recall(play, monkeypatch):
    game, storage = Game(march="gathering"), Storage()
    real = game.capture

    def without_icon():
        img = real()
        img[300:372, 340:] = 60
        return img
    monkeypatch.setattr(game, "capture", without_icon)
    recall = Recall(game)
    for day in range(1, 3):
        _, res, book = play(game, storage=storage, fight_first=True, call_home=recall)
        assert res.success and "khong thay su kien" in res.summary and not book.early_due()
        game.now += 86400
        assert book.early_due() is (day < 2)
    assert recall.calls == 0 and game.fights == 0
    book.note_event(True)                            # buoc thuong lai thay bieu tuong: nhin nham truoc do
    assert book.early_due()


def test_stop_while_recalling(play):
    game = Game(march="gathering")
    holder = []
    original = sd.SevenDayPlanTask._call_home

    def note(self):
        holder.append(self)
        return original(self)

    def recall():
        holder[0].cancel()
        return "STOPPED"
    sd.SevenDayPlanTask._call_home = note
    try:
        _, res, _ = play(game, fight_first=True, call_home=recall)
    finally:
        sd.SevenDayPlanTask._call_home = original
    assert res.result_type == "CANCELLED" and game.fights == 0


def test_error_in_the_early_fights_is_not_a_failed_task(play):
    def boom():
        raise RuntimeError("boom")
    _, res, book = play(Game(march="gathering"), fight_first=True, call_home=boom)
    assert res.success and "loi" in res.summary and book._today()["fails"] == 1
