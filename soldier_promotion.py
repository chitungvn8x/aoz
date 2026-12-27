"""soldier_promotion - Thang chuc binh si o cong Quan ly bo doi (viec con cua Nhiem vu hang ngay).

Vao thang cong trong thanh pho, khong qua the nhiem vu (the het nut "Tiep tuc" khi da du diem). Khong gioi han so lan trong
ngay: cong trong va con linh cap I / II thi gui, khong thi thoi. Giu nguyen so luong game dien san.
Khong bao gio dung vang: nut xanh duong ben trai trang thang chuc va "Dung vang tang toc" khong duoc bam.
Dac ta: docs/plans/thang-chuc-binh-si.md
"""
from __future__ import annotations

import os
import re
import time
from collections import Counter
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Dict, List, Optional, Set, Tuple

import cv2
import numpy as np

from daily_job import CardOutcome, DailyJob, Stopped, add_failure, button_color, failed_enough, on_home
from elite_monster import Point
from screen_text import ScreenText, parse_duration, read_text

_HERE = os.path.dirname(os.path.abspath(__file__))
CARD = "thang chuc binh si"
MAX_LEVEL = 2                                        # nguoi dung: chi cap I va II
COLUMNS = ((73, (82, 199)), (268, (278, 399)))       # x tam so La Ma, khoang x cua chu trong o
LIST_TOP, LIST_BOTTOM = 40, 470
ROW_PITCH = 75
MAX_BUSY_S = 5 * 86400


class PromotionLedger:
    """Theo tai khoan: gio dot dang thang chuc xong; truoc gio do khong can ra cong xem."""

    PREFIX = "soldier_promotion:"

    def __init__(self, storage, account_id: str, clock: Callable[[], float] = time.time):
        self._storage, self._key, self._clock = storage, f"{self.PREFIX}{account_id}", clock

    def _load(self) -> dict:
        data = self._storage.load_raw_setting(self._key)
        return data if isinstance(data, dict) else {}

    def is_due(self) -> bool:
        data, now = self._load(), self._clock()
        if failed_enough(data, now):
            return False
        ready = data.get("ready_at")
        return not isinstance(ready, (int, float)) or not now < ready <= now + MAX_BUSY_S

    def note_failure(self) -> None:
        self._storage.save_raw_setting(self._key, add_failure(self._load(), self._clock()))

    def mark_busy(self, seconds: Optional[int]) -> None:
        """None: khong doc duoc thoi gian, lan sau ra xem lai."""
        self._storage.save_raw_setting(self._key, {"ready_at": self._clock() + seconds} if seconds else {})


class Page(str, Enum):
    PROMOTE = "PROMOTE"          # trang chon linh
    RING = "RING"                # vong menu cua cong
    HOME = "HOME"
    UNKNOWN = "UNKNOWN"


def classify(img: np.ndarray, text: ScreenText) -> Page:
    if text.find(CARD, (.25, 0, .75, .05), .72):
        return Page.PROMOTE
    if text.find("quan ly bo doi", (.15, .1, .85, .85), .72) or _find(img, ("ring_troops",), .8):
        return Page.RING                 # chu nho hay doc sai: nhin ca icon "Dao quan xuat chinh", vong nao cung co
    return Page.HOME if on_home(text) else Page.UNKNOWN


_TEMPLATES: Dict[str, np.ndarray] = {}


def _find(img: np.ndarray, names, threshold: float) -> Optional[Point]:
    """Vi tri khop nhat; thanh pho ve theo phoi canh nen thu vai ti le."""
    best, spot = threshold, None
    area = img[int(.12 * img.shape[0]):int(.88 * img.shape[0])]
    for name in names:
        if name not in _TEMPLATES:
            tpl = cv2.imread(os.path.join(_HERE, "patterns", "Promotion", name + ".png"))
            if tpl is None:
                raise FileNotFoundError(f"patterns/Promotion/{name}.png")
            _TEMPLATES[name] = tpl
        for scale in (.85, .92, 1, 1.08, 1.16):
            tpl = cv2.resize(_TEMPLATES[name], None, fx=scale, fy=scale)
            _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED))
            if score >= best:
                best = score
                spot = x + tpl.shape[1] // 2, y + tpl.shape[0] // 2 + int(.12 * img.shape[0])
    return spot


