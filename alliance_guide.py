"""The guide the game plays after an account becomes member of an alliance (recorded 2027-01-01).

Ginger congratulates ("Bỏ qua") -> a hand points at Túi đồ -> tab Đạo cụ -> "Sử dụng" of Di dời lãnh thổ ->
"Xác nhận" -> the World Map opens with the city ready to be moved. Until then the game ignores every other
button (four accounts got stuck here). The move itself is always cancelled: nothing is used up, the city
stays where it is. "Xác nhận" on the map is never tapped.
"""
from __future__ import annotations

import os
import time
from typing import Callable, Optional, Tuple

import cv2
import numpy as np

from roi_adapter import get_viewport_insets

Point = Tuple[int, int]
_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns", "Shared")
_templates: dict = {}

# step -> (corner of the hand template, edge the page hangs on). 400 px wide frame without black borders.
# The hand alone is too small a picture to look for everywhere (.78 on unrelated screens), so only these
# places count; there the real hand scores .78-1.0.
_HAND_SPOTS = {
    "confirm": (201, 437 - 411, "middle"),
    "use": (139, 219, "top"),
    "tab": (122, 129, "top"),
    "bag": (179, 794 - 822, "bottom"),
}
_SLACK = 6
_TIP = (-4, -4)             # from the template corner to the middle of the button it points at


def _template(name: str) -> Optional[np.ndarray]:
    if name not in _templates:
        _templates[name] = cv2.imread(os.path.join(_DIR, name))
    return _templates[name]


def _usable(img: Optional[np.ndarray]) -> bool:
    return (isinstance(img, np.ndarray) and img.ndim == 3 and img.dtype == np.uint8
            and img.shape[0] >= 600 and 390 <= img.shape[1] <= 410)


def _match(area: np.ndarray, name: str) -> Tuple[float, Point]:
    template = _template(name)
    if (template is None or area.shape[0] < template.shape[0] or area.shape[1] < template.shape[1]
            or area.std() < 3):
        return 0.0, (0, 0)
    _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
    return float(score), loc


