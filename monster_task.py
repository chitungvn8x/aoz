"""
Monster Task - State machine for monster search (Slice 1).

This module implements the Monster search flow:
WORLD_MAP_READY -> Resource Search -> Monster Report -> MONSTER_SEARCH_BASE
-> set level -> Go -> detect FOUND or decrease level -> retry

Slice 1 scope: search only, no attack/formation/set-out.

Usage:
    task = MonsterTask(adapter, configured_level=8)
    result = task.run()
"""

import cv2
import numpy as np
import pickle
import time
import os
import re
from enum import Enum
from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Tuple, Dict, Any, List

# Reuse GatherFrame from gather_task
from gather_task import GatherFrame, GameState

# Shared formation troop ratio utility
from formation_ratio import (
    calculate_fleet_ratio,
    apply_formation_ratio,
    select_formation_preset,
    save_formation_preset,
    split_evenly,
    TOP_PRESET_COORDS,
)

# Dedicated fleet tracking module
from fleet_tracker import FleetTracker, close_broadcast, count_when_visible, read_march_rows
from gather_share import is_gather_row
from monster_claims import (
    CLAIM_MAX_LEVELS_LOWER, CLAIM_SEARCH_RETRIES, MIN_FRAME_HEIGHT, MONSTER_CLAIMS, read_map_coords, same_monster,
)

# Shared Entry State recovery and ads dismissal module
from entry_recovery import EntryRecovery, EntryState
from rating_popup import find_rating_refuse
from roi_adapter import adapt_box_pixel, get_anchor_for_frame

import monster_screens as screens
from monster_auto import AutoLevel, match_reports
from monster_reports import MonsterReports


class MonsterResult(Enum):
    """Terminal results for the Monster task."""
    SUCCESS = "SUCCESS"
    FOUND = "FOUND"
    MONSTER_NOT_FOUND = "MONSTER_NOT_FOUND"
    NO_TROOPS = "NO_TROOPS"
    TRANSITION_FAILED = "TRANSITION_FAILED"
    TIMEOUT = "TIMEOUT"
    UNKNOWN_STATE = "UNKNOWN_STATE"
    INVALID_LEVEL = "INVALID_LEVEL"
    MAIN_CITY_UNREACHABLE = "MAIN_CITY_UNREACHABLE"
    OUT_OF_MOBILITY = "OUT_OF_MOBILITY"
    TIME_LIMIT = "TIME_LIMIT"            # max_minutes used up; mobility may be left
    QUEUE_FULL = "QUEUE_FULL"
    STOPPED = "STOPPED"
# Longest total wait for a fleet to come home while its countdown is readable,
# and when it is not.
FLEET_WAIT_CEILING_S = 900.0
MAX_LEVEL_DROP = 3
COVERED_MAP_S = 10.0        # map out of sight this long while waiting: a window lies over it
FLEET_WAIT_CEILING_UNREADABLE_S = 300.0
# Other tasks run while every fleet is out, unless one is home sooner than this
# (leaving the World Map and coming back costs about 16 s).
MIN_AWAY_S = 20.0
# Time away when no countdown can be read.
AWAY_UNREADABLE_S = 60.0
# One fleet moves to another level (not open yet, too strong) at most this often.
MAX_LEVEL_CHANGES = 6
# auto_level: longest wait at the end of the task for the last fights to be over.
# Results that are not there yet are read at the start of the next run.
LAST_FIGHTS_WAIT_S = 90.0


class MonsterGameState(Enum):
    """Game states detected by the Monster task."""
    MAIN_CITY = "MAIN_CITY"
    WORLD_MAP_READY = "WORLD_MAP_READY"
    RESOURCE_SEARCH_BASE = "RESOURCE_SEARCH_BASE"
    MONSTER_SEARCH_BASE = "MONSTER_SEARCH_BASE"
    MONSTER_SEARCH_FOUND = "MONSTER_SEARCH_FOUND"
    MONSTER_ATTACK_MENU = "MONSTER_ATTACK_MENU"
    FORMATION_SCREEN = "FORMATION_SCREEN"
    MONSTER_MARCHING = "MONSTER_MARCHING"
    UNKNOWN = "UNKNOWN"
    QUEUE_FULL = "QUEUE_FULL"
    OUT_OF_MOBILITY = "OUT_OF_MOBILITY"


@dataclass
class MonsterConfig:
    """Configuration for the Monster task."""
    configured_level: int = 8  # 1-35
    screenshot_dir: Optional[str] = None
    search_only: bool = False
    march_timeout: float = 600.0
    poll_interval: float = 5.0  # Configurable polling interval for map scanning / fleet tracking (default: 5.0s)
    max_dispatches: int = 1
    fleet_count: Optional[int] = None  # None/1=full troops; 2-10=split ratio 100/N%
    use_preset: bool = True  # Use formation preset when fleet_count is configured
    override_preset: bool = False  # If True, re-save preset ratio on initial dispatch of session
    wait_home_at_end: bool = True  # False: Gather runs later in the script and waits for these fleets itself
    auto_level: bool = False  # True: the level is computed so that every fleet wins; configured_level is the fallback
    ledger: Any = None  # monster_auto.MonsterLedger of the account (auto_level)
    max_minutes: float = 0  # 0 = no limit; time spent on other tasks while fleets are out does not count


@dataclass
class MonsterLoopResult:
    """Result returned by Monster multi-dispatch loop."""
    total_dispatches: int
    terminal_reason: MonsterResult
    # Marches already on the map when the loop started (e.g. gather fleets).
    start_active_fleets: Optional[int] = None


