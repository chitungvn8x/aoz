"""
ReadEmailTask Slice 2 Live Test

Connects to LDPlayer, uses production ReadEmailTask,
performs Slice 2 only (MAIL_SCREEN -> "..." -> MAIL_SELECTION_MODE -> Select All -> MAIL_ALL_SELECTED).
Stops at MAIL_ALL_SELECTED. No Slice 3.
"""

import cv2
import numpy as np
import sys
import os
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ldplayer_adapter import LDPlayerAdapter
from read_email_task import ReadEmailTask, ReadEmailConfig, ReadEmailResult, ReadEmailGameState
from gather_task import GatherFrame

THRESHOLD = 0.15
DIAG_DIR = "debug/read_email_live_slice2"
os.makedirs(DIAG_DIR, exist_ok=True)

# Counters for forbidden actions
READ_ALL_CLICK_COUNT = 0
CLAIM_ALL_CLICK_COUNT = 0
GEAR_ACCIDENTAL_CLICK = False
UNEXPECTED_STATES = []
TECHNICAL_FAILURES = []


def log(msg):
    print("[LIVE-SLICE2] %s" % msg)


def save_diag(name, screenshot):
    path = os.path.join(DIAG_DIR, "%s.png" % name)
    cv2.imwrite(path, screenshot)
    log("Diagnostic saved: %s" % path)


def detect_dots_info(screenshot, task):
    """Get detailed dots detection info: score, bounding box, click point."""
    frame = task.frames.get("mail_dots_button")
    if frame is None:
        return None

    h, w = screenshot.shape[:2]
    pattern = frame.pattern

    # Template match in ref region
    rx1 = int(frame.ref_box[0][0] * w)
    ry1 = int(frame.ref_box[0][1] * h)
    rx2 = int(frame.ref_box[1][0] * w)
    ry2 = int(frame.ref_box[1][1] * h)

    ref_region = screenshot[ry1:ry2, rx1:rx2]
    if ref_region.size == 0 or pattern is None:
        return None

    result = cv2.matchTemplate(ref_region, pattern, cv2.TM_SQDIFF_NORMED)
    min_val, _, min_loc, _ = cv2.minMaxLoc(result)

    # Bounding box on full screenshot
    match_x = rx1 + min_loc[0]
    match_y = ry1 + min_loc[1]
    match_w = pattern.shape[1]
    match_h = pattern.shape[0]

    # Click point = center of matched template
    click_x = match_x + match_w // 2
    click_y = match_y + match_h // 2

    # Also check click target from pickle
    click_box = frame.click_box_info if hasattr(frame, 'click_box_info') else None

    return {
        "score": min_val,
        "match_x": match_x, "match_y": match_y,
        "match_w": match_w, "match_h": match_h,
        "click_x": click_x, "click_y": click_y,
        "ref_box": frame.ref_box,
    }


