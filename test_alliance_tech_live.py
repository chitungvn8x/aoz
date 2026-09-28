"""
test_alliance_tech_live.py - Standalone Live Test Runner for Alliance Technology Donation.

Executes AllianceTechTask against an active LDPlayer instance running Age of Origins / Binh Doan Z.

Usage:
    python test_alliance_tech_live.py                     # Standard flow (up to 4 clicks, auto-confirm 12x popup)
    python test_alliance_tech_live.py --no-quick-donate   # Do not confirm quick donate 12x popup
    python test_alliance_tech_live.py --max-donations 2   # Custom donation ceiling
"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from alliance_tech_task import (
    AllianceTechConfig,
    AllianceTechResult,
    AllianceTechState,
    AllianceTechTask,
    AllianceTechEventType,
)
from entry_recovery import EntryRecovery, EntryState


class Colors:
    CYAN = "\033[96m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    RED = "\033[91m"
    MAGENTA = "\033[95m"
    BOLD = "\033[1m"
    RESET = "\033[0m"


def log_banner(title: str) -> None:
    print(f"\n{Colors.BOLD}{Colors.CYAN}{'=' * 68}{Colors.RESET}")
    print(f"{Colors.BOLD}{Colors.CYAN}  {title}{Colors.RESET}")
    print(f"{Colors.BOLD}{Colors.CYAN}{'=' * 68}{Colors.RESET}\n")


def log_info(msg: str) -> None:
    print(f"{Colors.CYAN}[INFO]{Colors.RESET} {msg}")


def log_step(step: str, msg: str) -> None:
    print(f"{Colors.MAGENTA}[STEP: {step}]{Colors.RESET} {msg}")


def log_success(msg: str) -> None:
    print(f"{Colors.BOLD}{Colors.GREEN}[SUCCESS]{Colors.RESET} {msg}")


def log_error(msg: str) -> None:
    print(f"{Colors.BOLD}{Colors.RED}[ERROR]{Colors.RESET} {msg}")


def main():
    parser = argparse.ArgumentParser(description="Live test runner for Alliance Technology Donation on LDPlayer.")
    parser.add_argument(
        "--no-quick-donate",
        action="store_true",
        dest="disable_quick_donate",
        help="Do not auto-accept quick donate 12x popup.",
    )
    parser.add_argument(
        "--max-donations",
        type=int,
        default=4,
        dest="max_donations",
        help="Maximum individual donation clicks (default: 4).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=45.0,
        help="Execution timeout in seconds (default: 45.0).",
    )
    args = parser.parse_args()

    log_banner("AOZ - ALLIANCE TECH DONATION LIVE TEST RUNNER (ALLIANCE-TECH-DONATION-001)")

    # 1. Connect to LDPlayer
    log_info("Connecting to LDPlayer emulator instance...")
    try:
        from ldplayer_adapter import LDPlayerAdapter
        adapter = LDPlayerAdapter()
        adapter.connect()
        log_success(f"Connected to LDPlayer (hwnd={adapter._hwnd}, render_hwnd={adapter._render_hwnd})")
    except ConnectionError as ce:
        log_error(f"Emulator connection failed: {ce}")
        log_info("Please ensure LDPlayer is running with Age of Origins / Binh Doan Z before running.")
        sys.exit(1)
    except Exception as exc:
        log_error(f"Unexpected connection error: {exc}")
        sys.exit(1)

    # 2. Inspect Initial Screen
    log_info("Inspecting current game screen via EntryRecovery...")
    recovery = EntryRecovery(adapter=adapter, pattern_dir="patterns")
    screenshot = recovery.capture_screenshot()
    if screenshot is None:
        log_error("Failed to capture game screenshot. Please check LDPlayer RenderWindow.")
        sys.exit(1)

    initial_state, score = recovery.detect_state(screenshot)
    log_info(f"Initial detected state: {Colors.BOLD}{initial_state.value}{Colors.RESET} (score: {score:.4f})")

    # 3. Setup Task Configuration
    config = AllianceTechConfig(
        max_individual_donations=args.max_donations,
        accept_quick_donate=not args.disable_quick_donate,
        timeout_s=args.timeout,
    )

    log_info(f"Task Config: max_donations={config.max_individual_donations}, accept_quick_donate={config.accept_quick_donate}")

    task = AllianceTechTask(adapter=adapter, config=config, entry_recovery=recovery)

    # Event Listener for telemetry
    def on_event(event):
        ev_type = event.event_type.value if hasattr(event.event_type, "value") else str(event.event_type)
        payload = getattr(event, "payload", {})
        if ev_type == "STATE_CHANGED":
            print(f"{Colors.YELLOW}[STATE]{Colors.RESET} {payload.get('from_state')} -> {Colors.BOLD}{payload.get('to_state')}{Colors.RESET}")
        elif ev_type == "PROGRESS_UPDATED":
            print(f"{Colors.CYAN}[PROGRESS]{Colors.RESET} {payload.get('percentage')}% - {payload.get('message')}")
        elif ev_type == "WARNING":
            print(f"{Colors.YELLOW}[WARN]{Colors.RESET} {payload.get('message')}")
        elif ev_type == "ERROR":
            print(f"{Colors.RED}[ERR]{Colors.RESET} {payload.get('message')}")

    task.add_event_listener(on_event)

    # 4. Initialize & Execute
    log_info("Initializing AllianceTechTask...")
    if not task.initialize():
        log_error("Task initialization failed (missing landmarks or invalid config).")
        sys.exit(1)

    log_info("Running AllianceTechTask live flow...")
    start_time = time.time()
    result = task.run()
    elapsed = time.time() - start_time

    # 5. Report Results
    log_banner("EXECUTION SUMMARY")
    res_val = result.result_type.value if hasattr(result, "result_type") else str(result)
    success = getattr(result, "success", False)
    payload = getattr(result, "payload", {})

    print(f"Status:            {Colors.GREEN if success else Colors.RED}{Colors.BOLD}{res_val}{Colors.RESET}")
    print(f"Success Flag:      {success}")
    print(f"Chances Donated:   {payload.get('chances_donated', 0)}")
    print(f"Target Type:       {payload.get('target_type', 'N/A')}")
    print(f"Quick Donate Used: {payload.get('quick_donate_accepted', False)}")
    print(f"Cooldown Reached:  {payload.get('cooldown_reached', False)}")
    print(f"Elapsed Time:      {elapsed:.2f}s")
    if hasattr(result, "summary") and result.summary:
        print(f"Summary:           {result.summary}")

    if success or res_val in ("ZERO_CHANCES_SKIPPED", "NO_CHANCES_REMAINING"):
        log_success("Alliance Tech Donation Live Test completed cleanly!")
        sys.exit(0)
    else:
        log_error(f"Alliance Tech Donation Live Test terminated with: {res_val}")
        sys.exit(1)


if __name__ == "__main__":
    main()
