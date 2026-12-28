"""city_level - doc cap Chu thanh cua chinh minh tren ban do the gioi.

Vua ra ban do thi camera dung o thanh pho cua minh, duoi do game ghi "12 Thanh pho cua toi": so trong o luc giac
la cap Chu thanh. Nhan nay chi co o thanh pho cua tai khoan dang mo nen khong the nham voi thanh pho khac.
(Trang Thong tin nhan vat chi co cap chi huy, khong co cap Chu thanh.)
"""
from __future__ import annotations

import re
from collections import Counter
from difflib import SequenceMatcher
from typing import Optional

from screen_text import dark_on_white, fold, read_text

MAX_LEVEL = 40
_REGION = (.25, .43, .75, .60)
_LABEL = re.compile(r"(?:^|\s)(\d|[\dIlO]{2})\s+(\D.+)$")


def read_own_city_level(img) -> Optional[int]:
    """Cap thanh pho tren MOT anh; None khi khong thay nhan hoac cac lan doc khong giong nhau."""
    if img is None or getattr(img, "ndim", 0) != 3:
        return None
    votes: Counter = Counter()
    inverted = dark_on_white(img)            # one kind of picture alone is often read as empty (Lv.17 city, 2026-12-28)
    for picture, scale in ((img, 2.5), (img, 3), (img, 4), (inverted, 2.5), (inverted, 3), (inverted, 4)):
        for line, _ in read_text(picture, _REGION, scale).line_texts():
            hit = _LABEL.search(line.strip())
            if not hit or SequenceMatcher(None, "thanhphocuatoi", fold(hit.group(2))).ratio() < .7:
                continue
            number = hit.group(1).replace("I", "1").replace("l", "1").replace("O", "0")
            votes[int(number)] += 1
    if len(votes) != 1:
        return None
    level, count = votes.popitem()
    return level if count >= 2 and 1 <= level <= MAX_LEVEL else None
