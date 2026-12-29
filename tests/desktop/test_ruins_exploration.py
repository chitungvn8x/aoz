"""Ruins exploration: replayed on real frames of phone 2, phone 3 and the S10+ (2026-12-26)."""
import glob
import os
from dataclasses import replace
from datetime import datetime, timezone

import cv2
import numpy as np
import pytest

pytest.importorskip("winrt.windows.media.ocr")

import roi_adapter
import ruins_exploration as re_
from ruins_exploration import March, Page, Plan, RowState, RuinsLedger, TierRow

FIX = os.path.join(os.path.dirname(__file__), "fixtures")
WON, NEXT, LOCKED = RowState.WON, RowState.NEXT, RowState.LOCKED
_CACHE = {}


@pytest.fixture(autouse=True)
def screenshots_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr("elite_monster._HERE", str(tmp_path))


def frame(name):
    if name not in _CACHE:
        found = glob.glob(os.path.join(FIX, "ruins", name + ".*"))
        assert len(found) == 1, name
        img = cv2.imread(found[0])
        _CACHE[name] = img[39:] if img.shape[0] == 844 else img
    return _CACHE[name].copy()


def page_of(name):
    img = frame(name)
    job = re_.RuinsExploration(None)
    job.adapter = type("A", (), {"capture_game_area": lambda self: img})()
    return job._page(*job._look())


# -- screens --------------------------------------------------------------
@pytest.mark.parametrize("name,page", [
    ("city_p3", "MAP"), ("map_p3", "MAP"), ("map_sent_p3", "MAP"), ("map_going_p2", "MAP"), ("map_back_p2", "MAP"),
    ("quest_growth_p2", "QUEST"), ("quest_daily_p3", "QUEST"), ("card_p3", "QUEST"), ("ring_p3", "RING"),
    ("zones_p3", "ZONES"), ("s10_zones", "ZONES"), ("loading_p3", "LOADING"), ("tiers_1_2left_p2", "TIERS"),
    ("tiers_4_2left_p3", "TIERS"), ("tiers_0left_p3", "TIERS"), ("s10_cu_dan", "TIERS"), ("s10_quan_su", "TIERS"),
    ("formation_10_p3", "FORMATION"), ("formation_p2", "FORMATION"), ("popup_2_p3", "POPUP"), ("popup_1_p3", "POPUP"),
    ("residents_full_p1", "RESIDENTS_FULL")])
def test_pages(name, page):
    assert page_of(name).value == page


def test_half_loaded_formation_is_not_the_formation():
    assert page_of("formation_empty_p3") in (Page.UNKNOWN, Page.LOADING)      # army still at 1%


def test_dimmed_map_is_not_the_map():
    """A dialog over the map: the menu bar is still readable but dark, so ESC stays allowed."""
    _CACHE["dimmed"] = (frame("map_p3") * .45).astype(np.uint8)
    assert page_of("dimmed") == Page.UNKNOWN


@pytest.mark.parametrize("name,locked", [("zones_p3", {"cong_nghiep", "quan_su"}), ("s10_zones", set())])
def test_locked_zones(name, locked):
    img = frame(name)
    spots = re_.tile_positions(re_.read_text(img))
    assert {k for k, p in spots.items() if re_.is_locked(img, p)} == locked and len(spots) == 5


@pytest.mark.parametrize("name,left,rows", [
    ("tiers_1_2left_p2", 2, [(1, NEXT, 2800), (2, LOCKED, None), (3, LOCKED, None), (4, LOCKED, None)]),
    ("tiers_2_1left_p2", 1, [(1, WON, 2000), (2, NEXT, 7500), (3, LOCKED, None), (4, LOCKED, None)]),
    ("tiers_4_2left_p3", 2, [(2, WON, 7500), (3, WON, 22750), (4, NEXT, 61805), (5, LOCKED, None)]),
    ("tiers_5_1left_p3", 1, [(3, WON, 38850), (4, WON, 89535), (5, NEXT, 180000), (6, LOCKED, None)]),
    ("tiers_0left_p3", 0, [(4, WON, 89535), (5, WON, 180000), (6, LOCKED, None), (7, LOCKED, None)]),
    ("s10_cu_dan", 0, [(8, WON, 822560), (9, WON, 1409310), (10, LOCKED, None)]),
    ("s10_quan_su", 0, [(7, WON, 966720), (8, WON, 1304860), (9, LOCKED, None), (10, LOCKED, None)])])
