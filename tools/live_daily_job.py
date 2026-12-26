"""Chay that rieng tung viec hang ngay, luu anh truoc moi thao tac vao recordings/live_*.

    .venv/Scripts/python.exe tools/live_daily_job.py <serial> <viec> [lua chon]

Viec:
  ruins    Tham do phe tich.   --look: chi mo va doc 5 khu, khong gui quan.   --marches N: gui toi da N chuyen.
           --recall: con xe o ngoai thi dung ky nang Trieu hoi toan quan truoc khi danh.   --ratio 1.5
  market   Giao dich cho den.  --look: chi doc 3 tab va ghi se bam gi, khong ban / doi / mua.
  recall   Chi goi xe ve thanh (DUNG ky nang that).

Nen chay --look truoc. Khong ghi vao so cua App: chay bao nhieu lan cung duoc, App van coi la chua lam.
"""
import argparse
import logging
import os
import sys
import time

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))


def ruins_job(adapter, look=False, marches=0, **kwargs):
    import ruins_exploration as rx

    class Trial(rx.RuinsExploration):
        def _play_zone(self, key):
            if marches and self.marches >= marches:
                raise rx._End(False, f"thử: đủ {marches} chuyến")
            if not look:
                super()._play_zone(key)
                return
            view = self._open_zone(key)
            if view is None:
                return
            print(f"XEM {key}: con {view.left} luot;", [(r.tier, r.state.value, r.enemy) for r in view.rows])
            self._back({rx.Page.ZONES})

        def _send(self, army):
            if look:
                raise rx._End(False, "thử: chế độ xem không gửi quân")
            return super()._send(army)

        def _open_zone(self, key):
            view = super()._open_zone(key)
            if marches and self.marches >= marches and self._pending is not None:
                self._learn(key, view)               # doc ket qua chuyen vua di roi moi dung
                raise rx._End(False, f"thử: đủ {marches} chuyến")
            return view

    return Trial(adapter, **kwargs)


def market_job(adapter, look=False, **kwargs):
    import black_market as bm

    class Trial(bm.BlackMarket):
        def _refuse(self, point):
            reason = super()._refuse(point)
            tab_row = self._img is not None and point[1] < .62 * self._img.shape[1]
            if reason is None and look and self._in_shop and not tab_row:
                return "chi xem"
            return reason

    return Trial(adapter, **kwargs)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("serial"), p.add_argument("job", choices=("ruins", "market", "recall"))
    p.add_argument("--look", action="store_true"), p.add_argument("--marches", type=int, default=0)
    p.add_argument("--recall", action="store_true"), p.add_argument("--ratio", type=float, default=1.5)
    a = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    logging.basicConfig(level=logging.WARNING)
    from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
    from live_event_boss import Recorder
    from phone_farm_adapter import PhoneFarmAdapter
    from troop_recall import TroopRecall

    dev = PhoneFarmAdapter(serial=a.serial)
    dev.connect()
    out = os.path.join(ROOT, "recordings", time.strftime(f"live_%Y%m%d_%H%M%S_{a.job}"))
    os.makedirs(out)
    adapter = Recorder(dev, out)
    print("OUT", out)
    cv2.imwrite(os.path.join(out, "start.png"), adapter.capture_game_area())
    unified = UnifiedTaskAdapter("quest_task", adapter)
    started = time.time()

    def call_home():
        if not unified._go_to_map():
            return "khong ra duoc ban do"
        return TroopRecall(adapter, to_map=unified._go_to_map, screenshot_dir=out,
                           on_recall=lambda: print("XE DANG VE")).call_home()

    if a.job == "recall":
        result = call_home()
    elif a.job == "ruins":
        result = ruins_job(adapter, a.look, a.marches, max_power_ratio=a.ratio, to_map=unified._go_to_map,
                           call_home=call_home if a.recall and not a.look else None, screenshot_dir=out).run()
    else:
        result = market_job(adapter, a.look, go_to_port=unified._go_to_port, screenshot_dir=out).run()
    print(result, f"{time.time() - started:.0f}s")
    time.sleep(1)
    cv2.imwrite(os.path.join(out, "end.png"), adapter.capture_game_area())


if __name__ == "__main__":
    main()
