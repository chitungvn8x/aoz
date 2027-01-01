"""Gom anh cac trang mua / ban / doi cua cho den va cua hang xu Z de nguoi choi chon mon can giao dich.

CHI XEM: khong gui click / vuot / phim nao vao game, khong mua ban gi. Nguoi choi tu mo cua hang, chuyen tab, cuon va
doi thanh pho; anh moi duoc luu khi dang o dung trang, man hinh dung yen va hang khac cac anh da luu.

    .venv\\Scripts\\python.exe tools\\collect_shop_shots.py

Lay tu anh bot da luu (khong can dien thoai); bot chi chup khi gap truc trac nen anh co bang che xep vao nhom "khac":

    .venv\\Scripts\\python.exe tools\\collect_shop_shots.py --from-bot

Ket qua: recordings\\<ngay>_gom_anh_cua_hang\\{cho_den,xu_z}\\*.png va cho_den_tong_hop_*.jpg, xu_z_tong_hop_*.jpg co ten anh.
"""
from __future__ import annotations

import argparse
import glob
import math
import os
import sys
import time
from typing import Dict, List, Optional, Tuple

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import black_market as bm  # noqa: E402
import z_coin_shop as zc  # noqa: E402
from roi_adapter import detect_viewport_insets  # noqa: E402
from screen_text import read_text  # noqa: E402

# Cho den: tab ban luon la bon loai tai nguyen nen mot anh la du.
LIMITS: Dict[str, Dict[str, int]] = {"cho_den": {"mua": 14, "ban": 1, "doi": 14}, "xu_z": {"mua": 16, "ban": 12}}
TITLES = {"cho_den": "Chợ đen", "xu_z": "Xu Z"}
TAB_NAMES = {"mua": "Mua", "ban": "Bán", "doi": "Đổi", "khac": "Khác"}
OTHER = 15              # chi khi lay tu anh co san: trang cua hang co bang che len
_PAGES = {bm.Page.BUY: "mua", bm.Page.SELL: "ban", bm.Page.SWAP: "doi"}
_Z_PAGES = {zc.Page.BUY: "mua", zc.Page.SELL: "ban"}
STILL = 3.0             # khac nhau trung binh giua hai khung lien tiep: nho hon = man hinh dung yen
SAME = 2.5              # khac nhau voi anh da luu: nho hon = cung hang, khong luu lai


def which_page(img: np.ndarray) -> Optional[Tuple[str, str]]:
    """(cua hang, tab) cua anh rong 400, tab "khac" khi co bang che; None khi khong o trong cua hang."""
    text = read_text(img)
    if text.find("khong co dao cu de ban", (.1, .4, .9, .7), .7):        # cua hang xu Z dang tai, chua hien hang
        return None
    page = bm.classify(img, text)
    if page in _PAGES:
        return "cho_den", _PAGES[page]
    z_page = zc.classify(img, text)
    if z_page in _Z_PAGES:
        return "xu_z", _Z_PAGES[z_page]
    if z_page in zc.IN_SHOP and (z_page != zc.Page.CONFIRM or text.find("cua hang quy doi", (.25, 0, .75, .06), .7)):
        return "xu_z", "khac"
    return ("cho_den", "khac") if page in bm.IN_SHOP else None


def goods(img: np.ndarray) -> np.ndarray:
    """Phan o hang (bo dong ho, so tien, tab), thu nho de so sanh."""
    h, w = img.shape[:2]
    area = img[int(.62 * w):int(.96 * h)]
    return cv2.resize(cv2.cvtColor(area, cv2.COLOR_BGR2GRAY), (100, 140), interpolation=cv2.INTER_AREA).astype(np.float32)


def normal(raw: np.ndarray) -> np.ndarray:
    return cv2.resize(raw, (400, round(raw.shape[0] * 400 / raw.shape[1])), interpolation=cv2.INTER_AREA)


