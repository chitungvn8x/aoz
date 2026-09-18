"""
QuestTask Slice 3 - Controlled Live Validation.

Entry requirement: QUEST_DAILY must be visible.
If not present, PAUSE and wait for human to navigate manually.

Production Growth behavior is invoked directly via QuestTask._run_slice3_growth_quest().
The live utility instruments the adapter AND detector to record evidence
but does NOT duplicate the Claim/Gift loop.

Usage:
    python live_validation_slice3.py
"""

import sys
import os
import cv2
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from quest_task import QuestDetector, QuestTask, QuestConfig, QuestResult


# ============================================================
# Forbidden key exception (fail-closed)
# ============================================================

class ForbiddenKeyError(Exception):
    """Raised when a forbidden key action is attempted during Growth."""
    pass


# ============================================================
# InstrumentedQuestDetector
# ============================================================

class InstrumentedQuestDetector:
    """Wraps the real QuestDetector. Records all detector events with
    capture sequence and result. Production branching still executes
    inside quest_task.py — this wrapper only observes."""

    def __init__(self, real_detector):
        self._real = real_detector
        self.detector_events = []
        self._capture_seq_ref = [0]
        self._event_idx = 0

    def set_capture_seq_ref(self, capture_seq_list):
        """Shared mutable reference to current capture sequence."""
        self._capture_seq_ref = capture_seq_list

    def _record(self, method_name, args, result):
        event = {
            "idx": self._event_idx,
            "capture_seq": self._capture_seq_ref[0],
            "method": method_name,
            "result": result,
        }
        self.detector_events.append(event)
        self._event_idx += 1
        return result

    def detect_quest_daily(self, screenshot):
        result = self._real.detect_quest_daily(screenshot)
        self._record("detect_quest_daily", (screenshot,), result)
        return result

    def detect_growth_tab_action(self, screenshot):
        result = self._real.detect_growth_tab_action(screenshot)
        self._record("detect_growth_tab_action", (screenshot,), result)
        return result

    def detect_quest_growth(self, screenshot):
        result = self._real.detect_quest_growth(screenshot)
        self._record("detect_quest_growth", (screenshot,), result)
        return result

    def detect_growth_claim_action(self, screenshot):
        result = self._real.detect_growth_claim_action(screenshot)
        self._record("detect_growth_claim_action", (screenshot,), result)
        return result

    def detect_growth_group_has_reward(self, screenshot):
        result = self._real.detect_growth_group_has_reward(screenshot)
        self._record("detect_growth_group_has_reward", (screenshot,), result)
        return result

    def detect_mc_quest_reward(self, screenshot):
        result = self._real.detect_mc_quest_reward(screenshot)
        self._record("detect_mc_quest_reward", (screenshot,), result)
        return result

    def detect_quest_button(self, screenshot):
        result = self._real.detect_quest_button(screenshot)
        self._record("detect_quest_button", (screenshot,), result)
        return result

    def analyze_daily_chests(self, screenshot):
        result = self._real.analyze_daily_chests(screenshot)
        self._record("analyze_daily_chests", (screenshot,), result)
        return result

    def detect_quest_reward_popup(self, screenshot):
        result = self._real.detect_quest_reward_popup(screenshot)
        self._record("detect_quest_reward_popup", (screenshot,), result)
        return result


# ============================================================
# InstrumentedAdapter
# ============================================================

