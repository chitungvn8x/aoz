"""
MonsterTask Read-Only Inspection Utility

STRICTLY READ-ONLY:
- NO clicks (mouse_event, click)
- NO swipes (swipe, drag)
- NO keys (keybd_event, send_key, ESC, ENTER)
- NO Android shell execution or mutation
- NO file modifications (read-only analysis)
- NO Git mutations
- NO live game state mutation

Usage:
    python inspect_monster_screenshots.py [--file <image_path>] [--live]
"""

import sys
import os
import argparse
import pickle
from typing import Optional

# Attach to interactive Default desktop before GUI or OpenCV imports
try:
    import ctypes
    hdesk = ctypes.windll.user32.OpenDesktopW("Default", 0, False, 0x01FF)
    if hdesk:
        ctypes.windll.user32.SetThreadDesktop(hdesk)
except Exception:
    pass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2
import numpy as np
from ldplayer_adapter import LDPlayerAdapter
from monster_task import MonsterTask, MonsterConfig, MonsterGameState
from gather_task import GatherFrame


def inspect_image(image_bgr: np.ndarray, task: MonsterTask, source_desc: str = "Image"):
    print("=" * 70)
    print(f"MONSTER TASK READ-ONLY INSPECTION: {source_desc}")
    print("=" * 70)

    h, w = image_bgr.shape[:2]
    print(f"Dimensions: {w}x{h}")

    # Detect overall state
    detected_state, score = task._detect_state(image_bgr)
    print(f"Detected State: {detected_state.value} (score={score:.4f})")

    # Inspect individual landmarks
    print("\n--- Landmark Analysis ---")
    if "world_map_ready" in task.frames:
        f = task.frames["world_map_ready"]
        matched, f_score = f.detect(image_bgr)
        print(f"  [Radar] WORLD_MAP_READY:      matched={matched} (score={f_score:.4f})")

    if task.castle_frame:
        matched, f_score = task.castle_frame.detect(image_bgr)
        print(f"  [Castle] WORLD_MAP_CASTLE:    matched={matched} (score={f_score:.4f})")

    if "monster_search_base" in task.frames:
        f = task.frames["monster_search_base"]
        matched, f_score = f.detect(image_bgr)
        print(f"  [Auto-Kill] MONSTER_BASE:     matched={matched} (score={f_score:.4f})")

    if "resource_search" in task.frames:
        f = task.frames["resource_search"]
        matched, f_score = f.detect(image_bgr)
        print(f"  [Generic] RESOURCE_BASE:      matched={matched} (score={f_score:.4f})")

    if "monster_search_found" in task.frames:
        f = task.frames["monster_search_found"]
        matched, f_score = f.detect(image_bgr)
        mm_matched, mm_score = task._detect_msf_multimatch(image_bgr)
        print(f"  [Go Button] MONSTER_FOUND (ROI): matched={matched} (score={f_score:.4f})")
        print(f"  [Cyan Arrow] MONSTER_FOUND (MM): matched={mm_matched} (score={mm_score:.4f})")

        # Detailed scan of top 5 matches
        template = f.ref_pattern
        th, tw = template.shape[:2]
        res = cv2.matchTemplate(image_bgr, template, cv2.TM_SQDIFF_NORMED)
        hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)
        locs = np.where(res <= 0.20)
        matches = []
        for y, x in zip(locs[0], locs[1]):
            sc = float(res[y, x])
            cx = x + tw // 2
            cy = y + th // 2
            patch = hsv[max(0, y):min(h, y + th), max(0, x):min(w, x + tw)]
            cyan_mask = cv2.inRange(patch, np.array([88, 100, 200]), np.array([100, 255, 255]))
            p_pix = patch.shape[0] * patch.shape[1]
            c_ratio = cv2.countNonZero(cyan_mask) / p_pix if p_pix > 0 else 0
            matches.append((sc, cx, cy, c_ratio))
        matches.sort(key=lambda m: m[0])
        for sc, cx, cy, c_ratio in matches[:5]:
            print(f"    Match at ({cx}, {cy}): score={sc:.4f}, cyan_ratio={c_ratio:.4f}")
        if len(matches) > 0:
            best_cx, best_cy = matches[0][1], matches[0][2]
            crop_box = image_bgr[max(0, best_cy - 50):min(h, best_cy + 100), max(0, best_cx - 50):min(w, best_cx + 50)]
            os.makedirs("debug", exist_ok=True)
            cv2.imwrite("debug/matched_arrow_crop.png", crop_box)
            print(f"  Saved debug/matched_arrow_crop.png around ({best_cx}, {best_cy})")

    # Debug coordinates of all cyan pixels
    hsv = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV)
    cyan_mask = cv2.inRange(hsv, np.array([88, 100, 200]), np.array([100, 255, 255]))
    cyan_pts = np.where(cyan_mask > 0)
    if len(cyan_pts[0]) > 0:
        print(f"  [Cyan Pixels] Y=[{cyan_pts[0].min()}..{cyan_pts[0].max()}], X=[{cyan_pts[1].min()}..{cyan_pts[1].max()}], count={len(cyan_pts[0])}")
        print(f"  [Cyan Pixels] Mean center: ({int(cyan_pts[1].mean())}, {int(cyan_pts[0].mean())})")



    # Template matching for Monster Report icon
    if task.mr_template is not None:
        mr_found, mr_score, cx, cy = task._locate_monster_report(image_bgr)
        print(f"  [MR Icon] MONSTER_REPORT:     found={mr_found} (score={mr_score:.4f}, center=({cx}, {cy}))")

    # Template matching for Monster Attack Button
    attack_tmpl_path = os.path.join("patterns", "Monster", "monster_attack_button.png")
    if os.path.exists(attack_tmpl_path):
        attack_tmpl = cv2.imread(attack_tmpl_path)
        if attack_tmpl is not None:
            res_atk = cv2.matchTemplate(image_bgr, attack_tmpl, cv2.TM_SQDIFF_NORMED)
            min_val, _, min_loc, _ = cv2.minMaxLoc(res_atk)
            th, tw = attack_tmpl.shape[:2]
            atk_cx = min_loc[0] + tw // 2
            atk_cy = min_loc[1] + th // 2
            print(f"  [Attack Button] MONSTER_ATTACK_BUTTON: score={min_val:.4f}, center=({atk_cx}, {atk_cy}), box=({min_loc[0]}, {min_loc[1]}, {tw}x{th})")

    print("\n--- Top 10 Best Frame Matches (All Categories) ---")
    all_scores = []
    for category in ["Gather", "Monster", "Navigator"]:
        pdir = os.path.join("patterns", category)
        if not os.path.exists(pdir):
            continue
        for fname in sorted(os.listdir(pdir)):
            if fname.endswith(".pickle") and fname.startswith("frame_"):
                fkey = fname[6:-7]
                try:
                    gf = GatherFrame(fkey, pattern_dir=pdir)
                    d, sc = gf.detect(image_bgr, threshold=1.0)
                    all_scores.append((sc, category, fkey, d))
                except Exception as e:
                    print(f"  Error {category}/{fkey}: {e}")
    all_scores.sort(key=lambda x: x[0])
    for sc, cat, fkey, d in all_scores[:10]:
        print(f"  [{cat}] {fkey}: score={sc:.4f} (matched={d})")

    print("=" * 70)



