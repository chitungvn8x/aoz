"""
QuestTask Full Flow Controlled Live Validation Utility

Executes a complete, end-to-end live run of QuestTask.run() on LDPlayer.

Flow:
    1. Attach to Default desktop (Windows session compatibility)
    2. Connect LDPlayerAdapter
    3. Verify entry state: MAIN_CITY with MC_QUEST_REWARD indicator
    4. Execute QuestTask.run()
       - Slice 1: Open Quest, verify QUEST_DAILY, analyze Daily chests
       - Slice 2: Click Daily chest, detect popup, dismiss with 1 ESC, verify QUEST_DAILY
       - Slice 3: Click Growth tab, verify QUEST_GROWTH, claim rewards in auto-expanded group
       - Slice 4: Final exit back to MAIN_CITY or WORLD_MAP via ESC
    5. Verify terminal state (MAIN_CITY or WORLD_MAP)
    6. Generate comprehensive audit report
"""

import sys
import os
import time
from typing import Optional, Tuple, List, Dict, Any

# Step 1: Attach to interactive Default desktop before any GUI or OpenCV imports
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
from quest_task import QuestTask, QuestDetector, QuestResult, DailyChestTarget, FINAL_EXIT_MAX_STEPS


class FullFlowSafetyViolation(Exception):
    """Raised when safety limits are exceeded during live full flow run."""
    pass


class SafetyAuditedAdapter:
    """
    Audited adapter wrapper that records all emulator actions and enforces
    hard safety limits to protect the live account.
    """
    MAX_TOTAL_CLICKS = 30
    MAX_TOTAL_ESCS = 20

    def __init__(self, base_adapter):
        self.base_adapter = base_adapter
        self.clicks: List[Dict[str, Any]] = []
        self.keys: List[Dict[str, Any]] = []
        self.capture_count = 0

    def capture_game_area(self) -> np.ndarray:
        self.capture_count += 1
        return self.base_adapter.capture_game_area()

    def click(self, x: int, y: int):
        x = int(x)
        y = int(y)
        if len(self.clicks) >= self.MAX_TOTAL_CLICKS:
            raise FullFlowSafetyViolation(
                f"Exceeded maximum allowed clicks ({self.MAX_TOTAL_CLICKS})"
            )
        entry = {"x": x, "y": y, "timestamp": time.time(), "seq": len(self.clicks) + 1}
        self.clicks.append(entry)
        print(f"[SafetyAuditor] Click #{entry['seq']} at ({x}, {y})")

        # Ensure LDPlayer is foreground and focused
        import ctypes
        ctypes.windll.user32.SetForegroundWindow(self.base_adapter._hwnd)
        time.sleep(0.08)

        # Send reliable touch event with 50ms hold
        screen_x, screen_y = self.base_adapter.game_to_screen(x, y)
        screen_x = int(screen_x)
        screen_y = int(screen_y)
        ctypes.windll.user32.SetCursorPos(screen_x, screen_y)
        ctypes.windll.user32.mouse_event(0x0002, screen_x, screen_y, 0, 0)  # LEFTDOWN
        time.sleep(0.05)
        ctypes.windll.user32.mouse_event(0x0004, screen_x, screen_y, 0, 0)  # LEFTUP

    def send_key(self, key: str):
        if key == "{ESC}":
            esc_count = sum(1 for k in self.keys if k["key"] == "{ESC}")
            if esc_count >= self.MAX_TOTAL_ESCS:
                raise FullFlowSafetyViolation(
                    f"Exceeded maximum allowed ESCs ({self.MAX_TOTAL_ESCS})"
                )
        entry = {"key": key, "timestamp": time.time(), "seq": len(self.keys) + 1}
        self.keys.append(entry)
        print(f"[SafetyAuditor] Key #{entry['seq']}: {key}")
        return self.base_adapter.send_key(key)

    def swipe(self, x1: int, y1: int, x2: int, y2: int):
        raise FullFlowSafetyViolation("Swiping is strictly forbidden during QuestTask")


