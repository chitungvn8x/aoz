"""Automatic monster level: rules checked with the real fights of 2026-12-31, screens with real pictures, flow with a fake game."""
import json
import os
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

import formation_ratio
import monster_auto as auto
import monster_screens as screens
import monster_task as mt
from monster_auto import AutoLevel, MonsterLedger, PowerTable, Report
from monster_reports import MonsterReports

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "monster_auto")


def picture(name):
    return cv2.imread(os.path.join(FIXTURES, f"{name}.png"))


@pytest.fixture
def ocr():
    pytest.importorskip("winrt.windows.media.ocr")


class Store:
    def __init__(self):
        self.data = {}

    def load_raw_setting(self, key, default=None):
        return self.data.get(key, default)

    def save_raw_setting(self, key, value):
        self.data[key] = value


class Clock:
    now = 1_798_700_000.0

    def __call__(self):
        return self.now


def sent(level, power, tried=False, at=0.0, fleets=2):
    return {"fleets": fleets, "level": level, "power": power, "try": tried, "at": at}


# --- power table -----------------------------------------------------------------

def test_power_table_keeps_what_is_read_and_estimates_the_rest():
    store = Store()
    table = PowerTable(store)
    assert table.power(17) == 133600
    assert 20520 < table.power(10) < table.power(11) < 44100
    assert table.power(21) >= 266700 * 1.3
    assert table.learn(10, 27000) and PowerTable(store).power(10) == 27000
    assert not table.learn(11, 50000), "above level 12: a misread number"
    assert not table.learn(11, 9200)
    assert table.power(11) < 44100


# --- rules, Lime -----------------------------------------------------------------

def test_first_level_follows_the_last_fleet():
    table = PowerTable()
    assert auto.highest_level(130816, 20, table) == 16      # 130,816 without a titan, Lv.17 has 133,600
    assert auto.highest_level(156806, 20, table) == 17
    assert auto.highest_level(178248, 17, table) == 17      # Lv.18 not open yet
    assert auto.highest_level(100, 20, table) == 1


def test_lime_with_two_fleets_stays_on_17_until_the_weakest_has_150000():
    """Real: 156,806 and 129,594 both won at 17/18; 108,777 lost at 17."""
    table = PowerTable()
    entry = {"level": 17, "weak": 123803, "state": "won", "won_level": 17}
    assert auto.plan_level(entry, 20, table, True, "d") == (17, False)
    assert auto.plan_level({**entry, "weak": 150000}, 20, table, True, "d") == (17, False)
    assert auto.plan_level({**entry, "weak": 150400}, 20, table, True, "d") == (18, True)
    assert auto.plan_level({**entry, "weak": 150400}, 20, table, False, "d") == (17, False), "only the last fleet tries"
    assert auto.plan_level({**entry, "weak": 150400}, 17, table, True, "d") == (17, False), "18 not open"
    assert auto.plan_level({**entry, "weak": 150400}, None, table, True, "d") == (17, False), "limit unreadable"
    assert auto.plan_level({**entry, "weak": 150400, "state": "unknown"}, 20, table, True, "d") == (17, False)
    assert auto.plan_level({**entry, "weak": 150400, "failed_day": "d"}, 20, table, True, "d") == (17, False)


def test_a_loss_lowers_the_level_and_wants_more_troops():
    table = PowerTable()
    entry = {"level": 17, "weak": 108777, "state": "won", "won_level": 17}
    lost = auto.apply_results(entry, [sent(17, 177463), sent(17, 108777)], {17: [False, True]}, table, "d", 2)
    assert (lost["level"], lost["lost_level"], lost["lost_ratio"], lost["state"]) == (16, 17, 0.814, "lost")
    won = auto.apply_results(lost, [sent(16, 177378), sent(16, 108772)], {16: [True, True]}, table, "d2", 2)
    assert (won["level"], won["state"]) == (16, "won")
    assert not auto.plan_level({**won, "weak": 115000}, 20, table, True, "d2")[1]
    assert auto.plan_level({**won, "weak": 116000}, 20, table, True, "d2") == (17, True)     # 0.868 >= 0.864


def test_a_failed_try_keeps_the_level_and_a_won_try_raises_it():
    table = PowerTable()
    entry = {"level": 17, "weak": 151000, "state": "won", "won_level": 17}
    fleets = [sent(17, 170000), sent(18, 151000, True)]
    failed = auto.apply_results(entry, fleets, {17: [True], 18: [False]}, table, "d", 2)
    assert (failed["level"], failed["lost_level"], failed["failed_day"], failed["state"]) == (17, 18, "d", "won")
    assert not auto.plan_level({**failed, "weak": 176000}, 20, table, True, "d")[1], "one failed try a day"
    assert auto.plan_level({**failed, "weak": 160000}, 20, table, True, "e") == (18, True)
    assert auto.plan_level({**failed, "weak": 158000}, 20, table, True, "e") == (17, False)
    won = auto.apply_results(entry, fleets, {17: [True], 18: [True]}, table, "d", 2)
    assert (won["level"], won["won_level"]) == (18, 18) and "lost_level" not in won
    unread = auto.apply_results(entry, fleets, None, table, "d", 2)
    assert (unread["level"], unread["state"]) == (17, "unknown")


