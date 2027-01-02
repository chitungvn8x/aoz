"""
Task UI Schema Adapter -- Bridges raw task JSON schemas to user-facing UI descriptors.

Converts machine-facing JSON/Pydantic schemas into human-friendly, localized,
type-safe UI field definitions. Strictly prevents snake_case or raw identifier leakage.
Filters out internal/debug parameters from end-user forms.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple


class UiControlType(str, Enum):
    CHECKBOX = "CHECKBOX"
    SELECT = "SELECT"
    INTEGER = "INTEGER"
    FLOAT = "FLOAT"
    TEXT = "TEXT"
    TIME = "TIME"


class UiFieldCategory(str, Enum):
    USER = "USER"            # Primary user-facing setting
    ADVANCED = "ADVANCED"    # Secondary setting (collapsible/tunable)
    INTERNAL = "INTERNAL"    # Developer/debug only (hidden from user)


@dataclass
class UiFieldDescriptor:
    key: str
    label_vi: str
    label_en: str
    help_vi: str
    control_type: UiControlType
    default_value: Any
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    step: Optional[float] = None
    options: Optional[List[Tuple[str, str]]] = None  # (raw_value, display_label)
    category: UiFieldCategory = UiFieldCategory.USER
    disabled: bool = False
    disabled_by: Optional[str] = None  # key of the checkbox that switches this field off


# Internal keys that MUST NOT be shown in standard user forms
INTERNAL_FIELD_KEYS = {
    # File paths & diagnostics
    "screenshot_dir",
    "pattern_dir",
    # Delays, intervals & timeouts
    "poll_interval",
    "poll_interval_s",
    "transition_timeout",
    "modal_timeout_s",
    "timeout_s",
    "march_timeout",
    "post_shake_delay_s",
    "post_click_delay_s",
    "mining_animation_delay_s",
    "verify_poll_interval_s",
    "max_wait_drawer_s",
    "max_wait_congrats_s",
    # Thresholds
    "floating_help_threshold",
    "ready_threshold",
    "title_threshold",
    "harvest_threshold",
    "use_btn_threshold",
    "congrats_threshold",
    "header_threshold",
    "claim_threshold",
    "close_x_threshold",
    "close_threshold",
    "green_check_threshold",
    "match_threshold",
    "threshold",
    "tier_threshold",
    # Internal counts, retries, scan passes, swipes & redundant flags
    "max_scan_passes",
    "max_stabilize_attempts",
    "max_verify_attempts",
    "max_click_retries",
    "fail_closed_on_unresponsive",
    "max_dismiss_attempts",
    "max_recovery_attempts",
    "max_help_clicks",
    "max_swipes",
    "recruit_advanced",
    "enable_commander_skill",
    "enable_rewards_claim",
    "enable_exploration",
    "target_account",
    "scan_detail_level",
    "override_preset",
    "max_dispatches",
}

# Vietnamese translation dictionary for all known task parameters
FIELD_LOCALIZATION_VI: Dict[str, Tuple[str, str]] = {
    # (Label, Help text)
    "use_resources": ("Sử dụng túi tài nguyên", "Tự động sử dụng rương/túi tài nguyên khi thiếu nguyên liệu (tuyệt đối không dùng vàng)"),
    "stop_when_full": ("Dừng tuyển khi đủ quân cho các xe", "Bot vào Xưởng xe đọc tổng quân số, số xe và sức chứa một xe. Tổng quân đủ đầy mọi xe thì chỉ thu lính đã huấn luyện xong, không tuyển thêm. Chưa đủ thì xem lại sau mỗi lần thu lính; đủ rồi thì xem lại sau 7 ngày hoặc khi Xưởng xe lên cấp."),
    "auto_level_4": ("Tự lên lính cấp 4 khi nhà lính đã mở", "Doanh trại hay Xưởng cơ giới nào đã mở lính cấp 4 (nhà Lv.10) thì tuyển cấp 4, nhà chưa mở vẫn tuyển cấp đã chọn. Thiếu tài nguyên cho cấp 4 thì tuyển cấp đã chọn."),
    "target_level": ("Cấp độ quân huấn luyện", ""),
    "troop_slot": ("Loại quân huấn luyện", ""),
    "barracks_1": ("Doanh trại dũng sĩ 1", "Huấn luyện tại Doanh trại dũng sĩ 1"),
    "barracks_2": ("Doanh trại dũng sĩ 2", "Huấn luyện tại Doanh trại dũng sĩ 2"),
    "vehicle_factory_1": ("Xưởng cơ giới 1", "Huấn luyện tại Xưởng cơ giới 1"),
    "vehicle_factory_2": ("Xưởng cơ giới 2", "Huấn luyện tại Xưởng cơ giới 2"),
    "tech_factory": ("Xưởng công nghệ [Đang triển khai]", "Công trình đang trong quá trình phát triển"),
    "biolab": ("Phòng thí nghiệm [Đang triển khai]", "Công trình đang trong quá trình phát triển"),
    "resource_type": ("Loại tài nguyên thu gom", "Chọn loại tài nguyên cần xuất quân thu gom trên bản đồ"),
    "random_resource": ("Ngẫu nhiên", "Mỗi đội xe đi thu thập một loại tài nguyên ngẫu nhiên; loại nào không tìm thấy mỏ thì đổi sang loại khác"),
    "min_level": ("Cấp độ mỏ tối thiểu", "Cấp bậc mỏ tài nguyên thấp nhất tìm kiếm"),
    "max_level": ("Cấp độ mỏ tối đa", "Cấp bậc mỏ tài nguyên cao nhất tìm kiếm"),
    "fleet_count": ("Số xe tối đa (Fleets)", "Số xe/đạo quân tối đa hoạt động đồng thời trên bản đồ (mặc định 2). Chia đều quân theo số xe, xe về tiếp tục đánh."),
    "max_dispatches": ("Giới hạn tổng số lượt đánh", "Tổng số lượt xuất quân tối đa (0 = Không giới hạn, đánh đến khi hết thể lực/xăng)"),
    "max_minutes": ("Thời gian đánh tối đa (phút)", "Hết thời gian này thì không gửi thêm xe, sang việc kế tiếp; thể lực còn lại để lượt sau. 0 = không giới hạn. Không tính sự kiện, quái siêu cấp và lúc bot làm việc khác trong khi chờ xe."),
    "max_scan_passes": ("Số lượt quét tìm mỏ", "Số lần quét khu vực xung quanh trước khi kết thúc tác vụ"),
    "use_preset": ("Tổng số quân các xe bằng nhau", ""),
    "override_preset": ("Tối ưu hóa tỷ lệ lính", "Tự động phân bổ lại tỷ lệ các loại lính tối ưu khi xuất trận"),
    "configured_level": ("Cấp độ quái mục tiêu", "Cấp bậc quái vật trên bản đồ thế giới cần tấn công (1 - 30)"),
    "auto_level": ("Tự nâng cấp quái", "Bot tự chọn cấp quái mà mọi xe đều thắng cho từng tài khoản, quân mạnh lên thì thử cấp cao hơn."),
    "harvest_bubbles": ("Thu hoạch bong bóng trên đường quét", "Đang quét thành phố mà thấy bong bóng tài nguyên thì chạm để thu luôn."),
    "enable_event_boss": ("Đánh Mạt thế chủ mẫu", "Sự kiện khoảng 7 ngày một lần, 10 lượt. Đánh trước quái siêu cấp và quái thường; tự dùng kỹ năng Triệu hồi toàn quân để gọi hết quân về. Ngày không có sự kiện thì bỏ qua."),
    "enable_iron_fist": ("Thiết quyền tận thế", "Sự kiện khoảng 7 ngày một lần, 10 lượt, đánh bằng toàn bộ quân ngay lần chạy đầu trong ngày. Tự triệu hồi quân về trước; xe nào chưa về được thì vẫn đánh với quân trong thành. Ngày không có sự kiện thì bỏ qua."),
    "enable_elite_monster": ("Đánh quái siêu cấp", "Đánh hết 2 lượt Khiêu chiến Zombie siêu cấp của liên minh trước khi đánh quái thường. Mỗi ngày một lần, lượt mới lúc 7 giờ sáng."),
    "enable_ruins_exploration": ("Thăm dò phế tích", "Mỗi ngày một lần, chạy trước khi đánh quái và thu thập. Gửi toàn bộ quân, chờ quân về rồi mới gửi lượt tiếp. Tự dò tầng cao nhất đánh được ở từng khu vực. Mỗi lượt tốn 5 xăng."),
    "ruins_max_power_ratio": ("Phế tích: thử tầng mới khi quái mạnh tối đa (lần)", "Chỉ thử tầng chưa qua khi lực chiến quái không quá số lần này so với lực chiến quân gửi đi. Mặc định 1.5."),
    "enable_black_market": ("Giao dịch chợ đen", "Bán tài nguyên, đổi và mua các món được chọn bên dưới. Hàng làm mới sau 8 giờ, chạy ở lần thức dậy kế tiếp theo lịch. Không bao giờ dùng vàng."),
    "market_commander_xp": ("Chợ đen: mua Kinh nghiệm nhân vật", "Ưu tiên mua đầu tiên."),
    "market_speedup": ("Chợ đen: lấy Tăng tốc dùng chung", "Mua và đổi lấy, ưu tiên thứ hai."),
    "market_speedup_build": ("Chợ đen: lấy Tăng tốc xây dựng", "Mua và đổi lấy, ưu tiên thứ ba."),
    "market_speedup_heal": ("Chợ đen: lấy Tăng tốc chữa trị", "Mua và đổi lấy, ưu tiên cuối."),
    "enable_soldier_promotion": ("Thăng chức binh sĩ", "Nhận lính đã thăng chức xong rồi gửi đợt mới: chỉ lính cấp I và II, cấp thấp trước, giữ nguyên số lượng game điền sẵn. Không có lính phù hợp thì bỏ qua. Không dùng vàng, không tăng tốc."),
    "enable_alliance_gifts": ("Lễ vật liên minh", "Nhận nhiệm vụ liên minh hàng ngày, lễ vật liên minh và rương bảng xếp hạng. Tòa nhà không có hộp quà thì bỏ qua. Thành phố còn khai phá thì để sau."),
    "enable_z_coin_shop": ("Giao dịch xu Z", "Bán hết mảnh sĩ quan màu xanh lấy xu Z, dùng xu Z mua tăng tốc dùng chung và tăng tốc xây dựng. Không bán mảnh cam, không dùng vàng làm mới."),
    "z_sell_purple": ("Bán cả mảnh sĩ quan màu tím", "Bỏ chọn thì chỉ bán mảnh màu xanh."),
    "z_buy_orange": ("Mua mảnh sĩ quan màu cam", "Chỉ mua mảnh của các sĩ quan được chọn. Thứ tự mua: mảnh sĩ quan cam, mảnh thiết bị, rồi tăng tốc. Không đủ xu cho món ưu tiên thì mua món tiếp theo."),
    "z_buy_equipment": ("Mua mảnh thiết bị", "Chỉ mua mảnh của các thiết bị được chọn."),
    "enable_officer_training": ("Bồi dưỡng sĩ quan", "Mỗi ngày một lần, dùng thẻ kinh nghiệm bồi dưỡng một sĩ quan đúng số kinh nghiệm đã đặt."),
    "officer_type": ("Loại sĩ quan", "Chọn loại trước, danh sách sĩ quan bên cạnh đổi theo."),
    "officer_name": ("Sĩ quan được bồi dưỡng", "Tài khoản chưa có sĩ quan này thì bỏ qua."),
    "officer_exp_per_day": ("Kinh nghiệm mỗi ngày", "Bội số của 500. Ưu tiên thẻ lớn trước: 4000 = 1 thẻ 3000 + 1 thẻ 1000."),
    "enable_tech_research": ("Nghiên cứu công nghệ", "Nghiên cứu mỗi khi Trung tâm khoa học trống, ở các lần thức dậy theo lịch. Chọn công nghệ đủ điều kiện đầu tiên từ trái sang phải rồi xuống dưới. Không dùng vàng."),
    "research_branch": ("Nhánh xem trước tiên", "Nhánh này không có công nghệ nào đủ điều kiện thì xem tiếp các nhánh còn lại."),
    "research_use_speedups": ("Sử dụng tăng tốc", "Chỉ dùng tăng tốc nghiên cứu (màu cam), không dùng tăng tốc dùng chung."),
    "search_only": ("Chỉ tìm kiếm (Không đánh)", "Chỉ tìm vị trí quái và định vị, không gửi quân tấn công"),
    "enable_free_recruit": ("Chiêu mộ miễn phí", "Tự động nhận lượt chiêu mộ sĩ quan miễn phí hàng ngày nếu có"),
    "enable_normal_recruit": ("Chiêu mộ thường x10", "Tự động thực hiện chiêu mộ thường 10 lần khi có đủ từ 9 vé trở lên"),
    "enable_elite_recruit": ("Chiêu mộ cao cấp x10", "Tự động thực hiện chiêu mộ cao cấp 10 lần khi có đủ từ 9 vé trở lên"),
    "recruit_advanced": ("Chiêu mộ cao cấp x10", "Tự động thực hiện chiêu mộ cao cấp 10 lần khi có đủ từ 9 vé trở lên"),
    "ticket_threshold": ("Ngưỡng vé tối thiểu", "Số vé chiêu mộ tối thiểu trong túi để thực hiện quay 10 lần"),
    "enable_collect": ("Thu nhận lính đã khỏi", "Tự động thu nhận thương binh đã điều trị xong từ trung tâm hậu cần"),
    "enable_heal": ("Chữa trị thương binh mới", "Bắt đầu điều trị thương binh đang nằm viện"),
    "enable_alliance_help": ("Yêu cầu bang hội giúp đỡ", "Gửi yêu cầu trợ giúp tới liên minh ngay sau khi bấm chữa trị"),
    "enable_rewards_claim": ("Tự động nhận quà", "Tự động nhận rương phần thưởng tích lũy"),
    "enable_exploration": ("Tiến hành khám phá", "Tự động gửi đội thám hiểm vào khu vực sinh hóa"),
    "max_help_clicks": ("Số lần bấm viện trợ tối đa", "Giới hạn số lần bấm nút trợ giúp bang hội mỗi chu kỳ"),
    "enable_commander_skill": ("Kích hoạt kỹ năng chỉ huy", "Tự động kích hoạt kỹ năng thu hoạch nhanh khi sẵn sàng"),
    "enable_harvest_skill": ("Kỹ năng thu hoạch nhanh", "Tự động kích hoạt kỹ năng thu hoạch nhanh của Chỉ huy"),
    "require_red_dot": ("Chỉ dùng khi có chấm đỏ", "Chỉ kích hoạt kỹ năng khi phát hiện biểu tượng chấm đỏ thông báo"),
    "max_swipes": ("Số lần lắc màn hình", "Số lượt lắc thu hoạch tài nguyên toàn thành phố"),
    "target_account": ("Tài khoản mục tiêu", "Định danh tài khoản cần chuyển sang"),
    "scan_detail_level": ("Mức độ quét chi tiết", "Độ sâu khi quét thông tin thành phố"),
    "estimated_gather_time": ("Thời gian khai thác dự kiến (HH:MM:SS)", ""),
    'target_building': ("Công trình mục tiêu", "Chọn loại công trình cần nâng cấp trong Main City (19 công trình)"),
    "main_hall_max_level": ("Giới hạn cấp Chủ thành", "Chủ thành đạt cấp này thì không nâng thêm, kể cả khi công trình khác cần"),
    "workshop_max_level": ("Giới hạn cấp Xưởng cơ giới", "Xưởng cơ giới đạt cấp này thì không nâng thêm, kể cả khi công trình khác cần"),
    "camp_max_level": ("Giới hạn cấp Doanh trại Dũng sĩ", "Doanh trại Dũng sĩ đạt cấp này thì không nâng thêm, kể cả khi công trình khác cần"),
    'max_dependency_depth': ("Độ sâu giải quyết phụ thuộc", "Cấp độ phụ thuộc tối đa tự động nhảy tới nâng cấp trước (tối đa 3)"),
}

# Enum value labels in Vietnamese
ENUM_LOCALIZATION_VI: Dict[str, Dict[str, str]] = {
    "resource_type": {
        "food": "Lương thực",
        "oil": "Dầu mỏ",
        "iron": "Quặng sắt",
        "mineral": "Khoáng sản",
    },
    "scan_detail_level": {
        "BASIC": "Cơ bản (Nhanh)",
        "FULL": "Toàn diện (Đầy đủ)",
    },
    "target_building": {
        'building_main_hall': 'Chủ thành',
        'building_garage': 'Xưởng xe',
        'building_depot': 'Kho tài nguyên',
        'building_hospital': 'Bệnh viện',
        'building_academy': 'Trung tâm khoa học',
        'building_embassy': 'Đại sứ quán',
        'building_recon_center': 'Trung tâm trinh sát',
        'building_city_wall': 'Tường thành',
        'building_farm': 'Nông trại',
        'building_oil_refinery': 'Mỏ dầu',
        'building_steel_mill': 'Mỏ thép',
        'building_training_grounds': 'Bãi tập binh',
        'building_mineral_mine': 'Mỏ khoáng sản',
        'building_medic_station': 'Căn cứ phục hồi',
        'building_camp': 'Doanh trại Dũng sĩ',
        'building_factory': 'Xưởng công nghệ',
        'building_workshop': 'Xưởng cơ giới',
        'building_dispatch_center': 'Trung tâm điều hành',
        'building_house': 'Nhà dân',
    },
}


class TaskUiSchemaAdapter:
    """Authoritative adapter translating raw Task schemas into structured UI forms."""

    @classmethod
    def adapt_schema(cls, task_key: str, schema_dict: Dict[str, Any]) -> List[UiFieldDescriptor]:
        """
        Converts a raw JSON schema dictionary for task_key into clean UiFieldDescriptors.
        Excludes INTERNAL fields. Maps all variables to polished Vietnamese.
        """
        descriptors: List[UiFieldDescriptor] = []

        for field_key, spec in (schema_dict or {}).items():
            if not isinstance(spec, dict):
                continue

            # Classify category
            if field_key in INTERNAL_FIELD_KEYS:
                category = UiFieldCategory.INTERNAL
            else:
                category = UiFieldCategory.USER

            # Only expose USER category to the default form (lists exist only in the web form)
            if category == UiFieldCategory.INTERNAL or spec.get("type") == "array":
                continue

            # Resolve labels
            if field_key in FIELD_LOCALIZATION_VI:
                label_vi, help_vi = FIELD_LOCALIZATION_VI[field_key]
            else:
                # Clean fallback: humanize title or key, NEVER show raw snake_case
                raw_title = spec.get("title") or field_key.replace("_", " ").title()
                label_vi = f"{raw_title}"
                help_vi = spec.get("description") or f"Cấu hình {label_vi.lower()}"

            label_en = spec.get("title") or field_key.replace("_", " ").title()
            field_type = str(spec.get("type", "string")).lower()
            default_val = spec.get("default")

            # Determine control type
            options = None
            if "enum" in spec and spec["enum"]:
                control_type = UiControlType.SELECT
                raw_options = spec["enum"]
                enum_map = ENUM_LOCALIZATION_VI.get(field_key, {})
                spec_enum_titles = spec.get("enum_titles") or spec.get("enumTitles") or {}
                if field_key == 'target_building':
                    spec_enum_titles = {**spec_enum_titles, **enum_map}
                options = [(opt, spec_enum_titles.get(opt) or enum_map.get(str(opt), str(opt).capitalize())) for opt in raw_options]
            elif field_type == "boolean":
                control_type = UiControlType.CHECKBOX
                if default_val is None:
                    default_val = False
            elif field_type == "integer":
                control_type = UiControlType.INTEGER
                if default_val is None:
                    default_val = 0
            elif field_type == "number":
                control_type = UiControlType.FLOAT
                if default_val is None:
                    default_val = 0.0
            elif field_key in ("estimated_gather_time", "estimated_harvest_time") or spec.get("format") == "time" or field_type == "duration":
                control_type = UiControlType.TIME
                if default_val is None:
                    default_val = ""
            else:
                control_type = UiControlType.TEXT
                if default_val is None:
                    default_val = ""

            # Min / Max / Step
            min_val = spec.get("minimum", spec.get("min"))
            max_val = spec.get("maximum", spec.get("max"))
            step_val = spec.get("multipleOf", spec.get("step"))

            # Sensible defaults for known fields
            if control_type == UiControlType.INTEGER:
                if min_val is None:
                    min_val = 0 if "max_dispatches" in field_key or field_key.startswith("cond_") else 1
                if max_val is None:
                    if "level" in field_key:
                        max_val = 30 if "configured_level" in field_key else (6 if "max_level" in field_key else 4)
                    elif "dispatches" in field_key:
                        max_val = 10
                    elif "slot" in field_key:
                        max_val = 2
                    else:
                        max_val = 9999
                if step_val is None:
                    step_val = 1
            elif control_type == UiControlType.FLOAT:
                if min_val is None:
                    min_val = 0.0
                if max_val is None:
                    max_val = 100.0
                if step_val is None:
                    step_val = 0.5

            is_disabled = bool(spec.get("disabled", False)) or ("[Đang triển khai]" in label_vi)

            desc = UiFieldDescriptor(
                key=field_key,
                label_vi=label_vi,
                label_en=label_en,
                help_vi=help_vi,
                control_type=control_type,
                default_value=default_val,
                min_value=min_val,
                max_value=max_val,
                step=step_val,
                options=options,
                category=category,
                disabled=is_disabled,
                disabled_by=spec.get("disabled_by"),
            )
            descriptors.append(desc)

        return descriptors
