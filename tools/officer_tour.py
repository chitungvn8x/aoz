"""Luot qua moi tab loai si quan va moi si quan, luu anh va ten doc duoc. KHONG dung the nao.

    .venv/Scripts/python.exe tools/officer_tour.py <serial>            may dang mo san trang Si quan
    .venv/Scripts/python.exe tools/officer_tour.py <serial> --open     tu di toi trang Si quan qua the nhiem vu
    them --all: ca si quan chua so huu;  --tabs 4,5: chi vai tab (chay tiep khi dut giua chung)
    .venv/Scripts/python.exe tools/officer_tour.py --dry-run <anh hoac thu muc>   khong can may: in ra se doc / bam gi

Chi bam duoc: hang tab tren cung, dai si quan duoi cung va ESC; moi cho khac bi Guard chan.
Ket qua: recordings/officers_<gio>/ (anh tung si quan, chan dung, names.png de xem dau tieng Viet, tour.json).
"""
import argparse
import glob
import json
import os
import sys
import time
from types import SimpleNamespace

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import officer_training as ot  # noqa: E402
from roi_adapter import get_viewport_insets  # noqa: E402
from screen_text import fold  # noqa: E402


class Blocked(RuntimeError):
    pass


class Guard:
    """Toa do da cat vien den. Bat cu cho bam nao ngoai tab va dai si quan deu la loi."""

    def __init__(self, adapter, sleep=time.sleep):
        self.adapter, self.sleep, self.top, self.height = adapter, sleep, 0, 0

    def look(self) -> np.ndarray:
        for _ in range(10):
            img = self.adapter.capture_game_area()
            if img is not None and getattr(img, "size", 0):
                self.top, bottom = get_viewport_insets(img.shape[0])
                img = img[self.top:img.shape[0] - bottom]
                self.height = img.shape[0]
                return img
            self.sleep(1)
        raise RuntimeError("khong chup duoc man hinh")

    def allowed(self, x: int, y: int) -> bool:
        tab = y <= 48 and 60 <= x <= 335
        return tab or self.height - 76 <= y < self.height and 0 <= x < 400

    def tap(self, x: int, y: int) -> None:
        if not self.allowed(x, y):
            raise Blocked(f"bam ({x}, {y}) ngoai tab / dai si quan")
        self.adapter.click(x, y + self.top)
        self.sleep(1.3)

    def drag(self, x0: int, x1: int) -> None:
        y = self.height - 45
        self.adapter.swipe(x0, y + self.top, x1, y + self.top, 1200)
        self.sleep(1.5)

    def back(self) -> None:
        self.adapter.send_key("{ESC}")
        self.sleep(1.5)


def page_of(img) -> ot.Page:
    """Nhin bang chinh code cua viec con: thanh menu duoi doc them lan nua khi OCR bo sot (khong nham thanh pho)."""
    return ot.classify(*ot.OfficerTraining(SimpleNamespace(capture_game_area=lambda: img), {})._look())


def tab_name(img) -> str:
    return max(ot.tab_labels(img), key=lambda t: len(fold(t)))


def ensure_page(guard: Guard) -> np.ndarray:
    """Bam trung mot o la co the mo trang khac: ESC toi da hai lan, van khong ve thi dung han."""
    for turn in range(6):
        img = guard.look()
        page = page_of(img)
        if page == ot.Page.OFFICERS:
            return img
        if page in (ot.Page.HOME, ot.Page.RING):
            break                                    # ESC o thanh pho se mo bang Thoat game
        if turn in (2, 4):
            guard.back()
        else:
            guard.sleep(1)
    raise RuntimeError(f"khong con o trang Si quan ({page.value}); mo lai trang roi chay tiep")


def strip_view(guard: Guard) -> np.ndarray:
    """Trang si quan khi dai da hien du o (vua doi tab thi trong vai giay)."""
    for _ in range(8):
        img = ensure_page(guard)
        if ot.strip_ready(img):
            return img
        guard.sleep(.7)
    raise RuntimeError("dai si quan khong hien")


def drag_on(guard: Guard, before: np.ndarray) -> bool:
    """Keo dai sang trai. False = da het. Troi qua tay (khong con thay o cuoi cung cu) thi keo nguoc lai mot chut."""
    last = ot.card_face(before, ot.strip_cards(before)[-1][0])
    guard.drag(330, 90)
    after = guard.look()
    if float(cv2.absdiff(before[-70:], after[-70:]).mean()) < 4:
        return False
    for _ in range(2):
        if ot.face_match(after[-70:], last) >= .85:
            break
        print("  keo qua tay: lui lai")
        guard.drag(120, 240)
        after = guard.look()
    return True


