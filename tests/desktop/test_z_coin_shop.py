"""Z-coin shop: replayed on real frames recorded on a Note10+ (2026-12-28) and city views of an S10+ (2026-12-26).

The sell popup of a blue shard was not recorded: here it is the purple one with name, picture and total of a real blue card.
"""
import json
import os

import cv2
import numpy as np
import pytest

pytest.importorskip("winrt.windows.media.ocr")

import z_coin_shop as z
from screen_text import read_text

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "z_coin_shop")
GINGER, BUTTERFLY, TIFA, PARTS = (141, 336), (338, 336), (141, 448), (338, 448)
EDWARD = (338, 336)
SPEEDUP = (141, 672)
SELL, MAXIMUM, CONFIRM = (200, 519), (331, 460), (200, 434)


def frame(name):
    img = cv2.imread(os.path.join(FIX, name + ".png"))
    assert img is not None, name
    return img


def no_bar(img):
    return img[39:] if img.shape[0] == 844 else img


def blank(img, *cells):
    """Empties cards, given by their button."""
    for x, y in cells:
        img[y - 84:y + 28, x - 135:x + 61] = (27, 22, 18)
    return img


def blue_sell(*keep):
    """The recorded list of blue shards, only with the cards in `keep` (default: Edward, 10 pieces for 130 each)."""
    img = frame("sell_blue")
    return blank(img, *(b for b in z.cell_buttons(img) if b not in (keep or (EDWARD,))))


def blue_popup(name):
    """Edward's sell popup: one piece (130) or all ten (1300)."""
    img, card = frame(name), frame("sell_blue")
    img[318:373, 40:95] = cv2.resize(card[286:351, 214:279], (55, 55), interpolation=cv2.INTER_AREA)
    img[278:300, 120:280] = img[290, 300]
    img[283:297, 165:235] = card[260:274, 263:333]
    img[478:497, 190:240] = img[480, 260]
    img[481:494, 195:217] = card[294:307, 335:357]
    if name == "popup_max":
        img[481:494, 217:225] = card[294:307, 349:357]
    return img


def on_sale(read, img, *args):
    """What one of the three buying levels finds on a page."""
    return [o for o in (read(img, b, *args) for b in z.cell_buttons(img)) if o]


def near(a, b):
    return abs(a[0] - b[0]) < 25 and abs(a[1] - b[1]) < 12


class Phone:
    """Plays the recorded shop: `state` names the screen, taps move between them."""

    def __init__(self, sell=None, popup=("popup_min", "popup_max"), coins=True, state="SELL",
                 buy=None):
        self.sell, self.popup, self.coins, self.state = sell if sell is not None else frame("sell"), popup, coins, state
        self.buy, self.lit, self.claims = buy, ["chest", "coins"], []
        self.taps, self.keys, self.swipes, self.sold, self.bought = [], [], 0, False, False

    def picture(self):
        if self.state in ("POPUP_MIN", "POPUP_MAX"):
            return blue_popup("popup_max" if self.state == "POPUP_MAX" else "popup_min")
        if self.state == "SELL":
            return blank(self.sell.copy(), EDWARD) if self.sold else self.sell
        if self.state == "BUY" and self.buy is not None:
            return self.buy
        return {"CITY_CHEST": lambda: frame("city_chest"), "CITY_COIN": lambda: frame("city_coin"),
                "REWARD": lambda: frame("reward_" + (self.lit or ["done"])[0]), "CONGRATS": lambda: frame("congrats"),
                "BUY": lambda: frame("bought" if self.bought else "buy"), "CONFIRM": lambda: frame("confirm"),
                "SOLD": lambda: frame("toast_sold"), "POOR": lambda: frame("toast_poor"), "CITY": lambda: frame("city"),
                "RING": lambda: frame("ring"), "S10": lambda: frame("city_s10"),
                "S10_RING": lambda: frame("ring_s10"), "FAR": lambda: frame("city_far")}[self.state]()

    def capture_game_area(self):
        img = self.picture().copy()
        if self.state == "SOLD":
            self.state = "SELL"
        elif self.state == "POOR":
            self.state = "BUY"
        return img

    def click(self, x, y):
        self.taps.append((x, y))
        s, p = self.state, (x, y)
        if s in ("SELL", "BUY") and near(p, (116, 223)):
            self.state = "BUY"
        elif s in ("SELL", "BUY") and near(p, (284, 223)):
            self.state = "SELL"
        elif s == "SELL" and y > 250:
            self.state = "POPUP_MIN"
        elif s == "POPUP_MIN" and near(p, MAXIMUM):
            self.state = "POPUP_MAX"
        elif s in ("POPUP_MIN", "POPUP_MAX") and near(p, SELL):
            self.sold, self.state = s, "SOLD"
        elif s == "BUY" and y > 250:
            self.state = "CONFIRM" if self.coins else "POOR"
        elif s == "CONFIRM" and near(p, CONFIRM):
            self.bought, self.state = True, "BUY"
        elif s == "CITY_CHEST":
            self.state = "REWARD" if near(p, (212, 274)) else "RING"
        elif s == "CITY_COIN":
            self.state = "BUY" if near(p, (213, 274)) else "RING"
        elif s == "REWARD":
            self.claims.append(self.lit.pop(0))
            self.state = "CONGRATS"
        elif s in ("CITY", "S10"):
            self.state = "RING" if s == "CITY" else "S10_RING"
        elif s in ("RING", "S10_RING"):
            self.state = "BUY"

    def swipe(self, *args):
        self.swipes += 1

    def send_key(self, key):
        self.keys.append(key)
        self.state = {"POPUP_MIN": "SELL", "POPUP_MAX": "SELL", "CONFIRM": "BUY", "CONGRATS": "REWARD",
                      "REWARD": "CITY_COIN"}.get(self.state, "CITY")


