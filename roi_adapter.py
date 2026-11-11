"""Anchor-aware ROI conversion for the 400x652 AOZ reference viewport."""

from enum import Enum
from typing import Optional, Tuple


Box = Tuple[Tuple[float, float], Tuple[float, float]]


class AnchorType(Enum):
    TOP = "TOP"
    BOTTOM = "BOTTOM"
    CENTER = "CENTER"


# Geometry-verified mappings carried forward from integration/aoz at bc41eea.
FRAME_ANCHOR_MAP = {
    "main_city_island": AnchorType.BOTTOM,
    "frame_main_city_island": AnchorType.BOTTOM,
    "btn_commander_skill_ready": AnchorType.BOTTOM,
    "title_commander_skills": AnchorType.BOTTOM,
    "icon_skill_harvest": AnchorType.BOTTOM,
    "btn_skill_use": AnchorType.BOTTOM,
    "header_congrats_vi": AnchorType.CENTER,
}


def get_anchor_for_box(box: Box) -> AnchorType:
    """Infer the conventional anchor when a frame has no explicit mapping."""
    y_min = min(box[0][1], box[1][1])
    y_max = max(box[0][1], box[1][1])
    return AnchorType.BOTTOM if (y_min + y_max) / 2.0 >= 0.70 else AnchorType.TOP


def get_anchor_for_frame(name: str, box: Optional[Box] = None) -> AnchorType:
    """Return the explicit frame anchor, falling back to geometry inference."""
    if name in FRAME_ANCHOR_MAP:
        return FRAME_ANCHOR_MAP[name]
    return get_anchor_for_box(box) if box is not None else AnchorType.TOP


def adapt_box_pixel(
    box: Box,
    actual_width: int,
    actual_height: int,
    baseline_width: int = 400,
    baseline_height: int = 652,
    anchor: Optional[AnchorType] = None,
    rounded: bool = False,
) -> Tuple[Tuple[int, int], Tuple[int, int]]:
    """Convert a normalized reference box to pixels while preserving its anchor."""
    del baseline_width  # X is normalized directly against the actual width.
    anchor = anchor or get_anchor_for_box(box)
    bx1, bx2 = sorted((box[0][0], box[1][0]))
    by1, by2 = sorted((box[0][1], box[1][1]))
    quantize = round if rounded else int

    x1 = quantize(bx1 * actual_width)
    x2 = quantize(bx2 * actual_width)
    base_y1 = quantize(by1 * baseline_height)
    base_y2 = quantize(by2 * baseline_height)

    if anchor is AnchorType.BOTTOM:
        y1 = actual_height - (baseline_height - base_y1)
        y2 = actual_height - (baseline_height - base_y2)
    elif anchor is AnchorType.CENTER:
        offset = (actual_height - baseline_height) / 2.0
        y1 = int(base_y1 + offset)
        y2 = int(base_y2 + offset)
    else:
        y1, y2 = base_y1, base_y2

    rx1 = max(0, min(min(x1, x2), actual_width - 1))
    rx2 = max(rx1 + 1, min(max(x1, x2), actual_width))
    ry1 = max(0, min(min(y1, y2), actual_height - 1))
    ry2 = max(ry1 + 1, min(max(y1, y2), actual_height))
    return (rx1, ry1), (rx2, ry2)


def adapt_box_center(
    box: Box,
    actual_width: int,
    actual_height: int,
    baseline_width: int = 400,
    baseline_height: int = 652,
    anchor: Optional[AnchorType] = None,
) -> Tuple[int, int]:
    """Return the center of an anchor-adapted reference box."""
    (x1, y1), (x2, y2) = adapt_box_pixel(
        box,
        actual_width,
        actual_height,
        baseline_width,
        baseline_height,
        anchor,
    )
    return (x1 + x2) // 2, (y1 + y2) // 2