def run_full_flow() -> int:
    print("=" * 70)
    print("AOZ QUEST TASK - FULL FLOW CONTROLLED LIVE VALIDATION")
    print("=" * 70)
    print()

    # Connect adapter
    print("[Init] Connecting to LDPlayerAdapter...")
    base_adapter = LDPlayerAdapter()
    base_adapter.connect()
    print(f"[Init] Connected to HWND: {base_adapter._hwnd}")

    adapter = SafetyAuditedAdapter(base_adapter)
    detector = QuestDetector()

    # Preflight Entry Verification
    os.makedirs("debug/quest_live", exist_ok=True)
    raw_entry = adapter.capture_game_area()
    bgr_entry = cv2.cvtColor(raw_entry, cv2.COLOR_RGB2BGR) if raw_entry.shape[2] == 3 else raw_entry
    cv2.imwrite("debug/quest_live/full_flow_entry_preflight.png", bgr_entry)

    task = QuestTask(adapter)
    is_main_city = task._detect_main_city(bgr_entry)
    has_reward, blue_bright = detector.detect_mc_quest_reward(bgr_entry)

    print(f"[Preflight] MAIN_CITY detected: {is_main_city}")
    print(f"[Preflight] Quest reward badge: {has_reward} (blue_bright={blue_bright:.0f})")

    if not is_main_city:
        print("[Preflight] FAIL: Emulator is not at MAIN_CITY. Aborting full flow.")
        return 1

    if not has_reward:
        print("[Preflight] Notice: Quest reward badge not present. Task may terminate early.")

    print()
    print(">>> STARTING QuestTask.run() <<<")
    start_time = time.time()
    
    try:
        final_result, chest_target = task.run()
    except FullFlowSafetyViolation as e:
        print(f"\n[ERROR] Safety Violation: {e}")
        return 2
    except Exception as e:
        print(f"\n[ERROR] Unexpected Exception: {e}")
        import traceback
        traceback.print_exc()
        return 3

    end_time = time.time()
    duration = end_time - start_time
    print(f"\n>>> QuestTask.run() FINISHED in {duration:.2f}s <<<")

    # Postflight Terminal Verification
    raw_terminal = adapter.capture_game_area()
    bgr_terminal = cv2.cvtColor(raw_terminal, cv2.COLOR_RGB2BGR) if raw_terminal.shape[2] == 3 else raw_terminal
    cv2.imwrite("debug/quest_live/full_flow_terminal.png", bgr_terminal)

    is_terminal_main_city = task._detect_main_city(bgr_terminal)
    is_terminal_world_map = task._detect_world_map(bgr_terminal)

    total_clicks = len(adapter.clicks)
    total_escs = sum(1 for k in adapter.keys if k["key"] == "{ESC}")
    total_captures = adapter.capture_count

    # Print Summary Report
    print()
    print("=" * 70)
    print("QUEST TASK FULL FLOW LIVE VALIDATION REPORT")
    print("=" * 70)
    print(f"Result Enum:                {final_result.value}")
    print(f"Duration:                   {duration:.2f}s")
    print(f"Total Captures:             {total_captures}")
    print(f"Total Clicks:               {total_clicks}")
    print(f"Total ESCs:                 {total_escs}")
    print(f"Daily Chest Target Index:   {chest_target.target_index if chest_target else 'N/A'}")
    if chest_target:
        print(f"Daily Chest States:         {[s.value for s in chest_target.chest_states]}")
    print(f"Terminal MAIN_CITY:         {'YES' if is_terminal_main_city else 'NO'}")
    print(f"Terminal WORLD_MAP:         {'YES' if is_terminal_world_map else 'NO'}")
    print("-" * 70)

    success = final_result in (
        QuestResult.SUCCESS_MAIN_CITY,
        QuestResult.SUCCESS_WORLD_MAP,
        QuestResult.NO_QUEST_REWARD_AVAILABLE,
        QuestResult.GROWTH_COMPLETE
    )

    if success and (is_terminal_main_city or is_terminal_world_map):
        print("OVERALL STATUS: PASS")
        report_status = "PASS"
        exit_code = 0
    else:
        print("OVERALL STATUS: FAIL / BLOCKED")
        report_status = "FAIL"
        exit_code = 4

    print("=" * 70)

    coord_str = f"({chest_target.target_x}, {chest_target.target_y})" if (chest_target and chest_target.target_x is not None) else "N/A"
    report_md = f"""# QuestTask Full Flow Live Validation Report

- **Date / Timestamp:** {time.strftime('%Y-%m-%d %H:%M:%S')}
- **Target Emulator:** LDPlayer (HWND={base_adapter._hwnd})
- **Overall Status:** {report_status}
- **Result Enum:** `{final_result.value}`
- **Execution Duration:** {duration:.2f} seconds

## Action & Verification Metrics
| Metric | Value | Constraint / Limit |
|---|---|---|
| Total Fresh Captures | {total_captures} | Monitored |
| Total Clicks | {total_clicks} | Max {SafetyAuditedAdapter.MAX_TOTAL_CLICKS} |
| Total ESC Actions | {total_escs} | Max {SafetyAuditedAdapter.MAX_TOTAL_ESCS} |
| Entry State Verified | MAIN_CITY | Required |
| Terminal State Verified | {'MAIN_CITY' if is_terminal_main_city else ('WORLD_MAP' if is_terminal_world_map else 'UNKNOWN')} | MAIN_CITY or WORLD_MAP |

## Daily Chest Details
- **Has Reward:** {chest_target.has_reward if chest_target else 'N/A'}
- **Target Index:** {chest_target.target_index if chest_target else 'N/A'}
- **Target Coordinate:** {coord_str}
- **States:** {', '.join([s.value for s in chest_target.chest_states]) if chest_target else 'N/A'}

## Audit Trail of Actions
"""
    for click in adapter.clicks:
        report_md += f"- Click #{click['seq']}: ({click['x']}, {click['y']})\n"
    for key in adapter.keys:
        report_md += f"- Key #{key['seq']}: `{key['key']}`\n"

    with open("full_flow_validation_report.md", "w", encoding="utf-8") as f:
        f.write(report_md)
    print("\nSaved report to full_flow_validation_report.md")

    return exit_code


if __name__ == "__main__":
    sys.exit(run_full_flow())