class Store:
    def __init__(self):
        self.data = {}

    def load_raw_setting(self, key):
        return self.data.get(key)

    def save_raw_setting(self, key, value):
        self.data[key] = value


def shop(phone, config=None, ledger=None, **kwargs):
    job = z.ZCoinShop(phone, config, ledger, sleep_fn=lambda s: None, **kwargs)
    job._save = lambda img, name: None
    return job


# -- reading ---------------------------------------------------------------
@pytest.mark.parametrize("name,page", [
    ("sell", "SELL"), ("sell_400", "SELL"), ("buy", "BUY"), ("bought", "BUY"), ("empty", "BUY"), ("popup_max", "SELL_POPUP"),
    ("popup_min", "SELL_POPUP"), ("confirm", "CONFIRM"), ("toast_sold", "SHOP"), ("toast_poor", "SHOP"),
    ("toast_bought", "SHOP"), ("city", "CITY"), ("ring", "RING"), ("city_s10", "CITY"), ("ring_s10", "RING"),
    ("city_far", "CITY"), ("sell_blue", "SELL"), ("sell_banner", "SELL"), ("buy_orange", "BUY"), ("city_chest", "CITY"),
    ("city_coin", "CITY"), ("reward_chest", "REWARD"), ("reward_done", "REWARD"), ("congrats", "CONGRATS")])
def test_pages(name, page):
    img = no_bar(frame(name))
    assert z.classify(img, read_text(img)).value == page


def test_cells_on_the_sell_tab():
    img = frame("sell")
    assert z.cell_buttons(img) == [GINGER, BUTTERFLY, TIFA, PARTS]
    cells = [z.read_shard_cell(img, b) for b in z.cell_buttons(img)]
    assert [(c.name, c.color, c.price) if c else None for c in cells[:2]] == [
        ("ginger", "purple", 400), ("butterfly", "purple", 400)]
    assert z.rarity(z.cell_tile(img, TIFA)) == "orange" and z.read_officer(img, TIFA) == "ZT. Tifa"
    assert cells[3] is None                              # "Gia cong manh" has the badge too, but is no officer


def test_what_may_be_sold():
    real = [z.read_shard_cell(frame("sell"), b) for b in (GINGER, BUTTERFLY, TIFA, PARTS)]
    assert [z.may_sell(c, False) for c in real] == [False] * 4
    assert [z.may_sell(c, True) for c in real] == [True, True, False, False]
    assert not z.may_sell(z.Shard("x", "blue", 1200, GINGER), True)      # colour and price disagree


def test_tile_colours():
    img = frame("buy")
    got = [z.rarity(z.cell_tile(img, b)) for b in z.cell_buttons(img)]
    assert got == ["orange", "purple", "purple", "purple", "purple", "blue", None, None]
    badges = [z.has_shard_badge(z._tile(img, x - 125, y - 51, 68)) for x, y in z.cell_buttons(img)]
    assert badges == [True] * 5 + [False] * 3


