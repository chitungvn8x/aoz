"""monster_screens.py - Doc cac man danh quai: cap dang mo, the quai, dau trang doi hinh, danh sach bao cao.

Khung hinh rong 400 (do tren dien thoai that 2026-12-31). Moi so deu doc hai lan khac do phong dai,
hai lan phai khop; khong khop thi tra None va phia goi dung o ben an toan.
"""
from __future__ import annotations

import os
import re
from collections import Counter
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

import cv2
import numpy as np

from monster_auto import Report
from roi_adapter import get_viewport_insets
from screen_text import fold, read_text

Point = Tuple[int, int]
_PATTERNS = os.path.join("patterns", "Monster")
_templates: dict = {}


def _template(name: str):
    if name not in _templates:
        _templates[name] = cv2.imread(os.path.join(_PATTERNS, name))
    return _templates[name]


def _lines(img: np.ndarray, x0: float, y0: float, x1: float, y1: float, scale: float) -> List[Tuple[str, tuple]]:
    """OCR mot vung tinh bang pixel."""
    h, w = img.shape[:2]
    try:
        return read_text(img, (max(0, x0) / w, max(0, y0) / h, min(w, x1) / w, min(h, y1) / h), scale).line_texts()
    except Exception as exc:
        print(f"[MonsterScreens] Khong doc duoc chu: {exc}")
        return []


def _twice(read: Callable[[float], object], scales=(3, 4, 2.5)):
    """Gia tri doc duoc giong nhau o hai do phong dai khac nhau."""
    seen: Counter = Counter()
    for scale in scales:
        value = read(scale)
        if value is not None:
            seen[value] += 1
            if seen[value] == 2:
                return value
    return None


def parse_limit(text: str) -> Optional[int]:
    """"Chi co the tan cong quai vat cap 17 tro xuong"; so 1 hay bi doc thanh "t", so 10 thanh "to"."""
    m = re.search(r"(?<!\w)([tlI|\d] ?[tlI|oO\d]?)\s*tr", text)
    return _level(m.group(1)) if m else None


def _level(text: str) -> Optional[int]:
    """So cap trong chu OCR; so 1 hay doc thanh t, l, I hay |, so 0 thanh o."""
    level = int(re.sub(r"[oO]", "0", re.sub(r"[tlI|]", "1", text.replace(" ", ""))))
    return level if 1 <= level <= 35 else None


def read_limit(img: np.ndarray) -> Optional[int]:
    """Cap quai cao nhat dang mo, dong chu cuoi bang tim quai."""
    h = img.shape[0] - get_viewport_insets(img.shape[0])[1]
    digits = _limit_digits(img[h - 28:h - 14, 90:290])

    def read(scale):
        level = parse_limit(" ".join(t for t, _ in _lines(img, 60, h - 39, 310, h, scale)))
        return level if level is not None and digits == len(str(level)) else None

    return _twice(read, (3, 4, 2.5, 3.5, 5, 6))


def _limit_digits(line: np.ndarray) -> Optional[int]:
    """So chu so cua cap, theo be rong dong chu (do duoc 141 va 145 px): OCR hay bo sot so 1 trong 11, 17."""
    gray = line.max(axis=2).astype(int)
    ink = np.where((gray < np.median(gray, axis=1, keepdims=True) - 40).any(axis=0))[0]
    if ink.size == 0:
        return None
    width = int(ink[-1] - ink[0]) + 1
    return 1 if 136 <= width <= 142 else 2 if 143 <= width <= 149 else None


@dataclass(frozen=True)
class Card:
    level: Optional[int]
    power: Optional[int]


def read_card(img: np.ndarray, button: Point) -> Card:
    """Cap va chien luc tren the quai; vi tri tinh theo nut Cong."""
    x, y = button[0], button[1]

    def lines(scale):
        return [t for t, _ in _lines(img, 160, y - 268, 400, y - 157, scale)]

    def level(scale):
        for t in lines(scale):
            m = re.search(r"L[vy]\.? ?([lI|\d] ?[lI|oO\d]?)$", t.strip())
            if m:
                return _level(m.group(1))
        return None

    def power(scale):
        for t in lines(scale):
            if re.fullmatch(r"\d{1,3}(?:[.,] ?\d{3})+|\d{3}", t.strip()):
                return int(re.sub(r"\D", "", t))
        return None

    return Card(_twice(level), _twice(power))


