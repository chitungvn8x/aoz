"""tech_research - Nghien cuu cong nghe o Trung tam khoa hoc (viec con cua Nhiem vu hang ngay).

Lan dau trong ngay di qua the nhiem vu, cac lan sau keo ban do toi toa nha. Trong nhanh nguoi dung chon, lay cong nghe
du dieu kien dau tien (trai -> phai, roi xuong duoi); nhanh do het thi xem cac nhanh con lai. Phong dang ban thi nho gio
xong de cac lan thuc sau khong phai vao xem.
Khong bao gio dung vang: chi bam nut xanh duong doc duoc chu "Nghien cuu"; tang toc chi dung loai mau cam danh rieng cho
nghien cuu, khi nguoi dung bat. Nhan dien man hinh dung chung voi Ke hoach phuc hung (revival_plan_task).
Theo ban ghi 20261228_145258 (Note10+).
"""
from __future__ import annotations

import os
import time
from collections import Counter
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

import cv2
import numpy as np

import city_expansion_task as ce
import revival_plan_task as rp
from city_expansion_task import Screen
from daily_config import text as config_text, ticked
from daily_job import CardOutcome, DailyJob, Stopped, add_failure, close_advert, failed_enough, on_home
from elite_monster import Point, game_day
from revival_plan_task import Page
from roi_adapter import get_viewport_insets
from screen_text import ScreenText, parse_duration, read_text

_HERE = os.path.dirname(os.path.abspath(__file__))
CARD = "nghien cuu cong nghe"
TOP = 39                         # cac ham nhan dien dung chung do tren khung co vien den 39 px phia tren
#            ten hien thi, tieu de trang, vi tri nut (ti le phan game)
BRANCHES = {"resources": ("Tài nguyên", "tai nguyen", (.27, .285)),
            "development": ("Phát triển", "phat trien", (.735, .285)),
            "defense": ("Phòng ngự thành phố", "phong ngu thanh pho", (.27, .585)),
            "military": ("Quân sự", "quan su", (.735, .585))}
BACK_ARROW = (27, 17)
MAX_BUSY_S = 40 * 86400
UNREAD_BUSY_S = 3600             # khong doc duoc gio xong: mot tieng sau xem lai
NOTHING_AGAIN_S = 4 * 3600       # khong cong nghe nao du dieu kien: tai nguyen va cap toa nha doi cham
MAX_STARTS = 12
MAX_SCROLLS = 12
INSIDE = (Page.SCIENCE, Page.SCIENCE_TREE, Page.SCIENCE_START, Page.SCIENCE_BUSY)


class ResearchLedger:
    """Theo tai khoan: gio nghien cuu dang chay xong, va hom nay da di qua the nhiem vu chua."""

    PREFIX = "tech_research:"

    def __init__(self, storage, account_id: str, clock: Callable[[], float] = time.time):
        self._storage, self._key, self._clock = storage, f"{self.PREFIX}{account_id}", clock

    def _load(self) -> dict:
        data = self._storage.load_raw_setting(self._key)
        return data if isinstance(data, dict) else {}

    def _save(self, **changes) -> None:
        self._storage.save_raw_setting(self._key, {**self._load(), **changes})

    def is_due(self, config: Optional[dict] = None) -> bool:
        data, now = self._load(), self._clock()
        if failed_enough(data, now):
            return False
        ready = data.get("ready_at")
        return not isinstance(ready, (int, float)) or not now < ready <= now + MAX_BUSY_S

    def card_open(self) -> bool:
        return self._load().get("card_day") != game_day(self._clock())

    def note_card(self) -> None:
        self._save(card_day=game_day(self._clock()))

    def mark_busy(self, seconds: Optional[int]) -> None:
        self._save(ready_at=self._clock() + (seconds or UNREAD_BUSY_S), fails=0)

    def mark_nothing(self) -> None:
        self._save(ready_at=self._clock() + NOTHING_AGAIN_S, fails=0)

    def note_failure(self) -> None:
        self._storage.save_raw_setting(self._key, add_failure(self._load(), self._clock()))


