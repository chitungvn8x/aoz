"""
Navigator Flow Test - LDPlayer 9 (400x652)
Uses back_arrow detection for robust navigation.
"""

import cv2
import numpy as np
import pickle
import time
import sys
import os
sys.path.insert(0, '.')
from ldplayer_adapter import LDPlayerAdapter

ACTION_SLEEP = 3
MAX_BACK = 10

FRAMES = {
    'main_city': {'ref_box': 'event_menu', 'image': 'patterns/Navigator/frame_main_city.png', 'pickle': 'patterns/Navigator/frame_main_city.pickle'},
    'my_info': {'ref_box': 'ranking', 'image': 'patterns/Navigator/frame_my_info.png', 'pickle': 'patterns/Navigator/frame_my_info.pickle'},
    'ranking_globe': {'ref_box': 'globe_ranking', 'image': 'patterns/Navigator/frame_ranking_globe.png', 'pickle': 'patterns/Navigator/frame_ranking_globe.pickle'},
    'ranking_nation': {'ref_box': 'nation_ranking', 'image': 'patterns/Navigator/frame_ranking_nation.png', 'pickle': 'patterns/Navigator/frame_ranking_nation.pickle'},
    'event_menu': {'ref_box': 'event_menu', 'image': 'patterns/Navigator/frame_event_menu.png', 'pickle': 'patterns/Navigator/frame_event_menu.pickle'},
}

back_pattern = cv2.imread('patterns/Navigator/back_arrow_pattern.png')
BACK_POS = (24, 17)
log_lines = []


def log(msg):
    print(msg)
    log_lines.append(msg)


def has_back_arrow(screenshot_bgr):
    result = cv2.matchTemplate(screenshot_bgr, back_pattern, cv2.TM_SQDIFF_NORMED)
    min_val, _, _, _ = cv2.minMaxLoc(result)
    return min_val < 0.15, min_val


def load_frame_data(frame_name):
    config = FRAMES[frame_name]
    image = cv2.imread(config['image'])
    with open(config['pickle'], 'rb') as f:
        data = pickle.load(f)
    boxes = data['rectangles']
    ref_box = boxes[config['ref_box']]
    h, w = image.shape[:2]
    x1, y1 = int(ref_box[0][0] * w), int(ref_box[0][1] * h)
    x2, y2 = int(ref_box[1][0] * w), int(ref_box[1][1] * h)
    ref_pattern = image[y1:y2, x1:x2]
    return {'boxes': boxes, 'ref_box': ref_box, 'ref_pattern': ref_pattern}


def detect_screen(screenshot_bgr):
    for name in FRAMES:
        fd = load_frame_data(name)
        result = cv2.matchTemplate(screenshot_bgr, fd['ref_pattern'], cv2.TM_SQDIFF_NORMED)
        min_val, _, min_loc, _ = cv2.minMaxLoc(result)
        h, w = screenshot_bgr.shape[:2]
        rx1 = int(fd['ref_box'][0][0] * w)
        ry1 = int(fd['ref_box'][0][1] * h)
        rx2 = int(fd['ref_box'][1][0] * w)
        ry2 = int(fd['ref_box'][1][1] * h)
        cx = min_loc[0] + fd['ref_pattern'].shape[1] // 2
        cy = min_loc[1] + fd['ref_pattern'].shape[0] // 2
        in_box = (rx1 <= cx <= rx2) and (ry1 <= cy <= ry2)
        if min_val <= 0.15 and in_box:
            return name, min_val
    return None, None


def click_box(adapter, frame_name, box_name):
    fd = load_frame_data(frame_name)
    box = fd['boxes'][box_name]
    screenshot = adapter.capture_game_area()
    h, w = screenshot.shape[:2]
    cx = int((box[0][0] + box[1][0]) / 2 * w)
    cy = int((box[0][1] + box[1][1]) / 2 * h)
    log(f"  Click: {frame_name}.{box_name} -> ({cx},{cy})")
    adapter.click(cx, cy)


def go_to_main_city(adapter):
    log("Navigating to Main City via back arrows...")
    for i in range(MAX_BACK):
        screenshot = adapter.capture_game_area()
        screenshot_bgr = cv2.cvtColor(screenshot, cv2.COLOR_RGB2BGR)
        has_arrow, score = has_back_arrow(screenshot_bgr)

        if not has_arrow:
            name, dscore = detect_screen(screenshot_bgr)
            log(f"  [{i}] No back arrow. Detected: {name} (score={dscore})")
            if name == 'main_city':
                log("  At Main City!")
                return True

        log(f"  [{i}] Has back arrow (score={score:.4f}), clicking back")
        adapter.click(*BACK_POS)
        time.sleep(ACTION_SLEEP)

    log("  FAILED: Too many back clicks")
    return False