def test_part_of_a_round_never_raises_the_weakest_power():
    table = PowerTable()
    entry = {"level": 17, "weak": 129594, "state": "won", "won_level": 17}
    part = auto.apply_results(entry, [sent(17, 177547)], {17: [True]}, table, "d", 2)
    assert part["weak"] == 129594


# --- reports ---------------------------------------------------------------------

def test_one_full_round_replaces_the_power_of_an_earlier_weak_fleet():
    """Pear: the third fleet was still fighting, so an old 61,212 kept the team one level lower for seven fights."""
    clock = Clock()
    ledger = MonsterLedger(Store(), "acc", clock)
    ledger.put(3, {"level": 14, "weak": 61212, "state": "lost", "won_level": 14, "won_power": 76613,
                   "lost_level": 15, "lost_power": 66866, "lost_ratio": 0.795})
    for power in (120000, 110000, 75939):
        ledger.add_sent(3, 14, power, False)
        clock.now += 60
    assert ledger.settle([Report(14, True, 0)] * 2, final=False) and len(ledger.pending()) == 1
    entry = ledger.entry(3)
    assert entry["weak"] == 75939 and auto.plan_level(entry, 17, ledger.powers, True, ledger.day()) == (15, True)


def test_only_reports_of_this_run_count():
    fleets = [sent(17, 1, at=1000), sent(18, 1, True, at=1060)]
    rows = [Report(18, False, 0), Report(17, True, 60), Report(17, False, 960)]
    assert auto.match_reports(fleets, rows, 1300) == ({18: [False], 17: [True]}, False)
    assert auto.match_reports(fleets, rows[1:], 1300) == (None, False), "the try is not over yet"
    assert auto.match_reports(fleets, [rows[1], rows[2]], 1300)[0] is None
    assert auto.match_reports(fleets, [None, *rows], 1300) == (None, True), "covered by a broadcast"
    assert auto.match_reports(fleets, [*rows[:2], None], 1300)[1] is False, "older rows do not matter"
    lords = [Report(None, True, 0), *rows]
    assert auto.match_reports(fleets, lords, 1300)[0] == {18: [False], 17: [True]}


def test_ledger_settles_what_is_over_and_keeps_the_rest():
    store, clock = Store(), Clock()
    ledger = MonsterLedger(store, "acc", clock)
    assert ledger.describe() == ""
    ledger.put(2, {"level": 17, "weak": 123803, "state": "new"})
    ledger.add_sent(2, 17, 148158, False)
    clock.now += 60
    ledger.add_sent(2, 17, 123803, False)
    clock.now += 200
    assert ledger.settle([Report(17, True, 60)], final=False)
    assert len(ledger.pending()) == 1, "the second fleet is still on its way"
    clock.now += 60
    assert MonsterLedger(store, "acc", clock).settle([Report(17, True, 0), Report(17, True, 120)], final=False)
    assert ledger.pending() == []
    assert ledger.describe() == "Đang đánh Lv.17 với 2 xe; Lv.18 cần thêm quân"
    assert ledger.entry(3) is None, "another number of fleets starts anew"
    assert MonsterLedger(store, "other", clock).describe() == ""


def test_unreadable_results_stay_for_the_next_run_then_count_as_unknown():
    ledger = MonsterLedger(Store(), "acc", Clock())
    ledger.put(1, {"level": 17, "weak": 178000, "state": "won", "won_level": 17})
    ledger.add_sent(1, 17, 178000, False)
    assert not ledger.settle(None, final=False) and len(ledger.pending()) == 1
    assert not ledger.settle(None, final=True) and ledger.pending() == []
    assert ledger.entry(1)["state"] == "unknown" and ledger.entry(1)["level"] == 17
    assert "giữ nguyên cấp" in ledger.describe()


def test_limit_below_a_won_level_is_a_misread():
    ledger = MonsterLedger(None, "")
    ledger.put(2, {"level": 17, "weak": 1, "state": "won", "won_level": 17})
    levels = AutoLevel(ledger, 8)
    assert [levels.plausible_limit(n) for n in (7, 17, 20, 36, None)] == [None, 17, 20, None, None]
    assert levels.pick(7, 2, False) == 17


# --- pictures --------------------------------------------------------------------

@pytest.mark.parametrize("level", [1, 3, 10, 16, 17, 20])
def test_reads_the_highest_open_level(ocr, level):
    assert screens.read_limit(picture(f"panel_{level}")) == level


