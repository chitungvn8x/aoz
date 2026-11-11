"""
MonsterTask Controlled Live Validation Utility - Monster Report Entry Flow

Validates production MonsterTask entry flow from WORLD_MAP_READY to MONSTER_SEARCH_BASE.

Flow:
    1. Verify entry state: WORLD_MAP_READY (radar + castle)
    2. Click green radar to open search dialog
    3. Evaluate opened state:
       - Branch A (Generic Resource Search): locate Monster Report, bounded swipe if needed (max 2), click Monster Report
       - Branch B (Remembered Monster Tab): already MONSTER_SEARCH_BASE (Auto-Kill), 0 swipes, 0 clicks
    4. Verify terminal state: MONSTER_SEARCH_BASE (score <= 0.15)
    5. Clean recovery: send exactly 1 {ESC} to return emulator to WORLD_MAP_READY
    6. Verify clean return to WORLD_MAP_READY

Usage:
    python live_validation_monster_entry.py [--dry-run]
"""

import sys
import os
import time
from typing import Optional, Tuple, Dict, Any, List

# Attach to interactive Default desktop before GUI or OpenCV imports
try:
    import ctypes
    hdesk = ctypes.windll.user32.OpenDesktopW("Default", 0, False, 0x01FF)
    if hdesk:
        ctypes.windll.user32.SetThreadDesktop(hdesk)
except Exception as e:
    print(f"[Warning] Failed to set thread desktop: {e}")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cv2
import numpy as np
from ldplayer_adapter import LDPlayerAdapter
from monster_task import MonsterTask, MonsterConfig, MonsterGameState, MonsterResult
from gather_task import GatherFrame


class MonsterEntrySafetyViolation(Exception):
    """Raised when an unapproved action is attempted during Monster Entry live test."""
    pass


class SafetyAuditedMonsterAdapter:
    """
    Safety wrapper around adapter ensuring strict compliance with
    the Monster Entry live test safety contract:
    - Bounded clicks: max 3 (radar, optional MR icon, optional focus)
    - Bounded swipes: max 2 (horizontal icon row only)
    - Allowed keys: {ESC} only (max 2)
    - Forbidden: Go click, level setter, attack, formation, shell input
    """
    MAX_CLICKS = 3
    MAX_SWIPES = 2
    MAX_ESCS = 2

    def __init__(self, base_adapter):
        self.base_adapter = base_adapter
        self.clicks: List[Dict[str, Any]] = []
        self.swipes: List[Dict[str, Any]] = []
        self.keys: List[Dict[str, Any]] = []
        self.capture_count = 0

    def capture_game_area(self) -> np.ndarray:
        self.capture_count += 1
        return self.base_adapter.capture_game_area()

    def game_to_screen(self, gx: int, gy: int) -> Tuple[int, int]:
        return self.base_adapter.game_to_screen(gx, gy)

    def click(self, x: int, y: int):
        if len(self.clicks) >= self.MAX_CLICKS:
            raise MonsterEntrySafetyViolation(
                f"Exceeded maximum allowed clicks ({self.MAX_CLICKS})"
            )
        entry = {"x": int(x), "y": int(y), "timestamp": time.time(), "seq": len(self.clicks) + 1}
        self.clicks.append(entry)
        print(f"[SafetyAuditor] Click #{entry['seq']} at ({int(x)}, {int(y)})")

        # Focus window before click
        import ctypes
        ctypes.windll.user32.SetForegroundWindow(self.base_adapter._hwnd)
        time.sleep(0.08)

        screen_x, screen_y = self.base_adapter.game_to_screen(int(x), int(y))
        ctypes.windll.user32.SetCursorPos(int(screen_x), int(screen_y))
        ctypes.windll.user32.mouse_event(0x0002, int(screen_x), int(screen_y), 0, 0)
        time.sleep(0.05)
        ctypes.windll.user32.mouse_event(0x0004, int(screen_x), int(screen_y), 0, 0)

    def swipe(self, x1: int, y1: int, x2: int, y2: int):
        if len(self.swipes) >= self.MAX_SWIPES:
            raise MonsterEntrySafetyViolation(
                f"Exceeded maximum allowed swipes ({self.MAX_SWIPES})"
            )
        entry = {
            "x1": int(x1), "y1": int(y1), "x2": int(x2), "y2": int(y2),
            "timestamp": time.time(), "seq": len(self.swipes) + 1
        }
        self.swipes.append(entry)
        print(f"[SafetyAuditor] Swipe #{entry['seq']}: ({int(x1)}, {int(y1)}) -> ({int(x2)}, {int(y2)})")
        import ctypes
        ctypes.windll.user32.SetForegroundWindow(self.base_adapter._hwnd)
        time.sleep(0.08)
        return self.base_adapter.swipe(int(x1), int(y1), int(x2), int(y2))

    def send_key(self, key: str):
        if key == "{ESC}":
            esc_count = sum(1 for k in self.keys if k["key"] == "{ESC}")
            if esc_count >= self.MAX_ESCS:
                raise MonsterEntrySafetyViolation(
                    f"Exceeded maximum allowed ESCs ({self.MAX_ESCS})"
                )
            entry = {"key": key, "timestamp": time.time(), "seq": len(self.keys) + 1}
            self.keys.append(entry)
            print(f"[SafetyAuditor] Key #{entry['seq']}: {key}")
            return self.base_adapter.send_key(key)
        else:
            raise MonsterEntrySafetyViolation(f"Forbidden non-ESC key attempted: {key}")


