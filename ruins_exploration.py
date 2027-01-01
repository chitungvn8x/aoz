"""ruins_exploration - Tham do phe tich (trong Nhiem vu hang ngay): 5 khu, moi khu 2 luot moi ngay.

Moi luot gui 100% quan, doi quan ve (theo thanh "Cong ..." goc tren trai ban do) roi mo lai khu de biet thang / thua.
Khong bao gio dung hay mua xang. Dac ta: docs/plans/tham-do-phe-tich.md
"""
from __future__ import annotations

import os
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from enum import Enum
from typing import Callable, Dict, Iterable, List, NamedTuple, Optional, Tuple

import cv2
import numpy as np

from daily_job import CardOutcome, DailyJob, Stopped, button_color, daily_tab_open, on_home, read_int
from elite_monster import Point, find_set_out, game_day
from fleet_tracker import FleetTracker
from screen_text import ScreenText, fold, parse_duration, read_text

_HERE = os.path.dirname(os.path.abspath(__file__))
CARD = "tham do phe tich"
MAX_ATTEMPTS = 2                 # so lan vao lam trong ngay khi chua xong
MAX_MARCHES = 10
FUEL_PER_TURN = 5

# Toa do tren anh rong 400
ZONES: Dict[str, Tuple[str, str, int, int]] = {      # khoa: (tim chu, ten hien thi, x, y tieu de o)
    "cu_dan": ("khu cu dan", "Khu cư dân", 103, 128),
    "khoa_hoc": ("khu khoa hoc", "Khu khoa học", 298, 128),
    "thi_chinh": ("khu thi chinh", "Khu thị chính", 103, 315),
    "cong_nghiep": ("khu cong nghiep", "Khu công nghiệp", 298, 315),
    "quan_su": ("khu quan su", "Khu quân sự", 103, 502),
}
TIER_NAMES = ("zombie lang thang", "tieu doi zombie", "zombie tinh anh", "tap doan zombie", "zombie lanh chua",
              "quan doan zombie", "zombie ba chu", "sao huyet zombie", "zombie hoang gia", "de quoc zombie")
ROW_PITCH = 131                  # khoang cach hai hang tang
BUTTON_X = 340
SINGLE_DY, UPPER_DY, LOWER_DY = 62, 41, 83           # tam nut so voi dong ten tang
BACK_ARROW = (25, 17)
LABEL_TO_EXPLORE = -178          # nut "Tham do" cua vong menu so voi nhan "Thanh pho hoang tan"


# -- so nho ------------------------------------------------------------------
class RuinsLedger:
    """Theo tai khoan: da xong hom nay chua, da thu may lan, va ket qua tung khu (giu qua ngay)."""

    PREFIX = "ruins_exploration:"

    def __init__(self, storage, account_id: str, clock: Callable[[], float] = time.time):
        self._storage, self._key, self._clock = storage, f"{self.PREFIX}{account_id}", clock

    def _load(self) -> dict:
        data = self._storage.load_raw_setting(self._key)
        return dict(data) if isinstance(data, dict) else {}

    def _today(self) -> str:
        return game_day(self._clock())

    def _attempts(self, data: dict) -> int:
        return int(data.get("attempts") or 0) if data.get("attempt_day") == self._today() else 0

    def is_done(self) -> bool:
        data = self._load()
        return data.get("done") == self._today() or self._attempts(data) >= MAX_ATTEMPTS

    def mark_done(self) -> None:
        self._storage.save_raw_setting(self._key, {**self._load(), "done": self._today()})

    def note_attempt(self, step: int = 1) -> None:
        data = self._load()
        data.update(attempts=max(0, self._attempts(data) + step), attempt_day=self._today())
        self._storage.save_raw_setting(self._key, data)

    def recalled_today(self) -> bool:
        return self._load().get("recall_day") == self._today()

    def note_recall(self) -> None:
        self._storage.save_raw_setting(self._key, {**self._load(), "recall_day": self._today()})

    def zone(self, key: str) -> dict:
        saved = (self._load().get("zones") or {}).get(key) or {}
        return {"won": 0, "lost": None, "lost_power": None, **saved}

    def set_zone(self, key: str, **values) -> None:
        data = self._load()
        zones = dict(data.get("zones") or {})
        zones[key] = {**self.zone(key), **values}
        self._storage.save_raw_setting(self._key, {**data, "zones": zones})


class _Memory:
    """Kho tam khi chay khong co kho cua App."""

    def __init__(self):
        self._data: dict = {}

    def load_raw_setting(self, key, default=None):
        return self._data.get(key, default)

    def save_raw_setting(self, key, value) -> None:
        self._data[key] = value


# -- nhan dien man hinh --------------------------------------------------------
class Page(str, Enum):
    MAP = "MAP"                  # ban do hoac thanh pho, khong co gi che
    RING = "RING"                # vong menu cua phe tich tren ban do
    ZONES = "ZONES"              # 5 khu
    TIERS = "TIERS"              # cac tang cua mot khu
    FORMATION = "FORMATION"
    LOADING = "LOADING"          # da vao trang nhung noi dung chua hien
    POPUP = "POPUP"              # Cap phon vinh gia tang
    RESIDENTS_FULL = "RESIDENTS_FULL"   # hoi "Da dat gioi han cu dan toi da ... Tiep tuc tan cong khong?"
    QUEST = "QUEST"              # bang nhiem vu hoac the nhiem vu
    UNKNOWN = "UNKNOWN"


