"""vehicle_count - Thanh pho co may xe? Doc o menu nhanh ben trai, muc "Doi ngu hanh quan" (nguoi dung chon 01/01/2027).

Xe da mo: the nen vang nau. Xe chua mo ("Xuong xe", "VIP7"): ca the mau xam. Hang dau co 3 the, hien ngay khong can cuon.
"""
from __future__ import annotations

import os
import time
from typing import Callable, Optional

import cv2
import numpy as np

ROW = 3                                  # so the xe thay duoc; du ca 3 nghia la "tu 3 xe tro len"
_CARDS_X = 53, 138, 224                  # tam ba the, anh rong 400
_TOP, _BOTTOM, _HALF = 38, 100, 34       # than the, tinh tu mep tren bieu tuong xe cua tieu de
_ICON_MIN = .75                          # 91 anh that: .85 tro len; khong co menu: .48
_OPEN, _LOCKED, _BRIGHT = 55, 25, 80     # do bao hoa that: da mo 75-83, chua mo 5-6; do sang that 109-117
_icon: list = []


def read_vehicles(img) -> Optional[int]:
    """So xe da mo trong hang dau (0-3); None khi khong thay menu hoac co the khong ro."""
    if not isinstance(img, np.ndarray) or img.ndim != 3 or img.shape[1] != 400 or img.shape[0] < 600:
        return None
    if not _icon:
        icon = cv2.imread(os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns", "Army", "marches_icon.png"))
        if icon is None:
            raise FileNotFoundError("patterns/Army/marches_icon.png")
        _icon.append(icon)
    _, score, _, (_, y) = cv2.minMaxLoc(cv2.matchTemplate(img[:, :45], _icon[0], cv2.TM_CCOEFF_NORMED))
    if score < _ICON_MIN or y + _BOTTOM > img.shape[0]:
        return None
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    count = 0
    for x in _CARDS_X:
        card = hsv[y + _TOP:y + _BOTTOM, x - _HALF:x + _HALF]
        colour, light = card[..., 1].mean(), card[..., 2].mean()
        if light < _BRIGHT or _LOCKED < colour < _OPEN:
            return None
        count += int(colour >= _OPEN)
    return count


def count_vehicles(army, sleep: Callable[[float], None] = time.sleep) -> Optional[int]:
    """Mo menu nhanh, doc hai anh giong nhau, dong menu. ``army``: army_task.ArmyTask, noi da biet mo va dong menu."""
    if not army._ensure_army_entry() or not army._open_army_menu():
        return None
    before = found = None
    try:
        for _ in range(4):
            now = read_vehicles(army._capture())
            if now and now == before:
                found = now
                break
            before = now
            sleep(.5)
    finally:
        army._close_army_menu()
    return found
