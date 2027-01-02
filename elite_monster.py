"""elite_monster - danh quai sieu cap (Lien minh > Khieu chien Zombie sieu cap), 2 luot moi ngay.

Chay truoc phan danh quai thuong cua monster_task khi nguoi dung bat nut check. Tran nay khong ton the luc va
khong can xe trong. So luot con lai luon doc tu nut "Chien dau n/2" cua game; chi bam danh khi doc ro so luot.
"""
from __future__ import annotations

import logging
import os
import re
import time
from dataclasses import dataclass
from enum import Enum
from typing import Callable, Optional, Tuple

import cv2
import numpy as np

from roi_adapter import get_viewport_insets
from screen_text import ScreenText, read_text

logger = logging.getLogger(__name__)
_HERE = os.path.dirname(os.path.abspath(__file__))
Point = Tuple[int, int]

RESET_HOUR_VN = 7            # game tra luot moi luc 07:00 gio Viet Nam (nguoi dung xac nhan 2026-12-24)


def game_day(now: Optional[float] = None) -> str:
    """Ngay cua game: doi luc 07:00 gio Viet Nam (UTC+7), khong phu thuoc mui gio cua may tinh."""
    shift = (7 - RESET_HOUR_VN) * 3600
    return time.strftime("%Y-%m-%d", time.gmtime((time.time() if now is None else now) + shift))


class EliteLedger:
    """Nho tai khoan nao da danh xong trong ngay; luu trong kho cua App nen mo lai App van con."""

    PREFIX = "elite_monster_done:"

    def __init__(self, storage, account_id: str, clock: Callable[[], float] = time.time):
        self._storage, self._key, self._clock = storage, f"{self.PREFIX}{account_id}", clock

    def is_done(self) -> bool:
        return self._storage.load_raw_setting(self._key) == game_day(self._clock())

    def mark_done(self) -> None:
        self._storage.save_raw_setting(self._key, game_day(self._clock()))


class Page(str, Enum):
    MAP = "MAP"
    ALLIANCE = "ALLIANCE"
    CHALLENGE = "CHALLENGE"
    FORMATION = "FORMATION"
    BATTLE = "BATTLE"
    SKIP_CONFIRM = "SKIP_CONFIRM"
    REWARD = "REWARD"
    UNKNOWN = "UNKNOWN"


def classify(text: ScreenText) -> Page:
    """Popup nam tren cung duoc xet truoc."""
    f = text.find
    if f("chac chan bo qua chien dau", (0, .40, 1, .60), .7):
        return Page.SKIP_CONFIRM
    if f("phan thuong chien dau", (.2, .30, .8, .50), .7):
        return Page.REWARD
    if f("khieu chien zombie sieu cap", (.2, 0, .8, .06), .75):
        return Page.CHALLENGE
    # Tieu de man xuat quan va man tran la ten quai, moi con mot khac: chi nhan theo phan co dinh.
    if f("quan doi cua ta", (0, .08, .4, .20), .7):
        return Page.BATTLE
    if f("tat ca", (.05, .10, .35, .20), .75):
        return Page.FORMATION
    if f("lien minh", (.35, 0, .65, .06), .75):
        return Page.ALLIANCE
    if f("lien minh", (.6, .95, .95, 1), .7):
        return Page.MAP
    return Page.UNKNOWN


NO_ALLIANCE = "Tài khoản chưa có liên minh"


def without_alliance(text: ScreenText) -> bool:
    """Trang danh sach lien minh de xin vao (co the bi bang gioi thieu "Lan dau gia nhap" che).

    Khong nhan theo nut "Tao lien minh": trang lien minh that co "Thanh vien / Quan ly lien minh" doc gan giong.
    """
    return bool(text.find("gia nhap nhanh", (.5, .90, 1, 1), .8)
                or text.find("lan dau gia nhap lien minh co the", (.2, .3, 1, .5), .75))


def on_home(text: ScreenText) -> bool:
    """Thanh pho hoac ban do: thanh menu duoi con hien 'Lien minh'."""
    return text.find("lien minh", (.6, .95, .95, 1), .7) is not None