def test_tier_rows(name, left, rows):
    img = frame(name)
    view = re_.read_tiers(img, re_.read_text(img))
    assert view.left == left and [(r.tier, r.state, r.enemy) for r in view.rows] == rows


def test_unreadable_power_is_not_guessed():
    img = frame("tiers_4_2left_p3")
    img[492:516, 262:330] = (40, 30, 60)
    view = re_.read_tiers(img, re_.read_text(img))
    assert view.row(4).state == NEXT and view.row(4).enemy is None
    assert re_.choose(view.rows, 2, 10**6, 1.5, {}) == Plan(3, 2, False)


def test_counter_that_disagrees_with_the_buttons_is_not_trusted():
    img = frame("tiers_4_2left_p3")
    img[180:212] = frame("tiers_0left_p3")[180:212]
    assert re_.read_tiers(img, re_.read_text(img)).left is None


@pytest.mark.parametrize("name,own,fuel,travel", [
    ("formation_10_p3", 147227, (10, 100), 36), ("formation_5_p3", 147200, (5, 90), 36), ("formation_p2", 21289, (5, 82), 53)])
def test_formation(name, own, fuel, travel):
    assert re_.read_formation(frame(name)) == re_.Formation(own, fuel, 100, travel)


@pytest.mark.parametrize("line,value", [
    ("5/90", (5, 90)), ("10/100", (10, 100)), ("5/O", (5, 0)), ("l0 / 3", (10, 3)), ("50000/50000", None), ("90", None), ("5/", None)])
def test_fuel_text(line, value):
    assert re_._parse_ratio(line) == value


def glyphs(img):
    """Columns of the digits in the fuel field."""
    lit = (img[70:81, 272:315].min(axis=2) > 120).any(axis=0)
    edges = np.flatnonzero(np.diff(np.r_[0, lit.astype(int), 0])) + 272
    return list(zip(edges[::2], edges[1::2]))


def little_fuel():
    """5/90 without its 9: 5/0."""
    img = frame("formation_5_p3")
    _, _, nine, zero = glyphs(img)
    digit = img[68:83, zero[0] - 1:zero[1] + 1].copy()
    img[68:83, nine[0] - 1:zero[1] + 1] = img[68:83, zero[1] + 6:zero[1] + 7]
    img[68:83, nine[0]:nine[0] + digit.shape[1]] = digit
    return img


def test_fuel_missing_is_read():
    assert re_.read_formation(little_fuel()).fuel == (5, 0)


# -- choice -----------------------------------------------------------------
ROWS = [TierRow(2, 0, WON, 7500), TierRow(3, 0, WON, 22750), TierRow(4, 0, NEXT, 61805), TierRow(5, 0, LOCKED)]
TOP = [TierRow(9, 0, WON, 1409310), TierRow(10, 0, WON, 2300560)]
LOST = {"won": 3, "lost": 4, "lost_power": 50000}


