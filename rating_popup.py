"""The "rate this game" popup (city level reached, e.g. Lv.10). ESC does not close it.

Its buttons: red "Từ chối tàn nhẫn" (refuse), blue "Tạm thời dừng đánh giá" (later), green "Đánh giá" (opens the store).
"""
from __future__ import annotations

import os
from typing import Optional, Tuple

import cv2
import numpy as np

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "patterns", "Shared")
_templates: dict = {}


def _find(area: np.ndarray, name: str, threshold: float) -> Optional[Tuple[int, int]]:
    template = _templates.get(name)
    if template is None:
        template = _templates[name] = cv2.imread(os.path.join(_DIR, name))
    if template is None or area.shape[0] < template.shape[0] or area.shape[1] < template.shape[1]:
        return None
    _, score, _, loc = cv2.minMaxLoc(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
    if score < threshold:
        return None
    return loc[0] + template.shape[1] // 2, loc[1] + template.shape[0] // 2


def find_rating_refuse(img: Optional[np.ndarray], threshold: float = .80) -> Optional[Tuple[int, int]]:
    """Centre of the red refuse button, only when the green rate button is at its right side."""
    if img is None or img.ndim != 3 or img.dtype != np.uint8 or img.shape[0] < 600 or not 390 <= img.shape[1] <= 410:
        return None
    top = int(.50 * img.shape[0])
    area = img[top:int(.88 * img.shape[0])]
    red = _find(area, "rating_refuse_red.png", threshold)
    green = _find(area, "rating_rate_green.png", threshold) if red else None
    if not green or not 120 <= green[0] - red[0] <= 190 or abs(green[1] - red[1] - 20) > 14:
        return None
    return red[0], top + red[1]
