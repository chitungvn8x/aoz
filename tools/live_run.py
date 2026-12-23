"""Chay that mot task tren dien thoai, luu anh truoc moi thao tac (chi dung khi nguoi dung da dong y).

    .venv/Scripts/python.exe tools/live_run.py <serial> <task_key> [--max-s 540] [--dry-run]
"""
import argparse
import json
import os
import sys
import time

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


class RecordingAdapter:
    """Bao quanh adapter that: ghi lai anh cuoi + thao tac; vuot max_actions thi dung han."""

    def __init__(self, target, out, max_actions=500):
        self._t, self._out, self._n, self._last, self._max = target, out, 0, None, max_actions
        self.actions = []

    def __getattr__(self, name):
        return getattr(self._t, name)

    def capture(self, *a, **k):
        self._last = self._t.capture(*a, **k)
        return self._last

    def _record(self, kind, *args):
        self._n += 1
        if self._n > self._max:
            raise InterruptedError("Vuot so thao tac toi da cua lan chay thu")
        if self._last is not None:
            img = self._last.copy()
            if kind == "click":
                cv2.circle(img, tuple(map(int, args[:2])), 14, (255, 0, 255), 3)
            elif kind == "swipe":
                cv2.arrowedLine(img, tuple(map(int, args[:2])), tuple(map(int, args[2:4])), (255, 0, 255), 4)
            cv2.imwrite(os.path.join(self._out, f"{self._n:03d}_{kind}.jpg"), img, [1, 85])
            cv2.imwrite(os.path.join(self._out, f"{self._n:03d}_raw.png"), self._last)
        self.actions.append({"n": self._n, "t": round(time.time(), 2), "kind": kind, "args": args})
        with open(os.path.join(self._out, "actions.json"), "w", encoding="utf-8") as f:
            json.dump(self.actions, f)

    def click(self, x, y):
        self._record("click", x, y)
        return self._t.click(x, y)

    def swipe(self, *a, **k):
        self._record("swipe", *a)
        return self._t.swipe(*a, **k)

    def android_keyevent(self, code):
        self._record("key", code)
        return self._t.android_keyevent(code)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("serial"), p.add_argument("task_key")
    p.add_argument("--max-s", type=float, default=540)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--config", default="{}", help="JSON ghi de cau hinh mac dinh")
    p.add_argument("--username", default=""), p.add_argument("--city-name", default="")
    p.add_argument("--resume", action="store_true"), p.add_argument("--leave-unlinked", action="store_true")
    a = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    from phone_farm_adapter import PhoneFarmAdapter
    from city_expansion_task import CityExpansionConfig, CityExpansionTask, Screen, recognise
    dev = PhoneFarmAdapter(serial=a.serial)
    dev.connect()
    out = os.path.join(ROOT, "recordings", time.strftime("live_%Y%m%d_%H%M%S_") + a.task_key)
    os.makedirs(out)
    adapter = RecordingAdapter(dev, out)
    if a.task_key == "account_creation":
        # Khong doc va khong nhap mat khau: den form thi task cho nguoi dung tu nhap tren dien thoai.
        from account_creation_task import AccountCreationConfig, AccountCreationTask
        task = AccountCreationTask(adapter, AccountCreationConfig(
            max_runtime_s=a.max_s, username=a.username, city_name=a.city_name, resume=a.resume,
            leave_unlinked=a.leave_unlinked, wait_user_s=3000))
        task.run()
        time.sleep(1)
        cv2.imwrite(os.path.join(out, "end.png"), adapter.capture())
        return print(task.last_result())
    first = adapter.capture()
    screen = recognise(first)[1]
    print("OUT", out, first.shape, "man hinh dau:", screen.value)
    if screen not in (Screen.CITY, Screen.DIALOG, Screen.EVENT, Screen.CONQUER, Screen.FEATURE, Screen.BATTLE_LOST, Screen.BATTLE_WON, Screen.OFFER) and a.task_key != "monster_task":
        sys.exit("Khong o Thanh pho chinh -> khong chay")
    if a.task_key in ("read_email_task", "quest_task", "monster_task"):       # qua dung lop ma App dung, cau hinh mac dinh
        from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
        from aoz_desktop.core.task_registry import TaskRegistry
        config = {**(TaskRegistry().get_default_config(a.task_key) or {}), **json.loads(a.config)}
        result = UnifiedTaskAdapter(a.task_key, adapter).execute(config)
        time.sleep(1)
        cv2.imwrite(os.path.join(out, "end.png"), adapter.capture())
        return print(result)
    if a.task_key == "city_expansion_task":
        task = CityExpansionTask(adapter, CityExpansionConfig(max_runtime_s=a.max_s, dry_run=a.dry_run))
    elif a.task_key in ("revival_plan_task", "seven_day_plan_task"):
        import importlib
        from aoz_desktop.core.task_registry import ADR0005_CONFIG_MAPPING, TASK_CLASS_MAPPING
        config = getattr(importlib.import_module(ADR0005_CONFIG_MAPPING[a.task_key][0]), ADR0005_CONFIG_MAPPING[a.task_key][1])()
        for name, value in (("max_runtime_s", a.max_s), ("dry_run", a.dry_run)):
            if hasattr(config, name):
                setattr(config, name, value)
        task = getattr(importlib.import_module(TASK_CLASS_MAPPING[a.task_key][0]), TASK_CLASS_MAPPING[a.task_key][1])(adapter, config)
    else:
        from city_development_task import CityDevelopmentConfig, CityDevelopmentTask
        task = CityDevelopmentTask(adapter, CityDevelopmentConfig(max_runtime_s=a.max_s, dry_run=a.dry_run))
    task.run()
    time.sleep(1)
    cv2.imwrite(os.path.join(out, "end.png"), adapter.capture())
    print(task.last_result())


if __name__ == "__main__":
    main()
