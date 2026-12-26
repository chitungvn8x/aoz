"""Di het thanh pho, bam UP TUNG cong trinh (ke ca cung loai) bang chinh code cua task Xay dung. KHONG bam nang cap.

    .venv/Scripts/python.exe tools/building_tour.py <serial> --map            chup moi zone, ghep ban do, dem cong trinh
    .venv/Scripts/python.exe tools/building_tour.py <serial> --open <thu muc> bam UP tung cong trinh trong ban do do
    .venv/Scripts/python.exe tools/building_tour.py - --remap <thu muc>       ghep lai tu anh da chup (khong can phone)

Ket qua: recordings/tour_<gio>/ (map.json, world.png, opened.json, anh menu/bang tung cong trinh).
"""
import argparse
import json
import logging
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from building_upgrade_task import (BuildingUpgradeConfig, BuildingUpgradeResult, BuildingUpgradeTask,  # noqa: E402
                                   CandidateBuilding, camera_map, city_features, PANEL_TITLES,
                                   read_panel_building)
from zone_survey import GuardedAdapter, UpgradeTapBlocked, best_per_spot, panel_open, read_panel  # noqa: E402

def shift(a, b, moved: bool = False) -> object:
    """(dx, dy, votes): what stands at p in ``a`` stands at p + (dx, dy) in ``b``; None if they do not overlap.

    ``a``/``b``: pictures, or their city_features. ``moved``: the camera surely moved, so whatever
    stood still is a HUD icon and must not vote.
    """
    try:
        (ka, da), (kb, db) = (x if isinstance(x, tuple) else city_features(x) for x in (a, b))
        if da is None or db is None:
            return None
        pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(da, db, k=2)
    except cv2.error:
        return None
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < .8 * p[1].distance]
    d = np.array([kb[m.trainIdx] - ka[m.queryIdx] for m in good]).reshape(-1, 2)
    if moved:
        d = d[np.abs(d).max(axis=1) > 5]
    if len(d) < 15:
        return None
    near = np.abs(d[:, None] - d[None]).max(axis=2) < 4
    votes = near.sum(axis=1)
    best = int(np.argmax(votes))
    if votes[best] < 15:
        return None
    dx, dy = np.median(d[near[best]], axis=0)
    return float(dx), float(dy), int(votes[best])


def visible(x, y, w, h):
    """Cho bam duoc: khong nam duoi cac nut giao dien."""
    return .07 * w < x < .90 * w and .15 * h < y < .82 * h


def load_frames(folder):
    """{ten: anh}; khung giua duong co ten ZONE_xx_way1, zone that thi khong co duoi."""
    import glob
    return {os.path.basename(f)[:-4].replace("_raw", ""): cv2.imread(f)
            for f in sorted(glob.glob(os.path.join(folder, "ZONE_*.png"))) if re.search(r"_(raw|way\d)\.png$", f)}


