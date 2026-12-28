"""officer_training - Boi duong si quan bang the kinh nghiem (viec con cua Nhiem vu hang ngay).

The nhiem vu -> Trung tam chi huy -> Si quan -> tab loai si quan -> dung si quan trong cai dat -> "+" -> chon so the
3000 / 1000 / 500 -> "Xac nhan" mau xanh la. Moi ngay cua game mot lan, tong khong bao gio vuot so da cai.

Chi bam: tab, o si quan da so huu, nut "+" cua thanh kinh nghiem, dau +/- trong bang "Nang cap" va "Xac nhan".
Khong bam mui ten thang sao, cung khong bam vao hinh the (the het hang mo trang nguon goc / mua).

Toa do theo anh rong 400 da cat vien den: bang "Nang cap" nam giua man hinh, dai si quan bam theo day man hinh.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from enum import Enum
from typing import Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

from daily_job import CardOutcome, DailyJob, Stopped, add_failure, button_color, close_advert, failed_enough, on_home
from elite_monster import Point, game_day
from roi_adapter import get_viewport_insets
from screen_text import ScreenText, fold, read_text

_HERE = os.path.dirname(os.path.abspath(__file__))
CARD = "boi duong si quan"
VALUES = (3000, 1000, 500)               # the kinh nghiem, uu tien the lon
STEP, DEFAULT_AMOUNT = 500, 1000
TAB_X = (81, 141, 199, 258, 317)         # nam tab loai si quan, y = 25
CARD_PITCH = 83.3                        # dai si quan: khoang cach hai o
MINUS_X, PLUS_X, COUNT_X, STOCK_X = 106, 307, 349, 56
CONFIRM = (346, 26)                      # nut Xac nhan: x, do lech so voi giua man hinh


# -- danh sach si quan ----------------------------------------------------------
def load_officers(path: Optional[str] = None) -> dict:
    """{"types": [{id, name, tab?}], "officers": [{id, name, type}]}; tab = vi tri 1..5 neu da biet."""
    try:
        with open(path or os.path.join(_HERE, "officers.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        return {"types": list(data.get("types") or []), "officers": list(data.get("officers") or [])}
    except (OSError, ValueError, AttributeError):
        return {"types": [], "officers": []}


def wanted_amount(config: dict) -> int:
    """So kinh nghiem moi ngay, lam tron xuong boi so cua 500; 0 = cai dat sai."""
    try:
        value = config.get("officer_exp_per_day")
        amount = int(float(DEFAULT_AMOUNT if value in (None, "") else value))
    except (TypeError, ValueError, OverflowError):
        return 0
    return max(0, amount) // STEP * STEP


def plan_cards(amount: int, stock: Dict[int, Optional[int]]) -> Dict[int, int]:
    """The lon truoc. Gia tri nay chia het cho gia tri kia nen day cung la tong lon nhat khong vuot `amount`.
    Loai khong doc duoc so luong (None) coi nhu con nhieu: nut "+" xam se chan lai."""
    plan: Dict[int, int] = {}
    left = amount
    for value in sorted(stock, reverse=True):
        have = stock[value]
        plan[value] = left // value if have is None else min(have, left // value)
        left -= plan[value] * value
    return plan


# -- so nho theo tai khoan ---------------------------------------------------
class OfficerTrainingLedger:
    """Ngay da boi duong xong, va lan bam "Xac nhan" chua kip kiem tra (App tat giua chung)."""

    PREFIX = "officer_training:"

    def __init__(self, storage, account_id: str, clock: Callable[[], float] = time.time):
        self._storage, self._key, self._clock = storage, f"{self.PREFIX}{account_id}", clock

    def _load(self) -> dict:
        data = self._storage.load_raw_setting(self._key)
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _signature(config: dict) -> str:
        return "|".join(str(config.get(k)) for k in ("officer_type", "officer_name", "officer_exp_per_day"))

    def is_due(self, config: dict) -> bool:
        data, now = self._load(), self._clock()
        if data.get("done_day") == game_day(now):
            return False
        # Sua cai dat xong thi duoc thu lai ngay trong ngay.
        return not (failed_enough(data, now) and data.get("fail_config") == self._signature(config))

    def note_failure(self, config: dict) -> None:
        data = self._load()
        if data.get("fail_config") != self._signature(config):
            data = {k: v for k, v in data.items() if k not in ("fails", "fail_day")}
        self._storage.save_raw_setting(self._key, {**add_failure(data, self._clock()),
                                                   "fail_config": self._signature(config)})

    def note_pressing(self, plan: Dict[int, int], stock: Dict[int, Optional[int]]) -> None:
        """Ghi TRUOC khi bam Xac nhan. Khoa JSON la chuoi."""
        self._storage.save_raw_setting(self._key, {**self._load(), "pending": {
            "day": game_day(self._clock()), "plan": {str(v): n for v, n in plan.items()},
            "stock": {str(v): n for v, n in stock.items()}}})

    def pending(self) -> Optional[Tuple[Dict[int, int], Dict[int, Optional[int]]]]:
        """(so the da chon, so the truoc khi bam) cua lan bam trong hom nay chua biet ket qua."""
        data = self._load().get("pending")
        if not isinstance(data, dict) or data.get("day") != game_day(self._clock()):
            return None
        return ({int(v): int(n) for v, n in data["plan"].items()}, {int(v): n for v, n in data["stock"].items()})

    def clear_pending(self) -> None:
        self._storage.save_raw_setting(self._key, {k: v for k, v in self._load().items() if k != "pending"})

    def mark_done(self) -> None:
        self._storage.save_raw_setting(self._key, {"done_day": game_day(self._clock())})


# -- nhan man hinh -------------------------------------------------------------
class Page(str, Enum):
    UPGRADE = "UPGRADE"          # bang "Nang cap" (the kinh nghiem)
    STARS = "STARS"              # bang "Thang sao": khong bao gio dung, chi dong lai
    OFFICERS = "OFFICERS"        # trang si quan
    RING = "RING"                # vong menu cua Trung tam chi huy
    HOME = "HOME"
    UNKNOWN = "UNKNOWN"


_TEMPLATES: Dict[str, np.ndarray] = {}


def _template(name: str) -> np.ndarray:
    if name not in _TEMPLATES:
        img = cv2.imread(os.path.join(_HERE, "patterns", "Officers", name + ".png"))
        if img is None:
            raise FileNotFoundError(f"patterns/Officers/{name}.png")
        _TEMPLATES[name] = img
    return _TEMPLATES[name]


def _best(area: np.ndarray, tpl: np.ndarray, scales=(1,)) -> Tuple[float, Point]:
    best: Tuple[float, Point] = (0.0, (0, 0))
    for scale in scales:
        t = tpl if scale == 1 else cv2.resize(tpl, None, fx=scale, fy=scale)
        if area.shape[0] < t.shape[0] or area.shape[1] < t.shape[1]:
            continue
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED))
        if score > best[0]:
            best = float(score), (x + t.shape[1] // 2, y + t.shape[0] // 2)
    return best


def _in_city(img: np.ndarray, name: str, threshold: float) -> Optional[Point]:
    """Thanh pho ve theo phoi canh nen thu vai ti le."""
    y0 = 80
    score, (x, y) = _best(img[y0:int(.88 * img.shape[0])], _template(name), (.85, .92, 1, 1.08, 1.16))
    return (x, y + y0) if score >= threshold else None


def find_center(img: np.ndarray) -> Optional[Point]:
    """Trung tam chi huy. Do that tren ba tai khoan: co >= .78 (bi vong sang huong dan che .57), khong co <= .40."""
    return _in_city(img, "center_1", .55)


def find_officers_button(img: np.ndarray, text: ScreenText) -> Optional[Point]:
    """Nut "Si quan" cua vong menu; hinh bi che thi tinh tu nhan "Trung tam chi huy"."""
    spot = _in_city(img, "ring_officers", .8)
    if spot:
        return spot
    label = _ring_label(text)
    return (label.center[0] - 45, label.center[1] + 129) if label else None


def _ring_label(text: ScreenText):
    return text.find("trung tam chi huy", (.1, .1, .9, .8), .75)


def find_rows(img: np.ndarray) -> Dict[int, int]:
    """{gia tri the: y giua hang} trong bang "Nang cap", nhan theo so ghi tren the (sang hay xam deu duoc)."""
    top = img.shape[0] // 2 + 30
    area = cv2.cvtColor(img[top:top + 240, 25:90], cv2.COLOR_BGR2GRAY)
    seen = []
    for value in VALUES:
        res = cv2.matchTemplate(area, cv2.cvtColor(_template(f"label_{value}"), cv2.COLOR_BGR2GRAY), cv2.TM_CCOEFF_NORMED)
        line = res.max(axis=1)
        seen += [(float(line[y]), value, int(y)) for y in np.flatnonzero(line >= .7)]
    rows: Dict[int, int] = {}
    for _, value, y in sorted(seen, reverse=True):
        center = top + y + 32                # mep tren cua so -> giua hang
        if value not in rows and all(abs(center - other) > 45 for other in rows.values()):
            rows[value] = center
    return rows


def find_plus(img: np.ndarray) -> Optional[Point]:
    """Nut "+" canh thanh kinh nghiem. Nut mui ten thang sao nam ngay tren no va khong duoc nham."""
    y0 = img.shape[0] - 140
    score, (x, y) = _best(img[y0:y0 + 60, 330:], _template("btn_plus"))
    return (330 + x, y0 + y) if score >= .8 else None


def can_train(img: np.ndarray) -> bool:
    """Nut "+" xanh. Si quan chua so huu van xem duoc nhung nut "+" xam."""
    plus = find_plus(img)
    return plus is not None and button_lit(img, *plus)


def on_officer_page(img: np.ndarray) -> bool:
    """Nut "+" hoac nut doi si quan o hai dau thanh kinh nghiem, sang binh thuong (bang la che len thi toi di).
    Khong dua vao chu: OCR bo sot "Diem nang luc" o 5/34 khung hinh that."""
    def lit(x: int, y: int) -> bool:
        return float(np.percentile(img[y - 9:y + 10, x - 9:x + 10].min(axis=2), 96)) > 110

    plus = find_plus(img)
    if plus and lit(*plus):
        return True
    y0 = img.shape[0] - 140
    score, (x, y) = _best(img[y0:y0 + 60, :60], _template("btn_swap"))
    return score >= .8 and lit(x, y0 + y)


def confirm_button(img: np.ndarray) -> Point:
    return CONFIRM[0], img.shape[0] // 2 + CONFIRM[1]


def button_lit(img: np.ndarray, x: int, y: int) -> bool:
    """Dau + / - cua mot hang: xanh = bam duoc, xam = khong."""
    patch = cv2.cvtColor(img[y - 11:y + 12, x - 11:x + 12], cv2.COLOR_BGR2HSV)
    return float(np.percentile(patch[..., 1], 60)) > 90


_DIGITS: List[np.ndarray] = []
_DIGIT_W, _DIGIT_SCALE = 25, 4


def read_number(img: np.ndarray, x: int, y: int) -> Optional[int]:
    """So canh giua quanh (x, y), 1-4 chu so, bang mau chu cua game (Windows OCR bo sot so mot chu so). None = khong chac."""
    if not _DIGITS:
        sheet = cv2.imread(os.path.join(_HERE, "patterns", "Gather", "fill_digits.png"), cv2.IMREAD_GRAYSCALE)
        if sheet is None:
            raise FileNotFoundError("patterns/Gather/fill_digits.png")
        _DIGITS.extend(sheet[:, i * _DIGIT_W:(i + 1) * _DIGIT_W].astype(np.float32) for i in range(10))
    area = img[y - 7:y + 8, x - 20:x + 21].min(axis=2)       # chu trang: kenh toi nhat bo duoc nen mau
    if area.shape != (15, 41):
        return None
    area = cv2.resize(area, None, fx=_DIGIT_SCALE, fy=_DIGIT_SCALE, interpolation=cv2.INTER_CUBIC).astype(np.float32)
    height, middle = _DIGITS[0].shape[0], area.shape[1] / 2
    readings = []
    for count in range(1, 5):
        drawn = np.full_like(area, float(np.median(area)))
        text, weakest, margin = "", 1.0, 1.0
        for i in range(count):
            left = round(middle + (i - count / 2) * _DIGIT_W)
            window = area[:, max(0, left - 6):left + _DIGIT_W + 6]
            found = []
            for digit, tpl in enumerate(_DIGITS):
                res = cv2.matchTemplate(window, tpl, cv2.TM_CCOEFF_NORMED)
                _, score, _, (dx, dy) = cv2.minMaxLoc(res)
                found.append((score, digit, max(0, left - 6) + dx, dy))
            found.sort(reverse=True)
            score, digit, dx, dy = found[0]
            text, weakest, margin = text + str(digit), min(weakest, score), min(margin, score - found[1][0])
            spot = drawn[dy:dy + height, dx:dx + _DIGIT_W]
            np.maximum(spot, _DIGITS[digit][:, :spot.shape[1]], out=spot)
        a, b = area - area.mean(), drawn - drawn.mean()
        whole = float((a * b).sum() / max(1e-6, float(np.sqrt((a * a).sum() * (b * b).sum()))))
        readings.append((whole, text, weakest, margin))
    readings.sort(reverse=True)
    whole, text, weakest, margin = readings[0]
    if weakest < .7 or margin < .04 or whole - readings[1][0] < .03 or (len(text) > 1 and text[0] == "0"):
        return None
    return int(text)


def read_names(img: np.ndarray) -> List[str]:
    """Cac cach doc ten si quan (chu vang goc trai tren), ro nhat truoc.

    Nhan "18+" mau xam de len chu dau: kenh do tru xanh duong bo duoc no. Cach cuoi doc anh thuong, cho anh nen mat mau.
    """
    area = img[60:92, 28:215].astype(np.int16)
    gold = np.clip((area[..., 2] - area[..., 0]) * 1.6, 0, 255).astype(np.uint8)
    gold = cv2.copyMakeBorder(gold, 10, 10, 20, 20, cv2.BORDER_REPLICATE)
    seen = [" ".join(line for line, _ in read_text(cv2.cvtColor(gold, cv2.COLOR_GRAY2BGR), None, scale).line_texts())
            for scale in (3, 4)]
    seen.sort(key=lambda t: -len(fold(t)))
    plain = read_text(img[60:92, 50:215], None, 4)
    return seen + [" ".join(line for line, _ in plain.line_texts())]


def _gold(img: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> np.ndarray:
    area = img[y0:y1, x0:x1].astype(np.int16)
    return np.clip((area[..., 2] - area[..., 0]) * 1.6, 0, 255).astype(np.uint8)


_NAMES: Dict[str, np.ndarray] = {}


def _name_pictures() -> Dict[str, np.ndarray]:
    """Anh chu cua tung ten (patterns/Officers/names/<id>.png), da bo nen."""
    if not _NAMES:
        folder = os.path.join(_HERE, "patterns", "Officers", "names")
        for name in sorted(os.listdir(folder)):
            if name.endswith(".png"):
                _NAMES[name[:-4]] = cv2.imread(os.path.join(folder, name), cv2.IMREAD_GRAYSCALE)
    return _NAMES


def match_name(img: np.ndarray) -> Tuple[float, Optional[str]]:
    """(do giong, id) cua anh ten khop nhat; id None khi hai ten qua gan nhau.

    Chac hon OCR: "Jimmy" bi nhan 18+ che thanh "mmy", "I. Medici" thanh "Medici l.". Ten luon bat dau o cung mot cho tren ca hai
    dong may, nen chi cho lech 1 px: "F. Medici" / "I. Medici" chi khac chu dau nhung phan sau lech nhau 3 px.
    """
    found = sorted(((float(cv2.matchTemplate(_gold(img, 47, 61, 49 + tpl.shape[1], 93), tpl, cv2.TM_CCOEFF_NORMED).max()), who)
                    for who, tpl in _name_pictures().items()), reverse=True)
    if not found:
        return 0.0, None
    clear = len(found) < 2 or found[0][0] - found[1][0] >= .08
    return found[0][0], found[0][1] if clear else None


def name_score(read: str, name: str) -> float:
    """1 = giong het. Nhan "18+" co the an mat mot hai chu dau nen so ca phan duoi cua ten."""
    got, want = (fold(t).replace("l", "i").replace("1", "i").replace("0", "o") for t in (read, name))      # OCR hay lan l / i
    if not got or not want:
        return 0.0
    tails = [want] + [want[cut:] for cut in (1, 2) if len(want) - cut >= 4]
    return max(SequenceMatcher(None, got, tail).ratio() - .04 * i for i, tail in enumerate(tails))


def is_officer(reads: List[str], name: str, others: List[str]) -> bool:
    """Dung ten can tim, va khong giong ten khac trong danh sach hon."""
    def score(who: str) -> float:
        return max((name_score(read, who) for read in reads), default=0.0)

    mine = score(name)
    return mine >= .78 and all(score(o) < mine - .05 for o in others if fold(o) != fold(name))


def shows_officer(img: np.ndarray, officer: dict, catalog: List[dict]) -> bool:
    """Trang dang hien dung si quan nay. Co anh ten thi anh quyet dinh; si quan them tay chua co anh thi doc chu."""
    score, who = match_name(img)
    if who and score >= .9:
        return who == officer["id"]
    if officer["id"] in _name_pictures():        # anh mo (nen anh, hieu ung): phai co chu xac nhan them
        return who == officer["id"] and score >= .75 and max(name_score(t, officer["name"]) for t in read_names(img)) >= .65
    return is_officer(read_names(img), officer["name"], [o["name"] for o in catalog])


def tab_labels(img: np.ndarray) -> List[str]:
    """Chu cua tab dang chon (chi tab dang chon hien chu)."""
    return [" ".join(t for t, _ in read_text(img, (.1, 0, .87, .055), scale).line_texts()) for scale in (3, 4, 5)]


def is_tab(labels: List[str], name: str) -> bool:
    return max(SequenceMatcher(None, fold(label), fold(name)).ratio() for label in labels) >= .7


def strip_cards(img: np.ndarray) -> List[Tuple[int, bool]]:
    """[(x tam, da so huu)] cac o si quan dang thay tron ven, ke ca khi dai bi keo lech."""
    h = img.shape[0]
    strip = img[h - 70:h - 6].max(axis=2).astype(np.float32)
    column = np.minimum(strip, 110).mean(axis=0)
    best, phase = -1e9, 0.0
    for shift in np.arange(0, CARD_PITCH, 1.0):
        edges = np.arange(shift, 400, CARD_PITCH).round().astype(int)
        gaps = np.concatenate([np.clip(edges + d, 0, 399) for d in (-1, 0, 1)])
        inner = np.concatenate([np.clip(edges + d, 0, 399) for d in (-9, -8, 8, 9)])
        score = float(column[inner].mean() - column[gaps].mean())
        if score > best:
            best, phase = score, float(shift)
    cards = []
    x = phase - CARD_PITCH / 2
    while x < 400:
        if 30 <= x <= 370:
            face = img[h - 70:h - 33, int(x) - 26:int(x) + 27].max(axis=2)
            cards.append((round(x), float(np.percentile(face, 90)) >= 122))      # chua co: anh toi, do that <= 96; co >= 151
        x += CARD_PITCH
    return cards


def card_face(img: np.ndarray, x: int, half: int = 18) -> np.ndarray:
    """Phan giua khuon mat: khong dinh vien vang cua o dang chon, dau sao, chu E."""
    h = img.shape[0]
    return img[h - 58:h - 32, max(0, x - half):x + half + 1]


def face_match(area: np.ndarray, face: np.ndarray) -> float:
    """Do that: cung mot nguoi >= .97, khac nguoi <= .67."""
    if area.shape[0] < face.shape[0] or area.shape[1] < face.shape[1]:
        return 0.0
    return float(cv2.matchTemplate(area, face, cv2.TM_CCOEFF_NORMED).max())


def strip_ready(img: np.ndarray) -> bool:
    """Vua doi tab thi dai si quan trong vai giay: cho toi khi cac o da hien chu trang (Lv / so manh)."""
    h = img.shape[0]
    return int((img[h - 24:h - 6, 90:].min(axis=2) > 170).sum()) >= 15          # do that: day du >= 24, trong = 0


def classify(img: np.ndarray, text: ScreenText) -> Page:
    """Bang nam tren cung duoc xet truoc."""
    f = text.find
    title = (.3, .1, .7, .3)
    if f("thang sao", title, .8):
        return Page.STARS
    if f("nang cap", title, .75) and len(find_rows(img)) >= 2:
        return Page.UPGRADE
    if on_officer_page(img):
        return Page.OFFICERS
    if on_home(text):
        return Page.RING if _ring_label(text) or _in_city(img, "ring_officers", .8) else Page.HOME
    return Page.UNKNOWN


# -- viec con -------------------------------------------------------------------
@dataclass
class OfficerTrainingResult:
    status: str                  # DONE / NONE / FAILED / STOPPED
    used: int                    # so kinh nghiem da dung
    summary: str
    cards: Dict[int, int] = field(default_factory=dict)


class _End(Exception):
    def __init__(self, status: str, summary: str):
        super().__init__(summary)
        self.status, self.summary = status, summary


class OfficerTraining(DailyJob):
    TAG = "OfficerTraining"
    LOG_FOLDER = "officer_training"

    def __init__(self, adapter, config: dict, ledger: Optional[OfficerTrainingLedger] = None, *,
                 go_to_start: Optional[Callable[[], object]] = None, max_runtime_s: float = 300.0,
                 clock: Callable[[], float] = time.monotonic, officers: Optional[dict] = None, should_stop=None, **kwargs):
        super().__init__(adapter, max_runtime_s=max_runtime_s, should_stop=should_stop or (lambda: False), **kwargs)
        self.config, self.ledger, self.go_to_start, self.clock = config or {}, ledger, go_to_start, clock
        self.catalog = officers if officers is not None else load_officers()
        self.used, self.cards = 0, {}
        self._deadline, self._img = 0.0, None

    def run(self) -> OfficerTrainingResult:
        self._deadline = self.clock() + self.max_runtime_s
        moved = False
        try:
            kind, officer, amount = self._wanted()
            moved = True
            self._open_page()
            self._open_tab(kind)
            self._pick_officer(officer)
            self._open_upgrade(officer)
            self._after_interruption()
            self._train(officer["name"], amount)
        except _End as end:
            status, why = end.status, end.summary
        except Stopped:
            return OfficerTrainingResult("STOPPED", self.used, "Bồi dưỡng sĩ quan: người dùng dừng task", self.cards)
        except Exception as exc:                                 # khong bao gio lam hong nhiem vu hang ngay
            self._log(f"Loi: {exc!r}")
            status, why = "FAILED", f"lỗi {exc}"
        if self.ledger is not None:
            if status == "FAILED":
                self.ledger.note_failure(self.config)
            else:
                self.ledger.mark_done()
        if moved:
            try:
                self._leave()
            except Stopped:
                pass
            except Exception as exc:
                self._log(f"Loi khi thoat ra: {exc!r}")
        self._log(f"{status}, da dung {self.used}")
        return OfficerTrainingResult(status, self.used, f"Bồi dưỡng sĩ quan: {why}", self.cards)

    def _wanted(self) -> Tuple[dict, dict, int]:
        """Cai dat hop le thi moi dung toi may."""
        amount = wanted_amount(self.config)
        if amount < STEP:
            raise _End("FAILED", f"số kinh nghiệm mỗi ngày phải từ {STEP} trở lên")
        officer = next((o for o in self.catalog["officers"] if o.get("id") == self.config.get("officer_name")), None)
        if officer is None:
            raise _End("FAILED", "chưa chọn sĩ quan trong cài đặt")
        kind = next((t for t in self.catalog["types"] if t.get("id") == officer.get("type")), None)
        if kind is None or self.config.get("officer_type") not in (None, "", kind["id"]):
            raise _End("FAILED", f"sĩ quan {officer['name']} không thuộc loại đã chọn trong cài đặt")
        return kind, officer, amount

    # -- nhin -----------------------------------------------------------------
    def _grab(self) -> np.ndarray:
        """Chup khong doc chu."""
        while True:
            self._check_time()
            img = self.adapter.capture_game_area()
            if img is not None and getattr(img, "size", 0):
                self._top, bottom = get_viewport_insets(img.shape[0])
                self._img = img[self._top:img.shape[0] - bottom]
                return self._img
            self._wait(1.0)

    def _see(self) -> Tuple[np.ndarray, Page, ScreenText]:
        while True:
            self._check_time()
            img, text = self._look()
            if img is not None:
                self._img = img
                return img, classify(img, text), text
            self._wait(1.0)

    def _check_time(self) -> None:
        self._check_stop()
        if self.clock() > self._deadline:
            self._fail("timeout", "hết thời gian cho phép")

    def _fail(self, name: str, why: str) -> None:
        self._save(self._img, name)
        raise _End("FAILED", why)

    def _wait_page(self, wanted: Page, tries: int = 8) -> bool:
        for _ in range(tries):
            if self._see()[1] == wanted:
                return True
            self._wait(.8)
        return False

    # -- vao trang si quan ----------------------------------------------------------
    def _open_page(self) -> None:
        if self._see()[1] in (Page.UPGRADE, Page.STARS, Page.OFFICERS):
            self._leave()
        if self.open_card(CARD) == CardOutcome.OPENED and self._enter_center(True):
            return
        if self.go_to_start is not None:                         # the da xong thi het nut "Tiep tuc": di duong ban do
            self._log("Khong vao duoc qua the nhiem vu: keo thanh pho toi Trung tam chi huy")
            self._close_quest()
            self.go_to_start()
            if self._enter_center(False):
                return
        self._fail("no_center", "không vào được trang sĩ quan ở Trung tâm chỉ huy")

    def _close_quest(self) -> None:
        for _ in range(6):
            page = self._see()[1]
            if page in (Page.HOME, Page.RING):
                return
            self._esc("dong bang nhiem vu")

    def _enter_center(self, centered: bool) -> bool:
        """centered: game vua dua toa nha ra giua man hinh, nen khong nhan ra hinh thi van bam thu cho do mot lan."""
        blind, unread, adverts, last = not centered, 0, 0, None
        for _ in range(16):
            img, page, text = self._see()
            if page == Page.OFFICERS:
                return True
            if page == Page.RING:
                button = find_officers_button(img, text)
                if button:
                    self._tap(button, "Si quan")
            elif page == Page.HOME:
                center = find_center(img)
                if center and last and max(abs(center[0] - last[0]), abs(center[1] - last[1])) <= 6:
                    self._tap(center, "Trung tam chi huy")       # hai lan nhin cung cho: may quay da dung
                    last = None
                elif center:
                    last = center
                else:
                    unread += 1
                    if unread >= 4 and not blind:
                        blind = True
                        self._tap((round(.51 * img.shape[1]), round(.444 * img.shape[0])), "Trung tam chi huy (giua man hinh)")
                    elif unread >= 7:
                        return False
            elif page in (Page.UPGRADE, Page.STARS):
                self._esc(f"dong {page.value}")
            elif _ >= 3 and adverts < 2 and close_advert(self, img):
                adverts += 1
            self._wait(.8)
        return False

    # -- chon loai, chon si quan ---------------------------------------------------------
    def _open_tab(self, kind: dict) -> None:
        if is_tab(tab_labels(self._grab()), kind["name"]):
            return
        order = list(range(len(TAB_X)))
        known = kind.get("tab")
        if isinstance(known, int) and 1 <= known <= len(TAB_X):
            order.sort(key=lambda i: i != known - 1)
        for i in order:
            self._tap((TAB_X[i], 25), f"tab si quan {i + 1}")
            for _ in range(2):
                labels = tab_labels(self._grab())
                if is_tab(labels, kind["name"]):
                    return
                self._wait(.6)
            self._log(f"Tab {i + 1}: {labels}")
        self._fail("no_tab", f"không thấy loại sĩ quan {kind['name']}")

    def _is_wanted(self, img: np.ndarray, officer: dict) -> bool:
        right = shows_officer(img, officer, self.catalog["officers"])
        self._log(f"Dang xem si quan {match_name(img)}: {'dung' if right else 'khong phai'} {officer['name']}")
        return right

    def _strip(self) -> np.ndarray:
        """Khung hinh khi dai si quan da hien du o (vua doi tab thi trong vai giay)."""
        for _ in range(10):
            img = self._grab()
            if strip_ready(img):
                return img
            self._wait(.7)
        self._fail("strip_empty", "không thấy dải sĩ quan")

    def _pick_officer(self, officer: dict) -> None:
        """Chi bam cac o da so huu; ten o goc trai tren phai dung moi nhan."""
        name, faces = officer["name"], []
        missing = f"tài khoản này chưa có sĩ quan {name}, không dùng thẻ nào"
        img = self._strip()
        if can_train(img) and self._is_wanted(img, officer):
            return
        for _ in range(12):
            view = self._strip()
            cards = strip_cards(view)
            for x, owned in cards:
                if not owned or any(face_match(card_face(view, x, 30), old) >= .9 for old in faces):
                    continue
                faces.append(card_face(view, x))
                self._tap((x, view.shape[0] - 45), "chon si quan")
                for _try in range(2):
                    if self._is_wanted(self._grab(), officer):
                        return
                    if _try == 0:
                        self._wait(.5)
            if not any(owned for _, owned in cards[-2:]) or not self._drag_strip(view):
                break                                            # si quan chua co luon dung sau si quan da co
        self._fail("officer_missing", missing)

    def _drag_strip(self, before: np.ndarray) -> bool:
        """Keo dai sang trai. False = da het. Troi qua tay (mat o cuoi cung cu) thi keo nguoc lai mot chut."""
        y, last = before.shape[0] - 45, card_face(before, strip_cards(before)[-1][0])
        self._swipe((330, y), (90, y), "xem them si quan", 1200)
        after = self._strip()
        if float(cv2.absdiff(before[-70:], after[-70:]).mean()) < 4:
            return False
        for _ in range(2):
            if face_match(after[-70:], last) >= .85:
                break
            self._swipe((120, y), (240, y), "keo qua tay, lui lai", 1200)
            after = self._strip()
        return True

    # -- bang "Nang cap" ----------------------------------------------------------
    def _open_upgrade(self, officer: dict) -> None:
        missing, name = 0, officer["name"]
        for _ in range(10):
            img, page, _text = self._see()
            if page == Page.UPGRADE:
                return
            if page == Page.STARS:
                self._esc("dong bang Thang sao")
            elif page == Page.OFFICERS:
                if not self._is_wanted(img, officer):
                    self._fail("wrong_officer", f"không giữ được sĩ quan {name}, không dùng thẻ nào")
                if can_train(img):
                    self._tap(find_plus(img), "bang Nang cap")
                    continue
                missing += 1
                if missing >= 3:
                    self._save(img, "no_plus")
                    raise _End("NONE", f"{name} không còn nút bồi dưỡng (có thể đã cấp tối đa)")
            self._wait(.8)
        self._fail("upgrade_not_opened", "không mở được bảng Nâng cấp")

    def _rows(self) -> Tuple[np.ndarray, Dict[int, int]]:
        for _ in range(5):
            img = self._grab()
            rows = find_rows(img)
            if len(rows) == len(VALUES):
                return img, rows
            self._wait(.6)
        self._fail("rows_unread", "không đọc được bảng Nâng cấp")

    @staticmethod
    def _stock(img: np.ndarray, rows: Dict[int, int]) -> Dict[int, Optional[int]]:
        """So the con lai ghi tren hinh the; game tru ngay phan dang chon."""
        return {value: read_number(img, STOCK_X, y + 18) for value, y in rows.items()}

    def _count(self, value: int) -> Tuple[int, np.ndarray, int]:
        """So dang chon cua mot hang. Khong doc duoc thi dung: khong duoc bam mu."""
        for _ in range(4):
            img, rows = self._rows()
            count = read_number(img, COUNT_X, rows[value])
            if count is not None:
                return count, img, rows[value]
            self._wait(.5)
        self._fail("count_unread", "không đọc được số thẻ đang chọn")

    def _set_count(self, value: int, want: int) -> int:
        """Bam +/- toi khi o so ghi dung `want`; it hon neu nut "+" da xam (het the hoac cham gioi han cap)."""
        stuck, last = 0, None
        for _ in range(12 + want // 10):
            count, img, y = self._count(value)
            if count == want:
                return count
            up = count < want
            if not button_lit(img, PLUS_X if up else MINUS_X, y):
                if up:
                    return count
                break
            stuck = stuck + 1 if count == last else 0
            if stuck >= 3:
                if up:
                    return count
                break
            last = count
            times = min(10, abs(want - count))
            self._log(f"The {value}: dang {count}, can {want}, bam {'+' if up else '-'} x{times}")
            for _tap in range(times):
                self._check_time()
                self.adapter.click(PLUS_X if up else MINUS_X, y + self._top)
                self.sleep_fn(.35)
            self._wait(.6)
        self._fail("count_not_set", f"không chỉnh được số thẻ {value}")

    def _after_interruption(self) -> None:
        """Lan truoc da bam Xac nhan ma chua kiem tra: so the con lai cho biet da dung hay chua."""
        pending = self.ledger.pending() if self.ledger is not None else None
        if pending is None:
            return
        plan, before = pending
        img, rows = self._rows()
        now = self._stock(img, rows)
        if all(v in now and now[v] is not None and now[v] == n for v, n in before.items()):
            self.ledger.clear_pending()                          # chua dung the nao
            return
        used = sum(v * n for v, n in plan.items())
        sure = all(n is not None and now.get(v) == n - plan.get(v, 0) for v, n in before.items())
        raise _End("DONE", f"lần chạy trước đã dùng {used:,} kinh nghiệm".replace(",", ".") if sure
                   else "lần chạy trước đã bấm Xác nhận nhưng số thẻ không khớp, hôm nay không dùng thêm")

    def _train(self, name: str, amount: int) -> None:
        for value in VALUES:                                     # bo so chon san neu co, roi moi dem the
            self._set_count(value, 0)
        stock = self._stock(*self._rows())
        self._log(f"So the con: {stock}")
        if sum(plan_cards(amount, stock).values()) == 0:
            raise _End("NONE", f"không có thẻ kinh nghiệm nào dùng được cho mức {self._dots(amount)}")
        self._deadline += .6 * sum(plan_cards(amount, stock).values())
        chosen: Dict[int, int] = {}
        left, capped = amount, False
        for value in VALUES:                                     # tinh lai sau moi loai: loai lon bi chan thi con loai nho
            want = plan_cards(left, {value: stock[value]})[value]
            chosen[value] = self._set_count(value, want) if want else 0
            capped = capped or (chosen[value] < want and stock[value] is not None)
            left -= chosen[value] * value
        total = amount - left
        if total == 0:
            self._save(self._img, "capped")
            raise _End("NONE", f"{name} không nhận thêm kinh nghiệm (có thể đã cấp tối đa)")
        self._confirm(chosen, stock, total, amount)
        self.used, self.cards = total, {v: n for v, n in chosen.items() if n}
        detail = " + ".join(f"{n} thẻ {v}" for v, n in self.cards.items())
        note = "" if total == amount else (
            f"; cài {self._dots(amount)} nhưng " + ("sĩ quan đã chạm giới hạn cấp" if capped else "không đủ thẻ phù hợp"))
        raise _End("DONE", f"{name} đã nhận {self._dots(total)} kinh nghiệm ({detail}){note}")

    @staticmethod
    def _dots(number: int) -> str:
        return f"{number:,}".replace(",", ".")

    def _selection(self) -> Tuple[Dict[int, Optional[int]], Dict[int, Optional[int]], str]:
        img, rows = self._rows()
        return ({v: read_number(img, COUNT_X, y) for v, y in rows.items()}, self._stock(img, rows),
                button_color(img, confirm_button(img), (20, 7)))

    def _confirm(self, chosen: Dict[int, int], stock: Dict[int, Optional[int]], total: int, amount: int) -> None:
        """Chi bam khi ca ba o so dung nhu da tinh, tong khong vuot va nut xanh la; sau do so the phai giam dung."""
        after = {v: None if n is None else n - chosen[v] for v, n in stock.items()}
        presses = 0
        for _ in range(16):
            counts, left, color = self._selection()
            if presses and not any(counts.values()) and None not in counts.values() and color == "gray":
                if all(left[v] == n for v, n in after.items() if n is not None and left[v] is not None):
                    return
            elif counts == chosen and color == "green" and presses < 2 and _ % 4 == 0:
                if sum(v * n for v, n in counts.items()) != total or total > amount:
                    self._fail("wrong_total", "tổng kinh nghiệm không khớp, không bấm Xác nhận")
                if self.ledger is not None:
                    self.ledger.note_pressing(chosen, stock)
                self._tap(confirm_button(self._img), f"Xac nhan {total} kinh nghiem")
                presses += 1
                continue
            self._wait(.6)
        self._fail("not_confirmed", "đã bấm Xác nhận nhưng không thấy số thẻ thay đổi" if presses
                   else "số thẻ đang chọn không đúng kế hoạch, không bấm Xác nhận")

    # -- ra ----------------------------------------------------------------------
    def _leave(self) -> None:
        unknown = home = 0
        for _ in range(12):
            self._check_stop()
            img, text = self._look()
            page = classify(img, text) if text else Page.UNKNOWN
            if page == Page.HOME:
                home += 1                            # nhin hai lan: trang truoc co the dang dong lai
                if home >= 2:
                    return
                self._wait(.6)
                continue
            home = 0
            if page in (Page.UPGRADE, Page.STARS, Page.OFFICERS):
                self._esc(f"roi {page.value}")
            elif page == Page.RING:
                center = find_center(img)
                if center:
                    self._tap(center, "dong vong menu")
                else:
                    self._wait(.8)
            else:
                unknown += 1
                if unknown >= 4:
                    return                           # de bo phuc hoi cua App xu ly
                self._wait(1.0)
