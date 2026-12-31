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

from device_adapter import DeviceAdapter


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

    DEFAULT_BOXES = {
        "formation_slider_plus": ((244, 611), (271, 638)),
        "formation_percent_box": ((101, 588), (176, 611)),
        "formation_save_floppy": ((135, 86), (398, 120)),
        "formation_save_slots": ((72, 324), (327, 360)),
        "formation_confirm_overwrite": ((206, 331), (344, 367)),
    }

    def _reference_box(self, name):
        ref = self._landmarks.get(name, {}).get("box")
        if ref is not None:
            return ref
        bw, bh = DeviceAdapter.UI_BASELINE_SIZE
        return tuple((x / bw, y / bh)
                     for x, y in self.DEFAULT_BOXES.get(name, ((0, 0), (0, 0))))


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
        screen_size: tuple = DeviceAdapter.UI_BASELINE_SIZE,
        threshold: Optional[float] = None,
    ) -> tuple:
        """
        Returns ((x1, y1), (x2, y2)) in pixel coordinates for the named landmark.
        Tries cv2.matchTemplate on screenshot if available; falls back to pickle ref_box.
        """
        ui = adapter if adapter is not None else DeviceAdapter
        data = self._landmarks.get(name, {})
        tmpl = data.get("png")
        sc = screenshot
        ref_box = data.get("box")
        if tmpl is not None:
            if sc is None and adapter is not None and hasattr(adapter, "capture_game_area"):
                try:
                    sc = adapter.capture_game_area()
                except Exception:
                    sc = None

            if sc is not None:
                sh, sw = sc.shape[:2]
                left, top, right, bottom = 0, 0, sw, sh
                if ref_box is not None:
                    (left, top), (right, bottom) = ui.ui_box(
                        name, ref_box, (sw, sh), ref_padding=0.12, rounded=True
                    )
                roi = sc[top:bottom, left:right]
                h, w = tmpl.shape[:2]
                if roi.shape[0] >= h and roi.shape[1] >= w:
                    if name == "formation_percent_box":
                        # The reference contains a sample numeric value ("1"),
                        # while live values vary (for example 50 or 100). Match
                        # only the stable input border and trailing percent glyph.
                        mask = np.zeros(tmpl.shape[:2], dtype=np.uint8)
                        input_right = max(3, int(round(w * 0.80)))
                        mask[:2, :input_right] = 255
                        mask[-2:, :input_right] = 255
                        mask[:, :2] = 255
                        mask[:, max(0, input_right - 2):] = 255
                        res = cv2.matchTemplate(
                            roi, tmpl, cv2.TM_SQDIFF_NORMED, mask=mask
                        )
                        # Masked normalized matching can emit NaN for uniform
                        # candidate windows; treat them as non-matches.
                        res = np.nan_to_num(
                            res, copy=False, nan=1.0, posinf=1.0, neginf=1.0
                        )
                    else:
                        res = cv2.matchTemplate(roi, tmpl, cv2.TM_SQDIFF_NORMED)
                    min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                    effective_threshold = threshold if threshold is not None else ui.ui_threshold("formation_landmark")
                    if min_val <= effective_threshold:
                        x1 = min_loc[0] + left
                        y1 = min_loc[1] + top
                        return ((x1, y1), (x1 + w, y1 + h)), min_val
                pass

        # Fallback to pickle ref_box
        sw, sh = (sc.shape[1], sc.shape[0]) if sc is not None else screen_size
        if name not in self.DEFAULT_BOXES and data.get("box") is None:
            return ((0, 0), (0, 0)), None
        return ui.ui_box(name, self._reference_box(name), (sw, sh),
                         rounded=True), None

    def get_slider_plus_coord(self, adapter=None, screenshot=None) -> Optional[tuple]:
        """Center of the bottom slider [+] button constrained to bottom control cluster."""
        sc = (
            screenshot
            if screenshot is not None
            else adapter.capture_game_area()
            if adapter is not None and hasattr(adapter, "capture_game_area")
            else None
        )
        if sc is not None or adapter is not None:
            ui = adapter if adapter is not None else DeviceAdapter
            return ui.find_slider_plus(
                sc, self._landmarks.get("formation_slider_plus", {}).get("png"),
                self._reference_box("formation_slider_plus"),
                self._reference_box("formation_percent_box"),
            )

        box, _ = self.get_bounding_box("formation_slider_plus")
        (x1, y1), (x2, y2) = box
        return (x1 + x2) // 2, (y1 + y2) // 2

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
        if not 1 <= int(preset_index) <= 7:
            raise ValueError(f"preset_index must be in [1, 7], got {preset_index}")

        sc = screenshot
        if sc is None and adapter is not None and hasattr(adapter, "capture_game_area"):
            sc = adapter.capture_game_area()

        box, _ = self.get_bounding_box(
            "formation_save_floppy", adapter=adapter, screenshot=sc
        )
        (x1, y1), (x2, y2) = box
        w = max(1, x2 - x1)
        h = max(1, y2 - y1)
        # Relative center X for preset i: 15.0 + (i - 1) * 36.0 (out of 263.0)
        cx = x1 + int(round(w * (15.0 + (preset_index - 1) * 36.0) / 263.0))
        cy = y1 + h // 2

        ui = adapter
        if ui is None:
            if sc is not None and sc.shape[0] > DeviceAdapter.UI_BASELINE_SIZE[1]:
                from phone_farm_adapter import PhoneFarmAdapter
                ui = PhoneFarmAdapter
            else:
                ui = DeviceAdapter
        _, cy = ui.ui_center(
            "formation_preset_slot", box,
            (sc.shape[1], sc.shape[0]) if sc is not None else None,
            ref_box=self._landmarks.get("formation_save_floppy", {}).get("box"),
        )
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

    def get_confirm_overwrite_coord(self, adapter=None, screenshot=None) -> Optional[tuple]:
        """Center of the Confirm button in the Overwrite Preset modal."""
        tmpl = self._landmarks.get("formation_confirm_overwrite", {}).get("png")
        ref_box = self._landmarks.get("formation_confirm_overwrite", {}).get("box")
        sc = (
            screenshot
            if screenshot is not None
            else adapter.capture_game_area()
            if adapter is not None and hasattr(adapter, "capture_game_area")
            else None
        )
        if tmpl is not None and sc is not None:
            try:
                sh, sw = sc.shape[:2]
                left, top, right, bottom = 0, 0, sw, sh
                if ref_box is not None:
                    ui = adapter if adapter is not None else DeviceAdapter
                    (left, top), (right, bottom) = ui.ui_box(
                        "formation_confirm_overwrite", ref_box, (sw, sh),
                        ref_padding=0.12, rounded=True,
                    )
                roi = sc[top:bottom, left:right]
                res = cv2.matchTemplate(roi, tmpl, cv2.TM_SQDIFF_NORMED)
                min_val, _, min_loc, _ = cv2.minMaxLoc(res)
                if min_val <= 0.15:
                    cx = left + min_loc[0] + tmpl.shape[1] // 2
                    cy = top + min_loc[1] + tmpl.shape[0] // 2
                    return (cx, cy)
            except Exception:
                pass

        return None

    def check_and_click_confirm_overwrite(self, adapter, sleep_fn=time.sleep) -> bool:
        """Checks if overwrite modal appears and clicks 'Xác nhận' if detected."""
        confirmation_started_at = time.perf_counter()
        coord = self.get_confirm_overwrite_coord(adapter=adapter)
        if coord is not None:
            cx, cy = coord
            print(f"[formation_ratio] Overwrite confirmation detected. Clicking 'Xac nhan' at ({cx}, {cy})...")
            click_result = adapter.click(cx, cy)
            if click_result is False:
                print("[formation_ratio] FAIL-CLOSED: overwrite confirmation click was rejected.")
                return False
            sleep_fn(0.3)
            print(
                f"[TIMING] Preset Overwrite confirmed -> elapsed: "
                f"{time.perf_counter() - confirmation_started_at:.2f}s"
            )
        return True