def classify(text: ScreenText) -> Page:
    """Popup nam tren cung duoc xet truoc."""
    f = text.find
    if f("cap phon vinh gia tang", (.2, .39, .8, .48), .68) \
            or f("tham do phe tich thanh pho thu nhan cu dan", (.1, .62, .9, .72), .65):
        return Page.POPUP
    if f("da dat gioi han cu dan toi da", (.05, .60, .60, .72), .72) and find_continue(text):
        return Page.RESIDENTS_FULL
    if f("thanh pho hoang tan", (.2, 0, .8, .05), .72):
        return Page.FORMATION if f("tat ca", (.05, .10, .35, .20), .75) else Page.LOADING
    if f("tham do thanh pho", (.2, 0, .8, .05), .72):
        if f("hom nay con", (.2, .2, .8, .28), .7):
            return Page.TIERS
        return Page.ZONES if len(find_tiles(text)) >= 2 else Page.LOADING
    if daily_tab_open(text) or f("nhiem vu hang ngay", (.1, .05, .5, .1), .7) \
            or f("hoan thanh co the nhan thuong", (.2, .36, .8, .45), .65):
        return Page.QUEST
    if find_ring(text):
        return Page.RING
    return Page.MAP if on_home(text) else Page.UNKNOWN


def find_continue(text: ScreenText) -> Optional[Point]:
    """Nut xanh duong "Tiep tuc tham do" cua bang cu dan day (nut xanh la phia tren la mua them cho o: khong bam)."""
    hit = text.find("tiep tuc tham do", (.5, .72, .95, .83), .72)
    return hit.center if hit else None


def find_ring(text: ScreenText) -> Optional[Point]:
    """Nhan "Thanh pho hoang tan" duoi phe tich (thong bao xuat quan cung co cum nay nhung nam phia tren)."""
    hit = text.find("thanh pho hoang tan", (.3, .45, .7, .60), .7)
    return hit.center if hit else None


def find_tiles(text: ScreenText) -> Dict[str, Point]:
    """Tieu de cac khu doc duoc (khu khoa bi xich che nen thuong khong doc duoc)."""
    w, h = text.width, text.height
    out = {}
    for key, (phrase, _, x, y) in ZONES.items():
        hit = text.find(phrase, ((x - 45) / w, (y - 60) / h, (x + 45) / w, (y + 60) / h), .75)
        if hit:
            out[key] = hit.center
    return out


_LOCK: Optional[np.ndarray] = None


def is_locked(img: np.ndarray, title: Point) -> bool:
    """O khoa mau xam to o nua duoi o."""
    global _LOCK
    if _LOCK is None:
        _LOCK = cv2.imread(os.path.join(_HERE, "patterns", "Ruins", "lock.png"))
        if _LOCK is None:
            raise FileNotFoundError("patterns/Ruins/lock.png")
    x, y = title
    area = img[max(0, y + 60):y + 140, max(0, x - 45):x + 45]
    if area.shape[0] < _LOCK.shape[0] or area.shape[1] < _LOCK.shape[1]:
        return False
    return float(cv2.minMaxLoc(cv2.matchTemplate(area, _LOCK, cv2.TM_CCOEFF_NORMED))[1]) >= .6


def all_locked(img: np.ndarray) -> bool:
    """Tai khoan moi: ca 5 khu deu khoa (som nhat la Lv.8), xich che het tieu de nen trang trong nhu dang tai."""
    return all(is_locked(img, (x, y)) for _, _, x, y in ZONES.values())


def tile_positions(text: ScreenText) -> Dict[str, Point]:
    """Vi tri ca 5 khu, suy tu cac tieu de doc duoc (trang co the cuon vai pixel)."""
    found = find_tiles(text)
    if not found:
        return {}
    shift = int(np.median([found[k][1] - ZONES[k][3] for k in found]))
    return {k: (x, y + shift) for k, (_, _, x, y) in ZONES.items()}


# -- doc so --------------------------------------------------------------------
def _views(img: np.ndarray, crop) -> Iterable[ScreenText]:
    h, w = img.shape[:2]
    part = img[int(crop[1] * h):int(crop[3] * h), int(crop[0] * w):int(crop[2] * w)]
    if part.size == 0:
        return
    # Kenh sang nhat: chu do (thieu xang co the hien mau do) van ro tren nen toi.
    bright = cv2.cvtColor(part.max(axis=2), cv2.COLOR_GRAY2BGR)
    for source, scale in ((part, 3), (part, 4), (part, 5), (bright, 4), (bright, 3)):
        yield read_text(source, None, scale)


def _agreed(img: np.ndarray, crop, parse: Callable[[str], object]):
    """Gia tri doc giong nhau o hai lan doc khac ti le; None neu khong chac."""
    seen: Counter = Counter()
    for text in _views(img, crop):
        for value in {v for v in (parse(line) for line, _ in text.line_texts()) if v is not None}:
            seen[value] += 1
            if seen[value] >= 2:
                return value
    return None


def _parse_ratio(line: str) -> Optional[Tuple[int, int]]:
    m = re.fullmatch(r"\D{0,3}(\d{1,3})\s*/\s*(\d{1,4})", re.sub("[Oo]", "0", re.sub("[Il|]", "1", line)).strip())
    return (int(m.group(1)), int(m.group(2))) if m else None


@dataclass
class Formation:
    own: Optional[int]
    fuel: Optional[Tuple[int, int]]      # (can, dang co)
    percent: Optional[int]
    travel: Optional[int]                # giay di mot chieu


