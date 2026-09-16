"""
ReadEmailTask Slice 1 Live Test Utility

Connects to LDPlayer, runs production ReadEmailTask logic,
logs detector scores and state transitions, stops at Slice 1 boundary.

Usage:
    python test_read_email_live.py
"""

import cv2
import sys
import os
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ldplayer_adapter import LDPlayerAdapter
from read_email_task import ReadEmailTask, ReadEmailConfig, ReadEmailResult, ReadEmailGameState
from gather_task import GatherFrame

THRESHOLD = 0.15


def log(msg):
    print("[LIVE] %s" % msg)


def main():
    log("=== ReadEmailTask Slice 1 Live Test ===")

    # Connect to LDPlayer
    log("Connecting to LDPlayer...")
    adapter = LDPlayerAdapter()
    try:
        adapter.connect()
        log("LDPlayer connected.")
    except Exception as e:
        log("FAILED to connect: %s" % e)
        return 1

    # Load detectors for entry validation
    main_city_frame = None
    world_map_frame = None
    try:
        main_city_frame = GatherFrame("main_city_map_menu")
        log("MAIN_CITY detector loaded.")
    except Exception as e:
        log("Warning: MAIN_CITY detector not loaded: %s" % e)

    try:
        world_map_frame = GatherFrame("world_map_ready")
        log("WORLD_MAP_READY detector loaded.")
    except Exception as e:
        log("Warning: WORLD_MAP_READY detector not loaded: %s" % e)

    # Create ReadEmailTask
    config = ReadEmailConfig(screenshot_dir="debug/read_email_live")
    task = ReadEmailTask(adapter, config)
    log("ReadEmailTask created.")

    # Capture fresh screenshot
    log("Capturing fresh screenshot...")
    raw = adapter.capture_game_area()
    screenshot = cv2.cvtColor(raw, cv2.COLOR_RGB2BGR)
    h, w = screenshot.shape[:2]
    log("Screenshot captured: %dx%d" % (w, h))

    # Save for diagnostics
    os.makedirs("debug/read_email_live", exist_ok=True)
    cv2.imwrite("debug/read_email_live/preflight.png", screenshot)

    # Detect entry state
    entry_state = None
    entry_score = None

    if world_map_frame:
        detected, score = world_map_frame.detect(screenshot)
        log("WORLD_MAP_READY detect: score=%.6f, detected=%s" % (score, detected))
        if detected:
            entry_state = ReadEmailGameState.WORLD_MAP_READY
            entry_score = score

    if entry_state is None and main_city_frame:
        detected, score = main_city_frame.detect(screenshot)
        log("MAIN_CITY detect: score=%.6f, detected=%s" % (score, detected))
        if detected:
            entry_state = ReadEmailGameState.MAIN_CITY
            entry_score = score

    if entry_state is None:
        log("ERROR: Cannot detect valid entry state (MAIN_CITY or WORLD_MAP_READY)")
        log("STOP. No action taken.")
        return 1

    log("Entry state: %s (score=%.6f)" % (entry_state.value, entry_score))

    # Detect MAIL_BADGE
    badge_detected, badge_score = task._detect_mail_badge(screenshot)
    log("MAIL_BADGE detect: score=%.6f, detected=%s" % (badge_score, badge_detected))

    if not badge_detected:
        log("MAIL_BADGE=False -> NO_UNREAD_MAIL")
        log("Mail click count: 0")
        log("End state: %s" % entry_state.value)
        log("Result: NO_UNREAD_MAIL")
        log("=== PASS (no badge path) ===")
        return 0

    # MAIL_BADGE=True -> click Mail once
    log("MAIL_BADGE=True -> clicking Mail once...")
    click_ok = task._click_mail(screenshot)
    log("Mail click performed: %s" % click_ok)

    if not click_ok:
        log("ERROR: Mail click failed")
        log("Result: MAIL_CLICK_FAILED")
        log("=== FAIL ===")
        return 1

    # Wait for MAIL_SCREEN
    log("Waiting for MAIL_SCREEN (timeout=%ss)..." % config.transition_timeout)
    deadline = time.time() + config.transition_timeout
    mail_screen_detected = False
    mail_screen_score = None
    wait_attempts = 0

    while time.time() < deadline:
        time.sleep(config.poll_interval)
        wait_attempts += 1
        fresh = adapter.capture_game_area()
        fresh_bgr = cv2.cvtColor(fresh, cv2.COLOR_RGB2BGR)
        detected, score = task._detect_mail_screen(fresh_bgr)
        log("  Attempt %d: MAIL_SCREEN score=%.6f, detected=%s" % (wait_attempts, score, detected))
        if detected:
            mail_screen_detected = True
            mail_screen_score = score
            # Save diagnostic screenshot
            cv2.imwrite("debug/read_email_live/mail_screen_detected.png", fresh_bgr)
            break

    if mail_screen_detected:
        log("MAIL_SCREEN detected! score=%.6f" % mail_screen_score)
        log("Mail click count: 1")
        log("End state: MAIL_SCREEN")
        log("Result: MAIL_SCREEN_REACHED")
        log("=== PASS (badge path) ===")
        return 0
    else:
        log("WARNING: MAIL_SCREEN not detected within timeout")
        # Capture final screenshot for diagnosis
        final = adapter.capture_game_area()
        final_bgr = cv2.cvtColor(final, cv2.COLOR_RGB2BGR)
        cv2.imwrite("debug/read_email_live/mail_screen_timeout.png", final_bgr)

        # Log scores on final screenshot
        mc_det, mc_score = (False, 1.0)
        wm_det, wm_score = (False, 1.0)
        if main_city_frame:
            mc_det, mc_score = main_city_frame.detect(final_bgr)
        if world_map_frame:
            wm_det, wm_score = world_map_frame.detect(final_bgr)
        ms_det, ms_score = task._detect_mail_screen(final_bgr)

        log("Final state scores:")
        log("  MAIN_CITY: %.6f (detected=%s)" % (mc_score, mc_det))
        log("  WORLD_MAP_READY: %.6f (detected=%s)" % (wm_score, wm_det))
        log("  MAIL_SCREEN: %.6f (detected=%s)" % (ms_score, ms_det))
        log("Mail click count: 1")
        log("Result: MAIL_SCREEN_NOT_DETECTED")
        log("=== FAIL ===")
        return 1


if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code)