class MonsterTask:
    """
    Monster task - End-to-end happy path consolidation (Slice 5).

    Flow:
    1. Ensure WORLD_MAP_READY (from MAIN_CITY or unknown popup)
    2. Open Resource Search
    3. Select Monster Report
    4. Verify MONSTER_SEARCH_BASE (Auto-Kill landmark)
    5. Set configured_level via direct input
    6. Click Go
    7. Detect FOUND (cyan arrow) at configured_level and retry at same level (never change level)
    8. Click Monster entity -> open Monster Action Card
    9. Click Attack button -> open Formation screen
    10. Verify Formation screen & check NO_TROOPS_AVAILABLE guard
    11. Click Set Out button to dispatch march
    12. Monitor active march until round-trip completes and city recovers
    13. Return MonsterResult.SUCCESS
    """

    auto: Optional[AutoLevel] = None         # decides the level when auto_level is on
    _level_cap: Optional[int] = None         # highest open level, once a card showed "Tìm nhanh"
    _next_level: Optional[int] = None        # search again at this level instead of the current one
    _level_drop = 0                          # levels below _level_cap, when none of that level is nearby
    _card_power: Optional[int] = None

    def __init__(self, adapter, config: MonsterConfig):
        self.adapter = adapter
        self.config = config
        self.screenshot_dir = config.screenshot_dir or "debug/monster"
        os.makedirs(self.screenshot_dir, exist_ok=True)

        # Validate level immediately
        if not (1 <= config.configured_level <= 35):
            raise ValueError(
                f"Invalid configured_level: {config.configured_level}. "
                f"Must be 1-35."
            )

        # Load frames
        self.frames = {}
        frame_names = ["world_map_ready", "resource_search", "main_city_map_menu"]
        for name in frame_names:
            try:
                self.frames[name] = GatherFrame(name)
            except FileNotFoundError as e:
                print(f"[MonsterTask] Warning: Could not load frame {name}: {e}")

        # Load monster-specific frames
        try:
            self.frames["monster_search_base"] = GatherFrame(
                "monster_search_base", pattern_dir="patterns/Monster"
            )
        except FileNotFoundError as e:
            print(f"[MonsterTask] Warning: Could not load monster_search_base: {e}")

        try:
            self.frames["monster_search_found"] = GatherFrame(
                "monster_search_found", pattern_dir="patterns/Monster"
            )
        except FileNotFoundError as e:
            print(f"[MonsterTask] Warning: Could not load monster_search_found: {e}")

        # Load formation frame
        try:
            self.frames["gather_formation"] = GatherFrame("gather_formation")
        except FileNotFoundError as e:
            print(f"[MonsterTask] Warning: Could not load gather_formation frame: {e}")

        # Load no troops frame
        self.no_troops_frame = None
        try:
            self.no_troops_frame = GatherFrame("no_troops_available")
        except FileNotFoundError as e:
            print(f"[MonsterTask] Warning: Could not load no_troops_available frame: {e}")

        # Load queue full frame
        try:
            self.frames["queue_full"] = GatherFrame("queue_full")
        except FileNotFoundError as e:
            print(f"[MonsterTask] Warning: Could not load queue_full frame: {e}")

        # Load force set out frame
        try:
            self.frames["force_setout"] = GatherFrame("force_setout", pattern_dir="patterns/Monster")
        except FileNotFoundError:
            fs_png = os.path.join("patterns", "Monster", "force_setout.png")
            fs_pkl = os.path.join("patterns", "Monster", "force_setout.pickle")
            dst_png = os.path.join("patterns", "Monster", "frame_force_setout.png")
            dst_pkl = os.path.join("patterns", "Monster", "frame_force_setout.pickle")
            if os.path.exists(fs_png) and os.path.exists(fs_pkl):
                import shutil
                if not os.path.exists(dst_png):
                    shutil.copyfile(fs_png, dst_png)
                if not os.path.exists(dst_pkl):
                    shutil.copyfile(fs_pkl, dst_pkl)
                try:
                    self.frames["force_setout"] = GatherFrame("force_setout", pattern_dir="patterns/Monster")
                except Exception as ex:
                    print(f"[MonsterTask] Warning: Could not load force_setout frame: {ex}")
            else:
                print("[MonsterTask] Warning: Could not load force_setout frame")

        self._verbose = getattr(config, 'verbose', False)
        self._in_search = False
        self._in_run_loop = False
        self._session_level_set: Optional[int] = None
        if config.auto_level:
            self.auto = AutoLevel(config.ledger, config.configured_level)
        self._share: Dict[int, Optional[int]] = {}   # fleets left -> percent that fitted
        self._fair_troops: Optional[float] = None    # troops of one fleet when all fleets are equal
        import roi_adapter as _roi_adapter
        self.roi_adapter = _roi_adapter

        # Load toast banner template (for out of mobility detection)
        self.toast_template = None
        toast_path = os.path.join("patterns", "Monster", "toast_exact.png")
        if not os.path.exists(toast_path):
            toast_path = os.path.join("patterns", "Monster", "toast_not_enough_mobility.png")
        if os.path.exists(toast_path):
            self.toast_template = cv2.imread(toast_path)
            if self.toast_template is not None and self._verbose:
                print(f"[MonsterTask] Loaded toast template: {self.toast_template.shape[1]}x{self.toast_template.shape[0]}")

        # Load wheel icon templates (EN and VN)
        self.wheel_templates = []
        for w_name in ["wheel_icon_exact.png", "wheel_icon_vn.png", "mobility_wheel_icon.png"]:
            w_path = os.path.join("patterns", "Monster", w_name)
            if os.path.exists(w_path):
                tmpl = cv2.imread(w_path)
                if tmpl is not None:
                    self.wheel_templates.append(tmpl)
                    if self._verbose:
                        print(f"[MonsterTask] Loaded wheel template ({w_name}): {tmpl.shape[1]}x{tmpl.shape[0]}")
        self.wheel_template = self.wheel_templates[0] if self.wheel_templates else None

        # Attack button template path and templates list (EN and VN)
        self.attack_button_path = os.path.join("patterns", "Monster", "monster_attack_button.png")
        self.attack_button_templates = []
        for atk_name in ["monster_attack_button.png", "monster_attack_button_vn.png"]:
            atk_path = os.path.join("patterns", "Monster", atk_name)
            if os.path.exists(atk_path):
                tmpl = cv2.imread(atk_path)
                if tmpl is not None:
                    self.attack_button_templates.append(tmpl)
                    if self._verbose:
                        print(f"[MonsterTask] Loaded attack button template ({atk_name}): {tmpl.shape[1]}x{tmpl.shape[0]}")

        # Load set_out_button_vn template for Vietnamese formation screen detection
        self.set_out_button_vn = None
        set_out_vn_path = os.path.join("patterns", "Monster", "set_out_button_vn.png")
        if os.path.exists(set_out_vn_path):
            self.set_out_button_vn = cv2.imread(set_out_vn_path)
            if self.set_out_button_vn is not None and self._verbose:
                print(f"[MonsterTask] Loaded set_out_button_vn template: {self.set_out_button_vn.shape[1]}x{self.set_out_button_vn.shape[0]}")
        self.set_out_vn_template = self.set_out_button_vn

        # Load castle for composite WORLD_MAP_READY
        try:
            self.castle_frame = GatherFrame("world_map_castle")
        except FileNotFoundError as e:
            print(f"[MonsterTask] Warning: Could not load castle frame: {e}")

        # Load btn_level_decrease landmark and template (prefer Monster-specific)
        self.btn_level_decrease_frame = None
        self.btn_level_decrease_template = None
        for dec_dir, dec_file in [("patterns/Monster", "btn_monster_level_decrease.png"), ("patterns/Gather", "btn_level_decrease.png")]:
            dec_path = os.path.join(dec_dir, dec_file)
            if os.path.exists(dec_path):
                self.btn_level_decrease_template = cv2.imread(dec_path)
                if self.btn_level_decrease_template is not None:
                    break

        # Load btn_level_increase landmark and template (prefer Monster-specific)
        self.btn_level_increase_frame = None
        self.btn_level_increase_template = None
        for inc_dir, inc_file in [("patterns/Monster", "btn_monster_level_increase.png"), ("patterns/Gather", "btn_level_increase.png")]:
            inc_path = os.path.join(inc_dir, inc_file)
            if os.path.exists(inc_path):
                self.btn_level_increase_template = cv2.imread(inc_path)
                if self.btn_level_increase_template is not None:
                    break

        # Load numeric keyboard OK button template
        self.numeric_keyboard_ok_template = None
        for kb_dir in ["patterns/Monster", "patterns/Gather"]:
            kb_path = os.path.join(kb_dir, "numeric_keyboard_ok.png")
            if os.path.exists(kb_path):
                self.numeric_keyboard_ok_template = cv2.imread(kb_path)
                if self.numeric_keyboard_ok_template is not None:
                    break

        # State tracking
        self.configured_level = config.configured_level
        self.current_level = config.configured_level
        self.search_level = config.configured_level
        self.found_level = None
        self.attacked_level = None
        self.screenshot_count = 0
        self.last_world_state = None

        # Load Monster Report templates for dynamic visual localization (EN and VN)
        self.mr_templates = []
        for mr_name in ["monster_report_icon.png", "monster_report_icon_vn.png"]:
            mr_path = os.path.join("patterns", "Monster", mr_name)
            if os.path.exists(mr_path):
                tmpl = cv2.imread(mr_path)
                if tmpl is not None:
                    self.mr_templates.append(tmpl)
                    if self._verbose:
                        print(f"[MonsterTask] Loaded Monster Report template ({mr_name}): {tmpl.shape[1]}x{tmpl.shape[0]}")
        self.mr_template = self.mr_templates[0] if self.mr_templates else None

        # Load arrow templates (EN from monster_search_found and VN from arrow_found_vn.png)
        self.arrow_templates = []
        if "monster_search_found" in self.frames and getattr(self.frames["monster_search_found"], "ref_pattern", None) is not None:
            self.arrow_templates.append(self.frames["monster_search_found"].ref_pattern)
        arrow_vn_path = os.path.join("patterns", "Monster", "arrow_found_vn.png")
        if os.path.exists(arrow_vn_path):
            arrow_vn_tmpl = cv2.imread(arrow_vn_path)
            if arrow_vn_tmpl is not None:
                self.arrow_templates.append(arrow_vn_tmpl)
                if self._verbose:
                    print(f"[MonsterTask] Loaded arrow_found_vn template: {arrow_vn_tmpl.shape[1]}x{arrow_vn_tmpl.shape[0]}")

        # Icon row region (y1%, x1%, y2%, x2%) - where resource/Monster Report icons live
        self.icon_row_region = (0.75, 0.0, 0.88, 1.0)  # y1%, x1%, y2%, x2%
        self.mr_match_threshold = 0.22
        self.max_swipes = 2

        # Load search panel Tiep tuc template for Vietnamese client (click action only)
        self.tiep_tuc_template = None
        tt_path = os.path.join("patterns", "Monster", "button_tiep_tuc_vn.png")
        if os.path.exists(tt_path):
            self.tiep_tuc_template = cv2.imread(tt_path)

        # Vietnamese "queue full" popup: first text line
        # "Tất cả đạo quân xuất chinh đã đạt giới hạn." (the legacy
        # frame_queue_full template is the English client's wording only).
        self.queue_full_vn_template = None
        qf_vn_path = os.path.join("patterns", "Monster", "queue_full_popup_vn.png")
        if os.path.exists(qf_vn_path):
            self.queue_full_vn_template = cv2.imread(qf_vn_path)

        # Load canonical bilingual VN resource search frame (patterns/Gather/frame_resource_search_vn.png)
        self.resource_search_vn = None
        vn_search_path = os.path.join("patterns", "Gather", "frame_resource_search_vn.png")
        if os.path.exists(vn_search_path):
            self.resource_search_vn = cv2.imread(vn_search_path)

        # Load Auto Kill landmark template to distinguish Monster Search vs Resource Search
        self.auto_kill_skull_template = None
        skull_path = os.path.join("patterns", "Monster", "landmark_auto_kill_skull.png")
        if os.path.exists(skull_path):
            self.auto_kill_skull_template = cv2.imread(skull_path)
            if self.auto_kill_skull_template is not None and self._verbose:
                print(f"[MonsterTask] Loaded Auto Kill landmark: {self.auto_kill_skull_template.shape[1]}x{self.auto_kill_skull_template.shape[0]}")

        # Load Force Set Out button templates (Vietnamese & English for low battle power warning)
        self.force_set_out_templates = []
        for btn_name in ["btn_force_set_out_vn.png", "btn_force_set_out_en.png"]:
            btn_path = os.path.join("patterns", "Monster", btn_name)
            if os.path.exists(btn_path):
                tmpl = cv2.imread(btn_path)
                if tmpl is not None:
                    self.force_set_out_templates.append(tmpl)
                    if self._verbose:
                        print(f"[MonsterTask] Loaded force set out template ({btn_name}): {tmpl.shape[1]}x{tmpl.shape[0]}")

        # Track whether presets have already been overridden/saved in this session
        self._saved_presets = set()
        self._preset_saved_this_session = False
        # Formation plan: fleets sendable on the first dispatch of the run
        # (fleet_count minus marches already on the map) and 1-based number
        # of the dispatch being prepared. Set by run_loop.
        self._dispatch_plan_size = None
        self.current_dispatch_number = None

    def _recent_screenshot(self, max_age: float = 0.3):
        """The last screenshot when it was taken just now, else a new one.

        Consecutive checks of the same screen otherwise cost 1-4 s each. Every
        tap is followed by at least 0.3 s of waiting, so no frame from before a
        tap is ever returned; ESC and Go drop the frame explicitly.
        """
        frame, taken = getattr(self, "_last_frame", None) or (None, 0.0)
        if frame is not None and time.monotonic() - taken <= max_age:
            return frame
        return self._capture_screenshot()

    def _capture_screenshot(self):
        """Capture and convert screenshot from RGB to BGR."""
        screenshot = self.adapter.capture_game_area()
        self._last_frame = (screenshot, time.monotonic())
        self.screenshot_count += 1

        # Save debug screenshot
        if self.screenshot_dir and screenshot is not None and getattr(screenshot, 'size', 0) > 0:
            try:
                os.makedirs(self.screenshot_dir, exist_ok=True)
                filename = f"monster_{self.screenshot_count:04d}.png"
                filepath = os.path.join(self.screenshot_dir, filename)
                cv2.imwrite(filepath, screenshot)
            except Exception:
                pass

        return screenshot

    def _detect_msf_multimatch(self, screenshot, threshold=0.10,
                                cyan_thresh=0.10, y_min=140, y_max=420,
                                x_min=70, x_max=330):
        """Detect MONSTER_SEARCH_FOUND using full-image multi-match + cyan/yellow ratio.

        Instead of ROI-based matching (which produces false positives from blue
        buildings), this scans the full image for ALL template matches below
        threshold, then verifies each match location contains sufficient bright
        cyan (EN) or yellow (VN) pixels (the arrow's signature color).

        Returns:
            (detected, score) tuple matching GatherFrame.detect() interface.
        """
        templates = getattr(self, "arrow_templates", [])
        if not templates:
            frame = self.frames.get("monster_search_found")
            if frame is not None and getattr(frame, "ref_pattern", None) is not None:
                templates = [frame.ref_pattern]

        if not templates:
            return False, 1.0

        h, w = screenshot.shape[:2]
        hsv = cv2.cvtColor(screenshot, cv2.COLOR_BGR2HSV)

        best_score = 1.0
        found = False

        delta_c = (h // 2 - 326) if h != 652 else 0
        eff_ymin = y_min + delta_c
        eff_ymax = y_max + delta_c

        for template in templates:
            th, tw = template.shape[:2]
            try:
                result = cv2.matchTemplate(screenshot, template, cv2.TM_SQDIFF_NORMED)
            except Exception:
                continue

            locations = np.where(result <= threshold)

            for y, x in zip(locations[0], locations[1]):
                score = float(result[y, x])
                match_cx = x + tw // 2
                match_cy = y + th // 2

                if match_cy < eff_ymin or match_cy > eff_ymax:
                    continue
                if match_cx < x_min or match_cx > x_max:
                    continue

                y1s = max(0, y)
                y2s = min(h, y + th)
                x1s = max(0, x)
                x2s = min(w, x + tw)
                patch_hsv = hsv[y1s:y2s, x1s:x2s]
                patch_pixels = patch_hsv.shape[0] * patch_hsv.shape[1]
                if patch_pixels == 0:
                    continue

                cyan_mask = cv2.inRange(
                    patch_hsv, np.array([88, 100, 200]), np.array([100, 255, 255])
                )
                yellow_mask = cv2.inRange(
                    patch_hsv, np.array([5, 80, 200]), np.array([35, 255, 255])
                )
                arrow_pixels = cv2.countNonZero(cyan_mask) + cv2.countNonZero(yellow_mask)
                color_ratio = arrow_pixels / patch_pixels

                if color_ratio > cyan_thresh and score < best_score:
                    best_score = score
                    found = True

        return found, best_score if found else 1.0

    def _detect_state(self, screenshot):
        """Detect current game state using priority chain."""
        h, w = screenshot.shape[:2]

        # 1. Formation screen
        form_detected, form_score, _ = self._detect_formation_screen(screenshot)
        if form_detected:
            return MonsterGameState.FORMATION_SCREEN, form_score

        # 2. Monster Attack button (Action Card)
        atk_matched, atk_score, _ = self._detect_monster_attack_button(screenshot)
        if atk_matched:
            return MonsterGameState.MONSTER_ATTACK_MENU, atk_score

        # 3. Canonical Search Panel Detection (MONSTER_SEARCH_BASE vs RESOURCE_SEARCH_BASE)
        # Chỉ kiểm tra khi bảng tìm kiếm thực sự mở (radar đã bị che khuất).
        # Tuyệt đối KHÔNG sử dụng button_tiep_tuc_vn làm state detector.
        panel_open = False
        panel_score = 1.0

        if "monster_search_base" in self.frames:
            detected, score = self.frames["monster_search_base"].detect(
                screenshot, adapter=self.adapter
            )
            if detected:
                panel_open = True
                panel_score = score

        if not panel_open and "resource_search" in self.frames:
            detected, score = self.frames["resource_search"].detect(
                screenshot, adapter=self.adapter
            )
            if detected:
                panel_open = True
                panel_score = score
            elif getattr(self, "resource_search_vn", None) is not None:
                # Bilingual VN client search panel check inside ref_box of resource_search.pickle
                ref_box = self.frames["resource_search"].ref_box
                try:
                    from roi_adapter import adapt_box_pixel, get_anchor_for_frame
                    anchor = get_anchor_for_frame("resource_search", ref_box)
                    (ref_x1, ref_y1), (ref_x2, ref_y2) = adapt_box_pixel(ref_box, w, h, anchor=anchor)
                    ref_y1 = max(0, ref_y1 - 10)
                    ref_y2 = min(h, ref_y2 + 10)
                    ref_x1 = max(0, ref_x1 - 10)
                    ref_x2 = min(w, ref_x2 + 10)
                except Exception:
                    ref_x1 = max(0, int(ref_box[0][0] * w))
                    ref_y1 = max(0, int(ref_box[0][1] * h))
                    ref_x2 = min(w, int(ref_box[1][0] * w))
                    ref_y2 = min(h, int(ref_box[1][1] * h))
                ref_region = screenshot[ref_y1:ref_y2, ref_x1:ref_x2]
                if ref_region.size > 0 and ref_region.shape[0] >= self.resource_search_vn.shape[0] and ref_region.shape[1] >= self.resource_search_vn.shape[1]:
                    res = cv2.matchTemplate(ref_region, self.resource_search_vn, cv2.TM_SQDIFF_NORMED)
                    min_val = float(res.min())
                    if min_val <= 0.15:
                        panel_open = True
                        panel_score = min_val

        if panel_open:
            # Phân biệt tab Quái (MONSTER_SEARCH_BASE) vs tab Tài nguyên (RESOURCE_SEARCH_BASE)
            # bằng landmark Auto-Kill skull ở góc trái dưới và viền vàng trên icon Báo Cáo Quái Vật
            if self._is_monster_tab_active(screenshot):
                return MonsterGameState.MONSTER_SEARCH_BASE, panel_score
            else:
                return MonsterGameState.RESOURCE_SEARCH_BASE, panel_score

        # 4. Canonical Entry State Verification (WORLD_MAP_READY / MAIN_CITY)
        # Ưu tiên xác minh bằng EntryRecovery và các frame chuẩn (frame_world_map_ready, world_map_castle, main_city_map_menu)
        try:
            from entry_recovery import EntryRecovery, EntryState
            rec_st, rec_sc = EntryRecovery().detect_state(screenshot)
            if rec_st == EntryState.WORLD_MAP_READY:
                return MonsterGameState.WORLD_MAP_READY, rec_sc
            if rec_st == EntryState.MAIN_CITY:
                return MonsterGameState.MAIN_CITY, rec_sc
        except Exception:
            pass

        radar_detected = False
        castle_detected = False
        radar_score = 1.0
        castle_score = 1.0

        if "world_map_ready" in self.frames:
            radar_detected, radar_score = self.frames["world_map_ready"].detect(
                screenshot, threshold=0.08, adapter=self.adapter
            )

        if self.castle_frame:
            castle_detected, castle_score = self.castle_frame.detect(
                screenshot, adapter=self.adapter
            )

        if radar_detected and castle_detected:
            return MonsterGameState.WORLD_MAP_READY, min(radar_score, castle_score)

        if "main_city_map_menu" in self.frames:
            detected, score = self.frames["main_city_map_menu"].detect(screenshot, threshold=0.13)
            if detected:
                return MonsterGameState.MAIN_CITY, score

        if radar_detected:
            return MonsterGameState.WORLD_MAP_READY, radar_score

        # 5. MONSTER_SEARCH_FOUND (cyan/yellow arrow trên map - CHỈ KHI ĐANG TRONG QUÁ TRÌNH TÌM KIẾM QUÁI)
        if getattr(self, "_in_search", False):
            if "monster_search_found" in self.frames or getattr(self, "arrow_templates", None):
                detected, score = self._detect_msf_multimatch(screenshot)
                if detected:
                    return MonsterGameState.MONSTER_SEARCH_FOUND, score

        return MonsterGameState.UNKNOWN, 1.0

    def _wait_for_state(self, target_state, timeout=10.0, interval=0.3):
        """Wait for a specific state with polling."""
        start_time = time.time()
        while time.time() - start_time < timeout:
            screenshot = self._capture_screenshot()
            state, score = self._detect_state(screenshot)
            if state == target_state:
                return True, state
            time.sleep(interval)
        return False, state

    def _press_esc(self):
        """Press Escape key."""
        self._last_frame = None
        self.adapter.send_key("{ESC}")
        time.sleep(0.5)

    def _ensure_world_map(self):
        """Ensure we're on World Map Ready using EntryRecovery, dismissing any ads/banners."""
        recovery = EntryRecovery(
            adapter=self.adapter,
            capture_fn=self._capture_screenshot,
            sleep_fn=time.sleep,
        )
        # Step 0: Check current state first
        screenshot = self._recent_screenshot()
        if recovery.handle_alliance_guide(screenshot):
            self._last_frame = None
            screenshot = self._capture_screenshot()
        state, score = self._detect_state(screenshot)

        if state == MonsterGameState.WORLD_MAP_READY:
            return True, state
        print(f"[MonsterTask] _ensure_world_map: current state={state.value} (score={score:.3f}); recovering to WORLD_MAP_READY")

        if state in (MonsterGameState.MONSTER_SEARCH_FOUND, MonsterGameState.MONSTER_ATTACK_MENU):
            # Already on World Map with a monster targeted. Press ESC to deselect.
            self._press_esc()
            time.sleep(0.8)
            screenshot = self._capture_screenshot()
            state, score = self._detect_state(screenshot)
            if state in (MonsterGameState.WORLD_MAP_READY, MonsterGameState.MONSTER_SEARCH_FOUND):
                return True, MonsterGameState.WORLD_MAP_READY
            if state == MonsterGameState.MAIN_CITY:
                if "main_city_map_menu" in self.frames and self.frames["main_city_map_menu"] is not None:
                    self.frames["main_city_map_menu"].click_box("click", self.adapter, screenshot)
                else:
                    recovery.ensure_entry_state(EntryState.WORLD_MAP_READY, max_attempts=3, allow_esc=True)
                time.sleep(2.5)
                found, state = self._wait_for_state(MonsterGameState.WORLD_MAP_READY, timeout=8.0)
                return found, state
            if state != MonsterGameState.WORLD_MAP_READY:
                success, _ = recovery.ensure_entry_state(
                    EntryState.WORLD_MAP_READY, max_attempts=3, allow_esc=True
                )
                screenshot = self._capture_screenshot()
                state, score = self._detect_state(screenshot)
                if success or state == MonsterGameState.WORLD_MAP_READY:
                    return True, MonsterGameState.WORLD_MAP_READY
                if state == MonsterGameState.MAIN_CITY:
                    if "main_city_map_menu" in self.frames and self.frames["main_city_map_menu"] is not None:
                        self.frames["main_city_map_menu"].click_box("click", self.adapter, screenshot)
                    time.sleep(2.5)
                    return self._wait_for_state(MonsterGameState.WORLD_MAP_READY, timeout=8.0)

        if state == MonsterGameState.MAIN_CITY:
            if "main_city_map_menu" in self.frames and self.frames["main_city_map_menu"] is not None:
                self.frames["main_city_map_menu"].click_box("click", self.adapter, screenshot)
            else:
                recovery.ensure_entry_state(EntryState.WORLD_MAP_READY, max_attempts=3, allow_esc=True)
            time.sleep(2.5)
            found, state = self._wait_for_state(MonsterGameState.WORLD_MAP_READY, timeout=8.0)
            return found, state

        if state == MonsterGameState.UNKNOWN:
            if recovery.handle_exit_game_modal(screenshot):
                screenshot = self._capture_screenshot()
                state, score = self._detect_state(screenshot)
            if state == MonsterGameState.UNKNOWN:
                self._press_esc()
                time.sleep(1.0)
                screenshot = self._capture_screenshot()
                recovery.handle_exit_game_modal(screenshot)
                screenshot = self._capture_screenshot()
                state, score = self._detect_state(screenshot)
                if state == MonsterGameState.WORLD_MAP_READY:
                    return True, state
            if state == MonsterGameState.UNKNOWN:
                recovery.dismiss_all_popups(max_attempts=4, try_esc_on_unknown=True)
                screenshot = self._capture_screenshot()
                state, score = self._detect_state(screenshot)
                if state == MonsterGameState.WORLD_MAP_READY:
                    return True, state
            if state == MonsterGameState.MAIN_CITY:
                if "main_city_map_menu" in self.frames and self.frames["main_city_map_menu"] is not None:
                    self.frames["main_city_map_menu"].click_box("click", self.adapter, screenshot)
                else:
                    recovery.ensure_entry_state(EntryState.WORLD_MAP_READY, max_attempts=3, allow_esc=True)
                time.sleep(2.5)
                found, state = self._wait_for_state(MonsterGameState.WORLD_MAP_READY, timeout=8.0)
                return found, state

        if state in (MonsterGameState.MONSTER_SEARCH_BASE, MonsterGameState.RESOURCE_SEARCH_BASE):
            # Tap neutral map area or press ESC on search panel only
            self._press_esc()
            time.sleep(1.0)
            screenshot = self._capture_screenshot()
            state, score = self._detect_state(screenshot)
            if state in (MonsterGameState.WORLD_MAP_READY, MonsterGameState.MONSTER_SEARCH_FOUND):
                return True, MonsterGameState.WORLD_MAP_READY

        success, _ = recovery.ensure_entry_state(EntryState.WORLD_MAP_READY, max_attempts=4, allow_esc=False)
        screenshot = self._capture_screenshot()
        state, score = self._detect_state(screenshot)
        if success or state in (MonsterGameState.WORLD_MAP_READY, MonsterGameState.MONSTER_SEARCH_FOUND):
            return True, MonsterGameState.WORLD_MAP_READY

        return False, state

    def _uncover_map(self, screenshot: np.ndarray, covered_s: float) -> None:
        """Bring the World Map back when a window opens over it while waiting for a fleet.

        2027-01-01: the "first kill of a 7 zombie" window asks to rate the game and stayed
        open for the whole 10 minute wait, six times on Farm_Phone_05.
        """
        known = find_rating_refuse(screenshot) is not None
        if not known and covered_s < COVERED_MAP_S:
            return
        print(f"[MonsterLoop] Map covered for {covered_s:.0f}s while waiting for a fleet -> bringing it back.")
        if not known:
            try:
                from aoz_desktop.core.debug_frames import save_debug_frame
                save_debug_frame(screenshot, "", "monster_task", "map_covered")
            except ImportError:
                pass
        self._last_frame = None
        if not self._ensure_world_map()[0]:
            self._press_esc()

    def _detect_out_of_mobility(self, screenshot: np.ndarray) -> Tuple[bool, str]:
        """Detect mobility exhaustion from a toast or the formation header counter."""
        if self.toast_template is not None:
            roi_toast = screenshot[130:270, 120:280]
            if (roi_toast.shape[0] >= self.toast_template.shape[0] and
                    roi_toast.shape[1] >= self.toast_template.shape[1]):
                res = cv2.matchTemplate(roi_toast, self.toast_template, cv2.TM_SQDIFF_NORMED)
                if cv2.minMaxLoc(res)[0] <= 0.15:
                    return True, "toast"

        from roi_adapter import AnchorType
        h, w = screenshot.shape[:2]
        wheel_box = self.roi_adapter.adapt_box_pixel(((205 / 400, 52 / 652), (275 / 400, 102 / 652)), w, h, anchor=AnchorType.TOP)
        (wx1, wy1), (wx2, wy2) = wheel_box
        roi_wheel = screenshot[max(0, wy1):min(h, wy2), max(0, wx1):min(w, wx2)]
        wheel_match = None
        if roi_wheel.size:
            templates = list(getattr(self, "wheel_templates", []))
            fallback_template = getattr(self, "wheel_template", None)
            if fallback_template is not None and all(t is not fallback_template for t in templates):
                templates.append(fallback_template)
            for template in templates:
                th, tw = template.shape[:2]
                if roi_wheel.shape[0] < th or roi_wheel.shape[1] < tw:
                    continue
                match = cv2.matchTemplate(roi_wheel, template, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(match)
                if min_val <= 0.30:
                    wheel_match = (wx1 + min_loc[0], wy1 + min_loc[1],
                                   wx1 + min_loc[0] + tw, wy1 + min_loc[1] + th)
                    break

        if wheel_match is None:
            ((hx1, hy1), (hx2, hy2)) = self.roi_adapter.adapt_box_pixel(
                ((245 / 400, 56 / 652), (340 / 400, 98 / 652)), w, h, anchor=AnchorType.TOP)
        else:
            _, wheel_y1, wheel_x2, wheel_y2 = wheel_match
            hx1, hx2 = max(0, wheel_x2 - 2), min(w, wheel_x2 + 80)
            hy1, hy2 = max(0, wheel_y1 - 6), min(h, wheel_y2 + 6)
        roi_header = screenshot[max(0, hy1):min(h, hy2), max(0, hx1):min(w, hx2)]
        if roi_header.size == 0:
            return False, "not_detected"

        # EasyOCR is optional and lazily cached because reader initialization is expensive.
        try:
            reader = getattr(self, "_mobility_ocr_reader", None)
            if reader is None:
                from gather_scheduler import get_easyocr_reader
                reader = get_easyocr_reader()
                if reader is None:
                    raise ImportError("EasyOCR is not available")
                self._mobility_ocr_reader = reader
            gray = cv2.cvtColor(roi_header, cv2.COLOR_BGR2GRAY)
            red = roi_header[:, :, 2]
            max_channel = np.max(roi_header, axis=2).astype(np.uint8)
            gray3x = cv2.resize(gray, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
            red3x = cv2.resize(red, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
            max_ch3x = cv2.resize(max_channel, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
            candidates = [gray3x, red3x, max_ch3x]
            _, max_otsu = cv2.threshold(max_ch3x, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            candidates.append(max_otsu)
            match = None
            for candidate in candidates:
                lines = reader.readtext(candidate, allowlist="0123456789/", detail=0)
                # A broadcast fading over the counter gives pieces like "18", "10/62": joined they
                # say 1810/62. A piece holding the whole counter counts before the joined text.
                for text in (*map(str, lines), "".join(map(str, lines))):
                    match = re.search(r"(\d+)\s*/\s*(\d+)", text)
                    if match and int(match.group(1)) <= 100:
                        break
                    match = None
                if match:
                    break
        except (ImportError, ModuleNotFoundError):
            lines = None
        except Exception as exc:
            # Initialization/import failures mean OCR is unavailable; OCR read errors are not
            # interpreted as exhaustion.
            if getattr(self, "_mobility_ocr_reader", None) is None:
                lines = None
            else:
                return False, "not_detected"

        if lines is None:
            match = None
        if match:
            cost, remaining = int(match.group(1)), int(match.group(2))
            if remaining < 10 or (cost > 0 and remaining < cost):
                return True, "mobility_under_10"
            return False, "ok"
        return False, "not_detected"

    def _detect_queue_full(self, screenshot: np.ndarray) -> bool:
        """Detect the Queue Full popup (English GatherFrame or Vietnamese text line)."""
        if screenshot is None:
            return False
        if "queue_full" in self.frames and self.frames["queue_full"] is not None:
            detected, _ = self.frames["queue_full"].detect(screenshot)
            if detected:
                return True
        return self._detect_queue_full_vn(screenshot)

    def _detect_queue_full_vn(self, screenshot: np.ndarray, threshold: float = 0.2) -> bool:
        """Search the popup's first VN text line in the central band.

        Position-independent (popup is centred, screen heights differ per
        device) and multi-scale to tolerate the popup's open animation.
        Live Note10+ frames: popup <= 0.11, non-popup >= 0.33.
        """
        tmpl = self.queue_full_vn_template
        if tmpl is None:
            return False
        h = screenshot.shape[0]
        band = screenshot[int(h * 0.30):int(h * 0.65)]
        best = 1.0
        for scale in (1.0, 0.95, 0.9, 1.05):
            t = tmpl if scale == 1.0 else cv2.resize(tmpl, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
            if band.shape[0] < t.shape[0] or band.shape[1] < t.shape[1]:
                continue
            score = cv2.minMaxLoc(cv2.matchTemplate(band, t, cv2.TM_SQDIFF_NORMED))[0]
            best = min(best, score)
            if best < threshold:
                print(f"[MonsterTask] QUEUE_FULL popup (VN) detected (score={best:.4f}, scale={scale})")
                return True
        return False

    def _handle_queue_full(self) -> MonsterResult:
        """Handle Queue Full dialog by pressing ESC and recovering to WORLD_MAP_READY."""
        print("[MonsterTask] Handling QUEUE_FULL: pressing ESC")
        self._press_esc()
        recovered, state = self._wait_for_state(MonsterGameState.WORLD_MAP_READY, timeout=5.0)
        if not recovered:
            print("[MonsterTask] Not recovered to WORLD_MAP_READY after ESC. Retrying ESC and recovering to map.")
            self._press_esc()
            time.sleep(0.5)
            recovered, state = self._wait_for_state(MonsterGameState.WORLD_MAP_READY, timeout=5.0)
            if not recovered:
                self._ensure_world_map()
        return MonsterResult.QUEUE_FULL

    def _open_resource_search(self):
        """Open Resource Search from World Map Ready.

        Returns (found, state) where state is either:
        - RESOURCE_SEARCH_BASE: generic Resource Search active
        - MONSTER_SEARCH_BASE: Monster Report already active (remembered tab)
        """
        screenshot = self._recent_screenshot()
        state, score = self._detect_state(screenshot)

        if state in (MonsterGameState.MONSTER_SEARCH_BASE,
                     MonsterGameState.RESOURCE_SEARCH_BASE):
            return True, state

        if state != MonsterGameState.WORLD_MAP_READY:
            return False, state

        radar_frame = self.frames.get("world_map_ready")
        radar_threshold = 0.35
        radar_score = 1.0
        radar_roi = None
        radar_center = None
        match_error = None

        # Prefer the visual landmark over the static pickle click box.  The
        # adapter expands/adapts this search ROI for each device profile.
        if radar_frame is not None:
            try:
                pattern = getattr(radar_frame, "ref_pattern", None)
                ref_box = getattr(radar_frame, "ref_box", None)
                if pattern is None or ref_box is None:
                    raise ValueError("world_map_ready template or ref_box is missing")

                h, w = screenshot.shape[:2]
                from device_adapter import DeviceAdapter
                ui = (self.adapter if hasattr(self.adapter, "ui_box")
                      else DeviceAdapter)
                (rx1, ry1), (rx2, ry2) = ui.ui_box(
                    "world_map_ready", ref_box, (w, h), search=True
                )
                rx1, ry1 = max(0, rx1), max(0, ry1)
                rx2, ry2 = min(w, rx2), min(h, ry2)
                radar_roi = ((rx1, ry1), (rx2, ry2))
                roi = screenshot[ry1:ry2, rx1:rx2]
                ph, pw = pattern.shape[:2]
                if roi.shape[0] < ph or roi.shape[1] < pw:
                    raise ValueError(
                        f"radar ROI {roi.shape[:2]} is smaller than template {(ph, pw)}"
                    )

                result = cv2.matchTemplate(
                    roi, pattern, cv2.TM_SQDIFF_NORMED
                )
                radar_score, _, min_loc, _ = cv2.minMaxLoc(result)
                radar_score = float(radar_score)
                if radar_score <= radar_threshold:
                    cx = rx1 + min_loc[0] + pw // 2
                    cy = ry1 + min_loc[1] + ph // 2
                    radar_center = (int(cx), int(cy))
                    self.adapter.click(*radar_center)
                else:
                    radar_frame.click_box("click", self.adapter, screenshot)
            except Exception as exc:
                match_error = str(exc)
                try:
                    radar_frame.click_box("click", self.adapter, screenshot)
                except Exception as fallback_exc:
                    match_error = f"{match_error}; fallback failed: {fallback_exc}"
        else:
            match_error = "world_map_ready frame is missing"

        self._last_radar_click_diagnostic = {
            "score": radar_score,
            "threshold": radar_threshold,
            "roi": radar_roi,
            "center": radar_center,
            "error": match_error,
        }

        def wait_for_search_panel(timeout):
            """Verify the panel before permitting any downstream selection."""
            nonlocal state, score
            time.sleep(0.5)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                current = self._capture_screenshot()
                state, score = self._detect_state(current)
                if state in (MonsterGameState.RESOURCE_SEARCH_BASE,
                             MonsterGameState.MONSTER_SEARCH_BASE):
                    return True
                time.sleep(0.3)
            return False

        if wait_for_search_panel(4.0):
            return True, state

        # One bounded retry is allowed only at a center confirmed visually in
        # the original screenshot.  Never turn an unverified fallback into
        # repeated blind clicks.
        if radar_center is not None:
            self.adapter.click(*radar_center)
            if wait_for_search_panel(3.0):
                return True, state

        diagnostic = (
            "[MonsterTask] Radar click failed closed: search panel not verified; "
            f"score={radar_score:.6f}, threshold={radar_threshold:.2f}, "
            f"roi={radar_roi}, center={radar_center}, error={match_error}"
        )
        print(diagnostic)
        try:
            log_dir = getattr(self, "screenshot_dir", None)
            if log_dir:
                os.makedirs(log_dir, exist_ok=True)
                with open(os.path.join(log_dir, "radar_click_failures.log"),
                          "a", encoding="utf-8") as log_file:
                    log_file.write(
                        f"{datetime.now().isoformat(timespec='seconds')} {diagnostic}\n"
                    )
        except OSError as exc:
            print(f"[MonsterTask] Could not save radar diagnostic: {exc}")
        return False, state

    def _locate_monster_report(self, screenshot):
        """Locate Monster Report icon in the icon row using template matching.

        Returns: (found, score, center_x, center_y) or (False, 1.0, 0, 0)
        """
        templates = []
        if getattr(self, "mr_templates", None):
            templates = [t for t in self.mr_templates if t is not None]
        if getattr(self, "mr_template", None) is not None:
            if not any(t is self.mr_template for t in templates):
                templates.insert(0, self.mr_template)

        if not templates or (self.mr_template is None and not getattr(self, "mr_templates", None)):
            return False, 1.0, 0, 0

        h, w = screenshot.shape[:2]

        # Extract icon row region (y1%, x1%, y2%, x2%)
        iy1 = int(self.icon_row_region[0] * h)
        ix1 = int(self.icon_row_region[1] * w)
        iy2 = int(self.icon_row_region[2] * h)
        ix2 = int(self.icon_row_region[3] * w)
        icon_row = screenshot[iy1:iy2, ix1:ix2]

        if icon_row.size == 0:
            return False, 1.0, 0, 0

        rh, rw = icon_row.shape[:2]
        best_score = 1.0
        best_cx, best_cy = 0, 0

        for tmpl in templates:
            th, tw = tmpl.shape[:2]
            if th > rh or tw > rw:
                continue

            result = cv2.matchTemplate(icon_row, tmpl, cv2.TM_SQDIFF_NORMED)
            min_score = float(result.min())
            if min_score < best_score:
                min_loc = np.unravel_index(result.argmin(), result.shape)
                best_score = min_score
                best_cx = int(min_loc[1] + ix1 + tw // 2)
                best_cy = int(min_loc[0] + iy1 + th // 2)

        mr_th = 0.25 if h != 652 else self.mr_match_threshold
        found = best_score <= mr_th
        return bool(found), float(best_score), best_cx, best_cy

    def _select_monster_report(self):
        """Select Monster Report using dynamic visual localization.

        Locates Monster Report in the icon row via template matching.
        If not visible, swipes the icon row to reveal it.
        Bounded retry with max_swipes attempts.
        """
        if self.mr_template is None:
            print("[MonsterTask] ERROR: Monster Report template not loaded")
            return False

        th, tw = self.mr_template.shape[:2]

        for attempt in range(self.max_swipes + 1):
            screenshot = self._capture_screenshot()
            found, score, cx, cy = self._locate_monster_report(screenshot)

            box = ((cx - tw // 2, cy - th // 2), (cx + tw // 2, cy + th // 2))

            print(f"[MonsterTask] MR locate attempt {attempt + 1}:")
            print(f"  score={score:.4f}  box={box}  center=({cx},{cy})")
            print(f"  threshold={self.mr_match_threshold}  found={found}")

            if found:
                self.adapter.click(cx, cy)
                time.sleep(1)
                return True

            if attempt < self.max_swipes:
                h, w = screenshot.shape[:2]
                swipe_y = int(0.81 * h)
                swipe_x_start = int(0.85 * w)
                swipe_x_end = int(0.15 * w)
                print(f"  swipe #{attempt + 1}: ({swipe_x_start},{swipe_y}) -> ({swipe_x_end},{swipe_y})")
                self.adapter.swipe(swipe_x_start, swipe_y, swipe_x_end, swipe_y)
                time.sleep(0.8)

                verify = self._capture_screenshot()
                state, _ = self._detect_state(verify)
                if state != MonsterGameState.RESOURCE_SEARCH_BASE:
                    print(f"[MonsterTask] WARNING: state changed after swipe: {state.value}")
                    return False

        print("[MonsterTask] ERROR: Monster Report not found after max swipes")
        return False

    def _is_monster_tab_active(self, screenshot: np.ndarray) -> bool:
        """Check if Monster tab is actively selected on the radar search panel.

        Uses two independent, validated landmarks:
        1. Auto Kill Skull icon at bottom-left (y: 580-645, x: 10-70).
        2. Yellow selection highlight border around the Monster Report icon (HSV H:20-35, S>150, V>150).
        """
        h, w = screenshot.shape[:2]

        # Landmark 1: Auto Kill Skull icon template match
        if getattr(self, "auto_kill_skull_template", None) is not None:
            # Search in bottom-left region
            y1 = max(0, int(0.85 * h))
            y2 = min(h, int(0.99 * h))
            x1 = 0
            x2 = min(w, int(0.25 * w))
            roi = screenshot[y1:y2, x1:x2]
            tmpl = self.auto_kill_skull_template
            if roi.shape[0] >= tmpl.shape[0] and roi.shape[1] >= tmpl.shape[1]:
                res = cv2.matchTemplate(roi, tmpl, cv2.TM_SQDIFF_NORMED)
                min_val = float(res.min())
                if min_val <= 0.10:
                    return True

        # Landmark 2: Yellow highlight border on the active icon in the slider row
        # When Monster is selected, yellow border appears at x: ~295-345, y: ~495-555
        box_y1 = int(0.76 * h)
        box_y2 = int(0.86 * h)
        box_x1 = int(0.70 * w)
        box_x2 = int(0.88 * w)
        box_region = screenshot[box_y1:box_y2, box_x1:box_x2]
        if box_region.size > 0:
            hsv = cv2.cvtColor(box_region, cv2.COLOR_BGR2HSV)
            yellow_mask = (hsv[:, :, 0] >= 20) & (hsv[:, :, 0] <= 35) & (hsv[:, :, 1] > 150) & (hsv[:, :, 2] > 150)
            if np.sum(yellow_mask) > 100:
                return True

        return False

    def _verify_monster_search_base(self):
        """Verify MONSTER_SEARCH_BASE using Auto-Kill landmark."""
        screenshot = self._recent_screenshot()
        state, score = self._detect_state(screenshot)

        if state == MonsterGameState.MONSTER_SEARCH_BASE:
            return True, score
        return False, score

    @staticmethod
    def _detect_level_from_slider(screenshot: np.ndarray) -> Optional[int]:
        """Read the selected monster level from the red slider knob position."""
        if screenshot is None or screenshot.size == 0:
            return None
        h, w = screenshot.shape[:2]
        x1, x2 = int(0.20 * w), int(0.72 * w)
        y1, y2 = max(0, h - 100), max(0, h - 20)
        roi = screenshot[y1:y2, x1:x2]
        if roi.size == 0:
            return None
        hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
        red = cv2.inRange(hsv, np.array([0, 100, 70]), np.array([12, 255, 255]))
        red |= cv2.inRange(hsv, np.array([170, 100, 70]), np.array([179, 255, 255]))
        count, _, stats, centers = cv2.connectedComponentsWithStats(red)
        candidates = []
        for idx in range(1, count):
            area = int(stats[idx, cv2.CC_STAT_AREA])
            cw = int(stats[idx, cv2.CC_STAT_WIDTH])
            ch = int(stats[idx, cv2.CC_STAT_HEIGHT])
            if 150 <= area <= 900 and 0.55 <= (cw / max(1, ch)) <= 1.80:
                candidates.append((area, float(centers[idx][0]) + x1))
        if not candidates:
            return None
        _, knob_x = max(candidates)
        # Validated endpoints on the 400-wide Monster slider: level 1 at
        # x~=123.5 and level 35 at x~=247.3. Scale horizontally by width.
        min_x = 0.30875 * w
        max_x = 0.61825 * w
        level = round(1 + (knob_x - min_x) * 34 / max(1.0, max_x - min_x))
        return max(1, min(35, int(level)))

    def _dismiss_numeric_keyboard(self) -> bool:
        """Dismiss numeric IME keyboard via template match or ENTER keycode fallback."""
        sc_kb = self._capture_screenshot()
        if sc_kb is None or sc_kb.size == 0:
            self.adapter.android_keyevent(66)
            time.sleep(0.8)
            return True

        h, w = sc_kb.shape[:2]
        ok_dismissed = False
        if getattr(self, "numeric_keyboard_ok_template", None) is not None:
            tmpl_ok = self.numeric_keyboard_ok_template
            kh, kw = sc_kb.shape[:2]
            y1, y2 = int(0.45 * kh), int(0.65 * kh)
            x1, x2 = int(0.70 * kw), kw
            roi_ok = sc_kb[y1:y2, x1:x2]
            if roi_ok.shape[0] >= tmpl_ok.shape[0] and roi_ok.shape[1] >= tmpl_ok.shape[1]:
                res_ok = cv2.matchTemplate(roi_ok, tmpl_ok, cv2.TM_SQDIFF_NORMED)
                min_ok, _, loc_ok, _ = cv2.minMaxLoc(res_ok)
                if min_ok <= 0.25:
                    ok_x = x1 + loc_ok[0] + tmpl_ok.shape[1] // 2
                    ok_y = y1 + loc_ok[1] + tmpl_ok.shape[0] // 2
                    self.adapter.click(ok_x, ok_y)
                    ok_dismissed = True
                    time.sleep(0.8)

        if not ok_dismissed:
            if h != 652:
                ok_x = int(0.9125 * w)
                ok_y = int(0.541 * h)
                self.adapter.click(ok_x, ok_y)
                time.sleep(0.8)
            else:
                self.adapter.android_keyevent(66)
                time.sleep(0.8)
        return True

    def _set_level(self, level):
        """Set monster level using Smart-Prefix / Stepper hybrid algorithm.

        Game Invariant:
            Deleting all characters via Backspace (KEYCODE_DEL) causes the game engine
            to auto-fill the minimum valid level '1'.

        Algorithm:
            - Target 1: Clear (4x DEL) -> auto-fill '1' -> Dismiss. (0 taps +/-)
            - Target 2..5: Clear -> '1' -> Dismiss -> Tap '+' (target - 1) times (1..4 taps).
            - Target 6..9: Clear -> '1' -> Type '0' (makes 10) -> Dismiss -> Tap '-' (10 - target) times (1..4 taps).
            - Target 10..19: Clear -> '1' -> Type (target % 10) directly onto '1' -> Dismiss. (0 taps +/-)
            - Target 20..35:
                1. Clear -> '1' -> Dismiss.
                2. Tap '+' (tens - 1) times -> game level becomes tens digit (2 for 20..29, 3 for 30..35).
                3. Click level_input box again (field already holds '2' or '3').
                4. Type units digit (target % 10) directly onto '2' or '3'.
                5. Dismiss. (Only 1 tap for 20..29, 2 taps for 30..35!)
        """
        target = int(level)
        if not (1 <= target <= 35):
            print(f"[MonsterTask] Invalid level: {target}")
            return False

        screenshot = self._capture_screenshot()
        h, w = screenshot.shape[:2]

        frame = self.frames.get("monster_search_base")
        if not frame or "level_input" not in frame.boxes:
            return False

        box = frame.boxes["level_input"]
        if h != 652:
            from roi_adapter import adapt_box_center, AnchorType
            cx, cy = adapt_box_center(box, w, h, anchor=AnchorType.BOTTOM)
        else:
            cx = int((box[0][0] + box[1][0]) / 2 * w)
            cy = int((box[0][1] + box[1][1]) / 2 * h)

        def _clear_to_one():
            self.adapter.click(cx, cy)
            time.sleep(0.5)
            for _ in range(4):
                self.adapter.android_keyevent(67)  # KEYCODE_DEL
                time.sleep(0.1)

        def _verify_msb():
            verify_sc = self._capture_screenshot()
            st, _ = self._detect_state(verify_sc)
            if st != MonsterGameState.MONSTER_SEARCH_BASE:
                self.adapter.android_keyevent(66)
                time.sleep(0.5)

        # 1. Level 1: Reset to '1' only
        if target == 1:
            print(f"[MonsterTask] Target level 1: Clearing to game auto-filled '1'")
            _clear_to_one()
            self._dismiss_numeric_keyboard()

        # 2. Level 2..5: Reset to '1' then step '+' up to target
        elif 2 <= target <= 5:
            print(f"[MonsterTask] Target level {target} (2..5): Reset to '1', stepping [+] {target - 1} time(s)")
            _clear_to_one()
            self._dismiss_numeric_keyboard()
            _verify_msb()
            for _ in range(target - 1):
                self._click_level_increase()
                time.sleep(0.25)

        # 3. Level 6..9: Reset to '1' + '0' -> '10', then step '-' down to target
        elif 6 <= target <= 9:
            taps = 10 - target
            print(f"[MonsterTask] Target level {target} (6..9): Reset to '10', stepping [-] {taps} time(s)")
            _clear_to_one()
            self.adapter.android_keyevent(7)  # KEYCODE_0 = 7
            time.sleep(0.15)
            self._dismiss_numeric_keyboard()
            _verify_msb()
            for _ in range(taps):
                self._click_level_decrease()
                time.sleep(0.25)

        # 4. Level 10..19: Reset to '1' + type unit digit directly
        elif 10 <= target <= 19:
            unit_digit = target % 10
            print(f"[MonsterTask] Target level {target} (10..19): Typing unit digit '{unit_digit}' directly onto '1'")
            _clear_to_one()
            self.adapter.android_keyevent(7 + unit_digit)
            time.sleep(0.15)
            self._dismiss_numeric_keyboard()

        # 5. Level 20..35: Set tens prefix (2 or 3) via '+' then append units digit
        else:
            tens = target // 10
            unit_digit = target % 10
            tens_taps = tens - 1  # 1 tap for 20..29, 2 taps for 30..35
            print(f"[MonsterTask] Target level {target} (20..35): Setting tens prefix '{tens}' via {tens_taps} [+] tap(s), then appending '{unit_digit}'")
            _clear_to_one()
            self._dismiss_numeric_keyboard()
            _verify_msb()
            for _ in range(tens_taps):
                self._click_level_increase()
                time.sleep(0.25)
            # Click level_input again to type the unit digit onto the active tens digit
            self.adapter.click(cx, cy)
            time.sleep(0.5)
            self.adapter.android_keyevent(7 + unit_digit)
            time.sleep(0.15)
            self._dismiss_numeric_keyboard()

        # Verify return to MONSTER_SEARCH_BASE
        verify_screenshot = self._capture_screenshot()
        state, _ = self._detect_state(verify_screenshot)
        if state != MonsterGameState.MONSTER_SEARCH_BASE:
            self.adapter.android_keyevent(66)
            time.sleep(0.5)
            verify_screenshot = self._capture_screenshot()
            state, _ = self._detect_state(verify_screenshot)
            if state != MonsterGameState.MONSTER_SEARCH_BASE:
                print(f"[MonsterTask] Level input did not return to MONSTER_SEARCH_BASE: {state.value}")
                return False

        # Final Slider Verification & Fine-tuning
        final_sc = self._capture_screenshot()
        detected_level = self._detect_level_from_slider(final_sc)
        if detected_level is not None and detected_level != target:
            diff = target - detected_level
            if abs(diff) <= 3:
                print(f"[MonsterTask] Slider detected level {detected_level} (diff={diff}). Fine-tuning...")
                for _ in range(abs(diff)):
                    if diff > 0:
                        self._click_level_increase()
                    else:
                        self._click_level_decrease()
                    time.sleep(0.25)
                final_sc = self._capture_screenshot()
                detected_level = self._detect_level_from_slider(final_sc)

        # Update level tracking
        self.configured_level = target
        self.current_level = target
        self.search_level = target
        print(f"[MonsterTask] Level successfully set to {target} (verified slider={detected_level})")
        return True

    def _click_go(self):
        """Click Go button.

        Uses Monster-specific go box from monster_search_base frame with
        bottom-anchor adaptation for non-652 screens.
        """
        screenshot = self._recent_screenshot()
        h, w = screenshot.shape[:2]

        # 1. Check VN "Tiếp tục" template first
        if getattr(self, "tiep_tuc_template", None) is not None:
            tt_y1 = int(0.75 * h)
            tt_y2 = min(h, int(0.99 * h))
            tt_x1 = int(0.65 * w)
            tt_x2 = min(w, int(0.99 * w))
            roi_tt = screenshot[tt_y1:tt_y2, tt_x1:tt_x2]
            if roi_tt.shape[0] >= self.tiep_tuc_template.shape[0] and roi_tt.shape[1] >= self.tiep_tuc_template.shape[1]:
                res_tt = cv2.matchTemplate(roi_tt, self.tiep_tuc_template, cv2.TM_SQDIFF_NORMED)
                min_tt, _, min_loc, _ = cv2.minMaxLoc(res_tt)
                if min_tt <= 0.15:
                    cx = min_loc[0] + tt_x1 + self.tiep_tuc_template.shape[1] // 2
                    cy = min_loc[1] + tt_y1 + self.tiep_tuc_template.shape[0] // 2
                    self.adapter.click(cx, cy)
                    return True

        frame = self.frames.get("monster_search_base")
        if frame and "go" in frame.boxes:
            box = frame.boxes["go"]
            if h != 652:
                from roi_adapter import adapt_box_center, AnchorType
                cx, cy = adapt_box_center(box, w, h, anchor=AnchorType.BOTTOM)
            else:
                cx = int((box[0][0] + box[1][0]) / 2 * w)
                cy = int((box[0][1] + box[1][1]) / 2 * h)
            self.adapter.click(cx, cy)
            return True
        return False

    def _click_level_decrease(self):
        """Click level decrease button.

        Uses btn_level_decrease landmark / template matching from patterns/Gather
        with fallback to adapted ref_box. Protects against clicking the bottom-left
        Castle icon (x < 72 in 400-width space).
        """
        screenshot = self._capture_screenshot()
        h, w = screenshot.shape[:2]

        # 1. Template matching using validated btn_level_decrease
        tmpl = getattr(self, "btn_level_decrease_template", None)
        if tmpl is not None:
            roi_y1, roi_y2 = int(0.85 * h), int(0.98 * h)
            roi_x1, roi_x2 = int(0.05 * w), int(0.40 * w)
            roi = screenshot[roi_y1:roi_y2, roi_x1:roi_x2]
            match_tmpl = tmpl
            if w != 540 and tmpl.shape[1] > 0:
                scale = w / 540.0
                match_tmpl = cv2.resize(tmpl, (0, 0), fx=scale, fy=scale)
            if roi.shape[0] >= match_tmpl.shape[0] and roi.shape[1] >= match_tmpl.shape[1]:
                res = cv2.matchTemplate(roi, match_tmpl, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                if min_val <= 0.15:
                    cx = roi_x1 + min_loc[0] + match_tmpl.shape[1] // 2
                    cy = roi_y1 + min_loc[1] + match_tmpl.shape[0] // 2
                    # Guard: Ensure we never click in Castle icon area (x < 72 on 400w)
                    if cx >= int(0.18 * w):
                        print(f"[MonsterTask] Clicked '-' button via template at ({cx}, {cy}) (score={min_val:.4f})")
                        self.adapter.click(cx, cy)
                        time.sleep(0.3)
                        return True

        # 2. Landmark frame fallback using btn_level_decrease_frame
        frame = getattr(self, "btn_level_decrease_frame", None)
        if frame is not None:
            box = getattr(frame, "ref_box", None) or frame.boxes.get("click")
            if box:
                from roi_adapter import adapt_box_center, AnchorType
                cx, cy = adapt_box_center(box, w, h, anchor=AnchorType.BOTTOM)
                if cx >= int(0.18 * w):
                    print(f"[MonsterTask] Clicked '-' button via landmark frame at ({cx}, {cy})")
                    self.adapter.click(cx, cy)
                    time.sleep(0.3)
                    return True

        # 3. Last fallback: adapted coordinate from validated ref_box ((0.1875, 0.9126), (0.2525, 0.9509))
        from roi_adapter import adapt_box_center, AnchorType
        validated_box = ((0.1875, 0.9126), (0.2525, 0.9509))
        cx, cy = adapt_box_center(validated_box, w, h, anchor=AnchorType.BOTTOM)
        print(f"[MonsterTask] Clicked '-' button via adapted box at ({cx}, {cy})")
        self.adapter.click(cx, cy)
        time.sleep(0.3)
        return True

    def _click_level_increase(self) -> bool:
        """Click the level increase button using symmetric validated fallbacks."""
        screenshot = self._capture_screenshot()
        h, w = screenshot.shape[:2]

        tmpl = getattr(self, "btn_level_increase_template", None)
        if tmpl is not None:
            roi_y1, roi_y2 = int(0.85 * h), int(0.98 * h)
            roi_x1, roi_x2 = int(0.60 * w), int(0.80 * w)
            roi = screenshot[roi_y1:roi_y2, roi_x1:roi_x2]
            match_tmpl = tmpl
            if w != 540 and tmpl.shape[1] > 0:
                scale = w / 540.0
                match_tmpl = cv2.resize(tmpl, (0, 0), fx=scale, fy=scale)
            if roi.shape[0] >= match_tmpl.shape[0] and roi.shape[1] >= match_tmpl.shape[1]:
                res = cv2.matchTemplate(roi, match_tmpl, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                if min_val <= 0.15:
                    cx = roi_x1 + min_loc[0] + match_tmpl.shape[1] // 2
                    cy = roi_y1 + min_loc[1] + match_tmpl.shape[0] // 2
                    self.adapter.click(cx, cy)
                    time.sleep(0.3)
                    return True

        frame = self.frames.get("monster_search_base")
        if frame and "level_increase" in frame.boxes:
            from roi_adapter import adapt_box_center, AnchorType
            cx, cy = adapt_box_center(frame.boxes["level_increase"], w, h, anchor=AnchorType.BOTTOM)
            self.adapter.click(cx, cy)
            time.sleep(0.3)
            return True

        frame = getattr(self, "btn_level_increase_frame", None)
        if frame is not None:
            box = getattr(frame, "ref_box", None) or frame.boxes.get("click")
            if box:
                from roi_adapter import adapt_box_center, AnchorType
                cx, cy = adapt_box_center(box, w, h, anchor=AnchorType.BOTTOM)
                self.adapter.click(cx, cy)
                time.sleep(0.3)
                return True

        from roi_adapter import adapt_box_center, AnchorType
        validated_box = ((0.665, 0.9034), (0.7375, 0.9525))
        cx, cy = adapt_box_center(validated_box, w, h, anchor=AnchorType.BOTTOM)
        self.adapter.click(cx, cy)
        time.sleep(0.3)
        return True

    def _verify_exact_search_level(self) -> bool:
        """Require the search panel and exact intended level before Go."""
        screenshot = self._recent_screenshot()
        state, _ = self._detect_state(screenshot)
        detected = self._detect_level_from_slider(screenshot)
        return (
            state == MonsterGameState.MONSTER_SEARCH_BASE
            and detected is not None
            and detected == int(self.search_level)
        )

    def _wait_for_clean_base(self, timeout=2.5, interval=0.10):
        """Wait for MONSTER_SEARCH_BASE to be ready."""
        start_time = time.time()
        while time.time() - start_time < timeout:
            screenshot = self._recent_screenshot(max_age=0.09)
            state, score = self._detect_state(screenshot)

            if state == MonsterGameState.MONSTER_SEARCH_BASE:
                return True
            time.sleep(interval)
        return False

    def _scan_level(self, max_timeout=6.0, poll_interval=0.25):
        """
        Scan current level: click Go and wait for result.

        Returns:
            (MonsterGameState, detail_score)
        """
        # Clean-base guard
        if not self._wait_for_clean_base():
            return MonsterGameState.UNKNOWN, 1.0

        # Click Go
        self._click_go()
        self._last_frame = None

        # Wait briefly for the camera pan to the monster.
        poll_interval = 0.25
        time.sleep(0.6)

        self._in_search = True
        self._last_arrow_info = None
        self._last_found_frame = None
        try:
            start_time = time.time()
            while time.time() - start_time < max_timeout:
                screenshot = self._capture_screenshot()

                # Immediately check arrow location at 1.0s
                found_arrow, arrow_score, acx, acy, alen = self._detect_cyan_arrow_location(screenshot)
                if found_arrow:
                    self._last_arrow_info = (acx, acy, alen)
                    self._last_found_frame = screenshot
                    return MonsterGameState.MONSTER_SEARCH_FOUND, arrow_score

                state, score = self._detect_state(screenshot)
                if state == MonsterGameState.MONSTER_SEARCH_FOUND:
                    self._last_found_frame = screenshot
                    return state, score

                # Check if we're still in search base (not found yet)
                if state == MonsterGameState.MONSTER_SEARCH_BASE:
                    # Continue waiting
                    pass

                time.sleep(poll_interval)

            # Timeout - check final state
            screenshot = self._capture_screenshot()
            state, score = self._detect_state(screenshot)
            return state, score
        finally:
            self._in_search = False

    def _detect_cyan_arrow_location(self, screenshot: np.ndarray) -> Tuple[bool, float, int, int, int]:
        """Find arrow (cyan EN or yellow VN) multi-match location and return (found, score, cx, cy, arrow_len)."""
        templates = getattr(self, "arrow_templates", [])
        if not templates:
            frame = self.frames.get("monster_search_found")
            if frame is not None and getattr(frame, "ref_pattern", None) is not None:
                templates = [frame.ref_pattern]

        if not templates:
            return False, 1.0, 200, 265, 24

        h, w = screenshot.shape[:2]
        # By colour and shape first: bright ground behind the arrow spoils the template match.
        shift = (h // 2 - 326) if h != 652 else 0
        arrow = screens.find_yellow_arrow(screenshot, (70, 140 + shift, 330, 420 + shift))
        if arrow is not None:
            return True, 0.05, arrow[0], arrow[1], 22

        hsv = cv2.cvtColor(screenshot, cv2.COLOR_BGR2HSV)

        best_score = 1.0
        best_cx, best_cy = 200, 265
        best_len = 24
        found = False

        for template in templates:
            th, tw = template.shape[:2]
            try:
                result = cv2.matchTemplate(screenshot, template, cv2.TM_SQDIFF_NORMED)
            except Exception:
                continue

            # The yellow VN arrow animates.  Settled live frames on Phone 02
            # vary up to ~0.088 while retaining >97% cyan/yellow pixels, so
            # keep the template gate slightly wider and rely on the existing
            # color/position guards to reject unrelated map features.
            locations = np.where(result <= 0.10)

            delta_c = (h // 2 - 326) if h != 652 else 0
            eff_ymin = 140 + delta_c
            eff_ymax = 420 + delta_c

            for y, x in zip(locations[0], locations[1]):
                score = float(result[y, x])
                match_cx = x + tw // 2
                match_cy = y + th // 2

                if match_cy < eff_ymin or match_cy > eff_ymax:
                    continue
                if match_cx < 70 or match_cx > 330:
                    continue

                y1s = max(0, y)
                y2s = min(h, y + th)
                x1s = max(0, x)
                x2s = min(w, x + tw)
                patch_hsv = hsv[y1s:y2s, x1s:x2s]
                patch_pixels = patch_hsv.shape[0] * patch_hsv.shape[1]
                if patch_pixels == 0:
                    continue

                cyan_mask = cv2.inRange(patch_hsv, np.array([88, 100, 200]), np.array([100, 255, 255]))
                # Require the bright/saturated yellow of the VN target arrow.
                # The former S>=40/V>=140 gate admitted beige cliff terrain as
                # an arrow after the transient marker disappeared.
                yellow_mask = cv2.inRange(patch_hsv, np.array([20, 80, 180]), np.array([35, 255, 255]))
                color_ratio = (cv2.countNonZero(cyan_mask) + cv2.countNonZero(yellow_mask)) / patch_pixels

                if color_ratio > 0.10 and score < best_score:
                    best_score = score
                    best_cx = match_cx
                    best_cy = match_cy
                    best_len = th
                    found = True

        return bool(found), float(best_score if found else 1.0), best_cx, best_cy, best_len

    def _calculate_monster_entity_point(self, arrow_cx: int, arrow_cy: int, arrow_len: int = 24, offset_multiplier: float = 2.0, offset_y: Optional[int] = None) -> Tuple[int, int]:
        """Calculate monster entity click target point from arrow location.
        
        Target area is a square with side = 4 * arrow_len, located approximately
        offset_multiplier (default: 2.0) * arrow_len below the arrow (or offset_y if provided).
        Clicks the center of this target area.
        """
        target_x = max(10, min(arrow_cx, 390))
        if offset_y is not None:
            dy = offset_y
        else:
            dy = int(offset_multiplier * arrow_len)
        max_y = getattr(self.adapter, "norm_height", 652) - 10 if hasattr(self, "adapter") else 642
        target_y = max(10, min(int(arrow_cy + dy), max_y))
        return int(target_x), int(target_y)

    def _detect_monster_attack_button(self, screenshot: np.ndarray, threshold: float = 0.15) -> Tuple[bool, float, Tuple[int, int]]:
        """Detect the Monster Attack button only inside the Action Menu ROI."""
        default_center = (200, 438)
        if hasattr(self, "attack_button_path") and not os.path.exists(self.attack_button_path):
            return False, 1.0, default_center

        templates = []
        if getattr(self, "attack_button_templates", None):
            templates = [t for t in self.attack_button_templates if t is not None]
        if not templates and hasattr(self, "attack_button_path") and os.path.exists(self.attack_button_path):
            tmpl = cv2.imread(self.attack_button_path)
            if tmpl is not None:
                templates.append(tmpl)

        if not templates:
            return False, 1.0, default_center

        best_score = 1.0
        best_cx, best_cy = default_center

        h, w = screenshot.shape[:2]
        action_menu_box = ((0.20, 0.50), (0.80, 0.85))
        (roi_x1, roi_y1), (roi_x2, roi_y2) = adapt_box_pixel(
            action_menu_box, w, h,
            anchor=get_anchor_for_frame("monster_action_menu", action_menu_box))
        action_menu_roi = screenshot[roi_y1:roi_y2, roi_x1:roi_x2]

        if action_menu_roi.size == 0:
            return False, 1.0, default_center

        for tmpl in templates:
            if action_menu_roi.shape[0] < tmpl.shape[0] or action_menu_roi.shape[1] < tmpl.shape[1]:
                continue
            res = cv2.matchTemplate(action_menu_roi, tmpl, cv2.TM_SQDIFF_NORMED)
            min_val, _, min_loc, _ = cv2.minMaxLoc(res)
            th, tw = tmpl.shape[:2]
            cx = roi_x1 + min_loc[0] + tw // 2
            cy = roi_y1 + min_loc[1] + th // 2

            if min_val < best_score:
                best_score = float(min_val)
                best_cx = cx
                best_cy = cy

        matched = best_score <= threshold
        return bool(matched), float(best_score), (best_cx, best_cy)

    def _detect_formation_screen(self, screenshot: np.ndarray, threshold: float = 0.15) -> Tuple[bool, float, Optional[Tuple[int, int]]]:
        """Detect Formation screen and return (detected, score, set_out_center)."""
        # Guard: If monster_search_base is strongly active (panel open), cannot be formation screen
        frame_msb = self.frames.get("monster_search_base")
        if frame_msb is not None:
            msb_det, msb_sc = frame_msb.detect(screenshot)
            if msb_det and msb_sc <= 0.10:
                return False, 1.0, None

        frame = self.frames.get("gather_formation")
        set_out_center = (333, 623)
        score = 1.0

        h, w = screenshot.shape[:2]
        eff_threshold = 0.25 if h != 652 else threshold

        if frame is not None:
            detected, score = frame.detect(screenshot, threshold=eff_threshold)
            if hasattr(frame, "boxes") and "set_out" in frame.boxes:
                box = frame.boxes["set_out"]
                if h != 652:
                    from roi_adapter import adapt_box_center, AnchorType
                    cx, cy = adapt_box_center(box, w, h, anchor=AnchorType.BOTTOM)
                else:
                    cx = int((box[0][0] + box[1][0]) / 2 * w)
                    cy = int((box[0][1] + box[1][1]) / 2 * h)
                set_out_center = (cx, cy)

            if detected and score <= eff_threshold:
                return True, float(score), set_out_center

        # If gather_formation score > threshold (or not detected), check Vietnamese set_out fallback in bottom-right ROI
        set_out_vn = getattr(self, "set_out_button_vn", None)
        if set_out_vn is not None:
            btn_roi = screenshot[int(0.85 * h):int(0.98 * h), int(0.68 * w):int(0.99 * w)]
            if btn_roi.size > 0 and btn_roi.shape[0] >= set_out_vn.shape[0] and btn_roi.shape[1] >= set_out_vn.shape[1]:
                res = cv2.matchTemplate(btn_roi, set_out_vn, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                th, tw = set_out_vn.shape[:2]
                set_out_cx = int(0.68 * w) + min_loc[0] + tw // 2
                set_out_cy = int(0.85 * h) + min_loc[1] + th // 2
                set_out_score = float(min_val)

                if set_out_score <= 0.15:
                    return True, set_out_score, (set_out_cx, set_out_cy)

        return False, float(score), set_out_center

    def _detect_battle_power_warning(self, screenshot: np.ndarray, threshold: float = 0.12) -> Tuple[bool, Tuple[int, int]]:
        """
        Detect Low Battle Power / Warning popup ('Nhắc nhở chiến lực' / 'Battle Power Tips').
        Returns (detected, (cx, cy)) of the 'Kiên quyết xuất phát' / 'Set Out' button.
        """
        if screenshot is None:
            return False, (0, 0)

        # 1. Primary check: force_setout landmark frame
        if "force_setout" in self.frames and self.frames["force_setout"] is not None:
            frame = self.frames["force_setout"]
            detected, score = frame.detect(screenshot, threshold=0.15)
            if detected:
                h, w = screenshot.shape[:2]
                box = frame.boxes.get("click") or frame.boxes.get("ref_box") or frame.ref_box
                cx = int((box[0][0] + box[1][0]) / 2 * w)
                cy = int((box[0][1] + box[1][1]) / 2 * h)
                return True, (cx, cy)

        # 2. Fallback check: template matching via force_set_out_templates
        for tmpl in getattr(self, "force_set_out_templates", []):
            if screenshot.shape[0] >= tmpl.shape[0] and screenshot.shape[1] >= tmpl.shape[1]:
                res = cv2.matchTemplate(screenshot, tmpl, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                if min_val <= threshold:
                    th, tw = tmpl.shape[:2]
                    cx = min_loc[0] + tw // 2
                    cy = min_loc[1] + th // 2
                    return True, (cx, cy)

        return False, (0, 0)

    def _click_set_out(self, set_out_center: Tuple[int, int]) -> bool:
        """
        Click the Set Out button on Formation screen and handle any low combat power warning popup.
        """
        self.adapter.click(set_out_center[0], set_out_center[1])
        time.sleep(1.2)

        # Check if Low Battle Power Warning dialog appeared immediately
        sc = self._capture_screenshot()
        warn_detected, warn_pos = self._detect_battle_power_warning(sc)
        if warn_detected and warn_pos != (0, 0):
            print(f"[MonsterTask] Low Combat Power warning dialog appeared! Clicking 'Kiên quyết xuất phát' at {warn_pos}...")
            self.adapter.click(warn_pos[0], warn_pos[1])
            time.sleep(1.0)

        return True

    def _wait_for_march_completion(self, march_timeout: float = 600.0, poll_interval: float = 3.0) -> bool:
        """Poll active march until fleet returns to city or timeout expires."""
        start_time = time.time()
        while time.time() - start_time < march_timeout:
            elapsed = time.time() - start_time
            sc = self._capture_screenshot()
            st, _ = self._detect_state(sc)
            if elapsed > 15.0:
                if st == MonsterGameState.WORLD_MAP_READY:
                    radar_ok = True
                    if "world_map_ready" in self.frames and self.frames["world_map_ready"] is not None:
                        radar_ok, _ = self.frames["world_map_ready"].detect(sc)
                    if radar_ok and elapsed > 45.0:
                        print(f"[MonsterTask] March round-trip completed in {elapsed:.1f}s")
                        return True
            time.sleep(poll_interval)
        return False

    def _open_monster_card(self, arrow_cx: int, arrow_cy: int, arrow_len: int):
        """Tap the target until its card opens: (opened, last screenshot, attack button).

        The first tap usually only closes the search panel, so the same spot is
        tapped twice in a row before looking. When the first tap did open the
        card, the second one lands on its artwork, where there is no button.
        One more tap follows if the card is still closed. Aiming higher instead hit neighbours: a level 1 monster
        and another player's city (S10+ live run 2026-12-22).
        """
        screenshot, button = None, (200, 438)
        for tap in (1, 2):
            x, y = self._calculate_monster_entity_point(arrow_cx, arrow_cy, arrow_len=arrow_len,
                                                         offset_multiplier=getattr(self, "_tap_depth", 2.8))
            print(f"[MonsterTask] Clicking monster entity at ({x}, {y}) [arrow_len={arrow_len}, tap {tap}]")
            self.adapter.click(x, y)
            if tap == 1:
                time.sleep(0.4)
                self.adapter.click(x, y)
            time.sleep(0.6)
            started = time.time()
            while True:
                screenshot = self._capture_screenshot()
                opened, _, button = self._detect_monster_attack_button(screenshot)
                if opened:
                    return True, screenshot, button
                if tap == 1 and self._detect_state(screenshot)[0] == MonsterGameState.WORLD_MAP_READY:
                    break  # both taps missed
                if time.time() - started >= 1.5:
                    break
                time.sleep(0.2)
            # The camera may still have been moving when the arrow was located.
            found, _, new_cx, new_cy, new_len = self._detect_cyan_arrow_location(screenshot)
            if found and abs(new_cx - arrow_cx) <= 60 and abs(new_cy - arrow_cy) <= 60:
                arrow_cx, arrow_cy, arrow_len = new_cx, new_cy, new_len
        return False, screenshot, button

    @staticmethod
    def _read_card_level(screenshot, atk_cx: int, atk_cy: int) -> Optional[int]:
        """Level shown on the monster card ("Lv.20"); None when unreadable.

        Measured on phone frames relative to the attack button.
        """
        if not isinstance(screenshot, np.ndarray) or screenshot.ndim != 3 or screenshot.shape[0] < MIN_FRAME_HEIGHT:
            return None
        roi = screenshot[max(0, atk_cy - 232):max(0, atk_cy - 198), atk_cx + 15:atk_cx + 150]
        if roi.size == 0:
            return None
        from gather_scheduler import get_easyocr_reader
        reader = get_easyocr_reader()
        if reader is None:
            return None
        gray = cv2.resize(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        text = "".join(str(t) for t in reader.readtext(gray, detail=0, allowlist="Lv.0123456789"))
        match = re.fullmatch(r"Lv\.?(\d{1,2})", text)
        return int(match.group(1)) if match else None

    def _claim_owner(self) -> str:
        """Identity of this phone in the shared monster claims.

        Cached: after a stop request the adapter proxy raises on every access,
        and the claim still has to be released then.
        """
        if getattr(self, "_claim_owner_id", None) is None:
            self._claim_owner_id = str(getattr(self.adapter, "serial", None) or id(self.adapter))
        return self._claim_owner_id

    def _claim_target(self, screenshot, panel_open: bool) -> bool:
        """Claim the monster on screen; False only when another phone holds it.

        Unreadable coordinates never block an attack.
        """
        coords = read_map_coords(screenshot, panel_open)
        if coords is None:
            return True
        held = getattr(self, "_claimed_coords", None)
        if held is not None and same_monster(held, coords):
            return True
        if not MONSTER_CLAIMS.claim(self._claim_owner(), coords):
            print(f"[MonsterTask] Monster at X{coords[0]} Y{coords[1]} is already targeted by another phone.")
            return False
        self._claimed_coords = coords
        print(f"[MonsterTask] Claimed monster at X{coords[0]} Y{coords[1]} (level {self.search_level}).")
        return True

    def _release_claim(self) -> None:
        if getattr(self, "_claimed_coords", None) is not None:
            MONSTER_CLAIMS.release(self._claim_owner())
            self._claimed_coords = None

    def _avoid_claimed_monster(self) -> bool:
        """Move on to a monster no other phone is attacking.

        The search panel is still open after a find, so "Tiếp tục" is pressed
        again up to CLAIM_SEARCH_RETRIES times, then once per level going down.
        Returns False when that search does not end on a monster.
        """
        if self._claim_target(getattr(self, "_last_found_frame", None), panel_open=True):
            return True

        for attempt in range(1, CLAIM_SEARCH_RETRIES + 1):
            print(f"[MonsterTask] Searching again ({attempt}/{CLAIM_SEARCH_RETRIES}) at level {self.search_level}...")
            state, _ = self._scan_level()
            if state != MonsterGameState.MONSTER_SEARCH_FOUND:
                break
            if self._claim_target(self._last_found_frame, panel_open=True):
                return True

        if self.search_level <= 1:
            self._claim_conflicts = CLAIM_SEARCH_RETRIES
            return getattr(self, "_last_arrow_info", None) is not None
        # The configured level must be typed in again before the next dispatch.
        self._session_level_set = None
        start = self.search_level
        for lower in range(start - 1, max(0, start - 1 - CLAIM_MAX_LEVELS_LOWER), -1):
            print(f"[MonsterTask] Still on a claimed monster. Searching one level lower ({lower}) for this fleet.")
            self.current_level = self.search_level = lower
            if not self._wait_for_clean_base() or not self._set_level(lower) or not self._verify_exact_search_level():
                return False
            state, _ = self._scan_level()
            if state != MonsterGameState.MONSTER_SEARCH_FOUND:
                return False
            self.found_level = lower
            if self._claim_target(self._last_found_frame, panel_open=True):
                return True
        print("[MonsterTask] No free monster found; attacking this one anyway.")
        self._claim_conflicts = CLAIM_SEARCH_RETRIES
        return True

    def _attack_unclaimed(self, wait_march: bool) -> MonsterResult:
        """Secure a monster of our own, attack it and settle its claim."""
        result = MonsterResult.TRANSITION_FAILED
        try:
            if self._avoid_claimed_monster():
                result = self._handle_attack_and_march(wait_march=wait_march)
            else:
                print("[MonsterTask] No monster after searching around a claimed one. Restarting the search.")
                self._ensure_world_map()
            return result
        finally:
            if result == MonsterResult.SUCCESS:
                self._claimed_coords = None
            else:
                self._release_claim()

    def _handle_attack_and_march(self, wait_march: bool = True) -> MonsterResult:
        """
        Execute full attack, formation verification, set out, and march monitoring to completion.
        """
        # 1. Immediately use detected arrow coordinates from search (or detect without sleep)
        arrow_info = getattr(self, "_last_arrow_info", None)
        self._last_arrow_info = None
        if arrow_info is not None:
            arrow_cx, arrow_cy, arrow_len = arrow_info
            found_arrow = True
        else:
            screenshot = self._capture_screenshot()
            found_arrow, _, arrow_cx, arrow_cy, arrow_len = self._detect_cyan_arrow_location(screenshot)
            if not found_arrow:
                print("[MonsterTask] Target arrow not found initially. Retrying capture...")
                time.sleep(0.5)
                screenshot = self._capture_screenshot()
                found_arrow, _, arrow_cx, arrow_cy, arrow_len = self._detect_cyan_arrow_location(screenshot)

        if not found_arrow:
            print("[MonsterTask] Target arrow not found on map. Aborting without blind click.")
            self._press_esc()
            self._ensure_world_map()
            return MonsterResult.TRANSITION_FAILED

        # 2-3. Tap the monster until its Action Card opens
        atk_matched, sc, (atk_cx, atk_cy) = self._open_monster_card(arrow_cx, arrow_cy, arrow_len)

        if not atk_matched:
            print("[MonsterTask] MONSTER_ATTACK_BUTTON not detected. Aborting.")
            self._press_esc()
            self._ensure_world_map()
            return MonsterResult.TRANSITION_FAILED

        # 3a. A neighbouring monster may have been hit instead of the target.
        card_level = self._read_card_level(sc, atk_cx, atk_cy)
        if card_level is not None and card_level != self.search_level:
            print(f"[MonsterTask] Card shows level {card_level}, wanted {self.search_level}. Closing it without attacking.")
            # Monsters overlap here; aim closer to the target's own level label.
            self._tap_depth = 3.6
            self._press_esc()
            self._ensure_world_map()
            return MonsterResult.TRANSITION_FAILED

        # 3a2. "Tìm nhanh" instead of "Công": this level is not open yet.
        if self._is_locked_card(sc, atk_cx, atk_cy):
            return self._leave_locked_monster(sc, atk_cx, atk_cy)
        if self.auto is not None:
            self._read_card_power(sc, atk_cx, atk_cy)

        # 3b. The camera is at rest now, so this reading is the reliable one.
        if getattr(self, "_claim_conflicts", 0) < CLAIM_SEARCH_RETRIES and not self._claim_target(sc, panel_open=False):
            self._claim_conflicts = getattr(self, "_claim_conflicts", 0) + 1
            self._press_esc()
            self._ensure_world_map()
            return MonsterResult.TRANSITION_FAILED

        # 4. Click Attack Button
        print(f"[MonsterTask] Clicking Attack button at ({atk_cx}, {atk_cy})")
        self.adapter.click(atk_cx, atk_cy)

        # 5. Formation Screen Verification / Queue Full Check
        start_form = time.time()
        form_matched = False
        set_out_center = None
        sc = None
        while time.time() - start_form < 4.0:
            sc = self._capture_screenshot()
            if self._detect_queue_full(sc):
                print("[MonsterTask] QUEUE_FULL detected after Attack.")
                return self._handle_queue_full()
            busy = screens.find_target_busy(sc)
            if busy is not None:
                return self._leave_busy_monster(busy)
            form_matched, form_score, set_out_center = self._detect_formation_screen(sc)
            if form_matched:
                break
            time.sleep(0.3)

        if not form_matched or not set_out_center:
            if sc is not None and self._detect_queue_full(sc):
                print("[MonsterTask] QUEUE_FULL detected after Attack.")
                return self._handle_queue_full()
            print("[MonsterTask] Formation screen not detected. Aborting.")
            self._press_esc()
            self._ensure_world_map()
            return MonsterResult.TRANSITION_FAILED

        # 5b. Out of Mobility Check on Formation Screen
        oom_detected, oom_reason = self._detect_out_of_mobility(sc)
        retries = 0
        while oom_reason == "not_detected" and retries < 2:
            time.sleep(0.25)
            sc = self._capture_screenshot()
            oom_detected, oom_reason = self._detect_out_of_mobility(sc)
            retries += 1
        if oom_detected:
            print(f"[MonsterTask] OUT_OF_MOBILITY detected ({oom_reason}). Aborting.")
            self._press_esc()
            self._ensure_world_map()
            return MonsterResult.OUT_OF_MOBILITY
        if oom_reason == "not_detected":
            print("[MonsterTask] Mobility counter unreadable on Formation; aborting before preset/Set Out.")
            self._press_esc()
            self._ensure_world_map()
            return MonsterResult.TRANSITION_FAILED

        # 6. Check NO_TROOPS_AVAILABLE
        if self.no_troops_frame:
            sc = self._capture_screenshot()
            no_troops, _ = self.no_troops_frame.detect(sc)
            if no_troops:
                print("[MonsterTask] NO_TROOPS_AVAILABLE detected. Aborting.")
                self._press_esc()
                self._ensure_world_map()
                return MonsterResult.NO_TROOPS

        # 7. Apply formation troop ratio or preset (if multi-fleet dispatch configured)
        if self.auto is not None and not self._prepare_auto_fleet():
            self._press_esc()
            self._ensure_world_map()
            return MonsterResult.TRANSITION_FAILED
        # auto_level has shared the troops above; no presets then.
        fleet_count = getattr(self.config, 'fleet_count', None) if getattr(self, 'auto', None) is None else None
        if fleet_count is not None and fleet_count > 1:
            use_preset = getattr(self.config, 'use_preset', True)
            override_preset = getattr(self.config, 'override_preset', False)
            current_index = getattr(self, 'current_fleet_index', 1)
            is_last_fleet = (current_index >= fleet_count) or (getattr(self, 'current_remaining_fleets', None) == 1)

            if use_preset:
                plan_size = getattr(self, '_dispatch_plan_size', None) or fleet_count
                dispatch_no = getattr(self, 'current_dispatch_number', None) or current_index
                action = self.formation_plan(dispatch_no, plan_size)
                if not hasattr(self, '_saved_presets'):
                    self._saved_presets = set()
                tag = f"Dispatch #{dispatch_no} (plan {plan_size} fleet(s))"
                if action[0] == "save" and (not override_preset or action[1] in self._saved_presets):
                    # Already saved this session (e.g. a failed Set Out retried),
                    # or saving disabled: reuse the slot as it is.
                    action = ("select", action[1])
                if action[0] == "full":
                    print(f"[MonsterTask] {tag}: using 100% remaining troops (no preset)")
                elif action[0] == "save":
                    _, preset_idx, ratio_pct = action
                    print(f"[MonsterTask] {tag}: applying {ratio_pct}% troops and saving Preset {preset_idx}...")
                    apply_formation_ratio(self.adapter, ratio_pct)
                    time.sleep(0.5)
                    save_formation_preset(self.adapter, slot_index=preset_idx)
                    time.sleep(0.5)
                    self._saved_presets.add(preset_idx)
                    self._preset_saved_this_session = True
                else:
                    preset_idx = action[1]
                    pos = TOP_PRESET_COORDS.get(preset_idx, (150, 107))
                    print(f"[MonsterTask] {tag}: selecting formation Preset [{preset_idx}] at {pos}...")
                    select_formation_preset(self.adapter, preset_index=preset_idx)
                    time.sleep(0.5)

                proof_dir = getattr(self.config, 'screenshot_dir', None)
                if proof_dir:
                    try:
                        os.makedirs(proof_dir, exist_ok=True)
                        proof_path = os.path.join(proof_dir, f"proof_formation_preset_{current_index}.png")
                        cv2.imwrite(proof_path, self._capture_screenshot())
                        print(f"[MonsterTask] Saved preset proof: {proof_path}")
                    except Exception as e:
                        print(f"[MonsterTask] Could not save proof screenshot: {e}")
            else:
                s_free = getattr(self, 'current_remaining_fleets', None)
                if s_free is not None:
                    ratio_percent = calculate_fleet_ratio(remaining_fleets=s_free)
                    ratio_desc = f"{ratio_percent}% (dynamic S_free={s_free}/{fleet_count})"
                else:
                    ratio_percent = calculate_fleet_ratio(
                        fleet_count=fleet_count,
                        current_fleet_index=current_index,
                    )
                    ratio_desc = f"{ratio_percent}% (fleet {current_index}/{fleet_count})"

                if ratio_percent is not None:
                    print(f"[MonsterTask] Applying formation ratio {ratio_desc}")
                    apply_formation_ratio(self.adapter, ratio_percent)
                    time.sleep(0.5)
                    proof_dir = getattr(self.config, 'screenshot_dir', None)
                    if proof_dir:
                        try:
                            os.makedirs(proof_dir, exist_ok=True)
                            proof_path = os.path.join(proof_dir, f"proof_formation_ratio_{ratio_percent}.png")
                            cv2.imwrite(proof_path, self._capture_screenshot())
                            print(f"[MonsterTask] Saved ratio proof: {proof_path}")
                        except Exception as e:
                            print(f"[MonsterTask] Could not save proof screenshot: {e}")
                else:
                    current_index = getattr(self, 'current_fleet_index', 1)
                    print(f"[MonsterTask] Fleet {current_index}/{fleet_count}: using 100% remaining troops")

        # 8. Click Set Out
        sc_pre_setout = self._recent_screenshot()
        oom_detected, oom_reason = self._detect_out_of_mobility(sc_pre_setout)
        retries = 0
        while oom_reason == "not_detected" and retries < 2:
            time.sleep(0.25)
            sc_pre_setout = self._capture_screenshot()
            oom_detected, oom_reason = self._detect_out_of_mobility(sc_pre_setout)
            retries += 1
        if oom_detected:
            print(f"[MonsterTask] OUT_OF_MOBILITY detected ({oom_reason}). Aborting before Set Out.")
            self._press_esc()
            self._ensure_world_map()
            return MonsterResult.OUT_OF_MOBILITY
        if oom_reason == "not_detected":
            print("[MonsterTask] Mobility counter unreadable on Formation; refusing Set Out.")
            self._press_esc()
            self._ensure_world_map()
            return MonsterResult.TRANSITION_FAILED
        print(f"[MonsterTask] Clicking Set Out at {set_out_center}")
        self._click_set_out(set_out_center)

        # 8b. Verify Dispatch Transition & Queue Full / Out of Mobility Guards
        start_disp = time.time()
        dispatched = False
        while time.time() - start_disp < 10.0:
            sc = self._recent_screenshot()
            if self._detect_queue_full(sc):
                print("[MonsterTask] QUEUE_FULL detected after Set Out.")
                return self._handle_queue_full()

            busy = screens.find_target_busy(sc)
            if busy is not None:
                return self._leave_busy_monster(busy)

            warn_detected, warn_pos = self._detect_battle_power_warning(sc)
            if warn_detected and warn_pos != (0, 0):
                print(f"[MonsterTask] Low Combat Power warning detected in dispatch loop! Clicking 'Kiên quyết xuất phát' at {warn_pos}...")
                self.adapter.click(warn_pos[0], warn_pos[1])
                time.sleep(1.0)
                continue

            # Reading the mobility counter takes seconds when there is none, so
            # look for the World Map (fleet has left) first.
            st, _ = self._detect_state(sc)
            radar_m, _ = self.frames["world_map_ready"].detect(sc) if "world_map_ready" in self.frames else (False, 1.0)
            if st == MonsterGameState.WORLD_MAP_READY or radar_m:
                dispatched = True
                self.attacked_level = self.found_level
                if self.auto is not None:
                    self.auto.sent(self.search_level)
                MONSTER_CLAIMS.confirm(self._claim_owner())
                break

            oom_detected, oom_reason = self._detect_out_of_mobility(sc)
            if oom_detected:
                print(f"[MonsterTask] OUT_OF_MOBILITY detected after Set Out ({oom_reason}). Aborting.")
                self._press_esc()
                self._ensure_world_map()
                return MonsterResult.OUT_OF_MOBILITY
            time.sleep(0.5)

        if not dispatched:
            # Check if formation screen is still open (insufficient mobility to dispatch)
            sc_fail = self._capture_screenshot()
            form_open, _, _ = self._detect_formation_screen(sc_fail)
            oom_det, _ = self._detect_out_of_mobility(sc_fail)
            if form_open or oom_det:
                print("[MonsterTask] Formation screen still open after Set Out -> OUT_OF_MOBILITY.")
                self._press_esc()
                self._ensure_world_map()
                return MonsterResult.OUT_OF_MOBILITY

            print("[MonsterTask] Dispatch transition failed. Formation still open?")
            self._press_esc()
            self._ensure_world_map()
            return MonsterResult.TRANSITION_FAILED

        if not wait_march:
            print("[MonsterTask] Fleet dispatched successfully. Returning immediately (wait_march=False).")
            self.last_world_state = MonsterGameState.WORLD_MAP_READY
            self.attacked_level = self.found_level
            return MonsterResult.SUCCESS

        # 9. Wait for March Completion
        march_timeout = getattr(self.config, "march_timeout", 600.0)
        poll_interval = getattr(self.config, "poll_interval", 3.0)
        returned = self._wait_for_march_completion(march_timeout, poll_interval)
        if not returned:
            print("[MonsterTask] Warning: March round-trip wait reached timeout ceiling.")

        # 10. Final recovery verification
        self._ensure_world_map()
        sc_final = self._capture_screenshot()
        st_final, _ = self._detect_state(sc_final)
        if st_final == MonsterGameState.WORLD_MAP_READY or returned:
            print("[MonsterTask] Monster attack lifecycle completed successfully.")
            self.last_world_state = MonsterGameState.WORLD_MAP_READY
            self.attacked_level = self.found_level
            return MonsterResult.SUCCESS
        else:
            return MonsterResult.TRANSITION_FAILED

    # --- Level: locked cards, busy monsters, automatic level ---------------------

    @staticmethod
    def _is_locked_card(screenshot, atk_cx: int, atk_cy: int) -> bool:
        return isinstance(screenshot, np.ndarray) and screenshot.ndim == 3 \
            and screens.is_quick_find(screenshot, (atk_cx, atk_cy))

    def _leave_locked_monster(self, screenshot, atk_cx: int, atk_cy: int) -> MonsterResult:
        """The card offers "Tìm nhanh": go down to the highest open level."""
        level = int(self.search_level)
        opened = screens.read_unlock_level(screenshot, (atk_cx, atk_cy))
        if opened is None or opened >= level:
            opened = level - 1
        opened = max(1, opened)
        print(f"[MonsterTask] Level {level} is not open yet (\"Tìm nhanh\"). Highest open level: {opened}.")
        self._level_cap = opened
        self._next_level = self.auto.locked(opened) if self.auto is not None else opened
        self._press_esc()
        self._ensure_world_map()
        return MonsterResult.TRANSITION_FAILED

    def _leave_busy_monster(self, cancel) -> MonsterResult:
        """Another player's fleet is on its way there: cancel and keep away from this monster."""
        print(f"[MonsterTask] Somebody is already marching to this monster. Cancelling at {cancel}.")
        self.adapter.click(*cancel)
        self._last_frame = None
        time.sleep(1.0)
        coords = getattr(self, "_claimed_coords", None)
        if coords is not None:
            self._release_claim()
            other = f"player:{self._claim_owner()}"
            if MONSTER_CLAIMS.claim(other, coords):
                MONSTER_CLAIMS.confirm(other)
        if self._detect_formation_screen(self._capture_screenshot())[0]:
            self._press_esc()
        self._ensure_world_map()
        return MonsterResult.TRANSITION_FAILED

    def _read_level_limit(self) -> Optional[int]:
        """Highest open level written in the search panel; None when not read the same twice."""
        for _ in range(2):
            limit = screens.read_limit(self._capture_screenshot())
            if limit is not None:
                return limit
        return None

    def _level_to_attack(self) -> int:
        """Level for this dispatch; the search panel is open."""
        wanted = int(self.config.configured_level)
        if self.auto is not None:
            remaining = getattr(self, "current_remaining_fleets", None) or 1
            plan = getattr(self, "_dispatch_plan_size", None) or 1
            # The last fleet of a round takes what the others left: only this one tries a higher level.
            return self.auto.pick(self._read_level_limit(), plan,
                                  last_fleet=remaining == 1 and self.auto.last_of_round(plan))
        if self._level_cap is None or wanted <= self._level_cap:
            return wanted
        # A win opens the next level, so look again before every dispatch.
        self._level_cap = max(self._level_cap, self._read_level_limit() or 0)
        return max(1, min(wanted, self._level_cap) - self._level_drop)

    def _try_lower_level(self) -> bool:
        """The wanted level is not open yet and none of the highest open level is nearby: one level lower."""
        if self._level_cap is None or int(self.config.configured_level) <= self._level_cap \
                or self._level_drop >= MAX_LEVEL_DROP or self._level_cap - self._level_drop <= 1:
            return False
        self._level_drop += 1
        return True

    def _read_card_power(self, screenshot, atk_cx: int, atk_cy: int) -> None:
        card = screens.read_card(screenshot, (atk_cx, atk_cy))
        if card.power is None:
            card = screens.read_card(self._capture_screenshot(), (atk_cx, atk_cy))
        self._card_power = card.power if card.level == self.search_level else None
        if self._card_power is not None:
            self.auto.powers.learn(card.level, card.power)
            if self.auto.powers.power(card.level) != card.power:
                self._card_power = None     # the monster's weapon can cover a digit: 65,500 was read as 5,500

    def _read_formation(self) -> "screens.Formation":
        """Formation header; empty when the formation screen is not there."""
        form = screens.Formation(None, None, None, None)
        for _ in range(2):
            screenshot = self._capture_screenshot()
            if self._detect_formation_screen(screenshot)[0]:
                form = screens.read_formation(screenshot)
                if None not in (form.power, form.troops, form.percent):
                    break
            time.sleep(0.4)
        return form

    def _toggle_titan(self, slot, ticked: bool) -> bool:
        """Tap a titan until it is (un)ticked; the formation screen must be there."""
        for _ in range(2):
            screenshot = self._capture_screenshot()
            if not self._detect_formation_screen(screenshot)[0]:
                return False
            if (screens.ticked_titan(screenshot) == slot) == ticked:
                return True
            self.adapter.click(*slot)
            time.sleep(1.0)
        screenshot = self._capture_screenshot()
        return self._detect_formation_screen(screenshot)[0] and (screens.ticked_titan(screenshot) == slot) == ticked

    def _prepare_auto_fleet(self) -> bool:
        """Share the troops, then ask whether this fleet should fight this monster. False: leave the formation."""
        remaining = getattr(self, "current_remaining_fleets", None) or 1
        self._share[remaining] = split_evenly(self.adapter, remaining, self._read_formation, sleep_fn=time.sleep,
                                              first=self._share.get(remaining),
                                              most=int(self._fair_troops) if self._fair_troops else None)
        if self._share[remaining] is None:
            print("[MonsterTask] Troop share not confirmed; not sending this fleet.")
            return False
        form = self._read_formation()
        self._note_fair_share(form, remaining)
        power = form.power
        estimate, slot = power, None
        if self.auto.needs_estimate and remaining > 1 and power is not None:
            # Only the first fleet gets the best titan: its power without one stands for the last fleet.
            slot = screens.ticked_titan(self._capture_screenshot())
            if slot is not None:
                estimate = self._read_formation().power if self._toggle_titan(slot, False) else None
        level = self.auto.decide(int(self.search_level), power, estimate, self._card_power)
        if level is not None:
            self._next_level = level
            return False
        if slot is not None and not self._toggle_titan(slot, True):
            print("[MonsterTask] The titan could not be selected again; not sending this fleet.")
            return False
        return self._detect_formation_screen(self._capture_screenshot())[0]

    def _note_fair_share(self, form, remaining: int) -> None:
        """Remember the troops of one fleet when all are equal, so that no fleet takes the part of the next one."""
        if not form.troops:
            return
        home = form.troops * 100 / (self._share[remaining] or 100)
        if self._fair_troops is None:
            if remaining > 1:
                self._fair_troops = home / remaining
        elif remaining == 1 and self._share[remaining] == 100 and home < self._fair_troops:
            # Troops were lost: spread what is missing over all fleets.
            self._fair_troops -= (self._fair_troops - home) / max(1, self._dispatch_plan_size or 1)

    def _on_world_map(self, screenshot) -> bool:
        return self._detect_state(screenshot)[0] == MonsterGameState.WORLD_MAP_READY

    def _settle_reports(self) -> None:
        """Read win/loss of the fleets sent and update the level. Never fails the task.

        Fights that are not over yet stay in the ledger for the next reading; after 15 minutes
        a missing report counts as unknown (the level stays, nothing higher is tried).
        """
        ledger = self.auto.ledger
        sent = ledger.pending()
        if not sent:
            return
        final = ledger.clock() - max(s["at"] for s in sent) > FLEET_WAIT_CEILING_S
        rows = None
        try:
            reader = MonsterReports(self.adapter, self._capture_screenshot, self._on_world_map,
                                    lambda: self._ensure_world_map()[0])
            rows = reader.read(lambda found: match_reports(sent, found, ledger.clock())[1])
        except Exception as exc:
            check = getattr(self.adapter, "check_cancelled", None)
            if callable(check):
                check()  # raises when the user pressed Stop
            print(f"[MonsterTask] Reading the battle reports failed: {exc}")
        self._session_level_set = None
        self._last_frame = None
        known = ledger.settle(rows, final=final)
        print(f"[MonsterTask] Battle results {'read' if known else 'not known yet' if not final else 'unknown'}: "
              f"{ledger.describe()}")

    def _wait_for_last_fights(self, tracker, max_wait: float = LAST_FIGHTS_WAIT_S) -> None:
        """Wait until no visible monster fleet is on its way out any more."""
        deadline = time.monotonic() + max_wait
        while time.monotonic() < deadline and self._not_cancelled():
            screenshot = self._capture_screenshot()
            if not self._on_world_map(screenshot):
                return
            out = [r["seconds"] for r in read_march_rows(screenshot, ocr_reader=tracker.ocr_reader)
                   if r["seconds"] is not None and not is_gather_row(r) and "quay" not in r["text"].lower()]
            if not out:
                return
            time.sleep(min(max(out) + 3.0, max(1.0, deadline - time.monotonic())))

    def run(self, wait_march: bool = True) -> MonsterResult:
        """
        Run the complete Monster attack task.

        Args:
            wait_march: If True, waits for march round-trip completion (standard run).
                        If False, returns SUCCESS as soon as fleet dispatch is verified.

        Returns:
            MonsterResult indicating the outcome
        """
        print(f"[MonsterTask] Starting Monster search for level {self.configured_level}")

        self.configured_level = self.config.configured_level
        self.current_level = self.config.configured_level
        self.search_level = self.config.configured_level
        self.found_level = None
        self.attacked_level = None
        self._claim_conflicts = 0
        self._tap_depth = 2.8
        self._next_level = None

        # Validate level
        if not (1 <= self.config.configured_level <= 35):
            print(f"[MonsterTask] Invalid level: {self.config.configured_level}")
            self.last_world_state = None
            return MonsterResult.INVALID_LEVEL

        # Ensure we're on World Map Ready
        success, state = self._ensure_world_map()
        if not success:
            print(f"[MonsterTask] Failed to reach World Map Ready. State: {state}")
            self.last_world_state = state
            return MonsterResult.MAIN_CITY_UNREACHABLE

        # Open Resource Search
        found, state = self._open_resource_search()
        if not found:
            print(f"[MonsterTask] Failed to open Resource Search. State: {state}")
            self.last_world_state = state
            return MonsterResult.TRANSITION_FAILED

        # Handle remembered-tab branch:
        # MONSTER_SEARCH_BASE = Monster Report already active (skip selection)
        # RESOURCE_SEARCH_BASE = generic Resource Search active (select MR)
        if state == MonsterGameState.MONSTER_SEARCH_BASE:
            print(f"[MonsterTask] Monster Report already active (remembered tab)")
        elif state == MonsterGameState.RESOURCE_SEARCH_BASE:
            if not self._select_monster_report():
                print(f"[MonsterTask] Failed to select Monster Report")
                self.last_world_state = state
                return MonsterResult.TRANSITION_FAILED
        else:
            print(f"[MonsterTask] Unexpected state after Radar: {state.value}")
            self.last_world_state = state
            return MonsterResult.TRANSITION_FAILED

        # Verify MONSTER_SEARCH_BASE
        found, score = self._verify_monster_search_base()
        if not found:
            print(f"[MonsterTask] MONSTER_SEARCH_BASE not detected (score={score:.4f})")
            self.last_world_state = state
            return MonsterResult.TRANSITION_FAILED

        print(f"[MonsterTask] MONSTER_SEARCH_BASE detected (score={score:.4f})")

        self.configured_level = self.current_level = self.search_level = self._level_to_attack()

        # Set configured level once per run_loop session; standalone run() always sets it.
        already_set = self._in_run_loop and self._session_level_set == self.configured_level
        if already_set:
            print(f"[MonsterTask] Level {self.configured_level} is already set in this session")
        else:
            if not self._set_level(self.configured_level):
                print(f"[MonsterTask] Failed to set level {self.configured_level}")
                self.last_world_state = MonsterGameState.MONSTER_SEARCH_BASE
                return MonsterResult.TRANSITION_FAILED
            if self._in_run_loop:
                self._session_level_set = self.configured_level

        print(f"[MonsterTask] Level set to {self.configured_level}")

        # Search and attack only at the configured level.
        self.current_level = self.configured_level
        self.search_level = self.configured_level
        while True:
            print(f"[MonsterTask] Searching at level {self.search_level}")

            # Scan current level (Attempt 1)
            if not self._verify_exact_search_level():
                print(f"[MonsterTask] Pre-scan quality gate failed for level {self.search_level}")
                self.last_world_state = MonsterGameState.MONSTER_SEARCH_BASE
                return MonsterResult.TRANSITION_FAILED
            result_state, score = self._scan_level()

            # Retry once at the SAME level if not found before decreasing level
            if result_state != MonsterGameState.MONSTER_SEARCH_FOUND:
                print(f"[MonsterTask] Not found at level {self.current_level} (attempt 1). Retrying Go at same level...")
                sc_retry = self._capture_screenshot()
                st_retry, _ = self._detect_state(sc_retry)
                if st_retry != MonsterGameState.MONSTER_SEARCH_BASE:
                    print(f"[MonsterTask] Re-opening search panel for retry...")
                    self._open_resource_search()
                    self._verify_monster_search_base()

                # Scan current level (Attempt 2)
                if not self._verify_exact_search_level():
                    print(f"[MonsterTask] Pre-scan quality gate failed for retry level {self.search_level}")
                    self.last_world_state = MonsterGameState.MONSTER_SEARCH_BASE
                    return MonsterResult.TRANSITION_FAILED
                result_state, score = self._scan_level()

            if result_state == MonsterGameState.MONSTER_SEARCH_FOUND:
                self.found_level = self.search_level
                print(f"[MonsterTask] FOUND at level {self.found_level} (score={score:.4f})")
                self.last_world_state = MonsterGameState.MONSTER_SEARCH_FOUND
                if getattr(self.config, "search_only", False):
                    return MonsterResult.FOUND
                target_found = True
                failures = 0
                for _ in range(3 + MAX_LEVEL_CHANGES):
                    # Attack only what a search just found: whatever is on screen
                    # after a failed recovery (e.g. a full-screen ad) is not a monster.
                    if target_found:
                        self._next_level = None
                        result = self._attack_unclaimed(wait_march)
                        if result != MonsterResult.TRANSITION_FAILED:
                            return result
                    if target_found and self._next_level is not None:
                        # Not a failure: this fleet belongs on another level.
                        self.configured_level = self._next_level
                        self._session_level_set = None
                        print(f"[MonsterTask] Searching again at level {self.configured_level}.")
                    else:
                        failures += 1
                        if failures == 3:
                            return MonsterResult.TRANSITION_FAILED
                        print("[MonsterTask] Attack landmark not verified (misclick). Escaped to World Map, retrying search at same level...")
                    target_found = False
                    self.current_level = self.configured_level
                    self.search_level = self.configured_level
                    ok, _ = self._ensure_world_map()
                    if not ok:
                        continue
                    opened, retry_state = self._open_resource_search()
                    if not opened:
                        continue
                    if retry_state == MonsterGameState.RESOURCE_SEARCH_BASE:
                        if not self._select_monster_report():
                            continue
                    elif retry_state != MonsterGameState.MONSTER_SEARCH_BASE:
                        continue
                    if not self._verify_monster_search_base()[0]:
                        continue
                    if not self._verify_exact_search_level():
                        if not self._set_level(self.configured_level) or not self._verify_exact_search_level():
                            continue
                    if self._in_run_loop:
                        self._session_level_set = self.configured_level
                    retry_state, retry_score = self._scan_level()
                    if retry_state != MonsterGameState.MONSTER_SEARCH_FOUND:
                        self.current_level = self.configured_level
                        self.search_level = self.configured_level
                        return MonsterResult.MONSTER_NOT_FOUND
                    self.found_level = self.configured_level
                    print(f"[MonsterTask] FOUND at level {self.found_level} (score={retry_score:.4f})")
                    target_found = True
                return MonsterResult.TRANSITION_FAILED

            # Not found at this level after retry
            print(f"[MonsterTask] Not found at level {self.current_level} after retry")

            print(f"[MonsterTask] Not found at configured level {self.configured_level} after retry")
            self.current_level = self.configured_level
            self.search_level = self.configured_level
            self.last_world_state = MonsterGameState.MONSTER_SEARCH_BASE
            return MonsterResult.MONSTER_NOT_FOUND

        # Should not reach here
        self.last_world_state = MonsterGameState.UNKNOWN
        return MonsterResult.UNKNOWN_STATE

    def run_dispatch(self) -> MonsterResult:
        """
        Execute single search -> attack -> formation -> set out -> dispatch verification.

        Returns MonsterResult.SUCCESS immediately when fleet has set out without waiting for march return.
        """
        return self.run(wait_march=False)

    @staticmethod
    def formation_plan(dispatch_number: int, plan_size: int):
        """Formation action for one dispatch: ("full",) | ("save", slot, ratio) | ("select", slot).

        plan_size = fleets sendable at the start of the run (free slots).
        - 1 fleet : 100% remaining troops.
        - 2 fleets: #1 split 50% and save slot 1; #2 100% (keeps the Queen
          titan, which a slot-1 copy would drop); later odd/even repeat.
        - >=3     : #1 split 100/N% save slot 1; #2 split 100/(N-1)% save
          slot 2 (2nd formation with the Queen); #3+ select slot 1.
        """
        n = max(1, int(plan_size or 1))
        k = max(1, int(dispatch_number or 1))
        if n == 1:
            return ("full",)
        if n == 2:
            if k % 2 == 1:
                return ("save", 1, 50) if k == 1 else ("select", 1)
            return ("full",)
        if k == 1:
            return ("save", 1, calculate_fleet_ratio(remaining_fleets=n))
        if k == 2:
            return ("save", 2, calculate_fleet_ratio(remaining_fleets=n - 1))
        return ("select", 1)

    def _observe_total_marches(self, tracker, attempts: int = 4, interval: float = 1.0) -> Optional[int]:
        """Count every march on the World Map (2 visible bars + hidden "X More").

        A count is accepted only when two consecutive WORLD_MAP_READY frames
        agree. Returns None when no stable reading is obtained.
        """
        previous = None
        for attempt in range(max(1, attempts)):
            if getattr(self, "check_cancelled", None) and self.check_cancelled():
                return None
            sc = self._capture_screenshot()
            state, _ = self._detect_state(sc)
            current = tracker.count_active_fleets(sc) if state == MonsterGameState.WORLD_MAP_READY else None
            if current is not None and current == previous:
                return current
            if current is None and state == MonsterGameState.WORLD_MAP_READY:
                close_broadcast(self.adapter, sc)
            previous = current
            if attempt + 1 < attempts:
                time.sleep(interval)
        return None

    def _not_cancelled(self, _frame=None) -> bool:
        return not (getattr(self, "check_cancelled", None) and self.check_cancelled())

    # Called with the seconds until a fleet is home; runs other tasks of the
    # script. True = did something, False = nothing left, None = stop.
    run_while_waiting = None

    def _seconds_until_fleet_home(self, tracker, screenshot) -> float:
        """Earliest time one of our fleets can be home, from the march bars."""
        etas = []
        for row in read_march_rows(screenshot, ocr_reader=tracker.ocr_reader):
            if row["seconds"] is None or is_gather_row(row):
                continue
            # On the way out it still has to drive back at least as long.
            returning = "quay" in row["text"].lower()
            etas.append(row["seconds"] * (1 if returning else 2))
        return float(min(etas)) if etas else AWAY_UNREADABLE_S

    def _fleet_wait_extension(self, tracker, waited: float) -> float:
        """Seconds to keep waiting for our fleets after march_timeout ran out.

        march_timeout is often shorter than a round trip, which ended the task
        with mobility left. The march countdowns tell how long it really takes.
        Returns 0 when the wait should end.
        """
        rows = []
        screenshot = self._capture_screenshot()
        if self._detect_state(screenshot)[0] == MonsterGameState.WORLD_MAP_READY:
            rows = read_march_rows(screenshot, ocr_reader=tracker.ocr_reader)
        etas = [r["seconds"] for r in rows if r["seconds"] is not None and not r["gathering"]]
        if etas:
            wait, ceiling = min(etas) + 15.0, FLEET_WAIT_CEILING_S
        else:
            wait, ceiling = 30.0, FLEET_WAIT_CEILING_UNREADABLE_S
        extension = max(0.0, min(wait, ceiling - waited))
        print(f"[MonsterLoop] Waited {waited:.0f}s for a fleet; marches={[r['text'] for r in rows]} "
              f"-> waiting {extension:.0f}s more (ceiling {ceiling:.0f}s).")
        return extension

    def run_loop(self, max_dispatches: Optional[int] = None) -> MonsterLoopResult:
        """Dispatch loop (see _run_loop); with auto_level the last results are read afterwards."""
        result = self._run_loop(max_dispatches)
        if (self.auto is not None and self.auto.ledger.pending()
                and result.terminal_reason not in (MonsterResult.STOPPED, MonsterResult.MAIN_CITY_UNREACHABLE)
                and self._not_cancelled()):
            self._wait_for_last_fights(getattr(self, "fleet_tracker", None) or FleetTracker())
            self._settle_reports()
        return result

    def _run_loop(self, max_dispatches: Optional[int] = None) -> MonsterLoopResult:
        """
        Coordinate the multi-dispatch monster attack loop.

        ``max_dispatches`` values of ``None`` or less than or equal to zero
        denote unlimited dispatches; the loop then continues until mobility is
        exhausted, a stop condition is encountered, or an error occurs.

        Runs repeated dispatches until:
        - max_dispatches reached (returns SUCCESS)
        - OUT_OF_MOBILITY encountered (stops immediately)
        - QUEUE_FULL or NO_TROOPS: waits for active fleet return via FleetTracker; if returned, resumes loop
        - fleet_count is the cap on ALL marches on the World Map (monster + other
          tasks such as gather, read as 2 bars + "X Nhiều hơn"). Nothing is
          dispatched before that count is known; at start, if the map already
          holds >= fleet_count marches the task ends at once (QUEUE_FULL) without
          any click. Otherwise only fleet_count - on_map fleets are sent, and
          before each further dispatch it waits until the total drops below
          fleet_count: march_timeout, then as long as the march countdowns say
          (see _fleet_wait_extension).
        - Unrecoverable error (MONSTER_NOT_FOUND, TRANSITION_FAILED, etc.): stops and returns terminal reason
        """
        self._in_run_loop = True
        self._session_level_set = None
        self._level_drop = 0
        self._dispatch_plan_size = None
        self._fair_troops = None
        self.current_dispatch_number = None
        try:
            success_wm, wm_state = self._ensure_world_map()
            if not success_wm:
                print(f"[MonsterLoop] Failed to reach WORLD_MAP_READY. State: {wm_state}")
                return MonsterLoopResult(total_dispatches=0, terminal_reason=MonsterResult.MAIN_CITY_UNREACHABLE)
            raw_limit = max_dispatches if max_dispatches is not None else getattr(self.config, 'max_dispatches', None)
            limit = raw_limit if (raw_limit is not None and raw_limit > 0) else None
            fleet_count = getattr(self.config, 'fleet_count', None)
            if self.auto is not None and fleet_count is not None:
                fleet_count = min(fleet_count, self.auto.ledger.march_limit() or fleet_count)
            tracker = getattr(self, 'fleet_tracker', None) or FleetTracker()
            poll_interval = getattr(self.config, 'poll_interval', 5.0)
            dispatch_count = 0
            consecutive_transition_failures = 0
            time_limit = max(0.0, float(getattr(self.config, 'max_minutes', 0) or 0)) * 60.0
            loop_start = time.monotonic()       # moved on by the time other tasks take

            def _time_is_up(ahead: float = 0.0) -> bool:
                return bool(time_limit and dispatch_count and time.monotonic() - loop_start + ahead >= time_limit)

            # Marches already on the map before this task (gather etc.). Read
            # as visible bars + hidden "X Nhiều hơn" count, confirmed twice.
            # fleet_count caps ALL marches on the map, so no fleet is sent
            # before this count is known (the gate below re-confirms it).
            print(f"[MonsterLoop] Config: fleet_count={fleet_count}, march_timeout={getattr(self.config, 'march_timeout', None)}, "
                  f"poll_interval={poll_interval}, max_dispatches={raw_limit}, level={getattr(self.config, 'configured_level', None)}, "
                  f"use_preset={getattr(self.config, 'use_preset', None)}, override_preset={getattr(self.config, 'override_preset', None)}")
            start_active = self._observe_total_marches(tracker) if fleet_count is not None else None
            print(f"[MonsterLoop] Start: {start_active} march(es) already on the map, fleet_count={fleet_count}.")
            if fleet_count is not None and start_active is not None and start_active >= fleet_count:
                print(f"[MonsterLoop] No free fleet at start ({start_active}/{fleet_count} on map). "
                      "Ending Monster task without dispatching.")
                return MonsterLoopResult(total_dispatches=0, terminal_reason=MonsterResult.QUEUE_FULL,
                                         start_active_fleets=start_active)

            if self.auto is not None:
                # Fleets of the last run whose results were not there yet.
                self._settle_reports()

            # Marches the next look at the map should show: a single frame that
            # shows them all is enough proof, fewer needs a second look.
            expected_active = start_active

            def _result(reason):
                return MonsterLoopResult(total_dispatches=dispatch_count, terminal_reason=reason,
                                         start_active_fleets=start_active)

            def _out_of_time():
                """Like the end of the mobility: the fleets still out come home while the script goes on."""
                print(f"[MonsterLoop] Time limit of {time_limit / 60:g} min reached after {dispatch_count} dispatches.")
                if getattr(self.config, "wait_home_at_end", True):
                    tracker.wait_for_all_fleets_return(self.adapter, poll_interval=poll_interval,
                                                       cancel_check=getattr(self, "check_cancelled", None))
                self._ensure_world_map()
                return _result(MonsterResult.TIME_LIMIT)

            while True:
                if limit is not None and dispatch_count >= limit:
                    return _result(MonsterResult.SUCCESS)
                if _time_is_up():
                    return _out_of_time()

                # Proactive queue check: measure active fleets on World Map
                if fleet_count is not None:
                    timeout_val = getattr(self.config, 'march_timeout', 600.0)
                    timeout = float(timeout_val if timeout_val is not None and timeout_val > 0 else 600.0)
                    fleet_gate_start = time.monotonic()
                    fleet_gate_deadline = fleet_gate_start + timeout
                    consecutive_free = 0
                    consecutive_unknown = 0
                    active = None

                    # A slot is usable only after two consecutive WORLD_MAP_READY
                    # observations agree that the active count is below the limit.
                    while consecutive_free < 2:
                        # Check for stop / cooperative cancellation
                        if getattr(self, "check_cancelled", None) and self.check_cancelled():
                            print("[MonsterLoop] Stop requested. Terminating loop cleanly.")
                            return _result(MonsterResult.STOPPED)

                        sc_verify = self._recent_screenshot()
                        verify_state, _ = self._detect_state(sc_verify)
                        if verify_state == MonsterGameState.WORLD_MAP_READY:
                            active = tracker.count_active_fleets(sc_verify)
                            consecutive_unknown = 0
                        else:
                            active = None
                            consecutive_unknown += 1
                            if consecutive_unknown >= 2:
                                self._ensure_world_map()
                                consecutive_unknown = 0

                        if active is not None and active < fleet_count:
                            consecutive_free += 1
                            as_expected = expected_active is not None and active >= expected_active
                            if consecutive_free >= 2 or as_expected:
                                print(f"[MonsterLoop] Confirmed free fleet slot: {active}/{fleet_count} on map "
                                      f"(expected {expected_active}).")
                                break
                            # A fleet came home, or the bar of the one just sent is
                            # not drawn yet: give it time to show up.
                            time.sleep(2.0 if expected_active is not None else 1.0)
                            continue

                        consecutive_free = 0
                        remaining = fleet_gate_deadline - time.monotonic()
                        if remaining <= 0:
                            # Fleets this task sent do come home; keep waiting for them.
                            extension = (self._fleet_wait_extension(tracker, time.monotonic() - fleet_gate_start)
                                         if dispatch_count > 0 else 0.0)
                            if extension > 0:
                                fleet_gate_deadline = time.monotonic() + extension
                                continue
                            print(f"[MonsterLoop] Timeout waiting for fleet return (gate {timeout:.0f}s expired, "
                                  f"last active={active}/{fleet_count}, dispatched={dispatch_count}).")
                            return _result(MonsterResult.TIMEOUT)

                        if active is None and verify_state == MonsterGameState.WORLD_MAP_READY \
                                and close_broadcast(self.adapter, sc_verify):
                            time.sleep(1.0)
                            continue

                        if active is None:
                            print("[MonsterLoop] Fleet state UNKNOWN; fail-closed while waiting for WORLD_MAP_READY.")
                            time.sleep(min(poll_interval, remaining))
                            continue

                        if self.run_while_waiting is not None:
                            home_in = self._seconds_until_fleet_home(tracker, sc_verify)
                            if home_in >= MIN_AWAY_S:
                                print(f"[MonsterLoop] All fleets out, first one home in about {home_in:.0f}s. "
                                      "Running other tasks meanwhile.")
                                away_from = time.monotonic()
                                worked = self.run_while_waiting(home_in)
                                loop_start += time.monotonic() - away_from
                                if worked is None:
                                    return _result(MonsterResult.STOPPED)
                                if worked:
                                    # Back from other screens: look at everything again.
                                    self._session_level_set = None
                                    self._last_frame = None
                                    expected_active = None
                                    self._ensure_world_map()
                                    fleet_gate_start = time.monotonic()
                                    fleet_gate_deadline = fleet_gate_start + timeout
                                    continue
                                self.run_while_waiting = None

                        if time_limit and dispatch_count and (
                                _time_is_up() or _time_is_up(self._seconds_until_fleet_home(tracker, sc_verify))):
                            return _out_of_time()       # the next fleet would only be home after the limit

                        print(f"[MonsterLoop] All {fleet_count} fleets occupied ({active} on map). "
                              f"Waiting for a fleet to return at WORLD_MAP_READY ({poll_interval}s polling)...")
                        returned, now_active = tracker.wait_for_fleet_return(
                            self.adapter,
                            initial_count=active,
                            timeout=remaining,
                            poll_interval=poll_interval,
                            cancel_check=getattr(self, "check_cancelled", None),
                            world_map_check=lambda screen: self._detect_state(screen)[0] == MonsterGameState.WORLD_MAP_READY,
                            on_covered=self._uncover_map,
                        )
                        if returned:
                            # Already confirmed by two looks at the map.
                            expected_active = now_active
                        else:
                            if getattr(self, "check_cancelled", None) and self.check_cancelled():
                                print("[MonsterLoop] Stop requested. Terminating loop cleanly.")
                                return _result(MonsterResult.STOPPED)
                            if dispatch_count > 0:
                                # The deadline check above decides whether to extend.
                                continue
                            print(f"[MonsterLoop] Timeout waiting for fleet return (gate {timeout:.0f}s expired, "
                                  f"last active={active}/{fleet_count}, dispatched={dispatch_count}).")
                            return _result(MonsterResult.TIMEOUT)

                    # Dynamic troop ratio calculation based on free fleet slots
                    # (fleet_count minus every march on the map):
                    expected_active = active
                    s_free = max(1, fleet_count - active)
                    self.current_remaining_fleets = s_free
                    if self._dispatch_plan_size is None:
                        # Fleets sendable this run (gather marches carry no titan,
                        # so the preset plan follows the free count).
                        self._dispatch_plan_size = s_free
                    self.current_dispatch_number = dispatch_count + 1
                    self.current_fleet_index = (dispatch_count % fleet_count) + 1
                    ratio_val = calculate_fleet_ratio(remaining_fleets=s_free)
                    ratio_str = f"{ratio_val}%" if ratio_val is not None else "100%"
                    print(f"[MonsterLoop] Active fleets: {active}/{fleet_count} on map -> S_free = {s_free}. Next dispatch ratio: {ratio_str}")

                if self.auto is not None and self.auto.should_read():
                    self._settle_reports()

                result = self.run_dispatch()
                print(f"[MonsterLoop] run_dispatch #{dispatch_count + 1} -> {getattr(result, 'value', result)}")

                if result == MonsterResult.SUCCESS:
                    consecutive_transition_failures = 0
                elif result == MonsterResult.TRANSITION_FAILED:
                    if consecutive_transition_failures >= 2:
                        return _result(result)
                    consecutive_transition_failures += 1
                    self._press_esc()
                    self._ensure_world_map()
                    continue

                if result == MonsterResult.OUT_OF_MOBILITY:
                    if dispatch_count == 0:
                        print("[MonsterLoop] OUT_OF_MOBILITY on first dispatch (no fleets sent yet). Ending loop immediately without waiting for fleets.")
                        self._ensure_world_map()
                        return _result(result)
                    if not getattr(self.config, "wait_home_at_end", True):
                        print(f"[MonsterLoop] Out of mobility after {dispatch_count} dispatches. Leaving the last fleets to come home on their own.")
                        self._ensure_world_map()
                        return _result(result)
                    print(f"[MonsterLoop] Out of mobility after {dispatch_count} dispatches. Waiting for all fleets to return cleanly...")
                    tracker.wait_for_all_fleets_return(self.adapter, poll_interval=poll_interval, cancel_check=getattr(self, "check_cancelled", None))
                    self._ensure_world_map()
                    return _result(result)

                elif result in (MonsterResult.QUEUE_FULL, MonsterResult.NO_TROOPS):
                    if dispatch_count == 0:
                        print(f"[MonsterLoop] {result.value} on first dispatch (no fleets sent yet). Ending loop immediately without waiting for fleets.")
                        self._ensure_world_map()
                        return _result(result)

                    if (self.auto is not None and result == MonsterResult.QUEUE_FULL and fleet_count is not None
                            and expected_active and expected_active < fleet_count):
                        # The city cannot send as many fleets as configured: share the troops among those it can.
                        print(f"[MonsterLoop] This city sends at most {expected_active} march(es), not {fleet_count}.")
                        fleet_count = expected_active
                        # Marches of other tasks do not come from this plan.
                        planned = self._dispatch_plan_size or fleet_count
                        self._dispatch_plan_size = max(1, fleet_count - (start_active or 0))
                        if self._fair_troops:
                            self._fair_troops *= planned / self._dispatch_plan_size
                        self.auto.march_limit_found(fleet_count, self._dispatch_plan_size)

                    print(f"[MonsterLoop] {result.value}: Checking active fleets...")
                    active, _ = count_when_visible(tracker, self._capture_screenshot, check=self._not_cancelled,
                                                   adapter=self.adapter)
                    if active is None:
                        print("[MonsterLoop] March list stayed covered; ending loop.")
                        return _result(result)
                    if active > 0:
                        print(f"[MonsterLoop] Waiting for at least 1 of {active} active fleets to return ({poll_interval}s polling)...")
                        timeout_val = getattr(self.config, 'march_timeout', 600.0)
                        timeout = max(float(timeout_val if timeout_val is not None and timeout_val > 0 else 600.0), 180.0)
                        returned, remaining = tracker.wait_for_fleet_return(
                            self.adapter,
                            initial_count=active,
                            timeout=timeout,
                            poll_interval=poll_interval,
                            cancel_check=getattr(self, "check_cancelled", None),
                        )
                        if returned:
                            print(f"[MonsterLoop] Fleet returned! Active fleets now {remaining}. Continuing loop.")
                            continue
                        else:
                            time.sleep(2.0)
                            active_recheck, _ = count_when_visible(tracker, self._capture_screenshot, check=self._not_cancelled,
                                                                   adapter=self.adapter)
                            if active_recheck is not None and active_recheck < active:
                                print(f"[MonsterLoop] Settle re-check confirmed fleet returned! Active fleets now {active_recheck}.")
                                continue
                            print("[MonsterLoop] Timeout waiting for fleet return.")
                            return _result(result)
                    else:
                        print(f"[MonsterLoop] Zero active fleets and {result.value}. Ending loop.")
                        return _result(result)

                elif result == MonsterResult.SUCCESS:
                    dispatch_count += 1
                    if expected_active is not None:
                        expected_active += 1
                    print(f"[MonsterLoop] Dispatch #{dispatch_count} complete.")

                    if limit is not None and dispatch_count >= limit:
                        return _result(MonsterResult.SUCCESS)

                    if fleet_count is not None:
                        # Dispatch was verified on the World Map; the queue check
                        # above looks at the map again right away.
                        continue
                    time.sleep(2.0)  # Wait for formation window to close and march bar to render

                    # Verify return to WORLD_MAP_READY before beginning the next search cycle
                    success_wm, wm_state = self._ensure_world_map()
                    if not success_wm:
                        print(f"[MonsterLoop] Failed to verify WORLD_MAP_READY after dispatch #{dispatch_count}. State: {wm_state}")
                        return _result(MonsterResult.TRANSITION_FAILED)

                elif result == MonsterResult.MONSTER_NOT_FOUND and self.auto is not None and self.auto.not_found():
                    print("[MonsterLoop] No monster of this level nearby; looking for a lower one for this fleet.")
                    self._ensure_world_map()

                elif result == MonsterResult.MONSTER_NOT_FOUND and self.auto is None and self._try_lower_level():
                    print(f"[MonsterLoop] Level {self.config.configured_level} is not open yet and none of the open level "
                          "is nearby; looking one level lower.")
                    self._ensure_world_map()

                else:
                    # Terminal error (MONSTER_NOT_FOUND, TRANSITION_FAILED, etc.)
                    return _result(result)

        finally:
            self._in_run_loop = False
