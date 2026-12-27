"""Black market: replayed on real frames recorded on phone 5 (2026-12-26) and city views of an S10+."""
import os
from datetime import datetime, timezone

import cv2
import numpy as np
import pytest

pytest.importorskip("winrt.windows.media.ocr")

import black_market as bm
from screen_text import read_text

ROOT = os.path.join(os.path.dirname(__file__), "fixtures")
FIX = os.path.join(ROOT, "black_market")
CELLS = {(c, r): (137 + 197 * c, 336 + 112 * r) for c in (0, 1) for r in range(4)}
GRAY = (115, 115, 115)


def frame(name, folder=FIX):
    for ext in ("", ".png", ".jpg"):
        img = cv2.imread(os.path.join(folder, name + ext))
        if img is not None:
            return img
    raise AssertionError(name)


def no_bar(img):
    return img[39:] if img.shape[0] == 844 else img


def page_of(img):
    return bm.classify(img, read_text(img)).value


def grey_button(img, spot):
    x, y = spot
    part = img[y - 14:y + 14, x - 38:x + 38]
    part[:] = cv2.cvtColor(cv2.cvtColor(part, cv2.COLOR_BGR2GRAY), cv2.COLOR_GRAY2BGR)


def confirm_for(cell_img, spot, gold=False):
    """The recorded confirm popup with the price (and the gold icon) of another cell."""
    img = frame("confirm")
    x, y = spot
    img[423:446, 190:250] = img[430, 260]
    price = cell_img[y - 47:y - 28, x - 6:x + 50]
    if gold:
        img[421:447, 140:172] = img[430, 260]
        icon = cv2.resize(cell_img[y - 45:y - 30, x - 37:x - 13], None, fx=1.2, fy=1.2)
        img[425:425 + icon.shape[0], 142:142 + icon.shape[1]] = icon
        price = cell_img[y - 47:y - 28, x + 17:x + 50]
    img[425:444, 196:196 + price.shape[1]] = np.maximum(img[425:444, 196:196 + price.shape[1]], price)
    return img


def swap_with_button(name, row):
    """`name` with the recorded "Co the quy doi" button on `row` (0..2)."""
    img, source = frame(name), frame("swap")
    y = 602 - 108 * (2 - row) - (1 if row < 2 else 0)
    img[y - 18:y + 18, 274:376] = source[584:620, 274:376]
    return img


# -- pages ---------------------------------------------------------------
@pytest.mark.parametrize("name,page", [
    ("city", "CITY"), ("port_menu", "PORT_MENU"), ("quest", "QUEST"), ("quest_card", "QUEST"), ("buy", "BUY"),
    ("buy_gold", "BUY"), ("toast_poor", "BUY"), ("sell", "SELL"), ("swap", "SWAP"), ("swap_heal", "SWAP"),
    ("banner", "SWAP"), ("buy_oil_speedup", "BUY"), ("swapped", "SWAPPED"), ("confirm", "CONFIRM"), ("city_s10_main", "CITY"),
    ("city_s10_core", "CITY"), ("city_s10_zone04", "CITY")])
def test_pages(name, page):
    assert page_of(no_bar(frame(name))) == page


@pytest.mark.parametrize("name,page", [("buy", "BUY"), ("sell", "SELL"), ("swap", "SWAP"), ("swapped", "SWAPPED"),
                                       ("confirm", "CONFIRM")])
def test_pages_on_a_shorter_screen(name, page):
    assert page_of(frame(name)[:805]) == page          # S10+ height; assumes the page hangs from the top


def test_quest_card_is_found_when_the_whole_row_is_misread():
    """Phone 4, 2026-12-27: the card was on the screen, OCR of the full width skipped its title at every scale."""
    from daily_job import find_card
    img = frame("quest_card_missed")
    hit = find_card(img, bm.CARD_TITLE)
    assert hit and abs(hit.center[0] - 213) < 12 and abs(hit.center[1] - 264) < 8
    assert find_card(img, "tham do phe tich") is None


def test_the_buy_tab_with_an_oil_speedup_is_shopped_normally():
    """'Tang toc xuong luyen dau' looked like the goods 'Dau mo' of the sell tab: nothing was bought."""
    img = frame("buy_oil_speedup")
    cells = [bm.read_cell(img, p) for p in bm.shop_buttons(img)]
    assert len(cells) == 8
    assert [(c.item.kind, c.price) for c in bm.buy_plan(cells, bm.ITEMS)] == [
        ("commander_xp", 150), ("speedup", 225), ("speedup_build", 225)]


