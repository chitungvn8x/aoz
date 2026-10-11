"""
run_live_farm_candidate_click_validation.py

Dedicated Controlled Live Validation Runner for:
1. Candidate #1 Safe Click Point & Action Menu Verification (with controlled retry if non-response)
2. Candidate #2 Two-Tier UP Menu Verification (Primary full-template & Secondary core-arrow scores)
3. Zero false blacklisting on opened menu
4. Strict Safety: NO UPGRADE CLICK, NO CHEST USAGE, NO GOLD USAGE, RESTORE MAIN CITY
"""

import os
import sys
import time
import json
import cv2
import numpy as np
from typing import Optional, Dict, List, Tuple

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from device_identity_guard import DeviceIdentityGuard, DeviceIdentityError
from phone_farm_adapter import PhoneFarmAdapter
from entry_recovery import EntryRecovery
from building_upgrade_task import (
    BuildingUpgradeTask,
    BuildingUpgradeConfig,
    BuildingUpgradeResult,
    BuildingType,
    CandidateBuilding,
    CityScanner,
    LandmarkStore,
    ZoneNavigator,
)


def run_farm_candidate_click_validation(
    target_profile: str = "Farm_Phone_01",
    target_serial: str = "246928cdd11c7ece",
    target_building: str = "building_farm",
    target_zone: str = "ZONE_05_RESOURCE_A",
    output_dir: Optional[str] = None,
) -> Dict:
    output_dir = output_dir or os.path.join(BASE_DIR, "live_validation_output", "farm_candidate_click_validation")
    os.makedirs(output_dir, exist_ok=True)
    evidence_files = []

    def report_milestone(step: str, msg: str):
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{step}] {msg}", flush=True)

    report_milestone("WATCHDOG", "=== BẮT ĐẦU CONTROLLED FARM CANDIDATE CLICK & MENU LIVE VALIDATION ===")

    # =========================================================================
    # PRECHECK: STRICT DEVICE IDENTITY GUARD
    # =========================================================================
    report_milestone("PRECHECK", f"1. Khởi tạo DeviceIdentityGuard: {target_profile} -> {target_serial}")
    try:
        guard = DeviceIdentityGuard(requested_profile=target_profile, requested_serial=target_serial)
        binding = guard.validate_and_bind()
        report_milestone("PRECHECK", f"Xác thực thiết bị THÀNH CÔNG: Port={binding.port}, State={binding.state}")
    except DeviceIdentityError as e:
        report_milestone("PRECHECK", f"STOP: LỖI DEVICE IDENTITY GUARD: {e}")
        return {
            "DEVICE_IDENTITY": "MISMATCH",
            "BLOCKER": f"DEVICE_IDENTITY_ERROR: {e}",
            "WORKER_WATCHDOG_REPORT": "STOPPED_PRECHECK_FAILED",
        }

    # =========================================================================
    # PRECHECK: ADAPTER CONNECTION & SYSTEM STATE VERIFICATION
    # =========================================================================
    adapter = PhoneFarmAdapter(serial=target_serial, ports=[binding.port])
    adapter.connect()
    guard.verify_action_target(adapter.serial)
    report_milestone("PRECHECK", f"2. Adapter kết nối: raw={adapter.raw_width}x{adapter.raw_height}, norm={adapter.target_width}x{adapter.norm_height}, scale={adapter.scale:.4f}")

    store = LandmarkStore(os.path.join(BASE_DIR, "screenshots", "building_upgrade"))
    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=time.sleep)

    init_frame = adapter.capture()
    ev_01 = os.path.join(output_dir, "01_initial_screen.png")
    cv2.imwrite(ev_01, init_frame)
    evidence_files.append(ev_01)

    # Precheck with popup handling
    ok_entry, err_entry = task._verify_screen_with_popup_handling(
        lambda sc: task._has_queue_landmarks(sc) or task._is_main_city_screen(sc),
        "Main City Precheck",
        initial_screen=init_frame,
        max_popup_dismissals=3,
        timeout=8.0,
    )
    if not ok_entry:
        report_milestone("PRECHECK", f"STOP: Không thể xác thực Main City: {err_entry}")
        return {
            "DEVICE_IDENTITY": f"{target_profile}:{target_serial}",
            "BLOCKER": f"ENTRY_FAILED: {err_entry}",
            "WORKER_WATCHDOG_REPORT": "STOPPED_PRECHECK_FAILED",
        }

    init_frame = task._last_screen if task._last_screen is not None else adapter.capture()
    q_status, q_match, q_debug = task._detect_queue_status(init_frame)
    queue_state = "0/1_IDLE" if q_status == "IDLE" else ("1/1_BUSY" if q_status == "BUSY" else "UNKNOWN")
    report_milestone("PRECHECK", f"Queue Guard: {queue_state} (debug={q_debug.get('reason')})")

    if queue_state != "0/1_IDLE":
        report_milestone("PRECHECK", f"STOP AN TOÀN: Queue Guard không phải 0/1 IDLE ({queue_state}). Dừng kiểm thử.")
        return {
            "DEVICE_IDENTITY": f"{target_profile}:{target_serial}",
            "MAIN_ZONE": "UNKNOWN",
            "BLOCKER": f"QUEUE_GUARD_NOT_IDLE ({queue_state})",
            "SCREENSHOT_EVIDENCE": evidence_files,
            "WORKER_WATCHDOG_REPORT": "STOPPED_PRECHECK_FAILED",
        }

    # =========================================================================
    # STEP 1. MAIN_ZONE CONFIRMATION
    # =========================================================================
    report_milestone("STEP_1_MAIN_ZONE", "1. Hiệu chuẩn và xác nhận MAIN_ZONE bằng canonical reset_to_main_zone()...")
    reset_ok = task.reset_to_main_zone(timeout=15.0)
    if not reset_ok:
        report_milestone("STEP_1_MAIN_ZONE", "STOP: Không thể hiệu chuẩn về MAIN_ZONE.")
        return {
            "DEVICE_IDENTITY": f"{target_profile}:{target_serial}",
            "MAIN_ZONE": "FAILED",
            "BLOCKER": "CANONICAL_MAIN_ZONE_RESET_FAILED",
            "SCREENSHOT_EVIDENCE": evidence_files,
            "WORKER_WATCHDOG_REPORT": "STOPPED_RESET_FAILED",
        }

    sc_main = task._last_screen if task._last_screen is not None else adapter.capture()
    hall_match = task._match_landmark(sc_main, "building_main_hall", threshold=0.35)
    conf_str = f"{hall_match[2]:.4f}" if hall_match else "UNKNOWN"
    report_milestone("STEP_1_MAIN_ZONE", f"MAIN_ZONE xác nhận THÀNH CÔNG: City Hall conf={conf_str}")
    main_zone_confirmed = f"CONFIRMED_CANONICAL(conf={conf_str})"

    ev_02 = os.path.join(output_dir, "02_main_zone_confirmed.png")
    cv2.imwrite(ev_02, sc_main)
    evidence_files.append(ev_02)

    # =========================================================================
    # STEP 2. ZONE NAVIGATION TO ZONE_05_RESOURCE_A
    # =========================================================================
    report_milestone("STEP_2_NAV", f"2. Điều hướng tới {target_zone} bằng calibrated building_zones.json...")
    nav = ZoneNavigator(
        adapter=adapter,
        landmark_store=store,
        zones_config_path=os.path.join(BASE_DIR, "config", "building_zones.json"),
        sleep_fn=time.sleep,
    )
    nav_ok = nav.navigate_to_zone(target_zone, viewport_w=adapter.target_width, viewport_h=adapter.norm_height)
    if not nav_ok:
        report_milestone("STEP_2_NAV", f"STOP: Điều hướng thất bại tới {target_zone}")
        return {
            "DEVICE_IDENTITY": f"{target_profile}:{target_serial}",
            "MAIN_ZONE": main_zone_confirmed,
            "BLOCKER": f"ZONE_NAVIGATION_FAILED_{target_zone}",
            "SCREENSHOT_EVIDENCE": evidence_files,
            "WORKER_WATCHDOG_REPORT": "STOPPED_NAV_FAILED",
        }

    time.sleep(2.0)
    sc_zone_init = adapter.capture()
    ev_03 = os.path.join(output_dir, "03_zone_05_initial.png")
    cv2.imwrite(ev_03, sc_zone_init)
    evidence_files.append(ev_03)
    report_milestone("STEP_2_NAV", f"Đã tới {target_zone}. Khung hình ổn định đã lưu tại 03_zone_05_initial.png")

    # =========================================================================
    # STEP 3. DETECT CANDIDATES
    # =========================================================================
    report_milestone("STEP_3_DISCOVERY", f"3. Nhận diện các ứng viên {target_building}...")
    scanner = CityScanner(
        adapter=adapter,
        landmark_store=store,
        target_building=target_building,
        match_threshold=0.40,
        sleep_fn=time.sleep,
    )
    cands = scanner.scan_current_view(sc_zone_init, zone_id=target_zone)
    report_milestone("STEP_3_DISCOVERY", f"Tìm thấy {len(cands)} ứng viên trong viewport ban đầu (threshold=0.40).")

    if len(cands) < 2:
        report_milestone("STEP_3_DISCOVERY", f"STOP: Không đủ 2 ứng viên farm để kiểm thử (tìm thấy {len(cands)}).")
        return {
            "DEVICE_IDENTITY": f"{target_profile}:{target_serial}",
            "MAIN_ZONE": main_zone_confirmed,
            "BLOCKER": f"INSUFFICIENT_CANDIDATES_FOUND ({len(cands)})",
            "SCREENSHOT_EVIDENCE": evidence_files,
            "WORKER_WATCHDOG_REPORT": "STOPPED_INSUFFICIENT_CANDIDATES",
        }

    # Match Candidate #1 and #2 based on spatial proximity to known diagnostic candidates:
    # Diagnostic #1: screen near (90, 320-370), norm_x near 0.22
    # Diagnostic #2: screen near (170, 290-340), norm_x near 0.43
    cand_1 = None
    cand_2 = None

    for c in cands:
        if abs(c.norm_x - 0.23) < 0.08 and cand_1 is None:
            cand_1 = c
        elif abs(c.norm_x - 0.43) < 0.08 and cand_2 is None:
            cand_2 = c

    # Fallback to sorted list if exact coordinates shifted slightly
    if cand_1 is None:
        cand_1 = cands[0]
    if cand_2 is None:
        cand_2 = cands[1] if len(cands) > 1 and cands[1] != cand_1 else cands[0]

    report_milestone("STEP_3_DISCOVERY", f"Candidate #1: ID={cand_1.candidate_id}, norm=({cand_1.norm_x:.3f}, {cand_1.norm_y:.3f}), screen=({cand_1.screen_x}, {cand_1.screen_y}), conf={cand_1.confidence:.4f}")
    report_milestone("STEP_3_DISCOVERY", f"Candidate #2: ID={cand_2.candidate_id}, norm=({cand_2.norm_x:.3f}, {cand_2.norm_y:.3f}), screen=({cand_2.screen_x}, {cand_2.screen_y}), conf={cand_2.confidence:.4f}")

    # =========================================================================
    # STEP 4. TEST CANDIDATE #1: SAFE CLICK POINT & MENU OPEN
    # =========================================================================
    report_milestone("STEP_4_CAND1", "--- KIỂM THỬ CANDIDATE #1: SAFE CLICK POINT ---")
    c1_safe_nx, c1_safe_ny, c1_safe_sx, c1_safe_sy = cand_1.get_safe_click_point(adapter.target_width, adapter.norm_height)
    report_milestone("STEP_4_CAND1", f"Candidate #1 Safe Target: norm=({c1_safe_nx:.3f}, {c1_safe_ny:.3f}) [gốc: ({cand_1.norm_x:.3f}, {cand_1.norm_y:.3f})], screen=({c1_safe_sx}, {c1_safe_sy}) [gốc: ({cand_1.screen_x}, {cand_1.screen_y})]")

    ann_c1 = sc_zone_init.copy()
    cv2.circle(ann_c1, (cand_1.screen_x, cand_1.screen_y), 15, (0, 0, 255), 2) # Original center in red
    cv2.circle(ann_c1, (c1_safe_sx, c1_safe_sy), 20, (0, 255, 0), 3)         # Safe target in green
    cv2.putText(ann_c1, "Cand #1 Safe Target", (c1_safe_sx - 60, c1_safe_sy + 40), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 2)
    ev_c1_det = os.path.join(output_dir, "04_candidate_1_detected.png")
    cv2.imwrite(ev_c1_det, ann_c1)
    evidence_files.append(ev_c1_det)

    # Capture pre-click frame
    c1_pre_frame = adapter.capture()

    # Click safe target
    report_milestone("STEP_4_CAND1", f"Thực hiện Click Candidate #1 tại Safe Point ({c1_safe_nx:.3f}, {c1_safe_ny:.3f})...")
    task._click_norm(c1_safe_nx, c1_safe_ny)
    cand_1.click_attempts = 1
    c1_retry_count = 0
    time.sleep(1.2)

    c1_post_frame = adapter.capture()
    ev_c1_post = os.path.join(output_dir, "04_candidate_1_post_click.png")
    cv2.imwrite(ev_c1_post, c1_post_frame)
    evidence_files.append(ev_c1_post)

    c1_resp = task._measure_visual_response(c1_pre_frame, c1_post_frame, cand_1)
    c1_up_match = task._match_up_menu(c1_post_frame, cand=cand_1)
    report_milestone("STEP_4_CAND1", f"Phản hồi Candidate #1: diff={c1_resp['mean_diff']:.2f}, active_pixels={c1_resp['active_pixels']}, UP_match={bool(c1_up_match)}")

    # Controlled single retry if non-response
    if c1_up_match is None and not c1_resp["response_detected"]:
        report_milestone("STEP_4_CAND1", "Click Candidate #1 không phản hồi. Thực hiện 1 lần retry có kiểm soát...")
        c1_retry_count = 1
        cand_1.click_attempts = 2
        c1_fresh = adapter.capture()
        task._click_norm(c1_safe_nx, c1_safe_ny)
        time.sleep(1.2)
        c1_retry_frame = adapter.capture()
        c1_resp = task._measure_visual_response(c1_fresh, c1_retry_frame, cand_1)
        c1_up_match = task._match_up_menu(c1_retry_frame, cand=cand_1)
        c1_post_frame = c1_retry_frame
        ev_c1_retry = os.path.join(output_dir, "04_candidate_1_post_retry.png")
        cv2.imwrite(ev_c1_retry, c1_post_frame)
        evidence_files.append(ev_c1_retry)
        report_milestone("STEP_4_CAND1", f"Phản hồi Candidate #1 sau retry: diff={c1_resp['mean_diff']:.2f}, UP_match={bool(c1_up_match)}")

    c1_menu_opened = "YES" if (c1_up_match is not None or c1_resp["response_detected"]) else "NO"
    report_milestone("STEP_4_CAND1", f"Kết quả Candidate #1 Menu Opened: {c1_menu_opened}")

    # STRICT SAFETY: Close Candidate #1 menu safely without clicking UP
    report_milestone("STEP_4_CAND1", "Đóng menu Candidate #1 an toàn bằng KEYEVENT BACK (ESC)...")
    adapter.android_keyevent(4)
    time.sleep(1.2)
    c1_closed_frame = adapter.capture()
    ev_c1_closed = os.path.join(output_dir, "04_candidate_1_menu_closed.png")
    cv2.imwrite(ev_c1_closed, c1_closed_frame)
    evidence_files.append(ev_c1_closed)

    # =========================================================================
    # STEP 5. TEST CANDIDATE #2: TWO-TIER UP MENU VERIFICATION
    # =========================================================================
    report_milestone("STEP_5_CAND2", "--- KIỂM THỬ CANDIDATE #2: TWO-TIER UP MENU VERIFICATION ---")
    c2_safe_nx, c2_safe_ny, c2_safe_sx, c2_safe_sy = cand_2.get_safe_click_point(adapter.target_width, adapter.norm_height)
    report_milestone("STEP_5_CAND2", f"Candidate #2 Safe Target: norm=({c2_safe_nx:.3f}, {c2_safe_ny:.3f}) [gốc: ({cand_2.norm_x:.3f}, {cand_2.norm_y:.3f})]")

    ann_c2 = c1_closed_frame.copy()
    cv2.circle(ann_c2, (cand_2.screen_x, cand_2.screen_y), 15, (0, 0, 255), 2)
    cv2.circle(ann_c2, (c2_safe_sx, c2_safe_sy), 20, (0, 255, 0), 3)
    cv2.putText(ann_c2, "Cand #2 Safe Target", (c2_safe_sx - 60, c2_safe_sy + 40), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 2)
    ev_c2_det = os.path.join(output_dir, "04_candidate_2_detected.png")
    cv2.imwrite(ev_c2_det, ann_c2)
    evidence_files.append(ev_c2_det)

    c2_pre_frame = adapter.capture()
    report_milestone("STEP_5_CAND2", f"Thực hiện Click Candidate #2 tại Safe Point ({c2_safe_nx:.3f}, {c2_safe_ny:.3f})...")
    task._click_norm(c2_safe_nx, c2_safe_ny)
    cand_2.click_attempts = 1
    time.sleep(1.2)

    c2_post_frame = adapter.capture()
    ev_c2_post = os.path.join(output_dir, "04_candidate_2_post_click.png")
    cv2.imwrite(ev_c2_post, c2_post_frame)
    evidence_files.append(ev_c2_post)

    c2_resp = task._measure_visual_response(c2_pre_frame, c2_post_frame, cand_2)

    # Calculate Primary Full-Template match score
    c2_primary_match = task._match_landmark(c2_post_frame, "building_action_upgrade", threshold=0.65)
    c2_primary_score = float(c2_primary_match[2]) if c2_primary_match else 0.0

    # If primary match is None at 0.65, check raw correlation score for full template
    tmpl_up = store.get_template("building_action_upgrade")
    raw_primary_score = 0.0
    if tmpl_up is not None:
        res_full = cv2.matchTemplate(c2_post_frame, tmpl_up, cv2.TM_CCOEFF_NORMED)
        _, max_full, _, _ = cv2.minMaxLoc(res_full)
        raw_primary_score = float(max_full)

    # Calculate Two-Tier UP Menu Match
    c2_up_match = task._match_up_menu(c2_post_frame, cand=cand_2)

    # Calculate Secondary Core-Arrow score directly from candidate patch
    c2_secondary_score = 0.0
    if tmpl_up is not None:
        th, tw = tmpl_up.shape[:2]
        sh, sw = c2_post_frame.shape[:2]
        res_full = cv2.matchTemplate(c2_post_frame, tmpl_up, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res_full)
        if max_loc is not None:
            bx, by = max_loc
            patch = c2_post_frame[by:by+th, bx:bx+tw]
            if patch.shape[:2] == (th, tw):
                ay1 = int(th * (10.0 / 52.0))
                ay2 = int(th * (35.0 / 52.0))
                ax1 = int(tw * (10.0 / 45.0))
                ax2 = int(tw * (35.0 / 45.0))
                arrow_crop = tmpl_up[ay1:ay2, ax1:ax2]
                res_arrow = cv2.matchTemplate(patch, arrow_crop, cv2.TM_CCOEFF_NORMED)
                _, arrow_conf, _, _ = cv2.minMaxLoc(res_arrow)
                c2_secondary_score = float(arrow_conf)

    if c2_up_match is not None:
        c2_menu_verified = f"YES ({c2_up_match[3]}, score={c2_up_match[2]:.4f})"
        cand_2.click_confirmed = True
        cand_2.menu_confirmed = True
        cand_2.up_confirmed = True
    elif c2_resp["response_detected"]:
        c2_menu_verified = f"MENU_OPEN_BUT_UP_BELOW_THRESHOLD (primary={raw_primary_score:.4f}, secondary={c2_secondary_score:.4f})"
        cand_2.click_confirmed = True
        cand_2.menu_confirmed = True
    else:
        c2_menu_verified = "NO_RESPONSE"

    # Verify no false blacklisting rule:
    # If menu opened, scanner MUST NOT mark blacklisted as empty plot
    false_blacklist_count = 0
    if c2_resp["response_detected"] and scanner.is_visited_or_blacklisted(cand_2.norm_x, cand_2.norm_y, zone_id=target_zone):
        false_blacklist_count = 1

    report_milestone("STEP_5_CAND2", f"Candidate #2 Primary Score: {c2_primary_score:.4f} (raw={raw_primary_score:.4f})")
    report_milestone("STEP_5_CAND2", f"Candidate #2 Secondary Core-Arrow Score: {c2_secondary_score:.4f}")
    report_milestone("STEP_5_CAND2", f"Candidate #2 Menu Verified: {c2_menu_verified}")
    report_milestone("STEP_5_CAND2", f"False Blacklist Count: {false_blacklist_count}")

    # STRICT SAFETY: Close Candidate #2 menu safely without clicking UP
    report_milestone("STEP_5_CAND2", "Đóng menu Candidate #2 an toàn bằng KEYEVENT BACK (ESC)...")
    adapter.android_keyevent(4)
    time.sleep(1.2)
    c2_closed_frame = adapter.capture()
    ev_c2_closed = os.path.join(output_dir, "04_candidate_2_menu_closed.png")
    cv2.imwrite(ev_c2_closed, c2_closed_frame)
    evidence_files.append(ev_c2_closed)

    # =========================================================================
    # STEP 6. RESTORE MAIN CITY SAFELY & CAPTURE FINAL FRAME
    # =========================================================================
    report_milestone("STEP_6_RESTORE", "6. Khôi phục an toàn về MAIN_ZONE...")
    adapter.click(45, 790) # Toggle to world map
    time.sleep(3.5)
    adapter.click(45, 790) # Toggle back to main city
    time.sleep(4.0)
    task._verify_screen_with_popup_handling(
        lambda sc: task._has_queue_landmarks(sc) or task._is_main_city_screen(sc),
        "Main City Restore Post Toggle",
        max_popup_dismissals=3,
        timeout=8.0,
    )
    final_screen = task._last_screen if task._last_screen is not None else adapter.capture()
    ev_05 = os.path.join(output_dir, "05_final_screen.png")
    cv2.imwrite(ev_05, final_screen)
    evidence_files.append(ev_05)

    q_final_st, _, _ = task._detect_queue_status(final_screen)
    final_queue = "0/1_IDLE" if q_final_st == "IDLE" else ("1/1_BUSY" if q_final_st == "BUSY" else "UNKNOWN")
    final_hall = task._match_landmark(final_screen, "building_main_hall", threshold=0.35)
    hall_final_str = f"CONFIRMED(conf={final_hall[2]:.4f})" if final_hall else "NOT_DETECTED"
    report_milestone("STEP_6_RESTORE", f"Trạng thái cuối: MAIN_ZONE={hall_final_str}, Queue={final_queue}")

    summary = {
        "DEVICE_IDENTITY": f"{target_profile}:{target_serial}",
        "MAIN_ZONE": main_zone_confirmed,
        "CANDIDATE_1_FOUND": "YES" if cand_1 is not None else "NO",
        "CANDIDATE_1_SAFE_CLICK": f"orig=({cand_1.screen_x},{cand_1.screen_y}) -> safe=({c1_safe_sx},{c1_safe_sy}) norm=({c1_safe_nx:.3f},{c1_safe_ny:.3f})",
        "CANDIDATE_1_MENU_OPENED": c1_menu_opened,
        "CANDIDATE_1_RETRY_COUNT": c1_retry_count,
        "CANDIDATE_2_FOUND": "YES" if cand_2 is not None else "NO",
        "CANDIDATE_2_PRIMARY_UP_SCORE": f"{raw_primary_score:.4f}",
        "CANDIDATE_2_SECONDARY_UP_SCORE": f"{c2_secondary_score:.4f}",
        "CANDIDATE_2_MENU_VERIFIED": c2_menu_verified,
        "FALSE_BLACKLIST_COUNT": false_blacklist_count,
        "UPGRADE_CLICK_COUNT": 0,
        "RESOURCE_CHEST_USED": "NO",
        "GOLD_USED": "NO",
        "SCREENSHOT_EVIDENCE": evidence_files,
        "PRODUCTION_MUTATION": "NONE",
        "RESOURCE_CONFLICT": "NONE",
        "WORKER_WATCHDOG_REPORT": "NORMAL_COMPLETION",
        "BLOCKER": "NONE",
    }

    report_milestone("WATCHDOG", "=== HOÀN TẤT CONTROLLED LIVE VALIDATION SESSION ===")
    return summary


if __name__ == "__main__":
    res = run_farm_candidate_click_validation()
    print("\n" + "=" * 60)
    print("FINAL VALIDATION REPORT:")
    print(json.dumps(res, indent=2, ensure_ascii=False))
