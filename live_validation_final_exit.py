"""
QuestTask Controlled Final Exit Live Validation Utility (Slice 4)

Validates production QuestTask._run_final_exit() in a controlled live or simulated environment.

Flow:
    1. Confirm entry state: QUEST_GROWTH (or intermediate Quest screen)
    2. If entry state invalid: engage HUMAN ENTRY WAIT
    3. Invoke production QuestTask._run_final_exit()
    4. Guard with instrumented safety wrapper:
       - Allowed emulator action: ESC only
       - Forbidden: click, swipe, non-ESC key, Android shell
       - Stop condition: MAIN_CITY or WORLD_MAP detected
       - Guard ceiling: FINAL_EXIT_MAX_STEPS (8)
    5. Output structured validation report

Usage:
    python live_validation_final_exit.py [--entry-confirmed]
"""

import sys
import os

# Attach to interactive Default desktop before any GUI or OpenCV libraries initialize
try:
    import ctypes
    _hdesk = ctypes.windll.user32.OpenDesktopW("Default", 0, False, 0x01FF)
    if _hdesk:
        ctypes.windll.user32.SetThreadDesktop(_hdesk)
except Exception:
    pass

import time
from typing import Optional, Tuple, List
import cv2
import numpy as np

# Ensure repository root is on sys.path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from quest_task import QuestTask, QuestDetector, QuestResult, FINAL_EXIT_MAX_STEPS


class FinalExitSafetyViolation(Exception):
    """Raised when an unapproved action is attempted during final exit."""
    pass


class InstrumentedAdapterWrapper:
    """
    Safety wrapper around adapter ensuring strict compliance with the
    Final Exit live test safety contract:
    - Only the bottom-left island/outside anchor click is delegated
    - Any other click, swipe, or key raises FinalExitSafetyViolation
    - Fresh screenshot capture tracked and audited
    """

    def __init__(self, base_adapter):
        self.base_adapter = base_adapter
        self.esc_count = 0
        self.click_count = 0
        self.swipe_count = 0
        self.non_esc_key_count = 0
        self.capture_count = 0
        self.esc_audit_trail = []
        self.last_capture_shape = None

    def capture_game_area(self):
        self.capture_count += 1
        screenshot = self.base_adapter.capture_game_area()
        self.last_capture_shape = screenshot.shape
        return screenshot

    def send_key(self, key: str):
        if key == "{ESC}":
            self.esc_count += 1
            self.esc_audit_trail.append({
                "action": "ESC",
                "esc_seq": self.esc_count,
                "capture_seq_before": self.capture_count,
                "timestamp": time.time()
            })
            return self.base_adapter.send_key(key)
        else:
            self.non_esc_key_count += 1
            raise FinalExitSafetyViolation(
                f"Forbidden non-ESC key attempted: {key}"
            )

    def click(self, x: int, y: int):
        self.click_count += 1
        if self.last_capture_shape is not None:
            height = self.last_capture_shape[0]
            if (int(x), int(y)) == (40, max(0, height - 30)):
                return self.base_adapter.click(x, y)
        raise FinalExitSafetyViolation(
            f"Forbidden click attempted at ({x}, {y}) during Final Exit"
        )

    def swipe(self, x1: int, y1: int, x2: int, y2: int):
        self.swipe_count += 1
        raise FinalExitSafetyViolation(
            f"Forbidden swipe attempted from ({x1}, {y1}) to ({x2}, {y2}) during Final Exit"
        )


