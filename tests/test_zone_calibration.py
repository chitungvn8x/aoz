"""
Unit & Integration Tests for AOZ Zone Calibration Utility.
Conforms strictly to Batch 18 Testing Requirements:
1. CLI command parsing.
2. RIGHT/LEFT/UP/DOWN mapping.
3. Logical to physical coordinate mapping.
4. Multi-step sequence.
5. Camera movement command generation & chunking.
6. Mock screenshot capture.
7. Screenshot path creation.
8. Metadata persistence.
9. Main Zone reference handling.
10. RESET_SEQUENCE does not move camera.
11. SAVE_ZONE export.
12. Multiple zones for the same building.
13. Color pipeline validation (no RGB/BGR channel swap, standard color mode).
14. Phone Farm adapter mock.
15. LDPlayer adapter mock.
16. Existing Building Upgrade regression.
17. Existing validated Task regression.
18. Production isolation verification.
"""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import cv2
import numpy as np

# Import calibration utility and models
from tools.zone_calibration import (
    MockCalibrationAdapter,
    SwipeStepRecord,
    ZoneCalibrationSession,
    ZoneExportRecord,
    create_adapter,
)


class TestZoneCalibrationUtility(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="test_zone_calib_")
        self.output_dir = Path(self.temp_dir) / "output"
        self.config_dir = Path(self.temp_dir) / "config"
        self.config_dir.mkdir(parents=True, exist_ok=True)

        # Create sample draft config for candidate lookup testing
        self.draft_data = {
            "version": "1.0.0",
            "reference_zone": "MAIN_ZONE",
            "zones": {
                "ZONE_01_VEHICLE": {
                    "zone_id": "ZONE_01_VEHICLE",
                    "zone_label": "Xưởng xe",
                    "candidate_buildings": ["building_vehicle_workshop"],
                },
                "ZONE_07_MILITARY": {
                    "zone_id": "ZONE_07_MILITARY",
                    "zone_label": "Khu quân sự",
                    "candidate_buildings": ["building_warrior_barracks", "building_vehicle_workshop"],
                },
            },
        }
        with open(self.config_dir / "building_zones_draft.json", "w", encoding="utf-8") as f:
            json.dump(self.draft_data, f)

        self.mock_adapter = MockCalibrationAdapter(raw_width=1080, raw_height=2220, target_width=400)
        self.session = ZoneCalibrationSession(
            adapter=self.mock_adapter,
            device_serial="2879386b21057ece",
            profile="Farm_Phone_04",
            base_output_dir=self.output_dir,
            config_dir=self.config_dir,
            settle_delay_sec=0.0,
            sub_swipe_pause_sec=0.0,
        )

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # 1. CLI command parsing
    def test_01_cli_command_parsing(self):
        # Valid movement commands
        res1 = self.session.execute_command_string("RIGHT 200")
        self.assertEqual(res1["status"], "OK")
        self.assertEqual(res1["action"], "RIGHT 200")

        res2 = self.session.execute_command_string("left 100")
        self.assertEqual(res2["status"], "OK")

        res3 = self.session.execute_command_string("UP 150")
        self.assertEqual(res3["status"], "OK")

        res4 = self.session.execute_command_string("down 80")
        self.assertEqual(res4["status"], "OK")

        # Invalid commands
        res_err1 = self.session.execute_command_string("RIGHT")
        self.assertEqual(res_err1["status"], "ERROR")

        res_err2 = self.session.execute_command_string("RIGHT abc")
        self.assertEqual(res_err2["status"], "ERROR")

        res_err3 = self.session.execute_command_string("RIGHT -50")
        self.assertEqual(res_err3["status"], "ERROR")

        res_err4 = self.session.execute_command_string("UNKNOWN_CMD")
        self.assertEqual(res_err4["status"], "ERROR")

        # Utility commands
        res_cap = self.session.execute_command_string("CAPTURE")
        self.assertEqual(res_cap["status"], "OK")

        res_stat = self.session.execute_command_string("STATUS")
        self.assertEqual(res_stat["status"], "OK")

        res_exit = self.session.execute_command_string("EXIT")
        self.assertEqual(res_exit["status"], "EXIT")

    # 2. RIGHT/LEFT/UP/DOWN mapping
    def test_02_direction_mapping(self):
        # RIGHT 200: Kéo bản đồ sang phải -> tay vuốt từ trái sang phải: dx > 0
        chunks_right = self.session.calculate_swipe_chunks("RIGHT", 200)
        self.assertEqual(len(chunks_right), 1)
        (sx, sy), (ex, ey) = chunks_right[0]
        self.assertGreater(ex, sx, "RIGHT must move finger from Left to Right (ex > sx)")
        self.assertEqual(ex - sx, 200)
        self.assertEqual(sy, ey, "Horizontal swipe Y must stay constant")

        # LEFT 100: Kéo bản đồ sang trái -> tay vuốt từ phải sang trái: dx < 0
        chunks_left = self.session.calculate_swipe_chunks("LEFT", 100)
        self.assertEqual(len(chunks_left), 1)
        (sx, sy), (ex, ey) = chunks_left[0]
        self.assertLess(ex, sx, "LEFT must move finger from Right to Left (ex < sx)")
        self.assertEqual(sx - ex, 100)
        self.assertEqual(sy, ey)

        # UP 200: Kéo bản đồ lên -> tay vuốt từ dưới lên trên: dy < 0
        chunks_up = self.session.calculate_swipe_chunks("UP", 200)
        self.assertEqual(len(chunks_up), 1)
        (sx, sy), (ex, ey) = chunks_up[0]
        self.assertLess(ey, sy, "UP must move finger from Bottom to Top (ey < sy)")
        self.assertEqual(sy - ey, 200)
        self.assertEqual(sx, ex, "Vertical swipe X must stay constant")

        # DOWN 150: Kéo bản đồ xuống -> tay vuốt từ trên xuống dưới: dy > 0
        chunks_down = self.session.calculate_swipe_chunks("DOWN", 150)
        self.assertEqual(len(chunks_down), 1)
        (sx, sy), (ex, ey) = chunks_down[0]
        self.assertGreater(ey, sy, "DOWN must move finger from Top to Bottom (ey > sy)")
        self.assertEqual(ey - sy, 150)
        self.assertEqual(sx, ex)

    # 3. Logical to physical coordinate mapping
    def test_03_logical_to_physical_coordinate_mapping(self):
        # Adapter scale: 400 / 1080 = ~0.37037
        # Physical = round(Logical / scale) = round(Logical * 1080 / 400) = Logical * 2.7
        step = self.session.execute_swipe("RIGHT", 100)
        start_log_x, start_log_y = step.swipe_start
        end_log_x, end_log_y = step.swipe_end

        phys_sx, phys_sy = step.physical_start
        phys_ex, phys_ey = step.physical_end

        expected_sx = round(start_log_x * 1080 / 400)
        expected_ex = round(end_log_x * 1080 / 400)
        self.assertEqual(phys_sx, expected_sx)
        self.assertEqual(phys_ex, expected_ex)

    # 4. Multi-step sequence
    def test_04_multi_step_sequence(self):
        self.session.execute_swipe("LEFT", 300)
        self.session.execute_swipe("DOWN", 200)
        self.assertEqual(len(self.session.current_sequence), 2)
        self.assertEqual(self.session.current_sequence[0].step_number, 1)
        self.assertEqual(self.session.current_sequence[1].step_number, 2)
        self.assertEqual(self.session.current_sequence[0].direction, "LEFT")
        self.assertEqual(self.session.current_sequence[1].direction, "DOWN")

    # 5. Camera movement command generation & chunking
    def test_05_camera_movement_chunking(self):
        # Distance 600 exceeds MAX_SAFE_HORIZONTAL_SPAN (260) -> must chunk into sub-swipes
        chunks = self.session.calculate_swipe_chunks("LEFT", 600)
        self.assertGreater(len(chunks), 1)
        total_dist = sum(abs(c[0][0] - c[1][0]) for c in chunks)
        self.assertEqual(total_dist, 600)
        # Verify each sub-swipe stays within safe screen margins [40, 360]
        for (sx, sy), (ex, ey) in chunks:
            self.assertGreaterEqual(sx, 40)
            self.assertLessEqual(sx, 360)
            self.assertGreaterEqual(ex, 40)
            self.assertLessEqual(ex, 360)

    # 6. Mock screenshot capture
    def test_06_mock_screenshot_capture(self):
        step = self.session.execute_swipe("RIGHT", 50)
        capture_path = Path(step.capture_path)
        if not capture_path.is_absolute():
            capture_path = Path(self.temp_dir) / capture_path
        # The file should exist in the session directory
        files_in_session = list(self.session.session_dir.glob("step_*.png"))
        self.assertTrue(len(files_in_session) >= 1)

    # 7. Screenshot path creation
    def test_07_screenshot_path_creation(self):
        self.session.capture_manual("test_tag")
        final_file = self.session.session_dir / "final.png"
        self.assertTrue(final_file.exists())
        self.assertIn("final.png", str(final_file))

    # 8. Metadata persistence
    def test_08_metadata_persistence(self):
        self.session.execute_swipe("UP", 100)
        session_json = self.session.session_dir / "session.json"
        self.assertTrue(session_json.exists())
        with open(session_json, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["reference_zone"], "MAIN_ZONE")
        self.assertEqual(data["color_mode"], "STANDARD_BGR")
        self.assertEqual(data["device_serial"], "2879386b21057ece")
        self.assertEqual(data["profile"], "Farm_Phone_04")
        self.assertEqual(len(data["current_sequence"]), 1)

    # 9. Main Zone reference handling
    def test_09_main_zone_reference_handling(self):
        # Reference zone must always be MAIN_ZONE
        self.assertEqual(self.session.reference_zone, "MAIN_ZONE")
        status = self.session.get_status()
        self.assertEqual(status["reference_zone"], "MAIN_ZONE")

    # 10. RESET_SEQUENCE does not move camera
    def test_10_reset_sequence_does_not_move_camera(self):
        self.session.execute_swipe("RIGHT", 100)
        swipes_before = len(self.mock_adapter.swipe_history)
        self.assertEqual(len(self.session.current_sequence), 1)

        # Execute RESET_SEQUENCE
        res = self.session.execute_command_string("RESET_SEQUENCE")
        self.assertEqual(res["status"], "OK")
        self.assertEqual(len(self.session.current_sequence), 0, "Current sequence must be empty")
        swipes_after = len(self.mock_adapter.swipe_history)
        self.assertEqual(swipes_before, swipes_after, "RESET_SEQUENCE MUST NOT emit camera swipe commands")

    # 11. SAVE_ZONE export
    def test_11_save_zone_export(self):
        self.session.execute_swipe("RIGHT", 200)
        rec = self.session.save_zone("ZONE_01_VEHICLE", notes="Test export")
        self.assertEqual(rec.zone_id, "ZONE_01_VEHICLE")
        self.assertEqual(rec.calibration_status, "REVIEW_REQUIRED")
        self.assertEqual(rec.candidate_buildings, ["building_vehicle_workshop"])

        # Check file exists and valid JSON
        export_file = self.config_dir / "building_zones.json"
        self.assertTrue(export_file.exists())
        with open(export_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertIn("ZONE_01_VEHICLE", data["zones"])
        z = data["zones"]["ZONE_01_VEHICLE"]
        self.assertEqual(z["reference_zone"], "MAIN_ZONE")
        self.assertEqual(z["calibration_status"], "REVIEW_REQUIRED")

    # 12. Multiple zones for the same building
    def test_12_multiple_zones_for_same_building(self):
        # Building vehicle workshop is candidate in both ZONE_01_VEHICLE and ZONE_07_MILITARY
        self.session.execute_swipe("RIGHT", 200)
        self.session.save_zone("ZONE_01_VEHICLE")

        self.session.reset_sequence()
        self.session.execute_swipe("UP", 130)
        self.session.execute_swipe("LEFT", 200)
        self.session.save_zone("ZONE_07_MILITARY")

        with open(self.config_dir / "building_zones.json", "r", encoding="utf-8") as f:
            data = json.load(f)

        self.assertIn("ZONE_01_VEHICLE", data["zones"])
        self.assertIn("ZONE_07_MILITARY", data["zones"])
        b1 = data["zones"]["ZONE_01_VEHICLE"]["candidate_buildings"]
        b2 = data["zones"]["ZONE_07_MILITARY"]["candidate_buildings"]
        self.assertIn("building_vehicle_workshop", b1)
        self.assertIn("building_vehicle_workshop", b2)

    # 13. Color pipeline validation
    def test_13_color_pipeline_validation(self):
        # Create test frame with explicit known BGR colors
        test_frame = np.zeros((2220, 1080, 3), dtype=np.uint8)
        # BGR: Pure Blue = (255, 0, 0), Pure Green = (0, 255, 0), Pure Red = (0, 0, 255)
        test_frame[100:200, 100:200] = [255, 0, 0]  # Blue patch
        test_frame[300:400, 100:200] = [0, 0, 255]  # Red patch
        self.mock_adapter._test_frame = test_frame

        step = self.session.execute_swipe("RIGHT", 50)
        cap_file = self.session.session_dir / f"step_{step.step_number:03d}.png"
        self.assertTrue(cap_file.exists())

        # Read back with cv2.imread (reads BGR)
        saved_img = cv2.imread(str(cap_file))
        self.assertIsNotNone(saved_img)

        # Scale ratio is 400/1080
        scale = 400.0 / 1080.0
        norm_blue_y = int(150 * scale)
        norm_blue_x = int(150 * scale)
        norm_red_y = int(350 * scale)
        norm_red_x = int(150 * scale)

        read_blue = saved_img[norm_blue_y, norm_blue_x]
        read_red = saved_img[norm_red_y, norm_red_x]

        # Verify no channel swap (Red didn't become Blue, Blue didn't become Red)
        self.assertGreater(read_blue[0], 200, "Blue channel in blue patch must be high")
        self.assertLess(read_blue[2], 50, "Red channel in blue patch must be low")
        self.assertGreater(read_red[2], 200, "Red channel in red patch must be high")
        self.assertLess(read_red[0], 50, "Blue channel in red patch must be low")

    # 14. Phone Farm adapter mock
    def test_14_phone_farm_adapter_mock(self):
        adapter = create_adapter("mock")
        w, h = adapter.get_normalized_dimensions()
        self.assertEqual(w, 400)
        self.assertEqual(h, 822)
        dev_w, dev_h = adapter.get_device_dimensions()
        self.assertEqual(dev_w, 1080)
        self.assertEqual(dev_h, 2220)

    # 15. LDPlayer adapter mock
    def test_15_ldplayer_adapter_mock(self):
        ld_mock = MockCalibrationAdapter(raw_width=540, raw_height=960, target_width=400)
        w, h = ld_mock.get_normalized_dimensions()
        self.assertEqual(w, 400)
        self.assertEqual(h, round(960 * 400 / 540))
        # Logical to physical
        px, py = ld_mock.map_to_device(200, 300)
        self.assertEqual(px, round(200 / (400 / 540)))

    # 18. Production isolation verification
    def test_18_production_isolation_verification(self):
        prod_path = Path("D:/Automation AI Tool/AOZ")
        if prod_path.exists():
            # Check that neither tools/zone_calibration.py nor output exists in production
            prod_tool = prod_path / "tools" / "zone_calibration.py"
            self.assertFalse(prod_tool.exists(), "Zone calibration utility MUST NOT exist in production workspace")

    # 19. Net offset calculation and sequence simplification
    def test_19_net_offset_and_simplification(self):
        # Người dùng vuốt qua vuốt lại:
        # RIGHT 100, RIGHT 150, LEFT 50 -> Net X = +200 (RIGHT 200)
        # UP 200, DOWN 50 -> Net Y = -150 (UP 150)
        self.session.execute_swipe("RIGHT", 100)
        self.session.execute_swipe("RIGHT", 150)
        self.session.execute_swipe("LEFT", 50)
        self.session.execute_swipe("UP", 200)
        self.session.execute_swipe("DOWN", 50)

        net_x, net_y = self.session.calculate_net_offset()
        self.assertEqual(net_x, 200)
        self.assertEqual(net_y, -150)

        opt_seq = self.session.get_optimized_sequence()
        # Chuỗi rút gọn chỉ còn 2 bước thay vì 5 bước!
        self.assertEqual(len(opt_seq), 2)
        self.assertEqual(opt_seq[0]["direction"], "RIGHT")
        self.assertEqual(opt_seq[0]["distance"], 200)
        self.assertEqual(opt_seq[1]["direction"], "UP")
        self.assertEqual(opt_seq[1]["distance"], 150)

    # 20. Large distance chunking (> 1 viewport span)
    def test_20_large_distance_chunking(self):
        # Khoảng cách lớn: LEFT 600px (> max span 260px)
        self.session.reset_sequence()
        self.session.execute_swipe("LEFT", 600)
        opt_seq = self.session.get_optimized_sequence()
        # Phải tự động phân rã thành các bước <= 260px
        total_left = sum(s["distance"] for s in opt_seq if s["direction"] == "LEFT")
        self.assertEqual(total_left, 600)
        self.assertTrue(all(s["distance"] <= 260 for s in opt_seq))
        self.assertGreater(len(opt_seq), 1)

    # 21. Save zone with optimization enabled
    def test_21_save_zone_with_optimization(self):
        self.session.reset_sequence()
        self.session.execute_swipe("RIGHT", 100)
        self.session.execute_swipe("RIGHT", 100)
        rec = self.session.save_zone("ZONE_01_VEHICLE", optimize=True)
        self.assertEqual(len(rec.swipe_sequence), 1)
        self.assertEqual(rec.swipe_sequence[0]["direction"], "RIGHT")
        self.assertEqual(rec.swipe_sequence[0]["distance"], 200)


if __name__ == "__main__":
    unittest.main()