def read_formation(img: np.ndarray) -> Formation:
    h = img.shape[0]
    bottom = lambda y0, y1: (1 - y0 / h, 1 - y1 / h)     # thanh duoi bam theo day man hinh
    top = lambda y0, y1: (y0 / h, y1 / h)                # hai o nay bam theo dinh
    p, f, b = top(41, 65), top(65, 87), bottom(76, 40)
    return Formation(
        own=_agreed(img, (.6, p[0], .9, p[1]), read_int),
        fuel=_agreed(img, (.6, f[0], .9, f[1]), _parse_ratio),
        percent=_agreed(img, (.2, b[0], .5, b[1]), read_int),
        travel=_agreed(img, (.68, b[0], .95, b[1]), parse_duration))


def find_slider_knob(img: np.ndarray) -> Optional[Point]:
    """Nut tron do cua thanh keo % quan o day man hinh."""
    h = img.shape[0]
    y0 = h - 48
    hsv = cv2.cvtColor(img[y0:h - 14, 35:235], cv2.COLOR_BGR2HSV)
    red = ((hsv[..., 0] < 10) | (hsv[..., 0] > 170)) & (hsv[..., 1] > 130) & (hsv[..., 2] > 90)
    ys, xs = np.nonzero(red)
    return (35 + int(np.median(xs)), y0 + int(np.median(ys))) if len(xs) >= 60 else None


class RowState(str, Enum):
    WON = "WON"                  # hai nut
    NEXT = "NEXT"                # nut lam: tang ke tiep
    LOCKED = "LOCKED"            # mot nut xam


@dataclass
class TierRow:
    tier: int
    y: int                       # dong ten tang
    state: RowState
    enemy: Optional[int] = None

    def button(self, turns: int = 1) -> Point:
        if self.state != RowState.WON:
            return BUTTON_X, self.y + SINGLE_DY
        return BUTTON_X, self.y + (LOWER_DY if turns == 2 else UPPER_DY)


@dataclass
class TierView:
    left: Optional[int]          # luot con lai; None = chua chac
    rows: List[TierRow] = field(default_factory=list)

    def row(self, tier: int) -> Optional[TierRow]:
        return next((r for r in self.rows if r.tier == tier), None)

    def same(self, other: Optional["TierView"]) -> bool:
        return other is not None and self.left == other.left and len(self.rows) == len(other.rows) and all(
            a.tier == b.tier and a.state == b.state and abs(a.y - b.y) <= 3 for a, b in zip(self.rows, other.rows))


def _tier_of(line: str) -> Optional[int]:
    got = fold(re.sub(r"^\W*\d+\s*", "", line))
    scores = sorted(((SequenceMatcher(None, fold(n), got).ratio(), i + 1) for i, n in enumerate(TIER_NAMES)),
                    reverse=True)
    return scores[0][1] if scores[0][0] >= .75 and scores[0][0] - scores[1][0] >= .08 else None


def _lit(img: np.ndarray, y: int) -> bool:
    patch = img[y - 3:y + 4, BUTTON_X - 36:BUTTON_X + 36]
    return patch.size > 0 and float(np.median(patch.max(axis=2))) >= 75


def read_left(img: np.ndarray) -> Optional[int]:
    def parse(line: str) -> Optional[int]:
        m = re.search(r"([\dIlOo])\s*/\s*2\s*$", line)
        n = int(re.sub("[Il]", "1", re.sub("[Oo]", "0", m.group(1)))) if m else None
        return n if n is not None and n <= 2 else None
    h = img.shape[0]
    return _agreed(img, (.25, 180 / h, .75, 212 / h), parse)


def read_tiers(img: np.ndarray, text: ScreenText, powers: bool = True) -> TierView:
    """Ten tang cho biet so tang, cac hang cach deu nhau nen mot hai dong OCR hut khong sao."""
    h, w = img.shape[:2]
    bases = []
    for line, box in text.line_texts():
        tier = _tier_of(line) if box[0] < .15 * w and box[1] > .25 * h else None
        if tier:
            bases.append((box[1] + box[3]) / 2 - ROW_PITCH * tier)
    groups = [[b for b in bases if abs(b - a) <= 8] for a in bases]
    best = max(groups, key=len, default=[])
    if len(best) < 2:
        return TierView(None)
    base = float(np.median(best))
    rows, colors = [], []
    for tier in range(1, len(TIER_NAMES) + 1):
        y = round(base + ROW_PITCH * tier)
        if y < 225 or y + 106 > h:
            continue
        ends = _lit(img, y + 32), _lit(img, y + 92)
        if all(ends):
            state = RowState.WON
            colors.append((button_color(img, (BUTTON_X, y + UPPER_DY)), button_color(img, (BUTTON_X, y + LOWER_DY))))
        elif not any(ends) and _lit(img, y + 50):
            color = button_color(img, (BUTTON_X, y + SINGLE_DY))
            if color not in ("blue", "gray"):
                return TierView(None)
            state = RowState.NEXT if color == "blue" else RowState.LOCKED
        else:
            return TierView(None)            # trang dang cuon / chua ve xong
        rows.append(TierRow(tier, y, state))
    left = read_left(img)
    # Mau nut phai khop voi so luot.
    want = {("green", "green"): 2, ("green", "gray"): 1, ("gray", "gray"): 0}
    by_color = {want.get(c) for c in colors}
    blue = any(r.state == RowState.NEXT for r in rows)
    if by_color:
        shown = by_color.pop() if len(by_color) == 1 else None
        left = shown if shown is not None and left in (None, shown) else None
    if left is None or (blue and left == 0) or (not colors and left > 0 and not blue):
        left = None
    if powers:
        for row in rows:
            if row.state != RowState.LOCKED:
                row.enemy = _agreed(img, (.6, (row.y - 13) / h, .9, (row.y + 14) / h), read_int)
        for lower, upper in zip(rows, rows[1:]):     # tang tren luon manh hon: hut mot chu so se lo ra o day
            if lower.enemy and upper.enemy and upper.enemy <= lower.enemy:
                lower.enemy = upper.enemy = None
    return TierView(left, rows)


