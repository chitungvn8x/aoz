"""Chay that rieng viec Thang chuc binh si, luu anh truoc moi thao tac.

    .venv/Scripts/python.exe tools/live_soldier_promotion.py <serial> [--amount 3] [--gate-only] [--collect-only]

--amount N: chi de thu, ha so luong xuong N linh truoc khi gui (chay that thi giu so game dien san).
--gate-only: chi keo toi cong, khong bam gi.   --collect-only: nhan linh xong thi thoi.
--no-level: coi nhu khong co linh cap I / II, de thu duong thoat.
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

from live_event_boss import Recorder  # noqa: E402


def main():
    p = argparse.ArgumentParser()
    p.add_argument("serial"), p.add_argument("--amount", type=int, default=0)
    p.add_argument("--gate-only", action="store_true"), p.add_argument("--collect-only", action="store_true")
    p.add_argument("--no-level", action="store_true")
    a = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    logging.basicConfig(level=logging.WARNING)
    import soldier_promotion as sp
    from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
    from phone_farm_adapter import PhoneFarmAdapter

    if a.no_level:
        sp.MAX_LEVEL = 0

    class Trial(sp.SoldierPromotion):
        def _promote(self):
            if a.collect_only:
                raise sp._End("NONE", "chi thu nhan linh")
            super()._promote()

        def _send(self, troop):
            if a.amount:
                self._lower(a.amount)
            return super()._send(troop)

        def _knob(self):
            """x cua nut do tren thanh keo (65 = so 0, 283 = toi da)."""
            img = self._see()[0]
            y = img.shape[0] - 98
            hsv = cv2.cvtColor(img[y - 12:y + 12, 55:295], cv2.COLOR_BGR2HSV)
            red = ((hsv[..., 0] < 10) | (hsv[..., 0] > 170)) & (hsv[..., 1] > 130) & (hsv[..., 2] > 90)
            xs = red.any(axis=0).nonzero()[0]
            return 55 + int(xs.mean()) if len(xs) else 283

        def _lower(self, wanted):
            """Keo nut do ve 0 roi bam +; dung lai neu so luong khong ha duoc."""
            h = self._see()[0].shape[0]
            y = h - 98
            for _ in range(4):
                knob = self._knob()
                if knob < 72:
                    break
                self._swipe((knob, y), (15, y), "ha so luong")
            for _ in range(wanted):
                self._tap((311, y), "+")
                self.sleep_fn(.5)
            knob = self._knob()
            print("NUT KEO:", knob)
            if knob >= 72:
                self._fail("amount_not_lowered", f"thử: số lượng chưa hạ được (nút kéo ở {knob})")

    dev = PhoneFarmAdapter(serial=a.serial)
    dev.connect()
    out = os.path.join(ROOT, "recordings", time.strftime("live_%Y%m%d_%H%M%S_promotion"))
    os.makedirs(out)
    adapter = Recorder(dev, out)
    print("OUT", out)
    cv2.imwrite(os.path.join(out, "start.png"), adapter.capture_game_area())
    unified = UnifiedTaskAdapter("quest_task", adapter)
    started = time.time()
    if a.gate_only:
        print("ve vi tri goc:", unified._go_to_gate(), f"{time.time() - started:.0f}s")
        img = adapter.capture_game_area()
        gate = sp.find_gate(img)
        print("cong:", gate, "bong bong:", sp.find_bubble(img), "dang chay:", gate and sp.is_running(img, gate))
    else:
        class Print:
            def mark_busy(self, seconds):
                print("NHO GIO XONG:", seconds)
        print(Trial(adapter, Print(), go_to_gate=unified._go_to_gate, to_map=unified._go_to_map, screenshot_dir=out).run(),
              f"{time.time() - started:.0f}s")
    time.sleep(1)
    cv2.imwrite(os.path.join(out, "end.png"), adapter.capture_game_area())


if __name__ == "__main__":
    main()
