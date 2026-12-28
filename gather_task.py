"""
Gather Resources Task - State machine for gathering resources.

This module implements the Gather task flow using validated Gather frames.
It accepts a configured resource type and performs the search/gather cycle
until completion (QUEUE_FULL or RESOURCE_NOT_FOUND).

Usage:
    task = GatherTask(adapter, resource_type="oil_field")
    result = task.run()
"""

import cv2
import numpy as np
import pickle
import random
import re
import time
import os
from enum import Enum
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import gather_scheduler

# Shared formation troop ratio and preset utility
from device_adapter import DeviceAdapter
from phone_farm_adapter import PhoneFarmAdapter
from formation_ratio import (
    calculate_fleet_ratio,
    apply_formation_ratio,
    select_formation_preset,
    save_formation_preset,
)

# Shared Entry State recovery and ads dismissal module
from entry_recovery import EntryRecovery, EntryState
from monster_claims import CLAIM_MAX_LEVELS_LOWER, CLAIM_SEARCH_RETRIES, MINE_CLAIMS, read_map_coords


class GatherResult(Enum):
    """Terminal results for the Gather task."""
    QUEUE_FULL = "QUEUE_FULL"
    RESOURCE_NOT_FOUND = "RESOURCE_NOT_FOUND"
    TIMEOUT = "TIMEOUT"
    UNKNOWN_STATE = "UNKNOWN_STATE"
    TRANSITION_FAILED = "TRANSITION_FAILED"
    INVALID_RESOURCE_TYPE = "INVALID_RESOURCE_TYPE"
    MAIN_CITY_UNREACHABLE = "MAIN_CITY_UNREACHABLE"
    TEST_LIMIT_REACHED = "TEST_LIMIT_REACHED"
    NO_TROOPS_AVAILABLE = "NO_TROOPS_AVAILABLE"
    RESOURCE_LOCKED = "RESOURCE_LOCKED"


class GameState(Enum):
    """Game states detected by the Gather task."""
    MAIN_CITY = "MAIN_CITY"
    WORLD_MAP_READY = "WORLD_MAP_READY"
    RESOURCE_SEARCH_BASE = "RESOURCE_SEARCH_BASE"
    RESOURCE_SEARCH_FAILED = "RESOURCE_SEARCH_FAILED"
    RESOURCE_ACTION_MENU = "RESOURCE_ACTION_MENU"
    QUEUE_FULL = "QUEUE_FULL"
    GATHER_FORMATION = "GATHER_FORMATION"
    NO_TROOPS_AVAILABLE = "NO_TROOPS_AVAILABLE"
    UNKNOWN = "UNKNOWN"


VALID_GATHER_RESOURCES = (
    "farmstead",
    "oil_field",
    "steel_mill",
    "mineral_mine",
    "gold_mine",
)

# Types the app offers, with their names there; a random pick is one of these (never gold).
RESOURCE_NAMES_VI = {
    "farmstead": "Lương thực",
    "oil_field": "Dầu mỏ",
    "steel_mill": "Quặng sắt",
    "mineral_mine": "Khoáng sản",
}

# City level from which the game lets a fleet gather a type; the search tab opens before that.
RESOURCE_CITY_LEVEL = {"steel_mill": 15, "mineral_mine": 20}


_fleet_limit_line = None


def fleet_limit_popup(screenshot) -> bool:
    """The popup line "Tất cả đạo quân xuất chinh đã đạt giới hạn." (the template monster_task reads it with)."""
    global _fleet_limit_line
    if _fleet_limit_line is None:
        here = os.path.dirname(os.path.abspath(__file__))
        _fleet_limit_line = cv2.imread(os.path.join(here, "patterns", "Monster", "queue_full_popup_vn.png"))
    if _fleet_limit_line is None or screenshot is None or getattr(screenshot, "ndim", 0) != 3:
        return False
    h = screenshot.shape[0]
    band = screenshot[int(h * .30):int(h * .65)]
    if band.shape[0] < _fleet_limit_line.shape[0] or band.shape[1] < _fleet_limit_line.shape[1]:
        return False
    return cv2.minMaxLoc(cv2.matchTemplate(band, _fleet_limit_line, cv2.TM_SQDIFF_NORMED))[0] < .2


def says_locked(screenshot) -> bool:
    """The banner "Hiện chưa mở khóa. Thành phố cần đạt cấp N mới có thể mở khóa." after the second Thu thập."""
    if screenshot is None or getattr(screenshot, "size", 0) == 0:
        return False
    from screen_text import dark_on_white, read_text
    picture = dark_on_white(screenshot, 90, 2)
    return any(read_text(picture, (0, .2, 1, .34), scale).find("thanh pho can dat cap", threshold=.8) is not None
               for scale in (3, 2.5, 4))


# "in the fleet/capacity" at the top left of the formation screen. Windows OCR drops numbers like 111197, so the
# fixed-width game font is compared with patterns/Gather/fill_digits.png (0-9 and /). Sizes in px of the
# 400 px wide frame below the black band, enlarged 4 times.
_FILL_X, _FILL_Y, _FILL_W, _FILL_H, _FILL_SCALE = 60, 42, 110, 22, 4
_FILL_START, _FILL_STEP, _FILL_GLYPHS = 24, 25, "0123456789/"
_FILL_MIN, _FILL_LEAD, _FILL_BRIGHT = 0.80, 0.05, 110


