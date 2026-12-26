"""Khao sat zone cua task Nang cap cong trinh: nhan dien tung cong trinh, KHONG bao gio bam nut nang cap.

    .venv/Scripts/python.exe tools/zone_survey.py <serial> [--open] [--zones ZONE_05_RESOURCE_A,...] [--wait-s 1800]

Khong co --open: chi di toi tung zone, chup va khoanh cac cong trinh nhan ra (khong bam vao cong trinh nao).
Co --open: bam vao tung cong trinh, mo bang nang cap de doc ten + cap that, roi ESC. Khi bang nang cap dang mo thi
moi cu bam deu bi chan (GuardedAdapter), ke ca do task goi.
--points <json>: thay vi mau nhan dien, bam cac diem chi dinh {"from": thu muc khao sat truoc, "points": {zone:
[[x, y, ten doan]]}}; vi tri duoc tim lai bang chinh manh anh cat tu lan khao sat do.
Ket qua: recordings/zones_<gio>/ (anh + survey.json).
"""
import argparse
import json
import os
import re
import sys
import time

import cv2

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from screen_text import read_text  # noqa: E402


class UpgradeTapBlocked(RuntimeError):
    pass


def panel_open(img) -> bool:
    text = read_text(img)
    return bool(text.find("hieu qua cap tiep theo", (.1, .40, .9, .65), .66)
                or text.find("lap tuc hoan thanh", (0, .85, .6, 1), .6)
                or text.find("nang cap", (.5, .90, 1, 1), .7))


def read_panel(img):
    """(ten cong trinh, cap hien tai) tren bang nang cap."""
    h = img.shape[0]
    title = " ".join(t for t, _ in read_text(img, (.2, 0, .8, .10), 4).line_texts()).strip()
    level = None
    for x0, x1, minus in ((.33, .485, 0), (.52, .68, 1)):       # "Lv.6 > Lv.7": doc so trai, khong duoc thi so phai - 1
        for scale in (3, 4, 5):
            row = " ".join(t for t, _ in read_text(img, (x0, .36, x1, .44), scale).line_texts())
            hit = re.search(r"[Ll][vVyY][.,: ]*(\d{1,2})", row)
            if hit and level is None:
                level = int(hit.group(1)) - minus
    return title, level


class GuardedAdapter:
    """Chuyen tiep moi thu cho adapter that, nhung khong cho bam khi bang nang cap dang mo."""

    TAPS = ("click", "android_tap", "tap", "double_click", "long_press")

    def __init__(self, target):
        self._t = target
        self.taps = 0

    def __getattr__(self, name):
        value = getattr(self._t, name)
        if name not in self.TAPS or not callable(value):
            return value

        def guarded(*args, **kwargs):
            img = self._t.capture()
            if img is None or panel_open(img):
                raise UpgradeTapBlocked(f"Chan {name}{args}: bang nang cap dang mo hoac khong chup duoc man hinh")
            self.taps += 1
            return value(*args, **kwargs)
        return guarded


def best_per_spot(cands):
    """Nhieu mau cung khop mot cho: giu mau diem cao nhat."""
    kept = []
    for c in sorted(cands, key=lambda c: -c.confidence):
        if all(abs(c.screen_x - k.screen_x) > 30 or abs(c.screen_y - k.screen_y) > 30 for k in kept):
            kept.append(c)
    return kept