@pytest.mark.parametrize("rows,left,own,ratio,record,plan", [
    (ROWS, 2, 147000, 1.5, {}, Plan(4, 1, True)),
    (ROWS, 2, None, 1.5, {}, Plan(4, 1, True)),                 # own power unknown: go and look
    (ROWS, 2, 41204, 1.5, {}, Plan(4, 1, True)),                # 61806
    (ROWS, 2, 41203, 1.5, {}, Plan(3, 2, False)),               # 61804.5: just too strong
    (ROWS, 1, 41203, 1.5, {}, Plan(3, 1, False)),
    (ROWS, 2, 41203, 2.0, {}, Plan(4, 1, True)),                # the limit is a setting
    (ROWS, 2, 54999, 1.5, LOST, Plan(3, 2, False)),             # lost before, not 10% stronger
    (ROWS, 2, 55000, 1.5, LOST, Plan(4, 1, True)),
    (ROWS, 2, None, 1.5, LOST, Plan(4, 1, True)),
    (ROWS, 2, 10000, 1.5, {}, Plan(2, 2, False)),               # weak army: one tier lower
    (ROWS, 2, 1000, 1.5, {}, None),
    (ROWS, 0, 10**6, 1.5, {}, None),
    (TOP, 2, 10**6 * 2, 1.5, {}, Plan(10, 2, False)),
    ([TierRow(1, 0, NEXT, 2000), TierRow(2, 0, LOCKED)], 2, 1000, 1.5, {}, None),
    ([TierRow(1, 0, NEXT, None), TierRow(2, 0, LOCKED)], 2, 10**6, 1.5, {}, None)])
def test_choose(rows, left, own, ratio, record, plan):
    assert re_.choose(rows, left, own, ratio, record) == plan


# -- march bars ---------------------------------------------------------------
def with_bar(img, bar, row=0):
    img[118 + 34 * row:153 + 34 * row, :182] = bar
    return img


def going():
    return frame("map_sent_p3")[118:153, :182]


def coming_back():
    return frame("map_back_p2")[118:153, :182]


def gathering():
    return cv2.imread(os.path.join(FIX, "march_list_note10.png"))[118:153, :182]


def folded(img):
    img[118:260, :182] = cv2.imread(os.path.join(FIX, "march_list_folded_again_note10.png"))[118:260, :182]
    return img


def test_march_bars():
    read = re_.read_marches
    assert read(frame("map_sent_p3")).attacks == [March(False, 36)]
    assert [m.seconds for m in read(frame("map_going_p2")).attacks] == [12]      # half green: direction not always read
    assert read(frame("map_back_p2")).attacks == [March(True, 49)]
    assert read(frame("map_p3")) == re_.MarchView([], 0, False, False)
    view = read(with_bar(with_bar(frame("map_p3"), gathering()), going(), 1))
    assert view.others == 1 and view.attacks == [March(False, 36)]
    view = read(folded(frame("map_p3")))
    assert view.folded and view.others == 2 and not view.attacks


# -- the whole job --------------------------------------------------------------
class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def sleep(self, s):
        self.now += s


BUTTONS = {("won", 2): ("tiers_4_2left_p3", 241), ("won", 1): ("tiers_5_1left_p3", 242), ("won", 0): ("tiers_0left_p3", 243),
           "next": ("tiers_5_1left_p3", 504), "gray": ("tiers_5_1left_p3", 635)}
COUNTERS = {2: "tiers_4_2left_p3", 1: "tiers_5_1left_p3", 0: "tiers_0left_p3"}


class Zone:
    def __init__(self, base, first, y, powers, won, left=2):
        self.base, self.first, self.y, self.powers, self.won, self.left = base, first, y, powers, won, left

    def render(self):
        img = frame(self.base)
        for i in range(4):
            tier, y = self.first + i, self.y + 131 * i
            kind = ("won", self.left) if tier <= self.won else \
                "next" if tier == self.won + 1 and self.left else "gray"
            name, y0 = BUTTONS[kind]
            img[y + 20:y + 104, 296:386] = frame(name)[y0 + 20:y0 + 104, 296:386]
        img[180:212] = frame(COUNTERS[self.left])[180:212]
        return img