def inspect_live(adapter: LDPlayerAdapter, task: MonsterTask):
    print("[Inspect] Capturing live emulator screen...")
    capture = adapter.capture_game_area()
    if capture is None:
        print("[Error] Failed to capture game area from LDPlayer.")
        return 1

    bgr = cv2.cvtColor(capture, cv2.COLOR_RGB2BGR) if capture.shape[2] == 3 else capture
    os.makedirs("debug", exist_ok=True)
    cv2.imwrite("debug/live_now.png", bgr)
    inspect_image(bgr, task, source_desc=f"Live LDPlayer (HWND={adapter._hwnd})")
    return 0


def diff_images(path1: str, path2: str):
    im1 = cv2.imread(path1)
    im2 = cv2.imread(path2)
    if im1 is None or im2 is None:
        print(f"[Diff] Error reading {path1} or {path2}")
        return
    diff = cv2.absdiff(im1, im2)
    gray = cv2.cvtColor(diff, cv2.COLOR_BGR2GRAY)
    changed = np.count_nonzero(gray > 20)
    total = gray.shape[0] * gray.shape[1]
    pct = (changed / total) * 100.0
    print(f"[Diff] {path1} vs {path2}:")
    print(f"  Changed pixels (>20): {changed}/{total} ({pct:.2f}%)")
    if changed > 0:
        ys, xs = np.where(gray > 20)
        print(f"  Bounding box of changes: x=[{xs.min()}..{xs.max()}], y=[{ys.min()}..{ys.max()}]")
        crop2 = im2[ys.min():ys.max(), xs.min():xs.max()]
        print(f"  Changed region mean BGR: {crop2.mean(axis=(0,1))}")
        cv2.imwrite("debug/diff.png", gray)
        cv2.imwrite("debug/changed_region.png", crop2)

        # Check if there is an active dialog / popup
        gray2 = cv2.cvtColor(im2, cv2.COLOR_BGR2GRAY)
        bright_y, bright_x = np.where(gray2 > 100)
        if len(bright_x) > 0:
            print(f"  Bright content bounds: x=[{bright_x.min()}..{bright_x.max()}], y=[{bright_y.min()}..{bright_y.max()}]")




