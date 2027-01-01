"""daily_job - khung chung cho cac viec con cua Nhiem vu hang ngay (tham do phe tich, cho den...).

Cung cap: mo mot the trong bang Nhiem vu hang ngay roi bam "Tiep tuc", doc mau nut, doc so.
Chup / bam / ESC / luu anh la lay tu EliteMonster. Anh da cat vien den, rong 400; toa do bam theo anh do.
"""
from __future__ import annotations

import re
import time
from enum import Enum
from typing import Optional

import cv2
import numpy as np

from elite_monster import EliteMonster, Point, game_day, on_home
from screen_text import Hit, ScreenText, fold, read_text


MAX_FAILS = 2                    # that bai chung nay lan trong ngay thi nghi toi ngay moi cua game


def add_failure(data: dict, now: float) -> dict:
    """Ghi them mot lan that bai vao so cua tai khoan (nguoi dung bam dung khong tinh)."""
    today = game_day(now)
    before = int(data.get("fails") or 0) if data.get("fail_day") == today else 0
    return {**data, "fails": before + 1, "fail_day": today}


def failed_enough(data: dict, now: float) -> bool:
    """Tai khoan chua mo cang / cong se khong mat vai phut o moi lan thuc day."""
    return data.get("fail_day") == game_day(now) and int(data.get("fails") or 0) >= MAX_FAILS


class Stopped(Exception):
    """Nguoi dung dung task."""


class CardOutcome(str, Enum):
    OPENED = "OPENED"                # da bam "Tiep tuc"
    NO_BUTTON = "NO_BUTTON"          # the mo duoc nhung khong co "Tiep tuc" (co the da lam xong)
    NOT_FOUND = "NOT_FOUND"          # keo het danh sach khong thay the
    FAILED = "FAILED"                # khong vao duoc bang nhiem vu


def button_color(img: np.ndarray, center: Point, half: tuple = (28, 9)) -> str:
    """'blue' | 'green' | 'gray' | 'other': mau nen cua nut quanh tam (chu trang chi chiem phan nho)."""
    x, y = int(center[0]), int(center[1])
    patch = img[max(0, y - half[1]):y + half[1] + 1, max(0, x - half[0]):x + half[0] + 1]
    if patch.size == 0:
        return "other"
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV).reshape(-1, 3)
    hue, sat, _ = np.median(hsv, axis=0)
    if sat < 50:
        return "gray"
    if 90 <= hue <= 125:
        return "blue"
    if 25 <= hue <= 60:
        return "green"
    return "other"


def read_int(text: str) -> Optional[int]:
    """So nguyen trong mot o chi chua mot so ('V 38850' -> 38850); None neu khong co hoac co nhieu so."""
    found = re.findall(r"\d+", text.replace(",", "").replace(".", ""))
    return int(found[0]) if len(found) == 1 else None


def daily_tab_open(text: ScreenText) -> bool:
    return text.find("tich diem hien tai", (0, .1, .45, .16), .65) is not None


def find_card(img: np.ndarray, title: str) -> Optional[Hit]:
    """Tieu de the trong danh sach; chu nho nen doc rieng vung danh sach o ti le lon hon."""
    for scale in (3, 4):
        hit = read_text(img, (0, .27, 1, 1), scale).find(title, threshold=.75)
        if hit:
            return hit
    for column in range(3):                  # doc ca hang ba the thi OCR co luc bo sot mot tieu de (phone 4, 27/12)
        hit = read_text(img, (column / 3, .27, (column + 1) / 3, 1), 3).find(title, threshold=.75)
        if hit:
            return hit
    return None


def card_finished(img: np.ndarray) -> bool:
    """Bang cua the ghi "Da hoan thanh: n/n"."""
    for scale in (3, 4):
        for line, _ in read_text(img, (.06, .52, .5, .585), scale).line_texts():
            count = re.search(r"(\d+)\s*/\s*(\d+)\s*$", line)
            if count and "hoanthanh" in fold(line):
                return int(count[2]) > 0 and int(count[1]) >= int(count[2])
    return False


def is_alliance_war(img: np.ndarray) -> bool:
    """Bang "Lien minh doi chien sap bat dau" game tu bat len khi ve thanh pho (28/12: che mat cang)."""
    return any(read_text(img, (0, .33, 1, .43), scale).find("lien minh doi chien sap bat dau", threshold=.7)
               for scale in (2.5, 3.5))


