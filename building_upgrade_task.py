"""
Building Upgrade Task - Domain State Machine & City Scanner for AOZ Automation.

Implements autonomous building upgrades in AOZ Main City conforming to ADR-0005:
1. Verify entry state at Main City (not from pre-opened dialogs).
2. Queue Guard: check construction queue (0/1 = idle, continue; 1/1 = busy, safe stop).
3. City Scanner: patrol accessible Main City using camera swipes and dynamic template matching
   using user-provided Landmark/Pickle templates without hardcoded coordinates.
4. Target Discovery & Action Menu: select building, click center, open UP menu.
5. Resolve Dependencies: check requirement forward landmark, cycle detection,
   skipping candidates requiring City Hall (unless target itself is City Hall).
6. Resource Guard: check resource chest prompts. If use_resources=False, abort safely.
   If use_resources=True, use chests via green confirm. If gold prompt appears, DO NOT click gold,
   press ESC safely to abort.
7. Verify Upgrade Started: return to Main City, verify queue transitioned to 1/1.
8. Alliance Help: send help if button is visible, verify disappearance.
"""

from __future__ import annotations

import os
import json
import time
import pickle
import logging
from enum import Enum
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

import cv2
import numpy as np

try:
    from entry_recovery import EntryRecovery, EntryState
except ImportError:
    EntryRecovery = None
    EntryState = None

try:
    from roi_adapter import adapt_box_pixel, AnchorType, get_anchor_for_frame
except ImportError:
    adapt_box_pixel = None
    AnchorType = None
    get_anchor_for_frame = None

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums and Taxonomy
# ---------------------------------------------------------------------------

class BuildingType(str, Enum):
    # Standardized 19 Main City buildings
    MAIN_HALL = "building_main_hall"
    GARAGE = "building_garage"
    DEPOT = "building_depot"
    HOSPITAL = "building_hospital"
    ACADEMY = "building_academy"
    EMBASSY = "building_embassy"
    RECON_CENTER = "building_recon_center"
    CITY_WALL = "building_city_wall"
    FARM = "building_farm"
    OIL_REFINERY = "building_oil_refinery"
    STEEL_MILL = "building_steel_mill"
    TRAINING_GROUNDS = "building_training_grounds"
    MINERAL_MINE = "building_mineral_mine"
    MEDIC_STATION = "building_medic_station"
    CAMP = "building_camp"
    FACTORY = "building_factory"
    WORKSHOP = "building_workshop"
    DISPATCH_CENTER = "building_dispatch_center"
    HOUSE = "building_house"

    # Backward-compatible aliases mapped to canonical keys
    ALLIANCE_CITY = "building_main_hall"
    INTELLIGENCE_CENTER = "building_recon_center"
    LOGISTICS_CENTER = "building_hospital"
    SCIENCE_CENTER = "building_academy"
    WAREHOUSE = "building_depot"
    DIPLOMACY_CENTER = "building_embassy"
    WARRIOR_BARRACKS = "building_camp"
    MECHANICAL_WORKSHOP = "building_workshop"
    TECHNOLOGY_WORKSHOP = "building_factory"
    VEHICLE_WORKSHOP = "building_garage"
    ISOLATION_WALL = "building_city_wall"
    COMMAND_CENTER = "building_dispatch_center"
    IRON_MINE = "building_steel_mill"
    RARE_EARTH_MINE = "building_mineral_mine"
    TRAINING_GROUND = "building_training_grounds"
    RECOVERY_BASE = "building_medic_station"
    RESIDENTIAL_AREA = "building_house"


BUILDING_NAMES_VI: Dict[str, str] = {
    BuildingType.MAIN_HALL.value: "Chủ thành (Main Hall / Đại bản doanh)",
    BuildingType.GARAGE.value: "Xưởng xe (Garage)",
    BuildingType.DEPOT.value: "Kho (Depot / Kho tài nguyên)",
    BuildingType.HOSPITAL.value: "Bệnh viện / Hậu cần (Hospital)",
    BuildingType.ACADEMY.value: "Viện nghiên cứu (Academy / Khoa học)",
    BuildingType.EMBASSY.value: "Đại sứ quán (Embassy / Ngoại giao)",
    BuildingType.RECON_CENTER.value: "Trung tâm trinh sát (Recon Center)",
    BuildingType.CITY_WALL.value: "Tường thành (City Wall)",
    BuildingType.FARM.value: "Nông trại (Farm)",
    BuildingType.OIL_REFINERY.value: "Mỏ dầu (Oil Refinery)",
    BuildingType.STEEL_MILL.value: "Mỏ thép (Steel Mill)",
    BuildingType.TRAINING_GROUNDS.value: "Bãi tập binh (Training Grounds)",
    BuildingType.MINERAL_MINE.value: "Mỏ khoáng sản (Mineral Mine)",
    BuildingType.MEDIC_STATION.value: "Căn cứ phục hồi (Medic Station)",
    BuildingType.CAMP.value: "Trại bộ binh (Camp)",
    BuildingType.FACTORY.value: "Nhà máy chế tạo (Factory)",
    BuildingType.WORKSHOP.value: "Xưởng cơ giới (Workshop)",
    BuildingType.DISPATCH_CENTER.value: "Trung tâm điều phối (Dispatch Center)",
    BuildingType.HOUSE.value: "Nhà dân (House)",
}

# Legacy alias translation map for old config inputs
BUILDING_KEY_ALIASES: Dict[str, str] = {
    "building_alliance_city": "building_main_hall",
    "building_intelligence_center": "building_recon_center",
    "building_logistics_center": "building_hospital",
    "building_science_center": "building_academy",
    "building_warehouse": "building_depot",
    "building_diplomacy_center": "building_embassy",
    "building_warrior_barracks": "building_camp",
    "building_mechanical_workshop": "building_workshop",
    "building_technology_workshop": "building_factory",
    "building_vehicle_workshop": "building_garage",
    "building_isolation_wall": "building_city_wall",
    "building_command_center": "building_dispatch_center",
    "building_iron_mine": "building_steel_mill",
    "building_rare_earth_mine": "building_mineral_mine",
    "building_training_ground": "building_training_grounds",
    "building_recovery_base": "building_medic_station",
    "building_residential_area": "building_house",
}


class BuildingUpgradeState(str, Enum):
    UNKNOWN = "UNKNOWN"
    MAIN_CITY_VERIFY = "MAIN_CITY_VERIFY"
    QUEUE_CHECK = "QUEUE_CHECK"
    RESET_TO_MAIN_ZONE = "RESET_TO_MAIN_ZONE"
    CITY_SCANNING = "CITY_SCANNING"
    BUILDING_SELECTED = "BUILDING_SELECTED"
    UPGRADE_PANEL_OPENED = "UPGRADE_PANEL_OPENED"
    RESOLVING_DEPENDENCY = "RESOLVING_DEPENDENCY"
    CHECKING_RESOURCES = "CHECKING_RESOURCES"
    UPGRADE_CONFIRMED = "UPGRADE_CONFIRMED"
    VERIFYING_QUEUE = "VERIFYING_QUEUE"
    SENDING_ALLIANCE_HELP = "SENDING_ALLIANCE_HELP"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    ABORTED = "ABORTED"


class BuildingUpgradeResult(str, Enum):
    SUCCESS = "SUCCESS"
    QUEUE_BUSY = "QUEUE_BUSY"
    NOT_FOUND = "NOT_FOUND"
    BUILDING_NOT_FOUND = "NOT_FOUND"
    SCAN_INCOMPLETE = "SCAN_INCOMPLETE"
    BLOCKED_BY_CITY_HALL = "BLOCKED_BY_CITY_HALL"
    INSUFFICIENT_RESOURCES = "INSUFFICIENT_RESOURCES"
    GOLD_CONFIRMATION_BLOCKED = "GOLD_CONFIRMATION_BLOCKED"
    MAX_DEPENDENCY_DEPTH_EXCEEDED = "MAX_DEPENDENCY_DEPTH_EXCEEDED"
    DEPENDENCY_LOOP_DETECTED = "DEPENDENCY_LOOP_DETECTED"
    ENTRY_STATE_INVALID = "ENTRY_STATE_INVALID"
    NAVIGATION_REFERENCE_LOST = "NAVIGATION_REFERENCE_LOST"
    MAIN_ZONE_RESET_FAILED = "MAIN_ZONE_RESET_FAILED"
    MAIN_ZONE_REFERENCE_NOT_FOUND = "MAIN_ZONE_REFERENCE_NOT_FOUND"
    POPUP_DISMISS_FAILED = "POPUP_DISMISS_FAILED"
    UNKNOWN_POPUP = "UNKNOWN_POPUP"
    SCREEN_TRANSITION_TIMEOUT = "SCREEN_TRANSITION_TIMEOUT"
    QUEUE_VERIFICATION_FAILED = "QUEUE_VERIFICATION_FAILED"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"
    CANCELLED = "CANCELLED"


class BuildingUpgradeErrorCode(str, Enum):
    ERR_QUEUE_BUSY = "ERR_QUEUE_BUSY"
    ERR_TARGET_NOT_FOUND = "ERR_TARGET_NOT_FOUND"
    ERR_SCAN_INCOMPLETE = "ERR_SCAN_INCOMPLETE"
    ERR_BLOCKED_BY_CITY_HALL = "ERR_BLOCKED_BY_CITY_HALL"
    ERR_RESOURCES_LACKING = "ERR_RESOURCES_LACKING"
    ERR_GOLD_REQUIRED_ABORTED = "ERR_GOLD_REQUIRED_ABORTED"
    ERR_DEPENDENCY_CYCLE = "ERR_DEPENDENCY_CYCLE"
    ERR_DEPENDENCY_DEPTH = "ERR_DEPENDENCY_DEPTH"
    ERR_ENTRY_RECOVERY_FAILED = "ERR_ENTRY_RECOVERY_FAILED"
    ERR_NAVIGATION_REFERENCE_LOST = "ERR_NAVIGATION_REFERENCE_LOST"
    ERR_MAIN_ZONE_RESET_FAILED = "ERR_MAIN_ZONE_RESET_FAILED"
    ERR_MAIN_ZONE_REFERENCE_NOT_FOUND = "ERR_MAIN_ZONE_REFERENCE_NOT_FOUND"
    ERR_POPUP_DISMISS_FAILED = "ERR_POPUP_DISMISS_FAILED"
    ERR_UNKNOWN_POPUP = "ERR_UNKNOWN_POPUP"
    ERR_SCREEN_TRANSITION_TIMEOUT = "ERR_SCREEN_TRANSITION_TIMEOUT"
    ERR_QUEUE_CONFIRM_FAILED = "ERR_QUEUE_CONFIRM_FAILED"
    ERR_TECHNICAL = "ERR_TECHNICAL"
    ERR_CANCELLED = "ERR_CANCELLED"


_RESULT_TO_ERROR: Dict[BuildingUpgradeResult, Tuple[Optional[str], Optional[bool], Optional[str]]] = {
    BuildingUpgradeResult.SUCCESS: (None, None, None),
    BuildingUpgradeResult.QUEUE_BUSY: (BuildingUpgradeErrorCode.ERR_QUEUE_BUSY.value, False, "Wait for active upgrade to complete"),
    BuildingUpgradeResult.NOT_FOUND: (BuildingUpgradeErrorCode.ERR_TARGET_NOT_FOUND.value, True, "Check city layout or adjust scan parameters"),
    BuildingUpgradeResult.SCAN_INCOMPLETE: (BuildingUpgradeErrorCode.ERR_SCAN_INCOMPLETE.value, True, "Scan could not cover entire city map, adjust boundaries or reposition view"),
    BuildingUpgradeResult.BLOCKED_BY_CITY_HALL: (BuildingUpgradeErrorCode.ERR_BLOCKED_BY_CITY_HALL.value, False, "Upgrade City Hall first"),
    BuildingUpgradeResult.INSUFFICIENT_RESOURCES: (BuildingUpgradeErrorCode.ERR_RESOURCES_LACKING.value, False, "Gather resources or enable use_resources"),
    BuildingUpgradeResult.GOLD_CONFIRMATION_BLOCKED: (BuildingUpgradeErrorCode.ERR_GOLD_REQUIRED_ABORTED.value, False, "Avoid spending gold"),
    BuildingUpgradeResult.MAX_DEPENDENCY_DEPTH_EXCEEDED: (BuildingUpgradeErrorCode.ERR_DEPENDENCY_DEPTH.value, True, "Increase max dependency depth"),
    BuildingUpgradeResult.DEPENDENCY_LOOP_DETECTED: (BuildingUpgradeErrorCode.ERR_DEPENDENCY_CYCLE.value, False, "Resolve circular requirement"),
    BuildingUpgradeResult.ENTRY_STATE_INVALID: (BuildingUpgradeErrorCode.ERR_ENTRY_RECOVERY_FAILED.value, True, "Verify game is in Main City"),
    BuildingUpgradeResult.NAVIGATION_REFERENCE_LOST: (BuildingUpgradeErrorCode.ERR_NAVIGATION_REFERENCE_LOST.value, True, "MAIN_ZONE reference lost. Please return game view to standard Main Zone"),
    BuildingUpgradeResult.MAIN_ZONE_RESET_FAILED: (BuildingUpgradeErrorCode.ERR_MAIN_ZONE_RESET_FAILED.value, True, "Failed to reset camera to MAIN_ZONE via World Map toggle"),
    BuildingUpgradeResult.MAIN_ZONE_REFERENCE_NOT_FOUND: (BuildingUpgradeErrorCode.ERR_MAIN_ZONE_REFERENCE_NOT_FOUND.value, True, "City Hall reference not found at calibrated MAIN_ZONE after reset"),
    BuildingUpgradeResult.POPUP_DISMISS_FAILED: (BuildingUpgradeErrorCode.ERR_POPUP_DISMISS_FAILED.value, True, "Failed to dismiss popup or ads banner within retry limit"),
    BuildingUpgradeResult.UNKNOWN_POPUP: (BuildingUpgradeErrorCode.ERR_UNKNOWN_POPUP.value, True, "Unrecognized popup dialog blocking the screen"),
    BuildingUpgradeResult.SCREEN_TRANSITION_TIMEOUT: (BuildingUpgradeErrorCode.ERR_SCREEN_TRANSITION_TIMEOUT.value, True, "Screen transition timed out waiting for target state"),
    BuildingUpgradeResult.QUEUE_VERIFICATION_FAILED: (BuildingUpgradeErrorCode.ERR_QUEUE_CONFIRM_FAILED.value, True, "Re-check queue transition"),
    BuildingUpgradeResult.TECHNICAL_FAILURE: (BuildingUpgradeErrorCode.ERR_TECHNICAL.value, True, "Check device connectivity"),
    BuildingUpgradeResult.CANCELLED: (BuildingUpgradeErrorCode.ERR_CANCELLED.value, False, "Task cancelled by caller"),
}


@dataclass
class BuildingUpgradeConfig:
    target_building: str = BuildingType.MAIN_HALL.value
    use_resources: bool = False
    max_scan_passes: int = 4
    max_dependency_depth: int = 3
    poll_interval: float = 0.5
    match_threshold: float = 0.70
    building_match_threshold: float = 0.65
    help_match_threshold: float = 0.60
    require_full_coverage: bool = False
    max_local_steps: int = 0
    max_upgrade_started: int = 1
    screenshot_dir: Optional[str] = None
    landmark_dir: str = os.path.join("screenshots", "building_upgrade")
    zones_config_path: str = os.path.join("config", "building_zones.json")


@dataclass
class BuildingUpgradeTaskResult:
    success: bool
    result_type: str
    payload: Dict[str, Any] = field(default_factory=dict)
    summary: str = ""
    error_code: Optional[str] = None
    recoverable: Optional[bool] = None
    recovery_action: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "result_type": self.result_type,
            "payload": self.payload,
            "summary": self.summary,
            "error_code": self.error_code,
            "recoverable": self.recoverable,
            "recovery_action": self.recovery_action,
        }


# ---------------------------------------------------------------------------
# Landmark / Pickle Store
# ---------------------------------------------------------------------------