@pytest.mark.parametrize("text, level", [
    ("Oi tan qÅi cap t 7 tro xuöng", 17), ("Chi c0 tsa vet 3 trå •uöng", 3), ("cap 18 tro", 18), ("Chi c0 tsa t trå •uöng", 1), ("Chi th6 cap to tro •uöng", 10), ("cap 99 tro", None), ("", None)])
def test_limit_text(text, level):
    assert screens.parse_limit(text) == level


@pytest.mark.parametrize("name, level, power, unlock", [
    ("card_17", 17, 133600, None), ("card_17_b", 17, 133600, None), ("card_3", 3, 1500, None),
    ("card_18_locked", 18, 176900, 17), ("card_16_locked", 16, 118800, 2), ("card_8_locked", 8, 12420, 1)])
def test_monster_cards(ocr, name, level, power, unlock):
    img = picture(name)
    task = mt.MonsterTask(SimpleNamespace(serial="x"), mt.MonsterConfig(screenshot_dir="debug/monster"))
    opened, _, button = task._detect_monster_attack_button(img)
    assert opened, "both buttons look like the attack button to the old detector"
    assert screens.read_card(img, button) == screens.Card(level, power)
    assert screens.is_quick_find(img, button) == (unlock is not None)
    assert screens.read_unlock_level(img, button) == unlock


@pytest.mark.parametrize("name, expected, titan", [
    ("form_titan", (55512, 55512, 177916, 100), (67, 178)), ("form_no_titan", (55512, 55512, 130816, 100), None),
    ("form_56", (55508, 55512, 123803, 56), (193, 178)), ("form_small", (23155, 34600, 40232, 100), None),
    ("form_54", (49896, 50500, 130833, 54), (67, 178))])
def test_formation_header(ocr, name, expected, titan):
    img = picture(name)
    form = screens.read_formation(img)
    assert (form.troops, form.capacity, form.power, form.percent) == expected
    assert form.full == (name not in ("form_small", "form_54"))
    assert screens.ticked_titan(img) == titan


def test_target_arrow_on_bright_sand():
    """Phone 4, 2026-12-31: the template missed it and the search ended with "not found"."""
    task = mt.MonsterTask(SimpleNamespace(serial="x"), mt.MonsterConfig(screenshot_dir="debug/monster"))
    img = picture("arrow_on_sand")
    found, _, x, y, _ = task._detect_cyan_arrow_location(img)
    assert found and abs(x - 184) <= 2 and abs(y - 308) <= 2
    img[290:325, 170:200] = img[290:325, 210:240]       # sand only
    assert not task._detect_cyan_arrow_location(img)[0]


def test_busy_popup_is_cancelled_not_confirmed():
    x, y = screens.find_target_busy(picture("busy"))
    assert 60 < x < 190 and 418 < y < 447       # blue "Hủy"
    assert screens.find_target_busy(picture("form_titan")) is None
    assert screens.find_target_busy(picture("list_banner")) is None


def test_report_lists(ocr):
    def rows(name):
        return [r and (r.level, r.won, r.age_s) for r in screens.parse_reports(picture(name))]
    assert rows("list_even")[:4] == [(17, True, 0), (18, True, 0), (18, True, 360), (16, True, 1080)]
    assert rows("list_lost")[:3] == [(17, False, 0), (19, False, 540), (18, True, 720)]
    covered = rows("list_banner")
    assert covered[0] == (17, True, 0) and covered[1] is None and covered[2] == (17, False, 960)
    assert rows("list_lords")[-2:] == [(None, True, 10800), (None, True, 10800)]
    # A new account: level 1 and two reports of the 7-day challenge, which are no normal monsters.
    assert rows("list_tifa") == [(1, True, 0), (None, False, 46800), (None, False, float("inf"))]


class MailPhone:
    """Map -> Thu -> list; the banner is gone at the third look."""

    def __init__(self):
        self.screen, self.taps, self.looks = "map", [], 0

    def capture(self):
        if self.screen == "list":
            self.looks += 1
            return picture("list_banner" if self.looks < 3 else "list_even")
        return picture("mail") if self.screen == "mail" else np.zeros((822, 400, 3), np.uint8)

    def click(self, x, y):
        self.taps.append((x, y))
        self.screen = {"map": "mail", "mail": "list"}[self.screen]

    def send_key(self, key):
        assert key == "{ESC}" and self.screen != "map", "ESC on the map opens the exit dialog"
        self.screen = {"list": "mail", "mail": "map"}[self.screen]


def test_reads_the_reports_past_a_broadcast_and_returns_to_the_map(ocr):
    phone = MailPhone()
    reports = MonsterReports(phone, phone.capture, lambda img: phone.screen == "map", lambda: phone.screen == "map",
                             sleep=lambda s: None)
    fleets = [sent(17, 1, at=0), sent(18, 1, at=0)]
    rows = reports.read(lambda found: auto.match_reports(fleets, found, 300)[1])
    assert auto.match_reports(fleets, rows, 300)[0] == {17: [True], 18: [True]}
    assert phone.screen == "map" and len(phone.taps) == 2


