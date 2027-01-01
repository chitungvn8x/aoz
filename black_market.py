"""black_market - Giao dich cho den o Cang mau dich (viec con cua Nhiem vu hang ngay): Ban -> Doi -> Mua.

Hang tu lam moi sau 8 gio. Luot dau trong ngay vao qua the nhiem vu, cac luot sau bam thang vao cang.
KHONG BAO GIO tieu vang: nut "Mua" cua o ban bang vang giong het o ban bang phieu, nen chi bam khi nhan ra bieu
tuong PHIEU o ca o hang va popup xac nhan. Moi lan bam deu qua _refuse(), noi chan nut "Lam moi" va o vang.

Toa do theo anh rong 400 da cat vien den. O hang tim theo nut mau xanh, moi thu khac tinh tu tam nut.
"""
from __future__ import annotations

import os
import re
import time
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from enum import Enum
from typing import Callable, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from daily_job import (CardOutcome, DailyJob, Stopped, add_failure, button_color, close_advert, daily_tab_open, failed_enough,
                       on_home, read_int)
from elite_monster import Point, game_day
from screen_text import ScreenText, fold, read_text

_HERE = os.path.dirname(os.path.abspath(__file__))
ITEMS = ("commander_xp", "speedup", "speedup_build", "speedup_heal")     # thu tu uu tien
SPEEDUPS = ITEMS[1:]
REFRESH_S = 8 * 3600
CARD_TITLE = "giao dich cho den"

# Ten khong tinh phan trong ngoac. Phai so voi ca danh sach: nhieu ten chi khac nhau vai chu.
KNOWN_NAMES: Dict[str, str] = {
    "kinh nghiem nhan vat": "commander_xp",
    "tang toc": "speedup",
    "tang toc xay dung": "speedup_build",
    "tang toc chua tri": "speedup_heal",
    **{name: "other" for name in (
        "kinh nghiem si quan", "tang toc doi ngu chieu mo binh si", "tang toc nghien cuu cong nghe",
        "tang toc xuong thep", "tang toc nong truong", "tang toc xuong dau", "tang toc mo dat hiem",
        "tang toc hanh quan", "tang toc huan luyen", "tang toc sua chua", "tang toc thu thap", "tang mau",
        "nhien lieu doi xe", "so co la", "hoa tuoi", "ruong ky nang si quan", "khoi lap ky nang",
        "trieu hoi hanh quan", "doi thanh ngau nhien")},
}


# -- so nho theo tai khoan ---------------------------------------------------
class MarketLedger:
    """Lan vao cho gan nhat (ngay cua game) va gio hang lam moi, theo tung tai khoan."""

    PREFIX = "black_market:"

    def __init__(self, storage, account_id: str, clock: Callable[[], float] = time.time):
        self._storage, self._key, self.clock = storage, f"{self.PREFIX}{account_id}", clock

    def _load(self) -> dict:
        data = self._storage.load_raw_setting(self._key)
        return data if isinstance(data, dict) else {}

    def first_today(self) -> bool:
        return self._load().get("day") != game_day(self.clock())

    def refresh_at(self) -> Optional[float]:
        value = self._load().get("refresh_at")
        return float(value) if isinstance(value, (int, float)) else None

    def is_due(self) -> bool:
        if failed_enough(self._load(), self.clock()):
            return False
        at = self.refresh_at()
        return self.first_today() or at is None or self.clock() >= at

    def note_failure(self) -> None:
        self._storage.save_raw_setting(self._key, add_failure(self._load(), self.clock()))

    def mark_visit(self, refresh_at: Optional[float]) -> None:
        now = self.clock()
        self._storage.save_raw_setting(self._key, {
            "day": game_day(now), "refresh_at": now + REFRESH_S if refresh_at is None else float(refresh_at)})


@dataclass
class MarketResult:
    done: bool                       # da xu ly xong ca 3 tab
    sold: int
    swapped: int
    bought: int
    refresh_at: Optional[float]
    summary: str


# -- nhan man hinh -----------------------------------------------------------
class Page(str, Enum):
    CITY = "CITY"
    MAP = "MAP"
    PORT_MENU = "PORT_MENU"          # vong nut quanh Cang mau dich, van dang o thanh pho
    QUEST = "QUEST"                  # bang nhiem vu, co hoac khong co the dang mo
    BUY = "BUY"
    SELL = "SELL"
    SWAP = "SWAP"
    SHOP = "SHOP"                    # dung trang cho den nhung chua ro tab
    CONFIRM = "CONFIRM"              # Xac nhan Mua khong?
    SWAPPED = "SWAPPED"              # bang Doi thanh cong!
    SHOP_POPUP = "SHOP_POPUP"        # bang la che trang cho den
    UNKNOWN = "UNKNOWN"


TABS = (Page.BUY, Page.SELL, Page.SWAP, Page.SHOP)
IN_SHOP = TABS + (Page.CONFIRM, Page.SWAPPED, Page.SHOP_POPUP)
_TAB_X = {Page.BUY: .1875, Page.SELL: .5, Page.SWAP: .815}        # y = .56 lan chieu rong

