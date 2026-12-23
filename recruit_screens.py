"""Recognition of the two screens that follow an officer recruitment.

Shared by officer_recruit_task and EntryRecovery. ESC closes neither of them:
only 'Xac nhan' does (Farm_Phone_04 and 03, 2026-12-23).
"""

from __future__ import annotations

import os
from typing import Optional, Tuple

import cv2

_PATTERNS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns", "OfficerRecruit")
Point = Tuple[int, int]


def _locate(area, name: str, threshold: float) -> Optional[Point]:
    template = cv2.imread(os.path.join(_PATTERNS, name))
    if template is None or area.shape[0] < template.shape[0] or area.shape[1] < template.shape[1]:
        return None
    _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
    if score < threshold:
        return None
    return loc[0] + template.shape[1] // 2, loc[1] + template.shape[0] // 2


def _usable(screenshot) -> bool:
    return (screenshot is not None and getattr(screenshot, "ndim", 0) == 3
            and screenshot.size > 0 and screenshot.dtype == "uint8")


def find_new_officer_confirm(screenshot) -> Optional[Point]:
    """'Xac nhan' on the full-screen reveal of a new officer.

    Needs the caption "Chieu mo thanh cong, nhan duoc phan thuong" as well as
    the blue button right below it, so no purchase dialog can match.
    """
    if not _usable(screenshot):
        return None
    top = int(screenshot.shape[0] * 0.80)
    area = screenshot[top:]
    caption = _locate(area, "title_new_officer.png", 0.75)
    button = _locate(area, "btn_new_officer_confirm.png", 0.75) if caption else None
    if button is None or not 20 <= button[1] - caption[1] <= 60:
        return None
    return button[0], top + button[1]


def find_recruit_result_confirm(screenshot) -> Optional[Point]:
    """Green 'Xac nhan' on the "Chuc mung Ngai" result list.

    The blue 'Chieu mo lan nua' (spends tickets) must sit on the same row to its
    left; only the green button's position is ever returned.
    """
    if not _usable(screenshot):
        return None
    h, w = screenshot.shape[:2]
    top, middle = int(h * 0.70), w // 2
    area = screenshot[top:int(h * 0.92)]
    again = _locate(area[:, :middle], "btn_recruit_again.png", 0.75)
    button = _locate(area[:, middle:], "btn_recruit_result_confirm.png", 0.75) if again else None
    if button is None or abs(button[1] - again[1]) > 6:
        return None
    return middle + button[0], top + button[1]


def find_recruit_confirm(screenshot) -> Optional[Point]:
    """'Xac nhan' of whichever recruitment screen is showing, or None."""
    return find_new_officer_confirm(screenshot) or find_recruit_result_confirm(screenshot)
