"""city_expansion_task.py - Khai pha thanh pho cho tai khoan moi.

Lap lai theo "Ke hoach giai cuu X" trong MAIN CITY:
  bieu tuong ke hoach -> o dat ke tiep
    * o dat danh duoc  -> Khieu chien; thua thi Choi lai den khi co Bo qua; nhan qua
    * o dat khoa "Cap chu thanh dat Lv.X" -> Chu thanh -> Nang cap
        thieu cong trinh phu thuoc -> Chuyen tiep -> nang cong trinh do truoc
        dang xay -> dung vat pham tang toc den khi nut chuyen thanh Mien phi

Ket thuc khi khong con vat pham tang toc nao dung duoc ma khong lang phi. Trang thai
nam trong game nen chay lai la tiep tuc dung cho.

An toan: khong bao gio bam nut tieu vang hay goi nap. Nut vang nam cung vi tri voi nut
"Mien phi", nen chi bam khi DOC DUOC chu "Mien phi"; doc khong chac thi khong bam.
"""
from __future__ import annotations

import difflib
import logging
import math
import os
import re
import time
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import cv2
import numpy as np

from rating_popup import find_rating_refuse
from roi_adapter import ReferenceFrame
from screen_text import dark_on_white, Hit, ScreenText, fold, parse_duration, read_text

logger = logging.getLogger(__name__)
_HERE = os.path.dirname(os.path.abspath(__file__))


class Screen(str, Enum):
    CITY = "CITY"
    RESCUE_PLAN = "RESCUE_PLAN"
    FORMATION = "FORMATION"
    BATTLE_WON = "BATTLE_WON"
    BATTLE_LOST = "BATTLE_LOST"
    REWARD = "REWARD"
    DIALOG = "DIALOG"
    BUILD_TEAM = "BUILD_TEAM"
    SPEEDUP = "SPEEDUP"
    WASTE_CONFIRM = "WASTE_CONFIRM"
    UPGRADE = "UPGRADE"
    EXIT_GAME = "EXIT_GAME"
    PRIVACY = "PRIVACY"
    # Chiem dat / tu sua / xay moi (city_development_task)
    CLEAR_PANEL = "CLEAR_PANEL"          # bang "Giai phong quang truong", nut Cong
    CLEAR_CONFIRM = "CLEAR_CONFIRM"      # "luc luong khong du, co tiep tuc tan cong khong"
    SKIP_CONFIRM = "SKIP_CONFIRM"        # "chac chan bo qua chien dau khong"
    CLEAR_WON = "CLEAR_WON"
    CLEAR_LOST = "CLEAR_LOST"            # "Giai phong quang truong that bai"
    LEVEL_UP = "LEVEL_UP"
    BUILD_NEW = "BUILD_NEW"              # bang xay moi, nut Mien phi / Kien tao
    EVENT = "EVENT"                      # Ke Hoach 7 Ngay (game bat buoc ghe mot lan)
    CHEST = "CHEST"                      # "Su dung nhanh ruong vat tu"
    GOLD_BUY = "GOLD_BUY"                # "Ngai se su dung vang de mua" phan tai nguyen thieu: khong bao gio bam
    INSTANT = "INSTANT"                  # "Lap tuc hoan thanh Nang cap", nut ghi Mien phi hoac gia vang
    OFFER = "OFFER"
    CONQUER = "CONQUER"      # dieu kien cong chiem mot cong trinh hoang
    FEATURE = "FEATURE"      # "Da mo tinh nang moi", nut Tiep tuc
    BANNER = "BANNER"        # quang cao su kien toan man hinh (nen video), nut "Tim hieu"; ESC la dong
    PROTECTION = "PROTECTION"  # "Thanh pho thang toi Lv.9 se mat di bao ve"
    DRAWER = "DRAWER"        # ngan "Chieu mo binh si" ben trai con mo, che nut Doi ngu xay dung
    ISLAND = "ISLAND"        # "Hai dao cua toi": huong dan bat buoc, ESC khong thoat duoc
    UNKNOWN = "UNKNOWN"


class CityExpansionResult(str, Enum):
    OUT_OF_SPEEDUPS = "OUT_OF_SPEEDUPS"
    INSUFFICIENT_RESOURCES = "INSUFFICIENT_RESOURCES"
    NO_RESCUE_PLAN = "NO_RESCUE_PLAN"
    PROTECTION_LIMIT = "PROTECTION_LIMIT"
    COMPLETED = "COMPLETED"
    TARGET_LEVEL_REACHED = "TARGET_LEVEL_REACHED"    # Chu thanh da / dang len cap dich: khai pha xong han
    TIME_LIMIT = "TIME_LIMIT"
    CANCELLED = "CANCELLED"
    STUCK = "STUCK"
    CAPTURE_FAILED = "CAPTURE_FAILED"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"


# Cac ket qua la diem dung binh thuong: script chay tiep task / tai khoan khac.
_OK_RESULTS = {
    CityExpansionResult.OUT_OF_SPEEDUPS,
    CityExpansionResult.INSUFFICIENT_RESOURCES,
    CityExpansionResult.NO_RESCUE_PLAN,
    CityExpansionResult.PROTECTION_LIMIT,
    CityExpansionResult.COMPLETED,
    CityExpansionResult.TARGET_LEVEL_REACHED,
    CityExpansionResult.TIME_LIMIT,
}


@dataclass
class CityExpansionConfig:
    max_runtime_s: float = 3600.0
    battle_timeout_s: float = 240.0
    settle_s: float = 1.6            # cho camera/bang dung yen sau khi bam
    poll_s: float = 1.0
    max_same_screen: int = 6         # bam mai ma van dung man hinh do -> coi la ket
    accept_protection_loss: bool = True    # len Lv.9 la mat bao ve; nguoi dung dong y 2026-12-23
    target_hall_level: int = 13      # khong nang Chu thanh qua cap nay (nguoi dung chon 2026-12-26); toi cap nay con chiem not
                                     # khu dat cuoi ma no mo ra roi moi xong (nguoi dung nhac 2027-01-01)
    filler_buildings: Optional[List[str]] = None    # nhom cong trinh duoc nang thay (side_upgrade.GROUPS); None = mac dinh
    target_pressed: bool = False     # lan chay truoc da bam nang len cap dich nhung chua kip xac nhan
    side_jobs: bool = True           # thieu tai nguyen thi cho doi xay nang mo / trai linh (side_upgrade)
    side_job_until: float = 0.0      # doi xay dang lam viec phu toi gio nay: khong tang toc cho no
    side_wait_until: float = 0.0     # lan truoc tim khap ma khong co viec phu nao hop: toi gio nay moi tim lai
    side_quick: bool = False         # luot ghe ngan: viec phu la cong trinh dau tien hop dieu kien, khong tim ban thap nhat
    side_memory: Optional[Dict] = None    # cap thap nhat da biet cua tung loai (side_upgrade), do phai mo lai tung nha
    # Chi tim viec cho doi xay dang ranh roi dung: {"need": {...}, "short": [...]} cua cong trinh dang cho tai nguyen
    side_only: Optional[Dict] = None
    tap_points: Optional[Dict[str, int]] = None    # "bang>cong trinh" -> diem bam da mo dung o lan chay truoc
    save_frames: bool = False        # luu anh khi mo nham cong trinh / khong doc duoc gio (engine bat)
    dry_run: bool = False            # chi ghi log, khong bam


@dataclass
class CityExpansionTaskResult:
    success: bool
    result_type: str
    summary: str
    payload: Dict[str, Any] = field(default_factory=dict)
    error_code: Optional[str] = None
    next_wake_at: Optional[float] = None      # gio nen chay lai (cong trinh dang xay sap xong)

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SpeedupTile:
    seconds: int
    building_only: bool
    x: int
    y: int

    @property
    def key(self) -> Tuple[int, bool]:
        return self.seconds, self.building_only


# ---------------------------------------------------------------------------
# Nhan dien (khong co tac dung phu, test duoc tren anh)
# ---------------------------------------------------------------------------
_TEAM_ICON: Optional[np.ndarray] = None
_HELP_HAND: Optional[np.ndarray] = None


def find_build_team_icon(img: np.ndarray, threshold: float = 0.80) -> Optional[Tuple[int, int]]:
    """Bieu tuong bua/co le ben trai. Chi hien ro khi HUD thanh pho khong bi che."""
    global _TEAM_ICON
    if _TEAM_ICON is None:
        _TEAM_ICON = cv2.imread(os.path.join(_HERE, "patterns", "CityExpansion", "icon_build_team.png"))
        if _TEAM_ICON is None:
            raise FileNotFoundError("patterns/CityExpansion/icon_build_team.png")
    h, w = img.shape[:2]
    y0 = int(.08 * h)
    strip = img[y0:int(.40 * h), 0:int(.18 * w)]
    _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(strip, _TEAM_ICON, cv2.TM_CCOEFF_NORMED))
    if score < threshold:
        return None
    th, tw = _TEAM_ICON.shape[:2]
    # Tuong quan khong doi khi popup lam toi nen -> phai xet them do sang.
    if np.percentile(strip[loc[1]:loc[1] + th, loc[0]:loc[0] + tw], 97) < 130:
        return None
    return loc[0] + tw // 2, y0 + loc[1] + th // 2


def find_help_hands(img: np.ndarray) -> List[Tuple[int, int]]:
    """Bong bong ban tay "nho lien minh giup" tren cong trinh, gan giua man hinh nhat truoc.

    Do 28/12: ban tay that .755 - .892, moi thu khac tren hon 4000 anh <= .65.
    """
    global _HELP_HAND
    if _HELP_HAND is None:
        _HELP_HAND = cv2.imread(os.path.join(_HERE, "screenshots", "building_upgrade", "building_help_button.png"))
        if _HELP_HAND is None:
            return []
    h, w = img.shape[:2]
    x0, y0 = int(.10 * w), int(.17 * h)
    scores = cv2.matchTemplate(img[y0:int(.80 * h), x0:int(.90 * w)], _HELP_HAND, cv2.TM_CCOEFF_NORMED)
    th, tw = _HELP_HAND.shape[:2]
    hands = []
    while len(hands) < 5:
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < .70:
            break
        hands.append((x0 + x + tw // 2, y0 + y + th // 2))
        scores[max(0, y - th):y + th, max(0, x - tw):x + tw] = 0
    return sorted(hands, key=lambda p: (p[0] - .5 * w) ** 2 + (p[1] - .42 * h) ** 2)


def build_team_is_idle(img: np.ndarray, icon: Optional[Tuple[int, int]]) -> bool:
    """True chi khi so duoi bieu tuong doc ro la 0/x. Do tren 613 anh that: 0/1 >= .91, 1/1 <= .51."""
    if icon is None:
        return False
    x, y = icon
    area = img[y + 15:y + 30, max(0, x - 11):x + 1].min(axis=2)          # chu trang, nen co mau thi toi di
    tpl = cv2.imread(os.path.join(_HERE, "patterns", "CityExpansion", "team_idle_digit.png"), cv2.IMREAD_GRAYSCALE)
    if area.shape[0] < tpl.shape[0] or area.shape[1] < tpl.shape[1]:
        return False
    return float(cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED).max()) >= .80


_TEAM_DIGITS: Dict[str, Dict[int, np.ndarray]] = {}


def read_team_count(img: np.ndarray, icon: Optional[Tuple[int, int]]) -> Optional[Tuple[int, int]]:
    """(so doi dang xay, tong so doi) duoi bieu tuong bua: 0/1, 1/1, 0/2, 1/2, 2/2. None khi doc khong chac.

    Do tren 114 anh that: chu so dung >= .50 va hon chu so khac it nhat .16; duoi .60 thi thoi, coi nhu khong doc duoc.
    """
    if icon is None:
        return None
    if not _TEAM_DIGITS:
        for side, digits in (("busy", (0, 1, 2)), ("total", (1, 2))):
            _TEAM_DIGITS[side] = {d: cv2.imread(os.path.join(_HERE, "patterns", "CityExpansion", f"team_{side}_{d}.png"),
                                                cv2.IMREAD_GRAYSCALE) for d in digits}
    x, y = icon
    found = []
    for side, x0 in (("busy", x - 9), ("total", x + 2)):
        area = img[y + 18:y + 35, max(0, x0 - 2):x0 + 11].min(axis=2)     # chu trang, nen co mau thi toi di
        marks = []
        for digit, tpl in _TEAM_DIGITS[side].items():
            if tpl is None or area.shape[0] < tpl.shape[0] or area.shape[1] < tpl.shape[1]:
                return None
            marks.append((float(cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED).max()), digit))
        marks.sort(reverse=True)
        if marks[0][0] < .60 or marks[0][0] - marks[1][0] < .12:
            return None
        found.append(marks[0][1])
    return (found[0], found[1]) if found[0] <= found[1] else None


def build_team_is_free(img: np.ndarray, icon: Optional[Tuple[int, int]]) -> bool:
    """Con doi xay nao ranh khong: 0/1, 0/2 va ca 1/2 (hai doi, mot doi dang xay)."""
    count = read_team_count(img, icon)
    return count[0] < count[1] if count else build_team_is_idle(img, icon)


def _lit(img: np.ndarray, region: Tuple[float, float, float, float]) -> bool:
    """Vung nay co chu trang sang (khong bi bang khac lam toi)."""
    h, w = img.shape[:2]
    part = img[int(region[1] * h):int(region[3] * h), int(region[0] * w):int(region[2] * w)].min(axis=2)
    return float(np.percentile(part, 98)) >= 170