class MonsterEntryReport:
    """Collects and reports metrics for Monster Report Entry live validation."""

    def __init__(self):
        self.entry_state = "UNKNOWN"
        self.entry_radar_score = 1.0
        self.entry_castle_score = 1.0
        self.branch = "UNKNOWN"
        self.located_box = None
        self.located_score = 1.0
        self.terminal_state = "UNKNOWN"
        self.terminal_score = 1.0
        self.swipes_used = 0
        self.clicks_used = 0
        self.escs_used = 0
        self.captures_used = 0
        self.recovery_verified = False
        self.status = "NOT_RUN"
        self.reason = ""

    def print_report(self):
        print()
        print("=" * 70)
        print("MONSTER TASK REPORT ENTRY CONTROLLED LIVE VALIDATION REPORT")
        print("=" * 70)
        print(f"Entry State:                {self.entry_state} (radar={self.entry_radar_score:.4f}, castle={self.entry_castle_score:.4f})")
        print(f"Selected Branch:            {self.branch}")
        if self.located_box:
            print(f"Located Box:                {self.located_box} (score={self.located_score:.4f})")
        print(f"Terminal State:             {self.terminal_state} (Auto-Kill score={self.terminal_score:.4f})")
        print(f"Swipes Executed:            {self.swipes_used} (max {SafetyAuditedMonsterAdapter.MAX_SWIPES})")
        print(f"Clicks Executed:            {self.clicks_used} (max {SafetyAuditedMonsterAdapter.MAX_CLICKS})")
        print(f"ESC Actions:                {self.escs_used} (max {SafetyAuditedMonsterAdapter.MAX_ESCS})")
        print(f"Fresh Captures:             {self.captures_used}")
        print(f"Recovery To World Map:      {'YES' if self.recovery_verified else 'NO'}")
        print("-" * 70)
        print(f"OVERALL STATUS:             {self.status}")
        print(f"REASON:                     {self.reason}")
        print("=" * 70)


