"""alliance_gifts - Le vat lien minh (viec con cua Nhiem vu hang ngay), ba phan doc lap:

  1. bong bong hop qua tren toa nha lien minh -> Nhiem vu lien minh hang ngay -> "Nhan toan bo"
  2. bong bong do sau do -> Le vat lien minh: mo tung goi toi khi game hoi "nhan nhanh" -> Xac nhan
  3. hop qua do tren tram thong ke (thap co tam pin mat troi, ngay canh) -> Bang xep hang -> ruong xanh goc tren phai
     cua ca ba tab

Khong co bong bong = khong co gi de nhan (tai khoan chua vao lien minh cung vay). Khong cham o "An danh khi tang qua".
Theo ban ghi 20261228_150355 (S10+).
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

from daily_job import DailyJob, Stopped, add_failure, button_color, close_advert, failed_enough, on_home
from elite_monster import Point, game_day
from screen_text import ScreenText, read_text

_HERE = os.path.dirname(os.path.abspath(__file__))
TASKS, GIFTS, RANKS = "tasks", "gifts", "ranks"
NAMES = {TASKS: "nhiệm vụ liên minh", GIFTS: "lễ vật liên minh", RANKS: "bảng xếp hạng"}
MAX_EMPTY = 3                    # hai phan lien minh ma chua co gi thi xem lai toi da may lan moi ngay...
EMPTY_AGAIN_S = 4 * 3600         # ...va cach nhau bao lau (ruong nhiem vu mo dan trong ngay)
MAX_GIFT_TAPS = 40
ZOOMS, ZOOMED_SCORE = (1.08, 1.16, 1.25, 1.34), .68
BUBBLE_DX, BUBBLE_DY = 0, -31    # tam bong bong so voi tam mau toa nha
STATION_DX, STATION_DY = -26, -83                    # tam hop qua so voi tam mau tram thong ke
BACK_ARROW = (25, 17)
RANK_TABS = ((87, 66), (206, 66), (341, 66))         # tam ba tab, tinh tu dinh phan game
RANK_CHEST = (382, 20)


class AllianceLedger:
    """Theo tai khoan: hom nay phan nao da nhan; phan chua co gi thi xem lai sau vai gio."""

    PREFIX = "alliance_gifts:"

    def __init__(self, storage, account_id: str, clock: Callable[[], float] = time.time):
        self._storage, self._key, self._clock = storage, f"{self.PREFIX}{account_id}", clock

    def _load(self) -> dict:
        data = self._storage.load_raw_setting(self._key)
        return dict(data) if isinstance(data, dict) else {}

    def _part(self, data: dict, part: str) -> dict:
        saved = data.get(part)
        return saved if isinstance(saved, dict) and saved.get("day") == game_day(self._clock()) else {}

    def part_due(self, part: str) -> bool:
        data, now = self._load(), self._clock()
        if failed_enough(data, now):
            return False
        saved = self._part(data, part)
        if saved.get("done") or int(saved.get("empty") or 0) >= MAX_EMPTY:
            return False
        last = saved.get("empty_at")
        return not isinstance(last, (int, float)) or not 0 <= now - last < EMPTY_AGAIN_S

    def is_due(self) -> bool:
        return any(self.part_due(part) for part in NAMES)

    def note(self, part: str, claimed: bool) -> None:
        data, now = self._load(), self._clock()
        saved = {"day": game_day(now), "empty": int(self._part(data, part).get("empty") or 0)}
        if claimed:
            saved["done"] = True
        else:
            saved.update(empty=saved["empty"] + 1, empty_at=now)
        self._storage.save_raw_setting(self._key, {**data, part: saved})

    def note_failure(self) -> None:
        self._storage.save_raw_setting(self._key, add_failure(self._load(), self._clock()))


class Page(str, Enum):
    CONFIRM = "CONFIRM"          # "Chac chan nhan nhanh le vat can man con lai khong?"
    REWARD = "REWARD"            # "Chuc mung, Ngai da nhan duoc"
    TASKS = "TASKS"
    GIFTS = "GIFTS"
    RANKING = "RANKING"
    PROFILE = "PROFILE"
    HOME = "HOME"
    UNKNOWN = "UNKNOWN"


def classify(text: ScreenText) -> Page:
    """Popup nam tren cung duoc xet truoc: trang phia sau van doc duoc tieu de."""
    f = text.find
    if f("chac chan nhan nhanh", (0, .35, 1, .60), .7):
        return Page.CONFIRM
    # Dong cua goi qua trong danh sach cung co "Ngai da nhan duoc": phai co ca "Chuc mung".
    if f("chuc mung", (.1, .25, .65, .45), .75) and f("ngai da nhan duoc", (.1, .25, .9, .45), .68):
        return Page.REWARD
    if f("nhiem vu lien minh hang ngay", (.15, 0, .85, .06), .75):
        return Page.TASKS
    if f("le vat lien minh", (.2, 0, .8, .06), .75):
        return Page.GIFTS
    if f("bang xep hang", (.25, 0, .75, .05), .8):
        return Page.RANKING
    if f("thong tin nhan vat", (.2, 0, .8, .06), .8):
        return Page.PROFILE
    return Page.HOME if on_home(text) else Page.UNKNOWN


_TEMPLATES: Dict[str, np.ndarray] = {}


def _best(area: np.ndarray, name: str, zoom: float = 1.0) -> Tuple[float, Point]:
    """(diem khop, tam) cua mau trong vung; zoom: thanh pho dang duoc phong to bao nhieu lan."""
    if name not in _TEMPLATES:
        tpl = cv2.imread(os.path.join(_HERE, "patterns", "AllianceGifts", name + ".png"))
        if tpl is None:
            raise FileNotFoundError(f"patterns/AllianceGifts/{name}.png")
        _TEMPLATES[name] = tpl
    tpl = _TEMPLATES[name]
    if zoom != 1.0:
        tpl = cv2.resize(tpl, None, fx=zoom, fy=zoom, interpolation=cv2.INTER_LINEAR)
    if area.shape[0] < tpl.shape[0] or area.shape[1] < tpl.shape[1]:
        return 0.0, (0, 0)
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED))
    return float(score), (x + tpl.shape[1] // 2, y + tpl.shape[0] // 2)


def locate_building(img: np.ndarray, threshold: float = .62) -> Tuple[Optional[Point], float]:
    """(toa nha lien minh, muc phong to); hinh khong doi theo cap thanh pho.

    Camera khong phai luc nao cung o muc phong chuan: Mulberry 1/1/2027 lon hon 1,25 lan nen mau co goc chi khop .51.
    Do tren 578 anh: co khac thi toa nha that >= .70, thu khac <= .65.
    """
    top, bottom = int(.25 * img.shape[0]), int(.80 * img.shape[0])
    score, (x, y) = _best(img[top:bottom], "building")
    if score >= .8:
        return (x, y + top), 1.0
    zoomed, (zx, zy), zoom = max((*_best(img[top:bottom], "building", z), z) for z in ZOOMS)
    if zoomed >= ZOOMED_SCORE and zoomed > score:
        return (zx, zy + top), zoom
    return ((x, y + top), 1.0) if score >= threshold else (None, 1.0)


def find_building(img: np.ndarray) -> Optional[Point]:
    return locate_building(img)[0]


def find_bubble(img: np.ndarray, building: Point, zoom: float = 1.0) -> Tuple[Optional[str], Optional[Point]]:
    """(TASKS | GIFTS, tam) cua bong bong ngay tren toa nha. Hop qua do cua toa nha phia sau giong het nhung cao hon ~75 px."""
    x, y = round(building[0] + BUBBLE_DX * zoom), round(building[1] + BUBBLE_DY * zoom)
    half = round(24 * zoom)
    x0, y0 = max(0, x - half), max(0, y - half)
    area = img[y0:y + half + 1, x0:x + half + 1]
    found = [(*_best(area, name, size), part) for name, part in (("bubble_tasks", TASKS), ("bubble_gifts", GIFTS))
             for size in sorted({1.0, (1 + zoom) / 2, zoom})]
    score, (cx, cy), part = max(found)
    # bong bong chi nhay len xuong: lech ngang la hop qua cua toa nha ben canh
    return (part, (x0 + cx, y0 + cy)) if score >= .7 and abs(x0 + cx - x) <= 10 else (None, None)


def find_station(img: np.ndarray, threshold: float = .55) -> Optional[Point]:
    """Than tram thong ke (tam pin tren noc quay nen khong nam trong mau). Do tren anh that: .58-1.0, noi khac <= .5."""
    top, bottom = int(.25 * img.shape[0]), int(.85 * img.shape[0])
    score, (x, y) = _best(img[top:bottom], "station")
    return (x, y + top) if score >= threshold else None


def find_station_gift(img: np.ndarray, station: Point) -> Optional[Point]:
    x, y = station[0] + STATION_DX, station[1] + STATION_DY
    x0, y0 = max(0, x - 24), max(0, y - 24)
    score, (cx, cy) = _best(img[y0:y + 25, x0:max(0, x + 25)], "bubble_gifts")
    return (x0 + cx, y0 + cy) if score >= .7 else None


def find_gift(img: np.ndarray) -> Optional[Point]:
    """Goi qua tren cung chua mo (do); goi vua mo thi xam."""
    h = img.shape[0]
    y0, x0 = 85, 325
    hsv = cv2.cvtColor(img[y0:h - 50, x0:378], cv2.COLOR_BGR2HSV)
    red = ((hsv[..., 0] < 9) | (hsv[..., 0] > 168)) & (hsv[..., 1] > 100) & (hsv[..., 2] > 100)
    red = cv2.morphologyEx(red.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(red)
    boxes = [st for st in stats[1:count] if st[4] >= 300 and 20 <= st[2] <= 52 and 18 <= st[3] <= 60]
    if not boxes:
        return None
    x, y, bw, bh, _ = min(boxes, key=lambda st: st[1])
    return int(x0 + x + bw // 2), int(y0 + y + bh // 2)


def list_is_empty(img: np.ndarray) -> bool:
    """Dong "khong co" giua trang Le vat lien minh."""
    return any(read_text(img, (.3, .40, .7, .62), scale).find("khong co", threshold=.75) for scale in (3, 4))


def chest_ready(img: np.ndarray) -> bool:
    """Ruong bang xep hang: xanh = nhan duoc, xam = da nhan. Do that: xanh >= 82, xam 5."""
    x, y = RANK_CHEST
    patch = img[y - 12:y + 9, x - 14:x + 14]
    return patch.size > 0 and float(np.median(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)[..., 1])) >= 45


def active_tab(img: np.ndarray) -> Optional[int]:
    """Tab dang mo co nen vang dong, hai tab kia toi."""
    light = []
    for x, y in RANK_TABS:
        patch = img[y - 9:y + 10, x - 48:x + 48]
        light.append(float(np.median(patch.max(axis=2))))
    best = int(np.argmax(light))
    rest = max(v for i, v in enumerate(light) if i != best)
    return best if light[best] >= rest + 25 else None


@dataclass
class AllianceResult:
    status: str                  # DONE / FAILED / STOPPED
    parts: Dict[str, str] = field(default_factory=dict)      # phan -> CLAIMED / NONE / FAILED
    summary: str = ""


class _End(Exception):
    """Mot phan khong lam duoc; phan khac van chay."""


class AllianceGifts(DailyJob):
    TAG = "Alliance"
    LOG_FOLDER = "alliance_gifts"

    def __init__(self, adapter, ledger: Optional[AllianceLedger] = None,
                 go_to_alliance: Optional[Callable[[], object]] = None, max_runtime_s: float = 300.0,
                 clock: Callable[[], float] = time.monotonic, **kwargs):
        super().__init__(adapter, max_runtime_s=max_runtime_s, **kwargs)
        self.ledger, self.go_to_alliance, self.clock = ledger, go_to_alliance, clock
        self.parts: Dict[str, str] = {}
        self._notes: Dict[str, str] = {}
        self._deadline = 0.0
        self._img = None
        self._unknown = 0
        self._camera_set = False

    def run(self) -> AllianceResult:
        due = [p for p in NAMES if self.ledger is None or self.ledger.part_due(p)]
        try:
            if TASKS in due or GIFTS in due:
                self._guard(self._at_building, [p for p in (TASKS, GIFTS) if p in due], 180)
            if RANKS in due:
                self._guard(self._at_ranking, [RANKS], 120)
        except Stopped:
            return AllianceResult("STOPPED", self.parts, "Lễ vật liên minh: người dùng dừng task")
        words = {"CLAIMED": "đã nhận", "NONE": "không có gì để nhận", "FAILED": "không làm được"}
        said = [f"{NAMES[p]} {self._notes.get(p) or words[self.parts[p]]}" for p in NAMES if p in self.parts]
        failed = "FAILED" in self.parts.values()
        if self.ledger is not None:
            for part, state in self.parts.items():
                if state != "FAILED":
                    self.ledger.note(part, state == "CLAIMED")
            if failed:
                self.ledger.note_failure()
        summary = "Lễ vật liên minh: " + ("; ".join(said) or "không có việc đến hạn")
        self._log(str(self.parts))
        return AllianceResult("FAILED" if failed else "DONE", self.parts, summary)

    def _guard(self, work: Callable[[List[str]], None], parts: List[str], seconds: float) -> None:
        """Chay mot chang; loi chi tinh cho cac phan chua xong cua chang do."""
        self._deadline = self.clock() + min(seconds, self.max_runtime_s)
        try:
            work(parts)
        except _End as end:
            for part in parts:
                if part not in self.parts:
                    self.parts[part], self._notes[part] = "FAILED", str(end)
        self._deadline = self.clock() + 30
        try:
            self._home()
        except _End:
            pass                             # de bo phuc hoi cua App xu ly

    # -- nhin ---------------------------------------------------------------
    def _see(self) -> Tuple[np.ndarray, Page]:
        while True:
            self._check_stop()
            if self.clock() > self._deadline:
                self._save(self._img, "timeout")
                raise _End("quá thời gian cho phép")
            img, text = self._look()
            if img is not None:
                self._img = img
                page = classify(text)
                self._unknown = self._unknown + 1 if page == Page.UNKNOWN else 0
                return img, page
            self._wait(1.0)

    def _fail(self, name: str, why: str) -> None:
        self._save(self._img, name)
        raise _End(why)

    def _await(self, wanted, looks: int = 8) -> Tuple[np.ndarray, Page]:
        for _ in range(looks):
            img, page = self._see()
            if page in wanted:
                break
            if self._unknown == 4 and close_advert(self, img):
                continue
            self._wait(.8)
        return img, page

    def _home(self) -> None:
        """Lui tung trang ve thanh pho / ban do; nhin truoc moi lan ESC (ESC o thanh pho se hoi Thoat game)."""
        last, same = None, 0
        for _ in range(16):
            img, page = self._see()
            if page == Page.HOME:
                return
            same = same + 1 if page == last else 0
            last = page
            if page == Page.UNKNOWN:
                if self._unknown >= 3 and not close_advert(self, img) and self._unknown >= 6:
                    break
                self._wait(1.0)
            elif same % 2 and page not in (Page.REWARD, Page.CONFIRM):
                self._tap(BACK_ARROW, f"mui ten lui ({page.value})")
            else:
                self._esc(f"roi {page.value}")
        self._fail("not_home", "không thoát được về thành phố")

    def _close_rewards(self) -> Tuple[np.ndarray, Page]:
        for _ in range(4):
            img, page = self._see()
            if page != Page.REWARD:
                break
            self._esc("dong bang qua")
        return img, page

    def _aim(self) -> None:
        self._camera_set = True
        if self.go_to_alliance is not None:
            self.go_to_alliance()

    # -- toa nha lien minh ----------------------------------------------------
    def _at_building(self, parts: List[str]) -> None:
        self._aim()
        quiet = missing = taps = 0
        for _ in range(30):
            img, page = self._see()
            if page == Page.TASKS:
                self._part(TASKS, self._claim_tasks)
                self._home()
                continue
            if page == Page.GIFTS:
                self._part(GIFTS, self._claim_gifts)
                self._home()
                continue
            if page == Page.UNKNOWN:
                if self._unknown >= 3 and not close_advert(self, img) and self._unknown >= 6:
                    self._fail("unknown", "gặp màn hình lạ")
                self._wait(1.0)
                continue
            if page != Page.HOME:
                self._home()
                continue
            building, zoom = locate_building(img)
            if building is None:
                missing += 1
                if missing >= 4:
                    # Keo ban do lech: 4 tieng sau thu lai (EMPTY_AGAIN_S), khong coi la loi cua ca viec nay.
                    self._save(img, "no_building")
                    for part in parts:
                        if part not in self.parts:
                            self.parts[part], self._notes[part] = "NONE", "không thấy tòa nhà liên minh, lát nữa xem lại"
                    return
                self._wait(1.0)
                continue
            part, spot = find_bubble(img, building, zoom)
            if part is None or part in self.parts:       # bong bong nhay len xuong va doi hinh: nhin ba lan
                quiet += 1
                if quiet >= 3:
                    break
                self._wait(1.0)
                continue
            quiet = 0
            taps += 1
            if taps > 5:
                self._fail("bubble_ignored", "bấm bong bóng mà không mở được trang")
            self._tap(spot, f"bong bong {part} tren toa nha lien minh")
            self._await({Page.TASKS, Page.GIFTS}, 5)
        for part in parts:
            if part not in self.parts:
                self.parts[part] = "NONE"

    def _part(self, part: str, claim: Callable[[], bool]) -> None:
        try:
            self.parts[part] = "CLAIMED" if claim() else self.parts.get(part, "NONE")
        except _End as end:
            self.parts[part], self._notes[part] = "FAILED", str(end)

    def _claim_tasks(self) -> bool:
        taps = 0
        for _ in range(12):
            img, page = self._see()
            if page == Page.REWARD:
                self._close_rewards()
                return True
            if page == Page.TASKS:
                button = None
                for scale in (3, 4, 2):
                    button = read_text(img, (.2, .88, .8, 1), scale).find("nhan toan bo", threshold=.7)
                    if button:
                        break
                color = button_color(img, button.center) if button else None
                if color == "gray":
                    return taps > 0
                if color == "green" and taps < 3:
                    self._tap(button.center, "Nhan toan bo")
                    taps += 1
                    continue
            self._wait(.8)
        self._fail("tasks_not_claimed", "không bấm được Nhận toàn bộ")

    def _claim_gifts(self) -> bool:
        opened = blank = 0
        for _ in range(MAX_GIFT_TAPS * 2):
            img, page = self._see()
            if page == Page.CONFIRM:
                self._confirm_quick(img)
                opened += 1
                continue
            if page == Page.REWARD:
                self._esc("dong bang qua")
                continue
            if page == Page.HOME:
                break
            gift = find_gift(img) if page == Page.GIFTS else None
            if gift is None:
                blank += 1
                if page == Page.GIFTS and (blank >= 3 or list_is_empty(img)):
                    break
                self._wait(.8)
                continue
            blank = 0
            if opened >= MAX_GIFT_TAPS:
                self._log("Con qua nhung da du so lan mo")
                break
            self._tap(gift, "mo le vat")
            opened += 1
        return opened > 0

    def _confirm_quick(self, img) -> None:
        """Xac nhan nhan nhanh; nut co chu so (gia) thi khong bam."""
        from city_expansion_task import _plain_button       # nap cham: tranh vong import
        ok = _plain_button(img, "xac nhan", (.25, .50, .75, .62))
        if ok is None or button_color(img, ok) != "blue":
            self._save(img, "quick_claim")
            self._esc("khong doc ro nut Xac nhan")
            return
        self._tap(ok, "Xac nhan nhan nhanh")
        self._await({Page.REWARD, Page.GIFTS}, 5)

    # -- bang xep hang -----------------------------------------------------------
    def _at_ranking(self, parts: List[str]) -> None:
        self._home()
        aimed = self._camera_set                 # chang truoc da dua camera toi day
        if not aimed:
            self._aim()
        quiet = missing = taps = 0
        while True:
            img, page = self._see()
            if page != Page.HOME:
                self._home()
                continue
            station = find_station(img)
            if station is None:
                missing += 1
                if missing >= 3 and aimed:       # camera da bi dua di cho khac: ve lai mot lan
                    aimed, missing = False, 0
                    self._aim()
                elif missing >= 3:
                    self._fail("no_station", "không thấy trạm thống kê")
                self._wait(1.0)
                continue
            spot = find_station_gift(img, station)
            if spot is None:                     # hop qua nhay len xuong: nhin ba lan
                quiet += 1
                if quiet >= 3:
                    self.parts[RANKS] = "NONE"
                    return
                self._wait(1.0)
                continue
            taps += 1
            self._tap(spot, "hop qua tren tram thong ke")
            page = self._await({Page.RANKING}, 6)[1]
            if page == Page.RANKING:
                break
            if page != Page.HOME or taps >= 2:
                self._leave_strange(page)
                return
        self._claim_ranking()

    def _leave_strange(self, page: Page) -> None:
        """Chi nhan man hinh "Bang xep hang"; man hinh khac thi thoat ra va bo qua phan nay."""
        self._save(self._img, "not_ranking")
        self.parts[RANKS], self._notes[RANKS] = "NONE", "bỏ qua vì hộp quà không mở ra Bảng xếp hạng"
        for _ in range(3):
            if page == Page.HOME:
                return
            self._esc("khong phai Bang xep hang")
            page = self._await({Page.HOME}, 3)[1]

    def _claim_ranking(self) -> None:
        claimed, unread = 0, []
        for index in range(len(RANK_TABS)):
            state = self._tab_chest(index)
            claimed += state == "CLAIMED"
            if state is None:
                unread.append(str(index + 1))
        if unread:
            self._save(self._img, "ranking_tab")
            self._notes[RANKS] = f"đã nhận {claimed} rương, không xem được tab {', '.join(unread)}"
        self.parts[RANKS] = "FAILED" if unread else "CLAIMED" if claimed else "NONE"

    def _tab_chest(self, index: int) -> Optional[str]:
        """'CLAIMED' | 'NONE'; None khi khong mo duoc tab hoac ruong khong nhan duoc."""
        tab_taps = chest_taps = gray = 0
        for _ in range(16):
            img, page = self._see()
            if page == Page.REWARD:
                self._esc("dong bang qua")
                continue
            if page != Page.RANKING:
                self._wait(.8)
                continue
            if active_tab(img) != index:
                if tab_taps >= 3:
                    return None
                self._tap(RANK_TABS[index], f"tab {index + 1} bang xep hang")
                tab_taps += 1
                continue
            if chest_ready(img):
                gray = 0
                if chest_taps >= 3:
                    return None
                self._tap(RANK_CHEST, "ruong bang xep hang")
                chest_taps += 1
                continue
            gray += 1
            if gray >= 2:
                return "CLAIMED" if chest_taps else "NONE"
            self._wait(.6)
        return None