# -- thanh hanh quan -------------------------------------------------------------
class March(NamedTuple):
    returning: Optional[bool]
    seconds: Optional[int]


@dataclass
class MarchView:
    attacks: List[March]         # cac thanh "Cong ..."
    others: int                  # thu thap...
    folded: bool                 # co dong "n Nhieu hon"
    hidden: bool                 # thong bao he thong che danh sach


class _NoReader:
    @staticmethod
    def readtext(*_, **__):
        return []


_TRACKER: Optional[FleetTracker] = None
_GUNS: List[np.ndarray] = []


def read_marches(img: np.ndarray) -> MarchView:
    """Thanh hanh quan goc tren trai. Icon hai khau sung = Cong (do duoc >= .73, xe thu thap <= .30)."""
    global _TRACKER, _GUNS
    if _TRACKER is None:
        folder = os.path.join(_HERE, "patterns", "Monster")
        _GUNS = [t for t in (cv2.imread(os.path.join(folder, "march_guns_icon.png")),) if t is not None]
        if not _GUNS:
            raise FileNotFoundError("patterns/Monster/march_guns_icon.png")
        _TRACKER = FleetTracker(pattern_dir=folder, ocr_reader=_NoReader())
    attacks, others = [], 0
    rows = FleetTracker._find_bar_rows(img)
    for y0, y1 in rows:
        icon = img[max(0, y0 - 6):y1 + 6, 0:42]
        if max(float(cv2.minMaxLoc(cv2.matchTemplate(icon, t, cv2.TM_CCOEFF_NORMED))[1]) for t in _GUNS) < .5:
            others += 1
            continue
        bar = img[y0:y1, 38:134]
        dark = cv2.cvtColor(255 - bar.min(axis=2), cv2.COLOR_GRAY2BGR)      # chu trang tren nen xanh la
        dark = cv2.copyMakeBorder(dark, 10, 10, 20, 20, cv2.BORDER_REPLICATE)
        lines = [line for line, _ in read_text(dark, None, 4).line_texts()]
        words = fold(" ".join(lines))
        returning = True if re.search("qua|uay", words) else False if re.search("tr[ei]?n|duo", words) else None
        seconds = next((s for s in map(parse_duration, lines) if s is not None), None)
        attacks.append(March(returning, seconds))
    return MarchView(attacks, others, _TRACKER.detect_more_fleets(img, len(rows)) > 0,
                     FleetTracker.find_broadcast_close(img) is not None)


# -- chon tang -------------------------------------------------------------------
class Plan(NamedTuple):
    tier: int
    turns: int
    new: bool                    # tang lam, chua tung thang


def choose(rows: List[TierRow], left: int, own: Optional[int], ratio: float, record: dict) -> Optional[Plan]:
    """own = None: chua biet luc chien quan minh; man doi hinh se kiem tra lai bang chinh ham nay."""
    if left <= 0:
        return None

    def fits(row: TierRow) -> bool:
        return row.enemy is not None and (own is None or row.enemy <= ratio * own)

    for row in rows:
        if row.state != RowState.NEXT or not fits(row):
            continue
        if record.get("lost") == row.tier and own is not None:
            before = record.get("lost_power")
            if not before or own * 100 < before * 110:
                continue
        return Plan(row.tier, 1, True)
    for row in sorted(rows, key=lambda r: -r.tier):
        if row.state == RowState.WON and fits(row):
            return Plan(row.tier, 2 if left >= 2 else 1, False)
    return None


# -- chay --------------------------------------------------------------------------
@dataclass
class RuinsResult:
    done: bool
    marches: int
    summary: str


class _End(Exception):
    def __init__(self, done: bool, summary: str):
        super().__init__(summary)
        self.done, self.summary = done, summary


class _FleetsOut(Exception):
    """Het dao quan xuat chinh: xe thu thap dang o ngoai ma ky nang trieu hoi con hoi."""


def find_go_anyway(text: ScreenText) -> Optional[Point]:
    """Nut "Kien quyet xuat phat" cua bang "Nhac nho chien luc" (quan dich qua manh)."""
    if not text.find("quan dich qua manh e rang kho co the chien thang", (.1, .15, .9, .32), .7):
        return None
    hit = text.find("kien quyet xuat phat", (.25, .65, .75, .80), .7)
    return hit.center if hit else None


def fleets_out(img: np.ndarray) -> bool:
    """Hop thoai "Tat ca dao quan xuat chinh da dat gioi han" sau khi bam Xuat phat."""
    return any(read_text(img, (0, .42, 1, .52), scale).find("dao quan xuat chinh da dat gioi han", threshold=.7)
               for scale in (2.5, 3.5))


