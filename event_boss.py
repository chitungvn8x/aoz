"""event_boss - su kien Mat the chu mau trong monster_task: 10 luot, danh tung luot bang toan bo quan.

Su kien keo dai mot ngay cua game (07:00 -> 07:00 gio Viet Nam), thuong 7 ngay mot lan. Hai loi vao tuy cap tai khoan:
icon cuon lich "Trung Tam Su Kien" ben phai, hoac icon vang ben trai (danh sach Su kien). Icon mat quai co dong ho o
goc trai duoi khong dung vi no bien mat sau luot dau (nguoi dung xac nhan 2026-12-25).

Con quan ngoai thanh thi game canh bao sau khi bam Tan cong: khi do dung ky nang "Trieu hoi toan quan".
Khong bao gio bam nut "Tan cong n lan" ben phai (phai mua).
"""
from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from datetime import date
from enum import Enum
from typing import Callable, Dict, List, Optional, Tuple

import cv2
import numpy as np

from elite_monster import EliteMonster, Point, _colored, find_set_out, game_day
from screen_text import ScreenText, parse_duration, read_text

_HERE = os.path.dirname(os.path.abspath(__file__))
NAME = "mat the chu mau"

ATTACK_GAP_S = 31.0          # di 15 s + ve 15 s, them 1 s (nguoi dung dan)
RECALL_WAIT_S = 4.0          # game: toan quan ve thanh trong 3 giay
SHORT_COOLDOWN_S = 180       # hoi chieu ngan hon muc nay thi dung cho tai cho
SECONDS_PER_ATTACK = 50      # ca di chuyen man hinh; dung de tinh co kip truoc gio reset khong
SKIP_DAYS = 5                # sau ngay co su kien: 5 ngay chac chan khong co, tu ngay thu 6 xem lai


