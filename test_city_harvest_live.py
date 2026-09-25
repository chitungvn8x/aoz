"""
test_city_harvest_live.py - Standalone Live Test Runner for City Resource Harvest.

Executes CityHarvestTask against an active LDPlayer 9 instance running Age of Origins / Binh Doan Z.

Usage:
    python test_city_harvest_live.py              # Full end-to-end task run
    python test_city_harvest_live.py --shake-only # Test device shake triggering directly
"""

import argparse
import os
import sys
import time

# Ensure script directory is on sys.path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from city_harvest_task import (
    CityHarvestConfig,
    CityHarvestResult,
    CityHarvestState,
    CityHarvestTask,
)
from entry_recovery import EntryRecovery, EntryState

# ANSI Color Codes for terminal formatting
class Colors:
    CYAN = "\033[96m"
    GREEN = "\033[92m"
    YELLOW = "\033[93m"
    RED = "\033[91m"
    MAGENTA = "\033[95m"
    BOLD = "\033[1m"
    RESET = "\033[0m"


def log_banner(title: str) -> None:
    print(f"\n{Colors.BOLD}{Colors.CYAN}{'=' * 65}{Colors.RESET}")
    print(f"{Colors.BOLD}{Colors.CYAN}  {title}{Colors.RESET}")
    print(f"{Colors.BOLD}{Colors.CYAN}{'=' * 65}{Colors.RESET}\n")


def log_info(msg: str) -> None:
    print(f"{Colors.CYAN}[INFO]{Colors.RESET} {msg}")


def log_step(step: str, msg: str) -> None:
    print(f"{Colors.MAGENTA}[STEP: {step}]{Colors.RESET} {msg}")


def log_state(old_st: CityHarvestState, new_st: CityHarvestState) -> None:
    print(f"{Colors.YELLOW}[TRANSITION]{Colors.RESET} {old_st.value} -> {Colors.BOLD}{new_st.value}{Colors.RESET}")


def log_success(msg: str) -> None:
    print(f"{Colors.BOLD}{Colors.GREEN}[SUCCESS]{Colors.RESET} {msg}")


def log_error(msg: str) -> None:
    print(f"{Colors.BOLD}{Colors.RED}[ERROR]{Colors.RESET} {msg}")


def main():
    parser = argparse.ArgumentParser(description="Live test runner for City Resource Harvest on LDPlayer.")
    parser.add_argument(
        "--shake-only",
        action="store_true",
        help="Directly test the emulator shake mechanism (Ctrl+6, F6, SendInput) without full workflow.",
    )
    args = parser.parse_args()

    log_banner("AOZ - CITY RESOURCE HARVEST LIVE TEST (ADR-0005)")

    # 1. Connect to LDPlayer 9
    log_info("Connecting to LDPlayer 9 emulator instance...")
    try:
        from ldplayer_adapter import LDPlayerAdapter
        adapter = LDPlayerAdapter()
        adapter.connect()
        log_success(f"Connected to LDPlayer window successfully (hwnd={adapter._hwnd}, render_hwnd={adapter._render_hwnd})")
    except ConnectionError as ce:
        log_error(f"Emulator connection failed: {ce}")
        log_info("Ensure LDPlayer 9 is running with Age of Origins / Binh Doan Z before running this test.")
        sys.exit(1)
    except Exception as exc:
        log_error(f"Unexpected error while connecting to LDPlayer: {exc}")
        sys.exit(1)

    # 2. Inspect Initial Game Screen
    log_info("Inspecting initial game screen...")
    recovery = EntryRecovery(adapter=adapter, pattern_dir="patterns")
    screenshot = recovery.capture_screenshot()
    if screenshot is None:
        log_error("Failed to capture game screenshot. Please check RenderWindow capture.")
        sys.exit(1)

    initial_state, score = recovery.detect_state(screenshot)
    log_info(f"Detected screen state: {Colors.BOLD}{initial_state.value}{Colors.RESET} (score: {score:.4f})")

    # 3. Configure and Initialize CityHarvestTask
    config = CityHarvestConfig(
        max_stabilize_attempts=6,
        post_shake_delay_s=2.5,
        timeout_s=30.0,
        close_threshold=0.12,
        pattern_dir="patterns",
    )

    task = CityHarvestTask(
        adapter=adapter,
        config=config,
        entry_recovery=recovery,
        on_state_change=log_state,
        on_progress=log_step,
    )

    # If --shake-only was specified, execute shake test directly
    if args.shake_only:
        log_banner("TESTING EMULATOR SHAKE DIRECTLY (--shake-only)")
        log_info("Triggering device shake via native ldconsole rock (fallback: Ctrl+6)...")
        log_info("LOOK AT YOUR LDPLAYER EMULATOR SCREEN NOW to confirm the window shakes / resources fly!")
        time.sleep(1.0)
        success = task._trigger_shake()
        if success:
            log_success("Shake commands dispatched successfully to LDPlayer window!")
            log_info("Waiting 2.5s for harvest animation...")
            time.sleep(2.5)
            log_success("Direct shake test complete.")
            sys.exit(0)
        else:
            log_error(f"Shake dispatch failed: {task._error}")
            sys.exit(1)

    log_info(
        f"Task config initialized: max_stabilize={config.max_stabilize_attempts}, "
        f"post_shake_delay={config.post_shake_delay_s}s, timeout={config.timeout_s}s"
    )

    # 4. Run Full Task Execution
    log_banner("EXECUTING CITY HARVEST TASK")
    start_time = time.time()
    try:
        result: CityHarvestResult = task.run()
    except KeyboardInterrupt:
        log_error("Execution interrupted by user (Ctrl+C). Signaling task cancellation...")
        task.cancel()
        result = CityHarvestResult.CANCELLED
    except Exception as exc:
        log_error(f"Unhandled exception during task run: {exc}")
        result = CityHarvestResult.TECHNICAL_FAILURE

    elapsed = time.time() - start_time
    final_status = task.status()

    # 5. Output Final Verdict & Summary
    log_banner("TASK EXECUTION SUMMARY")
    print(f"  * Final Result : {Colors.BOLD}{result.value}{Colors.RESET}")
    print(f"  * Final State  : {final_status.get('state')}")
    print(f"  * Elapsed Time : {elapsed:.2f}s")
    if final_status.get("error"):
        print(f"  * Error Info   : {Colors.RED}{final_status.get('error')}{Colors.RESET}")

    if result == CityHarvestResult.SUCCESS:
        log_success("City Resource Harvest completed successfully! All in-city resources collected.")
        sys.exit(0)
    else:
        log_error(f"City Resource Harvest finished with failure: {result.value}")
        sys.exit(1)


if __name__ == "__main__":
    main()