class FakeGame:
    """Moves on only when the right button is tapped. Real tier pages with real buttons pasted in."""

    TRAVEL = 36

    def __init__(self, strength=1.3, popups=0, left=2, page="city", gather=False, fuel=True, own=None, top=0):
        self.clock, self.page, self.popups, self.gather, self.fuel = Clock(), page, popups, gather, fuel
        self.own, self.strength, self.top = own, strength, top
        self.zones = {
            "cu_dan": Zone("tiers_4_2left_p3", 2, 241, {2: 7500, 3: 22750, 4: 61805, 5: 136800}, 3, left),
            "khoa_hoc": Zone("tiers_1_2left_p2", 1, 241, {1: 2800, 2: 9625, 3: 30100, 4: 74495}, 0, left),
            "thi_chinh": Zone("tiers_5_1left_p3", 3, 242, {3: 38850, 4: 89535, 5: 180000, 6: 333000}, 4, left)}
        self.zone = self.plan = self.sent_at = None
        self.sent, self.exit_dialog, self.stacked, self.after_send, self.arrow_only = [], False, 0, "map", False
        self.ring_works = True
        self.full, self.asking, self.continued, self.cancelled = None, False, 0, 0   # full: None | "ok" | "stuck"

    def away(self):
        return self.sent_at is not None and self.clock() - self.sent_at < 2 * self.TRAVEL

    def capture_game_area(self):
        self.clock.now += .3
        img = self.picture()
        return cv2.copyMakeBorder(img, self.top, 0, 0, 0, cv2.BORDER_CONSTANT) if self.top else img

    def picture(self):
        if self.page == "map":
            if self.away() and self.stacked and self.clock() - self.sent_at > self.TRAVEL:
                return frame(f"popup_{min(2, self.stacked)}_p3")
            img = frame("map_p3")
            row = 0
            if self.gather:
                with_bar(img, gathering())
                row = 1
            if self.away():
                with_bar(img, going() if self.clock() - self.sent_at < self.TRAVEL else coming_back(), row)
            return img
        if self.asking:
            return frame("residents_full_p1")
        if self.page == "tiers":
            return self.zones[self.zone].render()
        if self.page == "formation":
            if not self.fuel:
                return little_fuel()
            return frame("formation_p2") if self.own else frame("formation_10_p3" if self.plan[1] == 2 else "formation_5_p3")
        if self.page == "weird":
            return np.full((822, 400, 3), 40, np.uint8)
        return frame({"city": "city_p3", "quest": "quest_growth_p2", "daily": "quest_daily_p3", "card": "card_p3",
                      "ring": "ring_p3", "zones": "zones_p3"}[self.page])

    def popup_open(self):
        return self.page == "map" and self.away() and self.stacked and self.clock() - self.sent_at > self.TRAVEL

    def click(self, x, y):
        y -= self.top
        near = lambda px, py, dx=30, dy=14: abs(x - px) <= dx and abs(y - py) <= dy
        wrong = AssertionError(f"wrong tap {x},{y} on {self.page}")
        assert not self.popup_open(), "tapped under the popup"
        if self.asking:                         # never the green "Tang gioi han" button at (320, 543)
            if near(285, 636, 50):
                self.continued += 1
                if self.full == "ok":
                    self.page, self.zone, self.asking = "tiers", "cu_dan", False
            elif near(121, 637, 45):
                self.cancelled += 1
                self.asking = False
            else:
                raise wrong
            return
        if self.arrow_only and near(25, 17):
            self.back()
        elif self.page in ("city", "map") and near(114, 793, 20, 25):
            self.page = "quest"
        elif self.page == "map" and near(204, 378, 20, 20):
            assert not self.away(), "the army is not home yet"
            self.page = "ring" if self.ring_works else "map"
        elif self.page == "quest" and near(124, 62, 60):
            self.page = "daily"
        elif self.page == "daily" and near(332, 640, 60, 50):
            self.page = "card"
        elif self.page == "card" and near(200, 512, 60):
            self.page = "ring"
        elif self.page == "ring" and near(200, 255, 25, 25):
            self.page = "zones"
        elif self.page == "zones":
            for name, (cx, cy) in {"cu_dan": (103, 205), "khoa_hoc": (298, 205), "thi_chinh": (103, 392)}.items():
                if near(cx, cy, 80, 70):
                    if name == "cu_dan" and self.full:
                        self.asking = True
                        return
                    self.page, self.zone = "tiers", name
                    return
            raise wrong
        elif self.page == "tiers" and near(340, y, 38):
            z = self.zones[self.zone]
            for i in range(4):
                tier, dy = z.first + i, y - (z.y + 131 * i)
                if tier <= z.won and abs(dy - 41) < 16 and z.left:
                    self.plan = (tier, 1)
                elif tier <= z.won and abs(dy - 83) < 16 and z.left == 2:
                    self.plan = (tier, 2)
                elif tier == z.won + 1 and abs(dy - 62) < 16 and z.left:
                    self.plan = (tier, 1)
                else:
                    continue
                self.page = "formation"
                return
            raise wrong
        elif self.page == "formation" and near(327, 791, 58):
            assert self.fuel and not self.away(), "sent without fuel or while the army was out"
            self.page = self.after_send
            if self.page == "map":
                self.send()
        else:
            raise wrong

    def send(self):
        z, (tier, turns) = self.zones[self.zone], self.plan
        self.sent.append((self.zone, tier, turns))
        self.sent_at, self.stacked = self.clock(), self.popups
        z.left -= turns
        if tier == z.won + 1 and z.powers[tier] <= self.strength * (self.own or 147200):
            z.won = tier

    def back(self):
        self.page = {"zones": "map", "tiers": "zones", "formation": "tiers", "card": "daily", "daily": "map",
                     "quest": "map", "weird": "formation"}.get(self.page, self.page)

    def send_key(self, key):
        assert key == "{ESC}"
        if self.popup_open():
            self.stacked -= 1
            return
        if self.asking:
            return
        if self.page in ("map", "city", "ring"):
            self.exit_dialog = True
        if not self.arrow_only:
            self.back()


