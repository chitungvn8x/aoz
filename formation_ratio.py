"""
Formation Ratio Module - Shared utility for troop ratio adjustment on Formation screen.

Provides:
- calculate_fleet_ratio(fleet_count): Compute percentage ratio for N fleets.
- apply_formation_ratio(adapter, ratio_percent): Enter the ratio in the Formation screen input box.

Designed to be reusable by MonsterTask and GatherTask.
"""

import os
import time
from typing import Optional

import cv2
import numpy as np


def calculate_fleet_ratio(
    fleet_count: Optional[int] = None,
    current_fleet_index: int = 1,
    remaining_fleets: Optional[int] = None,
) -> Optional[int]:
    """
    Calculate the troop ratio percentage to enter on Formation screen.

    Accounts for the game's troop pool:
    The percentage on screen applies to the CURRENT TROOPS REMAINING IN THE CITY.
    Therefore, to divide total troops evenly among N fleets:
    - Fleet 1 of N: remaining = N fleets   -> ratio = round(100 / N)%
    - Fleet 2 of N: remaining = N-1 fleets -> ratio = round(100 / (N-1))%
    ...
    - Final fleet (remaining = 1): takes 100% of remaining troops -> return None (no adjustment needed).

    Examples:
    - 3 fleets total:
      - Fleet 1 (3 remaining): round(100 / 3) = 33%
      - Fleet 2 (2 remaining): round(100 / 2) = 50%
      - Fleet 3 (1 remaining): None (full remaining troops, clicks Set Out directly)

    - 4 fleets total:
      - Fleet 1 (4 remaining): 25%
      - Fleet 2 (3 remaining): 33%
      - Fleet 3 (2 remaining): 50%
      - Fleet 4 (1 remaining): None (100%)

    Args:
        fleet_count: Total configured fleets to split troops across (e.g. 2 to 10).
        current_fleet_index: 1-based index of current fleet being dispatched (1, 2, ...).
        remaining_fleets: Directly specify remaining fleets (overrides fleet_count / fleet_index).

    Returns:
        Integer percentage [1..100] to enter, or None if no adjustment is needed (100% full troops).

    Raises:
        ValueError: If fleet_count <= 0 or > 10, or remaining_fleets <= 0 or > 10.
    """
    if remaining_fleets is not None:
        rem = remaining_fleets
    elif fleet_count is not None:
        if fleet_count <= 0 or fleet_count > 10:
            raise ValueError(f"fleet_count must be in [1, 10], got {fleet_count}")
        if current_fleet_index < 1:
            raise ValueError(f"current_fleet_index must be >= 1, got {current_fleet_index}")
        rem = fleet_count - current_fleet_index + 1
    else:
        return None

    if rem <= 0 or rem > 10:
        raise ValueError(f"remaining_fleets must be in [1, 10], got {rem}")

    if rem <= 1:
        return None

    ratio = int(round(100.0 / rem))
    return max(1, min(100, ratio))


DIGIT_KEYCODES = {
    '0': 7, '1': 8, '2': 9, '3': 10, '4': 11,
    '5': 12, '6': 13, '7': 14, '8': 15, '9': 16,
}

import pickle


