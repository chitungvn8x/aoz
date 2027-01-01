"""city_development_task - Xay dung khu khai pha cho tai khoan moi.

Quet ban do thanh pho tu vi tri hien tai (khong can Chu thanh lam moc), voi moi khung nhin:
  1. bieu tuong co le xanh  -> bam la tu sua xong -> nang cap bang nut Mien phi;
  2. bieu tuong sung cam    -> Cong -> bo qua tran danh -> nhan qua (sau do hien co le de tu sua);
  3. o dat trong            -> xay cong trinh game dang chon san neu nut la Mien phi -> nang cap Mien phi.
Nut Mien phi chuyen thanh so vang thi dung cong trinh do. Khong bao gio tieu vang; thieu tai nguyen thi chi
dung ruong co san trong tui. Het viec thi doc thoi gian doi xay dung con lai de hen gio quay lai.
Khung nhin nao het viec ma co bong bong tai nguyen thi cham mot cai: game thu ca loai do trong toan thanh.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple

import cv2
import numpy as np

import city_expansion_task as ce
from city_expansion_task import CityExpansionResult, CityExpansionTask, Screen, _Stop
from city_harvest_bubbles import RESOURCE_TYPES, BubbleDetector
from screen_text import parse_duration, read_text

_HERE = os.path.dirname(os.path.abspath(__file__))
_TEMPLATES: Dict[str, np.ndarray] = {}


class TargetKind(str, Enum):
    REPAIR = "REPAIR"
    CLEAR = "CLEAR"
    PLOT = "PLOT"


_VI = {TargetKind.REPAIR: "tu sua", TargetKind.CLEAR: "chiem dat", TargetKind.PLOT: "o dat trong"}


@dataclass(frozen=True)
class Target:
    kind: TargetKind
    x: int
    y: int
    score: float


def _template(name: str) -> np.ndarray:
    if name not in _TEMPLATES:
        img = cv2.imread(os.path.join(_HERE, "patterns", "CityExpansion", name + ".png"))
        if img is None:
            raise FileNotFoundError(f"patterns/CityExpansion/{name}.png")
        _TEMPLATES[name] = img
    return _TEMPLATES[name]


_GROUND_SIZE = (520, 700)
# Do tren S10+ (2026-12-24), keo 0.3 giay: ban do di = 1.8 x quang ngon tay - 66 (toa do to_map), va dung han
# truoc khi anh ke tiep chup xong.
PAN_MS, PAN_SETTLE_S, PAN_GAIN, PAN_SLACK = 300, .25, 1.8, 66


def _ground_matrix(h: int) -> np.ndarray:
    """Anh man hinh -> mat dat nhin thang tu tren xuong.

    Camera nghieng nen cung mot o dat, o moi cho tren man hinh lai nghieng mot kieu; nhin thang thi giong het nhau.
    Duong chan troi (-1430, o anh cao 844) do tu khoang cach deu giua cac o dat trong ban ghi.
    """
    shift = h / 2 - 422
    horizon, y0 = -1430 + shift, 420 + shift
    s = y0 - horizon
    v0 = s + 320
    return np.array([[s, 260, -200 * s - 260 * horizon], [0, v0, -v0 * horizon - s * s], [0, 1, -horizon]], float)


def _find_plots(img: np.ndarray, threshold: float = .76) -> List[Tuple[int, int, float]]:
    matrix = _ground_matrix(img.shape[0])
    ground = cv2.warpPerspective(img, matrix, _GROUND_SIZE)
    total = None
    for name in ("plot_ground", "plot_ground_sand", "plot_ground_far"):
        tpl = _template(name)
        th, tw = tpl.shape[:2]
        mask = np.zeros((th, tw), np.uint8)            # chi so phan o dat hinh thoi, bo nen (duong, co, cat)
        cv2.fillConvexPoly(mask, np.array([(0, th // 2), (tw // 2, 0), (tw - 1, th // 2), (tw // 2, th - 1)]), 255)
        scores = cv2.matchTemplate(ground, tpl, cv2.TM_CCOEFF_NORMED, mask=cv2.merge([mask] * 3))
        scores = np.nan_to_num(scores, nan=-1.0, posinf=-1.0, neginf=-1.0)
        scores[scores > 1.01] = -1
        total = scores if total is None else np.maximum(total, scores)
    scores = total
    hits: List[Tuple[int, int, float]] = []
    while len(hits) < 30:
        _, best, _, loc = cv2.minMaxLoc(scores)
        if best < threshold:
            break
        hits.append((loc[0] + tw // 2, loc[1] + th // 2, float(best)))
        scores[max(0, loc[1] - 16):loc[1] + 16, max(0, loc[0] - 20):loc[0] + 20] = -1
    if not hits:
        return []
    back = cv2.perspectiveTransform(np.array([[(x, y) for x, y, _ in hits]], np.float32), np.linalg.inv(matrix))[0]
    return [(round(float(x)), round(float(y)), score) for (x, y), (_, _, score) in zip(back, hits)]


def _is_flat_or_dark(img: np.ndarray, x: int, y: int) -> bool:
    """Suong den: khop mau theo tuong quan van cho diem cao o vung gan nhu mot mau."""
    patch = cv2.cvtColor(img[max(0, y - 15):y + 15, max(0, x - 20):x + 20], cv2.COLOR_BGR2GRAY)
    return patch.size == 0 or float(patch.mean()) < 55 or float(patch.std()) < 7


def _peaks(img: np.ndarray, name: str, threshold: float, scales=(1.0,)) -> List[Tuple[int, int, float]]:
    found: List[Tuple[int, int, float]] = []
    for scale in scales:
        tpl = _template(name)
        if scale != 1.0:
            tpl = cv2.resize(tpl, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        th, tw = tpl.shape[:2]
        scores = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
        for _ in range(20):
            _, best, _, loc = cv2.minMaxLoc(scores)
            if best < threshold:
                break
            found.append((loc[0] + tw // 2, loc[1] + th // 2, float(best)))
            scores[max(0, loc[1] - 14):loc[1] + 14, max(0, loc[0] - 18):loc[0] + 18] = -1
    return found


def is_tappable(x: float, y: float, w: int, h: int) -> bool:
    """Ngoai vung cac nut noi cua giao dien (cot trai, cot phai, bang giai cuu, thanh nhiem vu, menu duoi)."""
    if not (.20 * w <= x <= .86 * w and .15 * h <= y <= .80 * h):
        return False
    if y < .38 * h and x > .74 * w:                        # cot su kien ben phai
        return False
    if .55 * h < y < .63 * h and x < .47 * w:              # bang Ke hoach giai cuu
        return False
    return not (y > .79 * h and x > .80 * w)


def scan_marks(img: np.ndarray) -> List[Tuple[TargetKind, List[Tuple[int, int, float]]]]:
    """Moi dau hieu muc tieu trong anh, diem cao truoc (phan ton thoi gian cua find_targets)."""
    marks = []
    for kind, name, threshold in ((TargetKind.REPAIR, "icon_repair", .64), (TargetKind.CLEAR, "icon_clear", .62),
                                  (TargetKind.PLOT, "", 0)):
        found = _find_plots(img) if kind == TargetKind.PLOT else _peaks(img, name, threshold, (1.0, .92))
        marks.append((kind, [p for p in sorted(found, key=lambda p: -p[2])
                             if kind != TargetKind.PLOT or not _is_flat_or_dark(img, p[0], p[1])]))
    return marks


def find_targets(img: np.ndarray, reachable: bool = True, marks=None) -> List[Target]:
    """Muc tieu bam duoc trong khung nhin (tu sua, chiem dat, o trong); reachable=False: chi nhung cai o ria."""
    h, w = img.shape[:2]
    raw: List[Target] = []
    for kind, hits in scan_marks(img) if marks is None else marks:
        for x, y, score in hits:
            if is_tappable(x, y, w, h) == reachable and y < .88 * h and all(abs(x - t.x) > 20 or abs(y - t.y) > 16 for t in raw):
                raw.append(Target(kind, x, y, round(score, 2)))
    order = list(TargetKind)
    return sorted(raw, key=lambda t: (order.index(t.kind), t.y, t.x))


def _is_map(x: float, y: float) -> bool:
    """Cho (ty le) chi co ban do: bieu tuong co dinh lot vao se keo ket qua do ve (0, 0)."""
    if y < .39:
        return .14 < y and .22 < x < .50
    if y < .52:
        return .08 < x < (.98 if y > .42 else .86)
    if y < .77:
        return .30 < x < .98
    return y < .88 and .62 < x < .80


_MAP_MASKS: Dict[Tuple[int, int], np.ndarray] = {}


def _map_mask(h: int, w: int) -> np.ndarray:
    if (h, w) not in _MAP_MASKS:
        small = np.array([[255 * _is_map((x + .5) / 100, (y + .5) / 200) for x in range(100)] for y in range(200)], np.uint8)
        _MAP_MASKS[(h, w)] = cv2.resize(small, (w, h), interpolation=cv2.INTER_NEAREST)
    return _MAP_MASKS[(h, w)]


def _warp(points, matrix: np.ndarray) -> np.ndarray:
    return cv2.perspectiveTransform(np.asarray(points, np.float32).reshape(1, -1, 2), matrix)[0]


def _center(h: int, w: int) -> Tuple[float, float]:
    return .5 * w, .47 * h


def to_map(points, h: int, w: int) -> np.ndarray:
    """Diem tren man hinh -> toa do ban do: moi cho cung ti le, don vi la pixel o giua man hinh."""
    matrix, (cx, cy) = _ground_matrix(h), _center(h, w)
    a, b, c = _warp([(cx, cy), (cx + 1, cy), (cx, cy + 1)], matrix)
    return _warp(points, matrix) / (b[0] - a[0], c[1] - a[1])


def from_map(points, h: int, w: int) -> np.ndarray:
    matrix, (cx, cy) = _ground_matrix(h), _center(h, w)
    a, b, c = _warp([(cx, cy), (cx + 1, cy), (cx, cy + 1)], matrix)
    return _warp(np.asarray(points, float) * (b[0] - a[0], c[1] - a[1]), np.linalg.inv(matrix))


def moved_target(t: Target, dx: float, dy: float, h: int, w: int) -> Target:
    """Muc tieu nam o dau tren man hinh sau khi ban do dich (dx, dy)."""
    x, y = from_map(to_map([(t.x, t.y)], h, w) + (dx, dy), h, w)[0]
    return Target(t.kind, round(float(x)), round(float(y)), t.score)


def measure_shift(before: np.ndarray, after: np.ndarray,
                  expect: Optional[Tuple[float, float]] = None) -> Optional[Tuple[int, int]]:
    """Ban do dich bao nhieu giua hai anh (toa do cua to_map); None neu khong nhan ra cung mot cho.

    Camera nhin nghieng nen vat o duoi dich nhieu hon vat o tren: so cac diem dac trung tren mat dat nhin thang,
    o do moi diem dich nhu nhau. expect: do dich du kien, giup nhan ket qua khi hai anh chi con it cho chung.
    """
    h, w = before.shape[:2]
    orb = cv2.ORB_create(1500, fastThreshold=8)
    (ka, da), (kb, db) = (orb.detectAndCompute(cv2.cvtColor(i, cv2.COLOR_BGR2GRAY), _map_mask(h, w)) for i in (before, after))
    if da is None or db is None or len(da) < 8 or len(db) < 8:
        return None
    pairs = [p[0] for p in cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(da, db, k=2)
             if len(p) == 2 and p[0].distance < .8 * p[1].distance]
    pairs = sorted(pairs, key=lambda m: m.distance)[:400]
    if len(pairs) < 4:
        return None
    moves = to_map([kb[m.trainIdx].pt for m in pairs], h, w) - to_map([ka[m.queryIdx].pt for m in pairs], h, w)
    near = np.abs(moves[:, None] - moves[None]).max(2) < 8
    votes = near.sum(1)

    def move(i: int) -> Tuple[int, int]:
        x, y = np.median(moves[near[i]], axis=0)
        return round(float(x)), round(float(y))

    best = int(votes.argmax())                            # hai anh khong lien quan: nhieu nhat 4 phieu trong anh that
    if votes[best] >= 9 and votes[best] >= .15 * len(pairs):
        return move(best)
    if expect is not None:
        reach = .3 * (abs(expect[0]) + abs(expect[1])) + 10
        for i in np.argsort(-votes, kind="stable"):
            if votes[i] < 3:
                break
            shift = move(int(i))
            if abs(shift[0] - expect[0]) < reach and abs(shift[1] - expect[1]) < reach:
                return shift
    return None


def drag_end(start: Tuple[float, float], dx: float, dy: float, h: int, w: int) -> Tuple[int, int]:
    """Diem tha tay de khung nhin dich (dx, dy) o giua man hinh: mat dat duoi ngon tay di theo ngon tay."""
    move = np.array([-dx, -dy], float)
    length = max(1.0, float(np.hypot(*move)))
    x, y = from_map(to_map([start], h, w) + move / length * (length + PAN_SLACK) / PAN_GAIN, h, w)[0]
    return round(min(max(float(x), .06 * w), .94 * w)), round(min(max(float(y), .16 * h), .80 * h))


_MENU_LABELS = ("chi tiet", "bo nhiem", "si quan", "ky nang", "chieu mo", "nghien cuu", "thu thap", "trang tri",
                "thong tin", "tang toc", "chua tri", "lien minh ho tro")


# Xuong cong nghe: trai farm khong can (nguoi dung chon 2027-01-01), khong danh va khong tu sua. Ba ten sau de so sanh,
# vi OCR doc "Xuong" thanh "Xtrdng".
_SKIPPED_BUILDING, _LOOKALIKES = "xuong cong nghe", ("xuong co gioi", "xuong luyen dau", "xuong luyen thep")
_REPAIR_TITLE, _CLEAR_NAME = (.2, 0, .8, .10), (.15, .38, .85, .48)


def is_skipped_building(img: np.ndarray, text, region) -> bool:
    """Ten cong trinh trong vung nay cua bang la Xuong cong nghe. Doc ca man hinh co luc sot chu "Xuong": doc lai rieng."""
    return _names_skipped(text, region) or any(_names_skipped(read_text(img, region, scale), region) for scale in (3, 5))


def _names_skipped(text, region) -> bool:
    hit = text.find(_SKIPPED_BUILDING, region, .72)
    others = [text.find(name, region, .5) for name in _LOOKALIKES]
    return hit is not None and all(o is None or o.score < hit.score for o in others)


def building_menu_open(img: np.ndarray) -> bool:
    """Menu tron quanh cong trinh dang mo (doc duoc it nhat mot nhan nut trong vung ban do)."""
    for scale in (3, 4):
        text = read_text(img, (.18, .20, .90, .84), scale)
        for label in _MENU_LABELS:
            hit = text.find(label, threshold=.76)
            if hit and is_tappable(*hit.center, img.shape[1], img.shape[0]):
                return True
    return False


def land_ratio(img: np.ndarray) -> float:
    """Phan khung nhin co chi tiet. Trong ban ghi that: dat >= .45, suong den hoac bien trong <= .25."""
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    cells = [gray[y:y + 40, x:x + 40]
             for y in range(int(.18 * h), int(.78 * h) - 40, 40) for x in range(int(.20 * w), int(.86 * w) - 40, 40)
             if is_tappable(x + 20, y + 20, w, h)]
    return sum(cv2.Laplacian(c, cv2.CV_32F).std() > 9 for c in cells) / max(1, len(cells))


def read_team_remaining(img: np.ndarray, text=None) -> Optional[int]:
    """Thoi gian con lai cua doi xay dung so 1: nam cung hang voi nut Tang toc."""
    button = (text or read_text(img)).find("tang toc", (.68, .36, 1, .48), .7)
    if button is None:
        return None
    y = button.center[1] / img.shape[0]
    for x0 in (.36, .20):
        for scale in (4, 3, 5, 6):
            for line, _ in read_text(img, (x0, y - .012, .58, y + .014), scale).line_texts():
                seconds = parse_duration(line)
                if seconds is not None:
                    return seconds
    return None


@dataclass
class CityDevelopmentConfig:
    max_runtime_s: float = 1800.0
    battle_timeout_s: float = 240.0
    settle_s: float = 1.4
    poll_s: float = 1.0
    max_same_screen: int = 8
    max_views: int = 30
    dry_run: bool = False
    harvest_bubbles: bool = True


class CityDevelopmentTask(CityExpansionTask):
    """Dung chung vong lap, nhan dien va cac chot an toan cua CityExpansionTask."""

    CELL = (200, 300)            # buoc quet, tinh bang pixel ban do o be ngang 400
    HARVEST_AREA = (.20, .15, .86, .80)           # khung ngoai cua is_tappable
    HARVEST_SCORE = .90          # cai ro nhat trong moi anh that >= .91; hinh thung dau o bang mua bang vang: .86
    _MENU_OFFSETS = {
        TargetKind.REPAIR: ((-4, 52), (2, 66), (-12, 40), (0, 80)),
        TargetKind.PLOT: ((0, 0), (0, -8), (6, 6), (-8, 4)),
    }

    def __init__(self, adapter=None, config: Optional[CityDevelopmentConfig] = None, **kwargs):
        super().__init__(adapter, config or CityDevelopmentConfig(), **kwargs)
        self.stats = ce.Counts({k: 0 for k in (
            "repaired", "cleared", "clear_lost", "clear_forced", "built", "free_upgrades", "views", "icons")})       # icons: so bieu tuong viec can lam da thay, lam duoc hay khong

        self._bubble_detector: Optional[BubbleDetector] = None

    def _reset_flow(self) -> None:
        super()._reset_flow()
        self._target: Optional[Target] = None
        self._phase = ""                              # OPEN | MENU
        self._tries = 0
        self._free_misses = 0
        self._event_visited = False
        self._pos = (0.0, 0.0)                        # goc khung nhin tren ban do
        self._ref: Optional[np.ndarray] = None
        self._size = (844, 400)                       # cao, ngang cua anh
        self._fresh: Optional[np.ndarray] = None      # anh vua chup sau khi keo, vong lap dung luon
        self._marks: Tuple[Optional[np.ndarray], Any] = (None, None)
        self._done: List[Tuple[TargetKind, float, float]] = []
        self._visited: Set[Tuple[int, int]] = set()
        self._frontier: Set[Tuple[int, int]] = {(0, 0)}
        self._hints: List[Tuple[float, float]] = []       # muc tieu thay o ria man hinh, chua bam duoc
        self._hinted: List[Tuple[float, float]] = []
        self._icons: List[Tuple[float, float]] = []
        self._ignored: List[Tuple[float, float]] = []     # cong trinh khong can cho farm, khong tinh la con viec
        self._anchor = ""                             # "" | GO (dang mo ke hoach) | WAIT (camera dang chay) | DONE
        self._closing = False
        self._opened_speedup = False
        self._built_here = False
        self._won = False
        self._clear_lost = False
        self._forced = False
        self._menu_moved = False
        self._menu_blocked = 0                        # so lan bam Nang cap lai trung bang Ke hoach giai cuu
        self._full_plots = 0                          # so o trong lien tiep khong xay duoc
        self._bubble_types = list(RESOURCE_TYPES) if self.config.harvest_bubbles else []       # loai chua cham
        self._bubble_tapped: Optional[Tuple[str, int]] = None        # loai vua cham, so bong bong thay truoc do

    def status(self) -> Dict[str, Any]:
        return {**super().status(), "task_key": "city_development_task"}

    def _handlers(self):
        return {**super()._handlers(),
                Screen.CLEAR_PANEL: self._on_clear_panel, Screen.CLEAR_CONFIRM: self._on_clear_confirm,
                Screen.BUILD_NEW: self._on_build_new, Screen.RESCUE_PLAN: self._on_rescue,
                Screen.FORMATION: lambda i, t: self._esc("khong dung toi")}

    def _signature(self, screen: Screen) -> Tuple:
        return (screen, self._phase, self._tries, self._target, tuple(self.stats.values()), len(self._done),
                len(self._visited), self._chest_tries, self._closing, self._anchor, len(self._bubble_types))

    # -- tung man hinh --------------------------------------------------------
    def _on_unknown(self, img, text) -> None:
        if self._left_wrong_page(img, text):
            return
        skip = _peaks(img[:int(.45 * img.shape[0])], "icon_battle_skip", .75)
        if skip and self._target is not None and self._target.kind == TargetKind.CLEAR:
            self._tap(skip[0][:2], "Bo qua tran danh")
            return
        if self._target is not None and self._target.kind == TargetKind.REPAIR and self._phase == "OPEN":
            if is_skipped_building(img, text, _REPAIR_TITLE):
                self._ignore_target()
                self._esc("dong bang Xuong cong nghe")
                return
            if text.find("tu sua", (.3, .90, .7, 1), .7) and text.find("chuyen tiep", (.7, .5, 1, .9), .7):
                self._finish_target("chua du dieu kien tu sua")
                self._esc("dong bang tu sua")
                return
        super()._on_unknown(img, text)

    def _on_event(self, img, text) -> None:
        self._event_visited = True
        super()._on_event(img, text)

    def _on_rescue(self, img, text) -> None:
        if self._anchor != "GO":
            self._menu_blocked += self._target is not None and self._phase == "MENU"
            self._esc("khong dung toi")
            return
        self._anchor = "WAIT"
        super()._on_rescue(img, text)                 # Tim kiem manh moi -> camera nhay toi o khai pha ke tiep
        self._wait(self.config.settle_s)

    def _on_clear_panel(self, img, text) -> None:
        go = text.find("cong", (.3, .90, .7, 1), .7)
        if self._target is None or self._tries > 6:
            self._finish_target("khong chiem duoc")
            self._esc("dong bang giai phong")
            return
        if is_skipped_building(img, text, _CLEAR_NAME):
            self._ignore_target()
            self._esc("dong bang Xuong cong nghe")
            return
        self._tries += 1
        self._phase = "FIGHT"
        self._won = self._clear_lost = self._forced = False      # moi tran mot ket qua rieng
        self._tap(go.center if go else (.5 * text.width, .955 * text.height), "Cong")

    def _on_clear_confirm(self, img, text) -> None:
        """Game canh bao quan yeu hon dich: van danh, chap nhan thua va mat quan (nguoi dung chon 2026-12-29)."""
        if self._target is None:
            no = text.find("huy", (.1, .50, .5, .62), .7)
            self._tap(no.center if no else (.32 * text.width, .547 * text.height), "Huy (khong co muc tieu)")
            return
        if not self._forced:
            self._forced = True
            self.stats["clear_forced"] += 1
        go = text.find("cong", (.5, .50, .9, .62), .7)
        self._tap(go.center if go else (.685 * text.width, .547 * text.height), "Cong (quan yeu hon dich, van danh)")

    def _on_clear_won(self, img, text) -> None:
        if not self._won:
            self._won = True
            self.stats["cleared"] += 1
        super()._on_clear_won(img, text)

    def _on_clear_lost(self, img, text) -> None:
        if not self._clear_lost:
            self._clear_lost = True                  # o nay de lan sau; cac o khac van danh tiep
            self.stats["clear_lost"] += 1
        super()._on_clear_lost(img, text)

    def _on_build_new(self, img, text) -> None:
        free = ce._plain_button(img, "mien phi", (.05, .93, .48, .99))
        if free and not ce._button_enabled(img, free):
            free = None                              # nut xam: da xay toi da so luong cho cap Chu thanh hien tai
        if self._target is None or self._finish is not None:
            self._esc("dong bang xay moi")
            return
        if free is None and self._free_misses < 2:
            self._free_misses += 1
            self._wait(self.config.poll_s)
            return
        self._free_misses = 0
        if free is None or self._built_here:
            self._full_plots += not self._built_here
            self._finish_target("game khong cho xay mien phi (het luot hoac da dat toi da)")
            self._esc("dong bang xay moi")
            return
        self._built_here = True
        self._full_plots = 0
        self.stats["built"] += 1
        self._phase, self._tries = "MENU", 0
        self._tap(free, "Mien phi (xay moi)")
        self._wait(self.config.settle_s)

    def _on_upgrade(self, img, text) -> None:
        self._upgrade_streak += 1
        free = ce._plain_button(img, "mien phi", (.05, .93, .48, .99))
        if self._finish is not None or self._upgrade_streak > 40:
            self._finish_target("dung nang cap")
            self._esc("dong bang nang cap")
        elif free and ce._button_enabled(img, free):
            self._free_misses = 0
            self.stats["free_upgrades"] += 1
            self._tap(free, "Mien phi (nang cap)")
        elif self._free_misses < 2:                  # hieu ung nang cap co the che chu trong giay lat
            self._free_misses += 1
            self._wait(self.config.poll_s)
        else:
            self._free_misses = 0
            self._finish_target("het luot nang cap mien phi")
            self._esc("het luot mien phi")

    def _on_team(self, img, text) -> None:
        if self._closing:
            busy = text.find("tang toc", (.68, .36, 1, .48), .7)
            remaining = read_team_remaining(img, text)
            if busy and remaining is None and not self._opened_speedup:
                self._opened_speedup = True          # dong ho o bang tang toc doc chac hon; chi doc, khong dung
                self._tap(busy.center, "Xem thoi gian con lai")
                return
            self._close_with(remaining, bool(busy))
        self._esc("dong Doi ngu xay dung")

    def _close_with(self, remaining: Optional[int], busy: bool) -> None:
        if remaining is not None:
            self._wake_at = ce.wake_time(remaining)
        if self._finish is None:
            state = (f"doi xay dung con {remaining // 60} phut" if remaining is not None
                     else "khong doc duoc gio doi xay dung" if busy else "doi xay dung dang ranh")
            self._finish = _Stop(CityExpansionResult.COMPLETED, "Da lam het viec mien phi; "
                                 f"{'co o dat can them quan moi chiem duoc; ' if self.stats['clear_lost'] else ''}{state}")

    def _on_speedup(self, img, text) -> None:
        if self._closing:
            self._close_with(ce.read_speedup(img, text).remaining_s, True)
        self._esc("task nay khong dung tang toc")

    # -- ban do ---------------------------------------------------------------
    def _next_frame(self) -> Optional[np.ndarray]:
        fresh, self._fresh = self._fresh, None
        return fresh if fresh is not None else super()._next_frame()

    def _targets(self, img: np.ndarray, reachable: bool = True) -> List[Target]:
        if self._marks[0] is not img:
            self._marks = (img, scan_marks(img))
        return find_targets(img, reachable, self._marks[1])

    def _world(self, x: float, y: float) -> Tuple[float, float]:
        mx, my = to_map([(x, y)], *self._size)[0]
        return self._pos[0] + float(mx), self._pos[1] + float(my)

    def _finish_target(self, why: str) -> None:
        if self._target is None:
            return
        t = self._target
        self._done.append((t.kind, *self._world(t.x, t.y)))
        self._log("TARGET", f"xong {_VI[t.kind]} ({t.x},{t.y}): {why}")
        self._target, self._phase, self._tries, self._built_here = None, "", 0, False
        self._menu_blocked, self._menu_moved = 0, False

    def _ignore_target(self) -> None:
        """Bo qua han: bieu tuong nay con mai tren ban do, neu tinh la con viec thi tac vu khong bao gio xong."""
        spot = self._world(self._target.x, self._target.y)
        left = [q for q in self._icons if not self._close(spot, q)]
        self.stats["icons"] -= len(self._icons) - len(left)
        self._icons = left
        self._ignored.append(spot)
        self._finish_target("Xuong cong nghe, farm khong can")

    @staticmethod
    def _close(a: Tuple[float, float], b: Tuple[float, float]) -> bool:
        return abs(a[0] - b[0]) <= 24 and abs(a[1] - b[1]) <= 24

    def _is_done(self, t: Target) -> bool:
        wx, wy = self._world(t.x, t.y)
        return any(k == t.kind and abs(wx - x) < 24 and abs(wy - y) < 20 for k, x, y in self._done)

    def _wanted(self, t: Target) -> bool:
        if t.kind == TargetKind.PLOT and self._full_plots >= 2:
            return False                             # cac o con lai cung se bao da dat toi da
        return not self._is_done(t)

    def _track(self, img: np.ndarray) -> None:
        """Camera co the bi game dua di (mo cong trinh, danh xong): do lai vi tri."""
        if self._ref is not None and self._ref is not img:
            shift = measure_shift(self._ref, img)
            if shift and (abs(shift[0]) > 3 or abs(shift[1]) > 3):
                self._pos = (self._pos[0] - shift[0], self._pos[1] - shift[1])
                if self._target is not None:
                    self._target = moved_target(self._target, *shift, *self._size)
        self._ref = img
        self._size = img.shape[:2]

    def _on_city(self, img, text) -> None:
        self._still_esc = 0
        self._chest_tries = 0
        if self._finish is not None:
            if not self._closing and self._finish.result == CityExpansionResult.INSUFFICIENT_RESOURCES:
                self._closing = True                 # van doc gio doi xay dung de hen quay lai
                self._tap(ce.find_build_team_icon(img, .66), "Doi ngu xay dung")
                return
            raise self._finish
        if self._anchor == "WAIT":                   # camera vua ve moc chuan: bat dau quet lai tu day
            self._anchor = "DONE"
            self._pos, self._ref = (0.0, 0.0), None
            self._visited, self._frontier = set(), {(0, 0)}
            self._done, self._hints, self._hinted, self._ignored = [], [], [], []
        self._track(img)
        self._check_harvest(img)
        if self._target is not None and self._work_on_target(img):
            return
        seen = self._targets(img)
        for t in seen:
            spot = self._world(t.x, t.y)
            if not any(self._close(spot, q) for q in self._icons + self._ignored):
                self._icons.append(spot)
                self.stats["icons"] += 1
        targets = [t for t in seen if self._wanted(t)]
        if targets:
            self._target, self._phase, self._tries = targets[0], "OPEN", 0
            self._won = self._built_here = False
            self._work_on_target(img)
            return
        if self._anchor == "" and not self._visited and land_ratio(img) < .30:
            icon = ce.find_rescue_icon(img)
            if icon:                                 # dang o vung suong den, khong co gi de lan theo
                self._anchor = "GO"
                self._tap(icon, "Ke hoach giai cuu (dua camera ve moc)")
                return
            self._anchor = "DONE"
        if self._harvest(img):
            return
        if not self._next_view(img):
            self.stats["icons"] += len(self._hints)       # thay o ria ma chua toi duoc: van la con viec
            self._closing = True
            self._tap(ce.find_build_team_icon(img, .66), "Doi ngu xay dung")

    def _bubbles(self, img: np.ndarray, types) -> Dict[str, list]:
        """Bong bong tai nguyen bam duoc trong khung nhin; loi o day khong duoc lam hong viec xay."""
        if not types:
            return {}
        try:
            if self._bubble_detector is None:
                self._bubble_detector = BubbleDetector(os.path.join(_HERE, "patterns", "CityHarvest"))
            h, w = img.shape[:2]
            return {kind: [b for b in found if is_tappable(b.x, b.y, w, h)]
                    for kind, found in self._bubble_detector.detect(img, types, self.HARVEST_AREA).items()}
        except Exception as exc:
            self._log("HARVEST", f"bo qua thu tai nguyen: {type(exc).__name__}: {exc}")
            self._bubble_types = []
            return {}

    def _harvest(self, img: np.ndarray) -> bool:
        """Cham mot bong bong cua loai chua thu; moi loai mot lan moi luot chay. True neu da cham."""
        for kind, found in self._bubbles(img, self._bubble_types).items():
            if found and found[0].score >= self.HARVEST_SCORE:
                self._bubble_types.remove(kind)
                self._bubble_tapped = kind, len(found)
                self._tap((found[0].x, found[0].y), f"Thu tai nguyen {kind}")
                return True
        return False

    def _check_harvest(self, img: np.ndarray) -> None:
        """Bong bong da cham bien mat thi moi tinh la thu duoc."""
        if self._bubble_tapped is None:
            return
        (kind, before), self._bubble_tapped = self._bubble_tapped, None
        if len(self._bubbles(img, (kind,)).get(kind, ())) < before:
            self.stats["harvested"] = True

    def _work_on_target(self, img: np.ndarray) -> bool:
        """True neu da thao tac; False neu muc tieu ket thuc va can chon viec khac."""
        t = self._target
        h, w = img.shape[:2]
        if not is_tappable(t.x, t.y, w, h):
            self._finish_target("troi khoi vung bam duoc")
            return False
        if self._phase == "FIGHT":                   # ve lai thanh pho sau tran danh
            self._finish_target("da chiem" if self._won else "danh khong thang")
            return False
        if self._phase == "OPEN":
            if t.kind == TargetKind.REPAIR and self._tries:
                if not any(o.kind == t.kind and abs(o.x - t.x) < 16 and abs(o.y - t.y) < 16 for o in self._targets(img)):
                    self.stats["repaired"] += 1
                    self._phase, self._tries = "MENU", 0
            if self._phase == "OPEN":
                if self._tries == 2 and not self._event_visited:
                    event = _peaks(img[:, int(.80 * w):], "icon_event7", .75)
                    if event:                        # game bat ghe su kien 7 ngay truoc khi cho bam tiep
                        self._event_visited = True
                        self._tap((event[0][0] + int(.80 * w), event[0][1]), "Ghe su kien 7 ngay (game bat buoc)")
                        return True
                if self._tries >= 4:
                    self._finish_target("bam khong phan hoi")
                    return False
                self._tries += 1
                self._tap((t.x, t.y), f"{_VI[t.kind]} (diem {t.score})")
                self._wait(self.config.settle_s if t.kind == TargetKind.REPAIR else 0)
                return True
        # MENU: mo menu cong trinh vua sua/xay
        if self._menu_blocked >= 3:
            self._finish_target("nut nang cap bi bang Ke hoach giai cuu che")
            return False
        if self._menu_blocked and not self._menu_moved:
            self._menu_moved = True
            old = self._pos
            if self._pan(-130, 0, 0) is not None:    # keo ban do de cong trinh ra khoi bang ben trai
                self._target = moved_target(t, old[0] - self._pos[0], old[1] - self._pos[1], h, w)
                self._tries = 0
                return True
        menu = self._settled_menu(img)
        if menu:
            self._tries = 0
            self._tap_up(menu)
            return True
        if self._tries and building_menu_open(img):  # bam tiep se trung nut khac trong menu
            self._finish_target("cong trinh khong co nut nang cap")
            return False
        offsets = self._MENU_OFFSETS[t.kind]
        if self._tries >= len(offsets):
            self._finish_target("khong mo duoc menu nang cap")
            return False
        dx, dy = offsets[self._tries]
        self._tries += 1
        self._tap((t.x + dx, t.y + dy), "Cong trinh vua xong")
        return True

    def _cell(self) -> Tuple[int, int]:
        return round(self._pos[0] / self.CELL[0]), round(self._pos[1] / self.CELL[1])

    def _next_view(self, img: np.ndarray) -> bool:
        here = self._cell()
        if here not in self._visited:
            self._visited.add(here)
            self.stats["views"] += 1
            if land_ratio(img) >= .40:
                self._frontier |= {(here[0] + dx, here[1] + dy) for dx, dy in ((1, 0), (0, 1), (-1, 0), (0, -1))}
            for t in self._targets(img, reachable=False):
                spot = self._world(t.x, t.y)
                if self._wanted(t) and all(abs(spot[0] - q[0]) > 40 or abs(spot[1] - q[1]) > 40 for q in self._hinted):
                    self._hinted.append(spot)
                    self._hints.append(spot)
        if self._hints and len(self._visited) < self.config.max_views:
            here_x, here_y = self._world(.53 * img.shape[1], .45 * img.shape[0])
            spot = min(self._hints, key=lambda q: abs(q[0] - here_x) + abs(q[1] - here_y))
            self._hints.remove(spot)
            self._log("SCAN", "Toi muc tieu da thay o ria")
            self._go_to(self._pos[0] + spot[0] - here_x, self._pos[1] + spot[1] - here_y, 60, 60)
            return True
        self._frontier -= self._visited
        if not self._frontier or len(self._visited) >= self.config.max_views:
            return False
        goal = min(self._frontier, key=lambda c: (abs(c[0] - here[0]) + abs(c[1] - here[1]), -c[0], -c[1]))
        if not self._go_to(goal[0] * self.CELL[0], goal[1] * self.CELL[1], .4 * self.CELL[0], .4 * self.CELL[1]):
            self._visited.add(goal)                   # mep ban do: coi nhu da xem o nay
        return True

    def _go_to(self, x: float, y: float, near_x: float, near_y: float) -> bool:
        for attempt in range(6):
            dx, dy = x - self._pos[0], y - self._pos[1]
            if abs(dx) < near_x and abs(dy) < near_y:
                return True
            if (self._pan(dx, 0, attempt) if abs(dx) >= near_x else self._pan(0, dy, attempt)) is None:
                return False
        return False

    def _pan(self, dx: float, dy: float, attempt: int) -> Optional[Tuple[int, int]]:
        """Keo ban do de khung nhin dich (dx, dy). None neu ban do khong nhuc nhich."""
        before = self._ref
        h, w = before.shape[:2]
        dx, dy = max(-self.CELL[0], min(self.CELL[0], dx)), max(-self.CELL[1], min(self.CELL[1], dy))
        for nudge in (0, 34):                        # diem dau trung bieu tuong thi game nuot thao tac keo
            if dx:
                x0, y0 = (.83 * w if dx > 0 else .28 * w), .47 * h + nudge
            else:
                x0, y0 = .55 * w - nudge, (.74 * h if dy > 0 else .40 * h)
            self._log("PAN", f"({dx:.0f},{dy:.0f}) tu ({x0:.0f},{y0:.0f})")
            if self.config.dry_run:
                return None
            self.adapter.swipe(round(x0), round(y0), *drag_end((x0, y0), dx, dy, h, w), PAN_MS)
            self._wait(PAN_SETTLE_S)
            after = self.adapter.capture()
            self._fresh = after
            shift = measure_shift(before, after, (-dx, -dy)) if after is not None else None
            if shift is None:
                self._log("PAN", "khong do duoc do dich")
                self._pos = (self._pos[0] + dx, self._pos[1] + dy)
                self._ref = after
                return round(dx), round(dy)
            if abs(shift[0]) + abs(shift[1]) >= 25:
                self._pos = (self._pos[0] - shift[0], self._pos[1] - shift[1])
                self._ref = after
                return shift
        return None
