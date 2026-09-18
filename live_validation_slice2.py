"""
QuestTask Slice 2 Controlled Live Validation

Runs ONLY the controlled transition:
QUEST_DAILY → resolve Daily chest target → click exactly once → 
detect QUEST_REWARD_POPUP → ESC exactly once → verify QUEST_DAILY → STOP

DO NOT:
- Enter Growth Quest
- Continue to Slice 3
- Repeat chest click
- Spam ESC

Usage:
    python live_validation_slice2.py
"""

import sys
import os
import cv2
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from quest_task import QuestDetector, QuestTask, QuestConfig


class Slice2LiveReport:
    """Collects Slice 2 live validation results."""
    
    def __init__(self):
        # Entry state
        self.quest_daily_detected = False
        self.quest_daily_score = 0.0
        
        # Daily reward check
        self.daily_has_reward = False
        self.daily_reward_score = 0.0
        
        # Chest analysis
        self.chest_states = []
        self.opened_prefix = 0
        self.target_index = None
        self.target_box = None
        self.target_center = None
        self.target_is_closed = False
        
        # Chest action
        self.chest_click_executed = False
        self.chest_click_x = 0
        self.chest_click_y = 0
        self.daily_chest_clicks = 0
        
        # Popup detection
        self.popup_detected = False
        self.popup_score = 1.0
        
        # ESC action
        self.esc_presses = 0
        
        # Post-ESC verification
        self.popup_after_esc = True
        self.quest_daily_after_esc = False
        
        # Diagnostic files
        self.diagnostic_files = []
        
        # Final result
        self.result = "FAIL"
        self.result_reason = ""
    
    def print_report(self):
        print()
        print("=" * 70)
        print("SLICE 2 LIVE VALIDATION REPORT")
        print("=" * 70)
        print()
        
        print("1. Entry State")
        print("-" * 70)
        print("  QUEST_DAILY: %s" % ("PASS" if self.quest_daily_detected else "FAIL"))
        print("  score/evidence: %.4f" % self.quest_daily_score)
        print()
        
        print("2. DAILY_HAS_REWARD")
        print("-" * 70)
        print("  result: %s" % ("True" if self.daily_has_reward else "False"))
        print("  score: %.4f" % self.daily_reward_score)
        print("  %s" % ("PASS" if self.daily_has_reward else "FAIL"))
        print()
        
        print("3. Fresh Chest Analysis")
        print("-" * 70)
        print("  Chest states: %s" % self.chest_states)
        print("  Opened prefix: %d" % self.opened_prefix)
        print("  Selected target index: %s" % self.target_index)
        print("  Selected target box: %s" % self.target_box)
        print("  Selected target center: %s" % self.target_center)
        print("  Templates used: ['daily_chest_closed_small', 'daily_chest_closed_large', 'daily_chest_opened_small']")
        print()
        
        print("4. Chest Action")
        print("-" * 70)
        print("  Target verified CLOSED: %s" % ("YES" if self.target_is_closed else "NO"))
        print("  Click coordinate: (%d, %d)" % (self.chest_click_x, self.chest_click_y))
        print("  Daily chest clicks executed: %d" % self.daily_chest_clicks)
        print("  Expected: 1")
        print("  %s" % ("PASS" if self.daily_chest_clicks == 1 else "FAIL"))
        print()
        
        print("5. QUEST_REWARD_POPUP")
        print("-" * 70)
        print("  Detected: %s" % ("YES" if self.popup_detected else "NO"))
        print("  Score: %.4f" % self.popup_score)
        print("  Threshold: 0.15")
        print("  %s" % ("PASS" if self.popup_detected else "FAIL"))
        print()
        
        print("6. ESC Action")
        print("-" * 70)
        print("  ESC presses executed: %d" % self.esc_presses)
        print("  Expected: 1 only if popup was detected")
        print()
        
        print("7. Post-ESC State")
        print("-" * 70)
        print("  QUEST_REWARD_POPUP: %s" % ("True" if self.popup_after_esc else "False"))
        print("  QUEST_DAILY: %s" % ("True" if self.quest_daily_after_esc else "False"))
        print()
        
        print("8. Final Observed State")
        print("-" * 70)
        print("  Expected on PASS: QUEST_DAILY")
        print()
        
        print("9. Forbidden Actions Confirmation")
        print("-" * 70)
        print("  Daily chest clicks: <= 1")
        print("  ESC presses: <= 1")
        print("  Growth tab clicks: 0")
        print("  Quest clicks: 0")
        print("  Blind retries: 0")
        print("  Shared changes: NONE")
        print()
        
        print("10. Diagnostic Files")
        print("-" * 70)
        for f in self.diagnostic_files:
            print("  %s" % f)
        print()
        
        print("11. Live Result")
        print("-" * 70)
        print("  %s" % self.result)
        if self.result == "PASS":
            print("  Reason: QUEST_DAILY -> chest click x1 -> QUEST_REWARD_POPUP -> ESC x1 -> QUEST_DAILY")
        else:
            print("  Reason: %s" % self.result_reason)
        print()
        print("=" * 70)