def read_fleet_fill(img) -> Optional[Tuple[int, int]]:
    """(troops in the fleet, capacity) from the header of the Gather formation screen; None = not sure."""
    if not isinstance(img, np.ndarray) or img.ndim != 3 or img.shape[1] != 400:
        return None
    lit = np.flatnonzero(img[:img.shape[0] // 4].mean(axis=(1, 2)) > 8)
    sheet = cv2.imread(os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns", "Gather", "fill_digits.png"),
                       cv2.IMREAD_GRAYSCALE)
    if not len(lit) or sheet is None:
        return None
    y = int(lit[0]) + _FILL_Y
    area = img[y:y + _FILL_H, _FILL_X:_FILL_X + _FILL_W].max(axis=2)
    if area.shape != (_FILL_H, _FILL_W):
        return None
    area = cv2.resize(area, None, fx=_FILL_SCALE, fy=_FILL_SCALE, interpolation=cv2.INTER_CUBIC)
    text = ""
    for x in range(_FILL_START, area.shape[1] - _FILL_STEP - 3, _FILL_STEP):
        if area[24:62, x + 3:x + _FILL_STEP - 3].max() < _FILL_BRIGHT:
            break                            # end of the number
        window = area[20:66, x - 3:x + _FILL_STEP + 3]
        scores = sorted(((float(cv2.matchTemplate(window, sheet[:, i * _FILL_STEP:(i + 1) * _FILL_STEP],
                                                  cv2.TM_CCOEFF_NORMED).max()), glyph)
                         for i, glyph in enumerate(_FILL_GLYPHS)), reverse=True)
        if scores[0][0] < _FILL_MIN or scores[0][0] - scores[1][0] < _FILL_LEAD:
            return None
        text += scores[0][1]
    match = re.fullmatch(r"([1-9]\d{0,6})/([1-9]\d{2,6})", text)
    if not match or int(match[1]) > int(match[2]):
        return None
    return int(match[1]), int(match[2])


def judge_fleet_fill(fill: Optional[Tuple[int, int]], percent: Optional[int], fleets_left: int,
                     troops_away: bool = False) -> Optional[bool]:
    """Does this fleet leave full? None = no conclusion.

    The percentage counts from the troops at home. A fleet that is not full says "too few troops" only when it got
    at least its even share of them (percent known, not smaller than 100/fleets_left) and no monster fleet is out.
    Full = within 0.5%: one unit counts for up to 10 troops, so the last few places stay empty (111196/111197).
    """
    if fill is None:
        return None
    inside, capacity = fill
    if inside * 200 >= capacity * 199:
        return True
    if percent is None or troops_away or percent < round(100 / max(1, fleets_left)):
        return None
    return False


def selected_search_tab(img, boxes) -> Optional[str]:
    """Tab with the yellow frame in the search panel: its name in ``boxes``, "other" for the monster tab, None = no frame seen."""
    if not isinstance(img, np.ndarray) or img.ndim != 3:
        return None
    h, w = img.shape[:2]
    strip = cv2.cvtColor(img[int(0.72 * h):int(0.90 * h)], cv2.COLOR_BGR2HSV)
    yellow = cv2.inRange(strip, (18, 150, 170), (32, 255, 255))
    # The two sides of the frame are the only yellow lines this long.
    sides = np.flatnonzero((yellow > 0).sum(axis=0) >= 0.09 * w)
    if not len(sides) or not 0.10 * w <= sides[-1] - sides[0] <= 0.16 * w:
        return None
    middle = (sides[0] + sides[-1]) / 2 / w
    for name in VALID_GATHER_RESOURCES:
        if name in boxes and boxes[name][0][0] <= middle <= boxes[name][1][0]:
            return name
    return "other"


@dataclass
class GatherConfig:
    """Configuration for the Gather task."""
    resource_type: str  # one of VALID_GATHER_RESOURCES
    max_scan_passes: int = 2
    max_level: int = 6
    min_level: int = 1
    max_dispatches: int = 0  # 0 = unlimited; >0 = stop after N successful dispatches
    poll_interval: float = 0.5  # seconds between state checks
    transition_timeout: float = 10.0  # seconds to wait for transition
    screenshot_dir: Optional[str] = None  # directory for debug screenshots
    fleet_count: Optional[int] = None  # None/1=full troops; 2-10=split ratio 100/N%
    use_preset: bool = True  # True = select Preset 1..N at top bar; False = ratio sliders
    override_preset: bool = True  # True = re-save preset ratio on initial dispatch of session
    estimated_gather_time: Optional[str] = ""  # User estimated gather duration (HH:MM:SS)
    city_level: Optional[int] = None  # own city when known: random never draws a type that is still locked
    random_resource: bool = False  # True = every march draws its own type; resource_type then holds the current draw


class GatherFrame:
    """Represents a validated Gather frame for state detection."""

    def __init__(self, name: str, pattern_dir: str = "patterns/Gather"):
        self.name = name
        pattern_path = os.path.join(pattern_dir, f"frame_{name}.png")
        pickle_path = os.path.join(pattern_dir, f"frame_{name}.pickle")

        if not os.path.exists(pattern_path):
            pattern_path = os.path.join(pattern_dir, f"{name}.png")
        if not os.path.exists(pickle_path):
            pickle_path = os.path.join(pattern_dir, f"{name}.pickle")

        if not os.path.exists(pattern_path):
            raise FileNotFoundError(f"Pattern not found: {pattern_path}")
        if not os.path.exists(pickle_path):
            raise FileNotFoundError(f"Pickle not found: {pickle_path}")

        self.pattern = cv2.imread(pattern_path)
        with open(pickle_path, 'rb') as f:
            data = pickle.load(f)

        # Support both 'ref_box' and 'rectangles' formats
        if 'rectangles' in data:
            self.boxes = data['rectangles']
            if 'ref_box' in data:
                self.ref_box = data['ref_box']
            elif 'ref' in self.boxes:
                self.ref_box = self.boxes['ref']
            else:
                first_key = next(iter(self.boxes))
                self.ref_box = self.boxes[first_key]
        elif 'ref_box' in data:
            self.ref_box = data['ref_box']
            self.boxes = data
        else:
            raise ValueError(f"No ref_box or rectangles in {pickle_path}")

        # Extract pattern from reference region
        self.ref_pattern = self._extract_pattern_from_ref()

        # Determine anchor type (CENTER, BOTTOM, or TOP)
        try:
            from roi_adapter import get_anchor_for_frame
            self.anchor = get_anchor_for_frame(self.name, self.ref_box)
        except Exception:
            self.anchor = None

    def _extract_pattern_from_ref(self) -> cv2.Mat:
        """Extract the reference pattern from the screenshot."""
        # For frames with ref_box, we use the pattern directly
        # The pattern PNG is already the cropped reference
        return self.pattern

    def detect(self, screenshot: cv2.Mat, threshold: float = 0.15, adapter=None) -> Tuple[bool, float]:
        """
        Detect if this frame is present in the screenshot.

        Args:
            screenshot: BGR screenshot (normalized width=400)
            threshold: Match threshold (lower = stricter)
            adapter: Device adapter (provides UI profile geometry)

        Returns:
            (detected, score) where score is the template matching score
        """
        h, w = screenshot.shape[:2]
        ui = adapter if (adapter is not None and hasattr(adapter, "ui_box")) else DeviceAdapter
        (ref_x1, ref_y1), (ref_x2, ref_y2) = ui.ui_box(self.name, self.ref_box, (w, h), search=True)

        # Ensure bounds are within image
        ref_x1 = max(0, min(ref_x1, w - 1))
        ref_y1 = max(0, min(ref_y1, h - 1))
        ref_x2 = max(ref_x1 + 1, min(ref_x2, w))
        ref_y2 = max(ref_y1 + 1, min(ref_y2, h))

        ref_region = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]

        if ref_region.size == 0:
            return False, 1.0

        # Template match with color conversion fallback
        try:
            ph, pw = self.ref_pattern.shape[:2]
            if ref_region.shape[0] < ph or ref_region.shape[1] < pw:
                ref_region = cv2.resize(ref_region, (pw, ph))

            result = cv2.matchTemplate(ref_region, self.ref_pattern, cv2.TM_SQDIFF_NORMED)
            min_score = float(result.min())
            if min_score > threshold and ref_region.ndim == 3 and ref_region.shape[2] == 3:
                conv = cv2.cvtColor(ref_region, cv2.COLOR_RGB2BGR)
                result_c = cv2.matchTemplate(conv, self.ref_pattern, cv2.TM_SQDIFF_NORMED)
                min_c = float(result_c.min())
                if min_c < min_score:
                    min_score = min_c
            return min_score <= threshold, min_score
        except Exception:
            return False, 1.0

    def click_box(self, box_name: str, adapter, screenshot: cv2.Mat) -> bool:
        """
        Click the center of a named box.

        Args:
            box_name: Name of the box to click
            adapter: Emulator adapter with click() method
            screenshot: Current screenshot for coordinate calculation

        Returns:
            True if click was performed
        """
        if box_name not in self.boxes:
            return False

        box = self.boxes[box_name]
        h, w = screenshot.shape[:2]
        ui = adapter if (adapter is not None and hasattr(adapter, "ui_box")) else DeviceAdapter
        pixel_box = ui.ui_box(box_name, box, (w, h))
        cx, cy = ui.ui_center(box_name, pixel_box, (w, h), ref_box=box)
        adapter.click(cx, cy)
        return True


class GatherTask:
    """
    State machine for the Gather Resources task.

    Performs the complete gather cycle:
    1. Navigate to World Map (if needed)
    2. Open Resource Search
    3. Select resource type
    4. Reset level to maximum
    5. Scan levels (6 -> 1)
    6. Handle Search Failed (decrease level)
    7. Handle Resource Found (Gather click)
    8. Handle Queue Full (ESC + return)
    9. Handle Formation (Set Out)
    10. Repeat until completion
    """

    def __init__(self, adapter, config: GatherConfig):
        """
        Args:
            adapter: Emulator adapter (LDPlayerAdapter or BlueStacksAdapter)
            config: Gather task configuration
        """
        self.adapter = adapter
        self.config = config
        self.screenshot_dir = config.screenshot_dir or "debug/gather"
        self.on_fleet_fill = None        # called with True/False after a fleet left full / not full
        self.share_of_home = None        # (percent, fleets left, monster fleets out) when the adapter made the split
        self._tab_refused = False
        self.rng = random  # tests put a random.Random(seed) here
        self._locked_resources: set = set()  # the game said: city level too low
        self._tried_resources: List[str] = []  # types drawn for the march being prepared

        # Start the expensive PyTorch/EasyOCR cold load while the task is still
        # loading landmarks and navigating toward Formation.
        try:
            self._easyocr_prewarm = gather_scheduler.prewarm_easyocr_reader(async_init=True)
        except Exception as exc:  # pylint: disable=broad-except
            self._easyocr_prewarm = None
            print(f"[GatherTask] EasyOCR prewarm could not be started: {exc}")

        # Create debug directory
        os.makedirs(self.screenshot_dir, exist_ok=True)

        # Load all Gather frames
        self.frames = {}
        frame_names = [
            "world_map_ready",
            "resource_search",
            "resource_action_menu",
            "resource_search_failed",
            "queue_full",
            "gather_formation",
        ]
        for name in frame_names:
            try:
                self.frames[name] = GatherFrame(name)
            except FileNotFoundError as e:
                print(f"[GatherTask] Warning: Could not load frame {name}: {e}")

        # Load Main City frame using map_menu landmark
        try:
            self.main_city_frame = GatherFrame("main_city_map_menu")
        except FileNotFoundError as e:
            print(f"[GatherTask] Warning: Could not load main_city frame: {e}")
            self.main_city_frame = None

        # Load castle landmark for composite WORLD_MAP_READY detection
        try:
            self.castle_frame = GatherFrame("world_map_castle")
        except FileNotFoundError as e:
            print(f"[GatherTask] Warning: Could not load castle frame: {e}")
            self.castle_frame = None

        # Load no-troops-available Recruit button landmark
        try:
            self.no_troops_frame = GatherFrame("no_troops_available")
        except FileNotFoundError as e:
            print(f"[GatherTask] Warning: Could not load no_troops_available frame: {e}")
            self.no_troops_frame = None

        # Load bilingual VN Set Out button ("Xuất phát") if available
        vn_setout_path = os.path.join("patterns", "Monster", "set_out_button_vn.png")
        if os.path.exists(vn_setout_path):
            self.set_out_button_vn = cv2.imread(vn_setout_path)
        else:
            self.set_out_button_vn = None

        # Load search panel Tiep tuc template for Vietnamese client
        tt_path = os.path.join("patterns", "Monster", "button_tiep_tuc_vn.png")
        if os.path.exists(tt_path):
            self.tiep_tuc_template = cv2.imread(tt_path)
        else:
            self.tiep_tuc_template = None

        vn_search_path = os.path.join("patterns", "Gather", "frame_resource_search_vn.png")
        if os.path.exists(vn_search_path):
            self.resource_search_vn = cv2.imread(vn_search_path)
        else:
            self.resource_search_vn = None

        # Load Auto Kill landmark template to distinguish Monster Search vs Resource Search
        self.auto_kill_skull_template = None
        skull_path = os.path.join("patterns", "Monster", "landmark_auto_kill_skull.png")
        if os.path.exists(skull_path):
            self.auto_kill_skull_template = cv2.imread(skull_path)
            if self.auto_kill_skull_template is not None:
                print(f"[GatherTask] Loaded Auto Kill landmark: {self.auto_kill_skull_template.shape[1]}x{self.auto_kill_skull_template.shape[0]}")

        # Dynamic Resource Templates (similar to MonsterTask target localization)
        self.resource_templates = {}
        for r_type in ["farmstead", "oil_field", "steel_mill", "mineral_mine", "gold_mine"]:
            r_png = os.path.join("patterns", "Gather", f"resource_{r_type}.png")
            if os.path.exists(r_png):
                t_img = cv2.imread(r_png)
                if t_img is not None:
                    self.resource_templates[r_type] = t_img
                    print(f"[GatherTask] Loaded template for resource '{r_type}': {t_img.shape[1]}x{t_img.shape[0]}")

        # Dynamic Button Templates (level decrease, level increase, action menu gather)
        self.btn_level_decrease = None
        dec_path = os.path.join("patterns", "Gather", "btn_level_decrease.png")
        if os.path.exists(dec_path):
            self.btn_level_decrease = cv2.imread(dec_path)
            if self.btn_level_decrease is not None:
                print(f"[GatherTask] Loaded template for btn_level_decrease: {self.btn_level_decrease.shape[1]}x{self.btn_level_decrease.shape[0]}")

        self.btn_level_increase = None
        inc_path = os.path.join("patterns", "Gather", "btn_level_increase.png")
        if os.path.exists(inc_path):
            self.btn_level_increase = cv2.imread(inc_path)
            if self.btn_level_increase is not None:
                print(f"[GatherTask] Loaded template for btn_level_increase: {self.btn_level_increase.shape[1]}x{self.btn_level_increase.shape[0]}")

        self.action_menu_gather = None
        self.action_menu_gather_templates = []
        for am_name in ["frame_action_menu_gather.png", "frame_resource_action_menu.png"]:
            am_path = os.path.join("patterns", "Gather", am_name)
            if os.path.exists(am_path):
                tmpl_img = cv2.imread(am_path)
                if tmpl_img is not None:
                    self.action_menu_gather_templates.append((am_name, tmpl_img))
                    if self.action_menu_gather is None:
                        self.action_menu_gather = tmpl_img
                    print(f"[GatherTask] Loaded action_menu_gather template ({am_name}): {tmpl_img.shape[1]}x{tmpl_img.shape[0]}")

        # State tracking
        self.current_level = config.max_level
        self.scan_pass = 1
        self.screenshot_count = 0
        self.successful_dispatches = 0
        self._current_cycle = 0
        self.last_world_state = None  # Tracks final state after run() completes
        self._saved_presets = set()
        self._preset_saved_this_session = False
        self.dispatched_fleets: List[Dict[str, Any]] = []
        self.last_travel_time_seconds: Optional[int] = None
        self._pending_fleet_travel_time: Optional[int] = None
        self.verified_level: Optional[int] = None
        self.active_fleets_at_start = 0
        self.last_set_out_abort_result: Optional[GatherResult] = None

    def _load_main_city_frame(self) -> GatherFrame:
        """Load the Main City frame from Navigator patterns."""
        # Create a minimal GatherFrame-like object for main_city
        pattern_path = "patterns/Navigator/frame_main_city.png"
        pickle_path = "patterns/Navigator/frame_main_city.pickle"

        if not os.path.exists(pattern_path) or not os.path.exists(pickle_path):
            return None

        pattern = cv2.imread(pattern_path)
        with open(pickle_path, 'rb') as f:
            data = pickle.load(f)

        boxes = data.get('rectangles', {})
        if 'event_menu' not in boxes:
            return None

        # Create a simple frame-like object
        class MainCityFrame:
            def __init__(self):
                self.name = "main_city"
                self.pattern = pattern
                self.boxes = boxes
                self.ref_box = boxes['event_menu']
                self.ref_pattern = self._extract_pattern()

            def _extract_pattern(self):
                h, w = self.pattern.shape[:2]
                ref_x1 = int(self.ref_box[0][0] * w)
                ref_y1 = int(self.ref_box[0][1] * h)
                ref_x2 = int(self.ref_box[1][0] * w)
                ref_y2 = int(self.ref_box[1][1] * h)
                return self.pattern[ref_y1:ref_y2, ref_x1:ref_x2]

            def detect(self, screenshot, threshold=0.15):
                h, w = screenshot.shape[:2]
                ref_x1 = int(self.ref_box[0][0] * w)
                ref_y1 = int(self.ref_box[0][1] * h)
                ref_x2 = int(self.ref_box[1][0] * w)
                ref_y2 = int(self.ref_box[1][1] * h)
                ref_region = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]
                if ref_region.size == 0:
                    return False, 1.0
                try:
                    result = cv2.matchTemplate(ref_region, self.ref_pattern, cv2.TM_SQDIFF_NORMED)
                    min_score = result.min()
                    return min_score <= threshold, min_score
                except Exception:
                    return False, 1.0

        return MainCityFrame()

    def _capture_screenshot(self) -> cv2.Mat:
        """Capture a BGR screenshot from the adapter."""
        bgr = self.adapter.capture_game_area()

        # Save debug screenshot
        if self.screenshot_dir:
            self.screenshot_count += 1
            path = os.path.join(self.screenshot_dir, f"screenshot_{self.screenshot_count:04d}.png")
            cv2.imwrite(path, bgr)

        return bgr

    def _detect_action_menu_internal(self, screenshot: cv2.Mat) -> Tuple[bool, float]:
        """Detect Resource Action Menu with dual template matching (circular frame & gather button)."""
        if screenshot is None or screenshot.size == 0:
            return False, 1.0

        ui = self.adapter if hasattr(self, "adapter") and self.adapter is not None else DeviceAdapter
        am_th = ui.ui_threshold("action_menu") if hasattr(ui, "ui_threshold") else 0.15

        # 1. Primary: Standard resource_action_menu frame
        if "resource_action_menu" in self.frames and self.frames["resource_action_menu"] is not None:
            try:
                detected, score = self.frames["resource_action_menu"].detect(screenshot, threshold=am_th, adapter=self.adapter)
                if detected:
                    return True, score
            except TypeError:
                detected, score = self.frames["resource_action_menu"].detect(screenshot)
                if detected:
                    return True, score

        # 2. Template match: action_menu_gather in circular menu ROI (Y in [30%, 65%], X in [45%, 85%])
        tmpl = getattr(self, "action_menu_gather", None)
        if tmpl is not None:
            h, w = screenshot.shape[:2]
            roi = screenshot[int(0.30 * h):int(0.65 * h), int(0.45 * w):int(0.85 * w)]
            if roi.shape[0] >= tmpl.shape[0] and roi.shape[1] >= tmpl.shape[1]:
                res = cv2.matchTemplate(roi, tmpl, cv2.TM_SQDIFF_NORMED)
                min_val = float(res.min())
                if min_val <= am_th:
                    return True, min_val

        return False, 1.0

    def _detect_gather_formation_internal(self, screenshot: cv2.Mat) -> Tuple[bool, float]:
        if "gather_formation" in self.frames:
            try:
                detected, score = self.frames["gather_formation"].detect(screenshot, adapter=self.adapter)
            except TypeError:
                detected, score = self.frames["gather_formation"].detect(screenshot)
            if detected:
                return True, score

        # Bilingual / VN: set_out_button_vn ("Xuất phát")
        if getattr(self, "set_out_button_vn", None) is not None:
            h, w = screenshot.shape[:2]
            btn_roi = screenshot[int(0.85 * h):int(0.98 * h), int(0.68 * w):int(0.99 * w)]
            if btn_roi.size > 0 and btn_roi.shape[0] >= self.set_out_button_vn.shape[0] and btn_roi.shape[1] >= self.set_out_button_vn.shape[1]:
                res = cv2.matchTemplate(btn_roi, self.set_out_button_vn, cv2.TM_SQDIFF_NORMED)
                min_val = float(res.min())
                if min_val <= 0.15:
                    return True, min_val

        return False, 1.0

    def _detect_resource_search_failed_internal(self, screenshot: cv2.Mat) -> Tuple[bool, float]:
        """
        Detect search failed banner with expanded search ROI and adaptive threshold
        to handle transparent banner over shifting map background.
        """
        if "resource_search_failed" not in self.frames:
            return False, 1.0

        frame = self.frames["resource_search_failed"]
        pattern = frame.pattern
        h, w = screenshot.shape[:2]

        # 1. Broad ROI search (Y in 15% - 35%, full width) with generous padding
        y1 = max(0, int(0.15 * h))
        y2 = min(h, int(0.35 * h))
        x1 = 0
        x2 = w
        roi = screenshot[y1:y2, x1:x2]

        if roi.shape[0] >= pattern.shape[0] and roi.shape[1] >= pattern.shape[1]:
            res = cv2.matchTemplate(roi, pattern, cv2.TM_SQDIFF_NORMED)
            min_val = float(res.min())
            # Use 0.25 threshold because toast banner is semi-transparent
            if min_val <= 0.25:
                return True, min_val

        # 2. Fallback to standard frame detection
        try:
            return frame.detect(screenshot, threshold=0.25)
        except TypeError:
            return frame.detect(screenshot)

    def _is_monster_tab_active(self, screenshot: cv2.Mat) -> bool:
        """Check if Monster tab is actively selected on the radar search panel.

        Uses Auto Kill Skull icon landmark at bottom-left (y: 85%-99%, x: 0-25%).
        """
        if getattr(self, "auto_kill_skull_template", None) is None or screenshot is None:
            return False
        h, w = screenshot.shape[:2]
        y1 = max(0, int(0.85 * h))
        y2 = min(h, int(0.99 * h))
        x1 = 0
        x2 = min(w, int(0.25 * w))
        roi = screenshot[y1:y2, x1:x2]
        tmpl = self.auto_kill_skull_template
        if roi.shape[0] >= tmpl.shape[0] and roi.shape[1] >= tmpl.shape[1]:
            res = cv2.matchTemplate(roi, tmpl, cv2.TM_SQDIFF_NORMED)
            return float(res.min()) <= 0.12
        return False

    def _detect_resource_search_base_internal(self, screenshot: cv2.Mat) -> Tuple[bool, float]:
        # Never consider Resource Search Base if Monster tab is actively selected
        if self._is_monster_tab_active(screenshot):
            return False, 1.0

        if "resource_search" in self.frames:
            try:
                detected, score = self.frames["resource_search"].detect(screenshot, adapter=self.adapter)
            except TypeError:
                detected, score = self.frames["resource_search"].detect(screenshot)
            if detected:
                return True, score

        # Bilingual / VN: check VN search button in the ref_box ROI
        if getattr(self, "resource_search_vn", None) is not None and "resource_search" in self.frames:
            ref_box = self.frames["resource_search"].ref_box
            h, w = screenshot.shape[:2]
            ui = self.adapter if (hasattr(self, "adapter") and self.adapter is not None and hasattr(self.adapter, "ui_box")) else DeviceAdapter
            (ref_x1, ref_y1), (ref_x2, ref_y2) = ui.ui_box("resource_search", ref_box, (w, h), search=True)
            ref_region = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]
            if ref_region.size > 0 and ref_region.shape[0] >= self.resource_search_vn.shape[0] and ref_region.shape[1] >= self.resource_search_vn.shape[1]:
                res = cv2.matchTemplate(ref_region, self.resource_search_vn, cv2.TM_SQDIFF_NORMED)
                min_val = float(res.min())
                if min_val <= 0.15:
                    return True, min_val

        return False, 1.0

    def _detect_state(self, screenshot: cv2.Mat) -> GameState:
        """
        Detect the current game state from a screenshot.

        Priority order:
        1. QUEUE_FULL (popup overlay)
        2. RESOURCE_ACTION_MENU (circular menu overlay)
        3. RESOURCE_SEARCH_FAILED (failure message overlay)
        4. NO_TROOPS_AVAILABLE (Recruit button on Formation screen)
        5. GATHER_FORMATION (Set Out button)
        6. RESOURCE_SEARCH_BASE (search panel)
        7. WORLD_MAP_READY (green radar / EntryRecovery)
        8. MAIN_CITY (map menu / EntryRecovery)
        """
        # Priority 1: Queue Full popup
        if "queue_full" in self.frames:
            try:
                detected, score = self.frames["queue_full"].detect(screenshot, adapter=self.adapter)
            except TypeError:
                detected, score = self.frames["queue_full"].detect(screenshot)
            if detected:
                return GameState.QUEUE_FULL

        # Priority 2: Resource Action Menu (circular menu with Gather button)
        am_detected, _ = self._detect_action_menu_internal(screenshot)
        if am_detected:
            return GameState.RESOURCE_ACTION_MENU

        # Priority 3: Search Failed overlay
        sf_detected, _ = self._detect_resource_search_failed_internal(screenshot)
        if sf_detected:
            return GameState.RESOURCE_SEARCH_FAILED

        # Priority 4: No Troops Available (Recruit button on Formation screen)
        if self.no_troops_frame:
            detected, score = self.no_troops_frame.detect(screenshot)
            if detected:
                return GameState.NO_TROOPS_AVAILABLE

        # Priority 5: Gather Formation (Set Out button)
        form_detected, _ = self._detect_gather_formation_internal(screenshot)
        if form_detected:
            return GameState.GATHER_FORMATION

        # Priority 6: Resource Search Base (search panel)
        base_detected, _ = self._detect_resource_search_base_internal(screenshot)
        if base_detected:
            return GameState.RESOURCE_SEARCH_BASE

        # Priority 7 & 8: Check EntryRecovery (supports both EN and VN for World Map and Main City)
        try:
            from entry_recovery import EntryRecovery, EntryState
            rec_st, rec_sc = EntryRecovery().detect_state(screenshot)
            if rec_st == EntryState.WORLD_MAP_READY:
                return GameState.WORLD_MAP_READY
            if rec_st == EntryState.MAIN_CITY:
                return GameState.MAIN_CITY
        except Exception:
            pass

        # Priority 7 Fallback: World Map Ready (composite: radar AND castle)
        if "world_map_ready" in self.frames:
            try:
                radar_detected, radar_score = self.frames["world_map_ready"].detect(screenshot, adapter=self.adapter)
            except TypeError:
                radar_detected, radar_score = self.frames["world_map_ready"].detect(screenshot)
            if radar_detected:
                if self.castle_frame:
                    castle_detected, castle_score = self.castle_frame.detect(screenshot)
                    if castle_detected:
                        return GameState.WORLD_MAP_READY
                else:
                    return GameState.WORLD_MAP_READY

        # Priority 8 Fallback: Main City
        if self.main_city_frame:
            detected, score = self.main_city_frame.detect(screenshot)
            if detected:
                return GameState.MAIN_CITY

        # The same limit with two buttons (Trở thành VIP / Tới xưởng xe), seen on small cities
        if fleet_limit_popup(screenshot):
            return GameState.QUEUE_FULL

        return GameState.UNKNOWN

    def _wait_for_state(
        self,
        expected_state: GameState,
        timeout: float = None,
        interval: float = None,
        extra_check: Optional[GameState] = None,
    ) -> Tuple[bool, Optional[GameState]]:
        """
        Wait for a specific state to appear.

        Args:
            expected_state: State to wait for
            timeout: Maximum wait time in seconds
            interval: Polling interval in seconds
            extra_check: Additional state to check for (returns early if found)

        Returns:
            (found, actual_state)
        """
        timeout = timeout or self.config.transition_timeout
        interval = interval or self.config.poll_interval
        start_time = time.time()

        while time.time() - start_time < timeout:
            screenshot = self._capture_screenshot()
            state = self._detect_state(screenshot)

            if state == expected_state:
                return True, state

            if extra_check and state == extra_check:
                return False, state

            time.sleep(interval)

        # Final check
        screenshot = self._capture_screenshot()
        state = self._detect_state(screenshot)
        return state == expected_state, state

    def _press_esc(self):
        """Press ESC key."""
        self.adapter.send_key("{ESC}")
        time.sleep(0.5)

    def _wait_for_clean_resource_search_base(self, timeout=2.5, interval=0.10) -> bool:
        """
        Wait until RESOURCE_SEARCH_BASE is stable and clean.

        A clean base means:
        - RESOURCE_SEARCH_BASE detected
        - RESOURCE_SEARCH_FAILED NOT detected
        - RESOURCE_ACTION_MENU NOT detected

        Args:
            timeout: Maximum wait time in seconds
            interval: Polling interval in seconds

        Returns:
            True if clean base verified, False if timeout
        """
        print(f"[CLEAN BASE] waiting")
        start_time = time.time()
        poll_count = 0

        while time.time() - start_time < timeout:
            screenshot = self._capture_screenshot()
            elapsed = time.time() - start_time
            poll_count += 1

            # Check base
            base_detected, base_score = (False, 1.0)
            sf_detected, sf_score = (False, 1.0)
            am_detected, am_score = (False, 1.0)

            base_detected, base_score = self._detect_resource_search_base_internal(screenshot)
            if "resource_search_failed" in self.frames:
                sf_detected, sf_score = self.frames["resource_search_failed"].detect(screenshot)
            if "resource_action_menu" in self.frames:
                am_detected, am_score = self.frames["resource_action_menu"].detect(screenshot)

            # Clean base: base present, no SF, no AM
            if base_detected and not sf_detected and not am_detected:
                print(f"[CLEAN BASE] PASS elapsed={elapsed:.2f}s polls={poll_count}")
                print(f"  base={base_detected} (score={base_score:.4f})")
                print(f"  search_failed={sf_detected}")
                print(f"  action_menu={am_detected}")
                return True

            time.sleep(interval)

        # Timeout — log final state
        screenshot = self._capture_screenshot()
        elapsed = time.time() - start_time

        base_detected, base_score = self._detect_resource_search_base_internal(screenshot)
        sf_detected, sf_score = (False, 1.0)
        am_detected, am_score = (False, 1.0)
        if "resource_search_failed" in self.frames:
            sf_detected, sf_score = self.frames["resource_search_failed"].detect(screenshot)
        if "resource_action_menu" in self.frames:
            am_detected, am_score = self.frames["resource_action_menu"].detect(screenshot)

        print(f"[CLEAN BASE] TIMEOUT elapsed={elapsed:.2f}s polls={poll_count}")
        print(f"  base={base_detected} (score={base_score:.4f})")
        print(f"  search_failed={sf_detected} (score={sf_score:.4f})")
        print(f"  action_menu={am_detected} (score={am_score:.4f})")
        return False

    def _click_green_radar(self, screenshot: cv2.Mat) -> bool:
        """Click the green radar/resource-search control on World Map."""
        if "world_map_ready" not in self.frames:
            return False
        return self.frames["world_map_ready"].click_box("click", self.adapter, screenshot)

    def _draw_resource(self) -> bool:
        """Random mode: put a type not yet tried for this march into config.resource_type. False when none is left."""
        frame = self.frames.get("resource_search")
        boxes = getattr(frame, "boxes", None)
        left = [t for t in RESOURCE_NAMES_VI
                if t not in self._tried_resources and not self._is_locked(t) and (not isinstance(boxes, dict) or t in boxes)]
        if not left:
            return False
        self.config.resource_type = self.rng.choice(left)
        self._tried_resources.append(self.config.resource_type)
        return True

    def _is_locked(self, resource_type: str) -> bool:
        level = self.config.city_level
        return resource_type in self._locked_resources or (
            level is not None and level < RESOURCE_CITY_LEVEL.get(resource_type, 0))

    def _start_march_resource(self) -> None:
        """Random mode: a new draw for the next march."""
        if self.config.random_resource:
            self._tried_resources = []
            if self._draw_resource():
                print(f"[RESOURCE] Đội {self._current_cycle}: ngẫu nhiên chọn {RESOURCE_NAMES_VI[self.config.resource_type]}")

    def _try_other_resource(self) -> bool:
        """Random mode: no mine of the drawn type at any level, so draw another one for the same march."""
        if not self.config.random_resource:
            return False
        missing = RESOURCE_NAMES_VI.get(self.config.resource_type, self.config.resource_type)
        why = "chưa mở khóa ở cấp thành phố này" if self._is_locked(self.config.resource_type) else "không tìm thấy mỏ"
        if not self._draw_resource():
            print(f"[RESOURCE] {missing}: {why}; đã thử hết các loại tài nguyên")
            return False
        print(f"[RESOURCE] {missing}: {why}; đổi sang {RESOURCE_NAMES_VI[self.config.resource_type]}")
        return True

    def _scan_passes(self):
        """1..max_scan_passes, over and over: run() stops it, or draws another type after the last pass."""
        while True:
            for scan_pass in range(1, max(1, self.config.max_scan_passes) + 1):
                self._tab_refused = False
                yield scan_pass
                if self._tab_refused:
                    break                    # another type was drawn: it gets all its passes

    def _tab_is_open(self) -> bool:
        """Random mode: False when the drawn type's tab stays unselected after two taps (locked for this city)."""
        want = self.config.resource_type
        for again in (True, False):
            shot = self._capture_screenshot()
            tab = selected_search_tab(shot, self.frames["resource_search"].boxes) if "resource_search" in self.frames else None
            if tab is None or tab == want:
                return True
            if again:
                self._select_resource_type(shot)
                time.sleep(0.6)
        print(f"[RESOURCE] Ô {RESOURCE_NAMES_VI.get(want, want)} không chọn được (đang chọn: {RESOURCE_NAMES_VI.get(tab, tab)}), có thể chưa mở khóa")
        return False

    def _select_resource_type(self, screenshot: cv2.Mat) -> bool:
        """Select the configured resource type in Resource Search."""
        if "resource_search" not in self.frames:
            return False

        resource_type = self.config.resource_type
        if resource_type not in self.frames["resource_search"].boxes:
            return False

        return self.frames["resource_search"].click_box(resource_type, self.adapter, screenshot)

    def _set_search_level(self, target_level: int) -> bool:
        """Set search level to target_level in Resource Search panel."""
        target = max(1, min(6, int(target_level)))
        print(f"[LEVEL SET] Setting search level to target={target} (+ 5 times to L6, then - {6 - target} times)...")
        screenshot = self._capture_screenshot()
        plus_clicks = 0
        for i in range(5):
            clicked = self._click_level_increase(screenshot)
            if clicked:
                plus_clicks += 1
            else:
                print(f"[LEVEL SET] Warning: level increase click {i+1}/5 could not find template or box")
            time.sleep(0.2)

        decrease_clicks = 6 - target
        minus_clicks = 0
        for j in range(decrease_clicks):
            clicked = self._click_level_decrease(screenshot)
            if clicked:
                minus_clicks += 1
            else:
                print(f"[LEVEL SET] Warning: level decrease click {j+1}/{decrease_clicks} could not find template or box")
            time.sleep(0.2)

        # Verification of state: capture post-click screenshot to verify panel remains in RESOURCE_SEARCH_BASE
        sc_verify = self._capture_screenshot()
        detect_res = self._detect_resource_search_base_internal(sc_verify)
        if isinstance(detect_res, (tuple, list)) and len(detect_res) >= 1:
            panel_ok = bool(detect_res[0])
        else:
            panel_ok = bool(detect_res)
        if not panel_ok:
            print("[LEVEL SET] ERROR: Resource search panel closed or corrupted after level adjustment. FAIL-CLOSED.")
            return False

        self.current_level = target
        self.verified_level = target
        print(f"[LEVEL SET] Verified search level successfully set to {self.current_level} (clicks: +{plus_clicks}/5, -{minus_clicks}/{decrease_clicks})")
        return True

    def _reset_level_to_max(self, screenshot: cv2.Mat):
        """Reset search level to config.max_level: press '+' 5 times to reach Level 6, then '-' (6 - max_level) times."""
        target_max = getattr(self.config, 'max_level', 6)
        return self._set_search_level(target_max)

    def _click_go(self, screenshot: cv2.Mat) -> bool:
        """Click the Go button in Resource Search."""
        if getattr(self, "tiep_tuc_template", None) is not None:
            if screenshot.shape[0] >= self.tiep_tuc_template.shape[0] and screenshot.shape[1] >= self.tiep_tuc_template.shape[1]:
                res = cv2.matchTemplate(screenshot, self.tiep_tuc_template, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                if min_val <= 0.15:
                    cx = min_loc[0] + self.tiep_tuc_template.shape[1] // 2
                    cy = min_loc[1] + self.tiep_tuc_template.shape[0] // 2
                    self.adapter.click(cx, cy)
                    return True

        if "resource_search" in self.frames:
            return self.frames["resource_search"].click_box("go", self.adapter, screenshot)
        return False

    def _click_level_decrease(self, screenshot: cv2.Mat) -> bool:
        """Click the level decrease button using template matching with fallback.

        Enforces strict minus-button column ROI X in [5%, 18%] to completely prevent
        false matching against the level slider track (which begins at X=18%).
        """
        if getattr(self, "btn_level_decrease", None) is not None:
            h, w = screenshot.shape[:2]
            # Strict Search ROI: Minus button column & row: Y in [89%, 97%], X in [5%, 18%]
            roi = screenshot[int(0.89 * h):int(0.97 * h), int(0.05 * w):int(0.18 * w)]
            tmpl = self.btn_level_decrease
            if roi.shape[0] >= tmpl.shape[0] and roi.shape[1] >= tmpl.shape[1]:
                res = cv2.matchTemplate(roi, tmpl, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                if min_val <= 0.20:
                    cx = int(0.05 * w) + min_loc[0] + tmpl.shape[1] // 2
                    cy = int(0.89 * h) + min_loc[1] + tmpl.shape[0] // 2
                    print(f"[GatherTask] Clicked '-' button via template at ({cx}, {cy}) (score={min_val:.4f})")
                    self.adapter.click(cx, cy)
                    return True

        if "resource_search" in self.frames:
            clicked = self.frames["resource_search"].click_box("level_decrease", self.adapter, screenshot)
            if clicked:
                print("[GatherTask] Clicked '-' button via frame_resource_search box")
            return clicked
        return False

    def _click_level_increase(self, screenshot: cv2.Mat) -> bool:
        """Click the level increase button using template matching with fallback."""
        if getattr(self, "btn_level_increase", None) is not None:
            h, w = screenshot.shape[:2]
            # Search ROI: Bottom panel row Y in [85%, 98%], X in [60%, 85%]
            roi = screenshot[int(0.85 * h):int(0.98 * h), int(0.60 * w):int(0.85 * w)]
            tmpl = self.btn_level_increase
            if roi.shape[0] >= tmpl.shape[0] and roi.shape[1] >= tmpl.shape[1]:
                res = cv2.matchTemplate(roi, tmpl, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                if min_val <= 0.15:
                    cx = int(0.60 * w) + min_loc[0] + tmpl.shape[1] // 2
                    cy = int(0.85 * h) + min_loc[1] + tmpl.shape[0] // 2
                    print(f"[GatherTask] Clicked '+' button via template at ({cx}, {cy}) (score={min_val:.4f})")
                    self.adapter.click(cx, cy)
                    return True

        if "resource_search" in self.frames:
            return self.frames["resource_search"].click_box("level_increase", self.adapter, screenshot)
        return False

    def _click_gather(self, screenshot: cv2.Mat) -> bool:
        """Click the Gather button in the action menu using verified template matching.

        Zero blind clicks: returns False immediately if the Gather landmark is not
        verified with template matching score <= gather_th.
        Supports all available Gather action menu templates and localized frame detection.
        """
        if screenshot is None or screenshot.size == 0:
            return False

        h, w = screenshot.shape[:2]
        ui = self.adapter if hasattr(self, "adapter") and self.adapter is not None else DeviceAdapter
        if hasattr(ui, "ui_threshold"):
            gather_th = ui.ui_threshold("gather_button")
        elif getattr(ui, "TARGET_SIZE", None) == (400, 822) or (screenshot.shape[0] > DeviceAdapter.UI_BASELINE_SIZE[1]):
            from phone_farm_adapter import PhoneFarmAdapter
            gather_th = PhoneFarmAdapter.ui_threshold("gather_button")
        else:
            gather_th = DeviceAdapter.ui_threshold("gather_button")

        # 1. Search across all loaded action menu gather templates in central radial ROI
        templates = getattr(self, "action_menu_gather_templates", [])
        if not templates and getattr(self, "action_menu_gather", None) is not None:
            templates = [("action_menu_gather", self.action_menu_gather)]

        # Central radial ROI where action menu appears around resource tile: Y in [30%, 65%], X in [45%, 85%]
        roi_y1, roi_y2 = int(0.30 * h), int(0.65 * h)
        roi_x1, roi_x2 = int(0.45 * w), int(0.85 * w)
        roi = screenshot[roi_y1:roi_y2, roi_x1:roi_x2]

        best_score = 1.0
        best_click = None
        best_name = None

        for name, tmpl in templates:
            if roi.shape[0] >= tmpl.shape[0] and roi.shape[1] >= tmpl.shape[1]:
                res = cv2.matchTemplate(roi, tmpl, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                if min_val < best_score:
                    best_score = min_val
                    best_click = (roi_x1 + min_loc[0] + tmpl.shape[1] // 2,
                                  roi_y1 + min_loc[1] + tmpl.shape[0] // 2)
                    best_name = name

        if best_click is not None and best_score <= gather_th:
            cx, cy = best_click
            print(f"[GatherTask] Clicked Gather action button via template ({best_name}) at ({cx}, {cy}) (score={best_score:.4f} <= {gather_th})")
            self.adapter.click(cx, cy)
            return True

        # 2. Fallback to localized resource_action_menu frame detection with verified template
        if "resource_action_menu" in self.frames and self.frames["resource_action_menu"] is not None:
            frame = self.frames["resource_action_menu"]
            am_th = ui.ui_threshold("action_menu") if hasattr(ui, "ui_threshold") else 0.29
            try:
                detected, score = frame.detect(screenshot, threshold=am_th, adapter=self.adapter)
            except TypeError:
                detected, score = frame.detect(screenshot, threshold=am_th)

            if detected:
                # Click the verified center calculated from localized match
                (ref_x1, ref_y1), (ref_x2, ref_y2) = ui.ui_box(frame.name, frame.ref_box, (w, h), search=True)
                ref_region = screenshot[max(0, ref_y1):min(h, ref_y2), max(0, ref_x1):min(w, ref_x2)]
                if ref_region.size > 0 and ref_region.shape[0] >= frame.ref_pattern.shape[0] and ref_region.shape[1] >= frame.ref_pattern.shape[1]:
                    res = cv2.matchTemplate(ref_region, frame.ref_pattern, cv2.TM_SQDIFF_NORMED)
                    min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                    cx = max(0, ref_x1) + min_loc[0] + frame.ref_pattern.shape[1] // 2
                    cy = max(0, ref_y1) + min_loc[1] + frame.ref_pattern.shape[0] // 2
                    print(f"[GatherTask] Clicked Gather action button via localized frame at ({cx}, {cy}) (score={min_val:.4f} <= {am_th})")
                    self.adapter.click(cx, cy)
                    return True

        return False

    def _note_fleet_fill(self, first, percent: Optional[int]) -> None:
        """Just before Set Out: is this fleet full? Two pictures must agree. Never stops the dispatch."""
        self._pending_fill = self._pending_full = None
        try:
            fill = read_fleet_fill(first)
            if fill is None or fill != read_fleet_fill(self._capture_screenshot()):
                return
            left, away = max(1, (self.config.fleet_count or 1) - (getattr(self, "active_fleets_at_start", None) or 0)
                             - self.successful_dispatches), False
            if self.share_of_home is not None:       # split made by the adapter (monster fleets were out)
                percent, left, away = self.share_of_home
            self._pending_fill, self._pending_full = fill, judge_fleet_fill(fill, percent, left, away)
            print(f"[FORMATION] Quân trên xe {fill[0]}/{fill[1]} -> "
                  f"{ {True: 'đầy', False: 'chưa đầy', None: 'không kết luận'}[self._pending_full] }")
        except InterruptedError:
            raise
        except Exception as e:
            print(f"[GatherTask] Could not read the fleet's troops: {e}")

    def _click_set_out(self, screenshot: cv2.Mat) -> bool:
        """Click the Set Out button on Formation screen."""
        formation_complete_at = time.perf_counter()
        if "gather_formation" not in self.frames:
            return False

        frame = self.frames["gather_formation"]
        if "set_out" not in frame.boxes:
            print("[GatherTask] ERROR: SET_OUT_BOX_NOT_FOUND in gather_formation frame")
            return False

        # Apply formation troop ratio or preset (matching MonsterTask mechanism)
        fleet_count = getattr(self.config, 'fleet_count', None)
        percent = 100                        # share of the troops at home; None = an old preset, share not known
        if fleet_count is not None and fleet_count > 1:
            current_index = self.successful_dispatches + 1
            use_preset = getattr(self.config, 'use_preset', True)
            override_preset = getattr(self.config, 'override_preset', True)
            is_last_fleet = (current_index >= fleet_count)

            if use_preset:
                if is_last_fleet:
                    print(f"[GatherTask] Fleet {current_index}/{fleet_count} (final fleet): using 100% remaining troops (no preset needed)")
                else:
                    preset_idx = current_index
                    saved_presets = getattr(self, '_saved_presets', set())
                    preset_already_saved = preset_idx in saved_presets
                    if override_preset and not preset_already_saved:
                        ratio_pct = calculate_fleet_ratio(
                            fleet_count=fleet_count,
                            current_fleet_index=current_index,
                        )
                        if ratio_pct is not None:
                            percent = ratio_pct
                            print(f"[GatherTask] Initial setup: Overriding Preset {preset_idx} with {ratio_pct}% troops (fleet {current_index}/{fleet_count})...")
                            if not apply_formation_ratio(self.adapter, ratio_pct):
                                print("[GatherTask] FAIL-CLOSED: formation ratio failed; Set Out aborted.")
                                return False
                            time.sleep(0.3)
                            if not save_formation_preset(self.adapter, slot_index=preset_idx):
                                print(f"[GatherTask] FAIL-CLOSED: save_formation_preset failed for slot {preset_idx}; Set Out aborted.")
                                return False
                            time.sleep(0.3)
                            if not hasattr(self, '_saved_presets'):
                                self._saved_presets = set()
                            self._saved_presets.add(preset_idx)
                            self._preset_saved_this_session = True
                        else:
                            print(f"[GatherTask] Fleet {current_index}/{fleet_count}: using 100% remaining troops (no preset needed)")
                    else:
                        percent = None
                        print(f"[GatherTask] Fleet {current_index}/{fleet_count}: selecting formation Preset [{preset_idx}]...")
                        if not select_formation_preset(
                            self.adapter,
                            preset_index=preset_idx,
                            screenshot=screenshot,
                        ):
                            print("[GatherTask] FAIL-CLOSED: select_formation_preset failed; Set Out aborted.")
                            return False
                        time.sleep(0.3)
            else:
                # Checkbox OFF means exactly what the UI promises: leave the
                # current formation at 100%. Do not open the percentage box,
                # calculate/apply a ratio, or select a preset.
                print(
                    f"[GatherTask] Fleet {current_index}/{fleet_count}: "
                    "use_preset=False, keeping 100% current troops"
                )

        # Read one-way travel time above Set Out button via gather_scheduler
        ocr_started_at = time.perf_counter()
        travel_sec = None
        try:
            # The ratio and preset steps above came after `screenshot` was taken.
            try:
                fresh = self._capture_screenshot()
            except InterruptedError:
                raise
            except Exception:
                fresh = None
            if not isinstance(fresh, np.ndarray) or fresh.shape != screenshot.shape:
                fresh = screenshot
            button = None
            tmpl = getattr(self, "set_out_button_vn", None)
            if tmpl is not None:
                score, _, (bx, by), _ = cv2.minMaxLoc(cv2.matchTemplate(fresh, tmpl, cv2.TM_SQDIFF_NORMED))
                if score <= 0.12:
                    button = (bx + tmpl.shape[1] // 2, by + tmpl.shape[0] // 2)
            travel_sec = gather_scheduler.read_formation_travel_time(fresh, button, default_fallback_seconds=None)
        except InterruptedError:
            raise
        except Exception as e:
            print(f"[GatherTask] Could not read formation travel time: {e}")
        self._travel_time_read = travel_sec is not None
        self._note_fleet_fill(fresh, percent)
        travel_sec = travel_sec or 60
        self.last_travel_time_seconds = travel_sec
        self._pending_fleet_travel_time = travel_sec
        current_fleet = getattr(self, 'successful_dispatches', 0) + 1
        print(f"[GatherTask] Fleet {current_fleet} travel time: {travel_sec}s"
              f"{'' if self._travel_time_read else ' (not readable, assumed)'}")
        print(
            f"[TIMING] Travel time OCR read -> elapsed: "
            f"{time.perf_counter() - ocr_started_at:.2f}s (travel_sec={travel_sec}s)"
        )

        # Bilingual Set Out click: check VN Set Out button or frame box
        set_out_clicked = False
        if hasattr(self, "set_out_button_vn") and self.set_out_button_vn is not None:
            res = cv2.matchTemplate(screenshot, self.set_out_button_vn, cv2.TM_SQDIFF_NORMED)
            min_val, _, min_loc, _ = cv2.minMaxLoc(res)
            if min_val <= 0.12:
                btn_cx = min_loc[0] + self.set_out_button_vn.shape[1] // 2
                btn_cy = min_loc[1] + self.set_out_button_vn.shape[0] // 2
                self.adapter.click(btn_cx, btn_cy)
                set_out_clicked = True

        if not set_out_clicked:
            set_out_clicked = frame.click_box("set_out", self.adapter, screenshot)
        if set_out_clicked:
            self._set_out_at = time.time()
            print(
                f"[TIMING] Set Out button clicked -> total elapsed from formation "
                f"complete: {time.perf_counter() - formation_complete_at:.2f}s"
            )
        return set_out_clicked


    def _ensure_world_map(self) -> Tuple[bool, Optional[GameState]]:
        """
        Ensure we are on the World Map Ready state.

        If on Main City, click the map button.
        If on other states, try to recover using EntryRecovery (ESC + close X buttons).

        Returns:
            (success, current_state)
        """
        screenshot = self._capture_screenshot()
        state = self._detect_state(screenshot)

        if state == GameState.WORLD_MAP_READY:
            return True, state

        if state == GameState.MAIN_CITY:
            # Click the map button (bottom-left area at 45, 620 on LDPlayer h=652)
            # Using profile ui_point to adapt (45, 620) dynamically across all screen formats
            h_screen, w_screen = screenshot.shape[:2]
            ui = self.adapter if (hasattr(self, "adapter") and self.adapter is not None and hasattr(self.adapter, "ui_point")) else DeviceAdapter
            click_x, click_y = ui.ui_point("world_map_castle", (45, 620), (w_screen, h_screen))
            self.adapter.click(click_x, click_y)
            time.sleep(1.5)

            # Wait for World Map Ready
            found, state = self._wait_for_state(GameState.WORLD_MAP_READY)
            return found, state


        # Delegate modal/ads recovery to EntryRecovery
        recovery = EntryRecovery(
            adapter=self.adapter,
            capture_fn=self._capture_screenshot,
            sleep_fn=time.sleep,
        )
        if hasattr(self, "frames"):
            for name in ["world_map_ready", "world_map_castle", "main_city_map_menu"]:
                if name in self.frames and self.frames[name] is not None:
                    recovery.frames[name] = self.frames[name]

        success, _ = recovery.ensure_entry_state(EntryState.WORLD_MAP_READY, max_attempts=3)
        screenshot = self._capture_screenshot()
        state = self._detect_state(screenshot)
        if success or state == GameState.WORLD_MAP_READY:
            return True, GameState.WORLD_MAP_READY

        return False, state

    def _open_resource_search(self) -> Tuple[bool, GameState]:
        """
        Open the Resource Search panel from World Map Ready.
        Handles radar panel remembered Monster tab and switches to Resource tab.

        Returns:
            (success, current_state)
        """
        screenshot = self._capture_screenshot()

        # Step 0: Check if panel is already open on Monster tab
        if self._is_monster_tab_active(screenshot):
            print(f"[RADAR] Panel already open on Monster tab. Switching to {self.config.resource_type}...")
            self._select_resource_type(screenshot)
            time.sleep(1.0)
            sc_after = self._capture_screenshot()
            if not self._is_monster_tab_active(sc_after) and self._detect_resource_search_base_internal(sc_after)[0]:
                print(f"[RESOURCE SEARCH] Successfully switched to Resource tab.")
                return True, GameState.RESOURCE_SEARCH_BASE
            else:
                print(f"[RESOURCE SEARCH] Failed to switch tab to Resource. FAIL-CLOSED.")
                return False, GameState.UNKNOWN

        state = self._detect_state(screenshot)
        if state in (GameState.RESOURCE_SEARCH_BASE, GameState.RESOURCE_SEARCH_FAILED):
            print(f"[RESOURCE SEARCH] panel already open (state={state.value})")
            return True, GameState.RESOURCE_SEARCH_BASE

        if state != GameState.WORLD_MAP_READY:
            # Try to recover to clean WORLD_MAP_READY first
            success, rec_state = self._ensure_world_map()
            if not success and rec_state != GameState.WORLD_MAP_READY:
                return False, rec_state
            screenshot = self._capture_screenshot()

        print(f"[WORLD MAP] verified")
        print(f"[RADAR] click")

        # Click green radar
        self._click_green_radar(screenshot)
        time.sleep(1.0)

        # Wait / Poll for panel to appear (up to 4.0s)
        start_time = time.time()
        timeout = 4.0
        poll_interval = 0.4

        while time.time() - start_time < timeout:
            sc_poll = self._capture_screenshot()

            # Case A: Radar opened on Monster tab (remembered tab bug)
            if self._is_monster_tab_active(sc_poll):
                print(f"[RADAR] Detected Monster tab remembered from previous task.")
                print(f"[RADAR] Switching to Resource tab ({self.config.resource_type})...")
                self._select_resource_type(sc_poll)
                time.sleep(1.0)
                sc_verify = self._capture_screenshot()
                if not self._is_monster_tab_active(sc_verify) and self._detect_resource_search_base_internal(sc_verify)[0]:
                    print(f"[RESOURCE SEARCH] Switched to Resource tab verified.")
                    return True, GameState.RESOURCE_SEARCH_BASE
                else:
                    print(f"[RESOURCE SEARCH] Verification of Resource tab failed after switch (FAIL-CLOSED).")
                    return False, GameState.UNKNOWN

            # Case B: Radar opened directly on Resource tab
            is_base, _ = self._detect_resource_search_base_internal(sc_poll)
            if is_base and not self._is_monster_tab_active(sc_poll):
                print(f"[RESOURCE SEARCH] opened on Resource tab.")
                return True, GameState.RESOURCE_SEARCH_BASE

            time.sleep(poll_interval)

        # Final check if timeout
        sc_final = self._capture_screenshot()
        if self._is_monster_tab_active(sc_final):
            print(f"[RADAR] Final check: Monster tab detected. Switching to {self.config.resource_type}...")
            self._select_resource_type(sc_final)
            time.sleep(1.0)
            sc_verify = self._capture_screenshot()
            if not self._is_monster_tab_active(sc_verify) and self._detect_resource_search_base_internal(sc_verify)[0]:
                print(f"[RESOURCE SEARCH] Switched to Resource tab verified.")
                return True, GameState.RESOURCE_SEARCH_BASE
            return False, GameState.UNKNOWN

        is_base, _ = self._detect_resource_search_base_internal(sc_final)
        if is_base:
            print(f"[RESOURCE SEARCH] opened on Resource tab.")
            return True, GameState.RESOURCE_SEARCH_BASE

        print(f"[RESOURCE SEARCH] open failed: timeout. FAIL-CLOSED.")
        return False, GameState.UNKNOWN

    def _select_and_reset_level(self, screenshot: cv2.Mat):
        """Select resource type and reset level to maximum."""
        self._select_resource_type(screenshot)
        time.sleep(0.3)
        if self.config.random_resource and not self._tab_is_open():
            self._tab_refused = True
            return
        self._reset_level_to_max(screenshot)
        time.sleep(0.3)

    def _scan_level(self, max_retries: int = 3) -> Tuple[GameState, Optional[GameState]]:
        """
        Scan the current level by clicking Go and waiting for result.

        Uses fast polling: 0.4s initial wait, 0.15s interval, 5.0s timeout.
        Requires clean RESOURCE_SEARCH_BASE before clicking Go.
        Supports bounded retry loop (up to max_retries, default 3) at the same level for:
          - CASE A: RESOURCE_ACTION_MENU verified -> returns immediately for gather dispatch.
          - CASE B: RESOURCE_SEARCH_BASE remains open -> retries 'Tiếp tục' at same level.
          - CASE C: Search panel closed, camera settled on WORLD_MAP_READY without 'Thu thập'
                    (occupied/invalid mine) -> dismisses card via ESC, recovers to Radar,
                    restores resource type & current level, and retries search.
          - CASE D: UNKNOWN / protected overlay -> bounded EntryRecovery (max 2 attempts).

        Returns:
            (result_state, detail_state)
        """
        curr_level = getattr(self, "current_level", getattr(getattr(self, "config", None), "max_level", 6))
        scan_pass = getattr(self, "scan_pass", 1)

        for attempt in range(max_retries):
            # Clean-base guard: wait until previous Search Failed overlay clears
            if attempt == 0:
                if not self._wait_for_clean_resource_search_base(timeout=2.5, interval=0.10):
                    print(f"[GO PRECHECK] CLEAN BASE FAILED — returning TRANSITION_FAILED")
                    return GameState.UNKNOWN, None
            else:
                # Retry attempt: ensure clean base is open and verified
                sc_retry = self._capture_screenshot()
                is_b, _ = self._detect_resource_search_base_internal(sc_retry)
                if not is_b:
                    self._ensure_world_map()
                    self._open_resource_search()
                    sc_res = self._capture_screenshot()
                    self._select_resource_type(sc_res)
                    self._set_search_level(curr_level)
                if not self._wait_for_clean_resource_search_base(timeout=2.0, interval=0.10):
                    print(f"[GO PRECHECK] CLEAN BASE FAILED on retry {attempt + 1} — returning TRANSITION_FAILED")
                    return GameState.UNKNOWN, None

            print(f"[GO PRECHECK] clean RESOURCE_SEARCH_BASE confirmed (attempt {attempt + 1}/{max_retries})")

            # Capture fresh screenshot
            screenshot = self._capture_screenshot()

            # Click Go
            self.mine_located_coords = None
            self._click_go(screenshot)
            print(f"[GO] click (attempt {attempt + 1}/{max_retries} at level {curr_level})")

            # Fast polling for result (approved timing)
            initial_wait = 0.4
            poll_interval = 0.15
            result_timeout = 5.0

            time.sleep(initial_wait)
            print(f"[GO WAIT] start (attempt {attempt + 1}/{max_retries})")

            # Best-score tracking across entire poll window
            best_sf_score = 1.0
            best_sf_time = 0.0
            best_sf_detected = False
            best_sf_frame = None

            best_am_score = 1.0
            best_am_time = 0.0
            best_am_detected = False

            start_time = time.time()
            poll_count = 0
            while time.time() - start_time < result_timeout:
                screenshot = self._capture_screenshot()
                state = self._detect_state(screenshot)
                elapsed = time.time() - start_time
                poll_count += 1

                # Direct detector scores for key frames
                sf_detected, sf_score = (False, 1.0)
                am_detected, am_score = (False, 1.0)
                base_detected, base_score = (False, 1.0)

                sf_detected, sf_score = self._detect_resource_search_failed_internal(screenshot)
                am_detected, am_score = self._detect_action_menu_internal(screenshot)
                base_detected, base_score = self._detect_resource_search_base_internal(screenshot)

                # Track best SF score
                if sf_score < best_sf_score:
                    best_sf_score = sf_score
                    best_sf_time = elapsed
                    best_sf_detected = sf_detected
                    best_sf_frame = screenshot.copy()

                # Track best AM score
                if am_score < best_am_score:
                    best_am_score = am_score
                    best_am_time = elapsed
                    best_am_detected = am_detected

                # Per-poll log
                print(f"[GO POLL] t={elapsed:.2f}")
                print(f"  state={state.value}")
                print(f"  sf={sf_score:.4f} {'true' if sf_detected else 'false'}")
                print(f"  am={am_score:.4f} {'true' if am_detected else 'false'}")
                print(f"  base={base_score:.4f} {'true' if base_detected else 'false'}")

                # State mismatch detection
                if sf_detected and state != GameState.RESOURCE_SEARCH_FAILED:
                    print(f"[STATE MISMATCH]")
                    print(f"  direct_search_failed=True")
                    print(f"  shared_state={state.value}")
                if am_detected and state != GameState.RESOURCE_ACTION_MENU:
                    print(f"[STATE MISMATCH]")
                    print(f"  direct_action_menu=True")
                    print(f"  shared_state={state.value}")

                # Decisive state check (same priority as before)
                if state == GameState.RESOURCE_ACTION_MENU:
                    print(f"[GO WAIT] decisive state={state.value} elapsed={elapsed:.2f}s polls={poll_count}")
                    return GameState.RESOURCE_ACTION_MENU, state
                elif state == GameState.RESOURCE_SEARCH_FAILED:
                    print(f"[GO WAIT] decisive state={state.value} elapsed={elapsed:.2f}s polls={poll_count}")
                    return GameState.RESOURCE_SEARCH_FAILED, state
                elif state == GameState.QUEUE_FULL:
                    print(f"[GO WAIT] decisive state={state.value} elapsed={elapsed:.2f}s polls={poll_count}")
                    return GameState.QUEUE_FULL, state

                # Early detection for settled states after camera transition
                if elapsed >= 1.5 and state == GameState.WORLD_MAP_READY and not base_detected and am_score >= 0.25:
                    print(f"[GO WAIT] settled on WORLD_MAP_READY without action menu (CASE C early detected at {elapsed:.2f}s)")
                    break

                if elapsed >= 1.5 and base_detected and not sf_detected and am_score >= 0.25:
                    print(f"[GO WAIT] settled on RESOURCE_SEARCH_BASE without action menu (CASE B early detected at {elapsed:.2f}s)")
                    break

                time.sleep(poll_interval)

            # TIMEOUT / SETTLED — evaluate final screenshot
            print(f"[GO WAIT] poll ended after {time.time() - start_time:.2f}s polls={poll_count}")
            screenshot = self._capture_screenshot()
            state = self._detect_state(screenshot)

            # Direct detector results on final frame
            sf_detected, sf_score = self._detect_resource_search_failed_internal(screenshot)
            am_detected, am_score = self._detect_action_menu_internal(screenshot)
            base_detected, base_score = self._detect_resource_search_base_internal(screenshot)

            # 1. ACTION_MENU detected → FOUND (CASE A)
            if am_detected or state == GameState.RESOURCE_ACTION_MENU:
                print(f"[GO WAIT] timeout with ACTION_MENU detected -> FOUND")
                return GameState.RESOURCE_ACTION_MENU, GameState.RESOURCE_ACTION_MENU

            # 2. Genuine SEARCH_FAILED detected (toast banner)
            if sf_detected or state == GameState.RESOURCE_SEARCH_FAILED:
                print(f"[GO WAIT] timeout with SEARCH_FAILED detected -> FAILED")
                return GameState.RESOURCE_SEARCH_FAILED, GameState.RESOURCE_SEARCH_FAILED

            # 3. QUEUE_FULL detected
            if state == GameState.QUEUE_FULL:
                print(f"[GO WAIT] QUEUE_FULL detected")
                return GameState.QUEUE_FULL, state

            # 4. If action menu was observed during this search attempt or mine was located,
            # interaction failed: preserve level and do not fake RESOURCE_ACTION_MENU.
            if best_am_score < 0.30 or getattr(self, "mine_located_coords", None) is not None:
                print(f"[GO WAIT] timeout -> INTERACTION_FAILED; preserving level={curr_level}")
                print(f"  best_action_menu_score={best_am_score:.4f}")
                print(f"  mine_located_coords={getattr(self, 'mine_located_coords', None)}")
                self.mine_located_coords = None
                self._ensure_world_map()
                return GameState.UNKNOWN, None

            # 5. CASE B: RESOURCE_SEARCH_BASE still present
            if base_detected and best_am_score >= 0.30:
                if attempt < max_retries - 1:
                    print(f"[CASE B] Resource Base still open without action menu. Retrying 'Continue' (attempt {attempt + 2}/{max_retries}) at level {curr_level}...")
                    time.sleep(0.3)
                    continue
                else:
                    print(f"[CASE B] Retries exhausted ({max_retries}/{max_retries}) with base still open.")
                    print(f"[SEARCH RESULT] INFERRED_SEARCH_FAILED")
                    print(f"  cycle={getattr(self, '_current_cycle', '?')} pass={scan_pass} level={curr_level}")
                    print(f"  base_score={base_score:.4f}")
                    print(f"  action_menu_score={am_score:.4f}")
                    return GameState.RESOURCE_SEARCH_FAILED, GameState.RESOURCE_SEARCH_FAILED

            # 6. CASE C: Resource Search Base disappeared, settled on WORLD_MAP_READY without 'Thu thập'
            is_world_map = (state == GameState.WORLD_MAP_READY)
            if not is_world_map:
                try:
                    from entry_recovery import EntryRecovery, EntryState
                    st_rec, _ = EntryRecovery().detect_state(screenshot)
                    is_world_map = (st_rec == EntryState.WORLD_MAP_READY)
                except Exception:
                    pass

            if is_world_map and not base_detected:
                if attempt < max_retries - 1:
                    print(f"[CASE C] Resource panel closed but 'Thu thập' missing (occupied/invalid mine). Recovering to Radar (attempt {attempt + 2}/{max_retries})...")
                    self._press_esc()
                    time.sleep(0.5)
                    self._ensure_world_map()
                    opened, _ = self._open_resource_search()
                    if opened:
                        sc_op = self._capture_screenshot()
                        self._select_resource_type(sc_op)
                        self._set_search_level(curr_level)
                        time.sleep(0.3)
                        continue
                    else:
                        print(f"[CASE C] Failed to reopen Resource Search after occupied mine.")
                else:
                    print(f"[CASE C] Retries exhausted ({max_retries}/{max_retries}) at level {curr_level}. Decreasing level.")
                    self._press_esc()
                    self._ensure_world_map()
                    return GameState.RESOURCE_SEARCH_FAILED, GameState.RESOURCE_SEARCH_FAILED

            # 7. CASE D: UI UNKNOWN or protected state -> bounded EntryRecovery
            print(f"[CASE D] Unclassified state: {state.value}. Delegating to bounded EntryRecovery...")
            try:
                from entry_recovery import EntryRecovery, EntryState
                recovery = EntryRecovery(
                    adapter=getattr(self, "adapter", None),
                    capture_fn=self._capture_screenshot,
                    sleep_fn=time.sleep,
                )
                rec_ok, _ = recovery.ensure_entry_state(EntryState.WORLD_MAP_READY, max_attempts=2)
                if rec_ok and attempt < max_retries - 1:
                    opened, _ = self._open_resource_search()
                    if opened:
                        sc_op = self._capture_screenshot()
                        self._select_resource_type(sc_op)
                        self._set_search_level(curr_level)
                        time.sleep(0.3)
                        continue
            except Exception as e:
                print(f"[CASE D] EntryRecovery exception: {e}")

            # Cannot classify — safe fallback
            print(f"[GO WAIT] timeout with unclassifiable state -> TRANSITION_FAILED")
            self._log_timeout_diagnostics_with_best(
                screenshot, best_sf_score, best_sf_time, best_sf_detected, best_sf_frame,
                best_am_score, best_am_time, best_am_detected)
            return GameState.UNKNOWN, None

        return GameState.UNKNOWN, None

    def _log_timeout_diagnostics_with_best(self, screenshot, best_sf_score, best_sf_time,
                                            best_sf_detected, best_sf_frame,
                                            best_am_score, best_am_time, best_am_detected):
        """Log direct detector results with best-score summary for timeout diagnosis."""
        print(f"[TIMEOUT DIAG]")

        # Shared _detect_state result
        state = self._detect_state(screenshot)
        print(f"  state={state.value}")

        # Individual detector scores on final frame
        sf_detected, sf_score = self._detect_resource_search_failed_internal(screenshot)
        am_detected, am_score = self._detect_action_menu_internal(screenshot)
        base_detected, base_score = self._detect_resource_search_base_internal(screenshot)

        print(f"  final frame:")
        print(f"    search_failed score={sf_score:.4f} detected={sf_detected}")
        print(f"    action_menu score={am_score:.4f} detected={am_detected}")
        print(f"    resource_search score={base_score:.4f} detected={base_detected}")

        # Best observed during entire poll window
        print(f"  best observed:")
        print(f"    search_failed score={best_sf_score:.4f} at {best_sf_time:.2f}s detected={best_sf_detected}")
        print(f"    action_menu score={best_am_score:.4f} at {best_am_time:.2f}s detected={best_am_detected}")

        # Save debug screenshots
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        cycle = getattr(self, '_current_cycle', 0)
        sp = self.scan_pass
        lv = self.current_level
        prefix = f"cycle{cycle}_pass{sp}_level{lv}"

        # Save timeout frame
        timeout_path = os.path.join(self.screenshot_dir, f"{prefix}_timeout_{ts}.png")
        cv2.imwrite(timeout_path, screenshot)
        print(f"  timeout frame: {timeout_path}")

        # Always save best SF frame (regardless of detected status)
        if best_sf_frame is not None:
            best_sf_path = os.path.join(self.screenshot_dir, f"{prefix}_best_sf_{ts}.png")
            cv2.imwrite(best_sf_path, best_sf_frame)
            print(f"[BEST SF FRAME]")
            print(f"  score={best_sf_score:.4f}")
            print(f"  time={best_sf_time:.2f}s")
            print(f"  detected={best_sf_detected}")
            print(f"  path={best_sf_path}")

    def _handle_search_failed(self, screenshot: cv2.Mat) -> bool:
        """
        Handle Search Failed by decreasing level.

        Returns:
            True if level was decreased successfully
        """
        if self.current_level > self.config.min_level:
            self._click_level_decrease(screenshot)
            self.current_level -= 1
            time.sleep(0.3)
            return True
        return False

    def _handle_resource_found(self) -> Tuple[bool, GameState]:
        """
        Handle Resource Found (Action Menu detected).

        Performs two Gather clicks with verification.

        Returns:
            (success, next_state)
        """
        # First Gather click with animation delay retry
        print(f"[GATHER 1] click")
        screenshot = self._capture_screenshot()
        clicked = self._click_gather(screenshot)
        if not clicked:
            # Handle menu opening animation delay (up to 3 bounded retries)
            for anim_attempt in range(3):
                time.sleep(0.3)
                screenshot = self._capture_screenshot()
                clicked = self._click_gather(screenshot)
                if clicked:
                    print(f"[GATHER 1] Click succeeded on animation retry {anim_attempt + 1}")
                    break
        time.sleep(1)

        # Verify Resource Search disappeared and Action Menu still present
        screenshot = self._capture_screenshot()
        state = self._detect_state(screenshot)

        if state not in (
            GameState.GATHER_FORMATION,
            GameState.QUEUE_FULL,
            GameState.RESOURCE_ACTION_MENU,
        ):
            for _ in range(4):
                time.sleep(0.5)
                screenshot = self._capture_screenshot()
                state = self._detect_state(screenshot)
                if state in (
                    GameState.GATHER_FORMATION,
                    GameState.QUEUE_FULL,
                    GameState.RESOURCE_ACTION_MENU,
                ):
                    break

        if state == GameState.GATHER_FORMATION:
            print(f"[GATHER 1] -> GATHER_FORMATION directly")
            return True, GameState.GATHER_FORMATION
        if state == GameState.QUEUE_FULL:
            print(f"[GATHER 1] -> QUEUE_FULL directly")
            return True, GameState.QUEUE_FULL
        if state != GameState.RESOURCE_ACTION_MENU:
            print(f"[GATHER 1] verify FAILED: state={state.value}")
            return False, state

        # Check that Resource Search is NOT detected
        if "resource_search" in self.frames:
            search_detected, search_score = self.frames["resource_search"].detect(screenshot)
            if search_detected:
                print(f"[GATHER 1] WARNING: Resource Search still visible (score={search_score:.4f}")
                # Wait a bit more
                time.sleep(1)
                screenshot = self._capture_screenshot()
                state = self._detect_state(screenshot)
                if state == GameState.GATHER_FORMATION:
                    print(f"[GATHER 1] -> GATHER_FORMATION directly after wait")
                    return True, GameState.GATHER_FORMATION
                if state == GameState.QUEUE_FULL:
                    print(f"[GATHER 1] -> QUEUE_FULL directly after wait")
                    return True, GameState.QUEUE_FULL
                if state != GameState.RESOURCE_ACTION_MENU:
                    return False, state

        print(f"[GATHER 1] ACTION_MENU present, SEARCH_BASE absent -> PASS")

        # Second Gather click
        print(f"[GATHER 2] click")
        self._click_gather(screenshot)
        time.sleep(1)

        # Wait for next state (Queue Full or Formation)
        screenshot = self._capture_screenshot()
        state = self._detect_state(screenshot)

        if state == GameState.QUEUE_FULL:
            print(f"[GATHER 2] -> QUEUE_FULL")
            return True, GameState.QUEUE_FULL
        elif state == GameState.GATHER_FORMATION:
            print(f"[GATHER 2] -> GATHER_FORMATION")
            return True, GameState.GATHER_FORMATION
        elif state == GameState.NO_TROOPS_AVAILABLE:
            print(f"[GATHER 2] -> NO_TROOPS_AVAILABLE")
            return True, GameState.NO_TROOPS_AVAILABLE
        else:
            if state == GameState.WORLD_MAP_READY and says_locked(screenshot):
                print(f"[GATHER 2] {self.config.resource_type} is locked at this city level")
                self._locked_resources.add(self.config.resource_type)
                return False, state
            # Wait a bit more
            print(f"[GATHER 2] waiting for formation, current state={state.value}")
            found, state = self._wait_for_state(
                GameState.GATHER_FORMATION,
                timeout=5,
                extra_check=GameState.QUEUE_FULL,
            )
            if found:
                print(f"[GATHER 2] -> GATHER_FORMATION")
            elif state == GameState.NO_TROOPS_AVAILABLE:
                print(f"[GATHER 2] -> NO_TROOPS_AVAILABLE")
                return True, GameState.NO_TROOPS_AVAILABLE
            elif state == GameState.QUEUE_FULL:
                print(f"[GATHER 2] -> QUEUE_FULL")
                return True, GameState.QUEUE_FULL
            else:
                print(f"[GATHER 2] -> {state.value if state else 'None'}")
            return found, state

    def _handle_queue_full(self) -> Tuple[bool, GatherResult]:
        """
        Handle Queue Full popup.

        Primary: Press ESC once and wait for World Map Ready.
        Fallback: Click top-left safe corner if ESC didn't recover.

        Returns:
            (success, result)
            - success=True if WORLD_MAP_READY was recovered
            - result is always GatherResult.QUEUE_FULL
        """
        # Step A: Press ESC once
        print(f"[QUEUE FULL] ESC")
        self._press_esc()

        # Step B: Wait briefly for WORLD_MAP_READY
        found, state = self._wait_for_state(GameState.WORLD_MAP_READY, timeout=5)

        if found:
            print(f"[QUEUE FULL] -> WORLD_MAP_READY via ESC")
            return True, GatherResult.QUEUE_FULL

        # Step D: ESC didn't work — fallback to top-left safe corner click
        fallback_gx, fallback_gy = 10, 10
        print(f"[QUEUE FULL] corner_fallback ({fallback_gx},{fallback_gy})")
        self.adapter.click(fallback_gx, fallback_gy)

        # Step E: Wait again for WORLD_MAP_READY
        found, state = self._wait_for_state(GameState.WORLD_MAP_READY, timeout=5)

        if found:
            print(f"[QUEUE FULL] -> WORLD_MAP_READY via corner")
        else:
            print(f"[QUEUE FULL] FAILED: state={state.value if state else 'None'}")

        return found, GatherResult.QUEUE_FULL

    def _handle_formation(self) -> Tuple[bool, GameState]:
        """
        Handle Gather Formation screen.

        Check for NO_TROOPS_AVAILABLE (Recruit button) before Set Out.
        If Recruit detected: ESC once, verify WORLD_MAP_READY, return NO_TROOPS_AVAILABLE.
        Otherwise: click Set Out, verify WORLD_MAP_READY, increment dispatches.

        Returns:
            (success, next_state)
        """
        screenshot = self._capture_screenshot()
        self.last_set_out_abort_result = None

        # Check for NO_TROOPS_AVAILABLE before attempting Set Out
        if self.no_troops_frame:
            recruit_detected, recruit_score = self.no_troops_frame.detect(screenshot)
            if recruit_detected:
                print(f"[FORMATION] NO_TROOPS_AVAILABLE detected")
                print(f"[NO TROOPS] Recruit button present (score={recruit_score:.4f})")
                print(f"[NO TROOPS] do not click Recruit")
                print(f"[NO TROOPS] do not click Set Out")
                return self._handle_no_troops()

        # Normal Formation flow: click Set Out
        print(f"[SET OUT] click")
        if not self._click_set_out(screenshot):
            abort_result = self.last_set_out_abort_result
            if abort_result == GatherResult.QUEUE_FULL:
                print("[SET OUT] Capacity exhausted; terminating as QUEUE_FULL.")
                return False, GameState.QUEUE_FULL
            if abort_result == GatherResult.NO_TROOPS_AVAILABLE:
                print("[SET OUT] No troops remain; terminating as NO_TROOPS_AVAILABLE.")
                return False, GameState.NO_TROOPS_AVAILABLE
            print("[SET OUT] FAIL-CLOSED: formation preparation or Set Out click failed.")
            return False, GameState.UNKNOWN
        time.sleep(1)

        # Wait for World Map Ready
        found, state = self._wait_for_state(GameState.WORLD_MAP_READY, timeout=15)

        if not found:
            # If Action Menu is still lingering over map, tap neutral map area to dismiss it
            print("[SET OUT] Neutral map tap to dismiss any lingering action menu...")
            self.adapter.click(200, 450)
            time.sleep(1.0)
            sc = self._capture_screenshot()
            st = self._detect_state(sc)
            if st == GameState.WORLD_MAP_READY:
                found = True
                state = st

        if found:
            self.successful_dispatches += 1
            t_sec = getattr(self, "_pending_fleet_travel_time", None) or getattr(self, "last_travel_time_seconds", 60) or 60
            fleet_info = {
                "fleet_index": self.successful_dispatches,
                "travel_time": int(t_sec),
                "travel_read": bool(getattr(self, "_travel_time_read", False)),
                "dispatch_timestamp": getattr(self, "_set_out_at", None) or time.time(),
                "resource_type": self.config.resource_type,
                "fill": getattr(self, "_pending_fill", None),
                "full": getattr(self, "_pending_full", None),
            }
            if fleet_info["full"] is not None and callable(self.on_fleet_fill):
                try:
                    self.on_fleet_fill(fleet_info["full"])
                except Exception as e:
                    print(f"[GatherTask] Could not save the fleet's troops: {e}")
            if not hasattr(self, "dispatched_fleets") or self.dispatched_fleets is None:
                self.dispatched_fleets = []
            self.dispatched_fleets.append(fleet_info)
            print(f"[SET OUT] -> WORLD_MAP_READY")
            print(f"[DISPATCH] Fleet {self.successful_dispatches}/{self.config.max_dispatches or 'unlimited'} (travel_time={t_sec}s)")
        else:
            print(f"[SET OUT] FAILED: state={state.value if state else 'None'}")

        return found, state

    def _handle_no_troops(self) -> Tuple[bool, GameState]:
        """
        Handle NO_TROOPS_AVAILABLE recovery.

        Primary: ESC once, verify WORLD_MAP_READY.
        Fallback: click top-left safe corner (10,10), verify WORLD_MAP_READY.

        Returns:
            (True, NO_TROOPS_AVAILABLE) if recovered
            (False, TRANSITION_FAILED) if recovery failed
        """
        # Primary: ESC once
        print(f"[NO TROOPS] ESC")
        self._press_esc()

        # Wait for WORLD_MAP_READY
        found, state = self._wait_for_state(GameState.WORLD_MAP_READY, timeout=5)

        if found:
            print(f"[NO TROOPS] -> WORLD_MAP_READY via ESC")
            return True, GameState.NO_TROOPS_AVAILABLE

        # Fallback: top-left safe corner click
        fallback_gx, fallback_gy = 10, 10
        print(f"[NO TROOPS] corner_fallback ({fallback_gx},{fallback_gy})")
        self.adapter.click(fallback_gx, fallback_gy)

        # Wait again for WORLD_MAP_READY
        found, state = self._wait_for_state(GameState.WORLD_MAP_READY, timeout=5)

        if found:
            print(f"[NO TROOPS] -> WORLD_MAP_READY via corner")
            return True, GameState.NO_TROOPS_AVAILABLE

        print(f"[NO TROOPS] FAILED: state={state.value if state else 'None'}")
        return False, GameState.UNKNOWN

    def _claim_owner(self) -> str:
        """Identity of this phone in the shared mine claims.

        Cached: after a stop request the adapter proxy raises on every access,
        and the claim still has to be released then.
        """
        if getattr(self, "_claim_owner_id", None) is None:
            self._claim_owner_id = str(getattr(self.adapter, "serial", None) or id(self.adapter))
        return self._claim_owner_id

    def _claim_mine(self, screenshot) -> bool:
        """Claim the mine on screen; False only when another fleet has it.

        Unreadable coordinates never block a dispatch.
        """
        coords = read_map_coords(screenshot, panel_open=True)
        if coords is None:
            print("[MineClaim] Mine coordinates unreadable; gathering without a claim.")
            return True
        if not MINE_CLAIMS.claim(self._claim_owner(), coords):
            print(f"[MineClaim] Mine at X{coords[0]} Y{coords[1]} is already targeted by another fleet.")
            return False
        print(f"[MineClaim] Claimed mine at X{coords[0]} Y{coords[1]} (level {self.current_level}).")
        return True

    def _search_again(self):
        """Press Go once more; the frame of the mine it ends on, or None.

        The menu of the previous mine may still be open, so the result only
        counts once the coordinates have stopped changing.
        """
        screenshot = self._capture_screenshot()
        if not self._detect_resource_search_base_internal(screenshot)[0] or not self._click_go(screenshot):
            return None
        time.sleep(1.0)
        previous = None
        started = time.time()
        while time.time() - started < 5.0:
            screenshot = self._capture_screenshot()
            state = self._detect_state(screenshot)
            if state == GameState.RESOURCE_SEARCH_FAILED:
                return None
            coords = read_map_coords(screenshot, panel_open=True) if state == GameState.RESOURCE_ACTION_MENU else None
            if coords is not None and coords == previous:
                return screenshot
            previous = coords
            time.sleep(0.3)
        return None

    def _avoid_claimed_mine(self) -> bool:
        """Move on to a mine no other fleet of the farm is heading for.

        Same rule as for monsters: search again up to CLAIM_SEARCH_RETRIES
        times, then once per level going down. False when no mine is open.
        """
        if self._claim_mine(self._capture_screenshot()):
            return True

        for attempt in range(1, CLAIM_SEARCH_RETRIES + 1):
            print(f"[MineClaim] Searching again ({attempt}/{CLAIM_SEARCH_RETRIES}) at level {self.current_level}...")
            found = self._search_again()
            if found is None:
                break
            if self._claim_mine(found):
                return True

        start = self.current_level
        for lower in range(start - 1, max(self.config.min_level, start - CLAIM_MAX_LEVELS_LOWER) - 1, -1):
            print(f"[MineClaim] Searching one level lower ({lower}) for this fleet.")
            if not self._click_level_decrease(self._capture_screenshot()):
                break
            self.current_level = lower
            time.sleep(0.3)
            found = self._search_again()
            if found is not None and self._claim_mine(found):
                return True

        if self._detect_state(self._capture_screenshot()) != GameState.RESOURCE_ACTION_MENU:
            print("[MineClaim] No free mine found in this pass.")
            return False
        print("[MineClaim] No free mine found; gathering this one anyway.")
        return True

    def _gather_unclaimed(self) -> Tuple[bool, GatherResult]:
        """Secure a mine of our own, send the fleet and settle its claim."""
        dispatched = False
        try:
            if not self._avoid_claimed_mine():
                return False, None
            dispatched, result = self._gather_found_mine()
            return dispatched, result
        finally:
            if dispatched:
                MINE_CLAIMS.confirm(self._claim_owner())
            else:
                MINE_CLAIMS.release(self._claim_owner())

    def _gather_found_mine(self) -> Tuple[bool, GatherResult]:
        """Gather the mine whose action menu is open; same result as a scan pass."""
        success, next_state = self._handle_resource_found()
        if not success:
            on_map, _ = self._ensure_world_map()
            if self.config.resource_type in self._locked_resources and on_map:
                if not self.config.random_resource:
                    return False, GatherResult.RESOURCE_LOCKED
                self._tab_refused = True        # run() draws another type for this march
                return False, None
            return False, GatherResult.TRANSITION_FAILED
        if next_state == GameState.QUEUE_FULL:
            _, queue_result = self._handle_queue_full()
            return False, queue_result

        success, next_state = self._handle_formation()
        if next_state == GameState.NO_TROOPS_AVAILABLE:
            return False, GatherResult.NO_TROOPS_AVAILABLE
        if success:
            return True, None  # Successfully gathered
        if next_state == GameState.QUEUE_FULL:
            return False, GatherResult.QUEUE_FULL
        return False, GatherResult.TRANSITION_FAILED

    def _run_single_scan_pass(self) -> Tuple[bool, GatherResult]:
        """
        Run a single scan pass from level 6 down to 1.

        Returns:
            (completed, result)
            - completed=True means resource was found and gathered
            - result is the final result if scan pass completed without finding resource
        """
        self.current_level = self.config.max_level

        # Select resource type and reset level
        screenshot = self._capture_screenshot()
        self._select_and_reset_level(screenshot)
        if self._tab_refused:
            return False, None
        print(f"[RESOURCE] selected {self.config.resource_type}")
        print(f"[LEVEL RESET] logical level={self.config.max_level}")

        # Scan from max_level down to min_level
        for level in range(self.config.max_level, self.config.min_level - 1, -1):
            self.current_level = level
            print(f"[SEARCH] pass={self.scan_pass} level={level}")

            result_state, detail = self._scan_level()

            if result_state == GameState.RESOURCE_ACTION_MENU:
                # Resource found!
                return self._gather_unclaimed()

            elif result_state == GameState.RESOURCE_SEARCH_FAILED:
                # Search failed - decrease level
                screenshot = self._capture_screenshot()
                if not self._handle_search_failed(screenshot):
                    # Level already at minimum
                    continue
                # Continue to next iteration (level will be decreased)

            elif result_state == GameState.QUEUE_FULL:
                queue_found, queue_result = self._handle_queue_full()
                return queue_found, queue_result

            elif result_state == GameState.UNKNOWN:
                return False, GatherResult.TIMEOUT

        # Scan pass completed without finding resource
        return False, None

    def run(self) -> GatherResult:
        """
        Run the complete Gather task.

        Returns:
            GatherResult indicating the outcome

        After run() completes, self.last_world_state contains the final
        detected GameState (or None if never reached world map).
        """
        print(f"[GatherTask] Starting Gather task for "
              f"{'a random resource per march' if self.config.random_resource else self.config.resource_type}")

        # Validate resource type
        if not self.config.random_resource and self.config.resource_type not in VALID_GATHER_RESOURCES:
            print(f"[GatherTask] Unsupported resource_type: {self.config.resource_type}")
            print(f"[GatherTask] Valid types: {', '.join(VALID_GATHER_RESOURCES)}")
            self.last_world_state = None
            return GatherResult.INVALID_RESOURCE_TYPE

        # Ensure we're on World Map Ready
        success, state = self._ensure_world_map()
        if not success:
            print(f"[GatherTask] Failed to reach World Map Ready. Current state: {state}")
            self.last_world_state = state
            return GatherResult.MAIN_CITY_UNREACHABLE

        # Main search loop
        while True:
            # Check dispatch limit before starting a new cycle
            if (self.config.max_dispatches > 0 and
                    self.successful_dispatches >= self.config.max_dispatches):
                print(f"[GatherTask] Dispatch limit reached: "
                      f"{self.successful_dispatches}/{self.config.max_dispatches}")
                self.last_world_state = GameState.WORLD_MAP_READY
                return GatherResult.TEST_LIMIT_REACHED

            cycle_num = self.successful_dispatches + 1
            self._current_cycle = cycle_num
            print(f"[CYCLE {cycle_num}] dispatches={self.successful_dispatches}/{self.config.max_dispatches or 'unlimited'}")

            self._start_march_resource()

            # Run scan passes for this cycle
            for scan_pass in self._scan_passes():
                self.scan_pass = scan_pass
                print(f"[GatherTask] Starting scan pass {scan_pass}")

                # Open Resource Search
                found, state = self._open_resource_search()
                if not found:
                    print(f"[GatherTask] Failed to open Resource Search. State: {state}")
                    self.last_world_state = state
                    return GatherResult.TRANSITION_FAILED

                # Run single scan pass
                completed, result = self._run_single_scan_pass()

                if completed:
                    print(f"[GatherTask] Resource gathered successfully!")
                    # Dispatch counter incremented in _handle_formation
                    # Start next cycle from WORLD_MAP_READY
                    break

                if result == GatherResult.QUEUE_FULL:
                    self.last_world_state = GameState.WORLD_MAP_READY
                    return GatherResult.QUEUE_FULL

                if result is not None:
                    # NO_TROOPS_AVAILABLE: recovery already ensured WORLD_MAP_READY
                    if result == GatherResult.NO_TROOPS_AVAILABLE:
                        self.last_world_state = GameState.WORLD_MAP_READY
                    else:
                        self.last_world_state = GameState.WORLD_MAP_READY
                    return result

                # Scan pass completed without finding resource
                print(f"[GatherTask] Scan pass {scan_pass} completed without finding resource")

                # If this was the last scan pass, return RESOURCE_NOT_FOUND
                if (scan_pass >= self.config.max_scan_passes or self._tab_refused) and not self._try_other_resource():
                    if self.config.resource_type in self._locked_resources:
                        self.last_world_state = GameState.WORLD_MAP_READY      # the search is closed already
                        return GatherResult.RESOURCE_NOT_FOUND
                    # Press ESC to close Resource Search
                    self._press_esc()
                    time.sleep(0.5)

                    # Wait for World Map Ready
                    found, state = self._wait_for_state(GameState.WORLD_MAP_READY, timeout=10)
                    if not found:
                        print(f"[GatherTask] Warning: After final ESC, state is {state}")

                    self.last_world_state = state
                    return GatherResult.RESOURCE_NOT_FOUND

        self.last_world_state = GameState.WORLD_MAP_READY
        return GatherResult.RESOURCE_NOT_FOUND