def test_reports_never_tap_when_the_map_is_not_reached():
    phone = MailPhone()
    assert MonsterReports(phone, phone.capture, lambda img: False, lambda: False, sleep=lambda s: None).read(lambda r: False) is None
    assert phone.taps == []


# --- even split ------------------------------------------------------------------

class Army:
    """Troops at home and the capacity of one fleet, as the formation screen shows them."""

    def __init__(self, home, capacity=55512):
        self.home, self.capacity, self.percent, self.typed = home, capacity, 100, []

    def apply(self, adapter, percent):
        self.percent = percent
        self.typed.append(percent)
        return True

    def read(self):
        return screens.Formation(min(self.capacity, self.home * self.percent // 100), self.capacity, 1000, self.percent)

    def split(self, remaining, first=None, most=None):
        return formation_ratio.split_evenly(None, remaining, self.read, sleep_fn=lambda s: None, apply=self.apply,
                                            first=first, most=most)


@pytest.mark.parametrize("home, remaining, expected", [
    (155000, 2, 35), (99000, 1, 56), (30000, 1, 100), (60000, 2, 50), (60000, 4, 25), (900000, 1, 6)])
def test_even_split_stays_below_the_capacity(home, remaining, expected):
    army = Army(home)
    share = army.split(remaining)
    assert abs(share - expected) <= 2 and share <= expected
    assert not army.read().full and army.percent == share
    assert len(army.typed) <= 7


def test_even_split_tries_the_last_share_first():
    army = Army(135000)
    share = army.split(2)
    known = Army(135000)
    assert known.split(2, first=share) == share and known.typed == [share]
    fewer = Army(135000 * 4 // 5)
    assert abs(fewer.split(2, first=share) - 50) <= 2, "wounded troops: a larger share fits now"
    more = Army(135000 * 21 // 20)
    assert more.split(2, first=share) < share and not more.read().full


@pytest.mark.parametrize("home, remaining, first", [(90000, 1, None), (135000, 2, 50), (46000, 1, None), (180000, 1, 58)])
def test_even_split_leaves_the_part_of_a_fleet_that_came_home_early(home, remaining, first):
    """Pear: a fleet that had come home meanwhile let the next one take 50,000 and left 36,000 for the last."""
    army = Army(home, capacity=50500)
    assert army.split(remaining, first=first, most=45000)
    assert 43000 <= army.read().troops <= 45000 * formation_ratio.SHARE_SLACK


def test_even_split_finds_the_share_of_three_fleets_at_once():
    army = Army(135000, capacity=50500)
    assert army.split(1, most=45000) == 33 and army.typed == [50, 33]


def test_even_split_with_less_than_a_fair_share_sends_all_of_it():
    army = Army(36000, capacity=50500)
    assert army.split(1, most=45000) == 100 and army.typed == []


def test_one_win_does_not_let_a_weaker_fleet_go():
    """Pear, Lv.15: won with 76,613, lost with 66,866 and 61,212."""
    ledger = MonsterLedger(Store(), "acc", Clock())
    ledger.put(3, {"level": 15, "weak": 76457, "state": "won", "won_level": 15, "won_power": 76613})
    levels = AutoLevel(ledger, 8)
    levels.pick(17, 3, False)
    assert levels.decide(15, 75500, None, 84100) is None
    assert levels.decide(15, 66866, None, 84100) == 14 and ledger.entry(3)["level"] == 14


def test_a_try_won_by_a_much_stronger_fleet_does_not_raise_the_others():
    entry = {"level": 14, "weak": 76000, "state": "won", "won_level": 14, "won_power": 71855}
    for power, level in ((128000, 14), (77000, 15)):
        sent = [{"level": 14, "power": 76000, "try": False, "at": 0}, {"level": 15, "power": power, "try": True, "at": 1}]
        new = auto.apply_results(entry, sent, {14: [True], 15: [True]}, PowerTable(), "d", 2)
        assert new["level"] == level and new["state"] == "won"


def test_losses_belong_to_the_weakest_fleets():
    entry = {"level": 15, "weak": 76457, "state": "won", "won_level": 15, "won_power": 76613}
    sent = [{"level": 15, "power": p, "try": False, "at": 0} for p in (66866, 128345, 115139, 61212)]
    new = auto.apply_results(entry, sent, {15: [False, True, True, False]}, PowerTable(), "d", 3)
    assert (new["level"], new["lost_level"], new["lost_power"], new["lost_ratio"]) == (14, 15, 66866, 0.795)
    assert not auto.can_try({**new, "weak": 70000}, 15, PowerTable()) and auto.can_try({**new, "weak": 76000}, 15, PowerTable())


def test_fewer_marches_than_configured_keep_the_level_and_the_open_results():
    """Pear: four fleets configured, three possible; the level was computed with the first of them."""
    clock = Clock()
    ledger = MonsterLedger(Store(), "acc", clock)
    ledger.put(4, {"level": 13, "weak": 62363, "state": "new"})
    for power in (110000, 90000, 62000):
        ledger.add_sent(4, 13, power, False)
    levels = AutoLevel(ledger, 8)
    levels.march_limit_found(3, 3)
    assert ledger.entry(3)["level"] == 13 and levels.should_read()
    clock.now += 300
    assert ledger.settle([Report(13, True, 0)] * 3, final=False)
    assert ledger.entry(3)["state"] == "won" and ledger.entry(3)["weak"] == 62000 and ledger.pending() == []


def test_a_round_keeps_one_level():
    """Pear: the second fleet went to 15 while the first one was on its way to 14."""
    entry, table = {"level": 14, "weak": 89943, "state": "new"}, PowerTable()
    assert auto.plan_level(entry, 17, table, True, "d", mid_round=True) == (14, False)
    assert auto.plan_level(entry, 17, table, False, "d")[0] == 15


def test_even_split_refuses_an_unconfirmed_share():
    army = Army(155000)
    army.read = lambda: screens.Formation(50000, 55512, 1000, 100)
    assert army.split(2) is None


# --- whole flow with a fake game -------------------------------------------------

S = mt.MonsterGameState
FORM_SET_OUT = (333, 780)
CARD_BUTTON = (200, 537)


# What the cards of the fake game say: measured levels, invented ones in between.
MONSTERS = {**auto.SEED_POWERS, 1: 500, 4: 2600, 5: 4300, 6: 6500, 7: 9200, 9: 17000, 10: 24000, 11: 33000,
            14: 71000, 15: 92000, 21: 330000, 22: 400000}


class Game:
    """Troops of one strength, two titans (47,000 and 25,500 power). Fleets come home in the order they left."""

    def __init__(self, monkeypatch, store, home=155000, per_troop=1.87, opened=20, slots=2, trips=4, win_ratio=0.83,
                 clock=None, busy=0):
        self.home, self.per_troop, self.opened, self.slots, self.trips = home, per_troop, opened, slots, trips
        self.win_ratio, self.busy, self.clock = win_ratio, busy, clock or Clock()
        self.screen, self.level, self.percent, self.titan = "map", 1, 100, None
        self.out, self.fights, self.reports, self.reads, self.sizes = [], [], [], 0, []
        self.ledger = MonsterLedger(store, "acc", self.clock)
        self.task = task = mt.MonsterTask(self, mt.MonsterConfig(auto_level=True, ledger=self.ledger, fleet_count=slots,
                                                                max_dispatches=0, configured_level=8, wait_home_at_end=False))
        monkeypatch.setattr(mt.time, "sleep", lambda s: None)
        monkeypatch.setattr(formation_ratio, "apply_formation_ratio", self._apply)
        for name, value in dict(read_limit=lambda i: self.opened, read_formation=lambda i: self._form(),
                                ticked_titan=lambda i: self.titan and self.titan[0],
                                read_card=lambda i, b: screens.Card(self.level, MONSTERS[self.level]),
                                is_quick_find=lambda i, b: self.level > self.opened,
                                read_unlock_level=lambda i, b: self.opened,
                                find_target_busy=lambda i: (128, 432) if self.screen == "busy" else None).items():
            monkeypatch.setattr(screens, name, value)
        monkeypatch.setattr(mt, "read_march_rows", lambda *a, **k: [])
        states = {"map": S.WORLD_MAP_READY, "panel": S.MONSTER_SEARCH_BASE, "card": S.MONSTER_ATTACK_MENU,
                  "form": S.FORMATION_SCREEN, "busy": S.UNKNOWN}
        task.frames, task.no_troops_frame = {}, None
        for name, value in dict(
                _capture_screenshot=lambda: np.zeros((822, 400, 3), np.uint8),
                _recent_screenshot=lambda *a, **k: np.zeros((822, 400, 3), np.uint8),
                _detect_state=lambda s: (states[self.screen], 0.0), _ensure_world_map=self._to_map,
                _open_resource_search=self._open_panel, _verify_monster_search_base=lambda: (self.screen == "panel", 0.0),
                _set_level=self._set_level, _verify_exact_search_level=lambda: self.level == task.search_level,
                _scan_level=self._scan, _avoid_claimed_monster=lambda: True,
                _open_monster_card=self._open_card, _read_card_level=lambda *a: self.level,
                _detect_queue_full=lambda s: False, _claim_target=lambda s, panel_open: True,
                _detect_formation_screen=lambda s: (self.screen == "form", 0.0, FORM_SET_OUT),
                _detect_out_of_mobility=lambda s: (self.trips <= 0, "mobility_under_10" if self.trips <= 0 else "ok"),
                _detect_battle_power_warning=lambda s: (False, (0, 0)),
                fleet_tracker=SimpleNamespace(count_active_fleets=self._count, ocr_reader=None)).items():
            setattr(task, name, value)
        monkeypatch.setattr(mt, "MonsterReports", lambda *a: SimpleNamespace(read=self._read_reports))

    serial = "fake"

    def _to_map(self):
        self.screen = "map"
        return True, S.WORLD_MAP_READY

    def _open_panel(self):
        assert self.screen == "map"
        self.screen = "panel"
        return True, S.MONSTER_SEARCH_BASE

    def _set_level(self, level):
        assert self.screen == "panel"
        self.level = level
        return True

    def _scan(self):
        self.task._last_arrow_info = (200, 265, 24)
        return S.MONSTER_SEARCH_FOUND, 0.0

    def _open_card(self, *a):
        self.screen = "card"
        return True, np.zeros((822, 400, 3), np.uint8), CARD_BUTTON

    def _count(self, screenshot):
        # The oldest fleet comes home once every slot is taken.
        if len(self.out) >= self.slots:
            troops, _ = self.out.pop(0)
            self.home += troops
        return len(self.out)

    def _troops(self):
        return min(55512, self.home * self.percent // 100)

    def _free_titan(self):
        gone = [t for _, t in self.out]
        return next((t for t in (((67, 178), 47000), ((193, 178), 25500)) if t not in gone), None)

    def _form(self):
        return screens.Formation(self._troops(), 55512, int(self._troops() * self.per_troop) + (self.titan or (0, 0))[1], self.percent)

    def _apply(self, adapter, percent):
        assert self.screen == "form"
        self.percent, self.titan = percent, self._free_titan()
        return True

    def send_key(self, key):
        assert self.screen != "map", "ESC on the map opens the exit dialog"
        self.screen = "map"

    def click(self, x, y):
        if self.screen == "card":
            assert (x, y) == CARD_BUTTON and self.level <= self.opened, "attacked a level that is not open"
            if self.busy:
                self.busy -= 1
                self.screen = "busy"
                return
            self.screen, self.percent, self.titan = "form", 100, self._free_titan()
        elif self.screen == "busy":
            assert (x, y) == (128, 432), "must cancel"
            self.screen = "map"
        elif self.screen == "form" and y == 178:
            self.titan = None if self.titan else self._free_titan()
        elif self.screen == "form":
            assert (x, y) == FORM_SET_OUT
            power = self._form().power
            troops = self._troops()
            self.home -= troops
            self.out.append((troops, self.titan))
            self.trips -= 1
            won = power / MONSTERS[self.level] >= self.win_ratio
            self.fights.append((self.level, power, won))
            self.sizes.append(troops)
            self.clock.now += 60
            self.reports.insert(0, (self.level, won, self.clock.now))
            if won and self.level == self.opened:
                self.opened += 1
            self.screen = "map"
        else:
            raise AssertionError(f"tap on {self.screen}")

    def _read_reports(self, covered):
        self.reads += 1
        self.clock.now += 20
        return [Report(lv, won, (self.clock.now - at) // 60 * 60) for lv, won, at in self.reports]


def test_two_fleets_first_run_every_fleet_wins(monkeypatch):
    store = Store()
    game = Game(monkeypatch, store)
    result = game.task.run_loop()
    assert result.terminal_reason == mt.MonsterResult.OUT_OF_MOBILITY and result.total_dispatches == 4
    assert all(won for _, _, won in game.fights)
    assert game.ledger.pending() == [] and game.reads == 2, "after the first round and at the end"
    assert game.ledger.entry(2)["state"] == "won"
    assert [level for level, _, _ in game.fights] == [15, 15, 16, 17], \
        "101,447 without a titan, 125,352 measured with the second one; the last fleet tries 17 at 0.94"


def test_one_long_run_finds_the_best_level(monkeypatch):
    """Results are read again as soon as they could raise the level; one loss a day at most."""
    game = Game(monkeypatch, Store(), trips=12)
    game.task.run_loop()
    levels = [level for level, _, _ in game.fights]
    lost = [f for f in game.fights if not f[2]]
    assert levels[-1] >= 17 and len(lost) <= 1, game.fights
    assert game.reads <= 6


def test_fleets_stay_equal_when_another_one_comes_home_during_the_preparation(monkeypatch):
    game = Game(monkeypatch, Store(), home=135000, slots=3, trips=14)
    opened = game._open_card

    def open_card(*a):
        if len(game.fights) % 2 and len(game.out) == 2:
            game.home += game.out.pop(0)[0]
        return opened(*a)

    game.task._open_card = game.task._open_monster_card = open_card
    game.task.run_loop()
    assert len(game.sizes) == 14 and min(game.sizes) >= 0.93 * max(game.sizes), game.sizes


def test_the_result_of_a_try_is_read_as_soon_as_it_is_over():
    ledger = MonsterLedger(Store(), "acc", Clock())
    ledger.put(3, {"level": 14, "weak": 71855, "state": "won", "won_level": 14})
    levels = AutoLevel(ledger, 8)
    levels.fleets, levels.round_read = 3, True
    seen = []
    for level, tried in ((15, True), (14, False), (14, False)):
        ledger.add_sent(3, level, 90000, tried)
        seen.append(levels.should_read())
    assert seen == [False, False, True], "two fleets can still be out, the try is the third oldest"


def test_a_monster_not_seen_is_searched_again_before_going_lower(monkeypatch):
    """Pear: the arrow over the monster was gone before the next picture."""
    game = Game(monkeypatch, Store(), trips=2)
    found, seen = game.task._scan_level, []

    def scan(*a, **k):
        seen.append(game.level)
        return (S.MONSTER_SEARCH_BASE, 0.0) if len(seen) == 2 else found()

    game.task._scan_level = scan
    game.task.run_loop()
    assert len(game.fights) == 2 and seen[1] == seen[2] and seen[2] == game.fights[0][0]


def test_the_level_climbs_with_the_army_and_settles(monkeypatch):
    """Runs on several days with a growing army: losses only in single tries by the last fleet."""
    store, clock, history = Store(), Clock(), []
    for day in range(12):
        game = Game(monkeypatch, store, home=155000, per_troop=1.8 + 0.12 * day, clock=clock, opened=20)
        game.task.run_loop()
        history.append((game.ledger.entry(2)["level"], [f for f in game.fights if not f[2]]))
        clock.now += 86400
    levels = [level for level, _ in history]
    assert levels == sorted(levels) and levels[-1] > levels[0]
    assert all(len(lost) <= 1 for _, lost in history)


def test_an_army_that_became_weaker_goes_down_after_one_round(monkeypatch):
    store, clock = Store(), Clock()
    ledger = MonsterLedger(store, "acc", clock)
    ledger.put(2, {"level": 18, "weak": 150000, "state": "won", "won_level": 18, "won_power": 135000})
    game = Game(monkeypatch, store, per_troop=1.6, clock=clock, trips=6, win_ratio=0.9)
    game.task.run_loop()
    first_round, later = game.fights[:2], game.fights[2:]
    assert not all(won for _, _, won in first_round)
    assert later and all(level < 18 for level, _, _ in later)
    assert game.ledger.entry(2)["level"] < 18


def test_new_account_climbs_as_levels_open(monkeypatch):
    game = Game(monkeypatch, Store(), home=20000, per_troop=1.0, opened=2, slots=1, trips=4)
    game.task.run_loop()
    assert [f[0] for f in game.fights] == [2, 3, 4, 5]


class SmallCity:
    """A game that sends fewer fleets than configured: the popup shows after "Công"."""

    def __init__(self, monkeypatch, store, clock, configured, marches, **army):
        self.game = game = Game(monkeypatch, store, slots=configured, clock=clock, **army)
        self.popups, task = 0, game.task

        def queue_full(screenshot):
            if game.screen == "form" and len(game.out) >= marches:
                self.popups += 1
                return True
            return False

        def come_home(*a, **k):
            game.home += game.out.pop(0)[0]
            return True, len(game.out)

        task._detect_queue_full = queue_full
        task._handle_queue_full = lambda: (game._to_map(), mt.MonsterResult.QUEUE_FULL)[1]
        task._not_cancelled = lambda *a: True
        task.run_while_waiting = None
        task.fleet_tracker = SimpleNamespace(count_active_fleets=lambda s: len(game.out), ocr_reader=None,
                                             wait_for_fleet_return=come_home)
        task.run_loop()


def test_city_with_one_march_uses_all_its_troops(monkeypatch):
    """Phone 4, 2026-12-31: two fleets configured, but this city can send only one."""
    store, clock = Store(), Clock()

    def run():
        return SmallCity(monkeypatch, store, clock, 2, 1, home=20000, per_troop=1.0, opened=2, trips=4)

    city = run()
    assert city.popups == 1 and city.game.ledger.march_limit() == 1
    assert [power for _, power, _ in city.game.fights][1:] == [67000] * 3, "everybody goes, with the first titan"
    assert all(won for _, _, won in city.game.fights)
    assert run().popups == 0, "remembered for today"
    clock.now += 86400
    assert run().popups == 1, "looked at again the next day: the city may have grown"


def test_city_with_three_marches_keeps_three_fleets_in_the_plan(monkeypatch):
    """Pear: with one slot free after the popup the plan became "one fleet"."""
    city = SmallCity(monkeypatch, Store(), Clock(), 4, 3, home=135000, trips=7)
    data = city.game.ledger._data()
    assert city.popups == 1 and set(data["fleets"]) == {"4", "3"} and data["last"] == 3
    assert all(won for _, _, won in city.game.fights)


def test_a_won_level_opens_the_next_one_even_when_the_limit_is_unreadable(monkeypatch):
    game = Game(monkeypatch, Store(), home=20000, per_troop=1.0, opened=2, slots=1, trips=4)
    monkeypatch.setattr(screens, "read_limit", lambda i: 2 if game.opened == 2 else None)
    game.task.run_loop()
    assert [f[0] for f in game.fights] == [2, 3, 3, 3], "results are read once per run, so the run goes on at 3"
    game.trips = 1
    game.task.run_loop()
    assert game.fights[-1][0] == 4


def test_one_digit_is_never_read_from_a_two_digit_limit(ocr, monkeypatch):
    """17 read as "t" (1) on phone 4: the width of the line gives it away."""
    monkeypatch.setattr(screens, "parse_limit", lambda text: 1)
    assert screens.read_limit(picture("panel_17")) is None
    assert screens.read_limit(picture("panel_1")) == 1


def test_unreadable_limit_uses_the_level_of_the_settings(monkeypatch):
    game = Game(monkeypatch, Store(), trips=1)
    monkeypatch.setattr(screens, "read_limit", lambda i: None)
    game.task.run_loop()
    assert [f[0] for f in game.fights] == [8]


def test_unreadable_power_never_picks_a_high_level(monkeypatch):
    game = Game(monkeypatch, Store(), trips=2)
    form = game._form
    monkeypatch.setattr(screens, "read_formation", lambda i: screens.Formation(form().troops, 55512, None, game.percent))
    game.task.run_loop()
    assert [f[0] for f in game.fights] == [8, 8]
    assert game.ledger.entry(2) is None and game.ledger.describe() == ""


def test_monster_another_player_attacks_is_left_alone(monkeypatch):
    game = Game(monkeypatch, Store(), trips=2, busy=1)
    assert game.task.run_loop().total_dispatches == 2


def test_result_not_read_is_read_by_the_next_run(monkeypatch):
    store, clock = Store(), Clock()
    game = Game(monkeypatch, store, clock=clock, trips=2)
    game._read_reports = lambda covered: None
    monkeypatch.setattr(mt, "MonsterReports", lambda *a: SimpleNamespace(read=lambda covered: None))
    game.task.run_loop()
    assert len(game.ledger.pending()) == 2
    clock.now += 7200
    later = Game(monkeypatch, store, clock=clock, trips=0)
    later.reports = game.reports
    later.task.run_loop()
    assert later.ledger.pending() == [] and later.ledger.entry(2)["state"] == "won"


def test_fixed_level_above_the_open_one_attacks_the_open_one(monkeypatch):
    game = Game(monkeypatch, Store(), opened=17, trips=3, win_ratio=0.5)
    task = game.task
    task.auto = None
    task.config.configured_level, task.config.use_preset = 20, False
    monkeypatch.setattr(mt, "apply_formation_ratio", game._apply)
    result = task.run_loop()
    assert result.total_dispatches == 3
    assert game.fights[0][0] == 17 and all(level <= 20 for level, _, _ in game.fights)
    assert [f[0] for f in game.fights] == [17, 18, 19], "a win opens the next level"


def test_fixed_level_does_not_read_the_limit_without_need(monkeypatch):
    game = Game(monkeypatch, Store(), opened=20, trips=1)
    game.task.auto = None
    monkeypatch.setattr(screens, "read_limit", lambda i: pytest.fail("extra reading in the old mode"))
    assert game.task.run_loop().total_dispatches == 1
    assert game.fights[0][0] == 8


def test_adapter_passes_the_ledger(monkeypatch):
    from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
    seen = {}

    def run_loop(self, max_dispatches=None):
        seen.update(auto=self.auto, fleets=self.config.fleet_count, limit=self.config.max_dispatches)
        return mt.MonsterLoopResult(0, mt.MonsterResult.OUT_OF_MOBILITY)

    monkeypatch.setattr(mt.MonsterTask, "run_loop", run_loop)
    ledger = MonsterLedger(None, "acc")
    ledger.put(2, {"level": 17, "weak": 123803, "state": "won", "won_level": 17})
    adapter = UnifiedTaskAdapter("monster_task", SimpleNamespace(serial="x"))
    result = adapter._run_monster_task({"auto_level": True, "_monster_ledger": ledger, "fleet_count": 2, "max_dispatches": 5})
    assert seen["auto"].ledger is ledger and seen["fleets"] == 2 and seen["limit"] == 0
    assert "Đang đánh Lv.17 với 2 xe" in result.summary


def test_a_covered_digit_on_the_card_is_not_used(monkeypatch):
    """The axe of the level 14 monster hid the 6 of 65,500 on Pear."""
    game = Game(monkeypatch, Store(), trips=1)
    monkeypatch.setattr(screens, "read_card", lambda i, b: screens.Card(14, 5500))
    game.task.search_level = 14
    game.task._read_card_power(None, *CARD_BUTTON)
    assert game.task._card_power is None and game.ledger.powers.power(14) == 65500
