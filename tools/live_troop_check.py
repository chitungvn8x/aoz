"""Chay that rieng viec doc quan o Xuong xe (troop_check), luu anh truoc moi thao tac. Khong thu, khong tuyen linh.

    .venv/Scripts/python.exe tools/live_troop_check.py <serial> [--menu]     (--menu: chup them menu nhanh)
"""
import argparse
import os
import sys
import time

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from live_event_boss import Recorder  # noqa: E402


class PrintLedger:
    def save(self, total, fleets, capacity):
        print(f"DOC DUOC: tong {total}, {fleets} xe, {capacity} moi xe -> {'DU' if total >= fleets * capacity else 'CHUA DU'}")

    def note_failure(self):
        print("KHONG DOC DUOC")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("serial"), p.add_argument("--menu", action="store_true")
    a = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
    from army_task import ArmyConfig, ArmyTask
    from phone_farm_adapter import PhoneFarmAdapter
    from troop_check import TroopCheck

    dev = PhoneFarmAdapter(serial=a.serial)
    dev.connect()
    out = os.path.join(ROOT, "recordings", time.strftime("live_%Y%m%d_%H%M%S_troop_check"))
    os.makedirs(out)
    adapter = Recorder(dev, out)
    print("OUT", out)
    cv2.imwrite(os.path.join(out, "start.png"), adapter.capture_game_area())
    army = ArmyTask(adapter, ArmyConfig())
    from entry_recovery import EntryRecovery, EntryState
    EntryRecovery(adapter).ensure_entry_state(EntryState.MAIN_CITY, max_attempts=3)      # nhu engine lam truoc moi task
    if not army._ensure_army_entry():
        print("Khong ve duoc thanh pho")
        return
    if a.menu:
        started = time.time()
        print("menu nhanh:", army._open_army_menu(), f"{time.time() - started:.1f}s")
        cv2.imwrite(os.path.join(out, "menu.png"), adapter.capture_game_area())
        print("dong menu:", army._close_army_menu(), f"{time.time() - started:.1f}s")
    unified = UnifiedTaskAdapter("army_task", adapter)
    started, moved = time.time(), []

    def go():
        unified._go_to_garage()
        moved.append(time.time() - started)

    print("ket qua:", TroopCheck(adapter, PrintLedger(), go_to_garage=go, screenshot_dir=out).run(),
          f"keo man hinh {moved[0]:.1f}s, tong {time.time() - started:.1f}s")
    time.sleep(1)
    cv2.imwrite(os.path.join(out, "end.png"), adapter.capture_game_area())
    print("con o thanh pho:", army._ensure_army_entry())


if __name__ == "__main__":
    main()