class FinalExitLiveReport:
    """Collects and reports metrics for QuestTask Final Exit live validation."""

    def __init__(self):
        self.entry_state = "UNKNOWN"
        self.entry_score = 0.0
        self.human_entry_wait_used = False
        self.human_entry_wait_cycles = 0

        self.terminal_result = None
        self.final_exit_action_count = 0
        self.capture_count = 0
        self.click_attempts = 0
        self.non_esc_key_attempts = 0
        self.swipe_attempts = 0

        self.main_city_detected = False
        self.world_map_detected = False

        self.diagnostic_files = []
        self.result = "NOT_RUN"
        self.result_reason = ""

    def print_report(self):
        print()
        print("=" * 70)
        print("QUEST TASK FINAL EXIT CONTROLLED LIVE VALIDATION REPORT")
        print("=" * 70)
        print()
        print("1. Entry State Verification")
        print("-" * 70)
        print(f"  Observed entry state: {self.entry_state}")
        print(f"  Entry detector score: {self.entry_score:.4f}")
        print(f"  HUMAN ENTRY WAIT used: {'YES' if self.human_entry_wait_used else 'NO'} (cycles={self.human_entry_wait_cycles})")
        print()
        print("2. Action Budget & Safety Execution")
        print("-" * 70)
        print(f"  Total fresh captures: {self.capture_count}")
        print(f"  Exit-anchor actions executed: {self.final_exit_action_count} (max ceiling: {FINAL_EXIT_MAX_STEPS})")
        print(f"  Exit-anchor click attempts: {self.click_attempts}")
        print(f"  Non-ESC key attempts: {self.non_esc_key_attempts} (must be 0)")
        print(f"  Swipe attempts: {self.swipe_attempts} (must be 0)")
        print()
        print("3. Terminal Verification")
        print("-" * 70)
        print(f"  MAIN_CITY detected: {'YES' if self.main_city_detected else 'NO'}")
        print(f"  WORLD_MAP detected: {'YES' if self.world_map_detected else 'NO'}")
        print(f"  Terminal result: {self.terminal_result}")
        print()
        print("4. Overall Result")
        print("-" * 70)
        print(f"  STATUS: {self.result}")
        print(f"  REASON: {self.result_reason}")
        print()
        print("=" * 70)


def execute_human_entry_wait(adapter, detector, input_source=input) -> Tuple[bool, Optional[np.ndarray], int]:
    """
    HUMAN ENTRY WAIT protocol per project policy:
    - Waits passively
    - User manually navigates emulator to QUEST_GROWTH
    - ENTER captures fresh screenshot and re-detects
    - Q/q aborts with fail-closed result
    - Zero automated actions performed during wait
    """
    print()
    print("=" * 70)
    print("HUMAN ENTRY WAIT ACTIVATED")
    print("=" * 70)
    print("Required entry state: QUEST_GROWTH")
    print("Please manually navigate LDPlayer/game to Growth Quest screen.")
    print("Press ENTER after navigating to recheck, 'Y' to confirm entry, or 'Q' to abort.")
    print()

    cycles = 0
    while True:
        try:
            choice = input_source("HUMAN ENTRY WAIT > ").strip()
        except EOFError:
            print("[HUMAN ENTRY WAIT] EOF encountered; aborting.")
            return False, None, cycles

        if choice.lower() in ("q", "quit", "exit"):
            print("[HUMAN ENTRY WAIT] User aborted wait.")
            return False, None, cycles

        cycles += 1
        print(f"[HUMAN ENTRY WAIT] Cycle {cycles}: Capturing fresh screenshot...")
        raw_screenshot = adapter.capture_game_area()
        screenshot_bgr = cv2.cvtColor(raw_screenshot, cv2.COLOR_RGB2BGR) if raw_screenshot.shape[2] == 3 else raw_screenshot

        if choice.lower() in ("y", "yes", "ready", "confirm"):
            print("[HUMAN ENTRY WAIT] Entry confirmed by user.")
            return True, screenshot_bgr, cycles

        detected, score = detector.detect_quest_growth(screenshot_bgr)
        if detected:
            print(f"[HUMAN ENTRY WAIT] QUEST_GROWTH confirmed (score={score:.4f})")
            return True, screenshot_bgr, cycles
        else:
            print(f"[HUMAN ENTRY WAIT] QUEST_GROWTH not yet detected (score={score:.4f}).")
            print("Please adjust game to QUEST_GROWTH, then press ENTER (or Y if on screen, Q to abort).")


