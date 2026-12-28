"""z_coin_shop - Giao dich xu Z o Trung tam phan phoi (viec con cua Nhiem vu hang ngay): Nhan thuong -> Ban -> Mua.

NHAN: bong bong hinh RUONG tren noc toa nha = con thuong o trang "Tich diem can man"; hinh DONG XU = cua hang vua lam moi,
bam vao la mo thang cua hang; khong co bong bong = khong con gi de nhan.
BAN: manh si quan xanh luon ban ca chong; manh tim chi khi bat z_sell_purple; manh cam, "Gia cong manh" va bat cu thu gi
khong nhan chac thi KHONG BAO GIO ban.
MUA theo thu tu: manh si quan cam da tich > thiet bi da tich > tang toc tong hop va xay dung. Moi bac mua thu du xu roi
xuong bac sau: khong de danh xu, vi hang lam moi la mat mon do. Khong mua thu gi khac. Them si quan / thiet bi: them mot dong
vao z_orange_officers.json / z_equipment.json (ten dung nhu tren o hang, bo chu "manh" cua si quan).
KHONG BAO GIO bam "Lam moi" (10 vang). Moi lan bam trong cua hang deu qua _refuse().

Toa do theo anh rong 400 da cat vien den. Trang nay cung khuon voi cho den: o hang tim theo nut xanh, moi thu khac tinh tu
tam nut. Bang ban nam giua man hinh, tinh tu tam nut "Ban" cua no.
"""
from __future__ import annotations

import json
import os
import re
import time
from collections import Counter
from dataclasses import dataclass
from difflib import SequenceMatcher
from enum import Enum
from typing import Callable, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

import cv2
import numpy as np

from black_market import (KNOWN_NAMES, _home_page, _lit, _match, _read_number, _template, green_buttons, read_name)
from daily_config import load_json, names, ticked
from daily_job import (CardOutcome, DailyJob, Stopped, add_failure, button_color, close_advert, daily_tab_open,
                       failed_enough)
from elite_monster import Point, game_day
from screen_text import ScreenText, fold, read_text

_HERE = os.path.dirname(os.path.abspath(__file__))
CARD_TITLE = "giao dich xu z"
REFRESH_S = 8 * 3600                 # chua biet chu ky that (28/12 thay con 06:32); chi dung khi khong doc duoc dong ho
CHEAPEST = 70                        # Tang toc (5 Phut): it xu hon thi khong can quay lai trong ngay
SPEEDUPS = ("speedup", "speedup_build")
# Gia ban mot manh da thay: xanh 130, tim 400, cam 1200. Mau va gia trai nhau thi khong ban.
SELL_PRICE = {"blue": (1, 250), "purple": (251, 999)}
OFFICERS_FILE = os.path.join(_HERE, "z_orange_officers.json")
EQUIPMENT_FILE = os.path.join(_HERE, "z_equipment.json")
# Hang khac da thay trong cua hang: chi de so ten, khong mua theo ten.
OTHER_GOODS = ("Nguyên liệu sinh hóa", "Gia công mảnh", *KNOWN_NAMES)


def _load_names(path: str) -> Dict[str, str]:
    try:
        with open(path, encoding="utf-8") as f:
            return {str(o["id"]): str(o["name"]) for o in json.load(f)}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def load_officers() -> Dict[str, str]:
    """id -> ten cac si quan cam nguoi dung co the tich."""
    return _load_names(OFFICERS_FILE)


def load_equipment() -> Dict[str, str]:
    """id -> ten cac thiet bi nguoi dung co the tich."""
    return _load_names(EQUIPMENT_FILE)


def known_officers() -> List[str]:
    """Ten moi si quan da biet (ca khong phai cam): phai so voi ca danh sach moi khong lan hai ten gan giong nhau."""
    listed = [o.get("name") for o in load_json("officers.json", {}).get("officers", []) if isinstance(o, dict)]
    return sorted({str(n) for n in listed if n} | set(load_officers().values()))


class ZCoinLedger:
    """Theo tai khoan: ngay da vao cua hang, gio hang lam moi, so xu con lai."""

    PREFIX = "z_coin_shop:"

    def __init__(self, storage, account_id: str, clock: Callable[[], float] = time.time):
        self._storage, self._key, self.clock = storage, f"{self.PREFIX}{account_id}", clock

    def _load(self) -> dict:
        data = self._storage.load_raw_setting(self._key)
        return data if isinstance(data, dict) else {}

    def first_today(self) -> bool:
        return self._load().get("day") != game_day(self.clock())

    def is_due(self, config: Optional[dict] = None) -> bool:
        """Moi ngay mot lan; them mot lan sau khi hang lam moi neu dang con xu (khong hen gio thuc day rieng)."""
        data, now = self._load(), self.clock()
        if failed_enough(data, now):
            return False
        if self.first_today():
            return True
        at, coins = data.get("refresh_at"), data.get("coins")
        if isinstance(coins, (int, float)) and coins < CHEAPEST:
            return False
        return isinstance(at, (int, float)) and now >= at

    def note_failure(self) -> None:
        self._storage.save_raw_setting(self._key, add_failure(self._load(), self.clock()))

    def mark_visit(self, refresh_at: Optional[float], coins: Optional[int]) -> None:
        now = self.clock()
        self._storage.save_raw_setting(self._key, {
            "day": game_day(now), "refresh_at": now + REFRESH_S if refresh_at is None else float(refresh_at),
            "coins": coins})


@dataclass
class ZCoinResult:
    status: str                  # DONE / NONE (khong co gi de nhan, ban, mua) / FAILED / STOPPED
    sold: int                    # so chong manh da ban
    bought: int
    claimed: int                 # so lan nhan thuong
    summary: str


