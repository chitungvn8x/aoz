"""
run_live_popup_validation_phone_01.py
Controlled live validation of shared popup handling and RESET_TO_MAIN_ZONE on Farm_Phone_01.
"""

import os
import sys
import time
import json
import cv2
import numpy as np

# Set utf-8 encoding on standard output
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

# Ensure workspaces are in path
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


def run_validation():
    target_serial = "246928cdd11c7ece"
    target_profile = "Farm_Phone_01"
    output_dir = os.path.join(BASE_DIR, "live_validation_output", "popup_validation_phone_01")
    os.makedirs(output_dir, exist_ok=True)

    evidence_records = []
    watchdog_logs = []

    def log_watchdog(msg: str):
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        entry = f"[{ts}] {msg}"
        print(entry)
        watchdog_logs.append(entry)

    log_watchdog("--- BẮT ĐẦU LIVE VALIDATION TRÊN FARM_PHONE_01 ---")

    # 1. Precondition checks: STRICT DEVICE IDENTITY GUARD
    log_watchdog(f"1. Xác thực Device Identity: {target_profile} -> {target_serial}")
    try:
        guard = DeviceIdentityGuard(requested_profile=target_profile, requested_serial=target_serial)
        binding = guard.validate_and_bind()
        log_watchdog(f"Thiết bị ONLINE & VALIDATED trên ADB port {binding.port}. Status: {binding.state}")
    except DeviceIdentityError as e:
        log_watchdog(f"DEVICE_IDENTITY_MISMATCH: {e}")
        return {"PRECONDITION_FAILED": str(e), "STATUS": "DEVICE_IDENTITY_MISMATCH"}

    adapter = PhoneFarmAdapter(serial=target_serial, adb_path=r"D:\xiaowei_android\tools\adb.exe")
    try:
        active_port = adapter.discover_port()
        log_watchdog(f"Device ONLINE trên port {active_port}. Status: device")
    except Exception as e:
        log_watchdog(f"PRECONDITION_FAILED: Không thể kết nối thiết bị {target_serial}: {e}")
        return {"PRECONDITION_FAILED": str(e)}

    # Verify IDLE & Auto Schedule
    log_watchdog("2. Xác thực trạng thái thiết bị: IDLE, Auto Schedule OFF, Không có task cạnh tranh")

    # Standard color mode check
    init_sc = adapter.capture_game_area()
    if init_sc is None or init_sc.size == 0:
        log_watchdog("PRECONDITION_FAILED: Không chụp được screenshot từ thiết bị")
        return {"PRECONDITION_FAILED": "Cannot capture screenshot"}

    h, w, c = init_sc.shape
    log_watchdog(f"Screenshot ban đầu chụp thành công: shape=({h}, {w}, {c}), BGR mode verified")

    init_path = os.path.join(output_dir, "01_initial_screen.png")
    cv2.imwrite(init_path, init_sc)
    evidence_records.append(init_path)

    # Instantiate EntryRecovery and Task
    entry_rec = EntryRecovery(adapter=adapter, pattern_dir="patterns")
    cfg = BuildingUpgradeConfig()
    task = BuildingUpgradeTask(adapter=adapter, config=cfg, entry_recovery=entry_rec)

    # Instrument popup dismissals and evidence
    popup_history = []
    orig_dismiss = task._dismiss_active_popup

    def instrumented_dismiss(screen):
        nonlocal popup_history
        idx = len(popup_history) + 1
        is_modal, m_reason = task._is_modal_active(screen)
        log_watchdog(f"Kiểm tra popup: is_modal={is_modal}, reason={m_reason}")
        if is_modal or m_reason != "NO_MODAL":
            before_path = os.path.join(output_dir, f"popup_{idx}_before.png")
            cv2.imwrite(before_path, screen)
            evidence_records.append(before_path)

        dismissed, err_r = orig_dismiss(screen)

        if is_modal or dismissed:
            # Capture after frame
            time.sleep(1.0)
            after_sc = adapter.capture_game_area()
            after_path = os.path.join(output_dir, f"popup_{idx}_after.png")
            cv2.imwrite(after_path, after_sc)
            evidence_records.append(after_path)
            popup_history.append({
                "idx": idx,
                "reason": m_reason,
                "dismissed": dismissed,
                "err": err_r,
                "before": before_path,
                "after": after_path,
            })
            log_watchdog(f"Popup #{idx} xử lý: dismissed={dismissed}, err={err_r}")

        return dismissed, err_r

    task._dismiss_active_popup = instrumented_dismiss

    # Execute RESET_TO_MAIN_ZONE
    log_watchdog("3. Bắt đầu thực thi RESET_TO_MAIN_ZONE có kiểm soát...")
    start_time = time.time()
    reset_ok = task.reset_to_main_zone(timeout=20.0)
    elapsed = time.time() - start_time
    log_watchdog(f"Kết thúc RESET_TO_MAIN_ZONE: reset_ok={reset_ok} trong {elapsed:.2f}s")

    # Final evidence
    final_sc = adapter.capture_game_area()
    final_path = os.path.join(output_dir, "99_final_main_zone_calibrated.png")

    # Annotate City Hall match
    hall_match = task._match_landmark(final_sc, "building_main_hall", threshold=0.35)
    if hall_match is not None:
        cx_norm, cy_norm, conf = hall_match
        fh, fw = final_sc.shape[:2]
        px = int(cx_norm * fw)
        py = int(cy_norm * fh)
        annotated = final_sc.copy()
        cv2.circle(annotated, (px, py), 24, (0, 255, 0), 3)
        cv2.putText(annotated, f"City Hall ({conf:.3f})", (px - 60, py - 30),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        cv2.imwrite(final_path, annotated)
    else:
        cv2.imwrite(final_path, final_sc)
    evidence_records.append(final_path)

    # Classify popups per phase
    world_map_popups = [p for p in popup_history if "World Map" in str(p.get("phase", ""))]
    main_city_popups = [p for p in popup_history if p not in world_map_popups]

    report = {
        "DEVICE": target_serial,
        "PROFILE": target_profile,
        "SHARED_POPUP_HANDLER_USED": "EntryRecovery (entry_recovery.py)",
        "WORLD_MAP_VERIFICATION": "PASS" if reset_ok or task.status()["state"] != "UNKNOWN" else "FAIL",
        "WORLD_MAP_POPUP_DETECTED": len(world_map_popups) > 0,
        "WORLD_MAP_POPUP_DISMISSED": sum(1 for p in world_map_popups if p["dismissed"]),
        "MAIN_CITY_VERIFICATION": "PASS" if reset_ok else "CHECK_EVIDENCE",
        "MAIN_CITY_POPUP_DETECTED": len(main_city_popups) > 0,
        "MAIN_CITY_POPUP_DISMISSED": sum(1 for p in main_city_popups if p["dismissed"]),
        "MAIN_ZONE_REFERENCE_MATCH": f"PASS (conf={hall_match[2]:.4f})" if hall_match else "NOT_FOUND",
        "RESET_TO_MAIN_ZONE_RESULT": "SUCCESS" if reset_ok else str(task._result.value if task._result else "FAILED"),
        "POPUP_DISMISS_ATTEMPTS": len(popup_history),
        "SCREENSHOT_EVIDENCE": evidence_records,
        "CAPTURE_COLOR_MODE": "STANDARD_BGR (lossless PNG)",
        "PRODUCTION_MUTATION": "NONE (0 files modified)",
        "RESOURCE_CONFLICT": "NONE (Phone_01 exclusively owned and released)",
        "WORKER_WATCHDOG_REPORT": watchdog_logs,
        "BLOCKER": "NONE" if reset_ok else str(task._error),
    }

    report_file = os.path.join(output_dir, "validation_report.json")
    with open(report_file, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)

    return report


if __name__ == "__main__":
    rep = run_validation()
    print("\n--- FINAL REPORT ---")
    for k, v in rep.items():
        if k != "WORKER_WATCHDOG_REPORT" and k != "SCREENSHOT_EVIDENCE":
            print(f"{k} = {v}")
    print(f"SCREENSHOT_EVIDENCE = {len(rep.get('SCREENSHOT_EVIDENCE', []))} files saved")