class Collector:
    def __init__(self, out: str, limits: Dict[str, Dict[str, int]] = LIMITS):
        self.out, self.limits = out, limits
        self.saved: Dict[Tuple[str, str], List[np.ndarray]] = {(s, t): [] for s, tabs in limits.items() for t in tabs}
        self.files: Dict[str, List[str]] = {s: [] for s in limits}
        self._last: Optional[np.ndarray] = None
        self._told = None

    def full(self) -> bool:
        return all(len(self.saved[s, t]) >= n for s, tabs in self.limits.items() for t, n in tabs.items())

    def progress(self) -> str:
        return " | ".join(f"{TITLES[s]} {sum(len(self.saved[s, t]) for t in tabs)}/{sum(tabs.values())} ("
                          + ", ".join(f"{TAB_NAMES[t]} {len(self.saved[s, t])}/{n}" for t, n in tabs.items()) + ")"
                          for s, tabs in self.limits.items())

    def add(self, raw: np.ndarray, still: bool = False) -> Optional[str]:
        """Xem mot khung hinh, luu neu la hang moi. still: anh roi, khong can cho khung sau giong khung truoc."""
        img = normal(raw)
        now, before = goods(img), self._last
        self._last = now
        if not still and (before is None or float(np.abs(now - before).mean()) > STILL):
            return None                                   # dang cuon / dang chuyen trang
        if any(float(np.abs(now - old).mean()) < SAME for known in self.saved.values() for old in known):
            return None
        where = which_page(img)
        if where is None or where not in self.saved:
            return None
        shop, tab = where
        known = self.saved[where]
        if len(known) >= self.limits[shop][tab]:
            if self._told != where:
                print(f"  {TITLES[shop]} - {TAB_NAMES[tab]}: đã đủ ảnh, chuyển sang tab khác nhé.")
                self._told = where
            return None
        known.append(now)
        name = f"{tab}_{len(known):02d}"
        os.makedirs(os.path.join(self.out, shop), exist_ok=True)
        path = os.path.join(self.out, shop, name + ".png")
        ok, data = cv2.imencode(".png", raw)
        if not ok:
            raise OSError(f"không ghi được {path}")
        data.tofile(path)
        self.files[shop].append(path)
        print(f"  + {TITLES[shop]} {name}   {self.progress()}")
        return path

    def sheets(self, per_row: int = 4, per_sheet: int = 8) -> List[str]:
        """Anh tong hop co ten tung anh, de chon nhanh."""
        made = []
        for shop, files in self.files.items():
            files = sorted(files)
            for k in range(0, len(files), per_sheet):
                cells = []
                for path in files[k:k + per_sheet]:
                    shot = normal(cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR))
                    shot = cv2.copyMakeBorder(shot[:820], 40, max(0, 820 - shot.shape[0]), 5, 5, cv2.BORDER_CONSTANT)
                    cv2.putText(shot, os.path.basename(path)[:-4], (12, 30), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 255, 255), 2)
                    cells.append(shot)
                while len(cells) % per_row:
                    cells.append(np.zeros_like(cells[0]))
                sheet = np.vstack([np.hstack(cells[i:i + per_row]) for i in range(0, len(cells), per_row)])
                path = os.path.join(self.out, f"{shop}_tong_hop_{k // per_sheet + 1}.jpg")
                cv2.imencode(".jpg", sheet, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tofile(path)
                made.append(path)
        return made


def watch(collector: Collector, phone, every: float) -> None:
    failures = 0
    while not collector.full():
        started = time.time()
        try:
            raw = phone.capture_raw()
            failures = 0
        except Exception as e:                            # wifi chap chon: thu lai, khong mat anh da gom
            failures += 1
            print(f"  Chưa chụp được màn hình ({type(e).__name__}), thử lại...")
            if failures >= 10:
                print("Mất kết nối điện thoại.")
                return
            time.sleep(2)
            continue
        top, bottom = detect_viewport_insets(raw) or (0, 0)
        collector.add(raw[top:raw.shape[0] - bottom])
        time.sleep(max(0.0, every - (time.time() - started)))
    print("Đã đủ ảnh cả hai loại.")


def read_folders(collector: Collector, folders: List[str]) -> None:
    paths = [p for folder in folders for p in glob.glob(os.path.join(folder, "**", "*.png"), recursive=True)]
    paths.sort(key=os.path.getmtime, reverse=True)        # moi nhat truoc
    print(f"Có {len(paths)} ảnh để xem. Bấm Ctrl+C để dừng sớm, ảnh đã gom vẫn được giữ.")
    for i, path in enumerate(paths, 1):
        if i % 100 == 0:
            print(f"  đã xem {i}/{len(paths)} ảnh")
        try:
            raw = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        except (OSError, cv2.error, ValueError):          # anh hong, hoac bot vua xoa bot anh cu
            continue
        if raw is not None and raw.shape[0] > 1.8 * raw.shape[1] and raw.shape[1] >= 360:
            collector.add(raw, still=True)


def main() -> None:
    p = argparse.ArgumentParser(description="Gom ảnh chợ đen và cửa hàng xu Z (chỉ xem, không bấm gì)")
    p.add_argument("--serial", default="", help="bỏ trống: tự nhận, hoặc hỏi khi có nhiều máy")
    p.add_argument("--from-folder", nargs="+", default=[], help="lấy từ thư mục ảnh có sẵn thay vì điện thoại")
    p.add_argument("--from-bot", action="store_true", help="lấy từ ảnh bot đã lưu trong thư mục logs của app")
    p.add_argument("--out", default="")
    p.add_argument("--every", type=float, default=.7, help="giây giữa hai lần xem")
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    a = p.parse_args()
    out = a.out or os.path.join(ROOT, "recordings", time.strftime("%Y%m%d_%H%M%S_gom_anh_cua_hang"))
    folders = list(a.from_folder) + ([os.path.join(ROOT, "logs")] if a.from_bot else [])
    collector = Collector(out, {s: {**tabs, "khac": OTHER} for s, tabs in LIMITS.items()} if folders else LIMITS)
    try:
        if folders:
            read_folders(collector, folders)
        else:
            from phone_farm_adapter import PhoneFarmAdapter, find_adb
            from tools.action_recorder import choose_phone, list_phones, phone_names
            serial = a.serial
            if not serial:
                adb = find_adb() or "adb"
                phones = list_phones(adb)
                serial = choose_phone(phones, names=phone_names(adb, phones))[1]
            phone = PhoneFarmAdapter(serial=serial)
            phone.connect()
            print("Đang xem. Mở chợ đen hoặc cửa hàng xu Z, chuyển từng tab, cuộn chậm và dừng 2 giây mỗi đoạn.\n"
                  "Hết hàng thì sang thành phố khác rồi mở tiếp. Bấm Ctrl+C để dừng; tự dừng khi đủ.")
            watch(collector, phone, a.every)
    except KeyboardInterrupt:
        print("\nĐã dừng.")
    print(collector.progress())
    if any(collector.files.values()):
        collector.sheets()
        print("Ảnh ở:", out)
    else:
        print("Chưa lưu được ảnh nào.")


if __name__ == "__main__":
    main()