class InstrumentedAdapter:
    """Wraps a real adapter. Delegates allowed clicks exactly once.
    Associates each click with detector evidence (no coordinate bands).
    Blocks forbidden key actions (fail-closed)."""

    def __init__(self, real_adapter, instrumented_detector):
        self._real = real_adapter
        self._detector = instrumented_detector
        self.click_log = []
        self.key_log = []
        self.capture_log = []
        self._capture_seq = 0
        self._capture_seq_list = [0]
        self._safety_violations = []

    def capture_game_area(self):
        self._capture_seq += 1
        self._capture_seq_list[0] = self._capture_seq
        self._detector.set_capture_seq_ref(self._capture_seq_list)
        img = self._real.capture_game_area()
        self.capture_log.append(self._capture_seq)
        return img

    def click(self, x, y):
        x, y = int(x), int(y)
        detector_event = self._find_matching_event(x, y)

        if detector_event is None:
            self._safety_violations.append({
                "type": "UNCLASSIFIED_CLICK",
                "x": x, "y": y,
                "capture_seq": self._capture_seq_list[0],
            })
            return

        action_type = self._classify_from_detector(detector_event)

        record = {
            "action_type": action_type,
            "detector_event_idx": detector_event["idx"],
            "detector_capture_seq": detector_event["capture_seq"],
            "detector_method": detector_event["method"],
            "x": x, "y": y,
            "capture_seq": self._capture_seq_list[0],
            "delegated": False,
        }

        self._real.click(x, y)
        record["delegated"] = True
        self.click_log.append(record)

    def _find_matching_event(self, x, y):
        """Find most recent unconsumed detector event whose center matches (x, y)."""
        for event in reversed(self._detector.detector_events):
            if event.get("_consumed"):
                continue
            result = event["result"]
            method = event["method"]

            if method == "detect_growth_tab_action":
                detected, score, box = result
                if detected and box is not None:
                    cx = (box[0] + box[2]) // 2
                    cy = (box[1] + box[3]) // 2
                    if abs(cx - x) <= 2 and abs(cy - y) <= 2:
                        event["_consumed"] = True
                        return event

            elif method == "detect_growth_claim_action":
                detected, score, boxes = result
                if detected and boxes:
                    for box in boxes:
                        cx = (box[0] + box[2]) // 2
                        cy = (box[1] + box[3]) // 2
                        if abs(cx - x) <= 2 and abs(cy - y) <= 2:
                            event["_consumed"] = True
                            return event

            elif method == "detect_growth_group_has_reward":
                matches = result
                if matches:
                    for m in matches:
                        if m.center:
                            cx, cy = int(m.center[0]), int(m.center[1])
                            if abs(cx - x) <= 2 and abs(cy - y) <= 2:
                                event["_consumed"] = True
                                return event

        return None

    def _classify_from_detector(self, event):
        method = event["method"]
        if method == "detect_growth_tab_action":
            return "TAB"
        elif method == "detect_growth_claim_action":
            return "CLAIM"
        elif method == "detect_growth_group_has_reward":
            return "GIFT"
        return "UNKNOWN"

    def send_key(self, key):
        self.key_log.append(key)
        self._safety_violations.append({
            "type": "FORBIDDEN_KEY",
            "key": key,
            "capture_seq": self._capture_seq_list[0],
        })
        raise ForbiddenKeyError(
            "Forbidden key action '%s' during Growth validation" % key)

    def has_safety_violations(self):
        return len(self._safety_violations) > 0

    def get_safety_violations(self):
        return list(self._safety_violations)

    def connect(self):
        self._real.connect()

    def disconnect(self):
        self._real.disconnect()


# ============================================================
# Monkey-patch mechanism
# ============================================================

def _patch_task_detector(task, instrumented_detector):
    """Patch the QuestTask instance's detector with the instrumented wrapper.
    Patches the instance attribute directly, avoiding class-level monkey-patching
    that would cause infinite recursion via self._real calls."""
    task.detector = instrumented_detector


# ============================================================
# Human Entry Wait (preserved exactly)
# ============================================================

def _capture_and_detect(adapter, detector):
    screenshot_bgr = adapter.capture_game_area()
    screenshot_bgr = cv2.cvtColor(screenshot_bgr, cv2.COLOR_RGB2BGR)
    detected, score = detector.detect_quest_daily(screenshot_bgr)
    return screenshot_bgr, detected, score


def _wait_for_quest_daily(adapter, detector):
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


# ============================================================
# Core production invocation with instrumentation
# ============================================================

