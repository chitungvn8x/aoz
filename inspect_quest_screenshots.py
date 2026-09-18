"""
QuestTask Read-Only Inspection Utility

STRICTLY READ-ONLY:
- NO clicks (mouse_event, click)
- NO swipes (swipe, drag)
- NO keys (keybd_event, send_key, ESC, ENTER)
- NO Android shell execution or mutation
- NO file modifications (read-only analysis)
- NO Git mutations
- NO live game state mutation

Usage:
    python inspect_quest_screenshots.py [--file <image_path>] [--live]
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
from quest_task import QuestDetector, QuestGameState, QuestTask


def inspect_image(image_bgr: np.ndarray, task: QuestTask, detector: QuestDetector, source_desc: str = "Image"):
    print("=" * 70)
    print(f"QUEST TASK READ-ONLY INSPECTION: {source_desc}")
    print("=" * 70)

    h, w = image_bgr.shape[:2]
    print(f"Dimensions: {w}x{h}")

    # Detect state
    daily_matched, daily_score = detector.detect_quest_daily(image_bgr)
    growth_matched, growth_score = detector.detect_quest_growth(image_bgr)
    is_main_city = task._detect_main_city(image_bgr)
    is_world_map = task._detect_world_map(image_bgr)

    if daily_matched:
        overall_state = "QUEST_DAILY"
    elif growth_matched:
        overall_state = "QUEST_GROWTH"
    elif is_main_city:
        overall_state = "MAIN_CITY"
    elif is_world_map:
        overall_state = "WORLD_MAP"
    else:
        overall_state = "UNKNOWN"

    print(f"Overall Detected State: {overall_state}")

    # Inspect individual frames and landmarks
    print("\n--- Landmark & Component Analysis ---")
    print(f"  [Main City] Detected:         {is_main_city}")
    print(f"  [World Map] Detected:         {is_world_map}")

    # Quest Button / Reward Badge
    mc_btn_matched, mc_btn_score, _ = detector.detect_quest_button(image_bgr)
    print(f"  [Main City] Quest Button:     matched={mc_btn_matched} (score={mc_btn_score:.4f})")

    mc_reward_matched, mc_reward_score = detector.detect_mc_quest_reward(image_bgr)
    print(f"  [Main City] Quest Badge:      matched={mc_reward_matched} (score={mc_reward_score:.4f})")

    # Daily Quest
    print(f"  [Daily Tab] QUEST_DAILY:      matched={daily_matched} (score={daily_score:.4f})")

    # Growth Quest
    print(f"  [Growth Tab] QUEST_GROWTH:    matched={growth_matched} (score={growth_score:.4f})")

    # Reward Popup
    popup_matched, popup_score = detector.detect_quest_reward_popup(image_bgr)
    print(f"  [Popup] Reward Congratulations: matched={popup_matched} (score={popup_score:.4f})")

    # Daily Chests Analysis
    if daily_matched:
        print("\n--- Daily Chests Analysis ---")
        chest_result = detector.detect_daily_chests(image_bgr)
        print(f"  Has Reward Chest: {chest_result.has_reward}")
        for idx, state in enumerate(chest_result.chest_states):
            print(f"  Chest #{idx + 1}: {state.value}")

    # Growth Claims Analysis
    if growth_matched:
        print("\n--- Growth Claims Analysis ---")
        matches = detector.detect_growth_group_reward(image_bgr)
        has_group = any(m.detected for m in matches)
        print(f"  Growth Group Badge: matched={has_group}")
        _, _, claims = detector.detect_growth_claim_action(image_bgr)
        print(f"  Active Claim Buttons Found: {len(claims)}")

    print("=" * 70)


def inspect_live(adapter: LDPlayerAdapter, task: QuestTask, detector: QuestDetector):
    print("[Inspect] Capturing live emulator screen...")
    capture = adapter.capture_game_area()
    if capture is None:
        print("[Error] Failed to capture game area from LDPlayer.")
        return 1

    bgr = cv2.cvtColor(capture, cv2.COLOR_RGB2BGR) if capture.shape[2] == 3 else capture
    inspect_image(bgr, task, detector, source_desc=f"Live LDPlayer (HWND={adapter._hwnd})")
    return 0


def main():
    parser = argparse.ArgumentParser(description="Read-Only QuestTask Inspector")
    parser.add_argument("--file", type=str, default=None, help="Path to image file to inspect")
    parser.add_argument("--live", action="store_true", help="Inspect live LDPlayer emulator screen")
    args = parser.parse_args()

    detector = QuestDetector()
    dummy_adapter = LDPlayerAdapter()
    task = QuestTask(dummy_adapter)

    if args.file:
        if not os.path.exists(args.file):
            print(f"[Error] File not found: {args.file}")
            sys.exit(1)
        image = cv2.imread(args.file)
        if image is None:
            print(f"[Error] Could not read image: {args.file}")
            sys.exit(1)
        inspect_image(image, task, detector, source_desc=args.file)
        sys.exit(0)

    # Live inspection
    try:
        adapter = LDPlayerAdapter()
        adapter.connect()
        exit_code = inspect_live(adapter, task, detector)
        sys.exit(exit_code)
    except Exception as e:
        print(f"[Error] Failed to connect to LDPlayer for live inspection: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
