"""
ROI Adapter - Thích ứng vùng quan tâm (ROI) theo Anchor cho màn hình dài (Phone Farm).

Hỗ trợ 2 chế độ neo (Anchor):
- ANCHOR_TOP: Khoảng cách Y tính từ đỉnh màn hình (Header, Resource bar, Settings).
- ANCHOR_BOTTOM: Khoảng cách Y tính từ đáy màn hình (Bottom navigation bar, Action bars).

Khi actual_height == baseline_height (LDPlayer 652), cả hai chế độ đều cho kết quả
trùng khớp 100% với logic nguyên bản của AOZ.
"""

import logging
import threading
from enum import Enum
from typing import Tuple, Union, Optional

import numpy as np

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Viewport insets (viền đen do Android che camera cutout / thanh điều hướng)
# ---------------------------------------------------------------------------
# Giá trị lịch sử đã kiểm chứng live trên S10+ phone07 (1080x2280 -> 400x844,
# cutout 107 px -> 39 px chuẩn hoá). Dùng làm mặc định khi thread hiện tại
# chưa đo được viền thực tế, để hành vi cũ giữ nguyên 100%.
LEGACY_TOP_INSETS = {844: 39}

# Mỗi thiết bị chạy trong thread engine riêng -> lưu theo thread để các máy
# chạy song song (cùng chiều cao chuẩn hoá, khác cài đặt cutout) không đè nhau.
_viewport_state = threading.local()


def set_viewport_insets(actual_height: int, top: int, bottom: int = 0) -> None:
    """Ghi nhận viền đen (pixel chuẩn hoá) đo được cho khung cao actual_height."""
    insets = getattr(_viewport_state, "insets", None)
    if insets is None:
        insets = {}
        _viewport_state.insets = insets
    insets[int(actual_height)] = (max(0, int(top)), max(0, int(bottom)))


def clear_viewport_insets() -> None:
    """Xoá viền đã đo của thread hiện tại (quay về mặc định lịch sử)."""
    _viewport_state.insets = {}


def get_viewport_insets(actual_height: int) -> Tuple[int, int]:
    """Trả về (top, bottom) viền đen cho khung cao actual_height.

    Ưu tiên giá trị adapter đã đo trên thread hiện tại; nếu chưa có thì dùng
    LEGACY_TOP_INSETS (844 -> 39) và bottom = 0 như logic cũ.
    """
    insets = getattr(_viewport_state, "insets", None) or {}
    if int(actual_height) in insets:
        return insets[int(actual_height)]
    return (LEGACY_TOP_INSETS.get(int(actual_height), 0), 0)


def detect_viewport_insets(
    image,
    black_level: int = 8,
    max_fraction: float = 0.12,
) -> Optional[Tuple[int, int]]:
    """Đo số hàng đen tuyệt đối ở mép trên / mép dưới của ảnh screencap.

    Letterbox của Android là màu đen tuyệt đối (0) trong PNG lossless, còn UI
    game hầu như không có cả một hàng ngang đen tuyệt đối. Trả về None khi kết
    quả không đáng tin (ảnh đen toàn bộ khi loading, hoặc dải đen dày bất
    thường do màn hình chuyển cảnh) để caller giữ giá trị cũ.
    """
    if image is None or getattr(image, "size", 0) == 0:
        return None
    h = image.shape[0]
    row_max = image.reshape(h, -1).max(axis=1)
    dark = row_max <= black_level
    if bool(dark.all()):
        return None
    top = 0
    while top < h and dark[top]:
        top += 1
    bottom = 0
    while bottom < h and dark[h - 1 - bottom]:
        bottom += 1
    limit = max_fraction * h
    if top > limit or bottom > limit:
        return None
    return (top, bottom)


class AnchorType(Enum):
    TOP = "TOP"
    BOTTOM = "BOTTOM"
    CENTER = "CENTER"


