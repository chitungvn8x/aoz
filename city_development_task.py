"""city_development_task - Xay dung khu khai pha cho tai khoan moi.

Quet ban do thanh pho tu vi tri hien tai (khong can Chu thanh lam moc), voi moi khung nhin:
  1. bieu tuong co le xanh  -> bam la tu sua xong -> nang cap bang nut Mien phi;
  2. bieu tuong sung cam    -> Cong -> bo qua tran danh -> nhan qua (sau do hien co le de tu sua);
  3. o dat trong            -> xay cong trinh game dang chon san neu nut la Mien phi -> nang cap Mien phi.
Nut Mien phi chuyen thanh so vang thi dung cong trinh do. Khong bao gio tieu vang; thieu tai nguyen thi chi
dung ruong co san trong tui. Het viec thi doc thoi gian doi xay dung con lai de hen gio quay lai.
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


def find_targets(img: np.ndarray, reachable: bool = True) -> List[Target]:
    """Muc tieu bam duoc trong khung nhin (tu sua, chiem dat, o trong); reachable=False: chi nhung cai o ria."""
    h, w = img.shape[:2]
    raw: List[Target] = []
    for kind, names, threshold, scales in (
            (TargetKind.REPAIR, ("icon_repair",), .64, (1.0, .92)),
            (TargetKind.CLEAR, ("icon_clear",), .62, (1.0, .92)),
            (TargetKind.PLOT, (), 0, ())):
        found = _find_plots(img) if kind == TargetKind.PLOT else (
            p for n in names for p in _peaks(img, n, threshold, scales))
        hits = sorted(found, key=lambda p: -p[2])
        for x, y, score in hits:
            if kind == TargetKind.PLOT and _is_flat_or_dark(img, x, y):
                continue
            if is_tappable(x, y, w, h) == reachable and y < .88 * h and all(abs(x - t.x) > 20 or abs(y - t.y) > 16 for t in raw):
                raw.append(Target(kind, x, y, round(score, 2)))
    order = list(TargetKind)
    return sorted(raw, key=lambda t: (order.index(t.kind), t.y, t.x))


def measure_shift(before: np.ndarray, after: np.ndarray, threshold: float = .60) -> Optional[Tuple[int, int]]:
    """Noi dung ban do dich bao nhieu pixel giua hai anh; None neu khong nhan ra cung mot cho.

    Camera nhin nghieng nen vat o duoi to hon vat o tren: thu vai ti le, roi lay nhom o dong y voi nhau.
    """
    a, b = (cv2.cvtColor(i, cv2.COLOR_BGR2GRAY) for i in (before, after))
    h, w = a.shape
    top, bottom, left, right = int(.13 * h), int(.86 * h), int(.02 * w), int(.98 * w)
    area = b[top:bottom, left:right]
    size = int(.14 * w)
    votes = []
    for fy in (.16, .24, .32, .40, .48, .64, .71):
        for fx in (.20, .34, .48, .60, .72):
            y, x = int(fy * h), int(fx * w)
            if not is_tappable(x + size / 2, y + size / 2, w, h):
                continue
            patch = a[y:y + size, x:x + size]
            if patch.std() < 14:                           # vung suong den, khong co chi tiet
                continue
            best = (0.0, 0, 0)
            for scale in (1.0, .92, 1.08):
                p = patch if scale == 1.0 else cv2.resize(patch, None, fx=scale, fy=scale)
                _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, p, cv2.TM_CCOEFF_NORMED))
                if score > best[0]:
                    half = p.shape[0] / 2
                    best = (score, left + loc[0] + half - x - size / 2, top + loc[1] + half - y - size / 2)
            if best[0] >= threshold:
                votes.append(best[1:])
    group: List[Tuple[float, float]] = []
    for v in votes:
        near = [u for u in votes if abs(u[0] - v[0]) <= 18 and abs(u[1] - v[1]) <= 18]
        if len(near) > len(group):
            group = near
    if len(group) < 3:
        return None
    return round(float(np.median([g[0] for g in group]))), round(float(np.median([g[1] for g in group])))


_MENU_LABELS = ("chi tiet", "bo nhiem", "si quan", "ky nang", "chieu mo", "nghien cuu", "thu thap", "trang tri",
                "thong tin", "tang toc", "chua tri", "lien minh ho tro")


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


class CityDevelopmentTask(CityExpansionTask):
    """Dung chung vong lap, nhan dien va cac chot an toan cua CityExpansionTask."""

    CELL = (200, 240)            # buoc quet, tinh bang pixel ban do o be ngang 400
    _MENU_OFFSETS = {
        TargetKind.REPAIR: ((-4, 52), (2, 66), (-12, 40), (0, 80)),
        TargetKind.PLOT: ((0, 0), (0, -8), (6, 6), (-8, 4)),
    }

    def __init__(self, adapter=None, config: Optional[CityDevelopmentConfig] = None, **kwargs):
        super().__init__(adapter, config or CityDevelopmentConfig(), **kwargs)
        self.stats = {k: 0 for k in ("repaired", "cleared", "clear_lost", "clear_skipped", "built", "free_upgrades", "views")}

    def _reset_flow(self) -> None:
        super()._reset_flow()
        self._target: Optional[Target] = None
        self._phase = ""                              # OPEN | MENU
        self._tries = 0
        self._free_misses = 0
        self._event_visited = False
        self._pos = (0.0, 0.0)                        # goc khung nhin tren ban do
        self._ref: Optional[np.ndarray] = None
        self._done: List[Tuple[TargetKind, float, float]] = []
        self._visited: Set[Tuple[int, int]] = set()
        self._frontier: Set[Tuple[int, int]] = {(0, 0)}
        self._hints: List[Tuple[float, float]] = []       # muc tieu thay o ria man hinh, chua bam duoc
        self._hinted: List[Tuple[float, float]] = []
        self._anchor = ""                             # "" | GO (dang mo ke hoach) | WAIT (camera dang chay) | DONE
        self._closing = False
        self._opened_speedup = False
        self._built_here = False
        self._won = False
        self._clear_lost = False
        self._menu_moved = False
        self._menu_blocked = 0                        # so lan bam Nang cap lai trung bang Ke hoach giai cuu
        self._full_plots = 0                          # so o trong lien tiep khong xay duoc

    def status(self) -> Dict[str, Any]:
        return {**super().status(), "task_key": "city_development_task"}

    def _handlers(self):
        return {**super()._handlers(),
                Screen.CLEAR_PANEL: self._on_clear_panel, Screen.CLEAR_CONFIRM: self._on_clear_confirm,
                Screen.BUILD_NEW: self._on_build_new, Screen.RESCUE_PLAN: self._on_rescue,
                Screen.FORMATION: lambda i, t: self._esc("khong dung toi")}

    def _signature(self, screen: Screen) -> Tuple:
        return (screen, self._phase, self._tries, self._target, tuple(self.stats.values()), len(self._done),
                len(self._visited), self._chest_tries, self._closing, self._anchor)

    # -- tung man hinh --------------------------------------------------------
    def _on_unknown(self, img, text) -> None:
        skip = _peaks(img[:int(.45 * img.shape[0])], "icon_battle_skip", .75)
        if skip and self._target is not None and self._target.kind == TargetKind.CLEAR:
            self._tap(skip[0][:2], "Bo qua tran danh")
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
        self._tries += 1
        self._phase = "FIGHT"
        self._tap(go.center if go else (.5 * text.width, .955 * text.height), "Cong")

    def _on_clear_confirm(self, img, text) -> None:
        """Game canh bao quan yeu hon dich: danh la thua va mat quan, nen bo qua o nay (nguoi dung chon)."""
        if self._target is not None:
            self.stats["clear_skipped"] += 1
            self._finish_target("quan yeu hon dich, bo qua")
        no = text.find("huy", (.1, .50, .5, .62), .7)
        self._tap(no.center if no else (.32 * text.width, .547 * text.height), "Huy (quan yeu hon dich)")

    def _on_clear_won(self, img, text) -> None:
        if not self._won:
            self._won = True
            self.stats["cleared"] += 1
        super()._on_clear_won(img, text)

    def _on_clear_lost(self, img, text) -> None:
        if not self._clear_lost:
            self._clear_lost = True                  # danh lai ngay chi mat them quan: de lan sau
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
                                 f"{'co o dat can them quan moi chiem duoc; ' if self._clear_lost or self.stats['clear_skipped'] else ''}{state}")

    def _on_speedup(self, img, text) -> None:
        if self._closing:
            self._close_with(ce.read_speedup(img, text).remaining_s, True)
        self._esc("task nay khong dung tang toc")

    # -- ban do ---------------------------------------------------------------
    def _world(self, x: float, y: float) -> Tuple[float, float]:
        return self._pos[0] + x, self._pos[1] + y

    def _finish_target(self, why: str) -> None:
        if self._target is None:
            return
        t = self._target
        self._done.append((t.kind, *self._world(t.x, t.y)))
        self._log("TARGET", f"xong {_VI[t.kind]} ({t.x},{t.y}): {why}")
        self._target, self._phase, self._tries, self._built_here = None, "", 0, False
        self._menu_blocked, self._menu_moved = 0, False

    def _is_done(self, t: Target) -> bool:
        wx, wy = self._world(t.x, t.y)
        return any(k == t.kind and abs(wx - x) < 24 and abs(wy - y) < 20 for k, x, y in self._done)

    def _wanted(self, t: Target) -> bool:
        if t.kind == TargetKind.PLOT and self._full_plots >= 2:
            return False                             # cac o con lai cung se bao da dat toi da
        if t.kind == TargetKind.CLEAR and self._clear_lost:
            return False                             # quan chua du manh
        return not self._is_done(t)

    def _track(self, img: np.ndarray) -> None:
        """Camera co the bi game dua di (mo cong trinh, danh xong): do lai vi tri."""
        if self._ref is not None:
            shift = measure_shift(self._ref, img)
            if shift and (abs(shift[0]) > 3 or abs(shift[1]) > 3):
                self._pos = (self._pos[0] - shift[0], self._pos[1] - shift[1])
                if self._target is not None:
                    t = self._target
                    self._target = Target(t.kind, t.x + shift[0], t.y + shift[1], t.score)
        self._ref = img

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
            self._done, self._hints, self._hinted = [], [], []
        self._track(img)
        if self._target is not None and self._work_on_target(img):
            return
        targets = [t for t in find_targets(img) if self._wanted(t)]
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
        if not self._next_view(img):
            self._closing = True
            self._tap(ce.find_build_team_icon(img, .66), "Doi ngu xay dung")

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
                if not any(o.kind == t.kind and abs(o.x - t.x) < 16 and abs(o.y - t.y) < 16 for o in find_targets(img)):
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
                self._target = t = Target(t.kind, round(t.x + old[0] - self._pos[0]),
                                          round(t.y + old[1] - self._pos[1]), t.score)
                self._tries = 0
                return True
        menu = self._upgrade_menu(img)
        if menu:
            self._tries = 0
            self._tap(menu, "Nang cap (menu cong trinh)")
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
            for t in find_targets(img, reachable=False):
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
        dx, dy = max(-200, min(200, dx)), max(-240, min(240, dy))
        for nudge in (0, 34):                        # diem dau trung bieu tuong thi game nuot thao tac keo
            if dx:
                x0, y0 = (.83 * w if dx > 0 else .28 * w), .47 * h + nudge
            else:
                x0, y0 = .55 * w - nudge, (.74 * h if dy > 0 else .40 * h)
            self._log("PAN", f"({dx:.0f},{dy:.0f}) tu ({x0:.0f},{y0:.0f})")
            if self.config.dry_run:
                return None
            self.adapter.swipe(round(x0), round(y0), round(x0 - dx), round(y0 - dy), 700)
            self._wait(self.config.settle_s)
            after = self.adapter.capture()
            shift = measure_shift(before, after) if after is not None else None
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
