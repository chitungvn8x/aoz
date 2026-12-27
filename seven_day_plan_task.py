"""seven_day_plan_task - nhan qua Ke Hoach 7 Ngay cua tai khoan moi.

Su kien chi ton tai 7 ngay dau. Bieu tuong "7" ben phai co hop qua do thi vao, nhan moi muc co nut Nhan mau xanh la,
theo nut noi "Di linh thuong" toi muc con lai, roi qua cac ngay khac co cham do. Khong con gi de nhan thi ra ngay.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set, Tuple

import cv2
import numpy as np

import city_expansion_task as ce
from city_development_task import _peaks
from city_expansion_task import CityExpansionResult, CityExpansionTask, Counts, Screen, _Stop
from revival_plan_task import Point, _boxes, _hsv, red_pixels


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


@dataclass
class SevenDayPlanConfig:
    max_runtime_s: float = 420.0
    battle_timeout_s: float = 60.0
    settle_s: float = 1.4
    poll_s: float = 1.0
    max_same_screen: int = 6
    accept_protection_loss: bool = False
    dry_run: bool = False


class SevenDayPlanTask(CityExpansionTask):
    def __init__(self, adapter=None, config: Optional[SevenDayPlanConfig] = None, **kwargs):
        super().__init__(adapter, config or SevenDayPlanConfig(), **kwargs)
        self.stats = Counts(claims=0, days=0)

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

    def status(self) -> Dict[str, Any]:
        return {**super().status(), "task_key": "seven_day_plan_task"}

    def _signature(self, screen):
        return screen, tuple(self.stats.values()), self._moves, self._visited

    def _handlers(self):
        away = lambda i, t: self._esc("khong thuoc task nay")       # noqa: E731
        return {**super()._handlers(), Screen.EVENT: self._on_event, Screen.RESCUE_PLAN: away, Screen.FORMATION: away,
                Screen.UPGRADE: away, Screen.SPEEDUP: away, Screen.BUILD_TEAM: away, Screen.CHEST: away,
                Screen.CONQUER: away, Screen.BATTLE_WON: away, Screen.WASTE_CONFIRM: away}

    def _on_city(self, img, text) -> None:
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
        super()._on_event(img, text)
