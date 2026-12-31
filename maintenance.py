"""maintenance.py - Man hinh "May chu dang bao tri, vui long thu lai sau!" cua game.

Hien khi vua mo game: mot dong chu, dong ho dem lui HH:MM:SS va nut "Thoat game". Khong co gi de lam ngoai cho.
Bo doc chu cua Windows doc duoc dong chu nhung bo qua dong ho, nen dong ho duoc so mau tung chu so.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List, Optional, Tuple

import cv2
import numpy as np

from screen_text import read_text

_SHEET = os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns", "Shared", "maintenance_digits.png")
_CELL_W, _CELL_H = 18, 27                    # one digit on a screen 400 wide
_INK = 140
_digits: List[np.ndarray] = []


@dataclass(frozen=True)
class Maintenance:
    left_s: Optional[int]                    # None: the countdown could not be read
    exit_button: Optional[Tuple[int, int]]


def read_maintenance(img) -> Optional[Maintenance]:
    """None when the picture is another screen."""
    if img is None or getattr(img, "ndim", 0) != 3 or min(img.shape[:2]) < 100:
        return None
    message = read_text(img, (0, .30, 1, .55)).find("may chu dang bao tri", threshold=.8)
    if message is None:
        return None
    button = read_text(img, (.1, .50, .9, .80)).find("thoat game", threshold=.75)
    return Maintenance(_read_clock(img, message.box[3]), button.center if button else None)


def _read_clock(img: np.ndarray, below: float) -> Optional[int]:
    """The countdown under the message. One uncertain digit and nothing is reported."""
    if not _digits:
        sheet = cv2.imread(_SHEET, cv2.IMREAD_GRAYSCALE)
        if sheet is None:
            raise FileNotFoundError(_SHEET)
        _digits.extend(np.hsplit(sheet, 10))
    h, w = img.shape[:2]
    part = cv2.cvtColor(img[int(below):int(below + .14 * w)], cv2.COLOR_BGR2GRAY)
    if part.size == 0:
        return None
    if w != 400:
        part = cv2.resize(part, (400, max(1, round(part.shape[0] * 400 / w))), interpolation=cv2.INTER_AREA)
    count, _, boxes, _ = cv2.connectedComponentsWithStats((part > _INK).astype(np.uint8), connectivity=8)
    glyphs = sorted((x, y, bw, bh) for x, y, bw, bh, _ in boxes[1:count] if bh >= 22 and bw >= 8)
    if len(glyphs) != 6 or max(g[1] for g in glyphs) - min(g[1] for g in glyphs) > 3:
        return None
    value = []
    for x, y, bw, bh in glyphs:
        if bh > 32 or bw > 24:
            return None
        cell = _cell(part, x, y, bw, bh, margin=2)
        scores = [float(cv2.matchTemplate(cell, digit, cv2.TM_CCOEFF_NORMED).max()) for digit in _digits]
        first, second = sorted(scores)[:-3:-1]
        if first < .85 or first - second < .04:
            return None
        value.append(scores.index(first))
    hours, minutes, seconds = (value[i] * 10 + value[i + 1] for i in (0, 2, 4))
    return hours * 3600 + minutes * 60 + seconds if minutes < 60 and seconds < 60 else None


def _cell(part: np.ndarray, x: int, y: int, bw: int, bh: int, margin: int = 0) -> np.ndarray:
    """A digit in the middle of its cell; the narrow 1 keeps its width."""
    out = np.zeros((_CELL_H + 2 * margin, _CELL_W + 2 * margin), np.uint8)
    glyph = part[y:y + bh, x:x + bw]
    if bh > _CELL_H or bw > _CELL_W:
        scale = min(_CELL_H / bh, _CELL_W / bw)
        glyph = cv2.resize(glyph, (max(1, int(bw * scale)), max(1, int(bh * scale))), interpolation=cv2.INTER_AREA)
    gh, gw = glyph.shape
    top, left = (out.shape[0] - gh) // 2, (out.shape[1] - gw) // 2
    out[top:top + gh, left:left + gw] = glyph
    return out