def main():
    log("=" * 60)
    log("NAVIGATOR FLOW TEST (LDPlayer 400x652)")
    log("=" * 60)
    log("")

    log("Connecting to LDPlayer...")
    adapter = LDPlayerAdapter()
    adapter.connect()
    log("Connected!")
    log("")

    log("Detecting current screen...")
    screenshot = adapter.capture_game_area()
    screenshot_bgr = cv2.cvtColor(screenshot, cv2.COLOR_RGB2BGR)
    has_arrow, arrow_score = has_back_arrow(screenshot_bgr)
    current_screen, score = detect_screen(screenshot_bgr)
    log(f"Current: {current_screen}, has_back_arrow: {has_arrow} (arrow_score={arrow_score:.4f})")
    log("")

    if not go_to_main_city(adapter):
        log("FAILED: Could not reach Main City")
        return
    log("")

    flow_steps = [
        ("My Info", "my_info"),
        ("Ranking Globe", "ranking_globe"),
        ("Ranking Nation", "ranking_nation"),
        ("Back to Main City", "main_city"),
        ("Event Menu", "event_menu"),
        ("Back to Main City", "main_city"),
    ]

    for step_name, target in flow_steps:
        log(f"--- {step_name} ---")

        if target == 'main_city':
            go_to_main_city(adapter)
        elif target == 'my_info':
            click_box(adapter, 'main_city', 'my_info')
            time.sleep(ACTION_SLEEP)
            # Retry detection
            for retry in range(3):
                screenshot = adapter.capture_game_area()
                screenshot_bgr = cv2.cvtColor(screenshot, cv2.COLOR_RGB2BGR)
                detected, det_score = detect_screen(screenshot_bgr)
                if detected == target:
                    break
                log(f"  Retry {retry}: detected={detected}")
                time.sleep(2)
        elif target == 'ranking_globe':
            click_box(adapter, 'my_info', 'ranking')
            time.sleep(ACTION_SLEEP)
            for retry in range(3):
                screenshot = adapter.capture_game_area()
                screenshot_bgr = cv2.cvtColor(screenshot, cv2.COLOR_RGB2BGR)
                detected, det_score = detect_screen(screenshot_bgr)
                if detected == target:
                    break
                log(f"  Retry {retry}: detected={detected}")
                time.sleep(2)
        elif target == 'ranking_nation':
            click_box(adapter, 'ranking_globe', 'nation_ranking')
            time.sleep(ACTION_SLEEP)
            for retry in range(3):
                screenshot = adapter.capture_game_area()
                screenshot_bgr = cv2.cvtColor(screenshot, cv2.COLOR_RGB2BGR)
                detected, det_score = detect_screen(screenshot_bgr)
                if detected == target:
                    break
                log(f"  Retry {retry}: detected={detected}")
                time.sleep(2)
        elif target == 'event_menu':
            click_box(adapter, 'main_city', 'event_menu')
            time.sleep(ACTION_SLEEP)
            for retry in range(3):
                screenshot = adapter.capture_game_area()
                screenshot_bgr = cv2.cvtColor(screenshot, cv2.COLOR_RGB2BGR)
                detected, det_score = detect_screen(screenshot_bgr)
                if detected == target:
                    break
                log(f"  Retry {retry}: detected={detected}")
                time.sleep(2)

        screenshot = adapter.capture_game_area()
        screenshot_bgr = cv2.cvtColor(screenshot, cv2.COLOR_RGB2BGR)
        detected, det_score = detect_screen(screenshot_bgr)
        has_arrow, arrow_s = has_back_arrow(screenshot_bgr)
        status = "PASS" if detected == target else "FAIL"
        log(f"  [{status}] Expected: {target}, Detected: {detected} (score={det_score}), has_arrow={has_arrow}")
        log("")

    log("=" * 60)
    log("FLOW TEST COMPLETE")
    log("=" * 60)

    with open('navigator_flow_test_log.txt', 'w') as f:
        f.write('\n'.join(log_lines))
    log("Log saved.")


if __name__ == "__main__":
    main()
