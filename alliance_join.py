"""alliance_join - vao lien minh cho tai khoan chua co lien minh, theo ban ghi 01/01 va 02/01/2027.

Hai cach nguoi dung chon tren giao dien:
  * Gia nhap nhanh: game tu chon lien minh.
  * Ten viet tat (3 ky tu): go vao o tim kiem, chi bam nut cua dung dong co ten do.
    Nut xanh duong "Gia nhap" = vao ngay; xanh la "dang ky" = cho duyet; do "dang yeu cau" = da xin roi.
Vao xong game chay huong dan "Di doi lanh tho": EntryRecovery / alliance_guide choi den het, khong doi thanh.
Khong bao gio bam "Tao lien minh".
"""
from __future__ import annotations

import re
import time
from collections import Counter
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

import cv2
import numpy as np

from elite_monster import EliteMonster, on_home, without_alliance
from roi_adapter import get_viewport_insets
from screen_text import dark_on_white, read_text

# MEMBER: da o trong mot lien minh tu truoc, khong biet ten
JOINED, MEMBER, REQUESTED, NOT_FOUND, FAILED, STOPPED = "JOINED", "MEMBER", "REQUESTED", "NOT_FOUND", "FAILED", "STOPPED"
JOIN, APPLY, WAITING = "JOIN", "APPLY", "WAITING"            # nut cua mot dong, nhan theo mau
TAG_RE = re.compile(r"[A-Za-z0-9]{3}")
# Tinh tu mep tren cua game tren anh rong 400 (hai ban ghi, S10+ va Note10+)
_SEARCH_BOX, _SEARCH_ICON = (200, 67), (375, 67)


def valid_tag(tag: str) -> bool:
    return bool(TAG_RE.fullmatch(tag or ""))


@dataclass
class Row:
    button: str
    center: Tuple[int, int]


@dataclass
class JoinResult:
    state: str
    summary: str


def list_shown(text) -> bool:
    """Danh sach lien minh, khong bi ban phim hay bang gioi thieu che."""
    return (text.find("gia nhap nhanh", (.5, .90, 1, 1), .75) is not None
            and text.find("lan dau gia nhap lien minh co the", (.2, .3, 1, .5), .7) is None)


def intro_shown(text) -> bool:
    return text.find("lan dau gia nhap lien minh co the", (.2, .3, 1, .5), .7) is not None


def member_shown(text) -> bool:
    """Trang cua thanh vien: hang duoi co Thanh vien lien minh / Quan ly lien minh."""
    return any(text.find(p, (.3, .9, 1, 1), .75) for p in ("thanh vien lien minh", "quan ly lien minh"))


