"""
QuestTask Live Diagnostic - Controlled Live Validation (Slice 1).

This script runs a controlled live validation of QuestTask Slice 1.
It calls the REAL production methods from quest_task.py.

DO NOT:
- Click Daily chest
- Claim reward
- Enter Growth Quest
- Continue to Slice 2

Usage:
    python live_validation.py
"""

import sys
import os
import cv2
import time
import pickle

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from quest_task import QuestDetector, QuestTask, QuestConfig


# ============================================================
# DIAGNOSTIC REPORT
# ============================================================

class LiveReport:
    """Collects live validation results."""
    
    def __init__(self):
        self.main_city = False
        self.main_city_fail_reason = None
        self.mc_quest_reward = None
        self.largest_component_area = 0
        self.threshold = 50
        self.quest_has_reward = False
        self.visual_consistency = None
        # Quest button detection results
        self.quest_button_detected = False
        self.quest_button_score = 1.0
        self.quest_button_box = None
        self.quest_button_center = None
        self.quest_button_from_production = False
        # Quest click results
        self.quest_click_x = 0
        self.quest_click_y = 0
        self.quest_clicks = 0
        self.quest_daily_detected = False
        self.daily_has_reward = None
        self.daily_score = 0
        self.chest_states = []
        self.opened_prefix = 0
        self.target_index = None
        self.target_box = None
        self.target_center = None
        self.templates_used = []
        self.chest_click_executed = False
        self.final_state = "UNKNOWN"
        self.daily_chest_clicks = 0
        self.reward_claims = 0
        self.growth_clicks = 0
        self.esc_presses = 0
        self.blind_retries = 0
        self.shared_changes = "NONE"
        self.diagnostic_files = []
        self.result = "FAIL"
        self.result_reason = ""
    
    def print_report(self):
        print()
        print("=" * 70)
        print("LIVE VALIDATION REPORT")
        print("=" * 70)
        print()
        
        print("1. Entry State")
        print("-" * 70)
        print("  MAIN_CITY: %s" % ("PASS" if self.main_city else "FAIL"))
        if self.main_city_fail_reason:
            print("  Reason: %s" % self.main_city_fail_reason)
        print()
        
        print("2. MC_QUEST_REWARD Live Result")
        print("-" * 70)
        print("  Metric type: largest_connected_component_area")
        print("  Actual largest component area: %d" % self.largest_component_area)
        print("  Decision threshold: %d" % self.threshold)
        print("  QUEST_HAS_REWARD: %s" % self.quest_has_reward)
        print("  Visual consistency: %s" % (self.visual_consistency or "N/A"))
        status = "PASS" if (self.quest_has_reward and self.largest_component_area > self.threshold) or \
                         (not self.quest_has_reward and self.largest_component_area <= self.threshold) else "FAIL"
        print("  Status: %s" % status)
        print()
        
        print("3. Quest Action")
        print("-" * 70)
        if self.quest_has_reward:
            print("  QUEST_BUTTON detector: production QuestDetector.detect_quest_button()")
            print("  Hardcoded coordinate used: NO")
            print("  match score: %.4f" % self.quest_button_score)
            if self.quest_button_box:
                print("  match box: (%d, %d) to (%d, %d)" % (
                    self.quest_button_box[0], self.quest_button_box[1],
                    self.quest_button_box[2], self.quest_button_box[3]))
            else:
                print("  match box: None")
            if self.quest_button_center:
                print("  match center: (%d, %d)" % self.quest_button_center)
                print("  click coordinate: (%d, %d)" % self.quest_button_center)
            else:
                print("  match center: None")
                print("  click coordinate: N/A (Quest button not detected)")
            print("  Quest clicks executed: %d" % self.quest_clicks)
        else:
            print("  Action target box: N/A (no reward)")
            print("  Click coordinate: N/A")
        print()
        
        print("4. Quest Transition")
        print("-" * 70)
        if self.quest_has_reward:
            print("  QUEST_DAILY detected: %s" % ("YES" if self.quest_daily_detected else "NO"))
        else:
            print("  QUEST_DAILY detected: N/A (no reward)")
        print()
        
        print("5. DAILY_HAS_REWARD")
        print("-" * 70)
        if self.quest_daily_detected:
            print("  Result: %s" % self.daily_has_reward)
            print("  Score/evidence: %.4f" % self.daily_score)
            status = "PASS" if self.daily_has_reward is not None else "FAIL"
            print("  Status: %s" % status)
        else:
            print("  Result: N/A (not in QUEST_DAILY)")
        print()
        
        print("6. Chest Analysis")
        print("-" * 70)
        if self.quest_daily_detected and self.daily_has_reward:
            print("  Opened prefix: %d" % self.opened_prefix)
            print("  Selected target index: %s" % self.target_index)
            print("  Selected box: %s" % self.target_box)
            print("  Selected center coordinate: %s" % self.target_center)
            print("  Templates/layouts used: %s" % self.templates_used)
            print("  Chest states: %s" % self.chest_states)
        else:
            print("  Chest analysis: N/A")
        print("  CHEST CLICK EXECUTED: %s" % ("YES" if self.chest_click_executed else "NO"))
        print()
        
        print("7. Final Observed State")
        print("-" * 70)
        print("  State: %s" % self.final_state)
        print()
        
        print("8. Forbidden Actions Confirmation")
        print("-" * 70)
        print("  Daily chest clicks: %d" % self.daily_chest_clicks)
        print("  Reward claims: %d" % self.reward_claims)
        print("  Growth tab clicks: %d" % self.growth_clicks)
        print("  ESC presses: %d" % self.esc_presses)
        print("  Blind retries: %d" % self.blind_retries)
        print("  Shared changes: %s" % self.shared_changes)
        print()
        
        print("9. Diagnostic Files")
        print("-" * 70)
        if self.diagnostic_files:
            for f in self.diagnostic_files:
                print("  - %s" % f)
        else:
            print("  None")
        print()
        
        print("10. Live Result")
        print("-" * 70)
        print("  Result: %s" % self.result)
        print("  Reason: %s" % self.result_reason)
        print()
        print("=" * 70)