def main():
    p = argparse.ArgumentParser()
    p.add_argument("serial")
    p.add_argument("--open", action="store_true")
    p.add_argument("--zones", default="")
    p.add_argument("--points", default="")
    p.add_argument("--wait-s", type=float, default=1800)
    a = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    import city_expansion_task as ce
    from building_upgrade_task import BuildingUpgradeConfig, BuildingUpgradeTask
    from phone_farm_adapter import PhoneFarmAdapter
    from roi_adapter import ReferenceFrame

    raw = PhoneFarmAdapter(serial=a.serial)
    raw.connect()
    view, start, last = ReferenceFrame(raw), time.time(), None
    while True:                       # chi nhin, khong cham vao may cho toi khi nguoi dung mo game o thanh pho
        img = view.capture()
        seen = "KHOA/TAT" if img is None or img.mean() < 4 else ce.recognise(img)[1].value
        if seen != last:
            print("MAN HINH", seen)
            last = seen
        if seen == "CITY":
            break
        if time.time() - start > a.wait_s:
            sys.exit("Het gio cho: phone chua o Thanh pho chinh")
        time.sleep(5)

    out = os.path.join(ROOT, "recordings", time.strftime("zones_%Y%m%d_%H%M%S"))
    os.makedirs(out)
    dev = GuardedAdapter(raw)
    task = BuildingUpgradeTask(dev, BuildingUpgradeConfig(verify_zone_swipes=True))
    zones = [z for z in a.zones.split(",") if z] or list(task.navigator.zones)
    types = sorted({b for z in task.navigator.zones.values() for b in z.candidate_buildings})
    report = {}

    def go(zone):
        if not task.reset_to_main_zone() and not task.reset_to_main_zone():
            print("RESET LOI", zone, task._error)
            return None
        task.navigator.navigate_to_zone(zone)
        time.sleep(1)
        return task._capture_screen()

    def scan(img, zone):
        found = []
        for t in types:
            task.scanner.target_building = t
            found += task.scanner.scan_current_view(img, zone_id=zone)
        return best_per_spot(found)

    def inspect(zone, n, nx, ny, row):
        """Bam cong trinh, mo bang nang cap de doc ten + cap, roi dong het."""
        try:
            task._click_norm(nx, ny)
            time.sleep(1.2)
            menu = task._capture_screen()
            cv2.imwrite(os.path.join(out, f"{zone}_{n:02d}_menu.jpg"), menu)
            up = task._match_up_menu(menu)
            row["result"] = "KHONG CO NUT NANG CAP"
            if up:
                task._click_norm(up[0], up[1])
                time.sleep(1.5)
                panel = task._capture_screen()
                cv2.imwrite(os.path.join(out, f"{zone}_{n:02d}_panel.jpg"), panel)
                row["result"] = "PANEL" if panel_open(panel) else "KHONG RO"
                row["title"], row["level"] = read_panel(panel)
        except UpgradeTapBlocked as e:
            row["result"] = f"CHAN: {e}"
        # Dong bang/menu; khong ESC khi thanh pho da trong (tranh hop thoat game).
        for _ in range(3):
            shot = task._capture_screen()
            if not panel_open(shot) and task._match_up_menu(shot) is None \
                    and ce.find_build_team_icon(shot, .66) is not None:
                break
            task._press_esc(confirmed_overlay=True)
            time.sleep(.8)

    if a.points:
        with open(a.points, encoding="utf-8") as f:
            plan = json.load(f)
        for zone, points in plan["points"].items():
            if a.zones and zone not in zones:
                continue
            old = cv2.imread(os.path.join(plan["from"], f"{zone}_raw.png"))
            now, rows = go(zone), []
            for n, (x, y, guess) in enumerate(points, 1):
                row = {"n": n, "guess": guess}
                patch = old[max(0, y - 32):y + 32, max(0, x - 32):x + 32]
                for attempt in range(2):
                    if now is None:
                        break
                    _, score, _, (px, py) = cv2.minMaxLoc(cv2.matchTemplate(now, patch, cv2.TM_CCOEFF_NORMED))
                    row["match"] = round(float(score), 2)
                    if score >= .55:
                        break
                    now = go(zone) if attempt == 0 else now
                if now is None or row["match"] < .55:
                    row["result"] = "MAT DAU"
                else:
                    sh, sw = now.shape[:2]
                    inspect(zone, n, (px + x - max(0, x - 32)) / sw, (py + y - max(0, y - 32)) / sh, row)
                    now = task._capture_screen()
                rows.append(row)
                print(zone, json.dumps(row, ensure_ascii=False))
            report[zone] = rows
            with open(os.path.join(out, "points.json"), "w", encoding="utf-8") as f:
                json.dump(report, f, ensure_ascii=False, indent=1)
        return print("XONG", out, "so lan bam:", dev.taps)

    for zone in zones:
        img = go(zone)
        if img is None:
            report[zone] = {"error": task._error}
            continue
        cands = scan(img, zone)
        expected = task.navigator.zones[zone].candidate_buildings
        note = img.copy()
        rows = []
        for n, c in enumerate(cands, 1):
            x, y, w, h = c.bbox
            colour = (0, 255, 0) if c.building_type in expected else (0, 0, 255)
            cv2.rectangle(note, (x, y), (x + w, y + h), colour, 2)
            cv2.putText(note, f"{n} {c.building_type[9:]} {c.confidence:.2f}", (max(0, x - 10), max(12, y - 4)),
                        cv2.FONT_HERSHEY_SIMPLEX, .4, colour, 1, cv2.LINE_AA)
            rows.append({"n": n, "type": c.building_type, "conf": round(float(c.confidence), 3), "x": int(c.screen_x),
                         "y": int(c.screen_y), "expected": c.building_type in expected})
        cv2.imwrite(os.path.join(out, f"{zone}_raw.png"), img)
        cv2.imwrite(os.path.join(out, f"{zone}.png"), note)
        missing = {}
        for t in sorted(set(expected) - {c.building_type for c in cands}):      # diem cao nhat cua mau bi thieu
            best = (0.0, 0, 0)
            for tpl, s in ((tpl, s) for _, tpl in task.store.get_templates(t) for s in (.95, 1.0, 1.05, 1.10, 1.20)):
                ts = cv2.resize(tpl, None, fx=s, fy=s)
                _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(img, ts, cv2.TM_CCOEFF_NORMED))
                best = max(best, (round(float(score), 3), int(x + ts.shape[1] // 2), int(y + ts.shape[0] // 2)))
            missing[t] = best
        print("ZONE", zone, "thieu:", missing)
        opened = {}
        for c, row in zip(cands, rows):
            opened[c.building_type] = opened.get(c.building_type, 0) + 1
            if a.open and opened[c.building_type] <= 2:              # hai cai moi loai la du de doi chieu ten
                try:
                    now = task._capture_screen()
                    task.scanner.target_building = c.building_type
                    near = [k for k in task.scanner.scan_current_view(now, zone_id=zone)
                            if abs(k.screen_x - c.screen_x) < 25 and abs(k.screen_y - c.screen_y) < 25]
                    if not near:                                  # camera da troi: ve lai zone
                        now = go(zone)
                        near = [] if now is None else [
                            k for k in task.scanner.scan_current_view(now, zone_id=zone)
                            if abs(k.screen_x - c.screen_x) < 40 and abs(k.screen_y - c.screen_y) < 40]
                    if not near:
                        row["result"] = "MAT DAU"
                    else:
                        sh, sw = now.shape[:2]
                        nx, ny, _, _ = near[0].get_safe_click_point(sw, sh)
                        inspect(zone, row["n"], nx, ny, row)
                except UpgradeTapBlocked as e:
                    row["result"] = f"CHAN: {e}"
                    task._press_esc(confirmed_overlay=True)
            print("  ", row)
        report[zone] = {"expected": expected, "found": rows, "missing": missing}
        with open(os.path.join(out, "survey.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
    print("XONG", out, "so lan bam:", dev.taps)


if __name__ == "__main__":
    main()
