"""
AOZ Zone Calibration Utility (Developer Tool)
==============================================
Tien ich tam thoi dung de hieu chinh vi tri cac cong trinh trong Main City
cua game AOZ bang cach dieu khien thiet bi swipe camera theo khoang cach
logical pixel tu goc MAIN_ZONE va chup screenshot kiem tra.

QUY TAC COT LOI:
- KHONG phai AOZ runtime task. KHONG tich hop vao Desktop App.
- Toa do va khoang cach deu la LOGICAL PIXELS tham chieu viewport width=400.
- Huong RIGHT nghia la keo ban do sang phai (ngon tay vuot tu Trai sang Phai).
- Huong LEFT nghia la keo ban do sang trai (ngon tay vuot tu Phai sang Trai).
- Huong UP nghia la keo ban do len tren (ngon tay vuot tu Duoi len Tren).
- Huong DOWN nghia la keo ban do xuong duoi (ngon tay vuot tu Tren xuong Duoi).
- MAIN_ZONE la diem goc bat bien cho tat ca cac Zone.
- RESET_SEQUENCE chi xoa sequence ghi nhan, KHONG swipe nguoc hoac di chuyen camera.
- Ket qua xuat ra:
  * Screenshots & session metadata: zone_calibration_output/session_YYYYMMDD_HHMMSS/
  * Zone config export: config/building_zones.json (status: DRAFT hoac REVIEW_REQUIRED)
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import cv2
import numpy as np

# Cho phep import cac adapter o thu muc goc cua TASK_WORKSPACE
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

try:
    from device_adapter import DeviceAdapter
except ImportError:
    DeviceAdapter = Any  # type: ignore

logger = logging.getLogger("ZoneCalibration")


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------

@dataclass
class SwipeSubAction:
    start_logical: Tuple[int, int]
    end_logical: Tuple[int, int]
    start_physical: Tuple[int, int]
    end_physical: Tuple[int, int]
    duration_ms: int


@dataclass
class SwipeStepRecord:
    step_number: int
    direction: str
    distance: int
    swipe_start: Tuple[int, int]
    swipe_end: Tuple[int, int]
    physical_start: Tuple[int, int]
    physical_end: Tuple[int, int]
    sub_swipes: List[Dict[str, Any]]
    capture_path: str
    timestamp: str
    logical_coordinate_space: str = "LOGICAL_INTEGER_PIXELS"
    physical_coordinate_space: str = "PHYSICAL_DEVICE_PIXELS"
    color_mode: str = "STANDARD_BGR"
    reference_zone: str = "MAIN_ZONE"


@dataclass
class ZoneExportRecord:
    zone_id: str
    zone_label: str
    reference_zone: str
    swipe_sequence: List[Dict[str, Any]]
    candidate_buildings: List[str]
    calibration_status: str
    viewport_reference: Dict[str, int]
    screenshot_paths: List[str]
    notes: str
    created_at: str


# ---------------------------------------------------------------------------
# Mock Adapter for Offline Testing
# ---------------------------------------------------------------------------

class MockCalibrationAdapter:
    """Mock Adapter cho offline tests va dry-run ma khong can thiet bi that."""

    def __init__(self, raw_width: int = 1080, raw_height: int = 2220, target_width: int = 400):
        self.raw_width = raw_width
        self.raw_height = raw_height
        self.target_width = target_width
        self.scale = target_width / float(raw_width)
        self.norm_height = round(raw_height * self.scale)
        self.connected = False
        self.swipe_history: List[Tuple[int, int, int, int, int]] = []
        self.click_history: List[Tuple[int, int]] = []
        self._test_frame: Optional[np.ndarray] = None

    def connect(self) -> None:
        self.connected = True

    def get_scale(self) -> float:
        return self.scale

    def get_normalized_dimensions(self) -> Tuple[int, int]:
        return (self.target_width, self.norm_height)

    def get_device_dimensions(self) -> Tuple[int, int]:
        return (self.raw_width, self.raw_height)

    def map_to_device(self, norm_x: int, norm_y: int) -> Tuple[int, int]:
        return round(norm_x / self.scale), round(norm_y / self.scale)

    def map_to_normalized(self, dev_x: int, dev_y: int) -> Tuple[int, int]:
        return round(dev_x * self.scale), round(dev_y * self.scale)

    def capture_raw(self) -> np.ndarray:
        if self._test_frame is not None:
            return self._test_frame
        # Tao mock BGR frame co mau sac tieu chuan
        img = np.zeros((self.raw_height, self.raw_width, 3), dtype=np.uint8)
        # Ve marker de kiem tra mau BGR (Red circle BGR=(0, 0, 255), Green=(0, 255, 0), Blue=(255, 0, 0))
        cv2.circle(img, (self.raw_width // 2, self.raw_height // 2), 100, (0, 128, 255), -1)
        return img

    def capture(self) -> np.ndarray:
        raw = self.capture_raw()
        return cv2.resize(raw, (self.target_width, self.norm_height), interpolation=cv2.INTER_AREA)

    def swipe(self, norm_x1: int, norm_y1: int, norm_x2: int, norm_y2: int, duration_ms: int = 500) -> None:
        self.swipe_history.append((norm_x1, norm_y1, norm_x2, norm_y2, duration_ms))

    def click(self, norm_x: int, norm_y: int) -> None:
        self.click_history.append((norm_x, norm_y))

    def send_key(self, key: str) -> None:
        pass

    def android_keyevent(self, keycode: int) -> None:
        pass

    def input_text(self, text: str) -> None:
        pass


# ---------------------------------------------------------------------------
# Calibration Session Core Engine
# ---------------------------------------------------------------------------

class ZoneCalibrationSession:
    """
    Quan ly toan bo vong doi phien hieu chinh Zone:
    - Dieu khien adapter thuc hien swipe theo logic keo ban do.
    - Chup va luu screenshot lossless BGR.
    - Ghi nhan session metadata va sequence.
    - Export cau hinh vao building_zones.json.
    """

    MAX_SAFE_HORIZONTAL_SPAN = 260
    SAFE_MARGIN_X = 50
    SAFE_MARGIN_TOP = 120
    SAFE_MARGIN_BOTTOM = 140

    def __init__(
        self,
        adapter: Any,
        device_serial: str = "UNKNOWN_DEVICE",
        profile: str = "UNKNOWN_PROFILE",
        base_output_dir: Optional[Union[str, Path]] = None,
        config_dir: Optional[Union[str, Path]] = None,
        settle_delay_sec: float = 1.2,
        sub_swipe_pause_sec: float = 0.35,
    ):
        self.adapter = adapter
        self.device_serial = str(device_serial)
        self.profile = str(profile)
        self.reference_zone = "MAIN_ZONE"
        self.settle_delay_sec = max(0.0, settle_delay_sec)
        self.sub_swipe_pause_sec = max(0.0, sub_swipe_pause_sec)

        # Thiet lap thu muc output
        base_out = Path(base_output_dir or (BASE_DIR / "zone_calibration_output"))
        self.base_output_dir = base_out
        self.timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        self.session_id = f"session_{self.timestamp_str}"
        self.session_dir = self.base_output_dir / self.session_id
        self.session_dir.mkdir(parents=True, exist_ok=True)

        # Thiet lap duong dan config
        cfg_dir = Path(config_dir or (BASE_DIR / "config"))
        cfg_dir.mkdir(parents=True, exist_ok=True)
        self.config_dir = cfg_dir
        self.draft_config_path = self.config_dir / "building_zones_draft.json"
        self.export_config_path = self.config_dir / "building_zones.json"

        # State noi bo
        self.step_counter = 0
        self.current_sequence: List[SwipeStepRecord] = []
        self.history: List[Dict[str, Any]] = []
        self.screenshots: List[str] = []

        # Load draft config neu co de tra cuu candidate buildings
        self.draft_cache: Dict[str, Any] = self._load_draft_config()

        # Doc thong so viewport tu adapter
        self.viewport_w, self.viewport_h = self.adapter.get_normalized_dimensions()
        try:
            self.physical_w, self.physical_h = self.adapter.get_device_dimensions()
        except Exception:
            self.physical_w, self.physical_h = (1080, 2220)

    def _load_draft_config(self) -> Dict[str, Any]:
        if self.draft_config_path.exists():
            try:
                with open(self.draft_config_path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.warning(f"Khong the doc file draft config: {e}")
        return {}

    def calculate_swipe_chunks(self, direction: str, distance: int) -> List[Tuple[Tuple[int, int], Tuple[int, int]]]:
        """
        Tinh toan cac vector vuot (start, end) phu hop voi viewport logical (400xH).
        Chia nho swipe neu distance vuot qua bien an toan de tranh vuot cham bien HUD.

        Huong vuot (Finger motion):
        - RIGHT dist: Keo ban do sang phai -> Tay vuot tu Trai qua Phai (dx > 0)
        - LEFT dist : Keo ban do sang trai -> Tay vuot tu Phai qua Trai (dx < 0)
        - UP dist   : Keo ban do len tren  -> Tay vuot tu Duoi len Tren (dy < 0)
        - DOWN dist : Keo ban do xuong duoi-> Tay vuot tu Tren xuong Duoi (dy > 0)
        """
        direction = direction.upper().strip()
        if distance <= 0:
            raise ValueError("Khoang cach distance phai la so nguyen duong > 0")

        center_x = self.viewport_w // 2
        safe_top = self.SAFE_MARGIN_TOP
        safe_bottom = self.viewport_h - self.SAFE_MARGIN_BOTTOM
        center_y = (safe_top + safe_bottom) // 2
        max_safe_v = max(100, safe_bottom - safe_top - 60)

        chunks: List[Tuple[Tuple[int, int], Tuple[int, int]]] = []

        if direction in ("RIGHT", "LEFT"):
            max_span = self.MAX_SAFE_HORIZONTAL_SPAN
            rem = distance
            while rem > 0:
                span = min(rem, max_span)
                rem -= span
                half_span = span // 2
                if direction == "RIGHT":
                    # Tay vuot tu Trai sang Phai
                    sx = center_x - half_span
                    ex = center_x + (span - half_span)
                else:
                    # Tay vuot tu Phai sang Trai
                    sx = center_x + half_span
                    ex = center_x - (span - half_span)
                chunks.append(((sx, center_y), (ex, center_y)))

        elif direction in ("UP", "DOWN"):
            max_span = max_safe_v
            rem = distance
            while rem > 0:
                span = min(rem, max_span)
                rem -= span
                half_span = span // 2
                if direction == "UP":
                    # Keo ban do len tren -> Tay vuot tu Duoi len Tren
                    sy = center_y + half_span
                    ey = center_y - (span - half_span)
                else:
                    # Keo ban do xuong duoi -> Tay vuot tu Tren xuong Duoi
                    sy = center_y - half_span
                    ey = center_y + (span - half_span)
                chunks.append(((center_x, sy), (center_x, ey)))

        else:
            raise ValueError(f"Huong khong hop le: {direction}. Chi chap nhan RIGHT, LEFT, UP, DOWN")

        return chunks

    def execute_swipe(self, direction: str, distance: int) -> SwipeStepRecord:
        """
        Thuc thi swipe, cho camera on dinh, chup screenshot va ghi nhan metadata.
        """
        direction = direction.upper().strip()
        chunks = self.calculate_swipe_chunks(direction, distance)
        sub_swipes_data: List[Dict[str, Any]] = []

        overall_start = chunks[0][0]
        overall_end = chunks[-1][1]

        logger.info(
            f"[ZoneCalibration] Di chuyen {direction} {distance}px (tong cong {len(chunks)} sub-swipes)..."
        )

        for i, (start_pt, end_pt) in enumerate(chunks):
            # Quy doi sang physical
            try:
                px1, py1 = self.adapter.map_to_device(start_pt[0], start_pt[1])
                px2, py2 = self.adapter.map_to_device(end_pt[0], end_pt[1])
            except Exception:
                px1, py1 = start_pt
                px2, py2 = end_pt

            # Thuc hien swipe qua adapter
            duration_ms = 480
            self.adapter.swipe(start_pt[0], start_pt[1], end_pt[0], end_pt[1], duration_ms=duration_ms)

            sub_swipes_data.append({
                "sub_index": i + 1,
                "start_logical": list(start_pt),
                "end_logical": list(end_pt),
                "start_physical": [px1, py1],
                "end_physical": [px2, py2],
                "duration_ms": duration_ms,
            })

            if len(chunks) > 1 and i < len(chunks) - 1:
                if self.sub_swipe_pause_sec > 0:
                    time.sleep(self.sub_swipe_pause_sec)

        # Cho camera on dinh sau khi chuoi swipe ket thuc
        if self.settle_delay_sec > 0:
            time.sleep(self.settle_delay_sec)

        # Tang buoc va chup screenshot
        self.step_counter += 1
        capture_rel_path = self._capture_and_save_frame(f"step_{self.step_counter:03d}.png")

        try:
            phys_s = list(self.adapter.map_to_device(overall_start[0], overall_start[1]))
            phys_e = list(self.adapter.map_to_device(overall_end[0], overall_end[1]))
        except Exception:
            phys_s = list(overall_start)
            phys_e = list(overall_end)

        record = SwipeStepRecord(
            step_number=self.step_counter,
            direction=direction,
            distance=distance,
            swipe_start=overall_start,
            swipe_end=overall_end,
            physical_start=tuple(phys_s),  # type: ignore
            physical_end=tuple(phys_e),    # type: ignore
            sub_swipes=sub_swipes_data,
            capture_path=capture_rel_path,
            timestamp=datetime.now(timezone.utc).isoformat(),
            color_mode="STANDARD_BGR",
            reference_zone=self.reference_zone,
        )

        self.current_sequence.append(record)
        self.history.append({
            "action": f"{direction} {distance}",
            "step": self.step_counter,
            "capture": capture_rel_path,
            "timestamp": record.timestamp,
        })

        self._save_session_metadata()
        return record

    def capture_manual(self, tag: str = "manual") -> str:
        """
        Chup screenshot vi tri hien tai ma khong di chuyen camera.
        """
        if self.settle_delay_sec > 0:
            time.sleep(self.settle_delay_sec)

        self.step_counter += 1
        filename = f"step_{self.step_counter:03d}_{tag}.png"
        capture_rel_path = self._capture_and_save_frame(filename)

        self.history.append({
            "action": f"CAPTURE ({tag})",
            "step": self.step_counter,
            "capture": capture_rel_path,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })

        self._save_session_metadata()
        return capture_rel_path

    def _capture_and_save_frame(self, filename: str) -> str:
        """
        Goi adapter.capture() de lay anh BGR tieu chuan va luu lossless PNG.
        Dam bao KHONG bi dao kenh RGB/BGR, khong bi am xanh.
        """
        frame = self.adapter.capture()
        if frame is None or not isinstance(frame, np.ndarray):
            raise RuntimeError("Adapter capture() tra ve frame khong hop le")

        file_path = self.session_dir / filename
        # cv2.imwrite luu frame BGR tieu chuan thanh PNG chuan
        success = cv2.imwrite(str(file_path), frame)
        if not success:
            raise IOError(f"Khong the luu screenshot tai: {file_path}")

        # Luon cap nhat file final.png
        final_path = self.session_dir / "final.png"
        cv2.imwrite(str(final_path), frame)

        rel_path = str(file_path.relative_to(BASE_DIR)) if file_path.is_relative_to(BASE_DIR) else str(file_path)
        self.screenshots.append(rel_path)
        return rel_path

    def reset_sequence(self) -> None:
        """
        Xoa chuoi thao tac hien tai khoi bo nho.
        LUU Y QUAN TRONG: Khong swipe nguoc camera! Nguoi dung phai tu reset game ve MAIN_ZONE.
        """
        cleared_count = len(self.current_sequence)
        self.current_sequence = []
        self.history.append({
            "action": "RESET_SEQUENCE",
            "cleared_steps": cleared_count,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        self._save_session_metadata()
        logger.info(f"[ZoneCalibration] Da xoa sequence ({cleared_count} buoc).")

    def calculate_net_offset(self) -> Tuple[int, int]:
        """
        Tinh tong do lech rong (net offset) tu MAIN_ZONE theo 2 truc:
        net_x > 0: lech sang phai (RIGHT), net_x < 0: lech sang trai (LEFT)
        net_y > 0: lech xuong duoi (DOWN),  net_y < 0: lech len tren (UP)
        """
        net_x = 0
        net_y = 0
        for s in self.current_sequence:
            d = s.direction.upper()
            dist = s.distance
            if d == "RIGHT":
                net_x += dist
            elif d == "LEFT":
                net_x -= dist
            elif d == "DOWN":
                net_y += dist
            elif d == "UP":
                net_y -= dist
        return net_x, net_y

    def get_optimized_sequence(self) -> List[Dict[str, Any]]:
        """
        Rut gon toan bo cac buoc keo qua keo lai thanh chuoi swipe toi uu nhat:
        1. Tinh tong vector do lech rong (net_x, net_y) tu MAIN_ZONE.
        2. Neu |net_x| hoac |net_y| vuot qua kich thuoc 1 man hinh (an toan max_span),
           tu dong chia nho thanh cac buoc vuot hop ly.
        3. Triet tieu hoan toan cac thao tac du thua nguoc chieu.
        """
        net_x, net_y = self.calculate_net_offset()
        optimized: List[Dict[str, Any]] = []
        step_idx = 1

        # Xu ly truc X (Kéo sang phải / trái)
        if net_x != 0:
            dir_x = "RIGHT" if net_x > 0 else "LEFT"
            rem_x = abs(net_x)
            max_span_x = self.MAX_SAFE_HORIZONTAL_SPAN
            while rem_x > 0:
                span = min(rem_x, max_span_x)
                rem_x -= span
                optimized.append({
                    "step": step_idx,
                    "direction": dir_x,
                    "distance": span,
                    "description": f"Keo ban do sang {'phai' if dir_x == 'RIGHT' else 'trai'} {span} logical pixels",
                })
                step_idx += 1

        # Xu ly truc Y (Kéo lên trên / xuống dưới)
        if net_y != 0:
            dir_y = "DOWN" if net_y > 0 else "UP"
            rem_y = abs(net_y)
            safe_top = self.SAFE_MARGIN_TOP
            safe_bottom = self.viewport_h - self.SAFE_MARGIN_BOTTOM
            max_span_y = max(100, safe_bottom - safe_top - 60)
            while rem_y > 0:
                span = min(rem_y, max_span_y)
                rem_y -= span
                optimized.append({
                    "step": step_idx,
                    "direction": dir_y,
                    "distance": span,
                    "description": f"Keo ban do {'xuong duoi' if dir_y == 'DOWN' else 'len tren'} {span} logical pixels",
                })
                step_idx += 1

        return optimized

    def save_zone(self, zone_name: str, notes: str = "", optimize: bool = True) -> ZoneExportRecord:
        """
        Luu sequence vao config/building_zones.json.
        Neu optimize=True (mac dinh), tu dong rut gon cac buoc keo qua keo lai va chia nho neu > 1 man hinh.
        """
        zone_id = zone_name.strip().upper()
        if not zone_id.startswith("ZONE_"):
            zone_id = f"ZONE_{zone_id}"

        # Tim thong tin ung vien tu draft config neu co
        candidate_buildings: List[str] = []
        zone_label = zone_name.strip()
        draft_zones = self.draft_cache.get("zones", {})
        if zone_id in draft_zones:
            dz = draft_zones[zone_id]
            candidate_buildings = dz.get("candidate_buildings", [])
            zone_label = dz.get("zone_label", zone_label)

        # Chon chuoi toi uu neu optimize=True, hoac luu chuoi tho
        if optimize and len(self.current_sequence) > 0:
            seq_dicts = self.get_optimized_sequence()
        else:
            seq_dicts = []
            for step in self.current_sequence:
                seq_dicts.append({
                    "step": step.step_number,
                    "direction": step.direction,
                    "distance": step.distance,
                    "swipe_start": list(step.swipe_start),
                    "swipe_end": list(step.swipe_end),
                    "capture_path": step.capture_path,
                })

        latest_screenshot = self.current_sequence[-1].capture_path if self.current_sequence else ""
        screenshot_list = [latest_screenshot] if latest_screenshot else []

        record = ZoneExportRecord(
            zone_id=zone_id,
            zone_label=zone_label,
            reference_zone=self.reference_zone,
            swipe_sequence=seq_dicts,
            candidate_buildings=candidate_buildings,
            calibration_status="REVIEW_REQUIRED",
            viewport_reference={
                "logical_width": self.viewport_w,
                "logical_height": self.viewport_h,
            },
            screenshot_paths=screenshot_list,
            notes=notes or f"Calibrated via session {self.session_id} (optimized={optimize})",
            created_at=datetime.now(timezone.utc).isoformat(),
        )

        # Luu hoac cap nhat file building_zones.json
        self._update_building_zones_json(record)

        self.history.append({
            "action": f"SAVE_ZONE {zone_id}",
            "status": "REVIEW_REQUIRED",
            "steps": len(seq_dicts),
            "optimized": optimize,
            "timestamp": record.created_at,
        })
        self._save_session_metadata()
        return record

    def _update_building_zones_json(self, record: ZoneExportRecord) -> None:
        """Cap nhat an toan file config/building_zones.json ma khong de ghi de mat du lieu khac."""
        existing_data: Dict[str, Any] = {
            "version": "1.0.0",
            "reference_zone": "MAIN_ZONE",
            "viewport_reference": {
                "logical_width": self.viewport_w,
                "logical_height": self.viewport_h,
                "coordinate_space": "LOGICAL_INTEGER_PIXELS",
            },
            "description": "Authoritative building zones calibrated from MAIN_ZONE.",
            "zones": {},
        }

        if self.export_config_path.exists():
            try:
                with open(self.export_config_path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    if isinstance(loaded, dict) and "zones" in loaded:
                        existing_data = loaded
            except Exception as e:
                logger.warning(f"Khong the doc file config ton tai, se tao moi: {e}")

        # Them hoac cap nhat zone
        existing_data["zones"][record.zone_id] = asdict(record)

        with open(self.export_config_path, "w", encoding="utf-8") as f:
            json.dump(existing_data, f, indent=2, ensure_ascii=False)

        logger.info(f"[ZoneCalibration] Da xuat cau hinh {record.zone_id} vao: {self.export_config_path}")

    def _save_session_metadata(self) -> None:
        """Ghi session.json day du moi buoc thao tac."""
        metadata = {
            "session_id": self.session_id,
            "device_serial": self.device_serial,
            "profile": self.profile,
            "reference_zone": self.reference_zone,
            "viewport_width": self.viewport_w,
            "viewport_height": self.viewport_h,
            "physical_width": self.physical_w,
            "physical_height": self.physical_h,
            "logical_coordinate_space": "LOGICAL_INTEGER_PIXELS",
            "physical_coordinate_space": "PHYSICAL_DEVICE_PIXELS",
            "color_mode": "STANDARD_BGR",
            "total_steps": self.step_counter,
            "current_sequence_length": len(self.current_sequence),
            "current_sequence": [asdict(s) for s in self.current_sequence],
            "history": self.history,
            "screenshots": self.screenshots,
        }

        session_file = self.session_dir / "session.json"
        with open(session_file, "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2, ensure_ascii=False)

    def get_status(self) -> Dict[str, Any]:
        """Tra ve trang thai hien tai cua phien."""
        net_x, net_y = self.calculate_net_offset()
        opt_seq = self.get_optimized_sequence()
        return {
            "session_id": self.session_id,
            "device_serial": self.device_serial,
            "profile": self.profile,
            "reference_zone": self.reference_zone,
            "viewport": f"{self.viewport_w}x{self.viewport_h}",
            "physical": f"{self.physical_w}x{self.physical_h}",
            "step_count": self.step_counter,
            "current_sequence_steps": len(self.current_sequence),
            "current_sequence": [f"{s.direction} {s.distance}" for s in self.current_sequence],
            "net_offset": {"x": net_x, "y": net_y},
            "optimized_sequence": opt_seq,
            "output_dir": str(self.session_dir),
        }

    def execute_command_string(self, cmd_line: str) -> Dict[str, Any]:
        """
        Xu ly va phan tich lenh CLI, thuc thi va tra ve ket qua.
        """
        line = cmd_line.strip()
        if not line:
            return {"status": "EMPTY", "message": "Lenh trong"}

        parts = line.split(maxsplit=2)
        cmd = parts[0].upper()

        if cmd in ("RIGHT", "LEFT", "UP", "DOWN"):
            if len(parts) < 2:
                return {"status": "ERROR", "message": f"Thieu tham so distance cho lenh {cmd}. Vi du: {cmd} 200"}
            try:
                distance = int(parts[1])
                if distance <= 0:
                    return {"status": "ERROR", "message": "Khoang cach distance phai la so nguyen duong > 0"}
            except ValueError:
                return {"status": "ERROR", "message": f"Khoang cach '{parts[1]}' khong phai la so nguyen hop le"}

            record = self.execute_swipe(cmd, distance)
            return {
                "status": "OK",
                "action": f"{cmd} {distance}",
                "step": record.step_number,
                "capture_path": record.capture_path,
                "sub_swipes_count": len(record.sub_swipes),
                "message": f"Da swipe {cmd} {distance}px. Da luu screenshot: {record.capture_path}",
            }

        elif cmd == "CAPTURE":
            tag = parts[1] if len(parts) > 1 else "manual"
            cap_path = self.capture_manual(tag=tag)
            return {
                "status": "OK",
                "action": "CAPTURE",
                "capture_path": cap_path,
                "message": f"Da chup screenshot: {cap_path}",
            }

        elif cmd == "STATUS":
            stat = self.get_status()
            return {"status": "OK", "action": "STATUS", "data": stat}

        elif cmd == "HISTORY":
            return {"status": "OK", "action": "HISTORY", "history": self.history}

        elif cmd == "RESET_SEQUENCE":
            self.reset_sequence()
            return {
                "status": "OK",
                "action": "RESET_SEQUENCE",
                "message": (
                    "[NOTICE] Da xoa sequence ghi nhan. Camera KHONG bi di chuyen!\n"
                    "[ACTION REQUIRED] Vui long dua game ve MAIN_ZONE tren thiet bi truoc khi bat dau chuoi moi."
                ),
            }

        elif cmd == "SAVE_ZONE":
            if len(parts) < 2:
                return {"status": "ERROR", "message": "Thieu ten Zone. Vi du: SAVE_ZONE ZONE_01_VEHICLE"}
            zone_name = parts[1]
            notes = parts[2] if len(parts) > 2 else ""
            rec = self.save_zone(zone_name, notes=notes)
            return {
                "status": "OK",
                "action": "SAVE_ZONE",
                "zone_id": rec.zone_id,
                "export_path": str(self.export_config_path),
                "message": f"Da xuat {rec.zone_id} vao {self.export_config_path} voi trang thai {rec.calibration_status}",
            }

        elif cmd in ("EXIT", "QUIT"):
            return {"status": "EXIT", "message": "Thoat chuong trinh."}

        else:
            return {
                "status": "ERROR",
                "message": f"Lenh khong hop le: '{cmd}'. Cac lenh ho tro: RIGHT, LEFT, UP, DOWN, CAPTURE, STATUS, HISTORY, RESET_SEQUENCE, SAVE_ZONE, EXIT",
            }


# ---------------------------------------------------------------------------
# Adapter Factory
# ---------------------------------------------------------------------------

def create_adapter(
    adapter_type: str,
    serial: str = "246928cdd11c7ece",
    profile: str = "Farm_Phone_01",
    adb_path: str = r"D:\xiaowei_android\tools\adb.exe",
    ports: Optional[List[int]] = None,
) -> Any:
    """Khoi tao adapter tuong thich theo yeu cau voi Device Identity Guard."""
    atype = adapter_type.lower().strip()

    if atype == "mock":
        adapter = MockCalibrationAdapter()
        adapter.connect()
        return adapter

    elif atype in ("phone_farm", "phone", "adb"):
        try:
            from device_identity_guard import DeviceIdentityGuard
            guard = DeviceIdentityGuard(
                requested_profile=profile,
                requested_serial=serial,
                adb_path=adb_path,
                ports=ports,
            )
            guard.validate_and_bind()

            from phone_farm_adapter import PhoneFarmAdapter
            adapter = PhoneFarmAdapter(serial=serial, adb_path=adb_path, ports=ports)
            adapter.connect()
            return adapter
        except Exception as e:
            logger.error(f"Khong the ket noi PhoneFarmAdapter ({serial}): {e}")
            raise

    elif atype in ("ldplayer", "emulator"):
        try:
            from ldplayer_adapter import LDPlayerAdapter
            adapter = LDPlayerAdapter()
            adapter.connect()
            return adapter
        except Exception as e:
            logger.error(f"Khong the ket noi LDPlayerAdapter: {e}")
            raise

    else:
        raise ValueError(f"Loai adapter khong hop le: {adapter_type}. Ho tro: phone_farm, ldplayer, mock")


# ---------------------------------------------------------------------------
# CLI Interactive Loop
# ---------------------------------------------------------------------------

def run_interactive_cli(session: ZoneCalibrationSession) -> None:
    """Vong lap CLI tuong tac cho nguoi dung."""
    print("=" * 64)
    print("           AOZ ZONE CALIBRATION (DEVELOPER UTILITY)           ")
    print("=" * 64)
    print(f"Device:           {session.device_serial}")
    print(f"Profile:          {session.profile}")
    print(f"Current Reference:{session.reference_zone}")
    print(f"Session Dir:      {session.session_dir}")
    print("=" * 64)
    print("Commands:")
    print("  RIGHT <dist>        : Keo ban do sang phai (e.g. RIGHT 200)")
    print("  LEFT <dist>         : Keo ban do sang trai (e.g. LEFT 100)")
    print("  UP <dist>           : Keo ban do len tren (e.g. UP 200)")
    print("  DOWN <dist>         : Keo ban do xuong duoi (e.g. DOWN 150)")
    print("  CAPTURE             : Chup screenshot vi tri hien tai")
    print("  STATUS              : Hien thi trang thai hien tai")
    print("  HISTORY             : Xem lich su cac buoc trong session")
    print("  RESET_SEQUENCE      : Xoa chuoi sequence (KHONG di chuyen camera)")
    print("  SAVE_ZONE <name>    : Luu Zone vao config/building_zones.json")
    print("  EXIT                : Thoat session")
    print("=" * 64)
    print()

    while True:
        try:
            seq_summary = " -> ".join([f"{s.direction} {s.distance}" for s in session.current_sequence]) or "AT_MAIN_ZONE"
            prompt = f"[{session.reference_zone} | Seq: {seq_summary}] > "
            user_input = input(prompt).strip()
            if not user_input:
                continue

            result = session.execute_command_string(user_input)

            if result["status"] == "EXIT":
                print(result["message"])
                break
            elif result["status"] == "ERROR":
                print(f"[ERROR] {result['message']}")
            elif result["status"] == "OK":
                if "message" in result:
                    print(f"[OK] {result['message']}")
                if "data" in result:
                    print(json.dumps(result["data"], indent=2, ensure_ascii=False))
                if "history" in result:
                    for h in result["history"]:
                        print(f"  - Step {h.get('step', '-')}: {h.get('action')} @ {h.get('timestamp')}")

        except KeyboardInterrupt:
            print("\n[INFO] Nhan Ctrl+C, ket thuc session.")
            break
        except Exception as e:
            print(f"[EXCEPTION] Loi trong qua trinh thuc thi: {e}")


# ---------------------------------------------------------------------------
# Main Entry Point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description="AOZ Zone Calibration Utility (Developer Tool)")
    parser.add_argument("--adapter", type=str, default="phone_farm", choices=["phone_farm", "ldplayer", "mock"], help="Loai adapter")
    parser.add_argument("--serial", type=str, default="246928cdd11c7ece", help="Device serial (Farm_Phone_01)")
    parser.add_argument("--profile", type=str, default="Farm_Phone_01", help="Profile name")
    parser.add_argument("--adb-path", type=str, default=r"D:\xiaowei_android\tools\adb.exe", help="Duong dan adb.exe")
    parser.add_argument("--settle-delay", type=float, default=1.2, help="Thoi gian cho camera on dinh sau swipe (giay)")
    parser.add_argument("--output-dir", type=str, default=None, help="Thu muc xuat ket qua")
    parser.add_argument("--web", action="store_true", help="Mo giao dien Web UI tren trinh duyet")
    parser.add_argument("--port", type=int, default=8080, help="Web server port (mac dinh 8080)")
    parser.add_argument("--non-interactive", action="store_true", help="Chay o che do non-interactive (dung cho script/test)")

    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    print(f"[INIT] Khoi tao adapter: {args.adapter} (profile={args.profile}, serial={args.serial})...")
    adapter = create_adapter(args.adapter, serial=args.serial, profile=args.profile, adb_path=args.adb_path)

    session = ZoneCalibrationSession(
        adapter=adapter,
        device_serial=args.serial,
        profile=args.profile,
        base_output_dir=args.output_dir,
        settle_delay_sec=args.settle_delay,
    )

    if args.web:
        from tools.zone_calibration_web import run_web_server
        run_web_server(session, port=args.port)
    elif not args.non_interactive:
        run_interactive_cli(session)
    else:
        print("[INFO] Che do non-interactive hoan tat khoi tao.")


if __name__ == "__main__":
    main()