# -- nhan man hinh -----------------------------------------------------------
class Page(str, Enum):
    CITY = "CITY"
    MAP = "MAP"
    RING = "RING"                    # vong nut quanh Trung tam phan phoi
    QUEST = "QUEST"
    REWARD = "REWARD"                # Tich diem can man
    CONGRATS = "CONGRATS"            # Chuc mung, Ngai da nhan duoc
    BUY = "BUY"
    SELL = "SELL"
    SHOP = "SHOP"                    # dung trang nhung chua ro tab (dang hien thong bao de len hai tab)
    SELL_POPUP = "SELL_POPUP"
    CONFIRM = "CONFIRM"              # Xac nhan Mua khong?
    SHOP_POPUP = "SHOP_POPUP"        # bang la che cua hang
    UNKNOWN = "UNKNOWN"


TABS = (Page.BUY, Page.SELL, Page.SHOP)
IN_SHOP = TABS + (Page.SELL_POPUP, Page.CONFIRM, Page.SHOP_POPUP)
_TAB_X = {Page.BUY: .29, Page.SELL: .71}                 # y = .5575 lan chieu rong


def _open_tab(img: np.ndarray) -> Page:
    """Chu cua tab dang mo trang sang (>= 214), tab kia xam (<= 100); co thong bao de len thi ca hai deu toi."""
    w = img.shape[1]
    low = img[int(.53 * w):int(.5875 * w)].min(axis=2)
    buy, sell = (float(np.percentile(low[:, int(a * w):int(b * w)], 99)) for a, b in ((.24, .35), (.65, .76)))
    if buy >= 160 and sell <= 130:
        return Page.BUY
    return Page.SELL if sell >= 160 and buy <= 130 else Page.SHOP


def _appointed(text: ScreenText) -> bool:
    """Bang ban ghi chu do "Si quan nay van dang duoc bo nhiem. Ngai van muon ban...?" thay cho cau hoi thuong."""
    return text.find("si quan nay van dang duoc bo nhiem", (.1, .4, .95, .55), .65) is not None


def classify(img: np.ndarray, text: ScreenText) -> Page:
    f = text.find
    if f("chuc mung ngai da nhan duoc", (.15, .2, .85, .42), .7):
        return Page.CONGRATS
    if f("tich diem can man", (.25, 0, .75, .045), .7):
        return Page.REWARD
    if f("xac nhan mua khong", (.2, .38, .8, .54), .7):
        return Page.CONFIRM
    if f("ngai muon ban bay gio khong", (.1, .4, .9, .55), .7) or _appointed(text):
        return Page.SELL_POPUP
    if f("cua hang quy doi", (.25, 0, .75, .045), .7):
        return _open_tab(img) if _lit(img) else Page.SHOP_POPUP
    if f("hoan thanh co the nhan thuong", (.2, .36, .8, .45), .65) or daily_tab_open(text) \
            or f("nhiem vu", (.3, 0, .7, .045), .75):
        return Page.QUEST
    home = _home_page(img, text)
    if home is not None and home.value == "CITY":
        return Page.RING if find_shop_button(img) else Page.CITY
    return Page.MAP if home is not None else Page.UNKNOWN