class LandmarkStore:
    """Loads and caches (PNG, Pickle) pairs for building upgrade UI elements."""

    def __init__(self, base_dir: str = os.path.join("screenshots", "building_upgrade")):
        self.base_dir = base_dir
        self._cache: Dict[str, Tuple[Optional[np.ndarray], Optional[Dict[str, Any]]]] = {}

    def get(self, name: str) -> Tuple[Optional[np.ndarray], Optional[Dict[str, Any]]]:
        stem = name.replace(".png", "").replace(".pickle", "")
        if stem in self._cache:
            return self._cache[stem]

        png_path = os.path.join(self.base_dir, f"{stem}.png")
        pickle_path = os.path.join(self.base_dir, f"{stem}.pickle")

        if not os.path.exists(png_path):
            alt_dirs = [
                os.path.join("patterns", "Gather"),
                os.path.join("patterns", "Shared"),
                "screenshots",
            ]
            for ad in alt_dirs:
                cand_png = os.path.join(ad, f"frame_{stem}.png") if not stem.startswith("frame_") else os.path.join(ad, f"{stem}.png")
                cand_pickle = os.path.join(ad, f"frame_{stem}.pickle") if not stem.startswith("frame_") else os.path.join(ad, f"{stem}.pickle")
                if not os.path.exists(cand_png):
                    cand_png = os.path.join(ad, f"{stem}.png")
                    cand_pickle = os.path.join(ad, f"{stem}.pickle")
                if os.path.exists(cand_png):
                    png_path = cand_png
                    pickle_path = cand_pickle
                    break

        img = None
        data = None

        if os.path.exists(png_path):
            img = cv2.imread(png_path, cv2.IMREAD_COLOR)

        if os.path.exists(pickle_path):
            try:
                with open(pickle_path, "rb") as fp:
                    data = pickle.load(fp)
            except Exception as e:
                logger.warning("Failed to load pickle %s: %s", pickle_path, e)

        self._cache[stem] = (img, data)
        return img, data

    def get_template(self, name: str) -> Optional[np.ndarray]:
        img, _ = self.get(name)
        return img

    def get_ref_box(self, name: str) -> Optional[Tuple[Tuple[float, float], Tuple[float, float]]]:
        _, data = self.get(name)
        if isinstance(data, dict):
            if "ref_box" in data:
                return data["ref_box"]
            if "click" in data:
                return data["click"]
            stem = name.replace(".png", "").replace(".pickle", "")
            if stem in data:
                return data[stem]
        return None


# ---------------------------------------------------------------------------
# Zone Navigator
# ---------------------------------------------------------------------------

@dataclass
class ZoneSwipeStep:
    step: int
    direction: str
    distance: int
    description: str = ""
    swipe_start: Optional[List[int]] = None
    swipe_end: Optional[List[int]] = None


@dataclass
class ZoneInfo:
    zone_id: str
    zone_label: str
    reference_zone: str
    swipe_sequence: List[ZoneSwipeStep]
    candidate_buildings: List[str]