def find_step(img: Optional[np.ndarray], threshold: float = .75) -> Optional[Tuple[str, Point]]:
    """(step, point to tap) of the hand of this guide, or None."""
    if not _usable(img):
        return None
    top, bottom = get_viewport_insets(img.shape[0])
    origin = {"top": top, "bottom": img.shape[0] - bottom, "middle": (top + img.shape[0] - bottom) // 2}
    height, width = _template("alliance_guide_hand.png").shape[:2]
    for step, (x, dy, edge) in _HAND_SPOTS.items():
        y0, x0 = origin[edge] + dy - _SLACK, x - _SLACK
        area = img[max(0, y0):y0 + height + 2 * _SLACK, x0:x0 + width + 2 * _SLACK]
        score, loc = _match(area, "alliance_guide_hand.png")
        if score >= threshold:
            return step, (x0 + loc[0] + _TIP[0], y0 + loc[1] + _TIP[1])
    return None


def find_move_cancel(img: Optional[np.ndarray], threshold: float = .80) -> Optional[Point]:
    """The red "Hủy" beside the city while it is being moved, or None."""
    if not _usable(img):
        return None
    h, w = img.shape[:2]
    x0, y0 = int(.5 * w), int(.3 * h)
    score, loc = _match(img[y0:int(.62 * h), x0:], "move_city_cancel.png")
    return (x0 + loc[0] + 25, y0 + loc[1] + 20) if score >= threshold else None


def is_shown(img: Optional[np.ndarray]) -> bool:
    return find_step(img) is not None or find_move_cancel(img) is not None


def _skip_letters(img: np.ndarray) -> np.ndarray:
    b, g, r = (img[:, :, k].astype(np.int16) for k in range(3))
    return ((np.minimum(b, g) - r >= 18) & (g >= 95)).astype(np.float32)


def find_skip_letters(page: np.ndarray, threshold: float = .62) -> Optional[Point]:
    """"Bỏ qua" by the colour of its letters alone: the button is glass and a bright map shines through it.

    2027-01-02 on Jackfruit: .54 as a picture, .71 by its letters. 531 other screens stay below .42.
    """
    button = _template("btn_dialog_skip.png")
    if button is None:
        return None
    letters = _skip_letters(button[6:25, 14:60])
    x0 = 320
    area = _skip_letters(page[15:58, x0:])
    if area.shape[0] < letters.shape[0] or area.shape[1] < letters.shape[1] or area.std() == 0:
        return None
    _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, letters, cv2.TM_CCOEFF_NORMED))
    return (x0 + loc[0] + letters.shape[1] // 2, 15 + loc[1] + letters.shape[0] // 2) if score >= threshold else None


def find_faded_skip(img: Optional[np.ndarray]) -> Optional[Point]:
    """"Bỏ qua" of a character dialog while it is half transparent: read instead of compared."""
    if not _usable(img):
        return None
    top, bottom = get_viewport_insets(img.shape[0])
    page = img[top:img.shape[0] - bottom]
    # The dialog stands on a dark panel at the bottom of the screen.
    panel = page[int(.87 * page.shape[0]):]
    if panel.mean() > 75 or page.std() < 3:
        return None
    letters = find_skip_letters(page)
    if letters is not None:
        return letters[0], letters[1] + top
    try:
        from screen_text import read_text
        text = read_text(page, (.7, 0, 1, .1), 3)
    except (ImportError, OSError, RuntimeError):
        return None
    hit = text.find("bo qua", (.8, 0, 1, .09), .8)
    return (hit.center[0], hit.center[1] + top) if hit else None


class AllianceGuide:
    """Follows the hand to the end of the guide, then cancels the move of the city."""

    def __init__(self, capture: Callable[[], Optional[np.ndarray]], click: Callable[[int, int], None],
                 press_esc: Callable[[], None], sleep_fn: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, limit_s: float = 75.0):
        self.capture, self.click, self.press_esc = capture, click, press_esc
        self.sleep, self.clock, self.limit_s = sleep_fn, clock, limit_s

    def play(self) -> bool:
        """True when the guide was there and is over. Waits a moment for the hand to appear first."""
        deadline = self.clock() + self.limit_s
        last, quiet, taps, cancels, seen = None, 0, 0, 0, False
        while self.clock() < deadline:
            img = self.capture()
            cancel = find_move_cancel(img)
            if cancel is not None:
                seen, quiet, last = True, 0, "map"
                if cancels >= 6:
                    break
                # ESC was recorded; the button itself is the second way.
                if cancels < 3:
                    self._say("city ready to be moved -> ESC (not moving it)")
                    self.press_esc()
                else:
                    self._say(f"city still ready to be moved -> 'Huy' at {cancel}")
                    self.click(*cancel)
                cancels += 1
                self.sleep(2.5)
                continue
            step = find_step(img)
            if step is not None and self._allowed(step[0], last, img):
                seen, quiet, last = True, 0, step[0]
                if taps >= 12:
                    break
                taps += 1
                self._say(f"hand points at '{step[0]}' -> tap {step[1]}")
                self.click(*step[1])
                self.sleep(1.8)
                continue
            # After "Xác nhận" the map takes some seconds to load and to end its own animation.
            quiet += 1
            if quiet >= (16 if last == "confirm" else 3):
                break
            self.sleep(1.5)
        over = self.capture()
        done = seen and not is_shown(over)
        if seen:
            self._say("over" if done else "NOT over")
        return done

    def _allowed(self, step: str, last: Optional[str], img: np.ndarray) -> bool:
        """"Sử dụng" only on Di dời lãnh thổ, "Xác nhận" only in the question that follows it."""
        if step == "confirm":
            return last in ("use", "confirm")
        if step != "use":
            return True
        from screen_text import read_text
        top, bottom = get_viewport_insets(img.shape[0])
        text = read_text(img[top:img.shape[0] - bottom], (.2, .18, .55, .26), 3)
        return text.find("di doi lanh tho", threshold=.6) is not None

    @staticmethod
    def _say(message: str) -> None:
        print(f"[AllianceGuide] {message}")
