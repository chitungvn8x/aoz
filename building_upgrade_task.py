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
from typing import NamedTuple, Any, Callable, Dict, List, Optional, Set, Tuple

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
    BuildingType.CAMP.value: "Doanh trại Dũng sĩ (Camp)",
    BuildingType.FACTORY.value: "Xưởng công nghệ (Factory)",
    BuildingType.WORKSHOP.value: "Xưởng cơ giới (Workshop)",
    BuildingType.DISPATCH_CENTER.value: "Trung tâm điều hành (Dispatch Center)",
    BuildingType.HOUSE.value: "Nhà dân (House)",
}

# Names the game writes on top of the upgrade panel (no accents: OCR often gets those wrong).
PANEL_TITLES: Dict[str, str] = {
    "building_main_hall": "chu thanh", "building_garage": "xuong xe", "building_depot": "nha kho",
    "building_hospital": "trung tam hau can", "building_academy": "trung tam khoa hoc",
    "building_embassy": "trung tam ngoai giao", "building_recon_center": "trung tam tinh bao",
    "building_city_wall": "tuong cach ly", "building_farm": "nong truong",
    "building_oil_refinery": "xuong luyen dau", "building_steel_mill": "mo quang sat",
    "building_training_grounds": "bai tap luyen", "building_mineral_mine": "mo dat hiem",
    "building_medic_station": "can cu phuc hoi", "building_camp": "doanh trai dung si",
    "building_factory": "xuong cong nghe", "building_workshop": "xuong co gioi",
    "building_dispatch_center": "trung tam dieu hanh", "building_house": "khu dan cu",
}


def read_panel_building(img: np.ndarray) -> Tuple[Optional[str], float, str]:
    """(building key, similarity 0-1, text read) from the title of an open upgrade panel."""
    import re
    import unicodedata
    from difflib import SequenceMatcher
    from screen_text import read_text

    def plain(text):
        text = unicodedata.normalize("NFD", text.lower().replace("\u0111", "d").replace("\u00f8", "o"))
        return re.sub(r"[^a-z]", "", text)

    title = " ".join(t for t, _ in read_text(img, (.2, 0, .8, .10), 4).line_texts()).strip()
    if len(plain(title)) < 5:
        return None, 0.0, title
    score, key = max((SequenceMatcher(None, plain(title), plain(name)).ratio(), k) for k, name in PANEL_TITLES.items())
    return key, score, title


def read_panel_level(img: np.ndarray) -> Optional[int]:
    """Current level on an open upgrade panel ("Lv.12 > Lv.13"); None unless both numbers read and follow each other."""
    import re
    from city_expansion_task import read_upgrade_level
    from screen_text import read_text
    level = read_upgrade_level(img)
    for scale in (3.5, 6, 2.5) if level is None else ():     # some frames only read at an odd size
        row = " ".join(t for t, _ in read_text(img, (.3, .36, .7, .44), scale).line_texts())
        hits = [int(n.replace("l", "1").replace("I", "1")) for n in re.findall(r"[Ll][vVyY][.,: ]*([\dlI]{1,2})(?![\dlI])", row)]
        if len(hits) == 2 and hits[1] == hits[0] + 1:
            return hits[0]
    return level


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


# Canonical keys; legacy names (including SCIENCE_CENTER) resolve via aliases.
UNIQUE_BUILDING_KEYS = frozenset({
    BuildingType.MAIN_HALL.value, BuildingType.CITY_WALL.value,
    BuildingType.ACADEMY.value, BuildingType.DEPOT.value,
    BuildingType.EMBASSY.value, BuildingType.GARAGE.value,
    BuildingType.RECON_CENTER.value, BuildingType.DISPATCH_CENTER.value,
})


# Buildings the user can cap: key -> (config field, default level, name in messages).
GAME_MAX_LEVEL = 30
LEVEL_LIMITS: Dict[str, Tuple[str, int, str]] = {
    BuildingType.MAIN_HALL.value: ("main_hall_max_level", 20, "Chủ thành"),
    BuildingType.WORKSHOP.value: ("workshop_max_level", 10, "Xưởng cơ giới"),
    BuildingType.CAMP.value: ("camp_max_level", 10, "Doanh trại Dũng sĩ"),
}


def level_limits(config: Any) -> Dict[str, int]:
    """Highest level the bot may build each capped building to; a missing or unusable value means the default."""
    limits = {}
    for key, (name, default, _) in LEVEL_LIMITS.items():
        try:
            level = int(getattr(config, name, default))
        except (TypeError, ValueError, OverflowError):
            level = default
        limits[key] = min(level, GAME_MAX_LEVEL) if level >= 1 else default
    return limits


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
    RESET_TO_MAIN_ZONE_FAILED = "RESET_TO_MAIN_ZONE_FAILED"
    MAIN_ZONE_RESET_FAILED = "RESET_TO_MAIN_ZONE_FAILED"
    MAIN_ZONE_REFERENCE_NOT_FOUND = "MAIN_ZONE_REFERENCE_NOT_FOUND"
    POPUP_DISMISS_FAILED = "POPUP_DISMISS_FAILED"
    UNKNOWN_POPUP = "UNKNOWN_POPUP"
    SCREEN_TRANSITION_TIMEOUT = "SCREEN_TRANSITION_TIMEOUT"
    UPGRADE_NOT_CONFIRMED = "UPGRADE_NOT_CONFIRMED"
    QUEUE_VERIFICATION_FAILED = "UPGRADE_NOT_CONFIRMED"
    UP_MENU_NOT_OPENED = "UP_MENU_NOT_OPENED"
    PANEL_NOT_OPENED = "PANEL_NOT_OPENED"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"
    DEPENDENCY_APPROVAL_REQUIRED = "DEPENDENCY_APPROVAL_REQUIRED"
    PLAZA_NOT_LIBERATED = "PLAZA_NOT_LIBERATED"
    LEVEL_LIMIT_REACHED = "LEVEL_LIMIT_REACHED"      # a normal end: the user's level limit
    LEVEL_UNREADABLE = "LEVEL_UNREADABLE"            # capped building, level not read: nothing pressed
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


class BuildingUpgradeEventType(str, Enum):
    """Stable ADR-0005 event names exposed to application integrations."""

    STATE_CHANGED = "STATE_CHANGED"
    PROGRESS_UPDATED = "PROGRESS_UPDATED"
    ERROR = "ERROR"
    COMPLETED = "COMPLETED"