def find_gate(img: np.ndarray) -> Optional[Point]:
    """Cong Quan ly bo doi. Do that: co cong >= .53, khong co <= .33."""
    return _find(img, ("gate_1", "gate_2"), .48)


def find_bubble(img: np.ndarray) -> Optional[Point]:
    """Bong bong linh + mui ten xanh tren cong: bam la mo thang trang thang chuc."""
    return _find(img, ("bubble_1", "bubble_2"), .8)


def find_ring_button(img: np.ndarray) -> Optional[Point]:
    """Nut "Thang chuc binh si" cua vong menu; khong co khi dang thang chuc."""
    return _find(img, ("ring_promote",), .8)


def read_level(img: np.ndarray, center: Point) -> Optional[int]:
    """1..3 theo so net doc cua so La Ma; None khi co net rong (IV, V...) hoac khong ro."""
    x, y = center
    patch = img[y - 6:y + 7, x - 10:x + 6]
    if patch.shape[:2] != (13, 16):
        return None
    lit = np.sort(patch.min(axis=2), axis=0)[-6:].mean(axis=0) >= 95
    edges = np.flatnonzero(np.diff(np.r_[0, lit.astype(int), 0]))
    widths = edges[1::2] - edges[::2]
    return len(widths) if 1 <= len(widths) <= 3 and widths.max() <= 2 else None


def _bubble_gone(before: np.ndarray, after: np.ndarray, gate: Point) -> bool:
    x, y = gate[0], gate[1] - 52
    a, b = (f[max(0, y - 12):y + 12, max(0, x - 12):x + 12].astype(np.int16) for f in (before, after))
    return a.size > 0 and a.shape == b.shape and float(np.abs(a - b).mean()) > 25


@dataclass(frozen=True)
class Troop:
    level: Optional[int]
    count: int                   # 0 = khong doc duoc
    tap: Point

    @property
    def key(self) -> Tuple[Optional[int], int, int]:
        return self.level, self.count, self.tap[0]


def read_troops(img: np.ndarray) -> List[Troop]:
    """Cac o linh dang thay. O co tam cach deu, dong so luong ngang voi so La Ma."""
    h, w = img.shape[:2]
    seen: List[Tuple[int, int, int]] = []            # cot, y, so luong
    for col, (_, (x0, x1)) in enumerate(COLUMNS):
        for scale in (3, 4, 5):                      # moi ti le co the hut mot dong
            text = read_text(img, (x0 / w, LIST_TOP / h, x1 / w, LIST_BOTTOM / h), scale)
            for line, box in text.line_texts():
                m = re.search(r"(\d[\d.,]*)\s*$", line)
                if m and len(re.findall(r"[^\W\d_]", line)) <= 2:
                    seen.append((col, round((box[1] + box[3]) / 2), int(re.sub(r"\D", "", m.group(1)))))
    rows: List[int] = []
    for y in sorted(y for _, y, _ in seen):
        if not rows or y - rows[-1] > ROW_PITCH // 2:
            rows.append(y)
    troops = []
    for row in rows:
        for col, (badge_x, (x0, _)) in enumerate(COLUMNS):
            votes = Counter(n for c, y, n in seen if c == col and abs(y - row) <= 8)
            count = votes.most_common(1)[0][0] if votes else None
            level = next((v for dy in (3, 2, 4, 1, 5) if (v := read_level(img, (badge_x, row + dy)))), None)
            if count is not None or level is not None:
                troops.append(Troop(level, count or 0, (x0 + 50, row)))
    return troops


def chosen_level(img: np.ndarray) -> Optional[int]:
    """Cap cua loai dang chon, o khung giua (bam theo day man hinh)."""
    y = img.shape[0] - 285
    return next((v for dy in (0, -1, 1, -2, 2) if (v := read_level(img, (131, y + dy)))), None)


