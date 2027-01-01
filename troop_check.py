"""troop_check - Du quan cho cac xe chua? Doc o Xuong xe (nguoi dung quay man hinh cach tinh ngay 28/12/2026).

Xuong xe -> "Dao quan xuat chinh" -> trang "Quan ly quan doi": Tong quan so, Doi ngu hanh quan x / N xe.
Bam doi hinh 1 -> trang "Thiet lap doi hinh": MAU SO goc tren trai la suc chua mot xe.
Du quan = tong quan so >= so xe x suc chua. Chi bam dung ba cho tren roi ESC ra, khong bao gio bam Luu / khoi lap.
"""
from __future__ import annotations

import os
import re
import time
from collections import Counter
from enum import Enum
from typing import Callable, Optional, Tuple

import cv2
import numpy as np

from daily_job import DailyJob, Stopped, add_failure, close_advert, failed_enough, on_home
from elite_monster import Point
from screen_text import ScreenText, dark_on_white, read_text
from soldier_promotion import _find, find_gate

_HERE = os.path.dirname(os.path.abspath(__file__))
RECHECK_S = 7 * 86400.0
MAX_FLEETS = 10
GARAGE_FROM_GATE = -155, -144            # vi tri tuong doi giong nhau tren S10+ va Note10+


class TroopLedger:
    """So quan da doc cua mot tai khoan (FarmAccount.troop_check) va khi nao phai doc lai.

    Du quan: 7 ngay sau, hoac khi Xuong xe nang cap xong. Chua du: ngay sau khi thu linh.
    ``confirmed``: ten thanh pho tren man hinh dung la tai khoan nay; chua chac thi khong doc, khong ghi.
    """

    def __init__(self, storage, account_id: str, confirmed: Callable[[], bool] = lambda: True,
                 clock: Callable[[], float] = time.time):
        self._storage, self._account_id, self._confirmed, self._clock = storage, account_id, confirmed, clock

    def data(self) -> dict:
        account = self._storage.get_account(self._account_id)
        return dict(getattr(account, "troop_check", None) or {})

    def _write(self, data: dict) -> None:
        account = self._storage.get_account(self._account_id)
        if account is not None:
            account.troop_check = data
            self._storage.save_account(account)

    def enough(self) -> bool:
        data = self.data()
        return bool(data.get("at")) and data["total"] >= data["fleets"] * data["capacity"]

    def is_due(self, collected: int = 0) -> bool:
        data, now = self.data(), self._clock()
        if not self._confirmed() or failed_enough(data, now):
            return False
        if not data.get("at") or not 0 <= now - data["at"] < RECHECK_S:
            return True
        recheck = data.get("recheck_at")
        return bool(recheck and recheck <= now) or (collected > 0 and not self.enough())

    def save(self, total: int, fleets: int, capacity: int) -> None:
        if not self._confirmed():
            return
        now, data = self._clock(), {"total": total, "fleets": fleets, "capacity": capacity}
        later = self.data().get("recheck_at")
        if later and later > now:                        # Xuong xe van dang nang cap
            data["recheck_at"] = later
        self._write({**data, "at": now})

    def note_failure(self) -> None:
        self._write(add_failure(self.data(), self._clock()))

    def garage_upgraded(self, done_at: Optional[float] = None) -> None:
        """Bot vua nang cap Xuong xe: suc chua doi khi xay xong."""
        self._write({**self.data(), "recheck_at": max(done_at or 0.0, self._clock())})


class Page(str, Enum):
    TROOPS = "TROOPS"            # Quan ly quan doi
    FORMATION = "FORMATION"      # Thiet lap doi hinh
    RING = "RING"
    HOME = "HOME"
    UNKNOWN = "UNKNOWN"