class Store(dict):
    def load_raw_setting(self, key, default=None):
        return self.get(key, default)

    def save_raw_setting(self, key, value):
        self[key] = value


def play(game, ledger=None, ratio=1.5, **kw):
    ledger = ledger or RuinsLedger(Store(), "a")
    job = re_.RuinsExploration(game, ledger, ratio, clock=game.clock, sleep_fn=game.clock.sleep, **kw)
    result = job.run()
    assert not game.exit_dialog, "ESC on the map"
    return result, ledger


def test_full_run_wins_and_repeats():
    """cu dan 4, 5 won; khoa hoc 1, 2 won; thi chinh 5 won, then 6 is too strong so 5 again."""
    game = FakeGame(popups=2)
    result, ledger = play(game)
    assert game.sent == [("cu_dan", 4, 1), ("cu_dan", 5, 1), ("khoa_hoc", 1, 1), ("khoa_hoc", 2, 1),
                         ("thi_chinh", 5, 1), ("thi_chinh", 5, 1)]
    assert (result.done, result.marches, game.page) == (True, 6, "map") and ledger.is_done()
    assert [ledger.zone(k)["won"] for k in ("cu_dan", "khoa_hoc", "thi_chinh")] == [5, 2, 5]
    assert "Thăm dò phế tích" in result.summary


def test_defeat_is_remembered_and_the_won_tier_repeated():
    game = FakeGame(strength=1.0, gather=True)         # tier 5 (180000) is lost; a gathering march is listed too
    result, ledger = play(game)
    assert game.sent[-2:] == [("thi_chinh", 5, 1), ("thi_chinh", 4, 1)] and result.done
    record = ledger.zone("thi_chinh")
    assert (record["won"], record["lost"], record["lost_power"]) == (4, 5, 147200)
    # Next day, same army: no second try of tier 5, both turns on tier 4 in one march.
    again = FakeGame(strength=1.0)
    again.zones["cu_dan"].left = again.zones["khoa_hoc"].left = 0
    play(again, ledger)
    assert again.sent == [("thi_chinh", 4, 2)]