def test_world_map_and_unknown():
    assert page_of(frame("map", os.path.join(ROOT, "elite_monster"))) == "MAP"
    assert page_of(frame("alliance", os.path.join(ROOT, "elite_monster"))) == "UNKNOWN"


def test_unknown_popup_over_the_shop_is_not_a_tab():
    assert page_of((frame("buy") * .33).astype(np.uint8)) == "SHOP_POPUP"


def test_banner_is_seen():
    assert bm.banner(read_text(frame("banner"))) and not bm.banner(read_text(frame("swap")))


@pytest.mark.parametrize("name,clock", [
    ("buy", (7, 55, 30)), ("sell", (7, 55, 29)), ("swap", (7, 55, 15)), ("buy_gold", (7, 28, 5)),
    ("swap_heal", (7, 25, 6))])
def test_timer(name, clock):
    h, m, s = clock
    assert abs(bm.read_timer(frame(name)) - (h * 3600 + m * 60 + s)) <= 10


def test_timer_unreadable():
    img = frame("buy")
    img[36:62, 230:] = 40
    assert bm.read_timer(img) is None


# -- cells ---------------------------------------------------------------
def test_buy_cells():
    img = frame("buy")
    got = [(c.item.kind, c.item.minutes, c.price, c.currency) for c in map(lambda b: bm.read_cell(img, b),
                                                                         bm.shop_buttons(img))]
    assert got == [("other", None, None, "gold"), ("speedup", 120, 750, "voucher"),
                   ("other", None, 50, "voucher"), ("other", None, 450, "voucher"),
                   ("speedup", 5, 50, "voucher"), ("speedup_build", 5, 225, "voucher"),
                   ("speedup_heal", 5, 225, "voucher"), ("other", None, 50, "voucher")]


def test_buy_cells_with_gold_and_look_alikes():
    img = frame("buy_gold")
    got = [(c.item.kind, c.item.minutes, c.price, c.currency) for c in map(lambda b: bm.read_cell(img, b),
                                                                         bm.shop_buttons(img))]
    assert got == [("other", None, None, "gold"), ("other", None, None, "gold"),
                   ("other", None, 450, "voucher"), ("speedup_heal", 120, 750, "voucher"),
                   ("commander_xp", None, 150, "voucher"), ("other", None, 125, "voucher"),
                   ("other", None, 50, "voucher"), ("other", None, None, "gold")]


def test_bought_cell_is_not_offered_again():
    assert len(bm.shop_buttons(frame("toast_poor"))) == 7


def test_sell_buttons():
    img = frame("sell")
    spots = bm.shop_buttons(img)
    assert len(spots) == 4 and all(bm.cell_currency(img, s) == "voucher" for s in spots)


def test_swap_rows():
    img = frame("swap")
    assert len(bm.swap_buttons(img)) == 1
    row = bm.read_swap_row(img, bm.swap_buttons(img)[0])
    assert (row.required.kind, row.provided.kind) == ("other", "other")
    assert not bm.swap_allowed(row.required, row.provided, bm.ITEMS)
    assert bm.swap_buttons(frame("swap_heal")) == []
    img = swap_with_button("swap_heal", 0)
    row = bm.read_swap_row(img, bm.swap_buttons(img)[0])
    assert (row.required.kind, row.required.minutes, row.required.count) == ("speedup_heal", 60, 1)
    assert (row.provided.kind, row.provided.minutes, row.provided.count) == ("speedup_build", 60, 1)


@pytest.mark.parametrize("name,y,counts", [("swap", 384, (1, 1)), ("swap", 493, (2, 1)), ("swap", 601, (5, 1)),
                                           ("swap_heal", 601, (1, 5)), ("swap_heal", 493, (1, 1))])
def test_swap_counts(name, y, counts):
    img = frame(name)
    assert (bm.read_count(img, (90, y)), bm.read_count(img, (212, y))) == counts


I = bm.Item
GENERAL, BUILD, HEAL = "speedup", "speedup_build", "speedup_heal"


