"""seven_day_plan_task - nhan qua Ke Hoach 7 Ngay cua tai khoan moi.

Su kien chi ton tai 7 ngay dau. Bieu tuong "7" ben phai co hop qua do thi vao, nhan moi muc co nut Nhan mau xanh la,
theo nut noi "Di linh thuong" toi muc con lai, roi qua cac ngay khac co cham do. Khong con gi de nhan thi ra ngay.

Them theo ban ghi 2026-12-28:
- hop qua cuoi thanh tich diem: nhan moi o dang phat sang (cot thuong, va cot VIP neu da mo);
- "Nhiem vu khieu chien" (vong tron do goc tren trai): nhan qua; neu engine dua so nho (challenge_ledger) thi danh tung cap
  cho toi khi thua. Chi danh khi moi xe da ve (quan manh nhat); con xe o ngoai thi de luot sau. Thua thi hom do khong danh nua. Khong tang toc, khong vang, khong tich "khong con loi khuyen".
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import cv2
import numpy as np

import city_expansion_task as ce
from city_development_task import _peaks
from city_expansion_task import CityExpansionResult, CityExpansionTask, Counts, Screen, _Stop
from elite_monster import EliteMonster, find_set_out, game_day, on_home
from revival_plan_task import Point, _boxes, _hsv, red_pixels
from roi_adapter import get_viewport_insets
from screen_text import ScreenText, read_text

LOSSES_PER_DAY = 1               # thua khieu chien may tran trong mot ngay cua game thi thoi (tam chon, cho nguoi dung quyet)
RECALLS_PER_DAY = 2              # may lan thu goi quan ve trong ngay (ky nang chua co / dang hoi thi khong thu mai)
GONE_DAYS = 2                    # khong thay bieu tuong 7 ngay trong chung nay ngay: su kien da het, khong ghe dau luot nua
FAILS_PER_DAY = 3                # may lan khong danh duoc (het dao quan, man hinh la...) thi thoi trong ngay
BACK_ARROW = (27, 57)            # mui ten lui, cung hang voi tieu de; trang khieu chien khong nhan ESC
OUT = "con xe chua ve"
CHALLENGE_ICON = (38, 192)       # vong tron do "Nhiem vu khieu chien", bam theo dinh man hinh


def find_event_icon(img: np.ndarray) -> Tuple[Optional[Point], bool]:
    """(bieu tuong 7 ngay, co hop qua do hay khong)."""
    x0 = int(.80 * img.shape[1])
    found = _peaks(img[:, x0:], "icon_event7", .75)
    if not found:
        return None, False
    x, y = found[0][0] + x0, found[0][1]
    return (x, y), red_pixels(img, x - 8, y - 34, img.shape[1], y + 4) >= 25


def find_claims(img: np.ndarray) -> List[Point]:
    """Nut Nhan mau xanh la (Tiep tuc mau xanh duong)."""
    h, s, v = _hsv(img)
    mask = (h > 28) & (h < 48) & (s > 120) & (v > 60) & (v < 200)
    mask[:int(.58 * img.shape[0])] = False
    mask[:, :int(.75 * img.shape[1])] = False
    closed = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 15), np.uint8))
    # Hang cuoi bi nut noi "Di linh thuong" che ben trai: bam nua phai cua nut.
    return sorted(((x + bw - 24, y + bh // 2) for x, y, bw, bh in _boxes(closed, 900) if bw >= 45 and 22 <= bh <= 36),
                  key=lambda p: p[1])


def find_marked_days(img: np.ndarray) -> List[Point]:
    """Cac ngay co cham do; tra ve diem bam tren tab do."""
    h, s, v = _hsv(img)
    mask = ((h < 6) | (h > 174)) & (s > 190) & (v > 120)
    mask[:int(.085 * img.shape[0])] = mask[int(.13 * img.shape[0]):] = False
    return sorted((max(12, x - 12), y + 20) for x, y, bw, bh in _boxes(mask, 25) if bw <= 16 and bh <= 16)


# -- phan thuong tich diem va nhiem vu khieu chien (khung 400 rong, vien den 39 px) --------------------------
class Extra(str, Enum):
    POINTS = "POINTS"            # popup "Phan thuong tich diem"
    CHALLENGE = "CHALLENGE"      # trang "Muc tieu cua ..."
    TARGET = "TARGET"            # bang quai tren ban do, nut do "Cong"
    FORMATION = "FORMATION"
    REMINDER = "REMINDER"        # "Nhac nho chien luc"
    MAP = "MAP"


def classify_extra(text: ScreenText) -> Optional[Extra]:
    """Chi nhan bo cuc va chu co dinh: ten nhan vat (Tifa...) co the doi theo su kien."""
    f = text.find
    if f("nhac nho chien luc", (.2, .12, .8, .32), .75):
        return Extra.REMINDER
    if f("phan thuong tich diem", (.2, .10, .8, .28), .75):
        return Extra.POINTS
    if f("phan thuong khieu chien", (.2, .45, .8, .65), .75):
        return Extra.TARGET
    if f("tat ca", (.05, .10, .35, .22), .75) and f("xuat phat", (.6, .9, 1, 1), .7):
        return Extra.FORMATION
    if f("manh hieu ung da nhan", (.1, .55, .9, .80), .7) or f("tieu diet muc tieu", (0, .62, .8, 1), .7):
        return Extra.CHALLENGE
    return None


def find_points_gift(img: np.ndarray) -> Optional[Point]:
    """Chan dung cuoi thanh tich diem khi co hop qua do o goc; phan nay cua trang bam theo day man hinh."""
    y = img.shape[0] - 420
    return (321, y + 24) if red_pixels(img, 336, y - 10, 358, y + 11) >= 60 else None


def _ring_share(mask: np.ndarray, cx: int, cy: int, radii: Tuple[int, ...], shifts: Tuple[int, ...]) -> float:
    """Phan lon nhat cua mot vong tron (72 diem) nam tren mask, thu vai ban kinh va vai tam lech nhau it diem anh."""
    turn = np.linspace(0, 2 * np.pi, 72, endpoint=False)
    best = 0.0
    for r in radii:
        for dx in shifts:
            for dy in shifts:
                ys, xs = (cy + dy + r * np.sin(turn)).round().astype(int), (cx + dx + r * np.cos(turn)).round().astype(int)
                best = max(best, float(mask[ys, xs].mean()))
    return best


def find_challenge_icon(img: np.ndarray) -> Tuple[Optional[Point], bool]:
    """(vong tron do "Nhiem vu khieu chien", co hop qua do hay khong)."""
    x, y = CHALLENGE_ICON
    h, s, v = _hsv(img[y - 38:y + 39, x - 38:x + 39])
    red = ((h < 14) | (h > 168)) & (s > 130) & (v > 110)
    share = _ring_share(red, 38, 38, (26, 27, 28), (-2, 0, 2))
    if share < .6:                                    # do that: vong tron >= .74
        # Tu 2027-01-01 game phu vong sang xanh va ban tay huong dan len bieu tuong, vong do chi con lo mot phan.
        # Do that: 46 anh may farm co xanh >= .65 va do >= .19; 1.051 anh khac khong anh nao co ca hai.
        blue = (h >= 92) & (h <= 128) & (s > 50) & (v > 150)
        if share < .12 or _ring_share(blue, 38, 38, (31, 32, 33, 34), (-3, -2, -1, 0, 1, 2, 3)) < .55:
            return None, False
    return (x, y), red_pixels(img, 59, 158, 77, 177) >= 60


def find_glowing_cells(img: np.ndarray) -> List[Point]:
    """O qua co vien vang sang = nhan duoc. Vien nhap nhay: do sang do duoc 188-253; o khoa va o da tich <= 136."""
    h, s, v = _hsv(img)
    yellow = (h > 15) & (h < 36) & (s > 45) & (v > 165)
    out: List[Point] = []
    for x0, x1 in ((106, 157), (288, 339)):
        band = yellow[:, x0:x1]
        left = band[:, :12].any(axis=1)
        rows = np.flatnonzero(band[:, 6:-6].mean(axis=1) >= .6)
        edges: List[int] = []
        for y in rows:                                # vien day 1-3 px: gop lai
            if not edges or y - edges[-1] > 6:
                edges.append(int(y))
        for top, bottom in zip(edges, edges[1:]):
            # Hai canh ben phai lien nhau: tranh ghep canh duoi cua o tren voi canh tren cua o duoi.
            if 38 <= bottom - top <= 50 and left[top:bottom].mean() >= .8:
                out.append(((x0 + x1) // 2, (top + bottom) // 2))
    return sorted(out, key=lambda p: (p[0], p[1]))


def find_go_on(img: np.ndarray) -> Optional[Point]:
    """Nut Tiep tuc xanh duong dau tien o cot phai (cung cho voi nut Nhan)."""
    h, s, v = _hsv(img)
    mask = (h > 95) & (h < 118) & (s > 90) & (v > 70)
    mask[:int(.58 * img.shape[0])] = False
    mask[:, :int(.75 * img.shape[1])] = False
    closed = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 15), np.uint8))
    spots = sorted((y + bh // 2, x + bw // 2) for x, y, bw, bh in _boxes(closed, 900) if bw >= 45 and 22 <= bh <= 36)
    return (spots[0][1], spots[0][0]) if spots else None


def find_attack(img: np.ndarray) -> Optional[Point]:
    """Nut do "Cong" giua bang quai."""
    h, s, v = _hsv(img)
    mask = ((h < 9) | (h > 170)) & (s > 120) & (v > 70)
    mask[:int(.58 * img.shape[0])] = mask[int(.75 * img.shape[0]):] = False
    closed = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 15), np.uint8))
    for x, y, bw, bh in _boxes(closed, 1500):
        if 90 <= bw <= 140 and 20 <= bh <= 40 and abs(x + bw / 2 - img.shape[1] / 2) <= 14:
            return x + bw // 2, y + bh // 2
    return None


class ChallengeLedger:
    """Theo tai khoan: hom nay da thua khieu chien chua, da danh het cap chua, may lan khong danh duoc."""

    PREFIX = "seven_day_challenge:"

    def __init__(self, storage, account_id: str, clock: Callable[[], float] = time.time):
        self._storage, self._key, self._clock = storage, f"{self.PREFIX}{account_id}", clock

    def _today(self) -> dict:
        data, day = self._storage.load_raw_setting(self._key), game_day(self._clock())
        if isinstance(data, dict) and data.get("day") == day:
            return dict(data)
        gone = data.get("gone_days") if isinstance(data, dict) else None      # chi so nay giu qua ngay
        return {"day": day, "gone_days": gone} if gone else {"day": day}

    def is_due(self) -> bool:
        today = self._today()
        return not today.get("done") and int(today.get("losses") or 0) < LOSSES_PER_DAY \
            and int(today.get("fails") or 0) < FAILS_PER_DAY

    def early_due(self) -> bool:
        """Co dang ghe dau luot chay khong: con danh duoc hom nay va su kien chua duoc biet la da het."""
        today = self._today()
        return self.is_due() and not (today.get("gone") or today.get("no_challenge")) \
            and int(today.get("gone_days") or 0) < GONE_DAYS

    def can_recall(self) -> bool:
        return int(self._today().get("recalls") or 0) < RECALLS_PER_DAY

    def note_recall_try(self) -> None:
        self._add("recalls")

    def note_no_challenge(self) -> None:
        self._add("no_challenge")

    def note_event(self, seen: bool) -> None:
        """Co thay bieu tuong 7 ngay hay khong; moi ngay chi tinh mot lan khong thay."""
        today = self._today()
        if seen and (today.get("gone") or today.get("gone_days")):
            self._storage.save_raw_setting(self._key, {k: v for k, v in today.items() if k not in ("gone", "gone_days")})
        elif not seen and not today.get("gone"):
            self._storage.save_raw_setting(
                self._key, {**today, "gone": 1, "gone_days": int(today.get("gone_days") or 0) + 1})

    def _add(self, key: str) -> None:
        today = self._today()
        self._storage.save_raw_setting(self._key, {**today, key: int(today.get(key) or 0) + 1})

    def note_loss(self) -> None:
        self._add("losses")

    def note_failure(self) -> None:
        self._add("fails")

    def note_done(self) -> None:
        self._add("done")


def worth_a_visit(first: Optional[dict], ruins_ran: bool = False) -> bool:
    """Dau luot chay co nen mo game xem khieu chien khong. first: do engine dua (ProfileRunner._challenge_first).

    Co thu thap ma hom nay het luot goi quan thi chac chan con xe o ngoai, tru khi phe tich vua goi ve xong."""
    if not first or not first["challenge_ledger"].early_due():
        return False
    if ruins_ran or first.get("_on_recall") is None:
        return True
    return first["challenge_ledger"].can_recall() and not first["_ruins_ledger"].recalled_today()


class _NoFight(Exception):
    """Khong danh (tiep) duoc; qua da nhan van giu, task van ket thuc binh thuong."""


class _NoChallenge(_NoFight):
    """Trang su kien khong co vong tron khieu chien."""


class _Later(_NoFight):
    """Chua phai luc danh (con xe o ngoai, khong doc chac duoc danh sach): de luot sau, khong tinh la thua hay loi."""


@dataclass
class SevenDayPlanConfig:
    max_runtime_s: float = 420.0
    battle_timeout_s: float = 60.0
    settle_s: float = 1.4
    poll_s: float = 1.0
    max_same_screen: int = 6
    accept_protection_loss: bool = False
    challenge_ledger: Any = None             # engine dua vao; khong co thi chi nhan qua, khong danh
    challenge_runtime_s: float = 900.0       # tong thoi gian cho cac tran (moi tran khoang 90-120 giay), tinh rieng
    fight_first: bool = False                # dau luot chay: chi danh khieu chien, viec nhan qua de buoc thuong
    call_home: Any = None                    # goi moi xe ve bang ky nang trieu hoi (engine dua vao khi co thu thap theo sau)
    dry_run: bool = False


class SevenDayPlanTask(CityExpansionTask):
    def __init__(self, adapter=None, config: Optional[SevenDayPlanConfig] = None, **kwargs):
        super().__init__(adapter, config or SevenDayPlanConfig(), **kwargs)
        self.stats = Counts(claims=0, days=0)
        self._fight_until = 0.0

    def _reset_flow(self) -> None:
        super()._reset_flow()
        self._visited = False
        self._opened = False
        self._open_waits = 0
        self._misses = 0
        self._jumps = 0
        self._moves = 0
        self._days_done: Set[int] = set()
        self._day: Optional[int] = None
        self._day_scrolled = False
        self._stones: Set[int] = set()
        self._point_opens = 0
        self._point_swipes = 0
        self._challenge_opens = 0
        self._quiet = 0                               # so lan nhin lien nhau khong thay gi de nhan (vien nhap nhay, trang ve dan)
        self._has_challenge: Optional[bool] = None   # trang su kien co vong tron khieu chien khong
        self._fought = False
        self._called = False                         # da goi quan ve trong lan chay nay

    def _loop(self) -> None:
        if not self.config.fight_first:
            super()._loop()
            return
        if not self._challenge_due():
            raise _Stop(CityExpansionResult.COMPLETED, "Khieu chien 7 ngay: hom nay khong con luot")
        try:
            note = self._challenge_round()
        except (_Stop, InterruptedError):
            raise
        except Exception as exc:                     # chang nay khong bao gio lam hong kich ban
            self._log("FIGHT", f"loi {type(exc).__name__}: {exc}")
            self.config.challenge_ledger.note_failure()
            note = "loi, de luot sau"
        raise _Stop(CityExpansionResult.COMPLETED, f"Khieu chien 7 ngay: {note}")

    def _note_event(self, seen: bool) -> None:
        if self.config.challenge_ledger is not None:
            self.config.challenge_ledger.note_event(seen)

    def status(self) -> Dict[str, Any]:
        return {**super().status(), "task_key": "seven_day_plan_task"}

    def _signature(self, screen):
        return screen, tuple(self.stats.values()), self._moves, self._visited

    def _recognise(self, img):
        text, screen = super()._recognise(img)
        # Tieu de "Ke hoach 7 ngay" van doc duoc phia sau popup nen lop goc co the tra ve EVENT.
        if screen in (Screen.EVENT, Screen.UNKNOWN):
            if text.find("ngai da nhan duoc", (0, .20, 1, .45), .68):
                return text, Screen.REWARD
            extra = classify_extra(text)
            if extra in (Extra.POINTS, Extra.CHALLENGE):
                return text, extra
        return text, screen

    def _handlers(self):
        away = lambda i, t: self._esc("khong thuoc task nay")       # noqa: E731
        return {**super()._handlers(), Screen.EVENT: self._on_event, Extra.POINTS: self._on_points,
                Extra.CHALLENGE: self._on_challenge, Screen.RESCUE_PLAN: away, Screen.FORMATION: away,
                Screen.UPGRADE: away, Screen.SPEEDUP: away, Screen.BUILD_TEAM: away, Screen.CHEST: away,
                Screen.CONQUER: away, Screen.BATTLE_WON: away, Screen.WASTE_CONFIRM: away}

    def _on_city(self, img, text) -> None:
        try:
            self._city_step(img, text)
        except _Stop as stop:
            if stop.result != CityExpansionResult.COMPLETED or self._fought or self._has_challenge is False \
                    or not self._challenge_due() or find_event_icon(img)[0] is None:
                raise
            self._fought = True
            note = self._challenge_round()
            raise _Stop(stop.result, f"{stop.summary}; khieu chien: {note}") from None

    def _city_step(self, img, text) -> None:
        self._still_esc = 0
        if self._visited and not self._opened and self._open_waits < 8:
            self._open_waits += 1                     # bang mo cham: roi di luc nay thi bang hien len sau, ESC khong dong duoc
            self._moves += 1
            self._wait(self.config.poll_s)
            return
        if self._visited:
            raise _Stop(CityExpansionResult.COMPLETED, f"Da nhan {self.stats['claims']} phan qua Ke hoach 7 ngay")
        icon, gift = find_event_icon(img)
        if icon is None and self._misses < 3:
            self._misses += 1
            self._moves += 1
            self._wait(self.config.poll_s)
            return
        self._note_event(icon is not None)
        if icon is None:
            raise _Stop(CityExpansionResult.COMPLETED, "Khong thay Ke hoach 7 ngay (da het 7 ngay)")
        if not gift:
            raise _Stop(CityExpansionResult.COMPLETED, "Ke hoach 7 ngay chua co qua moi")
        self._visited = True
        self._tap(icon, "Ke hoach 7 ngay (co qua)")

    def _on_event(self, img, text) -> None:
        self._visited = self._opened = True
        h, w = img.shape[:2]
        claims = find_claims(img)
        if claims and self.stats["claims"] < 80:
            self.stats["claims"] += 1
            self._jumps = 0
            self._tap(claims[0], "Nhan")
            return
        jump = text.find("di linh thuong", (.2, .90, .8, .98), .66)
        if jump and self._jumps < 4:
            self._jumps += 1
            self._moves += 1
            self._tap(jump.center, "Di linh thuong")
            return
        for x, y in find_marked_days(img):
            key = x // 40
            if key not in self._days_done:
                self._days_done.add(key)
                self.stats["days"] += 1
                self._jumps = 0
                self._moves += 1
                self._tap((x, y), "Ngay co cham do")
                return
        if not self._day_scrolled:                    # ngay 5-7 nam ngoai mep phai
            self._day_scrolled = True
            self._days_done.clear()
            self._moves += 1
            self._log("SCROLL", "xem cac ngay sau")
            if not self.config.dry_run:
                self.adapter.swipe(round(.90 * w), round(.121 * h), round(.25 * w), round(.121 * h), 600)
            self._wait(self.config.settle_s)
            return
        points = find_points_gift(img)
        if points and self._point_opens < 3:
            self._point_opens += 1
            self._moves += 1
            self._tap(points, "Hop qua cuoi thanh tich diem")
            return
        icon, gift = find_challenge_icon(img)
        self._has_challenge = icon is not None
        if gift and self._challenge_opens < 2:
            self._challenge_opens += 1
            self._moves += 1
            self._tap(icon, "Nhiem vu khieu chien (co qua)")
            return
        super()._on_event(img, text)

    def _look_again(self) -> bool:
        """True = nhin them lan nua; du 3 lan khong thay gi moi roi trang."""
        self._moves += 1
        self._quiet = (self._quiet + 1) % 3
        if self._quiet:
            self._wait(self.config.poll_s)
        return bool(self._quiet)

    def _on_points(self, img, text) -> None:
        cells = find_glowing_cells(img)
        if cells and self.stats["points"] < 30:
            self.stats["points"] += 1
            self._quiet = 0
            self._tap(cells[0], "O tich diem phat sang")
            return
        if self._look_again():
            return
        if self._point_opens > self._point_swipes + 1 and not self.config.dry_run:
            # Mo lai ma hop qua van con: o nhan duoc nam duoi mep danh sach.
            self._point_swipes += 1
            h, w = img.shape[:2]
            self._log("SCROLL", "xem cac moc tich diem phia duoi")
            self.adapter.swipe(w // 2, round(.72 * h), w // 2, round(.40 * h), 600)
            self._wait(self.config.settle_s)
            return
        self._esc("dong Phan thuong tich diem")

    def _on_challenge(self, img, text) -> None:
        claims = find_claims(img)
        if claims and self.stats["trophies"] < 40:
            self.stats["trophies"] += 1
            self._quiet = 0
            self._tap(claims[0], "Nhan (khieu chien)")
            return
        if self._look_again():
            return
        self._tap(BACK_ARROW, "Mui ten quay lai (khieu chien)")

    # -- danh khieu chien ----------------------------------------------------------------------------
    def _challenge_due(self) -> bool:
        ledger = self.config.challenge_ledger
        return ledger is not None and not self.config.dry_run and bool(ledger.is_due())

    def _challenge_round(self) -> str:
        """Tu thanh pho ra ban do, danh tung cap toi khi thua / het cap / het gio, roi ve lai thanh pho."""
        self._fight_until = time.time() + self.config.challenge_runtime_s
        won = 0
        try:
            self._reach(Extra.MAP)
            if self.config.fight_first and not self._event_on_map():
                self._go_home()
                return "khong thay su kien 7 ngay"
            while True:
                away = self._fleets_away()                  # xem truoc, nhung van phai biet tran vua roi thang hay thua
                if away and won == self.stats["fights"]:
                    if away != OUT or not self._can_call_home():
                        raise _Later(away)
                    # Ky nang chi dung mot lan moi ngay: phai thay tan mat con muc tieu de danh roi moi goi quan ve.
                    if self._challenge_page()[1] is None:
                        self.config.challenge_ledger.note_done()
                        note = "khong con muc tieu nao"
                        break
                    self._call_home()
                    continue
                claimed, target = self._challenge_page()
                if won < self.stats["fights"]:              # chuyen vua roi thang hay thua
                    if not claimed:
                        self._back_to_event()               # qua co the hien cham: mo lai trang mot lan
                        claimed, target = self._challenge_page()
                    if not claimed:
                        self.config.challenge_ledger.note_loss()
                        note = f"thang {won} tran, thua tran sau"
                        break
                    won = self.stats["fights"]
                if target is None:
                    self.config.challenge_ledger.note_done()
                    note = f"thang {won} tran, khong con muc tieu nao"
                    break
                if away:
                    raise _Later(away)
                if self._fight_until - time.time() < 240:
                    note = f"thang {won} tran, het gio, lan sau danh tiep"
                    break
                self._send_army(target)
                self._wait_army_home()
        except _NoChallenge as stop:
            note = f"thang {won} tran, dung vi {stop}"
            if self.config.fight_first:
                self.config.challenge_ledger.note_no_challenge()
            else:
                self._save_fight_frame()
                self.config.challenge_ledger.note_failure()
        except _Later as stop:
            note = f"thang {won} tran, de luot sau vi {stop}"
        except _NoFight as stop:
            note = f"thang {won} tran, dung vi {stop}"
            self._save_fight_frame()
            self.config.challenge_ledger.note_failure()
        self._log("FIGHT", note)
        self._go_home()
        return note

    def _event_on_map(self) -> bool:
        for _ in range(4):
            img, _, page = self._await({Extra.MAP}, 6)
            if page == Extra.MAP and find_event_icon(img)[0] is not None:
                self._note_event(True)
                return True
            self._wait(self.config.poll_s)
        if page == Extra.MAP:                        # man hinh la thi chua biet gi ve su kien
            self._note_event(False)
        return False

    def _can_call_home(self) -> bool:
        return self.config.fight_first and self.config.call_home is not None and not self._called \
            and self.config.challenge_ledger.can_recall()

    def _call_home(self) -> None:
        from troop_recall import HOME, RECALLED
        self._called = True
        self._reach(Extra.MAP)
        self.config.challenge_ledger.note_recall_try()
        status = self.config.call_home()
        self._wait(0)                                # nguoi dung bam Dung trong luc goi quan
        self._log("FIGHT", f"goi quan ve: {status}")
        if status not in (HOME, RECALLED):
            raise _Later("khong goi duoc quan ve")
        self._reach(Extra.MAP)

    def _save_fight_frame(self) -> None:
        img = getattr(self, "_fight_img", None)
        if img is not None:
            try:
                from aoz_desktop.core.debug_frames import save_debug_frame
                save_debug_frame(img, "", "seven_day_plan_task", "challenge")
            except Exception:
                self._log("FIGHT", "khong luu duoc anh")

    def _look(self):
        """(anh, chu, man hinh); man hinh la Extra, Screen hoac Screen.UNKNOWN."""
        for _ in range(6):
            img = self._next_frame()
            if img is not None and getattr(img, "size", 0):
                break
            self._wait(self.config.poll_s)
        else:
            raise _NoFight("khong chup duoc man hinh")
        self._fight_img = img
        text = read_text(img)
        if text.find("ngai da nhan duoc", (0, .20, 1, .45), .68):
            return img, text, Screen.REWARD
        page = classify_extra(text)
        if page is None:
            if text.find("ke hoach 7 ngay", (.2, 0, .8, .10), .8):
                page = Screen.EVENT
            elif ce.find_build_team_icon(img, .66) is not None:
                page = Screen.CITY
            elif self._menu_shown(img):
                page = Extra.MAP
            else:
                page = ce.classify(img, text)
        return img, text, page

    @staticmethod
    def _game(img: np.ndarray) -> Tuple[np.ndarray, int]:
        """Phan game khong co vien den tren, va be day vien do."""
        top = get_viewport_insets(img.shape[0])[0]
        return img[top:], top

    def _menu_shown(self, img) -> bool:
        game, _ = self._game(img)
        return EliteMonster._menu_lit(game) and any(on_home(read_text(game, (0, .95, 1, 1), scale)) for scale in (3, 4, 2))

    def _await(self, wanted, looks: int = 10):
        """Nhin toi khi thay mot trong cac man hinh can; quang cao bat len thi dong."""
        from daily_job import close_advert
        strange = 0
        for _ in range(looks):
            img, text, page = self._look()
            if page in wanted:
                break
            strange = strange + 1 if page in (Screen.UNKNOWN, Screen.BANNER, Screen.OFFER) else 0
            if strange == 5 and close_advert(self, img):
                strange = 0
                continue
            self._wait(self.config.poll_s)
        return img, text, page

    def _reach(self, goal) -> None:
        """Ve ban do hoac thanh pho; nhin truoc moi lan bam, khong ESC o hai man hinh nay."""
        unknown = 0
        for _ in range(24):
            img, text, page = self._look()
            h, w = img.shape[:2]
            if page == goal:
                return
            if page in (Screen.CITY, Extra.MAP):
                self._tap((.075 * w, .947 * h), "doi thanh pho / ban do")
                self._await({goal}, 6)
            elif page in (Screen.EVENT, Extra.CHALLENGE):
                self._tap(BACK_ARROW, "Mui ten quay lai")
            elif page in (Screen.REWARD, *Extra):
                self._esc(f"dong {page.value}")
            elif page == Screen.EXIT_GAME:
                self._on_exit_game(img, text)
            else:
                unknown += 1
                if unknown >= 8:
                    break
                self._await({goal, Screen.CITY, Extra.MAP}, 6)
        raise _NoFight("khong ve duoc " + ("ban do" if goal == Extra.MAP else "thanh pho"))

    def _go_home(self) -> None:
        try:
            self._reach(Screen.CITY)
        except _NoFight as stop:
            self._log("FIGHT", str(stop))              # task sau tu tim duong ve

    def _marches(self, img):
        """Thanh hanh quan; thong bao he thong che danh sach duoc tim bang ca dau X lan chu (dau X phai tim tren khung
        con vien, nen khong dung ket qua cua read_marches)."""
        from fleet_tracker import FleetTracker
        from ruins_exploration import read_marches
        game = self._game(img)[0]
        view = read_marches(game)
        view.hidden = FleetTracker.find_broadcast_close(img) is not None or \
            any(read_text(game, (.15, .04, .95, .24), scale).find("truyen thanh he thong", threshold=.65) for scale in (3, 2))
        return view

    @staticmethod
    def _row_words(game: np.ndarray) -> bool:
        """Con doc duoc chu cua mot thanh hanh quan (thanh mo, nut khac mau...): coi nhu con xe o ngoai."""
        text = read_text(game, (0, .10, .5, .36), 3)
        return any(text.find(words, threshold=.75) for words in
                   ("tang toc", "thu thap", "cong (tren duong)", "(quay ve)", "tien hanh", "nhieu hon"))

    def _fleets_away(self) -> Optional[str]:
        """Chi danh khi MOI xe da ve (nguoi dung chon 2026-12-28). None = doc ro ba lan lien nhau la khong con xe nao;
        con lai la ly do de luot sau. Danh sach bi gap hoac bi che la khong biet, khong phai la khong co."""
        clear = 0
        for _ in range(40):                           # thong bao he thong che danh sach toi khoang mot phut
            img, _, page = self._await({Extra.MAP}, 6)
            if page != Extra.MAP:
                raise _NoFight("khong thay ban do")
            view = self._marches(img)
            if view.attacks or view.others or view.folded:
                return OUT
            if not view.hidden and self._row_words(self._game(img)[0]):
                return OUT
            clear = 0 if view.hidden else clear + 1
            if clear >= 3:
                return None
            self._wait(2.0 if view.hidden else self.config.poll_s)
        return "khong doc duoc danh sach hanh quan"

    def _back_to_event(self) -> None:
        self._tap(BACK_ARROW, "Mui ten quay lai")
        self._await({Screen.EVENT}, 6)

    def _challenge_page(self) -> Tuple[int, Optional[Point]]:
        """Mo trang khieu chien, nhan het qua. Tra ve (so qua vua nhan, nut Tiep tuc dau tien)."""
        claimed = opens = icons = quiet = 0
        for _ in range(40):
            img, text, page = self._look()
            if page == Extra.MAP:
                spot = find_event_icon(img)[0]
                if spot is None or opens >= 3:
                    icons += 1
                    if icons >= 4:
                        raise _NoFight("khong mo duoc Ke hoach 7 ngay tu ban do")
                    self._wait(self.config.poll_s)
                    continue
                opens += 1
                self._tap(spot, "Ke hoach 7 ngay")
                self._await({Screen.EVENT}, 8)
            elif page == Screen.EVENT:
                spot = find_challenge_icon(img)[0]
                if spot is None or icons >= 4:
                    icons += 1
                    if icons >= 6:
                        raise _NoChallenge("khong thay Nhiem vu khieu chien")
                    self._wait(self.config.poll_s)
                    continue
                icons += 1
                self._tap(spot, "Nhiem vu khieu chien")
                self._await({Extra.CHALLENGE}, 8)
            elif page == Extra.CHALLENGE:
                claims = find_claims(img)
                if claims:
                    quiet = 0
                    if claimed >= 20:
                        raise _NoFight("bam Nhan ma qua khong mat")
                    claimed += 1
                    self.stats["trophies"] += 1
                    self._tap(claims[0], "Nhan (khieu chien)")
                    self._await({Screen.REWARD}, 4)
                    continue
                quiet += 1
                if quiet >= 2:                        # trang ve dan: hai lan nhin deu khong co nut Nhan
                    return claimed, find_go_on(img)
                self._wait(self.config.poll_s)
            elif page in (Screen.REWARD, Extra.POINTS):
                self._esc(f"dong {page.value}")
            else:
                self._await({Extra.CHALLENGE, Screen.EVENT, Extra.MAP, Screen.REWARD}, 8)
        raise _NoFight("khong doc duoc trang khieu chien")

    def _send_army(self, target: Point) -> None:
        """Tiep tuc > Cong > 100% quan > Xuat phat > Kien quyet xuat phat, xong khi ban do hien thanh Cong."""
        from ruins_exploration import fleets_out
        self._tap(target, "Tiep tuc (muc tieu khieu chien)")
        for _ in range(3):
            img, text, page = self._await({Extra.TARGET}, 10)
            spot = find_attack(img) if page == Extra.TARGET else None
            if spot is None:
                self._wait(self.config.poll_s)
                continue
            self._tap(spot, "Cong")
            if self._await({Extra.FORMATION}, 8)[2] == Extra.FORMATION:
                break
        else:
            raise _NoFight("khong mo duoc man hinh doi hinh")
        self._travel = self._full_army()
        presses = sure = other = 0
        self._sent_at = time.time()
        for _ in range(24):
            img, text, page = self._look()
            game, top = self._game(img)
            if page == Extra.FORMATION:
                spot = find_set_out(game)
                if spot and presses < 3:
                    presses += 1
                    self._sent_at = time.time()
                    self._tap((spot[0], spot[1] + top), "Xuat phat")
                    continue
            elif page == Extra.REMINDER:
                go = text.find("kien quyet xuat phat", (.2, .5, .8, .85), .7) \
                    or read_text(img, (.2, .6, .8, .8), 3).find("kien quyet xuat phat", threshold=.7)
                if go and sure < 3:
                    sure += 1
                    self._sent_at = time.time()
                    self._tap(go.center, "Kien quyet xuat phat")
                    continue
            elif page == Extra.MAP and presses:
                if self._marches(img).attacks:
                    self.stats["fights"] += 1
                    return
                other += 1
                if other >= 8:
                    raise _NoFight("ra ban do nhung khong thay dao quan nao len duong")
            elif presses:
                if fleets_out(game):
                    self._esc("dong bang het dao quan")       # hai nut dan toi VIP va Xuong xe: khong bam
                    raise _Later("het dao quan xuat chinh")
                other += 1
                if other >= 8:
                    raise _NoFight("gap cua so la sau khi bam Xuat phat")
            self._wait(self.config.poll_s)
        raise _NoFight("bam Xuat phat khong an")

    def _full_army(self) -> Optional[int]:
        """Bao dam 100% quan; tra ve so giay di mot chieu. Man nay mo ra o 1% roi moi dien quan."""
        from ruins_exploration import find_slider_knob, read_formation
        partial = drags = empty = 0
        for _ in range(16):
            img, _, page = self._look()
            game, top = self._game(img)
            army = read_formation(game) if page == Extra.FORMATION else None
            if army and army.own and army.percent == 100:
                self._log("FIGHT", f"quan minh {army.own}, di {army.travel}s")
                return army.travel
            if army and army.own == 0:
                empty += 1
                if empty >= 4:
                    raise _NoFight("khong con quan de gui")
            partial = partial + 1 if army and army.percent is not None and army.percent < 100 else 0
            if partial >= 3 and drags < 3:
                knob = find_slider_knob(game)
                if knob:
                    drags, partial = drags + 1, 0
                    self._log("FIGHT", f"keo quan tu {army.percent}% len 100%")
                    self.adapter.swipe(knob[0], knob[1] + top, 222, knob[1] + top, 600)
                    self._wait(self.config.settle_s)
                    continue
            self._wait(self.config.poll_s)
        raise _NoFight("khong doc ro doi hinh hoac khong chon duoc 100% quan")

    def _wait_army_home(self) -> None:
        """Quan da ve khi hai lan nhin lien nhau khong con thanh Cong va da qua du thoi gian di + ve."""
        least = self._sent_at + 2 * (self._travel or 30) - 6
        limit = self._sent_at + 2 * (self._travel or 60) + 150
        gone, fighting = 0, True
        while time.time() < limit:
            img, _, page = self._look()
            if page == Extra.MAP:
                view = self._marches(img)
                fighting = bool(view.attacks)
                gone = gone + 1 if not (view.attacks or view.hidden or view.folded) else 0
                if gone >= 2 and time.time() >= least:
                    return
            elif page in (Screen.UNKNOWN, Screen.BANNER, Screen.OFFER):
                self._await({Extra.MAP}, 6)               # dong quang cao neu co
            elif page != Screen.REWARD:
                self._reach(Extra.MAP)
            self._wait(3.0)
        if self._travel and not fighting:
            return                                       # danh sach bi gap / bi che, nhung da qua xa gio quan phai ve
        raise _NoFight("cho qua lau ma quan chua ve")