def find_shop_button(img: np.ndarray) -> Optional[Point]:
    """Nut "Cua hang quy doi" trong vong nut cua Trung tam phan phoi; nut ben canh la "Tich diem can man"."""
    y0 = int(.15 * img.shape[0])
    tpl = _template("ZCoin/icon_ring_shop")
    score, (x, y) = _match(img[y0:int(.85 * img.shape[0])], tpl)
    return (x + tpl.shape[1] // 2, y0 + y + tpl.shape[0] // 2) if score >= .75 else None


def find_center(img: np.ndarray, threshold: float = .62) -> Optional[Point]:
    """Trung tam phan phoi (san van dong day hang): goc nhin gan sau khi bam the, va goc nhin cua ZONE_05."""
    h, w = img.shape[:2]
    y0 = int(.2 * h)
    area, best = img[y0:int(.8 * h)], (threshold, None)
    for name in ("center_near", "center_zone"):
        base = _template("ZCoin/" + name)
        for scale in (1.0, .93, 1.07, .86):
            tpl = base if scale == 1.0 else cv2.resize(base, None, fx=scale, fy=scale)
            score, (x, y) = _match(area, tpl)
            if score > best[0]:
                best = score, (x + tpl.shape[1] // 2, y0 + y + tpl.shape[0] // 2)
    spot = best[1]
    return spot if spot is None or .08 * w < spot[0] < .84 * w else None       # hai ria la icon cua game


def find_bubble(img: np.ndarray, center: Point) -> Tuple[Optional[str], Optional[Point]]:
    """('chest' | 'coin', tam) cua bong bong tren noc toa nha. Do that: dung >= .86, sai <= .63."""
    x0, y0 = max(0, center[0] - 50), max(0, center[1] - 115)
    area, best = img[y0:max(1, center[1] - 25), x0:center[0] + 50], (.78, None, None)
    for kind in ("chest", "coin"):
        for scale in (1.0, .9, 1.1):
            tpl = cv2.resize(_template("ZCoin/bubble_" + kind), None, fx=scale, fy=scale)
            score, (x, y) = _match(area, tpl)
            if score > best[0]:
                best = score, kind, (x0 + x + tpl.shape[1] // 2, y0 + y + tpl.shape[0] // 2)
    return best[1], best[2]


def lit_rewards(img: np.ndarray) -> List[Point]:
    """Cac moc dang phat sang (nhan duoc) tren thanh diem: sau dong xu roi toi ruong cuoi thanh.

    Quang xanh tim: sang >= .12, da nhan 0. Dong xu truoc ruong: nhan ruong tru 7500 diem va bat dau vong moi, dong xu
    chua nhan cua vong cu co the mat.
    """
    w = img.shape[1]
    hue, sat, val = cv2.split(cv2.cvtColor(img, cv2.COLOR_BGR2HSV))
    aura = (hue >= 110) & (hue <= 130) & (sat >= 100) & (val >= 60)
    spots = [(int((.1925 + .1117 * k) * w), int(.645 * w)) for k in range(6)] + [(int(.915 * w), int(.6275 * w))]
    return [(x, y) for x, y in spots if aura[y - 28:y + 17, x - 22:x + 22].mean() >= .06]


# -- so va dong ho -----------------------------------------------------------
_TIMER = re.compile(r"(?<!\d)(\d{2})\s*[:.;]+\s*(\d{2})\s*[:.;]+\s*(\d{2})(?!\d)")


def read_timer(img: np.ndarray) -> Optional[int]:
    """'Tu dong lam moi:HH:MM:SS' -> giay. OCR hay doc so 0 dau thanh 1 / 3 nen gio qua 8 tieng bi loai."""
    h = img.shape[0]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.int16)
    sharp = cv2.cvtColor(np.clip((gray - 140) * 3, 0, 255).astype(np.uint8), cv2.COLOR_GRAY2BGR)
    tails, hours = Counter(), Counter()
    for source in (img, sharp):
        for left in (.6, .7, .75):
            for top, bottom in ((42, 68), (46, 62)):
                for scale in (2.5, 3, 4, 5):
                    for line, _ in read_text(source, (left, top / h, 1, bottom / h), scale).line_texts():
                        m = _TIMER.search(line.translate(str.maketrans("OoIl|SsJ", "00111553")))
                        if m and int(m.group(2)) < 60 and int(m.group(3)) < 60:
                            tail = int(m.group(2)) * 60 + int(m.group(3))
                            tails[tail] += 1
                            if int(m.group(1)) * 3600 + tail <= REFRESH_S:
                                hours[tail, int(m.group(1))] += 1
    if not tails:
        return None
    tail, votes = tails.most_common(1)[0]
    good = [(n, hour) for (t, hour), n in hours.items() if t == tail]
    if votes < 2 or 2 * votes <= sum(tails.values()) or len(good) != 1:
        return None
    return good[0][1] * 3600 + tail or None


def read_coins(img: np.ndarray) -> Optional[int]:
    """So xu Z canh dong xu goc trai; None neu khong ro (khi do cu thu mua, game se bao thieu)."""
    h, w = img.shape[:2]
    seen: Counter = Counter()
    for scale in (4, 5, 3, 6, 8):
        for line, _ in read_text(img, (46 / w, 162 / h, 116 / w, 186 / h), scale).line_texts():
            m = re.fullmatch(r"\s*([\dOo][\dOo.,]*)\s*([KkMm]?)\s*", line)
            if m is None:
                continue
            raw = re.sub("[Oo]", "0", m.group(1))
            if m.group(2):
                try:
                    value = int(float(raw.replace(",", ".")) * (1000 if m.group(2) in "Kk" else 10 ** 6))
                except ValueError:
                    continue
            else:
                value = int(re.sub("[.,]", "", raw))
            seen[value] += 1
            if seen[value] >= 2:
                return value if len(seen) == 1 else None
    return None


# -- o hang ------------------------------------------------------------------
def rarity(tile: np.ndarray) -> Optional[str]:
    """'blue' | 'purple' | 'orange' theo nen phang cua o vat pham; None khi khong ro.

    Do that (HSV): cam 14/225, tim 147/163, xanh 96/255. Nhan vat che toi 90% o nen dem diem anh dung mau nen.
    """
    if tile.size == 0:
        return None
    hue, sat, val = cv2.split(cv2.cvtColor(tile, cv2.COLOR_BGR2HSV))
    lit = val >= 35
    share = {
        "orange": np.mean(lit & (hue >= 11) & (hue <= 18) & (sat >= 205) & (sat <= 245)),
        "purple": np.mean(lit & (hue >= 143) & (hue <= 152) & (sat >= 140) & (sat <= 185)),
        "blue": np.mean(lit & (hue >= 92) & (hue <= 112) & (sat >= 200)),
    }
    (best, second) = sorted(share, key=share.get, reverse=True)[:2]
    return best if share[best] >= .08 and share[best] >= 3 * share[second] else None


def has_shard_badge(tile: np.ndarray) -> bool:
    """Mieng ghep hinh vang o goc trai tren cua o; `tile` rong hon o 4 diem anh ve moi phia."""
    side = tile.shape[0]
    corner = cv2.cvtColor(tile[:int(.32 * side), :int(.36 * side)], cv2.COLOR_BGR2HSV)
    return corner.size > 0 and float(np.mean(cv2.inRange(corner, (24, 170, 150), (33, 255, 255)) > 0)) >= .25


def _tile(img: np.ndarray, x0: int, y0: int, side: int) -> np.ndarray:
    return img[max(0, y0):y0 + side, max(0, x0):x0 + side]


def cell_tile(img: np.ndarray, button: Point) -> np.ndarray:
    return _tile(img, button[0] - 121, button[1] - 47, 60)


def cell_buttons(img: np.ndarray) -> List[Point]:
    """Nut xanh cua cac o hang ban bang xu Z va thay tron ven, tinh tu dong xu nam ngay tren nut.

    Khong tim theo khoi mau xanh: nen xanh cua manh si quan co luc dinh lien voi nut.
    """
    h, w = img.shape[:2]
    tpl, gold = _template("ZCoin/icon_coin"), _template("BlackMarket/icon_gold")
    top = int(.68 * w)
    scores = cv2.matchTemplate(img[top:], tpl, cv2.TM_CCOEFF_NORMED)
    spots = []
    while True:
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < .7:
            break
        scores[max(0, y - 20):y + 21, max(0, x - 40):x + 41] = 0
        button = (x + 41, top + y + 48)
        icon = img[max(0, top + y - 4):top + y + 30, max(0, x - 6):x + 34]
        if score - _match(icon, gold)[0] >= .25 and button[1] - 84 >= .62 * w and button[1] + 15 <= h \
                and button_color(img, button) == "blue":
            spots.append(button)
    return sorted(spots, key=lambda b: (b[1] // 20, b[0]))


def _shard_name(text: str) -> Optional[str]:
    """'Butterfly manh' -> 'butterfly'; None neu ten khong ket thuc bang 'manh' hoac la Gia cong manh."""
    got = fold(text)
    if len(got) < 6 or SequenceMatcher(None, got[-4:], "manh").ratio() < .75:
        return None
    base = got[:-4]
    return None if SequenceMatcher(None, base, "giacong").ratio() >= .75 else base


def _title_reads(img: np.ndarray, box: Tuple[int, int, int, int], scales=(4, 3, 5, 2.5, 6)) -> Iterator[str]:
    """Cac lan doc ten hang (mot hoac hai dong). Ten nam giua khung `box` theo ca hai chieu: chu doc duoc lech khoi giua la
    da mat mot phan ("ZT. Tifa" doc thanh "Tifa", hoac mat mot dong)."""
    h, w = img.shape[:2]
    for scale in scales:
        lines = read_text(img, (max(0, box[0]) / w, box[1] / h, min(w, box[2]) / w, box[3] / h), scale).line_texts()
        if not lines:
            continue
        x0, y0, x1, y1 = (pick(b[k] for _, b in lines) for k, pick in enumerate((min, min, max, max)))
        if abs(x0 + x1 - box[0] - box[2]) <= 6 and abs(y0 + y1 - box[1] - box[3]) <= 6:
            yield " ".join(t for t, _ in sorted(lines, key=lambda line: line[1][1]))


def _shard_reads(img: np.ndarray, box: Tuple[int, int, int, int]) -> Iterator[str]:
    """Cac lan doc ten si quan (khong dau, khong cach) cua mot manh."""
    return filter(None, map(_shard_name, _title_reads(img, box)))


def read_shard(img: np.ndarray, box: Tuple[int, int, int, int]) -> Optional[str]:
    """Ten khi hai lan doc giong nhau."""
    seen: Counter = Counter()
    for base in _shard_reads(img, box):
        seen[base] += 1
        if seen[base] >= 2:
            return base
    return None


def _name_box(button: Point) -> Tuple[int, int, int, int]:
    return button[0] - 134, button[1] - 82, button[0] + 54, button[1] - 55


@dataclass(frozen=True)
class Shard:
    name: str
    color: str
    price: int
    button: Point


def read_shard_cell(img: np.ndarray, button: Point) -> Optional[Shard]:
    """Manh si quan trong o; None khi co bat ky dieu gi khong ro."""
    color = rarity(cell_tile(img, button))
    if color is None or not _has_badge(img, button):
        return None
    name = read_shard(img, _name_box(button))
    price = _price(img, button)
    return Shard(name, color, price, button) if name and price else None


def may_sell(shard: Optional[Shard], purple: bool) -> bool:
    if shard is None or shard.color not in ("blue", "purple") or shard.color == "purple" and not purple:
        return False
    if closest_officer(shard.name) in load_officers().values():
        return False                                 # si quan cam, du o hien mau khac
    low, high = SELL_PRICE[shard.color]
    return low <= shard.price <= high


def _plain(name: str) -> str:
    return re.sub("[l1]", "i", fold(name))


def _closest(name: str, known: Iterable[str]) -> Optional[str]:
    """Ten giong nhat trong `known`, khi hon han ten thu hai; None neu khong ro."""
    got = _plain(name)
    ranked = sorted(((SequenceMatcher(None, _plain(n), got).ratio(), n) for n in known
                     if abs(len(_plain(n)) - len(got)) <= 1), reverse=True)
    if not ranked or ranked[0][0] < .8 or len(ranked) > 1 and ranked[0][0] - ranked[1][0] < .05:
        return None
    return ranked[0][1]


def _agreed(found: Iterable[Optional[str]]) -> Optional[str]:
    """It nhat hai lan doc ra cung mot ten va khong lan nao ra ten khac."""
    votes = Counter(filter(None, found))
    return next(iter(votes)) if len(votes) == 1 and sum(votes.values()) >= 2 else None


def closest_officer(name: str) -> Optional[str]:
    """So voi TAT CA si quan da biet: "F. Medici" / "I. Medici", "Tifa" / "ZT. Tifa" chi khac dau ten."""
    return _closest(name, known_officers())


def read_officer(img: np.ndarray, button: Point) -> Optional[str]:
    return _agreed(map(closest_officer, _shard_reads(img, _name_box(button))))


def closest_equipment(title: str) -> Optional[str]:
    """Thiet bi trong z_equipment.json ung voi ten tren o hang (ca chu "manh" neu co).

    So voi ca si quan va hang khac da biet. Ten dai hon mot chu ("... I") hay khac chu so la mon khac.
    """
    equipment = set(load_equipment().values())
    taken = {_plain(n) for n in equipment}
    officers = {f"{n}{tail}" for n in known_officers() for tail in ("", " mảnh")}
    others = {n for n in OTHER_GOODS if _plain(n) not in taken}
    best = _closest(title, equipment | officers | others)
    if best not in equipment or best in officers:
        return None
    got, want = _plain(title), _plain(best)
    digits = [re.sub(r"\D", "", fold(n)) for n in (title, best)]
    if len(got) > len(want) and got.startswith(want) or digits[1] and digits[0] != digits[1]:
        return None
    return best


def read_equipment(img: np.ndarray, button: Point) -> Optional[str]:
    x, y = button
    return _agreed(map(closest_equipment, _title_reads(img, (x - 134, y - 84, x + 54, y - 53))))


# -- hai bang nho ------------------------------------------------------------
@dataclass(frozen=True)
class SellPopup:
    button: Point
    maximum: Point               # nut "Toi da"
    at_max: bool
    officer: bool                # mo ta ghi ro la manh si quan
    name: Optional[str]
    color: Optional[str]
    total: Optional[int]
    appointed: bool = False      # si quan dang giu chuc vu: game hoi lai truoc khi ban


def _sell_button_row(img: np.ndarray) -> Optional[int]:
    """y cua nut "Ban": dai xanh cao 25-40 ngay duoi giua man hinh (dong xu nam sat tren nut nen khong tim theo khoi)."""
    h, w = img.shape[:2]
    top = h // 2 + 70
    hsv = cv2.cvtColor(img[top:h // 2 + 150, w // 2 - 58:w // 2 + 58], cv2.COLOR_BGR2HSV)
    rows = np.r_[0, (np.mean(cv2.inRange(hsv, (95, 70, 75), (120, 255, 255)) > 0, axis=1) >= .75).astype(int), 0]
    edges = np.flatnonzero(np.diff(rows))
    runs = [(a, b) for a, b in zip(edges[::2], edges[1::2]) if 25 <= b - a <= 40]
    return top + int(runs[0][0] + runs[0][1]) // 2 if len(runs) == 1 else None


def read_sell_popup(img: np.ndarray, text: ScreenText) -> Optional[SellPopup]:
    h, w = img.shape[:2]
    y = _sell_button_row(img)
    if y is None:
        return None
    x = w // 2
    row = cv2.cvtColor(img[y - 67:y - 51, x - 128:x + 66], cv2.COLOR_BGR2HSV)
    red = ((row[..., 0] < 8) | (row[..., 0] > 172)) & (row[..., 1] > 150) & (row[..., 2] > 90)
    columns = np.flatnonzero(red.sum(axis=0) >= 5)
    officer = text.find("manh si quan co the dung de ghep", (.2, (y - 180) / h, 1, (y - 125) / h), .7) is not None
    return SellPopup((x, y), (x + 131, y - 59), columns.size > 0 and float(columns.mean()) >= 170, officer,
                     read_shard(img, (x - 100, y - 245, x + 100, y - 215)), rarity(_tile(img, x - 158, y - 198, 50)),
                     _read_number(img, (x - 10, y - 44, x + 66, y - 20)), _appointed(text))


def confirm_button(img: np.ndarray) -> Tuple[Optional[Point], Optional[int]]:
    """(tam nut, gia) cua popup "Xac nhan Mua khong?"; (None, None) khi khong chac do la xu Z."""
    h, w = img.shape[:2]
    for x, y, bw, bh in green_buttons(img):
        if not (.45 * h < y + bh / 2 < .62 * h and abs(x + bw / 2 - w / 2) < .08 * w and bw >= .27 * w):
            continue
        icon = img[y - 3:y + bh + 3, x:x + int(.42 * bw)]
        coin = _match(icon, _template("ZCoin/icon_coin_popup"))[0]
        gold = max(_match(icon, cv2.resize(_template("BlackMarket/icon_gold"), None, fx=s, fy=s))[0]
                   for s in (1.0, 1.15, 1.3))
        if coin < .7 or gold > .5 or coin - gold < .25:
            return None, None
        price = _read_number(img, (x + int(.36 * bw), y, x + int(.85 * bw), y + bh))
        return ((x + bw // 2, y + bh // 2), price) if price else (None, None)
    return None, None


@dataclass(frozen=True)
class Offer:
    label: str                   # khoa de khong thu lai mai mot mon
    price: int
    button: Point
    minutes: int = 0
    title: str = ""              # ten co dau, cho cau tom tat


class _Lost(Exception):
    """Khong di tiep an toan duoc; thong diep la ly do (tieng Viet)."""


class ZCoinShop(DailyJob):
    TAG = "ZCoinShop"
    LOG_FOLDER = "z_coin_shop"

    def __init__(self, adapter, config: Optional[dict] = None, ledger: Optional[ZCoinLedger] = None, *,
                 go_to_start: Optional[Callable[[], object]] = None, **kwargs):
        kwargs.setdefault("max_runtime_s", 600.0)
        super().__init__(adapter, **kwargs)
        config = config or {}
        self.ledger, self.go_to_start = ledger, go_to_start
        self.clock = ledger.clock if ledger is not None else time.time
        self.sell_purple = ticked(config, "z_sell_purple")
        known = load_officers()
        self.officers = [known[i] for i in names(config, "z_orange_officers") if i in known] \
            if ticked(config, "z_buy_orange") else []
        known = load_equipment()
        self.equipment = [known[i] for i in names(config, "z_equipment") if i in known] \
            if ticked(config, "z_buy_equipment") else []
        self.sold = self.bought = self.claimed = 0
        self.kept: List[str] = []        # manh tim cua si quan dang duoc bo nhiem: khong ban (manh xanh van ban)
        self.too_dear: Dict[str, Tuple[Offer, int]] = {}     # mon da tich dang ban nhung thieu xu -> (mon, so xu luc do)
        self._tried: Counter = Counter()
        self.coins: Optional[int] = None
        self.refresh_at: Optional[float] = None
        self._timer_reads = 0
        self._reward_visits = 0
        self._deadline = float("inf")
        self._img: Optional[np.ndarray] = None
        self._text: Optional[ScreenText] = None
        self._page = Page.UNKNOWN
        self._in_shop = False

    # -- chay ------------------------------------------------------------
    def run(self) -> ZCoinResult:
        """Bat dau o thanh pho hoac ban do; ket thuc co gang o thanh pho."""
        self._deadline = time.monotonic() + self.max_runtime_s
        status, why = "FAILED", ""
        try:
            self._enter()
            self._sell()
            self._buy()
            status = "DONE" if self.sold or self.bought or self.claimed else "NONE"
            if self.ledger is not None:
                self.ledger.mark_visit(self.refresh_at, self.coins)
        except (Stopped, InterruptedError):
            status, why = "STOPPED", "người dùng dừng task"
        except _Lost as exc:
            why = str(exc)
        except Exception as exc:                      # man hinh hong / mat ket noi: khong lam hong ca ke hoach
            self._log(f"Loi {type(exc).__name__}: {exc}")
            why = "lỗi khi thao tác"
        if status != "STOPPED":
            try:
                if status == "FAILED" and self.ledger is not None:
                    self.ledger.note_failure()
                self._deadline = time.monotonic() + 60
                self._to_city()
            except (Stopped, InterruptedError):
                pass
            except Exception as exc:
                self._log(f"Khong ve duoc thanh pho: {type(exc).__name__}")
        counts = f"nhận thưởng {self.claimed} lần, bán {self.sold} chồng mảnh, mua {self.bought}"
        summary = {"DONE": f"Xu Z: {counts}", "NONE": "Xu Z: không có gì để nhận, bán hoặc mua"}.get(
            status, f"Xu Z chưa xong ({why}): {counts}")
        if self.kept:
            summary += f"; giữ lại {len(self.kept)} chồng mảnh tím của sĩ quan đang bổ nhiệm"
        for offer, coins in self.too_dear.values():
            summary += f"; {offer.title} đang bán nhưng thiếu xu (giá {offer.price}, có {coins})"
        self._log(f"{status}: nhan {self.claimed}, ban {self.sold}, mua {self.bought}, con {self.coins} xu")
        return ZCoinResult(status, self.sold, self.bought, self.claimed, summary)

    # -- nhin va bam -----------------------------------------------------
    def _look(self):
        self._check_stop()
        if time.monotonic() > self._deadline:
            raise _Lost("hết thời gian")
        img, text = super()._look()
        self._img, self._text = img, text
        self._page = classify(img, text) if text is not None else Page.UNKNOWN
        if self._page in IN_SHOP:
            self._in_shop = True
        elif self._page != Page.UNKNOWN:
            self._in_shop = False
        return img, text

    def _refuse(self, point: Point) -> Optional[str]:
        """Ly do khong duoc bam; None = duoc. Xet lai tren anh vua chup, khong tin noi goi."""
        img = self._img
        x, y = int(point[0]), int(point[1])
        if self._page == Page.REWARD:                # trang nay con nut "Chuyen tiep" va muc "Nap"
            return None if _near((x, y), lit_rewards(img)) else "khong phai moc thuong dang sang"
        if self._page == Page.CONGRATS:
            return "bang qua chi dong bang ESC"
        if not self._in_shop or img is None:
            return None
        w = img.shape[1]
        if self._page == Page.CONFIRM:
            spot, _ = confirm_button(img)
            return None if spot is not None and _near(spot, [(x, y)]) else "popup khong chac la xu Z"
        if self._page == Page.SELL_POPUP:
            popup = read_sell_popup(img, self._text)
            if popup is None or not popup.officer or popup.color not in self._sellable():
                return "khong chac la manh si quan duoc phep ban"
            return None if _near(popup.button, [(x, y)]) or _near(popup.maximum, [(x, y)]) else "khong phai nut Ban"
        if self._page not in TABS:
            return f"dang o man {self._page.value}"
        if y < .51 * w:                              # nua tren trang, trong do co nut Lam moi (vang)
            return "vung nut Lam moi"
        if y < .62 * w:
            return None                              # hang tab
        if self._page == Page.SHOP:
            return "chua ro dang o tab nao"
        if not _near((x, y), cell_buttons(img)):
            return "khong phai nut cua mot o hang bang xu Z"
        if self._page == Page.SELL and rarity(cell_tile(img, (x, y))) not in self._sellable():
            return "mau cua manh khong duoc phep ban"
        if self._page == Page.BUY:
            button = next(b for b in cell_buttons(img) if _near((x, y), [b]))
            if not (orange_offer(img, button, self.officers) or equipment_offer(img, button, self.equipment)
                    or speedup_offer(img, button)):
                return "mon nay khong duoc phep mua"
        return None

    def _sellable(self) -> Tuple[str, ...]:
        return ("blue", "purple") if self.sell_purple else ("blue",)

    def _tap(self, point: Point, why: str) -> None:
        reason = self._refuse(point)
        if reason:
            self._log(f"CHAN TAP {tuple(point)} {why}: {reason}")
            return
        super()._tap(point, why)

    def _close(self, why: str) -> None:
        """Mot lan ESC cho man dang mo, roi doi no bien mat: ESC thua se roi khoi cua hang hoac hien bang Thoat game."""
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

    # -- di toi cua hang -------------------------------------------------
    def _to_city(self) -> bool:
        """ESC chi tu man da biet la khong phai thanh pho; man la thi cho, roi thoi."""
        unknown = 0
        for _ in range(16):
            self._look()
            page = self._page
            if page in (Page.CITY, Page.RING):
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
        """Luot dau trong ngay vao qua the nhiem vu; the mat sau khi lam xong nen cac luot sau di thang tren ban do."""
        self._look()
        if self._page in IN_SHOP:
            return
        first = self.ledger is None or self.ledger.first_today()
        for way in ((self._by_card, self._by_city) if first else (self._by_city, self._by_card)):
            if way():
                return
        raise self._lost("no_entry", "không mở được Cửa hàng quy đổi")

    def _by_card(self) -> bool:
        outcome = self.open_card(CARD_TITLE)
        self._log(f"The nhiem vu: {outcome.value}")
        if outcome != CardOutcome.OPENED:
            return False
        self._wait(2.0)
        return self._center_to_shop(centered=True)

    def _by_city(self) -> bool:
        if not self._to_city():
            return False
        if self._page != Page.RING and find_center(self._img) is None:
            if self.go_to_start is None:
                return False
            self._log("Keo man hinh toi Trung tam phan phoi")
            if not self.go_to_start():
                self._log("Khong toi duoc khu Trung tam phan phoi")
        return self._center_to_shop()

    def _center_to_shop(self, centered: bool = False) -> bool:
        """Thanh pho dang thay Trung tam phan phoi -> nhan thuong neu co ruong -> mo Cua hang quy doi."""
        center_taps = ring_taps = misses = adverts = 0
        for _ in range(20):
            img, _ = self._look()
            if self._page in IN_SHOP:
                return True
            if self._page in (Page.REWARD, Page.CONGRATS):
                self._claim_reward()
                continue
            if self._page == Page.RING:
                if ring_taps < 3:
                    ring_taps += 1
                    self._tap(find_shop_button(img), "Cua hang quy doi")
                    self._wait(1.0)
                    continue
                misses += 1
            elif self._page == Page.CITY:
                spot = find_center(img)
                bubble, at = find_bubble(img, spot) if spot is not None else (None, None)
                if bubble == "chest" and self._reward_visits < 2:
                    self._reward_visits += 1
                    self._tap(at, "ruong thuong xu Z")
                    self._wait(1.0)
                    continue
                if bubble == "coin" and center_taps < 2:
                    center_taps += 1
                    self._tap(at, "dong xu: cua hang vua lam moi")
                    self._wait(1.0)
                    continue
                if spot is None and centered and misses >= 2 and not center_taps:    # game vua dua toa nha vao giua
                    spot = int(.4925 * img.shape[1]), int(.432 * img.shape[0])
                if spot is not None and center_taps < 3:
                    center_taps += 1
                    self._tap(spot, "Trung tam phan phoi")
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
        self._save(self._img, "center_not_opened")
        return False

    def _claim_reward(self) -> None:
        """Trang Tich diem can man: bam moc dang sang, ESC bang Chuc mung, toi khi het sang; roi ve lai thanh pho.

        Bam mot dong xu la nhan het cac dong dang sang; nhan ruong xong thi cac dong xu sang lai.
        """
        taps = quiet = 0
        for _ in range(30):
            img, _ = self._look()
            if self._page == Page.CONGRATS:
                self.claimed += 1
                self._close("dong bang Chuc mung")
                continue
            if self._page not in (Page.REWARD, Page.UNKNOWN):
                return
            lit = lit_rewards(img) if self._page == Page.REWARD else []
            if lit and taps < 8:
                taps, quiet = taps + 1, 0
                self._tap(lit[0], "nhan thuong xu Z")
                continue
            quiet += 1
            if quiet >= 3:                           # quang sang nhap nhay: nhin lai vai lan
                break
            self._wait(.7)
        if self._page == Page.REWARD:
            self._close("roi trang Tich diem can man")

    # -- trong cua hang --------------------------------------------------
    def _tab(self, tab: Page) -> np.ndarray:
        """Ve dung tab (mo tab neu can); tra ve anh moi nhat."""
        taps = odd = 0
        for _ in range(30):
            img, _ = self._look()                    # truyen thanh he thong nam tren hang tab, khong che gi can bam
            page = self._page
            if page == tab:
                self._read_header(img)
                return img
            if page in (Page.CITY, Page.MAP, Page.RING, Page.QUEST, Page.REWARD):
                raise self._lost("left_shop", "cửa hàng bị đóng giữa chừng")
            if page in (Page.BUY, Page.SELL):
                if taps >= 5:
                    break
                taps += 1
                w = img.shape[1]
                self._tap((int(_TAB_X[tab] * w), int(.5575 * w)), f"tab {tab.value}")
            elif page in (Page.CONFIRM, Page.SELL_POPUP):
                self._close(f"dong {page.value}")
            else:                                    # SHOP: thong bao vai giay roi tat
                odd += 1
                if page == Page.SHOP_POPUP and odd == 4:
                    self._save(img, "shop_popup")
                    self._close("dong bang la trong cua hang")
                elif odd >= 10:
                    break
                else:
                    self._wait(1.0)
        raise self._lost(f"stuck_{tab.value}", "gặp màn hình lạ trong cửa hàng")

    def _read_header(self, img: np.ndarray) -> None:
        coins = read_coins(img)
        if coins is not None:
            self.coins = coins
        if self.refresh_at is None and self._timer_reads < 4:
            self._timer_reads += 1
            left = read_timer(img)
            if left is not None:
                self.refresh_at = self.clock() + left
                self._log(f"Lam moi sau {left // 3600}:{left % 3600 // 60:02d}:{left % 60:02d}")

    def _scroll(self, down: bool = True) -> bool:
        """Keo danh sach ba hang; False khi khong nhuc nhich (het danh sach)."""
        before = self._img
        h, w = before.shape[:2]
        low, high = (w // 2, int(.92 * h)), (w // 2, int(.92 * h) - 300)
        self._swipe(*((low, high) if down else (high, low)), "keo danh sach", 900)
        after, _ = self._look()
        if self._page not in TABS or after.shape != before.shape:
            return False
        top = int(.64 * w)
        return float(cv2.absdiff(before[top:], after[top:]).mean()) > 3

    def _sweep(self, tab: Page, pick: Callable[[np.ndarray], object], act: Callable[[object], None]) -> None:
        """Lam het moi o `pick` chon duoc, tu dau den cuoi danh sach."""
        scrolls = 0
        for _ in range(40):
            img = self._tab(tab)
            found = pick(img)
            if found is not None:
                act(found)
                continue
            # Danh sach chi dai hon man hinh khi hang thu nam (tinh ca nut xam) lo ra o day.
            if scrolls < 8 and (scrolls or _row_at_bottom(img)) and self._scroll():
                scrolls += 1
                continue
            break
        for _ in range(scrolls + 1 if scrolls else 0):
            self._tab(tab)
            if not self._scroll(down=False):
                break

    def _sell(self) -> None:
        tried: Counter = Counter()

        def pick(img):
            for button in cell_buttons(img):
                if rarity(cell_tile(img, button)) not in self._sellable():
                    continue                         # manh cam va hang khac: khong can doc ten
                shard = read_shard_cell(img, button)
                if may_sell(shard, self.sell_purple) and tried[shard.name] < 2 and shard.name not in self.kept:
                    tried[shard.name] += 1
                    return shard
            return None

        self._sweep(Page.SELL, pick, self._sell_one)

    def _sell_one(self, shard: Shard) -> None:
        self._tap(shard.button, f"Ban {shard.name} ({shard.color}, {shard.price} xu)")
        popup, presses = None, 0
        for _ in range(8):
            img, text = self._look()
            if self._page == Page.SELL_POPUP:
                popup = read_sell_popup(img, text)
                if popup is not None and popup.appointed and shard.color != "blue":
                    self._log(f"{shard.name} dang duoc bo nhiem: giu lai, khong ban")
                    self.kept.append(shard.name)
                    self._close("dong bang ban")
                    return
                if popup is not None and self._popup_ok(shard, popup):
                    # Bam "Toi da" hai lan van chi mot manh: chong chi co dung mot manh.
                    if popup.at_max or presses >= 2 and popup.total == shard.price:
                        break
                    presses += 1
                    self._tap(popup.maximum, "Toi da")
            self._wait(.6)
        else:
            self._log(f"Bang ban khong khop {shard.name}: khong ban")
            self._save(self._img, "sell_refused")
            if self._page == Page.SELL_POPUP:
                self._close("dong bang ban")
            return
        self._tap(popup.button, f"Ban ca chong {shard.name}, nhan {popup.total} xu")
        for _ in range(6):
            _, text = self._look()
            if self._page in TABS and (text.find("doi thanh cong", (.2, .24, .8, .31), .65) or self._page == Page.SELL):
                self.sold += 1
                return
            self._wait(.6)
        self._log("Da bam Ban nhung bang khong dong")

    @staticmethod
    def _popup_ok(shard: Shard, popup: SellPopup) -> bool:
        """Bang phai la dung manh vua chon, dung mau, mo ta ghi manh si quan, tong tien chia het cho gia."""
        return popup.officer and popup.color == shard.color and popup.name is not None \
            and SequenceMatcher(None, popup.name, shard.name).ratio() >= .8 \
            and popup.total is not None and popup.total % shard.price == 0

    def _buy(self) -> None:
        """Manh cam da tich > thiet bi da tich > tang toc; moi bac mua thu du xu, thieu xu thi xuong bac sau."""
        def sweep(read: Callable[[np.ndarray, Point], Optional[Offer]]) -> None:
            def pick(img) -> Optional[Offer]:
                offers = [o for o in (read(img, b) for b in cell_buttons(img)) if o is not None]
                for offer in offers:
                    if offer.title and not self._can_pay(offer) and offer.label not in self.too_dear:
                        self.too_dear[offer.label] = offer, self.coins
                        self._log(f"Thieu xu cho {offer.label}: gia {offer.price}, co {self.coins}")
                offers = [o for o in offers if self._tried[o.label] < 2 and self._can_pay(o)]
                if not offers:
                    return None
                best = min(offers, key=lambda o: (o.price / max(o.minutes, 1), o.price))    # nhieu phut nhat cho moi xu
                self._tried[best.label] += 1
                return best
            self._sweep(Page.BUY, pick, self._buy_one)

        if self.officers:
            sweep(lambda img, button: orange_offer(img, button, self.officers))
        if self.equipment:
            sweep(lambda img, button: equipment_offer(img, button, self.equipment))
        sweep(speedup_offer)

    def _can_pay(self, offer: Offer) -> bool:
        return self.coins is None or offer.price <= self.coins

    def _buy_one(self, offer: Offer) -> None:
        self._tap(offer.button, f"Mua {offer.label} gia {offer.price} xu")
        for _ in range(4):
            _, text = self._look()
            if self._page == Page.CONFIRM:
                break
            if text is not None and text.find("khong du xu z", (.2, .24, .8, .31), .65):
                self._log(f"Khong du xu cho {offer.label} ({offer.price})")
                self.coins = min(offer.price - 1, self.coins or 10 ** 9)
                return
            self._wait(.6)
        else:
            self._log(f"Khong co popup cho {offer.label}")
            return
        for _ in range(3):
            if self._page != Page.CONFIRM:
                return
            spot, price = confirm_button(self._img)
            if spot is not None and price == offer.price:
                break
            self._wait(.6)
            self._look()
        else:
            self._log(f"Popup khong chac la {offer.price} xu Z: dong, khong mua")
            self._save(self._img, "confirm_refused")
            if self._page == Page.CONFIRM:
                self._close("dong popup xac nhan")
            return
        self._tap(spot, f"Xac nhan {price} xu")
        for _ in range(6):
            img, text = self._look()
            if self._page in TABS and (button_color(img, offer.button) == "gray"
                                       or text.find("da mua", (.2, .24, .8, .31), .65)):
                self.bought += 1
                self._tried[offer.label] = 0         # con hang (nut van xanh) va con xu thi mua tiep
                return
            self._wait(.6)
        self._log("Da xac nhan nhung o hang khong xam")


# -- ba bac hang duoc mua; None = khong phai, hoac khong chac -----------------
def _has_badge(img: np.ndarray, button: Point) -> bool:
    return has_shard_badge(_tile(img, button[0] - 125, button[1] - 51, 68))


def _price(img: np.ndarray, button: Point) -> Optional[int]:
    x, y = button
    return _read_number(img, (x - 12, y - 49, x + 56, y - 26))


def orange_offer(img: np.ndarray, button: Point, officers: Sequence[str]) -> Optional[Offer]:
    """Manh cam cua dung nhung si quan da tich."""
    if not officers or rarity(cell_tile(img, button)) != "orange" or not _has_badge(img, button):
        return None
    officer = read_officer(img, button)
    price = _price(img, button) if officer in officers else None
    return Offer(f"manh cam {fold(officer)}", price, button, title=f"mảnh {officer}") if price else None


def equipment_offer(img: np.ndarray, button: Point, equipment: Sequence[str]) -> Optional[Offer]:
    """Thiet bi da tich, o co hay khong co hinh manh ghep."""
    name = read_equipment(img, button) if equipment else None
    price = _price(img, button) if name in equipment else None
    return Offer(f"thiet bi {fold(name)}", price, button, title=name) if price else None


def speedup_offer(img: np.ndarray, button: Point) -> Optional[Offer]:
    """Tang toc tong hop / xay dung; loai khac (nghien cuu, chieu mo, chua tri...) bi loai theo ten."""
    if _has_badge(img, button):
        return None
    x, y = button
    item = read_name(img, (max(0, x - 126), y - 84, min(img.shape[1], x + 62), y - 53))
    price = _price(img, button) if item.kind in SPEEDUPS and item.minutes else None
    return Offer(f"{item.kind} {item.minutes}p", price, button, item.minutes) if price else None


def _row_at_bottom(img: np.ndarray) -> bool:
    """Con hang hoa trong 90 diem anh cuoi (bieu tuong xu Z cua hang thu nam)."""
    return _match(img[img.shape[0] - 90:], _template("ZCoin/icon_coin"))[0] >= .7


def _near(point: Point, others: Sequence[Point]) -> bool:
    return any(abs(point[0] - x) < 25 and abs(point[1] - y) < 12 for x, y in others)