def main():
    print("=" * 70)
    print("QUEST TASK SLICE 2 CONTROLLED LIVE VALIDATION")
    print("=" * 70)
    print()
    print("Running ONLY controlled transition:")
    print("  QUEST_DAILY -> chest click x1 -> QUEST_REWARD_POPUP -> ESC x1 -> QUEST_DAILY")
    print()
    print("DO NOT:")
    print("  - Enter Growth Quest")
    print("  - Continue to Slice 3")
    print("  - Repeat chest click")
    print("  - Spam ESC")
    print()
    
    report = Slice2LiveReport()
    adapter = None
    
    try:
        # ============================================================
        # Step 0: Connect to emulator
        # ============================================================
        print("[Step 0] Connecting to emulator...")
        from ldplayer_adapter import LDPlayerAdapter
        adapter = LDPlayerAdapter()
        adapter.connect()
        print("[Step 0] Connected to emulator")
        print()
        
        # ============================================================
        # Step 1: Capture fresh screenshot and verify QUEST_DAILY
        # ============================================================
        print("[Step 1] Capturing fresh screenshot and verifying QUEST_DAILY...")
        screenshot_bgr = adapter.capture_game_area()
        screenshot_bgr = cv2.cvtColor(screenshot_bgr, cv2.COLOR_RGB2BGR)
        
        # Save diagnostic screenshot
        os.makedirs("debug/quest_live", exist_ok=True)
        screenshot_path = "debug/quest_live/slice2_live_entry_daily.png"
        cv2.imwrite(screenshot_path, screenshot_bgr)
        report.diagnostic_files.append(screenshot_path)
        
        # Detect QUEST_DAILY using production method
        detector = QuestDetector()
        
        quest_daily_detected, quest_daily_score = detector.detect_quest_daily(screenshot_bgr)
        report.quest_daily_detected = quest_daily_detected
        report.quest_daily_score = quest_daily_score
        
        if not quest_daily_detected:
            print("[Step 1] QUEST_DAILY not detected")
            report.result = "BLOCKED"
            report.result_reason = "LIVE_FAIL_WRONG_ENTRY_STATE"
            report.print_report()
            return 1
        
        print("[Step 1] QUEST_DAILY verified (score=%.4f)" % quest_daily_score)
        print()
        
        # ============================================================
        # Step 2: Verify DAILY_HAS_REWARD
        # ============================================================
        print("[Step 2] Verifying DAILY_HAS_REWARD...")
        daily_has_reward, daily_reward_score = detector.detect_daily_has_reward(screenshot_bgr)
        report.daily_has_reward = daily_has_reward
        report.daily_reward_score = daily_reward_score
        
        if not daily_has_reward:
            print("[Step 2] DAILY_HAS_REWARD is False")
            report.result = "BLOCKED"
            report.result_reason = "LIVE_BLOCKED_NO_DAILY_REWARD"
            report.print_report()
            return 1
        
        print("[Step 2] DAILY_HAS_REWARD verified (score=%.4f)" % daily_reward_score)
        print()
        
        # ============================================================
        # Step 3: Fresh chest analysis
        # ============================================================
        print("[Step 3] Running production chest analysis...")
        chest_target = detector.analyze_daily_chests(screenshot_bgr)
        
        report.chest_states = [s.value for s in chest_target.chest_states]
        report.target_index = chest_target.target_index
        
        if chest_target.target_index is not None:
            report.target_box = "(%d, %d, %d, %d)" % (
                detector.daily_chest_crops[chest_target.target_index][0],
                detector.daily_chest_crops[chest_target.target_index][1],
                detector.daily_chest_crops[chest_target.target_index][2],
                detector.daily_chest_crops[chest_target.target_index][3],
            )
            report.target_center = "(%d, %d)" % (chest_target.target_x, chest_target.target_y)
        
        # Calculate opened prefix
        opened_indices = [i for i, s in enumerate(chest_target.chest_states) if s.value == "OPENED"]
        report.opened_prefix = len(opened_indices)
        
        print("  Chest states: %s" % report.chest_states)
        print("  Opened prefix: %d" % report.opened_prefix)
        print("  Selected target index: %s" % report.target_index)
        print("  Selected target box: %s" % report.target_box)
        print("  Selected target center: %s" % report.target_center)
        print()
        
        # ============================================================
        # Step 4: Target safety guard
        # ============================================================
        print("[Step 4] Verifying target safety guard...")
        
        if chest_target.target_index is None:
            print("[Step 4] No target index selected")
            report.result = "FAIL"
            report.result_reason = "LIVE_BLOCKED_INVALID_DAILY_CHEST_TARGET"
            report.print_report()
            return 1
        
        # Verify target is CLOSED
        target_state = chest_target.chest_states[chest_target.target_index]
        target_is_closed = (target_state.value == "CLOSED")
        report.target_is_closed = target_is_closed
        
        if not target_is_closed:
            print("[Step 4] Target is not CLOSED (state=%s)" % target_state.value)
            report.result = "FAIL"
            report.result_reason = "LIVE_BLOCKED_INVALID_DAILY_CHEST_TARGET"
            report.print_report()
            return 1
        
        # Verify center lies inside target box
        target_crop = detector.daily_chest_crops[chest_target.target_index]
        center_x, center_y = chest_target.target_x, chest_target.target_y
        center_in_box = (target_crop[0] <= center_x <= target_crop[2] and
                        target_crop[1] <= center_y <= target_crop[3])
        
        if not center_in_box:
            print("[Step 4] Center (%d, %d) not inside target box %s" % 
                  (center_x, center_y, str(target_crop)))
            report.result = "FAIL"
            report.result_reason = "LIVE_BLOCKED_INVALID_DAILY_CHEST_TARGET"
            report.print_report()
            return 1
        
        # Verify QUEST_DAILY still True
        quest_daily_still, _ = detector.detect_quest_daily(screenshot_bgr)
        if not quest_daily_still:
            print("[Step 4] QUEST_DAILY no longer detected")
            report.result = "FAIL"
            report.result_reason = "LIVE_BLOCKED_INVALID_DAILY_CHEST_TARGET"
            report.print_report()
            return 1
        
        print("[Step 4] Target safety guard PASSED")
        print()
        
        # ============================================================
        # Step 5: Daily chest action (ONE click only)
        # ============================================================
        print("[Step 5] Clicking daily chest (ONE click only)...")
        report.chest_click_x = chest_target.target_x
        report.chest_click_y = chest_target.target_y
        
        adapter.click(chest_target.target_x, chest_target.target_y)
        report.chest_click_executed = True
        report.daily_chest_clicks = 1
        
        print("[Step 5] Daily chest click executed at (%d, %d)" % 
              (chest_target.target_x, chest_target.target_y))
        print("[Step 5] Daily chest clicks executed: 1")
        print()
        
        # ============================================================
        # Step 6: Wait for QUEST_REWARD_POPUP
        # ============================================================
        print("[Step 6] Waiting for QUEST_REWARD_POPUP...")
        time.sleep(2)  # Realistic UI transition time
        
        # Capture NEW screenshot
        screenshot_popup = adapter.capture_game_area()
        screenshot_popup = cv2.cvtColor(screenshot_popup, cv2.COLOR_RGB2BGR)
        
        # Save diagnostic screenshot
        screenshot_popup_path = "debug/quest_live/slice2_live_after_chest_click.png"
        cv2.imwrite(screenshot_popup_path, screenshot_popup)
        report.diagnostic_files.append(screenshot_popup_path)
        
        # Run production QUEST_REWARD_POPUP detector
        popup_detected, popup_score = detector.detect_quest_reward_popup(screenshot_popup)
        report.popup_detected = popup_detected
        report.popup_score = popup_score
        
        print("[Step 6] QUEST_REWARD_POPUP detector result:")
        print("  Detected: %s" % ("YES" if popup_detected else "NO"))
        print("  Score: %.4f" % popup_score)
        print("  Threshold: 0.15")
        
        if not popup_detected:
            print("[Step 6] Popup NOT detected")
            print("[Step 6] Do NOT click chest again")
            print("[Step 6] Do NOT press ESC")
            
            report.result = "FAIL"
            report.result_reason = "LIVE_FAIL_REWARD_POPUP_TRANSITION"
            report.print_report()
            return 1
        
        print("[Step 6] Popup detected - PASS")
        print()
        
        # ============================================================
        # Step 7: ESC exactly once
        # ============================================================
        print("[Step 7] Pressing ESC exactly once...")
        
        # Confirm ESC presses executed = 0 before ESC
        print("[Step 7] ESC presses executed before ESC: 0")
        
        # Press ESC once
        adapter.send_key("{ESC}")
        report.esc_presses = 1
        time.sleep(1)  # Realistic UI transition time
        
        print("[Step 7] ESC pressed once")
        print("[Step 7] ESC presses executed: 1")
        print()
        
        # ============================================================
        # Step 8: After ESC verification
        # ============================================================
        print("[Step 8] Verifying state after ESC...")
        
        # Capture NEW screenshot
        screenshot_after_esc = adapter.capture_game_area()
        screenshot_after_esc = cv2.cvtColor(screenshot_after_esc, cv2.COLOR_RGB2BGR)
        
        # Save diagnostic screenshot
        screenshot_after_esc_path = "debug/quest_live/slice2_live_after_esc.png"
        cv2.imwrite(screenshot_after_esc_path, screenshot_after_esc)
        report.diagnostic_files.append(screenshot_after_esc_path)
        
        # Verify QUEST_REWARD_POPUP = False
        popup_after_esc, _ = detector.detect_quest_reward_popup(screenshot_after_esc)
        report.popup_after_esc = popup_after_esc
        
        # Verify QUEST_DAILY = True
        quest_daily_after_esc, _ = detector.detect_quest_daily(screenshot_after_esc)
        report.quest_daily_after_esc = quest_daily_after_esc
        
        print("[Step 8] Post-ESC state:")
        print("  QUEST_REWARD_POPUP: %s" % ("True" if popup_after_esc else "False"))
        print("  QUEST_DAILY: %s" % ("True" if quest_daily_after_esc else "False"))
        
        # Check success condition
        if popup_after_esc:
            print("[Step 8] Popup still visible after ESC")
            print("[Step 8] Do NOT press ESC again")
            report.result = "FAIL"
            report.result_reason = "LIVE_FAIL_POPUP_DISMISS"
            report.print_report()
            return 1
        
        if not quest_daily_after_esc:
            print("[Step 8] QUEST_DAILY not detected after popup closed")
            report.result = "FAIL"
            report.result_reason = "LIVE_FAIL_POST_POPUP_STATE"
            report.print_report()
            return 1
        
        print("[Step 8] Post-ESC verification PASSED")
        print()
        
        # ============================================================
        # Step 9: SUCCESS STOP POINT
        # ============================================================
        print("[Step 9] SUCCESS STOP POINT REACHED")
        print()
        print("All conditions met:")
        print("  [OK] initial QUEST_DAILY = True")
        print("  [OK] DAILY_HAS_REWARD = True")
        print("  [OK] fresh target resolved")
        print("  [OK] Daily chest clicked exactly once")
        print("  [OK] QUEST_REWARD_POPUP = True")
        print("  [OK] ESC executed exactly once")
        print("  [OK] QUEST_REWARD_POPUP = False afterward")
        print("  [OK] QUEST_DAILY = True afterward")
        print()
        print("Controlled Slice 2 Live Result = PASS")
        print()
        print("STOP IMMEDIATELY.")
        print("Do NOT continue to:")
        print("  - another Daily chest")
        print("  - Growth Quest")
        print("  - MAIN_CITY")
        print("  - full QuestTask")
        print()
        
        report.result = "PASS"
        report.result_reason = "QUEST_DAILY → chest click x1 → QUEST_REWARD_POPUP → ESC x1 → QUEST_DAILY"
        report.print_report()
        return 0
    
    except Exception as e:
        print()
        print("[ERROR] Exception during live validation:")
        print("  %s" % str(e))
        import traceback
        traceback.print_exc()
        
        report.result = "FAIL"
        report.result_reason = "Exception: %s" % str(e)
        report.print_report()
        return 1


if __name__ == "__main__":
    sys.exit(main())