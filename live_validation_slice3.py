"""
QuestTask Slice 3 - Controlled Live Validation.

Entry requirement: QUEST_DAILY must be visible.
If not present, PAUSE and wait for human to navigate manually.
Do NOT click Claim. Do NOT implement Claim loop. Do NOT use ">" fallback.

Usage:
    python live_validation_slice3.py
"""

import sys
import os
import cv2
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def _capture_and_detect(adapter, detector):
    """Capture a fresh screenshot and detect QUEST_DAILY.

    Returns:
        (screenshot_bgr, detected, score)
    """
    screenshot_bgr = adapter.capture_game_area()
    screenshot_bgr = cv2.cvtColor(screenshot_bgr, cv2.COLOR_RGB2BGR)
    detected, score = detector.detect_quest_daily(screenshot_bgr)
    return screenshot_bgr, detected, score


def _wait_for_quest_daily(adapter, detector):
    """Wait for human to navigate to QUEST_DAILY.

    Returns:
        (screenshot_bgr, manual_entry_wait_used, manual_rechecks, aborted)
        aborted=True means user entered Q/q.
    """
    screenshot_bgr, detected, score = _capture_and_detect(adapter, detector)

    if detected:
        return screenshot_bgr, False, 0, False

    manual_rechecks = 0
    print()
    print("  Required entry state: QUEST_DAILY")
    print("  Current state: NOT QUEST_DAILY (score=%.4f)" % score)
    print()
    print("  Manual action required:")
    print("    Please navigate the emulator manually to the Daily Quest screen.")
    print("    The validation utility will NOT interact with the emulator while waiting.")
    print()
    print("  Press ENTER when QUEST_DAILY is ready.")
    print("  Type Q to abort validation.")
    print()

    while True:
        user_input = input("  > ").strip()

        if user_input.lower() == "q":
            return None, True, manual_rechecks, True

        if user_input != "":
            print("  Press ENTER to recheck, or Q to abort.")
            continue

        manual_rechecks += 1
        screenshot_bgr, detected, score = _capture_and_detect(adapter, detector)

        if detected:
            print()
            print("  QUEST_DAILY verified (score=%.4f)." % score)
            print("  Continuing controlled Slice 3 validation.")
            print()
            return screenshot_bgr, True, manual_rechecks, False
        else:
            print()
            print("  QUEST_DAILY still not detected (score=%.4f)." % score)
            print("  Press ENTER to recheck, or Q to abort.")
            print()


