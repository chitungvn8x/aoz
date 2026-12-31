"""monster_reports.py - Mo Thu > Tham hiem diet quai, doc cac dong moi nhat roi quay lai ban do.

Khong bam vao bao cao nao, khong bam "Doc & Linh nhan". Moi lan bam deu nhin man hinh truoc.
"""
from __future__ import annotations

import time
from typing import Callable, List, Optional

import monster_screens as screens
from monster_auto import Report
from roi_adapter import get_viewport_insets
from screen_text import read_text

PAGE_TIMEOUT_S = 8.0
COVERED_RETRIES = 5         # thong bao he thong che mot hang, tu troi di sau vai giay
COVERED_WAIT_S = 4.0


class MonsterReports:
    def __init__(self, adapter, capture: Callable, on_map: Callable, to_map: Callable[[], bool], sleep=time.sleep):
        """on_map(img) -> bool; to_map() dua ve ban do, True khi da o ban do."""
        self.adapter, self.capture, self.on_map, self.to_map, self.sleep = adapter, capture, on_map, to_map, sleep

    def read(self, covered: Callable[[List[Optional[Report]]], bool]) -> Optional[List[Optional[Report]]]:
        """Cac dong moi nhat truoc. covered(rows): mot hang can doc dang bi che -> doi roi doc lai."""
        self._opened = False
        try:
            return self._read(covered)
        finally:
            if self._opened:
                self._leave()

    def _read(self, covered):
        if not self.to_map():
            print("[MonsterReports] Khong ve duoc ban do, khong doc bao cao.")
            return None
        img = self.capture()
        if not self.on_map(img):
            return None
        h = img.shape[0]
        self._opened = True
        self.adapter.click(241, h - get_viewport_insets(h)[1] - 37)     # Thu, thanh menu duoi
        section = self._wait(self._find_section)
        if section is None:
            print("[MonsterReports] Khong thay muc Tham hiem diet quai trong Thu.")
            return None
        self.adapter.click(*section)
        rows = self._wait(lambda image: screens.parse_reports(image) if screens.on_report_list(image) else None)
        for _ in range(COVERED_RETRIES):
            if not rows or not covered(rows):
                break
            self.sleep(COVERED_WAIT_S)
            image = self.capture()
            if not screens.on_report_list(image):
                break
            rows = screens.parse_reports(image)
        print(f"[MonsterReports] {[(r.level, 'thang' if r.won else 'thua', r.age_s) if r else None for r in rows or []]}")
        return rows

    @staticmethod
    def _find_section(img):
        """Tam dong "Tham hiem diet quai" tren trang Thu."""
        if screens.on_report_list(img):
            return None
        hit = read_text(img, (0, .25, 1, .97), 3).find("tham hiem diet quai", (0, .25, .8, .97), .8)
        return hit.center if hit else None

    def _wait(self, look):
        started = time.monotonic()
        while True:
            self.sleep(1.0)
            found = look(self.capture())
            if found or time.monotonic() - started >= PAGE_TIMEOUT_S:
                return found

    def _leave(self) -> None:
        for _ in range(4):
            if self.on_map(self.capture()):
                return
            self.adapter.send_key("{ESC}")
            self.sleep(1.2)
        self.to_map()
