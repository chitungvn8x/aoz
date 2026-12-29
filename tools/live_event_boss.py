"""Chay that rieng su kien Mat the chu mau, luu anh truoc moi thao tac.

    .venv/Scripts/python.exe tools/live_event_boss.py <serial> [--look]     (--look: chi chup, khong bam)
"""
import argparse
import importlib
import os
import sys
import time

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


class Recorder:
    def __init__(self, target, out):
        self._t, self._out, self._n, self._last = target, out, 0, None

    def __getattr__(self, name):
        return getattr(self._t, name)

    def capture_game_area(self, *a, **k):
        self._last = self._t.capture_game_area(*a, **k)
        return self._last

    def _save(self, kind, point=None):
        self._n += 1
        if self._n > 160:
            raise InterruptedError("Qua nhieu thao tac")
        if self._last is not None:
            img = self._last.copy()
            if point:
                cv2.circle(img, point, 14, (255, 0, 255), 3)
            cv2.imwrite(os.path.join(self._out, f"{self._n:03d}_{kind}.png"), img)

    def click(self, x, y):
        self._save("click", (int(x), int(y)))
        return self._t.click(x, y)

    def send_key(self, key):
        self._save("key")
        return self._t.send_key(key)


def main(module="event_boss", name="EventBoss"):
    p = argparse.ArgumentParser()
    p.add_argument("serial"), p.add_argument("--look", action="store_true")
    a = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    boss_class = getattr(importlib.import_module(module), name)
    from monster_task import MonsterConfig, MonsterTask
    from phone_farm_adapter import PhoneFarmAdapter
    dev = PhoneFarmAdapter(serial=a.serial)
    dev.connect()
    out = os.path.join(ROOT, "recordings", time.strftime("live_%Y%m%d_%H%M%S_") + module)
    os.makedirs(out)
    adapter = Recorder(dev, out)
    print("OUT", out)
    task = MonsterTask(adapter, MonsterConfig())
    img = adapter.capture_game_area()
    cv2.imwrite(os.path.join(out, "start.png"), img)
    print("Man hinh dau:", img.shape, task._detect_state(img))
    if a.look:
        return
    boss = boss_class(adapter, screenshot_dir=out, on_recall=lambda: print("DA THU QUAN"))
    boss.leave()                       # lan chay truoc co the dung giua chung
    ok, state = task._ensure_world_map()
    print("Ban do:", ok, state)
    if ok:
        started = time.time()
        print(boss.run(), f"{time.time() - started:.0f}s")
    time.sleep(1)
    cv2.imwrite(os.path.join(out, "end.png"), adapter.capture_game_area())


if __name__ == "__main__":
    main()