def classify(img: np.ndarray, text: ScreenText) -> Screen:
    """Thu tu quan trong: popup nam tren cung duoc xet truoc."""
    f = text.find
    if f("thoat game ngay bay gio chu", (0, .25, 1, .75), .7):
        return Screen.EXIT_GAME
    if sum(f(phrase, (0, y, .55, y + .14), .7) is not None for phrase, y in
           (("chieu mo binh si", .13), ("quan ly noi chinh", .38), ("doi ngu hanh quan", .62))) >= 2:
        return Screen.DRAWER
    if f("ngai se su dung vang de mua", (0, .25, 1, .65), .82):
        return Screen.GOLD_BUY
    if f("lap tuc hoan thanh", (.1, .25, .9, .45), .78) and f("ngai muon dung mot it vang de", (0, .35, 1, .60), .8):
        return Screen.INSTANT
    # Hoi thoai co the hien de len ca bang khac (vd. bang Thang cap).
    if f("bo qua", (.75, 0, 1, .20)):
        return Screen.DIALOG
    if f("xac nhan", (.3, .50, .7, .62)) and (
            f("ngai chac chan muon dung chu", (0, .42, 1, .58), .7) or f("so voi thoi gian con lai", (0, .42, 1, .58), .7)):
        return Screen.WASTE_CONFIRM
    if f("se mat di bao ve", (0, .44, 1, .54), .7):
        return Screen.PROTECTION
    if f("da mo tinh nang moi", (.1, .22, .9, .33), .7):
        return Screen.FEATURE
    if f("su dung nhanh ruong vat tu", (0, .10, 1, .60), .7):
        return Screen.CHEST
    if f("chac chan bo qua chien dau", (0, .42, 1, .58), .7):
        return Screen.SKIP_CONFIRM
    if f("co tiep tuc phat dong tan cong", (0, .42, 1, .58), .66):
        return Screen.CLEAR_CONFIRM
    # Hai tieu de chi khac hai chu cuoi; ban thua con co cau "Rat tiec, bo doi cua ngai khong the giai phong".
    if f("rat tiec, bo doi cua ngai khong the giai phong", (.1, .30, .9, .55), .7):
        return Screen.CLEAR_LOST
    if f("giai phong quang truong thanh cong", (.1, .30, .9, .50), .7):
        return Screen.CLEAR_WON
    if f("giai phong quang truong", (.2, 0, .8, .10), .7):
        return Screen.CLEAR_PANEL
    if f("ke hoach 7 ngay", (.2, 0, .8, .10), .8) or f("dang nhap moi ngay", (0, .5, .6, .7), .8):
        return Screen.EVENT
    if f("huong dan ve bao mat du lieu ca nhan", (0, .10, 1, .35), .7):
        return Screen.PRIVACY
    if f("ngai da nhan duoc", (0, .20, 1, .45), .68):
        return Screen.REWARD
    if f("choi lai", (.5, .55, 1, 1)) and (f("bo qua", (0, .55, .5, 1)) or f("thoat", (0, .55, .5, 1))):
        return Screen.BATTLE_LOST
    if f("phan thuong thang cap", (.2, .34, .8, .42), .8) and f("thang cap", (.3, .28, .7, .35), .7):
        return Screen.LEVEL_UP
    if f("hoan thanh nhiem vu", (0, .25, 1, .60), .7):
        return Screen.BATTLE_WON
    if f("si quan len tran", (.2, 0, .8, .10), .7) and f("khieu chien", (.2, .85, .8, 1), .7):
        return Screen.FORMATION
    # Bang nang cap co the ghi "Bo sung nhien lieu", gan giong "Su dung". Chu trang tren nut Nang cap con sang
    # nghia la khong co bang nao de len no.
    if f("nang cap", (.55, .92, 1, 1), .7) and f("lap tuc hoan", (0, .88, .5, .96), .62) and _lit(img, (.65, .945, .87, .985)):
        return Screen.UPGRADE
    if f("su dung", (.3, .55, .7, .80)) and (
            f("thoi gian tang toc", (0, .50, 1, .72), .62) or f("dao cu tang toc", (0, .68, 1, .82), .62)
            or f("mien phi", (.5, .55, 1, .66), .7)):
        return Screen.SPEEDUP
    if f("dieu kien cong chiem", (.2, .50, .8, .62), .7):
        return Screen.CONQUER
    if f("doi ngu xay dung", (.2, .15, .8, .40), .7):
        return Screen.BUILD_TEAM
    if f("hieu qua cap tiep theo", (.2, .35, .8, .65), .7) or (
            f("nang cap", (.55, .92, 1, 1), .7) and f("lap tuc hoan", (0, .88, .5, .96), .62)):
        return Screen.UPGRADE
    if f("kien tao", (.55, .92, 1, 1), .7) and f("lap tuc hoan", (0, .88, .5, .96), .62):
        return Screen.BUILD_NEW
    # Vong sang huong dan co the che chu "Nang cap": nhan bang dong the thang va "Lv.4 > Lv.5".
    if f("sau khi kich hoat the thang", (0, .85, .9, .92), .6) and f("lap tuc hoan", (0, .90, .5, .96), .62) \
            and len(text.find_all("lv", (.3, .38, .7, .43), .5)) >= 1:
        return Screen.UPGRADE
    if f("ke hoach giai cuu", (.2, 0, .8, .10), .66):
        return Screen.RESCUE_PLAN
    if f("hai dao cua toi", (.2, 0, .8, .12), .75):
        return Screen.ISLAND
    if find_build_team_icon(img) is not None:
        return Screen.CITY
    # Mot bieu tuong tren ban do nam duoi nut bua lam diem khop giam: can them thanh menu duoi.
    if f("nhiem vu", (.15, .95, .45, 1), .7) and f("lien minh", (.6, .95, .9, 1), .7) \
            and find_build_team_icon(img, .66) is not None:
        return Screen.CITY
    # Quang cao tien that toan man hinh: gia '29.000' tren nut vang o giua, phia duoi.
    if any(re.search(r"\d{2,3}[.,]\d{3}\b", t) and .84 < b[1] / text.height < .97
           and .3 < (b[0] + b[2]) / 2 / text.width < .7 for t, b in text.line_texts()):
        return Screen.OFFER
    return Screen.UNKNOWN


def recognise(img: np.ndarray) -> Tuple[ScreenText, Screen]:
    """Doc + phan loai; OCR ca anh doi khi sot nut 'Bo qua' nho o goc nen doc lai goc do phong to."""
    text = read_text(img)
    screen = classify(img, text)
    if screen in (Screen.UNKNOWN, Screen.LEVEL_UP, Screen.REWARD):
        corner = read_text(img, (.70, .04, 1, .20), 4)
        if classify(img, corner) == Screen.DIALOG:
            return corner, Screen.DIALOG
    if screen == Screen.UNKNOWN and find_banner_button(img):
        return text, Screen.BANNER
    if screen == Screen.UNKNOWN:            # OCR co luc chi ra 1-2 dong cho ca man hinh; man dung yen thi lap mai
        again = read_text(img, None, 3)
        if len(again.line_texts()) > len(text.line_texts()):
            return again, classify(img, again)
    return text, screen


def find_banner_button(img: np.ndarray) -> Optional[Tuple[int, int]]:
    """Nut "Tim hieu" cua quang cao su kien (ben phai hoac o giua). Nen dong nen khong the cho no dung yen."""
    for scale in (2, 3, 4):
        hit = read_text(img, (.25, .62, 1, .92), scale).find("tim hieu", threshold=.75)
        if hit:
            return hit.center
    # Kieu cong su kien: bon nut o duoi, moi nut mot muc. ESC cung dong duoc; can it nhat hai ten khop.
    menu = read_text(img, (.02, .69, .98, .87), 3)
    hits = [menu.find(name, threshold=.72)
            for name in ("chuan bi quan nhu", "khieu chien tuyen", "dai gioi han", "dai huu han")]
    hits = [h for h in hits if h]
    if len(hits) >= 2:
        return hits[0].center
    # "Ghep tran tuc thi, quyet chien sa truong" (nut Tiep tuc o giua): lua chay lien tuc nen khong cho no dung yen.
    title = read_text(img, (.10, .66, .90, .78), 3)
    go = read_text(img, (.30, .78, .70, .87), 3).find("tiep tuc", threshold=.7)
    if go and (title.find("ghep tran tuc thi", threshold=.7) or title.find("chien sa truong", threshold=.7)):
        return go.center
    return None


def find_banner_close(img: np.ndarray, threshold: float = .75) -> Optional[Tuple[int, int]]:
    """Dau X xanh trang cua quang cao su kien. Co loai (Ghep tran tuc thi) ESC khong dong duoc, phai bam X."""
    h, w = img.shape[:2]
    tpl = cv2.imread(os.path.join(_HERE, "patterns", "Shared", "close_x_blue_white.png"), cv2.IMREAD_GRAYSCALE)
    x0, y0 = int(.70 * w), int(.06 * h)
    area = cv2.cvtColor(img[y0:int(.35 * h), x0:], cv2.COLOR_BGR2GRAY)
    _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, tpl, cv2.TM_CCOEFF_NORMED))
    if score < threshold:
        return None
    return x0 + loc[0] + tpl.shape[1] // 2, y0 + loc[1] + tpl.shape[0] // 2


def find_rescue_icon(img: np.ndarray) -> Optional[Tuple[int, int]]:
    h, w = img.shape[:2]
    hit = None
    for crop, scale in (((.08, .50, .40, .66), 3), ((.08, .45, .42, .70), 3), ((.08, .50, .40, .66), 4)):
        text = read_text(img, crop, scale)
        hit = text.find("ke hoach giai cuu", threshold=.60) or text.find("ke hoach", threshold=.66)
        if hit:
            break
    if hit is None:
        return None
    return round(.075 * w), round(hit.center[1] + .008 * h)


def find_beacon(img: np.ndarray) -> Optional[Tuple[int, int]]:
    """Chan cot sang do tren o dat ke tiep (chan dung doi theo chuong, cot sang thi khong)."""
    h, w = img.shape[:2]
    y0, y1, x0, x1 = int(.15 * h), int(.80 * h), int(.18 * w), int(.86 * w)
    b, g, r = (c.astype(np.int16) for c in cv2.split(img[y0:y1, x0:x1]))
    beams = []
    # Lan hai cho cot sang nhat (o dau chuong moi): nguong mau thap hon nhung cot phai cao hon.
    for level, dg, db, tall in ((170, 110, 110, 24), (150, 70, 80, 40)):
        red = ((r > level) & (r - g > dg) & (r - b > db)).astype(np.uint8)
        beam = cv2.dilate(cv2.erode(red, np.ones((24, 2), np.uint8)), np.ones((24, 2), np.uint8))
        count, _, stats, _ = cv2.connectedComponentsWithStats(beam)
        beams = [st for st in stats[1:count] if st[2] <= 16 and tall <= st[3] <= 90]
        if beams:
            break
    if not beams:
        return _short_beacon(img)
    x, y, bw, bh, _ = max(beams, key=lambda st: st[3])
    return int(x0 + x + bw // 2), int(y0 + y + bh)


def _short_beacon(img: np.ndarray) -> Optional[Tuple[int, int]]:
    """Cot sang ngan (~22 px) duoi chan dung nho, khi camera vua ve o dat ke tiep.

    Den do, can cau va lua cung ra vet do ngan nhu the, nen chi tim o giua man hinh (camera luon dat o ke tiep
    o do) va doi co vien cam cua chan dung ngay tren cot.
    """
    h, w = img.shape[:2]
    y0, y1, x0, x1 = int(.40 * h), int(.65 * h), int(.40 * w), int(.60 * w)
    b, g, r = (c.astype(np.int16) for c in cv2.split(img[y0:y1, x0:x1]))
    red = ((r > 170) & (r - g > 90) & (r - b > 90)).astype(np.uint8)
    kernel = np.ones((14, 2), np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(cv2.erode(red, kernel), kernel))
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    orange = cv2.inRange(hsv, (4, 151, 201), (28, 255, 255)) > 0
    best = None
    for x, y, bw, bh, _ in stats[1:count]:
        cx, top = int(x0 + x + bw // 2), int(y0 + y)
        glow = int(orange[max(0, top - 50):top + 4, max(0, cx - 24):cx + 24].sum())
        if bw <= 10 and 18 <= bh <= 90 and glow >= 60 and (best is None or glow > best[0]):
            best = glow, cx, top + int(bh)
    return best[1:] if best else None


def find_guide_hand(img: np.ndarray, threshold: float = .85) -> Optional[Tuple[int, int]]:
    """Dau ngon tro cua ban tay huong dan (deo gang nau)."""
    tpl = cv2.imread(os.path.join(_HERE, "patterns", "CityExpansion", "guide_hand.png"))
    _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED))
    if score >= threshold:
        return max(0, loc[0] - 14), loc[1] + 2
    # Icon sat mep phai (vd "7 ngay"): ban tay bi man hinh cat, chi con thay cac ngon.
    # Do tren 964 anh that: ban tay >= .78, khong phai ban tay <= .57.
    tpl = cv2.imread(os.path.join(_HERE, "patterns", "CityExpansion", "guide_hand_edge.png"))
    x0 = int(.85 * img.shape[1])
    _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(img[:, x0:], tpl, cv2.TM_CCOEFF_NORMED))
    return (x0 + loc[0] - 8, loc[1] + 2) if score >= .75 else None


def find_offer_close(img: np.ndarray, threshold: float = .72) -> Optional[Tuple[int, int]]:
    h, w = img.shape[:2]
    tpl = cv2.imread(os.path.join(_HERE, "patterns", "CityExpansion", "icon_offer_close.png"))
    x0, y0 = int(.70 * w), int(.06 * h)
    area = cv2.cvtColor(img[y0:int(.35 * h), x0:], cv2.COLOR_BGR2GRAY)     # nen dong nen so tren anh xam
    _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, cv2.cvtColor(tpl, cv2.COLOR_BGR2GRAY), cv2.TM_CCOEFF_NORMED))
    if score < threshold:
        return None
    return x0 + loc[0] + tpl.shape[1] // 2, y0 + loc[1] + tpl.shape[0] // 2