@pytest.mark.parametrize("required,provided,ticked,ok", [
    (I(HEAL, 60, 1), I(BUILD, 60, 1), bm.ITEMS, True),
    (I(BUILD, 60, 1), I(HEAL, 60, 1), bm.ITEMS, False),
    (I(BUILD, 60, 1), I(BUILD, 120, 1), bm.ITEMS, False),
    (I(HEAL, 60, 1), I(BUILD, 5, 1), bm.ITEMS, False),
    (I(HEAL, 60, 1), I(BUILD, 5, 12), bm.ITEMS, True),
    (I(HEAL, 5, 5), I(GENERAL, 5, 4), bm.ITEMS, False),
    (I(BUILD, 60, 1), I(GENERAL, 60, 1), bm.ITEMS, True),
    (I("other"), I(GENERAL, 5, 1), bm.ITEMS, True),
    (I("other"), I(GENERAL, 5, None), bm.ITEMS, True),
    (I("other"), I("other"), bm.ITEMS, False),
    (I("other"), I("commander_xp"), bm.ITEMS, False),
    (I("other"), I(None), bm.ITEMS, False),
    (I(None), I(GENERAL, 60, 1), bm.ITEMS, False),
    (I(HEAL, 60, None), I(BUILD, 60, 1), bm.ITEMS, False),
    (I(HEAL, 60, 1), I(BUILD, 60, None), bm.ITEMS, False),
    (I("other"), I(BUILD, 60, 1), ("speedup",), False)])
def test_swap_rule(required, provided, ticked, ok):
    assert bm.swap_allowed(required, provided, ticked) is ok


@pytest.mark.parametrize("name,kind", [
    ("Kinh nghiệm nhân vật ", "commander_xp"), ("Kinh nghiệm sĩ quan ", "other"), ("Tăng tốc ", "speedup"),
    ("Tang tdc", "speedup"), ("Tang t?c x?y dvng", "speedup_build"), ("Tăng tốc chữa trị", "speedup_heal"),
    ("Tăng tốc xưởng thép", "other"), ("Tăng tốc đội ngũ chiêu mộ binh sĩ", "other"),
    ("Tăng tốc nghiên cứu công nghệ", "other"), ("Kinh nghiệm", None), ("Tang", None), ("Tăng tốc xưởng", None),
    ("Món chưa từng thấy", None)])
def test_names(name, kind):
    assert bm.name_kind(name) == kind


def test_buy_order():
    def cell(kind, price, currency="voucher"):
        return bm.Cell(I(kind, 5), price, currency, (price or 0, 0))
    cells = [cell(HEAL, 750), cell(GENERAL, 50), cell(BUILD, 225), cell(GENERAL, 750), cell("commander_xp", 150),
             cell(GENERAL, 900, "gold"), cell(GENERAL, 800, None), cell(BUILD, None), cell("other", 50), cell(None, 50)]
    assert [(c.item.kind, c.price) for c in bm.buy_plan(cells, bm.ITEMS)] == [
        ("commander_xp", 150), (GENERAL, 750), (GENERAL, 50), (BUILD, 225), (HEAL, 750)]
    assert [(c.item.kind, c.price) for c in bm.buy_plan(cells, (BUILD,))] == [(BUILD, 225)]


# -- port ----------------------------------------------------------------
@pytest.mark.parametrize("name,spot", [("city", (202, 385)), ("city_s10_main", (244, 243)), ("city_s10_core", (69, 285))])
def test_port_is_found(name, spot):
    x, y = bm.find_port(no_bar(frame(name)))
    assert abs(x - spot[0]) < 12 and abs(y - spot[1]) < 12


@pytest.mark.parametrize("name,folder", [
    ("city_s10_zone03", FIX), ("city_s10_zone04", FIX), ("zone01", os.path.join(ROOT, "building_zones")),
    ("zone05", os.path.join(ROOT, "building_zones")), ("zone06", os.path.join(ROOT, "building_zones")),
    ("zone07", os.path.join(ROOT, "building_zones")), ("zone09", os.path.join(ROOT, "building_zones")),
    ("city_fog_edge", ROOT), ("map", os.path.join(ROOT, "elite_monster")), ("buy", FIX)])
def test_port_is_not_seen_elsewhere(name, folder):
    assert bm.find_port(no_bar(frame(name, folder))) is None


def test_ring_menu_button_is_the_market_not_the_login_reward():
    img = frame("port_menu")
    assert bm.port_label(read_text(img))
    x, y = bm.find_market_button(img)
    assert abs(x - 244) < 10 and abs(y - 430) < 10
    img[405:455, 220:270] = 60                       # only the neighbour left
    assert bm.find_market_button(img) is None


