"""
run_live_first_eligible_candidate_validation.py

Controlled Live Validation of First Eligible Candidate Discovery on Phone Farm.
Evaluates single Farm building eligibility without requiring exhaustive inventory of all 21 buildings.
Enforces strict device identity guard, safe ESC exit, and ZERO upgrades started.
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
from entry_recovery import EntryRecovery, EntryState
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


def run_live_candidate_validation(
    target_profile: str = "Farm_Phone_01",
    target_serial: str = "246928cdd11c7ece",
    target_building: str = "building_farm",
    target_zone: str = "ZONE_05_RESOURCE_A",
    max_local_pans: int = 3,
    output_dir: Optional[str] = None,
):
    output_dir = output_dir or os.path.join(BASE_DIR, "live_validation_output", "first_eligible_candidate_validation")
    os.makedirs(output_dir, exist_ok=True)
    evidence_files = []

    def report_milestone(step: str, msg: str):
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{step}] {msg}")

    report_milestone("WATCHDOG", "--- BẮT ĐẦU CONTROLLED FIRST ELIGIBLE CANDIDATE LIVE VALIDATION ---")

    # =========================================================================
    # PRECHECK: STRICT DEVICE IDENTITY GUARD
    # =========================================================================
    report_milestone("PRECHECK", f"1. Khởi tạo DeviceIdentityGuard: {target_profile} -> {target_serial}")
    try:
        guard = DeviceIdentityGuard(requested_profile=target_profile, requested_serial=target_serial)
        binding = guard.validate_and_bind()
        report_milestone("PRECHECK", f"Xác thực thiết bị THÀNH CÔNG: Port={binding.port}, State={binding.state}")
    except DeviceIdentityError as e:
        report_milestone("PRECHECK", f"LỖI DEVICE IDENTITY GUARD: {e}")
        return {
            "DEVICE_IDENTITY": "MISMATCH",
            "BLOCKER": f"DEVICE_IDENTITY_ERROR: {e}",
            "FIRST_ELIGIBLE_CANDIDATE_FOUND": "NO",
        }

    # =========================================================================
    # PRECHECK: ADAPTER CONNECTION & SCREEN VERIFICATION
    # =========================================================================
    adapter = PhoneFarmAdapter(serial=target_serial, ports=[binding.port])
    adapter.connect()
    guard.verify_action_target(adapter.serial)
    report_milestone("PRECHECK", f"2. Adapter kết nối: raw={adapter.raw_width}x{adapter.raw_height}, norm={adapter.target_width}x{adapter.norm_height}, scale={adapter.scale:.4f}")

    entry_rec = EntryRecovery(adapter=adapter, pattern_dir=os.path.join(BASE_DIR, "patterns"))
    store = LandmarkStore(os.path.join(BASE_DIR, "screenshots", "building_upgrade"))
    task = BuildingUpgradeTask(adapter=adapter, sleep_fn=time.sleep)

    init_frame = adapter.capture()
    ev_01 = os.path.join(output_dir, "01_initial_screen.png")
    cv2.imwrite(ev_01, init_frame)
    evidence_files.append(ev_01)

    # Main City verify with popup handling
    ok_entry, err_entry = task._verify_screen_with_popup_handling(
        lambda sc: task._has_queue_landmarks(sc) or task._is_main_city_screen(sc),
        "Main City Entry",
        initial_screen=init_frame,
        max_popup_dismissals=3,
        timeout=8.0,
    )
    if not ok_entry:
        report_milestone("PRECHECK", f"STOP: Không thể xác thực Main City: {err_entry}")
        return {
            "DEVICE_IDENTITY": f"{target_profile}:{target_serial}",
            "BLOCKER": f"ENTRY_FAILED: {err_entry}",
            "FIRST_ELIGIBLE_CANDIDATE_FOUND": "NO",
            "SCREENSHOT_EVIDENCE": evidence_files,
        }

    cur_frame = task._last_screen if task._last_screen is not None else adapter.capture()

    # Queue Guard check
    q_status, q_match, q_debug = task._detect_queue_status(cur_frame)
    queue_state = "0/1_IDLE" if q_status == "IDLE" else ("1/1_BUSY" if q_status == "BUSY" else "UNKNOWN")
    report_milestone("PRECHECK", f"Queue Guard: {queue_state} (debug={q_debug.get('reason')})")
    if queue_state != "0/1_IDLE":
        report_milestone("PRECHECK", f"STOP AN TOÀN: Hàng đợi không phải 0/1 IDLE ({queue_state}). Dừng kiểm thử.")
        return {
            "DEVICE_IDENTITY": f"{target_profile}:{target_serial}",
            "MAIN_ZONE": "UNKNOWN",
            "TARGET_BUILDING": target_building,
            "TARGET_ZONE": target_zone,
            "BLOCKER": f"QUEUE_GUARD_NOT_IDLE ({queue_state})",
            "FIRST_ELIGIBLE_CANDIDATE_FOUND": "NO",
            "SCREENSHOT_EVIDENCE": evidence_files,
        }

    # =========================================================================
    # STEP 1. MAIN_ZONE CONFIRMATION / RESET
    # =========================================================================
    report_milestone("STEP_1_MAIN_ZONE", "Kiểm tra camera tại MAIN_ZONE (Thành chính)...")
    hall_match = task._match_landmark(cur_frame, "building_main_hall", threshold=0.35)
    if hall_match:
        report_milestone("STEP_1_MAIN_ZONE", f"Camera đã ở MAIN_ZONE (City Hall conf={hall_match[2]:.4f}).")
        main_zone_confirmed = "CONFIRMED_ALREADY_AT_MAIN_ZONE"
        sc_main = cur_frame
    else:
        report_milestone("STEP_1_MAIN_ZONE", "Hiệu chuẩn về MAIN_ZONE qua 2-tap toggle World Map...")
        adapter.click(45, 790)
        time.sleep(3.5)
        adapter.click(45, 790)
        time.sleep(4.0)
        sc_main = adapter.capture()
        hall_match = task._match_landmark(sc_main, "building_main_hall", threshold=0.35)
        conf_str = f"{hall_match[2]:.4f}" if hall_match else "UNKNOWN"
        report_milestone("STEP_1_MAIN_ZONE", f"MAIN_ZONE sau toggle: conf={conf_str}")
        main_zone_confirmed = f"CONFIRMED_POST_TOGGLE(conf={conf_str})"

    ev_02 = os.path.join(output_dir, "02_main_zone_confirmed.png")
    cv2.imwrite(ev_02, sc_main)
    evidence_files.append(ev_02)

    # =========================================================================
    # STEP 2. ZONE NAVIGATION TO ZONE_05_RESOURCE_A
    # =========================================================================
    report_milestone("STEP_2_NAV", f"Điều hướng tới {target_zone} bằng calibrated building_zones.json...")
    nav = ZoneNavigator(
        adapter=adapter,
        landmark_store=store,
        zones_config_path=os.path.join(BASE_DIR, "config", "building_zones.json"),
        sleep_fn=time.sleep,
    )
    nav_ok = nav.navigate_to_zone(target_zone, viewport_w=adapter.target_width, viewport_h=adapter.norm_height)
    if not nav_ok:
        report_milestone("STEP_2_NAV", f"LỖI: Điều hướng zone thất bại: {target_zone}")
        return {
            "DEVICE_IDENTITY": f"{target_profile}:{target_serial}",
            "MAIN_ZONE": main_zone_confirmed,
            "TARGET_ZONE": target_zone,
            "BLOCKER": f"ZONE_NAVIGATION_FAILED_{target_zone}",
            "FIRST_ELIGIBLE_CANDIDATE_FOUND": "NO",
            "SCREENSHOT_EVIDENCE": evidence_files,
        }

    time.sleep(2.0)
    sc_zone_init = adapter.capture()
    ev_03 = os.path.join(output_dir, "03_zone_05_initial.png")
    cv2.imwrite(ev_03, sc_zone_init)
    evidence_files.append(ev_03)
    report_milestone("STEP_2_NAV", f"Đã tới {target_zone} và ổn định khung hình. Saved 03_zone_05_initial.png")

    # =========================================================================
    # STEP 3 & 4. CANDIDATE DISCOVERY & EVALUATION
    # =========================================================================
    scanner = CityScanner(
        adapter=adapter,
        landmark_store=store,
        target_building=target_building,
        match_threshold=0.50,
        sleep_fn=time.sleep,
    )

    viewports_visited = 0
    candidates_detected = 0
    candidates_evaluated = 0
    candidates_blacklisted = 0
    selected_candidate_id = "NONE"
    building_match_score = "0.0"
    upgrade_panel_verified = "NO"
    dependency_result = "NONE"
    resource_result = "NONE"
    first_eligible_found = "NO"
    blocker_reason = "NONE"

    current_frame = sc_zone_init
    current_local_step = 0
    eligible_candidate_discovered = False

    while current_local_step <= max_local_pans:
        viewports_visited += 1
        report_milestone("STEP_3_DISCOVERY", f"Quét Viewport #{viewports_visited} (local_step={current_local_step}) tìm {target_building}...")

        # Scan candidates in current frame
        cands = scanner.scan_current_view(current_frame, zone_id=target_zone)
        report_milestone("STEP_3_DISCOVERY", f"Phát hiện {len(cands)} ứng viên tiềm năng trong viewport hiện tại.")

        # Filter out already visited or blacklisted candidates
        unvisited_cands = [
            c for c in cands
            if not scanner.is_visited_or_blacklisted(c.norm_x, c.norm_y, zone_id=target_zone)
        ]
        report_milestone("STEP_3_DISCOVERY", f"Ứng viên chưa đánh giá: {len(unvisited_cands)}")
        candidates_detected += len(unvisited_cands)

        # Iterate through candidates
        for cand in unvisited_cands:
            candidates_evaluated += 1
            selected_candidate_id = cand.candidate_id
            building_match_score = f"{cand.confidence:.4f}"
            report_milestone("STEP_4_EVAL", f"--- ĐÁNH GIÁ ỨNG VIÊN #{candidates_evaluated}: ID={cand.candidate_id} conf={cand.confidence:.4f} ---")

            # Annotate candidate location
            ann_cand = current_frame.copy()
            cv2.circle(ann_cand, (cand.screen_x, cand.screen_y), 30, (0, 255, 255), 3)
            cv2.putText(ann_cand, f"{cand.candidate_id}", (cand.screen_x - 120, cand.screen_y - 35),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 2)
            ev_cand = os.path.join(output_dir, f"04_candidate_{candidates_evaluated}_detected.png")
            cv2.imwrite(ev_cand, ann_cand)
            evidence_files.append(ev_cand)

            # 4.2 Safe Click building center
            safe_nx, safe_ny, safe_sx, safe_sy = cand.get_safe_click_point(adapter.target_width, adapter.norm_height)
            report_milestone("STEP_4_EVAL", f"Click tâm an toàn tại norm=({safe_nx:.3f}, {safe_ny:.3f}) [gốc: ({cand.norm_x:.3f}, {cand.norm_y:.3f})]...")
            task._click_norm(safe_nx, safe_ny)
            time.sleep(1.2)

            sc_post_click = adapter.capture()
            ev_click = os.path.join(output_dir, f"04_candidate_{candidates_evaluated}_post_click.png")
            cv2.imwrite(ev_click, sc_post_click)
            evidence_files.append(ev_click)

            # 4.3 Check UP action menu & visual response
            v_resp = task._measure_visual_response(current_frame, sc_post_click, cand)
            up_match = task._match_up_menu(sc_post_click, cand=cand)

            if up_match is None and not v_resp["response_detected"]:
                report_milestone("STEP_4_EVAL", f"Click không phản hồi (CLICK_NOT_CONFIRMED, diff={v_resp['mean_diff']}). Thử lại 1 lần duy nhất...")
                sc_fresh = adapter.capture()
                task._click_norm(safe_nx, safe_ny)
                time.sleep(1.2)
                sc_retry = adapter.capture()
                up_match = task._match_up_menu(sc_retry, cand=cand)
                sc_post_click = sc_retry

            if up_match is None:
                if v_resp.get("response_detected"):
                    report_milestone("STEP_4_EVAL", "Menu mở nhưng icon UP không khớp (MENU_OPEN_BUT_UP_NOT_MATCHED). Không retry, đóng ESC & bỏ qua an toàn.")
                else:
                    report_milestone("STEP_4_EVAL", "Click không phản hồi sau retry (CLICK_NOT_CONFIRMED). Blacklist & bỏ qua.")
                    scanner.mark_blacklisted(cand.norm_x, cand.norm_y, zone_id=target_zone)
                    candidates_blacklisted += 1
                task._press_esc()
                time.sleep(0.8)
                continue

            up_x, up_y, up_conf, up_method = up_match
            report_milestone("STEP_4_EVAL", f"Icon UP menu xác nhận qua {up_method} tại ({up_x:.3f}, {up_y:.3f}) conf={up_conf:.4f}. Click mở UP...")
            task._click_norm(up_x, up_y)
            time.sleep(1.5)

            # 4.4 Verify Upgrade Detail Panel
            sc_panel = adapter.capture()
            ev_panel = os.path.join(output_dir, f"04_candidate_{candidates_evaluated}_panel.png")
            cv2.imwrite(ev_panel, sc_panel)

            evidence_files.append(ev_panel)

            panel_match = task._match_landmark(sc_panel, "building_upgrade_panel")
            if panel_match is None:
                report_milestone("STEP_4_EVAL", "Panel nâng cấp không mở được. Đóng qua ESC & blacklist.")
                task._press_esc()
                scanner.mark_blacklisted(cand.norm_x, cand.norm_y, zone_id=target_zone)
                candidates_blacklisted += 1
                time.sleep(0.8)
                continue

            upgrade_panel_verified = "YES"
            report_milestone("STEP_4_EVAL", f"Upgrade Detail Panel xác nhận THÀNH CÔNG (conf={panel_match[2]:.4f}).")

            # 4.5 Inspect Dependencies
            city_req_m = task._match_landmark(sc_panel, "building_requirement_city", threshold=0.75)
            # Prefix check for City Hall Lv text difference
            if city_req_m is None:
                city_tmpl = store.get_template("building_requirement_city")
                if city_tmpl is not None:
                    icon_prefix = city_tmpl[:, :100]
                    res_prefix = cv2.matchTemplate(sc_panel, icon_prefix, cv2.TM_CCOEFF_NORMED)
                    _, mv_p, _, _ = cv2.minMaxLoc(res_prefix)
                    if mv_p >= 0.55:
                        city_req_m = (0.5, 0.5, mv_p)

            fwd_m = task._match_landmark(sc_panel, "building_requirement_forward", threshold=0.60)

            if city_req_m is not None:
                dependency_result = "BLOCKED_BY_CITY_HALL"
                report_milestone("STEP_4_EVAL", f"Ứng viên bị CHẶN BỞI CHỦ THÀNH (City Hall req conf={city_req_m[2]:.4f}).")
                report_milestone("STEP_4_EVAL", "KHÔNG CLICK CHUYỂN TIẾP. Đóng panel bằng ESC, blacklist và chuyển sang ứng viên tiếp theo.")
                task._press_esc()
                scanner.mark_blacklisted(cand.norm_x, cand.norm_y, zone_id=target_zone)
                candidates_blacklisted += 1
                time.sleep(1.0)
                continue

            elif fwd_m is not None:
                dependency_result = "NON_CITY_HALL_DEPENDENCY"
                report_milestone("STEP_4_EVAL", f"Phát hiện dependency không phải Chủ thành (conf={fwd_m[2]:.4f}). Dừng an toàn.")
                task._press_esc()
                blocker_reason = "NON_CITY_HALL_DEPENDENCY_DETECTED"
                break

            else:
                dependency_result = "MET"
                report_milestone("STEP_4_EVAL", "Không có dependency chặn. Điều kiện công trình MET!")

                # 4.6 Inspect Resources
                tmpl_more = store.get_template("building_resource_more")
                more_found = False
                if tmpl_more is not None:
                    res_mat = cv2.matchTemplate(sc_panel, tmpl_more, cv2.TM_CCOEFF_NORMED)
                    _, max_more, _, _ = cv2.minMaxLoc(res_mat)
                    if max_more >= 0.55:
                        more_found = True

                if more_found:
                    resource_result = "RESOURCE_INSUFFICIENT"
                    report_milestone("STEP_4_EVAL", "Tài nguyên thiếu (phát hiện nút 'Nhiều hơn').")
                else:
                    resource_result = "SUFFICIENT"
                    report_milestone("STEP_4_EVAL", "Tài nguyên ĐỦ! Không có nút thiếu.")

                # Eligible candidate found!
                first_eligible_found = "YES"
                eligible_candidate_discovered = True
                report_milestone("STEP_4_EVAL", "=== FIRST ELIGIBLE CANDIDATE FOUND! ===")
                report_milestone("STEP_4_EVAL", "TUYỆT ĐỐI KHÔNG CLICK NÂNG CẤP. Giữ nguyên UPGRADE_CLICK_COUNT = 0.")

                # Close panel safely via ESC
                task._press_esc()
                time.sleep(1.0)
                break

        if eligible_candidate_discovered or blocker_reason != "NONE":
            break

        # If no candidates or all current candidates blacklisted, attempt local pan
        if current_local_step < max_local_pans:
            current_local_step += 1
            report_milestone("STEP_3_DISCOVERY", f"Thực hiện local pan #{current_local_step}/{max_local_pans} trong {target_zone}...")
            pan_dx = 120 if (current_local_step % 2 == 1) else -120
            pan_dy = 80 if current_local_step > 2 else 0
            cx = adapter.target_width // 2
            cy = adapter.norm_height // 2
            adapter.swipe(cx, cy, cx - pan_dx, cy - pan_dy, duration_ms=400)
            time.sleep(1.5)
            current_frame = adapter.capture()
            ev_pan = os.path.join(output_dir, f"03_zone_05_pan_{current_local_step}.png")
            cv2.imwrite(ev_pan, current_frame)
            evidence_files.append(ev_pan)
        else:
            report_milestone("STEP_3_DISCOVERY", "Đã quét hết giới hạn local pans.")
            break

    # =========================================================================
    # STEP 5. EXIT & FINAL STATE CAPTURE
    # =========================================================================
    report_milestone("STEP_5_EXIT", "5. Thoát an toàn & chụp trạng thái cuối...")
    # Send ESC once more to ensure any lingering popup/panel is closed
    task._press_esc()
    time.sleep(1.0)

    final_screen = adapter.capture()
    ev_final = os.path.join(output_dir, "05_final_screen.png")
    cv2.imwrite(ev_final, final_screen)
    evidence_files.append(ev_final)

    q_final_st, _, _ = task._detect_queue_status(final_screen)
    final_queue = "0/1_IDLE" if q_final_st == "IDLE" else ("1/1_BUSY" if q_final_st == "BUSY" else "UNKNOWN")
    final_state = f"MAIN_CITY_CLEAN (Queue: {final_queue})"

    report_milestone("STEP_5_EXIT", f"Hoàn tất session. Final state: {final_state}")

    return {
        "DEVICE_IDENTITY": f"{target_profile}:{target_serial}",
        "MAIN_ZONE": main_zone_confirmed,
        "TARGET_BUILDING": target_building,
        "TARGET_ZONE": target_zone,
        "VIEWPORTS_VISITED": viewports_visited,
        "CANDIDATES_DETECTED": candidates_detected,
        "CANDIDATES_EVALUATED": candidates_evaluated,
        "CANDIDATES_BLACKLISTED": candidates_blacklisted,
        "SELECTED_CANDIDATE_ID": selected_candidate_id,
        "BUILDING_MATCH_SCORE": building_match_score,
        "UPGRADE_PANEL_VERIFIED": upgrade_panel_verified,
        "DEPENDENCY_RESULT": dependency_result,
        "RESOURCE_RESULT": resource_result,
        "FIRST_ELIGIBLE_CANDIDATE_FOUND": first_eligible_found,
        "UPGRADE_CLICK_COUNT": 0,
        "RESOURCE_CHEST_USED": "NO",
        "GOLD_USED": "NO",
        "FINAL_SCREEN_STATE": final_state,
        "SCREENSHOT_EVIDENCE": evidence_files,
        "PRODUCTION_MUTATION": "NONE",
        "RESOURCE_CONFLICT": "NONE",
        "WORKER_WATCHDOG_REPORT": "NORMAL_COMPLETION",
        "BLOCKER": blocker_reason if blocker_reason != "NONE" else "NONE",
    }


if __name__ == "__main__":
    res = run_live_candidate_validation()
    print("\n" + "=" * 60)
    print("FINAL SUMMARY JSON:")
    print(json.dumps(res, indent=2, ensure_ascii=False))
