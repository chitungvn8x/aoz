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

    if "resource_search_base" in task.frames:
        f = task.frames["resource_search_base"]
        matched, f_score = f.detect(image_bgr)
        print(f"  [Generic] RESOURCE_BASE:      matched={matched} (score={f_score:.4f})")

    if "monster_search_found" in task.frames:
        f = task.frames["monster_search_found"]
        matched, f_score = f.detect(image_bgr)
        print(f"  [Go Button] MONSTER_FOUND:    matched={matched} (score={f_score:.4f})")

    # Template matching for Monster Report icon
    if task.mr_template is not None:
        mr_found, mr_score, cx, cy = task._locate_monster_report(image_bgr)
        print(f"  [MR Icon] MONSTER_REPORT:     found={mr_found} (score={mr_score:.4f}, center=({cx}, {cy}))")

    print("=" * 70)


def inspect_live(adapter: LDPlayerAdapter, task: MonsterTask):
    print("[Inspect] Capturing live emulator screen...")
    capture = adapter.capture_game_area()
    if capture is None:
        print("[Error] Failed to capture game area from LDPlayer.")
        return 1

    bgr = cv2.cvtColor(capture, cv2.COLOR_RGB2BGR) if capture.shape[2] == 3 else capture
    inspect_image(bgr, task, source_desc=f"Live LDPlayer (HWND={adapter._hwnd})")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Read-Only MonsterTask Inspector")
    parser.add_argument("--file", type=str, default=None, help="Path to image file to inspect")
    parser.add_argument("--live", action="store_true", help="Inspect live LDPlayer emulator screen")
    args = parser.parse_args()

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