# -- fake game -----------------------------------------------------------
class FakeGame:
    """Moves on only when the right thing is tapped; anything that could cost gold fails the test."""

    def __init__(self, page="city", vouchers=0, buy="buy", swap="swap", swap_row=None, sellable=2, card_button=True,
                 top=0):
        self.page, self.vouchers, self.top = page, vouchers, top
        self.buy, self.swap = frame(buy), swap_with_button(swap, swap_row) if swap_row is not None else frame(swap)
        self.swap_row, self.sellable, self.card_button = swap_row, sellable, card_button
        self.tab, self.popup, self.toast = "buy", None, False
        self.sold, self.bought, self.swapped, self.log = [], [], 0, []
        self.errors = []
        self.exit_dialog, self.force_gold_popup, self.banner_left = False, False, 0

    def capture_game_area(self):
        img = self._screen()
        return cv2.copyMakeBorder(img, self.top, 0, 0, 0, cv2.BORDER_CONSTANT) if self.top else img

    def _screen(self):
        if self.page == "map":
            return frame("map", os.path.join(ROOT, "elite_monster"))
        if self.page == "quest_card" and not self.card_button:
            img = frame("quest_card")
            img[490:535, 125:275] = img[480, 200]
            return img
        if self.page != "shop":
            return frame(self.page)
        if self.popup == "swapped":
            return frame("swapped")
        if self.popup:
            return confirm_for(self.buy, self.popup, self.force_gold_popup)
        if self.tab == "buy":
            img = self.buy.copy()
            for spot in self.bought:
                grey_button(img, spot)
            if self.toast:
                img[205:245] = frame("toast_poor")[205:245]
                self.toast = False
            return img
        if self.tab == "sell":
            img = frame("sell")
            for spot in self.sold:
                grey_button(img, spot)
            return img
        if self.banner_left and self.swap_row is None:
            self.banner_left -= 1
            return frame("banner")
        img = self.swap.copy()
        if self.swapped:
            img[570:635, 270:380] = frame("swap")[460:470, 270:380].mean(axis=(0, 1))
            for y in (386, 494):
                img[y - 18:y + 18, 274:376] = (20, 24, 34)
        return img

    def click(self, x, y):
        try:
            self._click(x, y - self.top)
        except AssertionError as exc:                 # run() swallows errors, so play() looks at this list
            self.errors.append(str(exc))
            raise

    def _click(self, x, y):
        self.log.append((self.page, x, y))
        near = lambda px, py: abs(x - px) < 32 and abs(y - py) < 14
        if self.page == "map" and near(44, 785):
            self.page = "city"
        elif self.page == "city" and near(113, 785):
            self.page = "quest"
        elif self.page == "city" and near(202, 385):
            self.page = "port_menu"
        elif self.page == "quest" and 140 < x < 265 and 465 < y < 610:
            self.page = "quest_card"
        elif self.page == "quest_card" and self.card_button and near(204, 513):
            self.page = "city"
        elif self.page == "port_menu" and near(244, 430):
            self.page = "shop"
        elif self.page == "shop":
            self._shop(x, y, near)
        else:
            raise AssertionError(f"wrong tap {x},{y} on {self.page}")

    def _shop(self, x, y, near):
        assert not (x > 290 and 145 < y < 190), "tapped Lam moi (gold)"
        if self.popup and self.popup != "swapped":
            assert not self.force_gold_popup, "confirmed a gold purchase"
            assert near(200, 434)
            self.vouchers -= self._price(self.popup)
            self.bought.append(self.popup)
            self.popup = None
            return
        assert self.popup is None, "tap on a popup"
        if abs(y - 224) < 14:
            self.tab = "buy" if x < 135 else "sell" if x < 265 else "swap"
            return
        if self.tab == "swap":
            assert self.swap_row is not None and near(325, 602 - 108 * (2 - self.swap_row)), "wrong swap"
            self.swapped, self.popup = self.swapped + 1, "swapped"
            return
        spot = next(s for s in CELLS.values() if near(*s))
        if self.tab == "sell":
            assert spot not in self.sold
            if len(self.sold) < self.sellable:
                self.sold.append(spot)
                self.vouchers += 50
            return
        assert bm.cell_currency(self.buy, spot) != "gold", "tapped a gold cell"
        assert spot not in self.bought
        if self.vouchers >= self._price(spot):
            self.popup = spot
        else:
            self.toast = True

    def _price(self, spot):
        return bm.read_cell(self.buy, spot).price

    def send_key(self, key):
        assert key == "{ESC}"
        if self.page == "shop" and self.popup:
            self.popup = None
        elif self.page in ("shop", "quest", "port_menu"):
            self.page = "city"
        elif self.page == "quest_card":
            self.page = "quest"
        else:
            self.exit_dialog = True

    def swipe(self, *a, **k):
        raise AssertionError("no swipe needed")