def test_header():
    assert z.read_coins(frame("buy")) == 400 and z.read_coins(frame("bought")) == 330
    assert z.read_timer(frame("sell_400")) == 6 * 3600 + 32 * 60 + 21


def test_sell_popup():
    full, one = (z.read_sell_popup(frame(n), read_text(frame(n))) for n in ("popup_max", "popup_min"))
    assert (full.at_max, full.total, full.officer, full.name, full.color) == (True, 18000, True, "butterfly", "purple")
    assert (one.at_max, one.total) == (False, 400)
    assert near(full.button, SELL) and near(full.maximum, MAXIMUM)


@pytest.mark.parametrize("name", ["sell_blue", "sell_banner"])
def test_blue_shards_also_under_a_broadcast(name):
    img = frame(name)
    cells = [z.read_shard_cell(img, b) for b in z.cell_buttons(img)]
    assert [c.name for c in cells] == ["greene", "edward", "redgrace", "nucanhvictoria", "misssusan", "steven", "rooker",
                                       "ninjaoko", "rattlesnake", "ginger"]
    assert [(c.color, c.price) for c in cells] == [("blue", 130)] * 9 + [("purple", 400)]
    assert [z.may_sell(c, False) for c in cells] == [True] * 9 + [False]
    assert z.read_coins(img) == 2655 and z._row_at_bottom(img)


def test_buy_offers():
    offers = on_sale(z.speedup_offer, frame("buy"))
    assert [(o.price, o.minutes, o.button) for o in offers] == [(70, 5, SPEEDUP)]
    assert on_sale(z.speedup_offer, frame("bought")) == []                       # greyed after buying
    assert on_sale(z.speedup_offer, frame("buy_orange")) == []                   # only recruiting and healing ones there
    assert [o.price for o in on_sale(z.orange_offer, frame("buy"), ["Lorraine.V"])] == [3000]
    assert on_sale(z.orange_offer, frame("buy"), ["Panda Jack", "Hacker K"]) == []    # Hacker K is purple
    assert [o.title for o in on_sale(z.orange_offer, frame("buy_orange"), ["Cảnh sát trưởng Bray"])] \
        == ["mảnh Cảnh sát trưởng Bray"]


def test_bubble_and_rewards():
    kinds = {n: z.find_bubble(img, z.find_center(img)) for n, img in
             ((n, no_bar(frame(n))) for n in ("city_chest", "city_coin", "city", "city_s10", "ring"))}
    assert [kinds[n][0] for n in ("city_chest", "city_coin", "city", "city_s10", "ring")] == [
        "chest", "coin", None, "chest", None]
    assert near(kinds["city_chest"][1], (212, 274)) and near(kinds["city_coin"][1], (213, 274))
    assert [len(z.lit_rewards(frame("reward_" + n))) for n in ("chest", "coins", "done")] == [1, 6, 0]


@pytest.mark.parametrize("name,kind", [("Tăng tốc nghiên cứu công nghệ", "other"), ("Tăng tốc chữa trị", "speedup_heal"),
                                       ("Tăng tốc đội ngũ chiêu mộ binh sĩ", "other"),
                                       ("Tăng tốc xây dựng", "speedup_build"), ("Tăng tốc", "speedup")])
def test_only_general_and_building_speedups(name, kind):
    from black_market import name_kind
    assert name_kind(name) == kind
    assert (kind in z.SPEEDUPS) == (name in ("Tăng tốc", "Tăng tốc xây dựng"))


def test_officer_names():
    for read, name in (("zitifa", "ZT. Tifa"), ("zrtlfa", "ZT. Tifa"), ("tifa", "Tifa"), ("lorrainev", "Lorraine.V"),
                       ("bull", "Bull"), ("imedici", "I. Medici"), ("lmedici", "I. Medici"), ("fmedici", "F. Medici"),
                       ("medici", None), ("jmedici", None), ("somebody", None)):
        assert z.closest_officer(read) == name, read


@pytest.mark.parametrize("reads,name", [
    (["fmedici"] * 5, "F. Medici"), (["imedici", "lmedici"], "I. Medici"), (["zitifa", "zrtlfa"], "ZT. Tifa"),
    (["tifa"] * 5, "Tifa"), (["imedici", "imedici", "fmedici"], None), (["imedici", "medici"], None)])