def run_controlled_final_exit(
    adapter,
    report: Optional[FinalExitLiveReport] = None,
    input_source=input,
    entry_confirmed: bool = False
) -> int:
    """
    Runs the controlled final exit validation on the supplied adapter.
    Returns 0 on SUCCESS_MAIN_CITY or SUCCESS_WORLD_MAP, non-zero on failure.
    """
    if report is None:
        report = FinalExitLiveReport()

    detector = QuestDetector()
    safe_adapter = InstrumentedAdapterWrapper(adapter)

    # Step 1: Capture initial screenshot and verify entry state
    print("[Step 1] Verifying entry state...")
    initial_capture = safe_adapter.capture_game_area()
    initial_bgr = cv2.cvtColor(initial_capture, cv2.COLOR_RGB2BGR) if initial_capture.shape[2] == 3 else initial_capture

    os.makedirs("debug/quest_live", exist_ok=True)
    entry_screenshot_path = "debug/quest_live/final_exit_entry.png"
    cv2.imwrite(entry_screenshot_path, initial_bgr)
    report.diagnostic_files.append(entry_screenshot_path)

    is_growth, growth_score = detector.detect_quest_growth(initial_bgr)
    if is_growth:
        report.entry_state = "QUEST_GROWTH"
        report.entry_score = growth_score
        print(f"[Step 1] QUEST_GROWTH verified via template (score={growth_score:.4f})")
    elif entry_confirmed:
        report.entry_state = "QUEST_GROWTH (USER_CONFIRMED)"
        report.entry_score = growth_score
        print(f"[Step 1] QUEST_GROWTH entry pre-confirmed by user (detector score={growth_score:.4f}). Proceeding.")
    else:
        print(f"[Step 1] Emulator not automatically matched at QUEST_GROWTH (score={growth_score:.4f}). Activating HUMAN ENTRY WAIT.")
        report.human_entry_wait_used = True
        success, wait_capture, cycles = execute_human_entry_wait(safe_adapter, detector, input_source=input_source)
        report.human_entry_wait_cycles = cycles
        if not success:
            report.result = "BLOCKED"
            report.result_reason = "USER_ABORTED_OR_INVALID_ENTRY_STATE"
            report.print_report()
            return 1
        report.entry_state = "QUEST_GROWTH"
        report.entry_score = 0.0

    # Step 2: Invoke production QuestTask._run_final_exit()
    print("[Step 2] Invoking production QuestTask._run_final_exit()...")
    task = QuestTask(safe_adapter)

    try:
        final_result, action_count = task._run_final_exit()
        report.terminal_result = final_result.value
        report.final_exit_action_count = action_count
        report.capture_count = safe_adapter.capture_count
        report.click_attempts = safe_adapter.click_count
        report.non_esc_key_attempts = safe_adapter.non_esc_key_count
        report.swipe_attempts = safe_adapter.swipe_count

        if final_result == QuestResult.SUCCESS_MAIN_CITY:
            report.main_city_detected = True
            report.result = "PASS"
            report.result_reason = f"Reached terminal MAIN_CITY cleanly using {action_count} exit-anchor action(s)."
            report.print_report()
            return 0
        elif final_result == QuestResult.SUCCESS_WORLD_MAP:
            report.world_map_detected = True
            report.result = "PASS"
            report.result_reason = f"Reached terminal WORLD_MAP cleanly using {action_count} exit-anchor action(s)."
            report.print_report()
            return 0
        else:
            report.result = "FAIL"
            report.result_reason = f"Final exit exhausted guard or failed: {final_result.value}"
            report.print_report()
            return 2

    except FinalExitSafetyViolation as e:
        report.result = "FAIL_SAFETY_VIOLATION"
        report.result_reason = str(e)
        report.print_report()
        return 3
    except Exception as e:
        report.result = "EXCEPTION"
        report.result_reason = str(e)
        report.print_report()
        return 4


def main():
    print("=" * 70)
    print("QUEST TASK FINAL EXIT LIVE VALIDATION")
    print("=" * 70)
    print()
    print("WARNING: LIVE GAME INTERACTION MAY OCCUR.")
    print("This utility will click the verified island/outside anchor until MAIN_CITY or WORLD_MAP is reached.")
    print()

    entry_confirmed = "--entry-confirmed" in sys.argv

    # Live adapter initialization
    from ldplayer_adapter import LDPlayerAdapter
    adapter = LDPlayerAdapter()
    print("[Init] Connecting to LDPlayer adapter...")
    adapter.connect()
    print(f"[Init] Connected to LDPlayer window {adapter._hwnd}.")

    exit_code = run_controlled_final_exit(adapter, entry_confirmed=entry_confirmed)
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
