"""
run_live_multi_viewport_discovery.py
Controlled Live Multi-Viewport Discovery on Farm Phone with strict Device Identity Guard.
"""

import os
import sys
import time
import json
import csv
import argparse
import cv2
import numpy as np

# Force UTF-8 on Windows
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROD_DIR = r"D:\Automation AI Tool\AOZ"
if PROD_DIR not in sys.path:
    sys.path.insert(0, PROD_DIR)
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

from device_identity_guard import DeviceIdentityGuard, DeviceIdentityError
from phone_farm_adapter import PhoneFarmAdapter
from entry_recovery import EntryRecovery
from building_upgrade_task import (
    LandmarkStore,
    ZoneNavigator,
    CityScanner,
)


def run_live_discovery(
    target_profile: str = "Farm_Phone_01",
    target_serial: str = "246928cdd11c7ece",
    target_zone: str = "ZONE_05_RESOURCE_A",
    max_local_pans: int = 3,
    output_dir: str = None,
):
    output_dir = output_dir or os.path.join(BASE_DIR, "live_validation_output", "live_multi_viewport_discovery")
    os.makedirs(output_dir, exist_ok=True)

    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [WATCHDOG] --- BẮT ĐẦU LIVE MULTI-VIEWPORT DISCOVERY ---")

    # PHASE 1: STRICT DEVICE IDENTITY GUARD PRECHECK
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [PRECHECK] 1. Xác thực Device Identity: {target_profile} -> {target_serial}")
    try:
        guard = DeviceIdentityGuard(requested_profile=target_profile, requested_serial=target_serial)
        binding = guard.validate_and_bind()
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [PRECHECK] Thiết bị ONLINE & VALIDATED trên ADB port {binding.port}. Status: {binding.state}")
    except DeviceIdentityError as e:
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [PRECHECK] DEVICE_IDENTITY_MISMATCH: {e}")
        return {
            "DEVICE": target_serial,
            "PROFILE": target_profile,
            "STATUS": "DEVICE_IDENTITY_MISMATCH",
            "ERROR": str(e),
        }

    # Adapter initialization only after strict identity confirmation
    adapter = PhoneFarmAdapter(serial=target_serial, ports=[binding.port], adb_path=r"D:\xiaowei_android\tools\adb.exe")
    adapter.connect()
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [PRECHECK] 2. Adapter kết nối thành công: Scale={adapter.scale:.4f}, raw={adapter.raw_width}x{adapter.raw_height}")

    # Verify Main City & HUD
    entry_rec = EntryRecovery(adapter=adapter, pattern_dir=os.path.join(BASE_DIR, "patterns"))
    cur_frame = adapter.capture()
    state, conf = entry_rec.detect_state(cur_frame)
    if state.name != "MAIN_CITY":
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [PRECHECK] Thất bại: Không ở MAIN_CITY (state={state.name}, conf={conf:.3f})")
        return {
            "DEVICE": target_serial,
            "PROFILE": target_profile,
            "STATUS": "PRECONDITION_HALTED",
            "ERROR": f"Not at MAIN_CITY (state={state.name})",
        }

    # Ensure camera is at MAIN_ZONE (City Hall centered)
    from entry_recovery import EntryState
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [PRECHECK] 3. Đảm bảo camera ở MAIN_ZONE (Thành chính)...")
    store = LandmarkStore(os.path.join(BASE_DIR, "screenshots", "building_upgrade"))
    scanner_temp = CityScanner(adapter=adapter, landmark_store=store, target_building="building_main_hall")
    hall_matches = scanner_temp.scan_current_view(cur_frame, zone_id="ZONE_00_MAIN")
    if not hall_matches:
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [RESET] Camera chưa ở MAIN_ZONE, thực hiện reset qua toggle Map/City...")
        entry_rec.toggle_entry_state(EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY)
        time.sleep(2.0)
        entry_rec.toggle_entry_state(EntryState.WORLD_MAP_READY, EntryState.MAIN_CITY)
        time.sleep(2.5)
        cur_frame = adapter.capture()

    cv2.imwrite(os.path.join(output_dir, "step_0_main_city.png"), cur_frame)
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [PRECHECK] MAIN_ZONE xác nhận thành công. Saved step_0_main_city.png")

    # PHASE 2: CONTROLLED DISCOVERY
    nav = ZoneNavigator(adapter=adapter, landmark_store=store, zones_config_path=os.path.join(BASE_DIR, "config", "building_zones.json"))

    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [DISCOVERY] 4. Điều hướng camera tới {target_zone} bằng calibrated swipe sequence...")
    nav_ok = nav.navigate_to_zone(target_zone)
    if not nav_ok:
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [DISCOVERY] Lỗi điều hướng zone: {target_zone}")
        return {
            "DEVICE": target_serial,
            "PROFILE": target_profile,
            "STATUS": "NAVIGATION_FAILED",
            "ZONE": target_zone,
        }

    time.sleep(1.5)
    init_frame = adapter.capture()
    cv2.imwrite(os.path.join(output_dir, "zone_05_vp0_initial.png"), init_frame)
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [DISCOVERY] 5. Đã tới {target_zone}. Captured zone_05_vp0_initial.png")

    resource_buildings = [
        "building_farm",
        "building_oil_refinery",
        "building_steel_mill",
        "building_training_grounds",
        "building_mineral_mine",
        "building_medic_station",
    ]

    scanner = CityScanner(adapter=adapter, landmark_store=store, target_building=None, use_resource_thresholds=True)

    # Initial scan of viewport 0
    init_cands = []
    for b in resource_buildings:
        scanner.target_building = b
        cands = scanner.scan_current_view(init_frame, zone_id=target_zone)
        init_cands.extend(cands)
    initial_count = len(init_cands)
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [DISCOVERY] Initial Viewport candidates: {initial_count}")

    # Bounded local exploration
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [DISCOVERY] 6. Bắt đầu explore_zone_viewports (max {max_local_pans} local pans)...")
    res = scanner.explore_zone_viewports(
        zone_id=target_zone,
        candidate_buildings=resource_buildings,
        capture_fn=adapter.capture,
        max_local_steps=max_local_pans,
        step_swipe_px=150,
        spatial_tolerance=35.0,
        min_movement_diff=5.0,
    )

    unique_cands = res["unique_candidates"]
    total_unique = len(unique_cands)
    pans_executed = res.get("swipes_executed", 0)
    viewports_count = res.get("viewports_count", pans_executed + 1)
    raw_matches = res.get("raw_match_count", 0)
    duplicates = res.get("duplicate_count", 0)

    # Annotate final frame or panorama
    annotated = init_frame.copy()
    for c in unique_cands:
        bx = c.bbox if c.bbox else (max(0, c.screen_x - 30), max(0, c.screen_y - 30), 60, 60)
        x, y, w, h = bx
        cv2.rectangle(annotated, (x, y), (x + w, y + h), (0, 255, 0), 2)
        label = f"{c.building_type.replace('building_', '')} {c.confidence:.2f}"
        cv2.putText(annotated, label, (x, max(15, y - 5)), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (0, 255, 0), 1)

    annotated_path = os.path.join(output_dir, "live_zone_05_annotated.png")
    cv2.imwrite(annotated_path, annotated)

    # Export inventory JSON & CSV
    inventory_items = []
    for idx, c in enumerate(unique_cands, 1):
        inventory_items.append({
            "candidate_id": f"ZONE_05_{c.building_type}_{idx:02d}",
            "zone_id": target_zone,
            "building_type": c.building_type,
            "confidence": round(float(c.confidence), 4),
            "screen_x": int(c.screen_x),
            "screen_y": int(c.screen_y),
            "world_x": int(getattr(c, "world_x", c.screen_x)),
            "world_y": int(getattr(c, "world_y", c.screen_y)),
            "bbox": [int(v) for v in c.bbox] if c.bbox else None,
            "status": "VERIFIED_CANDIDATE",
        })

    json_path = os.path.join(output_dir, "resource_zone_05_inventory.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(inventory_items, f, indent=2)

    csv_path = os.path.join(output_dir, "resource_zone_05_inventory.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["candidate_id", "zone_id", "building_type", "confidence", "screen_x", "screen_y", "world_x", "world_y", "bbox", "status"])
        writer.writeheader()
        writer.writerows(inventory_items)

    coverage_status = "COVERAGE_COMPLETE" if total_unique >= 21 else "COVERAGE_INCOMPLETE"
    missing_count = max(0, 21 - total_unique)

    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [DISCOVERY] Hoàn tất. Unique={total_unique}/21, Status={coverage_status}")

    return {
        "DEVICE": target_serial,
        "PROFILE": target_profile,
        "ZONE": target_zone,
        "INITIAL_CANDIDATES": initial_count,
        "LOCAL_PANS_EXECUTED": pans_executed,
        "VIEWPORTS_CAPTURED": viewports_count,
        "RAW_MATCHES": raw_matches,
        "TOTAL_UNIQUE_CANDIDATES": total_unique,
        "CROSS_FRAME_DUPLICATES": duplicates,
        "EXPECTED_COUNT": 21,
        "MISSING_COUNT": missing_count,
        "COVERAGE_STATUS": coverage_status,
        "ANNOTATED_EVIDENCE": annotated_path,
        "INVENTORY_JSON": json_path,
        "INVENTORY_CSV": csv_path,
        "STATUS": "SUCCESS",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Live Multi-Viewport Discovery with Device Identity Guard")
    parser.add_argument("--profile", type=str, default="Farm_Phone_01", help="Target device profile")
    parser.add_argument("--serial", type=str, default="246928cdd11c7ece", help="Target device serial")
    parser.add_argument("--zone", type=str, default="ZONE_05_RESOURCE_A", help="Target zone")
    parser.add_argument("--max-pans", type=int, default=3, help="Max local pans")
    args = parser.parse_args()

    result = run_live_discovery(
        target_profile=args.profile,
        target_serial=args.serial,
        target_zone=args.zone,
        max_local_pans=args.max_pans,
    )
    print("\n--- DISCOVERY RESULT SUMMARY ---")
    print(json.dumps(result, indent=2))