class Store(dict):
    def load_raw_setting(self, key, default=None):
        return self.get(key, default)

    def save_raw_setting(self, key, value):
        self[key] = value


def ts(*a):
    return datetime(*a, tzinfo=timezone.utc).timestamp()


NOW = ts(2026, 12, 26, 12)


def ledger(visited=False, now=None):
    now = now or [NOW]
    book = bm.MarketLedger(Store(), "acc", lambda: now[0])
    if visited:
        now[0] -= 9 * 3600
        book.mark_visit(None)
        now[0] += 9 * 3600
    return book


def play(game, book=None, tmp=None, **kw):
    job = bm.BlackMarket(game, book or ledger(), sleep_fn=lambda s: None, screenshot_dir=str(tmp) if tmp else None, **kw)
    result = job.run()
    assert not game.errors and not game.exit_dialog, game.errors or "ESC in the city"
    return result


def test_first_visit_through_the_quest_card(tmp_path):
    book, game = ledger(), FakeGame()
    result = play(game, book, tmp_path)
    assert (result.done, result.sold, result.swapped, result.bought) == (True, 2, 0, 1), result.summary
    assert game.page == "city" and [p for p, _, _ in game.log][:3] == ["city", "quest", "quest_card"]
    assert game.bought == [CELLS[0, 2]] and game.vouchers == 50        # 100 vouchers: only the 50 one fits
    assert abs(result.refresh_at - (NOW + 7 * 3600 + 55 * 60)) < 90
    assert book.refresh_at() == result.refresh_at and not book.first_today() and not book.is_due()


def test_later_visit_goes_straight_to_the_port_and_buys_by_priority(tmp_path):
    game = FakeGame(page="map", vouchers=850, buy="buy_gold", sellable=4)
    result = play(game, ledger(visited=True), tmp_path)
    assert result.done and "quest" not in [p for p, _, _ in game.log] and game.page == "city"
    assert game.bought == [CELLS[0, 2], CELLS[1, 1]] and result.bought == 2     # experience, then healing


def test_port_out_of_view_calls_go_to_port(tmp_path):
    game, calls = FakeGame(vouchers=0, sellable=0), []
    look = game._screen
    game._screen = lambda: no_bar(frame("city_s10_zone04")) if game.page == "city" and not calls else look()
    result = play(game, ledger(visited=True), tmp_path, go_to_port=lambda: calls.append(1) or True)
    assert result.done and calls == [1] and result.bought == 0


def test_swap_healing_for_building(tmp_path):
    game = FakeGame(swap="swap_heal", swap_row=0)
    assert play(game, tmp=tmp_path).swapped == 1 and game.swapped == 1 and game.page == "city"


@pytest.mark.parametrize("row,swap,items", [(0, "swap_heal", ("speedup",)), (2, "swap", bm.ITEMS)])
def test_swap_refused(row, swap, items, tmp_path):
    game = FakeGame(swap=swap, swap_row=row)
    result = play(game, tmp=tmp_path, items=items)
    assert result.done and game.swapped == 0


def test_banner_is_waited_out(tmp_path):
    game = FakeGame(page="shop")
    game.banner_left = 3
    assert play(game, tmp=tmp_path).done and game.banner_left == 0