def find_plot_center(img: np.ndarray) -> Optional[Tuple[int, int]]:
    """Tam o dat ke tiep theo vien vang cam (giai doan Ke hoach Titan, camera khong dua no ve giua)."""
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = ((hsv[..., 0] >= 12) & (hsv[..., 0] <= 28) & (hsv[..., 1] > 190) & (hsv[..., 2] > 200)).astype(np.uint8)
    mask[:int(.24 * h)] = 0
    mask[int(.80 * h):] = 0
    mask[:, int(.86 * w):] = 0
    mask = cv2.dilate(mask, np.ones((7, 7), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    boxes = [st for st in stats[1:count] if st[2] >= .18 * w and st[3] >= .07 * h]
    if not boxes:
        return None
    x, y, bw, bh, _ = max(boxes, key=lambda st: st[2] * st[3])
    return int(x + bw // 2), int(y + bh // 2)


def find_titan_icon(img: np.ndarray) -> Optional[Tuple[int, int]]:
    h, w = img.shape[:2]
    hit = read_text(img, (.05, .14, .45, .22), 3).find("ke hoach titan", threshold=.6)
    return (round(.075 * w), round(hit.center[1])) if hit else None


def find_lock_label(img: np.ndarray) -> Optional[Tuple[int, int]]:
    """Dong 'Cap chu thanh dat Lv.X' tren o dat bi khoa; bam vao do thi camera ve Chu thanh."""
    # Guava, 2027-01-02: the line stood there plainly, 3 and 4 read nothing at all, 2 and 2.5 read it.
    for scale in (3, 4, 2, 2.5):
        hit = read_text(img, (.2, .22, .95, .60), scale).find("cap chu thanh dat", threshold=.62)
        if hit:
            return round(hit.center[0]), round(hit.center[1])
    return None


def plot_is_locked(img: np.ndarray, text: ScreenText) -> bool:
    region = (.2, .35, 1, .70)
    return bool(text.find("cap chu thanh dat", region, .66) or any(
        re.search(r"d.t\s*[Ll]v", t) for t, b in text.line_texts() if .35 < b[1] / text.height < .70))


def _plain_button(img: np.ndarray, label: str, region: Tuple[float, float, float, float]) -> Optional[Tuple[int, int]]:
    """Tra ve tam nut CHI KHI doc duoc nhan va vung do khong co chu so (gia vang)."""
    for scale in (4, 3, 5):
        text = read_text(img, region, scale)
        if any(re.search(r"\d", t) for t, _ in text.line_texts()):
            return None
        hit = text.find(label, threshold=.74)
        if hit:
            return hit.center
    return None


def _button_enabled(img: np.ndarray, center: Tuple[int, int]) -> bool:
    """Nut bam duoc co mau (xanh la / xanh duong); nut khoa mau xam."""
    x, y = center
    patch = img[max(0, y - 14):y + 14, max(0, x - 45):x + 45]
    if patch.size == 0:
        return False
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    return float(np.median(hsv[..., 1])) >= 70


def is_blue_button(img: np.ndarray, center: Tuple[float, float]) -> bool:
    """Nut mau xanh duong. Nut cung cho mau vang / xanh la la mua hoac tra vang: khong duoc bam mu."""
    x, y = round(center[0]), round(center[1])
    patch = img[max(0, y - 9):y + 9, max(0, x - 38):x + 38]
    if patch.size == 0:
        return False
    hue, sat, val = cv2.split(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV))
    return float(((hue >= 95) & (hue <= 120) & (sat >= 70) & (val >= 70)).mean()) >= .5


def find_team_button(img: np.ndarray, text: ScreenText, label: str, bottom: float) -> Optional[Tuple[int, int]]:
    """Nut xanh duong cuoi dong tren bang Doi ngu xay dung. OCR ca anh co luc doc hong chu nho nen doc lai rieng cot nut."""
    region = (.68, .36, 1, bottom)
    for source in (lambda: text, lambda: read_text(img, region, 4), lambda: read_text(img, region, 3)):
        for hit in source().find_all(label, region, .7):
            if is_blue_button(img, hit.center):
                return hit.center
    return None


def find_team_free(img: np.ndarray, text: ScreenText) -> Optional[Tuple[int, int]]:
    """Nut "Mien phi" cua cong trinh sap xong; doc lai sat nut: phai ro chu va khong co chu so."""
    spot = find_team_button(img, text, "mien phi", .64)
    if spot is None:
        return None
    h, w = img.shape[:2]
    return _plain_button(img, "mien phi", (spot[0] / w - .09, spot[1] / h - .018, spot[0] / w + .09, spot[1] / h + .018))


@dataclass(frozen=True)
class UpgradeView:
    forward: Optional[Tuple[int, int]]
    free: Optional[Tuple[int, int]]
    upgrade: Optional[Tuple[int, int]]


def read_dependency_names(img: np.ndarray, forward: Tuple[int, int]) -> List[str]:
    """Cac cach doc ten cong trinh phu thuoc (chu do ben trai nut Chuyen tiep). Chu do tren nen toi rat
    kho doc nen thu them kenh mau sang nhat va nhieu co; noi dung ghep chung duoc so voi tieu de bang xay."""
    y = forward[1] / img.shape[0]
    bright = cv2.merge([img.max(axis=2)] * 3)
    names = set()
    for source in (img, bright):
        for scale, half in ((3, .018), (4, .018), (5, .018), (5, .024)):
            for t, _ in read_text(source, (.09, y - half, .46, y + half), scale).line_texts():
                name = re.sub(r"[^a-z0-9]", "", fold(t))
                if len(name) >= 5:
                    names.add(name)
    return sorted(names)


def needed_building(names: List[str]) -> Optional[str]:
    """Loai cong trinh ma dong dieu kien ghi; None khi chu doc qua meo hoac giong hai loai."""
    from building_upgrade_task import PANEL_TITLES
    scores = sorted(((max((difflib.SequenceMatcher(None, re.sub(r"[^a-z]", "", n), title.replace(" ", "")).ratio()
                           for n in names), default=0.0), key) for key, title in PANEL_TITLES.items()), reverse=True)
    return scores[0][1] if scores[0][0] >= .72 and scores[0][0] - scores[1][0] >= .10 else None


def read_panel_title(img: np.ndarray) -> str:
    lines = [fold(t).strip() for s in (3, 4) for t, _ in read_text(img, (.25, .05, .75, .09), s).line_texts()]
    return max(lines, key=len, default="")


def read_upgrade_level(img: np.ndarray) -> Optional[int]:
    """Cap hien tai tren dong 'Lv.12 > Lv.13'. Chi tin khi doc duoc ca hai so va chung lien nhau.

    OCR hay tra ve rong o tung co anh (dong chu nho giua nen toi) chu khong doc sai: thu them anh dao mau.
    Do tren 27 anh that 28/12: rieng (anh goc, 6) 26, (dao mau, 3) 26, (anh goc, 4) 15."""
    inverted = dark_on_white(img)
    for picture, scale in ((img, 6), (inverted, 3), (inverted, 2.5), (img, 4), (img, 3), (img, 5)):
        row = " ".join(t for t, _ in read_text(picture, (.3, .36, .7, .44), scale).line_texts())
        hits = [int(n.replace("l", "1").replace("I", "1")) for n in re.findall(r"[Ll][vVyY][.,: ]*([\dlI]{1,2})(?![\dlI])", row)]
        if len(hits) == 2 and hits[1] == hits[0] + 1:
            return hits[0]
    return None


def read_team_hall_level(img: np.ndarray) -> Optional[int]:
    """So cap trong dong 'Chu thanh Lv. 5 dang duoc thang cap' cua bang Doi ngu xay dung."""
    for scale in (3, 4, 5):
        for line, _ in read_text(img, (.10, .30, 1, .45), scale).line_texts():
            hit = re.search(r"thanh\W*lv[.,: ]*(\d{1,2})(?!\d)", fold(line))
            if hit:
                return int(hit.group(1))
    return None


def same_building(a: str, b: str) -> bool:
    a, b = (re.sub(r"[^a-z0-9]", "", x) for x in (a, b))
    return min(len(a), len(b)) >= 4 and difflib.SequenceMatcher(None, a, b).ratio() >= .72


def read_upgrade(img: np.ndarray) -> UpgradeView:
    h, w = img.shape[:2]
    rows = read_text(img, (.78, .60, 1, .84), 4)
    hits = rows.find_all("chuyen tiep", threshold=.66)
    forward = hits[0].center if hits else None
    free = _plain_button(img, "mien phi", (.05, .93, .48, .99))
    if free and not _button_enabled(img, free):
        free = None
    # Nut Nang cap luon o cung vi tri tren bang nay; mau sac quyet dinh bam duoc hay khong.
    spot = (round(.7525 * w), h - round(.092 * w))
    upgrade = spot if _button_enabled(img, spot) else None
    return UpgradeView(forward, free, upgrade)


@dataclass(frozen=True)
class SpeedupView:
    remaining_s: Optional[int]
    free: Optional[Tuple[int, int]]
    tiles: List[SpeedupTile]
    use: Optional[Tuple[int, int]]


_UNIT_S = {"min": 60, "hour": 3600, "day": 86400}


def _is_building_tile(img: np.ndarray, cx: int, use_y: float) -> bool:
    """Ten duoi o: "Tang toc xay dung (...)" la loai xay dung, "Tang toc (...)" la loai chung.

    Ten dai bi game thu nho nen thuong khong doc duoc; ten ngan cua loai chung doc ro.
    """
    w = img.shape[1]
    y = _panel_y(img, use_y)
    for scale in (4, 6, 8):
        text = read_text(img, (cx / w - .10, y(-.135), cx / w + .10, y(-.10)), scale)
        joined = fold("".join(t for t, _ in text.line_texts()))
        if "xay" in joined or "dung" in joined:
            return True
        if re.search(r"\d(phut|gio|ngay)", joined):
            return False
    return True


def _panel_y(img: np.ndarray, uy: float) -> Callable[[float], float]:
    """Vi tri tren bang tang toc, tinh tu nut Su dung. Bang rong bang man hinh nen khoang cach theo CHIEU RONG;
    cac so do tren may 400x844. Tinh theo chieu cao thi may 400x822 bi lech, cat mat dinh chu so dong ho."""
    k = 2.11 * img.shape[1] / img.shape[0]
    return lambda dy: uy + dy * k


_CLOCK_DIGITS: List[List[np.ndarray]] = []    # moi chu so hai mau: vi tri le nua diem anh nen net ve khac nhau
_CLOCK_CELLS = (14, 20, 30, 36, 46, 52)       # mep trai tung chu so trong HH:MM:SS (be rong chu so co dinh)
_CLOCK_COLONS = (28, 44)


def _clock_strip(img: np.ndarray, uy: float) -> np.ndarray:
    """Dai anh xam chua dong ho, thu ve man hinh rong 400; cot 0 = x 150."""
    h, w = img.shape[:2]
    y = _panel_y(img, uy)
    part = img[max(0, round(y(-.273) * h)):round(y(-.244) * h), round(.375 * w):round(.65 * w)]
    if part.size == 0:
        return np.zeros((24, 110), np.uint8)
    gray = cv2.cvtColor(part, cv2.COLOR_BGR2GRAY)
    return gray if w == 400 else cv2.resize(gray, (110, max(1, round(gray.shape[0] * 400 / w))), interpolation=cv2.INTER_AREA)


def _match_clock(strip: np.ndarray) -> Optional[int]:
    """So mau tung chu so cua dong ho MM:SS / HH:MM:SS. Mot chu so khong chac thi coi nhu khong doc duoc."""
    if not _CLOCK_DIGITS:
        sheet = cv2.imread(os.path.join(_HERE, "patterns", "CityExpansion", "clock_digits.png"), cv2.IMREAD_GRAYSCALE)
        if sheet is None:
            raise FileNotFoundError("patterns/CityExpansion/clock_digits.png")
        _CLOCK_DIGITS.extend(np.vsplit(d, 2) for d in np.hsplit(sheet, 10))
    ink = strip.max(axis=0) > 130
    if ink[62:].any():                                    # dai hon HH:MM:SS (co ngay): de OCR doc
        return None
    full = bool(ink[46:].any())
    if not all(ink[c - 1:c + 2].any() for c in _CLOCK_COLONS[:2 if full else 1]):
        return None
    value = []
    for x in _CLOCK_CELLS[:6 if full else 4]:
        cell = strip[:, x - 1:x + 8]
        scores = [max(float(cv2.matchTemplate(cell, t, cv2.TM_CCOEFF_NORMED).max()) for t in pair)
                  for pair in _CLOCK_DIGITS]
        first, second = sorted(scores)[:-3:-1]
        if first < .80 or first - second < .05:
            return None
        value.append(scores.index(first))
    parts = [value[i] * 10 + value[i + 1] for i in range(0, len(value), 2)]
    if any(p > 59 for p in parts[1:]):
        return None
    return parts[0] * 3600 + parts[1] * 60 + parts[2] if full else parts[0] * 60 + parts[1]


def _read_clock(img: np.ndarray, uy: float) -> Optional[int]:
    """Dong ho H:MM:SS. OCR hay bo sot ca chuoi dai nhung doc duoc chuoi ngan, nen doc 'HH:MM' va
    'MM:SS' rieng roi doi chieu phan phut; hai nua khong khop thi coi nhu khong doc duoc."""
    h, w = img.shape[:2]
    y = _panel_y(img, uy)
    part = img[int(y(-.272) * h):int(y(-.245) * h), int(.375 * w):int(.625 * w)]
    if part.size == 0:
        return None
    big = cv2.resize(cv2.cvtColor(part, cv2.COLOR_BGR2GRAY), None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
    on = (big > 130).any(axis=0).astype(int)
    edges = np.flatnonzero(np.diff(np.r_[0, on, 0]))
    glyphs = list(zip(edges[::2], edges[1::2]))[-8:]      # 6 chu so + 2 dau hai cham, bo icon ben trai
    if len(glyphs) < 8:
        return None

    def pairs(first, last) -> List[Tuple[int, int]]:
        found = []
        for scale in (1, .75, 1.25, .5):
            x = 255 - big[:, max(0, first[0] - 6):last[1] + 6]
            x = cv2.copyMakeBorder(cv2.resize(x, None, fx=scale, fy=scale), 30, 30, 60, 60, cv2.BORDER_REPLICATE)
            for t, _ in read_text(cv2.cvtColor(x, cv2.COLOR_GRAY2BGR), None, 1).line_texts():
                m = re.search(r"(?<!\d)(\d{2})\s*[•·:.]+\s*(\d{2})(?!\d)", t)
                if m and int(m.group(2)) < 60:
                    found.append((int(m.group(1)), int(m.group(2))))
        return found

    seconds = pairs(glyphs[3], glyphs[7])
    for hour, minute in pairs(glyphs[0], glyphs[4]):
        for minute2, second in seconds:
            if minute == minute2:
                return hour * 3600 + minute * 60 + second
    return None


_TILE_SIZES = {"min": (1, 5, 10, 15, 30, 60), "hour": (1, 2, 3, 8, 12, 15, 24), "day": (1, 2, 3, 7, 30)}


def _tile_label(text: str):
    low = text.lower()
    num = re.search(r"(\d{1,2})", low.replace("l ", "1 ").replace("i ", "1 "))
    return num, "min" if re.search(r"m.n|min|nn", low) else "hour" if "our" in low else "day" if "day" in low else None


def read_speedup(img: np.ndarray, text: ScreenText) -> SpeedupView:
    h, w = img.shape[:2]
    use = next(iter(text.find_all("su dung", (.3, .55, .7, .80))), None)    # dong "Su dung 47:17 dao cu" nam duoi nut
    if use is None:
        return SpeedupView(None, None, [], None)
    uy = use.center[1] / h

    y = _panel_y(img, uy)

    free = _plain_button(img, "mien phi", (.70, y(-.275), .96, y(-.23)))

    # Doc thang dong ho; khong chac moi dung OCR: moc mien phi ("Mien phi: 6 Phut") + thoi gian o dong duoi cung.
    strip = _clock_strip(img, uy)
    remaining: Optional[int] = _match_clock(strip)
    ink = strip.max(axis=0) > 130
    least = 86400 if ink[62:].any() else 3600 if ink[46:].any() else 0      # OCR hay bo mat phan gio: 08:05:48 -> 05:48
    threshold = 0
    m = re.search(r":\s*(\d{1,2})\s*Ph", " ".join(
        t for t, _ in read_text(img, (.10, y(-.10), .90, y(-.06)), 4).line_texts()))
    if m:
        threshold = int(m.group(1)) * 60
    for scale in (4, 3, 5) if remaining is None else ():
        need = next((d for d in (parse_duration(t) for t, _ in read_text(
            img, (.18, y(.035), .70, y(.07)), scale).line_texts()) if d is not None), None)
        if need is not None and threshold and need + threshold >= least:
            remaining = need + threshold
            break
        direct = next((d for d in (parse_duration(t) for t, _ in read_text(
            img, (.36, y(-.275), .66, y(-.24)), scale).line_texts()) if d is not None), None)
        if direct is not None and direct >= least:
            remaining = direct
            break
    if remaining is None and least < 86400:              # dong ho dang H:MM:SS hay bi OCR bo sot: doc tung nua
        remaining = _read_clock(img, uy)

    tiles: List[SpeedupTile] = []
    labels: List[tuple] = []
    for scale in (4, 6, 3):            # so khong hop le (vd "6 min") la doc sai: thu co chu khac
        lines = [(_tile_label(t), box) for t, box in
                 read_text(img, (.04, y(-.225), .96, y(-.165)), scale).line_texts()]
        labels = labels or lines
        if all(num and int(num.group(1)) in _TILE_SIZES[unit] for (num, unit), _ in lines if unit):
            labels = lines or labels
            break
    for (num, unit), box in labels:
        if unit is None:
            continue
        cx = round((box[0] + box[2]) / 2)
        # Vien vang cua o dang chon lam mat hoac sai chu so (5 -> 6): doc lai rieng o do.
        valid = _TILE_SIZES[unit]
        if not num or int(num.group(1)) not in valid:
            cx = round(box[2] - .046 * w)
            for scale in (3, 5, 6, 8):
                again = read_text(img, ((cx - 26) / w, box[1] / h - .008, (cx + 26) / w, box[3] / h + .008), scale)
                num = re.search(r"(\d{1,2})", " ".join(t for t, _ in again.line_texts()))
                if num and int(num.group(1)) in valid:
                    break
            if not num or int(num.group(1)) not in valid:
                continue
        cy = round(box[1] + .045 * h)
        tiles.append(SpeedupTile(int(num.group(1)) * _UNIT_S[unit], _is_building_tile(img, cx, uy), cx, cy))
    tiles.sort(key=lambda s: s.x)
    return SpeedupView(remaining, free, tiles, use.center)


FREE_FINISH_S = 5 * 60      # con duoi moc nay thi game cho hoan thanh mien phi
NO_WAY_RETRY_S = 30 * 60    # khong tim duoc duong khai pha di tiep: ghe lai sau chung nay, doi xay dang nghi


def wake_time(remaining_s: int) -> float:
    """Quay lai ngay khi cong trinh dang xay bam Mien phi duoc."""
    return time.time() + max(60, remaining_s - FREE_FINISH_S)


def choose_speedup(view: SpeedupView, skipped: Set[Tuple[int, bool]] = frozenset()) -> Optional[SpeedupTile]:
    """Vat pham lon nhat khong vuot thoi gian con lai; loai xay dung truoc, loai chung sau."""
    if view.remaining_s is None:
        return None
    usable = [t for t in view.tiles if t.seconds <= view.remaining_s and t.key not in skipped]
    if not usable:
        return None
    return max(usable, key=lambda t: (t.building_only, t.seconds))


# ---------------------------------------------------------------------------
# Task
# ---------------------------------------------------------------------------
class _Stop(Exception):
    def __init__(self, result: CityExpansionResult, summary: str):
        super().__init__(summary)
        self.result, self.summary = result, summary


class Counts(dict):
    """Bo dem: task con chi khai bao muc cua no, cac buoc dung chung dem muc khac thi bat dau tu 0."""

    def __missing__(self, key: str) -> int:
        return 0


class CityExpansionTask:
    # Diem bam quanh tam man hinh: sau khi game dua camera toi muc tieu, no nam o giua.
    _TARGET_OFFSETS = ((0, 0), (0, .035), (.035, -.02), (-.035, .02))
    # Diem thu them khi cong trinh ben canh che mat muc tieu (phone 4, 2026-12-26: can Xuong luyen dau, mo ra nha ben canh).
    _WIDE_OFFSETS = _TARGET_OFFSETS + ((-.09, 0), (0, -.045), (.09, 0), (-.08, .04), (.08, .04), (-.08, -.04), (.08, -.04), (0, .07))
    KEEP_UPGRADING = True                # nang xong mot cap cong trinh phu thi nang tiep ngay, khong di lai tu Chu thanh
    _MAX_FORWARDS = 40                   # so lan Chuyen tiep lien tiep ma khong nang duoc gi

    def __init__(self, adapter=None, config: Optional[CityExpansionConfig] = None,
                 entry_recovery: Optional[Any] = None, sleep_fn: Callable[[float], None] = time.sleep,
                 on_progress: Optional[Callable[[str, str], None]] = None):
        self._raw_adapter = adapter
        self.adapter = ReferenceFrame(adapter) if adapter is not None else None
        self.config = config or CityExpansionConfig()
        self.sleep_fn = sleep_fn
        self.on_progress = on_progress
        self._entry_recovery = entry_recovery
        self._menu_finder: Optional[Any] = None
        self._cancelled = False
        self._running = False
        self._last_result: Optional[CityExpansionTaskResult] = None
        self._started = 0.0
        self.stats: Dict[str, int] = Counts({k: 0 for k in (
            "battles_started", "battles_skipped", "battles_won", "upgrades", "free_finishes", "speedups_used",
            "built")})
        self._reset_flow()

    def _reset_flow(self) -> None:
        self._expect: Optional[str] = None   # PLOT | TARGET | MENU | BUILD
        self._needs_troops = False           # thua tran danh o dat ma cong trinh dang doi: tuyen linh, dung hoan
        self._just_built = False
        self._help_looks = 0                 # so lan da tim ban tay nho lien minh giup truoc khi mo bang doi xay
        self._help_taps: List[Tuple[int, int]] = []
        self._press: Optional[Tuple[str, Optional[List[str]], bool]] = None    # lan bam Nang cap / Kien tao chua biet co an khong
        self._team_free: Optional[bool] = None    # vua bam Mien phi o bang doi xay (True: la Chu thanh), chua biet da xong chua
        self._team_free_tries = 0
        self._team_unread = 0                # so lan bam Nang cap ma bang doi xay hien ra khong co nut nao dung duoc
        self._hall_building = False          # Chu thanh dang nang (task Xay dung can biet co gi moi khong)
        self._hall_upgraded = 0
        self._garage_upgraded = False
        self._hall_level: Optional[int] = None    # cap HIEN TAI cua Chu thanh, chi dat khi da doc chac
        self._hall_level_seen = (0, False)   # (_hall_upgraded, _goal_done) luc doc: khac di la so do da cu
        self._goal_pressed = bool(getattr(self.config, "target_pressed", False))
        self._goal_building = False          # bang doi xay xac nhan Chu thanh dang len cap dich
        self._goal_done = False
        self._goal_rounds = 0                # so lan Chu thanh len cap dich ngay trong lan chay nay
        self._level_misses = 0
        self._target_try = 0
        self._skipped: Set[Tuple[int, bool]] = set()
        self._last_tile: Optional[SpeedupTile] = None
        self._needed: Optional[List[str]] = None  # ten cong trinh phu thuoc dang di toi
        self._wrong_builds = 0
        self._build_seen: List[str] = []           # cac loai da thay khi luot dai chon cua bang xay moi
        self._build_turns = self._build_stuck = 0
        self._hop: Optional[Tuple[str, str]] = None        # (dang o bang nao, can loai nao) cua lan Chuyen tiep vua bam
        self._plot_taps = 0                  # > 0: dang danh o dat ma cong trinh doi (Chuyen tiep dan toi)
        self._chain: List[Tuple[str, Optional[Tuple[str, str]]]] = []      # cac bang da mo tu lan tien trien gan nhat
        self._chain_progress: Tuple = ()
        self._bad_taps: Dict[Tuple[str, str], int] = {}    # so diem bam da biet la mo nham, theo tung buoc
        self._hop_used: Dict[Tuple[str, str], int] = {}    # so diem da dung khi bang cua buoc do mo ra
        known = getattr(self.config, "tap_points", None) or {}
        self._good_taps = {tuple(k.split(">", 1)): int(n) for k, n in known.items()
                           if ">" in k and 0 < int(n) < len(self._WIDE_OFFSETS)}
        self._bad_taps.update(self._good_taps)
        self._learned: Set[Tuple[str, str]] = set(self._good_taps)      # diem cua lan truoc, lan nay chua thu
        self._hop_frame: Optional[np.ndarray] = None       # man hinh ngay truoc khi bam cong trinh dang can
        self._spot_tried: Set[Tuple[str, str]] = set()
        self._panel_key: Optional[str] = None      # loai cong trinh cua bang nang cap dang mo, None khi khong doc chac
        self._target_spot: Optional[Tuple[float, float]] = None     # diem vua bam (ti le man hinh) de mo cong trinh
        self._stay: Optional[Tuple[str, int, Optional[Tuple[float, float]]]] = None    # cong trinh phu vua nang: loai, cap sau khi xong, diem bam
        self._staying: Optional[Tuple[str, int, Optional[Tuple[float, float]]]] = None    # dang mo lai dung cong trinh do
        self._leave_panel = False
        self._menu_tapped = False
        self._up_tapped = False                    # vua bam nut UP, chua thay bang nao mo ra
        self._wrong_pages = 0
        self._ring_looks = 0
        self._forwards = 0
        self._free_looks = 0                       # so lan nhin lai bang sau khi bam Mien phi
        self._bad_reads = 0
        self._formation_tries = 0
        self._no_plan = 0
        self._by_beacon = False
        self._titan = False
        self._titan_reward = False
        self._beacon_tries = 0
        self._island_taps = 0
        self._plan_opens = 0
        self._plan_progress: Tuple = ()
        self._view_resets = 0                # so lan dua camera ve moc / bam dong khoa ma chua tien trien
        self._label_taps = 0
        self._after_progress: Tuple = ()
        self._path_rechecked = False         # da do lai duong di mot lan sau khi doc cap Chu thanh
        self._finish: Optional[_Stop] = None
        self._battle_since: Optional[float] = None
        self._used_at: Optional[int] = None       # thoi gian con lai ngay truoc lan dung gan nhat
        self._no_effect = 0
        self._upgrade_streak = 0
        self._chest_tries = 0
        self._main_need: Optional[Tuple[Dict[str, int], List[str]]] = None    # cong trinh chinh can gi, thieu loai nao
        self._side_tried = False
        self._side_busy = False              # doi xay dang ban vi viec phu cua lan chay truoc
        self._side_until = float(getattr(self.config, "side_job_until", 0) or 0)
        self._side_wait = float(getattr(self.config, "side_wait_until", 0) or 0)
        self._side_memory: Dict = {k: dict(v) for k, v in (getattr(self.config, "side_memory", None) or {}).items()}
        self.side_job: Optional[str] = None
        self._instant_tries = 0
        self._before_free: Optional[Tuple] = None    # trang thai truoc khi bam Mien phi, de tra lai neu game doi vang
        self._guided = 0
        self._wake_at: Optional[float] = None
        self._still_sig: Optional[np.ndarray] = None
        self._still_since = 0.0
        self._still_esc = 0

    # -- hop dong chung cua task ------------------------------------------
    @staticmethod
    def config_schema() -> Dict[str, Any]:
        return {}

    def is_running(self) -> bool:
        return self._running

    def cancel(self) -> None:
        self._cancelled = True

    stop = cancel

    def last_result(self) -> Optional[CityExpansionTaskResult]:
        return self._last_result

    def status(self) -> Dict[str, Any]:
        return {"state": "RUNNING" if self._running else "IDLE", "task_key": "city_expansion_task",
                "expect": self._expect, "elapsed_seconds": round(time.time() - self._started, 1) if self._started else 0.0,
                **self.stats}

    def run(self) -> CityExpansionResult:
        self._reset_flow()
        self._cancelled = False
        self._running = True
        self._started = time.time()
        only = getattr(self.config, "side_only", None)
        if only:
            self._main_need = dict(only.get("need") or {}), list(only.get("short") or [])
            self._finish = _Stop(CityExpansionResult.COMPLETED, "Tim viec cho doi xay dang ranh")
        try:
            self._loop()
            raise _Stop(CityExpansionResult.TECHNICAL_FAILURE, "Vong lap ket thuc bat thuong")
        except _Stop as stop:
            result, summary = stop.result, stop.summary
        except Exception as exc:  # fail closed
            logger.exception("city_expansion failed")
            result, summary = CityExpansionResult.TECHNICAL_FAILURE, f"{type(exc).__name__}: {exc}"
        finally:
            self._running = False
        ok = result in _OK_RESULTS
        self._last_result = CityExpansionTaskResult(
            ok, result.value, summary,
            {**self.stats, "hall_upgraded": self._hall_upgraded, "hall_level": self._known_hall_level(result),
             "hall_building": self._hall_building, "garage_upgraded": self._garage_upgraded,
             "target_pressed": self._goal_pressed, "side_job": self.side_job,
             "tap_points": {">".join(hop): n for hop, n in self._good_taps.items()},
             "side_job_until": self._side_until, "side_wait_until": self._side_wait, "side_memory": self._side_memory,
             "side_only": bool(getattr(self.config, "side_only", None)),
             "needs_troops": self._needs_troops,
             "target_reached": result == CityExpansionResult.TARGET_LEVEL_REACHED}, None if ok else f"ERR-CE-{result.value}",
            self._wake_at if ok else None)
        self._log("DONE", f"{result.value}: {summary} {self.stats}")
        return result

    # -- thao tac -----------------------------------------------------------
    def _log(self, step: str, message: str) -> None:
        logger.info("[city_expansion] %s %s", step, message)
        print(f"[CityExpansion] {step}: {message}")
        if self.on_progress:
            self.on_progress(step, message)

    def _save_frame(self, img, tag: str) -> None:
        if getattr(self.config, "save_frames", False) and img is not None:
            from aoz_desktop.core.debug_frames import save_debug_frame
            save_debug_frame(img, "", "city_expansion_task", tag)

    def _tap(self, point: Tuple[float, float], why: str) -> None:
        x, y = round(point[0]), round(point[1])
        self._log("TAP", f"({x},{y}) {why}")
        if not self.config.dry_run:
            self.adapter.click(x, y)
        self._wait(self.config.settle_s)

    def _esc(self, why: str) -> None:
        self._log("ESC", why)
        if not self.config.dry_run:
            self._recovery().press_esc()
        self._wait(self.config.settle_s)

    def _next_frame(self) -> Optional[np.ndarray]:
        return self.adapter.capture()

    def _wait(self, seconds: float) -> None:
        if self._cancelled:
            raise _Stop(CityExpansionResult.CANCELLED, "Nguoi dung dung task")
        self.sleep_fn(seconds)

    def _recovery(self):
        if self._entry_recovery is None:
            from entry_recovery import EntryRecovery
            self._entry_recovery = EntryRecovery(
                adapter=self._raw_adapter, pattern_dir=os.path.join(_HERE, "patterns"), sleep_fn=self.sleep_fn)
        return self._entry_recovery

    @staticmethod
    def _building_config():
        from building_upgrade_task import BuildingUpgradeConfig
        return BuildingUpgradeConfig(landmark_dir=os.path.join(_HERE, "screenshots", "building_upgrade"),
                                     zones_config_path=os.path.join(_HERE, "config", "building_zones.json"))

    def _upgrade_menu(self, img: np.ndarray) -> Optional[Tuple[int, int]]:
        """Nut Nang cap tren menu cong trinh (dung lai bo nhan dien cua building_upgrade_task)."""
        if self._menu_finder is None:
            from building_upgrade_task import BuildingUpgradeTask
            self._menu_finder = BuildingUpgradeTask(
                self._raw_adapter, self._building_config(), entry_recovery=self._recovery())
        found = self._menu_finder._match_up_menu(img)
        if found is None:
            return None
        x, y = found[:2]
        h, w = img.shape[:2]
        banner = read_text(img, (.10, .40, .50, .72), 3).find("ke hoach giai cuu", threshold=.7) if x < .48 else None
        if banner:                          # bang len xuong tuy so icon ben trai: bam phan nut khong bi bang che
            top, bottom = banner.center[1] - 16, banner.center[1] + 26
            above, below = top - (y * h - 20), (y * h + 24) - bottom
            if top < y * h + 24 and bottom > y * h - 20 and max(above, below) > 0:
                y = (top - above / 2 if above >= below else bottom + below / 2) / h
        elif x < .48 and .555 < y < .63:
            y = max(.552, y - .022)
        return round(x * img.shape[1]), round(y * img.shape[0])

    def _settled_menu(self, img: np.ndarray) -> Optional[Tuple[int, int]]:
        """Nut UP khi vong nut da bung xong: hai anh lien tiep cho cung mot cho.

        Vong nut bung dan ra va cho cua UP doi theo so nut: bam theo anh luc dang bung co the trung nut ben canh
        ("Thong tin thanh pho", nguoi dung thay tren may farm 2027-01-01).
        """
        menu = self._upgrade_menu(img)
        for _ in range(4):
            if menu is None:
                return None
            self._wait(.3)
            shot = self._next_frame()
            if shot is None or getattr(shot, "size", 0) == 0:
                return menu
            again = self._upgrade_menu(shot)
            if again and abs(again[0] - menu[0]) <= 4 and abs(again[1] - menu[1]) <= 4:
                return again
            menu = again
        return menu

    def _tap_up(self, menu: Tuple[int, int]) -> None:
        self._up_tapped = True
        self._tap(menu, "Nang cap (menu cong trinh)")

    def _left_wrong_page(self, img, text) -> bool:
        """Bam UP ma mo ra trang Thong tin / Chi tiet: dong lai va mo lai menu cong trinh."""
        if not self._up_tapped or not any(text.find(t, (.2, 0, .8, .10), .8) for t in ("thong tin", "chi tiet")):
            return False
        self._up_tapped = self._menu_tapped = False
        self._wrong_pages += 1
        self._log("WRONG", f"Bam UP nhung mo trang thong tin (lan {self._wrong_pages})")
        self._save_frame(img, "up_opened_info")
        if self._expect == "PANEL":
            self._expect, self._target_try = ("MENU", 0) if self._wrong_pages <= 3 else (None, 0)
        self._esc("trang thong tin, mo lai menu")
        return True

    def _handlers(self) -> Dict[Screen, Callable]:
        return {
            Screen.CITY: self._on_city, Screen.RESCUE_PLAN: self._on_rescue, Screen.FORMATION: self._on_formation,
            Screen.BATTLE_LOST: self._on_lost, Screen.BATTLE_WON: self._on_won, Screen.BUILD_TEAM: self._on_team,
            Screen.SPEEDUP: self._on_speedup, Screen.UPGRADE: self._on_upgrade, Screen.UNKNOWN: self._on_unknown,
            Screen.REWARD: lambda i, t: self._esc("dong bang qua"),
            Screen.WASTE_CONFIRM: self._on_waste,
            Screen.DIALOG: lambda i, t: self._tap(t.find("bo qua", (.75, 0, 1, .20)).center, "Bo qua hoi thoai"),
            Screen.EXIT_GAME: self._on_exit_game, Screen.PRIVACY: self._on_privacy,
            Screen.LEVEL_UP: lambda i, t: self._esc("dong bang thang cap"),
            Screen.EVENT: self._on_event,
            Screen.CLEAR_PANEL: self._on_clear_panel, Screen.CLEAR_CONFIRM: self._on_clear_confirm,
            Screen.SKIP_CONFIRM: self._on_skip_confirm, Screen.CLEAR_WON: self._on_clear_won,
            Screen.CLEAR_LOST: self._on_clear_lost,
            Screen.BUILD_NEW: self._on_build_new,
            Screen.CHEST: self._on_chest,
            Screen.GOLD_BUY: lambda i, t: self._short_of_resources("Thieu tai nguyen, game doi mua bang vang (khong mua)"),
            Screen.INSTANT: self._on_instant,
            Screen.OFFER: self._on_offer, Screen.CONQUER: self._on_conquer,
            Screen.BANNER: lambda i, t: self._close_banner(i),
            Screen.PROTECTION: self._on_protection, Screen.FEATURE: self._on_feature,
            Screen.ISLAND: self._on_island, Screen.DRAWER: self._on_drawer,
        }

    def _signature(self, screen: Screen) -> Tuple:
        """Lap lai cung chu ky nghia la bam ma khong co tien trien."""
        return (screen, self._expect, self._target_try, tuple(self.stats.values()), len(self._skipped),
                self._build_turns, self._plot_taps, self._path_rechecked)

    def _recognise(self, img):
        return recognise(img)

    # -- vong lap chinh -----------------------------------------------------
    def _loop(self) -> None:
        handlers = self._handlers()
        previous, repeats, misses = None, 0, 0
        deadline = self._started + self.config.max_runtime_s
        while True:
            self._wait(0)
            if time.time() > deadline:
                raise _Stop(CityExpansionResult.TIME_LIMIT, "Het thoi gian toi da cua task")
            img = self._next_frame()
            if img is None or getattr(img, "size", 0) == 0:
                misses += 1
                if misses >= 5:
                    raise _Stop(CityExpansionResult.CAPTURE_FAILED, "Khong chup duoc man hinh")
                self._wait(self.config.poll_s)
                continue
            misses = 0
            text, screen = self._recognise(img)
            if screen != Screen.UNKNOWN:
                self._battle_since = None
                self._still_sig = None
                self._up_tapped &= screen == Screen.CITY       # UP da mo ra mot bang nhan ra duoc
                if screen != Screen.UPGRADE:
                    self._upgrade_streak = 0
                signature = self._signature(screen)
                repeats = repeats + 1 if signature == previous else 0
                previous = signature
                # Huong dan bat buoc khoa moi nut khac: bam dung cho ban tay chi thi moi di tiep duoc.
                tip = find_guide_hand(img) if repeats >= 1 and screen == Screen.CITY and self._guided < 30 else None
                if tip:
                    self._guided += 1
                    previous, repeats = None, 0
                    self._expect = None            # huong dan co the da doi tinh trang: xem lai doi xay dung
                    self._tap(tip, "Theo ban tay huong dan")
                    continue
                if repeats >= self.config.max_same_screen:
                    raise _Stop(CityExpansionResult.STUCK, f"Ket o man hinh {screen.value} (buoc {self._expect})")
            handlers[screen](img, text)

    # -- xu ly tung man hinh -------------------------------------------------
    def _on_unknown(self, img, text) -> None:
        """Dang danh, dang tai hoac hoat canh: chi cho, khong bam gi."""
        if self._left_wrong_page(img, text):
            return
        refuse = find_rating_refuse(img)
        if refuse:                          # thanh pho dat Lv.10: ESC khong dong duoc bang moi danh gia game
            self._tap(refuse, "Tu choi danh gia game")
            return
        skip = []
        if self._plot_taps:
            from city_development_task import _peaks
            skip = _peaks(img[:int(.45 * img.shape[0])], "icon_battle_skip", .75)
        if skip:
            self._tap(skip[0][:2], "Bo qua tran danh o dat")
            return
        now = time.time()
        if self._battle_since is None:
            self._battle_since = now
        elif now - self._battle_since > self.config.battle_timeout_s:
            raise _Stop(CityExpansionResult.STUCK, "Khong nhan ra man hinh qua lau")
        # Tran danh luon chuyen dong; man hinh la ma dung yen lau la mot popup chua biet.
        sig = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (50, 100), interpolation=cv2.INTER_AREA).astype(np.int16)
        if self._still_sig is None or float(np.abs(sig - self._still_sig).mean()) > 1.5:
            self._still_sig, self._still_since = sig, now
        elif now - self._still_since > 20 and self._still_esc < 3:
            self._still_esc += 1
            self._still_since = now
            self._esc("popup la, dung yen qua lau")
            return
        self._wait(self.config.poll_s)

    def _on_drawer(self, img, text) -> None:
        """Ngan ben trai: bam hon dao goc duoi trai thi thu vao (ESC lai mo hop thoai thoat game). Ngan da thu ma bam
        thi ra ban do, nen chup lai mot lan cho chac."""
        self._wait(.6)
        again = self._next_frame()
        if again is None or getattr(again, "size", 0) == 0 or self._recognise(again)[1] != Screen.DRAWER:
            return
        self._tap((.10 * text.width, .955 * text.height), "Hon dao (thu ngan Chieu mo binh si)")
        self._wait(1.8)

    def _on_island(self, img, text) -> None:
        """Hai dao cua toi: lam theo huong dan (xem trang suc) neu dang bi khoa, roi bam mui ten ve thanh pho."""
        self._island_taps += 1
        if self._island_taps > 10:
            raise _Stop(CityExpansionResult.STUCK, "Khong thoat duoc man Hai dao cua toi")
        hint = text.find("nhan de xem trang suc", (.4, .80, 1, 1), .6)
        if hint and self._island_taps % 3:         # vong sang o goc phai, ngang o goi y; ban tay bi mep cat
            self._tap((.94 * text.width, .966 * text.height), "Hai dao: theo huong dan xem trang suc")
        else:
            title = text.find("hai dao cua toi", (.2, 0, .8, .12), .75)
            self._tap((.075 * text.width, title.center[1]), "Hai dao: quay lai thanh pho")
        self._wait(self.config.settle_s)

    def _on_exit_game(self, img, text) -> None:
        no = text.find("khong", (.5, .4, 1, .75), .7)
        if no is None:
            raise _Stop(CityExpansionResult.STUCK, "Hop thoai thoat game nhung khong thay nut Khong")
        self._tap(no.center, "Khong thoat game")

    def _on_privacy(self, img, text) -> None:
        go = text.find("tiep tuc", (.2, .65, .8, .85))
        if go is None:
            raise _Stop(CityExpansionResult.STUCK, "Bang bao mat du lieu nhung khong thay nut Tiep tuc")
        self._tap(go.center, "Tiep tuc (bang bao mat du lieu)")

    def _on_conquer(self, img, text) -> None:
        rows = read_text(img, (.76, .56, 1, .88), 3).find_all("chuyen tiep", threshold=.66)
        if rows:
            self._expect, self._target_try, self._hop = "TARGET", 0, None
            self._tap(rows[0].center, "Chuyen tiep (dieu kien cong chiem)")
            self._wait(self.config.settle_s)
            return
        go = read_text(img, (.2, .92, .8, .99), 3)
        attack = go.find("cong chiem", threshold=.7) or go.find("khieu chien", threshold=.7)
        self._expect = None
        if attack:
            self._tap(attack.center, "Cong chiem")
        else:
            self._esc("khong thay nut cong chiem")

    def _on_offer(self, img, text) -> None:
        """Quang cao tien that: chi bam dau X o goc tren phai, khong cham vao phan con lai cua bang."""
        close = find_offer_close(img)
        if close:
            self._tap(close, "Dong quang cao tra tien (dau X)")
        else:
            self._esc("quang cao tra tien khong thay dau X")

    def _close_banner(self, img) -> None:
        close = find_banner_close(img)
        if close:
            self._tap(close, "Dong quang cao su kien (dau X)")
        else:
            self._esc("dong quang cao su kien")

    def _on_event(self, img, text) -> None:
        """ESC khong dong man su kien nay; mui ten quay lai nam cung hang voi tieu de."""
        title = text.find("ke hoach 7 ngay", (.2, 0, .8, .10), .7)
        y = title.center[1] - 4 if title else .065 * text.height
        self._tap((.068 * text.width, y), "Mui ten quay lai (su kien)")

    def _on_skip_confirm(self, img, text) -> None:
        ok = text.find("xac nhan", (.5, .50, .9, .62), .7)
        self._tap(ok.center if ok else (.68 * text.width, .545 * text.height), "Xac nhan bo qua chien dau")

    def _on_protection(self, img, text) -> None:
        ok = text.find("xac nhan", (.3, .50, .7, .62), .7)
        if ok and self._finish is None and getattr(self.config, "accept_protection_loss", False):
            self._just_built = True
            self._tap(ok.center, "Dong y mat bao ve de nang cap")
            return
        self._finish = _Stop(CityExpansionResult.PROTECTION_LIMIT,
                             "Nang Chu thanh tiep se mat bao ve: can nguoi dung cho phep")
        self._esc("khong tu y bo bao ve")

    def _on_feature(self, img, text) -> None:
        go = text.find("tiep tuc", (.3, .65, .7, .76), .7)
        self._tap(go.center if go else (.5 * text.width, .703 * text.height), "Tiep tuc (da mo tinh nang moi)")

    def _on_clear_panel(self, img, text) -> None:
        """Bang "Giai phong quang truong". Chi danh o ma nut Chuyen tiep cua cong trinh dan toi.

        2027-01-01: Chu thanh Lv.8 cua Longan doi mot o dat; task phat trien chi chiem dat sau khi Chu thanh
        len cap, nen hai task cho nhau mai. Cac o khac van de task phat trien lo.
        """
        from city_development_task import _CLEAR_NAME, is_skipped_building      # module do import module nay
        needed = self._plot_taps or (self._expect == "MENU" and self._hop is not None)
        if not needed or self._finish is not None or is_skipped_building(img, text, _CLEAR_NAME):
            self._esc("khong chiem dat o task nay")
            return
        if self._plot_taps >= 4:
            self._plot_taps = 0
            self._finish = _Stop(CityExpansionResult.STUCK, "Khong mo duoc tran danh o dat ma cong trinh dang doi")
            self._esc("dong bang giai phong")
            return
        self._plot_taps += 1
        go = text.find("cong", (.3, .90, .7, 1), .7)
        self._tap(go.center if go else (.5 * text.width, .955 * text.height), "Cong (o dat cong trinh dang doi)")

    def _on_clear_confirm(self, img, text) -> None:
        """Quan yeu hon dich: van danh, nhu task phat trien (nguoi dung chon 2026-12-29)."""
        if not self._plot_taps:
            self._esc("khong chiem dat o task nay")
            return
        go = text.find("cong", (.5, .50, .9, .62), .7)
        self._tap(go.center if go else (.685 * text.width, .547 * text.height), "Cong (quan yeu hon dich, van danh)")

    def _on_clear_lost(self, img, text) -> None:
        if self._plot_taps and self._finish is None:
            self._needs_troops = True
            self._finish = _Stop(CityExpansionResult.INSUFFICIENT_RESOURCES,
                                 "Cong trinh doi mot o dat nhung danh thua: can them linh")
        ok = text.find("duoc", (.25, .54, .75, .80), .7)
        self._tap(ok.center if ok else (.5 * text.width, .605 * text.height), "Duoc (giai phong that bai)")

    def _on_clear_won(self, img, text) -> None:
        if self._plot_taps:
            self._plot_taps, self._expect, self._hop = 0, None, None        # xem lai tu ke hoach giai cuu
        ok = text.find("duoc", (.25, .60, .75, .80), .7)
        self._tap(ok.center if ok else (.485 * text.width, .69 * text.height), "Duoc (giai phong thanh cong)")

    def _on_chest(self, img, text) -> None:
        """Thieu tai nguyen: dung ruong trong tui. Nut co chu so la gia vang -> khong bao gio bam."""
        label = text.find("xac nhan", (.25, .50, .75, .92), .7)
        ok = None
        if label:      # doc lai rieng nut: gia vang hien bang chu so tren chinh nut do
            x, y = label.center[0] / text.width, label.center[1] / text.height
            ok = _plain_button(img, "xac nhan", (x - .16, y - .025, x + .16, y + .025))
        self._chest_tries += 1
        if ok is None or self._chest_tries > 4:
            self._short_of_resources("Thieu tai nguyen, ruong trong tui khong du (khong dung vang)")
            return
        self._tap(ok, "Xac nhan dung ruong tai nguyen trong tui")

    def _short_of_resources(self, why: str) -> None:
        """Nut Nang cap chi mo bang ruong / bang mua bang vang: chua xay gi."""
        self._just_built = self._hall_building = False
        self._goal_pressed = False
        self._stay = None
        if self._staying and self._finish is None:     # co the con viec khac Chu thanh can hon ma van du tai nguyen
            self.stats["upgrades"] -= 1
            self._go_round()
            return
        if self._finish is None:
            self._finish = _Stop(CityExpansionResult.INSUFFICIENT_RESOURCES, why)
        self._esc(why)

    def _on_instant(self, img, text) -> None:
        """Nut Mien phi doi khi mo them bang hoi 'dung vang de hoan thanh'. Chi bam khi nut ghi ro Mien phi, khong co so."""
        free = _plain_button(img, "mien phi", (.30, .60, .70, .67)) if self._instant_tries < 3 else None
        if free is not None and self._finish is None:
            self._instant_tries += 1
            self._expect = "PLAN"
            self._tap(free, "Mien phi (bang hoi dung vang)")
            return
        if self._before_free is not None:
            (self.stats["free_finishes"], self._hall_upgraded, self._hall_building, self._goal_done) = self._before_free
            self._before_free = None
        self._team_free = None
        if self._finish is None:
            self._wake_at = time.time() + FREE_FINISH_S + 60           # it hon 5 phut nua la cong trinh tu xong
            self._finish = _Stop(CityExpansionResult.OUT_OF_SPEEDUPS, "Game doi vang de hoan thanh ngay: cho cong trinh tu xong")
        self._esc("bang hoi dung vang, khong bam")

    def _on_lost(self, img, text) -> None:
        skip = text.find("bo qua", (0, .55, .5, 1))
        if skip:
            self.stats["battles_skipped"] += 1
            self._expect = None
            self._tap(skip.center, "Bo qua tran thua")
            return
        self.stats["battles_started"] += 1
        self._tap(text.find("choi lai", (.5, .55, 1, 1)).center, "Choi lai")

    def _on_won(self, img, text) -> None:
        ok = text.find("duoc", (.2, .60, .8, .85), .7)
        self.stats["battles_won"] += 1
        self._expect = None
        self._tap(ok.center if ok else (.5 * text.width, .715 * text.height), "Duoc (thang)")

    def _on_formation(self, img, text) -> None:
        self._expect = None
        self._beacon_tries = 0
        self._formation_tries += 1
        if self._formation_tries == 2:   # Khieu chien khong an: chua co si quan nao len tran
            self._tap((.23 * text.width, .675 * text.height), "Chon si quan thu nhat")
        if self._formation_tries > 4:
            raise _Stop(CityExpansionResult.STUCK, "Khieu chien khong vao tran")
        self.stats["battles_started"] += 1
        self._tap(text.find("khieu chien", (.2, .85, .8, 1), .7).center, "Khieu chien")

    def _on_rescue(self, img, text) -> None:
        go = text.find("tim kiem manh moi", (.1, .55, .9, .90), .6) or \
            read_text(img, (.25, .68, .75, .82), 3).find("tim kiem manh moi", threshold=.5)
        # Nut vang rong nam giua; chi dung vi tri mac dinh khi OCR hut vi hieu ung sang.
        progress = tuple(self.stats.values())
        self._plan_opens = self._plan_opens + 1 if progress == self._plan_progress else 1
        self._plan_progress = progress
        if self._plan_opens > 6:
            raise _Stop(CityExpansionResult.STUCK, "Mo Ke hoach giai cuu nhieu lan ma khong tien trien")
        self._expect = "PLOT"
        self._target_try = 0
        if text.find("ke hoach titan", (.2, 0, .8, .10), .8):
            self._titan = True
            # Vong sang huong dan che chu nen nhin mau nut: hang xong chi con dau tich tren nen toi.
            rows = [(round(.815 * text.width), round(y * text.height)) for y in (.88, .945)]
            todo = next((spot for spot in rows if _button_enabled(img, spot)), None)
            if todo:
                self._tap(todo, "Ke hoach Titan: Tiep tuc")
            else:                              # du ca hai muc: nhan qua giua man hinh
                self._expect = None
                self._titan_reward = True
                self._tap((.5 * text.width, .79 * text.height), "Ke hoach Titan: nhan thuong")
            return
        self._tap(go.center if go else (.5 * text.width, .765 * text.height), "Tim kiem manh moi")

    def _on_city(self, img, text) -> None:
        self._formation_tries = 0
        self._press = self._before_free = None
        self._instant_tries = 0
        self._settle_team_free()
        if self._goal_building and not self._goal_done:      # tang toc het gio thi doi xay ve 0/1, khong con gi de doc
            self._goal_done = build_team_is_idle(img, find_build_team_icon(img, .66))
        if self._goal_done:
            self._open_last_plot()
        if self._finish is not None:
            if self._finish.result == CityExpansionResult.INSUFFICIENT_RESOURCES or getattr(self.config, "side_only", None):
                self._do_side_job(img)
            raise self._finish
        h, w = img.shape[:2]
        self._still_esc = 0
        self._chest_tries = 0
        self._leave_panel = False
        if self._expect in ("TARGET", "MENU") or (self._expect == "PLOT" and self._target_try):
            menu = self._settled_menu(img)
            if menu:
                self._ring_looks = 0
                if self._expect == "PLOT":
                    self._hop = None
                if self._hop:
                    self._hop_used[self._hop] = self._bad_taps.get(self._hop, 0) + self._target_try
                self._menu_tapped = True
                self._expect, self._target_try = "PANEL", 0
                self._tap_up(menu)
                return
        if self._expect in ("TARGET", "MENU") and self._target_try and self._ring_without_up(img):
            return
        if self._expect in ("TARGET", "MENU"):
            bad = self._bad_taps.get(self._hop, 0) if self._hop else 0
            offsets = self._WIDE_OFFSETS[bad:] if bad else self._TARGET_OFFSETS
            if self._staying and self._staying[2]:         # camera chua di dau: bam lai dung cho da mo duoc no
                x, y = self._staying[2]
                offsets = ((x - .5, y - .48),) + offsets[:2]
            if self._target_try < len(offsets):
                spot = None
                if bad and self._hop not in self._spot_tried:
                    self._spot_tried.add(self._hop)
                    spot = self._recognised_target(img)
                dx, dy = offsets[self._target_try]
                self._target_try += spot is None
                if self._expect == "TARGET":
                    self._hop_frame = img
                self._expect = "MENU"
                self._target_spot = (spot[0] / w, spot[1] / h) if spot else (.5 + dx, .48 + dy)
                self._tap(spot or ((.5 + dx) * w, (.48 + dy) * h),
                          "Cong trinh dang can, nhan ra gan giua man hinh" if spot else "Cong trinh o giua man hinh")
                return
            self._log("RETRY", "Khong mo duoc menu cong trinh, quay lai ke hoach giai cuu")
            self._expect = None
        if self._expect == "PLOT":
            if self._target_try >= 3:
                self._expect = None
            else:
                label = find_lock_label(img) if self._titan else None
                locked = bool(label) or plot_is_locked(img, text)
                self._target_try += 1
                # Bam truot thi lan sau doi diem: muc tieu nam giua man hinh, cao hon mot chut.
                fx, fy = ((.47, .53), (.5, .475), (.5, .44))[self._target_try - 1]
                spot = label or (self._by_beacon and find_beacon(img)) or \
                    (self._titan and find_plot_center(img)) or (fx * w, fy * h)
                self._tap(spot, "O dat bi khoa" if locked else "O dat ke tiep")
                if locked:
                    self._expect, self._target_try, self._hop = "TARGET", 0, None
                return
        if self._expect == "PANEL":
            self._expect = None
        if self._expect != "PLAN":
            # Dang xay (1/1) hoac doc khong ro thi mo bang de xong viec do truoc; 0/1 la ranh, khai pha tiep.
            team = find_build_team_icon(img, .66)
            idle = build_team_is_idle(img, team)
            if idle:
                self._side_until = 0.0         # viec phu xong som (lien minh tro giup): lan ban ke tiep la viec khac
            self._side_busy = not idle and not self._just_built and time.time() < self._side_until - FREE_FINISH_S
            if self._side_busy:
                self._log("SIDE", "Doi xay dang lam viec phu: khong tang toc, khai pha tiep")
            elif self._just_built or not idle:
                if self._ask_help(img):
                    return
                self._just_built, self._help_looks, self._help_taps = False, 0, []
                self._expect = "TEAM"
                self._tap(team, "Doi ngu xay dung")
                return
            self._expect = "PLAN"
        self._staying = None
        if self._stay and not self._side_busy:
            self._staying, self._stay = self._stay, None
            self._expect, self._target_try, self._hop, self._chain = "TARGET", 0, None, []
            self._log("STAY", f"{self._staying[0]} vua len Lv.{self._staying[1]}: nang tiep, khong di vong")
            return
        icon = find_rescue_icon(img)
        self._titan = False
        if icon is None:                       # chuong dau tien cua tai khoan moi
            icon = find_titan_icon(img)
            self._titan = icon is not None
        if icon is None:
            # O dang khoa theo cap Chu thanh thi de _continue_after_plan bam dong khoa.
            if self._no_plan >= 1 and self._beacon_tries < 3 and find_beacon(img) and not find_lock_label(img):
                # Xong mot chuong thi bang ben trai bien mat nhung o ke tiep van co cot sang do.
                self._beacon_tries += 1
                self._by_beacon = True
                self._expect, self._target_try = "PLOT", 0
                self._log("PLAN", "Khong co bang giai cuu, di theo cot sang do")
                return
            self._no_plan += 1
            if self._no_plan >= 3:
                self._continue_after_plan(img)
                return
            self._wait(self.config.poll_s)
            return
        self._no_plan = 0
        self._by_beacon = False
        self._tap(icon, "Ke hoach giai cuu")

    def _ring_without_up(self, img) -> bool:
        """Vong nut dang mo ma khong thay UP: bam tiep vao cong trinh se trung nut khac trong vong."""
        from city_development_task import building_menu_open
        if not building_menu_open(img):
            self._ring_looks = 0
            return False
        self._ring_looks += 1
        if self._ring_looks <= 2:
            self._wait(self.config.poll_s)
            return True
        self._ring_looks = 0
        self._save_frame(img, "ring_without_up")
        if self._hop:
            self._hop_used[self._hop] = self._bad_taps.get(self._hop, 0) + self._target_try
            self._reject_hop(self._hop, "Vong nut mo ra khong co UP")
        else:
            self._log("RETRY", "Vong nut mo ra khong co UP, quay lai ke hoach giai cuu")
        self._expect, self._hop, self._chain = None, None, []
        return True

    def _ask_help(self, img) -> bool:
        """Bam ban tay nho lien minh giup TRUOC khi tang toc: het tang toc giua chung thi van duoc giam mot phan.

        Vua bam Nang cap thi ban tay hien ra cham vai giay nen tim toi 3 lan; tai khoan chua co lien minh thi khong co.
        """
        if self._help_looks >= (3 if self._just_built else 1):
            return False
        self._help_looks += 1
        hand = next((p for p in find_help_hands(img)
                     if all(abs(p[0] - x) + abs(p[1] - y) > 40 for x, y in self._help_taps)), None)
        if hand:
            self._help_taps.append(hand)
            self._tap(hand, "Ban tay nho lien minh giup")
            return True
        if self._just_built and self._help_looks < 3 and not self._help_taps:
            self._wait(self.config.poll_s)
            return True
        return False

    def _wait_for_side_job(self) -> None:
        minutes = max(1, int(self._side_until - time.time()) // 60)
        self._wake_at = self._side_until
        self._finish = _Stop(CityExpansionResult.INSUFFICIENT_RESOURCES,
                             f"Doi xay dang lam viec phu, con {minutes} phut")
        self._esc("cho doi xay lam xong viec phu")

    def _do_side_job(self, img) -> None:
        """Cong trinh chinh thieu tai nguyen: khong de doi xay ngoi khong."""
        if self._side_tried or not self.config.side_jobs or self.config.dry_run:
            return
        self._side_tried = True
        now = time.time()
        need, short = self._main_need or ({}, [])
        budget = min(600.0, self._started + self.config.max_runtime_s - now - 60)
        only = getattr(self.config, "side_only", None)
        skip = "khong ro cong trinh chinh thieu tai nguyen gi" if not short and not only else "sap het gio cua task" if budget < 60 \
            else f"moi tim khap cach day khong lau, con {int(self._side_wait - now) // 60} phut" if now < self._side_wait \
            else "doi xay khong ranh" if not build_team_is_free(img, find_build_team_icon(img, .66)) else None
        if skip:
            self._log("SIDE", f"Khong tim viec phu: {skip}")
            return
        import side_upgrade
        groups = side_upgrade.wanted_groups(self.config.filler_buildings)
        if not groups:
            self._log("SIDE", "Khong tim viec phu: khong chon cong trinh nao de nang thay")
            return
        self._log("SIDE", f"Cong trinh chinh can {need}, thieu {short}: tim viec phu cho doi xay" if short
                  else "Khong con cong trinh chinh: tim viec cho doi xay")
        found = side_upgrade.run_side_job(self._building_config, self._raw_adapter, self._recovery(), self._wait, need, short,
                                          lambda text: self._log("SIDE", text), budget, lambda: self._wait(0), memory=self._side_memory,
                                          groups=groups, quick=self.config.side_quick)
        why = self._finish.summary
        if found.building:
            self.side_job = f"{found.building} Lv.{found.level}"
            self._garage_upgraded |= found.building == "building_garage"
            self._side_until = self._wake_at = found.done_at
            why += f"; trong luc cho da nang {found.building[9:]} tu Lv.{found.level}"
        elif found.searched:
            self._side_wait = time.time() + 2 * 3600
            why += "; khong co viec phu nao hop"
        self._finish = _Stop(self._finish.result, why)

    def _open_last_plot(self) -> None:
        """Chu thanh vua len cap dich: o dat dang doi cap do da mo, di chiem not chu khong dung o day.

        Neu that ra chua len cap thi o do van khoa va dan ve bang Chu thanh, bang do se noi dung cap.
        """
        self._hall_upgraded += self._hall_building
        self._hall_building = self._goal_done = self._goal_building = self._goal_pressed = False
        self._hall_level = None
        self._goal_rounds += 1
        if self._finish is not None and self._finish.result == CityExpansionResult.OUT_OF_SPEEDUPS and self._goal_rounds == 1:
            self._finish = self._wake_at = None
        self._expect, self._no_plan, self._beacon_tries, self._after_progress = "PLAN", 0, 0, ()
        self._log("HALL", f"Chu thanh da len Lv.{self.config.target_hall_level}: di chiem khu dat cuoi")

    def _goal_stop(self, why: str) -> _Stop:
        """Chu thanh da o cap dich VA khong con o dat nao mo de khai pha."""
        return _Stop(CityExpansionResult.TARGET_LEVEL_REACHED,
                     f"Khai pha xong: Chu thanh da Lv.{self.config.target_hall_level} ({why})")

    def _continue_after_plan(self, img) -> None:
        """Het ke hoach giai cuu: o dat ke tiep doi Chu thanh cap cao hon, nen nang Chu thanh.

        Bam dong 'Cap chu thanh dat Lv.X' thi camera ve Chu thanh. Khong thay dong do (vua chay lai, camera
        dang o cho khac) thi ra ban do the gioi roi vao lai: game luon dua camera ve o dat ke tiep.
        """
        progress = tuple(self.stats.values())
        if progress != self._after_progress:
            if self._after_progress:
                self._beacon_tries = 0         # Chu thanh vua len cap co the mo o moi (Longan 02/01/2027: 3 lan thu da het o o cu)
            self._after_progress, self._view_resets, self._label_taps = progress, 0, 0
        label = find_lock_label(img)
        if label and self._label_taps < 3:
            self._label_taps += 1
            self._expect, self._target_try, self._hop = "TARGET", 0, None
            self._tap(label, "O dat bi khoa: di nang Chu thanh")
            self._wait(self.config.settle_s)
            return
        if self._view_resets < 2:
            self._view_resets += 1
            self._reset_view(img)
            return
        if label:
            raise _Stop(CityExpansionResult.STUCK, "Bam o dat bi khoa nhung khong mo duoc bang nang Chu thanh")
        self._save_frame(img, "no_way_on")
        # Thanh pho da mo het dat (nguoi choi tu nang tu truoc) cung vao day: doc cap Chu thanh roi moi ket luan.
        level = self._peek_hall_level()
        self._see_hall_level(level)
        if level is not None and level >= self.config.target_hall_level:
            self._goal_pressed = True
            raise self._goal_stop(f"Chu thanh dang Lv.{level}, khong con o dat nao de khai pha")
        if level is not None and not self._path_rechecked:
            # Chua toi cap dich thi con dat bi khoa: dong "Cap chu thanh dat" chi bi che hoac camera dung lech.
            # Log farm 2027-01-01: luot ghe sau (1,5-4 gio) thay lai duong di, doi xay nghi suot luc do.
            self._path_rechecked = True
            self._view_resets = self._label_taps = self._no_plan = self._beacon_tries = 0
            self._log("PLAN", f"Chu thanh moi Lv.{level}: do lai duong di mot lan")
            return
        self._wake_at = time.time() + NO_WAY_RETRY_S
        raise _Stop(CityExpansionResult.NO_RESCUE_PLAN,
                    "Het Ke hoach giai cuu va khong con o dat nao doi nang Chu thanh"
                    + (f" (Chu thanh Lv.{level})" if level is not None else ""))

    def _see_hall_level(self, level: Optional[int]) -> None:
        if level is not None:
            self._hall_level, self._hall_level_seen = int(level), (self._hall_upgraded, self._goal_done)

    def _known_hall_level(self, result: CityExpansionResult) -> Optional[int]:
        """None khi chua doc duoc, hoac Chu thanh da (hay co the da) len them cap sau lan doc cuoi."""
        if self._hall_level_seen != (self._hall_upgraded, self._goal_done):
            return None
        if self._hall_building and result not in (CityExpansionResult.OUT_OF_SPEEDUPS, CityExpansionResult.TARGET_LEVEL_REACHED):
            return None                            # khong ro dang nang do hay da tu xong
        return self._hall_level

    def _hall_left_team(self) -> None:
        """Sap bam xay cong trinh khac: neu Chu thanh dang nang thi no da xong ma khong ai dem."""
        if self._hall_building:
            self._hall_level = None

    def _peek_hall_level(self) -> Optional[int]:
        """Mo bang nang cap cua Chu thanh bang bo dinh vi cua task Xay dung, chi doc cap roi dong, khong bam gi tren bang."""
        from building_upgrade_task import BuildingUpgradeResult, BuildingUpgradeTask
        found: List[int] = []

        class Peek(BuildingUpgradeTask):
            def _resolve_dependencies(self, cancel_token=None, target_key=None):
                for _ in range(3):                 # hieu ung sang co the che so trong giay lat
                    img = self._capture_screen()
                    level = read_upgrade_level(img) if img is not None else None
                    if level is not None:
                        found.append(level)
                        self.cancel()              # da co cau tra loi: dong bang roi thoi, khong di tim ban khac
                        break
                    self.sleep_fn(1.0)
                return BuildingUpgradeResult.BLOCKED_BY_CITY_HALL     # nhanh nay dong bang ma khong bam nang cap

        self._log("HALL", "Khong con duong di tiep: mo bang Chu thanh de doc cap")
        config = self._building_config()
        config.search_other_zones = False          # Chu thanh luon dung mot cho
        peek = Peek(self._raw_adapter, config, entry_recovery=self._recovery(), sleep_fn=self._wait)
        peek.run()
        self._wait(0)                              # nguoi dung bam dung giua chung
        self._log("HALL", f"Chu thanh Lv.{found[0]}" if found else "Khong doc duoc cap Chu thanh")
        return found[0] if found else None

    def _reset_view(self, img) -> None:
        """Ra ban do the gioi roi vao lai thanh pho de camera ve moc chuan."""
        h, w = img.shape[:2]
        spot = (.075 * w, .947 * h)                # nut doi thanh pho / the gioi, cung mot cho o ca hai man hinh
        for why, want_city in (("Ra ban do the gioi (dua camera ve moc)", False), ("Vao lai thanh pho", True)):
            for tries in range(2):
                # Lan hai nhin lai truoc: quang cao vua dong co the che dung thanh pho da vao, bam nua la ra ban do.
                if tries and self._view_is(want_city, 3):
                    break
                self._tap(spot, why)
                if self._view_is(want_city, 8):
                    break
                now = self.adapter.capture()
                if now is not None and find_banner_button(now):
                    self._close_banner(now)
            else:
                self._log("VIEW", "Khong doi duoc man hinh thanh pho / the gioi")
                return
            self._wait(self.config.settle_s)       # cho hieu ung chuyen canh xong

    def _view_is(self, city: bool, polls: int) -> bool:
        for _ in range(polls):
            self._wait(self.config.poll_s)
            now = self.adapter.capture()
            if now is not None and (find_build_team_icon(now, .66) is not None) == city:
                return True
        return False

    def _on_team(self, img, text) -> None:
        self._undo_press()
        if self._finish is not None:
            self._settle_team_free()
            self._esc("dong Doi ngu xay dung")
            return
        free = find_team_free(img, text)
        if free is None:
            self._settle_team_free()
        speed = None if free else find_team_button(img, text, "tang toc", .48)
        if speed and time.time() < self._side_until:
            self._side_busy = True                 # viec phu chua toi luc mien phi: khong tang toc cho no
            speed = None
        elif free is None and speed is None and self._team_unread >= 3:
            self._save_frame(img, "team_button_unread")
            self._wake_at = time.time() + 600
            self._finish = _Stop(CityExpansionResult.OUT_OF_SPEEDUPS, "Bam Nang cap nhung game bao doi xay dang ban, "
                                 "va bang doi xay khong co nut Mien phi / Tang toc doc duoc")
        go = free or speed
        if go is None:
            self._expect = "PLAN"
            self._esc("dong Doi ngu xay dung")
            return
        self._team_unread = 0
        self._expect = "BUILD"
        y = go[1] / text.height
        hall = bool(text.find("chu thanh lv", (.18, y - .06, .70, y + .005), .8))
        self._hall_building |= hall
        if hall and not self._goal_building:
            # Khong ro so tren bang la cap cu hay cap moi, nen ngoai lan da bam thi chi tin khi so >= cap dich.
            self._goal_building = self._goal_pressed or \
                (read_team_hall_level(img) or 0) >= self.config.target_hall_level
        self._skipped.clear()
        self._used_at = None
        if free:
            self._team_free_tries += 1
            if self._team_free_tries > 4:
                self._team_free = None
                self._finish = _Stop(CityExpansionResult.STUCK, "Bam Mien phi o bang doi xay nhung cong trinh khong xong")
                self._esc("nut Mien phi khong an, dong bang")
                return
            self._team_free = hall
            self._tap(free, "Mien phi (doi xay dung)")
            return
        self._tap(speed, "Tang toc")

    def _settle_team_free(self) -> None:
        """Nut Mien phi o bang doi xay da mat sau khi bam: cong trinh da xong."""
        if self._team_free is None:
            return
        hall, self._team_free, self._team_free_tries = self._team_free, None, 0
        self._side_until = 0.0
        self._side_busy = False
        self.stats["free_finishes"] += 1
        if hall:
            self._hall_upgraded += 1
            self._hall_building = False
            self._goal_done = self._goal_done or self._goal_building

    def _undo_press(self) -> None:
        """Bam Nang cap / Kien tao ma bang doi xay bat ra ngay: doi dang ban, chua xay gi (farm 28/12: vong nay lap 55 phut)."""
        if self._press is None:
            return
        key, needed, pressed = self._press
        self._press, self._just_built, self._stay = None, False, None
        self._team_unread += 1
        self.stats[key] -= 1
        self._goal_pressed = pressed
        if key == "built":
            self._needed = needed
        else:
            self._hall_building = False

    def _on_waste(self, img, text) -> None:
        if self._last_tile is not None:
            self._skipped.add(self._last_tile.key)
            self.stats["speedups_used"] -= 1
            self._used_at = None
        self._esc("vat pham nay se lang phi, khong dung")

    def _on_speedup(self, img, text) -> None:
        if self._finish is not None:
            self._esc("dong bang tang toc")
            return
        self._team_free, self._team_free_tries = None, 0      # nut o bang doi xay chi mo bang nay
        view = read_speedup(img, text)
        if view.free:
            if self._before_free is None:
                self._before_free = self.stats["free_finishes"], self._hall_upgraded, self._hall_building, self._goal_done
            self.stats["free_finishes"] += 1
            self._hall_upgraded += self._hall_building
            self._hall_building = False
            self._goal_done = self._goal_done or self._goal_building
            self._bad_reads = 0
            self._expect = "PLAN"
            self._tap(view.free, "Mien phi")
            return
        if view.remaining_s is None or view.use is None:
            self._bad_reads += 1
            if self._bad_reads >= 4:
                self._save_frame(img, "speedup_time_unread")
                self._finish = _Stop(CityExpansionResult.STUCK, "Khong doc duoc thoi gian xay con lai")
                self._esc("khong doc duoc thoi gian, dong bang")
                return
            self._wait(self.config.poll_s)
            return
        self._bad_reads = 0
        if self._used_at is not None and view.remaining_s > self._used_at - 60:
            self._no_effect += 1
            if self._no_effect >= 3:
                self._finish = _Stop(CityExpansionResult.STUCK, "Bam Su dung nhung thoi gian xay khong giam")
                self._esc("tang toc khong co tac dung, dong bang")
                return
        else:
            self._no_effect = 0
        tile = choose_speedup(view, self._skipped)
        if tile is None:
            minutes = view.remaining_s // 60
            self._wake_at = wake_time(view.remaining_s)
            self._finish = _Stop(CityExpansionResult.OUT_OF_SPEEDUPS,
                                 f"Khong con tang toc dung duoc ma khong lang phi; cong trinh con {minutes} phut")
            if self._goal_building:
                self._finish = _Stop(CityExpansionResult.OUT_OF_SPEEDUPS,
                                     f"Chu thanh dang len Lv.{self.config.target_hall_level}, con {minutes} phut; "
                                     "xong se chiem khu dat cuoi")
            self._esc("het tang toc phu hop")
            return
        self._last_tile = tile
        self._tap((tile.x, tile.y), f"Chon tang toc {tile.seconds // 60} phut (con {view.remaining_s}s)")
        # Sau khi chon, game tu dat so luong. Dung thua thi game hoi lai -> _on_waste.
        self._used_at = view.remaining_s
        self.stats["speedups_used"] += 1
        self._tap(view.use, "Su dung")

    def _on_build_new(self, img, text) -> None:
        """Chuyen tiep dan toi o dat trong: cong trinh phu thuoc chua co thi xay, dung loai dang can moi xay."""
        self._press = None
        self._settle_team_free()
        title = read_panel_title(img)
        wanted = self._needed is not None and any(same_building(title, n) for n in self._needed)
        if self._needed == [] and not self.stats["built"]:
            wanted = True                          # khong doc duoc ten: tin bang game tu mo, nhung chi mot lan
        if self._side_busy and self._finish is None:
            self._wait_for_side_job()
            return
        if self._needed and self._finish is None and not wanted and self._turn_build_list(img, title):
            return
        self._build_seen = []
        if self._finish is not None or not wanted:
            if self._needed is not None and self._finish is None:
                self._wrong_builds += 1
                if self._wrong_builds >= 3:
                    self._finish = _Stop(CityExpansionResult.STUCK,
                                         f"Can xay {self._needed} nhung bang xay moi hien '{title}'")
            self._esc("khong phai cong trinh dang can")
            return
        free = _plain_button(img, "mien phi", (.05, .93, .48, .99))
        build = (round(.7875 * img.shape[1]), round(.963 * img.shape[0]))      # nut Kien tao: ton tai nguyen + thoi gian
        if free and _button_enabled(img, free):
            self._tap(free, "Mien phi (xay moi cong trinh phu thuoc)")
        elif _button_enabled(img, build):
            self._just_built = True
            self._press = "built", self._needed, self._goal_pressed
            self._tap(build, "Kien tao (xay moi cong trinh phu thuoc)")
        else:
            self._note_need(img)
            self._finish = _Stop(CityExpansionResult.INSUFFICIENT_RESOURCES,
                                 f"Chua du dieu kien xay moi '{title}'")
            self._esc("chua du dieu kien xay moi")
            return
        self._hall_left_team()
        self.stats["built"] += 1
        self._expect, self._needed = None, None
        self._wait(self.config.settle_s)

    def _turn_build_list(self, img, title: str) -> bool:
        """Mot o trong xay duoc nhieu loai: bang mo ra o loai dau tien con thieu (thuong la Nong truong), cac loai khac
        nam tiep ben phai (farm 27/12: can Bai tap luyen). Luot toi loai dang can; False: da xem het dai chon."""
        same = bool(self._build_seen) and same_building(title, self._build_seen[-1])
        again = not same and any(same_building(title, t) for t in self._build_seen)
        if again or len(self._build_seen) >= 12 or (same and self._build_stuck >= 2):
            self._log("BUILD", f"Dai chon khong co loai dang can, da thay {self._build_seen}")
            return False
        self._build_stuck = self._build_stuck + 1 if same else 0
        if not same:
            self._build_seen.append(title)
        self._build_turns += 1
        h, w = img.shape[:2]
        if self._build_stuck == 1:                 # vuot khong an: bam mui ten xanh ben phai
            self._tap((.86 * w, .30 * h), f"Loai ke tiep (dang o '{title}')")
            return True
        self._log("SCROLL", f"Dai chon cong trinh dang o '{title}', xem loai ke tiep")
        if not self.config.dry_run:
            self.adapter.swipe(round(.72 * w), round(.33 * h), round(.32 * w), round(.33 * h), 600)
        self._wait(self.config.settle_s)
        return True

    def _recognised_target(self, img) -> Optional[Tuple[int, int]]:
        """Diem bam cua cong trinh dang can (dung mau cua task Xay dung), chi khi no dung gan giua man hinh."""
        kind = self._hop[1] if self._hop else ""
        if not kind or self._menu_finder is None:
            return None
        scanner = self._menu_finder.scanner
        keep, scanner.target_building = scanner.target_building, kind
        try:
            found = scanner.scan_current_view(img)
        finally:
            scanner.target_building = keep
        h, w = img.shape[:2]
        spots = [c.get_safe_click_point(w, h)[2:] for c in found]
        away = lambda p: math.hypot(p[0] - .5 * w, p[1] - .48 * h)
        best = min(spots, key=away, default=None)
        return best if best and away(best) <= 75 else None

    def _reject_hop(self, hop: Tuple[str, str], why: str) -> None:
        """Buoc Chuyen tiep nay da mo nham cong trinh: lan sau bam cho khac. Het cho thi bao, khong di vong."""
        self._good_taps.pop(hop, None)
        if hop in self._learned:                   # thanh pho da doi: diem nho tu lan truoc khong con dung, thu lai tu dau
            self._learned.discard(hop)
            self._bad_taps[hop] = 0
            self._log("WRONG", f"{why}; diem nho tu lan truoc khong con dung, thu lai tu dau")
            return
        used = self._hop_used.get(hop, self._bad_taps.get(hop, 0) + 1)
        self._bad_taps[hop] = used
        self._log("WRONG", f"{why}; lan sau thu diem bam {used + 1}/{len(self._WIDE_OFFSETS)}")
        if used >= len(self._WIDE_OFFSETS):
            self._finish = _Stop(CityExpansionResult.STUCK,
                                 f"Chuyen tiep tu {hop[0]} toi {hop[1] or 'cong trinh phu thuoc'}: diem nao cung mo nham")

    def _check_opened(self, img) -> bool:
        """So bang vua mo voi cong trinh dang can. False: bang nham, da dong hoac dang dong.

        Cong trinh phu thuoc khong bao gio vong lai cong trinh dang cho no, nen gap lai mot bang da di qua
        nghia la mot buoc truoc do da bam nham nha ben canh.
        """
        from building_upgrade_task import read_panel_building
        progress = tuple(self.stats.values())
        if progress != self._chain_progress:
            self._chain_progress, self._chain, self._forwards = progress, [], 0
            self._bad_taps = {hop: n for hop, n in self._bad_taps.items() if hop[1]}     # khong ro can gi: lan sau co the la nha khac
        if not self._menu_tapped:
            return True
        self._menu_tapped = False
        key, score, title = read_panel_building(img)
        self._panel_key = key if key and score >= .75 else None
        if self._staying and self._panel_key not in (self._staying[0], "building_main_hall"):
            self._log("STAY", f"Bang mo ra la '{title}', khong phai {self._staying[0]}")
            self._go_round()
            return False
        if self._panel_key == "building_main_hall":
            self._staying = None
        if key is None or score < .75:
            return True
        hop = self._hop
        self._log("PANEL", f"{title} ({key})" + (f", dang can {hop[1] or 'khong doc ro'}" if hop else ""))
        if hop and hop[1] == key:
            self._learned.discard(hop)
            if self._bad_taps.get(hop):
                self._good_taps[hop] = self._bad_taps[hop]
        if hop and hop[1] and hop[1] != key:
            self._save_frame(self._hop_frame, f"before_{hop[1]}")
            self._save_frame(img, f"wrong_for_{hop[1]}")
            self._reject_hop(hop, f"Can {hop[1]} nhung bang mo ra la '{title}'")
            self._expect, self._hop, self._chain = None, None, []
            self._label_taps = self._view_resets = 0         # duoc di lai tu dau; so lan thu do _bad_taps gioi han
            self._close_wrong_panel()
            return False
        if hop is None:
            self._chain = []
        names = [k for k, _ in self._chain]
        if hop and key in names:
            at = names.index(key)
            hops = [q for _, q in self._chain[at + 1:] if q] + [hop]
            if len(hops) > 1:                      # buoc cuoi chi dua ve bang cu; nguoi bam nham la mot buoc truoc no
                hops.pop()
            self._chain = self._chain[:at + 1]
            self._reject_hop(min(reversed(hops), key=lambda q: self._bad_taps.get(q, 0)), f"Di vong tro lai '{title}'")
            if self._finish is not None:
                self._close_wrong_panel()
                return False
        else:
            self._chain.append((key, hop))
        return True

    def _note_need(self, img) -> None:
        """Nho luong tai nguyen cong trinh nay can, de viec phu khong an vao phan do."""
        import side_upgrade
        self._main_need = side_upgrade.main_need(img)
        if self._main_need is None:
            self._log("SIDE", "Khong doc ro cong trinh chinh can bao nhieu tai nguyen: se khong lam viec phu")

    def _go_round(self) -> None:
        """Khong nang tiep duoc ngay tai cho: dong bang, di lai tu o dat bi khoa nhu cu."""
        self._staying, self._leave_panel = None, True
        self._expect, self._hop, self._chain = "PLAN", None, []
        self._esc("dong bang, di lai tu Chu thanh")

    def _close_wrong_panel(self) -> None:
        self._esc("bang nham cong trinh, khong nang")

    def _on_upgrade(self, img, text) -> None:
        self._press = None
        self._settle_team_free()
        if self._finish is not None:
            self._esc("dong bang nang cap")
            return
        if self._leave_panel:
            self._esc("dong bang, di lai tu Chu thanh")
            return
        self._upgrade_streak += 1
        if self._upgrade_streak > 15:
            raise _Stop(CityExpansionResult.STUCK, "Bang nang cap khong thay doi sau nhieu lan bam")
        view = read_upgrade(img)
        is_hall = bool(text.find("chu thanh", (.3, 0, .7, .12), .8))
        level = read_upgrade_level(img) if is_hall else None
        if is_hall and level is None and self._level_misses < 3:      # hieu ung sang co the che so trong giay lat
            self._level_misses += 1
            self._wait(self.config.poll_s)
            return
        if is_hall or not self._staying:
            self._level_misses = 0
        goal = self.config.target_hall_level
        if level is not None and level >= goal:
            self._goal_pressed = True
            self._see_hall_level(level)
            self._finish = self._goal_stop(f"bang nang cap ghi Lv.{level}")
            self._esc("Chu thanh da dat cap dich, khong nang tiep")
            return
        if level is not None:                      # chua dat: moi dau hieu 'da xong' truoc do la bam truot
            self._goal_done = self._goal_building = self._goal_pressed = False
            self._see_hall_level(level)
        if not self._check_opened(img):
            return
        if self._side_busy:
            self._wait_for_side_job()
            return
        if view.forward:
            self._forwards += 1
            if self._forwards > self._MAX_FORWARDS:
                self._finish = _Stop(CityExpansionResult.STUCK, "Chuyen tiep qua nhieu lan ma khong nang duoc cong trinh nao")
                self._esc("di vong qua lau")
                return
            self._expect, self._target_try = "TARGET", 0
            self._needed = read_dependency_names(img, view.forward)
            here = self._chain[-1][0] if self._chain else ""
            self._hop = (here, needed_building(self._needed) or "")
            self._tap(view.forward, "Chuyen tiep toi cong trinh phu thuoc")
            self._staying = None                   # het kha nang: game dan toi Chu thanh hoac cong trinh no can
            self._wait(self.config.settle_s)       # cho camera chay toi noi
            return
        # Chi cong trinh ma Chuyen tiep da dan toi: no luon phai len bang cap Chu thanh nen nang mot mach.
        needed = self.KEEP_UPGRADING and not is_hall and self._panel_key and (self._hop or self._staying)
        own = read_upgrade_level(img) if needed and (view.free or view.upgrade or self._staying) else None
        if self._staying and not is_hall:
            if own is None and self._level_misses < 3:
                self._level_misses += 1
                self._wait(self.config.poll_s)
                return
            self._level_misses = 0
            levels = {self._staying[1]} | ({self._stay[1]} if self._stay else set())      # vua bam Mien phi: bang con mo, da sang cap moi
            if own not in levels or not (view.free or view.upgrade or self._free_looks):      # nha khac cung loai, hoac khong nang duoc nua
                self._log("STAY", f"{self._staying[0]} Lv.{own}, cho Lv.{self._staying[1]}: khong nang tiep o day")
                self._go_round()
                return
        if view.free or view.upgrade:
            self._stay = (self._panel_key, own + 1, self._target_spot) if own is not None else None
        if (view.free or view.upgrade) and not is_hall:
            self._hall_left_team()
        if view.free or view.upgrade:
            self._garage_upgraded |= bool(text.find("xuong xe", (.3, 0, .7, .12), .8))
        if view.free:
            self._before_free = self.stats["free_finishes"], self._hall_upgraded, self._hall_building, self._goal_done
            self.stats["upgrades"] += 1
            self._hall_upgraded += is_hall
            self._goal_done = level == goal - 1
            self._goal_pressed |= self._goal_done
            self._expect = "PLAN"
            self._free_looks = 4
            self._tap(view.free, "Mien phi (nang cap ngay)")
            return
        if not view.upgrade and self._free_looks:
            self._free_looks -= 1                  # vua bam Mien phi: bang dang dong, nut da tat (farm 30/12, Longan)
            self._wait(self.config.poll_s)
            return
        self._note_need(img)
        if view.upgrade:
            self.stats["upgrades"] += 1
            self._expect = None
            self._hall_building = is_hall
            self._side_until = 0.0
            self._press = "upgrades", None, self._goal_pressed
            self._goal_pressed |= level == goal - 1
            self._just_built = True                # so tren bieu tuong co the chua kip doi sang 1/1
            self._tap(view.upgrade, "Nang cap")
            return
        self._finish = _Stop(CityExpansionResult.INSUFFICIENT_RESOURCES,
                             "Nut Nang cap bi khoa va khong co Chuyen tiep: thieu tai nguyen")
        self._esc("khong du dieu kien nang cap")