def find_rows(img: np.ndarray) -> List[Row]:
    """Nut ben phai cua tung dong, tren xuong duoi. Hang nut duoi cung khong tinh."""
    h, w = img.shape[:2]
    x0, y0, y1 = int(.74 * w), 90, int(.90 * h)
    hsv = cv2.cvtColor(img[y0:y1, x0:], cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[..., 0], hsv[..., 1], hsv[..., 2]
    vivid = (sat > 90) & (val > 55)
    found = []
    for name, mask in ((JOIN, vivid & (hue > 95) & (hue < 115)), (APPLY, vivid & (hue > 28) & (hue < 48)),
                       (WAITING, vivid & ((hue < 10) | (hue > 172)))):
        closed = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 15), np.uint8))
        count, _, stats, _ = cv2.connectedComponentsWithStats(closed)
        for x, y, bw, bh, area in stats[1:count]:
            if 65 <= bw <= 100 and 18 <= bh <= 36 and area > .7 * bw * bh:
                found.append(Row(name, (int(x0 + x + bw // 2), int(y0 + y + bh // 2))))
    return sorted(found, key=lambda r: r.center[1])


def find_input_ok(img: np.ndarray) -> Optional[Tuple[int, int]]:
    """Nut OK tren dai trang ngay phia tren ban phim. O tim lien minh co nhieu dong nen Enter chi xuong dong."""
    h, w = img.shape[:2]
    white = img[:, int(.72 * w):int(.82 * w)].min(axis=(1, 2)) > 235
    start = None
    for y in range(int(.3 * h), h):
        if white[y]:
            start = y if start is None else start
            continue
        if start is not None and y - start >= 30:
            dark = np.argwhere(img[start + 3:y - 3, int(.84 * w):int(.97 * w)].max(axis=2) < 110)
            if 20 <= len(dark) <= 600:
                dy, dx = (dark.min(axis=0) + dark.max(axis=0)) / 2
                return round(int(.84 * w) + dx), round(start + 3 + dy)
        start = None
    return None


def _shape(tag: str) -> str:
    """0/O va I/l/1 gan nhu cung mot hinh tren anh dien thoai."""
    return tag.replace("0", "O").replace("l", "I").replace("1", "I")


def read_tags(img: np.ndarray, row: Row) -> Counter:
    """Ten viet tat trong ngoac cua mot dong, doc nhieu cach: ten -> so lan doc duoc."""
    y = row.center[1]
    piece = img[max(0, y - 14):y + 10, int(.265 * img.shape[1]):int(.72 * img.shape[1])]
    seen: Counter = Counter()
    for picture in (piece, dark_on_white(piece)):
        for scale in (2.5, 3, 4):
            line = " ".join(t for t, _ in read_text(picture, None, scale).line_texts())
            hit = re.match(r"^\W*?[(\[{]\s*([^()\[\]{}]{2,6}?)\s*[)\]}]", line)
            if hit:
                seen[re.sub(r"\s", "", hit.group(1))] += 1
    return seen


def match_row(img: np.ndarray, rows: List[Row], tag: str) -> Tuple[Optional[Row], str]:
    """(dong cua lien minh, "") hoac (None, ly do). Dung chu hoa/thuong truoc, khong thi chi nhan khi co dung mot dong."""
    exact, loose, unread = [], [], 0
    for row in rows:
        seen = read_tags(img, row)
        if not seen:
            unread += 1
            continue
        most = max(seen.values())
        same = [t for t in seen if _shape(t) == _shape(tag)]
        if same and sum(seen[t] for t in same) >= most:
            exact.append(row)
        else:
            near = [t for t in seen if _shape(t.upper()) == _shape(tag.upper())]
            if near and sum(seen[t] for t in near) >= most:
                loose.append(row)
    for group in (exact, loose):
        if len(group) == 1:
            return group[0], ""
        if group:
            return None, f"có {len(group)} liên minh cùng tên {tag}"
    return None, "unread" if unread else ""


class AllianceJoin(EliteMonster):
    TAG = "AllianceJoin"
    LOG_FOLDER = "alliance_join"

    def __init__(self, adapter, tag: str = "", finish: Optional[Callable[[], bool]] = None, **kw):
        """tag rong = Gia nhap nhanh. finish: ve thanh pho, choi het huong dan neu no hien; True = da ve."""
        super().__init__(adapter, **{"max_runtime_s": 150.0, **kw})
        if tag and not valid_tag(tag):
            raise ValueError("tag")
        self.tag, self.finish = tag, finish or (lambda: True)

    def run(self) -> JoinResult:
        result = self._join()
        if self.should_stop():
            return JoinResult(STOPPED, "Người dùng dừng")
        if result.state == JOINED:
            # Hoi thoai chuc mung va ban tay huong dan hien sau vai giay, co khi sau khi da ve thanh pho.
            for pause in (4.0, 3.0):
                self.sleep_fn(pause)
                if self.should_stop():
                    break
                self.finish()
        else:
            self.leave()
            self.finish()
        self._log(f"{result.state}: {result.summary}")
        return result

    # ------------------------------------------------------------------
    def _join(self) -> JoinResult:
        deadline = time.monotonic() + self.max_runtime_s
        opened = unknown = typed = pressed = blind = 0
        action, seen_at = "", None
        while time.monotonic() < deadline:
            if self.should_stop():
                return JoinResult(STOPPED, "Người dùng dừng")
            img, text = self._look()
            if text is None:
                self.sleep_fn(1.0)
                continue
            if member_shown(text):
                return (JoinResult(JOINED, self._joined_text()) if action
                        else JoinResult(MEMBER, "Tài khoản đã ở trong một liên minh"))
            if intro_shown(text):
                self._tap(_SEARCH_BOX, "dong bang gioi thieu")       # nhu ban ghi: bam ra ngoai bang
                unknown += 1
            elif list_shown(text):
                unknown = 0
                if not self.tag:
                    if pressed >= 2:
                        return self._fail(img, "Bấm Gia nhập nhanh hai lần mà game không cho vào liên minh")
                    pressed, action = pressed + 1, JOIN
                    self._tap(text.find("gia nhap nhanh", (.5, .90, 1, 1), .75).center, "Gia nhap nhanh")
                    self.sleep_fn(2.0)
                    continue
                if not typed:
                    typed = 1
                    self._type_tag()
                    continue
                rows = find_rows(img)
                row, why = match_row(img, rows, self.tag)
                if row is None:
                    seen_at = None
                    if why.startswith("có "):
                        return self._fail(img, f"Không chọn được: {why}")
                    # Khong co ket qua thi game giu nguyen danh sach cu (S10+, 02/01/2027). Lan 2 bam ong nhom.
                    if blind < 4:
                        blind += 1
                        if blind == 2:
                            self._tap(_SEARCH_ICON, "Tim kiem")
                        self.sleep_fn(1.5)
                        continue
                    self._save(img, "not_found")
                    if why:
                        return JoinResult(FAILED, f"Tìm {self.tag} ra kết quả nhưng không đọc rõ tên liên minh")
                    return JoinResult(NOT_FOUND, f"Không tìm thấy liên minh {self.tag}")
                if row.button == WAITING:
                    return JoinResult(REQUESTED, f"Đã đăng ký vào {self.tag}, đang chờ duyệt")
                if seen_at != (row.button, row.center[1] // 8):       # danh sach co the vua doi: cho no dung yen
                    seen_at = (row.button, row.center[1] // 8)
                    self.sleep_fn(.5)
                    continue
                if pressed >= 2:
                    return self._fail(img, f"Bấm nút gia nhập {self.tag} hai lần mà không có gì xảy ra "
                                           "(liên minh có thể đã đầy hoặc đòi điều kiện)")
                pressed, action = pressed + 1, row.button
                self._tap(row.center, "Gia nhap" if row.button == JOIN else "Dang ky")
                self.sleep_fn(1.5)
            elif on_home(text):
                if action == JOIN:                                   # game tu ve thanh pho sau khi vao
                    return JoinResult(JOINED, self._joined_text())
                if opened >= 3:
                    return self._fail(img, "Không mở được trang Liên minh")
                opened += 1
                self._tap(text.find("lien minh", (.6, .95, .95, 1), .7).center, "Lien minh")
                self.sleep_fn(1.0)
            else:
                if action == JOIN and self._guide_shown():
                    return JoinResult(JOINED, self._joined_text())
                unknown += 1
                if unknown >= 15:
                    return self._fail(img, "Gặp màn hình lạ")
                self.sleep_fn(1.0)
        return JoinResult(FAILED, "Hết thời gian")

    def _joined_text(self) -> str:
        return f"Đã vào liên minh {self.tag}" if self.tag else "Đã gia nhập nhanh một liên minh"

    def _guide_shown(self) -> bool:
        import alliance_guide
        img = self.adapter.capture_game_area()
        return alliance_guide.is_shown(img) or alliance_guide.find_faded_skip(img) is not None

    def _fail(self, img, summary: str) -> JoinResult:
        self._save(img, "failed")
        return JoinResult(FAILED, summary)

    def _type_tag(self) -> None:
        self._tap(_SEARCH_BOX, "o tim kiem")
        self.adapter.clear_field()
        self.adapter.android_input_text(self.tag)
        self._log(f"Tim {self.tag}")
        for _ in range(4):
            self.sleep_fn(.7)
            img = self.adapter.capture_game_area()
            if img is None:
                continue
            self._top, bottom = get_viewport_insets(img.shape[0])
            ok = find_input_ok(img[self._top:img.shape[0] - bottom])
            if ok:
                self._tap(ok, "OK")
                return
        self.adapter.confirm_ime()                                   # khong thay ban phim: thu Enter
        self.sleep_fn(1.5)