@pytest.mark.parametrize("ticked", ["F. Medici", "I. Medici", "ZT. Tifa", "Tifa"])
def test_only_exactly_the_ticked_officer(monkeypatch, reads, name, ticked):
    monkeypatch.setattr(z, "_shard_reads", lambda img, box: iter(reads))
    titles = [o.title for o in on_sale(z.orange_offer, blank(frame("buy"), *z.cell_buttons(frame("buy"))[1:]), [ticked])]
    assert titles == ([f"mảnh {ticked}"] if ticked == name else [])


def test_a_name_that_lost_its_beginning_is_not_read():
    img = frame("sell")
    assert z.read_officer(img, TIFA) == "ZT. Tifa"
    img[366:393, 60:82] = img[370, 40]                                   # "ZT." wiped out: "Tifa" is off centre
    assert z.read_officer(img, TIFA) is None


def test_building_and_ring():
    assert near(z.find_center(frame("city")), (195, 355))
    assert near(z.find_center(no_bar(frame("city_s10"))), (326, 293))
    assert z.find_center(no_bar(frame("city_far"))) is None
    for name in ("ring", "ring_s10"):
        assert z.find_shop_button(no_bar(frame(name))) is not None
    assert z.find_shop_button(frame("city")) is None


def test_confirm_needs_the_coin():
    assert z.confirm_button(frame("confirm")) == (CONFIRM, 70)
    img = frame("confirm")
    gold = cv2.resize(cv2.imread(os.path.join(os.path.dirname(z.__file__), "patterns", "BlackMarket", "icon_gold.png")), None,
                      fx=1.15, fy=1.15)
    img[421:447, 140:174] = img[445, 260]
    img[423:423 + gold.shape[0], 143:143 + gold.shape[1]] = gold
    assert z.confirm_button(img) == (None, None)


# -- playing ---------------------------------------------------------------
def test_sells_the_whole_blue_stack_then_buys_the_speedup():
    phone, store = Phone(blue_sell()), Store()
    ledger = z.ZCoinLedger(store, "a", clock=lambda: 1_700_020_000.0)
    result = shop(phone, {}, ledger).run()
    assert (result.status, result.sold, result.bought) == ("DONE", 1, 1)
    assert phone.sold == "POPUP_MAX"                                      # never one by one
    assert any(near(t, MAXIMUM) for t in phone.taps)
    assert not ledger.first_today()


def test_purple_and_orange_stay_without_the_box():
    phone = Phone()
    result = shop(phone, {"z_sell_purple": "false"}).run()
    assert result.sold == 0 and not phone.sold and result.bought == 1
    assert not any(near(t, b) for t in phone.taps for b in (BUTTERFLY, TIFA, PARTS))


def test_shards_of_an_appointed_officer():
    """The game warns "Sĩ quan này vẫn đang được bổ nhiệm" (phone 4, 28/12): blue shards are sold all the same
    (user, 28/12), purple ones are kept."""
    warning = frame("popup_appointed")
    assert z.classify(warning, read_text(warning)) == z.Page.SELL_POPUP
    assert z.read_sell_popup(warning, read_text(warning)).appointed
    assert not z.read_sell_popup(frame("popup_max"), read_text(frame("popup_max"))).appointed
    for color, sold, kept in (("blue", 1, []), ("purple", 0, ["nucanhvictoria"])):
        phone = Phone(blue_sell())
        phone_picture = phone.picture
        phone.picture = lambda: warning if phone.state.startswith("POPUP") else phone_picture()
        job = shop(phone, {})
        job._look()
        job._sell_one(z.Shard("nucanhvictoria", color, 130, EDWARD))
        assert (job.sold, job.kept, bool(phone.sold)) == (sold, kept, bool(sold))


def test_popup_of_another_shard_is_closed():
    """The card is blue, the popup shows a purple shard: nothing is sold."""
    phone = Phone(blue_sell())
    phone_picture = phone.picture
    phone.picture = lambda: frame("popup_max") if phone.state.startswith("POPUP") else phone_picture()
    result = shop(phone, {}).run()
    assert result.sold == 0 and not phone.sold