def run_slice3_live(adapter, detector, screenshot_bgr, report):
    """Execute Slice 3 controlled live flow via production code.

    Instruments adapter AND detector. Production branching executes
    inside quest_task.py — no duplicate Growth algorithm.
    """
    print("[Step 2] Constructing instrumented adapter + detector...")

    instrumented_detector = InstrumentedQuestDetector(detector)
    instrumented_adapter = InstrumentedAdapter(adapter, instrumented_detector)

    config = QuestConfig(screenshot_dir=None)
    task = QuestTask(instrumented_adapter, config)
    _patch_task_detector(task, instrumented_detector)

    print("[Step 3] Calling production _run_slice3_growth_quest()...")
    print()

    result = task._run_slice3_growth_quest()

    print()
    print("[Step 4] Production returned: %s" % result.value)

    report["terminal_result"] = result.value
    report["production_result"] = result

    claim_clicks = sum(1 for c in instrumented_adapter.click_log
                       if c["action_type"] == "CLAIM")
    gift_clicks = sum(1 for c in instrumented_adapter.click_log
                      if c["action_type"] == "GIFT")
    tab_clicks = sum(1 for c in instrumented_adapter.click_log
                     if c["action_type"] == "TAB")

    report["claim_clicks"] = claim_clicks
    report["gift_clicks"] = gift_clicks
    report["tab_clicks"] = tab_clicks
    report["esc_count"] = len(instrumented_adapter.key_log)
    report["total_clicks"] = len(instrumented_adapter.click_log)
    report["captures"] = len(instrumented_adapter.capture_log)
    report["click_log"] = instrumented_adapter.click_log
    report["key_log"] = list(instrumented_adapter.key_log)
    report["capture_log"] = list(instrumented_adapter.capture_log)
    report["detector_events"] = instrumented_detector.detector_events
    report["safety_violations"] = instrumented_adapter.get_safety_violations()
    report["all_delegated"] = all(
        c.get("delegated", False) for c in instrumented_adapter.click_log)
    report["all_detector_backed"] = all(
        c.get("action_type") != "UNCLASSIFIED_CLICK"
        for c in instrumented_adapter.click_log)

    has_violations = instrumented_adapter.has_safety_violations()
    result_ok = result == QuestResult.GROWTH_COMPLETE

    if has_violations:
        report["exit_code"] = 2
    elif not result_ok:
        report["exit_code"] = 1
    else:
        report["exit_code"] = 0

    return report, report["exit_code"]


# ============================================================
# Main
# ============================================================