def inspect_pickle_frames():
    print("=" * 70)
    print("INSPECTING PATTERN PICKLES")
    print("=" * 70)
    for folder in [os.path.join("patterns", "Gather"), os.path.join("patterns", "Monster")]:
        if not os.path.exists(folder):
            continue
        print(f"\nFolder: {folder}")
        for fname in sorted(os.listdir(folder)):
            if fname.endswith(".pickle"):
                path = os.path.join(folder, fname)
                try:
                    with open(path, "rb") as f:
                        data = pickle.load(f)
                    print(f"\n  File: {fname}")
                    if isinstance(data, dict):
                        for k, v in data.items():
                            if k == "ref_pattern":
                                if hasattr(v, "shape"):
                                    print(f"    ref_pattern: shape={v.shape}")
                                else:
                                    print(f"    ref_pattern: {type(v)}")
                            elif k == "boxes":
                                print(f"    boxes: {v}")
                            elif k == "roi":
                                print(f"    roi: {v}")
                            elif k == "threshold":
                                print(f"    threshold: {v}")
                            else:
                                print(f"    {k}: {v}")
                    else:
                        print(f"    type: {type(data)}")
                except Exception as e:
                    print(f"    Error loading {fname}: {e}")
    print("=" * 70)


def main():
    parser = argparse.ArgumentParser(description="Read-Only MonsterTask Inspector")
    parser.add_argument("--file", type=str, default=None, help="Path to image file to inspect")
    parser.add_argument("--live", action="store_true", help="Inspect live LDPlayer emulator screen")
    parser.add_argument("--diff", nargs=2, metavar=("IMG1", "IMG2"), help="Diff two images")
    parser.add_argument("--inspect-pickles", action="store_true", help="Inspect all pickle patterns")
    args = parser.parse_args()

    if args.diff:
        diff_images(args.diff[0], args.diff[1])
        sys.exit(0)

    if args.inspect_pickles:
        inspect_pickle_frames()
        sys.exit(0)

    config = MonsterConfig(configured_level=1)
    # Dummy adapter for offline file inspection
    dummy_adapter = LDPlayerAdapter()
    task = MonsterTask(dummy_adapter, config)

    if args.file:
        if not os.path.exists(args.file):
            print(f"[Error] File not found: {args.file}")
            sys.exit(1)
        image = cv2.imread(args.file)
        if image is None:
            print(f"[Error] Could not read image: {args.file}")
            sys.exit(1)
        inspect_image(image, task, source_desc=args.file)
        sys.exit(0)

    # Live inspection
    try:
        adapter = LDPlayerAdapter()
        adapter.connect()
        exit_code = inspect_live(adapter, task)
        sys.exit(exit_code)
    except Exception as e:
        print(f"[Error] Failed to connect to LDPlayer for live inspection: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()