def test_not_enough_vouchers(tmp_path):
    game = FakeGame(page="shop", sellable=0)
    result = play(game, tmp=tmp_path)
    assert result.done and result.bought == 0 and game.bought == []
    # Four "Ban" once each, then the four ticked cells once each, dearest general speed-up first.
    assert [(x // 200, (y - 280) // 112) for _, x, y in game.log if y > 300] == [
        (0, 0), (1, 0), (0, 1), (1, 1), (1, 0), (0, 2), (1, 2), (0, 3)]


def test_works_with_black_bar(tmp_path):
    import roi_adapter
    roi_adapter.set_viewport_insets(822 + 39, 39)
    try:
        game = FakeGame(top=39)
        assert play(game, tmp=tmp_path).bought == 1 and game.page == "city"
    finally:
        roi_adapter.clear_viewport_insets()


def test_card_without_button_falls_back_to_the_port(tmp_path):
    game = FakeGame(card_button=False, sellable=0)
    assert play(game, tmp=tmp_path).done and game.page == "city"


def test_no_way_in(tmp_path):
    book = ledger()
    game = FakeGame(card_button=False)
    look = game._screen
    game._screen = lambda: no_bar(frame("city_s10_zone04")) if game.page == "city" else look()
    result = play(game, book, tmp_path)
    assert not result.done and book.first_today() and list(tmp_path.glob("*no_entry.png"))


def test_unknown_screen_taps_nothing(tmp_path):
    game = FakeGame()
    game._screen = lambda: frame("city") * 0
    result = play(game, tmp=tmp_path)
    assert not result.done and game.log == []


def test_bad_captures_never_raise(tmp_path):
    for bad in (lambda: None, lambda: (_ for _ in ()).throw(RuntimeError("adb"))):
        game = FakeGame()
        game.capture_game_area = bad
        assert not play(game, tmp=tmp_path).done and game.log == []


def test_stop_request(tmp_path):
    book, game = ledger(), FakeGame()
    result = play(game, book, tmp_path, should_stop=lambda: len(game.sold) >= 1)
    assert not result.done and len(game.sold) == 1 and book.first_today()
    assert game.page == "shop" and game.log[-1][2] > 300              # nothing after the stop, no ESC either


def test_adapter_cancel_is_a_stop(tmp_path):
    game = FakeGame()

    def cancelled(*a):
        raise InterruptedError("stop")
    game.click = cancelled
    assert not play(game, tmp=tmp_path).done


# -- gold ----------------------------------------------------------------
def bot(name="buy", img=None):
    game = FakeGame(page="shop")
    game._screen = lambda: frame(name) if img is None else img
    taps = []
    game.click = lambda x, y: taps.append((x, y))
    job = bm.BlackMarket(game, None, sleep_fn=lambda s: None)
    job._look()
    return job, taps


@pytest.mark.parametrize("name,cell", [("buy", (0, 0)), ("buy_gold", (0, 0)), ("buy_gold", (1, 0)), ("buy_gold", (1, 3))])
def test_gold_cells_are_refused_even_with_a_ticked_name(name, cell, monkeypatch):
    monkeypatch.setattr(bm, "read_name", lambda img, box: I("commander_xp", name="forced"))
    img, spot = frame(name), CELLS[cell]
    got = bm.read_cell(img, spot)
    assert got.currency == "gold" and got.item.kind == "commander_xp" and bm.buy_plan([got], bm.ITEMS) == []
    job, taps = bot(name)
    job._tap(spot, "forced")                         # the guard does not rely on the plan
    assert taps == []


def test_whole_run_never_taps_gold_when_every_name_looks_ticked(tmp_path, monkeypatch):
    monkeypatch.setattr(bm, "read_name", lambda img, box: I("commander_xp", name="forced"))
    game = FakeGame(page="shop", vouchers=5000, buy="buy_gold")
    assert play(game, tmp=tmp_path).bought == 5       # the five voucher cells; FakeGame fails on a gold one


@pytest.mark.parametrize("name", ["buy", "buy_gold", "sell", "swap", "swap_heal", "banner", "toast_poor"])
def test_refresh_button_cannot_be_tapped(name):
    job, taps = bot(name)
    for x in range(290, 400, 12):
        for y in range(140, 200, 8):
            job._tap((x, y), "Lam moi")
    assert taps == []
    job._tap((75, 224), "tab")
    assert taps == [(75, 224)]


def test_voucher_popup_is_accepted():
    assert bm.confirm_button(frame("confirm")) == ((200, 434), 50)
    img = frame("buy_gold")
    assert bm.confirm_button(confirm_for(img, CELLS[1, 1]))[1] == 750


@pytest.mark.parametrize("name,cell", [("buy", (0, 0)), ("buy_gold", (1, 0)), ("buy_gold", (1, 3))])
def test_gold_popup_is_refused(name, cell):
    img = confirm_for(frame(name), CELLS[cell], gold=True)
    assert page_of(img) == "CONFIRM" and bm.confirm_button(img) == (None, None)
    job, taps = bot(img=img)
    job._tap((200, 434), "Xac nhan")
    assert taps == []


def test_gold_popup_after_a_voucher_cell_is_closed(tmp_path):
    game = FakeGame(page="shop", vouchers=5000, sellable=0)
    game.force_gold_popup = True
    result = play(game, tmp=tmp_path, items=("speedup",))
    assert result.done and result.bought == 0 and game.vouchers == 5000 and game.page == "city"


def test_popup_with_another_price_is_closed(tmp_path):
    game = FakeGame(page="shop", vouchers=5000, sellable=0)
    look = game._screen
    game._screen = lambda: frame("confirm") if game.popup else look()        # always says 50
    result = play(game, tmp=tmp_path, items=("speedup_build",))
    assert result.done and result.bought == 0 and game.bought == []


def test_guard_blocks_taps_under_an_unknown_popup():
    job, taps = bot(img=(frame("buy") * .33).astype(np.uint8))
    job._tap(CELLS[1, 0], "Mua")
    assert taps == []


# -- ledger --------------------------------------------------------------
def test_ledger_day_changes_at_7_vietnam():
    now = [ts(2026, 12, 25, 23, 0)]                  # 06:00 on the 26th in Vietnam
    book = bm.MarketLedger(Store(), "a", lambda: now[0])
    assert book.first_today() and book.is_due() and book.refresh_at() is None
    book.mark_visit(now[0] + 5 * 3600)
    assert not book.first_today() and not book.is_due()
    now[0] = ts(2026, 12, 26, 0, 0)                  # 07:00: a new day, although the goods are not refreshed yet
    assert book.first_today() and book.is_due()


def test_ledger_waits_for_the_refresh():
    now = [ts(2026, 12, 26, 1)]
    book = bm.MarketLedger(Store(), "a", lambda: now[0])
    book.mark_visit(None)
    assert book.refresh_at() == now[0] + 8 * 3600
    now[0] += 8 * 3600 - 1
    assert not book.is_due()
    now[0] += 1
    assert book.is_due() and not book.first_today()


def test_two_failures_rest_until_the_next_game_day(tmp_path):
    now = [NOW]
    book = ledger(now=now)
    for due in (True, False):
        game = FakeGame(card_button=False)
        game._screen = lambda: no_bar(frame("city_s10_zone04"))      # the port is never in view
        job = bm.BlackMarket(game, book, sleep_fn=lambda s: None, screenshot_dir=str(tmp_path))
        job.open_card = lambda title: bm.CardOutcome.NOT_FOUND
        assert not job.run().done and book.is_due() is due
    now[0] += 24 * 3600
    assert book.is_due()
    book.note_failure()
    book.mark_visit(None)                                            # a good visit forgets the failures
    now[0] += 9 * 3600
    book.note_failure()
    assert book.is_due()


def test_stop_request_is_not_a_failure(tmp_path):
    book = ledger()
    for _ in range(3):
        bm.BlackMarket(FakeGame(), book, sleep_fn=lambda s: None, should_stop=lambda: True,
                       screenshot_dir=str(tmp_path)).run()
    assert book.is_due()


def test_ledger_is_per_account_and_survives_restart(tmp_path):
    from aoz_desktop.core.storage import EncryptedLocalStorage
    path = str(tmp_path / "s.enc")
    clock = lambda: NOW
    bm.MarketLedger(EncryptedLocalStorage(path), "a", clock).mark_visit(NOW + 100)
    again = EncryptedLocalStorage(path)
    assert not bm.MarketLedger(again, "a", clock).is_due()
    assert bm.MarketLedger(again, "a", clock).refresh_at() == NOW + 100
    assert bm.MarketLedger(again, "b", clock).is_due()


def test_open_port_ring_is_known_without_its_label():
    """OCR lost "Cang mau dich" on phone 4: the open ring was taken for the plain city and the Main Hall was tapped."""
    img = cv2.imread(os.path.join(os.path.dirname(__file__), "fixtures", "black_market", "port_menu_no_label.jpg"))
    img[245:272, 150:250] = 40           # the label OCR could not read
    text = bm.read_text(img)
    assert bm.port_label(text) is None and bm.classify(img, text) == bm.Page.PORT_MENU
    x, y = bm.find_market_button(img)
    assert abs(x - 243) < 6 and abs(y - 372) < 6