# ============================================================
# MAIN
# ============================================================

def main():
    print("=" * 70)
    print("QUEST TASK LIVE VALIDATION (Slice 1)")
    print("=" * 70)
    print()
    print("This is a controlled live validation, NOT an E2E test.")
    print("Do NOT click Daily chest, claim reward, or enter Growth Quest.")
    print()
    
    report = LiveReport()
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
        # Step 1: Capture fresh screenshot and verify MAIN_CITY
        # ============================================================
        print("[Step 1] Capturing fresh screenshot and verifying MAIN_CITY...")
        screenshot_bgr = adapter.capture_game_area()
        screenshot_bgr = cv2.cvtColor(screenshot_bgr, cv2.COLOR_RGB2BGR)
        
        # Save diagnostic screenshot
        os.makedirs("debug/quest_live", exist_ok=True)
        screenshot_path = "debug/quest_live/live_0001_main_city.png"
        cv2.imwrite(screenshot_path, screenshot_bgr)
        report.diagnostic_files.append(screenshot_path)
        
        # Detect MAIN_CITY using production method
        detector = QuestDetector()
        task = QuestTask(adapter, QuestConfig(screenshot_dir="debug/quest_live"))
        
        is_main_city = task._detect_main_city(screenshot_bgr)
        report.main_city = is_main_city
        
        if not is_main_city:
            report.main_city_fail_reason = "MAIN_CITY not detected"
            report.result = "FAIL"
            report.result_reason = "LIVE_FAIL_WRONG_ENTRY_STATE"
            report.final_state = "UNKNOWN"
            report.print_report()
            return 1
        
        print("[Step 1] MAIN_CITY verified")
        print()
        
        # ============================================================
        # Step 2: Run MC_QUEST_REWARD detector
        # ============================================================
        print("[Step 2] Running MC_QUEST_REWARD detector...")
        has_reward, largest_area = detector.detect_mc_quest_reward(screenshot_bgr)
        
        report.quest_has_reward = has_reward
        report.largest_component_area = int(largest_area)
        report.threshold = 50
        
        print("[Step 2] MC_QUEST_REWARD detector result:")
        print("  Metric type: largest_connected_component_area")
        print("  Actual largest component area: %d" % int(largest_area))
        print("  Decision threshold: 50")
        print("  QUEST_HAS_REWARD: %s" % has_reward)
        
        # Visual consistency check
        if has_reward:
            print("  [Guard] Detector says reward=True")
            print("  [Guard] Please verify visually: Is the Quest button glowing?")
        else:
            print("  [Guard] Detector says reward=False")
            print("  [Guard] Please verify visually: Is the Quest button NOT glowing?")
        
        print()
        
        # ============================================================
        # Step 3: CASE A - No reward, or CASE B - Reward
        # ============================================================
        if not has_reward:
            # CASE A: No reward
            print("[Step 3] CASE A: No quest reward indicator")
            print("  DO NOT click Quest")
            
            # Verify MAIN_CITY again
            print("  Verifying MAIN_CITY again...")
            screenshot_bgr2 = adapter.capture_game_area()
            screenshot_bgr2 = cv2.cvtColor(screenshot_bgr2, cv2.COLOR_RGB2BGR)
            is_main_city2 = task._detect_main_city(screenshot_bgr2)
            
            if is_main_city2:
                print("  MAIN_CITY verified: PASS")
                report.result = "PASS"
                report.result_reason = "LIVE PASS - NO_QUEST_REWARD_AVAILABLE"
                report.final_state = "MAIN_CITY"
            else:
                print("  MAIN_CITY verification failed")
                report.result = "FAIL"
                report.result_reason = "MAIN_CITY verification failed after no reward"
                report.final_state = "UNKNOWN"
            
            report.visual_consistency = "N/A (no reward)"
            report.print_report()
            return 0
        
        else:
            # CASE B: Reward available
            print("[Step 3] CASE B: Quest reward available")
            
            # Detect QUEST_BUTTON using production detector
            print("  Running production QUEST_BUTTON detector...")
            quest_detected, quest_score, quest_box = detector.detect_quest_button(screenshot_bgr)
            
            report.quest_button_detected = quest_detected
            report.quest_button_score = quest_score
            report.quest_button_box = quest_box
            report.quest_button_from_production = True
            
            if quest_detected and quest_box:
                # Calculate click target from match box center
                quest_click_x = (quest_box[0] + quest_box[2]) // 2
                quest_click_y = (quest_box[1] + quest_box[3]) // 2
                report.quest_button_center = (quest_click_x, quest_click_y)
                report.quest_click_x = quest_click_x
                report.quest_click_y = quest_click_y
                
                print("  QUEST_BUTTON detector: production QuestDetector.detect_quest_button()")
                print("  match score: %.4f" % quest_score)
                print("  match box: (%d, %d) to (%d, %d)" % (quest_box[0], quest_box[1], quest_box[2], quest_box[3]))
                print("  match center: (%d, %d)" % (quest_click_x, quest_click_y))
                print("  click coordinate: (%d, %d)" % (quest_click_x, quest_click_y))
                print("  Hardcoded coordinate used: NO")
            else:
                # FAIL SAFE: Quest button not detected
                print("  [FAIL SAFE] Quest button not detected")
                print("  LIVE_FAIL_QUEST_BUTTON_NOT_FOUND")
                report.result = "FAIL"
                report.result_reason = "LIVE_FAIL_QUEST_BUTTON_NOT_FOUND"
                report.final_state = "MAIN_CITY"
                report.print_report()
                return 1
            
            print("  Largest component area: %d" % int(largest_area))
            
            # Verify MAIN_CITY before clicking
            print("  Verifying MAIN_CITY before click...")
            is_main_city_before = task._detect_main_city(screenshot_bgr)
            if not is_main_city_before:
                print("  [ERROR] MAIN_CITY not detected before click")
                report.result = "FAIL"
                report.result_reason = "MAIN_CITY not detected before Quest click"
                report.final_state = "UNKNOWN"
                report.print_report()
                return 1
            
            print("  MAIN_CITY verified before click: PASS")
            
            # Click Quest button (ONE click only)
            print("  Clicking Quest button...")
            adapter.click(quest_click_x, quest_click_y)
            report.quest_clicks = 1
            time.sleep(2)
            
            # Capture new screenshot
            print("  Capturing new screenshot after Quest click...")
            screenshot_quest = adapter.capture_game_area()
            screenshot_quest = cv2.cvtColor(screenshot_quest, cv2.COLOR_RGB2BGR)
            
            screenshot_quest_path = "debug/quest_live/live_0002_quest_click.png"
            cv2.imwrite(screenshot_quest_path, screenshot_quest)
            report.diagnostic_files.append(screenshot_quest_path)
            
            # Verify QUEST_DAILY
            print("  Verifying QUEST_DAILY...")
            quest_daily_detected, score = detector.detect_quest_daily(screenshot_quest)
            report.quest_daily_detected = quest_daily_detected
            
            if not quest_daily_detected:
                print("  QUEST_DAILY not detected")
                print("  [Guard] Do NOT click Quest again")
                print("  [Guard] Do NOT press ESC")
                
                report.result = "FAIL"
                report.result_reason = "LIVE_FAIL_QUEST_TRANSITION"
                report.final_state = "UNKNOWN"
                report.print_report()
                return 1
            
            print("  QUEST_DAILY detected (score=%.4f)" % score)
            report.final_state = "QUEST_DAILY"
            print()
            
            # ============================================================
            # Step 4: Run DAILY_HAS_REWARD detector
            # ============================================================
            print("[Step 4] Running DAILY_HAS_REWARD detector...")
            daily_has_reward, daily_score = detector.detect_daily_has_reward(screenshot_quest)
            report.daily_has_reward = daily_has_reward
            report.daily_score = daily_score
            
            print("[Step 4] DAILY_HAS_REWARD detector result:")
            print("  QUEST_DAILY: True (score=%.4f)" % score)
            print("  DAILY_HAS_REWARD: %s (score=%.4f)" % (daily_has_reward, daily_score))
            print()
            
            # ============================================================
            # Step 5: CASE B1 or B2
            # ============================================================
            if not daily_has_reward:
                # CASE B1: Daily has no reward
                print("[Step 5] CASE B1: Daily has no reward")
                print("  Do NOT switch to Growth Quest")
                print("  Do NOT press ESC")
                print("  Do NOT perform further UI actions")
                
                report.result = "PASS"
                report.result_reason = "LIVE PASS - Daily has no reward, ending in QUEST_DAILY"
                report.print_report()
                return 0
            
            else:
                # CASE B2: Daily has reward
                print("[Step 5] CASE B2: Daily has reward")
                print("  Running production chest analysis...")
                
                chest_target = detector.analyze_daily_chests(screenshot_quest)
                
                report.chest_states = [s.value for s in chest_target.chest_states]
                report.target_index = chest_target.target_index
                report.target_box = "(%d, %d, %d, %d)" % (
                    detector.daily_chest_crops[chest_target.target_index][0] if chest_target.target_index is not None else 0,
                    detector.daily_chest_crops[chest_target.target_index][1] if chest_target.target_index is not None else 0,
                    detector.daily_chest_crops[chest_target.target_index][2] if chest_target.target_index is not None else 0,
                    detector.daily_chest_crops[chest_target.target_index][3] if chest_target.target_index is not None else 0,
                )
                report.target_center = "(%d, %d)" % (
                    chest_target.target_x if chest_target.target_x else 0,
                    chest_target.target_y if chest_target.target_y else 0,
                )
                report.templates_used = ["daily_chest_closed_small", "daily_chest_closed_large", "daily_chest_opened_small"]
                
                # Calculate opened prefix
                opened_indices = [i for i, s in enumerate(chest_target.chest_states) if s.value == "OPENED"]
                report.opened_prefix = len(opened_indices)
                
                print("  Chest analysis results:")
                print("    Chest states: %s" % report.chest_states)
                print("    Opened prefix: %d" % report.opened_prefix)
                print("    Selected target index: %s" % report.target_index)
                print("    Selected target box: %s" % report.target_box)
                print("    Selected center coordinate: %s" % report.target_center)
                print("    Templates used: %s" % report.templates_used)
                print()
                
                print("  IMPORTANT: DO NOT CLICK THE SELECTED CHEST")
                print("  The selected coordinate is diagnostic output only.")
                print()
                
                report.result = "PASS"
                report.result_reason = "LIVE PASS - Chest analysis complete, ending in QUEST_DAILY"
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
        report.final_state = "UNKNOWN"
        report.print_report()
        return 1


if __name__ == "__main__":
    sys.exit(main())