def test_weak_army_steps_down_or_skips():
    game = FakeGame(own=21289)
    result, _ = play(game)
    assert game.sent[0] == ("cu_dan", 3, 2)             # 22750 <= 1.5 * 21289 < 61805
    assert result.done and not any(s[0] == "thi_chinh" for s in game.sent)


def test_out_of_fuel_ends_the_day():
    game = FakeGame(fuel=False)
    result, ledger = play(game)
    assert result.done and result.marches == 0 and "hết xăng" in result.summary
    assert ledger.is_done() and game.page == "map" and game.sent == []


def test_fuel_for_one_turn_is_still_used(monkeypatch):
    game, real = FakeGame(), re_.read_formation
    monkeypatch.setattr(re_, "read_formation", lambda img: replace(real(img), fuel=(
        5 * game.plan[1], 27 - 5 * sum(turns for _, _, turns in game.sent))))
    result, _ = play(game)
    turns = [t for _, _, t in game.sent]
    assert sum(turns) == 5 and turns[-1] == 1           # 27 fuel = 5 turns, the last one alone
    assert result.done and "hết xăng" in result.summary


def test_no_turns_left():
    game = FakeGame(left=0)
    result, ledger = play(game)
    assert result.done and game.sent == [] and ledger.zone("cu_dan")["won"] == 3


def test_run_with_black_bar():
    roi_adapter.set_viewport_insets(822 + 39, 39)
    try:
        game = FakeGame(top=39, popups=1)
        game.zones["cu_dan"].left = game.zones["khoa_hoc"].left = 0
        result, _ = play(game)
        assert result.done and result.marches == 2
    finally:
        roi_adapter.clear_viewport_insets()


def test_back_arrow_when_esc_does_nothing():
    game = FakeGame(left=0)
    game.arrow_only = True
    assert play(game)[0].done and game.page == "map"


def test_goes_through_the_quest_card_when_the_ruins_do_not_open():
    game = FakeGame()
    game.zones["cu_dan"].left = game.zones["khoa_hoc"].left = 0
    game.ring_works = False
    result, _ = play(game)
    assert result.done and result.marches == 2


def test_stop_while_the_army_is_out():
    game = FakeGame()
    result, ledger = play(game, should_stop=lambda: game.away() and game.clock() - game.sent_at > 10)
    assert not result.done and result.marches == 1 and not ledger.is_done()
    assert ledger._load()["attempts"] == 0               # a user stop is not a failed attempt
    assert game.clock() - game.sent_at < 15 and game.page == "map"


def test_unknown_window_after_set_out(tmp_path):
    game = FakeGame()
    game.after_send = "weird"
    result, ledger = play(game, screenshot_dir=str(tmp_path))
    assert not result.done and not ledger.is_done() and game.page == "map" and game.sent == []
    assert list(tmp_path.glob("*after_set_out.png"))


def test_time_limit_ends_the_run():
    game = FakeGame()
    result, _ = play(game, max_runtime_s=60)
    assert not result.done and "hết thời gian" in result.summary


# -- waiting for the army --------------------------------------------------------
def wait_with(pictures, one_way=36, foreign=0):
    """pictures(t) -> frame t seconds after departure; returns when the job called the army home."""
    clock = Clock()
    start = clock()

    class Phone:
        escapes = []

        def capture_game_area(self):
            clock.now += .3
            return pictures(clock() - start)

        def send_key(self, key):
            self.escapes.append(clock() - start)

    job = re_.RuinsExploration(Phone(), clock=clock, sleep_fn=clock.sleep)
    job._deadline, job._foreign = clock() + 3000, foreign
    job._wait_home(start, one_way)
    return clock() - start