_TEMPLATES: Dict[str, np.ndarray] = {}


def _template(path: str) -> np.ndarray:
    if path not in _TEMPLATES:
        img = cv2.imread(os.path.join(_HERE, "patterns", *path.split("/")) + ".png")
        if img is None:
            raise FileNotFoundError(f"patterns/{path}.png")
        _TEMPLATES[path] = img
    return _TEMPLATES[path]


def _match(area: np.ndarray, tpl: np.ndarray) -> Tuple[float, Point]:
    if area.shape[0] < tpl.shape[0] or area.shape[1] < tpl.shape[1]:
        return 0.0, (0, 0)
    _, score, _, spot = cv2.minMaxLoc(cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED))
    return float(score), spot


def _lit(img: np.ndarray) -> bool:
    """Tranh ong chu cho sang (~179) hay bi popup lam toi (~60)."""
    return float(np.percentile(img[40:200, :300].max(axis=2), 90)) > 110


def _home_page(img: np.ndarray, text: ScreenText) -> Optional[Page]:
    """Icon goc trai duoi: thanh pho hien hon dao (.60), ban do hien toa nha (.67); nham cho nhau <= .36."""
    h, w = img.shape[:2]
    corner = img[int(.88 * h):, :int(.28 * w)]
    if np.percentile(corner, 95) < 110:          # bi bang khac lam toi
        return None
    island = _match(corner, _template("Shared/frame_main_city_island"))[0]
    castle = _match(corner, _template("Gather/frame_world_map_castle"))[0]
    home = on_home(text)
    if island > castle and (island >= .55 or island >= .42 and home):
        return Page.CITY
    if castle > island and (castle >= .6 or castle >= .5 and home):
        return Page.MAP
    return None


def classify(img: np.ndarray, text: ScreenText) -> Page:
    """Popup nam tren cung duoc xet truoc."""
    f = text.find
    if f("xac nhan mua khong", (.2, .38, .8, .54), .7):
        return Page.CONFIRM
    if f("giao dich cho den", (.25, 0, .75, .045), .7):
        if not _lit(img):
            return Page.SWAPPED if f("doi thanh cong", (.25, .25, .8, .34), .7) else Page.SHOP_POPUP
        h, w = img.shape[:2]
        shelf = cv2.cvtColor(img[int(.8 * h):int(.95 * h), int(.1 * w):int(.9 * w)], cv2.COLOR_BGR2HSV)
        hue, sat, _ = np.median(shelf.reshape(-1, 3), axis=0)
        if hue < 25 and sat > 50:                    # ke go; hai tab kia nen xanh den
            return Page.SWAP
        goods = sum(f(name, (0, .29, 1, .52), .7) is not None for name in ("luong thuc", "dau mo", "dat hiem"))
        buys = len(text.find_all("mua", (.2, .35, 1, 1), .8))
        if goods >= 2 and buys == 0:
            return Page.SELL
        if goods < 2 and buys >= 3:                  # "Tang toc xuong luyen dau" doc na na "dau mo"
            return Page.BUY
        return Page.SHOP
    if f("hoan thanh co the nhan thuong", (.2, .36, .8, .45), .65) or daily_tab_open(text) \
            or f("nhiem vu", (.3, 0, .7, .045), .75):
        return Page.QUEST
    home = _home_page(img, text)
    # OCR co luc sot nhan "Cang mau dich" (phone 4, 27/12) nen nhan them theo hinh nut trong vong.
    if home == Page.CITY and (port_label(text) or find_market_button(img)):
        return Page.PORT_MENU
    return home or Page.UNKNOWN


def port_label(text: ScreenText):
    return text.find("cang mau dich", (.1, .1, .9, .8), .7)


def banner(text: ScreenText) -> bool:
    return text.find("truyen thanh he thong", (.1, .05, .95, .3), .65) is not None


def find_port(img: np.ndarray, threshold: float = .62) -> Optional[Point]:
    """Cho bam vao Cang mau dich. Ba goc nhin (gan / xa / lech); do tren anh that: dung >= .77, sai <= .56."""
    h, w = img.shape[:2]
    y0 = int(.12 * h)
    area, best = img[y0:int(.75 * h)], (threshold, None)
    for name, (fx, fy) in (("port_near", (.386, .56)), ("port_far", (.386, .56)), ("port_side", (.28, .52))):
        base = _template("BlackMarket/" + name)
        for scale in (1.0, .94, 1.06):
            tpl = base if scale == 1.0 else cv2.resize(base, None, fx=scale, fy=scale)
            score, (x, y) = _match(area, tpl)
            if score > best[0]:
                best = score, (round(x + fx * tpl.shape[1]), round(y0 + y + fy * tpl.shape[0]))
    x_y = best[1]
    return x_y if x_y is None or .08 * w < x_y[0] < .85 * w else None      # hai ria la icon cua game