# Explicit anchor mapping for known frames (geometry-verified)
FRAME_ANCHOR_MAP = {
    "formation_slider_plus": AnchorType.BOTTOM,
    "formation_percent_box": AnchorType.BOTTOM,
    "formation_save_floppy": AnchorType.TOP,
    "formation_save_slots": AnchorType.CENTER,
    "formation_confirm_overwrite": AnchorType.CENTER,
    "formation_ime_ok": AnchorType.BOTTOM,

    # Building Upgrade HUD, panels, requirements, resources, and dependency UI
    "building_queue_idle": AnchorType.TOP,
    "building_queue_busy": AnchorType.TOP,
    "building_upgrade_panel": AnchorType.BOTTOM,
    "building_upgrade_confirm": AnchorType.BOTTOM,
    "building_upgrade_free": AnchorType.BOTTOM,
    "building_requirement_forward": AnchorType.CENTER,
    "building_requirement_city": AnchorType.CENTER,
    "building_resource_panel": AnchorType.CENTER,
    "building_resource_use": AnchorType.CENTER,
    "building_resource_confirm": AnchorType.CENTER,
    "building_resource_gold": AnchorType.CENTER,
    "building_resource_chest_panel": AnchorType.CENTER,
    "building_garage_panel_title": AnchorType.TOP,
    "building_garage_next_level_13": AnchorType.CENTER,

    # Viewport center-anchored UI / Circular context menus around targets
    "resource_action_menu": AnchorType.CENTER,
    "action_menu": AnchorType.CENTER,
    "monster_action_menu": AnchorType.CENTER,
    # Bottom-anchored HUD / Navigation bars
    "main_city_island": AnchorType.BOTTOM,
    "frame_main_city_island": AnchorType.BOTTOM,
    "main_city_map_menu": AnchorType.BOTTOM,
    "world_map_castle": AnchorType.BOTTOM,
    "world_map_ready": AnchorType.BOTTOM,
    "mail_select_all": AnchorType.BOTTOM,
    "mail_dots_button": AnchorType.TOP,
    "frame_mail_dots_button": AnchorType.TOP,
    "alliance_help_badge": AnchorType.BOTTOM,
    "badge_alliance_help": AnchorType.BOTTOM,
    # Army quick menu panel & resource popups (centered overlay / modal)
    "frame_quick_menu_arrow": AnchorType.CENTER,
    "frame_recruit_panel_header": AnchorType.CENTER,
    "frame_barracks_label": AnchorType.CENTER,
    "frame_mech_workshop_label": AnchorType.CENTER,
    "frame_slot_idle": AnchorType.CENTER,
    "frame_collect_button": AnchorType.CENTER,
    "frame_resource_popup": AnchorType.CENTER,
    "frame_resource_popup_confirm": AnchorType.CENTER,
    # Army detail screen (TOP and BOTTOM)
    "detail_back_button": AnchorType.TOP,
    "frame_detail_back_button": AnchorType.TOP,
    "frame_level_tab_strip": AnchorType.TOP,
    "frame_troop_type_strip_odd": AnchorType.BOTTOM,
    "frame_troop_type_strip_even": AnchorType.BOTTOM,
    "frame_recruit_button": AnchorType.BOTTOM,
    # Biochemical Exploration panel & modals (centered overlay / modal)
    "title_bio_exploration": AnchorType.CENTER,
    "title_bio_mining": AnchorType.CENTER,
    "btn_bio_claim_reward": AnchorType.CENTER,
    "btn_bio_explore": AnchorType.CENTER,
    "btn_bio_refresh_free": AnchorType.CENTER,
    "header_congrats_vi": AnchorType.CENTER,
    "tier_item_purple": AnchorType.CENTER,
    "tier_item_blue": AnchorType.CENTER,
    "tier_item_green": AnchorType.CENTER,
    # Alliance Technology Donation
    "slot_alliance_donation": AnchorType.CENTER,
    "badge_donation_zero_chances": AnchorType.CENTER,
    "header_alliance_tech": AnchorType.TOP,
    "icon_tech_recommended_star": AnchorType.TOP,
    "top_item_donation_tech": AnchorType.TOP,
    "header_tech_donation_detail": AnchorType.CENTER,
    "btn_alliance_donate_blue": AnchorType.CENTER,
    "btn_quick_donate_confirm_green": AnchorType.CENTER,
    "popup_tech_cooldown_reset": AnchorType.CENTER,
    "popup_diamond_donation": AnchorType.CENTER,
    # Daily Login Reward (centered modal overlay)
    "header_daily_login_vi": AnchorType.CENTER,
    "btn_daily_claim_green": AnchorType.CENTER,
    # Hospital Recovery & Logistics Center
    "slot_logistics_center": AnchorType.CENTER,
    "btn_logistics_collect_blue": AnchorType.CENTER,
    "label_logistics_heal_wounded_red": AnchorType.CENTER,
    "header_hospital_recovery": AnchorType.TOP,
    "btn_hospital_recover_green": AnchorType.BOTTOM,
    "icon_hospital_floating_help": AnchorType.CENTER,
    # Officer Recruitment Center
    "slot_officer_recruit_center": AnchorType.CENTER,
    "slot_subtext_free_green": AnchorType.CENTER,
    "slot_subtext_unavailable_white": AnchorType.CENTER,
    "header_officer_recruit": AnchorType.TOP,
    "btn_officer_recruit_free": AnchorType.BOTTOM,
    "btn_officer_recruit_10_normal": AnchorType.BOTTOM,
    "badge_officer_recruit_normal_order": AnchorType.BOTTOM,
    "btn_officer_recruit_10_elite": AnchorType.BOTTOM,
    "badge_officer_recruit_elite_order": AnchorType.BOTTOM,
    "btn_congrats_confirm_green": AnchorType.CENTER,
    # Commander Skill Harvest
    "btn_commander_skill_ready": AnchorType.BOTTOM,
    "title_commander_skills": AnchorType.BOTTOM,
    "icon_skill_harvest": AnchorType.BOTTOM,
    "btn_skill_use": AnchorType.BOTTOM,
    # Quest Task
    "quest_button": AnchorType.BOTTOM,
    "mc_quest_reward": AnchorType.BOTTOM,
    "quest_daily": AnchorType.TOP,
    "quest_growth": AnchorType.TOP,
    "growth_tab_action": AnchorType.TOP,
    "quest_reward_popup": AnchorType.CENTER,
    "daily_chest_closed_small": AnchorType.TOP,
    "daily_chest_closed_large": AnchorType.TOP,
    "daily_chest_opened_small": AnchorType.TOP,
    "growth_group_has_reward": AnchorType.TOP,
    "growth_claim_action": AnchorType.TOP,
    # Switch Account Task
    "btn_open_player_info": AnchorType.BOTTOM,
    "tab_account": AnchorType.BOTTOM,
    "btn_switch_account": AnchorType.CENTER,
    "input_username": AnchorType.CENTER,
    "input_password": AnchorType.CENTER,
    "btn_login": AnchorType.CENTER,
}