def test_missing_bar_too_early_is_not_home():
    assert wait_with(lambda t: frame("map_p3")) >= 67          # the bar was never read, only time counts


def test_bar_that_stays_longer_is_waited_for():
    assert 100 <= wait_with(lambda t: with_bar(frame("map_p3"), coming_back()) if t < 100 else frame("map_p3")) < 115


def test_gathering_bar_does_not_hold_the_next_army():
    assert 67 <= wait_with(lambda t: with_bar(frame("map_p3"), gathering())) < 85


def test_folded_list_needs_more_time():
    assert wait_with(lambda t: folded(frame("map_p3"))) >= 110


def test_another_attack_march_is_not_ours():
    assert 67 <= wait_with(lambda t: with_bar(frame("map_p3"), coming_back()), foreign=1) < 85


def test_army_that_never_returns_is_a_failure():
    with pytest.raises(re_._End) as end:
        wait_with(lambda t: with_bar(frame("map_p3"), coming_back()))
    assert not end.value.done


# -- ledger ----------------------------------------------------------------------
def ts(*a):
    return datetime(*a, tzinfo=timezone.utc).timestamp()


def test_ledger_days_attempts_and_restart(tmp_path):
    from aoz_desktop.core.storage import EncryptedLocalStorage
    path, now = str(tmp_path / "s.enc"), [ts(2026, 12, 26, 13)]
    clock = lambda: now[0]
    ledger = RuinsLedger(EncryptedLocalStorage(path), "a", clock)
    assert not ledger.is_done() and ledger.zone("cu_dan") == {"won": 0, "lost": None, "lost_power": None}
    ledger.note_attempt()
    assert not ledger.is_done()
    ledger.set_zone("cu_dan", won=4, lost=5, lost_power=1000)
    ledger.mark_done()
    again = RuinsLedger(EncryptedLocalStorage(path), "a", clock)
    assert again.is_done() and not RuinsLedger(EncryptedLocalStorage(path), "b", clock).is_done()
    now[0] = ts(2026, 12, 26, 23, 59)                   # 06:59 in Vietnam
    assert again.is_done()
    now[0] = ts(2026, 12, 27, 0, 0)
    assert not again.is_done() and again.zone("cu_dan") == {"won": 4, "lost": 5, "lost_power": 1000}
    again.note_attempt()
    assert not again.is_done()
    again.note_attempt()
    assert again.is_done()                              # two unfinished tries are enough for one day


def test_a_new_city_with_every_zone_locked_is_done_for_today():
    """Phone 4, 27/12: the chains hide every zone title, so the page looked like it never loaded."""
    assert re_.all_locked(frame("zones_all_locked")) and not re_.all_locked(frame("zones_p3"))
    game = FakeGame()
    real = game.picture
    game.picture = lambda: frame("zones_all_locked") if game.page == "zones" else real()
    result, ledger = play(game)
    assert result.done and ledger.is_done() and game.sent == [] and game.page in ("map", "ring")


def test_residents_full_question_is_answered_with_continue():
    """Phone 1, 2026-12-29: the question covered the zones page, the job gave up and the next jobs failed too."""
    game = FakeGame()
    game.full = "ok"
    result, ledger = play(game)
    assert game.sent[:2] == [("cu_dan", 4, 1), ("cu_dan", 5, 1)] and len(game.sent) == 6
    assert (result.done, game.page, game.asking) == (True, "map", False) and ledger.is_done()
    assert game.continued >= 1 and game.cancelled == 0


def test_residents_full_question_that_stays_is_cancelled_on_the_way_out():
    game = FakeGame()
    game.full = "stuck"
    result, _ = play(game)
    assert not result.done and not game.sent
    assert (game.page, game.asking) == ("map", False) and game.cancelled >= 1
    assert game.continued <= 9