def _colored(img: np.ndarray, center: Point) -> bool:
    """Nut bam duoc co mau; het luot thi nut mau xam."""
    x, y = center
    patch = img[max(0, y - 10):y + 10, max(0, x - 50):x + 50]
    return patch.size > 0 and float(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)[..., 1].mean()) >= 60


def read_attempts(img: np.ndarray, text: ScreenText) -> Tuple[Optional[int], Optional[Point]]:
    """(so luot con lai, tam nut Chien dau); None khi khong doc ro hoac so va mau nut mau thuan nhau."""
    for source in (text, None, None):
        source = source or read_text(img, (.2, .28, .8, .42), 4)
        for line, box in source.line_texts():
            m = re.search(r"(\d)\s*/\s*(\d)\s*$", line)
            if m is None or not source.find("chien dau", (.3, .28, .7, .42), .7):
                continue
            center = round((box[0] + box[2]) / 2), round((box[1] + box[3]) / 2)
            if not (.28 < center[1] / img.shape[0] < .42 and .3 < center[0] / img.shape[1] < .7):
                continue
            left, total = int(m.group(1)), int(m.group(2))
            if left <= total and (left > 0) == _colored(img, center):
                return left, center
    return None, None


_SKIP_ICON: Optional[np.ndarray] = None


def find_skip(img: np.ndarray, threshold: float = .75) -> Optional[Point]:
    """Nut >| (bo qua tran) ben phai, phia tren."""
    global _SKIP_ICON
    if _SKIP_ICON is None:
        _SKIP_ICON = cv2.imread(os.path.join(_HERE, "patterns", "EliteMonster", "icon_battle_skip.png"),
                                cv2.IMREAD_GRAYSCALE)
        if _SKIP_ICON is None:
            raise FileNotFoundError("patterns/EliteMonster/icon_battle_skip.png")
    h, w = img.shape[:2]
    x0, y0 = int(.8 * w), int(.06 * h)
    area = cv2.cvtColor(img[y0:int(.35 * h), x0:], cv2.COLOR_BGR2GRAY)
    _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, _SKIP_ICON, cv2.TM_CCOEFF_NORMED))
    if score < threshold:
        return None
    return x0 + loc[0] + _SKIP_ICON.shape[1] // 2, y0 + loc[1] + _SKIP_ICON.shape[0] // 2


def find_set_out(img: np.ndarray) -> Optional[Point]:
    for scale in (3, 4, 5):
        text = read_text(img, (.62, .92, 1, 1), scale)
        hit = text.find("xuat phat", threshold=.7) or text.find("phat", threshold=.75)
        if hit and _colored(img, hit.center):
            return hit.center
    return None