def day_end(now: float) -> float:
    """Luc reset ke tiep: 07:00 gio Viet Nam = 00:00 UTC."""
    return (int(now // 86400) + 1) * 86400.0


class EventBossLedger:
    """Nho theo tai khoan: ngay da danh xong, ngay da xem ma khong co, ngay gan nhat co su kien, gio thu lai."""

    PREFIX = "event_boss:"
    SISTER = "iron_fist:", "Thiết quyền tận thế"      # khong bao gio cung ngay voi su kien nay (nguoi dung, 29/12/2026)

    def __init__(self, storage, account_id: str, clock: Callable[[], float] = time.time):
        self._storage, self._key, self.clock = storage, f"{self.PREFIX}{account_id}", clock
        self._sister_key = f"{self.SISTER[0]}{account_id}"

    def _load(self) -> Dict:
        data = self._storage.load_raw_setting(self._key)
        return dict(data) if isinstance(data, dict) else {}

    def _update(self, **values) -> None:
        data = {**self._load(), **values}
        self._storage.save_raw_setting(self._key, {k: v for k, v in data.items() if v is not None})

    def _days_since_event(self, data: Dict) -> Optional[int]:
        try:
            return (date.fromisoformat(game_day(self.clock())) - date.fromisoformat(data["last"])).days
        except (KeyError, TypeError, ValueError):
            return None

    def skip_reason(self) -> Optional[str]:
        """Ly do khong can mo game ra xem; None = phai xem."""
        data, now = self._load(), self.clock()
        today = game_day(now)
        if data.get("done") == today:
            return "đã đánh xong hôm nay"
        sister = self._storage.load_raw_setting(self._sister_key)
        if isinstance(sister, dict) and sister.get("last") == today:
            return f"hôm nay là ngày của {self.SISTER[1]}"
        since = self._days_since_event(data)
        if since is not None and 1 <= since <= SKIP_DAYS:
            return f"hôm nay không có sự kiện (lần gần nhất {data['last']})"
        if data.get("none") == today:
            return "hôm nay không có sự kiện"
        retry_at = data.get("retry_at")
        if isinstance(retry_at, (int, float)) and now < retry_at < day_end(now):
            return f"chờ kỹ năng thu quân hồi tới {time.strftime('%H:%M', time.localtime(retry_at))}"
        return None

    def mark_seen(self) -> None:
        self._update(last=game_day(self.clock()), none=None)

    def mark_done(self) -> None:
        today = game_day(self.clock())
        self._update(last=today, done=today, retry_at=None)

    def mark_none(self) -> None:
        # Dung ngay du kien (7 ngay) thi khong nho: neu nhin nham se mat ca su kien, lan chay sau xem lai.
        if self._days_since_event(self._load()) != 7:
            self._update(none=game_day(self.clock()))

    def mark_retry(self, at: float) -> None:
        self._update(retry_at=float(at))


class Page(str, Enum):
    MAP = "MAP"
    EVENTS = "EVENTS"                # danh sach Su kien (icon vang)
    BOSS = "BOSS"                    # bang Mat the chu mau co nut Cong (n/10)
    ATTACK = "ATTACK"                # Tan cong 1 lan / n lan
    WARNING = "WARNING"              # con binh si ngoai thanh
    FORMATION = "FORMATION"
    GUIDE = "GUIDE"
    LEVEL_UP = "LEVEL_UP"            # danh xong duoc kinh nghiem, chi huy len cap
    SKILLS = "SKILLS"
    SKILL_USE = "SKILL_USE"
    UNKNOWN = "UNKNOWN"


_TEMPLATES: Dict[str, np.ndarray] = {}


def find_icon(img: np.ndarray, name: str, region: Tuple[float, float, float, float], threshold: float = .75,
              bright: bool = True) -> Optional[Point]:
    """Do tren anh that: icon that >= .91, cho khac <= .49. bright: bo qua icon bi bang khac lam toi."""
    if name not in _TEMPLATES:
        tpl = cv2.imread(os.path.join(_HERE, "patterns", "EventBoss", name + ".png"))
        if tpl is None:
            raise FileNotFoundError(f"patterns/EventBoss/{name}.png")
        _TEMPLATES[name] = tpl
    tpl = _TEMPLATES[name]
    h, w = img.shape[:2]
    x0, y0 = int(region[0] * w), int(region[1] * h)
    area = img[y0:int(region[3] * h), x0:int(region[2] * w)]
    if area.shape[0] < tpl.shape[0] or area.shape[1] < tpl.shape[1]:
        return None
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED))
    if score < threshold:
        return None
    th, tw = tpl.shape[:2]
    if bright and np.percentile(area[y:y + th, x:x + tw], 95) < .7 * np.percentile(tpl, 95):
        return None
    return x0 + x + tw // 2, y0 + y + th // 2


def find_calendar(img: np.ndarray) -> Optional[Point]:
    return find_icon(img, "icon_event_calendar", (.5, .06, 1, .40))


def find_gold(img: np.ndarray) -> Optional[Point]:
    return find_icon(img, "icon_event_gold", (0, .50, .2, .85))


def find_skills_button(img: np.ndarray) -> Optional[Point]:
    return find_icon(img, "btn_skills", (.8, .60, 1, .90))


def classify(img: np.ndarray, text: ScreenText) -> Page:
    """Popup nam tren cung duoc xet truoc."""
    f = text.find
    if f("phan thuong thang cap", (.2, .30, .8, .42), .75) and f("thang cap", (.2, .22, .8, .36), .7):
        return Page.LEVEL_UP
    if f("huong dan cach choi", (.2, .18, .8, .32), .7):
        return Page.GUIDE
    if f("dang o ngoai thanh ngai van muon tiep tuc tan cong chu", (0, .40, 1, .55), .62) \
            or f("toan bo binh si deu co the tham gia khieu chien trum cuoi", (0, .38, 1, .52), .62):
        return Page.WARNING
    if f("trieu hoi toan quan", (.2, .32, .8, .62), .72):
        return Page.SKILL_USE
    # Tai khoan cap thap khong co hang ky nang chien dau o day: ca bang nam thap hon 80 px.
    # Danh sach su kien co dong "Le bao tan chi huy" giong toi 0.76 (phone 4, 27/12); bang ky nang that doc duoc 1.0.
    if f("ky nang chi huy", (.3, .55, .7, .82), .85) and not f("su kien", (.35, 0, .65, .05), .75):
        return Page.SKILLS
    if f("tan cong 1 lan", (.1, .58, .58, .72), .72):
        return Page.ATTACK
    if f("tat ca", (.05, .10, .35, .20), .75):
        return Page.FORMATION
    if f("thong tin bo sung", (.3, .85, .7, .94), .7):
        return Page.BOSS
    if f("su kien", (.35, 0, .65, .05), .75):
        return Page.EVENTS
    if f("lien minh", (.6, .95, .95, 1), .7) or find_skills_button(img):
        return Page.MAP
    return Page.UNKNOWN