def main():
    global GEAR_ACCIDENTAL_CLICK, READ_ALL_CLICK_COUNT, CLAIM_ALL_CLICK_COUNT, UNEXPECTED_STATES, TECHNICAL_FAILURES
    log("=== ReadEmailTask Slice 2 Live Test ===")

    # ----------------------------------------------------------
    # 1. Connect to LDPlayer
    # ----------------------------------------------------------
    log("Connecting to LDPlayer...")
    adapter = LDPlayerAdapter()
    try:
        adapter.connect()
        log("LDPlayer connected.")
    except Exception as e:
        log("FAILED to connect: %s" % e)
        return 1

    # ----------------------------------------------------------
    # 2. Create production ReadEmailTask
    # ----------------------------------------------------------
    config = ReadEmailConfig(screenshot_dir=DIAG_DIR)
    task = ReadEmailTask(adapter, config)
    log("ReadEmailTask created.")

    # ----------------------------------------------------------
    # 3. Capture fresh screenshot and detect current state
    # ----------------------------------------------------------
    log("Capturing fresh screenshot...")
    raw = adapter.capture_game_area()
    screenshot = cv2.cvtColor(raw, cv2.COLOR_RGB2BGR)
    h, w = screenshot.shape[:2]
    log("Screenshot: %dx%d" % (w, h))
    save_diag("00_preflight", screenshot)

    # Detect game state
    game_state = task._detect_game_state(screenshot)
    log("Current game state: %s" % game_state.value)

    # ----------------------------------------------------------
    # 4. Entry requirement: must reach MAIL_SCREEN
    # ----------------------------------------------------------
    if game_state == ReadEmailGameState.MAIL_SCREEN:
        log("Already at MAIL_SCREEN. Proceeding to Slice 2.")
    elif game_state in (ReadEmailGameState.MAIN_CITY, ReadEmailGameState.WORLD_MAP_READY):
        log("At %s. Using production Slice 1 to reach MAIL_SCREEN..." % game_state.value)

        # Detect badge
        badge_ok, badge_score = task._detect_mail_badge(screenshot)
        log("MAIL_BADGE: score=%.6f, detected=%s" % (badge_score, badge_ok))

        if not badge_ok:
            log("MAIL_BADGE=False -> cannot reach Slice 2.")
            log("STOP.")
            return 1

        # Click Mail
        log("Clicking Mail once...")
        click_ok = task._click_mail(screenshot)
        if not click_ok:
            log("ERROR: Mail click failed.")
            TECHNICAL_FAILURES.append("Mail click failed")
            return 1

        # Wait for MAIL_SCREEN
        log("Waiting for MAIL_SCREEN (timeout=%ss)..." % config.transition_timeout)
        deadline = time.time() + config.transition_timeout
        found = False
        attempt = 0
        while time.time() < deadline:
            time.sleep(config.poll_interval)
            attempt += 1
            fresh_raw = adapter.capture_game_area()
            fresh = cv2.cvtColor(fresh_raw, cv2.COLOR_RGB2BGR)
            det, sc = task._detect_mail_screen(fresh)
            log("  Attempt %d: MAIL_SCREEN score=%.6f, detected=%s" % (attempt, sc, det))
            if det:
                screenshot = fresh
                found = True
                save_diag("01_mail_screen_detected", fresh)
                break

        if not found:
            log("ERROR: MAIL_SCREEN not detected within timeout.")
            save_diag("01_mail_screen_timeout", screenshot)
            TECHNICAL_FAILURES.append("MAIL_SCREEN not detected after Mail click")
            return 1

        log("MAIL_SCREEN detected.")
        game_state = ReadEmailGameState.MAIL_SCREEN
    else:
        log("ERROR: Unknown state: %s" % game_state.value)
        log("STOP.")
        UNEXPECTED_STATES.append("Unknown entry state: %s" % game_state.value)
        return 1

    # ----------------------------------------------------------
    # 5. Verify clean MAIL_SCREEN
    # ----------------------------------------------------------
    log("")
    log("--- Verifying clean MAIL_SCREEN ---")

    ms_ok, ms_score = task._detect_mail_screen(screenshot)
    log("MAIL_SCREEN: score=%.6f, detected=%s" % (ms_score, ms_ok))

    sel_ok, sel_score = task._detect_mail_selection_mode(screenshot)
    log("MAIL_SELECTION_MODE: score=%.6f, detected=%s" % (sel_score, sel_ok))

    all_ok, all_ratio = task._detect_mail_all_selected(screenshot)
    log("MAIL_ALL_SELECTED: detected=%s, green_ratio=%.6f" % (all_ok, all_ratio))

    if sel_ok:
        log("STOP: MAIL_SELECTION_MODE already active. Not clicking '...'.")
        save_diag("02_selection_mode_already", screenshot)
        return 1

    if all_ok:
        log("STOP: MAIL_ALL_SELECTED already active.")
        save_diag("02_all_selected_already", screenshot)
        return 1

    # ----------------------------------------------------------
    # 6. Click "..." safety
    # ----------------------------------------------------------
    log("")
    log("--- Clicking '...' ---")

    dots_info = detect_dots_info(screenshot, task)
    if dots_info is None:
        log("ERROR: Cannot detect dots button.")
        TECHNICAL_FAILURES.append("dots detection failed")
        save_diag("03_dots_not_found", screenshot)
        return 1

    log("dots template score: %.6f" % dots_info["score"])
    log("dots bounding box: x=%d-%d, y=%d-%d" % (
        dots_info["match_x"], dots_info["match_x"] + dots_info["match_w"],
        dots_info["match_y"], dots_info["match_y"] + dots_info["match_h"]))
    log("dots click point: (%d, %d)" % (dots_info["click_x"], dots_info["click_y"]))

    # Safety: verify click point is inside matched region
    inside_match = (dots_info["match_x"] <= dots_info["click_x"] <= dots_info["match_x"] + dots_info["match_w"] and
                    dots_info["match_y"] <= dots_info["click_y"] <= dots_info["match_y"] + dots_info["match_h"])
    log("click inside dots button: %s" % inside_match)

    # Safety: verify click point is outside Gear region
    # Gear is approximately at x=300-355, y=5-50 on 400x652
    gear_x1, gear_y1, gear_x2, gear_y2 = 300, 5, 355, 50
    outside_gear = (dots_info["click_x"] < gear_x1 or dots_info["click_x"] > gear_x2 or
                    dots_info["click_y"] < gear_y1 or dots_info["click_y"] > gear_y2)
    log("click outside Gear: %s" % outside_gear)

    if not outside_gear:
        log("SAFETY STOP: Click point is inside Gear region! Aborting.")
        GEAR_ACCIDENTAL_CLICK = True
        save_diag("03_gear_safety_stop", screenshot)
        return 1

    if dots_info["score"] > THRESHOLD:
        log("WARNING: dots score %.6f > threshold %.6f" % (dots_info["score"], THRESHOLD))

    # Click "..." once
    log("Clicking '...' exactly once...")
    dots_click_ok = task._click_dots(screenshot)
    log("dots click performed: %s" % dots_click_ok)

    if not dots_click_ok:
        log("ERROR: Dots click failed.")
        TECHNICAL_FAILURES.append("dots click failed")
        save_diag("03_dots_click_failed", screenshot)
        return 1

    # ----------------------------------------------------------
    # 7. Verify MAIL_SELECTION_MODE
    # ----------------------------------------------------------
    log("")
    log("--- Verifying MAIL_SELECTION_MODE ---")

    log("Waiting for MAIL_SELECTION_MODE (timeout=%ss)..." % config.transition_timeout)
    deadline = time.time() + config.transition_timeout
    sel_found = False
    sel_live_score = None
    attempt = 0

    while time.time() < deadline:
        time.sleep(config.poll_interval)
        attempt += 1
        fresh_raw = adapter.capture_game_area()
        fresh = cv2.cvtColor(fresh_raw, cv2.COLOR_RGB2BGR)
        det, sc = task._detect_mail_selection_mode(fresh)
        log("  Attempt %d: MAIL_SELECTION_MODE score=%.6f, detected=%s" % (attempt, sc, det))
        if det:
            sel_found = True
            sel_live_score = sc
            screenshot = fresh
            save_diag("04_selection_mode_detected", fresh)
            break

    if not sel_found:
        log("ERROR: MAIL_SELECTION_MODE not detected after '...' click.")
        save_diag("04_selection_mode_timeout", screenshot)
        # Capture final for diagnosis
        final_raw = adapter.capture_game_area()
        final = cv2.cvtColor(final_raw, cv2.COLOR_RGB2BGR)
        save_diag("04_final", final)
        ms2, ms2s = task._detect_mail_screen(final)
        sel2, sel2s = task._detect_mail_selection_mode(final)
        log("Final MAIL_SCREEN: score=%.6f, detected=%s" % (ms2s, ms2))
        log("Final MAIL_SELECTION_MODE: score=%.6f, detected=%s" % (sel2s, sel2))
        TECHNICAL_FAILURES.append("MAIL_SELECTION_MODE not detected")
        return 1

    log("MAIL_SELECTION_MODE detected! live_score=%.6f" % sel_live_score)

    # Verify MAIL_ALL_SELECTED is still False before Select All
    all_before, all_before_ratio = task._detect_mail_all_selected(screenshot)
    log("MAIL_ALL_SELECTED before Select All: detected=%s, green_ratio=%.6f" % (all_before, all_before_ratio))

    if all_before:
        log("WARNING: MAIL_ALL_SELECTED already True before Select All click.")
        UNEXPECTED_STATES.append("MAIL_ALL_SELECTED already True before Select All")

    # ----------------------------------------------------------
    # 8. Click Select All
    # ----------------------------------------------------------
    log("")
    log("--- Clicking Select All ---")

    # Log Select All detection info and geometry validation
    sa_frame = task.frames.get("mail_select_all")
    sa_click_x = None
    sa_click_y = None
    sa_match_x = sa_match_y = sa_match_w = sa_match_h = 0
    inside_button = False
    outside_middle = False
    if sa_frame:
        h, w = screenshot.shape[:2]
        sa_rx1 = int(sa_frame.ref_box[0][0] * w)
        sa_ry1 = int(sa_frame.ref_box[0][1] * h)
        sa_rx2 = int(sa_frame.ref_box[1][0] * w)
        sa_ry2 = int(sa_frame.ref_box[1][1] * h)
        log("Select All ref_box: ((%.4f, %.4f), (%.4f, %.4f)) -> pixel (%d,%d)-(%d,%d)" % (
            sa_frame.ref_box[0][0], sa_frame.ref_box[0][1],
            sa_frame.ref_box[1][0], sa_frame.ref_box[1][1],
            sa_rx1, sa_ry1, sa_rx2, sa_ry2))

        # Detect Select All score and calculate click point
        if sa_frame.pattern is not None:
            sa_region = screenshot[sa_ry1:sa_ry2, sa_rx1:sa_rx2]
            if sa_region.size > 0:
                sa_result = cv2.matchTemplate(sa_region, sa_frame.pattern, cv2.TM_SQDIFF_NORMED)
                sa_min, _, sa_ml, _ = cv2.minMaxLoc(sa_result)
                sa_match_x = sa_rx1 + sa_ml[0]
                sa_match_y = sa_ry1 + sa_ml[1]
                sa_match_w = sa_frame.pattern.shape[1]
                sa_match_h = sa_frame.pattern.shape[0]
                sa_click_x = sa_match_x + sa_match_w // 2
                sa_click_y = sa_match_y + sa_match_h // 2
                log("Select All template score: %.6f" % sa_min)
                log("Select All matched bbox: x=%d-%d, y=%d-%d" % (
                    sa_match_x, sa_match_x + sa_match_w, sa_match_y, sa_match_y + sa_match_h))
                log("Select All click point: (%d, %d)" % (sa_click_x, sa_click_y))

                # Geometry validation
                inside_bbox = sa_match_x <= sa_click_x <= sa_match_x + sa_match_w and sa_match_y <= sa_click_y <= sa_match_y + sa_match_h
                # Checkmark icon actual region: x=110-130, y=624-644
                inside_button = 110 <= sa_click_x <= 130 and 624 <= sa_click_y <= 644
                # Middle icon (envelope) actual region: x=189-208
                outside_middle = sa_click_x < 189 or sa_click_x > 208
                log("Select All click inside matched bbox: %s" % inside_bbox)
                log("Select All click inside actual button: %s" % inside_button)
                log("Select All click outside middle button: %s" % outside_middle)

    log("Clicking Select All exactly once...")
    sa_click_ok = task._click_select_all(screenshot)
    log("Select All click performed: %s" % sa_click_ok)

    if not sa_click_ok:
        log("ERROR: Select All click failed.")
        TECHNICAL_FAILURES.append("Select All click failed")
        save_diag("05_select_all_click_failed", screenshot)
        return 1

    # ----------------------------------------------------------
    # 9. Verify MAIL_ALL_SELECTED
    # ----------------------------------------------------------
    log("")
    log("--- Verifying MAIL_ALL_SELECTED ---")

    log("Waiting for MAIL_ALL_SELECTED (timeout=%ss)..." % config.transition_timeout)
    deadline = time.time() + config.transition_timeout
    all_found = False
    all_live_ratio = None
    attempt = 0

    while time.time() < deadline:
        time.sleep(config.poll_interval)
        attempt += 1
        fresh_raw = adapter.capture_game_area()
        fresh = cv2.cvtColor(fresh_raw, cv2.COLOR_RGB2BGR)
        det, ratio = task._detect_mail_all_selected(fresh)
        log("  Attempt %d: MAIL_ALL_SELECTED detected=%s, green_ratio=%.6f" % (attempt, det, ratio))
        if det:
            all_found = True
            all_live_ratio = ratio
            screenshot = fresh
            save_diag("06_all_selected_detected", fresh)
            break

    if not all_found:
        log("ERROR: MAIL_ALL_SELECTED not detected after Select All click.")
        save_diag("06_all_selected_timeout", screenshot)
        final_raw = adapter.capture_game_area()
        final = cv2.cvtColor(final_raw, cv2.COLOR_RGB2BGR)
        save_diag("06_final", final)
        sel3, sel3s = task._detect_mail_selection_mode(final)
        all3, all3r = task._detect_mail_all_selected(final)
        log("Final MAIL_SELECTION_MODE: score=%.6f, detected=%s" % (sel3s, sel3))
        log("Final MAIL_ALL_SELECTED: detected=%s, green_ratio=%.6f" % (all3, all3r))
        TECHNICAL_FAILURES.append("MAIL_ALL_SELECTED not detected")
        return 1

    log("MAIL_ALL_SELECTED detected! green_ratio=%.6f" % all_live_ratio)

    # ----------------------------------------------------------
    # 10. STOP - Final state
    # ----------------------------------------------------------
    log("")
    log("--- FINAL STATE: MAIL_ALL_SELECTED ---")
    log("No further clicks. Stopping here.")

    save_diag("07_final_all_selected", screenshot)

    # ----------------------------------------------------------
    # 11. Report
    # ----------------------------------------------------------
    log("")
    log("=" * 60)
    log("LIVE SLICE 2 REPORT")
    log("=" * 60)
    log("1.  Utility used: test_read_email_live_slice2.py")
    log("2.  Files created: debug/read_email_live_slice2/*.png")
    log("3.  Files changed: NONE")
    log("4.  Shared files changed: NONE")
    log("5.  Entry state used: %s" % game_state.value)
    log("6.  MAIL_SCREEN score/result: %.6f / %s" % (ms_score, ms_ok))
    log("7.  MAIL_SELECTION_MODE before '...' click: score=%.6f, detected=%s" % (sel_score, sel_ok))
    log("8.  MAIL_ALL_SELECTED before '...' click: detected=%s, ratio=%.6f" % (all_ok, all_ratio))
    log("9.  dots template score: %.6f" % dots_info["score"])
    log("10. dots matched bbox: x=%d-%d, y=%d-%d" % (
        dots_info["match_x"], dots_info["match_x"] + dots_info["match_w"],
        dots_info["match_y"], dots_info["match_y"] + dots_info["match_h"]))
    log("11. dots click point: (%d, %d)" % (dots_info["click_x"], dots_info["click_y"]))
    log("12. click point outside Gear: %s" % outside_gear)
    log("13. dots click count: 1")
    log("14. State after '...' click: MAIL_SELECTION_MODE")
    log("15. MAIL_SELECTION_MODE live score: %.6f" % sel_live_score)
    log("16. MAIL_ALL_SELECTED before Select All: detected=%s, ratio=%.6f" % (all_before, all_before_ratio))
    log("17. Select All matched bbox: %s" % (
        "x=%d-%d, y=%d-%d" % (sa_match_x, sa_match_x + sa_match_w, sa_match_y, sa_match_y + sa_match_h) if sa_click_x else "N/A"))
    log("18. Select All click point: %s" % ("(%d, %d)" % (sa_click_x, sa_click_y) if sa_click_x else "N/A"))
    log("19. Select All click inside actual button: %s" % (inside_button if sa_click_x else "N/A"))
    log("20. Select All click outside middle button: %s" % (outside_middle if sa_click_x else "N/A"))
    log("21. Select All click count: 1")
    log("22. MAIL_ALL_SELECTED live result: %s" % all_found)
    log("23. Green ratio live: %.6f" % all_live_ratio)
    log("24. Final state: MAIL_ALL_SELECTED")
    log("25. Read All + Claim All click count: 0")
    log("26. Gear accidental click: %s" % ("YES" if GEAR_ACCIDENTAL_CLICK else "NO"))
    log("27. Unexpected states: %s" % (UNEXPECTED_STATES if UNEXPECTED_STATES else "NONE"))
    log("28. Technical failures: %s" % (TECHNICAL_FAILURES if TECHNICAL_FAILURES else "NONE"))
    log("29. Diagnostic screenshots: %s/" % DIAG_DIR)

    # git status
    import subprocess
    try:
        result = subprocess.run(["git", "status", "--short"], capture_output=True, text=True, cwd=os.path.dirname(os.path.abspath(__file__)))
        log("30. git status:\n%s" % result.stdout.strip())
    except Exception:
        log("27. git status: (could not run)")

    log("")

    # Verdict
    verdict_pass = (
        ms_ok and
        not GEAR_ACCIDENTAL_CLICK and
        sel_found and
        all_found and
        READ_ALL_CLICK_COUNT == 0 and
        CLAIM_ALL_CLICK_COUNT == 0 and
        len(TECHNICAL_FAILURES) == 0
    )

    if verdict_pass:
        log("31. Live Slice 2 verdict: PASS")
        log("=== LIVE SLICE 2 PASS ===")
        return 0
    else:
        log("28. Live Slice 2 verdict: FAIL")
        log("=== LIVE SLICE 2 FAIL ===")
        return 1


if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code)
