"""own_city - doc toa do va lien minh cua thanh pho minh, khong cham vao man hinh.

Toa do: vua ra ban do the gioi thi camera dung ngay thanh cua minh, nhan "Thanh pho cua toi" nam dung giua man hinh,
luc do thanh "X 540  Y 496" o duoi chinh la toa do cua thanh. Lien minh: trang Thong tin nhan vat ghi "(WAR) Ten".
Doc sai thi te hon khong doc: hai cach doc doc lap phai ra cung mot so, khac nhau thi tra ve None.
"""
from __future__ import annotations

import os
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Optional, Tuple

import cv2
import numpy as np

from screen_text import dark_on_white, fold, read_text

MAP_SIZE = 1200
_HERE = os.path.dirname(os.path.abspath(__file__))
_digits: dict = {}
# Places in the piece of the bar that is looked at, as parts of its width. The digits start at a fixed place.
_PITCH = .0425
_SLOTS = {"X": .187, "Y": .678}
_NUMBERS = ((.383, .475), (.515, .607))          # the two numbers, as parts of the screen width
# One tile to the side is 47 px on a 400 px wide frame, one up or down 33 px.
_LABEL_X, _LABEL_UP, _OFF_X, _OFF_Y = 204, 3, 20, 14


def _bar(frame: np.ndarray, half: float, x0: float, x1: float) -> np.ndarray:
    """A piece of the coordinate bar; `half` is half its height as a part of the screen width."""
    from roi_adapter import detect_viewport_insets
    h, w = frame.shape[:2]
    y = h - (detect_viewport_insets(frame) or (0, 0))[1] - .2917 * w
    return frame[max(0, round(y - half * w)):round(y + half * w), round(x0 * w):round(x1 * w)]


def _glyphs(frame: np.ndarray):
    """White shapes of the coordinate bar, left to right: [(middle 0..1, picture 12x18)]."""
    bar = _bar(frame, .02, .355, .625)
    if bar.shape[0] < 12:
        return []
    k = 2160 / frame.shape[1]
    # only pure white: names of cities lie right behind the bar now and then
    white = cv2.resize(bar.min(axis=2), None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC).astype(np.float32)
    peak = float(np.percentile(white, 99.5))
    if peak < 175:
        return []
    white = np.clip((white - .5 * peak) * 255 / (.45 * peak), 0, 255).astype(np.uint8)
    count, _, stats, _ = cv2.connectedComponentsWithStats((white > 90).astype(np.uint8), connectivity=8)
    h, out = white.shape[0], []
    pitch = _PITCH * white.shape[1]
    for x, y0, bw, bh, area in stats[1:count]:
        if not (.3 * h < bh < .62 * h and bw < 4.4 * pitch and abs(y0 + bh / 2 - h / 2) < .16 * h and area > 30):
            continue
        parts = max(1, round(bw / pitch))               # on small screens neighbours touch
        for i in range(parts):
            left, right = round(x + bw * i / parts), round(x + bw * (i + 1) / parts)
            width = min(12, max(2, round((right - left) * 18 / bh)))
            canvas, edge = np.zeros((18, 12), np.float32), (12 - width) // 2
            canvas[:, edge:edge + width] = cv2.resize(white[y0:y0 + bh, left:right].astype(np.float32), (width, 18),
                                                      interpolation=cv2.INTER_AREA)
            out.append(((left + right) / 2 / white.shape[1], (canvas - canvas.mean()) / (canvas.std() + 1e-6)))
    return sorted(out, key=lambda g: g[0])


def coords_by_shape(frame: np.ndarray) -> Optional[Tuple[int, int]]:
    """The coordinate bar compared with stored digits; now and then takes a 4 for a 1."""
    if not _digits:
        _digits.update(np.load(os.path.join(_HERE, "patterns", "WorldMap", "bar_glyphs.npz")))
    read: dict = {}                                     # (letter, slot) -> digit; slot -1 is the letter itself
    for place, glyph in _glyphs(frame):
        for letter, start in _SLOTS.items():
            slot = round((place - start) / _PITCH)
            if slot not in (0, 1, 2, 3) or abs(place - start - slot * _PITCH) > .014:
                if abs(place - start + .1035) > .014:
                    continue                            # a piece of something behind the bar
                slot = -1
            scores = {k: float((v * glyph[None]).mean(axis=(1, 2)).max()) for k, v in _digits.items()}
            best = max(scores, key=scores.get)
            if slot == -1:
                if best == letter and scores[best] > .7:
                    read[letter, -1] = best
            elif best.isdigit() and scores[best] >= .72:
                read[letter, slot] = best
            elif slot < 3:
                return None                             # an unreadable digit
    if not any((letter, -1) in read for letter in _SLOTS):
        return None
    numbers = []
    for letter in _SLOTS:
        slots = sorted(slot for name, slot in read if name == letter and slot >= 0)
        if not slots or slots != list(range(len(slots))):
            return None                                 # one was lost
        numbers.append(int("".join(read[letter, slot] for slot in slots)))
    return numbers[0], numbers[1]