def build_map(task, frames, out):
    types = sorted(PANEL_TITLES)
    found, t0 = {}, time.time()
    for z, img in frames.items():
        rows = []
        if "_way" in z:                                 # chi dung de noi cac zone, khong phai cho bot dung lai
            found[z] = []
            continue
        for t in types:
            task.scanner.target_building = t
            rows += task.scanner.scan_current_view(img, zone_id=z)
        found[z] = best_per_spot(rows)
    print(f"nhan dien {time.time() - t0:.0f}s")
    # Vi tri camera cua tung zone so voi zone dau, di theo cac zone chong len nhau.
    names = list(frames)
    links = {}
    pairs = [(a, b) for i, a in enumerate(names) for b in names[i + 1:]]
    feats = {z: city_features(img) for z, img in frames.items()}
    with ThreadPoolExecutor(4) as pool:
        for (a, b), s in zip(pairs, pool.map(lambda p: shift(feats[p[0]], feats[p[1]], moved=True), pairs)):
            if s:
                links[a, b], links[b, a] = s, (-s[0], -s[1], s[2])
    print(f"noi anh {time.time() - t0:.0f}s")
    origin, islands = {names[0]: (0.0, 0.0)}, []
    while True:
        step = max(((s[2], a, b) for (a, b), s in links.items() if a in origin and b not in origin), default=None)
        if step is None:
            rest = [z for z in names if z not in origin]
            if not rest:
                break
            islands.append(rest[0])                     # khong chong len phan da ghep: dat rieng mot cum o duoi
            origin[rest[0]] = (0.0, max(o[1] for o in origin.values()) + 1500)
            continue
        _, a, b = step
        origin[b] = (origin[a][0] - links[a, b][0], origin[a][1] - links[a, b][1])
    spots = []
    for z in names:
        h, w = frames[z].shape[:2]
        for c in found[z]:
            if not visible(c.screen_x, c.screen_y, w, h):
                continue
            wx, wy = c.screen_x + origin[z][0], c.screen_y + origin[z][1]
            # Hai cho trong cung mot anh khong bao gio la mot cong trinh; khac anh thi vi tri ghep lech toi ~35 px.
            near = sorted((np.hypot(s["x"] - wx, s["y"] - wy), i) for i, s in enumerate(spots)
                          if z not in {r["zone"] for r in s["seen"]})
            near = [spots[i] for d, i in near if d < (40 if spots[i]["seen"][0]["type"] == c.building_type else 18)]
            spot = near[0] if near else {"x": wx, "y": wy, "seen": []}
            if not near:
                spots.append(spot)
            spot["seen"].append({"zone": z, "type": c.building_type, "conf": round(float(c.confidence), 3),
                                 "x": int(c.screen_x), "y": int(c.screen_y)})
    for n, s in enumerate(sorted(spots, key=lambda s: (s["y"], s["x"])), 1):
        s["n"] = n
        s["type"] = max(s["seen"], key=lambda r: r["conf"])["type"]
        s["x"], s["y"] = float(s["x"]), float(s["y"])
        for z in found:                                 # zone nhin thay cho nay ma khong nhan ra
            if "_way" in z:
                continue
            h, w = frames[z].shape[:2]
            x, y = s["x"] - origin[z][0], s["y"] - origin[z][1]
            if visible(x, y, w, h) and z not in {r["zone"] for r in s["seen"]}:
                s.setdefault("missed_in", []).append([z, int(x), int(y)])
    spots.sort(key=lambda s: s["n"])
    x0 = int(min(o[0] for o in origin.values()))
    y0 = int(min(o[1] for o in origin.values()))
    h, w = next(iter(frames.values())).shape[:2]
    canvas = np.zeros((int(max(o[1] for o in origin.values())) - y0 + h, int(max(o[0] for o in origin.values())) - x0 + w, 3), np.uint8)
    for z, (ox, oy) in origin.items():
        top, bot, left, right = int(h * .14), int(h * .83), int(w * .06), int(w * .92)
        canvas[int(oy) - y0 + top:int(oy) - y0 + bot, int(ox) - x0 + left:int(ox) - x0 + right] = frames[z][top:bot, left:right]
    for s in spots:
        p = (int(s["x"]) - x0, int(s["y"]) - y0)
        cv2.circle(canvas, p, 5, (0, 0, 255), -1)
        cv2.putText(canvas, f"{s['n']} {s['type'][9:15]}", (p[0] - 22, p[1] - 8), cv2.FONT_HERSHEY_SIMPLEX, .42, (0, 0, 0), 3, cv2.LINE_AA)
        cv2.putText(canvas, f"{s['n']} {s['type'][9:15]}", (p[0] - 22, p[1] - 8), cv2.FONT_HERSHEY_SIMPLEX, .42, (0, 255, 255), 1, cv2.LINE_AA)
    cv2.imwrite(os.path.join(out, "world.png"), canvas)
    data = {"origin": {z: [float(v) for v in o] for z, o in origin.items()}, "islands": islands, "spots": spots}
    with open(os.path.join(out, "map.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    print("CUM RIENG:", islands, "| vi tri camera:", {z: (int(o[0]), int(o[1])) for z, o in origin.items()})
    for s in spots:
        print(f"{s['n']:3d} {s['type'][9:]:18s} ({s['x']:.0f},{s['y']:.0f})",
              " ".join(f"{r['zone'][5:7]}:{r['type'][9:]}={r['conf']}" for r in s["seen"]),
              "| sot o " + ",".join(m[0][5:7] for m in s["missed_in"]) if s.get("missed_in") else "")
    return data


class LookOnlyTask(BuildingUpgradeTask):
    """Y nguyen task that cho toi khi bang nang cap mo ra; luc do chi doc ten roi thoi."""

    panel = menu = None

    def _match_up_menu(self, screen, cand=None, threshold=.65):
        hit = super()._match_up_menu(screen, cand=cand, threshold=threshold)
        if cand is not None:
            self.after_tap = screen
        if hit is not None and self.panel is None:
            self.menu = (screen, int(hit[0] * 400), int(hit[1] * screen.shape[0]))
        return hit

    blocked = False                                     # True: coi nhu bi Chu thanh chan, de task di tim ban ke tiep
    opened = ()
    save_to = after_tap = None

    def _detect_queue_status(self, screen):
        state, hit, info = super()._detect_queue_status(screen)
        return ("IDLE" if self.blocked and state == "BUSY" else state), hit, info

    def _evaluate_candidate(self, cand, zone_id=None, cancel_token=None):
        before, got = self._last_screen, super()._evaluate_candidate(cand, zone_id=zone_id, cancel_token=cancel_token)
        if self.save_to and cand.rejection_reason not in (None, "BLOCKED_BY_CITY_HALL"):
            self.fails = getattr(self, "fails", 0) + 1
            name = f"{cand.building_type[9:]}_{self.fails}_{cand.screen_x}_{cand.screen_y}"
            print("   HUT", name, cand.rejection_reason)
            for img, part in ((before, "truoc"), (self.after_tap, "sau")):
                if img is not None:
                    cv2.imwrite(os.path.join(self.save_to, f"{name}_{part}.jpg"), img)
        return got

    def _resolve_dependencies(self, cancel_token=None, target_key=None):
        self.panel = self._capture_screen()
        if not self.blocked:
            return BuildingUpgradeResult.SUCCESS
        kind, score, title = read_panel_building(self.panel)
        self.opened += ({"zone": self.navigator.current_zone_id, "really": kind, "title": title,
                         "level": read_panel(self.panel)[1]},)
        print("   MO", json.dumps(self.opened[-1], ensure_ascii=False))
        self.panel = None
        return BuildingUpgradeResult.BLOCKED_BY_CITY_HALL


def close_all(task):
    import city_expansion_task as ce
    for _ in range(4):
        img = task._capture_screen()
        if not panel_open(img) and task._match_up_menu(img) is None and ce.find_build_team_icon(img, .66) is not None:
            return img
        task._press_esc(confirmed_overlay=True)
        time.sleep(.8)
    return task._capture_screen()


def goto(task, zone):
    if not task.reset_to_main_zone() and not task.reset_to_main_zone():
        print("RESET LOI", zone, task._error)
        return None
    task.navigator.navigate_to_zone(zone)
    time.sleep(1)
    return task._capture_screen()


def open_all(task, src, out, only, zones=(), reverse=False):
    with open(os.path.join(src, "map.json"), encoding="utf-8") as f:
        world = json.load(f)
    results = []
    plan = {}
    for s in world["spots"]:
        if only and s["n"] not in only:
            continue
        for v in s["seen"]:                             # bam o MOI zone thay no, khong chi mot zone
            plan.setdefault(v["zone"], []).append((dict(s, type=v["type"]), v))
    for zone, items in plan.items():
        if zones and zone[5:7] not in zones:
            continue
        ref = cv2.imread(os.path.join(src, f"{zone}_raw.png"))
        now = goto(task, zone)
        for s, v in (items[::-1] if reverse else items):
            row = {"n": s["n"], "zone": zone, "type": s["type"], "result": "KHONG TIM LAI DUOC"}
            for attempt in range(2):
                if now is None or attempt:
                    now = goto(task, zone)
                d = None if now is None else camera_map(ref, now)
                if d is None:
                    continue
                h, w = now.shape[:2]
                x, y = d(v["x"], v["y"])
                task.scanner.target_building = s["type"]
                task.scanner.visited_candidates, task.scanner.blacklisted_candidates = [], []
                task.scanner.visited_zone_candidates, task.scanner.blacklisted_zone_candidates = [], []
                near = [c for c in task.scanner.scan_current_view(now, zone_id=zone)
                        if abs(c.screen_x - x) < 25 and abs(c.screen_y - y) < 25]
                if near and visible(x, y, w, h):
                    break
                row["result"] = "LAN NAY KHONG NHAN RA"
            else:
                results.append(row)
                print(json.dumps(row, ensure_ascii=False))
                continue
            cand: CandidateBuilding = near[0]
            row["conf"] = round(float(cand.confidence), 3)
            task.panel, task.menu, task._dependency_depth = None, None, 0
            try:
                ok, res = task._evaluate_candidate(cand, zone_id=zone)
                row["taps"] = cand.click_attempts
                if task.menu:
                    row["up"] = [int(task.menu[1] - cand.screen_x), int(task.menu[2] - cand.screen_y)]   # nut UP so voi cong trinh
                    cv2.imwrite(os.path.join(out, f"{s['n']:03d}_{zone[5:7]}_menu.jpg"), task.menu[0])
                if task.panel is not None:
                    kind, score, title = read_panel_building(task.panel)
                    row["level"] = read_panel(task.panel)[1]
                    row.update(title=title, really=kind, title_score=round(score, 2))
                    row["result"] = ("DUNG" if kind == s["type"] else "SAI LOAI") if score >= .6 else "KHONG DOC DUOC TEN"
                    cv2.imwrite(os.path.join(out, f"{s['n']:03d}_{zone[5:7]}_panel.jpg"), task.panel)
                else:
                    row["result"] = cand.rejection_reason or res.value
                    cv2.imwrite(os.path.join(out, f"{s['n']:03d}_{zone[5:7]}_fail.jpg"), task._last_screen)
                    cv2.imwrite(os.path.join(out, f"{s['n']:03d}_{zone[5:7]}_before.jpg"), now)
            except UpgradeTapBlocked as e:
                row["result"] = f"CHAN: {e}"
            close_all(task)
            now = task._settled_screen()
            results.append(row)
            print(json.dumps(row, ensure_ascii=False))
            with open(os.path.join(out, "opened.json"), "w", encoding="utf-8") as f:
                json.dump(results, f, ensure_ascii=False, indent=1)
    good = sum(r["result"] == "DUNG" for r in results)
    print(f"XONG {out}: dung {good}/{len(results)}")


def run_types(dev, kinds, out):
    """Chay NGUYEN task cho tung loai; ban nao cung bi coi la bi chan nen task phai di het moi ban, moi zone."""
    report = {}
    for kind in kinds:
        print("LOAI", kind)
        t0 = time.time()
        task = LookOnlyTask(dev, BuildingUpgradeConfig(target_building="building_" + kind, verify_zone_swipes=True,
                                                       search_other_zones=True))
        task._phone_checks = task.blocked = True
        task.save_to = out
        task.on_progress = lambda step, msg: print("     ", msg) if re.search(r"Skipping|says|Again|again|NAVIG|out of", msg) else None
        try:
            res = task.run().value
        except UpgradeTapBlocked as e:
            res = f"CHAN: {e}"
        close_all(task)
        missed = [f"{c.candidate_id} {c.rejection_reason}" for c in task._rejected_candidates
                  if c.rejection_reason != "BLOCKED_BY_CITY_HALL"]
        wrong = [o for o in task.opened if o["really"] != "building_" + kind]
        report[kind] = {"result": res, "error": task._error, "opened": task.opened, "missed": missed, "seconds": int(time.time() - t0)}
        print(f"XONG LOAI {kind}: {res}, mo {len(task.opened)} bang, cap {[o['level'] for o in task.opened]}, sai loai {len(wrong)}, "
              f"khong mo duoc {missed}, {int(time.time() - t0)}s")
        with open(os.path.join(out, "run.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
    print("XONG", out)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("serial")
    p.add_argument("--map", action="store_true")
    p.add_argument("--open", metavar="DIR")
    p.add_argument("--remap", metavar="DIR")
    p.add_argument("--zones", default="", help="vd 05,06")
    p.add_argument("--run", default="", help="chay nguyen task cho cac loai, vd farm,camp")
    p.add_argument("--reverse", action="store_true", help="bam theo thu tu nguoc")
    p.add_argument("--only", default="", help="so thu tu cong trinh, cach nhau dau phay")
    a = p.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    logging.basicConfig(stream=sys.stdout, level=logging.WARNING, format="      %(message)s")
    logging.getLogger("building_upgrade_task").setLevel(logging.INFO)
    if a.remap:
        task = BuildingUpgradeTask(type("NoPhone", (), {})(), BuildingUpgradeConfig())
        build_map(task, load_frames(a.remap), a.remap)
        return
    import city_expansion_task as ce
    from phone_farm_adapter import PhoneFarmAdapter
    raw = PhoneFarmAdapter(serial=a.serial)
    raw.connect()
    dev = GuardedAdapter(raw)
    task = LookOnlyTask(dev, BuildingUpgradeConfig(verify_zone_swipes=True))
    img = task._capture_screen()
    if img is None or ce.recognise(img)[1].value != "CITY":
        sys.exit("Phone chua o Thanh pho chinh")
    out = os.path.join(ROOT, "recordings", time.strftime("tour_%Y%m%d_%H%M%S"))
    os.makedirs(out)
    if a.map:
        frames = {}
        for z in task.navigator.zones:
            if not task.reset_to_main_zone() and not task.reset_to_main_zone():
                print("RESET LOI", z, task._error)
                continue
            steps = task.navigator.zones[z].swipe_sequence
            for i, step in enumerate(steps):            # chup ca khung nhin giua duong de noi cac zone voi nhau
                if i:
                    cv2.imwrite(os.path.join(out, f"{z}_way{i}.png"), task._capture_screen())
                task.navigator.execute_swipe_step(step, 400, dev.norm_height if hasattr(dev, "norm_height") else 844)
            task._mark_zone00_verified(False, "UNKNOWN_ZONE")
            task.navigator.current_zone_id = z
            time.sleep(1)
            frames[z] = task._capture_screen()
            cv2.imwrite(os.path.join(out, f"{z}_raw.png"), frames[z])
            print("chup", z, len(steps), frames[z].shape)
        build_map(task, load_frames(out), out)
        print("XONG", out)
    if a.run:
        run_types(dev, a.run.split(","), out)
    if a.open:
        open_all(task, a.open, out, {int(n) for n in a.only.split(",") if n}, [z for z in a.zones.split(",") if z], a.reverse)


if __name__ == "__main__":
    main()
