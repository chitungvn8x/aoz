"""troop_recall - goi toan bo xe ve thanh bang ky nang "Trieu hoi toan quan" truoc khi danh phe tich.

Dung lai cach mo bang ky nang cua EventBoss, nhung khong bao gio danh: moi man hinh su kien / doi hinh deu ESC ra.
"""
from __future__ import annotations

from typing import Callable, Optional

from daily_job import close_advert, on_home
from event_boss import SHORT_COOLDOWN_S, EventBoss, _End
from fleet_tracker import FleetTracker, count_when_visible

HOME = "HOME"                    # khong co xe nao o ngoai: khong dung ky nang
RECALLED = "RECALLED"
NOT_POSSIBLE = "NOT_POSSIBLE"    # chua co ky nang, dang hoi, hoac bam ma xe khong ve
UNKNOWN = "UNKNOWN"              # khong dem duoc xe: khong dung ky nang
STOPPED = "STOPPED"
ARRIVE_S = 30                    # game noi 3 giay; qua muc nay ma khong xe nao ve thi coi nhu khong an


class TroopRecall(EventBoss):
    TAG = "TroopRecall"
    LOG_FOLDER = "troop_recall"

    def __init__(self, adapter, on_recall: Callable[[], None] = lambda: None,
                 count_fleets: Optional[Callable[[], Optional[int]]] = None, max_runtime_s: float = 180.0, **kwargs):
        # EventBoss bao "da thu quan" ngay khi bam; o day chi bao khi xe ve that.
        super().__init__(adapter, max_runtime_s=max_runtime_s, **kwargs)
        self._report, self._count = on_recall, count_fleets or self._count_on_map

    def _count_on_map(self) -> Optional[int]:
        """So xe o ngoai. Trang quang cao che ban do cung dem ra 0, nen so 0 chi tinh khi dang thay ban do."""
        for _ in range(3):
            count = self._count_once()
            if count or self.should_stop():
                return count
            for _ in range(2):                      # OCR co luc sot chu "Lien minh": nhin lai mot lan
                img, text = self._look()
                if text is not None and on_home(text):
                    return count
            if not close_advert(self, img):
                return None
        return None

    def _count_once(self) -> Optional[int]:
        count, _ = count_when_visible(FleetTracker(), self.adapter.capture_game_area, timeout=30.0,
                                      check=lambda _: not self.should_stop(), adapter=self.adapter)
        return None if count is None else int(count)

    def call_home(self) -> str:
        """Goi khi dang o ban do; ket thuc o ban do."""
        before = self._count()
        if self.should_stop():
            return STOPPED
        if not before:
            status = UNKNOWN if before is None else HOME
            self._log(f"{status}: khong thu quan")
            return status
        self._log(f"{before} xe o ngoai: thu quan")
        self._want_recall = True
        try:
            self._loop()
            status, why = "FAILED", "het thoi gian"
        except _End as end:
            status, why, _ = end.result
        if status == "STOPPED":
            if self._recalled:
                self._report()               # xe dang ve: gio thu thap cu khong con dung
            return STOPPED
        self.leave()
        if not self._recalled:
            self._log(f"Khong thu quan duoc ({why}): danh voi quan trong thanh")
            return NOT_POSSIBLE
        after = before
        for _ in range(ARRIVE_S // 2):
            after = self._count()
            if self.should_stop():
                self._report()
                return STOPPED
            if not after:
                break
            self.sleep_fn(2.0)
        if after is not None and after >= before:
            self._save(self._look()[0], "nobody_came_home")
            self._log("Da bam Su dung nhung khong xe nao ve")
            return NOT_POSSIBLE
        self._log(f"Xe o ngoai: {before} -> {after}")
        self._report()
        return RECALLED

    # -- chi thu quan, khong danh ------------------------------------------
    def _leave_page(self, img, text) -> None:
        self._esc("chi thu quan")

    _on_events = _on_boss = _on_attack = _on_warning = _on_formation = _leave_page

    def _on_skill_use(self, img, text) -> None:
        super()._on_skill_use(img, text)
        if self._recalled:
            raise _End("DONE", "da bam Su dung")

    def _cooling(self, seconds: int) -> None:
        if seconds > SHORT_COOLDOWN_S:
            self._give_up_recall(f"ky nang con hoi {seconds // 60} phut")
        super()._cooling(seconds)

    def _give_up_recall(self, why: str) -> None:
        raise _End("FAILED", why)