def classify(img: np.ndarray, text: ScreenText) -> Page:
    if text.find("quan ly quan doi", (.25, 0, .75, .06), .72):
        return Page.TROOPS
    if text.find("thiet lap doi hinh", (.25, 0, .75, .06), .72):
        return Page.FORMATION
    if not on_home(text):
        return Page.UNKNOWN
    return Page.RING if find_ring_button(img) else Page.HOME


def find_ring_button(img: np.ndarray) -> Optional[Point]:
    """Nut "Dao quan xuat chinh" cua vong menu."""
    return _find(img, ("ring_troops",), .72)


_GARAGE: list = []


def find_garage(img: np.ndarray) -> Optional[Point]:
    """Xuong xe. Anh that: co >= .54 (ban dem thap nhat), khong co <= .46; khong thay thi suy tu cong Quan ly bo doi."""
    if not _GARAGE:
        for name in ("building_garage.png", "building_garage_v2.png"):
            template = cv2.imread(os.path.join(_HERE, "screenshots", "building_upgrade", name))
            if template is None:
                raise FileNotFoundError(name)
            _GARAGE.append(template)
    h, w = img.shape[:2]
    top = int(.12 * h)
    area, best, spot = img[top:int(.88 * h)], .5, None
    for template in _GARAGE:
        for scale in (.85, .92, 1.0, 1.2, 1.3):      # thanh pho duoi Lv.13: game ve xuong xe to hon (1/1, .61-.83)
            t = cv2.resize(template, None, fx=scale, fy=scale)
            _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED))
            if score >= best:
                best, spot = score, (x + t.shape[1] // 2, y + t.shape[0] // 2 + top)
    if spot is None:
        gate = find_gate(img)
        spot = gate and (gate[0] + GARAGE_FROM_GATE[0], gate[1] + GARAGE_FROM_GATE[1])
    return spot if spot and .08 * w < spot[0] < .9 * w and .25 * h < spot[1] < .77 * h else None


def _agreed(img: np.ndarray, box, pattern: str) -> Optional[Tuple[str, ...]]:
    """Doc mot o nho theo toi da 18 cach, dung khi 5 cach ra cung ket qua; cach ra khac khong duoc qua mot phan tu.

    Mot cach doc rieng le sai toi 4% va hay bo trong, nen phai bo phieu.
    """
    h, w = img.shape[:2]
    cell = img[round(box[1] * h):round(box[3] * h), round(box[0] * w):round(box[2] * w)]
    seen: Counter = Counter()
    for floor, gain in ((90, 2.0), (70, 1.6), (60, 1.4)):
        clear = dark_on_white(cell, floor, gain)
        framed = cv2.copyMakeBorder(clear, 14, 14, 20, 20, cv2.BORDER_CONSTANT, value=(255, 255, 255))
        for picture, scale in ((framed, 2.5), (framed, 3), (framed, 3.5), (framed, 4), (clear, 3), (clear, 3.5)):
            line = "".join(t for t, _ in read_text(picture, None, scale).line_texts())
            m = re.fullmatch(pattern, line.replace(" ", "").replace("O", "0").replace("o", "0"))
            if m:
                seen[tuple(re.sub(r"\D", "", g) for g in m.groups())] += 1
                if max(seen.values()) >= 5:
                    break
        if seen and max(seen.values()) >= 5:
            break
    if not seen:
        return None
    best, votes = seen.most_common(1)[0]
    return best if votes >= 3 and 4 * (sum(seen.values()) - votes) <= votes else None


def read_troops(img: np.ndarray, text: ScreenText) -> Optional[Tuple[int, int]]:
    """(tong quan so, so xe) tren trang Quan ly quan doi; None khi khong chac."""
    label = text.find("tong quan so", (0, .1, .35, .25), .7)
    if label is None:
        return None
    h = img.shape[0]
    y0, y1 = label.center[1] / h - .015, label.center[1] / h + .015
    total = _agreed(img, (.27, y0, .5, y1), r"(\d{1,3}(?:[.,]\d{3})*)")
    fleets = _agreed(img, (.775, y0, .99, y1), r"(\d{1,2})/(\d{1,2})")
    if not total or not fleets:
        return None
    out, limit = int(fleets[0]), int(fleets[1])
    return (int(total[0]), limit) if out <= limit and 1 <= limit <= MAX_FLEETS else None


# "113697 / 113697" goc tren trai trang doi hinh (co hoac khong co khoang trong quanh dau /). Windows OCR hay sot so
# kieu 111197, nen so mau tung chu so voi patterns/Gather/fill_digits.png (0-9 va /, moi mau rong 25).
# Don vi px cua anh rong 400, tinh tu duoi vien den, phong to 4 lan.
_FILL_X, _FILL_Y, _FILL_W, _FILL_H, _FILL_SCALE = 60, 42, 110, 22, 4
_FILL_STEP, _FILL_GLYPHS = 25, "0123456789/"
_FILL_MIN, _FILL_LEAD = 0.80, 0.05


def read_fleet_fill(img) -> Optional[Tuple[int, int]]:
    """(quan tren xe, suc chua) tu dau trang doi hinh; None khi khong chac."""
    if not isinstance(img, np.ndarray) or img.ndim != 3 or img.shape[1] != 400:
        return None
    lit = np.flatnonzero(img[:img.shape[0] // 4].mean(axis=(1, 2)) > 8)
    sheet = cv2.imread(os.path.join(_HERE, "patterns", "Gather", "fill_digits.png"), cv2.IMREAD_GRAYSCALE)
    if not len(lit) or sheet is None:
        return None
    y = int(lit[0]) + _FILL_Y
    area = img[y:y + _FILL_H, _FILL_X:_FILL_X + _FILL_W].max(axis=2)
    if area.shape != (_FILL_H, _FILL_W):
        return None
    area = cv2.resize(area, None, fx=_FILL_SCALE, fy=_FILL_SCALE, interpolation=cv2.INTER_CUBIC)[20:66]
    scores = np.array([cv2.matchTemplate(area, sheet[:, i * _FILL_STEP:(i + 1) * _FILL_STEP], cv2.TM_CCOEFF_NORMED).max(axis=0)
                       for i in range(len(_FILL_GLYPHS))])           # [chu, x]
    best, glyphs = scores.max(axis=0).copy(), []
    while best.max() >= _FILL_MIN:
        x = int(best.argmax())
        ranked = np.sort(scores[:, max(0, x - 4):x + 5].max(axis=1))
        if ranked[-1] - ranked[-2] < _FILL_LEAD:
            return None
        glyphs.append((x, _FILL_GLYPHS[int(scores[:, x].argmax())]))
        best[max(0, x - _FILL_STEP + 5):x + _FILL_STEP - 4] = 0
    glyphs.sort()
    for (x0, g0), (x1, g1) in zip(glyphs, glyphs[1:]):               # trong mot so, cac chu so cach deu nhau
        if "/" not in (g0, g1) and x1 - x0 > _FILL_STEP + 4 or x1 - x0 > 45:
            return None
    match = re.fullmatch(r"(0|[1-9]\d{0,6})/([1-9]\d{2,6})", "".join(g for _, g in glyphs))
    if not match or int(match[1]) > int(match[2]):
        return None
    first, last = glyphs[0][0], glyphs[-1][0] + _FILL_STEP
    for side in (area[4:42, max(0, first - _FILL_STEP):max(0, first - 4)], area[4:42, last + 4:last + _FILL_STEP]):
        if side.size and side.max() >= 150:                          # con net sang ma khong nhan ra: sot chu so
            return None
    return int(match[1]), int(match[2])


class _Failed(Exception):
    pass


class TroopCheck(DailyJob):
    TAG = "TroopCheck"
    LOG_FOLDER = "troop_check"

    def __init__(self, adapter, ledger: TroopLedger, go_to_garage: Callable[[], object], max_runtime_s: float = 120.0,
                 clock: Callable[[], float] = time.monotonic, **kwargs):
        super().__init__(adapter, max_runtime_s=max_runtime_s, **kwargs)
        self.ledger, self.go_to_garage, self.clock = ledger, go_to_garage, clock
        self._deadline = 0.0
        self._img = None

    def run(self) -> bool:
        """True khi doc duoc va da ghi so moi. Bat dau va ket thuc trong thanh pho."""
        self._deadline = self.clock() + self.max_runtime_s
        done = False
        try:
            self.go_to_garage()
            self._open_troops()
            total, fleets = self._twice(Page.TROOPS, read_troops)
            self._open_formation()
            capacity = self._twice(Page.FORMATION, lambda img, text: (read_fleet_fill(img) or (0, None))[1])
            self.ledger.save(total, fleets, capacity)
            done = True
            self._log(f"Tong quan {total}, {fleets} xe x {capacity} = {fleets * capacity}: "
                      f"{'DU' if total >= fleets * capacity else 'CHUA DU'}")
        except _Failed as failed:
            self._log(f"Khong doc duoc: {failed}")
            self._save(self._img, "failed")
            self.ledger.note_failure()
        except Stopped:
            return False
        try:
            self._leave()
        except Stopped:
            pass
        return done

    def _see(self):
        self._check_stop()
        if self.clock() > self._deadline:
            raise _Failed("het thoi gian")
        img, text = self._look()
        if img is None:
            return None, text, Page.UNKNOWN
        self._img = img
        return img, text, classify(img, text)

    def _open_troops(self) -> None:
        taps = unknown = 0
        for _ in range(16):
            img, text, page = self._see()
            if page == Page.TROOPS:
                return
            if page == Page.RING:
                self._tap(find_ring_button(img), "Dao quan xuat chinh")
            elif page == Page.HOME:
                garage = find_garage(img)
                if garage and taps < 3:
                    taps += 1
                    self._tap(garage, "Xuong xe")
                    continue
                if taps >= 3:
                    raise _Failed("bam Xuong xe khong ra vong menu")
            else:
                unknown += 1
                if unknown % 3 == 0:
                    close_advert(self, img)
            self._wait(.8)
        raise _Failed("khong toi duoc trang Quan ly quan doi")

    def _open_formation(self) -> None:
        for _ in range(8):
            img, text, page = self._see()
            if page == Page.FORMATION:
                return
            if page == Page.TROOPS and _ % 3 == 0:
                label = text.find("thiet lap doi hinh", (.25, .6, .75, .9), .7)
                if label:
                    self._tap((int(.0975 * img.shape[1]), label.center[1] + 40), "doi hinh 1")
                    continue
            self._wait(.8)
        raise _Failed("khong mo duoc doi hinh 1")

    def _twice(self, want: Page, read):
        """Hai anh lien tiep phai ra cung so."""
        before = None
        for _ in range(7):
            img, text, page = self._see()
            value = read(img, text) if page == want else None
            if value is not None and value == before:
                return value
            before = value
            self._wait(.6)
        raise _Failed(f"khong doc ro so tren trang {want.value}")

    def _leave(self) -> None:
        unknown = home = 0
        for _ in range(10):
            self._check_stop()
            img, text = self._look()
            page = classify(img, text) if text else Page.UNKNOWN
            if page in (Page.TROOPS, Page.FORMATION):
                self._esc(f"roi trang {page.value}")
                home = 0
            elif page == Page.HOME:
                home += 1
                if home >= 2:
                    return
                self._wait(.6)
            elif page == Page.RING:
                garage = find_garage(img)
                if garage:
                    self._tap(garage, "dong vong menu")
                else:
                    self._wait(1.0)
            else:
                unknown += 1
                if unknown >= 4:
                    return                           # de bo phuc hoi cua App xu ly
                self._wait(1.0)