def find_ok(img: np.ndarray) -> Optional[Point]:
    """Nut Duoc mau xanh la cua bang phan thuong. Tim theo mau: chu ngan nen OCR hay bo sot."""
    h, w = img.shape[:2]
    y0, y1 = int(.60 * h), int(.85 * h)
    hsv = cv2.cvtColor(img[y0:y1], cv2.COLOR_BGR2HSV)
    mask = ((hsv[..., 0] > 28) & (hsv[..., 0] < 48) & (hsv[..., 1] > 110) & (hsv[..., 2] > 60)).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 25), np.uint8))
    count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    for x, y, bw, bh, _ in stats[1:count]:
        if .25 * w < bw < .5 * w and 20 <= bh <= 50 and abs(x + bw / 2 - w / 2) < .08 * w:
            return int(x + bw // 2), int(y0 + y + bh // 2)
    return None


@dataclass
class EliteResult:
    done: bool                       # game bao 0 luot con lai
    fights: int                      # so tran da danh trong lan chay nay
    summary: str


class EliteMonster:
    TAG = "EliteMonster"
    LOG_FOLDER = "elite_monster"

    def __init__(self, adapter, screenshot_dir: Optional[str] = None, max_runtime_s: float = 180.0,
                 settle_s: float = 1.2, sleep_fn: Callable[[float], None] = time.sleep,
                 should_stop: Callable[[], bool] = lambda: False, to_map: Optional[Callable[[], object]] = None):
        self.adapter = adapter
        self.to_map = to_map
        self._cleared = 0                # so lan da dong man hinh la
        self._map_seen = False           # to_map vua xac nhan dang o ban do (nhan bang hinh, khong bang chu)
        self.screenshot_dir = screenshot_dir
        self.max_runtime_s, self.settle_s = max_runtime_s, settle_s
        self.sleep_fn, self.should_stop = sleep_fn, should_stop
        self.fights = 0
        self._top = 0                    # vien den phia tren (tai tho S10+): cat khi doc, cong lai khi bam

    def run(self) -> EliteResult:
        """Bat dau tu ban do the gioi; ket thuc co gang ve lai ban do."""
        done, summary = self._play()
        if not self.should_stop():
            self.leave()
        self._log(f"{'XONG' if done else 'CHUA XONG'}: {summary} (danh {self.fights} tran)")
        return EliteResult(done, self.fights, summary)

    # ------------------------------------------------------------------
    def _play(self) -> Tuple[bool, str]:
        deadline = time.monotonic() + self.max_runtime_s
        previous, repeats, unknown = None, 0, 0
        before: Optional[int] = None         # so luot truoc tran vua danh
        while time.monotonic() < deadline:
            if self.should_stop():
                return False, "Nguoi dung dung task"
            img, text = self._look()
            page = classify(text) if text else Page.UNKNOWN
            if page == Page.UNKNOWN:
                if text and without_alliance(text):
                    return False, NO_ALLIANCE
                unknown += 1
                if self._map_seen and before is None and img is not None and self._menu_lit(img):
                    # May farm doc sot chu "Lien minh" (28/12): bam theo vi tri, trang sau van phai doc duoc.
                    self._map_seen = False
                    h, w = img.shape[:2]
                    self._tap((int(.765 * w), int(.98 * h)), "Lien minh (theo vi tri)")
                    continue
                # Dang cho ket qua tran thi khong dong: ESC co the bo do tran.
                if unknown == 4 and before is None and self._clear_unknown():
                    unknown = 0
                    continue
                if unknown >= 12:
                    self._save(img, "unknown")
                    return False, "Gap man hinh la (co the tai khoan chua co lien minh)"
                self.sleep_fn(1.0)
                continue
            unknown, self._map_seen = 0, False
            repeats = repeats + 1 if page == previous else 0
            previous = page
            # Tran dau khong bo qua duoc van tu ket thuc, nen man hinh tran duoc cho lau hon.
            if repeats >= (60 if page == Page.BATTLE else 5):
                self._save(img, f"stuck_{page.value}")
                return False, f"Ket o man hinh {page.value}"

            if page == Page.MAP:
                self._tap(text.find("lien minh", (.6, .95, .95, 1), .7).center, "Lien minh")
            elif page == Page.ALLIANCE:
                if without_alliance(text):
                    return False, NO_ALLIANCE
                row = text.find("khieu chien zombie sieu cap", (0, .2, .9, .95), .75)
                if row is None:
                    self.sleep_fn(1.0)
                    continue
                self._tap(row.center, "Khieu chien Zombie sieu cap")
            elif page == Page.CHALLENGE:
                left, button = read_attempts(img, text)
                if left is None:
                    self.sleep_fn(1.0)
                    continue
                if before is not None and left < before:
                    self.fights += before - left
                    before = None
                self._log(f"Con {left} luot")
                if left == 0:
                    return True, "Het luot trong ngay"
                before = left
                self._tap(button, "Chien dau")
            elif page == Page.FORMATION:
                spot = find_set_out(img)
                if spot is None:
                    self.sleep_fn(1.0)
                    continue
                self._tap(spot, "Xuat phat")
            elif page == Page.BATTLE:
                spot = find_skip(img)
                if spot is None:
                    self.sleep_fn(1.0)
                    continue
                self._tap(spot, "Bo qua tran")
            elif page == Page.SKIP_CONFIRM:
                yes = text.find("xac nhan", (0, .45, .5, .65), .65)
                if yes is None:
                    self.sleep_fn(1.0)
                    continue
                self._tap(yes.center, "Xac nhan bo qua")
            elif page == Page.REWARD:
                self._close_reward(img)
        return False, "Het thoi gian"

    def _close_reward(self, img) -> None:
        ok = find_ok(img)
        if ok:
            self._tap(ok, "Duoc")
        else:
            self.sleep_fn(1.0)           # bang nay khong nhan ESC: cho hoat canh xong roi tim lai

    def leave(self) -> None:
        """ESC ve ban do. Xem man hinh truoc moi lan ESC: ESC tren ban do se mo bang Thoat game."""
        unknown = 0
        for _ in range(12):
            if self.should_stop():
                return
            img, text = self._look()
            page = classify(text) if text else Page.UNKNOWN
            if page == Page.MAP:
                return
            if page in (Page.ALLIANCE, Page.CHALLENGE, Page.FORMATION):
                self._esc(f"roi {page.value}")
            elif page == Page.REWARD:
                self._close_reward(img)
            elif page == Page.SKIP_CONFIRM:
                yes = text.find("xac nhan", (0, .45, .5, .65), .65)
                if yes:
                    self._tap(yes.center, "Xac nhan bo qua")
            elif text and without_alliance(text):
                # Bang gioi thieu che tren danh sach lien minh: moi lop mot lan ESC (log farm 02/01/2027).
                self._esc("roi trang chua co lien minh")
            elif page == Page.UNKNOWN and unknown >= 3:
                return                   # man la: de bo phuc hoi cua monster_task xu ly
            else:
                unknown += page == Page.UNKNOWN
                self.sleep_fn(1.0)

    # ------------------------------------------------------------------
    def _look(self):
        img = self.adapter.capture_game_area()
        if img is None or getattr(img, "size", 0) == 0:
            return None, None
        height = img.shape[0]
        self._top, bottom = get_viewport_insets(height)      # adapter do lai o moi lan chup
        img = img[self._top:height - bottom]
        text = read_text(img)
        if self._menu_unread(text) and self._menu_lit(img):
            # Doc ca anh hay sot chu "Lien minh" cua thanh menu (4/40 anh that): doc rieng dai menu o ti le lon hon.
            # Neu coi nham ban do la man hinh la thi mot lan ESC se mo bang Thoat game.
            for scale in (3, 4):
                strip = read_text(img, (0, .95, 1, 1), scale)
                if on_home(strip):
                    text.lines.extend(strip.lines)
                    break
        return img, text

    def _menu_unread(self, text: ScreenText) -> bool:
        return classify(text) == Page.UNKNOWN

    @staticmethod
    def _menu_lit(img) -> bool:
        """Thanh menu sang binh thuong (do duoc >= 170); bi hop thoai lam toi thi con khoang 60."""
        h, w = img.shape[:2]
        return float(np.percentile(img[int(.975 * h):, int(.7 * w):int(.84 * w)], 99)) >= 120

    def _tap(self, point: Point, why: str) -> None:
        self._log(f"TAP {tuple(point)} {why}")
        self.adapter.click(int(point[0]), int(point[1]) + self._top)
        self.sleep_fn(self.settle_s)

    def _clear_unknown(self) -> bool:
        """Man hinh la, thuong la quang cao game tu bat len: dong roi ve lai ban do (toi da 2 lan).

        Phia sau quang cao co the la thanh pho, nen dung to_map (dong bang ESC, tranh bang
        Thoat game, tu ra ban do) chu khong chi bam ESC.
        """
        if self._cleared >= 2:
            return False
        self._cleared += 1
        if self.to_map is None:
            self._esc("dong man hinh la (quang cao)")
        else:
            self._log("Man hinh la (quang cao?): dong va ve lai ban do")
            reached = self.to_map()
            self._map_seen = bool(reached[0] if isinstance(reached, tuple) else reached)
        return True

    def _esc(self, why: str) -> None:
        self._log(f"ESC {why}")
        self.adapter.send_key("{ESC}")
        self.sleep_fn(self.settle_s)

    def _save(self, img, name: str) -> None:
        if img is None:
            return
        folder = self.screenshot_dir or os.path.join(_HERE, "logs", self.LOG_FOLDER)
        try:
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, f"{time.strftime('%Y%m%d_%H%M%S')}_{name}.png")
            cv2.imwrite(path, img)
            self._log(f"Luu anh {path}")
            if not self.screenshot_dir:
                from aoz_desktop.core.debug_frames import prune_job_pictures
                prune_job_pictures(folder)
        except OSError as exc:
            self._log(f"Khong luu duoc anh: {exc}")

    def _log(self, message: str) -> None:
        logger.info("[%s] %s", self.TAG, message)
        print(f"[{self.TAG}] {message}")