def not_started(img: np.ndarray) -> bool:
    """Bang boss mo duoc truoc ngay danh: dong ho ghi "4d 21:51:37 se bat dau", khong co nut Cong."""
    return any(read_text(img, crop, scale).find("se bat dau", threshold=.7)
               for scale in (5, 4, 6) for crop in ((.3, .045, .9, .09), (.35, .05, .75, .08),
                                                   (.3, .095, .9, .135)))   # vao tu cuon lich: hang tab day dong ho xuong


def read_count(img: np.ndarray) -> Tuple[Optional[int], Optional[Point]]:
    """So luot con lai tren nut "Cong (n/10)"; can hai lan doc giong nhau."""
    seen: List[int] = []
    for scale in (3, 4, 5, 3.5):
        text = read_text(img, (.6, .93, 1, .99), scale)
        for line, box in text.line_texts():
            m = re.search(r"\(?\s*([\dIlOo]{1,2})\s*/\s*([\dIlOo]{1,2})\s*\)?", line)
            if m is None:
                continue
            left, total = (int(re.sub("[Il]", "1", re.sub("[Oo]", "0", g))) for g in m.groups())
            if not 0 <= left <= total or total == 0:
                continue
            if left in seen:
                return left, (round((box[0] + box[2]) / 2), round((box[1] + box[3]) / 2))
            seen.append(left)
    return None, None


def read_cooldown(img: np.ndarray, icon: Point) -> Tuple[Optional[int], bool]:
    """(so giay hoi chieu duoi icon, co chu trang duoi icon hay khong)."""
    x, y = icon
    strip = img[y + 36:y + 58, max(0, x - 42):x + 42]
    has_text = strip.size > 0 and int((strip.min(axis=2) > 150).sum()) >= 25
    for y0, y1 in ((36, 58), (30, 62)):
        part = img[y + y0:y + y1, max(0, x - 42):x + 42]
        if part.size == 0:
            continue
        part = cv2.copyMakeBorder(part, 20, 20, 40, 40, cv2.BORDER_REPLICATE)
        dark = cv2.cvtColor(cv2.normalize(255 - part.max(axis=2), None, 0, 255, cv2.NORM_MINMAX), cv2.COLOR_GRAY2BGR)
        for source in (part, dark):
            for scale in (2, 3, 4, 5):
                for line, _ in read_text(source, None, scale).line_texts():
                    if re.search(r"\d", line):
                        seconds = parse_duration(line)
                        if seconds:
                            return seconds, True
    return None, has_text


def find_recall_icon(img: np.ndarray, text: ScreenText) -> Tuple[Optional[Point], bool]:
    """(vi tri icon Trieu hoi toan quan, da co ky nang hay chua). Chua hoc thi icon mau xam."""
    spot = find_icon(img, "icon_recall", (.45, .60, 1, .97), .6, bright=False)
    if spot:
        x, y = spot
    else:                            # icon xam hoac dang hoi: o co dinh so voi tieu de bang
        title = text.find("ky nang chi huy", (.3, .55, .7, .82), .75)
        if title is None:
            return None, False
        x, y = title.center[0] + 52, title.center[1] + 62
    patch = img[y - 14:y + 14, x - 14:x + 14]
    if patch.size == 0:
        return None, False
    return (x, y), float(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)[..., 1].mean()) >= 45


@dataclass
class EventBossResult:
    status: str                      # DONE / NO_EVENT / WAIT_RECALL / STOPPED / FAILED
    attacks: int
    summary: str
    retry_at: Optional[float] = None


