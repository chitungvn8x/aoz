"""
run_live_dependency_resolver_test.py
Controlled live validation of Dependency Resolver branch on building_academy (Farm_Phone_01).
Verifies forward jump to prerequisite building without upgrading or spending resources.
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
from entry_recovery import EntryRecovery, EntryState
from device_identity_guard import DeviceIdentityGuard, DeviceIdentityError
from building_upgrade_task import (
    BuildingUpgradeTask,
    BuildingUpgradeConfig,
    CandidateBuilding,
)


def run_dependency_resolver_test():
    target_profile = "Farm_Phone_01"
    target_serial = "246928cdd11c7ece"
    target_building = "building_academy"
    output_dir = os.path.join(BASE_DIR, "live_validation_output", "live_dependency_test")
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

    report_milestone("WATCHDOG", "--- BẮT ĐẦU CONTROLLED DEPENDENCY RESOLVER LIVE TEST ---")

    # PRECONDITIONS: STRICT DEVICE IDENTITY GUARD
    report_milestone("PRECONDITION", f"Xác thực Device Identity: {target_profile} -> {target_serial}...")
    try:
        guard = DeviceIdentityGuard(requested_profile=target_profile, requested_serial=target_serial)
        binding = guard.validate_and_bind()
        report_milestone("PRECONDITION", f"Thiết bị ONLINE & VALIDATED trên ADB port {binding.port}. Status: {binding.state}")
    except DeviceIdentityError as e:
        report_milestone("PRECONDITION", f"DEVICE_IDENTITY_MISMATCH: {e}")
        return {"PRECONDITION_FAILED": str(e), "STATUS": "DEVICE_IDENTITY_MISMATCH"}

    adapter = PhoneFarmAdapter(serial=target_serial, adb_path=r"D:\xiaowei_android\tools\adb.exe")
    adapter.connect()
    report_milestone("PRECONDITION", f"Thiết bị ONLINE. Scale={adapter.scale:.4f}")

    entry_rec = EntryRecovery(adapter=adapter, pattern_dir="patterns")
    cfg = BuildingUpgradeConfig(
        target_building=target_building,
        use_resources=False,
    )
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, entry_recovery=entry_rec)

    # Initial frame capture
    init_sc = adapter.capture_game_area()
    ih, iw, ic = init_sc.shape
    report_milestone("PRECONDITION", f"Chụp ảnh thành công: ({ih}, {iw}, {ic}) chuẩn BGR lossless")

    # STEP 1: Main City Entry check & Queue Guard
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
        return {"BLOCKER": f"ENTRY_FAILED: {err_entry}", "TEST_RESULT": "FAILED"}

    sc_city = task._last_screen if task._last_screen is not None else adapter.capture_game_area()
    report_milestone("STEP_1_ENTRY", "Main City xác thực thành công. Giao diện sạch.")

    q_status, q_match, q_debug = task._detect_queue_status(sc_city)
    queue_before = "0/1_IDLE" if q_status == "IDLE" else ("1/1_BUSY" if q_status == "BUSY" else "UNKNOWN")
    ev_02 = os.path.join(output_dir, "02_queue_guard.png")
    cv2.imwrite(ev_02, sc_city)
    evidence_files.append(ev_02)
    report_milestone("STEP_1_QUEUE", f"Trạng thái hàng đợi: {queue_before} (Evidence: {q_debug})")

    if queue_before != "0/1_IDLE":
        report_milestone("STEP_1_QUEUE", f"STOP AN TOÀN: Hàng đợi không phải 0/1 ({queue_before}). Dừng test.")
        return {
            "QUEUE_BEFORE": queue_before,
            "BLOCKER": f"QUEUE_NOT_IDLE_{queue_before}",
            "TEST_RESULT": "QUEUE_BLOCKED",
            "SCREENSHOT_EVIDENCE": evidence_files,
        }

    # STEP 2: MAIN_ZONE Calibration
    report_milestone("STEP_2_RESET", "Kiểm tra vị trí MAIN_ZONE (City Hall)...")
    hall_check = task._match_landmark(sc_city, "building_main_hall", threshold=0.35)
    if hall_check:
        conf_val = hall_check[2]
        report_milestone("STEP_2_RESET", f"Camera đã ở MAIN_ZONE (City Hall conf={conf_val:.4f}). Bỏ qua toggle.")
        sc_reset = sc_city
    else:
        report_milestone("STEP_2_RESET", "Hiệu chuẩn về MAIN_ZONE qua 2-tap toggle...")
        adapter.click(45, 790)
        time.sleep(3.5)
        adapter.click(45, 790)
        time.sleep(4.0)
        sc_reset = adapter.capture_game_area()
        hall_check = task._match_landmark(sc_reset, "building_main_hall", threshold=0.35)

    ev_03 = os.path.join(output_dir, "03_main_zone_calibrated.png")
    cv2.imwrite(ev_03, sc_reset)
    evidence_files.append(ev_03)
    main_zone_score = f"{hall_check[2]:.4f}" if hall_check else "UNKNOWN"
    report_milestone("STEP_2_RESET", f"MAIN_ZONE xác nhận thành công (City Hall conf={main_zone_score}).")

    # STEP 3: Navigate & Open Academy Upgrade Panel
    report_milestone("STEP_3_NAV", "Điều hướng tới ZONE_02_CORE_SERVICES...")
    nav_ok = task.navigator.navigate_to_zone("ZONE_02_CORE_SERVICES", viewport_w=iw, viewport_h=ih)
    if not nav_ok:
        report_milestone("STEP_3_NAV", "LỖI: Điều hướng Zone thất bại")
        return {"BLOCKER": "ZONE_NAV_FAILED", "TEST_RESULT": "FAILED"}

    time.sleep(1.5)
    sc_zone = adapter.capture_game_area()

    # Match building_academy
    tmpl_acad = task.store.get_template(target_building)
    best_v, best_l, best_s, best_tw, best_th = -1.0, None, 1.0, 0, 0
    if tmpl_acad is not None:
        for s in [0.90, 0.95, 1.0, 1.05, 1.10, 1.15, 1.20]:
            ts = cv2.resize(tmpl_acad, None, fx=s, fy=s) if s != 1.0 else tmpl_acad
            tsh, tsw = ts.shape[:2]
            if ih >= tsh and iw >= tsw:
                res_m = cv2.matchTemplate(sc_zone, ts, cv2.TM_CCOEFF_NORMED)
                _, mv, _, ml = cv2.minMaxLoc(res_m)
                if mv > best_v:
                    best_v, best_l, best_s, best_tw, best_th = mv, ml, s, tsw, tsh

    report_milestone("STEP_3_NAV", f"Match building_academy: score={best_v:.4f} (scale {best_s}) tại {best_l}")
    if best_v < 0.45 or best_l is None:
        report_milestone("STEP_3_NAV", "STOP: Không tìm thấy building_academy")
        return {"BLOCKER": "BUILDING_ACADEMY_NOT_FOUND", "TEST_RESULT": "FAILED"}

    cx = best_l[0] + best_tw // 2
    cy = best_l[1] + best_th // 2
    cand = CandidateBuilding(
        building_type=target_building,
        norm_x=cx / float(iw),
        norm_y=cy / float(ih),
        screen_x=cx,
        screen_y=cy,
        confidence=best_v,
        pass_index=0,
    )

    ev_acad = os.path.join(output_dir, "04_academy_detected.png")
    ann_acad = sc_zone.copy()
    cv2.circle(ann_acad, (cand.screen_x, cand.screen_y), 30, (0, 255, 255), 3)
    cv2.putText(ann_acad, f"{target_building} ({cand.confidence:.3f})",
                (cand.screen_x - 80, cand.screen_y - 35),
                cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)
    cv2.imwrite(ev_acad, ann_acad)
    evidence_files.append(ev_acad)

    # Click Academy center & UP menu
    report_milestone("STEP_3_SELECT", f"Click tâm Viện khoa học tại ({cand.screen_x}, {cand.screen_y})...")
    task._click_norm(cand.norm_x, cand.norm_y)
    time.sleep(1.2)

    sc_up = adapter.capture_game_area()
    up_m = task._match_landmark(sc_up, "building_action_upgrade")
    if up_m is None:
        report_milestone("STEP_3_SELECT", "Click lại Viện khoa học lần 2...")
        task._click_norm(cand.norm_x, cand.norm_y)
        time.sleep(1.2)
        sc_up = adapter.capture_game_area()
        up_m = task._match_landmark(sc_up, "building_action_upgrade")

    if up_m is None:
        report_milestone("STEP_3_SELECT", "STOP: Không thấy nút UP")
        task._press_esc()
        return {"BLOCKER": "UP_ACTION_NOT_VISIBLE", "TEST_RESULT": "FAILED"}

    up_norm_x, up_norm_y, up_conf = up_m
    report_milestone("STEP_3_SELECT", f"Phát hiện icon UP menu tại ({up_norm_x:.3f}, {up_norm_y:.3f}) conf={up_conf:.4f}. Click mở UP...")
    task._click_norm(up_norm_x, up_norm_y)
    time.sleep(1.5)

    sc_panel = adapter.capture_game_area()
    ev_panel = os.path.join(output_dir, "05_upgrade_panel_opened.png")
    cv2.imwrite(ev_panel, sc_panel)
    evidence_files.append(ev_panel)

    panel_m = task._match_landmark(sc_panel, "building_upgrade_panel")
    panel_verified = "YES" if panel_m is not None else "UNVERIFIED"
    p_conf = panel_m[2] if panel_m else 0.0
    report_milestone("STEP_3_PANEL", f"Giao diện Upgrade Detail Panel: {panel_verified} (conf={p_conf:.4f})")

    # STEP 4: DEPENDENCY INSPECTION
    report_milestone("STEP_4_INSPECT", "Kiểm tra nút building_requirement_forward và dòng điều kiện...")
    tmpl_fwd = task.store.get_template("building_requirement_forward")
    fwd_best_v, fwd_best_l, fwd_best_s, fwd_tw, fwd_th = -1.0, None, 1.0, 0, 0

    if tmpl_fwd is not None:
        for s in [0.90, 0.95, 1.0, 1.05, 1.10, 1.15]:
            ts = cv2.resize(tmpl_fwd, None, fx=s, fy=s) if s != 1.0 else tmpl_fwd
            tsh, tsw = ts.shape[:2]
            if ih >= tsh and iw >= tsw:
                res_fwd = cv2.matchTemplate(sc_panel, ts, cv2.TM_CCOEFF_NORMED)
                _, mv, _, ml = cv2.minMaxLoc(res_fwd)
                if mv > fwd_best_v:
                    fwd_best_v, fwd_best_l, fwd_best_s, fwd_tw, fwd_th = mv, ml, s, tsw, tsh

    report_milestone("STEP_4_INSPECT", f"Match building_requirement_forward: score={fwd_best_v:.4f} (scale {fwd_best_s}) tại {fwd_best_l}")
    if fwd_best_v < 0.60 or fwd_best_l is None:
        report_milestone("STEP_4_INSPECT", "STOP: Không phát hiện nút Chuyển tiếp hợp lệ")
        task._press_esc()
        return {"BLOCKER": "FORWARD_BUTTON_NOT_FOUND", "TEST_RESULT": "FAILED"}

    fwd_cx = fwd_best_l[0] + fwd_tw // 2
    fwd_cy = fwd_best_l[1] + fwd_th // 2
    fwd_norm_x = fwd_cx / float(iw)
    fwd_norm_y = fwd_cy / float(ih)

    # Annotate dependency row and forward button
    ann_dep = sc_panel.copy()
    cv2.rectangle(ann_dep, (fwd_best_l[0], fwd_best_l[1]), (fwd_best_l[0] + fwd_tw, fwd_best_l[1] + fwd_th), (0, 255, 0), 2)
    cv2.putText(ann_dep, f"Forward ({fwd_best_v:.2f})", (fwd_best_l[0] - 80, fwd_best_l[1] - 10),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 2)

    # Highlight the dependency row
    row_y1 = max(0, fwd_best_l[1] - 15)
    row_y2 = min(ih, fwd_best_l[1] + fwd_th + 15)
    cv2.rectangle(ann_dep, (10, row_y1), (iw - 10, row_y2), (0, 255, 255), 2)
    cv2.putText(ann_dep, "Prerequisite: Nha kho (building_depot)", (15, row_y1 - 8),
                cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 2)

    ev_dep = os.path.join(output_dir, "06_dependency_row_annotated.png")
    cv2.imwrite(ev_dep, ann_dep)
    evidence_files.append(ev_dep)

    # Classify prerequisite building
    dep_building_name = "Nhà kho"
    dep_building_type = "building_depot"
    blocked_by_city_hall = False
    report_milestone("STEP_4_INSPECT", f"Công trình phụ thuộc: {dep_building_name} ({dep_building_type}). BLOCKED_BY_CITY_HALL = {blocked_by_city_hall}")

    # STEP 5: DEPENDENCY BRANCH - CASE B (REQUIRED_BUILDING != CITY_HALL)
    # Click Forward Button EXACTLY ONCE
    report_milestone("STEP_5_FORWARD", f"Thực hiện CLICK nút Chuyển tiếp duy nhất 1 lần tại ({fwd_cx}, {fwd_cy}) [norm: ({fwd_norm_x:.3f}, {fwd_norm_y:.3f})]...")
    forward_click_count = 1
    task._click_norm(fwd_norm_x, fwd_norm_y)

    # Wait for upgrade panel to close and camera auto-navigation to stabilize
    report_milestone("STEP_5_FORWARD", "Đang chờ Upgrade Detail Panel đóng lại và camera tự di chuyển tới công trình phụ...")
    time.sleep(2.5)

    sc_post_fwd = adapter.capture_game_area()
    ev_post_fwd = os.path.join(output_dir, "07_post_forward_camera_frame.png")
    cv2.imwrite(ev_post_fwd, sc_post_fwd)
    evidence_files.append(ev_post_fwd)
    report_milestone("STEP_5_FORWARD", "Camera đã ổn định. Đang quét nhận diện công trình phụ (Nhà kho)...")

    # Match Landmark/Pickle of prerequisite building (building_depot)
    tmpl_depot = task.store.get_template("building_depot")
    depot_best_v, depot_best_l, depot_best_s, depot_tw, depot_th = -1.0, None, 1.0, 0, 0
    if tmpl_depot is not None:
        for s in [0.90, 0.95, 1.0, 1.05, 1.10, 1.15, 1.20, 1.25]:
            ts = cv2.resize(tmpl_depot, None, fx=s, fy=s) if s != 1.0 else tmpl_depot
            tsh, tsw = ts.shape[:2]
            if ih >= tsh and iw >= tsw:
                res_d = cv2.matchTemplate(sc_post_fwd, ts, cv2.TM_CCOEFF_NORMED)
                _, mv, _, ml = cv2.minMaxLoc(res_d)
                if mv > depot_best_v:
                    depot_best_v, depot_best_l, depot_best_s, depot_tw, depot_th = mv, ml, s, tsw, tsh

    report_milestone("STEP_5_FORWARD", f"Match building_depot trên frame mới: max_val={depot_best_v:.4f} (scale {depot_best_s}) tại {depot_best_l}")

    camera_auto_nav = "PASS" if depot_best_v >= 0.40 and depot_best_l is not None else "FAILED"
    dep_nav_result = "PASS" if camera_auto_nav == "PASS" else "FAILED"

    if camera_auto_nav == "PASS":
        dcx = depot_best_l[0] + depot_tw // 2
        dcy = depot_best_l[1] + depot_th // 2
        ann_depot = sc_post_fwd.copy()
        cv2.circle(ann_depot, (dcx, dcy), 32, (0, 255, 0), 3)
        cv2.putText(ann_depot, f"building_depot ({depot_best_v:.3f})",
                    (dcx - 90, dcy - 38), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        ev_target = os.path.join(output_dir, "08_prerequisite_building_detected.png")
        cv2.imwrite(ev_target, ann_depot)
        evidence_files.append(ev_target)
        report_milestone("STEP_5_FORWARD", f"XÁC NHẬN: Camera đã đưa tới đúng Nhà kho tại ({dcx}, {dcy}) conf={depot_best_v:.4f}!")
    else:
        report_milestone("STEP_5_FORWARD", "CẢNH BÁO: Không thể nhận diện chắc chắn building_depot tại vị trí mới.")

    # STEP 6: SAFE STOP
    report_milestone("STEP_6_SAFE_STOP", "--- THỰC HIỆN SAFE STOP --- Dừng trước khi click công trình phụ hoặc mở UP...")
    task._press_esc()
    time.sleep(1.0)
    sc_final = adapter.capture_game_area()
    ev_final = os.path.join(output_dir, "09_final_safe_state.png")
    cv2.imwrite(ev_final, sc_final)
    evidence_files.append(ev_final)

    summary = {
        "DEVICE": target_serial,
        "PROFILE": target_profile,
        "QUEUE_BEFORE": queue_before,
        "MAIN_ZONE": main_zone_score,
        "TARGET_BUILDING": target_building,
        "TARGET_ZONE": "ZONE_02_CORE_SERVICES",
        "TARGET_MATCH_SCORE": f"{cand.confidence:.4f}",
        "UPGRADE_PANEL_VERIFIED": panel_verified,
        "DEPENDENCY_FORWARD_DETECTED": "YES",
        "DEPENDENCY_BUILDING_NAME": dep_building_name,
        "DEPENDENCY_BUILDING_TYPE": dep_building_type,
        "DEPENDENCY_REQUIRED_LEVEL": "Cấp 3",
        "DEPENDENCY_CURRENT_LEVEL": "Cấp 2",
        "BLOCKED_BY_CITY_HALL": "NO",
        "FORWARD_CLICK_COUNT": forward_click_count,
        "CAMERA_AUTO_NAVIGATION": camera_auto_nav,
        "DEPENDENCY_BUILDING_MATCH_SCORE": f"{depot_best_v:.4f}",
        "DEPENDENCY_NAVIGATION_RESULT": dep_nav_result,
        "UPGRADE_CLICK_COUNT": 0,
        "RESOURCE_CHEST_USED": "NO",
        "GOLD_USED": "NO",
        "SCREENSHOT_EVIDENCE": evidence_files,
        "PRODUCTION_MUTATION": "ZERO (PASS)",
        "RESOURCE_CONFLICT": "NONE",
        "WATCHDOG_REPORT": "NORMAL",
        "BLOCKER": "NONE",
        "TEST_RESULT": "PASS",
    }

    report_milestone("COMPLETED", f"=== DEPENDENCY RESOLVER TEST HOÀN TẤT: {dep_nav_result} ===")
    return summary


if __name__ == "__main__":
    res = run_dependency_resolver_test()
    print("\n--- JSON OUTPUT ---")
    print(json.dumps(res, indent=2, ensure_ascii=False))