# ---------------------------------------------------------------------------
# Nhan dien (anh da cat vien den, rong 400)
# ---------------------------------------------------------------------------
_CENTRE: List[np.ndarray] = []


def pad(img: np.ndarray) -> np.ndarray:
    return cv2.copyMakeBorder(img, TOP, 0, 0, 0, cv2.BORDER_CONSTANT)


def find_centre(img: np.ndarray) -> Optional[Point]:
    """Toa Trung tam khoa hoc trong thanh pho. Do that: co >= .74, khong co <= .51."""
    if not _CENTRE:
        tpl = cv2.imread(os.path.join(_HERE, "patterns", "TechResearch", "science_centre.png"))
        if tpl is None:
            raise FileNotFoundError("patterns/TechResearch/science_centre.png")
        _CENTRE.append(tpl)
    h, w = img.shape[:2]
    y0 = int(.12 * h)
    area, best, spot = img[y0:int(.86 * h)], .68, None
    for scale in (.85, .92, 1, 1.08):
        tpl = cv2.resize(_CENTRE[0], None, fx=scale, fy=scale)
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED))
        if score >= best:
            best, spot = score, (x + tpl.shape[1] // 2, y0 + y + tpl.shape[0] // 2)
    return spot if spot and .10 * w < spot[0] < .88 * w else None       # sat mep la nam duoi cac bieu tuong


def running_button(img: np.ndarray) -> Optional[Point]:
    """Nut xanh cuoi thanh "dang nghien cuu" duoi day trang; None khi phong dang trong."""
    h, w = pad(img).shape[:2]
    spot = round(.885 * w), round(.943 * h) - TOP
    return spot if ce.is_blue_button(img, spot) else None


def is_help_button(img: np.ndarray, spot: Point) -> bool:
    """Nut cuoi thanh la ban tay (nho lien minh giup) thay vi >>."""
    x, y = spot
    hue, sat, val = cv2.split(cv2.cvtColor(img[y - 12:y + 13, x - 20:x + 21], cv2.COLOR_BGR2HSV))
    return int(((hue >= 10) & (hue <= 32) & (sat > 60) & (val > 110)).sum()) >= 40


def read_time_left(img: np.ndarray) -> Optional[int]:
    """Dong ho tren thanh "dang nghien cuu"; None khi khong chac."""
    y = pad(img).shape[0] - 84 - TOP
    part = cv2.cvtColor(img[y:y + 24, 117:215], cv2.COLOR_BGR2GRAY)
    lit = np.flatnonzero((part > 130).any(axis=0))
    if not len(lit):
        return None
    strip = np.full((24, 110), int(part.min()), np.uint8)
    text = part[:, max(0, lit[0] - 1):][:, :94]
    strip[:, 14:14 + text.shape[1]] = text
    seconds = ce._match_clock(strip)
    if seconds is not None:
        return seconds
    width = int(lit[-1] - lit[0]) + 1
    seen: Counter = Counter()
    h, w = img.shape[:2]
    for scale in (3, 4, 5, 6):
        for line, _ in read_text(img, (117 / w, y / h, 215 / w, (y + 24) / h), scale).line_texts():
            value = parse_duration(line)
            # OCR hay bo mat phan gio hoac ngay: do dai chu phai hop voi so doc duoc.
            if value and (width <= 34) == (value < 3600) and (width > 54) == (value >= 86400):
                seen[value] += 1
    return seen.most_common(1)[0][0] if seen and seen.most_common(1)[0][1] >= 2 else None


def next_techs(img: np.ndarray) -> List[Point]:
    """Tam cac cong nghe co so cap mau xanh la: trai -> phai, roi xuong duoi."""
    spots = sorted((x, y - TOP) for (x, y), _ in rp.find_open_techs(pad(img)))
    rows: List[List[Point]] = []
    for spot in sorted(spots, key=lambda p: p[1]):
        if rows and spot[1] - rows[-1][0][1] <= 30:
            rows[-1].append(spot)
        else:
            rows.append([spot])
    return [p for row in rows for p in sorted(row)]


def is_research_speedup(img: np.ndarray, view) -> Optional[bool]:
    """O tang toc game dang chon la loai nghien cuu (mui ten cam). None: bang chua hien ro."""
    padded = pad(img)
    own = rp.selected_speedup(padded, view.use) if view.use else None
    if own is None:
        return None
    hue, sat, val = cv2.split(cv2.cvtColor(padded, cv2.COLOR_BGR2HSV))
    orange = (hue > 5) & (hue < 22) & (sat > 150) & (val > 150)
    return own and any(t.building_only and int(orange[t.y - 25:t.y + 30, max(0, t.x - 24):t.x + 24].sum()) >= 25
                       for t in view.tiles)


def _look_of(img: np.ndarray, spot: Point) -> np.ndarray:
    x, y = spot
    part = img[max(0, y - 28):y + 72, max(0, x - 40):x + 90]
    return cv2.resize(part, (65, 50), interpolation=cv2.INTER_AREA)


def _same_look(a: np.ndarray, b: np.ndarray) -> bool:
    return float(cv2.matchTemplate(a, b, cv2.TM_CCOEFF_NORMED)[0, 0]) >= .93


def took(seconds: Optional[int]) -> str:
    if not seconds:
        return ""
    days, hours, minutes = seconds // 86400, seconds % 86400 // 3600, seconds % 3600 // 60
    return ", xong sau " + " ".join(p for p in (f"{days} ngày" if days else "", f"{hours} giờ" if hours else "",
                                                f"{minutes} phút" if minutes or not days + hours else "") if p)


@dataclass
class ResearchResult:
    status: str                  # SENT / BUSY / NONE / FAILED / STOPPED
    started: int
    summary: str


class _End(Exception):
    def __init__(self, status: str, summary: str, seconds: Optional[int] = None):
        super().__init__(summary)
        self.status, self.summary, self.seconds = status, summary, seconds


class TechResearch(DailyJob):
    TAG = "Research"
    LOG_FOLDER = "tech_research"

    def __init__(self, adapter, config: Optional[dict] = None, ledger: Optional[ResearchLedger] = None, *,
                 go_to_start: Optional[Callable[[], object]] = None, to_map=None, should_stop=None,
                 max_runtime_s: float = 300.0, clock: Callable[[], float] = time.monotonic, **kwargs):
        super().__init__(adapter, max_runtime_s=max_runtime_s, to_map=to_map,
                         should_stop=should_stop or (lambda: False), **kwargs)
        first = config_text(config, "research_branch", "resources", tuple(BRANCHES))
        self.order = [first] + [b for b in BRANCHES if b != first]
        self.use_speedups = ticked(config, "research_use_speedups")
        self.ledger, self.go_to_start, self.clock = ledger, go_to_start, clock
        self.started = self.speedups = 0
        self._deadline = 0.0
        self._img = None

    def run(self) -> ResearchResult:
        self._deadline = self.clock() + self.max_runtime_s
        try:
            self._reach()
            self._work()
        except _End as end:
            status, why, seconds = end.status, end.summary, end.seconds
        except Stopped:
            return ResearchResult("STOPPED", self.started, "Nghiên cứu công nghệ: người dùng dừng task")
        except Exception as exc:
            self._save(self._img, "error")
            self._log(f"Loi: {exc!r}")
            status, why, seconds = "FAILED", f"lỗi {exc}", None
        if self.ledger is not None:
            if status in ("SENT", "BUSY"):
                self.ledger.mark_busy(seconds)
            elif status == "NONE":
                self.ledger.mark_nothing()
            else:
                self.ledger.note_failure()
        try:
            self._leave()
        except Stopped:
            pass
        used = f", dùng tăng tốc nghiên cứu {self.speedups} lần" if self.speedups else ""
        self._log(f"{status}: {why}")
        return ResearchResult(status, self.started, f"Nghiên cứu công nghệ: {why}{used}")

    # -- nhin --------------------------------------------------------------------
    def _see(self) -> Tuple[np.ndarray, ScreenText, object]:
        """(anh da cat vien, chu tren anh da them vien, trang)."""
        for _ in range(6):
            self._check_stop()
            if self.clock() > self._deadline:
                self._fail("timeout", "hết thời gian cho phép")
            frame = self.adapter.capture_game_area()
            if frame is not None and getattr(frame, "size", 0):
                self._top, bottom = get_viewport_insets(frame.shape[0])      # adapter do lai o moi lan chup
                img = self._img = frame[self._top:frame.shape[0] - bottom]
                padded = pad(img)
                text, screen = ce.recognise(padded)
                return img, text, rp.find_page(padded, text, screen)
            self._wait(1.0)
        raise _End("FAILED", "không chụp được màn hình")

    def _fail(self, name: str, why: str) -> None:
        self._save(self._img, name)
        raise _End("FAILED", why)

    def _await(self, wanted, looks: int = 8):
        """Doi toi khi mot trang trong `wanted` hien ra; tra lai lan nhin cuoi cung."""
        for i in range(looks):
            seen = self._see()
            if seen[2] in wanted or i == looks - 1:
                return seen
            self._wait(.7)

    # -- toi Trung tam khoa hoc -------------------------------------------------------
    def _reach(self) -> None:
        by_card = self.ledger is None or self.ledger.card_open()
        for route in (("card", "map") if by_card else ("map", "card")):
            if route == "card":
                outcome = self.open_card(CARD)
                if outcome in (CardOutcome.OPENED, CardOutcome.NO_BUTTON) and self.ledger is not None:
                    self.ledger.note_card()
                if outcome == CardOutcome.OPENED and self._enter():
                    return
                self._close_quest()
            elif self.go_to_start is not None:
                self.go_to_start()
                if self._enter():
                    return
            self._log(f"Khong vao duoc bang duong {route}")
        if self.card_done:
            raise _End("NONE", "hôm nay đã nghiên cứu, chưa thấy Trung tâm khoa học trên bản đồ thành phố")
        self._fail("not_reached", "không vào được Trung tâm khoa học")

    def _close_quest(self) -> None:
        """The khong co "Tiep tuc" (da lam xong) van dang mo: dong het truoc khi keo ban do."""
        for _ in range(5):
            self._check_stop()
            _, text = self._look()
            if text is not None and on_home(text):
                return
            self._esc("dong bang nhiem vu")

    def _enter(self) -> bool:
        taps = unknown = menus = 0
        for _ in range(18):
            img, text, page = self._see()
            if page in INSIDE:
                return True
            if page not in (Screen.CITY, Screen.UNKNOWN):
                self._wait(.8)
                unknown += 1
                if unknown > 5:
                    return False
                continue
            icon = rp.find_menu_icon(img, "menu_research")
            if icon:
                self._tap(icon, "Nghien cuu (vong menu)")
                self._wait(.5)
                continue
            if text.find("trung tam khoa hoc", (.1, .1, .9, .8), .72):
                menus += 1                       # vong menu dang mo ra, hoac khong co nut Nghien cuu
                if menus >= 4:
                    self._save(img, "menu_without_research")
                    raise _End("BUSY", "Trung tâm khoa học đang bận (menu không có nút Nghiên cứu)")
                self._wait(.7)
                continue
            centre = find_centre(img) if page == Screen.CITY else None
            if centre and taps < 4:
                taps += 1
                self._tap(centre, "Trung tam khoa hoc")
                continue
            unknown += 1
            if unknown % 3 == 0 and page == Screen.UNKNOWN:
                close_advert(self, img)
            if unknown > 7:
                return False
            self._wait(.8)
        return False

    # -- trong Trung tam khoa hoc ---------------------------------------------------------
    def _work(self) -> None:
        for branch in self.order:
            title = BRANCHES[branch][0]
            if not self._open_branch(branch):
                self._fail("branch_not_opened", f"không mở được nhánh {title}")
            self._log(f"Xem nhanh {branch}")
            self._try_branch(title)
        if self.started:
            raise _End("NONE", f"đã xong {self.started} lượt, không còn công nghệ nào đủ điều kiện")
        raise _End("NONE", "không có công nghệ nào đủ điều kiện ở cả bốn nhánh")

    def _title_is(self, img: np.ndarray, branch: str) -> bool:
        return any(read_text(img, (.2, 0, .8, .06), scale).find(BRANCHES[branch][1], threshold=.72) for scale in (3, 4, 2.5))

    def _open_branch(self, branch: str) -> bool:
        for _ in range(8):
            img, _, page = self._await(INSIDE)
            h, w = img.shape[:2]
            if page == Page.SCIENCE:
                x, y = BRANCHES[branch][2]
                self._tap((round(x * w), round(y * h)), f"nhanh {branch}")
                self._await((Page.SCIENCE_TREE,), 5)
            elif page == Page.SCIENCE_TREE:
                if self._title_is(img, branch):
                    return True
                self._tap(BACK_ARROW, "ve trang bon nhanh")          # ESC o day thoat thang ra thanh pho
            elif page in INSIDE:
                self._esc("dong bang cong nghe")
            else:
                return False
        return False

    def _tree(self) -> np.ndarray:
        """Trang cay cong nghe, da dong cac bang phia tren."""
        for _ in range(8):
            img, _, page = self._await((Page.SCIENCE_TREE,), 4)
            if page == Page.SCIENCE_TREE:
                return img
            if page == Screen.EXIT_GAME:
                self._esc("khong thoat game")
            elif page in (Screen.CITY, Page.SCIENCE):
                break
            elif page == Screen.UNKNOWN:
                if not close_advert(self, img):
                    self._esc("dong cua so la")
            else:
                self._esc(f"dong bang {getattr(page, 'value', page)}")
        self._fail("tree_lost", "mất trang công nghệ")

    def _try_branch(self, title: str) -> None:
        """Bat dau cong nghe dau tien lam duoc; het cong nghe thi tra ve (nhanh sau). Bat dau duoc thi ket thuc bang _End,
        tru khi tang toc lam xong ngay: luc do chon tiep."""
        tried: List[np.ndarray] = []
        scrolls = 0
        img = self._tree()
        while True:
            if running_button(img):
                self._running("BUSY", "đang nghiên cứu dở")          # con chay thi _End, xong thi di tiep
                img = self._tree()
                tried = []
                continue
            if self.started >= MAX_STARTS:
                raise _End("NONE", f"đã làm {self.started} lượt")
            spot = next((s for s in next_techs(img) if not any(_same_look(_look_of(img, s), t) for t in tried)), None)
            if spot is None:
                if scrolls >= MAX_SCROLLS:
                    return
                scrolls += 1
                h, w = img.shape[:2]
                self._swipe((w // 2, int(.72 * h)), (w // 2, int(.38 * h)), "xem cong nghe phia duoi")
                below = self._tree()
                part = slice(int(.12 * h), int(.80 * h))
                if np.abs(below[part].astype(np.int16) - img[part]).mean() < 2.5:
                    return                                        # da toi cuoi cay
                img = below
                continue
            tried.append(_look_of(img, spot))
            self._tap(spot, "cong nghe du dieu kien")
            if self._start(title):
                self.started += 1
                self._running("SENT", f"đã bắt đầu một công nghệ nhánh {title}")
                tried = []                                        # tang toc da lam xong: co the mo ra cong nghe moi
            img = self._tree()

    def _start(self, title: str) -> bool:
        """Bang cong nghe dang mo: bam nut xanh duong "Nghien cuu". False: chua du dieu kien."""
        go = None
        for _ in range(4):
            img, _, page = self._await((Page.SCIENCE_START, Page.SCIENCE_BUSY), 4)
            if page != Page.SCIENCE_START:
                return False
            go = rp.find_research_button(pad(img))
            if go:
                break
            self._wait(.6)
        if go is None:
            self._log("Chua du dieu kien: thu cong nghe khac")
            return False
        self._tap((go[0], go[1] - TOP), "Nghien cuu")
        for _ in range(8):
            img, _, page = self._see()
            if page == Page.SCIENCE_TREE and running_button(img):
                return True
            if page not in (Page.SCIENCE_START, Page.SCIENCE_TREE):
                break                                             # cua so la (vd hoi dung them tai nguyen): khong dong y
            self._wait(.7)
        self._save(img, "not_started")
        return False

    # -- dang nghien cuu ---------------------------------------------------------------------
    def _running(self, status: str, why: str) -> None:
        """Nho lien minh giup, tang toc neu duoc phep. Tra ve khi nghien cuu da xong, con chay thi _End."""
        img = self._tree()
        spot = running_button(img)
        if spot and is_help_button(img, spot):
            self._tap(spot, "nho lien minh giup")
            img = self._tree()
        if self.use_speedups and self._speed_up():
            return
        seconds = None
        for _ in range(3):
            img = self._tree()
            if running_button(img) is None:
                return
            seconds = read_time_left(img)
            if seconds:
                break
            self._wait(.5)
        else:
            self._save(img, "time_unread")
        raise _End(status, why + took(seconds), seconds)

    def _speed_up(self) -> bool:
        """Chi dung tang toc nghien cuu. True: da xong."""
        unclear = uses = confirms = idle = no_button = 0
        small = False
        for _ in range(60):
            img, text, page = self._see()
            h, w = img.shape[:2]
            if page == Page.SCIENCE_TREE:
                spot = running_button(img)
                if spot is None:
                    idle += 1
                    if idle >= 2:
                        return True
                    self._wait(.7)
                    continue
                idle = 0
                self._tap(spot, "xem nghien cuu dang chay")
                continue
            idle = 0
            if page == Page.SCIENCE_BUSY:
                spot = round(.75 * w), round(.59 * (h + TOP)) - TOP
                if ce.is_blue_button(img, spot):
                    no_button = 0
                    self._tap(spot, "Tang toc")
                    continue
                no_button += 1                     # 2027-01-01: cho nut nay hon hai phut o mot tai khoan
                if no_button >= 5:
                    self._log("Bang nghien cuu khong co nut Tang toc: bo qua")
                    self._save(img, "no_speedup_button")
                    return False
                self._wait(.7)
                continue
            if page == Screen.WASTE_CONFIRM:
                ok = text.find("xac nhan", (.3, .50, .7, .62), .7)
                if ok is None or not small or confirms >= 3:       # chi phi vai phut cua loai nho
                    return False
                confirms += 1
                self._tap((ok.center[0], ok.center[1] - TOP), "Xac nhan (du vai phut)")
                continue
            if page == Screen.SPEEDUP:
                view = ce.read_speedup(pad(img), text)
                if view.free:
                    self._tap((view.free[0], view.free[1] - TOP), "Mien phi")
                    continue
                own = is_research_speedup(img, view)
                if own is None and unclear < 4:
                    unclear += 1
                    drag = rp.drag_to_selected(pad(img), view.use) if view.use else None
                    if drag:
                        (x0, y0), (x1, y1) = drag
                        self._swipe((x0, y0 - TOP), (x1, y1 - TOP), "o tang toc dang chon bi mep bang cat")
                    self._wait(.7)
                    continue
                if not own or uses >= 25:
                    self._log("Khong con tang toc nghien cuu")
                    return False
                unclear, uses = 0, uses + 1
                self.speedups += 1
                small = min(t.seconds for t in view.tiles if t.building_only) <= 900
                self._tap((view.use[0], view.use[1] - TOP), "Su dung tang toc nghien cuu")
                continue
            unclear += 1
            if unclear > 6:
                return False
            self._wait(.8)
        return False

    # -- ra ---------------------------------------------------------------------------------
    def _leave(self) -> None:
        home = unknown = 0
        self._deadline = self.clock() + 40
        for _ in range(14):
            try:
                img, _, page = self._see()
            except _End:
                return
            if page == Screen.CITY:
                home += 1
                if home >= 2:
                    return
                self._wait(.7)
                continue
            home = 0
            if page in INSIDE or page in (Screen.SPEEDUP, Screen.WASTE_CONFIRM, Screen.EXIT_GAME):
                self._esc(f"dong {page.value}")
            else:
                unknown += 1
                if unknown >= 4:
                    return                       # de bo phuc hoi cua App xu ly
                if unknown == 3:
                    close_advert(self, img)
                self._wait(.8)