# Default singleton instance for landmark resolution
default_landmarks = FormationLandmarks()

# Dynamic UI Coordinate dictionaries populated from landmarks
TOP_PRESET_COORDS = {i: default_landmarks.get_preset_slot_coord(i) for i in range(1, 8)}
TOP_SAVE_FLOPPY_COORD = default_landmarks.get_save_floppy_coord()
SAVE_DIALOG_SLOT_COORDS = {i: default_landmarks.get_save_dialog_slot_coord(i) for i in range(1, 8)}

FORMATION_SLIDER_PLUS_COORD = default_landmarks.get_slider_plus_coord()
FORMATION_PERCENT_BOX_COORD = default_landmarks.get_percent_box_coord()
FORMATION_IME_OK_COORD = DeviceAdapter.RATIO_IME_OK_COORD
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
            plus_coord = lm.get_slider_plus_coord(adapter=adapter)
            if plus_coord is None:
                print("[formation_ratio] FAIL-CLOSED: slider [+] verification failed. Halting formation before any click.")
                return False
            plus_x, plus_y = plus_coord
            print(f"[formation_ratio] Tapping [+] at ({plus_x}, {plus_y}) to reveal % box...")
            adapter.click(plus_x, plus_y)
            sleep_fn(0.4)

        # Visual verification when running against screen-capable adapter
        if hasattr(adapter, "capture_game_area"):
            sc_after_plus = adapter.capture_game_area()
            max_score = adapter.ui_threshold("percent_box_post_input", default=0.35)
            box, score = lm.get_bounding_box(
                "formation_percent_box", adapter=adapter, screenshot=sc_after_plus, threshold=max_score
            )
            if score is None or score > max_score:
                print(f"[formation_ratio] FAIL-CLOSED: % box verification failed (score={score}). Halting formation before Set Out.")
                return False
            pct_x, pct_y = input_center if input_center is not None else ((box[0][0] + box[1][0]) // 2, (box[0][1] + box[1][1]) // 2)
        else:
            pct_x, pct_y = input_center if input_center is not None else lm.get_percent_box_coord(adapter=adapter)

        # 2. Tap % box to open text input bar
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

        # 5. Confirm through the device profile, then retain visual verification.
        adapter.confirm_ratio_input(sleep_fn=sleep_fn)
        if hasattr(adapter, "capture_game_area"):
            sc_verify = adapter.capture_game_area()
            if sc_verify is None:
                print("[formation_ratio] FAIL-CLOSED: post-input screenshot capture failed. Halting formation before Set Out.")
                return False
            max_verify_score = adapter.ui_threshold("percent_box_post_input", default=0.35)
            _, verify_score = lm.get_bounding_box(
                "formation_percent_box", adapter=adapter, screenshot=sc_verify, threshold=max_verify_score
            )
            if verify_score is None or verify_score > max_verify_score:
                print(f"[formation_ratio] FAIL-CLOSED: post-input % box verification failed (score={verify_score}). Halting formation before Set Out.")
                return False

        return True
    except Exception as e:  # pylint: disable=broad-except
        print(f"[formation_ratio] apply_formation_ratio failed: {e}")
        return False


SHARE_SLACK = 1.03      # one percent of the slider is a few hundred troops


def split_evenly(adapter, remaining_fleets: int, read, sleep_fn=time.sleep, apply=None,
                 first: Optional[int] = None, most: Optional[int] = None) -> Optional[int]:
    """
    Give this fleet an even share of every row (front, middle, back) and return its percentage.

    The game fills a fleet that would exceed its capacity with the strongest troops first, which leaves
    rows empty. So the share is min(100 / remaining fleets, what fits), and the troop count is read again
    after every entry: a fleet still at its capacity gets a smaller share.

    first: the share that fitted the last time with as many fleets left; tried first, it saves two entries.
    most: troops of one fair share; a fleet never takes more, also when another fleet has just come home.
    read() returns an object with troops, capacity, percent and full (see monster_screens.read_formation).
    None: the share could not be entered or read back; the caller must not send the fleet.
    """
    apply = apply or apply_formation_ratio
    want = max(1, 100 // max(1, int(remaining_fleets or 1)))
    if want == 100:
        # The screen opens with everybody selected. Unreadable: leave it as it is.
        now = read()
        over = most and now.troops and now.percent in (None, 100) and now.troops > most * SHARE_SLACK
        if not now.full and not over:
            return 100 if now.percent in (None, 100) else (100 if apply(adapter, 100) else None)
        percent = 50 if now.full else max(1, int(100 * most / now.troops))
    else:
        percent = want
    if first is not None and 0 < first < want:
        percent = first
    settled = False
    for _ in range(8):
        if not apply(adapter, percent):
            return None
        sleep_fn(0.5)
        now = read()
        if now.troops is None or now.percent != percent:
            sleep_fn(0.8)
            now = read()
        if now.troops is None or now.percent != percent:
            print(f"[formation_ratio] Even split: {percent}% not confirmed ({now}).")
            return None
        if now.full:
            if percent <= 2:
                return None
            if most and not settled:
                percent = 100 // (round(100 / percent) + 1)     # one more fleet is at home than expected
            else:
                percent = percent - 2 if settled or percent == first else percent // 2
            continue
        cap = min(now.capacity, most or now.capacity)
        fits = max(1, min(want, int(cap * percent / max(1, now.troops))))
        if now.troops > cap * SHARE_SLACK and fits < percent:
            percent, settled = fits, True
            continue
        if settled or fits <= percent + (3 if percent == first else 1):
            print(f"[formation_ratio] Even split: {percent}% -> {now.troops}/{now.capacity} troops.")
            return percent
        percent, settled = fits, True
    return None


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
        click_result = adapter.click(floppy_pos[0], floppy_pos[1])
        if click_result is False:
            print("[formation_ratio] FAIL-CLOSED: floppy disk click was rejected.")
            return False
        sleep_fn(0.3)

        # 2. Tap target slot in the Save Dialog
        slot_pos = lm.get_save_dialog_slot_coord(slot_index=slot_index, adapter=adapter)
        print(f"[formation_ratio] Tapping Slot {slot_index} at {slot_pos}...")
        click_result = adapter.click(slot_pos[0], slot_pos[1])
        if click_result is False:
            print(f"[formation_ratio] FAIL-CLOSED: Slot {slot_index} click was rejected.")
            return False
        sleep_fn(0.3)

        # 3. Handle Overwrite Confirmation modal ("Thay thế trận hình đã có")
        if not lm.check_and_click_confirm_overwrite(adapter=adapter, sleep_fn=sleep_fn):
            return False

        return True
    except Exception as e:  # pylint: disable=broad-except
        print(f"[formation_ratio] save_formation_preset failed: {e}")
        return False


def select_formation_preset(
    adapter,
    preset_index: int = 1,
    sleep_fn=time.sleep,
    landmarks: Optional[FormationLandmarks] = None,
    screenshot=None,
) -> bool:
    """
    Select preset formation (1..7) from the top preset bar.

    Tapping a preset instantly configures troops to the saved setup.
    """
    lm = landmarks or default_landmarks
    try:
        pos = lm.get_preset_slot_coord(
            preset_index=preset_index,
            adapter=adapter,
            screenshot=screenshot,
        )
        if pos is None:
            print(f"[formation_ratio] Preset [{preset_index}] coordinate resolution failed.")
            return False
        print(f"[formation_ratio] Selecting preset [{preset_index}] at {pos}...")
        click_result = adapter.click(pos[0], pos[1])
        if click_result is False:
            print(f"[formation_ratio] Preset [{preset_index}] click was rejected by adapter.")
            return False
        sleep_fn(0.6)
        return True
    except Exception as e:  # pylint: disable=broad-except
        print(f"[formation_ratio] select_formation_preset failed: {e}")
        return False