def test_a_long_list_is_scrolled():
    """Five rows of goods that stay, the blue shard only shows after a swipe."""
    long = frame("sell")
    long[700:812] = long[364:476]
    phone = Phone(long)
    top = phone.sell

    def swipe(x0, y0, x1, y1, *_):
        phone.swipes += 1
        phone.sell = blue_sell() if y1 < y0 else top
    phone.swipe = swipe
    result = shop(phone, {}).run()
    assert (result.sold, result.bought) == (1, 1) and phone.swipes >= 2


def test_not_enough_coins():
    phone = Phone(coins=False)
    result = shop(phone, {}).run()
    assert (result.status, result.bought) == ("NONE", 0) and not any(near(t, CONFIRM) for t in phone.taps)


LORRAINE = {"z_buy_orange": True, "z_orange_officers": ["lorraine_v"]}
GLASS = {"z_buy_equipment": True, "z_equipment": ["kinh_chan_dien_tu", "son_cach_dien"]}
GLASS_SPOT, ORANGE_SPOT = (338, 672), (141, 336)


def buys(config, coins, img=None):
    """Labels in the order they are bought from the recorded page, with `coins` to spend."""
    job, page, order = shop(Phone(state="BUY"), config), img if img is not None else frame("buy"), []

    def buy_one(offer):
        order.append(offer.label)
        job.coins -= offer.price
        x, y = offer.button
        page[y - 14:y + 14, x - 46:x + 46] = 115                           # sold out: grey button
    job._tab, job._buy_one, job.coins = lambda tab: page, buy_one, coins
    job._buy()
    return order, {label: coins for label, (_, coins) in job.too_dear.items()}


@pytest.mark.parametrize("coins,order,too_dear", [
    (5000, ["manh cam lorrainev", "thiet bi kinhchandientu", "speedup 5p"], {}),
    (400, ["thiet bi kinhchandientu", "speedup 5p"], {"manh cam lorrainev": 400}),
    (100, ["speedup 5p"], {"manh cam lorrainev": 100, "thiet bi kinhchandientu": 100}),
    (3100, ["manh cam lorrainev", "speedup 5p"], {"thiet bi kinhchandientu": 100}),
    (50, [], {"manh cam lorrainev": 50, "thiet bi kinhchandientu": 50})])
def test_officer_then_equipment_then_speedups(coins, order, too_dear):
    assert buys({**LORRAINE, **GLASS}, coins) == (order, too_dear)


@pytest.mark.parametrize("config", [
    {}, {"z_buy_orange": True, "z_buy_equipment": True},
    {"z_orange_officers": ["lorraine_v"], "z_equipment": ["kinh_chan_dien_tu"]},          # lists filled, boxes off
    {"z_buy_orange": True, "z_orange_officers": ["tifa"], "z_buy_equipment": True, "z_equipment": ["son_cach_dien"]}])
def test_only_speedups_when_nothing_ticked_is_on_sale(config):
    assert buys(config, 5000) == (["speedup 5p"], {})


def test_a_dear_officer_is_mentioned_and_the_speedup_still_bought():
    phone = Phone(state="BUY")                                            # 400 coins, Lorraine.V costs 3000
    result = shop(phone, LORRAINE).run()
    assert result.bought == 1 and [t for t in phone.taps if t[1] > 250][0] == SPEEDUP
    assert "mảnh Lorraine.V đang bán nhưng thiếu xu (giá 3000, có 400)" in result.summary


def test_the_whole_list_is_looked_through_for_each_level():
    """The first screen has the speed-up; the ticked item shows only after a swipe, yet is bought first."""
    low = frame("buy")
    first = blank(low.copy(), *z.cell_buttons(low)[:6], GLASS_SPOT)
    first[700:812] = first[588:700]
    job, order, page = shop(Phone(state="BUY"), GLASS), [], [first]

    def scroll(down=True):
        moved = page[0] is not (low if down else first)
        page[0] = low if down else first
        return moved

    def buy_one(offer):
        order.append(offer.label)
        for img in (low, first):
            for x, y in [offer.button] + ([(141, 784)] if offer.minutes else []):
                img[y - 14:y + 14, x - 46:x + 46] = 115
    job._tab, job._scroll, job._buy_one, job.coins = lambda tab: page[0], scroll, buy_one, 5000
    job._buy()
    assert order == ["thiet bi kinhchandientu", "speedup 5p"]