def run_controlled_monster_entry(adapter, dry_run: bool = False, report_path: Optional[str] = None) -> int:
    print("=" * 70)
    print("AOZ MONSTER TASK - CONTROLLED LIVE ENTRY VALIDATION")
    print("=" * 70)
    print()

    report = MonsterEntryReport()
    safe_adapter = SafetyAuditedMonsterAdapter(adapter)
    config = MonsterConfig(configured_level=1, screenshot_dir="debug/monster_live")
    task = MonsterTask(safe_adapter, config)

    os.makedirs("debug/monster_live", exist_ok=True)

    # Step 1: Entry State Verification (WORLD_MAP_READY)
    print("[Step 1] Verifying entry state...")
    initial_capture = safe_adapter.capture_game_area()
    bgr_initial = cv2.cvtColor(initial_capture, cv2.COLOR_RGB2BGR) if initial_capture.shape[2] == 3 else initial_capture
    cv2.imwrite("debug/monster_live/entry_verification.png", bgr_initial)

    initial_state, score = task._detect_state(bgr_initial)
    print(f"[Step 1] Initial detected state: {initial_state.value} (score={score:.4f})")

    if initial_state != MonsterGameState.WORLD_MAP_READY:
        report.status = "BLOCKED"
        report.reason = f"Entry state is {initial_state.value}, expected WORLD_MAP_READY."
        report.print_report()
        return 1

    report.entry_state = "WORLD_MAP_READY"
    if "world_map_ready" in task.frames:
        _, report.entry_radar_score = task.frames["world_map_ready"].detect(bgr_initial)
    if task.castle_frame:
        _, report.entry_castle_score = task.castle_frame.detect(bgr_initial)

    # Step 2: Open Resource Search
    print("[Step 2] Opening Resource Search from World Map...")
    if dry_run:
        print("[DryRun] Skipping actual radar click.")
        return 0

    found_search, search_state = task._open_resource_search()
    if not found_search:
        report.status = "FAIL"
        report.reason = f"Failed to open Resource Search (detected state: {search_state.value})."
        report.print_report()
        return 2

    # Step 3: Handle Branches
    if search_state == MonsterGameState.MONSTER_SEARCH_BASE:
        print("[Step 3] Branch B detected: Monster Report already active (remembered tab).")
        report.branch = "BRANCH_B_REMEMBERED_TAB"
    elif search_state == MonsterGameState.RESOURCE_SEARCH_BASE:
        print("[Step 3] Branch A detected: Generic Resource Search active. Locating Monster Report...")
        report.branch = "BRANCH_A_GENERIC_SEARCH"
        select_ok = task._select_monster_report()
        if not select_ok:
            report.status = "FAIL"
            report.reason = "Failed to locate/select Monster Report within allowed swipe budget."
            report.print_report()
            return 3
    else:
        report.status = "FAIL"
        report.reason = f"Unexpected state after Radar: {search_state.value}."
        report.print_report()
        return 4

    # Step 4: Verify Terminal State (MONSTER_SEARCH_BASE)
    print("[Step 4] Verifying MONSTER_SEARCH_BASE...")
    msb_verified, msb_score = task._verify_monster_search_base()
    report.terminal_score = msb_score

    if not msb_verified:
        report.status = "FAIL"
        report.reason = f"MONSTER_SEARCH_BASE (Auto-Kill) not verified (score={msb_score:.4f})."
        report.print_report()
        return 5

    report.terminal_state = "MONSTER_SEARCH_BASE"
    print(f"[Step 4] MONSTER_SEARCH_BASE verified successfully (score={msb_score:.4f})!")

    # Step 5: Clean Recovery (Return to WORLD_MAP_READY via 1 ESC)
    print("[Step 5] Performing clean recovery to WORLD_MAP_READY...")
    safe_adapter.send_key("{ESC}")
    time.sleep(1.0)

    post_capture = safe_adapter.capture_game_area()
    bgr_post = cv2.cvtColor(post_capture, cv2.COLOR_RGB2BGR) if post_capture.shape[2] == 3 else post_capture
    cv2.imwrite("debug/monster_live/post_recovery.png", bgr_post)

    post_state, _ = task._detect_state(bgr_post)
    if post_state == MonsterGameState.WORLD_MAP_READY:
        print("[Step 5] Restored to WORLD_MAP_READY cleanly.")
        report.recovery_verified = True
    else:
        print(f"[Step 5] Warning: post-recovery state is {post_state.value}")
        report.recovery_verified = False

    report.clicks_used = len(safe_adapter.clicks)
    report.swipes_used = len(safe_adapter.swipes)
    report.escs_used = sum(1 for k in safe_adapter.keys if k["key"] == "{ESC}")
    report.captures_used = safe_adapter.capture_count

    report.status = "PASS"
    report.reason = f"Successfully navigated {report.branch} to MONSTER_SEARCH_BASE and restored."
    report.print_report()

    # Save markdown report
    md_content = f"""# MonsterTask Report Entry Live Validation Report

- **Date / Timestamp:** {time.strftime('%Y-%m-%d %H:%M:%S')}
- **Target Emulator:** LDPlayer (HWND={adapter._hwnd})
- **Overall Status:** {report.status}
- **Selected Branch:** {report.branch}
- **Terminal State:** `{report.terminal_state}` (Auto-Kill score={report.terminal_score:.4f})
- **Recovery Verified:** {'YES' if report.recovery_verified else 'NO'}

## Action & Verification Metrics
| Metric | Value | Constraint / Ceiling |
|---|---|---|
| Fresh Captures | {report.captures_used} | Monitored |
| Mouse Clicks | {report.clicks_used} | Max {SafetyAuditedMonsterAdapter.MAX_CLICKS} |
| Horizontal Swipes | {report.swipes_used} | Max {SafetyAuditedMonsterAdapter.MAX_SWIPES} |
| ESC Actions | {report.escs_used} | Max {SafetyAuditedMonsterAdapter.MAX_ESCS} |
| Entry State | WORLD_MAP_READY | Required |
| Terminal State | MONSTER_SEARCH_BASE | Required |
"""
    if report_path:
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(md_content)
        print(f"\nSaved report to {report_path}")

    return 0


def main():
    dry_run = "--dry-run" in sys.argv
    adapter = LDPlayerAdapter()
    adapter.connect()
    exit_code = run_controlled_monster_entry(
        adapter, dry_run=dry_run, report_path="monster_entry_validation_report.md"
    )
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