def run_slice3_live(adapter, detector, screenshot_bgr, report):
    """Execute the Slice 3 controlled live flow.

    Pre-condition: screenshot_bgr is a valid QUEST_DAILY screenshot.
    No emulator interaction except the 3 allowed clicks (tab, gift, claim=0).
    """
    # ============================================================
    # STEP 2: Detect GROWTH_TAB_ACTION
    # ============================================================
    print("[Step 2] Detecting GROWTH_TAB_ACTION...")
    tab_detected, tab_score, tab_box = detector.detect_growth_tab_action(screenshot_bgr)
    report["growth_tab_detected"] = tab_detected
    report["growth_tab_score"] = tab_score
    report["growth_tab_box"] = tab_box

    if tab_detected and tab_box:
        tab_center = ((tab_box[0] + tab_box[2]) // 2, (tab_box[1] + tab_box[3]) // 2)
        report["growth_tab_center"] = tab_center
        print("  GROWTH_TAB_ACTION detected: %s" % tab_detected)
        print("  Score: %.4f" % tab_score)
        print("  Box: (%d, %d) to (%d, %d)" % (tab_box[0], tab_box[1], tab_box[2], tab_box[3]))
        print("  Center: (%d, %d)" % tab_center)
    else:
        print("  GROWTH_TAB_ACTION detected: %s" % tab_detected)
        print("  STOP: Growth tab not detected.")
        report["terminal_result"] = "FAIL_GROWTH_TAB_NOT_DETECTED"
        return report, 1

    # Click Growth tab EXACTLY ONCE
    print("  Clicking Growth tab ONCE at (%d, %d)..." % tab_center)
    adapter.click(tab_center[0], tab_center[1])
    report["growth_tab_clicks"] = 1
    time.sleep(2)

    # Capture fresh screenshot
    screenshot_bgr = adapter.capture_game_area()
    screenshot_bgr = cv2.cvtColor(screenshot_bgr, cv2.COLOR_RGB2BGR)
    os.makedirs("debug/quest_live", exist_ok=True)
    cv2.imwrite("debug/quest_live/slice3_02_after_tab_click.png", screenshot_bgr)
    print()

    # ============================================================
    # STEP 3: Verify QUEST_GROWTH
    # ============================================================
    print("[Step 3] Verifying QUEST_GROWTH after tab click...")
    growth_detected, growth_score = detector.detect_quest_growth(screenshot_bgr)
    report["quest_growth_after_tab"] = growth_detected
    report["quest_growth_score_after_tab"] = growth_score

    print("  QUEST_GROWTH detected: %s (score=%.4f)" % (growth_detected, growth_score))

    if not growth_detected:
        print("  STOP: QUEST_GROWTH not detected after tab click.")
        report["terminal_result"] = "FAIL_QUEST_GROWTH_NOT_DETECTED"
        return report, 1

    print("  QUEST_GROWTH verified")
    print()

    # ============================================================
    # STEP 4: Detect gift icons (GROWTH_GROUP_HAS_REWARD)
    # ============================================================
    print("[Step 4] Detecting GROWTH_GROUP_HAS_REWARD (gift icons)...")
    gift_matches = detector.detect_growth_group_has_reward(screenshot_bgr)
    report["gift_matches_count"] = len(gift_matches)

    if not gift_matches:
        print("  No gift icons detected. STOP.")
        report["terminal_result"] = "FAIL_NO_GIFT_ICONS"
        return report, 1

    print("  Found %d gift icon(s):" % len(gift_matches))
    for i, match in enumerate(gift_matches):
        print("    Gift %d: score=%.4f, box=%s, center=%s" % (
            i, match.score, match.box, match.center))
        report["gift_%d_score" % i] = match.score
        report["gift_%d_box" % i] = str(match.box)
        report["gift_%d_center" % i] = str(match.center)

    # Select first gift icon (top-to-bottom)
    selected_gift = gift_matches[0]
    report["selected_gift_score"] = selected_gift.score
    report["selected_gift_box"] = str(selected_gift.box)
    report["selected_gift_center"] = str(selected_gift.center)

    if not selected_gift.center:
        print("  Selected gift has no center. STOP.")
        report["terminal_result"] = "FAIL_GIFT_NO_CENTER"
        return report, 1

    gift_center = (int(selected_gift.center[0]), int(selected_gift.center[1]))
    print("  Selected gift: score=%.4f, center=%s" % (selected_gift.score, gift_center))

    # Click gift icon EXACTLY ONCE
    print("  Clicking gift icon ONCE at (%d, %d)..." % gift_center)
    adapter.click(gift_center[0], gift_center[1])
    report["gift_clicks"] = 1
    time.sleep(2)

    # Capture fresh screenshot
    screenshot_bgr = adapter.capture_game_area()
    screenshot_bgr = cv2.cvtColor(screenshot_bgr, cv2.COLOR_RGB2BGR)
    cv2.imwrite("debug/quest_live/slice3_03_after_gift_click.png", screenshot_bgr)
    print()

    # ============================================================
    # STEP 5: Verify QUEST_GROWTH remains
    # ============================================================
    print("[Step 5] Verifying QUEST_GROWTH after gift click...")
    growth_still, growth_still_score = detector.detect_quest_growth(screenshot_bgr)
    report["quest_growth_after_gift"] = growth_still
    report["quest_growth_score_after_gift"] = growth_still_score

    print("  QUEST_GROWTH detected: %s (score=%.4f)" % (growth_still, growth_still_score))

    if not growth_still:
        print("  STOP: QUEST_GROWTH not detected after gift click.")
        report["terminal_result"] = "FAIL_QUEST_GROWTH_LOST_AFTER_GIFT"
        return report, 1

    print("  QUEST_GROWTH verified after gift click")
    print()

    # ============================================================
    # STEP 6: Detect GROWTH_CLAIM_ACTION (DO NOT CLICK CLAIM)
    # ============================================================
    print("[Step 6] Detecting GROWTH_CLAIM_ACTION (Claim button)...")
    claim_detected, claim_score, claim_boxes = detector.detect_growth_claim_action(screenshot_bgr)
    report["claim_detected"] = claim_detected
    report["claim_score"] = claim_score
    report["claim_boxes"] = [str(b) for b in claim_boxes] if claim_boxes else []

    print("  GROWTH_CLAIM_ACTION detected: %s" % claim_detected)
    if claim_detected:
        print("  Claim score: %.4f" % claim_score)
        print("  Claim boxes: %d button(s)" % len(claim_boxes))
        for i, box in enumerate(claim_boxes):
            print("    Claim %d: %s" % (i, box))

    if not claim_detected:
        print("  WARNING: GROWTH_CLAIM_ACTION not detected")
        report["terminal_result"] = "FAIL_CLAIM_NOT_DETECTED"
        return report, 1

    print()
    print("  DO NOT CLICK CLAIM - Slice 3 stops here")
    report["terminal_result"] = "SLICE3_GROWTH_CLAIM_DETECTED"
    report["claim_clicks"] = 0

    return report, 0


def main():
    print("=" * 60)
    print("QUEST TASK SLICE 3 - CONTROLLED LIVE VALIDATION")
    print("=" * 60)
    print()

    report = {}
    adapter = None

    try:
        # Connect to emulator
        print("[Step 0] Connecting to emulator...")
        from ldplayer_adapter import LDPlayerAdapter
        adapter = LDPlayerAdapter()
        adapter.connect()
        print("[Step 0] Connected")
        print()

        detector = QuestDetector()

        # ============================================================
        # STEP 1: Capture screenshot and confirm QUEST_DAILY
        # ============================================================
        print("[Step 1] Capturing screenshot and confirming QUEST_DAILY...")

        screenshot_bgr, manual_entry_wait_used, manual_rechecks, aborted = \
            _wait_for_quest_daily(adapter, detector)

        if aborted:
            report["entry_quest_daily"] = False
            report["manual_entry_wait_used"] = manual_entry_wait_used
            report["manual_rechecks"] = manual_rechecks
            report["terminal_result"] = "BLOCKED_BY_USER"
            _print_report(report)
            return 0

        os.makedirs("debug/quest_live", exist_ok=True)
        cv2.imwrite("debug/quest_live/slice3_01_entry.png", screenshot_bgr)

        report["entry_quest_daily"] = True
        report["entry_quest_daily_score"] = 0.0
        report["manual_entry_wait_used"] = manual_entry_wait_used
        report["manual_rechecks"] = manual_rechecks

        print("  Entry state confirmed: QUEST_DAILY")
        print()

        # ============================================================
        # Execute Slice 3 controlled flow
        # ============================================================
        report["esc_count"] = 0
        report["daily_chest_clicks"] = 0
        report["quest_button_clicks"] = 0

        report, return_code = run_slice3_live(adapter, detector, screenshot_bgr, report)
        _print_report(report)
        return return_code

    except Exception as e:
        print("ERROR: %s" % str(e))
        import traceback
        traceback.print_exc()
        report["terminal_result"] = "ERROR: %s" % str(e)
        _print_report(report)
        return 1

    finally:
        if adapter:
            try:
                adapter.disconnect()
            except Exception:
                pass


def _print_report(report):
    print()
    print("=" * 60)
    print("LIVE VALIDATION REPORT - SLICE 3")
    print("=" * 60)
    print()
    print("1.  Entry QUEST_DAILY detected:  %s" % report.get("entry_quest_daily", "N/A"))
    print("2.  Initial entry state:         %s" % (
        "PASS" if report.get("entry_quest_daily") else "NOT_READY"))
    print("3.  Manual entry wait used:      %s" % report.get("manual_entry_wait_used", "N/A"))
    print("4.  Manual rechecks:             %s" % report.get("manual_rechecks", "N/A"))
    print("5.  Final verified entry:        QUEST_DAILY=%s" % report.get("entry_quest_daily", "N/A"))
    print("6.  Auto navigation attempts:    0")
    print("7.  GROWTH_TAB_ACTION detected:  %s" % report.get("growth_tab_detected", "N/A"))
    print("8.  Growth tab score:            %s" % report.get("growth_tab_score", "N/A"))
    print("9.  Growth tab box:              %s" % report.get("growth_tab_box", "N/A"))
    print("10. Growth tab center:           %s" % report.get("growth_tab_center", "N/A"))
    print("11. Growth tab click count:      %s" % report.get("growth_tab_clicks", "N/A"))
    print("12. QUEST_GROWTH after tab:      %s" % report.get("quest_growth_after_tab", "N/A"))
    print("13. Gift matches count:          %s" % report.get("gift_matches_count", "N/A"))
    print("14. Selected gift score/box/ctr: %s / %s / %s" % (
        report.get("selected_gift_score", "N/A"),
        report.get("selected_gift_box", "N/A"),
        report.get("selected_gift_center", "N/A")))
    print("15. Gift click count:            %s" % report.get("gift_clicks", "N/A"))
    print("16. QUEST_GROWTH after gift:     %s" % report.get("quest_growth_after_gift", "N/A"))
    print("17. GROWTH_CLAIM_ACTION detected:%s" % report.get("claim_detected", "N/A"))
    print("18. Claim score:                 %s" % report.get("claim_score", "N/A"))
    print("19. Claim boxes:                 %s" % report.get("claim_boxes", "N/A"))
    print("20. Claim click count:           %s" % report.get("claim_clicks", "N/A"))
    print("21. ESC count:                   %s" % report.get("esc_count", "N/A"))
    print("22. Daily chest click count:     %s" % report.get("daily_chest_clicks", "N/A"))
    print("23. Quest button click count:    %s" % report.get("quest_button_clicks", "N/A"))
    print("24. Retry count:                 0")
    print("25. Loop count:                  0")
    print("26. Terminal result/state:        %s" % report.get("terminal_result", "N/A"))
    print()


if __name__ == "__main__":
    sys.exit(main())