class _End(Exception):
    def __init__(self, status: str, summary: str, retry_at: Optional[float] = None):
        super().__init__(summary)
        self.result = (status, summary, retry_at)


class EventBoss(EliteMonster):
    TAG = "EventBoss"
    LOG_FOLDER = "event_boss"
    EVENT = NAME                             # ten su kien, khong dau (iron_fist dung lai lop nay voi ten khac)
    TAB = "mat the chu"                      # dong dau cua tab trong Trung tam su kien

    def __init__(self, adapter, ledger: Optional[EventBossLedger] = None, on_recall: Callable[[], None] = lambda: None,
                 clock: Callable[[], float] = time.time, max_runtime_s: float = 1500.0, **kwargs):
        super().__init__(adapter, max_runtime_s=max_runtime_s, **kwargs)
        self.ledger, self.on_recall, self.clock = ledger, on_recall, clock
        self.attacks = 0
        self._via: Optional[str] = None      # "calendar" / "gold"
        self._tab_done = False
        self._entries = 0                    # so lan bam icon ma chua danh them duoc luot nao
        self._scrolls = 0
        self._misses: Dict[str, int] = {}
        self._left_before: Optional[int] = None
        self._stalls = 0
        self._want_recall = False
        self._recalled = False
        self._accept = False                 # danh voi so quan con trong thanh
        self._late = 0
        self._list_sig = None

    def run(self) -> EventBossResult:
        """Bat dau tu ban do (hoac mot man hinh cua su kien); ket thuc co gang ve lai ban do."""
        try:
            self._loop()
            status, summary, retry_at = "FAILED", "Het thoi gian", None
        except _End as end:
            status, summary, retry_at = end.result
        if status != "STOPPED":
            self.leave()
        if self.ledger is not None:
            if status == "DONE":
                self.ledger.mark_done()
            elif status == "NO_EVENT":
                self.ledger.mark_none()
            elif status == "WAIT_RECALL":
                self.ledger.mark_retry(retry_at)
        self._log(f"{status}: {summary} (danh {self.attacks} luot)")
        return EventBossResult(status, self.attacks, summary, retry_at)

    # ------------------------------------------------------------------
    def _loop(self) -> None:
        handlers = {
            Page.MAP: self._on_map, Page.EVENTS: self._on_events, Page.BOSS: self._on_boss,
            Page.ATTACK: self._on_attack, Page.WARNING: self._on_warning, Page.FORMATION: self._on_formation,
            Page.SKILLS: self._on_skills, Page.SKILL_USE: self._on_skill_use,
            Page.LEVEL_UP: lambda img, text: self._esc("dong bang thang cap"),
            Page.GUIDE: lambda img, text: self._esc("dong bang huong dan"), Page.UNKNOWN: self._on_unknown,
        }
        deadline = time.monotonic() + self.max_runtime_s
        previous, repeats = None, 0
        while time.monotonic() < deadline:
            self._check_stop()
            img, text = self._look()
            page = classify(img, text) if text else Page.UNKNOWN
            if page != Page.UNKNOWN:
                self._misses.pop("unknown", None)
            repeats = repeats + 1 if page == previous else 0
            previous = page
            if repeats >= (15 if page in (Page.EVENTS, Page.UNKNOWN) else 8):
                self._fail(img, f"stuck_{page.value}", f"Ket o man hinh {page.value}")
            handlers[page](img, text)

    def _check_stop(self) -> None:
        if self.should_stop():
            raise _End("STOPPED", "Nguoi dung dung task")

    def _wait(self, seconds: float) -> None:
        while seconds > 0:
            self._check_stop()
            self.sleep_fn(min(1.0, seconds))
            seconds -= 1.0

    def _fail(self, img, name: str, summary: str) -> None:
        self._save(img, name)
        raise _End("FAILED", summary)

    def _miss(self, what: str) -> int:
        self._misses[what] = self._misses.get(what, 0) + 1
        return self._misses[what]

    # -- vao bang su kien -------------------------------------------------
    def _on_map(self, img, text) -> None:
        if self._want_recall:
            spot = find_skills_button(img)
            if spot:
                self._tap(spot, "Ky nang chi huy")
            elif self._miss("skills_button") >= 4:
                self._give_up_recall("khong thay nut ky nang")
            else:
                self._wait(1)
            return
        spot = find_calendar(img)
        if spot:
            self._via = "calendar"
        elif self._via == "calendar" or self._miss("calendar") < 3:
            # Icon co the bi hieu ung che trong choc lat: xem vai lan roi moi dung loi vao kia.
            if self._miss("calendar_total") >= 12:
                self._fail(img, "no_icon", "Khong thay icon cuon lich")
            self._wait(1)
            return
        else:
            spot = find_gold(img)
            if spot is None:
                if self._miss("gold") >= 4:
                    self._fail(img, "no_icon", "Khong thay icon su kien")
                self._wait(1)
                return
            self._via = "gold"
        self._entries += 1
        if self._entries > 5:
            self._fail(img, "no_entry", "Vao bang su kien nhieu lan khong duoc")
        self._tab_done, self._scrolls, self._list_sig = False, 0, None
        self._misses.pop("tab", None), self._misses.pop("count", None)
        self._tap(spot, "Trung tam su kien (cuon lich)" if self._via == "calendar" else "Su kien (icon vang)")

    def _on_events(self, img, text) -> None:
        if self._want_recall:
            self._esc("thu quan truoc da")
            return
        region = (.4, .24, 1, .94)
        row = text.find(self.EVENT, region, .72) or read_text(img, (.3, .24, 1, .97), 3.5).find(self.EVENT, region, .72)
        if row:
            self._tap(row.center, self.EVENT)
            return
        sig = cv2.resize(cv2.cvtColor(img[int(.26 * len(img)):], cv2.COLOR_BGR2GRAY), (50, 80),
                         interpolation=cv2.INTER_AREA).astype(np.int16)
        end = self._list_sig is not None and float(np.abs(sig - self._list_sig).mean()) < 2.5
        if end or self._scrolls >= 12:
            if len([1 for t, b in text.line_texts() if b[1] > .26 * len(img)]) < 4:
                self._fail(img, "events_unreadable", "Khong doc duoc danh sach su kien")
            raise _End("NO_EVENT", f"Danh sach khong co {self.EVENT}")
        self._list_sig = sig
        self._scrolls += 1
        w, h = img.shape[1], img.shape[0]
        self._log(f"Cuon danh sach su kien ({self._scrolls})")
        self.adapter.swipe(w // 2, int(.86 * h) + self._top, w // 2, int(.45 * h) + self._top, 900)
        self._wait(1.5)

    def _on_unknown(self, img, text) -> None:
        """Trung tam su kien dang mo mot su kien khac cung roi vao day."""
        if text is not None and self._via == "calendar" and not self._tab_done and self._entries:
            if self._tap_tab(img, text):
                return
        if self._via == "calendar" and self._tab_done and text is not None and self._tabs(text):
            if self._miss("count") >= 5:
                raise _End("NO_EVENT", f"Bang {self.EVENT} khong co nut Cong")
        else:
            misses = self._miss("unknown")
            if misses >= 12:
                self._fail(img, "unknown", "Gap man hinh la")
            if misses in (4, 8) and self._clear_unknown():
                return
        self._wait(1)

    @staticmethod
    def _tabs(text: ScreenText) -> List[str]:
        return [t for t, b in text.line_texts() if b[1] < .09 * text.height and b[0] > .13 * text.width]

    def _tab_selected(self, img, text) -> Optional[bool]:
        """Tab dang mo co nen cam (do that: R-B 126, tab khac -8). None = khong doc duoc tab."""
        tab = text.find(self.TAB, (.1, 0, 1, .09), .72)
        if tab is None:
            return None
        x, y = tab.center[0], round(tab.box[1]) + 6      # tu mep tren: khung chu co luc gom ca dong hai
        part = img[y + 10:y + 16, max(0, x - 34):x + 34].astype(np.int16)
        return float((part[..., 2] - part[..., 0]).mean()) > 40

    def _tap_tab(self, img, text) -> bool:
        """Luon bam tab: trung tam su kien co the dang mo su kien khac."""
        region = (.1, 0, 1, .09)
        for source in (text, None, None):
            source = source or read_text(img, (.1, 0, 1, .10), 3 if source is text else 4)
            tab = source.find(self.TAB, region, .72)
            if tab:
                self._tab_done = True
                self._tap(tab.center, f"Tab {self.EVENT}")
                return True
        if self._tabs(text) and self._miss("tab") >= 5:
            self._save(img, "no_tab")
            raise _End("NO_EVENT", f"Trung tam su kien khong co tab {self.EVENT}")
        return False

    # -- danh -------------------------------------------------------------
    def _on_boss(self, img, text) -> None:
        if self._want_recall:
            self._esc("thu quan truoc da")
            return
        if self._via != "gold" and not self._tab_done:
            if self._tap_tab(img, text):
                return
            if not text.find(self.EVENT, (.2, 0, .8, .06), .75):
                self._wait(1)
                return
            self._tab_done = True            # bang vao tu icon vang: chi co tieu de, khong co tab
        if self._via == "calendar" and self._tab_selected(img, text) is False:
            self._tab_done = False           # cu bam bi nuot: khong duoc danh nham su kien khac
            if self._miss("tab_not_open") >= 5:
                self._fail(img, "tab_not_open", f"Bam tab {self.EVENT} khong an")
            return
        left, button = read_count(img)
        if left is None:
            tries = self._miss("count")
            if tries == 2 and not_started(img):
                raise _End("NO_EVENT", f"{self.EVENT} chua bat dau")
            if tries >= 5:
                self._save(img, "no_count")
                raise _End("FAILED", "Khong doc duoc so luot tren nut Cong")
            self._wait(1)
            return
        self._misses.pop("count", None)
        self._log(f"Con {left} luot")
        if self._left_before is not None:
            if left >= self._left_before:
                self._stalls += 1
                if self._stalls >= 2:
                    self._fail(img, "no_progress", "Da xuat quan ma so luot khong giam")
            else:
                self._stalls = 0
                self.attacks += self._left_before - left
            self._left_before = None
        if left == 0:
            if self._miss("zero") < 2:           # nhin lai lan nua: nham o day la mat ca su kien
                self._wait(1)
                return
            if not self.attacks and not_started(img):    # ghi nham "da xong" thi 5 ngay sau khong xem lai
                raise _End("NO_EVENT", f"{self.EVENT} chua bat dau")
            raise _End("DONE", "Het luot")
        if self.ledger is not None:
            self.ledger.mark_seen()
        self._left = left
        self._tap(button, "Cong")

    def _on_attack(self, img, text) -> None:
        if self._want_recall:
            self._esc("thu quan truoc da")
            return
        # Dong chu hien ra sau lan bam dau (Longan Lv.8, 2027-01-02: bam 8 lan roi bao ket).
        if text.find("co the khieu chien boss", (.1, .2, .95, .34), .72):
            raise _End("FAILED", "Thanh pho chua du cap de danh (can Lv.9)")
        # Con 1 luot thi chi co mot nut o giua (x = .5). Nut danh nhieu luot (phai mua) o x = .67: ngoai vung tim.
        spot = text.find("tan cong 1 lan", (.1, .58, .58, .72), .72)
        self._tap(spot.center, "Tan cong 1 lan")

    def _on_warning(self, img, text) -> None:
        if not self._accept:
            if (self.attacks or self._recalled) and self._late < 3:
                self._late += 1              # xe cua luot truoc / quan dang duoc goi ve sap toi
                self._esc("cho quan ve thanh")
                self._wait(6)
                return
            if not self._recalled:
                self._want_recall = True
                self._esc("con quan ngoai thanh: thu quan")
                return
            self._accept = True              # quan dang danh hoac tap ket khong goi ve duoc
        yes = text.find("xac nhan", (.3, .48, .7, .62), .65)
        if yes is None:
            self._wait(1)
            return
        x, y = yes.center
        box = (x - 48, y - 33)
        before = img[box[1] - 8:box[1] + 8, box[0] - 8:box[0] + 8].astype(np.int16)
        for _ in range(2):
            self._tap(box, "Khong nhac lai hom nay")
            after, _text = self._look()
            if after is None:
                continue
            now = after[box[1] - 8:box[1] + 8, box[0] - 8:box[0] + 8].astype(np.int16)
            if float(np.abs(now - before).mean()) > 8:
                break
        self._tap((x, y), "Xac nhan danh voi quan trong thanh")

    def _on_formation(self, img, text) -> None:
        spot = find_set_out(img)
        if spot is None:
            self._wait(1)
            return
        self._tap(spot, "Xuat phat")
        sent_at = time.monotonic()
        self._wait(1)
        after, seen = self._look()
        if seen is not None and classify(after, seen) == Page.FORMATION:
            return                           # chua di: vong lap se bam lai, qua nhieu lan thi dung
        self._left_before = getattr(self, "_left", None)
        self._entries, self._late = 0, 0
        self._misses.clear()
        self._wait(max(0.0, ATTACK_GAP_S - (time.monotonic() - sent_at)))

    # -- thu quan ---------------------------------------------------------
    def _on_skills(self, img, text) -> None:
        if not self._want_recall:
            self._esc("dong bang ky nang")
            return
        icon, learned = find_recall_icon(img, text)
        if icon is None:
            self._wait(1)
            return
        seconds, has_text = read_cooldown(img, icon)
        if seconds:
            self._cooling(seconds)
        elif has_text and self._miss("cooldown") < 5:
            self._wait(1)                    # co dong ho ma chua doc duoc
        elif has_text:
            self._cooling(1800)
        elif not learned:
            if self._miss("not_learned") >= 2:
                self._give_up_recall("tai khoan chua co ky nang")
                self._esc("dong bang ky nang")
        else:
            self._tap(icon, "Trieu hoi toan quan")

    def _on_skill_use(self, img, text) -> None:
        if not self._want_recall:
            self._esc("dong bang ky nang")
            return
        use = read_text(img, (.6, .44, 1, .76), 4).find("su dung", threshold=.7) or text.find("dung", (.7, .44, 1, .76), .75)
        if use and _colored(img, use.center):
            self._tap(use.center, "Su dung Trieu hoi toan quan")
            self._recalled, self._want_recall = True, False
            self._entries, self._late = 0, 0
            self.on_recall()
            self._wait(RECALL_WAIT_S)
        elif self._miss("use") >= 4:
            self._save(img, "recall_not_usable")
            self._give_up_recall("khong co nut Su dung")
            self._esc("dong bang ky nang")
        else:
            self._wait(1)

    def _cooling(self, seconds: int) -> None:
        now = self.clock()
        ready = now + seconds + 5
        self._log(f"Ky nang thu quan con hoi {seconds} giay")
        if seconds <= SHORT_COOLDOWN_S:
            self._esc("cho ky nang hoi")
            self._wait(seconds + 5)
            return
        if ready + getattr(self, "_left", 10) * SECONDS_PER_ATTACK + 300 < day_end(now):
            raise _End("WAIT_RECALL", f"Cho ky nang thu quan hoi {seconds // 60} phut", ready)
        self._give_up_recall("ky nang hoi khong kip truoc 07:00")
        self._esc("dong bang ky nang")

    def _give_up_recall(self, why: str) -> None:
        self._log(f"Khong thu quan duoc ({why}): danh voi so quan trong thanh")
        self._want_recall, self._accept, self._entries = False, True, 0

    # ------------------------------------------------------------------
    def leave(self) -> None:
        unknown = 0
        for _ in range(12):
            if self.should_stop():
                return
            img, text = self._look()
            page = classify(img, text) if text else Page.UNKNOWN
            if page == Page.MAP:
                return
            if page != Page.UNKNOWN:
                self._esc(f"roi {page.value}")
                continue
            unknown += 1
            if text is not None and self._entries and len(self._tabs(text)) >= 1 and unknown in (2, 5):
                self._esc("roi trung tam su kien")
            elif unknown >= 7:
                return                       # man la: de bo phuc hoi cua monster_task xu ly
            else:
                self.sleep_fn(1.0)