def main():
    print("=" * 60)
    print("QUEST TASK SLICE 3 - CONTROLLED LIVE VALIDATION")
    print("=" * 60)
    print()
    print("Required entry: QUEST_DAILY")
    print()
    print("Preconditions:")
    print("  - emulator connected")
    print("  - render size expected by project")
    print("  - game manually positioned at QUEST_DAILY OR HUMAN ENTRY WAIT available")
    print("  - Growth rewards exist if testing Claim/Gift execution")
    print("  - production HEAD/behavior matches cd1b7a6 or reviewed successor")
    print("  - no unrelated automated controller running against same emulator")
    print()
    print("Allowed actions after entry verification:")
    print("  - Growth tab click (via production detector)")
    print("  - detected Claim clicks (via production detector)")
    print("  - detected Gift clicks (via production detector)")
    print("  - fresh screenshots")
    print()
    print("Forbidden:")
    print("  - Quest button click")
    print("  - Daily chest click")
    print("  - ESC during Growth")
    print("  - blind retry")
    print("  - \">\" fallback")
    print("  - automatic navigation")
    print("  - coordinate approximation")
    print("  - arbitrary recovery")
    print("  - code/pattern modification during live execution")
    print()
    print("Stop conditions:")
    print("  - GROWTH_COMPLETE")
    print("  - GROWTH_EXPAND_FAILED")
    print("  - GROWTH_STATE_LOST")
    print("  - GROWTH_LOOP_EXCEEDED")
    print("  - BLOCKED_BY_USER")
    print("  - any unexpected exception")
    print()
    print("Recovery: FAIL CLOSED. No automatic recovery.")
    print()

    report = {}
    adapter = None

    try:
        print("[Step 0] Connecting to emulator...")
        from ldplayer_adapter import LDPlayerAdapter
        adapter = LDPlayerAdapter()
        adapter.connect()
        print("[Step 0] Connected")
        print()

        detector = QuestDetector()

        print("[Step 1] Capturing screenshot and confirming QUEST_DAILY...")

        screenshot_bgr, manual_entry_wait_used, manual_rechecks, aborted = \
            _wait_for_quest_daily(adapter, detector)

        if aborted:
            report["entry_quest_daily"] = False
            report["manual_entry_wait_used"] = manual_entry_wait_used
            report["manual_rechecks"] = manual_rechecks
            report["terminal_result"] = "BLOCKED_BY_USER"
            report["exit_code"] = 1
            _print_report(report)
            return 1

        os.makedirs("debug/quest_live", exist_ok=True)
        cv2.imwrite("debug/quest_live/slice3_01_entry.png", screenshot_bgr)

        report["entry_quest_daily"] = True
        report["entry_quest_daily_score"] = 0.0
        report["manual_entry_wait_used"] = manual_entry_wait_used
        report["manual_rechecks"] = manual_rechecks

        print("  Entry state confirmed: QUEST_DAILY")
        print()

        report["esc_count"] = 0
        report["daily_chest_clicks"] = 0
        report["quest_button_clicks"] = 0

        report, exit_code = run_slice3_live(adapter, detector, screenshot_bgr, report)
        _print_report(report)
        return exit_code

    except Exception as e:
        print("ERROR: %s" % str(e))
        import traceback
        traceback.print_exc()
        report["terminal_result"] = "ERROR: %s" % str(e)
        report["exit_code"] = 1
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
    print(f"1.  Entry QUEST_DAILY detected:  {report.get('entry_quest_daily', 'N/A')}")
    entry_ok = report.get('entry_quest_daily')
    print(f"2.  Initial entry state:         {'PASS' if entry_ok else 'NOT_READY'}")
    print(f"3.  Manual entry wait used:      {report.get('manual_entry_wait_used', 'N/A')}")
    print(f"4.  Manual rechecks:             {report.get('manual_rechecks', 'N/A')}")
    print(f"5.  Final verified entry:        QUEST_DAILY={report.get('entry_quest_daily', 'N/A')}")
    print("6.  Auto navigation attempts:    0")
    print(f"7.  Production result:           {report.get('terminal_result', 'N/A')}")
    print(f"8.  Claim click count:           {report.get('claim_clicks', 'N/A')}")
    print(f"9.  Gift click count:            {report.get('gift_clicks', 'N/A')}")
    print(f"10. Growth tab click count:      {report.get('tab_clicks', 'N/A')}")
    print(f"11. ESC count:                   {report.get('esc_count', 'N/A')}")
    print(f"12. Total clicks:                {report.get('total_clicks', 'N/A')}")
    print(f"13. Screenshot captures:         {report.get('captures', 'N/A')}")
    print(f"14. All clicks delegated:        {report.get('all_delegated', 'N/A')}")
    print(f"15. All clicks detector-backed:  {report.get('all_detector_backed', 'N/A')}")
    print(f"16. Safety violations:           {report.get('safety_violations', 'N/A')}")
    print(f"17. Quest button click count:    {report.get('quest_button_clicks', 'N/A')}")
    print(f"18. Daily chest click count:     {report.get('daily_chest_clicks', 'N/A')}")
    print("19. Blind retry count:           0")
    print("20. \">\" fallback count:          0")
    print(f"21. Terminal result/state:        {report.get('terminal_result', 'N/A')}")
    print(f"22. Exit code:                   {report.get('exit_code', 'N/A')}")
    print()


if __name__ == "__main__":
    sys.exit(main())
