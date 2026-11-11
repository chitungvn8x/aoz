"""
test_wounded_healing_live.py - Standalone Live Test Runner for Wounded Healing & Hospital Logistics.

Executes WoundedHealingTask against an active LDPlayer instance running Age of Origins / Binh Doan Z.

Usage:
    python test_wounded_healing_live.py              # Full run: collect healed + heal wounded + request alliance help
    python test_wounded_healing_live.py --no-help    # Skip floating handshake alliance help request
"""

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from wounded_healing_task import (
    WoundedHealingConfig,
    WoundedHealingResult,
    WoundedHealingState,
    WoundedHealingTask,
    WoundedHealingEventType,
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
    parser = argparse.ArgumentParser(description="Live test runner for Wounded Healing on LDPlayer.")
    parser.add_argument(
        "--no-help",
        action="store_true",
        dest="skip_help",
        help="Skip requesting alliance help via floating handshake icon above hospital.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=45.0,
        help="Execution timeout in seconds (default: 45.0).",
    )
    args = parser.parse_args()

    log_banner("AOZ - WOUNDED HEALING LIVE TEST RUNNER (WOUNDED-HEALING-001)")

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
    config = WoundedHealingConfig(
        collect_healed=True,
        heal_wounded=True,
        request_alliance_help=not args.skip_help,
        timeout_s=args.timeout,
    )

    log_info(f"Task Config: collect={config.collect_healed}, heal={config.heal_wounded}, request_help={config.request_alliance_help}")

    task = WoundedHealingTask(adapter=adapter, config=config, entry_recovery=recovery)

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
    log_info("Initializing WoundedHealingTask...")
    if not task.initialize():
        log_error("Task initialization failed (missing landmarks or invalid config).")
        sys.exit(1)

    log_info("Running WoundedHealingTask live flow...")
    start_time = time.time()
    result = task.run()
    elapsed = time.time() - start_time

    # 5. Report Results
    log_banner("EXECUTION SUMMARY")
    res_val = result.result_type.value if hasattr(result, "result_type") else str(result)
    success = getattr(result, "success", False)

    print(f"Status:            {Colors.GREEN if success else Colors.RED}{Colors.BOLD}{res_val}{Colors.RESET}")
    print(f"Success Flag:      {success}")
    print(f"Troops Collected:  {getattr(result, 'healed_collected', False)}")
    print(f"Wounded Healed:    {getattr(result, 'wounded_healed', False)}")
    print(f"Help Requested:    {getattr(result, 'help_requested', False)}")
    print(f"Elapsed Time:      {elapsed:.2f}s")
    if hasattr(result, "summary") and result.summary:
        print(f"Summary:           {result.summary}")

    if success:
        log_success("Wounded Healing Live Test completed successfully!")
        sys.exit(0)
    else:
        log_error(f"Wounded Healing Live Test terminated with: {res_val}")
        sys.exit(1)


if __name__ == "__main__":
    main()