_RESULT_TO_ERROR: Dict[BuildingUpgradeResult, Tuple[Optional[str], Optional[bool], Optional[str]]] = {
    BuildingUpgradeResult.DEPENDENCY_APPROVAL_REQUIRED: (None, False, "Await explicit dependency upgrade approval"),
    BuildingUpgradeResult.PLAZA_NOT_LIBERATED: ("ERR_PLAZA_NOT_LIBERATED", False, "Liberate the plaza in the game first"),
    BuildingUpgradeResult.LEVEL_LIMIT_REACHED: (None, None, None),
    BuildingUpgradeResult.LEVEL_UNREADABLE: ("ERR_LEVEL_UNREADABLE", True, "Try again; the level on the upgrade panel was not readable"),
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


_CANONICAL_RESULT_CODES: Dict[BuildingUpgradeResult, Optional[str]] = {
    BuildingUpgradeResult.SUCCESS: None,
    BuildingUpgradeResult.LEVEL_LIMIT_REACHED: None,
    BuildingUpgradeResult.QUEUE_BUSY: "ERR_QUEUE_BUSY",
    BuildingUpgradeResult.BLOCKED_BY_CITY_HALL: "ERR_MAIN_HALL_REQUIRED",
    BuildingUpgradeResult.DEPENDENCY_APPROVAL_REQUIRED: "ERR_DEPENDENCY_APPROVAL_REQUIRED",
    BuildingUpgradeResult.DEPENDENCY_LOOP_DETECTED: "ERR_DEPENDENCY_CYCLE",
    BuildingUpgradeResult.MAX_DEPENDENCY_DEPTH_EXCEEDED: BuildingUpgradeErrorCode.ERR_DEPENDENCY_DEPTH.value,
    BuildingUpgradeResult.INSUFFICIENT_RESOURCES: "ERR_INSUFFICIENT_RESOURCES",
    BuildingUpgradeResult.GOLD_CONFIRMATION_BLOCKED: "ERR_GOLD_FORBIDDEN",
    BuildingUpgradeResult.ENTRY_STATE_INVALID: "ERR_ENTRY_STATE_INVALID",
    BuildingUpgradeResult.UNKNOWN_POPUP: "ERR_UNKNOWN_POPUP",
    BuildingUpgradeResult.RESET_TO_MAIN_ZONE_FAILED: "ERR_ZONE00_RESET_FAILED",
    BuildingUpgradeResult.MAIN_ZONE_REFERENCE_NOT_FOUND: "ERR_ZONE00_RESET_FAILED",
    BuildingUpgradeResult.NAVIGATION_REFERENCE_LOST: "ERR_NAVIGATION_REFERENCE_LOST",
    BuildingUpgradeResult.NOT_FOUND: "ERR_BUILDING_NOT_FOUND",
    BuildingUpgradeResult.UP_MENU_NOT_OPENED: "ERR_UP_MENU_NOT_OPENED",
    BuildingUpgradeResult.PANEL_NOT_OPENED: "ERR_PANEL_NOT_OPENED",
    BuildingUpgradeResult.UPGRADE_NOT_CONFIRMED: "ERR_UPGRADE_NOT_CONFIRMED",
}


def get_error_code_for_result(
    result: BuildingUpgradeResult,
    technical_error_code: Optional[str] = None,
) -> Optional[str]:
    """Return the stable public diagnostic code for a domain result."""
    if result is BuildingUpgradeResult.TECHNICAL_FAILURE:
        return technical_error_code or "ERR_TECHNICAL_FAILURE"
    return _CANONICAL_RESULT_CODES.get(result, f"ERR_{result.name}")


SAFE_STOP_RESULTS = frozenset({
    BuildingUpgradeResult.QUEUE_BUSY,
    BuildingUpgradeResult.BLOCKED_BY_CITY_HALL,
    BuildingUpgradeResult.DEPENDENCY_APPROVAL_REQUIRED,
    BuildingUpgradeResult.PLAZA_NOT_LIBERATED,
    BuildingUpgradeResult.INSUFFICIENT_RESOURCES,
    BuildingUpgradeResult.GOLD_CONFIRMATION_BLOCKED,
})


# Results of the level check of a capped building.
LEVEL_HOLD_RESULTS = frozenset({BuildingUpgradeResult.LEVEL_LIMIT_REACHED, BuildingUpgradeResult.LEVEL_UNREADABLE})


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
    ClickDelay: float = 0.8
    stabilize_delay: float = 0.8
    enforce_zone00_reset_on_entry: bool = True
    force_entry_zone00_reset: bool = False
    dependency_policy: str = "AUTO_UPGRADE_DEPENDENCY"
    # Verify each zone swipe moved the camera and retry from shifted start points
    # when a world icon swallowed it. None = auto (on for PhoneFarmAdapter).
    verify_zone_swipes: Optional[bool] = None
    # Players put buildings on different plots, so a type may stand outside its usual zones: go on through
    # the remaining zones until one can be upgraded. None = auto (on for PhoneFarmAdapter).
    search_other_zones: Optional[bool] = None
    # Level limits: "10" means the upgrade to 11 is never started, also not for another building that needs it.
    main_hall_max_level: int = 20
    workshop_max_level: int = 10
    camp_max_level: int = 10
    # Several copies of one type (mines, barracks...): look at all of them, then upgrade the lowest. None = auto.
    lowest_first: Optional[bool] = None
    # Level of the lowest upgradable copy seen last time (levels only rise): a copy at that level is taken at once
    # instead of opening every copy again. {building key: level}
    copy_floors: Optional[Dict[str, int]] = None
    # Obey the limits above. None = auto (on for PhoneFarmAdapter, whose panels can be read).
    enforce_level_limits: Optional[bool] = None


BUILD_DONE_BUFFER_S = 60.0
SURVEY_BUDGET_S = 300.0                  # after this the lowest copy seen so far is taken


class Copy(NamedTuple):
    """One copy of a building type; sorts by level."""
    level: int
    zone: str
    x: float
    y: float


@dataclass
class BuildingUpgradeTaskResult:
    success: bool
    result_type: str
    payload: Dict[str, Any] = field(default_factory=dict)
    summary: str = ""
    error_code: Optional[str] = None
    recoverable: Optional[bool] = None
    recovery_action: Optional[str] = None
    next_wake_at: Optional[float] = None      # when the running construction is finished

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
        if not os.path.isabs(base_dir) and not os.path.exists(base_dir):
            module_relative = os.path.join(os.path.dirname(os.path.abspath(__file__)), base_dir)
            if os.path.exists(module_relative):
                base_dir = module_relative
        self.base_dir = base_dir
        self._cache: Dict[str, Tuple[Optional[np.ndarray], Optional[Dict[str, Any]]]] = {}
        # Public injection point used by deterministic/offline tests.
        self.ref_boxes: Dict[str, Tuple[Tuple[float, float], Tuple[float, float]]] = {}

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

    def get_templates(self, name: str) -> List[Tuple[str, np.ndarray]]:
        """The template plus its extra looks (``<name>_v2.png``, ``_v3`` ...): idle, training glow, phone scale."""
        found = []
        base = self.get_template(name)
        if base is not None:
            found.append((name, base))
        for n in range(2, 10):
            stem = f"{name}_v{n}"
            if not os.path.exists(os.path.join(self.base_dir, f"{stem}.png")):
                break
            extra = self.get_template(stem)
            if extra is not None:
                found.append((stem, extra))
        return found

    def get_ref_box(self, name: str) -> Optional[Tuple[Tuple[float, float], Tuple[float, float]]]:
        if name in self.ref_boxes:
            return self.ref_boxes[name]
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
        verify_swipes: bool = False,
    ):
        self.adapter = adapter
        self.store = landmark_store
        self.verify_swipes = bool(verify_swipes)
        if not os.path.isabs(zones_config_path) and not os.path.exists(zones_config_path):
            module_relative = os.path.join(os.path.dirname(os.path.abspath(__file__)), zones_config_path)
            if os.path.exists(module_relative):
                zones_config_path = module_relative
        self.zones_config_path = zones_config_path
        self.sleep_fn = sleep_fn
        self.zones: Dict[str, ZoneInfo] = {}
        self.building_to_zones: Dict[str, List[str]] = {}
        self.current_zone_id: Optional[str] = None
        self.camera_zone_state: str = "UNKNOWN_ZONE"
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

    def get_other_zones(self, building_key: str) -> List[str]:
        """Zones where this building is not usually found; those with a neighbour of its kind come first."""
        usual = self.get_zones_for_building(building_key)
        kinds = {b for z in usual if z in self.zones for b in self.zones[z].candidate_buildings}
        rest = [z for z in self.zones if z not in usual]
        return sorted(rest, key=lambda z: -len(kinds & set(self.zones[z].candidate_buildings)))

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
        verify = self.verify_swipes and self._capture_for_verify() is not None
        for i, (start_pt, end_pt) in enumerate(chunks):
            if verify:
                self._swipe_with_icon_dodge(step.direction, start_pt, end_pt, viewport_w, viewport_h)
                continue
            sx, sy = start_pt
            ex, ey = end_pt
            self._raw_swipe(sx, sy, ex, ey)
            if len(chunks) > 1 and i < len(chunks) - 1:
                self.sleep_fn(0.5)

        if not verify:
            self.sleep_fn(1.2)
        return True

    # A drag whose start point lands on a world icon (motorbike, rifle, resource
    # bubble...) is swallowed by the game and the camera does not move. Seen live
    # on Phone 07 (2026-12-17) for the 3rd step of ZONE_06_RESOURCE_B.
    DRAG_MOVE_THRESHOLD = 8.0
    # One retry only: a drag that fails twice from different places has reached the edge of the city
    # (farm 2026-12-28: five tries at every edge, 11 s each).
    DRAG_START_OFFSETS = (-90,)

    def _raw_swipe(self, sx: int, sy: int, ex: int, ey: int) -> None:
        try:
            self.adapter.swipe(sx, sy, ex, ey, duration_ms=480)
        except TypeError:
            self.adapter.swipe(sx, sy, ex, ey)

    def _capture_for_verify(self) -> Optional[np.ndarray]:
        capture = getattr(self.adapter, "capture_game_area", None)
        if not callable(capture):
            return None
        try:
            frame = capture()
        except Exception:
            return None
        if not isinstance(frame, np.ndarray) or frame.ndim < 2 or frame.size == 0:
            return None
        return frame

    @staticmethod
    def _map_change(a: np.ndarray, b: np.ndarray) -> float:
        if a.shape != b.shape:
            return float("inf")
        h = a.shape[0]
        top, bottom = int(h * 0.12), int(h * 0.88)
        return float(cv2.absdiff(a[top:bottom], b[top:bottom]).mean())

    def _swipe_with_icon_dodge(self, direction, start_pt, end_pt, viewport_w: int, viewport_h: int) -> bool:
        """Swipe one chunk; if the camera did not move, retry from shifted start points."""
        before = self._capture_for_verify()
        (sx, sy), (ex, ey) = start_pt, end_pt
        horizontal = str(direction).upper() in ("LEFT", "RIGHT")
        attempts = [(0, 0)] + [((0, o) if horizontal else (o // 2, 0)) for o in self.DRAG_START_OFFSETS]
        for dx, dy in attempts:
            if horizontal:
                ny = min(max(sy + dy, self.SAFE_MARGIN_TOP), viewport_h - self.SAFE_MARGIN_BOTTOM)
                s, e = (sx, ny), (ex, ny)
            else:
                nx = min(max(sx + dx, 40), viewport_w - 40)
                s, e = (nx, sy), (nx, ey)
            if (dx or dy) and s == (sx, sy):
                continue  # clamped back onto the original start point
            self._raw_swipe(s[0], s[1], e[0], e[1])
            self.sleep_fn(1.2)
            after = self._capture_for_verify()
            if before is None or after is None:
                return True
            diff = self._map_change(before, after)
            if diff >= self.DRAG_MOVE_THRESHOLD:
                if dx or dy:
                    logger.info("Swipe %s swallowed; succeeded with start offset (%d,%d)", direction, dx, dy)
                return True
            logger.warning("Swipe %s from %s did not move the camera (diff=%.1f)", direction, s, diff)
        logger.warning("Swipe %s never moved the camera after %d attempts", direction, len(attempts))
        return False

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

        if zinfo.swipe_sequence:
            self.camera_zone_state = "UNKNOWN_ZONE"

        self.current_zone_id = zone_id
        return True


def city_features(img: np.ndarray):
    """ORB features of the city itself (the HUD bands left out), for camera_shift."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape
    mask = np.zeros_like(gray)
    mask[int(h * .14):int(h * .82), int(w * .12):int(w * .86)] = 255
    keys, desc = cv2.ORB_create(3000).detectAndCompute(gray, mask)
    return np.float32([k.pt for k in keys]).reshape(-1, 2), desc


def camera_map(a, b, moved: bool = False) -> Optional[Callable[[float, float], Tuple[float, float]]]:
    """Function taking a spot of the city on picture ``a`` to where it stands on ``b``; None if unsure.

    The city is drawn in perspective: near and far buildings move by different amounts, so one offset
    for the whole screen is off by a building or more. ``a``/``b``: pictures, or their city_features.
    ``moved``: the camera surely moved, so whatever stood still is a HUD icon and must not count.
    """
    try:
        (ka, da), (kb, db) = (x if isinstance(x, tuple) else city_features(x) for x in (a, b))
        if da is None or db is None:
            return None
        pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(da, db, k=2)
        good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < .8 * p[1].distance]
        src = np.float32([ka[m.queryIdx] for m in good]).reshape(-1, 2)
        dst = np.float32([kb[m.trainIdx] for m in good]).reshape(-1, 2)
        if moved:
            keep = np.abs(dst - src).max(axis=1) > 5
            src, dst = src[keep], dst[keep]
        if len(src) < 25:
            return None
        H, inliers = cv2.findHomography(src, dst, cv2.RANSAC, 4.0, maxIters=5000)
    except cv2.error:
        return None
    if H is None or int(inliers.sum()) < 25:
        return None

    def to_b(x: float, y: float) -> Tuple[float, float]:
        u, v, w = H @ np.array([x, y, 1.0])
        return float(u / w), float(v / w)

    # A sane camera move keeps a small square of city about as big and the right way up.
    x, y = np.median(src[inliers.ravel() == 1], axis=0)
    (x0, y0), (x1, y1), (x2, y2) = to_b(x, y), to_b(x + 40, y), to_b(x, y + 40)
    if not (24 < x1 - x0 < 64 and 24 < y2 - y0 < 64 and abs(y1 - y0) < 16 and abs(x2 - x0) < 16):
        return None
    return to_b


# ---------------------------------------------------------------------------
# City Scanner
# ---------------------------------------------------------------------------

class CandidateRejectionReason(str, Enum):
    CLICK_NOT_CONFIRMED = "CLICK_NOT_CONFIRMED"
    MENU_OPEN_BUT_UP_NOT_MATCHED = "MENU_OPEN_BUT_UP_NOT_MATCHED"
    LEVEL_HOLD = "LEVEL_HOLD"
    BLOCKED_BY_CITY_HALL = "BLOCKED_BY_CITY_HALL"
    PANEL_OPEN_FAILED = "PANEL_OPEN_FAILED"
    NON_CITY_HALL_DEPENDENCY = "NON_CITY_HALL_DEPENDENCY"
    INSUFFICIENT_RESOURCES = "INSUFFICIENT_RESOURCES"
    WRONG_BUILDING = "WRONG_BUILDING"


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

    DEFAULT_BUILDING_THRESHOLDS: Dict[str, float] = {
        "building_academy": 0.55,
        "building_science_center": 0.55,
    }

    DEFAULT_RESOURCE_THRESHOLDS: Dict[str, float] = {
        "building_medic_station": 0.52,
        "building_farm": 0.50,
        "building_oil_refinery": 0.52,
        "building_training_grounds": 0.55,
        "building_training_ground": 0.55,
    }

    # Extra templates that also resemble pavement or roofs: false matches reach .65/.62 while real
    # buildings score .80+ (measured on pictures of 7 accounts, 2026-12-26).
    VARIANT_THRESHOLDS: Dict[str, float] = {
        "building_medic_station_v2": 0.76,        # a pier by the garage scores .72
        "building_recon_center_v2": 0.70,
        # The other way round: whole buildings, cut out clean. Worst real one / best false one, measured on
        # ten zones of a Lv.23 city: .58/.54, .59/.46, .65/.55, .57/.46, .56/.41, .54/.50.
        "building_house_v2": 0.57,
        "building_embassy_v2": 0.60,               # .63 against .54, also in cities of other accounts
        "building_steel_mill_v3": 0.55,
        "building_medic_station_v3": 0.60,
        "building_training_grounds_v3": 0.53,
        "building_farm_v3": 0.50,
        "building_oil_refinery_v3": 0.56,
        "building_mineral_mine_v3": 0.48,          # .57 against .38
    }
    VARIANT_MIN_THRESHOLD = 0.65
    # The lower a building stands on the screen, the bigger it is drawn: a mine near the bottom is 1.2-1.35 times
    # these pictures (young cities, 2026-12-28). At the sizes below, false matches stay under .64.
    NEAR_TEMPLATES = ("building_farm_v2", "building_oil_refinery_v2", "building_steel_mill_v2", "building_mineral_mine_v2")
    NEAR_SCALES = (1.1, 1.15, 1.2, 1.25, 1.3, 1.35)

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
        if btype in self.DEFAULT_BUILDING_THRESHOLDS:
            return self.DEFAULT_BUILDING_THRESHOLDS[btype]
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
        lookup = getattr(self.store, "get_templates", None)
        templates = lookup(self.target_building) if callable(lookup) else None
        if not isinstance(templates, list):                 # store double that only knows get_template
            single = self.store.get_template(self.target_building)
            templates = [] if single is None else [(self.target_building, single)]
        if screen_bgr is None or not templates:
            self.last_scan_raw_count = 0
            self.last_scan_duplicate_count = 0
            return []

        sh, sw = screen_bgr.shape[:2]
        scored_pts: List[Tuple[Tuple[int, int], float, int, int]] = []
        eff_thresh = self.get_effective_threshold(self.target_building)

        for stem, template in templates:
            variant = stem != self.target_building
            if sw == 400 and sh == 652:
                scales = [1.0]
            else:                                           # extra looks were cut at phone scale
                scales = [0.95, 1.0, 1.05] if variant else [1.0, 1.05, 1.10, 1.15, 1.20]
                if stem in self.NEAR_TEMPLATES:
                    scales += self.NEAR_SCALES
            thresh = self.VARIANT_THRESHOLDS.get(stem, max(eff_thresh, self.VARIANT_MIN_THRESHOLD)) \
                if variant else eff_thresh
            for s in scales:
                ts = cv2.resize(template, None, fx=s, fy=s) if s != 1.0 else template
                tsh, tsw = ts.shape[:2]
                if sh >= tsh and sw >= tsw:
                    res = cv2.matchTemplate(screen_bgr, ts, cv2.TM_CCOEFF_NORMED)
                    loc = np.where(res >= thresh)
                    for pt in zip(*loc[::-1]):
                        scored_pts.append((pt, float(res[pt[1], pt[0]]), tsw, tsh))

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
        self.landmarks = self.store
        self.navigator = ZoneNavigator(
            adapter=self.adapter,
            landmark_store=self.store,
            zones_config_path=self.config.zones_config_path,
            sleep_fn=self.sleep_fn,
            verify_swipes=(
                self.config.verify_zone_swipes
                if self.config.verify_zone_swipes is not None
                else type(self.adapter).__name__ == "PhoneFarmAdapter"
            ),
        )
        self._phone_checks = any(c.__name__ == "PhoneFarmAdapter" for c in type(self.adapter).__mro__)
        self._search_other_zones = (
            self.config.search_other_zones if self.config.search_other_zones is not None
            else self._phone_checks
        )
        self._level_limits = level_limits(self.config) if (
            self.config.enforce_level_limits if self.config.enforce_level_limits is not None else self._phone_checks
        ) else {}
        self._lowest_first = self._phone_checks and self.config.lowest_first is not False
        self._pick: Optional[Copy] = None                # lowest copy found by the survey of this run
        self._copy_floors: Dict[str, int] = dict(self.config.copy_floors or {})
        self._main_need: Optional[Tuple[Dict[str, int], List[str]]] = None      # what the panel asks for / what is short
        self._limit_note: Optional[str] = None           # what the last level check said, for the user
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
        self.last_error_code: Optional[str] = None
        self._recoverable: Optional[bool] = None
        self._recovery_action: Optional[str] = None

        # Telemetry details
        self._upgraded_building: Optional[str] = None
        self._dependency_depth: int = 0
        self._dependency_chain: List[str] = []
        self._zone00_verified: bool = False
        self._help_sent: Optional[bool] = None
        self._help_status: Optional[str] = None
        self._upgraded_building_norm: Optional[Tuple[float, float]] = None
        self._upgraded_zone_id: Optional[str] = None
        self._rejected_candidates: List[CandidateBuilding] = []
        self.upgrades_started_count: int = 0
        self._resource_replenish_confirmed: bool = False
        self.max_upgrade_started: int = getattr(self.config, "max_upgrade_started", 1)
        self._upgrade_clock_s: Optional[int] = None      # clock above the Upgrade button
        self._build_done_at: Optional[float] = None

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
            **{
                name: {
                    "title": f"Giới hạn cấp {label}",
                    "description": f"{label} đạt cấp này thì không nâng thêm, kể cả khi công trình khác cần",
                    "type": "integer",
                    "default": default,
                    "minimum": 1,
                    "maximum": GAME_MAX_LEVEL,
                }
                for name, default, label in LEVEL_LIMITS.values()
            },
        }

    # -- Lifecycle & Telemetry Helpers ----------------------------------------

    def is_running(self) -> bool:
        return self._is_running

    def cancel(self) -> None:
        """Request cooperative cancellation at the next guarded state boundary."""
        self._cancelled = True
        if self._is_running:
            self._set_lifecycle("CANCELLED", "CMD_CANCEL", reason="Cancellation requested by caller")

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
        self._emit_event(BuildingUpgradeEventType.STATE_CHANGED, scope="LIFECYCLE", from_state=old_state, to_state=new_state, trigger=trigger, reason=reason)
        return True

    def _emit_event(self, event_type: Any, **payload: Any) -> None:
        event_name = event_type.value if isinstance(event_type, BuildingUpgradeEventType) else str(event_type)
        event = {"event_type": event_name, "timestamp": time.time()}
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
            self._emit_event(BuildingUpgradeEventType.STATE_CHANGED, scope="DOMAIN", from_state=old_state.value, to_state=new_state.value)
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
        self._emit_event(BuildingUpgradeEventType.PROGRESS_UPDATED, percentage=self._progress_pct, operation=step, message=message)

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

    def _mark_zone00_verified(self, verified: bool, state: Optional[str] = None) -> None:
        """Synchronize task and navigator camera provenance."""
        self._zone00_verified = bool(verified)
        if verified:
            self.navigator.camera_zone_state = "VERIFIED_ZONE_00"
            self.navigator.current_zone_id = "ZONE_00_MAIN"
        else:
            self.navigator.camera_zone_state = state or "UNKNOWN_ZONE"

    def get_error_code_for_result(self, result: BuildingUpgradeResult) -> Optional[str]:
        return get_error_code_for_result(result, self.last_error_code)

    @staticmethod
    def _analyze_visual_context(screen: Optional[np.ndarray]) -> Tuple[str, float]:
        if screen is None or screen.size == 0:
            return "EMPTY", 0.0
        h, w = screen.shape[:2]
        edge = np.concatenate((screen[int(.25*h):int(.75*h), :min(20, w)].ravel(),
                               screen[int(.25*h):int(.75*h), max(0, w-20):].ravel()))
        edge_mean = float(edge.mean()) if edge.size else 0.0
        zero_ratio = float(np.mean(np.all(screen == 0, axis=2)))
        return ("SYNTHETIC_CANVAS" if edge_mean < 1.0 or zero_ratio >= .75 else "REAL_FRAME", edge_mean)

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
            # ADB-capable adapters should remain headless and must not fall back
            # to desktop-window coordinates.  The capability check is dynamic
            # so legacy LDPlayer adapters keep their established click contract.
            android_tap = getattr(self.adapter, "android_tap", None)
            resolve_serial = getattr(self.adapter, "_resolve_serial", None)
            if callable(android_tap) and callable(resolve_serial) and resolve_serial():
                android_tap(px, py)
                return True
            self.adapter.click(px, py)
            return True
        except Exception as e:
            logger.warning("Click at pixel (%s, %s) from norm (%s, %s) failed: %s", px, py, norm_x, norm_y, e)
            return False

    def _press_esc(self, confirmed_overlay: bool = False) -> bool:
        if self.adapter is None:
            return False

        # Drawer Retraction Rule: ESC is forbidden on a verified clean Main
        # City frame because it can open the exit-game flow.  Only a
        # template-confirmed panel/resource overlay authorizes retraction.
        screen = getattr(self, "_last_screen", None)
        if not confirmed_overlay and screen is not None and self._is_main_city_screen(screen):
            # building_upgrade_panel (the "Lap tuc hoan thanh" strip) scores
            # ~0.52-0.56 on the clean city bottom bar of a 400x844 phone, so it
            # needs the standard threshold; the others stay lenient.
            retractable = any(
                self._match_landmark(screen, landmark, threshold=threshold) is not None
                for landmark, threshold in (
                    ("building_action_upgrade", .45),
                    ("building_upgrade_panel", self.config.match_threshold),
                    ("building_resource_chest_panel", .45),
                    ("building_resource_more", .45),
                    ("building_resource_gold", .45),
                )
            )
            modal_active, _ = self._is_modal_active(screen)
            if not retractable and not modal_active:
                logger.warning("ESC blocked by Drawer Retraction Rule on clean Main City")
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
        if hasattr(self.adapter, "send_key") and callable(self.adapter.send_key):
            try:
                self.adapter.send_key("{ESC}")
                self.sleep_fn(0.5)
                return True
            except Exception:
                pass
        if hasattr(self.adapter, "android_keyevent") and callable(self.adapter.android_keyevent):
            try:
                self.adapter.android_keyevent(4)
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
        # Its green "Nang cap" button sits where this handler would tap: an upgrade panel is no exit dialog.
        if screenshot is not None and self._match_landmark(screenshot, "building_upgrade_panel", threshold=.70) is not None:
            return False
        if screenshot is None or screenshot.size == 0:
            return False

        if self.entry_recovery is not None and hasattr(self.entry_recovery, "handle_exit_game_modal"):
            try:
                if self.entry_recovery.handle_exit_game_modal(screenshot):
                    return True
            except Exception:
                pass

        # The title is mandatory: the "Khong" button alone also matches other blue buttons.
        # On the farm (2026-12-28) it pressed "Doi lien minh" on the alliance war popup.
        spot = self._find_exit_cancel(screenshot)
        if spot is None:
            return False
        logger.info("[ExitModalIntercept] Detected Exit Game modal. Clicking 'Khong' at (%d, %d)...", *spot)
        if hasattr(self.adapter, "click"):
            self.adapter.click(*spot)
        self.sleep_fn(1.0)
        return True

    def _find_exit_cancel(self, screen: np.ndarray) -> Optional[Tuple[int, int]]:
        """Centre of "Khong" on the exit-game dialog; None unless its title stands above the button."""
        if screen is None or screen.size == 0:
            return None
        folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns", "Shared")
        title = cv2.imread(os.path.join(folder, "exit_game_dialog_title.png"))
        button = cv2.imread(os.path.join(folder, "btn_exit_cancel_khong.png"))
        if title is None or button is None:
            return None
        views = [screen]
        if len(screen.shape) == 3 and screen.shape[2] == 3:
            views.append(cv2.cvtColor(screen, cv2.COLOR_BGR2RGB))
        if screen.shape[0] < title.shape[0] or screen.shape[1] < title.shape[1]:
            return None
        found = []
        for view in views:
            score, _, spot, _ = cv2.minMaxLoc(cv2.matchTemplate(view, title, cv2.TM_SQDIFF_NORMED))
            found.append((score, spot[1], view))
        for score, y, view in sorted(found, key=lambda f: f[0]):        # the right colour order fits best
            if score > 0.15:
                break
            top = y + title.shape[0]
            below = view[top:]
            if below.shape[0] < button.shape[0] or below.shape[1] < button.shape[1]:
                continue
            score, _, spot, _ = cv2.minMaxLoc(cv2.matchTemplate(below, button, cv2.TM_SQDIFF_NORMED))
            if score <= 0.15:
                return spot[0] + button.shape[1] // 2, top + spot[1] + button.shape[0] // 2
        return None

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
        return self._find_exit_cancel(screen) is not None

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
                    if reason == "ACCOUNT_REGISTRATION_MODAL":
                        clean_city = (
                            self._match_landmark(screen, "building_queue_idle", threshold=0.70) is not None
                            or self._match_landmark(screen, "building_queue_busy", threshold=0.70) is not None
                        )
                        skip = self._match_external_template(
                            screen, os.path.join("patterns", "Shared", "btn_skip_account_registration.png"), .85
                        )
                        if clean_city and skip is None:
                            return False, "ACCOUNT_REGISTRATION_FALSE_POSITIVE"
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
        loading = getattr(self.entry_recovery, "is_loading_screen", None)
        if callable(loading) and loading(screen) is True:
            return False, None                          # it goes away by itself: keep waiting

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
            # Popup policy: ESC first, Close X only when ESC did not close it.
            how = None
            dismiss = getattr(self.entry_recovery, "dismiss_popup_esc_first", None)
            if callable(dismiss):
                try:
                    result = dismiss(screen, close_threshold=0.12)
                    if isinstance(result, tuple) and len(result) == 2:
                        how = result[1]
                except Exception as e:
                    logger.debug("dismiss_popup_esc_first exception: %s", e)
            if how is not None:
                logger.info("Dismissing popup (ESC first): %s (X seen at %s)", how, close_pos)
                return True, None
            cx, cy = close_pos
            logger.info("Dismissing popup via Close X at (%d, %d)", cx, cy)
            if hasattr(self.adapter, "click"):
                self.adapter.click(cx, cy)
            self.sleep_fn(1.0)
            return True, None

        # Fullscreen views use a verified back-arrow landmark instead of a modal X.
        if not self._has_queue_landmarks(screen):
            for rel_path in (
                os.path.join("patterns", "Shared", "top_left_back_arrow.png"),
                os.path.join("patterns", "Army", "frame_detail_back_button.png"),
            ):
                back = self._match_external_template(screen, rel_path, .78)
                if back is not None:
                    self._click_norm(back[0], back[1])
                    self.sleep_fn(getattr(self.config, "ClickDelay", .8))
                    return True, None

        # 4. Check if a modal container is confirmed, but neither reward nor close X was identifiable
        is_modal, modal_reason = self._is_modal_active(screen)
        if is_modal:
            logger.warning("Unknown popup container confirmed (%s) with no identifiable close button", modal_reason)
            self._save_diagnostic_screenshot("unknown_popup", screen)
            return False, "UNKNOWN_POPUP"

        return False, None

    def _match_external_template(
        self, screen: Optional[np.ndarray], relative_path: str, threshold: float
    ) -> Optional[Tuple[float, float, float]]:
        if screen is None or screen.size == 0:
            return None
        path = relative_path
        if not os.path.isabs(path):
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), path)
        template = cv2.imread(path, cv2.IMREAD_COLOR) if os.path.exists(path) else None
        if template is None or screen.shape[0] < template.shape[0] or screen.shape[1] < template.shape[1]:
            return None
        result = cv2.matchTemplate(screen, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(result)
        if score < threshold:
            return None
        th, tw = template.shape[:2]
        return ((loc[0] + tw / 2) / screen.shape[1], (loc[1] + th / 2) / screen.shape[0], float(score))

    def _verify_screen_with_popup_handling(
        self,
        verify_fn: Callable[[np.ndarray], bool],
        screen_name: str = "screen",
        initial_screen: Optional[np.ndarray] = None,
        max_popup_dismissals: int = 3,
        stabilize_delay: float = 0.8,
        timeout: float = 12.0,
        max_popups: Optional[int] = None,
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
        if max_popups is not None:
            max_popup_dismissals = max_popups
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
        self._mark_zone00_verified(False, "UNKNOWN_ZONE")
        self._report_progress("RESET_TO_MAIN_ZONE", "Initiating canonical camera reset to MAIN_ZONE with popup handling...")

        # Step 1: Close active panels until Main City is reached
        sc = self._capture_screen()
        if sc is not None and self._is_modal_active(sc)[0]:
            ok_entry, _ = self._verify_screen_with_popup_handling(
                lambda frame: self._is_main_city_screen(frame) or self._is_world_map_screen(frame),
                "Reset entry",
                initial_screen=sc,
                max_popup_dismissals=3,
                timeout=timeout,
            )
            if ok_entry:
                sc = self._last_screen
        started_on_world_map = bool(
            sc is not None and not self._is_main_city_screen(sc) and self._is_world_map_screen(sc)
        )
        for _ in range(3):
            if started_on_world_map:
                break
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

        if not started_on_world_map:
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
                self._result = BuildingUpgradeResult.RESET_TO_MAIN_ZONE_FAILED
                self.last_error_code = "ERR_ZONE00_RESET_FAILED"
                self._error = f"Failed to reach Main City before World Map toggle: {err_city}"
                return False

        # Step 4: From clean Main City, locate and click Map / Island toggle button
        if not started_on_world_map:
            sc_city = self._last_screen if hasattr(self, "_last_screen") and self._last_screen is not None else self._capture_screen()
            map_match = self._match_landmark(sc_city, "main_city_island", threshold=0.45) if sc_city is not None else None
            if map_match is None:
                island_ref = self.store.get_ref_box("main_city_island")
                if island_ref is not None:
                    map_match = ((island_ref[0][0] + island_ref[1][0]) / 2.0, (island_ref[0][1] + island_ref[1][1]) / 2.0, 1.0)
            if map_match is None:
                self._result = BuildingUpgradeResult.RESET_TO_MAIN_ZONE_FAILED
                self.last_error_code = "ERR_ZONE00_RESET_FAILED"
                self._error = "main_city_island landmark/reference unavailable"
                return False

            self._report_progress("RESET_TO_MAIN_ZONE", f"Switching to World Map via ({map_match[0]:.3f}, {map_match[1]:.3f})...")
            self._click_norm(map_match[0], map_match[1])
            self.sleep_fn(max(2.0, getattr(self.config, "ClickDelay", .8) + getattr(self.config, "stabilize_delay", .8)))

        # Step 5 & 6: Verify World Map with popup handling
        ok_wm, err_wm = self._verify_screen_with_popup_handling(
            self._is_world_map_screen,
            "World Map",
            initial_screen=sc if started_on_world_map else None,
            max_popup_dismissals=3,
            timeout=timeout,
        )
        if not ok_wm:
            logger.warning("World Map state could not be verified: %s", err_wm)
            self._result = BuildingUpgradeResult.RESET_TO_MAIN_ZONE_FAILED
            self.last_error_code = "ERR_ZONE00_RESET_FAILED"
            self._error = f"World Map transition failed: {self._result.value}"
            return False

        # Step 7: Return to Main City using Castle toggle
        sc_wm = self._last_screen if hasattr(self, "_last_screen") and self._last_screen is not None else self._capture_screen()
        castle_ref = self.store.get_ref_box("world_map_castle")
        castle_match = (
            self._match_landmark(sc_wm, "world_map_castle", threshold=0.45, roi_norm=castle_ref)
            if sc_wm is not None
            else None
        )
        if castle_match is None:
            if castle_ref is not None:
                castle_match = ((castle_ref[0][0] + castle_ref[1][0]) / 2.0, (castle_ref[0][1] + castle_ref[1][1]) / 2.0, 1.0)
        if castle_match is None:
            self._result = BuildingUpgradeResult.RESET_TO_MAIN_ZONE_FAILED
            self.last_error_code = "ERR_ZONE00_RESET_FAILED"
            self._error = "world_map_castle landmark/reference unavailable"
            return False

        self._report_progress("RESET_TO_MAIN_ZONE", f"Returning to Main City via ({castle_match[0]:.3f}, {castle_match[1]:.3f})...")
        self._click_norm(castle_match[0], castle_match[1])
        # Step 8: Wait for game screen loading & camera stabilization
        self.sleep_fn(max(2.0, getattr(self.config, "ClickDelay", .8) + getattr(self.config, "stabilize_delay", .8)))

        # Step 9 & 10: Verify Main City with popup handling
        ok_city2, err_city2 = self._verify_screen_with_popup_handling(
            self._is_main_city_screen,
            "Main City (Post-World Map)",
            max_popup_dismissals=3,
            timeout=min(timeout, 12.0),
        )
        if not ok_city2 and err_city2 == BuildingUpgradeResult.SCREEN_TRANSITION_TIMEOUT:
            # A lost tap: the phone stood on the World Map for a minute (Kiwano, Cantaloupe, 2027-01-02).
            sc_lost = self._capture_screen()
            lost = sc_lost is not None and self._is_world_map_screen(sc_lost)
            if lost:
                logger.info("[ZONE00_RESET] Still on the World Map: tapping the city once more")
                self._click_norm(castle_match[0], castle_match[1])
                self.sleep_fn(3.0)
            if lost or timeout > 12.0:
                ok_city2, err_city2 = self._verify_screen_with_popup_handling(
                    self._is_main_city_screen,
                    "Main City (Post-World Map)",
                    max_popup_dismissals=3,
                    timeout=timeout if lost else timeout - 12.0,
                )
        if not ok_city2:
            logger.warning("Main City could not be verified after World Map toggle: %s", err_city2)
            self._result = BuildingUpgradeResult.RESET_TO_MAIN_ZONE_FAILED
            self.last_error_code = "ERR_ZONE00_RESET_FAILED"
            self._error = f"Return to Main City failed: {self._result.value}"
            return False

        # Step 11: After interface is clean of popups, verify City Hall at calibrated MAIN_ZONE
        start_city = time.time()
        main_zone_confirmed = False
        moves, self._home_slack = 0, 22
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
                    self._last_screen = sc_final
                    break
                if sc_final is not None and moves < 6 and self._bring_hall_home(sc_final):
                    moves += 1
                    if moves >= 3:                      # good enough rather than no filler job at all
                        self._home_slack = 45
                    start_city = time.time()            # every move gets its own time to settle
            self.sleep_fn(0.8)
            sc_final = self._capture_screen()

        if not main_zone_confirmed:
            logger.warning("City Hall could not be verified at calibrated MAIN_ZONE after reset")
            self._result = BuildingUpgradeResult.RESET_TO_MAIN_ZONE_FAILED
            self.last_error_code = "ERR_ZONE00_RESET_FAILED"
            self._error = "City Hall reference not found at calibrated MAIN_ZONE after reset"
            return False

        # Step 12: Only when MAIN_ZONE is valid, allow Zone Navigator to set current_zone_id
        self._mark_zone00_verified(True)

        logger.info("[ZONE00_RESET] VERIFIED_ZONE_00 confirmed via WORLD_MAP -> MAIN_CITY")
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

        count = self._team_count(screen)
        if count is not None:
            (busy, total), spot = count
            debug_info["reason"] = f"COUNT_{busy}/{total}"
            return ("IDLE" if busy < total else "BUSY"), spot, debug_info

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

    def _team_count(self, screen: np.ndarray) -> Optional[Tuple[Tuple[int, int], Tuple[float, float, float]]]:
        """((busy, total), place) of the construction teams; "1/2" still has a free team. None when not surely read."""
        if not self._phone_checks:
            return None
        from city_expansion_task import find_build_team_icon, read_team_count
        h, w = screen.shape[:2]
        icon = find_build_team_icon(screen, .66) if w == 400 else None
        count = read_team_count(screen, icon)
        return (count, (icon[0] / w, icon[1] / h, 1.0)) if count else None

    # -- Construction time (wake time of the auto schedule) ---------------------

    def _read_upgrade_clock(self, screen: Optional[np.ndarray], button: Tuple[float, float, float]) -> None:
        """Keep the build time shown above the Upgrade button; call before tapping it."""
        if screen is None or self._upgrade_clock_s is not None:
            return
        from build_clock import read_upgrade_clock
        h, w = screen.shape[:2]
        self._upgrade_clock_s = read_upgrade_clock(screen, button[0] * w, button[1] * h)

    def _read_team_panel_time(self) -> None:
        """Open "Doi ngu xay dung" with the hammer icon, read the remaining time, close it.

        Only the hammer is tapped: the panel also holds buttons that cost money.
        Never fails the task; without a time the schedule uses its other wakes.
        """
        try:
            from build_clock import read_team_clock
            from city_expansion_task import find_build_team_icon

            def hammer(frame):
                # Bright only while nothing covers the city.
                return find_build_team_icon(frame, .66) if frame is not None and frame.size else None

            screen = self._capture_screen()
            icon = hammer(screen)
            if icon is None:
                logger.info("[BUILD_CLOCK] Hammer icon not visible; remaining time not read.")
                return
            h, w = screen.shape[:2]
            if not self._click_norm(icon[0] / w, icon[1] / h):
                return
            opened, seconds = False, None
            for _ in range(3):
                self.sleep_fn(1.2)
                frame = self._capture_screen()
                opened = frame is not None and hammer(frame) is None
                seconds = read_team_clock(frame) if opened else None
                if seconds:
                    break
            if seconds:
                self._build_done_at = time.time() + seconds
            for _ in range(2):
                if not opened:
                    break
                self._press_esc(confirmed_overlay=True)
                self.sleep_fn(.8)
                opened = hammer(self._capture_screen()) is None
            if opened:
                logger.warning("[BUILD_CLOCK] Construction team panel did not close; exit recovery takes over.")
        except InterruptedError:
            raise
        except Exception as exc:
            logger.warning("[BUILD_CLOCK] Construction team panel failed: %s", exc)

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
        # Suppress weak main_city_map_menu / fallback matches when the World Map
        # return-to-city castle button is clearly present in the bottom-left ROI.
        castle_ref = self.store.get_ref_box("world_map_castle")
        if self._match_landmark(screen, "world_map_castle", threshold=0.70, roi_norm=castle_ref) is not None:
            return False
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
        # Queue HUD is authoritative Main City evidence and suppresses weak
        # castle correlations against textured city buildings.
        if self._has_queue_landmarks(screen):
            return False
        castle_ref = self.store.get_ref_box("world_map_castle")
        if self._match_landmark(screen, "world_map_castle", threshold=0.45, roi_norm=castle_ref) is not None:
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
        # On a phone the real hall scores .73-1.0, while .45 is also reached by fog and roofs (farm 2026-12-28).
        phone = screen.ndim == 3 and screen.shape[1] == 400 and screen.shape[0] >= 700
        thresh = 0.70 if phone else 0.45
        hall_match = self._match_landmark(screen, "building_main_hall", threshold=thresh)
        if hall_match is None:
            hall_match = self._match_landmark(screen, "building_alliance_city", threshold=thresh)
        if hall_match is None:
            if not phone:
                return False
            spot = self._hall_spot(screen)
            home = self._home_spot(screen)
            return spot is not None and max(abs(spot[0] - home[0]), abs(spot[1] - home[1])) < self._home_slack
        if self.landmarks.get_ref_box("building_main_hall") is not None:
            mx, my = hall_match[:2]
            return 0.20 <= mx <= 0.85 and 0.20 <= my <= 0.78
        return True

    _home_features = None
    _home_slack = 22                        # px; the zone routes start from here
    HALL_ON_REFERENCE = (167, 300)          # dome of the Main Hall on patterns/Shared/main_zone_city.png (400x822)

    @staticmethod
    def _home_spot(screen: np.ndarray) -> Tuple[int, int]:
        """Where the dome of the Main Hall stands at MAIN_ZONE: the game centres on what the phone shows, so
        the black status bar on top of some phones is left out."""
        h = screen.shape[0]
        lit = np.nonzero(screen[:60].reshape(60, -1).max(axis=1) > 25)[0]
        top = int(lit[0]) if len(lit) else 0
        return 167, top + (h - top) // 2 - 111

    def _hall_spot(self, screen: np.ndarray) -> Optional[Tuple[float, float]]:
        """Dome of the Main Hall, found by laying a picture of its whole neighbourhood over the screen.

        Works with the hall seen from elsewhere, half covered or just outside the screen."""
        if self._home_features is None:
            ref = cv2.imread(os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns", "Shared", "main_zone_city.png"))
            if ref is None:
                return None
            self._home_features = city_features(ref)
        move = camera_map(self._home_features, screen)
        if move is None:
            return None
        x, y = move(*self.HALL_ON_REFERENCE)
        h, w = screen.shape[:2]
        return (x, y) if -.25 * w < x < 1.25 * w and 0 < y < h else None

    # The game takes a drag of ~22 px for a tap. On the hall it opened the ring, and the next one hit "Thong tin
    # thanh pho" (farm 2027-01-01: 217 times in a day, the hall never moved sideways). So a short way is made of
    # two long drags: too far, then back.
    SHORT_DRAG = 100

    def _bring_hall_home(self, screen: np.ndarray) -> bool:
        """One step towards MAIN_ZONE. A young city opens on the next locked plot instead of the Main Hall:
        its line "Cap chu thanh dat Lv.X" takes the camera to the hall, a drag does the rest."""
        if screen.ndim != 3 or screen.shape[1] != 400 or screen.shape[0] < 700:
            return False
        h, w = screen.shape[:2]
        spot = self._hall_spot(screen)
        if spot is None:
            from city_expansion_task import find_lock_label
            label = find_lock_label(screen)
            if label is None:
                return False
            logger.info("[ZONE00_RESET] The city opened on a locked plot: tapping its line at %s to go to the Main Hall", label)
            self._click_norm(label[0] / w, label[1] / h)
            self.sleep_fn(2.0)
            return True
        home = self._home_spot(screen)
        dx, dy = (int(max(-240, min(240, home[i] - spot[i]))) for i in (0, 1))
        logger.info("[ZONE00_RESET] Main Hall at (%d, %d), dragging it by (%d, %d)", *spot, dx, dy)
        cx, cy = w // 2, h // 2
        for name, by in (("RIGHT" if dx > 0 else "LEFT", dx), ("DOWN" if dy > 0 else "UP", dy)):
            if abs(by) < 15:
                continue
            legs = [(name, by)]
            if abs(by) < self.SHORT_DRAG:
                extra = self.SHORT_DRAG if by > 0 else -self.SHORT_DRAG
                legs = [(name, by + extra), ({"RIGHT": "LEFT", "LEFT": "RIGHT", "DOWN": "UP", "UP": "DOWN"}[name], -extra)]
            for way, d in legs:
                start, end = (cx - d // 2, cy), (cx + d - d // 2, cy)
                if name in ("UP", "DOWN"):
                    start, end = (cx, cy - d // 2), (cx, cy + d - d // 2)
                if not self.navigator._swipe_with_icon_dodge(way, start, end, w, h):
                    break
        return True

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
        self.sleep_fn(1.5)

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

    def _is_quick_drawer_open(self, screen: np.ndarray) -> bool:
        checks = (
            (os.path.join("patterns", "Army", "frame_recruit_panel_header.png"), .80),
            (os.path.join("patterns", "Army", "frame_barracks_label.png"), .80),
            (os.path.join("patterns", "Army", "frame_mech_workshop_label.png"), .80),
            (os.path.join("patterns", "AllianceTech", "slot_alliance_donation.png"), .80),
            (os.path.join("patterns", "WoundedHealing", "slot_logistics_center.png"), .80),
            (os.path.join("patterns", "OfficerRecruit", "slot_officer_recruit_center.png"), .80),
        )
        return any(self._match_external_template(screen, path, threshold) is not None for path, threshold in checks)

    def _close_quick_drawer_if_open(self, screen: np.ndarray) -> bool:
        if not self._is_quick_drawer_open(screen):
            return True
        logger.info("[ENTRY_RECOVERY] Quick Drawer open at entry; collapsing drawer.")
        collapse = self._match_landmark(screen, "frame_quick_menu_arrow", threshold=.78)
        if collapse is not None:
            self._click_norm(collapse[0], collapse[1])
        else:
            dismissed, _ = self._dismiss_active_popup(screen)
            if not dismissed:
                self._press_esc()
        self.sleep_fn(getattr(self.config, "ClickDelay", .8))
        after = self._capture_screen()
        if after is not None and self._is_exit_modal_present(after):
            self._handle_exit_game_modal(after)
            after = self._capture_screen()
        self._last_screen = after
        return after is not None and not self._is_quick_drawer_open(after)

    def _normalize_entry_state(
        self,
    ) -> Tuple[bool, Optional[BuildingUpgradeResult], Optional[np.ndarray]]:
        """Normalize the supported entry matrix without blind UI interaction."""
        guard = getattr(self, "device_identity_guard", None) or getattr(self.adapter, "device_identity_guard", None)
        if guard is not None:
            try:
                validator = next((getattr(guard, name) for name in ("validate", "validate_identity", "check")
                                  if callable(getattr(guard, name, None))), guard if callable(guard) else None)
                verdict = validator() if validator is not None else False
                valid = verdict[0] if isinstance(verdict, tuple) else bool(verdict)
            except Exception:
                valid = False
            if not valid:
                self.last_error_code = "ERR_ENTRY_STATE_INVALID"
                return False, BuildingUpgradeResult.ENTRY_STATE_INVALID, None

        sc = self._capture_screen()
        for _ in range(3):
            loading = sc is None
            has_entry_landmark = bool(sc is not None and (
                self._has_queue_landmarks(sc)
                or self._match_landmark(sc, "main_city_island", threshold=.45) is not None
                or self._match_landmark(sc, "world_map_castle", threshold=.45) is not None
                or self._match_landmark(sc, "building_resource_gold", threshold=.78) is not None
                or self._match_landmark(sc, "building_upgrade_panel", threshold=.65) is not None
            ))
            modal_present = bool(sc is not None and self._is_modal_active(sc)[0])
            if (not loading and not has_entry_landmark and not modal_present and self.entry_recovery is not None
                    and hasattr(self.entry_recovery, "is_loading_or_splash")):
                try:
                    loading = bool(self.entry_recovery.is_loading_or_splash(sc))
                except Exception:
                    loading = False
            if not loading and sc is not None and sc.max() == 0:
                loading = True
            if not loading:
                break
            self.sleep_fn(getattr(self.config, "stabilize_delay", .8))
            sc = self._capture_screen()
        if sc is None or (sc.size and sc.max() == 0):
            self.last_error_code = "ERR_ENTRY_STATE_INVALID"
            return False, BuildingUpgradeResult.ENTRY_STATE_INVALID, sc

        if self._match_landmark(sc, "building_resource_gold", threshold=.78) is not None:
            # Gold is never clicked. A verified close/back action is the only cleanup.
            self._error = "Gold confirmation was already active at task entry"
            self.last_error_code = "ERR_GOLD_FORBIDDEN"
            self._dismiss_active_popup(sc)
            return False, BuildingUpgradeResult.GOLD_CONFIRMATION_BLOCKED, sc

        if self._match_landmark(sc, "building_upgrade_panel", threshold=.65) is not None:
            logger.info("[ENTRY_RECOVERY] Pre-opened building_upgrade_panel detected at entry; closing panel to normalize state.")
            self._mark_zone00_verified(False, "UNKNOWN_ZONE")
            dismissed, _ = self._dismiss_active_popup(sc)
            if not dismissed:
                self._press_esc()
            self.sleep_fn(getattr(self.config, "ClickDelay", .8))
            sc = self._capture_screen()
            if sc is not None and self._is_exit_modal_present(sc):
                self._handle_exit_game_modal(sc)
                sc = self._capture_screen()

        if sc is not None and self._is_quick_drawer_open(sc):
            if not self._close_quick_drawer_if_open(sc):
                self.last_error_code = "ERR_ENTRY_STATE_INVALID"
                return False, BuildingUpgradeResult.ENTRY_STATE_INVALID, self._last_screen
            sc = self._last_screen

        if sc is not None and self._match_up_menu(sc) is not None:
            logger.info("[ENTRY_RECOVERY] Residual radial UP menu detected at entry; dismissing before scan.")
            self._mark_zone00_verified(False, "UNKNOWN_ZONE")
            self._press_esc()
            self.sleep_fn(getattr(self.config, "ClickDelay", .8))
            sc = self._capture_screen()
            if sc is not None and self._is_exit_modal_present(sc):
                self._handle_exit_game_modal(sc)
                sc = self._capture_screen()

        if sc is not None and not self._is_main_city_screen(sc) and not self._is_world_map_screen(sc):
            self._mark_zone00_verified(False, "UNKNOWN_ZONE")
        ok, err = self._verify_screen_with_popup_handling(
            lambda frame: self._is_main_city_screen(frame) or self._is_world_map_screen(frame),
            "Entry Main City or World Map",
            initial_screen=sc,
            max_popup_dismissals=3,
            timeout=8.0,
        )
        if not ok:
            self.last_error_code = "ERR_ENTRY_STATE_INVALID"
            return False, BuildingUpgradeResult.ENTRY_STATE_INVALID, sc
        last_entry_screen = getattr(self, "_last_screen", None)
        sc = last_entry_screen if last_entry_screen is not None else sc

        if not self._is_main_city_screen(sc) and self._is_world_map_screen(sc):
            logger.info("[ENTRY_RECOVERY] Starting from WORLD_MAP; transitioning to MAIN_CITY via world_map_castle.")
            castle_ref = self.store.get_ref_box("world_map_castle")
            castle = self._match_landmark(sc, "world_map_castle", threshold=.45, roi_norm=castle_ref)
            if castle is None:
                if castle_ref is not None:
                    castle = ((castle_ref[0][0] + castle_ref[1][0]) / 2, (castle_ref[0][1] + castle_ref[1][1]) / 2, 1.0)
            if castle is None:
                self.last_error_code = "ERR_ZONE00_RESET_FAILED"
                return False, BuildingUpgradeResult.RESET_TO_MAIN_ZONE_FAILED, sc
            self._click_norm(castle[0], castle[1])
            self.sleep_fn(max(2.0, getattr(self.config, "ClickDelay", .8) + getattr(self.config, "stabilize_delay", .8)))
            city_ok, _ = self._verify_screen_with_popup_handling(
                self._is_main_city_screen, "Main City from World Map", max_popup_dismissals=3
            )
            sc = self._last_screen
            if not city_ok or not self._is_main_zone_confirmed(sc):
                self.last_error_code = "ERR_ZONE00_RESET_FAILED"
                return False, BuildingUpgradeResult.RESET_TO_MAIN_ZONE_FAILED, sc
            self._mark_zone00_verified(True)
            return True, None, sc

        visual_state, _ = self._analyze_visual_context(sc)
        island_visible = self._match_landmark(sc, "main_city_island", threshold=.65) is not None
        displaced = self.navigator.current_zone_id not in (None, "ZONE_00_MAIN")
        force_reset = bool(getattr(self.config, "force_entry_zone00_reset", False))
        if not self._zone00_verified:
            if visual_state == "SYNTHETIC_CANVAS" and self._is_main_zone_confirmed(sc):
                self._mark_zone00_verified(True)
            elif (visual_state != "SYNTHETIC_CANVAS" or force_reset or displaced
                  or (island_visible and getattr(self.config, "enforce_zone00_reset_on_entry", True))):
                if not self.reset_to_main_zone():
                    self.last_error_code = "ERR_ZONE00_RESET_FAILED"
                    return False, BuildingUpgradeResult.RESET_TO_MAIN_ZONE_FAILED, sc
                sc = self._last_screen
            else:
                self._mark_zone00_verified(False, "ASSUMED_ZONE_00")
        return True, None, sc

    def run(self, cancel_token=None) -> BuildingUpgradeResult:
        self._start_time = time.time()
        self._is_running = True
        self._cancelled = False
        self._error = None
        self._resource_replenish_confirmed = False
        self._limit_note = None
        self._main_need = None
        self._set_lifecycle("RUNNING", "CMD_START")

        try:
            # 1. Main City Entry Check
            self._set_state(BuildingUpgradeState.MAIN_CITY_VERIFY)
            self._report_progress("MAIN_CITY_VERIFY", "Verifying Main City entry state...")
            normalized, entry_result, screen = self._normalize_entry_state()
            if not normalized:
                self._error = self._error or "Unable to normalize building-upgrade entry state"
                self._result = entry_result or BuildingUpgradeResult.ENTRY_STATE_INVALID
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
            if q_status == "UNKNOWN":
                # Bounded settle retry for transient HUD ambiguity (e.g., right after WORLD_MAP -> MAIN_CITY)
                for attempt in range(2):
                    if self._check_cancellation(cancel_token):
                        self._result = BuildingUpgradeResult.CANCELLED
                        return self._finalize_run()
                    self.sleep_fn(1.0)
                    if self._check_cancellation(cancel_token):
                        self._result = BuildingUpgradeResult.CANCELLED
                        return self._finalize_run()
                    retry_screen = self._capture_screen()
                    if retry_screen is not None:
                        screen = retry_screen
                        q_status, q_match, q_debug = self._detect_queue_status(screen)
                        if q_status in ("IDLE", "BUSY"):
                            logger.info(
                                "[QUEUE_CHECK] Queue status settled to %s on retry %d/2.",
                                q_status,
                                attempt + 1,
                            )
                            break
            if q_status == "BUSY":
                # Queue is 1/1 busy -> Safe Stop
                self._result = BuildingUpgradeResult.QUEUE_BUSY
                self._error_code = "ERR_QUEUE_BUSY"
                self._report_progress("QUEUE_CHECK", "All construction teams are busy. Safe stopping.")
                self._read_team_panel_time()
                return self._finalize_run()
            elif q_status == "UNKNOWN":
                # Queue state ambiguous or unverified -> Safe Stop per policy
                self._result = BuildingUpgradeResult.QUEUE_BUSY
                self._error_code = "ERR_QUEUE_BUSY"
                self._error = f"Construction queue state is ambiguous: {q_debug.get('reason')}. Safe stopping."
                self._report_progress("QUEUE_CHECK", self._error)
                return self._finalize_run()
            else:
                self._report_progress("QUEUE_CHECK", "A construction team is free. Proceeding.")

            # 3. Target Building Navigation & Candidate Selection
            self._set_state(BuildingUpgradeState.CITY_SCANNING)
            target_key = BUILDING_KEY_ALIASES.get(self.config.target_building, self.config.target_building)
            target_zones = self.navigator.get_zones_for_building(target_key)
            if self._search_other_zones and target_zones:
                target_zones = target_zones + self.navigator.get_other_zones(target_key)
            self._pick = None
            if self._lowest_first and target_zones and target_key not in UNIQUE_BUILDING_KEYS:
                survey = self._survey_copies(cancel_token)
                if self._check_cancellation(cancel_token):
                    self._result = BuildingUpgradeResult.CANCELLED
                    return self._finalize_run()
                if not survey.fit and survey._result in NOTHING_TO_UPGRADE:
                    self._result = survey._result       # every copy was opened: do not open them all again
                    self._error, self._error_code, self._limit_note = survey._error, survey._error_code, survey._limit_note
                    return self._finalize_run()
                if survey.fit:
                    self._pick = min(survey.fit)
                    if survey._result is not BuildingUpgradeResult.CANCELLED and self._pick.level <= GAME_MAX_LEVEL:
                        self._copy_floors[target_key] = self._pick.level       # every copy was seen
                    self._report_progress("CITY_SCANNING", f"{len(survey.fit)} copies can be upgraded; lowest is Lv.{self._pick.level}.")
                    target_zones = [self._pick.zone] + [z for z in target_zones if z != self._pick.zone]
                self._mark_zone00_verified(False, "UNKNOWN_ZONE")       # the survey left the camera anywhere
                self.navigator.current_zone_id = "UNKNOWN_ZONE"
                self._set_state(BuildingUpgradeState.CITY_SCANNING)
            tried: List[Tuple[str, np.ndarray, float, float]] = []      # (zone, frame, x, y) of every candidate tapped
            self._report_progress("CITY_SCANNING", f"Navigating zones for target building: {target_key} (zones: {target_zones})...")

            candidate_found = False
            chosen_candidate: Optional[CandidateBuilding] = None
            blocked_by_city_hall_encountered = False
            evaluated_results: List[BuildingUpgradeResult] = []

            # Primary Path: Zone Navigator
            if target_zones:
                usual = self.navigator.get_zones_for_building(target_key)
                kinds = {b for z in usual if z in self.navigator.zones for b in self.navigator.zones[z].candidate_buildings}
                for zid in target_zones:
                    if tried and zid not in usual and not kinds & set(self.navigator.zones[zid].candidate_buildings):
                        continue            # it stands where it should; more copies are only expected among its kind
                    if self._check_cancellation(cancel_token):
                        self._result = BuildingUpgradeResult.CANCELLED
                        return self._finalize_run()

                    # Zone Navigation Safety: If camera moved from MAIN_ZONE, reset to MAIN_ZONE first
                    if (self.navigator.current_zone_id is not None and self.navigator.current_zone_id != "ZONE_00_MAIN") or (
                        self.navigator.current_zone_id == "ZONE_00_MAIN" and not self._zone00_verified
                        and self.navigator.camera_zone_state != "ASSUMED_ZONE_00"
                    ):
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
                    self._zone00_verified = self.navigator.camera_zone_state == "VERIFIED_ZONE_00"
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
                        if self._pick is not None and zid == self._pick.zone:
                            pick = self._pick
                            candidates = sorted(candidates, key=lambda c: np.hypot(c.norm_x - pick.x, c.norm_y - pick.y))
                        tapped_here = False
                        for cand in candidates:
                            cand.zone_id = zid
                            if self.scanner.is_visited_or_blacklisted(cand.norm_x, cand.norm_y, zone_id=zid):
                                continue
                            if self._search_other_zones:
                                if self._already_tried(tried, zid, screen_zone, cand):
                                    self._report_progress("CITY_SCANNING", f"{cand.candidate_id} was already tried from another zone. Skipping.")
                                    continue
                                spot = (zid, screen_zone, cand.screen_x, cand.screen_y)
                            if self._phone_checks and tapped_here and not self._follow_camera(cand, screen_zone, zid):
                                self._report_progress("CITY_SCANNING", f"{cand.candidate_id} is out of view now. Skipping.")
                                continue
                            if self._phone_checks and not self._clear_of_side_icons(cand, screen_zone, zid):
                                self._report_progress("CITY_SCANNING", f"{cand.candidate_id} stays under the icons on the left edge. Skipping.")
                                tapped_here = True              # the camera was moved
                                continue
                            tapped_here = True

                            viable, cand_res = self._evaluate_candidate(cand, zone_id=zid, cancel_token=cancel_token)
                            if self._search_other_zones and cand.up_confirmed \
                                    and cand.rejection_reason != CandidateRejectionReason.WRONG_BUILDING.value:
                                tried.append(spot)          # a tap that missed may do better from another zone
                            evaluated_results.append(cand_res)
                            if cand_res in LEVEL_HOLD_RESULTS and target_key in UNIQUE_BUILDING_KEYS:
                                self._result = cand_res     # there is no other copy to look for
                                return self._finalize_run()
                            if cand_res == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL:
                                blocked_by_city_hall_encountered = True
                                if target_key in UNIQUE_BUILDING_KEYS:
                                    self._result = cand_res
                                    self._error_code = BuildingUpgradeErrorCode.ERR_BLOCKED_BY_CITY_HALL.value
                                    self._error = "Unique building is blocked by City Hall requirement"
                                    return self._finalize_run()
                                continue
                            elif (not viable and self._dependency_depth > 0) or cand_res in (BuildingUpgradeResult.CANCELLED,
                                              BuildingUpgradeResult.NAVIGATION_REFERENCE_LOST,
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
                                self._mark_zone00_verified(False, "UNKNOWN_ZONE")
                                self.sleep_fn(0.5)
                            except Exception as pe:
                                logger.warning("Local pan swipe failed: %s", pe)
                                break
                        else:
                            break

                    if candidate_found:
                        break

            # Fallback Path: City Scanner patrol sweep (e.g. if building not in zone config or pass-based scanner requested)
            if not candidate_found and not blocked_by_city_hall_encountered \
                    and not LEVEL_HOLD_RESULTS.intersection(evaluated_results):
                is_center_fallback_target = target_key in ("building_main_hall", "building_city_wall")
                if is_center_fallback_target:
                    cand = CandidateBuilding(
                        building_type=target_key, norm_x=0.5, norm_y=0.5,
                        screen_x=0, screen_y=0, confidence=0.0,
                        zone_id="ZONE_00_MAIN", pass_index=0,
                    )
                    viable, cand_res = self._evaluate_candidate(cand, zone_id="ZONE_00_MAIN", cancel_token=cancel_token)
                    evaluated_results.append(cand_res)
                    if cand_res == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL:
                        blocked_by_city_hall_encountered = True
                        if target_key in UNIQUE_BUILDING_KEYS:
                            self._result = cand_res
                            self._error_code = BuildingUpgradeErrorCode.ERR_BLOCKED_BY_CITY_HALL.value
                            self._error = "Unique building is blocked by City Hall requirement"
                            return self._finalize_run()
                    elif (not viable and self._dependency_depth > 0) or cand_res in (BuildingUpgradeResult.CANCELLED,
                                      BuildingUpgradeResult.NAVIGATION_REFERENCE_LOST,
                                      BuildingUpgradeResult.MAX_DEPENDENCY_DEPTH_EXCEEDED,
                                      BuildingUpgradeResult.DEPENDENCY_LOOP_DETECTED):
                        self._result = cand_res
                        return self._finalize_run()
                    elif viable:
                        chosen_candidate = cand
                        candidate_found = True
                        self._upgraded_building_norm = (cand.norm_x, cand.norm_y)
                        self._upgraded_zone_id = cand.zone_id
                else:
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
                                evaluated_results.append(cand_res)
                                if cand_res == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL:
                                    blocked_by_city_hall_encountered = True
                                    if target_key in UNIQUE_BUILDING_KEYS:
                                        self._result = cand_res
                                        self._error_code = BuildingUpgradeErrorCode.ERR_BLOCKED_BY_CITY_HALL.value
                                        self._error = "Unique building is blocked by City Hall requirement"
                                        return self._finalize_run()
                                    continue
                                elif (not viable and self._dependency_depth > 0) or cand_res in (BuildingUpgradeResult.CANCELLED,
                                                  BuildingUpgradeResult.NAVIGATION_REFERENCE_LOST,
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
                            if self.scanner.patrol_swipe(pass_idx):
                                self._mark_zone00_verified(False, "UNKNOWN_ZONE")

            if not candidate_found or chosen_candidate is None:
                if LEVEL_HOLD_RESULTS.intersection(evaluated_results):
                    if BuildingUpgradeResult.LEVEL_UNREADABLE in evaluated_results:
                        self._result = BuildingUpgradeResult.LEVEL_UNREADABLE
                    elif BuildingUpgradeResult.BLOCKED_BY_CITY_HALL in evaluated_results:
                        self._result = BuildingUpgradeResult.BLOCKED_BY_CITY_HALL
                        self._error = f"{self._limit_note}; the other copies need the City Hall first"
                    else:
                        self._result = BuildingUpgradeResult.LEVEL_LIMIT_REACHED
                        missed = sum(r != BuildingUpgradeResult.LEVEL_LIMIT_REACHED for r in evaluated_results)
                        if missed:
                            self._limit_note += f" ({missed} chỗ khác bấm vào không mở được bảng nâng cấp đúng loại)"
                    return self._finalize_run()

                if evaluated_results and all(
                    result == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL
                    for result in evaluated_results
                ):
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
            if up_confirm_match is None:
                up_confirm_match = self._match_landmark(screen_confirm, "building_upgrade_free", threshold=.65)

            if up_confirm_match is not None:
                self._read_upgrade_clock(screen_confirm, up_confirm_match)
                self._click_norm(up_confirm_match[0], up_confirm_match[1])
                self.sleep_fn(1.5)
            started_at = time.time()

            # 8. Return to Main City and Verify Queue Transition (0/1 -> 1/1)
            self._set_state(BuildingUpgradeState.VERIFYING_QUEUE)
            self._report_progress("VERIFYING_QUEUE", "Returning to Main City & verifying queue transition...")
            # The game closes the upgrade panel by itself after a successful
            # confirm and shows the Alliance Help hand above the building.
            # Judge on a fresh post-click frame (``_last_screen`` still holds
            # the pre-click panel) and retract only a panel that is still open;
            # ESC on the clean city opens the exit-game modal. Standard
            # threshold: the panel strip scores ~0.53 on a clean 400x844 city.
            screen_after_confirm = self._capture_screen()
            if self._phone_checks and self._refuse_gold_prompt(screen_after_confirm):
                self._result = BuildingUpgradeResult.INSUFFICIENT_RESOURCES
                return self._finalize_run()
            if (
                screen_after_confirm is not None
                and self._match_landmark(screen_after_confirm, "building_upgrade_panel", roi_norm=self.store.get_ref_box("building_upgrade_panel")) is not None
            ):
                self._press_esc(confirmed_overlay=True)
                self.sleep_fn(1.0)

            screen_final = self._capture_screen()
            q_status_post, _, _ = self._detect_queue_status(screen_final)
            panel_closed_cleanly = bool(
                q_status_post == "IDLE"
                and self._match_landmark(screen_final, "building_upgrade_panel", roi_norm=self.store.get_ref_box("building_upgrade_panel")) is None
                and self._is_main_city_screen(screen_final)
            )
            if q_status_post != "BUSY" and not panel_closed_cleanly:
                busy_final = self._match_landmark(screen_final, "building_queue_busy", roi_norm=self.store.get_ref_box("building_queue_busy")) or self._match_landmark(screen_final, "building_queue_busy")
                if busy_final is not None:
                    q_status_post = "BUSY"

            if q_status_post != "BUSY" and not panel_closed_cleanly:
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

            if q_status_post != "BUSY" and not panel_closed_cleanly:
                # Retry esc and re-check once. Refresh the frame first so the
                # Drawer Retraction guard in _press_esc judges the current
                # screen, not a stale one.
                self._capture_screen()
                self._press_esc()
                self.sleep_fn(1.0)
                screen_final = self._capture_screen()
                q_status_post, _, _ = self._detect_queue_status(screen_final)
                if q_status_post != "BUSY" and self._match_landmark(screen_final, "building_queue_busy") is not None:
                    q_status_post = "BUSY"

            if q_status_post != "BUSY" and not panel_closed_cleanly:
                self._result = BuildingUpgradeResult.UPGRADE_NOT_CONFIRMED
                self._error = "Queue did not transition to busy (1/1)"
                return self._finalize_run()

            self._upgraded_building = self.config.target_building

            # 9. Alliance Help dispatch
            self._set_state(BuildingUpgradeState.SENDING_ALLIANCE_HELP)
            self._report_progress("ALLIANCE_HELP", "Checking alliance help button...")
            self.sleep_fn(1.5)
            help_status, help_match = self.check_and_send_alliance_help(
                screen=screen_final,
                upgraded_building_norm=self._upgraded_building_norm,
                target_zone_id=self._upgraded_zone_id,
            )
            if help_status == "HELP_SENT":
                self._report_progress("ALLIANCE_HELP", "Alliance help sent successfully.")
            else:
                self._report_progress("ALLIANCE_HELP", f"Alliance help status: {help_status}")

            if self._upgrade_clock_s:
                self._build_done_at = started_at + self._upgrade_clock_s
            elif q_status_post == "BUSY":
                self._read_team_panel_time()

            self.upgrades_started_count = 1
            self._result = BuildingUpgradeResult.SUCCESS
            return self._finalize_run()

        except Exception as e:
            logger.exception("Unexpected error during BuildingUpgradeTask execution: %s", e)
            self._error = str(e)
            self._result = BuildingUpgradeResult.TECHNICAL_FAILURE
            return self._finalize_run()

    def _menu_open(self, screen: Optional[np.ndarray]) -> bool:
        """True when a building's menu shows, whatever its buttons: "Chi tiet" is on every one of them."""
        return screen is not None and self._match_landmark(screen, "building_action_detail", threshold=.76) is not None

    def _close_to_city(self) -> None:
        """Close the upgrade panel, the building menu below it and an exit dialog; never ESC on the bare city."""
        for _ in range(4):
            screen = self._capture_screen()
            if screen is None:
                return
            if self._handle_exit_game_modal(screen):        # an ESC that found nothing to close opened it
                continue
            panel = self._match_landmark(screen, "building_upgrade_panel", threshold=.70)
            if panel is None and self._match_up_menu(screen) is None:
                return
            self._press_esc(confirmed_overlay=True)
            self.sleep_fn(.8)

    # From the recognised point to UP, for the buildings that stand side by side: their menu has two buttons.
    # Menus with more buttons fan out and put UP elsewhere. The steel mill's pictures have two different centres.
    UP_OFFSETS = {BuildingType.STEEL_MILL.value: ((51, 69), (32, 60)), **{b.value: ((34, 56),) for b in (
        BuildingType.HOUSE, BuildingType.FARM, BuildingType.OIL_REFINERY, BuildingType.MINERAL_MINE,
        BuildingType.MEDIC_STATION, BuildingType.TRAINING_GROUNDS)}}

    def _menu_of_tapped(self, cand, before, tap, up_match, sw, sh):
        """The UP button of ``cand`` itself: taps again beside its middle while the menu is a neighbour's."""
        for attempt in range(3):
            screen = self._settled_screen()                             # opening a menu may pan the camera
            up = self._match_up_menu(screen, cand=cand)
            move = None if screen is None else camera_map(before, screen)
            if up is None and attempt == 1 and move is not None and not self._menu_open(screen):
                tap = move(*tap)                                        # the second tap got lost: once more
                self._click_norm(tap[0] / sw, tap[1] / sh)
                self.sleep_fn(1.0)
                before = screen
                continue
            if up is None or move is None:
                return up or (up_match if attempt == 0 else None)
            here = np.array(move(*tap), dtype=float)
            button = np.array((up[0] * sw, up[1] * sh))
            usual = self.UP_OFFSETS.get(cand.building_type)
            if usual is None:
                return up
            off = min((button - here - o for o in usual), key=lambda d: np.hypot(*d))
            far = float(np.hypot(*off))
            logger.info("UP offset of %s: (%.0f, %.0f), %.0f off", cand.candidate_id, *(button - here), far)
            if far < 22 or attempt == 2:
                return up
            # Neighbour: lean away from it. A menu much farther off is just the old one: same spot again.
            spot = here - off / far * (10 if attempt == 0 else 15) if far < 75 else here
            self._report_progress("CITY_SCANNING", f"The menu belongs to another building ({far:.0f} px off); tapping {cand.candidate_id} again.")
            buttons = (button, button - (76, 0))                        # UP and "Chi tiet" of that menu
            if min(np.hypot(*(spot - b)) for b in buttons) < 32:
                self._close_to_city()
                now = self._settled_screen()
                back = None if now is None else camera_map(screen, now)
                if back is None:
                    return None
                spot, here, screen = np.array(back(*spot)), np.array(back(*here)), now
            before, tap = screen, tuple(here)
            self._click_norm(spot[0] / sw, spot[1] / sh)
            self.sleep_fn(1.0)
        return None

    def _settled_screen(self) -> Optional[np.ndarray]:
        """The city once the camera stands still: opening or closing a building makes the game pan by itself."""
        last = self._capture_screen()
        for _ in range(5):
            self.sleep_fn(.4)
            now = self._capture_screen()
            if last is None or now is None:
                return now
            move = camera_map(last, now)
            if move is not None and np.hypot(*np.subtract(move(200, 420), (200, 420))) < 2:
                return now
            last = now
        return last

    @staticmethod
    def _under_side_icons(x: float, y: float, w: int, h: int) -> bool:
        """The handle of the queue drawer and the event icons below it: a tap there never reaches the city."""
        return x < .16 * w and .38 * h < y < .60 * h

    def _clear_of_side_icons(self, cand: CandidateBuilding, frame: np.ndarray, zone_id: str) -> bool:
        """Drag the city to the right when ``cand`` stands under the icons of the left edge."""
        h, w = frame.shape[:2]
        if not self._under_side_icons(cand.screen_x, cand.screen_y, w, h):
            return True
        self.navigator._swipe_with_icon_dodge("RIGHT", (int(.45 * w), h // 2), (int(.72 * w), h // 2), w, h)
        return self._follow_camera(cand, frame, zone_id) \
            and not self._under_side_icons(cand.screen_x, cand.screen_y, w, h)

    def _follow_camera(self, cand: CandidateBuilding, frame: np.ndarray, zone_id: str) -> bool:
        """Move the tap point of ``cand`` (found on ``frame``) to where the building is now.

        ``norm_x/norm_y`` stay as found: they are its identity in the visited/blacklisted lists.
        """
        x0, y0 = cand.screen_x, cand.screen_y
        self._close_to_city()
        for attempt in range(2):
            now = self._settled_screen()
            if now is not None and self._match_up_menu(now) is not None:        # it can fade in again after the panel closed
                self._close_to_city()
                now = self._settled_screen()
            move = None if now is None else camera_map(frame, now)
            if move is not None:
                h, w = now.shape[:2]
                x, y = move(x0, y0)
                if .07 * w < x < .90 * w and .15 * h < y < .82 * h:
                    # Settle on the building itself when it is recognised again right there.
                    seen = [(np.hypot(c.screen_x - x, c.screen_y - y), c.screen_x, c.screen_y)
                            for c in self.scanner.scan_current_view(now, zone_id="FOLLOW_CAMERA")]
                    near = min(seen, default=(99, 0, 0))
                    if near[0] < 20:
                        x, y = near[1:]
                    cand.screen_x, cand.screen_y = int(round(x)), int(round(y))
                    return True
            if attempt == 0:
                if not self.reset_to_main_zone():
                    return False
                h, w = frame.shape[:2]
                self.navigator.navigate_to_zone(zone_id, viewport_w=w, viewport_h=h)
                self._mark_zone00_verified(False, "UNKNOWN_ZONE")
        return False

    @staticmethod
    def _already_tried(tried, zone_id: str, screen: np.ndarray, cand: CandidateBuilding) -> bool:
        """True when this is a building tapped before, now seen from another zone."""
        moves: Dict[int, Any] = {}
        for zone, frame, x, y in tried:
            if zone == zone_id:
                continue
            if id(frame) not in moves:
                moves[id(frame)] = camera_map(frame, screen, moved=True)
            move = moves[id(frame)]
            if move and np.hypot(*np.subtract(move(x, y), (cand.screen_x, cand.screen_y))) < 20:
                return True
        return False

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

        # 0. The bare "UP" sign, also while the menu is still growing (.85 at 90% size; .54 at most without a menu).
        sign, best = self.store.get_template("building_action_upgrade_v2"), None
        if sign is not None and screen.ndim == 3:
            sh, sw = screen.shape[:2]
            for s in (.85, .9, .95, 1.0, 1.05, 1.1):
                ts = cv2.resize(sign, None, fx=s, fy=s)
                if ts.shape[0] > sh or ts.shape[1] > sw:
                    continue
                _, val, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(screen, ts, cv2.TM_CCOEFF_NORMED))
                if best is None or val > best[0]:
                    best = (float(val), x + ts.shape[1] / 2, y + ts.shape[0] / 2)
            if best is not None and best[0] >= .72:
                return best[1] / sw, best[2] / sh, best[0], "UP_SIGN"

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

    # A tap may only spend the badge that floats above: a mine's bubble, or the alliance's call for help on the embassy.
    BUBBLE_TYPES = frozenset({
        BuildingType.FARM.value, BuildingType.OIL_REFINERY.value,
        BuildingType.STEEL_MILL.value, BuildingType.MINERAL_MINE.value, BuildingType.EMBASSY.value,
    })

    def _settled_up(self, before, now, cand=None) -> Tuple[float, float]:
        """Where UP stands once the ring of buttons stopped spreading: the same place on two frames in a row.

        UP moves with the number of buttons; a tap aimed while the ring still spreads can land on its neighbour.
        """
        if not self._phone_checks:
            return now[0], now[1]
        for _ in range(4):
            if before is not None and abs(before[0] - now[0]) <= .01 and abs(before[1] - now[1]) <= .005:
                break
            self.sleep_fn(.3)
            shot = self._capture_screen()
            again = self._match_up_menu(shot, cand=cand) if shot is not None else None
            if again is None:
                break
            before, now = now, again
        return now[0], now[1]

    @staticmethod
    def _is_info_page(screen) -> bool:
        from screen_text import read_text
        if screen is None or screen.size == 0:
            return False
        text = read_text(screen, (.2, 0, .8, .10), 3)
        return any(text.find(title, (.2, 0, .8, .10), .8) for title in ("thong tin", "chi tiet"))

    def _save_debug(self, screen, tag: str) -> None:
        from aoz_desktop.core.debug_frames import save_debug_frame
        save_debug_frame(screen, "", "building_upgrade_task", tag)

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

        # A resource building with a full bubble spends the first tap on collecting it (and those of its whole row);
        # the next tap opens the menu. The bubble itself may be missed at the screen edge, so do not depend on it.
        if up_match is None and cand.click_attempts == 1 and cand.building_type in self.BUBBLE_TYPES:
            shot = self._capture_screen()
            up_match = self._match_up_menu(shot, cand=cand)                         # a slow menu needs no second tap
            # One tap can get lost in the harvest effect. A menu without UP belongs to a building at work, and
            # carries "speed up with gold" right below it: never tap there again.
            while up_match is None and cand.click_attempts < 3 \
                    and not (self._menu_open(screen_post) or self._menu_open(shot)) \
                    and not (self._phone_checks and camera_map(screen_pre, shot) is None):      # no longer the city
                self._report_progress("CITY_SCANNING", f"No menu on {cand.candidate_id}: the tap collected its bubble. Tapping again.")
                cand.click_attempts += 1
                self._click_norm(safe_nx, safe_ny)
                self.sleep_fn(1.2)
                shot = self._capture_screen()
                up_match = self._match_up_menu(shot, cand=cand)

        # A neighbour's tap area can cover part of this building, and the menu of the building tried before can
        # still be up. UP always hangs at the same distance from the building it belongs to: check, and tap again.
        if self._phone_checks and up_match is not None:
            up_match = self._menu_of_tapped(cand, screen_pre, (safe_sx, safe_sy), up_match, sw, sh)

        # 5. Handle menu opened but UP not matched
        if up_match is None:
            cand.click_confirmed = True
            cand.menu_confirmed = True
            cand.rejection_reason = CandidateRejectionReason.MENU_OPEN_BUT_UP_NOT_MATCHED.value
            self._report_progress("CITY_SCANNING", f"Menu opened on {cand.candidate_id} but UP icon not matched. Closing safely without blacklisting as empty plot.")
            self._rejected_candidates.append(cand)
            self._press_esc(confirmed_overlay=True)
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
                up_nx, up_ny = self._settled_up((up_nx, up_ny), up_match_act, cand=cand)
        self._click_norm(up_nx, up_ny)
        self.sleep_fn(1.0)


        # Verify upgrade panel opened
        screen_panel = self._capture_screen()
        panel_ref = self.store.get_ref_box("building_upgrade_panel")
        panel_match = self._match_landmark(screen_panel, "building_upgrade_panel", roi_norm=panel_ref) or self._match_landmark(screen_panel, "building_upgrade_panel")
        if panel_match is None and self._phone_checks and not getattr(cand, "info_page_seen", False) \
                and self._is_info_page(screen_panel):
            cand.info_page_seen = True                  # once per building
            self._report_progress("CITY_SCANNING", "The tap on UP opened an information page. Closing it and trying again.")
            self._save_debug(screen_panel, "up_opened_info")
            self._close_to_city()
            self._capture_screen()
            return self._evaluate_candidate(cand, zone_id=zone_id, cancel_token=cancel_token)
        if panel_match is None:
            cand.rejection_reason = CandidateRejectionReason.PANEL_OPEN_FAILED.value
            self._press_esc()
            self.scanner.mark_blacklisted(cand.norm_x, cand.norm_y, zone_id=zone_id)
            return False, BuildingUpgradeResult.TECHNICAL_FAILURE

        # The tap may have landed on a neighbour: go by the name on the panel before pressing anything on it.
        if self._phone_checks:
            key, score, title = read_panel_building(screen_panel)
            if key is not None and score >= .75 and key != cand.building_type:
                self._report_progress("CITY_SCANNING", f"Panel of {cand.candidate_id} says '{title}' ({key}). Closing it untouched.")
                cand.rejection_reason = CandidateRejectionReason.WRONG_BUILDING.value
                self.scanner.mark_blacklisted(cand.norm_x, cand.norm_y, zone_id=zone_id)
                self._rejected_candidates.append(cand)
                self._close_to_city()
                return False, BuildingUpgradeResult.TECHNICAL_FAILURE

        # 8. Dependency Resolver Loop
        self._set_state(BuildingUpgradeState.RESOLVING_DEPENDENCY)
        dep_res = self._resolve_dependencies(cancel_token)
        if dep_res == BuildingUpgradeResult.DEPENDENCY_APPROVAL_REQUIRED:
            return False, dep_res
        elif dep_res in LEVEL_HOLD_RESULTS:
            cand.rejection_reason = CandidateRejectionReason.LEVEL_HOLD.value
            self.scanner.mark_blacklisted(cand.norm_x, cand.norm_y, zone_id=zone_id)
            self._rejected_candidates.append(cand)
            self._close_to_city()
            return False, dep_res
        elif dep_res == BuildingUpgradeResult.BLOCKED_BY_CITY_HALL:
            cand.rejection_reason = CandidateRejectionReason.BLOCKED_BY_CITY_HALL.value
            self.scanner.mark_blacklisted(cand.norm_x, cand.norm_y, zone_id=zone_id)
            self._rejected_candidates.append(cand)
            self._report_progress("RESOLVING_DEPENDENCY", f"Candidate at ({cand.norm_x:.3f}, {cand.norm_y:.3f}) is blocked by City Hall. Skipping to next candidate...")
            if self._phone_checks:
                self._close_to_city()       # a panel left open is taken for a popup by the next step
            return False, BuildingUpgradeResult.BLOCKED_BY_CITY_HALL
        elif dep_res != BuildingUpgradeResult.SUCCESS:
            cand.rejection_reason = CandidateRejectionReason.NON_CITY_HALL_DEPENDENCY.value
            self.scanner.mark_blacklisted(cand.norm_x, cand.norm_y, zone_id=zone_id)
            return False, dep_res

        self.scanner.mark_visited(cand.norm_x, cand.norm_y, zone_id=zone_id)
        return True, BuildingUpgradeResult.SUCCESS


    def _dependency_target(self, screen):
        """Locate the Forward destination; never return an unverified fixed point.

        Order of evidence:
        0. A true circle (``_find_true_ring``) on this frame, or the last one
           seen during the pan mapped onto this frame. Once one was seen,
           nothing weaker may replace it: a blue building also passes 1 and 3.
        1. Exactly one hollow cyan focus ring on this frame (CYAN_RING).
        2. The ring seen while the camera was still panning, mapped onto this
           frame through the camera transform (RING_TRACKED). The game shows the
           ring only for a few seconds during the pan and does not centre the
           building, so the settled frame alone is not enough.
        3. Legacy closed-contour ring inside the central viewport (CYAN_RING).
        4. Garage template (GARAGE_TEMPLATE).
        """
        if screen is None or screen.size == 0:
            return None
        h, w = screen.shape[:2]
        true_ring = self._find_true_ring(screen)
        if true_ring is not None:
            return (*true_ring, "TRUE_RING")
        if getattr(self, "_dependency_true_ring_seen", False):
            obs_frame, (ox, oy) = self._dependency_ring_observation
            mapped = self._map_point_between_frames(obs_frame, screen, ox, oy)
            return None if mapped is None else (mapped[0], mapped[1], "TRUE_RING_TRACKED")
        focus_rings = self._find_focus_rings(screen)
        if len(focus_rings) == 1:
            return (focus_rings[0][0], focus_rings[0][1], "CYAN_RING")
        observation = getattr(self, "_dependency_ring_observation", None)
        if not focus_rings and observation is not None:
            obs_frame, (ox, oy) = observation
            mapped = self._map_point_between_frames(obs_frame, screen, ox, oy)
            if mapped is not None:
                return (mapped[0], mapped[1], "RING_TRACKED")
        x0, y0, x1, y1 = int(.20*w), int(.20*h), int(.80*w), int(.65*h)
        area = screen[y0:y1, x0:x1]
        hsv = cv2.cvtColor(area, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, (85, 101, 151), (115, 255, 255))
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        rings = []
        for contour in contours:
            x, y, cw, ch = cv2.boundingRect(contour)
            a = cv2.contourArea(contour)
            hull = cv2.convexHull(contour)
            perimeter = cv2.arcLength(hull, True)
            if (.12*w < cw < .55*w and .035*h < ch < .25*h
                    and .6 < cw/float(ch) < 4.5 and a > .002*w*h
                    and perimeter > 0 and 4*np.pi*cv2.contourArea(hull)/(perimeter*perimeter) > .65):
                rings.append(((x0+x+cw/2)/w, (y0+y+ch/2)/h, a))
        # Multiple highlights are ambiguous; do not guess between them.
        if len(rings) == 1:
            return (*rings[0][:2], "CYAN_RING")
        best = None
        for _, template in self.store.get_templates("building_garage"):
            for scale in np.arange(.90, 1.251, .05):
                ts = cv2.resize(template, None, fx=float(scale), fy=float(scale))
                th, tw = ts.shape[:2]
                if area.shape[0] < th or area.shape[1] < tw:
                    continue
                _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, ts, cv2.TM_CCOEFF_NORMED))
                if score >= .60 and (best is None or score > best[2]):
                    best = ((x0+loc[0]+tw/2)/w, (y0+loc[1]+th/2)/h, score)
        return (*best[:2], "GARAGE_TEMPLATE") if best else None

    # The ring kept in _dependency_ring_observation is a true circle, not a guess.
    _dependency_true_ring_seen = False

    @staticmethod
    def _find_true_ring(screen: Optional[np.ndarray]) -> Optional[Tuple[float, float]]:
        """The game's blue circle by its round shape; blue buildings do not pass."""
        if screen is None or getattr(screen, "size", 0) == 0:
            return None
        from revival_plan_task import find_ring     # it imports this module's callers
        h, w = screen.shape[:2]
        frame = screen if w == 400 else cv2.resize(screen, (400, max(1, round(h * 400 / w))))
        top, bottom = int(.12 * frame.shape[0]), int(.80 * frame.shape[0])
        spot = find_ring(frame[top:bottom])
        return None if spot is None else (spot[0] / 400, (top + spot[1]) / frame.shape[0])

    def _weak_ring_is_building(self, screen: np.ndarray, target: Tuple[Any, ...], cancel_token=None):
        """Tell a faded ring from a blue building when no true circle was seen.

        The ring goes out after a few seconds, a building keeps its colour.
        Returns (is_building, latest frame); a true circle seen meanwhile is kept.
        """
        def blue(frame, x, y):
            h, w = frame.shape[:2]
            part = frame[max(0, int((y - .07) * h)):int((y + .07) * h), max(0, int((x - .13) * w)):int((x + .13) * w)]
            if part.size == 0:
                return 0.
            return float((cv2.inRange(cv2.cvtColor(part, cv2.COLOR_BGR2HSV), (85, 101, 151), (115, 255, 255)) > 0).mean())

        observation = getattr(self, "_dependency_ring_observation", None)
        if target[2] == "RING_TRACKED" and observation is not None:
            before = blue(observation[0], *observation[1])
        else:
            before = blue(screen, target[0], target[1])
        still_there = False
        for _ in range(4):
            self.sleep_fn(1.0)
            if self._check_cancellation(cancel_token):
                break
            frame = self._capture_screen()
            if frame is None or frame.size == 0:
                continue
            screen = frame
            true_ring = self._find_true_ring(frame)
            if true_ring is not None:
                self._dependency_ring_observation = (frame.copy(), true_ring)
                self._dependency_true_ring_seen = True
                return False, frame
            still_there = before > 0 and blue(frame, target[0], target[1]) >= .7 * before
            logger.info("[DEPENDENCY] weak ring check: blue %.3f -> %.3f",
                        before, blue(frame, target[0], target[1]))
        return still_there, screen

    def _find_focus_rings(self, screen: Optional[np.ndarray]) -> List[Tuple[float, float]]:
        """Hollow cyan rings (Forward focus / selection highlight) on the city view.

        The ring may be broken into several arcs, so arcs are merged by dilation
        and accepted only when the elliptical band holds clearly more cyan than
        a solid glow would (static blue buildings/towers are rejected).
        Calibrated on S10+ 400x844 frames: focus ring band fill ~0.19 with inner
        fill ~0.25 (the building inside), glowing tower ~0.04, other cyan props
        <= 0.14; a solid blob has inner fill ~1.0.
        """
        if screen is None or getattr(screen, "size", 0) == 0:
            return []
        h, w = screen.shape[:2]
        y0, y1, x0, x1 = int(.12*h), int(.80*h), int(.04*w), int(.96*w)
        hsv = cv2.cvtColor(screen[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
        raw = cv2.inRange(hsv, (85, 101, 151), (115, 255, 255))
        merged = cv2.dilate(raw, np.ones((9, 9), np.uint8))
        contours, _ = cv2.findContours(merged, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        rings: List[Tuple[float, float]] = []
        for contour in contours:
            x, y, cw, ch = cv2.boundingRect(contour)
            if not (.10*w < cw < .60*w and .04*h < ch < .30*h and .6 < cw/float(ch) < 3.5):
                continue
            blob = raw[y:y+ch, x:x+cw]
            inner = np.zeros_like(blob)
            cv2.ellipse(inner, (cw//2, ch//2), (max(1, int(cw*.28)), max(1, int(ch*.28))), 0, 0, 360, 255, -1)
            band = np.zeros_like(blob)
            cv2.ellipse(band, (cw//2, ch//2), (cw//2, ch//2), 0, 0, 360, 255, -1)
            band[inner > 0] = 0
            if not np.any(band) or not np.any(inner):
                continue
            band_fill = float((blob[band > 0] > 0).mean())
            inner_fill = float((blob[inner > 0] > 0).mean())
            if band_fill >= .15 and inner_fill <= .50 and band_fill >= .6 * inner_fill:
                rings.append(((x0 + x + cw/2) / w, (y0 + y + ch/2) / h))
        return rings

    def _map_point_between_frames(
        self, src: Optional[np.ndarray], dst: Optional[np.ndarray], x: float, y: float
    ) -> Optional[Tuple[float, float]]:
        """Map a normalized point from ``src`` to ``dst`` through the camera move.

        ORB features on the city terrain (HUD bands excluded) + RANSAC similarity
        transform. Fails closed (None) on weak evidence or an implausible zoom.
        """
        if src is None or dst is None or src.shape[:2] != dst.shape[:2]:
            return None
        h, w = src.shape[:2]
        mask = np.zeros((h, w), np.uint8)
        mask[int(.20*h):int(.80*h), int(.08*w):int(.92*w)] = 255
        try:
            orb = cv2.ORB_create(3000)
            ka, da = orb.detectAndCompute(cv2.cvtColor(src, cv2.COLOR_BGR2GRAY), mask)
            kb, db = orb.detectAndCompute(cv2.cvtColor(dst, cv2.COLOR_BGR2GRAY), mask)
            if da is None or db is None or len(ka) < 20 or len(kb) < 20:
                return None
            pairs = cv2.BFMatcher(cv2.NORM_HAMMING).knnMatch(da, db, k=2)
            good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < .75 * p[1].distance]
            if len(good) < 25:
                return None
            pa = np.float32([ka[m.queryIdx].pt for m in good])
            pb = np.float32([kb[m.trainIdx].pt for m in good])
            M, inliers = cv2.estimateAffinePartial2D(pa, pb, method=cv2.RANSAC, ransacReprojThreshold=4)
        except cv2.error as e:
            logger.debug("[DEPENDENCY] ring tracking failed: %s", e)
            return None
        if M is None or inliers is None:
            return None
        n_in = int(inliers.sum())
        scale = float(np.hypot(M[0, 0], M[1, 0]))
        px, py = M @ np.array([x * w, y * h, 1.0])
        nx, ny = px / w, py / h
        logger.info("[DEPENDENCY] ring tracked (%.3f, %.3f) -> (%.3f, %.3f) inliers=%d scale=%.3f",
                    x, y, nx, ny, n_in, scale)
        if n_in < 25 or not (.6 <= scale <= 1.6) or not (.03 <= nx <= .97 and .08 <= ny <= .92):
            return None
        return float(nx), float(ny)

    def _identify_dependency_target(
        self, screen: np.ndarray
    ) -> Tuple[Optional[Tuple[float, float, str]], Optional[str]]:
        """Locate a Forward destination and, where possible, identify its building."""
        self._last_dependency_building_match = None
        target = self._dependency_target(screen)
        if target is None:
            return None, None
        tx, ty = target[:2]
        best_key = None
        building = self._locate_known_dependency_building(screen, tx, ty, max_distance=.20)
        if building is not None:
            best_key = building[0]
            self._last_dependency_building_match = building
        if best_key is None and len(target) >= 3 and target[2] == "GARAGE_TEMPLATE":
            best_key = "building_garage"
        if best_key is None:
            best_key = f"dep_hop_{self._dependency_depth + 1}"
        return target, best_key

    # Buildings whose template is the upper structure while the tap hitbox is
    # the ground base. Must stay in sync with CandidateBuilding.get_safe_click_point.
    _GROUNDED_DEPENDENCY_KEYS = ("building_farm", "building_oil_refinery")
    _KNOWN_DEPENDENCY_TEMPLATES = (
        "building_garage", "building_main_hall", "building_city_wall", "building_wall",
        "building_barracks", "building_hospital", "building_academy", "building_Gold_Mine",
        "building_farm", "building_oil_refinery", "building_depot", "building_embassy",
    )

    def _locate_known_dependency_building(
        self, screen: Optional[np.ndarray], tx: float, ty: float, max_distance: float = .20
    ) -> Optional[Tuple[str, str, float, float, float]]:
        """Best known building template within ``max_distance`` of (tx, ty) on this frame.

        Returns (canonical_key, template_name, norm_x, norm_y, confidence) or None.
        """
        if screen is None or screen.size == 0:
            return None
        best = None
        for name in self._KNOWN_DEPENDENCY_TEMPLATES:
            match = self._match_landmark(screen, name, threshold=.55 if name == "building_garage" else .65)
            if match is None:
                continue
            distance = ((match[0] - tx) ** 2 + (match[1] - ty) ** 2) ** .5
            if distance <= max_distance and (best is None or match[2] > best[4]):
                best = (BUILDING_KEY_ALIASES.get(name, name), name, match[0], match[1], match[2])
        return best

    def _dependency_click_point(
        self,
        screen: Optional[np.ndarray],
        target: Tuple[Any, ...],
        building: Optional[Tuple[str, str, float, float, float]],
    ) -> Tuple[float, float, str]:
        """Where to tap a dependency building.

        Resource buildings (Farm/Oil Refinery) use the same validated grounding
        offset as the main scan path (35% of template height below the template
        centre); every other building keeps the located target point.
        """
        tx, ty = float(target[0]), float(target[1])
        source = str(target[2]) if len(target) >= 3 else "UNKNOWN"
        if building is None or building[0] not in self._GROUNDED_DEPENDENCY_KEYS or screen is None:
            return tx, ty, source
        _, name, mx, my, _ = building
        h = screen.shape[0]
        template = self.store.get_template(name)
        offset_px = int(template.shape[0] * 0.35) if template is not None and template.shape[0] > 0 else 14
        return float(mx), min(.99, float(my) + offset_px / float(h)), f"{source}+GROUNDED:{building[0]}"

    def _save_dependency_diagnostic(self, tag: str, screen: Optional[np.ndarray]) -> Optional[str]:
        """Persist a dependency-navigation frame for post-mortem; never raises."""
        if screen is None or getattr(screen, "size", 0) == 0:
            return None
        base = self.config.screenshot_dir or os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "logs", "diagnostics", "building_upgrade"
        )
        try:
            os.makedirs(base, exist_ok=True)
            path = os.path.join(base, f"dependency_{tag}_{int(time.time() * 1000)}.png")
            if cv2.imwrite(path, screen):
                if not self.config.screenshot_dir:
                    from aoz_desktop.core.debug_frames import prune_job_pictures
                    prune_job_pictures(base)
                return path
        except Exception as e:
            logger.debug("Failed to save dependency diagnostic: %s", e)
        return None

    def _wait_dependency_camera(self, cancel_token=None):
        """Poll central terrain for two stable frame pairs, over at least 1.5s.

        Stop after ten 250ms intervals. No target from a moving frame is reused.
        HUD animations are excluded; cyan blinking pixels are masked from motion.
        """
        self._mark_zone00_verified(False, "UNKNOWN_ZONE")
        previous = None
        stable_pairs = 0
        self._dependency_navigation = {"camera_samples": []}
        # The Forward focus ring is only visible for a few seconds while the
        # camera pans; remember the last frame that showed exactly one ring.
        self._dependency_ring_observation = None
        self._dependency_true_ring_seen = False
        for index in range(11):
            if self._check_cancellation(cancel_token):
                return None
            screen = self._capture_screen()
            if screen is None or screen.size == 0:
                return None
            if self._match_landmark(screen, "building_upgrade_panel") is None:
                true_ring = self._find_true_ring(screen)
                rings = [true_ring] if true_ring is not None else self._find_focus_rings(screen)
                if len(rings) == 1 and (true_ring is not None or not self._dependency_true_ring_seen):
                    self._dependency_ring_observation = (screen.copy(), rings[0])
                    self._dependency_true_ring_seen = true_ring is not None
                    logger.info("[DEPENDENCY] %s ring seen at (%.3f, %.3f) in camera sample %d",
                                "true" if true_ring is not None else "focus", rings[0][0], rings[0][1], index)
            h, w = screen.shape[:2]
            crop = screen[int(.20*h):int(.65*h), int(.20*w):int(.80*w)]
            small = cv2.resize(crop, (120, 100))
            diff = None
            if previous is not None:
                changed = cv2.absdiff(small, previous).mean(axis=2)
                cyan = cv2.inRange(cv2.cvtColor(small, cv2.COLOR_BGR2HSV), (85,101,151), (115,255,255))
                old_cyan = cv2.inRange(cv2.cvtColor(previous, cv2.COLOR_BGR2HSV), (85,101,151), (115,255,255))
                valid = (cyan == 0) & (old_cyan == 0)
                diff = float(changed[valid].mean()) if np.any(valid) else 255.
                moving = float((changed[valid] > 15).mean()) if np.any(valid) else 1.
                stable_pairs = stable_pairs+1 if diff < 5.0 and moving < .08 else 0
            self._dependency_navigation["camera_samples"].append({"sample": index, "diff": diff})
            if index >= 6 and stable_pairs >= 2:
                # A panel that never closed is not a completed camera transition.
                if self._match_landmark(screen, "building_upgrade_panel") is None:
                    return screen

            previous = small
            if index < 10:
                self.sleep_fn(.25)
        return None

    def _verify_garage_dependency_panel(self, screen):
        """Independent title AND level evidence from the audited Vietnamese panel.

        Match only top header and level strip; no resource or upgrade buttons are
        included in these reference crops. Unknown locale/level fails closed.
        """
        if screen is None:
            return False
        h, w = screen.shape[:2]
        for name, bounds, threshold in (
            ("building_garage_panel_title", (0, 0, w, int(.065*h)), .80),
            ("building_garage_panel_lv12_13", (int(.25*w), int(.30*h), int(.75*w), int(.43*h)), .80),
            # Match each numeral tightly as well: the whole level strip alone
            # can correlate with a different level because its background/arrow
            # stays the same. Never infer 12->13 from that broad score alone.
            ("building_garage_level_current_12", (int(.39*w), int(.36*h), int(.46*w), int(.40*h)), .95),
            ("building_garage_level_next_13", (int(.58*w), int(.36*h), int(.65*w), int(.40*h)), .95),
        ):
            template = self.store.get_template(name)
            if template is None:
                return False
            x0,y0,x1,y1 = bounds
            area = screen[y0:y1,x0:x1]
            best = -1.
            for scale in (.95, 1., 1.05, 1.10):
                ts = cv2.resize(template, None, fx=scale*w/400., fy=scale*w/400.)
                if area.shape[0] >= ts.shape[0] and area.shape[1] >= ts.shape[1]:
                    best = max(best, cv2.minMaxLoc(cv2.matchTemplate(area, ts, cv2.TM_CCOEFF_NORMED))[1])
            if best < threshold:
                return False
        return True

    def _verify_dependency_panel(self, screen: np.ndarray, dep_building_key: Optional[str] = None) -> bool:
        if self._match_landmark(screen, "building_upgrade_panel", threshold=.45) is None:
            return False
        return any(self._match_landmark(screen, name, threshold=threshold) is not None for name, threshold in (
            ("building_upgrade_confirm", .45), ("building_upgrade_free", .65),
            ("building_requirement_forward", .45), ("building_requirement_city", .45),
        ))

    def _has_unmet_red_requirement(self, screen: np.ndarray) -> bool:
        if screen is None or self._match_landmark(screen, "building_upgrade_panel", threshold=.45) is None:
            return False
        h, w = screen.shape[:2]
        y1_roi, y2_roi = int(.52*h), int(.72*h)
        roi = screen[y1_roi:y2_roi, int(.25*w):int(.68*w)]
        if roi.size == 0:
            return False
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        red = cv2.inRange(hsv, (0, 120, 120), (10, 255, 255)) | cv2.inRange(hsv, (170, 120, 120), (180, 255, 255))
        # Exclude red resource-shortage row paired with a "Nhiều hơn" (building_resource_more) button
        # so _handle_resource_guard() can process use_resources instead of failing closed here.
        res_more_match = self._match_landmark(screen, "building_resource_more")
        if res_more_match is not None:
            my = res_more_match[1]
            row_y1 = max(0, int((my - 0.045) * h) - y1_roi)
            row_y2 = min(red.shape[0], int((my + 0.045) * h) - y1_roi)
            if row_y2 > row_y1:
                red[row_y1:row_y2, :] = 0
        return int(cv2.countNonZero(red)) >= 120

    def _is_plaza_liberation_screen(self, screen) -> bool:
        """True on the full-screen 'Giai phong quang truong' page (title in the top bar)."""
        if screen is None or screen.size == 0:
            return False
        # 0.15 of the height covers the black top inset of the S10+ as well.
        header = screen[: int(screen.shape[0] * 0.15)]
        return self._match_external_template(
            header, os.path.join("patterns", "Shared", "title_plaza_liberation.png"), 0.80
        ) is not None

    def _open_forward_dependency_panel(self, cancel_token=None):
        """Navigation only. Leaves a verified dependency upgrade panel open.

        This method has no path to resource guards, upgrade confirmation or Gold.
        Every attempt is logged with ``[DEPENDENCY]`` (hop, target source, tap
        point, identified building, UP score) and failures persist the frames
        to ``logs/diagnostics/building_upgrade`` for post-mortem.
        """
        hop = self._dependency_depth
        # Unique placeholder so an early failure never reuses the previous hop's
        # key (which the caller would misreport as a dependency cycle).
        self._last_dependency_key = f"dep_hop_{hop + 1}"
        diagnostics: List[Tuple[str, Optional[np.ndarray]]] = []

        def fail(message):
            self._error = message
            observation = getattr(self, "_dependency_ring_observation", None)
            if observation is not None:
                diagnostics.append(("ring_seen", observation[0]))
            saved = [p for p in (self._save_dependency_diagnostic(f"hop{hop}_{tag}", img) for tag, img in diagnostics) if p]
            logger.warning("[DEPENDENCY] hop=%d FAILED: %s; diagnostics=%s", hop, message, saved or "none")
            return BuildingUpgradeResult.TECHNICAL_FAILURE

        def locate(frame, previous_point=None):
            """Target + building identity on ``frame``.

            Never taps a blind fixed point (the camera does not centre the
            focused building, so the screen centre is often a different
            building). On retry, a known building template near the previous
            evidence-based tap is accepted; otherwise fail closed.
            """
            found, key = self._identify_dependency_target(frame)
            building = getattr(self, "_last_dependency_building_match", None)
            if found is not None:
                return found, key, building
            if previous_point is not None:
                building = self._locate_known_dependency_building(
                    frame, previous_point[0], previous_point[1], max_distance=.10
                )
                if building is not None:
                    return (building[2], building[3], "KNOWN_TEMPLATE_NEAR_PREVIOUS"), building[0], building
            return None, None, None

        screen = self._wait_dependency_camera(cancel_token)
        if self._check_cancellation(cancel_token):
            return BuildingUpgradeResult.CANCELLED
        if screen is None:
            diagnostics.append(("camera_unsettled", getattr(self, "_last_screen", None)))
            return fail("Forward camera did not settle")
        diagnostics.append(("settled", screen))
        target, dep_key, building = locate(screen)
        if target is not None and target[2] in ("CYAN_RING", "RING_TRACKED"):
            is_building, screen = self._weak_ring_is_building(screen, target, cancel_token)
            if self._check_cancellation(cancel_token):
                return BuildingUpgradeResult.CANCELLED
            diagnostics.append(("ring_checked", screen))
            if is_building:
                return fail("The blue shape did not go out like a focus ring; it is a building, refusing to tap it")
            if self._dependency_true_ring_seen:
                target, dep_key, building = locate(screen)
        if target is None:
            return fail("No focus ring (live or tracked) or Garage template; refusing a blind tap")
        self._last_dependency_key = dep_key
        self._dependency_navigation["target"] = target
        up = None
        click_point = None
        for attempt in range(2):
            if self._check_cancellation(cancel_token):
                return BuildingUpgradeResult.CANCELLED
            if attempt:
                # Re-localize on the current frame, never retry stale coordinates.
                if self._match_landmark(screen, "building_upgrade_panel") is not None:
                    return fail("Unexpected panel before dependency selection retry")
                target, dep_key, building = locate(screen, previous_point=click_point[:2])
                if target is None:
                    return fail("Dependency target lost before retry")
                self._last_dependency_key = dep_key
            click_point = self._dependency_click_point(screen, target, building)
            logger.info(
                "[DEPENDENCY] hop=%d attempt=%d/2 source=%s target=(%.3f, %.3f) tap=(%.3f, %.3f) key=%s building=%s",
                hop, attempt + 1, click_point[2], float(target[0]), float(target[1]),
                click_point[0], click_point[1], dep_key,
                None if building is None else f"{building[1]}@({building[2]:.3f}, {building[3]:.3f}) conf={building[4]:.3f}",
            )
            pre_click = screen
            if not self._click_norm(click_point[0], click_point[1]):
                return fail("Dependency building click failed")
            self.sleep_fn(.8)
            screen = self._capture_screen()
            if self._is_plaza_liberation_screen(screen):
                # The prerequisite stands on a plaza still held by zombies. Its
                # only button starts a battle with every troop in the city, so
                # leave with ESC and never tap anything here.
                self._error = "Required building is on a plaza that has not been liberated yet"
                logger.warning("[DEPENDENCY] hop=%d stopped: %s", hop, self._error)
                # Placeholder key: the target was never opened, so it must not
                # be reported as a dependency cycle by the caller.
                self._last_dependency_key = f"dep_hop_{hop + 1}"
                self._press_esc(confirmed_overlay=True)
                return BuildingUpgradeResult.PLAZA_NOT_LIBERATED
            up = self._match_up_menu(screen)
            if up is not None:
                logger.info("[DEPENDENCY] hop=%d attempt=%d/2 UP menu verified via %s conf=%.3f", hop, attempt + 1, up[3], up[2])
                break
            probe = self._match_landmark(screen, "building_action_upgrade", threshold=-1.0) if screen is not None else None
            change = None
            if pre_click is not None and screen is not None and pre_click.shape == screen.shape:
                change = float(cv2.absdiff(pre_click, screen).mean())
            logger.info(
                "[DEPENDENCY] hop=%d attempt=%d/2 UP menu not found (best UP score=%s, frame change=%s)",
                hop, attempt + 1,
                "n/a" if probe is None else f"{probe[2]:.3f}",
                "n/a" if change is None else f"{change:.1f}",
            )
            diagnostics.append((f"attempt{attempt + 1}_after_tap", screen))
        if up is None:
            return fail("Dependency radial UP menu not confirmed after two attempts")
        if self._check_cancellation(cancel_token):
            return BuildingUpgradeResult.CANCELLED
        up = (*self._settled_up(None, up), *up[2:])
        self._dependency_navigation["up"] = up
        if not self._click_norm(up[0], up[1]):
            return fail("Dependency radial UP click failed")
        self.sleep_fn(1.0)
        panel = self._capture_screen()
        if self._match_landmark(panel, "building_upgrade_panel") is None:
            diagnostics.append(("panel_missing", panel))
            return fail("Dependency upgrade panel did not open")
        if not self._verify_dependency_panel(panel, dep_key):
            diagnostics.append(("panel_unverified", panel))
            return fail("Dependency panel identity/conditions could not be verified")
        self._dependency_navigation["panel_verified"] = (
            "Garage Lv.12 -> Lv.13" if self._verify_garage_dependency_panel(panel) else dep_key
        )
        logger.info("[DEPENDENCY] hop=%d panel verified for %s", hop, dep_key)
        if str(getattr(self.config, "dependency_policy", "AUTO_UPGRADE_DEPENDENCY")).upper() == "AUTO_UPGRADE_DEPENDENCY":
            return BuildingUpgradeResult.SUCCESS
        self._error = "Dependency panel verified; waiting for user upgrade approval"
        return BuildingUpgradeResult.DEPENDENCY_APPROVAL_REQUIRED

    def _survey_copies(self, cancel_token=None) -> "CopySurvey":
        """Open the panel of every copy without pressing anything; ``fit`` lists those that can be upgraded."""
        import dataclasses
        self._report_progress("CITY_SCANNING", "Looking for the lowest copy first...")
        survey = CopySurvey(self.adapter, dataclasses.replace(self.config, lowest_first=False),
                            entry_recovery=self.entry_recovery, sleep_fn=self.sleep_fn, on_progress=self.on_progress)
        survey.parent, survey.token = self, cancel_token
        survey._capture_screen = self._capture_screen if "_capture_screen" in self.__dict__ else survey._capture_screen
        survey.run()
        return survey

    def _level_hold(self, screen: Optional[np.ndarray], expected: Optional[str]) -> Optional[BuildingUpgradeResult]:
        """None when the building on the open panel may be upgraded; otherwise why it may not.

        ``expected`` is the building that was looked for, None after a "Chuyen tiep": then only the title tells, and
        an unreadable one is let through only below every limit.
        """
        if not self._level_limits:
            return None
        kind = level = None
        for attempt in range(3):                         # a passing glitter can cover the text for a moment
            if attempt:
                self.sleep_fn(1.0)
                screen = self._capture_screen()
            if screen is None:
                continue
            kind = self._panel_kind(screen) or expected
            if kind is not None and kind not in self._level_limits:
                return None
            level = read_panel_level(screen)
            if level is None:
                continue
            if level < (min(self._level_limits.values()) if kind is None else self._level_limits[kind]):
                return None
            if kind is not None:
                break
        name = LEVEL_LIMITS[kind][2] if kind else "Công trình phụ thuộc (không đọc được tên)"
        if kind is None or level is None:
            self._limit_note = f"{name}: không đọc được cấp trên bảng nâng cấp nên không bấm nâng" if level is None \
                else f"{name} đang Lv.{level}, có thể đã tới giới hạn cấp nên không bấm nâng"
            self._error = self._limit_note
            result = BuildingUpgradeResult.LEVEL_UNREADABLE
        else:
            self._limit_note = f"{name} đã Lv.{level}, đạt giới hạn cấp {self._level_limits[kind]} đã cài: không nâng thêm"
            if expected is None:
                target = BUILDING_KEY_ALIASES.get(self.config.target_building, self.config.target_building)
                wanted = BUILDING_NAMES_VI.get(target, target).split(" (")[0]
                self._limit_note += f" ({wanted} đang cần công trình này lên cấp trước)"
            result = BuildingUpgradeResult.LEVEL_LIMIT_REACHED
        logger.info("[LEVEL_LIMIT] %s", self._limit_note)
        self._report_progress("LEVEL_LIMIT", self._limit_note)
        return result

    def _panel_kind(self, screen: np.ndarray) -> Optional[str]:
        """Building named on the open panel; None when unreadable or too close to the name of a capped building."""
        import re
        from difflib import SequenceMatcher
        from screen_text import fold, read_text
        for scale in (4, 3, 5):
            title = " ".join(t for t, _ in read_text(screen, (.2, 0, .8, .10), scale).line_texts())
            text = "".join(c for c in fold(title) if c.isalpha())
            if len(text) < 5:
                continue
            text = re.sub(r"^x\w{2,5}?ng", "xuong", text)            # OCR reads "Xuong" with accents as "Xtrdng"
            like = {k: SequenceMatcher(None, text, name.replace(" ", "")).ratio() for k, name in PANEL_TITLES.items()}
            key = max(like, key=like.get)
            if like[key] >= .75 and (key in self._level_limits or like[key] - max(like[k] for k in self._level_limits) >= .12):
                return key
        return None

    def _resolve_dependencies(self, cancel_token=None, target_key: Optional[str] = None) -> BuildingUpgradeResult:
        """
        Navigate a requirement and stop at the verified dependency panel.
        Garage Lv.12 -> Lv.13 is the currently validated panel identity. Other
        identities/levels fail closed pending their own visual references.
        Never authorize a dependency upgrade implicitly through SUCCESS.
        """
        if isinstance(cancel_token, str) and target_key is None:
            target_key, cancel_token = cancel_token, None
        target_key = BUILDING_KEY_ALIASES.get(target_key or self.config.target_building, target_key or self.config.target_building)
        if not self._dependency_chain or self._dependency_chain[0] != target_key:
            self._dependency_chain = [target_key]
        current_depth = 0
        visited_reqs: Set[str] = {target_key}

        while current_depth < self.config.max_dependency_depth:
            if self._check_cancellation(cancel_token):
                return BuildingUpgradeResult.CANCELLED

            screen = self._capture_screen()
            hold = self._level_hold(screen, target_key if current_depth == 0 else None)
            if hold is not None:
                return hold
            # City Hall requirement is authoritative even when the Forward button is absent.
            city_req_ref = self.store.get_ref_box("building_requirement_city")
            city_req_match = self._match_landmark(screen, "building_requirement_city", threshold=0.85, roi_norm=city_req_ref)
            if city_req_match is None:
                city_req_match = self._match_landmark(screen, "building_requirement_city", threshold=0.85)

            req_fwd_ref = self.store.get_ref_box("building_requirement_forward")
            fwd_match = self._match_landmark(screen, "building_requirement_forward", roi_norm=req_fwd_ref)
            if fwd_match is None:
                fwd_match = self._match_landmark(screen, "building_requirement_forward")

            if fwd_match is None:
                if city_req_match is not None and target_key != BuildingType.MAIN_HALL.value:
                    self._error = "Candidate requires City Hall upgrade first"
                    self.last_error_code = "ERR_MAIN_HALL_REQUIRED"
                    self._press_esc()
                    return BuildingUpgradeResult.BLOCKED_BY_CITY_HALL
                if city_req_match is not None and target_key == BuildingType.MAIN_HALL.value:
                    # The Main Hall panel may describe its own level requirement in
                    # red.  It is not a prerequisite cycle and must remain directly
                    # upgradeable when no Forward dependency is present.
                    return BuildingUpgradeResult.SUCCESS
                if self._has_unmet_red_requirement(screen):
                    logger.warning("[DEPENDENCY] Unmet red requirement detected without Forward button; failing closed.")
                    self.last_error_code = "ERR_UNMET_REQUIREMENT_NO_FORWARD"
                    self._press_esc()
                    return BuildingUpgradeResult.TECHNICAL_FAILURE
                return BuildingUpgradeResult.SUCCESS

            # Check if requirement is City Hall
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

            if city_req_match is not None and target_key != BuildingType.MAIN_HALL.value:
                # Blocked by City Hall requirement
                self._error = "Candidate requires City Hall upgrade first"
                self.last_error_code = "ERR_MAIN_HALL_REQUIRED"
                self._press_esc()
                return BuildingUpgradeResult.BLOCKED_BY_CITY_HALL

            if self.LOOK_ONLY:
                return BuildingUpgradeResult.SUCCESS     # could be upgraded after its prerequisite
            # Click forward button to jump to prerequisite building
            current_depth += 1
            self._dependency_depth = current_depth
            self._report_progress("RESOLVING_DEPENDENCY", f"Navigating to prerequisite building (depth {current_depth})...")
            if not self._click_norm(fwd_match[0], fwd_match[1]):
                self._error = "Dependency Forward click failed"
                return BuildingUpgradeResult.TECHNICAL_FAILURE
            dep_result = self._open_forward_dependency_panel(cancel_token)
            dep_key = getattr(self, "_last_dependency_key", f"dep_hop_{current_depth}")
            if dep_key in visited_reqs or dep_key in self._dependency_chain:
                logger.error("[DEPENDENCY_CYCLE] Cycle detected: chain=%s -> %s", self._dependency_chain, dep_key)
                self.last_error_code = "ERR_DEPENDENCY_CYCLE"
                self._press_esc()
                return BuildingUpgradeResult.DEPENDENCY_LOOP_DETECTED
            visited_reqs.add(dep_key)
            self._dependency_chain.append(dep_key)
            if (dep_result is BuildingUpgradeResult.SUCCESS
                    and str(getattr(self.config, "dependency_policy", "AUTO_UPGRADE_DEPENDENCY")).upper() == "AUTO_UPGRADE_DEPENDENCY"):
                continue
            return dep_result

        # Exceeded max dependency depth
        self._error = f"Exceeded maximum dependency depth ({self.config.max_dependency_depth})"
        self._press_esc()
        self.last_error_code = BuildingUpgradeErrorCode.ERR_DEPENDENCY_DEPTH.value
        return BuildingUpgradeResult.MAX_DEPENDENCY_DEPTH_EXCEEDED

    LOOK_ONLY = False

    def _upgrade_single_building(self, target_key: str) -> BuildingUpgradeResult:
        """Initialize canonical dependency provenance for a single selected building."""
        canonical = BUILDING_KEY_ALIASES.get(target_key, target_key)
        self._dependency_chain = [canonical]
        return self._resolve_dependencies(target_key=canonical)

    DIALOG_BOTTOM = .88                                  # below this lie the buttons of the upgrade panel itself

    def _gold_button(self, screen: Optional[np.ndarray], threshold: Optional[float] = None):
        """The gold button of a dialog. The panel behind it has one of its own at the very bottom ("Lập tức hoàn
        thành"), always there and very like it, which is no sign that the dialog asks for gold."""
        if screen is None or getattr(screen, "size", 0) == 0:
            return None
        found = self._match_landmark(screen[:int(screen.shape[0] * self.DIALOG_BOTTOM)], "building_resource_gold",
                                     threshold=threshold)
        return found and (found[0], found[1] * self.DIALOG_BOTTOM, *found[2:])

    def _keep_dialog_picture(self, screen: Optional[np.ndarray], tag: str) -> None:
        """The picture taken after the task shows the city again; what was refused is only seen here."""
        if not self._phone_checks:
            return
        try:
            from aoz_desktop.core.debug_frames import save_debug_frame
            save_debug_frame(screen, "", "building_upgrade_task", tag)
        except Exception as exc:
            logger.debug("Dialog picture not saved: %s", exc)

    def _refuse_gold_prompt(self, screen: Optional[np.ndarray]) -> bool:
        """The game offers to buy the missing resources (or the finished building) with gold: close it, press nothing.

        Told by its words: the gold button looks much like the free confirmation of the chest dialog
        (template score .65 against a limit of .70 on the farm, 2026-12-29).
        """
        if screen is None or getattr(screen, "size", 0) == 0:
            return False
        try:
            from screen_text import asks_for_gold, read_text
            if not asks_for_gold(read_text(screen)):
                return False
        except ImportError:                              # no text recognition on this computer
            return False
        self._error = "Thiếu tài nguyên, game đòi mua bằng vàng: không mua"
        self.last_error_code = "ERR_INSUFFICIENT_RESOURCES"
        self._report_progress("CHECKING_RESOURCES", "Gold prompt closed, nothing bought.")
        self._keep_dialog_picture(screen, "gold_prompt")
        self._press_esc()
        self.sleep_fn(0.5)
        self._press_esc()
        return True

    def _note_main_need(self, screen: Optional[np.ndarray]) -> None:
        """What this building needs, so that filler work leaves it alone (see side_upgrade)."""
        try:
            from side_upgrade import main_need
            self._main_need = main_need(screen)
        except Exception as exc:
            logger.warning("[RESOURCES] Panel not read: %s", exc)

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
        if self._phone_checks:
            self._note_main_need(screen)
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
            self._read_upgrade_clock(screen, up_confirm_match)
            self._click_norm(up_confirm_match[0], up_confirm_match[1])
            self.sleep_fn(1.0)

        screen_dialog = self._capture_screen()
        if self._refuse_gold_prompt(screen_dialog):
            return BuildingUpgradeResult.INSUFFICIENT_RESOURCES

        # Gold, diamond instant-build, and VIP speed-up prompts are all
        # forbidden. Optional landmarks make new prompt templates fail closed
        # without introducing fixed UI coordinates.
        gold_match = self._gold_button(screen_dialog)

        premium_prompt = next(
            (
                landmark
                for landmark in (
                    "building_resource_diamond",
                    "building_instant_build_diamond",
                    "building_vip_speedup",
                )
                if self._match_landmark(screen_dialog, landmark, threshold=.78) is not None
            ),
            None,
        )

        if gold_match is not None or premium_prompt is not None:
            forbidden = "gold" if gold_match is not None else premium_prompt
            self._error = f"Forbidden {forbidden} expenditure prompt detected. Aborting safely."
            self.last_error_code = "ERR_GOLD_FORBIDDEN"
            if gold_match is not None:
                logger.info("[RESOURCES] Gold button of the dialog at (%.3f, %.3f), score %.2f.", *gold_match[:3])
            self._keep_dialog_picture(screen_dialog, f"refused_{forbidden}")
            self._press_esc()
            self.sleep_fn(0.5)
            self._press_esc()
            return BuildingUpgradeResult.GOLD_CONFIRMATION_BLOCKED

        # Some resource dialogs require an explicit template-verified Use step
        # before the green confirmation becomes available.
        use_match = self._match_landmark(screen_dialog, "building_resource_use", threshold=.45)
        used_resource_item = use_match is not None
        if use_match is not None:
            self._click_norm(use_match[0], use_match[1])
            self.sleep_fn(getattr(self.config, "ClickDelay", .8))
            screen_dialog = self._capture_screen()
            if self._refuse_gold_prompt(screen_dialog):
                return BuildingUpgradeResult.INSUFFICIENT_RESOURCES
            if self._gold_button(screen_dialog, threshold=.78) is not None:
                self.last_error_code = "ERR_GOLD_FORBIDDEN"
                self._press_esc()
                return BuildingUpgradeResult.GOLD_CONFIRMATION_BLOCKED

        # Check for Green Resource Chest Confirm
        confirm_ref = self.store.get_ref_box("building_resource_confirm")
        confirm_match = self._match_landmark(screen_dialog, "building_resource_confirm", roi_norm=confirm_ref)
        if confirm_match is None:
            confirm_match = self._match_landmark(screen_dialog, "building_resource_confirm")
        if confirm_match is not None and confirm_match[1] > self.DIALOG_BOTTOM:
            confirm_match = None                         # a button of the panel, not of the dialog

        if confirm_match is not None:
            self._click_norm(confirm_match[0], confirm_match[1])
            self.sleep_fn(1.0)
            if self._phone_checks and self._refuse_gold_prompt(self._capture_screen()):
                return BuildingUpgradeResult.INSUFFICIENT_RESOURCES
            if used_resource_item:
                after_use = self._capture_screen()
                if self._gold_button(after_use, threshold=.78) is not None:
                    self.last_error_code = "ERR_GOLD_FORBIDDEN"
                    self._press_esc()
                    return BuildingUpgradeResult.GOLD_CONFIRMATION_BLOCKED
                if self._match_landmark(after_use, "building_resource_more", threshold=.45) is not None:
                    self.last_error_code = "ERR_INSUFFICIENT_RESOURCES"
                    self._press_esc()
                    return BuildingUpgradeResult.INSUFFICIENT_RESOURCES
            self._resource_replenish_confirmed = True
            return BuildingUpgradeResult.SUCCESS

        # Dialog not recognized or failed
        self._error = "Resource dialog confirmation button not found"
        self._keep_dialog_picture(screen_dialog, "dialog_not_known")
        self._press_esc()
        self.sleep_fn(0.5)
        self._press_esc()
        return BuildingUpgradeResult.INSUFFICIENT_RESOURCES

    def _finalize_run(self) -> BuildingUpgradeResult:
        self._end_time = time.time()
        self._is_running = False

        if self._result is None:
            self._result = BuildingUpgradeResult.TECHNICAL_FAILURE
            if self._error is None:
                self._error = "Execution finished without explicit result"

        success = self._result in (BuildingUpgradeResult.SUCCESS, BuildingUpgradeResult.LEVEL_LIMIT_REACHED)
        legacy_error_code, recoverable, recovery_action = _RESULT_TO_ERROR.get(self._result, (None, None, None))
        error_code = get_error_code_for_result(self._result, self.last_error_code)
        self.last_error_code = error_code
        # Keep the historical status() facet stable; public adapters use last_error_code.
        self._error_code = legacy_error_code or error_code
        self._recoverable = recoverable
        self._recovery_action = recovery_action

        payload: Dict[str, Any] = {
            "state": self._state.value,
            "target_building": self.config.target_building,
            "upgraded_building": self._upgraded_building,
            "dependency_depth": self._dependency_depth,
            "dependency_chain": list(self._dependency_chain),
            "camera_zone_state": self.navigator.camera_zone_state,
            "error_code": error_code,
            "help_sent": self._help_sent,
            "elapsed_time": round((self._end_time - self._start_time), 3),
            "main_need": self._main_need[0] if self._main_need else {},
            "main_short": self._main_need[1] if self._main_need else [],
            "copy_floors": dict(self._copy_floors),
        }
        summary = f"BuildingUpgrade result={self._result.value}, state={self._state.value}"
        if self._error:
            summary = f"{summary}, error={self._error}"
        if self._result in LEVEL_HOLD_RESULTS and self._limit_note:
            summary = self._limit_note

        self._last_result = BuildingUpgradeTaskResult(
            success=success,
            result_type=self._result.value,
            payload=payload,
            summary=summary,
            error_code=error_code,
            recoverable=recoverable,
            recovery_action=recovery_action,
            next_wake_at=self._build_done_at + BUILD_DONE_BUFFER_S if self._build_done_at else None,
        )

        if success or self._result is BuildingUpgradeResult.BLOCKED_BY_CITY_HALL:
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
                BuildingUpgradeEventType.ERROR,
                error_code=error_code,
                message=self._error or error_code,
                recoverable=bool(recoverable),
                recovery_action=recovery_action,
            )

        self._emit_event(
            BuildingUpgradeEventType.COMPLETED,
            success=success,
            summary=summary,
            result_type=self._result.value,
            error_code=error_code,
        )

        return self._result


# Results after which the survey has already said everything there is to say.
NOTHING_TO_UPGRADE = LEVEL_HOLD_RESULTS | {BuildingUpgradeResult.BLOCKED_BY_CITY_HALL}


class CopySurvey(BuildingUpgradeTask):
    """Opens the panel of every copy of the target, notes the level of those that can be upgraded, presses nothing."""

    LOOK_ONLY = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fit: List[Copy] = []
        self.parent: Optional[BuildingUpgradeTask] = None
        self.token = None
        self._here: Tuple[str, float, float] = ("", 0.0, 0.0)
        self._deadline = time.time() + SURVEY_BUDGET_S
        # Mines come at Lv.5 for free, so a copy at that level cannot be beaten: stop looking.
        from side_upgrade import MINE_FLOOR, MINES
        target = BUILDING_KEY_ALIASES.get(self.config.target_building, self.config.target_building)
        self._floor = max(MINE_FLOOR if target in MINES else 1, int((self.config.copy_floors or {}).get(target) or 0))

    def _check_cancellation(self, cancel_token=None) -> bool:
        if self.parent is not None and self.parent._check_cancellation(self.token):
            return True
        if self.fit and (time.time() > self._deadline or min(self.fit).level <= self._floor):
            return True
        return super()._check_cancellation(cancel_token)

    def _evaluate_candidate(self, cand, zone_id=None, cancel_token=None):
        if self._check_cancellation(cancel_token):
            return False, BuildingUpgradeResult.CANCELLED
        self._here = (zone_id or "", cand.norm_x, cand.norm_y)
        return super()._evaluate_candidate(cand, zone_id=zone_id, cancel_token=cancel_token)

    def _resolve_dependencies(self, cancel_token=None, target_key=None) -> BuildingUpgradeResult:
        result = super()._resolve_dependencies(cancel_token, target_key)
        if result is BuildingUpgradeResult.SUCCESS:
            level = read_panel_level(self._capture_screen())
            self.fit.append(Copy(level if level is not None else GAME_MAX_LEVEL + 1, *self._here))
            self._report_progress("CITY_SCANNING", f"This copy is Lv.{level if level is not None else '?'}.")
            return BuildingUpgradeResult.BLOCKED_BY_CITY_HALL        # closes the panel and goes on to the next copy
        return result

    def _handle_resource_guard(self) -> BuildingUpgradeResult:       # never reached; must never press
        return BuildingUpgradeResult.CANCELLED