def get_anchor_for_frame(frame_name: str, box: Optional[Tuple[Tuple[float, float], Tuple[float, float]]] = None) -> AnchorType:
    """Return the designated AnchorType for a named frame, with fallback to box-geometry deduction."""
    if frame_name in FRAME_ANCHOR_MAP:
        return FRAME_ANCHOR_MAP[frame_name]
    if box is not None:
        return get_anchor_for_box(box)
    return AnchorType.TOP


def get_anchor_for_box(box: Tuple[Tuple[float, float], Tuple[float, float]]) -> AnchorType:
    """Tự động suy luận Anchor dựa trên vị trí tương đối của box trong màn hình chuẩn 652."""
    y_min = min(box[0][1], box[1][1])
    y_max = max(box[0][1], box[1][1])
    y_mid = (y_min + y_max) / 2.0
    
    # Thanh điều hướng đáy hoặc các nút hành động đáy thường bắt đầu từ y >= 0.80
    if y_mid >= 0.70 or y_min >= 0.80:
        return AnchorType.BOTTOM
    return AnchorType.TOP


def adapt_box_pixel(
    box: Tuple[Tuple[float, float], Tuple[float, float]],
    actual_width: int,
    actual_height: int,
    baseline_width: int = 400,
    baseline_height: int = 652,
    anchor: Optional[AnchorType] = None,
    rounded: bool = False,
) -> Tuple[Tuple[int, int], Tuple[int, int]]:
    """
    Quy đổi relative box ((x1, y1), (x2, y2)) sang absolute pixel [ (x1_px, y1_px), (x2_px, y2_px) ]
    có tính đến Anchor để tránh trượt vùng nhận diện trên màn hình dài.
    """
    if anchor is None:
        anchor = get_anchor_for_box(box)

    bx1 = min(box[0][0], box[1][0])
    by1 = min(box[0][1], box[1][1])
    bx2 = max(box[0][0], box[1][0])
    by2 = max(box[0][1], box[1][1])

    quantize = round if rounded else int

    # Chiều ngang (X) tỷ lệ trực tiếp theo actual_width (thường là 400)
    x1_px = quantize(bx1 * actual_width)
    x2_px = quantize(bx2 * actual_width)

    top_inset, bottom_inset = get_viewport_insets(actual_height)

    if anchor == AnchorType.BOTTOM:
        # Khoảng cách từ đáy màn hình chuẩn (trừ viền đen dưới nếu có)
        bottom_offset1 = baseline_height - quantize(by1 * baseline_height)
        bottom_offset2 = baseline_height - quantize(by2 * baseline_height)
        y1_px = actual_height - bottom_inset - bottom_offset1
        y2_px = actual_height - bottom_inset - bottom_offset2
    elif anchor == AnchorType.CENTER:
        # Neo ở giữa màn hình
        mid_actual = actual_height / 2.0
        mid_baseline = baseline_height / 2.0
        diff_from_mid1 = quantize(by1 * baseline_height) - mid_baseline
        diff_from_mid2 = quantize(by2 * baseline_height) - mid_baseline
        y1_px = int(mid_actual + diff_from_mid1)
        y2_px = int(mid_actual + diff_from_mid2)
    else:  # AnchorType.TOP
        y1_px = quantize(by1 * baseline_height) + top_inset
        y2_px = quantize(by2 * baseline_height) + top_inset

    # Đảm bảo y1_px <= y2_px và nằm trong khung hình
    ry1 = max(0, min(min(y1_px, y2_px), actual_height - 1))
    ry2 = max(ry1 + 1, min(max(y1_px, y2_px), actual_height))
    rx1 = max(0, min(x1_px, actual_width - 1))
    rx2 = max(rx1 + 1, min(x2_px, actual_width))

    return ((rx1, ry1), (rx2, ry2))