class FormationLandmarks:
    """
    Manages landmarks and dynamic UI coordinate extraction for the Formation screen.
    Strictly follows AOZ Landmark Policy:
    - Loads template images and pickle files from patterns/Gather.
    - Resolves multi-slot coordinates dynamically from composite bar landmarks:
        * frame_formation_save_floppy (7 preset buttons + floppy disk icon)
        * frame_formation_save_slots (7 save slot buttons in save dialog)
    - Resolves single landmarks:
        * frame_formation_slider_plus (slider [+] button)
        * frame_formation_percent_box (percentage input box)
        * frame_formation_confirm_overwrite (confirm overwrite modal button)
    """

    def __init__(self, pattern_dir: Optional[str] = None):
        if pattern_dir is None:
            pattern_dir = os.path.join(os.path.dirname(__file__), "patterns", "Gather")
        self.pattern_dir = pattern_dir
        self._landmarks = {}
        self._load_all()

    def _load_all(self):
        names = [
            "formation_slider_plus",
            "formation_percent_box",
            "formation_save_floppy",
            "formation_save_slots",
            "formation_confirm_overwrite",
        ]
        for name in names:
            p_png = os.path.join(self.pattern_dir, f"frame_{name}.png")
            p_pickle = os.path.join(self.pattern_dir, f"frame_{name}.pickle")
            data = {"png": None, "box": None}
            if os.path.exists(p_png):
                data["png"] = cv2.imread(p_png)
            if os.path.exists(p_pickle):
                try:
                    with open(p_pickle, "rb") as f:
                        p_data = pickle.load(f)
                    if "ref_box" in p_data:
                        data["box"] = p_data["ref_box"]
                    elif "rectangles" in p_data and "ref" in p_data["rectangles"]:
                        data["box"] = p_data["rectangles"]["ref"]
                    elif "click" in p_data:
                        data["box"] = p_data["click"]
                except Exception as e:
                    print(f"[FormationLandmarks] Error loading {p_pickle}: {e}")
            self._landmarks[name] = data

    def get_bounding_box(
        self,
        name: str,
        adapter=None,
        screenshot=None,
        screen_size: tuple = (400, 652),
    ) -> tuple:
        """
        Returns ((x1, y1), (x2, y2)) in pixel coordinates for the named landmark.
        Tries cv2.matchTemplate on screenshot if available; falls back to pickle ref_box.
        """
        data = self._landmarks.get(name, {})
        tmpl = data.get("png")
        sc = screenshot
        if sc is None and adapter is not None and hasattr(adapter, "capture_game_area"):
            try:
                sc = adapter.capture_game_area()
            except Exception:
                sc = None

        if sc is not None and tmpl is not None:
            try:
                res = cv2.matchTemplate(sc, tmpl, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                # Score <= 0.20 is considered a confident match
                if min_val <= 0.20:
                    x1, y1 = min_loc
                    h, w = tmpl.shape[:2]
                    return ((x1, y1), (x1 + w, y1 + h)), min_val
            except Exception:
                pass

        # Fallback to pickle ref_box
        ref_box = data.get("box")
        sw, sh = (sc.shape[1], sc.shape[0]) if sc is not None else screen_size
        if ref_box is not None:
            (rx1, ry1), (rx2, ry2) = ref_box
            x1 = int(round(rx1 * sw))
            y1 = int(round(ry1 * sh))
            x2 = int(round(rx2 * sw))
            y2 = int(round(ry2 * sh))
            return ((x1, y1), (x2, y2)), None

        # Ultimate fallback defaults if landmark files are absent
        defaults = {
            "formation_slider_plus": ((244, 611), (271, 638)),
            "formation_percent_box": ((101, 588), (176, 611)),
            "formation_save_floppy": ((135, 86), (398, 120)),
            "formation_save_slots": ((72, 324), (327, 360)),
            "formation_confirm_overwrite": ((206, 331), (344, 367)),
        }
        return defaults.get(name, ((0, 0), (0, 0))), None

    def get_slider_plus_coord(self, adapter=None, screenshot=None) -> tuple:
        """Center of the slider [+] button (frame_formation_slider_plus)."""
        box, _ = self.get_bounding_box("formation_slider_plus", adapter, screenshot)
        (x1, y1), (x2, y2) = box
        return ((x1 + x2) // 2, (y1 + y2) // 2)

    def get_percent_box_coord(self, adapter=None, screenshot=None) -> tuple:
        """Center of the ratio input box (frame_formation_percent_box)."""
        box, _ = self.get_bounding_box("formation_percent_box", adapter, screenshot)
        (x1, y1), (x2, y2) = box
        return ((x1 + x2) // 2, (y1 + y2) // 2)

    def get_preset_slot_coord(self, preset_index: int = 1, adapter=None, screenshot=None) -> tuple:
        """
        Center of preset slot 1..7 from the top formation bar (frame_formation_save_floppy).
        Composite landmark width: 263, height: 34.
        """
        box, _ = self.get_bounding_box("formation_save_floppy", adapter, screenshot)
        (x1, y1), (x2, y2) = box
        w = max(1, x2 - x1)
        h = max(1, y2 - y1)
        # Relative center X for preset i: 15.0 + (i - 1) * 36.0 (out of 263.0)
        cx = x1 + int(round(w * (15.0 + (preset_index - 1) * 36.0) / 263.0))
        cy = y1 + h // 2
        return (cx, cy)

    def get_save_floppy_coord(self, adapter=None, screenshot=None) -> tuple:
        """
        Center of floppy disk save icon at the far right of the top formation bar.
        Composite landmark width: 263, height: 34.
        """
        box, _ = self.get_bounding_box("formation_save_floppy", adapter, screenshot)
        (x1, y1), (x2, y2) = box
        w = max(1, x2 - x1)
        h = max(1, y2 - y1)
        cx = x1 + int(round(w * 248.0 / 263.0))
        cy = y1 + h // 2
        return (cx, cy)

    def get_save_dialog_slot_coord(self, slot_index: int = 1, adapter=None, screenshot=None) -> tuple:
        """
        Center of save slot 1..7 in the Save Dialog (frame_formation_save_slots).
        Composite landmark width: 255, height: 36.
        """
        box, _ = self.get_bounding_box("formation_save_slots", adapter, screenshot)
        (x1, y1), (x2, y2) = box
        w = max(1, x2 - x1)
        h = max(1, y2 - y1)
        # Relative center X for slot i: 17.0 + (i - 1) * 36.83 (out of 255.0)
        cx = x1 + int(round(w * (17.0 + (slot_index - 1) * 36.83) / 255.0))
        cy = y1 + h // 2
        return (cx, cy)

    def check_and_click_confirm_overwrite(self, adapter, sleep_fn=time.sleep) -> bool:
        """
        Checks if 'Thay thế trận hình đã có' overwrite confirmation modal appears.
        If found (score <= 0.15), clicks 'Xác nhận' button.
        If not found (slot was empty), returns True directly.
        """
        if not hasattr(adapter, "capture_game_area"):
            return True
        try:
            sc = adapter.capture_game_area()
            if sc is None:
                return True
            data = self._landmarks.get("formation_confirm_overwrite", {})
            tmpl = data.get("png")
            if tmpl is not None:
                res = cv2.matchTemplate(sc, tmpl, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                if min_val <= 0.15:
                    cx = min_loc[0] + tmpl.shape[1] // 2
                    cy = min_loc[1] + tmpl.shape[0] // 2
                    print(f"[formation_ratio] Overwrite confirmation detected (score={min_val:.4f}). Clicking 'Xac nhan' at ({cx}, {cy})...")
                    adapter.click(cx, cy)
                    sleep_fn(0.5)
                    return True
                else:
                    print(f"[formation_ratio] No overwrite confirmation popup (score={min_val:.4f}). Slot was empty or saved directly.")
                    return True
        except Exception as e:
            print(f"[formation_ratio] check_and_click_confirm_overwrite exception: {e}")
        return True


# Default singleton instance for landmark resolution
default_landmarks = FormationLandmarks()

# Dynamic UI Coordinate dictionaries populated from landmarks
TOP_PRESET_COORDS = {i: default_landmarks.get_preset_slot_coord(i) for i in range(1, 8)}
TOP_SAVE_FLOPPY_COORD = default_landmarks.get_save_floppy_coord()
SAVE_DIALOG_SLOT_COORDS = {i: default_landmarks.get_save_dialog_slot_coord(i) for i in range(1, 8)}

FORMATION_SLIDER_PLUS_COORD = default_landmarks.get_slider_plus_coord()
FORMATION_PERCENT_BOX_COORD = default_landmarks.get_percent_box_coord()
FORMATION_IME_OK_COORD = (365, 625)
CONFIRM_OVERWRITE_COORD = default_landmarks.get_bounding_box("formation_confirm_overwrite")[0]
CONFIRM_OVERWRITE_COORD = (
    (CONFIRM_OVERWRITE_COORD[0][0] + CONFIRM_OVERWRITE_COORD[1][0]) // 2,
    (CONFIRM_OVERWRITE_COORD[0][1] + CONFIRM_OVERWRITE_COORD[1][1]) // 2,
)


def apply_formation_ratio(
    adapter,
    ratio_percent: int,
    input_center: Optional[tuple] = None,
    sleep_fn=time.sleep,
    click_increase_first: bool = True,
    landmarks: Optional[FormationLandmarks] = None,
) -> bool:
    """
    Enter a troop ratio percentage into the Formation screen ratio input box.

    Game Flow (verified on live client):
    1. Tap [+] button once next to slider to trigger the % box to appear above slider.
    2. Tap % box to open Android bottom text input bar.
    3. Clear existing digits using backspaces (KEYCODE_DEL = 67).
    4. Input target percentage digits using Android keycodes.
    5. Confirm with OK button tap at (365, 625) and ENTER (KEYCODE_ENTER = 66).

    Args:
        adapter:       Emulator adapter with click/android_keyevent methods.
        ratio_percent: Integer percentage value to enter (e.g. 50 for 50%).
        input_center:  (cx, cy) pixel coordinates of the ratio input box center (optional override).
        sleep_fn:      Callable used for sleep (injectable for tests).
        click_increase_first: If True, taps [+] once to reveal the % box if initially hidden.
        landmarks:     FormationLandmarks instance (defaults to default_landmarks).

    Returns:
        True on success, False if an exception occurs.
    """
    lm = landmarks or default_landmarks
    try:
        # 1. Tap [+] button once to make % box appear above slider if hidden
        if click_increase_first:
            plus_x, plus_y = lm.get_slider_plus_coord(adapter=adapter)
            print(f"[formation_ratio] Tapping [+] at ({plus_x}, {plus_y}) to reveal % box...")
            adapter.click(plus_x, plus_y)
            sleep_fn(0.4)

        # 2. Tap % box to open text input bar
        pct_x, pct_y = input_center if input_center is not None else lm.get_percent_box_coord(adapter=adapter)
        print(f"[formation_ratio] Tapping % box at ({pct_x}, {pct_y})...")
        adapter.click(pct_x, pct_y)
        sleep_fn(0.5)

        # 3. Clear existing digits with backspaces (KEYCODE_DEL = 67)
        for _ in range(4):
            adapter.android_keyevent(67)
            sleep_fn(0.1)

        # 4. Type digits using Android keycodes
        digits = str(int(ratio_percent))
        for d in digits:
            code = DIGIT_KEYCODES.get(d)
            if code is not None:
                adapter.android_keyevent(code)
                sleep_fn(0.1)

        # 5. Confirm and close input bar (click OK button and send ENTER)
        ok_x, ok_y = FORMATION_IME_OK_COORD
        adapter.click(ok_x, ok_y)
        sleep_fn(0.2)
        adapter.android_keyevent(66)
        sleep_fn(0.5)

        return True
    except Exception as e:  # pylint: disable=broad-except
        print(f"[formation_ratio] apply_formation_ratio failed: {e}")
        return False


def save_formation_preset(
    adapter,
    slot_index: int = 1,
    sleep_fn=time.sleep,
    landmarks: Optional[FormationLandmarks] = None,
) -> bool:
    """
    Save current formation into preset slot (1..7) via top floppy disk icon.

    Flow:
    1. Tap top floppy disk icon dynamically resolved from landmark.
    2. Wait for 'Lưu đội hình hiện tại vào' modal dialog.
    3. Tap target slot hexagon (1..7) dynamically resolved from landmark.
    4. Check if 'Thay thế trận hình đã có' confirmation modal appears:
       - If already exists: tap 'Xác nhận' to confirm overwrite.
       - If slot was empty: dialog dismisses automatically without confirmation.
    """
    lm = landmarks or default_landmarks
    try:
        # 1. Tap top floppy disk icon
        floppy_pos = lm.get_save_floppy_coord(adapter=adapter)
        print(f"[formation_ratio] Tapping floppy disk icon at {floppy_pos}...")
        adapter.click(floppy_pos[0], floppy_pos[1])
        sleep_fn(0.8)

        # 2. Tap target slot in the Save Dialog
        slot_pos = lm.get_save_dialog_slot_coord(slot_index=slot_index, adapter=adapter)
        print(f"[formation_ratio] Tapping Slot {slot_index} at {slot_pos}...")
        adapter.click(slot_pos[0], slot_pos[1])
        sleep_fn(0.6)

        # 3. Handle Overwrite Confirmation modal ("Thay thế trận hình đã có")
        lm.check_and_click_confirm_overwrite(adapter=adapter, sleep_fn=sleep_fn)

        return True
    except Exception as e:  # pylint: disable=broad-except
        print(f"[formation_ratio] save_formation_preset failed: {e}")
        return False


def select_formation_preset(
    adapter,
    preset_index: int = 1,
    sleep_fn=time.sleep,
    landmarks: Optional[FormationLandmarks] = None,
) -> bool:
    """
    Select preset formation (1..7) from the top preset bar.

    Tapping a preset instantly configures troops to the saved setup.
    """
    lm = landmarks or default_landmarks
    try:
        pos = lm.get_preset_slot_coord(preset_index=preset_index, adapter=adapter)
        print(f"[formation_ratio] Selecting preset [{preset_index}] at {pos}...")
        adapter.click(pos[0], pos[1])
        sleep_fn(0.6)
        return True
    except Exception as e:  # pylint: disable=broad-except
        print(f"[formation_ratio] select_formation_preset failed: {e}")
        return False



