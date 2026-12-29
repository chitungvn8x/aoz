"""iron_fist - su kien Thiet quyen tan the trong monster_task: 10 luot, danh tung luot bang toan bo quan.

Cung mot loai su kien voi Mat the chu mau (event_boss): cung hai loi vao, cung bang "Cong (n/10)", cung man xuat
quan, xe di 15 giay ve 15 giay, khoang 7 ngay mot lan. Ban quay 2026-12-29 chi khac ten va cau canh bao, nen dung lai
ca vong lap cua EventBoss. Khac cach xu ly theo ghi chu cua nguoi dung: goi quan ve roi ma con xe ban ben ngoai thi
chon "khong nhac lai hom nay" va danh luon; khong cho ky nang thu quan hoi nhieu gio.
"""
from __future__ import annotations

from event_boss import SHORT_COOLDOWN_S, EventBoss, EventBossLedger


class IronFistLedger(EventBossLedger):
    PREFIX = "iron_fist:"
    SISTER = "event_boss:", "Mạt thế chủ mẫu"


class IronFist(EventBoss):
    TAG = "IronFist"
    LOG_FOLDER = "iron_fist"
    EVENT = "thiet quyen tan the"
    TAB = "thiet quyen"

    def _on_boss(self, img, text) -> None:
        # Vao tu danh sach (icon vang): tieu de phai dung ten, neu khong thi dang mo nham su kien khac.
        if self._via == "gold" and not self._want_recall and not text.find(self.EVENT, (.2, 0, .8, .06), .72):
            if self._miss("title") >= 4:
                self._fail(img, "wrong_event", "Bang dang mo khong phai Thiet quyen tan the")
            self._wait(1)
            return
        super()._on_boss(img, text)

    def _cooling(self, seconds: int) -> None:
        if seconds <= SHORT_COOLDOWN_S:
            super()._cooling(seconds)
            return
        self._give_up_recall(f"ky nang con hoi {seconds // 60} phut")
        self._esc("dong bang ky nang")