def find_market_button(img: np.ndarray) -> Optional[Point]:
    """Nut "Giao dich cho den" trong vong nut: chi nhan theo hinh, nut ben canh la Phan thuong dang nhap.

    Do tren 802 anh that ca kich ban: co nut >= .83, khong co <= .59.
    """
    x0, y0 = 0, int(.15 * img.shape[0])
    tpl = _template("BlackMarket/icon_ring_market")
    score, (x, y) = _match(img[y0:int(.85 * img.shape[0])], tpl)
    return (x0 + x + tpl.shape[1] // 2, y0 + y + tpl.shape[0] // 2) if score >= .75 else None


_TIMER = re.compile(r"(?<!\d)(\d{1,2})\s*[:.;]+\s*(\d{2})\s*[:.;]+\s*(\d{2})(?!\d)")


def read_timer(img: np.ndarray) -> Optional[int]:
    """'Tu dong lam moi: HH:MM:SS' -> giay; None neu khong ro.

    Chu trang tren nen may: phai tang tuong phan OCR moi doc duoc, va van hay lan 7 voi 1 nen lay theo da so.
    """
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.int16)
    sharp = cv2.cvtColor(np.clip((gray - 140) * 3, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
    h = img.shape[0]
    reads = []
    for left in (.6, .7):
        for scale in (2.5, 3, 4, 5, 6):
            for line, _ in read_text(sharp, (left, 36 / h, 1, 60 / h), scale).line_texts():
                m = _TIMER.search(line.translate(str.maketrans("OoIl|SsJ", "00111553")))
                if m and int(m.group(2)) < 60 and int(m.group(3)) < 60:
                    seconds = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
                    if 0 < seconds <= REFRESH_S:
                        reads.append(seconds)
    votes = Counter(seconds // 60 for seconds in reads).most_common(2)
    if not votes or votes[0][1] < 3 or len(votes) > 1 and votes[0][1] < 2 * votes[1][1]:
        return None
    return Counter(s for s in reads if s // 60 == votes[0][0]).most_common(1)[0][0]


# -- ten va so luong ---------------------------------------------------------
@dataclass(frozen=True)
class Item:
    kind: Optional[str]              # mot trong ITEMS, "other", hoac None = doc khong chac
    minutes: Optional[int] = None    # thoi gian cua mot cai (chi cho tang toc)
    count: Optional[int] = None
    name: str = ""


def name_kind(name: str) -> Optional[str]:
    """Loai vat pham theo ten KHONG co phan trong ngoac; None khi khong khop ro voi dung mot ten da biet."""
    got = fold(name)
    if len(got) < 5:
        return None
    ranked = sorted(((SequenceMatcher(None, fold(known), got).ratio(), kind)
                     for known, kind in KNOWN_NAMES.items()), reverse=True)
    best, second = ranked[0], ranked[1]
    return best[1] if best[0] >= .82 and best[0] - second[0] >= .08 else None


def parse_minutes(inside: str) -> Optional[int]:
    """'5 Phut' -> 5, '2 Gio' -> 120, '1 Ngay' -> 1440 (chu trong ngoac, OCR hay sai dau)."""
    m = re.match(r"\s*([\dIl]{1,3})\s*([^\d\s]+)", inside)
    if m is None:
        return None
    unit = fold(m.group(2))
    size = 1 if unit.startswith("ph") or unit.endswith("hut") else 60 if re.match(r"[gc6][io1l]", unit) \
        else 1440 if unit.startswith("ng") else None
    amount = int(re.sub("[Il]", "1", m.group(1)))
    return amount * size if size and amount else None


def _read_name_once(img: np.ndarray, crop, scale: float) -> Item:
    return _parse_name(sorted(read_text(img, crop, scale).lines, key=lambda line: min(w.box[1] for w in line)))


def _parse_name(lines) -> Item:
    for line in lines:
        for a, b in zip(line, line[1:]):
            if b.box[0] - a.box[2] > 12:         # mat mot tu o giua: "Tang toc [...] (5 Phut)"
                return Item(None)
    whole = " ".join(w.text for line in lines for w in line)
    base, _, inside = whole.partition("(")
    kind = name_kind(base)
    minutes = parse_minutes(inside)
    if kind in SPEEDUPS and minutes is None:
        kind = None
    if kind == "speedup" and len(lines) != 1:    # ten ngan, luon mot dong: hai dong la ten khac bi doc thieu
        kind = None
    return Item(kind, minutes if kind in SPEEDUPS else None, None, whole)


def _read_name_stacked(img: np.ndarray, box: Tuple[int, int, int, int]) -> Optional[Item]:
    """Ten ngan mot dong ("Tang toc (5 Phut)") hay bi OCR bo qua: xep dong chu thanh nhieu hang roi doc, moi hang
    doc duoc phai cho cung mot ket qua va phai du so hang."""
    part = img[max(0, box[1]):box[3], max(0, box[0]):box[2]]
    if part.size == 0:
        return None
    grey = cv2.cvtColor(part, cv2.COLOR_BGR2GRAY).astype(np.int16)
    ink = np.where(((grey - np.median(grey)) > 45).sum(axis=1) >= 3)[0]
    if len(ink) < 5 or ink[-1] - ink[0] > 18:            # hai dong chu hoac dinh vien o
        return None
    row = part[max(0, ink[0] - 3):ink[-1] + 4]
    rows = 5
    sheet = cv2.resize(np.tile(row, (rows, 1, 1)), None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    items = [_parse_name([line]) for line in read_text(sheet, None, 1).lines]
    kinds = {(i.kind, i.minutes) for i in items}
    return items[0] if len(items) >= 3 and len(kinds) == 1 and items[0].kind is not None else None


def _surely_other(names: Sequence[str]) -> bool:
    """Ten chua co trong danh sach nhung doc duoc hai lan giong nhau va khong giong mot loai tang toc nao."""
    bases = [fold(n.partition("(")[0]) for n in names if n]
    if len(bases) < 2 or min(map(len, bases[:2])) < 6 or SequenceMatcher(None, bases[0], bases[1]).ratio() < .8:
        return False
    for base in bases[:2]:
        if any(SequenceMatcher(None, fold(n), base).ratio() >= .75 for n, k in KNOWN_NAMES.items() if k in ITEMS):
            return False
        for part in ("xaydung", "chuatri"):          # doc thieu dau ten: "[Tang toc] chua tri"
            if SequenceMatcher(None, part, base).find_longest_match(0, len(part), 0, len(base)).size >= 4:
                return False
    return True


def read_name(img: np.ndarray, box: Tuple[int, int, int, int]) -> Item:
    """Ten hang trong o (pixel). Hai lan doc phai cho cung loai va cung thoi gian, khong lan nao cai lai."""
    h, w = img.shape[:2]
    seen: Counter = Counter()
    names = []
    for higher, scale in ((0, 4), (0, 3), (2, 4), (0, 5), (2, 3), (0, 2.5), (2, 5), (0, 3.5), (0, 6)):
        item = _read_name_once(img, (box[0] / w, (box[1] - higher) / h, box[2] / w, box[3] / h), scale)
        names.append(item.name)
        if item.kind is None:
            continue
        key = item.kind, item.minutes
        seen[key] += 1
        if seen[key] >= 2:
            return Item(*key, None, item.name) if len(seen) == 1 else Item(None, name=item.name)
    if len(seen) <= 1:
        item = _read_name_stacked(img, box)
        if item is not None and (not seen or (item.kind, item.minutes) in seen):
            return item
    name = max(names, key=len)
    return Item("other" if not seen and _surely_other(names) else None, name=name)


def _read_number(img: np.ndarray, box: Tuple[int, int, int, int], scales=(4, 5, 6, 3, 8)) -> Optional[int]:
    h, w = img.shape[:2]
    crop = (box[0] / w, box[1] / h, box[2] / w, box[3] / h)
    seen: Counter = Counter()
    for scale in scales:
        line = " ".join(t for t, _ in read_text(img, crop, scale).line_texts())
        value = read_int(re.sub(r"(?<=\d)[Oo]|[Oo](?=\d)", "0", line))
        if value:
            seen[value] += 1
            if seen[value] >= 2:
                return value if len(seen) == 1 else None
    return None


def read_count(img: np.ndarray, icon: Point) -> Optional[int]:
    """So luong "X n" o goc duoi phai icon tab Doi. Chu qua nho cho OCR nen so ca cum voi mau X1, X2, X5
    (cac so da thay); so khac -> None, tuc la khong doi. Do duoc: dung >= .93, nham <= .77."""
    x, y = icon
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.int16)
    sharp = cv2.cvtColor(np.clip((gray - 110) * 2, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
    area = sharp[max(0, y + 1):y + 25, max(0, x - 12):x + 32]
    scores: Dict[int, float] = {}
    for name in ("1a", "1b", "2a", "5a", "5b"):          # a / b: cot trai / cot phai, net chu lech nua pixel
        value = int(name[0])
        scores[value] = max(scores.get(value, 0.0), _match(area, _template(f"BlackMarket/count_{name}"))[0])
    (best, value), (second, _) = sorted(((v, k) for k, v in scores.items()), reverse=True)[:2]
    return value if best >= .82 and best - second >= .08 else None


def swap_allowed(required: Item, provided: Item, ticked: Sequence[str]) -> bool:
    """Chi NHAN tang toc duoc tich; dua di tang toc chi khi nhan loai uu tien cao hon va du so phut."""
    if provided.kind not in SPEEDUPS or provided.kind not in ticked or required.kind is None:
        return False
    if required.kind not in SPEEDUPS:
        return True
    if SPEEDUPS.index(provided.kind) >= SPEEDUPS.index(required.kind):
        return False
    if None in (required.minutes, required.count, provided.minutes, provided.count):
        return False
    return provided.minutes * provided.count >= required.minutes * required.count


# -- o hang ------------------------------------------------------------------
@dataclass(frozen=True)
class Cell:
    item: Item
    price: Optional[int]
    currency: Optional[str]
    button: Point


@dataclass(frozen=True)
class SwapRow:
    required: Item
    provided: Item
    button: Point


def blue_buttons(img: np.ndarray, min_w: int, max_w: int, left: float = 0) -> List[Point]:
    """Tam cac nut xanh sang duoi hang tab; nut xam (da xong) hoac nut bi popup lam toi khong tinh."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (95, 70, 75), (120, 255, 255))
    mask[:int(.62 * img.shape[1])] = 0
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 15), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    spots = [(int(x + w // 2), int(y + h // 2)) for x, y, w, h, area in stats[1:count]
             if min_w <= w <= max_w and 20 <= h <= 36 and area >= .8 * w * h and x >= left * img.shape[1]]
    return sorted((p for p in spots if button_color(img, p) == "blue"), key=lambda p: (p[1] // 20, p[0]))


def shop_buttons(img: np.ndarray) -> List[Point]:
    return blue_buttons(img, 62, 86)


def swap_buttons(img: np.ndarray) -> List[Point]:
    return blue_buttons(img, 84, 112, .65)


def cell_currency(img: np.ndarray, button: Point) -> Optional[str]:
    """'voucher' | 'gold' | None: bieu tuong tien ngay tren nut. Do duoc: dung >= .80, nham <= .33."""
    x, y = button
    area = img[max(0, y - 54):max(0, y - 22), max(0, x - 46):max(0, x - 4)]
    voucher = _match(area, _template("BlackMarket/icon_voucher"))[0]
    gold = _match(area, _template("BlackMarket/icon_gold"))[0]
    if gold >= .55:
        return "gold"
    return "voucher" if voucher >= .7 and voucher - gold >= .25 else None


def read_cell(img: np.ndarray, button: Point) -> Cell:
    x, y = button
    currency = cell_currency(img, button)
    price = _read_number(img, (x - 12, y - 49, x + 56, y - 26)) if currency == "voucher" else None
    item = read_name(img, (max(0, x - 126), y - 84, min(img.shape[1], x + 62), y - 53))
    return Cell(item, price, currency, button)


def buy_plan(cells: Sequence[Cell], ticked: Sequence[str]) -> List[Cell]:
    """Cac o nen mua, theo thu tu uu tien roi gia cao truoc. O vang hoac doc khong ro bi loai."""
    good = [c for c in cells if c.currency == "voucher" and c.price and c.item.kind in ticked and c.item.kind in ITEMS]
    return sorted(good, key=lambda c: (ITEMS.index(c.item.kind), -c.price))


def read_swap_row(img: np.ndarray, button: Point) -> SwapRow:
    _, y = button
    items = []
    for x0, x1, icon in ((18, 137, 90), (140, 262, 212)):
        item = read_name(img, (x0, y - 76, x1, y - 41))
        count = read_count(img, (icon, y)) if item.kind in SPEEDUPS else None
        items.append(Item(item.kind, item.minutes, count, item.name))
    return SwapRow(items[0], items[1], button)


def green_buttons(img: np.ndarray) -> List[Tuple[int, int, int, int]]:
    """Khung (x, y, w, h) cac nut xanh la: "Lam moi" (vang!) va nut gia trong popup xac nhan."""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (28, 90, 70), (52, 255, 255))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 21), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    return [tuple(int(v) for v in s[:4]) for s in stats[1:count] if s[2] >= 70 and 20 <= s[3] <= 45]


def confirm_button(img: np.ndarray) -> Tuple[Optional[Point], Optional[int]]:
    """(tam nut, gia) cua popup "Xac nhan Mua khong?"; (None, None) khi khong chac do la PHIEU."""
    h, w = img.shape[:2]
    for x, y, bw, bh in green_buttons(img):
        if not (.45 * h < y + bh / 2 < .62 * h and abs(x + bw / 2 - w / 2) < .08 * w and bw >= .27 * w):
            continue
        icon = img[y - 3:y + bh + 3, x:x + int(.42 * bw)]
        voucher = _match(icon, _template("BlackMarket/icon_voucher_popup"))[0]
        gold = max(_match(icon, cv2.resize(_template("BlackMarket/icon_gold"), None, fx=s, fy=s))[0]
                   for s in (1.0, 1.15, 1.3))
        if voucher < .7 or gold > .5 or voucher - gold < .25:
            return None, None
        price = _read_number(img, (x + int(.36 * bw), y, x + int(.85 * bw), y + bh))
        return ((x + bw // 2, y + bh // 2), price) if price else (None, None)
    return None, None


class _TradedToday(Exception):
    """Hom nay da giao dich (the nhiem vu ghi du) va khong thay Cang de vao them."""


class _Lost(Exception):
    """Khong di tiep an toan duoc; thong diep la ly do (tieng Viet)."""


class BlackMarket(DailyJob):
    TAG = "BlackMarket"
    LOG_FOLDER = "black_market"

    def __init__(self, adapter, ledger: Optional[MarketLedger] = None, items: Sequence[str] = ITEMS,
                 go_to_port: Optional[Callable[[], bool]] = None, **kwargs):
        kwargs.setdefault("max_runtime_s", 360.0)
        super().__init__(adapter, **kwargs)
        self.ledger, self.go_to_port = ledger, go_to_port
        self.items = tuple(i for i in ITEMS if i in items)
        self.clock = ledger.clock if ledger is not None else time.time
        self.sold = self.swapped = self.bought = 0
        self.refresh_at: Optional[float] = None
        self._timers: List[float] = []   # moi lan doc dong ho mot moc; lay moc duoc nhieu lan dong y nhat
        self._deadline = float("inf")
        self._img: Optional[np.ndarray] = None
        self._page = Page.UNKNOWN
        self._in_shop = False            # tu luc thay trang cho den toi luc thay lai thanh pho / ban do

    # -- chay ------------------------------------------------------------
    def run(self) -> MarketResult:
        """Bat dau o thanh pho hoac ban do; ket thuc co gang o thanh pho."""
        self._deadline = time.monotonic() + self.max_runtime_s
        done, why, stopped = False, "", False
        try:
            self._enter()
            self._sell()
            self._swap()
            self._buy()
            done = True
            if self.ledger is not None:
                self.ledger.mark_visit(self.refresh_at)
        except (Stopped, InterruptedError):
            why, stopped = "người dùng dừng task", True
        except _TradedToday:
            done, why = True, "hôm nay đã giao dịch"
            if self.ledger is not None:
                self.ledger.mark_visit(None)
        except _Lost as exc:
            why = str(exc)
        except Exception as exc:                      # man hinh hong / mat ket noi: khong lam hong ca ke hoach
            self._log(f"Loi {type(exc).__name__}: {exc}")
            why = "lỗi khi thao tác"
        if not stopped:
            if not done and self.ledger is not None:
                self.ledger.note_failure()
            try:
                self._deadline = time.monotonic() + 60
                self._to_city()
            except Exception as exc:
                self._log(f"Khong ve duoc thanh pho: {type(exc).__name__}")
        counts = f"bán {self.sold}, đổi {self.swapped}, mua {self.bought}"
        summary = f"Chợ đen: {why or counts}" if done else f"Chợ đen chưa xong ({why}): {counts}"
        self._log(f"{'XONG' if done else 'CHUA XONG'}: ban {self.sold}, doi {self.swapped}, mua {self.bought}")
        return MarketResult(done, self.sold, self.swapped, self.bought, self.refresh_at, summary)

    # -- nhin va bam -----------------------------------------------------
    def _look(self):
        self._check_stop()
        if time.monotonic() > self._deadline:
            raise _Lost("hết thời gian")
        img, text = super()._look()
        self._img = img
        self._page = classify(img, text) if text is not None else Page.UNKNOWN
        if self._page in IN_SHOP:
            self._in_shop = True
        elif self._page in (Page.CITY, Page.MAP, Page.PORT_MENU, Page.QUEST):
            self._in_shop = False
        return img, text

    def _refuse(self, point: Point) -> Optional[str]:
        """Ly do khong duoc bam (chan tieu vang); None = duoc. Xet tren anh vua chup, khong tin noi goi."""
        img = self._img
        if not self._in_shop or img is None:
            return None
        x, y = int(point[0]), int(point[1])
        w = img.shape[1]
        if self._page == Page.CONFIRM:
            spot, _ = confirm_button(img)
            ok = spot is not None and abs(spot[0] - x) < 25 and abs(spot[1] - y) < 12
            return None if ok else "popup khong chac la phieu"
        if self._page not in TABS:
            return f"dang o man {self._page.value}"
        if y < .51 * w:                              # tranh ong chu, trong do co nut Lam moi (vang)
            return "vung nut Lam moi"
        if any(gx - 8 <= x <= gx + gw + 8 and gy - 8 <= y <= gy + gh + 8 for gx, gy, gw, gh in green_buttons(img)):
            return "nut xanh la"
        if y < .62 * w:
            return None                              # hang tab
        if self._page == Page.SWAP:
            return None if any(abs(b[0] - x) < 25 and abs(b[1] - y) < 12 for b in swap_buttons(img)) \
                else "khong phai nut doi"
        if self._page in (Page.BUY, Page.SELL):
            return None if cell_currency(img, (x, y)) == "voucher" else "o nay khong phai phieu"
        return "chua ro dang o tab nao"

    def _tap(self, point: Point, why: str) -> None:
        reason = self._refuse(point)
        if reason:
            self._log(f"CHAN TAP {tuple(point)} {why}: {reason}")
            return
        super()._tap(point, why)

    def _close(self, why: str) -> None:
        """Mot lan ESC cho man dang mo, roi doi no bien mat: ESC thua se roi khoi cho hoac hien bang Thoat game."""
        page = self._page
        self._esc(why)
        for _ in range(4):
            self._look()
            if self._page != page:
                return
            self._wait(.7)

    def _lost(self, name: str, reason: str) -> _Lost:
        self._save(self._img, name)
        return _Lost(reason)

    # -- di toi cho ------------------------------------------------------
    def _to_city(self) -> bool:
        """ESC chi tu man da biet la khong phai thanh pho; man la thi cho, roi thoi."""
        unknown = 0
        for _ in range(16):
            self._look()
            page = self._page
            if page in (Page.CITY, Page.PORT_MENU):
                return True
            if page == Page.MAP:
                h, w = self._img.shape[:2]
                self._tap((int(.11 * w), int(.955 * h)), "ve thanh pho")
                self._wait(2.0)
            elif page == Page.UNKNOWN or page == Page.SHOP_POPUP and unknown < 2:
                unknown += 1
                if unknown >= 6:
                    break
                if page == Page.UNKNOWN and unknown in (2, 4) and close_advert(self, self._img):
                    continue
                self._wait(1.0)
            else:
                self._close(f"roi {page.value}")
        self._save(self._img, "not_in_city")
        return False

    def _enter(self) -> None:
        self._look()
        if self._page in IN_SHOP:
            return
        first = self.ledger is None or self.ledger.first_today()
        for way in ((self._by_card, self._by_port) if first else (self._by_port, self._by_card)):
            if way():
                return
        if self.card_done:
            raise _TradedToday()
        raise self._lost("no_entry", "không mở được chợ đen")

    def _by_card(self) -> bool:
        outcome = self.open_card(CARD_TITLE)
        self._log(f"The nhiem vu: {outcome.value}")
        if outcome != CardOutcome.OPENED:
            return False
        self._wait(2.0)
        return self._port_to_shop(centered=True)

    def _by_port(self) -> bool:
        if not self._to_city():
            return False
        if self._page != Page.PORT_MENU:
            if find_port(self._img) is None and self.go_to_port is not None:
                self._log("Keo man hinh toi cang")
                if not self.go_to_port():
                    self._log("Khong toi duoc khu cang")
        return self._port_to_shop()

    def _port_to_shop(self, centered: bool = False) -> bool:
        """Thanh pho dang thay cang -> bam cang -> dung nhan Cang mau dich -> bam Giao dich cho den."""
        port_taps = menu_taps = misses = adverts = 0
        for _ in range(16):
            img, text = self._look()
            if self._page in IN_SHOP:
                return True
            if self._page == Page.PORT_MENU:
                spot = find_market_button(img)
                if spot is not None and menu_taps < 3:
                    menu_taps += 1
                    self._tap(spot, "Giao dich cho den")
                    self._wait(1.0)
                    continue
                misses += 1
            elif self._page == Page.CITY:
                spot = find_port(img)
                if spot is None and centered and misses >= 2 and not port_taps:      # game vua dua cang vao giua man hinh
                    spot = int(.505 * img.shape[1]), int(.468 * img.shape[0])
                if spot is not None and port_taps < 3:
                    port_taps += 1
                    self._tap(spot, "Cang mau dich")
                    continue
                misses += 1
            else:
                misses += 1
                if self._page == Page.UNKNOWN and misses in (2, 4) and adverts < 3 and close_advert(self, img):
                    adverts, misses = adverts + 1, 0
                    continue
            if misses >= 6:
                break
            self._wait(1.0)
        self._save(self._img, "port_not_opened")
        return False

    # -- trong cho -------------------------------------------------------
    def _tab(self, tab: Page):
        """Ve dung tab (mo tab neu can); tra ve (anh, chu) moi nhat."""
        taps = waits = odd = 0
        for _ in range(30):
            img, text = self._look()
            page = self._page
            if page in TABS and banner(text) and waits < 10:
                waits += 1
                self._wait(1.5)
                continue
            if page == tab:
                self._read_refresh(img)
                return img, text
            if page in (Page.CITY, Page.MAP, Page.PORT_MENU, Page.QUEST):
                raise self._lost("left_shop", "trang chợ đen bị đóng giữa chừng")
            if page in TABS:
                if taps >= 5:
                    break
                taps += 1
                w = img.shape[1]
                self._tap((int(_TAB_X[tab] * w), int(.56 * w)), f"tab {tab.value}")
            elif page in (Page.CONFIRM, Page.SWAPPED):
                self._close(f"dong {page.value}")
            else:
                odd += 1
                if page == Page.SHOP_POPUP and odd == 4:
                    self._save(img, "shop_popup")
                    self._close("dong bang la trong cho")
                elif odd >= 10:
                    break
                else:
                    self._wait(1.0)
        raise self._lost(f"stuck_{tab.value}", "gặp màn hình lạ trong chợ đen")

    def _read_refresh(self, img) -> None:
        if len(self._timers) >= 5:
            return
        now = self.clock()
        left = read_timer(img)
        if left is None:
            return
        self._timers.append(now + left)
        votes = [sum(abs(a - b) < 180 for b in self._timers) for a in self._timers]
        self.refresh_at = self._timers[votes.index(max(votes))]
        self._log(f"Lam moi sau {left // 3600}:{left % 3600 // 60:02d}:{left % 60:02d}")

    def _sell(self) -> None:
        tapped: List[Point] = []
        for _ in range(8):
            img, _ = self._tab(Page.SELL)
            fresh = [b for b in shop_buttons(img) if not _near(b, tapped) and cell_currency(img, b) == "voucher"]
            if not fresh:
                break
            tapped.append(fresh[0])
            self._tap(fresh[0], "Ban")
        if tapped:
            self._wait(1.0)
            img, _ = self._tab(Page.SELL)
            self.sold = sum(button_color(img, b) == "gray" for b in tapped)
        self._log(f"Ban duoc {self.sold}/{len(tapped)} o")

    def _swap(self) -> None:
        if not any(i in SPEEDUPS for i in self.items):
            return
        tapped: List[Point] = []
        for _ in range(4):
            img, _ = self._tab(Page.SWAP)
            rows = []
            for button in swap_buttons(img):
                if _near(button, tapped):
                    continue
                row = read_swap_row(img, button)
                ok = swap_allowed(row.required, row.provided, self.items)
                self._log(f"Doi {_ascii(row.required)} -> {_ascii(row.provided)}: {'DOI' if ok else 'bo qua'}")
                if ok:
                    rows.append(row)
            if not rows:
                return
            row = min(rows, key=lambda r: SPEEDUPS.index(r.provided.kind))
            tapped.append(row.button)
            self._tap(row.button, f"Doi lay {row.provided.kind}")
            for _ in range(5):
                img, _ = self._look()
                if self._page == Page.SWAPPED:
                    self.swapped += 1
                    self._close("dong bang Doi thanh cong")
                    break
                if self._page == Page.SWAP and not _near(row.button, swap_buttons(img)):
                    self.swapped += 1                 # hang da thanh "Da doi", khong hien bang
                    break
                self._wait(.7)

    def _buy(self) -> None:
        if not self.items:
            return
        tapped: List[Point] = []
        img, _ = self._tab(Page.BUY)
        cells = [read_cell(img, b) for b in shop_buttons(img)]
        for c in cells:
            self._log(f"Mua: {_ascii(c.item)} gia {c.price} {c.currency}")
        for cell in buy_plan(cells, self.items):
            if _near(cell.button, tapped):
                continue
            tapped.append(cell.button)
            img, _ = self._tab(Page.BUY)
            again = read_cell(img, cell.button)        # hang co the vua lam moi: doc lai ngay truoc khi bam
            if (again.item.kind, again.item.minutes, again.price, again.currency) != (
                    cell.item.kind, cell.item.minutes, cell.price, cell.currency) \
                    or not _near(cell.button, shop_buttons(img)):
                self._log(f"Bo qua {cell.item.kind}: o hang da doi")
                continue
            self._tap(cell.button, f"Mua {cell.item.kind} gia {cell.price} phieu")
            if self._confirm(cell):
                self.bought += 1

    def _confirm(self, cell: Cell) -> bool:
        """Popup xac nhan -> bam khi dung la phieu va dung gia. True khi o hang da xam."""
        for _ in range(4):
            _, text = self._look()
            if self._page == Page.CONFIRM:
                break
            if text is not None and text.find("khong du tien giay", (.2, .24, .8, .31), .65):
                self._log(f"Khong du phieu cho {cell.item.kind} ({cell.price})")
                return False
            self._wait(.6)
        else:
            self._log(f"Khong co popup cho {cell.item.kind} ({cell.price}), co le khong du phieu")
            return False
        for attempt in range(3):
            if self._page != Page.CONFIRM:
                return False
            spot, price = confirm_button(self._img)
            if spot is not None and price == cell.price:
                break
            self._wait(.6)
            self._look()
        else:
            self._log(f"Popup khong chac la {cell.price} phieu: dong, khong mua")
            self._save(self._img, "confirm_refused")
            if self._page == Page.CONFIRM:
                self._close("dong popup xac nhan")
            return False
        self._tap(spot, f"Xac nhan {price} phieu")
        for _ in range(6):
            img, _ = self._look()
            if self._page == Page.BUY and button_color(img, cell.button) == "gray":
                return True
            self._wait(.6)
        self._log("Da xac nhan nhung o hang khong xam")
        return False


def _near(point: Point, others: Sequence[Point]) -> bool:
    return any(abs(point[0] - x) < 20 and abs(point[1] - y) < 15 for x, y in others)


def _ascii(item: Item) -> str:
    size = f" {item.minutes}p" if item.minutes else ""
    many = f" x{item.count}" if item.count else ""
    raw = "" if item.kind in ITEMS else " " + item.name.encode("ascii", "replace").decode()
    return f"{item.kind}{size}{many}{raw}"