def adapt_box_center(
    box: Tuple[Tuple[float, float], Tuple[float, float]],
    actual_width: int,
    actual_height: int,
    baseline_width: int = 400,
    baseline_height: int = 652,
    anchor: Optional[AnchorType] = None
) -> Tuple[int, int]:
    """Tính tọa độ tâm của box có tính đến Anchor."""
    ((rx1, ry1), (rx2, ry2)) = adapt_box_pixel(
        box, actual_width, actual_height, baseline_width, baseline_height, anchor
    )
    return (rx1 + rx2) // 2, (ry1 + ry2) // 2


def adapt_point_pixel(
    point: Tuple[int, int],
    actual_width: int,
    actual_height: int,
    baseline_width: int = 400,
    baseline_height: int = 652,
    anchor: Optional[AnchorType] = None,
) -> Tuple[int, int]:
    """Quy d?i di?m baseline pixel sang actual pixel theo AnchorType."""
    x, y = point
    top_inset, bottom_inset = get_viewport_insets(actual_height)
    if anchor == AnchorType.BOTTOM:
        shift = actual_height - bottom_inset - baseline_height
    elif anchor == AnchorType.CENTER:
        shift = int((actual_height - baseline_height) * 0.5)
    else:  # TOP
        shift = top_inset
    x_px = int(round(x * actual_width / baseline_width)) if baseline_width != actual_width else x
    y_px = y + shift
    return (max(0, min(actual_width - 1, x_px)), max(0, min(actual_height - 1, y_px)))