def promote_button(img: np.ndarray) -> Point:
    return 311, img.shape[0] - 32


def read_page_time(img: np.ndarray) -> Optional[int]:
    """Thoi gian cua dot sap gui, tren trang thang chuc (nen toi, chu ro).

    Windows OCR bo qua dang "14:10:01" nhung doc tot dang "14:10", nen bo phan giay. (Dong ho duoi cong ve tren nen cat,
    nho va hay bi doc sai nen khong dung.)
    """
    h = img.shape[0]
    strip = img[h - 78:h - 58, 282:350].max(axis=2)
    xs = np.flatnonzero((strip > 95).any(axis=0))
    if len(xs) < 8:
        return None
    x0, x1 = int(xs[0]), int(xs[-1]) + 1
    if x1 - x0 > 58:                 # co ca so ngay
        return None
    hours = x1 - x0 > 38
    if hours:
        x1 = x0 + round((x1 - x0) * .615)
    part = cv2.copyMakeBorder(strip[:, max(0, x0 - 1):x1 + 1], 14, 14, 40, 40, cv2.BORDER_CONSTANT, value=28)
    seen: Counter = Counter()
    for scale in (3, 4, 5):
        for source in (part, 255 - part):
            for line, _ in read_text(cv2.cvtColor(source, cv2.COLOR_GRAY2BGR), None, scale).line_texts():
                seconds = parse_duration(line)
                if seconds:
                    seen[seconds] += 1
    if not seen or seen.most_common(1)[0][1] < 3:
        return None
    return seen.most_common(1)[0][0] * (60 if hours else 1)


def is_running(img: np.ndarray, gate: Point) -> bool:
    """Thanh tien do (xanh la + den) ngay duoi cong: dot truoc chua xong."""
    x, y = gate
    area = img[y + 46:y + 74, max(0, x - 25):x + 45].astype(np.int16)
    if area.size == 0:
        return False
    blue, green, red = area[..., 0], area[..., 1], area[..., 2]
    bar = (area.max(axis=2) < 65) | ((green > 80) & (green > red + 40) & (green > blue + 40))
    longest = 0
    for row in bar:
        edges = np.flatnonzero(np.diff(np.r_[0, row.astype(int), 0]))
        longest += bool(len(edges)) and int((edges[1::2] - edges[::2]).max()) >= 28        # do that: co thanh >= 32, khong co <= 20
    return longest >= 4


def needs_higher_city(img: np.ndarray) -> bool:
    """Dong bao "Duoc mo khi thanh pho dat cap Lv.x" sau khi bam nut o thanh pho moi."""
    return any(read_text(img, (.05, .2, .95, .32), scale).find("duoc mo khi thanh pho dat cap", threshold=.7)
               for scale in (3, 2))


@dataclass
class PromotionResult:
    status: str                  # SENT / BUSY / NONE / FAILED / STOPPED
    collected: bool
    summary: str


class _End(Exception):
    def __init__(self, status: str, summary: str):
        super().__init__(summary)
        self.status, self.summary = status, summary