class RuinsExploration(DailyJob):
    TAG = "Ruins"
    LOG_FOLDER = "ruins_exploration"

    def __init__(self, adapter, ledger: Optional[RuinsLedger] = None, max_power_ratio: float = 1.5,
                 max_runtime_s: float = 2700.0, clock: Callable[[], float] = time.monotonic,
                 call_home: Optional[Callable[[], object]] = None, **kwargs):
        super().__init__(adapter, max_runtime_s=max_runtime_s, **kwargs)
        self.ledger = ledger if ledger is not None else RuinsLedger(_Memory(), "")
        self.ratio, self.clock = float(max_power_ratio), clock
        self.call_home = call_home                   # goi xe ve thanh, chay mot lan khi biet chac co tang de danh
        self.marches = 0
        self._deadline = 0.0
        self._own: Optional[int] = None              # luc chien o man doi hinh gan nhat
        self._fuel: Optional[int] = None             # xang doc o man doi hinh gan nhat
        self._pending: Optional[Tuple[str, Plan, int, int, bool]] = None    # khu, tang, quan gui, luot truoc, thay di
        self._foreign = 0                            # so thanh Cong khong phai cua phe tich
        self._ruins: Optional[Point] = None
        self._incomplete: List[str] = []
        self._notes: Dict[str, str] = {}
        self._last_img = None
        self._entered = False

    def run(self) -> RuinsResult:
        """Bat dau tu thanh pho hoac ban do; ket thuc co gang ve lai mot trong hai."""
        self._deadline = self.clock() + self.max_runtime_s
        try:
            self._enter()
            self.ledger.note_attempt()
            self._entered = True
            for key in ZONES:
                self._play_zone(key)
            done = not self._incomplete
            reason = "xong các khu" if done else "chưa xong: " + "; ".join(self._incomplete)
        except _FleetsOut:
            done, reason = False, "tất cả đội xe đang ở ngoài, để lượt sau"
            if self._entered:
                self.ledger.note_attempt(-1)         # chua danh gi: khong tinh la mot lan thu
        except _End as end:
            done, reason = end.done, end.summary
        except Stopped:
            done, reason = False, "người dùng dừng task"
            if self._entered:
                self.ledger.note_attempt(-1)         # nguoi dung bam dung: khong tinh la mot lan thu
        if done:
            self.ledger.mark_done()
        if not self.should_stop():
            try:
                self.leave()
            except Stopped:
                pass
        notes = "; ".join(f"{ZONES[k][1]} {note}" for k, note in self._notes.items())
        summary = f"Thăm dò phế tích: {reason}. Đã gửi {self.marches} chuyến" + (f". {notes}" if notes else "")
        self._log(f"{'XONG' if done else 'CHUA XONG'}: {self.marches} chuyen, {fold_words(reason)}")
        return RuinsResult(done, self.marches, summary)

    # -- nhin man hinh -----------------------------------------------------------
    def _page(self, img, text) -> Page:
        page = classify(text) if text else Page.UNKNOWN
        return Page.UNKNOWN if page == Page.MAP and not self._menu_lit(img) else page

    def _look(self):
        """Nhan "Thanh pho hoang tan" hay bi sot khi doc ca anh (nut Tham do dang nhap nhay): doc rieng dai do."""
        img, text = super()._look()
        if img is not None and text is not None and classify(text) in (Page.UNKNOWN, Page.MAP):
            label = read_text(img, (.25, .46, .75, .60), 3.5)
            if find_ring(label):
                text.lines.extend(label.lines)
        return img, text

    def _see(self):
        """Mot lan nhin; bang Cap phon vinh thi ESC tung cai (co the xep chong) roi nhin lai."""
        full = 0
        while True:
            self._check_stop()
            if self.clock() > self._deadline:
                raise _End(False, "hết thời gian cho phép")
            img, text = self._look()
            page = self._page(img, text)
            self._last_img = img
            if page == Page.RESIDENTS_FULL and full < 3:
                full += 1                   # bang co the con dang mo: cho roi lay vi tri nut cua lan nhin sau
                self._wait(.8)
                img, text = self._look()
                if self._page(img, text) == Page.RESIDENTS_FULL:
                    self._tap(find_continue(text), "cu dan da day: Tiep tuc tham do")
                    self._wait(1.0)
                continue
            if page != Page.POPUP:
                return img, text, page
            # Nhin lai mot lan: ESC khi bang dang tu dong lai se mo hop thoai thoat game.
            self._wait(.8)
            if self._page(*self._look()) == Page.POPUP:
                self._esc("dong bang Cap phon vinh gia tang")

    def _await(self, wanted, seconds: float):
        """(img, text, page) cua trang can cho; het gio thi tra ve trang cuoi cung nhin thay."""
        until = self.clock() + seconds
        while True:
            seen = self._see()
            if seen[2] in wanted or self.clock() >= until:
                return seen
            self._wait(.8)

    def _fail(self, name: str, summary: str) -> None:
        self._save(self._last_img, name)
        raise _End(False, summary)

    # -- vao phe tich ------------------------------------------------------------
    def _enter(self) -> None:
        """Qua the nhiem vu, toi trang 5 khu."""
        outcome = self.open_card(CARD)
        if outcome == CardOutcome.FAILED:
            self._see()                      # co the bi bang Cap phon vinh chan
            outcome = self.open_card(CARD)
        if outcome == CardOutcome.NO_BUTTON:
            raise _End(True, "thẻ nhiệm vụ không còn nút Tiếp tục")
        if outcome == CardOutcome.NOT_FOUND:
            raise _End(False, "không thấy thẻ Thăm dò phế tích")
        if outcome != CardOutcome.OPENED:
            raise _End(False, "không vào được bảng nhiệm vụ")
        page = self._await({Page.RING}, 15)[2]
        if page == Page.MAP:
            self._tap(self._ruins_point(), "phe tich")
            page = self._await({Page.RING}, 5)[2]
        if page != Page.RING or not self._tap_explore():
            self._fail("ruins_not_opened", "không mở được phế tích")

    def _ruins_point(self) -> Point:
        if self._ruins:
            return self._ruins
        h, w = self._last_img.shape[:2]
        return int(.51 * w), int(.46 * h)

    def _tap_explore(self) -> bool:
        for _ in range(2):
            # Co khung hinh khong doc duoc nhan du vong nut van mo (Farm_Phone_05 2027-01-01): nhin them vai lan.
            img, text, page = self._await({Page.RING, Page.ZONES}, 4)
            if page == Page.ZONES:
                return True
            if page != Page.RING:
                return False
            x, y = find_ring(text)
            self._ruins = (x + 4, y - 55)
            marches = read_marches(img)
            if not marches.hidden:
                self._foreign = len(marches.attacks)
            self._tap((x, y + LABEL_TO_EXPLORE), "Tham do")
            img, _, page = self._await({Page.ZONES}, 10)
            if page == Page.ZONES:
                return True
            if page == Page.LOADING and all_locked(img):
                self._esc("ca 5 khu deu khoa")
                raise _End(True, "các khu đều chưa mở khóa, thành phố còn thấp cấp")
        return False

    def _reopen(self) -> None:
        """Quan da ve: ban do van dung cho cu nen bam lai phe tich; khong duoc thi di qua the nhiem vu."""
        for _ in range(2):
            page = self._see()[2]
            if page == Page.ZONES:
                return
            if page == Page.MAP:
                self._tap(self._ruins_point(), "phe tich")
                page = self._await({Page.RING}, 4)[2]
            if page == Page.RING and self._tap_explore():
                return
        self._log("Khong mo lai duoc phe tich tren ban do: vao lai qua Nhiem vu")
        if self._see()[2] not in (Page.MAP, Page.RING):
            self.leave()
        self._enter()

    # -- mot khu -----------------------------------------------------------------
    def _play_zone(self, key: str) -> None:
        name = key.replace("_", " ")
        view = self._open_zone(key)
        visits = sent = 0
        while view is not None:
            self._learn(key, view)
            record = self.ledger.zone(key)
            self._log(f"{name}: con {view.left} luot; " + ", ".join(
                f"T{r.tier} {r.state.value} {r.enemy or '?'}" for r in view.rows if r.state != RowState.LOCKED)
                + f"; quan minh {self._own or '?'}; ti le {self.ratio}")
            if view.left == 0:
                self._notes.setdefault(key, "hết lượt")
                break
            plan = self._choose(view, record)
            if plan is None:
                self._log(f"{name}: khong co tang nao vua suc, bo qua khu")
                self._notes[key] = "bỏ qua (không có tầng vừa sức)"
                if any(r.state != RowState.LOCKED and r.enemy is None for r in view.rows) \
                        or all(r.state == RowState.LOCKED for r in view.rows):
                    self._save(self._last_img, f"unread_{key}")
                    self._incomplete.append(f"{ZONES[key][1]} không đọc rõ")
                break
            if self.call_home is not None:
                self._bring_home()
                view = self._open_zone(key)
                if view is None:
                    self._fail("zone_not_reopened", "không mở lại được khu sau khi thu quân")
                continue
            visits += 1
            if visits > 8 or sent >= 4 or self.marches >= MAX_MARCHES:
                self._incomplete.append(f"{ZONES[key][1]} thử quá nhiều lần")
                break
            row = view.row(plan.tier)
            self._log(f"{name}: chon tang {plan.tier} ({'thu tang moi' if plan.new else 'da thang'}), "
                      f"{plan.turns} luot, quai {row.enemy}")
            self._tap(row.button(plan.turns), f"Tham do tang {plan.tier} x{plan.turns}")
            if self._await({Page.FORMATION}, 8)[2] != Page.FORMATION:
                self._fail("formation_not_opened", "không mở được màn hình đội hình")
            army = self._army()
            self._own, self._fuel = army.own, army.fuel[1]
            self._log(f"Doi hinh: quan minh {army.own}, xang {army.fuel[0]}/{army.fuel[1]}, di {army.travel}s")
            if self._choose(view, record) != plan:
                self._log(f"Tang {plan.tier} x{plan.turns} khong dat (xang {army.fuel[1]}, quai {row.enemy}, quan {army.own}, thua truoc "
                          f"{record['lost']} voi {record['lost_power']}): quay lai chon tang khac")
                view = self._back_to_tiers(key)
                continue
            if army.fuel[1] < army.fuel[0]:
                self._save(self._last_img, "out_of_fuel")
                raise _End(True, f"hết xăng (cần {army.fuel[0]}, còn {army.fuel[1]})")
            started, seen = self._send(army)
            sent += 1
            self._pending = (key, plan, army.own, view.left, seen)
            self._wait_home(started, army.travel)
            self._reopen()
            view = self._open_zone(key)
            if view is None:
                self._fail("zone_not_reopened", "không mở lại được khu sau khi quân về")
        if self._see()[2] == Page.TIERS:
            self._back({Page.ZONES})
        if self._see()[2] in (Page.MAP, Page.RING):
            self._reopen()

    def _bring_home(self) -> None:
        """Ra ban do goi xe thu thap ve de danh bang toan bo quan; khong goi duoc thi van danh."""
        hook, self.call_home = self.call_home, None
        self.leave()
        self._check_stop()
        try:
            hook()
        except Exception as exc:
            self._log(f"Loi khi thu quan: {type(exc).__name__}: {fold_words(str(exc))}")
        self._reopen()

    def _choose(self, view: TierView, record: dict) -> Optional[Plan]:
        """Con du xang cho dung mot luot thi danh mot luot thay vi hai."""
        plan = choose(view.rows, view.left, self._own, self.ratio, record)
        if plan and plan.turns == 2 and self._fuel is not None and FUEL_PER_TURN <= self._fuel < 2 * FUEL_PER_TURN:
            return plan._replace(turns=1)
        return plan

    def _open_zone(self, key: str) -> Optional[TierView]:
        """Mo mot khu tu trang 5 khu; None = khoa hoac khong mo duoc."""
        for _ in range(2):
            img, text, page = self._await({Page.ZONES}, 8)
            if page != Page.ZONES:
                self._fail("zones_lost", "không thấy trang 5 khu")
            x, y = tile_positions(text)[key]
            if is_locked(img, (x, y)):
                self._log(f"{key}: dang khoa, bo qua")
                self._notes[key] = "chưa mở khóa"
                return None
            self._tap((x, y + 80), f"khu {key}")
            if self._await({Page.TIERS}, 6)[2] == Page.TIERS:
                return self._stable_tiers()
        self._save(self._last_img, f"zone_{key}")
        self._incomplete.append(f"{ZONES[key][1]} không mở được")
        return None

    def _stable_tiers(self) -> TierView:
        """Danh sach tu cuon khi mo: can hai lan nhin giong nhau; so nao chua ro thi doc them vai lan."""
        previous: Optional[TierView] = None
        best: Optional[TierView] = None
        extra = 0
        for _ in range(14):
            img, text, page = self._see()
            view = read_tiers(img, text) if page == Page.TIERS else TierView(None)
            if view.left is not None and view.same(previous):
                for row, old in zip(view.rows, previous.rows):
                    if row.enemy is None:
                        row.enemy = old.enemy
                best = view
                if extra >= 2 or view.left == 0 or all(r.enemy for r in view.rows if r.state != RowState.LOCKED):
                    return view
                extra += 1
            previous = view
            self._wait(.6)
        if best is None:
            self._fail("tiers_unread", "không đọc được danh sách tầng")
        return best

    def _learn(self, key: str, view: TierView) -> None:
        """Ghi tang cao nhat da thang, va ket qua cua chuyen vua di."""
        won = max((r.tier for r in view.rows if r.state == RowState.WON), default=0)
        record = self.ledger.zone(key)
        if won > record["won"]:
            self.ledger.set_zone(key, won=won)
        if record["lost"] is not None and won >= record["lost"]:
            self.ledger.set_zone(key, lost=None, lost_power=None)
        if self._pending is None or self._pending[0] != key:
            return
        _, plan, own, before, seen = self._pending
        self._pending = None
        if view.left >= before and not seen:
            self._fail("march_not_counted", "đã bấm Xuất phát nhưng lượt không giảm")
        if not plan.new:
            self._notes[key] = f"đánh lại tầng {plan.tier}"
            return
        row = view.row(plan.tier)
        if row is None and view.rows and plan.tier > view.rows[-1].tier:
            self._log(f"{key}: khong thay tang {plan.tier} de biet ket qua")
        elif row is None or row.state == RowState.WON:
            self._log(f"{key}: THANG tang {plan.tier} (quan {own})")
            self.ledger.set_zone(key, won=max(won, plan.tier), lost=None, lost_power=None)
            self._notes[key] = f"thắng tầng {plan.tier}"
        else:
            self._log(f"{key}: THUA tang {plan.tier} voi quan {own}")
            self._save(self._last_img, f"lost_{key}_{plan.tier}")
            self.ledger.set_zone(key, lost=plan.tier, lost_power=own)
            self._notes[key] = f"thua tầng {plan.tier}"

    def _back(self, wanted) -> Page:
        """ESC lui mot trang; trang khong doi thi bam mui ten goc tren trai."""
        page = self._see()[2]
        if page in wanted or page in (Page.MAP, Page.RING):
            return page
        self._esc(f"lui tu {page.value}")
        now = self._await(set(wanted) | {Page.MAP, Page.RING}, 4)[2]
        if now == page:
            self._tap(BACK_ARROW, "mui ten lui")
            now = self._await(set(wanted) | {Page.MAP, Page.RING}, 4)[2]
        if now not in wanted and now not in (Page.MAP, Page.RING):
            self._fail("back_failed", "không lùi được về trang trước")
        return now

    def _back_to_tiers(self, key: str) -> TierView:
        page = self._back({Page.TIERS, Page.ZONES})
        if page in (Page.MAP, Page.RING):
            self._reopen()
            page = Page.ZONES
        view = self._stable_tiers() if page == Page.TIERS else self._open_zone(key)
        if view is None:
            self._fail("zone_not_reopened", "không mở lại được khu")
        return view

    # -- xuat quan ----------------------------------------------------------------
    def _army(self) -> Formation:
        """Doc man doi hinh, bao dam 100% quan. Man nay mo ra o 1% roi moi dien quan."""
        drags = partial = empty = 0
        for _ in range(16):
            img, _, page = self._see()
            army = read_formation(img) if page == Page.FORMATION else Formation(None, None, None, None)
            if army.own and army.fuel and army.percent == 100:
                if army.fuel[1] >= army.fuel[0]:
                    return army
                again = read_formation(self._see()[0])       # het xang la bo ca ngay: doc lai cho chac
                if again.fuel == army.fuel:
                    return army
                continue
            if army.own == 0:
                empty += 1
                if empty >= 4:
                    self._fail("no_army", "không còn quân để gửi")
            partial = partial + 1 if army.percent is not None and army.percent < 100 else 0
            if partial >= 3 and drags < 3:
                knob = find_slider_knob(img)
                if knob:
                    self._swipe(knob, (222, knob[1]), f"keo quan tu {army.percent}% len 100%")
                    drags += 1
                    partial = 0
                    continue
            self._wait(.8)
        self._fail("formation_unread", "không đọc rõ màn hình đội hình hoặc không chọn được 100% quân")

    def _send(self, army: Formation) -> Tuple[float, bool]:
        """(luc xuat phat, co thay thanh Cong hay khong)."""
        started, unknown, taps, warned = self.clock(), 0, 0, 0
        for _ in range(20):
            img, text, page = self._see()
            if page == Page.FORMATION:
                spot = find_set_out(img)
                if spot and taps < 3:
                    started = self.clock()
                    self._tap(spot, f"Xuat phat (xang {army.fuel[0]}/{army.fuel[1]})")
                    taps += 1
                    continue
            elif page in (Page.MAP, Page.RING) and taps:
                self.marches += 1
                for _ in range(4):
                    marches = read_marches(img)
                    if len(marches.attacks) > self._foreign:
                        return started, True
                    self._wait(1.0)
                    img = self._see()[0]
                self._log("Chua thay thanh Cong: van cho du thoi gian roi kiem tra so luot")
                return started, False
            elif page == Page.UNKNOWN:
                if fleets_out(img):
                    self._esc("dong bang het dao quan")      # hai nut dan toi VIP va Xuong xe: khong bam
                    raise _FleetsOut()
                go = find_go_anyway(text) if text else None
                if go and warned < 3:
                    # Tang nay da qua choose() (dich khong manh hon ti le cho phep) nen van di.
                    warned += 1
                    started = self.clock()
                    self._tap(go, "Kien quyet xuat phat (dich manh hon, trong ti le cho phep)")
                    continue
                unknown += 1
                if unknown >= 4:
                    self._leave_unknown()
            self._wait(.8)
        self._fail("not_sent", "bấm Xuất phát nhưng không ra bản đồ")

    def _leave_unknown(self) -> None:
        """Cua so la sau Xuat phat (co the bao thieu xang): luu anh, chi ESC khi chac khong phai ban do."""
        self._save(self._last_img, "after_set_out")
        for _ in range(3):
            if self._see()[2] != Page.UNKNOWN:
                break
            self._esc("dong cua so la")
        raise _End(False, "gặp cửa sổ lạ sau khi bấm Xuất phát (đã lưu ảnh)")

    def _wait_home(self, started: float, one_way: Optional[int]) -> None:
        """Het thanh Cong o hai lan nhin lien tiep VA da qua khoang hai lan thoi gian di."""
        missing = unknown = 0
        ever = False
        self._log(f"Cho quan ve (di mot chieu {one_way or '?'}s)")
        while True:
            img, _, page = self._see()
            now = self.clock() - started
            left: Optional[float] = None
            if page in (Page.MAP, Page.RING):
                unknown = 0
                view = read_marches(img)
                if view.hidden:
                    missing = 0
                elif len(view.attacks) > self._foreign:
                    missing, ever = 0, True
                    timed = [m for m in view.attacks if m.seconds is not None]
                    if len(view.attacks) == 1 and timed:
                        march = timed[0]
                        if one_way is None and march.returning is False:
                            one_way = round(now) + march.seconds
                        left = march.seconds + (one_way or 0 if march.returning is False else 0)
                    self._log(f"Cong: {view.attacks}, da di {now:.0f}s")
                else:
                    missing += 1
                    enough = 2 * one_way - 5 if one_way else (20 if ever else 180)
                    if view.folded:          # thanh Cong co the nam trong dong "n Nhieu hon"
                        enough += 50
                    if missing >= 2 and now >= enough:
                        self._foreign = len(view.attacks)
                        self._log(f"Quan da ve sau {now:.0f}s")
                        return
                    left = enough - now if now < enough else None
            else:
                missing = 0
                unknown += page == Page.UNKNOWN
                if unknown == 4:
                    self._save(img, "waiting_unknown")
                    self._clear_unknown()
            if now > 2 * (one_way or 120) + 180:
                self._fail("army_not_home", "chờ quá lâu mà quân chưa về")
            self._wait(min(20.0, max(2.0, left / 2)) if left is not None else 2.0)

    # -- ra ------------------------------------------------------------------------
    def leave(self) -> None:
        """Ve ban do. ESC chi bam khi nhan ra trang: ESC tren ban do mo bang Thoat game."""
        unknown, previous, same = 0, None, 0
        for _ in range(16):
            if self.should_stop():
                return
            img, text = self._look()
            page = self._page(img, text)
            if page in (Page.MAP, Page.RING):
                return
            if page in (Page.UNKNOWN, Page.LOADING):
                unknown += 1
                if unknown >= 5:
                    return                   # man la: de bo phuc hoi cua App xu ly
                self._wait(1.0)
                continue
            same = same + 1 if page == previous else 0
            previous = page
            if same == 2 and page in (Page.ZONES, Page.TIERS, Page.FORMATION):
                self._tap(BACK_ARROW, "mui ten lui")
            elif page == Page.RESIDENTS_FULL and not same % 2 and (cancel := text.find("huy", (.2, .72, .45, .83), .75)):
                self._tap(cancel.center, "cu dan da day: Huy")
            else:
                self._esc(f"roi {page.value}")


def fold_words(text: str) -> str:
    """Bo dau de ghi log ASCII."""
    return " ".join(fold(word) for word in text.split())
