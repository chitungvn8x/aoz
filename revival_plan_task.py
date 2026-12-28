"""revival_plan_task - Ke hoach phuc hung tan the, cho tai khoan moi.

Phan 1, bieu tuong may tinh bang xanh ben trai: moi chuong co 5-6 nhiem vu.
  du het            -> Nhan thuong -> Xac nhan -> chuong ke tiep
  con "Tiep tuc"    -> bam, roi di theo vong sang xanh cua game toi noi can lam: chieu mo si quan, nang cap si quan,
                       chieu mo linh, bo nhiem, nghien cuu, nang cap mien phi
  viec chua lam duoc (doi xay dung ban, thieu ve...) -> bo qua, lam nhiem vu khac; het viec thi dung.
Phan 2, Su kien Hot -> Con Duong Phuc Hung: thuong theo cap Chu thanh, bam mot lan nhan tat ca. Chi vao khi bieu tuong
co huy hieu do, nghia la co cap chua nhan.

Khong bao gio tieu vang hay bam goi nap: chi bam nut doc duoc nhan va khong co chu so.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from difflib import SequenceMatcher
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple

import cv2
import numpy as np

import city_expansion_task as ce
from city_expansion_task import CityExpansionResult, CityExpansionTask, Counts, Screen, _button_enabled, _Stop, is_blue_button
from screen_text import ScreenText, fold, read_text

_HERE = os.path.dirname(os.path.abspath(__file__))
Point = Tuple[int, int]
Box = Tuple[int, int, int, int]                       # x, y, w, h


class Page(str, Enum):
    """Man hinh rieng cua task nay (cac man hinh chung nam trong ce.Screen)."""
    PLAN = "PLAN"                        # bang nhiem vu cua chuong
    CHAPTER_DONE = "CHAPTER_DONE"        # "Hoan thanh chuoi nhiem vu"
    RECRUIT = "RECRUIT"
    RECRUITED = "RECRUITED"
    OFFICER = "OFFICER"
    OFFICER_UP = "OFFICER_UP"
    OFFICER_STAR = "OFFICER_STAR"        # bang "Thang sao"
    STAR_DONE = "STAR_DONE"              # "Thang sao thanh cong"
    TRAIN = "TRAIN"
    TRAINING = "TRAINING"
    APPOINT = "APPOINT"
    APPOINT_PICK = "APPOINT_PICK"
    SCIENCE = "SCIENCE"
    SCIENCE_TREE = "SCIENCE_TREE"
    SCIENCE_START = "SCIENCE_START"
    SCIENCE_BUSY = "SCIENCE_BUSY"
    CONVOY = "CONVOY"
    PROFILE = "PROFILE"                  # Thong tin nhan vat
    COMMANDER = "COMMANDER"              # Cong nghe chi huy
    COMMANDER_SKILL = "COMMANDER_SKILL"
    CONVOY_OPEN = "CONVOY_OPEN"
    TEAM_LOCKED = "TEAM_LOCKED"          # "Mo khoa vinh vien doi ngu xay dung so 2" = doi xay dung dang ban
    ROAD = "ROAD"                        # Su kien Hot


# ---------------------------------------------------------------------------
# Nhan dien
# ---------------------------------------------------------------------------
def _hsv(img: np.ndarray):
    return cv2.split(cv2.cvtColor(img, cv2.COLOR_BGR2HSV))


def _boxes(mask: np.ndarray, min_area: int) -> List[Box]:
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    return [tuple(int(v) for v in st[:4]) for st in stats[1:count] if st[4] >= min_area]


def red_pixels(img: np.ndarray, x0: int, y0: int, x1: int, y1: int, sat: int = 190, val: int = 120) -> int:
    part = img[max(0, y0):y1, max(0, x0):x1]
    if part.size == 0:
        return 0
    h, s, v = _hsv(part)
    return int((((h < 6) | (h > 174)) & (s > sat) & (v > val)).sum())


_RING_KERNELS: Dict[int, np.ndarray] = {}


def find_ring(img: np.ndarray, threshold: float = .27) -> Optional[Point]:
    """Vong sang xanh game dung de chi cho can bam. Do tren anh that: co vong >= .25, khong co <= .21."""
    pad = 30
    big = cv2.copyMakeBorder(img, pad, pad, pad, pad, cv2.BORDER_CONSTANT)
    h, s, v = _hsv(big)
    blue = ((h > 92) & (h < 118) & (s > 60) & (v > 205)).astype(np.float32)
    best, spot = threshold, None
    for r in range(26, 60, 2):
        if r not in _RING_KERNELS:
            n = 2 * r + 7
            k = np.zeros((n, n), np.float32)
            cv2.circle(k, (n // 2, n // 2), r, 1, 3)
            _RING_KERNELS[r] = k / k.sum()
        edge = cv2.filter2D(blue, -1, _RING_KERNELS[r], borderType=cv2.BORDER_CONSTANT)
        inside = cv2.boxFilter(blue, -1, (2 * r, 2 * r), borderType=cv2.BORDER_CONSTANT)
        _, score, _, loc = cv2.minMaxLoc(edge - .6 * inside)
        if score > best:
            best, spot = score, (loc[0] - pad, loc[1] - pad)
    return spot


def find_tablet(img: np.ndarray) -> Optional[Point]:
    tpl = cv2.imread(os.path.join(_HERE, "patterns", "RevivalPlan", "icon_tablet.png"))
    h, w = img.shape[:2]
    y0 = int(.60 * h)
    _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img[y0:int(.92 * h), :int(.2 * w)], tpl, cv2.TM_CCOEFF_NORMED))
    return (loc[0] + tpl.shape[1] // 2, y0 + loc[1] + tpl.shape[0] // 2) if score >= .85 else None


def _white(img: np.ndarray) -> np.ndarray:
    """Chi giu chu trang, bo nen ban do phia sau."""
    return np.clip(img.min(axis=2).astype(int) - 110, 0, 90).astype(np.uint8)


def _gold_frame(img: np.ndarray, use: Point) -> np.ndarray:
    height, uy = img.shape[0], use[1] / img.shape[0]
    h, s, v = _hsv(img)
    mask = (h > 18) & (h < 30) & (s > 170) & (v > 190)
    mask[:int((uy - .24) * height)] = mask[int((uy - .12) * height):] = False
    return cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))


def drag_to_selected(img: np.ndarray, use: Point) -> Optional[Tuple[Point, Point]]:
    """O dang chon bi mep day o cat mat mot phan (nguoi choi/game da keo day): duong keo cho no hien du. None: khong bi cat."""
    w = img.shape[1]
    for x, y, bw, bh in _boxes(_gold_frame(img, use), 60):
        if 50 <= bh <= 80 and 12 <= bw < 50:
            cy = y + bh // 2
            if x <= .13 * w:
                return (round(.40 * w), cy), (round(.62 * w), cy)
            if x + bw >= .87 * w:
                return (round(.62 * w), cy), (round(.40 * w), cy)
    return None


def selected_speedup(img: np.ndarray, use: Point) -> Optional[bool]:
    """O tang toc game dang chon san (vien vang): True = loai rieng cua linh/nghien cuu, False = loai chung."""
    uy = use[1] / img.shape[0]
    tiles = [b for b in _boxes(_gold_frame(img, use), 60) if 50 <= b[2] <= 80 and 50 <= b[3] <= 80]
    return ce._is_building_tile(img, tiles[0][0] + tiles[0][2] // 2, uy) if tiles else None


def find_hot_event(img: np.ndarray) -> Tuple[Optional[Point], bool]:
    """(bieu tuong Su Kien Hot, co huy hieu do hay khong)."""
    tpl = cv2.imread(os.path.join(_HERE, "patterns", "RevivalPlan", "label_hot_event.png"))
    h, w = img.shape[:2]                              # bieu tuong doi mau lien tuc; dong chu ben duoi thi khong
    y0, x0 = int(.12 * h), int(.55 * w)
    _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(
        _white(img[y0:int(.50 * h), x0:]), _white(tpl), cv2.TM_CCOEFF_NORMED))
    if score < .75:
        return None, False
    x, y = x0 + loc[0] + tpl.shape[1] // 2, y0 + loc[1] - 15
    return (x, y), red_pixels(img, x + 6, y - 24, x + 28, y) >= 25


@dataclass(frozen=True)
class QuestRow:
    y: int
    done: bool
    label: str = ""
    count: str = ""


def find_rows(img: np.ndarray) -> List[Tuple[int, bool]]:
    """Cac nut cuoi dong: vang = Nhan thuong (xong), xanh ngoc = Tiep tuc."""
    h, s, v = _hsv(img)
    rows = []
    top, bottom, x0 = int(.37 * img.shape[0]), int(.64 * img.shape[0]), int(.78 * img.shape[1])
    for lo, hi, done in ((18, 30, True), (80, 95, False)):
        mask = (h > lo) & (h < hi) & (s > 100) & (v > 130)
        mask[:top] = mask[bottom:] = False
        mask[:, :x0] = False
        closed = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((7, 11), np.uint8))
        rows += [(y + bh // 2, done) for x, y, bw, bh in _boxes(closed, 500) if bw >= 45 and 16 <= bh <= 34]
    return sorted(rows)


def read_row(img: np.ndarray, y: int, done: bool) -> QuestRow:
    h = img.shape[0]
    text = read_text(img, (.09, (y - 21) / h, .80, (y + 17) / h), 4)
    lines = [t for t, b in text.line_texts()]
    count = next((m.group(0).replace(" ", "") for t in lines for m in [re.search(r"\d+\s*/\s*\d+", t)] if m), "")
    label = max((t for t in lines), key=lambda t: len(re.sub(r"[^a-z]", "", fold(t))), default="")
    return QuestRow(y, done, fold(label), count)


def claim_ready(img: np.ndarray) -> bool:
    """Nut Nhan thuong / Xac nhan duoi bang: vien vang khi bam duoc, xam khi chua."""
    h, w = img.shape[:2]
    y, x = round(.782 * h), w // 2
    _, s, _ = _hsv(img[y - 3:y + 3, x - 50:x + 50])
    return float(np.median(s)) >= 90


def find_free_slots(img: np.ndarray) -> List[Point]:
    """Dau cong xanh la = cho bo nhiem con trong."""
    h, s, v = _hsv(img)
    mask = (h > 50) & (h < 75) & (s > 150) & (v > 170)
    return [(x + bw // 2, y + bh // 2) for x, y, bw, bh in _boxes(mask, 150)
            if 18 <= bw <= 40 and 18 <= bh <= 40 and y > .2 * img.shape[0]]


def find_level_claim(img: np.ndarray) -> Optional[Point]:
    """O qua mien phi dau tien co mui ten vang (cap da dat, chua nhan)."""
    h, s, v = _hsv(img)
    mask = (h > 20) & (h < 32) & (s > 200) & (v > 200)
    mask[:int(.47 * img.shape[0])] = False
    mask[:, :int(.20 * img.shape[1])] = mask[:, int(.28 * img.shape[1]):] = False
    arrows = [b for b in _boxes(mask, 15) if b[2] <= 16 and b[3] <= 12]
    if not arrows:
        return None
    y = min(b[1] for b in arrows)
    return round(.315 * img.shape[1]), min(y + 34, round(.93 * img.shape[0]))


def find_menu_icon(img: np.ndarray, name: str) -> Optional[Point]:
    """Nut trong menu tron cua cong trinh, dung khi game khong khoanh vong sang."""
    tpl = cv2.imread(os.path.join(_HERE, "patterns", "RevivalPlan", name + ".png"))
    _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED))
    return (loc[0] + tpl.shape[1] // 2, loc[1] + tpl.shape[0] // 2) if score >= .75 else None


def _mentions(label: str, word: str) -> bool:
    """`word` co trong nhan, chap nhan OCR sai mot chu cai (farm: "nghien cuu" -> "nehiencuu", "cong nghe" -> "cangnghe")."""
    n = len(word)
    return word in label or any(SequenceMatcher(None, word, label[i:i + n]).ratio() >= .85 for i in range(len(label) - n + 1))


def is_commander(label: str) -> bool:
    """Cong nghe chi huy (diem ky nang nhan vat), khac cong nghe cua Trung tam khoa hoc."""
    return _mentions(label, "congngh") and "chihuy" in label


def menu_for(label: str) -> Optional[str]:
    """Anh nut trong menu cong trinh ung voi nhiem vu."""
    if is_commander(label):
        return None
    if "congngh" in label or "nghiencu" in label or any(_mentions(label, w) for w in ("congnghe", "nghiencuu", "khacnhau")) \
            or _mentions(label[:7], "batdau"):        # chi nhiem vu "Bat dau nghien cuu ..." mo dau bang chu nay
        return "menu_research"
    if "siquan" not in label:
        return None
    return "menu_appoint" if "nhiem" in label else "menu_recruit" if "chieum" in label else "menu_officer"


def _starts_with_zero(badge: np.ndarray) -> bool:
    """'0/10' hay '1/10': OCR hay nham nen do hinh chu so dau (0: rong va rong ruot; 1: hep)."""
    big = cv2.resize(badge, None, fx=6, fy=6, interpolation=cv2.INTER_CUBIC)
    h, s, v = _hsv(big)
    green = (h > 42) & (h < 78) & (s > 110) & (v > 120)
    edges = np.flatnonzero(np.diff(np.r_[0, (green.sum(axis=0) > 5).astype(int), 0]))
    if len(edges) < 2 or edges[1] - edges[0] < 29:
        return False
    digit = green[:, edges[0]:edges[1]]
    rows = np.flatnonzero(digit.any(axis=1))
    mid_y, mid_x = (rows[0] + rows[-1]) // 2, digit.shape[1] // 2
    return float(digit[mid_y - 6:mid_y + 7, mid_x - 3:mid_x + 4].mean()) < .3


def find_open_techs(img: np.ndarray) -> List[Tuple[Point, bool]]:
    """Cong nghe nghien cuu duoc (so cap mau xanh la): (tam o, chua nghien cuu lan nao)."""
    h, s, v = _hsv(img)
    mask = (h > 42) & (h < 78) & (s > 110) & (v > 110)
    mask[:int(.14 * img.shape[0])] = mask[int(.88 * img.shape[0]):] = False
    closed = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 7), np.uint8))
    found = []
    for x, y, bw, bh in _boxes(closed, 60):
        if not (14 <= bw <= 36 and 7 <= bh <= 16):
            continue
        cx, cy = x + bw // 2, y + bh // 2
        found.append(((cx + 26, cy - 50), _starts_with_zero(img[cy - 7:cy + 8, max(0, cx - 14):cx + 15])))
    return found


def find_research_button(img: np.ndarray) -> Optional[Point]:
    """Nut xanh duong "Nghien cuu" goc phai duoi bang cong nghe; None khi xam hoac doc khong ro.

    Tim theo mau roi moi doc chu trong nut: bang nam giua man hinh nen moi doi may lech vai px, vung doc co dinh da cat
    doi hang chu tren Note10+ (farm 28/12: 57 lan deu bo qua). Ngay tren nut la dong ho, dinh vao thi bi coi la nut co gia.
    """
    height, width = img.shape[:2]
    h, s, v = _hsv(img)
    mask = (h >= 95) & (h <= 120) & (s >= 70) & (v >= 70)
    mask[:int(.68 * height)] = mask[int(.82 * height):] = False
    mask[:, :int(.52 * width)] = mask[:, int(.92 * width):] = False
    closed = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((9, 15), np.uint8))
    for x, y, bw, bh in _boxes(closed, 1500):
        if 100 <= bw <= 160 and 24 <= bh <= 48:
            go = ce._plain_button(img, "nghien cuu", (x / width, y / height, (x + bw) / width, (y + bh) / height))
            if go and is_blue_button(img, go):
                return go
    return None


_TREES = ("phat trien", "tai nguyen", "quan su", "phong ngu thanh pho", "chi huy")


def find_page(img: np.ndarray, text: ScreenText, screen: Screen):
    """Man hinh rieng cua task; tra lai `screen` neu la man hinh chung."""
    f = text.find
    if screen in (Screen.DIALOG, Screen.EXIT_GAME, Screen.WASTE_CONFIRM, Screen.PROTECTION, Screen.CHEST):
        return screen
    if f("phan thuong nhiem vu", (.2, .28, .8, .38), .75):
        return Screen.REWARD
    if f("thang sao thanh cong", (.2, .19, .8, .25), .75) and f("xac nhan", (.3, .66, .7, .71), .6):
        return Page.STAR_DONE
    if screen in (Screen.REWARD, Screen.SPEEDUP):
        return screen
    if f("mo khoa vinh vien", (0, .28, .8, .40), .7) or f("doi ngu xay dung so 2", (0, .32, .9, .44), .7):
        return Page.TEAM_LOCKED
    if f("phan thuong chuong muc", (.2, .62, .8, .70), .68):
        return Page.PLAN
    if f("hoan thanh chuoi nhiem vu", (.2, .40, .8, .50), .66) or (
            screen == Screen.UNKNOWN and f("xac nhan", (.35, .74, .65, .80), .75)):
        return Page.CHAPTER_DONE
    if f("hieu qua hien tai", (.1, .32, .7, .44), .7) and f("doi xe", (.3, .26, .7, .31), .7):
        return Page.CONVOY_OPEN
    if f("hieu qua hien tai", (.1, .32, .7, .44), .7):
        instant = f("lap tuc hoan thanh", (0, .50, .6, .75), .66)
        return Page.SCIENCE_BUSY if instant and instant.center[1] < .64 * text.height else Page.SCIENCE_START
    if f("thang toi cap cao nhat", (.1, .60, .5, .67), .66):
        return Page.COMMANDER_SKILL
    if screen != Screen.UNKNOWN:
        return screen
    if f("cong nghe chi huy", (.2, .04, .8, .10), .75):
        return Page.COMMANDER
    if f("thong tin nhan vat", (.2, .04, .8, .10), .75):
        return Page.PROFILE
    if f("si quan co the bo nhiem", (.2, .61, .8, .68), .7):
        return Page.APPOINT_PICK
    if f("chuc mung ngai", (.2, .20, .8, .29), .7) and f("xac nhan", (.5, .78, 1, .88), .7):
        return Page.RECRUITED
    if f("chieu mo thanh cong", (.1, .87, .9, .92), .66) and f("xac nhan", (.3, .91, .7, .97), .66):
        return Page.RECRUITED                         # bang mot si quan moi, nut o giua
    if f("chieu mo si quan", (.1, .04, .8, .10), .7):
        return Page.RECRUIT
    if f("diem nang luc", (.1, .22, .7, .27), .66) and f("nang cap", (.3, .17, .7, .23), .7):
        return Page.OFFICER_UP
    if f("thang sao", (.3, .17, .7, .23), .75) and f("manh ghep can", (.1, .66, .9, .71), .6):
        return Page.OFFICER_STAR
    if f("diem nang luc", (0, .16, .5, .22), .6) and (
            f("dac luyen", (.4, .04, .9, .10), .6) or f("noi chinh", (.05, .04, .35, .10), .6)):
        return Page.OFFICER
    if f("dang chieu mo", (.05, .81, .95, .87), .66):
        return Page.TRAINING
    if f("chieu mo", (.55, .94, 1, 1), .7) and f("lap tuc hoan thanh", (0, .90, .55, .96), .66):
        return Page.TRAIN
    if f("bo nhiem", (.3, .04, .7, .10), .7):
        return Page.APPOINT
    if f("nghien cuu doi xe", (.2, .04, .8, .10), .75):
        return Page.CONVOY
    if f("trung tam khoa hoc", (.2, .04, .8, .10), .75):
        return Page.SCIENCE
    if f("phan thuong thang bac", (.5, .40, 1, .48), .62) or (
            f("mien phi", (.1, .42, .4, .47), .7) and f("con duong", (.1, .05, 1, .12), .55)):
        return Page.ROAD
    if any(f(name, (.25, .04, .75, .10), .78) for name in _TREES):
        return Page.SCIENCE_TREE
    head = read_text(img, (.10, .04, 1, .115), 3)     # OCR ca anh hay bo sot dong tieu de nho
    if head.find("chieu mo si quan", threshold=.75):
        return Page.RECRUIT
    if head.find("phuc hung", threshold=.7):
        return Page.ROAD
    return screen


# ---------------------------------------------------------------------------
# Task
# ---------------------------------------------------------------------------
@dataclass
class RevivalPlanConfig:
    max_runtime_s: float = 900.0
    battle_timeout_s: float = 90.0
    settle_s: float = 1.6
    poll_s: float = 1.0
    max_same_screen: int = 6
    accept_protection_loss: bool = True
    dry_run: bool = False


class TechResearchSteps:
    """Cac buoc trong Trung tam khoa hoc, tu luc menu cong trinh mo ra: chon nhanh -> cong nghe -> bam Nghien cuu -> tang toc
    rieng (khong bao gio tra vang). Ghep truoc mot task dan xuat tu CityExpansionTask, dang ky `research_handlers()`.

    Task ghep vao can co: _wants_research, _leave(why), _tap_speedup(img, spot, why), _acted, _starting, _row_try, _moves,
    _bad_reads, _slots_tried, stats["researches"].
    """

    def _wants_research(self) -> bool:
        """Dang can nghien cuu; False thi cac buoc nay chi dong bang di ra."""
        return self._quest is not None and not self._acted

    def research_handlers(self) -> Dict[Page, Any]:
        return {Page.SCIENCE: self._on_science, Page.SCIENCE_TREE: self._on_science_tree,
                Page.SCIENCE_START: self._on_science_start, Page.SCIENCE_BUSY: self._on_science_busy}

    def _on_science(self, img, text) -> None:
        if not self._wants_research():
            self._esc("roi Trung tam khoa hoc")
            return
        self._moves += 1
        self._row_try += 1
        if self._row_try > 4:
            self._leave("khong ro can nghien cuu gi")
            return
        self._tap(find_ring(img) or (.733 * text.width, .31 * text.height), "Nhanh nghien cuu")

    def _on_science_tree(self, img, text) -> None:
        h, w = img.shape[:2]
        running = _button_enabled(img, (round(.885 * w), round(.943 * h)))
        if not self._wants_research():
            self._esc("roi cay nghien cuu")
            return
        self._moves += 1
        self._row_try += 1
        if self._row_try > 8:
            self._leave("khong nghien cuu duoc")
            return
        if running:
            self._starting = True
            self._tap((.885 * w, .943 * h), "Xem nghien cuu dang chay")
            return
        if self._starting:                            # da chay va da xong
            self._acted = True
            self._esc("nghien cuu xong")
            return
        ring = find_ring(img)
        if ring is None:                              # game khong chi ro: chon cong nghe chua tung nghien cuu
            techs = sorted(find_open_techs(img), key=lambda t: not t[1])
            techs = [spot for spot, _ in techs if spot not in self._slots_tried]
            if techs:
                self._slots_tried.append(techs[0])
                ring = techs[0]
        if ring is None and self._row_try < 5:
            self._wait(self.config.poll_s)
            return
        if ring is None:
            self._leave("khong ro can nghien cuu gi")
            return
        self._tap(ring, "Cong nghe duoc chi dinh")

    def _on_science_start(self, img, text) -> None:
        if not self._wants_research():
            self._esc("dong bang nghien cuu")
            return
        go = find_research_button(img)
        if go is None and self._bad_reads < 2:        # bang dang hien dan
            self._bad_reads += 1
            self._moves += 1
            self._wait(self.config.poll_s)
            return
        self._bad_reads = 0
        if go is None:
            self._leave("chua du dieu kien nghien cuu")
            return
        self.stats["researches"] += 1
        self._starting = True
        self._tap(go, "Nghien cuu")

    def _on_science_busy(self, img, text) -> None:
        if not self._wants_research():
            self._esc("dong bang nghien cuu")
            return
        self._moves += 1
        self._row_try += 1
        if self._row_try > 10:
            self._leave("dang nghien cuu, cho xong")
            return
        self._tap_speedup(img, (.75 * text.width, .59 * text.height), "Tang toc nghien cuu")


class RevivalPlanTask(TechResearchSteps, CityExpansionTask):
    """Dung chung vong lap va cac chot an toan cua CityExpansionTask."""

    MAX_TRIES = 3                 # so lan lam mot nhiem vu ma bo dem khong nhuc nhich

    def __init__(self, adapter=None, config: Optional[RevivalPlanConfig] = None, **kwargs):
        super().__init__(adapter, config or RevivalPlanConfig(), **kwargs)
        self.stats = Counts({k: 0 for k in ("chapters", "quests", "recruits", "officer_levels", "officer_stars", "trainings", "appointed",
                                     "researches", "free_upgrades", "upgrades", "speedups_used", "level_rewards")})

    def _reset_flow(self) -> None:
        super()._reset_flow()
        self._plan_done = False                       # khong con nhiem vu nao lam duoc
        self._road_done = False
        self._quest: Optional[QuestRow] = None        # nhiem vu dang lam
        self._acted = False                           # da lam xong viec o noi do: quay ra xem lai bang
        self._blocked: Dict[str, str] = {}            # nhan -> ly do
        self._tried: Dict[str, int] = {}
        self._scrolls = 0
        self._last_labels: List[str] = []
        self._city_steps = 0
        self._waits = 0
        self._no_tablet = 0
        self._tablet_taps = 0
        self._helped = False
        self._row_try = self._book_try = 0
        self._recruiting = False
        self._starting = False
        self._slots_tried: List[Point] = []
        self._tab_tries = 0
        self._road_claims = 0
        self._moves = 0

    def status(self) -> Dict[str, Any]:
        return {**super().status(), "task_key": "revival_plan_task"}

    def _recognise(self, img):
        text, screen = ce.recognise(img)
        return text, find_page(img, text, screen)

    def _handlers(self):
        leave = lambda why: lambda i, t: self._leave(why)       # noqa: E731
        return {**super()._handlers(),
                Page.PLAN: self._on_plan, Page.CHAPTER_DONE: self._on_chapter_done, Page.RECRUIT: self._on_recruit,
                Page.RECRUITED: self._on_recruited, Page.OFFICER: self._on_officer, Page.OFFICER_UP: self._on_officer_up,
                Page.OFFICER_STAR: self._on_officer_star,
                Page.STAR_DONE: lambda i, t: self._tap(         # ESC khong dong duoc bang nay
                    t.find("xac nhan", (.3, .66, .7, .71), .6).center, "Xac nhan thang sao"),
                Page.TRAIN: self._on_train, Page.TRAINING: self._on_training, Page.APPOINT: self._on_appoint,
                Page.APPOINT_PICK: self._on_appoint_pick, **self.research_handlers(), Page.CONVOY: self._on_convoy,
                Page.CONVOY_OPEN: self._on_convoy_open, Page.PROFILE: self._on_profile,
                Page.COMMANDER: self._on_commander, Page.COMMANDER_SKILL: self._on_commander_skill, Page.TEAM_LOCKED: self._on_team_locked, Page.ROAD: self._on_road,
                Screen.RESCUE_PLAN: leave("viec cua task Khai pha"), Screen.FORMATION: leave("can danh de khai pha"),
                Screen.CONQUER: leave("viec cua task Khai pha"), Screen.CLEAR_PANEL: leave("viec cua task Xay dung"),
                Screen.CLEAR_CONFIRM: leave("viec cua task Xay dung"), Screen.BUILD_NEW: leave("viec cua task Xay dung"),
                Screen.BATTLE_WON: lambda i, t: self._esc("dong bang thuong")}

    def _signature(self, screen):
        return (screen, tuple(self.stats.values()), len(self._blocked), sum(self._tried.values()), self._moves,
                self._acted, self._plan_done, self._road_done)

    # -- tien do ---------------------------------------------------------------
    def _block(self, why: str) -> None:
        if self._quest is not None and self._quest.label not in self._blocked:
            self._blocked[self._quest.label] = why
            self._log("SKIP", f"{self._quest.label} {self._quest.count}: {why}")
        self._acted = True

    def _leave(self, why: str) -> None:
        self._block(why)
        self._esc(why)

    @staticmethod
    def _same(a: str, b: str) -> bool:
        return SequenceMatcher(None, a, b).ratio() >= .84 and re.findall(r"\d+", a) == re.findall(r"\d+", b)

    def _is_blocked(self, label: str) -> bool:
        return any(self._same(label, b) for b in self._blocked)

    def _summary(self) -> str:
        done = f"Xong {self.stats['chapters']} chuong, lam {self.stats['quests']} nhiem vu, " \
               f"nhan thuong cap Chu thanh {self.stats['level_rewards']} lan"
        return done + (f"; con cho {len(self._blocked)} nhiem vu: " + ", ".join(sorted(set(self._blocked.values())))
                       if self._blocked else "")

    # -- thanh pho ---------------------------------------------------------------
    def _on_city(self, img, text) -> None:
        self._still_esc = self._chest_tries = 0
        self._recruiting = self._starting = False
        if self._finish is not None:
            raise self._finish
        if self._quest is not None and not self._acted:
            if self._walk(img):
                return
            if not self._acted:
                self._block("khong toi duoc noi lam nhiem vu")
        self._quest, self._acted = None, False
        self._city_steps = self._waits = 0
        if not self._plan_done:
            tablet = find_tablet(img)
            if tablet:
                ring = find_ring(img) if self._tablet_taps >= 2 else None
                if ring and ring[1] > .92 * img.shape[0] and .36 * img.shape[1] < ring[0] < .53 * img.shape[1]:
                    # Vua vao lien minh: game khoa moi nut, bat vao Tui do dung "Di doi lanh tho" (chi co 1 cai).
                    raise _Stop(CityExpansionResult.STUCK, "Game bat buoc dung vat pham Di doi lanh tho trong Tui do; "
                                                           "can nguoi choi quyet dinh, task khong tu doi thanh")
                self._tablet_taps += 1
                self._no_tablet = 0
                self._scrolls, self._last_labels = 0, []
                self._tap(tablet, "Ke hoach phuc hung tan the")
                return
            self._no_tablet += 1
            if self._no_tablet < 3:
                self._moves += 1
                self._wait(self.config.poll_s)
                return
            self._plan_done = True
        if not self._road_done:
            icon, badge = find_hot_event(img)
            if icon and badge:
                self._road_claims += 1
                self._road_done = self._road_claims >= 2
                self._tap(icon, "Su kien Hot (co thuong chua nhan)")
                return
            self._road_done = True
            self._log("ROAD", "Su kien Hot khong co huy hieu do: cap Chu thanh hien tai da nhan thuong")
        raise _Stop(CityExpansionResult.COMPLETED, self._summary())

    def _walk(self, img) -> bool:
        """Di theo vong sang tren ban do / menu cong trinh. False khi het cach."""
        h, w = img.shape[:2]
        if self._city_steps >= 6:
            return False
        ring = find_ring(img)
        if ring and ring[1] > .78 * h and ring[0] < .55 * w:
            ring = None                               # vong nhac bam lai bieu tuong nhiem vu, khong phai noi can lam
        if ring and ring[1] > .55 * h and ring[0] < .17 * w:
            ring = None                               # chan dung tron vien xanh o cot trai (phone 4, 27/12: bam vao la bi dan di cho khac)
        self._moves += 1
        menu = menu_for(self._quest.label)
        icon = find_menu_icon(img, menu) if menu else None
        if icon:                                      # vong sang tu tat sau it giay
            self._city_steps += 1
            self._tap(icon, "Nut trong menu cong trinh")
            return True
        if "trogiup" in self._quest.label or "giuplienminh" in self._quest.label:
            badge = find_menu_icon(img, "badge_help")
            if badge:
                self._city_steps += 1
                self._helped = True
                self._tap(badge, "Tro giup lien minh")
                return True
            if self._helped:                          # huy hieu da mat: xem lai bang, chua du thi cho luc khac
                self._acted = True
                return False
            self._block("chua ai trong lien minh can tro giup")
            return False
        if is_commander(self._quest.label):
            self._city_steps += 1
            self._tap((round(.9225 * w), round(.945 * h)), "Thong tin nhan vat")
            return True
        if ring is None and self._waits < 3:          # camera con dang chay
            self._waits += 1
            self._wait(self.config.poll_s)
            return True
        self._waits = 0
        self._city_steps += 1
        if ring is None:
            menu = self._upgrade_menu(img) if "thangcap" in self._quest.label else None
            ring = menu or (w // 2, round(.475 * h))
        self._tap(ring, "Theo vong sang huong dan")
        return True

    # -- bang nhiem vu -------------------------------------------------------------
    def _on_plan(self, img, text) -> None:
        self._tablet_taps = 0
        if claim_ready(img):
            self._quest = None
            self._tap((.5 * text.width, .768 * text.height), "Nhan thuong ca chuong")
            return
        if self._plan_done or (self._quest is not None and not self._acted):
            self._close_plan(text)
            return
        rows = find_rows(img)
        labels = []
        for y, done in rows:
            if done:
                continue
            row = read_row(img, y, done)
            labels.append(row.label)
            key = next((k for k in self._tried if self._same(k.split("|")[0], row.label)
                        and k.split("|")[1] == row.count), f"{row.label}|{row.count}")
            if self._is_blocked(row.label):
                continue
            if row.label.startswith("gia") and "lienminh" in row.label:               # vao lien minh nao la viec nguoi choi quyet dinh
                self._blocked[row.label] = "can nguoi choi chon lien minh"
                self._log("SKIP", f"{row.label}: can nguoi choi chon lien minh")
                continue
            if "zomb" in row.label or "ombie" in row.label:      # game dua ra ban do the gioi, bat bam radar tim quai
                self._blocked[row.label] = "can danh zombie ngoai ban do"
                self._log("SKIP", f"{row.label}: can danh zombie ngoai ban do, task nay khong danh")
                continue
            self._tried[key] = self._tried.get(key, 0) + 1
            self._quest = row
            if self._tried[key] > self.MAX_TRIES:
                self._block("lam roi nhung chua du")
                self._quest = None
                continue
            self.stats["quests"] += self._tried[key] == 1
            self._acted, self._city_steps, self._waits = False, 0, 0
            self._helped = False
            self._row_try, self._slots_tried = 0, []
            self._no_effect = self._bad_reads = self._book_try = 0
            self._tap((round(.86 * text.width), y), f"Tiep tuc: {row.label} {row.count}")
            return
        if self._scrolls < 3 and (labels != self._last_labels or self._scrolls == 0):
            self._scrolls += 1
            self._moves += 1
            self._last_labels = labels
            x = round(.47 * text.width)
            self._log("SCROLL", "xem cac nhiem vu phia duoi")
            if not self.config.dry_run:
                self.adapter.swipe(x, round(.60 * text.height), x, round(.42 * text.height), 600)
            self._wait(self.config.settle_s)
            return
        self._plan_done, self._quest = True, None
        self._log("PLAN", "khong con nhiem vu nao lam duoc luc nay")
        self._close_plan(text)

    def _close_plan(self, text) -> None:
        """ESC khong dong bang nay va bang khong co dau X: bam vung toi phia tren bang."""
        self._tap((.625 * text.width, .145 * text.height), "Dong bang Ke hoach phuc hung")

    def _on_chapter_done(self, img, text) -> None:
        self.stats["chapters"] += 1
        self._blocked, self._tried, self._quest = {}, {}, None
        self._scrolls, self._last_labels = 0, []
        self._tap((.5 * text.width, .768 * text.height), "Xac nhan (xong chuong)")

    # -- chieu mo si quan ------------------------------------------------------------
    def _on_recruit(self, img, text) -> None:
        if self._quest is None or self._acted:
            self._esc("roi Chieu mo si quan")
            return
        premium = "caocap" in self._quest.label
        h, w = img.shape[:2]
        x0, x1 = (.52, .98) if premium else (.02, .48)
        # So ve tren nut chuyen do khi khong du ve; bam luc do se mo bang mua.
        if red_pixels(img, round(x0 * w), round(.850 * h), round(x1 * w), round(.880 * h), 170, 170) >= 8:
            self._leave("het ve chieu mo si quan")
            return
        self._recruiting, self._acted = True, True
        self.stats["recruits"] += 1
        self._tap(((.69 if premium else .22) * w, .864 * h), f"Chieu mo {'cao cap' if premium else 'thuong'} 1 lan")

    def _on_recruited(self, img, text) -> None:
        self._recruiting = False
        go = text.find("xac nhan", (.5, .78, 1, .88), .7) or text.find("xac nhan", (.3, .91, .7, .97), .66)
        self._tap(go.center, "Xac nhan si quan nhan duoc")

    def _on_unknown(self, img, text) -> None:
        if self._recruiting and self._battle_since is not None:
            self._tap((.5 * text.width, .70 * text.height), "Bo qua hoat canh chieu mo")
        super()._on_unknown(img, text)
        if self._still_esc >= 3 and self._quest is not None:
            self._block("man hinh chua biet")

    # -- si quan ---------------------------------------------------------------------
    def _on_officer(self, img, text) -> None:
        if self._quest is None or self._acted or "si" not in self._quest.label:
            self._esc("roi man si quan")
            return
        if "thangsao" in self._quest.label:           # khong phai nang cap: dung tieu sach kinh nghiem
            self._star_officer(img, text)
            return
        self._moves += 1
        self._row_try += 1
        if self._row_try > 3:
            self._leave("khong nang cap duoc si quan")
            return
        self._tap((.9125 * text.width, .869 * text.height), "Them kinh nghiem")

    def _star_officer(self, img, text) -> None:
        """Chi chon si quan game gan nhan "Cap sao" (du manh)."""
        h, w = img.shape[:2]
        self._moves += 1
        self._row_try += 1
        if self._row_try > 6:
            self._leave("khong thang sao duoc si quan")
            return
        dot = red_pixels(img, round(.95 * w), round(.797 * h), round(.985 * w), round(.817 * h)) >= 8
        if dot or self._book_try < len(self._slots_tried):      # vong sang che mat cham do: vua chon xong thi cu mo
            self._book_try = len(self._slots_tried)
            self._tap((round(.92 * w), round(.8175 * h)), "Thang sao si quan dang chon")
            return
        strip = read_text(img, (0, .955, 1, .98), 4)
        tags = [t.center for t in strip.find_all("cap sao", threshold=.8)]
        tags = [t for t in tags if all(abs(t[0] - q[0]) > 20 for q in self._slots_tried)]
        if not tags:
            self._leave("chua si quan nao du manh de thang sao")
            return
        self._slots_tried.append(tags[0])
        self._tap((tags[0][0], round(.945 * h)), "Si quan du manh thang sao")

    def _on_officer_star(self, img, text) -> None:
        if self._quest is None or self._acted:
            self._esc("dong bang Thang sao")
            return
        go = ce._plain_button(img, "thang sao", (.3, .805, .7, .865))
        shared = text.find("manh si quan mau", (.4, .77, .9, .80), .6)       # manh dung chung: de nguoi choi quyet
        if go is None or shared or not _button_enabled(img, go):
            self._leave("chua du manh rieng de thang sao")
            return
        self._acted = True
        self.stats["officer_stars"] += 1
        self._tap(go, "Thang sao (manh rieng cua si quan)")

    def _on_officer_up(self, img, text) -> None:
        if self._quest is None or self._acted:
            self._esc("dong Nang cap si quan")
            return
        h, w = img.shape[:2]
        confirm = (round(.865 * w), round(.553 * h))
        if _button_enabled(img, confirm):
            self.stats["officer_levels"] += 1
            self._acted = True
            self._tap(confirm, "Xac nhan nang cap si quan")
            return
        rows = [.613, .698, .784]                     # sach 500, 1000, 3000: dung loai nho truoc
        if self._book_try >= len(rows):
            self._leave("het sach kinh nghiem si quan")
            return
        y = rows[self._book_try]
        self._book_try += 1
        self._moves += 1
        self._tap((.7775 * w, y * h), "Them mot sach kinh nghiem")

    # -- chieu mo linh -----------------------------------------------------------------
    def _on_train(self, img, text) -> None:
        if self._quest is None or self._acted or self._starting:
            if self._starting and not self._acted and self._no_effect:
                self._acted = True                    # da tang toc va da xong
            elif self._starting and not self._acted:
                self._block("khong chieu mo duoc linh")
            self._esc("roi trai linh")
            return
        go = ce._plain_button(img, "chieu mo", (.55, .945, .95, .99))
        if go is None or not _button_enabled(img, go):
            self._leave("nut Chieu mo linh chua bam duoc")
            return
        self._starting = True
        self.stats["trainings"] += 1
        self._tap(go, "Chieu mo linh")

    def _on_training(self, img, text) -> None:
        if self._quest is None or self._acted:
            self._esc("roi trai linh")
            return
        self._starting = True
        self._moves += 1
        self._row_try += 1
        if self._row_try > 6:
            self._leave("dang chieu mo linh, cho xong")
            return
        self._tap_speedup(img, (.70 * text.width, .961 * text.height), "Tang toc chieu mo linh")

    def _tap_speedup(self, img, spot, why: str) -> None:
        if is_blue_button(img, spot):
            self._bad_reads = 0
            self._tap(spot, why)
        elif self._bad_reads < 2:                     # co the bang dang hien dan
            self._bad_reads += 1
            self._wait(self.config.poll_s)
        else:
            self._bad_reads = 0
            self._leave("dang cho xong, khong con tang toc rieng")

    def _on_speedup(self, img, text) -> None:
        """Chi dung tang toc rieng cua linh / nghien cuu; loai chung de danh cho xay dung."""
        if self._quest is None or self._acted:
            self._esc("dong bang tang toc")
            return
        view = ce.read_speedup(img, text)
        if view.free:
            self._acted = True
            self._tap(view.free, "Mien phi")
            return
        own = selected_speedup(img, view.use) if view.use else None
        if own is None and self._bad_reads < 4:
            self._bad_reads += 1
            self._moves += 1
            drag = drag_to_selected(img, view.use) if view.use else None
            if drag:
                self._log("DRAG", "o tang toc dang chon bi mep bang cat")
                self.adapter.swipe(*drag[0], *drag[1], 500)
            self._wait(self.config.poll_s)
            return
        self._bad_reads = 0
        if not own or self._no_effect > 5:
            self._leave("dang cho xong, khong con tang toc rieng")
            return
        self._no_effect += 1
        self.stats["speedups_used"] += 1
        self._tap(view.use, "Su dung loai tang toc rieng game chon san")

    def _on_waste(self, img, text) -> None:
        ok = text.find("xac nhan", (.3, .50, .7, .62), .7)
        if self._quest is None or self._acted or ok is None:
            self._esc("khong dung")
            return
        self._tap(ok.center, "Xac nhan (du vai phut tang toc rieng)")

    # -- bo nhiem -------------------------------------------------------------------------
    def _on_appoint(self, img, text) -> None:
        ring = find_ring(img)                         # vong sang phu xanh len dau cong nen o do khong tu nhan ra duoc
        slots = [p for p in ([ring] if ring else []) + find_free_slots(img)
                 if all(abs(p[0] - q[0]) + abs(p[1] - q[1]) > 20 for q in self._slots_tried)]
        if self._quest is None or self._acted or not slots:
            self._acted = True
            self._esc("roi Bo nhiem")
            return
        slot = slots[0]
        self._slots_tried.append(slot)
        self._moves += 1
        self._tap(slot, "Cho bo nhiem con trong")

    def _on_appoint_pick(self, img, text) -> None:
        hit = text.find("bo nhiem", (.3, .77, .7, .84), .7)
        go = hit.center if hit else None
        if go is None or not _button_enabled(img, go) or self._quest is None:
            self._moves += 1
            self._esc("khong co si quan phu hop")
            return
        self.stats["appointed"] += 1
        self._tap(go, "Bo nhiem")

    # -- cong nghe chi huy --------------------------------------------------------------------
    def _commander_done(self, why: str) -> bool:
        self._moves += 1
        self._row_try += 1
        if self._quest is None or self._acted or not is_commander(self._quest.label):
            self._esc(why)
            return True
        if self._row_try > 6:
            self._leave("khong thap sang duoc cong nghe chi huy")
            return True
        return False

    def _on_profile(self, img, text) -> None:
        if not self._commander_done("roi Thong tin nhan vat"):
            self._tap((.82 * text.width, .418 * text.height), "Cong nghe chi huy")

    def _on_commander(self, img, text) -> None:
        if not self._commander_done("roi Cong nghe chi huy"):
            self._tap(find_ring(img) or (.5 * text.width, .276 * text.height), "Toc do xay dung")

    def _on_commander_skill(self, img, text) -> None:
        if self._commander_done("dong bang ky nang"):
            return
        go = ce._plain_button(img, "nang cap", (.52, .60, .88, .67))
        if go is None or not _button_enabled(img, go):
            self._leave("het diem ky nang chi huy")
            return
        self._acted = True                            # nhiem vu chi can 1 diem
        self._tap(go, "Nang cap (1 diem ky nang)")

    # -- doi hanh quan ----------------------------------------------------------------------
    def _on_convoy(self, img, text) -> None:
        """Xuong xe > Nghien cuu doi xe: chi mo o doi xe game dang chi (vong sang)."""
        if self._quest is None or self._acted:
            self._esc("roi Nghien cuu doi xe")
            return
        ring = find_ring(img)
        self._moves += 1
        self._row_try += 1
        if self._row_try > 4:
            self._leave("chua mo duoc doi xe")
        elif ring is None or ring[1] > .25 * text.height:
            self._wait(self.config.poll_s)
        else:
            self._tap(ring, "Doi xe duoc chi dinh")

    def _on_convoy_open(self, img, text) -> None:
        if self._quest is None or self._acted:
            self._esc("dong bang doi xe")
            return
        go = find_menu_icon(img, "label_open")        # chu "Mo" ngan qua, OCR khong doc duoc
        if go is None or not .70 < go[1] / text.height < .78 or not is_blue_button(img, go):
            self._leave("chua du dieu kien mo doi xe")
            return
        self._acted = True
        self._tap(go, "Mo doi xe (luong thuc + dau)")

    # -- nang cap cong trinh ---------------------------------------------------------------
    def _on_upgrade(self, img, text) -> None:
        if self._quest is None or self._acted:
            self._esc("dong bang nang cap")
            return
        view = ce.read_upgrade(img)
        if view.free:
            self.stats["free_upgrades"] += 1
            self._acted = True
            self._tap(view.free, "Mien phi (nang cap ngay)")
            return
        if view.forward:
            self._leave("can cong trinh khac truoc")
            return
        if view.upgrade is None:
            self._leave("thieu dieu kien nang cap")
            return
        self.stats["upgrades"] += 1
        self._acted = True
        self._tap(view.upgrade, "Nang cap")

    def _on_team_locked(self, img, text) -> None:
        self.stats["upgrades"] -= self.stats["upgrades"] > 0
        self._leave("doi xay dung dang ban")

    def _on_chest(self, img, text) -> None:
        super()._on_chest(img, text)
        if self._finish is not None:                  # thieu tai nguyen chi chan nhiem vu nay, khong dung ca task
            self._finish = None
            self._block("thieu tai nguyen")

    def _on_team(self, img, text) -> None:
        self._esc("dong Doi ngu xay dung")

    # -- Con Duong Phuc Hung ----------------------------------------------------------------
    def _on_road(self, img, text) -> None:
        h, w = img.shape[:2]
        tab = read_text(img, (.10, .05, 1, .115), 4).find("phuc hung", threshold=.62)
        x = tab.center[0] if tab else round(.235 * w)
        if red_pixels(img, x + 10, round(.045 * h), x + 38, round(.075 * h)) < 25 or self._tab_tries >= 4:
            self._road_done = True
            self._esc("roi Con Duong Phuc Hung")
            return
        self._tab_tries += 1
        self._moves += 1
        spot = find_level_claim(img)
        if spot is None or self._tab_tries == 1:
            self._tap((x, .075 * h), "Con Duong Phuc Hung")
            return
        self.stats["level_rewards"] += 1
        self._tap(spot, "Nhan tat ca thuong cap Chu thanh")