def coords_by_ocr(frame: np.ndarray, reader) -> Optional[Tuple[int, int]]:
    """The same bar read by EasyOCR; now and then adds or loses a digit."""
    numbers = []
    for x0, x1 in _NUMBERS:
        gray = cv2.resize(_bar(frame, .028, x0, x1).min(axis=2), None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        gray = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX)
        text = "".join(str(t) for t in reader.readtext(gray, allowlist="0123456789", detail=0))
        if not re.fullmatch(r"\d{1,4}", text):
            return None
        numbers.append(int(text))
    return numbers[0], numbers[1]


def _reader():
    from gather_scheduler import get_easyocr_reader
    return get_easyocr_reader()


def read_coords(frame, reader=None) -> Optional[Tuple[int, int]]:
    """What the coordinate bar says; None unless both ways of reading agree. Best on the unscaled screenshot."""
    if not isinstance(frame, np.ndarray) or frame.ndim != 3 or frame.shape[0] < 1.9 * frame.shape[1]:
        return None
    found = coords_by_shape(frame)
    if found is None or max(found) > MAP_SIZE:
        return None
    reader = reader or _reader()
    return found if reader is not None and coords_by_ocr(frame, reader) == found else None


def over_own_city(img) -> bool:
    """The label of the own city stands in the middle of the screen, so the camera is exactly on it (400 px frame)."""
    from roi_adapter import get_viewport_insets
    if not isinstance(img, np.ndarray) or img.ndim != 3 or img.shape[1] != 400:
        return False
    h = img.shape[0]
    top, bottom = get_viewport_insets(h)
    middle = (top + h - bottom) / 2
    inverted = dark_on_white(img)
    for picture, scale in ((img, 3), (inverted, 3), (img, 4), (inverted, 4)):
        for line, (x0, y0, x1, y1) in read_text(picture, (.25, .43, .75, .60), scale).line_texts():
            words = re.sub(r"^[\dIlO\W]+\s+", "", line.strip())
            if SequenceMatcher(None, "thanhphocuatoi", fold(words)).ratio() >= .7:
                return abs((x0 + x1) / 2 - _LABEL_X) <= _OFF_X and abs((y0 + y1) / 2 - middle + _LABEL_UP) <= _OFF_Y
    return False


def _plain(text) -> str:
    return re.sub(r"\W+", "", str(text).casefold(), flags=re.UNICODE)


def alliance_in(text: str, name: str) -> Optional[str]:
    """'(WAR) Safari' -> 'WAR', 'Safari' -> '' (no alliance), anything else -> None."""
    name = _plain(name)
    if not name:
        return None
    if _plain(text) == name and not re.search(r"[(\[{)\]}]", text):
        return ""
    hit = re.match(r"^\W*[(\[{]\s*([^\s()\[\]{}]{2,5})\s*[)\]}]\s*(.+)$", text.strip())
    return hit.group(1) if hit and _plain(hit.group(2)) == name else None


def same_alliance(a: str, b: str) -> bool:
    """The digit 0 and the letter O differ by one pixel on the phones' pictures, so they count as the same."""
    return a.replace("0", "O") == b.replace("0", "O")


def read_alliance(frame, rows, name: str, reader=None) -> Optional[str]:
    """Alliance on the player page; `rows` = EasyOCR result of the 400 px page (finds the line with the name).

    '' = the city is in no alliance, None = not readable. `frame` is the unscaled screenshot of the same page.
    """
    if not isinstance(frame, np.ndarray) or frame.ndim != 3:
        return None
    wanted = _plain(name)
    line = next((box for box, text, _ in rows if wanted and _plain(text).endswith(wanted)), None)
    if line is None:                                    # the small letters were misread: the line above "ID nguoi su dung"
        below = next((box for box, text, _ in rows if re.match(r"\W*id\s*ng", _no_marks(text))), None)
        if below is None:
            return None
        line = [(x, y - 20) for x, y in below]
    k = frame.shape[1] / 400
    y = (min(p[1] for p in line) + max(p[1] for p in line)) / 2
    piece = frame[max(0, round((y - 11) * k)):round((y + 11) * k), round(122 * k):round(322 * k)]
    if piece.size == 0:
        return None
    reader = reader or _reader()
    if reader is None:
        return None
    seen = []
    for scale in (2, 3):
        found = reader.readtext(cv2.resize(piece, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC))
        seen.append(alliance_in(" ".join(str(t) for _, t, _ in sorted(found, key=lambda r: r[0][0][0])), name))
    return seen[0] if seen[0] == seen[1] else None


def _no_marks(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", text.lower().replace("đ", "d")) if unicodedata.category(c) != "Mn")