def walk_tab(guard: Guard, index: int, save, found: list, everyone: bool) -> None:
    """Them vao `found` moi si quan mot dong {tab, name, owned, file, portrait}. Dai luon mo o dau khi vua doi tab."""
    faces, count, previous = [], 0, ""
    for _ in range(15):
        view = strip_view(guard)
        cards = ot.strip_cards(view)
        for x, owned in cards:
            crop = ot.card_face(view, x)
            if not (owned or everyone) or any(ot.face_match(ot.card_face(view, x, 30), old) >= .9 for old in faces):
                continue
            faces.append(crop)
            guard.tap(x, guard.height - 45)
            for _try in range(3):
                shot = ensure_page(guard)
                name = ot.read_names(shot)[0]
                if fold(name) and fold(name) != previous:
                    break
                guard.sleep(.5)                      # ten cu con tren man hinh
            previous, count = fold(name), count + 1
            key = f"tab{index + 1}_{count:02d}"
            h = view.shape[0]
            found.append({"tab": index + 1, "name": name, "owned": owned, "file": save(shot, key),
                          "portrait": save(view[h - 76:h - 4, max(0, x - 40):x + 41], key + "_portrait")})
            print(f"  {found[-1]}")
        if not everyone and not any(owned for _, owned in cards[-2:]):
            break                                    # si quan chua co luon dung sau si quan da co
        if not drag_on(guard, view):
            break


def tour(guard: Guard, save, result: dict, tabs=(1, 2, 3, 4, 5), everyone: bool = False) -> dict:
    ensure_page(guard)
    guard.tap(ot.TAB_X[1 if tabs[0] != 2 else 0], 25)   # roi tab dang mo de dai si quan ve dau
    for tab in tabs:
        guard.tap(ot.TAB_X[tab - 1], 25)
        img = strip_view(guard)
        label = tab_name(img)
        print(f"Tab {tab}: {label}")
        result["tabs"].append({"tab": tab, "label": label, "file": save(img, f"tab{tab}_00")})
        walk_tab(guard, tab - 1, save, result["officers"], everyone)
    return result


def name_sheet(folder: str, result: dict) -> None:
    """Moi dong: chu tab / ten si quan phong to, de nguoi xem go dung dau tieng Viet vao officers.json."""
    rows = []
    for item in result["tabs"] + result["officers"]:
        img = cv2.imread(os.path.join(folder, item["file"]))
        part = img[0:48, 60:340] if "label" in item else img[60:92, 0:280]
        part = cv2.resize(cv2.resize(part, (280, 48 if "label" in item else 32)), None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        part = cv2.copyMakeBorder(part, 2, 2, 170, 0, cv2.BORDER_CONSTANT)
        cv2.putText(part, item["file"][:-4], (4, 40), 0, .7, (0, 255, 255), 2)
        rows.append(part)
    if rows:
        cv2.imwrite(os.path.join(folder, "names.png"), cv2.vconcat(rows))


def dry_run(path: str) -> list:
    """Doc cac anh da luu (rong 400 hoac anh goc) va cho biet se bam gi."""
    files = sorted(sum((glob.glob(os.path.join(path, e)) for e in ("*.png", "*.jpg")), [])) if os.path.isdir(path) else [path]
    report = []
    for name in files:
        img = cv2.imread(name)
        if img is None:
            continue
        if img.shape[1] != 400:
            img = cv2.resize(img, (400, round(img.shape[0] * 400 / img.shape[1])), interpolation=cv2.INTER_AREA)
        top, bottom = get_viewport_insets(img.shape[0])
        img = img[top:img.shape[0] - bottom]
        page = page_of(img)
        line = {"file": os.path.basename(name), "page": page.value}
        if page == ot.Page.OFFICERS:
            line.update(tab=tab_name(img), name=ot.read_names(img)[0], cards=ot.strip_cards(img))
        report.append(line)
        print(line)
    return report


def main():
    p = argparse.ArgumentParser()
    p.add_argument("serial", nargs="?")
    p.add_argument("--open", action="store_true")
    p.add_argument("--all", action="store_true")
    p.add_argument("--tabs", default="1,2,3,4,5")
    p.add_argument("--dry-run", metavar="PATH")
    a = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    if a.dry_run:
        dry_run(a.dry_run)
        return
    if not a.serial:
        p.error("can serial cua may, hoac --dry-run <anh>")
    tabs = [int(t) for t in a.tabs.split(",")]
    if not tabs or not all(1 <= t <= 5 for t in tabs):
        p.error("--tabs: cac so 1..5")
    from phone_farm_adapter import PhoneFarmAdapter
    device = PhoneFarmAdapter(serial=a.serial)
    device.connect()
    folder = os.path.join(ROOT, "recordings", time.strftime("officers_%Y%m%d_%H%M%S"))
    os.makedirs(folder)
    print("OUT", folder)

    def save(img, name):
        cv2.imwrite(os.path.join(folder, name + ".png"), img)
        return name + ".png"

    if a.open:
        from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
        job = ot.OfficerTraining(device, {}, go_to_start=UnifiedTaskAdapter("quest_task", device)._go_to_command,
                                 screenshot_dir=folder)
        job._deadline = job.clock() + 600
        job._open_page()
    started, result = time.time(), {"tabs": [], "officers": []}
    try:
        tour(Guard(device), save, result, tabs, a.all)
    finally:
        with open(os.path.join(folder, "tour.json"), "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=1)
        name_sheet(folder, result)
        print(f"{len(result['officers'])} si quan, {time.time() - started:.0f}s, OUT {folder}")


if __name__ == "__main__":
    main()