def pad_box_pixel(
    box: Tuple[Tuple[int, int], Tuple[int, int]],
    actual_width: int,
    actual_height: int,
    pad_x: int,
    pad_y: int,
) -> Tuple[Tuple[int, int], Tuple[int, int]]:
    """M? r?ng box pixel thêm pad_x, pad_y và clip vào gi?i h?n khung hình."""
    (x1, y1), (x2, y2) = box
    return (
        (max(0, x1 - pad_x), max(0, y1 - pad_y)),
        (min(actual_width, x2 + pad_x), min(actual_height, y2 + pad_y)),
    )


# ---------------------------------------------------------------------------
# Khung hình chuẩn cho task đo vị trí theo tỉ lệ màn hình
# ---------------------------------------------------------------------------
class ReferenceFrame:
    """Bọc adapter để mọi điện thoại cho cùng một khung hình như S10+ (400x844, viền đen trên 39 px).

    Dùng cho task đọc vùng theo tỉ lệ (x, y) của cả ảnh thay vì gọi adapt_box_pixel: các vị trí đó được đo
    trên S10+. Ảnh máy khác được bỏ viền đen thật rồi thêm viền chuẩn; click/swipe đổi ngược lại. Ảnh đã đúng
    khung chuẩn thì giữ nguyên. Viền lấy từ get_viewport_insets (adapter đo ở mỗi lần chụp), không theo tên máy.

    Màn hình có tỉ lệ khác hẳn (LDPlayer 400x652) không quy đổi được bằng cách dời, nên giữ nguyên và ghi log.
    """
    TOP = LEGACY_TOP_INSETS[844]
    CONTENT = range(780, 851)          # chiều cao phần game đã biết là cùng bố cục: S10+ 805, Note10+ 822

    def __init__(self, raw):
        self.raw = raw                 # EntryRecovery và các bộ nhận diện dùng Anchor cần adapter gốc
        self._shift = 0
        self._bottom = None
        self._warned = False

    def __getattr__(self, name):
        return getattr(self.__dict__["raw"], name)

    def capture(self):
        img = self.raw.capture()
        if img is None or getattr(img, "size", 0) == 0:
            return img
        height = img.shape[0]
        top, bottom = get_viewport_insets(height)
        self._shift, self._bottom = 0, height - 1
        if height - top - bottom not in self.CONTENT:
            if not self._warned:
                self._warned = True
                logger.warning("Man hinh %dx%d (vien %d/%d) khac bo cuc chuan: vi tri co the lech",
                               img.shape[1], height, top, bottom)
            return img
        if (top, bottom) == (self.TOP, 0):
            return img
        self._shift = self.TOP - top
        content = img[top:height - bottom]
        framed = np.zeros((self.TOP + len(content), *img.shape[1:]), img.dtype)
        framed[self.TOP:] = content
        set_viewport_insets(len(framed), self.TOP, 0)
        return framed

    def _y(self, y):
        y = round(y) - self._shift
        return max(0, y) if self._bottom is None else max(0, min(y, self._bottom))

    def click(self, x, y):
        self.raw.click(x, self._y(y))

    def swipe(self, x1, y1, x2, y2, *args, **kwargs):
        self.raw.swipe(x1, self._y(y1), x2, self._y(y2), *args, **kwargs)