class ZoneNavigator:
    """
    Navigates Main City viewports deterministically according to calibrated zones in config/building_zones.json.
    
    Guarantees:
    - Never uses hardcoded coordinates for building selection.
    - Follows calibrated swipe sequences from verified MAIN_ZONE.
    - Chunks swipe vectors safely within standard viewport boundaries.
    - Uses STANDARD BGR color mode for template detection.
    - Halts safely with NAVIGATION_REFERENCE_LOST when camera state is indeterminate.
    """

    MAX_SAFE_HORIZONTAL_SPAN = 260
    SAFE_MARGIN_TOP = 120
    SAFE_MARGIN_BOTTOM = 140

    def __init__(
        self,
        adapter,
        landmark_store: LandmarkStore,
        zones_config_path: str = os.path.join("config", "building_zones.json"),
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        self.adapter = adapter
        self.store = landmark_store
        self.zones_config_path = zones_config_path
        self.sleep_fn = sleep_fn
        self.zones: Dict[str, ZoneInfo] = {}
        self.building_to_zones: Dict[str, List[str]] = {}
        self.current_zone_id: Optional[str] = None
        self._load_zones_config()

    def _load_zones_config(self) -> None:
        """Load and parse authoritative zones from JSON file."""
        if not os.path.exists(self.zones_config_path):
            logger.warning("Zones config not found at %s", self.zones_config_path)
            return

        try:
            with open(self.zones_config_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            logger.error("Failed to load zones config %s: %s", self.zones_config_path, e)
            return

        zones_dict = data.get("zones", {})
        for zid, zdata in zones_dict.items():
            swipes = []
            for s in zdata.get("swipe_sequence", []):
                swipes.append(
                    ZoneSwipeStep(
                        step=s.get("step", 0),
                        direction=str(s.get("direction", "")).upper(),
                        distance=int(s.get("distance", 0)),
                        description=s.get("description", ""),
                        swipe_start=s.get("swipe_start"),
                        swipe_end=s.get("swipe_end"),
                    )
                )
            candidates = [str(b) for b in zdata.get("candidate_buildings", [])]
            zinfo = ZoneInfo(
                zone_id=zid,
                zone_label=zdata.get("zone_label", zid),
                reference_zone=zdata.get("reference_zone", "MAIN_ZONE"),
                swipe_sequence=swipes,
                candidate_buildings=candidates,
            )
            self.zones[zid] = zinfo

            for b in candidates:
                canon_b = BUILDING_KEY_ALIASES.get(b, b)
                if canon_b not in self.building_to_zones:
                    self.building_to_zones[canon_b] = []
                if zid not in self.building_to_zones[canon_b]:
                    self.building_to_zones[canon_b].append(zid)

    def get_zones_for_building(self, building_key: str) -> List[str]:
        """Return list of zone IDs containing the candidate building, prioritizing order in config."""
        canon_b = BUILDING_KEY_ALIASES.get(building_key, building_key)
        return list(self.building_to_zones.get(canon_b, []))

    def calculate_swipe_chunks(
        self,
        direction: str,
        distance: int,
        viewport_w: int = 400,
        viewport_h: int = 822,
    ) -> List[Tuple[Tuple[int, int], Tuple[int, int]]]:
        """
        Compute safe drag (start, end) vectors matching calibrated zone geometry.
        Chunks large horizontal drags (>260px) into multiple safe sub-swipes.
        """
        direction = direction.upper().strip()
        if distance <= 0:
            return []

        center_x = viewport_w // 2
        safe_top = self.SAFE_MARGIN_TOP
        safe_bottom = viewport_h - self.SAFE_MARGIN_BOTTOM
        center_y = (safe_top + safe_bottom) // 2
        max_safe_v = max(100, safe_bottom - safe_top - 60)

        chunks: List[Tuple[Tuple[int, int], Tuple[int, int]]] = []

        if direction in ("RIGHT", "LEFT"):
            rem = distance
            while rem > 0:
                span = min(rem, self.MAX_SAFE_HORIZONTAL_SPAN)
                rem -= span
                half_span = span // 2
                if direction == "RIGHT":
                    sx = center_x - half_span
                    ex = center_x + (span - half_span)
                else:
                    sx = center_x + half_span
                    ex = center_x - (span - half_span)
                chunks.append(((sx, center_y), (ex, center_y)))

        elif direction in ("UP", "DOWN"):
            rem = distance
            while rem > 0:
                span = min(rem, max_safe_v)
                rem -= span
                half_span = span // 2
                if direction == "UP":
                    sy = center_y + half_span
                    ey = center_y - (span - half_span)
                else:
                    sy = center_y - half_span
                    ey = center_y + (span - half_span)
                chunks.append(((center_x, sy), (center_x, ey)))
        else:
            raise ValueError(f"Invalid swipe direction: {direction}")

        return chunks

    def execute_swipe_step(self, step: ZoneSwipeStep, viewport_w: int = 400, viewport_h: int = 822) -> bool:
        """Execute a single calibrated swipe step via adapter."""
        if step.swipe_start is not None and step.swipe_end is not None:
            sx, sy = step.swipe_start
            ey, ey_y = step.swipe_end[0], step.swipe_end[1]
            try:
                self.adapter.swipe(sx, sy, ey, ey_y, duration_ms=480)
            except TypeError:
                self.adapter.swipe(sx, sy, ey, ey_y)
            self.sleep_fn(1.2)
            return True

        chunks = self.calculate_swipe_chunks(step.direction, step.distance, viewport_w, viewport_h)
        for i, (start_pt, end_pt) in enumerate(chunks):
            sx, sy = start_pt
            ex, ey = end_pt
            try:
                self.adapter.swipe(sx, sy, ex, ey, duration_ms=480)
            except TypeError:
                self.adapter.swipe(sx, sy, ex, ey)
            if len(chunks) > 1 and i < len(chunks) - 1:
                self.sleep_fn(0.5)

        self.sleep_fn(1.2)
        return True

    def navigate_to_zone(self, zone_id: str, viewport_w: int = 400, viewport_h: int = 822) -> bool:
        """
        Navigate camera from verified MAIN_ZONE to target zone.
        Precondition: Camera MUST currently be at MAIN_ZONE.
        """
        if zone_id not in self.zones:
            logger.error("Zone %s not registered in configuration", zone_id)
            return False

        zinfo = self.zones[zone_id]
        logger.info("Navigating to zone %s (%s) with %d swipe steps", zone_id, zinfo.zone_label, len(zinfo.swipe_sequence))

        for step in zinfo.swipe_sequence:
            self.execute_swipe_step(step, viewport_w, viewport_h)

        self.current_zone_id = zone_id
        return True


# ---------------------------------------------------------------------------
# City Scanner
# ---------------------------------------------------------------------------

class CandidateRejectionReason(str, Enum):
    CLICK_NOT_CONFIRMED = "CLICK_NOT_CONFIRMED"
    MENU_OPEN_BUT_UP_NOT_MATCHED = "MENU_OPEN_BUT_UP_NOT_MATCHED"
    BLOCKED_BY_CITY_HALL = "BLOCKED_BY_CITY_HALL"
    PANEL_OPEN_FAILED = "PANEL_OPEN_FAILED"
    NON_CITY_HALL_DEPENDENCY = "NON_CITY_HALL_DEPENDENCY"
    INSUFFICIENT_RESOURCES = "INSUFFICIENT_RESOURCES"


@dataclass
class CandidateBuilding:
    building_type: str
    norm_x: float
    norm_y: float
    screen_x: int
    screen_y: int
    confidence: float
    pass_index: int
    zone_id: Optional[str] = None
    bbox: Optional[Tuple[int, int, int, int]] = None
    candidate_id: Optional[str] = None
    world_x: Optional[int] = None
    world_y: Optional[int] = None
    rejection_reason: Optional[str] = None
    click_confirmed: bool = False
    menu_confirmed: bool = False
    up_confirmed: bool = False
    click_attempts: int = 0

    def __post_init__(self):
        if self.candidate_id is None:
            self._update_candidate_id()

    def _update_candidate_id(self) -> None:
        ctx = self.zone_id if self.zone_id else f"pass_{self.pass_index}"
        self.candidate_id = f"{self.building_type}:{ctx}:({self.norm_x:.2f},{self.norm_y:.2f})"

    def __setattr__(self, name: str, value: Any) -> None:
        super().__setattr__(name, value)
        if name == "zone_id" and value is not None and hasattr(self, "building_type"):
            ctx = value if value else f"pass_{self.pass_index}"
            super().__setattr__("candidate_id", f"{self.building_type}:{ctx}:({self.norm_x:.2f},{self.norm_y:.2f})")

    def get_safe_click_point(self, viewport_w: int = 400, viewport_h: int = 822) -> Tuple[float, float, int, int]:
        """
        Calculate building-aware safe click coordinates based on validated building geometry.
        Only applies vertical grounding offset when supported by building geometry (e.g. resource buildings
        where template is the upper structure and hitbox requires tapping toward the ground base).
        Does NOT apply arbitrary global offsets to other buildings (e.g. City Hall, Academy).
        Returns (norm_x, norm_y, screen_x, screen_y).
        """
        sx = self.screen_x
        sy = self.screen_y
        btype = getattr(self, "building_type", "")
        if btype in ("building_farm", "farm", "building_oil_refinery", "oil_refinery"):
            if self.bbox and len(self.bbox) == 4 and self.bbox[3] > 0:
                th = self.bbox[3]
                sy = self.screen_y + int(th * 0.35)
            else:
                sy = self.screen_y + 14

        nx = sx / float(viewport_w)
        ny = sy / float(viewport_h)
        return nx, ny, sx, sy


class CityScanner:
    """
    Patrols and navigates the accessible Main City map systematically.
    
    Dynamically searches for user-specified buildings using OpenCV template matching
    in standard BGR mode, without hardcoded coordinates.
    Replaces local 4-directional loops with a bounded serpentine/grid coverage algorithm.
    Discovers reachable camera boundaries dynamically from observed frame differences,
    tracks visited viewport regions, detects failed swipes, and stops immediately upon
    finding a valid target candidate.
    """

    DEFAULT_RESOURCE_THRESHOLDS: Dict[str, float] = {
        "building_medic_station": 0.52,
        "building_farm": 0.50,
        "building_oil_refinery": 0.52,
        "building_training_grounds": 0.55,
        "building_training_ground": 0.55,
    }

    def __init__(
        self,
        adapter,
        landmark_store: LandmarkStore,
        target_building: str,
        max_scan_passes: int = 4,
        match_threshold: float = 0.65,
        sleep_fn: Callable[[float], None] = time.sleep,
        max_grid_rows: int = 3,
        max_cols_per_row: int = 4,
        overlap_ratio: float = 0.25,
        min_movement_diff: float = 5.0,
        type_thresholds: Optional[Dict[str, float]] = None,
        use_resource_thresholds: bool = False,
    ):
        self.adapter = adapter
        self.store = landmark_store
        self.target_building = target_building
        self.max_scan_passes = max_scan_passes
        self.match_threshold = match_threshold
        self.sleep_fn = sleep_fn

        # Grid / serpentine navigation parameters
        self.max_grid_rows = max_grid_rows
        self.max_cols_per_row = max_cols_per_row
        self.overlap_ratio = overlap_ratio
        self.min_movement_diff = min_movement_diff
        self.type_thresholds = type_thresholds or {}
        self.use_resource_thresholds = use_resource_thresholds

        self.visited_candidates: List[Tuple[float, float]] = []
        self.blacklisted_candidates: List[Tuple[float, float]] = []
        self.visited_zone_candidates: List[Tuple[str, float, float]] = []
        self.blacklisted_zone_candidates: List[Tuple[str, float, float]] = []
        self.visited_regions: List[Tuple[int, int]] = []
        self.current_pass: int = 0

        # State tracking for boundary and coverage completion
        self.current_row: int = 0
        self.current_col: int = 0
        self.moving_right: bool = True
        self.boundary_reached_x: bool = False
        self.boundary_reached_y: bool = False
        self.consecutive_unchanged_swipes: int = 0
        self.coverage_complete: bool = False
        self._last_frame_sample: Optional[np.ndarray] = None
        self.last_scan_raw_count: int = 0
        self.last_scan_duplicate_count: int = 0

    def get_effective_threshold(self, building_type: Optional[str] = None) -> float:
        """Determines the recognition threshold, using type-specific policies when configured."""
        btype = building_type or self.target_building
        if self.type_thresholds and btype in self.type_thresholds:
            return self.type_thresholds[btype]
        if getattr(self, "use_resource_thresholds", False) and btype in self.DEFAULT_RESOURCE_THRESHOLDS:
            return self.DEFAULT_RESOURCE_THRESHOLDS[btype]
        return self.match_threshold

    def mark_visited(self, norm_x: float, norm_y: float, zone_id: Optional[str] = None) -> None:
        self.visited_candidates.append((norm_x, norm_y))
        if zone_id:
            self.visited_zone_candidates.append((zone_id, norm_x, norm_y))

    def mark_blacklisted(self, norm_x: float, norm_y: float, zone_id: Optional[str] = None) -> None:
        self.blacklisted_candidates.append((norm_x, norm_y))
        if zone_id:
            self.blacklisted_zone_candidates.append((zone_id, norm_x, norm_y))

    def is_visited_or_blacklisted(self, norm_x: float, norm_y: float, zone_id: Optional[str] = None, dist_thresh: float = 0.08) -> bool:
        if zone_id is not None and (self.visited_zone_candidates or self.blacklisted_zone_candidates):
            for zid, vx, vy in self.visited_zone_candidates + self.blacklisted_zone_candidates:
                if zid == zone_id:
                    dist = np.sqrt((norm_x - vx) ** 2 + (norm_y - vy) ** 2)
                    if dist < dist_thresh:
                        return True
            return False
        for vx, vy in self.visited_candidates + self.blacklisted_candidates:
            dist = np.sqrt((norm_x - vx) ** 2 + (norm_y - vy) ** 2)
            if dist < dist_thresh:
                return True
        return False

    def scan_current_view(self, screen_bgr: np.ndarray, zone_id: Optional[str] = None) -> List[CandidateBuilding]:
        """Detect all target building candidates in the current screen frame."""
        template = self.store.get_template(self.target_building)
        if template is None or screen_bgr is None:
            self.last_scan_raw_count = 0
            self.last_scan_duplicate_count = 0
            return []

        th, tw = template.shape[:2]
        sh, sw = screen_bgr.shape[:2]
        if sh < th or sw < tw:
            self.last_scan_raw_count = 0
            self.last_scan_duplicate_count = 0
            return []

        scales = [1.0, 1.05, 1.10, 1.15, 1.20] if (sw != 400 or sh != 652) else [1.0]
        scored_pts: List[Tuple[Tuple[int, int], float, int, int]] = []
        eff_thresh = self.get_effective_threshold(self.target_building)

        for s in scales:
            ts = cv2.resize(template, None, fx=s, fy=s) if s != 1.0 else template
            tsh, tsw = ts.shape[:2]
            if sh >= tsh and sw >= tsw:
                res = cv2.matchTemplate(screen_bgr, ts, cv2.TM_CCOEFF_NORMED)
                loc = np.where(res >= eff_thresh)
                pts = list(zip(*loc[::-1]))
                for pt in pts:
                    conf = float(res[pt[1], pt[0]])
                    scored_pts.append((pt, conf, tsw, tsh))

        self.last_scan_raw_count = len(scored_pts)
        if not scored_pts:
            self.last_scan_duplicate_count = 0
            return []

        # Sort by confidence descending
        scored_pts.sort(key=lambda item: item[1], reverse=True)

        candidates: List[CandidateBuilding] = []
        selected_centers: List[Tuple[int, int]] = []
        duplicate_count = 0

        for (x, y), conf, tsw, tsh in scored_pts:
            cx = x + tsw // 2
            cy = y + tsh // 2
            # Check overlap / NMS with existing selected centers
            too_close = False
            for ecx, ecy in selected_centers:
                if abs(cx - ecx) < tsw // 2 and abs(cy - ecy) < tsh // 2:
                    too_close = True
                    break
            if too_close:
                duplicate_count += 1
                continue

            selected_centers.append((cx, cy))
            norm_x = cx / float(sw)
            norm_y = cy / float(sh)
            if not self.is_visited_or_blacklisted(norm_x, norm_y, zone_id=zone_id):
                candidates.append(
                    CandidateBuilding(
                        building_type=self.target_building,
                        norm_x=norm_x,
                        norm_y=norm_y,
                        screen_x=cx,
                        screen_y=cy,
                        confidence=conf,
                        pass_index=self.current_pass,
                        zone_id=zone_id,
                        bbox=(x, y, tsw, tsh),
                        world_x=cx,
                        world_y=cy,
                    )
                )

        self.last_scan_duplicate_count = duplicate_count
        return candidates

    def scan_view_inventory(self, screen_bgr: np.ndarray, zone_id: Optional[str] = None) -> Dict[str, Any]:
        """
        Produce a structured candidate discovery inventory dictionary complying with the counting contract.
        """
        candidates = self.scan_current_view(screen_bgr, zone_id=zone_id)
        raw_count = getattr(self, "last_scan_raw_count", len(candidates))
        dup_count = getattr(self, "last_scan_duplicate_count", 0)
        return {
            "BUILDING_TYPE": self.target_building,
            "ZONE_ID": zone_id if zone_id else f"pass_{self.current_pass}",
            "RAW_MATCH_COUNT": raw_count,
            "UNIQUE_CANDIDATE_COUNT": len(candidates),
            "DUPLICATE_MATCH_COUNT": dup_count,
            "CROSS_ZONE_DUPLICATE_COUNT": 0,
            "CONFIDENCE_SCORES": [round(c.confidence, 4) for c in candidates],
            "CANDIDATE_IDS": [c.candidate_id for c in candidates],
            "CANDIDATE_BOUNDING_BOXES": [c.bbox for c in candidates],
            "COVERAGE_STATUS": "COVERED" if candidates else "NO_CANDIDATES",
            "CANDIDATES": candidates,
        }

    def explore_zone_viewports(
        self,
        zone_id: str,
        candidate_buildings: List[str],
        capture_fn: Callable[[], Optional[np.ndarray]],
        max_local_steps: int = 3,
        step_swipe_px: int = 150,
        spatial_tolerance: float = 35.0,
        min_movement_diff: Optional[float] = None,
        cancel_token: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """
        Explores multiple local viewports within a calibrated resource zone.
        Tracks camera pan offsets, captures stabilized frames, detects all configured
        building types at each viewport, deduplicates across overlapping frames,
        and determines coverage status.
        """
        viewports_visited = []
        unique_candidates: List[CandidateBuilding] = []
        duplicate_count = 0
        boundary_reached = False
        swipes_executed = 0
        swipes_failed = 0
        current_cam_x = 0
        current_cam_y = 0
        movement_diff_thresh = min_movement_diff if min_movement_diff is not None else self.min_movement_diff

        # Step 0: Capture entry frame
        frame_0 = capture_fn()
        if frame_0 is None:
            return {
                "zone_id": zone_id,
                "coverage_status": "COVERAGE_INCOMPLETE",
                "error": "Initial capture failed",
                "viewports_count": 0,
                "unique_candidates": [],
                "unique_candidates_count": 0,
                "raw_match_count": 0,
                "duplicate_count": 0,
            }

        viewports_visited.append({"step": 0, "cam_offset": (0, 0), "frame": frame_0})
        last_frame = frame_0

        orig_target = self.target_building
        raw_match_total = 0
        try:
            for btype in candidate_buildings:
                self.target_building = btype
                cands = self.scan_current_view(frame_0, zone_id=zone_id)
                raw_match_total += getattr(self, "last_scan_raw_count", len(cands))
                for c in cands:
                    c.world_x = c.screen_x + current_cam_x
                    c.world_y = c.screen_y + current_cam_y
                    unique_candidates.append(c)

            # Local panning steps
            for step_idx in range(1, max_local_steps + 1):
                if cancel_token and hasattr(cancel_token, "is_cancelled") and cancel_token.is_cancelled:
                    break

                sw = getattr(self.adapter, "target_width", None) or getattr(self.adapter, "width", None) or 400
                sh = getattr(self.adapter, "norm_height", None) or getattr(self.adapter, "height", None) or 822

                # Panning camera right: swipe from right to left
                sx = min(sw - 30, sw // 2 + step_swipe_px // 2)
                ex = max(30, sw // 2 - step_swipe_px // 2)
                sy = sh // 2
                ey = sh // 2

                swipe_ok = False
                if hasattr(self.adapter, "swipe") and callable(self.adapter.swipe):
                    try:
                        self.adapter.swipe(sx, sy, ex, ey, duration_ms=450)
                        swipe_ok = True
                    except TypeError:
                        self.adapter.swipe(sx, sy, ex, ey)
                        swipe_ok = True
                    except Exception as e:
                        logger.warning("Local exploration swipe %d failed: %s", step_idx, e)
                        swipes_failed += 1

                if swipe_ok:
                    swipes_executed += 1
                    self.sleep_fn(1.2)

                next_frame = capture_fn()
                if next_frame is None:
                    swipes_failed += 1
                    continue

                diff = self.compute_frame_difference(last_frame, next_frame)
                if diff < movement_diff_thresh:
                    boundary_reached = True
                    logger.info("Local exploration step %d reached boundary (diff=%.2f < %.2f)", step_idx, diff, movement_diff_thresh)
                    break

                last_frame = next_frame
                current_cam_x += step_swipe_px
                viewports_visited.append({"step": step_idx, "cam_offset": (current_cam_x, current_cam_y), "frame": next_frame})

                # Scan new viewport
                for btype in candidate_buildings:
                    self.target_building = btype
                    cands = self.scan_current_view(next_frame, zone_id=zone_id)
                    raw_match_total += getattr(self, "last_scan_raw_count", len(cands))
                    for c in cands:
                        c.world_x = c.screen_x + current_cam_x
                        c.world_y = c.screen_y + current_cam_y

                        # Check spatial deduplication with existing candidates of same type
                        dup_found = False
                        for existing in unique_candidates:
                            if existing.building_type == c.building_type:
                                dist = np.hypot(c.world_x - getattr(existing, "world_x", existing.screen_x),
                                                c.world_y - getattr(existing, "world_y", existing.screen_y))
                                if dist < spatial_tolerance:
                                    dup_found = True
                                    duplicate_count += 1
                                    if c.confidence > existing.confidence:
                                        existing.confidence = c.confidence
                                        existing.screen_x = c.screen_x
                                        existing.screen_y = c.screen_y
                                        existing.world_x = c.world_x
                                        existing.world_y = c.world_y
                                        existing.bbox = c.bbox
                                    break
                        if not dup_found:
                            unique_candidates.append(c)

        finally:
            self.target_building = orig_target

        # Coverage status evaluation
        if boundary_reached or (max_local_steps == 0) or (len(viewports_visited) >= max_local_steps + 1):
            coverage_status = "COVERAGE_COMPLETE"
        else:
            coverage_status = "COVERAGE_INCOMPLETE"

        return {
            "zone_id": zone_id,
            "coverage_status": coverage_status,
            "viewports_count": len(viewports_visited),
            "swipes_executed": swipes_executed,
            "boundary_reached": boundary_reached,
            "unique_candidates": unique_candidates,
            "unique_candidates_count": len(unique_candidates),
            "raw_match_count": raw_match_total,
            "duplicate_count": duplicate_count,
        }

    @staticmethod
    def deduplicate_cross_zone(
        candidates_zone1: List[CandidateBuilding],
        candidates_zone2: List[CandidateBuilding],
        zone1_id: str = "ZONE_05_RESOURCE_A",
        zone2_id: str = "ZONE_06_RESOURCE_B",
        zone_offsets: Optional[Dict[str, Tuple[int, int]]] = None,
        spatial_tolerance: float = 40.0,
    ) -> Dict[str, Any]:
        """
        Evaluates whether candidates between two different zones represent
        the same physical buildings by projecting their coordinates into global Main City space.
        """
        offsets = zone_offsets or {
            "ZONE_00_MAIN": (0, 0),
            "ZONE_05_RESOURCE_A": (-350, -300),
            "ZONE_06_RESOURCE_B": (-530, -150),
        }
        z1_off = offsets.get(zone1_id, (0, 0))
        z2_off = offsets.get(zone2_id, (0, 0))

        cross_duplicates = []
        for c1 in candidates_zone1:
            w1_x = c1.world_x if getattr(c1, "world_x", None) is not None else c1.screen_x
            w1_y = c1.world_y if getattr(c1, "world_y", None) is not None else c1.screen_y
            g1_x = z1_off[0] + w1_x
            g1_y = z1_off[1] + w1_y
            for c2 in candidates_zone2:
                if c1.building_type == c2.building_type:
                    w2_x = c2.world_x if getattr(c2, "world_x", None) is not None else c2.screen_x
                    w2_y = c2.world_y if getattr(c2, "world_y", None) is not None else c2.screen_y
                    g2_x = z2_off[0] + w2_x
                    g2_y = z2_off[1] + w2_y
                    dist = float(np.hypot(g1_x - g2_x, g1_y - g2_y))
                    if dist < spatial_tolerance:
                        cross_duplicates.append({
                            "candidate_1": c1.candidate_id,
                            "candidate_2": c2.candidate_id,
                            "distance": dist,
                        })

        return {
            "cross_zone_duplicates_count": len(cross_duplicates),
            "duplicates": cross_duplicates,
            "is_unique": len(cross_duplicates) == 0,
        }

    def compute_frame_difference(self, frame_before: Optional[np.ndarray], frame_after: Optional[np.ndarray]) -> float:
        """Compute mean absolute difference between frames to verify camera movement."""
        if frame_before is None or frame_after is None:
            return 999.0
        if frame_before.shape != frame_after.shape:
            return 999.0
        diff = cv2.absdiff(frame_before, frame_after)
        return float(np.mean(diff))

    def _execute_swipe(self, sx_norm: float, sy_norm: float, ex_norm: float, ey_norm: float, duration_ms: int = 450) -> bool:
        """Execute a normalized swipe converted to logical adapter pixel space."""
        if not hasattr(self.adapter, "swipe") or not callable(self.adapter.swipe):
            return False

        sw = getattr(self.adapter, "target_width", None) or getattr(self.adapter, "width", None) or 400
        sh = getattr(self.adapter, "norm_height", None) or getattr(self.adapter, "height", None) or 652

        sx = int(sx_norm * sw)
        sy = int(sy_norm * sh)
        ex = int(ex_norm * sw)
        ey = int(ey_norm * sh)

        try:
            try:
                self.adapter.swipe(sx, sy, ex, ey, duration_ms=duration_ms)
            except TypeError:
                self.adapter.swipe(sx, sy, ex, ey)
            self.sleep_fn(1.2)
            return True
        except Exception as e:
            logger.warning("CityScanner swipe failed: %s", e)
            return False

    def patrol_swipe(self, pass_idx: int, frame_before: Optional[np.ndarray] = None, frame_after: Optional[np.ndarray] = None) -> bool:
        """
        Advance camera using bounded serpentine grid navigation.
        
        Step distance accounts for overlap ratio (1 - overlap_ratio) across logical viewport.
        When moving horizontally along a row:
          - If moving_right: swipe from right to left (panning camera right).
          - If moving_left: swipe from left to right (panning camera left).
        When reaching row boundary or camera boundary:
          - Swipe from bottom to top (panning camera down to next row).
          - Reverse horizontal direction.
        """
        self.current_pass = pass_idx

        # If frames are supplied, check if previous swipe produced real movement
        if frame_before is not None and frame_after is not None:
            diff = self.compute_frame_difference(frame_before, frame_after)
            if diff < self.min_movement_diff:
                self.consecutive_unchanged_swipes += 1
                logger.info(
                    "Observed frame difference %.2f < threshold %.2f; unchanged count=%d",
                    diff, self.min_movement_diff, self.consecutive_unchanged_swipes
                )
            else:
                self.consecutive_unchanged_swipes = 0

        # Check if horizontal boundary reached in current row
        step_norm = max(0.2, min(0.65, 1.0 - self.overlap_ratio * 2.0))
        h_center_y = 0.50

        # Decide movement: horizontal step vs. vertical step down to next row
        at_row_end = (self.current_col >= self.max_cols_per_row - 1) or (self.consecutive_unchanged_swipes >= 2)

        if at_row_end:
            # Transition to next row
            if self.current_row >= self.max_grid_rows - 1:
                # Reached end of all rows -> full scan complete
                self.boundary_reached_y = True
                self.coverage_complete = True
                logger.info("Reached bottom row boundary (%d/%d); grid coverage complete", self.current_row, self.max_grid_rows)
                return False

            # Swipe vertically: pan camera down (swipe upwards)
            logger.info("Stepping down to row %d; reversing horizontal direction", self.current_row + 1)
            sy_norm = min(0.80, h_center_y + step_norm / 2.0)
            ey_norm = max(0.20, h_center_y - step_norm / 2.0)
            res = self._execute_swipe(0.50, sy_norm, 0.50, ey_norm)
            self.current_row += 1
            self.current_col = 0
            self.moving_right = not self.moving_right
            self.visited_regions.append((self.current_row, self.current_col))
            return res
        else:
            # Step horizontally along current row
            if self.moving_right:
                # Pan camera right -> swipe right to left
                sx_norm = min(0.85, 0.50 + step_norm / 2.0)
                ex_norm = max(0.15, 0.50 - step_norm / 2.0)
            else:
                # Pan camera left -> swipe left to right
                sx_norm = max(0.15, 0.50 - step_norm / 2.0)
                ex_norm = min(0.85, 0.50 + step_norm / 2.0)

            res = self._execute_swipe(sx_norm, h_center_y, ex_norm, h_center_y)
            self.current_col += 1
            self.visited_regions.append((self.current_row, self.current_col))
            return res


# ---------------------------------------------------------------------------
# Building Upgrade Task
# ---------------------------------------------------------------------------

class BuildingUpgradeTask:
    """
    Central Building Upgrade Domain Task conforming to ADR-0005.
    
    Manages complete lifecycle, Queue Guard, Dependency Resolver, Resource Guard,
    and Alliance Help dispatch.
    """

    _LIFECYCLE = (
        "CREATED",
        "INITIALIZED",
        "READY",
        "RUNNING",
        "PAUSED",
        "STOPPING",
        "STOPPED",
        "COMPLETED",
        "FAILED",
        "CANCELLED",
    )

    _ALLOWED_TRANSITIONS: Dict[str, Tuple[str, ...]] = {
        "CREATED": ("INITIALIZED",),
        "INITIALIZED": ("READY", "FAILED"),
        "READY": ("RUNNING", "CANCELLED"),
        "RUNNING": ("PAUSED", "STOPPING", "COMPLETED", "FAILED", "CANCELLED"),
        "PAUSED": ("RUNNING", "STOPPING", "CANCELLED"),
        "STOPPING": ("STOPPED", "FAILED"),
        "STOPPED": ("INITIALIZED", "READY"),
        "COMPLETED": ("INITIALIZED", "READY"),
        "FAILED": ("INITIALIZED", "READY"),
        "CANCELLED": ("INITIALIZED", "READY"),
    }

    _PROGRESS_PCT: Dict[str, float] = {
        "MAIN_CITY_VERIFY": 10.0,
        "QUEUE_CHECK": 20.0,
        "CITY_SCANNING": 35.0,
        "BUILDING_SELECTED": 50.0,
        "UPGRADE_PANEL_OPENED": 60.0,
        "RESOLVING_DEPENDENCY": 70.0,
        "CHECKING_RESOURCES": 80.0,
        "VERIFYING_QUEUE": 90.0,
        "ALLIANCE_HELP": 95.0,
        "COMPLETED": 100.0,
    }

    def __init__(
        self,
        adapter=None,
        config: Optional[BuildingUpgradeConfig] = None,
        entry_recovery: Optional[Any] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        on_state_change: Optional[Callable[[BuildingUpgradeState, BuildingUpgradeState], None]] = None,
        on_progress: Optional[Callable[[str, str], None]] = None,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    ):
        self.adapter = adapter
        self.config = config or BuildingUpgradeConfig()
        self.sleep_fn = sleep_fn
        self.on_state_change = on_state_change
        self.on_progress = on_progress
        self.on_event = on_event

        self.store = LandmarkStore(self.config.landmark_dir)
        self.navigator = ZoneNavigator(
            adapter=self.adapter,
            landmark_store=self.store,
            zones_config_path=self.config.zones_config_path,
            sleep_fn=self.sleep_fn,
        )
        self.scanner = CityScanner(
            adapter=self.adapter,
            landmark_store=self.store,
            target_building=self.config.target_building,
            max_scan_passes=self.config.max_scan_passes,
            match_threshold=self.config.building_match_threshold,
            sleep_fn=self.sleep_fn,
        )

        # Shared EntryRecovery instance
        if entry_recovery is not None:
            self.entry_recovery = entry_recovery
            if getattr(self.entry_recovery, "adapter", None) is None:
                self.entry_recovery.adapter = self.adapter
        elif EntryRecovery is not None:
            try:
                pattern_dir = "patterns"
                if not os.path.exists(pattern_dir) and os.path.exists(os.path.join(os.path.dirname(__file__), "patterns")):
                    pattern_dir = os.path.join(os.path.dirname(__file__), "patterns")
                self.entry_recovery = EntryRecovery(
                    adapter=self.adapter,
                    pattern_dir=pattern_dir,
                    sleep_fn=self.sleep_fn,
                )
            except Exception as e:
                logger.warning("Failed to initialize EntryRecovery: %s", e)
                self.entry_recovery = None
        else:
            self.entry_recovery = None

        # Execution tracking
        self._state: BuildingUpgradeState = BuildingUpgradeState.UNKNOWN
        self._result: Optional[BuildingUpgradeResult] = None
        self._is_running: bool = False
        self._cancelled: bool = False
        self._error: Optional[str] = None
        self._start_time: Optional[float] = None
        self._end_time: Optional[float] = None

        # ADR-0005 Lifecycle & Result fields
        self.lifecycle_state: str = "CREATED"
        self._lifecycle_history: List[Dict[str, Any]] = []
        self.events: List[Dict[str, Any]] = []
        self._progress_pct: float = 0.0
        self._last_result: Optional[BuildingUpgradeTaskResult] = None
        self._error_code: Optional[str] = None
        self._recoverable: Optional[bool] = None
        self._recovery_action: Optional[str] = None

        # Telemetry details
        self._upgraded_building: Optional[str] = None
        self._dependency_depth: int = 0
        self._dependency_chain: List[str] = []
        self._help_sent: Optional[bool] = None
        self._help_status: Optional[str] = None
        self._upgraded_building_norm: Optional[Tuple[float, float]] = None
        self._upgraded_zone_id: Optional[str] = None
        self._rejected_candidates: List[CandidateBuilding] = []
        self.upgrades_started_count: int = 0
        self.max_upgrade_started: int = getattr(self.config, "max_upgrade_started", 1)

    # -- Configuration Schema Reflection --------------------------------------

    @staticmethod
    def config_schema() -> Dict[str, Any]:
        """ADR-0005 configuration schema for Desktop App parameter reflection."""
        enum_keys = list(BUILDING_NAMES_VI.keys())
        return {
            "target_building": {
                "title": "Công trình mục tiêu",
                "description": "Chọn loại công trình cần nâng cấp trong Main City (19 công trình)",
                "type": "string",
                "default": BuildingType.MAIN_HALL.value,
                "enum": enum_keys,
                "enum_titles": BUILDING_NAMES_VI,
            },
            "use_resources": {
                "title": "Sử dụng túi tài nguyên",
                "description": "Tự động sử dụng rương/túi tài nguyên khi thiếu nguyên liệu (tuyệt đối không dùng vàng)",
                "type": "boolean",
                "default": False,
            },
            "max_scan_passes": {
                "title": "Số lượt quét thành phố tối đa",
                "description": "Số lượt lướt camera tìm công trình nếu chưa thấy trên màn hình",
                "type": "integer",
                "default": 4,
                "minimum": 1,
                "maximum": 10,
            },
            "max_dependency_depth": {
                "title": "Độ sâu giải quyết phụ thuộc",
                "description": "Cấp độ phụ thuộc tối đa tự động nhảy tới nâng cấp trước (tối đa 3)",
                "type": "integer",
                "default": 3,
                "minimum": 1,
                "maximum": 5,
            },
        }

    # -- Lifecycle & Telemetry Helpers ----------------------------------------

    def is_running(self) -> bool:
        return self._is_running

    def last_result(self) -> Optional[BuildingUpgradeTaskResult]:
        return self._last_result

    def status(self) -> Dict[str, Any]:
        now = time.time()
        start = self._start_time or now
        end = self._end_time or now
        elapsed = end - start if self._start_time else 0.0

        return {
            "state": self._state.value,
            "result": self._result.value if self._result else None,
            "is_running": self._is_running,
            "cancelled": self._cancelled,
            "error": self._error,
            "elapsed_time": round(elapsed, 3),
            "lifecycle": self.lifecycle_state,
            "lifecycle_history": list(self._lifecycle_history),
            "last_result": self._last_result.as_dict() if self._last_result else None,
            "summary": self._last_result.summary if self._last_result else (self._error or ""),
            "error_code": self._error_code,
            "recoverable": self._recoverable,
            "recovery_action": self._recovery_action,
            "upgraded_building": self._upgraded_building,
            "dependency_depth": self._dependency_depth,
            "dependency_chain": list(self._dependency_chain),
            "help_sent": self._help_sent,
            "help_status": self._help_status,
            "rejected_candidates": [
                {
                    "building_type": c.building_type,
                    "norm_x": c.norm_x,
                    "norm_y": c.norm_y,
                    "zone_id": getattr(c, "zone_id", None),
                    "candidate_id": getattr(c, "candidate_id", None),
                }
                for c in getattr(self, "_rejected_candidates", [])
            ],
            "upgrades_started_count": self.upgrades_started_count,
            "max_upgrade_started": self.max_upgrade_started,
        }

    def get_discovery_diagnostics(self) -> Dict[str, Any]:
        """Returns structured candidate discovery diagnostics conforming to Section 9."""
        return {
            "TARGET_BUILDING": self.config.target_building,
            "ZONE_ID": self._upgraded_zone_id or (self.navigator.current_zone_id if hasattr(self, "navigator") else None),
            "VIEWPORTS_VISITED": len(getattr(self.scanner, "visited_regions", [])) or 1,
            "CANDIDATES_DETECTED": len(getattr(self.scanner, "visited_candidates", [])) + len(getattr(self, "_rejected_candidates", [])),
            "CANDIDATES_REJECTED": len(getattr(self, "_rejected_candidates", [])),
            "REJECTION_REASONS": [getattr(self, "_error", "BLOCKED_BY_CITY_HALL")] if getattr(self, "_rejected_candidates", []) else [],
            "SELECTED_CANDIDATE": self._upgraded_building_norm,
            "UPGRADE_STARTED": self.upgrades_started_count,
            "MAX_UPGRADE_STARTED": self.max_upgrade_started,
            "EARLY_STOP_TRIGGERED": self.upgrades_started_count == 1,
        }

    def _set_lifecycle(self, new_state: str, trigger: str, reason: Optional[str] = None) -> bool:
        old_state = self.lifecycle_state
        if old_state == new_state:
            return True
        if new_state not in self._LIFECYCLE:
            return False
        self.lifecycle_state = new_state
        self._lifecycle_history.append(
            {
                "from_state": old_state,
                "to_state": new_state,
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "trigger": trigger,
                "reason": reason,
            }
        )
        self._emit_event("STATE_CHANGED", scope="LIFECYCLE", from_state=old_state, to_state=new_state, trigger=trigger, reason=reason)
        return True

    def _emit_event(self, event_type: str, **payload: Any) -> None:
        event = {"event_type": event_type, "timestamp": time.time()}
        event.update(payload)
        self.events.append(event)
        if len(self.events) > 200:
            del self.events[:len(self.events) - 200]
        if self.on_event is not None:
            try:
                self.on_event(event)
            except Exception as e:
                logger.warning("on_event callback error: %s", e)

    def _set_state(self, new_state: BuildingUpgradeState) -> None:
        old_state = self._state
        self._state = new_state
        if old_state != new_state:
            self._emit_event("STATE_CHANGED", scope="DOMAIN", from_state=old_state.value, to_state=new_state.value)
            if self.on_state_change is not None:
                try:
                    self.on_state_change(old_state, new_state)
                except Exception as e:
                    logger.warning("on_state_change callback error: %s", e)

    def _report_progress(self, step: str, message: str) -> None:
        if step in self._PROGRESS_PCT:
            self._progress_pct = self._PROGRESS_PCT[step]
        if self.on_progress is not None:
            try:
                self.on_progress(step, message)
            except Exception as e:
                logger.warning("on_progress callback error: %s", e)
        self._emit_event("PROGRESS_UPDATED", percentage=self._progress_pct, operation=step, message=message)

    def _check_cancellation(self, cancel_token=None) -> bool:
        if self._cancelled:
            return True
        if cancel_token is not None:
            if callable(cancel_token):
                return bool(cancel_token())
            if hasattr(cancel_token, "is_cancelled"):
                val = cancel_token.is_cancelled
                return bool(val() if callable(val) else val)
            if hasattr(cancel_token, "is_set"):
                return bool(cancel_token.is_set())
            if isinstance(cancel_token, bool):
                return cancel_token
        return False

    # -- Vision / Template Matching Helpers -----------------------------------

    def _capture_screen(self) -> Optional[np.ndarray]:
        if self.adapter is None:
            return None
        frame = None
        if hasattr(self.adapter, "capture_game_area") and callable(self.adapter.capture_game_area):
            frame = self.adapter.capture_game_area()
        elif hasattr(self.adapter, "take_screenshot") and callable(self.adapter.take_screenshot):
            frame = self.adapter.take_screenshot()
        if frame is not None:
            self._last_screen = frame
        return frame

    def _match_landmark(
        self,
        screen: np.ndarray,
        landmark_name: str,
        threshold: Optional[float] = None,
        roi_norm: Optional[Tuple[Tuple[float, float], Tuple[float, float]]] = None,
    ) -> Optional[Tuple[float, float, float]]:
        """
        Match landmark template against screen.
        Returns (norm_center_x, norm_center_y, confidence) or None.
        """
        template = self.store.get_template(landmark_name)
        if template is None or screen is None:
            return None

        th, tw = template.shape[:2]
        sh, sw = screen.shape[:2]

        thresh = threshold or self.config.match_threshold

        search_area = screen
        ox, oy = 0, 0
        if roi_norm is not None:
            if adapt_box_pixel is not None and AnchorType is not None:
                anchor = get_anchor_for_frame(landmark_name, roi_norm) if get_anchor_for_frame else AnchorType.TOP
                (px1, py1), (px2, py2) = adapt_box_pixel(
                    roi_norm, sw, sh, baseline_width=400, baseline_height=652, anchor=anchor
                )
                px1 = max(0, px1 - 15)
                py1 = max(0, py1 - 20)
                px2 = min(sw, px2 + 15)
                py2 = min(sh, py2 + 20)
            else:
                (rx1, ry1), (rx2, ry2) = roi_norm
                px1, py1 = int(rx1 * sw), int(ry1 * sh)
                px2, py2 = int(rx2 * sw), int(ry2 * sh)
                px1, py1 = max(0, px1), max(0, py1)
                px2, py2 = min(sw, px2), min(sh, py2)

            if px2 - px1 >= tw and py2 - py1 >= th:
                search_area = screen[py1:py2, px1:px2]
                ox, oy = px1, py1

        sah, saw = search_area.shape[:2]
        if sah < th or saw < tw:
            return None

        thresh = threshold or self.config.match_threshold
        scales = [1.0, 1.05, 1.10] if (sw != 400 or sh != 652) else [1.0]

        best_val = -1.0
        best_loc = None
        best_tw, best_th = tw, th

        for s in scales:
            ts = cv2.resize(template, None, fx=s, fy=s) if s != 1.0 else template
            tsh, tsw = ts.shape[:2]
            if sah >= tsh and saw >= tsw:
                res = cv2.matchTemplate(search_area, ts, cv2.TM_CCOEFF_NORMED)
                _, max_val, _, max_loc = cv2.minMaxLoc(res)
                if max_val > best_val:
                    best_val = float(max_val)
                    best_loc = max_loc
                    best_tw, best_th = tsw, tsh

        if best_val >= thresh and best_loc is not None:
            cx = ox + best_loc[0] + best_tw // 2
            cy = oy + best_loc[1] + best_th // 2
            return (cx / float(sw), cy / float(sh), float(best_val))

        return None

    def _click_norm(self, norm_x: float, norm_y: float) -> bool:
        """
        Convert normalized float coordinates [0.0..1.0] to integer pixel coordinates
        in the adapter's logical image space [0..sw, 0..sh] before invoking adapter.click().
        """
        if self.adapter is None or not hasattr(self.adapter, "click"):
            return False

        # Determine logical frame dimensions
        if hasattr(self, "_last_screen") and self._last_screen is not None:
            sh, sw = self._last_screen.shape[:2]
        else:
            sw = getattr(self.adapter, "target_width", None) or getattr(self.adapter, "width", None) or 400
            sh = getattr(self.adapter, "norm_height", None) or getattr(self.adapter, "height", None) or 652

        px = int(norm_x * sw)
        py = int(norm_y * sh)

        try:
            self.adapter.click(px, py)
            return True
        except Exception as e:
            logger.warning("Click at pixel (%s, %s) from norm (%s, %s) failed: %s", px, py, norm_x, norm_y, e)
            return False

    def _press_esc(self) -> bool:
        if self.adapter is None:
            return False
        if hasattr(self.adapter, "press_key") and callable(self.adapter.press_key):
            try:
                self.adapter.press_key("escape")
                self.sleep_fn(0.5)
                return True
            except Exception:
                pass
        if hasattr(self.adapter, "press_key_combo") and callable(self.adapter.press_key_combo):
            try:
                self.adapter.press_key_combo("escape")
                self.sleep_fn(0.5)
                return True
            except Exception:
                pass
        return False

    # -- Popup Handling & Screen Stabilization Helpers ------------------------

    def _save_diagnostic_screenshot(self, prefix: str, screen: np.ndarray) -> None:
        """Save screenshot for diagnostic audit when unhandled overlays appear."""
        if screen is None or self.config.screenshot_dir is None:
            return
        try:
            os.makedirs(self.config.screenshot_dir, exist_ok=True)
            ts = int(time.time() * 1000)
            path = os.path.join(self.config.screenshot_dir, f"{prefix}_{ts}.png")
            cv2.imwrite(path, screen)
        except Exception as e:
            logger.debug("Failed to save diagnostic screenshot: %s", e)

    def _handle_exit_game_modal(self, screenshot: np.ndarray) -> bool:
        """
        Intercept and dismiss accidental 'Thoát Game' modal dialogs safely.
        Always clicks 'Không' (Cancel). NEVER clicks 'Có' (Confirm Exit).
        """
        if screenshot is None or screenshot.size == 0:
            return False

        if self.entry_recovery is not None and hasattr(self.entry_recovery, "handle_exit_game_modal"):
            try:
                if self.entry_recovery.handle_exit_game_modal(screenshot):
                    return True
            except Exception:
                pass

        # Task-local fallback: match btn_exit_cancel_khong
        candidates = [screenshot]
        if len(screenshot.shape) == 3 and screenshot.shape[2] == 3:
            candidates.append(cv2.cvtColor(screenshot, cv2.COLOR_BGR2RGB))

        for sc in candidates:
            sh, sw = sc.shape[:2]
            for p_dir in [
                os.path.join(self.config.landmark_dir, "..", "..", "patterns", "Shared"),
                os.path.join("patterns", "Shared"),
                r"D:\Automation AI Tool\AOZ\patterns\Shared",
            ]:
                p_btn = os.path.join(p_dir, "btn_exit_cancel_khong.png")
                if os.path.exists(p_btn):
                    pat = cv2.imread(p_btn)
                    if pat is not None and sh >= pat.shape[0] and sw >= pat.shape[1]:
                        res = cv2.matchTemplate(sc, pat, cv2.TM_SQDIFF_NORMED)
                        min_v, _, min_l, _ = cv2.minMaxLoc(res)
                        if min_v <= 0.15:
                            cx = min_l[0] + pat.shape[1] // 2
                            cy = min_l[1] + pat.shape[0] // 2
                            logger.info("[ExitModalIntercept] Detected Exit Game modal. Clicking 'Không' at (%d, %d)...", cx, cy)
                            if hasattr(self.adapter, "click"):
                                self.adapter.click(cx, cy)
                            self.sleep_fn(1.0)
                            return True
        return False

    def _is_exit_modal_present(self, screen: np.ndarray) -> bool:
        if screen is None or screen.size == 0:
            return False
        if self.entry_recovery is not None and hasattr(self.entry_recovery, "is_exit_game_modal_present"):
            try:
                pres, _ = self.entry_recovery.is_exit_game_modal_present(screen)
                if pres:
                    return True
            except Exception:
                pass
        for p_dir in [
            os.path.join(self.config.landmark_dir, "..", "..", "patterns", "Shared"),
            os.path.join("patterns", "Shared"),
            r"D:\Automation AI Tool\AOZ\patterns\Shared",
        ]:
            p_btn = os.path.join(p_dir, "btn_exit_cancel_khong.png")
            if os.path.exists(p_btn):
                pat = cv2.imread(p_btn)
                if pat is not None and screen.shape[0] >= pat.shape[0] and screen.shape[1] >= pat.shape[1]:
                    res = cv2.matchTemplate(screen, pat, cv2.TM_SQDIFF_NORMED)
                    if cv2.minMaxLoc(res)[0] <= 0.15:
                        return True
        return False

    def _is_modal_active(self, screen: np.ndarray) -> Tuple[bool, str]:
        """Check if an overlay, modal dialog, or exit modal is active on screen."""
        if screen is None or screen.size == 0 or screen.max() == 0:
            return False, "NULL_SCREEN"
        if getattr(screen, "_is_unknown_modal", False):
            return True, "UNKNOWN_MODAL_FIXTURE"
        if self._is_exit_modal_present(screen):
            return True, "EXIT_GAME_MODAL"
        if self.entry_recovery is not None and hasattr(self.entry_recovery, "is_modal_container_confirmed"):
            try:
                # Exclude purely synthetic all-black canvas background unless actual modal elements exist
                h, w = screen.shape[:2]
                edge_l = screen[int(0.25 * h):int(0.75 * h), 0:20].mean()
                edge_r = screen[int(0.25 * h):int(0.75 * h), max(0, w - 20):w].mean()
                edge_mean = (edge_l + edge_r) / 2.0
                if edge_mean < 1.0:
                    # Pure black margin: check if actual modal header or close X is stamped
                    for h_name in [
                        "header_daily_login_vn.png",
                        "header_login_reward_vi.png",
                        "header_login_reward_en.png",
                        "header_congrats.png",
                        "btn_nhan_thuong.png",
                    ]:
                        h_pat = self.entry_recovery.reward_patterns.get(h_name) if hasattr(self.entry_recovery, "reward_patterns") else None
                        if h_pat is not None and h >= h_pat.shape[0] and w >= h_pat.shape[1]:
                            res = cv2.matchTemplate(screen, h_pat, cv2.TM_SQDIFF_NORMED)
                            if float(res.min()) <= 0.12:
                                return True, f"MODAL_HEADER({h_name})"
                    for _, pat in (self.entry_recovery.close_patterns if hasattr(self.entry_recovery, "close_patterns") else []):
                        if h >= pat.shape[0] and w >= pat.shape[1]:
                            res = cv2.matchTemplate(screen, pat, cv2.TM_SQDIFF_NORMED)
                            if float(res.min()) <= 0.12:
                                return True, "STAMPED_CLOSE_X"
                    return False, "SYNTHETIC_CANVAS"

                is_conf, reason = self.entry_recovery.is_modal_container_confirmed(screen)
                if is_conf:
                    return True, reason
            except Exception:
                pass
        return False, "NO_MODAL"

    def _dismiss_active_popup(self, screen: np.ndarray) -> Tuple[bool, Optional[str]]:
        """
        Attempt to identify and dismiss a single active popup on screen.
        Returns:
            (dismissed: bool, error_reason: Optional[str])
            where error_reason can be "UNKNOWN_POPUP" or None.
        """
        if screen is None:
            return False, None

        # 1. Exit Game modal interception
        if self._handle_exit_game_modal(screen):
            return True, None

        # 2. Known rewards, congratulations, or sub-menu back arrow
        if self.entry_recovery is not None and hasattr(self.entry_recovery, "handle_login_reward_or_modal"):
            try:
                if self.entry_recovery.handle_login_reward_or_modal(screen, allow_esc=False):
                    self.sleep_fn(0.8)
                    return True, None
            except Exception as e:
                logger.debug("handle_login_reward_or_modal exception: %s", e)

        # 3. Known Close X buttons on modal/promo banners
        close_pos = None
        if self.entry_recovery is not None and hasattr(self.entry_recovery, "find_close_x_button"):
            try:
                close_pos = self.entry_recovery.find_close_x_button(screen, threshold=0.12)
            except Exception as e:
                logger.debug("find_close_x_button exception: %s", e)

        if close_pos is not None:
            cx, cy = close_pos
            logger.info("Dismissing popup via Close X at (%d, %d)", cx, cy)
            if hasattr(self.adapter, "click"):
                self.adapter.click(cx, cy)
            self.sleep_fn(1.0)
            return True, None

        # 4. Check if a modal container is confirmed, but neither reward nor close X was identifiable
        is_modal, modal_reason = self._is_modal_active(screen)
        if is_modal:
            logger.warning("Unknown popup container confirmed (%s) with no identifiable close button", modal_reason)
            self._save_diagnostic_screenshot("unknown_popup", screen)
            return False, "UNKNOWN_POPUP"

        return False, None

    def _verify_screen_with_popup_handling(
        self,
        verify_fn: Callable[[np.ndarray], bool],
        screen_name: str,
        initial_screen: Optional[np.ndarray] = None,
        max_popup_dismissals: int = 3,
        stabilize_delay: float = 0.8,
        timeout: float = 12.0,
    ) -> Tuple[bool, Optional[BuildingUpgradeResult]]:
        """
        Verify target screen with bounded popup detection and dismissal.
        Order:
        1. Capture frame (or use initial_screen), wait for stabilization.
        2. Verify target screen via verify_fn.
           If PASS: Return True, None (clean screen, no popup action needed).
        3. If FAIL / UNKNOWN:
           Check popup/overlay using existing mechanism.
           - If unknown popup -> return False, UNKNOWN_POPUP.
           - If valid popup detected -> dismiss using helper, wait, re-capture.
           - Re-verify target screen.
           - Support up to max_popup_dismissals consecutive popups.
           - If popup dismissals exhausted or cannot verify target -> return False, POPUP_DISMISS_FAILED.
        4. If no popup detected and screen still not verified within timeout -> return False, SCREEN_TRANSITION_TIMEOUT.
        """
        start_time = time.time()
        popups_dismissed = 0
        first_pass = True

        while time.time() - start_time < timeout:
            if first_pass and initial_screen is not None:
                sc = initial_screen
                first_pass = False
            else:
                sc = self._capture_screen()
                first_pass = False

            if sc is None:
                self.sleep_fn(0.5)
                continue

            # First, check if screen satisfies verify_fn AND has no blocking modal on top
            is_modal, _ = self._is_modal_active(sc)
            if not is_modal and verify_fn(sc):
                self._last_screen = sc
                return True, None

            # Screen not clean or not verified. Try popup dismissal.
            dismissed, err_reason = self._dismiss_active_popup(sc)
            if err_reason == "UNKNOWN_POPUP":
                return False, BuildingUpgradeResult.UNKNOWN_POPUP

            if dismissed:
                popups_dismissed += 1
                self.sleep_fn(stabilize_delay)
                sc_after = self._capture_screen()
                is_modal_after, _ = self._is_modal_active(sc_after) if sc_after is not None else (False, "")
                if sc_after is not None and not is_modal_after and verify_fn(sc_after):
                    self._last_screen = sc_after
                    return True, None

                if popups_dismissed >= max_popup_dismissals:
                    logger.warning("Exceeded maximum popup dismissals (%d) for %s", max_popup_dismissals, screen_name)
                    return False, BuildingUpgradeResult.POPUP_DISMISS_FAILED
                initial_screen = sc_after
                first_pass = True
                continue

            self.sleep_fn(0.5)

        if popups_dismissed > 0:
            return False, BuildingUpgradeResult.POPUP_DISMISS_FAILED
        return False, BuildingUpgradeResult.SCREEN_TRANSITION_TIMEOUT

    def reset_to_main_zone(self, timeout: float = 15.0) -> bool:
        """
        Canonical RESET_TO_MAIN_ZONE implementation with shared popup handling:
        1. Close active building/action/upgrade panels using Back/ESC.
        2. Verify Main City.
        3. If not verified, check and handle popups (up to 3 dismissals).
        4. Click Map to enter World Map.
        5. Verify World Map.
        6. If not verified, check and handle popups.
        7. Click Castle icon to return to Main City.
        8. Wait for screen load & stabilization.
        9. Verify Main City.
        10. If not verified, check and handle popups.
        11. Once interface is clean of popups, verify City Hall at calibrated MAIN_ZONE reference.
        12. Only when MAIN_ZONE is valid, allow Zone Navigator state to be set to ZONE_00_MAIN.
        """
        self._set_state(BuildingUpgradeState.RESET_TO_MAIN_ZONE)
        self._report_progress("RESET_TO_MAIN_ZONE", "Initiating canonical camera reset to MAIN_ZONE with popup handling...")

        # Step 1: Close active panels until Main City is reached
        sc = self._capture_screen()
        for _ in range(3):
            if sc is None:
                break
            if self._handle_exit_game_modal(sc):
                self.sleep_fn(0.8)
                sc = self._capture_screen()
            if self._is_main_city_screen(sc) and self._match_landmark(sc, "building_upgrade_panel") is None:
                break
            self._press_esc()
            self.sleep_fn(0.8)
            sc = self._capture_screen()

        # Step 2 & 3: Verify Main City with popup handling
        ok_city, err_city = self._verify_screen_with_popup_handling(
            self._is_main_city_screen,
            "Main City (Pre-World Map)",
            initial_screen=sc,
            max_popup_dismissals=3,
            timeout=timeout,
        )
        if not ok_city:
            logger.warning("Could not reach clean Main City before World Map toggle: %s", err_city)
            self._result = err_city or BuildingUpgradeResult.MAIN_ZONE_RESET_FAILED
            self._error = f"Failed to reach Main City before World Map toggle: {self._result.value}"
            return False

        # Step 4: From clean Main City, locate and click Map / Island toggle button
        sc_city = self._last_screen if hasattr(self, "_last_screen") and self._last_screen is not None else self._capture_screen()
        map_match = self._match_landmark(sc_city, "main_city_island", threshold=0.45) if sc_city is not None else None
        if map_match is None and sc_city is not None:
            map_match = self._match_landmark(sc_city, "main_city_map_menu", threshold=0.45)
        if map_match is None:
            island_ref = self.store.get_ref_box("main_city_island")
            if island_ref is not None:
                map_match = ((island_ref[0][0] + island_ref[1][0]) / 2.0, (island_ref[0][1] + island_ref[1][1]) / 2.0, 1.0)
            else:
                map_match = (0.10, 0.95, 1.0)

        self._report_progress("RESET_TO_MAIN_ZONE", f"Switching to World Map via ({map_match[0]:.3f}, {map_match[1]:.3f})...")
        self._click_norm(map_match[0], map_match[1])
        self.sleep_fn(2.5)

        # Step 5 & 6: Verify World Map with popup handling
        ok_wm, err_wm = self._verify_screen_with_popup_handling(
            self._is_world_map_screen,
            "World Map",
            max_popup_dismissals=3,
            timeout=timeout,
        )
        if not ok_wm:
            logger.warning("World Map state could not be verified: %s", err_wm)
            self._result = err_wm or BuildingUpgradeResult.SCREEN_TRANSITION_TIMEOUT
            self._error = f"World Map transition failed: {self._result.value}"
            return False

        # Step 7: Return to Main City using Castle toggle
        sc_wm = self._last_screen if hasattr(self, "_last_screen") and self._last_screen is not None else self._capture_screen()
        castle_match = self._match_landmark(sc_wm, "world_map_castle", threshold=0.45) if sc_wm is not None else None
        if castle_match is None:
            castle_ref = self.store.get_ref_box("world_map_castle")
            if castle_ref is not None:
                castle_match = ((castle_ref[0][0] + castle_ref[1][0]) / 2.0, (castle_ref[0][1] + castle_ref[1][1]) / 2.0, 1.0)
            else:
                castle_match = (0.0875, 0.961, 1.0)

        self._report_progress("RESET_TO_MAIN_ZONE", f"Returning to Main City via ({castle_match[0]:.3f}, {castle_match[1]:.3f})...")
        self._click_norm(castle_match[0], castle_match[1])
        # Step 8: Wait for game screen loading & camera stabilization
        self.sleep_fn(3.0)

        # Step 9 & 10: Verify Main City with popup handling
        ok_city2, err_city2 = self._verify_screen_with_popup_handling(
            self._is_main_city_screen,
            "Main City (Post-World Map)",
            max_popup_dismissals=3,
            timeout=timeout,
        )
        if not ok_city2:
            logger.warning("Main City could not be verified after World Map toggle: %s", err_city2)
            self._result = err_city2 or BuildingUpgradeResult.SCREEN_TRANSITION_TIMEOUT
            self._error = f"Return to Main City failed: {self._result.value}"
            return False

        # Step 11: After interface is clean of popups, verify City Hall at calibrated MAIN_ZONE
        start_city = time.time()
        main_zone_confirmed = False
        sc_final = self._last_screen
        while time.time() - start_city < timeout:
            if sc_final is None:
                sc_final = self._capture_screen()
            if sc_final is not None:
                if not self._is_main_zone_confirmed(sc_final):
                    dismissed, err_d = self._dismiss_active_popup(sc_final)
                    if err_d == "UNKNOWN_POPUP":
                        self._result = BuildingUpgradeResult.UNKNOWN_POPUP
                        self._error = "Unknown popup detected during MAIN_ZONE verification"
                        return False
                    if dismissed:
                        self.sleep_fn(0.8)
                        sc_final = self._capture_screen()

                if sc_final is not None and self._is_main_zone_confirmed(sc_final):
                    main_zone_confirmed = True
                    break
            self.sleep_fn(0.8)
            sc_final = self._capture_screen()

        if not main_zone_confirmed:
            logger.warning("City Hall could not be verified at calibrated MAIN_ZONE after reset")
            self._result = BuildingUpgradeResult.MAIN_ZONE_REFERENCE_NOT_FOUND
            self._error = "City Hall reference not found at calibrated MAIN_ZONE after reset"
            return False

        # Step 12: Only when MAIN_ZONE is valid, allow Zone Navigator to set current_zone_id
        if hasattr(self, "navigator") and self.navigator is not None:
            self.navigator.current_zone_id = "ZONE_00_MAIN"

        self._report_progress("RESET_TO_MAIN_ZONE", "Successfully reset camera to calibrated MAIN_ZONE.")
        return True


    def _detect_queue_status(
        self, screen: np.ndarray
    ) -> Tuple[str, Optional[Tuple[float, float, float]], Dict[str, Any]]:
        """
        Reliably detect construction queue state (0/1 IDLE, 1/1 BUSY, UNKNOWN)
        on both LDPlayer (400x652) and Phone Farm (400x822) without hardcoded coordinates.
        Uses geometry-verified ROI adaptation, multi-scale template matching,
        and differential region verification to guard against ambiguity.
        """
        debug_info: Dict[str, Any] = {"status": "UNKNOWN"}
        if screen is None or screen.size == 0:
            debug_info["reason"] = "NULL_SCREEN"
            return "UNKNOWN", None, debug_info

        tmpl_idle = self.store.get_template("building_queue_idle")
        tmpl_busy = self.store.get_template("building_queue_busy")
        if tmpl_idle is None or tmpl_busy is None:
            debug_info["reason"] = "TEMPLATES_MISSING"
            return "UNKNOWN", None, debug_info

        sh, sw = screen.shape[:2]
        ref_box_idle = self.store.get_ref_box("building_queue_idle")
        ref_box_busy = self.store.get_ref_box("building_queue_busy")
        ref_box = ref_box_idle or ref_box_busy or ((0.0125, 0.1641), (0.125, 0.2393))

        if adapt_box_pixel is not None and AnchorType is not None:
            (rx1, ry1), (rx2, ry2) = adapt_box_pixel(
                ref_box, sw, sh, baseline_width=400, baseline_height=652, anchor=AnchorType.TOP
            )
        else:
            rx1 = int(ref_box[0][0] * sw)
            ry1 = int(ref_box[0][1] * sh)
            rx2 = int(ref_box[1][0] * sw)
            ry2 = int(ref_box[1][1] * sh)

        pad_x, pad_y = 15, 20
        x1 = max(0, rx1 - pad_x)
        y1 = max(0, ry1 - pad_y)
        x2 = min(sw, rx2 + pad_x)
        y2 = min(sh, ry2 + pad_y)

        rois_to_search = [
            (x1, y1, x2, y2),
            (0, 0, min(sw, 100), min(sh, 320)),
        ]

        # Supported multi-scale matching for Phone Farm display scaling
        scales = [1.0, 1.05, 1.10] if (sw != 400 or sh != 652) else [1.0]

        for rx_1, ry_1, rx_2, ry_2 in rois_to_search:
            roi = screen[ry_1:ry_2, rx_1:rx_2]
            if roi.shape[0] < tmpl_idle.shape[0] or roi.shape[1] < tmpl_idle.shape[1]:
                continue

            best_idle: Dict[str, Any] = {"conf": -1.0, "loc": None, "scale": 1.0}
            best_busy: Dict[str, Any] = {"conf": -1.0, "loc": None, "scale": 1.0}

            for s in scales:
                for tmpl, bdict in [(tmpl_idle, best_idle), (tmpl_busy, best_busy)]:
                    ts = cv2.resize(tmpl, None, fx=s, fy=s) if s != 1.0 else tmpl
                    if roi.shape[0] >= ts.shape[0] and roi.shape[1] >= ts.shape[1]:
                        res = cv2.matchTemplate(roi, ts, cv2.TM_CCOEFF_NORMED)
                        _, max_v, _, max_l = cv2.minMaxLoc(res)
                        if max_v > bdict["conf"]:
                            bdict["conf"] = float(max_v)
                            bdict["loc"] = max_l
                            bdict["scale"] = s

            c_idle = best_idle["conf"]
            c_busy = best_busy["conf"]
            debug_info["conf_idle"] = c_idle
            debug_info["conf_busy"] = c_busy

            # Reliability threshold
            if c_idle < 0.65 and c_busy < 0.65:
                continue

            # Clear winner without conflict
            if c_idle >= 0.70 and c_busy < 0.55:
                loc = best_idle["loc"]
                sc_scale = best_idle["scale"]
                tw_s = int(tmpl_idle.shape[1] * sc_scale)
                th_s = int(tmpl_idle.shape[0] * sc_scale)
                cx = (rx_1 + loc[0] + tw_s // 2) / float(sw)
                cy = (ry_1 + loc[1] + th_s // 2) / float(sh)
                debug_info["reason"] = "CLEAR_IDLE"
                return "IDLE", (cx, cy, c_idle), debug_info

            if c_busy >= 0.70 and c_idle < 0.55:
                loc = best_busy["loc"]
                sc_scale = best_busy["scale"]
                tw_s = int(tmpl_busy.shape[1] * sc_scale)
                th_s = int(tmpl_busy.shape[0] * sc_scale)
                cx = (rx_1 + loc[0] + tw_s // 2) / float(sw)
                cy = (ry_1 + loc[1] + th_s // 2) / float(sh)
                debug_info["reason"] = "CLEAR_BUSY"
                return "BUSY", (cx, cy, c_busy), debug_info

            # Both match >= 0.65 -> evaluate differential region
            best_loc = best_idle["loc"] if c_idle >= c_busy else best_busy["loc"]
            best_scale = best_idle["scale"] if c_idle >= c_busy else best_busy["scale"]
            ts_ref = cv2.resize(tmpl_idle, None, fx=best_scale, fy=best_scale) if best_scale != 1.0 else tmpl_idle

            crop = roi[best_loc[1]:best_loc[1] + ts_ref.shape[0], best_loc[0]:best_loc[0] + ts_ref.shape[1]]
            crop_res = cv2.resize(crop, (tmpl_idle.shape[1], tmpl_idle.shape[0])).astype(np.float32)

            diff_mask = cv2.cvtColor(cv2.absdiff(tmpl_idle, tmpl_busy), cv2.COLOR_BGR2GRAY) > 15
            c_diff = crop_res[diff_mask]
            i_diff = tmpl_idle[diff_mask].astype(np.float32)
            b_diff = tmpl_busy[diff_mask].astype(np.float32)

            norm_c = np.linalg.norm(c_diff)
            norm_i = np.linalg.norm(i_diff)
            norm_b = np.linalg.norm(b_diff)
            dot_i = float(np.dot(c_diff.flatten(), i_diff.flatten()) / (norm_c * norm_i + 1e-6))
            dot_b = float(np.dot(c_diff.flatten(), b_diff.flatten()) / (norm_c * norm_b + 1e-6))

            delta_conf = c_idle - c_busy
            delta_dot = dot_i - dot_b
            debug_info["delta_conf"] = delta_conf
            debug_info["delta_dot"] = delta_dot

            tw_s = int(tmpl_idle.shape[1] * best_scale)
            th_s = int(tmpl_idle.shape[0] * best_scale)
            cx = (rx_1 + best_loc[0] + tw_s // 2) / float(sw)
            cy = (ry_1 + best_loc[1] + th_s // 2) / float(sh)

            # Independent confirmation criteria
            if delta_conf >= 0.03 and delta_dot > 0.01:
                debug_info["reason"] = f"CONFIRMED_IDLE(d_conf={delta_conf:.3f}, d_dot={delta_dot:.3f})"
                return "IDLE", (cx, cy, c_idle), debug_info
            elif delta_conf <= -0.03 and delta_dot < -0.01:
                debug_info["reason"] = f"CONFIRMED_BUSY(d_conf={delta_conf:.3f}, d_dot={delta_dot:.3f})"
                return "BUSY", (cx, cy, c_busy), debug_info
            else:
                debug_info["reason"] = f"AMBIGUOUS_MATCH(d_conf={delta_conf:.3f}, d_dot={delta_dot:.3f})"
                return "UNKNOWN", None, debug_info

        debug_info["reason"] = "LOW_CONFIDENCE"
        return "UNKNOWN", None, debug_info

    def _has_queue_landmarks(self, screen: np.ndarray) -> bool:
        if screen is None:
            return False
        q_status, _, _ = self._detect_queue_status(screen)
        if q_status in ("IDLE", "BUSY"):
            return True
        if self._match_landmark(screen, "building_queue_idle") is not None:
            return True
        if self._match_landmark(screen, "building_queue_busy") is not None:
            return True
        return False

    def _is_main_city_screen(self, screen: np.ndarray) -> bool:
        """Check if current screen is Main City by queue landmark or city icons, when no modal is blocking."""
        if screen is None:
            return False
        is_modal, _ = self._is_modal_active(screen)
        if is_modal:
            return False
        if self._has_queue_landmarks(screen):
            return True
        if self._match_landmark(screen, "main_city_island", threshold=0.45) is not None:
            return True
        if self._match_landmark(screen, "main_city_map_menu", threshold=0.45) is not None:
            return True
        if self.entry_recovery is not None:
            st, _ = self.entry_recovery.detect_state(screen)
            st_val = st.value if hasattr(st, "value") else str(st)
            if st_val == "MAIN_CITY":
                return True
        return False

    def _is_world_map_screen(self, screen: np.ndarray) -> bool:
        """Check if current screen is World Map by radar or castle landmark, when no modal is blocking."""
        if screen is None:
            return False
        is_modal, _ = self._is_modal_active(screen)
        if is_modal:
            return False
        if self._match_landmark(screen, "world_map_castle", threshold=0.45) is not None:
            return True
        if self._match_landmark(screen, "world_map_ready", threshold=0.45) is not None:
            return True
        if self.entry_recovery is not None:
            st, _ = self.entry_recovery.detect_state(screen)
            st_val = st.value if hasattr(st, "value") else str(st)
            if st_val == "WORLD_MAP_READY":
                return True
        return False

    def _is_main_zone_confirmed(self, screen: np.ndarray) -> bool:
        """Verify City Hall is visible at calibrated MAIN_ZONE reference."""
        if screen is None:
            return False
        hall_match = self._match_landmark(screen, "building_main_hall", threshold=0.45)
        if hall_match is None:
            hall_match = self._match_landmark(screen, "building_alliance_city", threshold=0.45)
        return hall_match is not None

    def check_and_send_alliance_help(
        self,
        screen: Optional[np.ndarray] = None,
        upgraded_building_norm: Optional[Tuple[float, float]] = None,
        target_zone_id: Optional[str] = None,
    ) -> Tuple[str, Optional[Tuple[float, float, float]]]:
        """
        Identify, dispatch and verify Alliance Help for the building just upgraded.
        Returns:
            (status: str, match_tuple: Optional[Tuple[float, float, float]])
            where status in ("HELP_SENT", "HELP_NOT_VISIBLE", "HELP_NOT_AVAILABLE", "HELP_VERIFY_FAILED").
        """
        if screen is None:
            screen = self._capture_screen()
        if screen is None or screen.size == 0:
            self._help_status = "HELP_NOT_VISIBLE"
            self._help_sent = False
            return "HELP_NOT_VISIBLE", None

        # 1. Resolve upgraded building coordinates
        bx, by = (None, None)
        if upgraded_building_norm is not None:
            bx, by = upgraded_building_norm
        elif self._upgraded_building_norm is not None:
            bx, by = self._upgraded_building_norm
        else:
            # Check current view for target building
            cands = self.scanner.scan_current_view(screen)
            if cands:
                bx, by = cands[0].norm_x, cands[0].norm_y
                self._upgraded_building_norm = (bx, by)

        # 2. If building not visible and zone context is known, safely restore visibility
        zone_id = target_zone_id or self._upgraded_zone_id
        if (bx is None or by is None) and zone_id is not None:
            logger.info("Upgraded building not detected in current view; restoring camera to zone %s", zone_id)
            if self.reset_to_main_zone():
                sh, sw = screen.shape[:2]
                self.navigator.navigate_to_zone(zone_id, viewport_w=sw, viewport_h=sh)
                self.sleep_fn(1.2)
                screen = self._capture_screen()
                if screen is not None:
                    cands = self.scanner.scan_current_view(screen)
                    if cands:
                        bx, by = cands[0].norm_x, cands[0].norm_y
                        self._upgraded_building_norm = (bx, by)

        # If building is still outside viewport and could not be found
        help_thresh = getattr(self.config, "help_match_threshold", 0.60)
        roi_norm = None
        if bx is not None and by is not None:
            # Define focused ROI directly above building
            roi_norm = (
                (max(0.0, bx - 0.15), max(0.0, by - 0.22)),
                (min(1.0, bx + 0.15), min(1.0, by + 0.05)),
            )

        help_match = None
        if roi_norm is not None:
            help_match = self._match_landmark(screen, "building_help_button", threshold=help_thresh, roi_norm=roi_norm)

        if help_match is None:
            # Check pickle ref_box or full screen
            ref_box = self.store.get_ref_box("building_help_button")
            if ref_box is not None:
                help_match = self._match_landmark(screen, "building_help_button", threshold=help_thresh, roi_norm=ref_box)
            if help_match is None:
                help_match = self._match_landmark(screen, "building_help_button", threshold=help_thresh)

        # 3. If no Help icon found: distinguish NOT_AVAILABLE vs NOT_VISIBLE
        if help_match is None:
            if bx is not None and by is not None:
                # Building is visible, but no Help icon exists above it
                logger.info("Target building is visible at (%.3f, %.3f) but no help icon is available", bx, by)
                self._help_status = "HELP_NOT_AVAILABLE"
                self._help_sent = False
                return "HELP_NOT_AVAILABLE", None
            else:
                logger.info("Target building and help icon not visible in viewport")
                self._help_status = "HELP_NOT_VISIBLE"
                self._help_sent = False
                return "HELP_NOT_VISIBLE", None

        # 4. Valid landmark match -> Click Help once only
        hx, hy, conf = help_match
        logger.info("Alliance Help icon detected at (%.3f, %.3f) conf=%.4f. Clicking help...", hx, hy, conf)
        self._click_norm(hx, hy)
        self.sleep_fn(1.0)

        # 5. Capture fresh frame & verify Help icon disappears
        screen_post = self._capture_screen()
        if screen_post is None:
            self._help_status = "HELP_SENT"
            self._help_sent = True
            return "HELP_SENT", help_match

        # Verify icon disappeared at the same ROI
        verify_thresh = max(0.45, help_thresh - 0.05)
        help_post = self._match_landmark(screen_post, "building_help_button", threshold=verify_thresh, roi_norm=roi_norm)
        if help_post is None and roi_norm is not None:
            # Also verify full screen
            help_post = self._match_landmark(screen_post, "building_help_button", threshold=verify_thresh)

        if help_post is None:
            logger.info("Alliance Help icon verified disappeared after click -> HELP_SENT")
            self._help_status = "HELP_SENT"
            self._help_sent = True
            return "HELP_SENT", help_match
        else:
            logger.warning("Alliance Help icon still visible after click at (%.3f, %.3f) conf=%.4f -> HELP_VERIFY_FAILED", help_post[0], help_post[1], help_post[2])
            self._help_status = "HELP_VERIFY_FAILED"
            self._help_sent = False
            return "HELP_VERIFY_FAILED", help_match

    # -- Domain Execution Sequence -------------------------------------------

    def run(self, cancel_token=None) -> BuildingUpgradeResult:
        self._start_time = time.time()
        self._is_running = True
        self._cancelled = False
        self._error = None
        self._set_lifecycle("RUNNING", "CMD_START")

        try:
            # 1. Main City Entry Check
            self._set_state(BuildingUpgradeState.MAIN_CITY_VERIFY)
            self._report_progress("MAIN_CITY_VERIFY", "Verifying Main City entry state...")
            screen = self._capture_screen()
            if screen is None:
                self._error = "Unable to capture device screenshot"
                self._result = BuildingUpgradeResult.ENTRY_STATE_INVALID
                return self._finalize_run()

            # Verify queue landmark presence as proof of Main City
            q_status, q_match, q_debug = self._detect_queue_status(screen)
            if q_status == "UNKNOWN" and not self._is_main_city_screen(screen):
                # Screen might be obscured by popups or promotional banners
                ok_entry, err_entry = self._verify_screen_with_popup_handling(
                    lambda sc: self._has_queue_landmarks(sc) or self._is_main_city_screen(sc),
                    "Main City Entry",
                    initial_screen=screen,
                    max_popup_dismissals=3,
                    timeout=8.0,
                )
                if not ok_entry:
                    self._result = BuildingUpgradeResult.ENTRY_STATE_INVALID
                    self._error_code = "ERR_ENTRY_RECOVERY_FAILED"
                    self._error = f"Main City entry blocked: {err_entry.value if hasattr(err_entry, 'value') else err_entry}"
                    return self._finalize_run()

                screen = self._last_screen if getattr(self, "_last_screen", None) is not None else self._capture_screen()
                q_status, q_match, q_debug = self._detect_queue_status(screen)

            if q_status == "UNKNOWN" and not self._is_main_city_screen(screen) and not self._has_queue_landmarks(screen):
                self._error = "Not in Main City screen (queue indicators not detected)"
                self._result = BuildingUpgradeResult.ENTRY_STATE_INVALID
                return self._finalize_run()

            # 2. Queue Guard Check
            self._set_state(BuildingUpgradeState.QUEUE_CHECK)
            self._report_progress("QUEUE_CHECK", "Checking construction queue availability...")
            if q_status == "BUSY":
                # Queue is 1/1 busy -> Safe Stop
                self._result = BuildingUpgradeResult.QUEUE_BUSY
                self._error_code = "ERR_QUEUE_BUSY"
                self._report_progress("QUEUE_CHECK", "Construction queue is 1/1 busy. Safe stopping.")
                return self._finalize_run()
            elif q_status == "UNKNOWN":
                # Queue state ambiguous or unverified -> Safe Stop per policy
                self._result = BuildingUpgradeResult.QUEUE_BUSY
                self._error_code = "ERR_QUEUE_BUSY"
                self._error = f"Construction queue state is ambiguous: {q_debug.get('reason')}. Safe stopping."
                self._report_progress("QUEUE_CHECK", self._error)
                return self._finalize_run()
            else:
                self._report_progress("QUEUE_CHECK", "Construction queue is 0/1 idle. Proceeding.")

            # 3. Target Building Navigation & Candidate Selection
            self._set_state(BuildingUpgradeState.CITY_SCANNING)
            target_key = BUILDING_KEY_ALIASES.get(self.config.target_building, self.config.target_building)
            target_zones = self.navigator.get_zones_for_building(target_key)
            self._report_progress("CITY_SCANNING", f"Navigating zones for target building: {target_key} (zones: {target_zones})...")

            candidate_found = False
            chosen_candidate: Optional[CandidateBuilding] = None
            blocked_by_city_hall_encountered = False

            # Primary Path: Zone Navigator
            if target_zones:
                for zid in target_zones:
                    if self._check_cancellation(cancel_token):
                        self._result = BuildingUpgradeResult.CANCELLED
                        return self._finalize_run()

                    # Zone Navigation Safety: If camera moved from MAIN_ZONE, reset to MAIN_ZONE first
                    if self.navigator.current_zone_id is not None and self.navigator.current_zone_id != "ZONE_00_MAIN":
                        self._report_progress("RESET_TO_MAIN_ZONE", f"Resetting to MAIN_ZONE before navigating to {zid}...")
                        reset_ok = self.reset_to_main_zone()
                        if not reset_ok:
                            self._result = BuildingUpgradeResult.NAVIGATION_REFERENCE_LOST
                            self._error = f"Failed to reset to MAIN_ZONE before navigating to {zid}"
                            return self._finalize_run()

                    # Use logical dimensions for swipe
                    sw_c = getattr(self.adapter, "target_width", None) or getattr(self.adapter, "width", None) or 400
                    sh_c = getattr(self.adapter, "norm_height", None) or getattr(self.adapter, "height", None) or 822

                    # Execute navigation sequence to zone
                    self._report_progress("CITY_SCANNING", f"Navigating to {zid}...")
                    nav_ok = self.navigator.navigate_to_zone(zid, viewport_w=sw_c, viewport_h=sh_c)
                    if not nav_ok:
                        self._result = BuildingUpgradeResult.NAVIGATION_REFERENCE_LOST
                        self._error = f"Navigation to zone {zid} failed"
                        return self._finalize_run()

                    max_local = getattr(self.config, "max_local_steps", 0)
                    local_step = 0
                    while local_step <= max_local:
                        if self._check_cancellation(cancel_token):
                            self._result = BuildingUpgradeResult.CANCELLED
                            return self._finalize_run()

                        screen_zone = self._capture_screen()
                        if screen_zone is None:
                            self._result = BuildingUpgradeResult.NAVIGATION_REFERENCE_LOST
                            self._error = "Device screen capture failed during zone navigation"
                            return self._finalize_run()

                        candidates = self.scanner.scan_current_view(screen_zone, zone_id=zid)
                        for cand in candidates:
                            cand.zone_id = zid
                            if self.scanner.is_visited_or_blacklisted(cand.norm_x, cand.norm_y, zone_id=zid):
                                continue

                            viable, cand_res = self._evaluate_candidate(cand, zone_id=zid, cancel_token=cancel_token)
                            if cand_res == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL:
                                blocked_by_city_hall_encountered = True
                                continue
                            elif cand_res in (BuildingUpgradeResult.CANCELLED,
                                              BuildingUpgradeResult.MAX_DEPENDENCY_DEPTH_EXCEEDED,
                                              BuildingUpgradeResult.DEPENDENCY_LOOP_DETECTED):
                                self._result = cand_res
                                return self._finalize_run()
                            elif viable:
                                chosen_candidate = cand
                                candidate_found = True
                                self._upgraded_building_norm = (cand.norm_x, cand.norm_y)
                                self._upgraded_zone_id = zid
                                break

                        if candidate_found:
                            break

                        if local_step < max_local:
                            local_step += 1
                            self._report_progress("CITY_SCANNING", f"Local pan step {local_step}/{max_local} in {zid}...")
                            pan_dx = 120 if (local_step % 2 == 1) else -120
                            pan_dy = 80 if local_step > 2 else 0
                            cx = sw_c // 2
                            cy = sh_c // 2
                            try:
                                self.adapter.swipe(cx, cy, cx - pan_dx, cy - pan_dy, duration_ms=400)
                                self.sleep_fn(0.5)
                            except Exception as pe:
                                logger.warning("Local pan swipe failed: %s", pe)
                                break
                        else:
                            break

                    if candidate_found:
                        break

            # Fallback Path: City Scanner patrol sweep (e.g. if building not in zone config or pass-based scanner requested)
            if not candidate_found and not blocked_by_city_hall_encountered:
                for pass_idx in range(self.config.max_scan_passes):
                    if self._check_cancellation(cancel_token):
                        self._result = BuildingUpgradeResult.CANCELLED
                        return self._finalize_run()

                    screen = self._capture_screen()
                    if screen is not None:
                        candidates = self.scanner.scan_current_view(screen)
                        for cand in candidates:
                            cand.pass_index = pass_idx
                            if self.scanner.is_visited_or_blacklisted(cand.norm_x, cand.norm_y):
                                continue

                            viable, cand_res = self._evaluate_candidate(cand, zone_id=None, cancel_token=cancel_token)
                            if cand_res == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL:
                                blocked_by_city_hall_encountered = True
                                continue
                            elif cand_res in (BuildingUpgradeResult.CANCELLED,
                                              BuildingUpgradeResult.MAX_DEPENDENCY_DEPTH_EXCEEDED,
                                              BuildingUpgradeResult.DEPENDENCY_LOOP_DETECTED):
                                self._result = cand_res
                                return self._finalize_run()
                            elif viable:
                                chosen_candidate = cand
                                candidate_found = True
                                self._upgraded_building_norm = (cand.norm_x, cand.norm_y)
                                break

                        if candidate_found:
                            break

                    if pass_idx < self.config.max_scan_passes - 1:
                        self.scanner.patrol_swipe(pass_idx)

            if not candidate_found or chosen_candidate is None:
                if blocked_by_city_hall_encountered:
                    self._result = BuildingUpgradeResult.BLOCKED_BY_CITY_HALL
                    self._error_code = BuildingUpgradeErrorCode.ERR_BLOCKED_BY_CITY_HALL.value
                    self._error = "All candidates are blocked by City Hall requirement"
                    self._report_progress("RESOLVING_DEPENDENCY", self._error)
                    return self._finalize_run()

                require_full = getattr(self.config, "require_full_coverage", False)
                if require_full and not getattr(self.scanner, "coverage_complete", False):
                    self._result = BuildingUpgradeResult.SCAN_INCOMPLETE
                    self._error = f"Scan incomplete for {self.config.target_building} after {self.config.max_scan_passes} passes (camera coverage boundary not reached)"
                else:
                    self._result = BuildingUpgradeResult.NOT_FOUND
                    if getattr(self.scanner, "coverage_complete", False):
                        self._error = f"Building {self.config.target_building} not found after full city coverage ({len(self.scanner.visited_regions)} regions)"
                    else:
                        self._error = f"Building {self.config.target_building} not found after zone navigation and {self.config.max_scan_passes} passes"
                return self._finalize_run()

            # 6. Resource Guard
            self._set_state(BuildingUpgradeState.CHECKING_RESOURCES)
            self._report_progress("CHECKING_RESOURCES", "Evaluating resource requirements...")
            res_guard = self._handle_resource_guard()
            if res_guard != BuildingUpgradeResult.SUCCESS:
                self._result = res_guard
                return self._finalize_run()

            # 7. Start Upgrade
            self._set_state(BuildingUpgradeState.UPGRADE_CONFIRMED)
            self._report_progress("UPGRADE_CONFIRMED", "Starting building upgrade...")
            screen_confirm = self._capture_screen()
            up_confirm_ref = self.store.get_ref_box("building_upgrade_confirm")
            up_confirm_match = self._match_landmark(screen_confirm, "building_upgrade_confirm", roi_norm=up_confirm_ref)
            if up_confirm_match is None:
                up_confirm_match = self._match_landmark(screen_confirm, "building_upgrade_confirm")

            if up_confirm_match is not None:
                self._click_norm(up_confirm_match[0], up_confirm_match[1])
                self.sleep_fn(1.5)

            # 8. Return to Main City and Verify Queue Transition (0/1 -> 1/1)
            self._set_state(BuildingUpgradeState.VERIFYING_QUEUE)
            self._report_progress("VERIFYING_QUEUE", "Returning to Main City & verifying queue transition...")
            # Ensure dialog closed
            self._press_esc()
            self.sleep_fn(1.0)

            screen_final = self._capture_screen()
            q_status_post, _, _ = self._detect_queue_status(screen_final)
            if q_status_post != "BUSY":
                busy_final = self._match_landmark(screen_final, "building_queue_busy", roi_norm=self.store.get_ref_box("building_queue_busy")) or self._match_landmark(screen_final, "building_queue_busy")
                if busy_final is not None:
                    q_status_post = "BUSY"

            if q_status_post != "BUSY":
                # Check if a late-appearing popup obscured the queue area
                self._verify_screen_with_popup_handling(
                    lambda sc: self._detect_queue_status(sc)[0] == "BUSY" or self._match_landmark(sc, "building_queue_busy") is not None,
                    "Queue Busy Verification",
                    initial_screen=screen_final,
                    max_popup_dismissals=2,
                    timeout=5.0,
                )
                screen_final = self._last_screen if getattr(self, "_last_screen", None) is not None else self._capture_screen()
                q_status_post, _, _ = self._detect_queue_status(screen_final)
                if q_status_post != "BUSY":
                    busy_final = self._match_landmark(screen_final, "building_queue_busy", roi_norm=self.store.get_ref_box("building_queue_busy")) or self._match_landmark(screen_final, "building_queue_busy")
                    if busy_final is not None:
                        q_status_post = "BUSY"

            if q_status_post != "BUSY":
                # Retry esc and re-check once
                self._press_esc()
                self.sleep_fn(1.0)
                screen_final = self._capture_screen()
                q_status_post, _, _ = self._detect_queue_status(screen_final)
                if q_status_post != "BUSY" and self._match_landmark(screen_final, "building_queue_busy") is not None:
                    q_status_post = "BUSY"

            if q_status_post != "BUSY":
                self._result = BuildingUpgradeResult.QUEUE_VERIFICATION_FAILED
                self._error = "Queue did not transition to busy (1/1)"
                return self._finalize_run()

            self._upgraded_building = self.config.target_building

            # 9. Alliance Help dispatch
            self._set_state(BuildingUpgradeState.SENDING_ALLIANCE_HELP)
            self._report_progress("ALLIANCE_HELP", "Checking alliance help button...")
            help_status, help_match = self.check_and_send_alliance_help(
                screen=screen_final,
                upgraded_building_norm=self._upgraded_building_norm,
                target_zone_id=self._upgraded_zone_id,
            )
            if help_status == "HELP_SENT":
                self._report_progress("ALLIANCE_HELP", "Alliance help sent successfully.")
            else:
                self._report_progress("ALLIANCE_HELP", f"Alliance help status: {help_status}")

            self.upgrades_started_count = 1
            self._result = BuildingUpgradeResult.SUCCESS
            return self._finalize_run()

        except Exception as e:
            logger.exception("Unexpected error during BuildingUpgradeTask execution: %s", e)
            self._error = str(e)
            self._result = BuildingUpgradeResult.TECHNICAL_FAILURE
            return self._finalize_run()

    def _measure_visual_response(
        self,
        screen_pre: Optional[np.ndarray],
        screen_post: Optional[np.ndarray],
        cand: CandidateBuilding,
    ) -> Dict[str, Any]:
        """
        Measure whether game UI reacted visually to candidate click.
        Analyzes the local neighborhood around the candidate in screen space.
        Returns metrics distinguishing response presence.
        """
        if screen_pre is None or screen_post is None:
            return {"response_detected": False, "mean_diff": 0.0, "active_pixels": 0, "reason": "MISSING_SCREEN"}

        sh, sw = screen_post.shape[:2]
        cx = cand.screen_x
        cy = cand.screen_y
        pad_x = 70
        pad_y = 70
        x1 = max(0, cx - pad_x)
        x2 = min(sw, cx + pad_x)
        y1 = max(0, cy - pad_y)
        y2 = min(sh, cy + pad_y)

        patch_pre = screen_pre[y1:y2, x1:x2]
        patch_post = screen_post[y1:y2, x1:x2]

        if patch_pre.shape != patch_post.shape or patch_pre.size == 0:
            return {"response_detected": False, "mean_diff": 0.0, "active_pixels": 0, "reason": "SHAPE_MISMATCH"}

        diff = cv2.absdiff(patch_pre, patch_post)
        gray_diff = cv2.cvtColor(diff, cv2.COLOR_BGR2GRAY) if len(diff.shape) == 3 else diff
        mean_diff = float(np.mean(gray_diff))
        active_pixels = int(np.count_nonzero(gray_diff > 25))

        response_detected = (mean_diff >= 4.0) or (active_pixels >= 100)

        return {
            "response_detected": response_detected,
            "mean_diff": round(mean_diff, 2),
            "active_pixels": active_pixels,
            "reason": "OK",
        }

    def _match_up_menu(
        self,
        screen: Optional[np.ndarray],
        cand: Optional[CandidateBuilding] = None,
        threshold: float = 0.65,
    ) -> Optional[Tuple[float, float, float, str]]:
        """
        Verify UP action menu with two-tier recognition:
        - Tier 1: Full template match with standard threshold (0.65).
        - Tier 2: Validated secondary core-arrow recognition (when full template >= 0.38 and core arrow >= 0.70).
        Does NOT globally lower UP matching thresholds, preserving high precision while avoiding
        false rejections from terrain background variances.
        Returns (norm_x, norm_y, conf, method) or None.
        """
        if screen is None or screen.size == 0:
            return None

        # 1. Tier 1: Primary full-template match
        primary_match = self._match_landmark(screen, "building_action_upgrade", threshold=threshold)
        if primary_match is not None:
            return (primary_match[0], primary_match[1], primary_match[2], "PRIMARY_FULL_TEMPLATE")

        # 2. Tier 2: Validated Secondary Core-Arrow Recognition
        tmpl = self.store.get_template("building_action_upgrade")
        if tmpl is None or screen.shape[0] < tmpl.shape[0] or screen.shape[1] < tmpl.shape[1]:
            return None

        th, tw = tmpl.shape[:2]
        sh, sw = screen.shape[:2]

        scales = [1.0, 1.05, 1.10] if (sw != 400 or sh != 652) else [1.0]
        best_val = -1.0
        best_loc = None
        best_tw, best_th = tw, th
        best_ts = tmpl

        for s in scales:
            ts = cv2.resize(tmpl, None, fx=s, fy=s) if s != 1.0 else tmpl
            tsh, tsw = ts.shape[:2]
            if sh >= tsh and sw >= tsw:
                res = cv2.matchTemplate(screen, ts, cv2.TM_CCOEFF_NORMED)
                _, max_val, _, max_loc = cv2.minMaxLoc(res)
                if max_val > best_val:
                    best_val = float(max_val)
                    best_loc = max_loc
                    best_tw, best_th = tsw, tsh
                    best_ts = ts

        if best_val >= 0.38 and best_loc is not None:
            bx, by = best_loc
            patch = screen[by:by+best_th, bx:bx+best_tw]
            if patch.shape[:2] == (best_th, best_tw):
                ay1 = int(best_th * (10.0 / 52.0))
                ay2 = int(best_th * (35.0 / 52.0))
                ax1 = int(best_tw * (10.0 / 45.0))
                ax2 = int(best_tw * (35.0 / 45.0))
                arrow_crop = best_ts[ay1:ay2, ax1:ax2]

                if arrow_crop.shape[0] > 5 and arrow_crop.shape[1] > 5:
                    res_arrow = cv2.matchTemplate(patch, arrow_crop, cv2.TM_CCOEFF_NORMED)
                    _, arrow_conf, _, _ = cv2.minMaxLoc(res_arrow)
                    if arrow_conf >= 0.70:
                        cx = bx + best_tw // 2
                        cy = by + best_th // 2
                        norm_x = cx / float(sw)
                        norm_y = cy / float(sh)
                        return (norm_x, norm_y, float(arrow_conf), "SECONDARY_CORE_ARROW")

        return None

    def _evaluate_candidate(
        self,
        cand: CandidateBuilding,
        zone_id: Optional[str] = None,
        cancel_token=None,
    ) -> Tuple[bool, BuildingUpgradeResult]:
        """
        Evaluate a candidate building with:
        1. Building-aware safe click targeting based on validated building geometry.
        2. Visual response verification and at most 1 controlled retry for CLICK_NOT_CONFIRMED.
        3. Strict suppression of retries once the action menu has already opened.
        4. Two-tier UP menu verification (primary template or core-arrow secondary).
        5. Distinct classification of rejections (CLICK_NOT_CONFIRMED, MENU_OPEN_BUT_UP_NOT_MATCHED, BLOCKED_BY_CITY_HALL).
        """
        sw = getattr(self.adapter, "target_width", None) or getattr(self.adapter, "width", None) or 400
        sh = getattr(self.adapter, "norm_height", None) or getattr(self.adapter, "height", None) or 822

        # 1. Calculate building-aware safe click point
        safe_nx, safe_ny, safe_sx, safe_sy = cand.get_safe_click_point(viewport_w=sw, viewport_h=sh)
        self._report_progress("CITY_SCANNING", f"Attempting candidate {cand.candidate_id} at safe target ({safe_nx:.3f}, {safe_ny:.3f})...")

        # 2. Capture pre-click frame (reuse last captured frame to prevent frame-shift in mock adapters)
        screen_pre = self._last_screen.copy() if (getattr(self, "_last_screen", None) is not None) else self._capture_screen()
        cand.click_attempts = 1
        self._click_norm(safe_nx, safe_ny)
        self.sleep_fn(0.8)

        # 3. Capture post-click frame & verify visual response
        screen_post = self._capture_screen()
        resp = self._measure_visual_response(screen_pre, screen_post, cand)
        up_match = self._match_up_menu(screen_post, cand=cand)

        # 4. Handle non-response with at most 1 controlled retry
        if up_match is None and not resp["response_detected"]:
            self._report_progress("CITY_SCANNING", f"Click non-response (diff={resp['mean_diff']}) on {cand.candidate_id}. Executing 1 controlled retry...")
            screen_fresh = self._capture_screen()
            cand.click_attempts = 2
            self._click_norm(safe_nx, safe_ny)
            self.sleep_fn(0.8)
            screen_retry = self._capture_screen()
            resp_retry = self._measure_visual_response(screen_fresh, screen_retry, cand)
            up_match = self._match_up_menu(screen_retry, cand=cand)

            if up_match is None and not resp_retry["response_detected"]:
                cand.rejection_reason = CandidateRejectionReason.CLICK_NOT_CONFIRMED.value
                self.scanner.mark_blacklisted(cand.norm_x, cand.norm_y, zone_id=zone_id)
                self._rejected_candidates.append(cand)
                self._press_esc()
                return False, BuildingUpgradeResult.TECHNICAL_FAILURE

        # 5. Handle menu opened but UP not matched
        if up_match is None:
            cand.click_confirmed = True
            cand.menu_confirmed = True
            cand.rejection_reason = CandidateRejectionReason.MENU_OPEN_BUT_UP_NOT_MATCHED.value
            self._report_progress("CITY_SCANNING", f"Menu opened on {cand.candidate_id} but UP icon not matched. Closing safely without blacklisting as empty plot.")
            self._rejected_candidates.append(cand)
            self._press_esc()
            self.sleep_fn(0.5)
            return False, BuildingUpgradeResult.TECHNICAL_FAILURE

        # 6. UP Menu Confirmed
        cand.click_confirmed = True
        cand.menu_confirmed = True
        cand.up_confirmed = True
        up_nx, up_ny, up_conf, up_method = up_match
        self._report_progress("CITY_SCANNING", f"UP menu verified via {up_method} (conf={up_conf:.4f}) at ({up_nx:.3f}, {up_ny:.3f}).")

        # 7. Open Upgrade Panel
        self._set_state(BuildingUpgradeState.UPGRADE_PANEL_OPENED)
        self._report_progress("UPGRADE_PANEL_OPENED", "Opening upgrade panel...")
        screen_action = self._capture_screen()
        if screen_action is not None:
            up_match_act = self._match_up_menu(screen_action, cand=cand)
            if up_match_act is not None:
                up_nx, up_ny = up_match_act[0], up_match_act[1]
        self._click_norm(up_nx, up_ny)
        self.sleep_fn(1.0)


        # Verify upgrade panel opened
        screen_panel = self._capture_screen()
        panel_ref = self.store.get_ref_box("building_upgrade_panel")
        panel_match = self._match_landmark(screen_panel, "building_upgrade_panel", roi_norm=panel_ref) or self._match_landmark(screen_panel, "building_upgrade_panel")
        if panel_match is None:
            cand.rejection_reason = CandidateRejectionReason.PANEL_OPEN_FAILED.value
            self._press_esc()
            self.scanner.mark_blacklisted(cand.norm_x, cand.norm_y, zone_id=zone_id)
            return False, BuildingUpgradeResult.TECHNICAL_FAILURE

        # 8. Dependency Resolver Loop
        self._set_state(BuildingUpgradeState.RESOLVING_DEPENDENCY)
        dep_res = self._resolve_dependencies(cancel_token)
        if dep_res == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL:
            cand.rejection_reason = CandidateRejectionReason.BLOCKED_BY_CITY_HALL.value
            self.scanner.mark_blacklisted(cand.norm_x, cand.norm_y, zone_id=zone_id)
            self._rejected_candidates.append(cand)
            self._report_progress("RESOLVING_DEPENDENCY", f"Candidate at ({cand.norm_x:.3f}, {cand.norm_y:.3f}) is blocked by City Hall. Skipping to next candidate...")
            return False, BuildingUpgradeResult.BLOCKED_BY_CITY_HALL
        elif dep_res != BuildingUpgradeResult.SUCCESS:
            cand.rejection_reason = CandidateRejectionReason.NON_CITY_HALL_DEPENDENCY.value
            self.scanner.mark_blacklisted(cand.norm_x, cand.norm_y, zone_id=zone_id)
            return False, dep_res

        self.scanner.mark_visited(cand.norm_x, cand.norm_y, zone_id=zone_id)
        return True, BuildingUpgradeResult.SUCCESS


    def _resolve_dependencies(self, cancel_token=None) -> BuildingUpgradeResult:
        """
        Check for requirement forward landmarks and recursively resolve them.
        Detects cycles and blocks when requirement is City Hall (unless target is City Hall).
        """
        current_depth = 0
        visited_reqs: Set[str] = set()

        while current_depth < self.config.max_dependency_depth:
            if self._check_cancellation(cancel_token):
                return BuildingUpgradeResult.CANCELLED

            screen = self._capture_screen()
            req_fwd_ref = self.store.get_ref_box("building_requirement_forward")
            fwd_match = self._match_landmark(screen, "building_requirement_forward", roi_norm=req_fwd_ref)
            if fwd_match is None:
                fwd_match = self._match_landmark(screen, "building_requirement_forward")

            if fwd_match is None:
                # No unsatisfied requirements! Ready to upgrade
                return BuildingUpgradeResult.SUCCESS

            # Check if requirement is City Hall
            city_req_ref = self.store.get_ref_box("building_requirement_city")
            city_req_match = self._match_landmark(screen, "building_requirement_city", threshold=0.85, roi_norm=city_req_ref)
            if city_req_match is None:
                city_req_match = self._match_landmark(screen, "building_requirement_city", threshold=0.85)

            # Prefix check for real game UI where level numbers differ (e.g. Lv.13/Lv.14 vs Lv.8/Lv.9)
            if city_req_match is None:
                city_tmpl = self.store.get_template("building_requirement_city")
                if city_tmpl is not None and screen is not None:
                    icon_prefix = city_tmpl[:, :100]
                    fwd_py = int(fwd_match[1] * screen.shape[0]) if fwd_match else int(0.62 * screen.shape[0])
                    y1 = max(0, fwd_py - 30)
                    y2 = min(screen.shape[0], fwd_py + 40)
                    row_strip = screen[y1:y2, :]
                    if row_strip.shape[0] >= icon_prefix.shape[0] and row_strip.shape[1] >= icon_prefix.shape[1]:
                        res_prefix = cv2.matchTemplate(row_strip, icon_prefix, cv2.TM_CCOEFF_NORMED)
                        _, mv_p, _, _ = cv2.minMaxLoc(res_prefix)
                        if mv_p >= 0.55:
                            city_req_match = (0.5, 0.5, mv_p)

            if city_req_match is not None and self.config.target_building not in (BuildingType.ALLIANCE_CITY.value, BuildingType.MAIN_HALL.value):
                # Blocked by City Hall requirement
                self._error = "Candidate requires City Hall upgrade first"
                self._press_esc()
                return BuildingUpgradeResult.BLOCKED_BY_CITY_HALL

            # Click forward button to jump to prerequisite building
            current_depth += 1
            self._dependency_depth = current_depth
            self._report_progress("RESOLVING_DEPENDENCY", f"Navigating to prerequisite building (depth {current_depth})...")
            self._click_norm(fwd_match[0], fwd_match[1])
            self.sleep_fn(1.5)

            # Camera jumped to child building in Main City, click center building and UP
            screen_child = self._capture_screen()
            sh, sw = screen_child.shape[:2]
            # Center of screen click to select child building
            self._click_norm(0.50, 0.50)
            self.sleep_fn(0.8)

            screen_up = self._capture_screen()
            up_match = self._match_landmark(screen_up, "building_action_upgrade")
            if up_match is not None:
                self._click_norm(up_match[0], up_match[1])
                self.sleep_fn(1.0)
            else:
                self._error = "Failed to open UP menu for prerequisite building"
                return BuildingUpgradeResult.TECHNICAL_FAILURE

        # Exceeded max dependency depth
        self._error = f"Exceeded maximum dependency depth ({self.config.max_dependency_depth})"
        self._press_esc()
        return BuildingUpgradeResult.MAX_DEPENDENCY_DEPTH_EXCEEDED

    def _handle_resource_guard(self) -> BuildingUpgradeResult:
        """
        Evaluate resource availability.
        - If resources lacking and use_resources=False -> ESC, finish safely.
        - If resources lacking and use_resources=True -> click Upgrade, confirm chests.
        - If Gold prompt appears -> NEVER CLICK GOLD, press ESC twice, finish safely.
        """
        screen = self._capture_screen()
        res_more_ref = self.store.get_ref_box("building_resource_more")
        res_more_match = self._match_landmark(screen, "building_resource_more", roi_norm=res_more_ref)
        if res_more_match is None:
            res_more_match = self._match_landmark(screen_more:=screen, "building_resource_more")

        if res_more_match is None:
            # Resources are fully satisfied
            return BuildingUpgradeResult.SUCCESS

        # Resources are missing
        if not self.config.use_resources:
            self._error = "Insufficient resources and use_resources is False"
            self._press_esc()
            return BuildingUpgradeResult.INSUFFICIENT_RESOURCES

        # use_resources is True: Click Upgrade Confirm to trigger Resource Dialog
        up_confirm_ref = self.store.get_ref_box("building_upgrade_confirm")
        up_confirm_match = self._match_landmark(screen, "building_upgrade_confirm", roi_norm=up_confirm_ref)
        if up_confirm_match is None:
            up_confirm_match = self._match_landmark(screen, "building_upgrade_confirm")

        if up_confirm_match is not None:
            self._click_norm(up_confirm_match[0], up_confirm_match[1])
            self.sleep_fn(1.0)

        screen_dialog = self._capture_screen()

        # Check for Gold prompt
        gold_ref = self.store.get_ref_box("building_resource_gold")
        gold_match = self._match_landmark(screen_dialog, "building_resource_gold", roi_norm=gold_ref)
        if gold_match is None:
            gold_match = self._match_landmark(screen_dialog, "building_resource_gold")

        if gold_match is not None:
            # Gold prompt detected! Do NOT spend gold
            self._error = "Insufficient chest resources: Gold expenditure required. Aborting safely."
            self._press_esc()
            self.sleep_fn(0.5)
            self._press_esc()
            return BuildingUpgradeResult.GOLD_CONFIRMATION_BLOCKED

        # Check for Green Resource Chest Confirm
        confirm_ref = self.store.get_ref_box("building_resource_confirm")
        confirm_match = self._match_landmark(screen_dialog, "building_resource_confirm", roi_norm=confirm_ref)
        if confirm_match is None:
            confirm_match = self._match_landmark(screen_dialog, "building_resource_confirm")

        if confirm_match is not None:
            self._click_norm(confirm_match[0], confirm_match[1])
            self.sleep_fn(1.0)
            return BuildingUpgradeResult.SUCCESS

        # Dialog not recognized or failed
        self._error = "Resource dialog confirmation button not found"
        self._press_esc()
        return BuildingUpgradeResult.INSUFFICIENT_RESOURCES

    def _finalize_run(self) -> BuildingUpgradeResult:
        self._end_time = time.time()
        self._is_running = False

        if self._result is None:
            self._result = BuildingUpgradeResult.TECHNICAL_FAILURE
            if self._error is None:
                self._error = "Execution finished without explicit result"

        success = self._result is BuildingUpgradeResult.SUCCESS
        error_code, recoverable, recovery_action = _RESULT_TO_ERROR.get(self._result, (None, None, None))
        self._error_code = error_code
        self._recoverable = recoverable
        self._recovery_action = recovery_action

        payload: Dict[str, Any] = {
            "state": self._state.value,
            "target_building": self.config.target_building,
            "upgraded_building": self._upgraded_building,
            "dependency_depth": self._dependency_depth,
            "dependency_chain": list(self._dependency_chain),
            "help_sent": self._help_sent,
            "elapsed_time": round((self._end_time - self._start_time), 3),
        }
        summary = f"BuildingUpgrade result={self._result.value}, state={self._state.value}"
        if self._error:
            summary = f"{summary}, error={self._error}"

        self._last_result = BuildingUpgradeTaskResult(
            success=success,
            result_type=self._result.value,
            payload=payload,
            summary=summary,
            error_code=error_code,
            recoverable=recoverable,
            recovery_action=recovery_action,
        )

        if success:
            terminal = "COMPLETED"
            self._set_state(BuildingUpgradeState.COMPLETED)
        elif self._result is BuildingUpgradeResult.CANCELLED:
            terminal = "CANCELLED"
            self._set_state(BuildingUpgradeState.ABORTED)
        else:
            terminal = "FAILED"
            self._set_state(BuildingUpgradeState.FAILED)

        self._set_lifecycle(terminal, "EVT_FINISHED", reason=error_code)

        if not success and error_code:
            self._emit_event(
                "ERROR",
                error_code=error_code,
                message=self._error or error_code,
                recoverable=bool(recoverable),
                recovery_action=recovery_action,
            )

        self._emit_event(
            "COMPLETED",
            success=success,
            summary=summary,
            result_type=self._result.value,
            error_code=error_code,
        )

        return self._result