class SoldierPromotion(DailyJob):
    TAG = "Promotion"
    LOG_FOLDER = "soldier_promotion"

    def __init__(self, adapter, ledger: Optional[PromotionLedger] = None,
                 go_to_gate: Optional[Callable[[], object]] = None, max_runtime_s: float = 240.0,
                 clock: Callable[[], float] = time.monotonic, **kwargs):
        super().__init__(adapter, max_runtime_s=max_runtime_s, **kwargs)
        self.ledger, self.go_to_gate, self.clock = ledger, go_to_gate, clock
        self.collected = False
        self._deadline = 0.0
        self._img = None

    def run(self) -> PromotionResult:
        self._deadline = self.clock() + self.max_runtime_s
        try:
            self._reach_gate()
            self._open_page()
            self._promote()
        except _End as end:
            status, why = end.status, end.summary
        except Stopped:
            return PromotionResult("STOPPED", self.collected, "Thăng chức binh sĩ: người dùng dừng task")
        if status == "FAILED" and self.ledger is not None:
            self.ledger.note_failure()
        try:
            self._leave()
        except Stopped:
            pass
        summary = f"Thăng chức binh sĩ: {'đã nhận lính xong; ' if self.collected else ''}{why}"
        self._log(f"{status}, nhan linh: {self.collected}")
        return PromotionResult(status, self.collected, summary)

    # -- nhin -----------------------------------------------------------------
    def _see(self) -> Tuple[np.ndarray, Page]:
        self._check_stop()
        if self.clock() > self._deadline:
            self._fail("timeout", "hết thời gian cho phép")
        img, text = self._look()
        while img is None:
            self._wait(1.0)
            if self.clock() > self._deadline:
                raise _End("FAILED", "không chụp được màn hình")
            img, text = self._look()
        self._img = img
        return img, classify(img, text)

    def _fail(self, name: str, why: str) -> None:
        self._save(self._img, name)
        raise _End("FAILED", why)

    # -- toi cong ---------------------------------------------------------------
    def _reach_gate(self) -> None:
        """Keo thanh pho toi cong; khong thay cong thi moi nho the nhiem vu dua toi."""
        if self.go_to_gate is not None:
            self.go_to_gate()
            if self._gate_in_view():
                return
            self._log("Keo thanh pho ma khong thay cong: thu qua the nhiem vu")
        if self.open_card(CARD) != CardOutcome.OPENED or not self._gate_in_view():
            self._fail("no_gate", "không tìm thấy cổng Quản lý bộ đội")

    def _gate_in_view(self) -> bool:
        for _ in range(6):
            img, page = self._see()
            if page == Page.RING or (page == Page.HOME and find_gate(img)):
                return True
            if page == Page.UNKNOWN and self._cleared < 1 and _ >= 3:
                self._clear_unknown()
            self._wait(.8)
        return False

    def _open_page(self) -> None:
        """Cong trong: vong menu. Co linh cho nhan: bam cong la nhan, sau do hien bong bong mui ten."""
        busy = taps = 0
        tapped = None
        for _ in range(25):
            img, page = self._see()
            if page == Page.PROMOTE:
                return
            if page == Page.RING:
                button = find_ring_button(img)
                if button:
                    self._tap(button, "Thang chuc binh si")
                    if needs_higher_city(self._see()[0]):
                        raise _End("NONE", "chưa mở khóa, thành phố còn thấp cấp")
                    continue
                busy += 1
                if busy >= 2:
                    self._busy()
            elif page == Page.HOME:
                bubble = find_bubble(img)
                if bubble:
                    self.collected = self.collected or taps > 0      # bam cong: linh vao kho, bong bong doi hinh
                    tapped = None
                    self._tap(bubble, "bong bong thang chuc")
                    continue
                gate = find_gate(img)
                if gate and tapped is not None:      # bong bong vu khi bien mat sau khi bam cong = da nhan linh
                    self.collected = self.collected or _bubble_gone(tapped, img, gate)
                    tapped = None
                if gate and is_running(img, gate):
                    self._busy()
                if gate:
                    taps += 1
                    if taps > 5:
                        break
                    self._tap(gate, "cong Quan ly bo doi")
                    tapped = img
            self._wait(.8)
        self._fail("page_not_opened", "không mở được trang thăng chức")

    def _busy(self) -> None:
        raise _End("BUSY", "đợt trước chưa xong")

    # -- chon linh -------------------------------------------------------------
    def _stable_troops(self) -> List[Troop]:
        previous = None
        for _ in range(8):
            img, page = self._see()
            if page != Page.PROMOTE:
                self._wait(.8)
                continue
            if read_text(img).find("hien khong co binh si nao", (.1, .2, .9, .45), .7):
                raise _End("NONE", "không có binh sĩ nào để thăng chức")
            troops = read_troops(img)
            if troops and previous is not None and [t.key for t in troops] == [t.key for t in previous]:
                return troops
            previous = troops
            self._wait(.6)
        self._fail("troops_unread", "không đọc được danh sách binh sĩ")

    def _pick(self, failed: Set) -> Optional[Troop]:
        """Loai cap thap nhat, dong nhat. Cap thap nam cuoi danh sach: danh sach dai thi keo xuong het roi do nguoc len."""
        troops = self._stable_troops()
        views = 0
        while max(t.tap[1] for t in troops) > LIST_BOTTOM - 2 * ROW_PITCH and views < 5:
            self._swipe((200, 400), (200, 130), "xem them loai linh")
            below = self._stable_troops()
            if [t.key for t in below] == [t.key for t in troops]:
                break
            troops, views = below, views + 1
        while True:
            good = [t for t in troops if t.level is not None and t.level <= MAX_LEVEL and t.key not in failed]
            if good:
                return min(good, key=lambda t: (t.level, -t.count))
            if views <= 0:
                return None
            self._swipe((200, 130), (200, 400), "xem lai phia tren")
            troops, views = self._stable_troops(), views - 1

    def _promote(self) -> None:
        failed: Set = set()
        for _ in range(6):
            troop = self._pick(failed)
            if troop is None:
                raise _End("NONE", "lính cấp I/II không thăng chức được (có thể thiếu tài nguyên)" if failed
                           else "không có lính cấp I/II")
            self._tap(troop.tap, f"chon linh cap {troop.level}, {troop.count} linh")
            if self._send(troop):
                return
            self._log(f"Khong gui duoc loai cap {troop.level} ({troop.count}): thu loai khac")
            failed.add(troop.key)
        self._fail("not_sent", "thử nhiều loại lính mà không gửi được")

    def _send(self, troop: Troop) -> bool:
        """Bam Thang chuc khi khung giua dung cap da chon va nut mau xanh la."""
        for _ in range(4):
            img, page = self._see()
            if page == Page.PROMOTE and chosen_level(img) == troop.level \
                    and button_color(img, promote_button(img)) == "green":
                break
            self._wait(.7)
        else:
            self._save(self._img, "button_not_ready")
            return False
        seconds = read_page_time(img)
        taps = unknown = 0
        for _ in range(14):
            if page in (Page.HOME, Page.RING):
                if self.ledger is not None:
                    self.ledger.mark_busy(seconds)
                took = f", xong sau {seconds // 3600} giờ {seconds % 3600 // 60} phút" if seconds else ""
                raise _End("SENT", f"đã gửi một đợt lính cấp {'I' * troop.level}{took}")
            if page == Page.PROMOTE and not unknown and taps < 2 and _ % 4 == 0:
                self._tap(promote_button(img), "Thang chuc")
                taps += 1
            elif page == Page.UNKNOWN:
                unknown += 1
                if unknown == 4:                     # cua so la (co the bao thieu tai nguyen): chi ESC
                    self._save(img, "after_promote")
                    self._esc("dong cua so la")
                    return False
            self._wait(.8)
            img, page = self._see()
        self._save(img, "promote_ignored")
        return False

    # -- ra ----------------------------------------------------------------------
    def _leave(self) -> None:
        unknown = home = 0
        for _ in range(10):
            self._check_stop()
            img, text = self._look()
            page = classify(img, text) if text else Page.UNKNOWN
            if page == Page.HOME:
                home += 1                            # nhin hai lan: vong menu co the dang mo ra
                if home >= 2:
                    return
                self._wait(.8)
                continue
            home = 0
            if page == Page.PROMOTE:
                self._esc("roi trang thang chuc")
            elif page == Page.RING:
                gate = find_gate(img)
                if gate is None:
                    self._wait(.8)
                else:
                    self._tap(gate, "dong vong menu")
            else:
                unknown += 1
                if unknown >= 4:
                    return                           # de bo phuc hoi cua App xu ly
                self._wait(1.0)