def is_quick_find(img: np.ndarray, button: Point) -> bool:
    """Nut tren the la "Tim nhanh" (cap nay chua mo), khong phai "Cong"."""
    template = _template("btn_quick_find_vn.png")
    if template is None:
        return False
    x, y = button
    area = img[max(0, y - 30):y + 30, max(0, x - 80):x + 80]
    if area.shape[0] < template.shape[0] or area.shape[1] < template.shape[1]:
        return False
    return float(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED).max()) >= 0.8


def read_unlock_level(img: np.ndarray, button: Point) -> Optional[int]:
    """"Hay tieu diet quai Lv.17 truoc!" -> 17: cap cao nhat danh duoc luc nay."""
    def read(scale):
        for t, _ in _lines(img, 40, button[1] - 60, 360, button[1] - 12, scale):
            m = re.search(r"L[vy]\.? ?([lI|\d] ?[lI|oO\d]?) ?tr", t)
            if m:
                return _level(m.group(1))
        return None
    return _twice(read)


def find_yellow_arrow(img: np.ndarray, box: Tuple[int, int, int, int]) -> Optional[Point]:
    """Mui ten vang chi con quai vua tim, nhan theo mau va hinh nen khong phu thuoc nen dat phia sau.

    box = (x0, y0, x1, y1) cua tam mui ten. Do tren may that: mau BGR (142, 231, 255), rong 16-18, cao 20-22.
    """
    mask = cv2.inRange(img, np.array([118, 212, 238]), np.array([168, 246, 255]))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    for k in range(1, count):
        x, y, w, h, area = (int(v) for v in stats[k])
        cx, cy = x + w // 2, y + h // 2
        if not (box[0] <= cx <= box[2] and box[1] <= cy <= box[3] and 12 <= w <= 21 and 16 <= h <= 26):
            continue
        shape = labels[y:y + h, x:x + w] == k
        rows = shape.sum(axis=1)
        middle = shape[:, max(0, w // 2 - 1):w // 2 + 2].mean()
        # Than hep o tren, rong nhat o giua, nhon o duoi.
        if middle >= 0.8 and rows[:h // 4].max() <= 0.6 * w and rows[-3:].max() <= 0.5 * w \
                and h * 0.25 <= int(rows.argmax()) <= h * 0.6:
            return cx, cy
    return None


def find_target_busy(img: np.ndarray) -> Optional[Point]:
    """Popup "Da co nguoi dang hanh quan den dia diem nay, tiep tuc khong?" -> tam nut Huy."""
    template = _template("target_busy_vn.png")
    if template is None or not isinstance(img, np.ndarray) or img.ndim != 3:
        return None
    h, w = img.shape[:2]
    band = img[int(h * .30):int(h * .70)]
    if band.shape[0] < template.shape[0] or w < template.shape[1]:
        return None
    score, _, loc, _ = cv2.minMaxLoc(cv2.matchTemplate(band, template, cv2.TM_SQDIFF_NORMED))
    if score > 0.15:
        return None
    x = loc[0] + template.shape[1] // 2 - 73
    y = loc[1] + int(h * .30) + template.shape[0] // 2 + 47
    b, g, r = (float(v) for v in img[max(0, y - 12):y + 12, max(0, x - 60):max(0, x - 25)].reshape(-1, 3).mean(0))
    return (x, y) if b > r + 30 else None      # nut Huy mau xanh duong


@dataclass(frozen=True)
class Formation:
    troops: Optional[int]
    capacity: Optional[int]
    power: Optional[int]
    percent: Optional[int]

    @property
    def full(self) -> bool:
        return bool(self.capacity) and self.troops is not None and self.troops >= 0.995 * self.capacity


def read_formation(img: np.ndarray) -> Formation:
    """Dau trang doi hinh: quan / suc chua, chien luc, va o phan tram duoi cung."""
    top, bottom = get_viewport_insets(img.shape[0])
    base = img.shape[0] - bottom

    def troops(scale):
        for t, _ in _lines(img, 60, top + 41, 200, top + 70, scale):
            m = re.search(r"(\d+)\s*/\s*(\d+)\s*$", t)
            if m and 0 < int(m.group(1)) <= int(m.group(2)):
                return int(m.group(1)), int(m.group(2))
        return None

    def power(scale):
        numbers = [t.strip() for t, _ in _lines(img, 200, top + 41, 400, top + 70, scale)]
        numbers = [n for n in numbers if re.fullmatch(r"\d{2,8}", n)]
        return int(numbers[0]) if len(numbers) == 1 else None

    def percent(scale):
        for t, _ in _lines(img, 80, base - 74, 200, base - 37, scale):
            m = re.search(r"(\d{1,3}) ?%", t)
            if m and 1 <= int(m.group(1)) <= 100:
                return int(m.group(1))
        return None

    count = _twice(troops) or (None, None)
    return Formation(count[0], count[1], _twice(power), _twice(percent, (3, 4, 5, 2.5, 6)))


def ticked_titan(img: np.ndarray) -> Optional[Point]:
    """Tam o titan dang duoc chon (dau tich xanh o goc trai tren), None neu khong co."""
    top = get_viewport_insets(img.shape[0])[0]
    for x0 in (0, 126, 252):
        box = img[top + 155:top + 167, 16 + x0:31 + x0].astype(int)
        b, g, r = box[..., 0], box[..., 1], box[..., 2]
        if box.size and ((g > 120) & (g > r + 40) & (g > b + 60)).mean() >= 0.2:
            return 67 + x0, top + 178
    return None


# --- Thu > Tham hiem diet quai -------------------------------------------------

ROW_FIRST, ROW_STEP = 88, 82.8      # tam dong "Tan cong Zombie Lv.X ..." cua hang dau, khoang cach hai hang


def _age(text: str) -> Optional[float]:
    plain = fold(text)
    if "phut" in plain or re.search(r"\d ?ph", text):
        unit = 60
    elif re.search(r"\d ?gi", text):
        unit = 3600
    elif re.search(r"\d ?ng", text):
        unit = 86400
    elif re.search(r"^\d+-\d+", text.strip()):
        return float("inf")         # ngay thang: bao cao cu
    else:
        return 0.0 if re.fullmatch(r"m\w?id\w?y", plain) or plain == "moiday" else None
    m = re.match(r"\s*(\d+)", text)
    return float(m.group(1)) * unit if m else None


def _badge_won(img: np.ndarray, y: int) -> Optional[bool]:
    """Huy hieu ben trai: dai do WIN hay dai xanh LOSE."""
    box = img[y - 2:y + 12, 25:72].astype(int)
    if box.size == 0:
        return None
    blue = ((box[..., 0] > 140) & (box[..., 0] > box[..., 2] + 60)).mean()
    red = ((box[..., 2] > 130) & (box[..., 2] > box[..., 0] + 70) & (box[..., 2] > box[..., 1] + 70)).mean()
    if max(blue, red) < 0.12 or abs(blue - red) < 0.08:
        return None
    return bool(red > blue)


def parse_reports(img: np.ndarray) -> List[Optional[Report]]:
    """Cac hang tu tren xuong (moi nhat truoc). None = hang bi thong bao che hoac chu va huy hieu khong khop."""
    top, bottom = get_viewport_insets(img.shape[0])
    base = img.shape[0] - bottom
    lines = _lines(img, 80, top + 41, 400, base - 42, 3)
    rows: List[Optional[Report]] = []
    for k in range(12):
        y = round(top + ROW_FIRST + k * ROW_STEP)
        if y + 14 > base - 42:
            break
        body = next((t for t, b in lines if b[0] < 200 and abs((b[1] + b[3]) / 2 - y) < 12 and re.search("ongz|ncong", fold(t))), None)
        when = next((t for t, b in lines if b[0] > 290 and abs((b[1] + b[3]) / 2 - (y - 23)) < 12), None)
        age = _age(when) if when else None
        row = None
        if body is not None and age is not None:
            tail = fold(body)
            won = True if re.search(r"thang\w{0,4}$", tail) else False if re.search(r"that\w{0,4}$", tail) else None
            m = re.search(r"L[vy]\. ?([lI|\d] ?[lI|oO\d]?)\s+th", body)
            # "Zombie lanh chua" khong co cap, "Muc tieu cua Tifa" (nhiem vu 7 ngay) co cap nhung huy hieu khac:
            # chi can biet la khong phai quai thuong.
            normal = "ongz" in tail and re.search(r"L[vy]\.", body) is not None
            level = _level(m.group(1)) if normal and m else None
            if won is not None and (not normal or (level and won == _badge_won(img, y))):
                row = Report(level, won, age)
        if body is None and when is None and float(img[y - 30:y + 10, 280:320].mean()) < 90:
            break                   # het danh sach: khong con to giay sang
        rows.append(row)
    return rows


def on_report_list(img: np.ndarray) -> bool:
    top = get_viewport_insets(img.shape[0])[0]
    return any("diet" in fold(t) and "qu" in fold(t) for t, _ in _lines(img, 80, top, 320, top + 36, 3))