def test_equipment_names():
    shown = {f: [z.read_equipment(frame(f), b) for b in z.cell_buttons(frame(f))] for f in ("buy", "buy_orange", "sell_blue")}
    assert shown == {"buy": [None] * 7 + ["Kính chắn điện từ"],
                     "buy_orange": [None] * 6 + ["Keo dính cường lực", "Sơn cách điện"], "sell_blue": [None] * 10}
    for title, name in (("Keo dinh cudng lvc", "Keo dính cường lực"), ("San cach dien", "Sơn cách điện"),
                        ("Kinh chan dien tu II", None), ("Kinh chan dien tu I", None), ("Son cach nhiet", None),
                        ("Nguyen lieu sinh hoa", None), ("Tifa manh", None), ("Gia cong manh", None)):
        assert z.closest_equipment(title) == name, title


def test_one_json_entry_is_enough(tmp_path, monkeypatch):
    """The user shows a shop screen, one line is added: goods with or without the badge, and new officers."""
    def listed(name, path, *new):
        data = json.loads(open(path, encoding="utf-8").read()) + [{"id": i, "name": n} for i, n in new]
        (tmp_path / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return str(tmp_path / name)
    config = {"z_buy_equipment": True, "z_equipment": ["bio", "wrench"], "z_buy_orange": True, "z_orange_officers": ["new"]}
    assert buys(config, 5000) == (["speedup 5p"], {})
    monkeypatch.setattr(z, "EQUIPMENT_FILE", listed("e.json", z.EQUIPMENT_FILE, ("bio", "Nguyên liệu sinh hóa"),
                                                    ("wrench", "Gia công mảnh")))
    monkeypatch.setattr(z, "OFFICERS_FILE", listed("o.json", z.OFFICERS_FILE, ("new", "Bà Bom")))
    assert buys(config, 5000)[0] == ["thiet bi nguyenlieusinhhoa", "speedup 5p"]
    assert z.read_equipment(frame("sell"), PARTS) == "Gia công mảnh"      # this one carries the shard badge
    assert z.closest_officer("babom") == "Bà Bom" and z.closest_officer("tifa") == "Tifa"
    assert z.closest_equipment("Tifa manh") is None


def test_an_officer_in_the_equipment_list_is_not_bought_as_equipment(tmp_path, monkeypatch):
    (tmp_path / "e.json").write_text('[{"id": "x", "name": "Lorraine.V mảnh"}]', encoding="utf-8")
    monkeypatch.setattr(z, "EQUIPMENT_FILE", str(tmp_path / "e.json"))
    assert buys({"z_buy_equipment": True, "z_equipment": ["x"]}, 5000) == (["speedup 5p"], {})


def test_a_title_on_two_lines(tmp_path, monkeypatch):
    img, recruit = frame("buy_orange"), (141, 560)
    title = "Tăng tốc đội ngũ chiêu mộ binh sĩ (5 Phút)"
    assert z.read_equipment(img, recruit) is None
    (tmp_path / "e.json").write_text(json.dumps([{"id": "x", "name": title}]), encoding="utf-8")
    monkeypatch.setattr(z, "EQUIPMENT_FILE", str(tmp_path / "e.json"))
    assert z.read_equipment(img, recruit) == title
    img[490:504, 85:115] = img[485, 20]                                   # the second line is lost: not the same goods
    (tmp_path / "e.json").write_text(json.dumps([{"id": "x", "name": title.replace(" Phút)", "")}]), encoding="utf-8")
    assert z.read_equipment(img, recruit) is None


@pytest.mark.parametrize("config,allowed", [({}, []), (GLASS, [GLASS_SPOT]), (LORRAINE, [ORANGE_SPOT]),
                                            ({**GLASS, "z_equipment": ["son_cach_dien"]}, [])])
def test_only_ticked_goods_can_be_tapped(config, allowed):
    phone = Phone(state="BUY")
    job = shop(phone, config)
    job._look()
    for spot in z.cell_buttons(frame("buy")):
        phone.state = "BUY"
        job._tap(spot, "test")
    assert phone.taps == sorted(allowed + [SPEEDUP], key=lambda p: (p[1], p[0]))


def test_claims_the_rewards_then_enters_by_the_coin_bubble():
    store = Store()
    ledger = z.ZCoinLedger(store, "a", clock=lambda: 1_700_020_000.0)
    ledger.mark_visit(0, None)
    phone = Phone(blank(frame("sell"), GINGER, BUTTERFLY, TIFA, PARTS), state="CITY_CHEST", coins=False)
    result = shop(phone, {}, ledger).run()
    assert phone.claims == ["chest", "coins"] and result.claimed == 2
    assert result.status == "DONE" and (result.sold, result.bought) == (0, 0)     # the claim alone is worth it
    assert phone.taps[3] == (213, 274) or near(phone.taps[3], (213, 274))         # straight into the shop


@pytest.mark.parametrize("name,spot", [("reward_chest", (357, 369)), ("reward_chest", (77, 258)), ("reward_done", (366, 250)),
                                       ("congrats", (200, 400))])
def test_reward_page_taps_only_what_is_lit(name, spot):
    """'Chuyen tiep' and 'Nap' are never tapped."""
    phone = Phone()
    phone.picture = lambda: frame(name)
    job = shop(phone, {})
    job._look()
    job._tap(spot, "test")
    assert phone.taps == []


@pytest.mark.parametrize("name,spot", [
    ("buy", (356, 174)), ("sell", (356, 174)), ("sell", BUTTERFLY), ("sell", TIFA), ("sell", PARTS), ("sell", (30, 800)),
    ("popup_max", SELL), ("popup_max", MAXIMUM), ("confirm", (356, 174)), ("toast_sold", BUTTERFLY), ("buy", (338, 336)), ("buy", (141, 336)),
    ("sell_banner", (356, 174)), ("sell_banner", (356, 150))])
def test_taps_that_are_refused(name, spot):
    """'Lam moi' (gold), purple without the box, orange, other goods."""
    phone = Phone()
    phone.picture = lambda: frame(name)
    job = shop(phone, {})
    job._look()
    job._tap(spot, "test")
    assert phone.taps == []


def test_orange_is_refused_even_with_the_purple_box():
    phone = Phone()
    job = shop(phone, {"z_sell_purple": True})
    job._look()
    job._tap(TIFA, "test")
    assert phone.taps == []
    job._tap(BUTTERFLY, "test")
    assert phone.taps == [BUTTERFLY]


@pytest.mark.parametrize("state", ["CITY", "S10"])
def test_by_the_city_when_there_is_no_card(state):
    store = Store()
    ledger = z.ZCoinLedger(store, "a", clock=lambda: 1_700_020_000.0)
    ledger.mark_visit(0, None)
    phone = Phone(state=state)
    result = shop(phone, {}, ledger).run()
    assert result.status == "DONE" and phone.swipes == 0


def test_the_camera_is_moved_when_the_building_is_out_of_view():
    phone, store = Phone(state="FAR"), Store()
    ledger = z.ZCoinLedger(store, "a", clock=lambda: 1_700_020_000.0)
    ledger.mark_visit(0, None)
    calls = []

    def go():
        calls.append(1)
        phone.state = "S10"
        return True
    assert shop(phone, {}, ledger, go_to_start=go).run().status == "DONE" and calls == [1]


def test_stopping():
    phone, store = Phone(), Store()
    result = shop(phone, {}, z.ZCoinLedger(store, "a"), should_stop=lambda: True).run()
    assert result.status == "STOPPED" and phone.taps == [] and store.data == {}


def test_failure_is_noted():
    phone, store = Phone(), Store()
    phone.capture_game_area = lambda: (_ for _ in ()).throw(RuntimeError("no phone"))
    ledger = z.ZCoinLedger(store, "a")
    assert shop(phone, {}, ledger).run().status == "FAILED"
    assert ledger.is_due({})
    assert shop(phone, {}, ledger).run().status == "FAILED"
    assert not ledger.is_due({})                                          # twice a day is enough


def test_ledger():
    now = [1_700_020_000.0]
    ledger = z.ZCoinLedger(Store(), "a", clock=lambda: now[0])
    assert ledger.is_due({})
    ledger.mark_visit(now[0] + 3600, 330)
    assert not ledger.is_due({})
    now[0] += 3601
    assert ledger.is_due({})                                              # new goods and coins left
    ledger.mark_visit(now[0] + 3600, 10)
    now[0] += 3601
    assert not ledger.is_due({})                                          # nothing costs 10
    now[0] += 86400
    assert ledger.is_due({})
