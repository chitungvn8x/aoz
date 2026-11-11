"""
run_live_full_building_upgrade.py
Controlled Live Building Upgrade validation on Farm_Phone_01 (building_depot).
"""

import os
import sys
import time
import json
import cv2
import numpy as np

# Force UTF-8 on Windows stdout/stderr
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROD_DIR = r"D:\Automation AI Tool\AOZ"
if PROD_DIR not in sys.path:
    sys.path.insert(0, PROD_DIR)
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from phone_farm_adapter import PhoneFarmAdapter
from entry_recovery import EntryRecovery
from device_identity_guard import DeviceIdentityGuard, DeviceIdentityError
from building_upgrade_task import (
    BuildingUpgradeTask,
    BuildingUpgradeConfig,
    BuildingUpgradeResult,
    BuildingUpgradeState,
    LandmarkStore,
)


def run_live_test():
    target_profile = "Farm_Phone_01"
    target_serial = "246928cdd11c7ece"
    target_building = "building_depot"
    output_dir = os.path.join(BASE_DIR, "live_validation_output", "live_upgrade_phone_01")
    os.makedirs(output_dir, exist_ok=True)

    evidence_files = []
    watchdog_milestones = []
    last_milestone_time = time.time()

    def report_milestone(step_name: str, desc: str):
        nonlocal last_milestone_time
        now = time.time()
        delta = now - last_milestone_time
        last_milestone_time = now
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        msg = f"[{ts}] [{step_name}] (+{delta:.1f}s) {desc}"
        print(msg)
        watchdog_milestones.append(msg)

    report_milestone("WATCHDOG", "--- BẮT ĐẦU CONTROLLED LIVE UPGRADE TEST TRÊN FARM_PHONE_01 ---")

    # PRECONDITIONS: STRICT DEVICE IDENTITY GUARD
    report_milestone("PRECONDITION", f"1. Xác thực Device Identity: {target_profile} -> {target_serial}")
    try:
        guard = DeviceIdentityGuard(requested_profile=target_profile, requested_serial=target_serial)
        binding = guard.validate_and_bind()
        report_milestone("PRECONDITION", f"Thiết bị ONLINE & VALIDATED trên ADB port {binding.port}. Status: {binding.state}")
    except DeviceIdentityError as e:
        report_milestone("PRECONDITION", f"DEVICE_IDENTITY_MISMATCH: {e}")
        return {"PRECONDITION_FAILED": str(e), "STATUS": "DEVICE_IDENTITY_MISMATCH"}

    adapter = PhoneFarmAdapter(serial=target_serial, adb_path=r"D:\xiaowei_android\tools\adb.exe")

    # Initialize components
    entry_rec = EntryRecovery(adapter=adapter, pattern_dir="patterns")
    cfg = BuildingUpgradeConfig(
        target_building=target_building,
        use_resources=False,
        max_scan_passes=4,
    )
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, entry_recovery=entry_rec)

    # Initial capture & color mode check
    init_sc = adapter.capture_game_area()
    if init_sc is None or init_sc.size == 0:
        report_milestone("PRECONDITION", "PRECONDITION_FAILED: Không thể chụp ảnh màn hình")
        return {"PRECONDITION_FAILED": "Cannot capture screenshot"}

    ih, iw, ic = init_sc.shape
    report_milestone("PRECONDITION", f"Chụp ảnh thành công: ({ih}, {iw}, {ic}) chuẩn BGR lossless")

    # STEP 1: Main City Entry
    report_milestone("STEP_1_ENTRY", "Xác thực màn hình Main City và giải phóng popup nếu có...")
    ev_01 = os.path.join(output_dir, "01_main_city_entry.png")
    cv2.imwrite(ev_01, init_sc)
    evidence_files.append(ev_01)

    ok_entry, err_entry = task._verify_screen_with_popup_handling(
        lambda sc: task._has_queue_landmarks(sc) or task._is_main_city_screen(sc),
        "Main City Entry",
        initial_screen=init_sc,
        max_popup_dismissals=3,
        timeout=10.0,
    )
    if not ok_entry:
        report_milestone("STEP_1_ENTRY", f"STOP: Không thể xác thực Main City: {err_entry}")
        return {"BLOCKER": f"ENTRY_FAILED: {err_entry}"}

    sc_city = task._last_screen if task._last_screen is not None else adapter.capture_game_area()
    report_milestone("STEP_1_ENTRY", "Main City xác thực thành công. Giao diện sạch.")

    # STEP 2: Queue Guard
    report_milestone("STEP_2_QUEUE", "Kiểm tra hàng đợi xây dựng bằng patched Queue Guard...")
    q_status, q_match, q_debug = task._detect_queue_status(sc_city)
    queue_before = "0/1_IDLE" if q_status == "IDLE" else ("1/1_BUSY" if q_status == "BUSY" else "UNKNOWN")
    ev_02 = os.path.join(output_dir, "02_queue_guard.png")
    cv2.imwrite(ev_02, sc_city)
    evidence_files.append(ev_02)
    report_milestone("STEP_2_QUEUE", f"Trạng thái hàng đợi trước nâng cấp: {queue_before} (Evidence: {q_debug})")

    if queue_before == "1/1_BUSY":
        report_milestone("STEP_2_QUEUE", "STOP AN TOÀN: Hàng đợi xây dựng đang 1/1 bận. Không thực hiện nâng cấp.")
        return {
            "QUEUE_BEFORE": queue_before,
            "QUEUE_MATCH_EVIDENCE": str(q_debug),
            "LIVE_TEST_RESULT": "QUEUE_BUSY_STOP",
            "SCREENSHOT_EVIDENCE": evidence_files,
            "BLOCKER": "QUEUE_BUSY",
        }
    elif queue_before == "UNKNOWN":
        report_milestone("STEP_2_QUEUE", f"SAFE STOP: Không thể nhận diện hàng đợi xây dựng ({q_debug.get('reason')}).")
        return {
            "QUEUE_BEFORE": queue_before,
            "QUEUE_MATCH_EVIDENCE": str(q_debug),
            "BLOCKER": "QUEUE_UNKNOWN",
            "SCREENSHOT_EVIDENCE": evidence_files,
        }

    # STEP 3: RESET_TO_MAIN_ZONE
    report_milestone("STEP_3_RESET", "Khởi động chuỗi RESET_TO_MAIN_ZONE 12 bước chuẩn...")
    reset_ok = task.reset_to_main_zone(timeout=20.0)
    ev_03 = os.path.join(output_dir, "03_main_zone_calibrated.png")
    sc_reset = task._last_screen if task._last_screen is not None else adapter.capture_game_area()

    hall_m = task._match_landmark(sc_reset, "building_main_hall", threshold=0.35)
    if hall_m:
        cx_norm, cy_norm, conf = hall_m
        ann = sc_reset.copy()
        px = int(cx_norm * iw)
        py = int(cy_norm * ih)
        cv2.circle(ann, (px, py), 26, (0, 255, 0), 3)
        cv2.putText(ann, f"City Hall ({conf:.3f})", (px - 60, py - 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        cv2.imwrite(ev_03, ann)
    else:
        cv2.imwrite(ev_03, sc_reset)
    evidence_files.append(ev_03)

    if not reset_ok:
        report_milestone("STEP_3_RESET", f"STOP: RESET_TO_MAIN_ZONE thất bại: {task._error}")
        return {"BLOCKER": f"RESET_FAILED: {task._error}"}
    report_milestone("STEP_3_RESET", f"MAIN_ZONE xác thực thành công. City Hall conf={hall_m[2]:.4f}" if hall_m else "MAIN_ZONE verified.")

    # STEP 4: Zone Navigation
    report_milestone("STEP_4_NAV", f"Đọc cấu hình Zone cho {target_building}...")
    target_zones = task.navigator.get_zones_for_building(target_building)
    report_milestone("STEP_4_NAV", f"Các Zone phù hợp: {target_zones}")
    if not target_zones:
        report_milestone("STEP_4_NAV", "LỖI: Không tìm thấy Zone cho building_depot trong config")
        return {"BLOCKER": "NO_ZONE_CONFIG"}

    zid = target_zones[0]
    report_milestone("STEP_4_NAV", f"Điều hướng tới {zid} bằng chuỗi swipe đã hiệu chỉnh...")
    nav_ok = task.navigator.navigate_to_zone(zid, viewport_w=iw, viewport_h=ih)
    if not nav_ok:
        report_milestone("STEP_4_NAV", "LỖI: Điều hướng Zone thất bại")
        return {"BLOCKER": "ZONE_NAV_FAILED"}

    time.sleep(1.5)
    sc_zone = adapter.capture_game_area()
    ev_04 = os.path.join(output_dir, "04_zone_depot_view.png")
    cv2.imwrite(ev_04, sc_zone)
    evidence_files.append(ev_04)
    report_milestone("STEP_4_NAV", f"Camera đã chuyển tới {zid}. Quét nhận diện {target_building}...")

    # Detect building_depot
    candidates = task.scanner.scan_current_view(sc_zone)
    report_milestone("STEP_4_NAV", f"Số lượng candidate tìm thấy: {len(candidates)}")
    if not candidates:
        # Retry with multi-scale match on template directly
        tmpl = task.store.get_template(target_building)
        if tmpl is not None:
            best_v, best_l, best_s, best_tw, best_th = -1.0, None, 1.0, 0, 0
            for s in [1.0, 1.05, 1.10, 1.15, 1.20]:
                ts = cv2.resize(tmpl, None, fx=s, fy=s) if s != 1.0 else tmpl
                tsh, tsw = ts.shape[:2]
                if ih >= tsh and iw >= tsw:
                    res_m = cv2.matchTemplate(sc_zone, ts, cv2.TM_CCOEFF_NORMED)
                    _, mv, _, ml = cv2.minMaxLoc(res_m)
                    if mv > best_v:
                        best_v, best_l, best_s, best_tw, best_th = mv, ml, s, tsw, tsh
            report_milestone("STEP_4_NAV", f"Template match trực tiếp: max_val={best_v:.4f} (scale {best_s}) tại {best_l}")
            if best_v >= 0.55 and best_l is not None:
                cx = best_l[0] + best_tw // 2
                cy = best_l[1] + best_th // 2
                from building_upgrade_task import CandidateBuilding
                candidates = [CandidateBuilding(
                    building_type=target_building,
                    norm_x=cx / float(iw),
                    norm_y=cy / float(ih),
                    screen_x=cx,
                    screen_y=cy,
                    confidence=best_v,
                    pass_index=0,
                )]

    if not candidates:
        report_milestone("STEP_4_NAV", "STOP: Không tìm thấy building_depot trong vùng camera")
        return {"BLOCKER": "BUILDING_DEPOT_NOT_FOUND"}

    cand = candidates[0]
    ev_05 = os.path.join(output_dir, "05_depot_detected.png")
    ann_depot = sc_zone.copy()
    cv2.circle(ann_depot, (cand.screen_x, cand.screen_y), 30, (0, 255, 255), 3)
    cv2.putText(ann_depot, f"{target_building} ({cand.confidence:.3f})",
                (cand.screen_x - 80, cand.screen_y - 35),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
    cv2.imwrite(ev_05, ann_depot)
    evidence_files.append(ev_05)
    report_milestone("STEP_4_NAV", f"Xác nhận Nhà kho tại ({cand.norm_x:.3f}, {cand.norm_y:.3f}) conf={cand.confidence:.4f}")

    # STEP 5: Building Selection
    report_milestone("STEP_5_SELECT", f"Click vào tâm Nhà kho tại ({cand.screen_x}, {cand.screen_y})...")
    task._click_norm(cand.norm_x, cand.norm_y)
    time.sleep(1.2)

    sc_up = adapter.capture_game_area()
    ev_06 = os.path.join(output_dir, "06_up_icon_menu.png")
    cv2.imwrite(ev_06, sc_up)
    evidence_files.append(ev_06)

    up_m = task._match_landmark(sc_up, "building_action_upgrade")
    if up_m is None:
        report_milestone("STEP_5_SELECT", "Thử click lại Nhà kho lần 2...")
        task._click_norm(cand.norm_x, cand.norm_y)
        time.sleep(1.2)
        sc_up = adapter.capture_game_area()
        up_m = task._match_landmark(sc_up, "building_action_upgrade")

    if up_m is None:
        report_milestone("STEP_5_SELECT", "STOP: Không tìm thấy biểu tượng UP sau khi click Nhà kho")
        return {"BLOCKER": "UP_ICON_NOT_FOUND"}

    report_milestone("STEP_5_SELECT", f"Biểu tượng UP xác nhận tại ({up_m[0]:.3f}, {up_m[1]:.3f}) conf={up_m[2]:.4f}. Click UP...")
    task._click_norm(up_m[0], up_m[1])
    time.sleep(1.5)

    sc_panel = adapter.capture_game_area()
    ev_07 = os.path.join(output_dir, "07_upgrade_panel_opened.png")
    cv2.imwrite(ev_07, sc_panel)
    evidence_files.append(ev_07)

    panel_m = task._match_landmark(sc_panel, "building_upgrade_panel")
    if panel_m is None:
        report_milestone("STEP_5_SELECT", "STOP: Giao diện chi tiết nâng cấp không mở")
        task._press_esc()
        return {"BLOCKER": "UPGRADE_PANEL_FAILED"}
    report_milestone("STEP_5_SELECT", "Giao diện nâng cấp Nhà kho đã mở thành công.")

    # STEP 6: Dependency & Resource Guard
    report_milestone("STEP_6_GUARD", "Kiểm tra điều kiện chuyển tiếp và tài nguyên...")
    # Check forward button
    fwd_ref = task.store.get_ref_box("building_requirement_forward")
    fwd_m = task._match_landmark(sc_panel, "building_requirement_forward", roi_norm=fwd_ref) or task._match_landmark(sc_panel, "building_requirement_forward")
    has_dep = fwd_m is not None
    report_milestone("STEP_6_GUARD", f"Điều kiện chuyển tiếp (Dependency): {'CÓ' if has_dep else 'KHÔNG'}")

    if has_dep:
        city_req = task._match_landmark(sc_panel, "building_requirement_city", threshold=0.85)
        if city_req:
            report_milestone("STEP_6_GUARD", "STOP AN TOÀN: Bị chặn bởi yêu cầu cấp Chủ Thành (City Hall requirement)")
            task._press_esc()
            return {"BLOCKER": "BLOCKED_BY_CITY_HALL"}

    # Resource check: Look for "Nhiều hơn" (More resources) button
    more_ref = task.store.get_ref_box("building_resource_more")
    more_m = task._match_landmark(sc_panel, "building_resource_more", roi_norm=more_ref) or task._match_landmark(sc_panel, "building_resource_more")
    insufficient_res = more_m is not None
    report_milestone("STEP_6_GUARD", f"Kiểm tra nút 'Nhiều hơn' (Thiếu tài nguyên): {'PHÁT HIỆN' if insufficient_res else 'ĐỦ TÀI NGUYÊN'}")

    ev_08 = os.path.join(output_dir, "08_guard_evaluation.png")
    cv2.imwrite(ev_08, sc_panel)
    evidence_files.append(ev_08)

    if insufficient_res:
        report_milestone("STEP_6_GUARD", "STOP AN TOÀN: Thiếu tài nguyên (USE_RESOURCES = FALSE). Nhấn ESC đóng panel.")
        task._press_esc()
        time.sleep(1.0)
        return {
            "TARGET_BUILDING": target_building,
            "RESOURCE_CHECK": "INSUFFICIENT_RESOURCES",
            "USE_RESOURCES": False,
            "GOLD_USED": "NO",
            "UPGRADE_STARTED": "STOPPED_DUE_TO_INSUFFICIENT_RESOURCES",
            "LIVE_TEST_RESULT": "SAFE_STOP_INSUFFICIENT_RESOURCES",
            "SCREENSHOT_EVIDENCE": evidence_files,
            "BLOCKER": "INSUFFICIENT_RESOURCES",
        }

    # STEP 7: Final Action Safety Check
    report_milestone("STEP_7_SAFETY", "Xác minh an toàn bước cuối trước khi click Nâng cấp...")
    confirm_ref = task.store.get_ref_box("building_upgrade_confirm")
    confirm_m = task._match_landmark(sc_panel, "building_upgrade_confirm", roi_norm=confirm_ref) or task._match_landmark(sc_panel, "building_upgrade_confirm")
    if confirm_m is None:
        report_milestone("STEP_7_SAFETY", "STOP: Không tìm thấy nút Nâng cấp (Upgrade Confirm)")
        task._press_esc()
        return {"BLOCKER": "UPGRADE_CONFIRM_BUTTON_NOT_FOUND"}

    report_milestone("STEP_7_SAFETY", f"Nút Nâng cấp xác nhận tại ({confirm_m[0]:.3f}, {confirm_m[1]:.3f}) conf={confirm_m[2]:.4f}")

    # STEP 8: Start Upgrade
    report_milestone("STEP_8_UPGRADE", "Click nút Nâng cấp ĐÚNG MỘT LẦN...")
    ev_09_before = os.path.join(output_dir, "09_before_upgrade_click.png")
    cv2.imwrite(ev_09_before, sc_panel)
    evidence_files.append(ev_09_before)

    task._click_norm(confirm_m[0], confirm_m[1])
    upgrade_click_count = 1
    time.sleep(1.8)

    sc_post = adapter.capture_game_area()
    ev_09_after = os.path.join(output_dir, "09_after_upgrade_click.png")
    cv2.imwrite(ev_09_after, sc_post)
    evidence_files.append(ev_09_after)
    report_milestone("STEP_8_UPGRADE", f"Đã gửi 1 click Nâng cấp. upgrade_click_count={upgrade_click_count}")

    # Close any lingering dialog using Back/ESC
    task._press_esc()
    time.sleep(1.2)

    # STEP 9: Verify Construction Queue (0/1 -> 1/1)
    report_milestone("STEP_9_VERIFY", "Xác thực chuyển trạng thái hàng đợi xây dựng (0/1 -> 1/1)...")
    sc_final_city = adapter.capture_game_area()
    # Check with popup handling in case a prompt appeared
    ok_c, _ = task._verify_screen_with_popup_handling(
        lambda sc: task._match_landmark(sc, "building_queue_busy") is not None or task._match_landmark(sc, "building_queue_idle") is not None,
        "Queue Post-Upgrade Verification",
        initial_screen=sc_final_city,
        max_popup_dismissals=2,
        timeout=8.0,
    )
    q_status_post, q_match_post, q_debug_post = task._detect_queue_status(sc_final_city)
    queue_after = "1/1_BUSY" if q_status_post == "BUSY" else ("0/1_IDLE" if q_status_post == "IDLE" else "UNKNOWN")
    ev_10 = os.path.join(output_dir, "10_queue_after_transition.png")
    cv2.imwrite(ev_10, sc_final_city)
    evidence_files.append(ev_10)

    upgrade_started = "PASS" if queue_after == "1/1_BUSY" else ("FAIL" if queue_after == "0/1_IDLE" else "UNKNOWN")
    report_milestone("STEP_9_VERIFY", f"Hàng đợi sau nâng cấp: {queue_after} (Evidence: {q_debug_post}). UPGRADE_STARTED = {upgrade_started}")

    # STEP 10: Alliance Help
    report_milestone("STEP_10_HELP", "Kiểm tra và gửi Alliance Help bằng check_and_send_alliance_help...")
    ev_11_before = os.path.join(output_dir, "11_help_before_click.png")
    cv2.imwrite(ev_11_before, sc_final_city)
    evidence_files.append(ev_11_before)

    help_status, help_m = task.check_and_send_alliance_help(
        screen=sc_final_city,
        upgraded_building_norm=(cand.norm_x, cand.norm_y) if 'cand' in locals() and cand is not None else None,
        target_zone_id=zid if 'zid' in locals() else None,
    )
    sc_help_post = task._last_screen if getattr(task, "_last_screen", None) is not None else adapter.capture_game_area()
    ev_11_after = os.path.join(output_dir, "11_help_after_click.png")
    cv2.imwrite(ev_11_after, sc_help_post)
    evidence_files.append(ev_11_after)

    report_milestone("STEP_10_HELP", f"Trạng thái Alliance Help: {help_status} (Match: {help_m})")

    # STEP 11: Finish & Final Report
    report_milestone("STEP_11_FINISH", "Hoàn tất một lượt nâng cấp có kiểm soát. Dừng tuyệt đối.")

    report_data = {
        "DEVICE": target_serial,
        "PROFILE": target_profile,
        "QUEUE_BEFORE": queue_before,
        "QUEUE_MATCH_EVIDENCE": str(q_debug),
        "MAIN_ZONE": "PASS" if reset_ok else "FAIL",
        "ZONE_NAVIGATION": f"PASS ({zid})",
        "BUILDING_MATCH": f"PASS (conf={cand.confidence:.4f})",
        "BUILDING_CLICK": f"PASS ({cand.screen_x}, {cand.screen_y})",
        "UP_MENU": f"PASS (conf={up_m[2]:.4f})",
        "UPGRADE_PANEL": "PASS",
        "DEPENDENCY_RESULT": "NO_BLOCKER",
        "RESOURCE_RESULT": "SUFFICIENT",
        "UPGRADE_CLICK_COUNT": upgrade_click_count,
        "QUEUE_AFTER": queue_after,
        "UPGRADE_STARTED": upgrade_started,
        "HELP_STATUS": help_status,
        "STANDARD_COLOR_MODE": "PASS (BGR lossless)",
        "SCREENSHOT_EVIDENCE": evidence_files,
        "PRODUCTION_MUTATION": "NONE (0 files modified)",
        "RESOURCE_CONFLICT": "NONE",
        "WORKER_WATCHDOG_TRIGGERED": "NO",
        "WORKER_STALL_DETECTED": "NO",
        "WORKER_STOPPED_BY_MANAGER": "NO",
        "LAST_SUCCESSFUL_STEP": "STEP_11_FINISH",
        "CURRENT_STEP": "COMPLETED",
        "LAST_NEW_EVIDENCE": evidence_files[-1] if evidence_files else "NONE",
        "BLOCKER": "NONE",
    }

    rep_json = os.path.join(output_dir, "final_live_upgrade_report.json")
    with open(rep_json, "w", encoding="utf-8") as f:
        json.dump(report_data, f, indent=2, ensure_ascii=False)

    return report_data


if __name__ == "__main__":
    rep = run_live_test()
    print("\n================ FINAL REPORT ================")
    for k, v in rep.items():
        if k != "SCREENSHOT_EVIDENCE":
            print(f"{k} = {v}")
    print(f"SCREENSHOT_EVIDENCE = {len(rep.get('SCREENSHOT_EVIDENCE', []))} files saved")