def close_advert(job: EliteMonster, img: Optional[np.ndarray]) -> bool:
    """Trang quang cao su kien dang che man hinh (do game bat len, hoac bam X cua truyen thanh dung luc no vua tat
    nen trung bieu tuong su kien phia sau): dong bang X, khong thay X thi mot lan ESC. False neu khong phai quang cao."""
    from city_expansion_task import find_banner_button, find_banner_close       # nap cham: tranh vong import
    if img is None:
        return False
    if is_alliance_war(img):
        # Khong bam nut "Doi lien minh". ESC truoc; van con thi cham ra vung toi ben duoi bang.
        job._war_closes = getattr(job, "_war_closes", 0) + 1
        if job._war_closes % 2:
            job._esc("dong bang Lien minh doi chien")
        else:
            h, w = img.shape[:2]
            job._tap((w // 2, int(.88 * h)), "cham ra ngoai bang Lien minh doi chien")
        return True
    if find_banner_button(img) is None:
        return False
    close = find_banner_close(img)
    if close:
        job._tap(close, "X dong quang cao")
    else:
        job._esc("dong quang cao")
    return True


class DailyJob(EliteMonster):
    """Lop con dat TAG, LOG_FOLDER va tu viet run()."""

    TAG = "DailyJob"
    LOG_FOLDER = "daily_job"
    card_done = False                # the nhiem vu ghi du so lan cua hom nay ("Da hoan thanh: 1/1")

    def _menu_unread(self, text) -> bool:
        return not on_home(text)

    def _check_stop(self) -> None:
        if self.should_stop():
            raise Stopped()

    def _wait(self, seconds: float) -> None:
        """Cho, nhung dung ngay khi nguoi dung bam dung."""
        until = time.monotonic() + seconds
        while True:
            self._check_stop()
            left = until - time.monotonic()
            if left <= 0:
                return
            step = min(1.0, left)
            self.sleep_fn(step)
            if self.sleep_fn is not time.sleep:
                until -= step                # dong ho gia trong test

    def open_card(self, title: str) -> CardOutcome:
        """Tu thanh pho / ban do / bang nhiem vu: mo the `title` (khong dau) va bam 'Tiep tuc'."""
        swipes = 0
        opened_card = False
        unknown = adverts = 0
        for _ in range(24):
            self._check_stop()
            img, text = self._look()
            if text is None:
                self._wait(1.0)
                continue
            h, w = img.shape[:2]
            popup = text.find(title, (.25, .3, .75, .4), .75)
            reward = text.find("hoan thanh co the nhan thuong", (.2, .36, .8, .45), .65)
            if popup and reward:
                go = text.find("tiep tuc", (.3, .55, .7, .7), .65)
                if go is None:
                    go = read_text(img, (.3, .58, .7, .67), 4).find("tiep tuc", threshold=.65)
                if go is None:
                    if card_finished(img):
                        self.card_done = True
                        self._log(f"The {title}: hom nay da xong")
                        return CardOutcome.NO_BUTTON
                    if opened_card:          # da xem lai lan hai van khong co nut
                        self._save(img, "card_no_button")
                        return CardOutcome.NO_BUTTON
                    opened_card = True
                    self._wait(1.0)
                    continue
                self._tap(go.center, f"Tiep tuc ({title})")
                return CardOutcome.OPENED
            if daily_tab_open(text):
                card = find_card(img, title)
                if card is None:
                    if swipes >= 6:
                        self._save(img, "card_not_found")
                        return CardOutcome.NOT_FOUND
                    swipes += 1
                    self._swipe((w // 2, int(.85 * h)), (w // 2, int(.52 * h)), f"tim the {title}")
                    continue
                y = card.center[1] + int(.1 * h)
                if y > .97 * h:              # the lo mot phan o day man hinh
                    swipes += 1
                    self._swipe((w // 2, int(.85 * h)), (w // 2, int(.6 * h)), "keo the len")
                    continue
                self._tap((card.center[0], y), f"the {title}")
                continue
            tab = text.find("nhiem vu hang ngay", (.1, .05, .5, .1), .7)
            if tab:
                self._tap(tab.center, "tab Nhiem vu hang ngay")
                continue
            if on_home(text):
                self._tap((int(.285 * w), int(.965 * h)), "Nhiem vu")
                continue
            unknown += 1
            if unknown >= 2 and adverts < 3 and close_advert(self, img):    # lan dau co the la hieu ung chuyen trang
                unknown, adverts = 0, adverts + 1
                continue
            self._wait(1.0)
        self._save(self._look()[0], "quest_not_opened")
        return CardOutcome.FAILED

    def _swipe(self, start: Point, end: Point, why: str, duration_ms: int = 600) -> None:
        self._log(f"SWIPE {start}->{end} {why}")
        self.adapter.swipe(start[0], start[1] + self._top, end[0], end[1] + self._top, duration_ms)
        self.sleep_fn(self.settle_s)
