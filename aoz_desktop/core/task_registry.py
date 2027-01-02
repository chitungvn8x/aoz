"""
AOZ Desktop Task Registry.

Provides discovery, metadata catalog, configuration schema reflection,
and default parameter generation for all automation tasks across the AOZ suite.
Strictly interfaces via programmatic contracts; contains zero gameplay logic.
"""

from __future__ import annotations

import importlib
import logging
from typing import Any, Dict, List, Optional
from pydantic import BaseModel

logger = logging.getLogger(__name__)


class TaskMetadata(BaseModel):
    """Metadata describing an automation task available to the application layer."""

    key: str
    name_vi: str
    name_en: str
    category: str
    description_vi: str
    description_en: str
    icon: str
    supports_dynamic_wake: bool
    phone_supported: bool
    is_available: bool
    user_addable: bool = True
    is_gather_march: bool = False
    # Returns next_wake_at, so a script holding it can use Auto Schedule.
    provides_dynamic_eta: bool = False
    self_navigating_entry: bool = False
    has_user_parameters: bool = True


# Registry mapping task_key to (module_name, class_name)
TASK_CLASS_MAPPING: Dict[str, tuple[str, str]] = {
    "city_harvest_task": ("city_harvest_task", "CityHarvestTask"),
    "alliance_help_task": ("alliance_help_task", "AllianceHelpTask"),
    "alliance_tech_task": ("alliance_tech_task", "AllianceTechTask"),
    "bio_exploration_task": ("bio_exploration_task", "BioExplorationTask"),
    "commander_skill_task": ("commander_skill_task", "CommanderSkillTask"),
    "daily_login_task": ("daily_login_task", "DailyLoginTask"),
    "officer_recruit_task": ("officer_recruit_task", "OfficerRecruitTask"),
    "wounded_healing_task": ("wounded_healing_task", "WoundedHealingTask"),
    "army_task": ("army_task", "ArmyTask"),
    "gather_task": ("gather_task", "GatherTask"),
    "monster_task": ("monster_task", "MonsterTask"),
    "quest_task": ("quest_task", "QuestTask"),
    "read_email_task": ("read_email_task", "ReadEmailTask"),
    "switch_account_task": ("switch_account_task", "SwitchAccountTask"),
    "building_upgrade_task": ("building_upgrade_task", "BuildingUpgradeTask"),
    "city_expansion_task": ("city_expansion_task", "CityExpansionTask"),
    "city_development_task": ("city_development_task", "CityDevelopmentTask"),
    "revival_plan_task": ("revival_plan_task", "RevivalPlanTask"),
    "seven_day_plan_task": ("seven_day_plan_task", "SevenDayPlanTask"),
}

# Registry mapping ADR-0005 task_key to (module_name, config_class_name)
ADR0005_CONFIG_MAPPING: Dict[str, tuple[str, str]] = {
    "city_harvest_task": ("city_harvest_task", "CityHarvestConfig"),
    "alliance_help_task": ("alliance_help_task", "AllianceHelpConfig"),
    "alliance_tech_task": ("alliance_tech_task", "AllianceTechConfig"),
    "bio_exploration_task": ("bio_exploration_task", "BioExplorationConfig"),
    "commander_skill_task": ("commander_skill_task", "CommanderSkillConfig"),
    "daily_login_task": ("daily_login_task", "DailyLoginConfig"),
    "officer_recruit_task": ("officer_recruit_task", "OfficerRecruitConfig"),
    "wounded_healing_task": ("wounded_healing_task", "WoundedHealingConfig"),
    "army_task": ("army_task", "ArmyConfig"),
    "switch_account_task": ("switch_account_task", "SwitchAccountConfig"),
    "building_upgrade_task": ("building_upgrade_task", "BuildingUpgradeConfig"),
    "city_expansion_task": ("city_expansion_task", "CityExpansionConfig"),
    "city_development_task": ("city_development_task", "CityDevelopmentConfig"),
    "revival_plan_task": ("revival_plan_task", "RevivalPlanConfig"),
    "seven_day_plan_task": ("seven_day_plan_task", "SevenDayPlanConfig"),
}

# The authoring catalog is intentionally fixed. Core services are registered
# below for runtime lookup, but must never appear as user-addable gameplay tasks.
GAMEPLAY_TASK_KEYS: tuple[str, ...] = (
    "gather_task",
    "monster_task",
    "quest_task",
    "city_harvest_task",
    "alliance_help_task",
    "commander_skill_task",
    "army_task",
    "read_email_task",
    "officer_recruit_task",
    "bio_exploration_task",
    "alliance_tech_task",
    "building_upgrade_task",
    "wounded_healing_task",
    "city_expansion_task",
    "city_development_task",
    "revival_plan_task",
    "seven_day_plan_task",
)

# Dynamic schema providers registered at runtime
DYNAMIC_SCHEMA_PROVIDERS: Dict[str, Any] = {}

# Authoritative user-facing parameter localization and UI metadata catalog
TROOP_LEVEL_TITLES = {0: "Cao nhất đang mở"}         # army_task target_level 0: the highest open one, up to 4

GLOBAL_PARAMETER_METADATA: Dict[str, Dict[str, Any]] = {
    # Expedition / Gathering
    "resource_type": {
        "title": "Loại tài nguyên thu gom",
        "description": "Chọn loại tài nguyên cần xuất quân thu gom trên bản đồ thế giới",
        "type": "string",
        "default": "food",
        "enum": ["food", "oil", "iron", "mineral"],
        "enum_titles": {
            "food": "Lương thực",
            "oil": "Dầu mỏ",
            "iron": "Quặng sắt",
            "mineral": "Khoáng sản",
        },
    },
    "min_level": {
        "title": "Cấp mỏ tối thiểu",
        "description": "Cấp bậc mỏ tài nguyên thấp nhất tìm kiếm trên bản đồ (1 - 6)",
        "type": "integer",
        "default": 1,
        "minimum": 1,
        "maximum": 6,
    },
    "max_level": {
        "title": "Cấp mỏ tối đa",
        "description": "Cấp bậc mỏ tài nguyên cao nhất tìm kiếm trên bản đồ (1 - 6)",
        "type": "integer",
        "default": 6,
        "minimum": 1,
        "maximum": 6,
    },
    "max_dispatches": {
        "title": "Giới hạn tổng số lượt đánh",
        "description": "Tổng số lượt xuất quân tối đa (0 = Không giới hạn, đánh đến khi hết thể lực/xăng)",
        "type": "integer",
        "default": 0,
        "minimum": 0,
        "maximum": 50,
    },
    "fleet_count": {
        "title": "Số xe tối đa (Fleets)",
        "description": "Số xe/đạo quân tối đa hoạt động đồng thời trên bản đồ (1 - 10, mặc định 2). Chia quân đều theo số xe. Khi xe về tiếp tục đánh.",
        "type": "integer",
        "default": 2,
        "minimum": 1,
        "maximum": 10,
    },
    "max_scan_passes": {
        "title": "Số lượt quét tìm kiếm",
        "description": "Số lượt quét khu vực xung quanh trước khi kết thúc tác vụ",
        "type": "integer",
        "default": 2,
        "minimum": 1,
        "maximum": 10,
    },
    "poll_interval": {
        "title": "Khoảng thời gian kiểm tra (giây)",
        "description": "Khoảng thời gian chờ giữa các lần kiểm tra trạng thái màn hình",
        "type": "number",
        "default": 0.5,
        "minimum": 0.1,
        "maximum": 30.0,
    },
    "poll_interval_s": {
        "title": "Khoảng thời gian thăm dò (giây)",
        "description": "Chu kỳ thăm dò trạng thái màn hình",
        "type": "number",
        "default": 0.5,
        "minimum": 0.1,
        "maximum": 5.0,
    },
    "transition_timeout": {
        "title": "Thời gian chờ chuyển cảnh (giây)",
        "description": "Thời gian chờ tối đa khi chuyển đổi màn hình game",
        "type": "number",
        "default": 10.0,
        "minimum": 1.0,
        "maximum": 60.0,
    },
    "estimated_gather_time": {
        "title": "Thời gian khai thác dự kiến (HH:MM:SS)",
        "description": "",
        "type": "string",
        "default": "",
    },
    "use_preset": {
        "title": "Tổng số quân các xe bằng nhau",
        "description": "",
        "type": "boolean",
        "default": True,
    },
    "override_preset": {
        "title": "Tối ưu hóa tỷ lệ lính",
        "description": "Tự động phân bổ lại tỷ lệ các loại lính tối ưu khi xuất trận",
        "type": "boolean",
        "default": True,
    },
    # Monster Hunting
    "configured_level": {
        "title": "Cấp độ quái mục tiêu",
        "description": "Cấp bậc quái vật trên bản đồ thế giới cần tấn công (1 - 30)",
        "type": "integer",
        "default": 8,
        "minimum": 1,
        "maximum": 30,
    },
    "auto_level": {
        "title": "Tự nâng cấp quái",
        "description": "Bot tự chọn cấp quái mà mọi xe đều thắng cho từng tài khoản, quân mạnh lên thì thử cấp cao hơn.",
        "type": "boolean",
        "default": False,
    },
    "max_minutes": {
        "title": "Thời gian đánh tối đa (phút)",
        "description": "Hết thời gian này thì không gửi thêm xe, sang việc kế tiếp; thể lực còn lại để lượt sau. 0 = không giới hạn. Không tính sự kiện, quái siêu cấp và lúc bot làm việc khác trong khi chờ xe.",
        "type": "integer",
        "default": 0,
        "minimum": 0,
        "maximum": 120,
    },
    "search_only": {
        "title": "Chỉ tìm kiếm (Không đánh)",
        "description": "Chỉ tìm vị trí quái và định vị mục tiêu, không gửi quân tấn công",
        "type": "boolean",
        "default": False,
    },
    "march_timeout": {
        "title": "Thời gian hành quân tối đa (giây)",
        "description": "Thời gian tối đa chờ đoàn quân di chuyển và đánh quái xong",
        "type": "number",
        "default": 600.0,
        "minimum": 10.0,
        "maximum": 600.0,
    },
    # Hospital / Wounded Healing
    "enable_collect": {
        "title": "Thu nhận lính đã khỏi",
        "description": "Tự động thu nhận thương binh đã điều trị xong từ trung tâm hậu cần",
        "type": "boolean",
        "default": True,
    },
    "enable_heal": {
        "title": "Chữa trị thương binh mới",
        "description": "Bắt đầu điều trị thương binh đang nằm viện",
        "type": "boolean",
        "default": True,
    },
    "enable_alliance_help": {
        "title": "Yêu cầu bang hội giúp đỡ",
        "description": "Gửi yêu cầu trợ giúp tới liên minh ngay sau khi bấm chữa trị",
        "type": "boolean",
        "default": True,
    },
    "floating_help_threshold": {
        "title": "Ngưỡng nhận diện nút giúp nổi",
        "description": "Độ chính xác nhận diện biểu tượng trợ giúp lơ lửng trên bệnh viện",
        "type": "number",
        "default": 0.85,
        "minimum": 0.1,
        "maximum": 1.0,
    },
    # Army Recruitment
    "use_resources": {
        "title": "Sử dụng túi tài nguyên",
        "description": "",
        "type": "boolean",
        "default": False,
    },
    "target_level": {
        "title": "Cấp độ quân huấn luyện",
        "description": "",
        "type": "integer",
        "default": 1,
        "minimum": 0,
        "maximum": 6,
        "enum": [0, 1, 2, 3, 4, 5, 6],
        "enum_titles": TROOP_LEVEL_TITLES,
    },
    "auto_level_4": {
        "title": "Tự lên lính cấp 4 khi nhà lính đã mở",
        "description": "Doanh trại hay Xưởng cơ giới nào đã mở lính cấp 4 (nhà Lv.10) thì tuyển cấp 4, nhà chưa mở vẫn tuyển cấp đã chọn. Thiếu tài nguyên cho cấp 4 thì tuyển cấp đã chọn.",
        "type": "boolean",
        "default": False,
    },
    "troop_slot": {
        "title": "Loại quân huấn luyện",
        "description": "",
        "type": "integer",
        "default": 1,
        "minimum": 1,
        "maximum": 2,
        "enum": [1, 2],
    },
    "barracks_1": {
        "title": "Doanh trại dũng sĩ 1",
        "type": "boolean",
        "default": True,
        "description": "Huấn luyện tại Doanh trại dũng sĩ 1",
    },
    "barracks_2": {
        "title": "Doanh trại dũng sĩ 2",
        "type": "boolean",
        "default": True,
        "description": "Huấn luyện tại Doanh trại dũng sĩ 2",
    },
    "vehicle_factory_1": {
        "title": "Xưởng cơ giới 1",
        "type": "boolean",
        "default": True,
        "description": "Huấn luyện tại Xưởng cơ giới 1",
    },
    "vehicle_factory_2": {
        "title": "Xưởng cơ giới 2",
        "type": "boolean",
        "default": True,
        "description": "Huấn luyện tại Xưởng cơ giới 2",
    },
    "tech_factory": {
        "title": "Xưởng công nghệ [Đang triển khai]",
        "type": "boolean",
        "default": False,
        "disabled": True,
        "description": "Công trình đang trong quá trình phát triển",
    },
    "biolab": {
        "title": "Phòng thí nghiệm [Đang triển khai]",
        "type": "boolean",
        "default": False,
        "disabled": True,
        "description": "Công trình đang trong quá trình phát triển",
    },
    # City Harvest
    "max_stabilize_attempts": {
        "title": "Số lần ổn định màn hình tối đa",
        "description": "Số lần thử kiểm tra ổn định giao diện trước khi hủy tác vụ",
        "type": "integer",
        "default": 6,
        "minimum": 1,
        "maximum": 20,
    },
    "post_shake_delay_s": {
        "title": "Thời gian chờ sau khi lắc (giây)",
        "description": "Thời gian chờ hiệu ứng thu hoạch sau khi lắc màn hình",
        "type": "number",
        "default": 2.5,
        "minimum": 0.5,
        "maximum": 10.0,
    },
    "close_threshold": {
        "title": "Ngưỡng nhận diện nút đóng",
        "description": "Độ nhạy nhận diện nút X đóng các cửa sổ quảng cáo",
        "type": "number",
        "default": 0.12,
        "minimum": 0.01,
        "maximum": 1.0,
    },
    # Alliance Help
    "post_click_delay_s": {
        "title": "Độ trễ sau khi thao tác (giây)",
        "description": "Thời gian chờ sau thao tác bấm trước khi xác minh hoặc thao tác tiếp",
        "type": "number",
        "default": 1.2,
        "minimum": 0.1,
        "maximum": 5.0,
    },
    "max_verify_attempts": {
        "title": "Số lần kiểm tra xác minh",
        "description": "Số lần kiểm tra biểu tượng trợ giúp đã biến mất",
        "type": "integer",
        "default": 3,
        "minimum": 1,
        "maximum": 10,
    },
    "verify_poll_interval_s": {
        "title": "Khoảng thời gian kiểm tra (giây)",
        "description": "Thời gian chờ giữa các lần kiểm tra xác minh",
        "type": "number",
        "default": 0.4,
        "minimum": 0.1,
        "maximum": 2.0,
    },
    "max_click_retries": {
        "title": "Số lần thử bấm lại",
        "description": "Số lần bấm lại nếu biểu tượng trợ giúp vẫn còn xuất hiện",
        "type": "integer",
        "default": 2,
        "minimum": 0,
        "maximum": 5,
    },
    "fail_closed_on_unresponsive": {
        "title": "Dừng an toàn khi không phản hồi",
        "description": "Báo lỗi và dừng an toàn nếu nút trợ giúp không phản hồi",
        "type": "boolean",
        "default": True,
    },
    # Alliance Tech
    "max_individual_donations": {
        "title": "Số lần cống hiến đơn tối đa",
        "description": "Số lần bấm cống hiến đơn tối đa trước khi kiểm tra popup",
        "type": "integer",
        "default": 4,
        "minimum": 1,
        "maximum": 25,
    },
    "accept_quick_donate": {
        "title": "Tự động cống hiến nhanh",
        "description": "Tự động đồng ý popup hoàn thành nhanh khi xuất hiện",
        "type": "boolean",
        "default": True,
    },
    "match_threshold": {
        "title": "Ngưỡng nhận diện hình ảnh",
        "description": "Độ chính xác nhận diện template cống hiến công nghệ",
        "type": "number",
        "default": 0.80,
        "minimum": 0.1,
        "maximum": 1.0,
    },
    # Bio Exploration
    "max_exploration_rounds": {
        "title": "Số lượt thám hiểm tối đa",
        "description": "Số vòng thám hiểm mỏ sinh hóa tối đa mỗi lần chạy",
        "type": "integer",
        "default": 3,
        "minimum": 1,
        "maximum": 10,
    },
    "max_refresh_attempts": {
        "title": "Số lần làm mới miễn phí",
        "description": "Số lần làm mới tối đa để tìm mỏ phẩm cấp cao nhất",
        "type": "integer",
        "default": 3,
        "minimum": 0,
        "maximum": 10,
    },
    "mining_animation_delay_s": {
        "title": "Thời gian chờ khai thác (giây)",
        "description": "Thời gian chờ hiệu ứng khai thác hoàn tất",
        "type": "number",
        "default": 2.0,
        "minimum": 0.5,
        "maximum": 10.0,
    },
    "threshold": {
        "title": "Ngưỡng nhận diện nút bấm",
        "description": "Độ nhạy nhận diện template nút và mốc giao diện",
        "type": "number",
        "default": 0.15,
        "minimum": 0.01,
        "maximum": 1.0,
    },
    "tier_threshold": {
        "title": "Ngưỡng nhận diện phẩm cấp",
        "description": "Độ nhạy nhận diện huy hiệu phẩm chất mỏ",
        "type": "number",
        "default": 0.25,
        "minimum": 0.01,
        "maximum": 1.0,
    },
    # Commander Skill
    "ready_threshold": {
        "title": "Ngưỡng nhận diện kỹ năng sẵn sàng",
        "description": "Độ nhạy nhận diện nút kỹ năng đã hồi chiêu",
        "type": "number",
        "default": 0.30,
        "minimum": 0.01,
        "maximum": 1.0,
    },
    "title_threshold": {
        "title": "Ngưỡng nhận diện tiêu đề kỹ năng",
        "description": "Độ nhạy nhận diện bảng danh sách kỹ năng chỉ huy",
        "type": "number",
        "default": 0.30,
        "minimum": 0.01,
        "maximum": 1.0,
    },
    "harvest_threshold": {
        "title": "Ngưỡng nhận diện kỹ năng thu hoạch",
        "description": "Độ nhạy nhận diện biểu tượng kỹ năng thu hoạch nhanh",
        "type": "number",
        "default": 0.20,
        "minimum": 0.01,
        "maximum": 1.0,
    },
    "use_btn_threshold": {
        "title": "Ngưỡng nhận diện nút kích hoạt",
        "description": "Độ nhạy nhận diện nút Sử dụng kỹ năng",
        "type": "number",
        "default": 0.20,
        "minimum": 0.01,
        "maximum": 1.0,
    },
    "congrats_threshold": {
        "title": "Ngưỡng nhận diện chúc mừng",
        "description": "Độ nhạy nhận diện hộp thoại chúc mừng kích hoạt thành công",
        "type": "number",
        "default": 0.20,
        "minimum": 0.01,
        "maximum": 1.0,
    },
    "max_wait_drawer_s": {
        "title": "Thời gian chờ mở danh sách kỹ năng (giây)",
        "description": "Thời gian tối đa chờ ngăn kéo danh sách kỹ năng trượt ra",
        "type": "number",
        "default": 4.0,
        "minimum": 1.0,
        "maximum": 15.0,
    },
    "max_wait_congrats_s": {
        "title": "Thời gian chờ thông báo kết quả (giây)",
        "description": "Thời gian chờ popup chúc mừng xuất hiện sau khi kích hoạt",
        "type": "number",
        "default": 3.0,
        "minimum": 0.5,
        "maximum": 10.0,
    },
    # Daily Login
    "modal_timeout_s": {
        "title": "Thời gian chờ bảng điểm danh (giây)",
        "description": "Thời gian chờ modal điểm danh xuất hiện trước khi bỏ qua",
        "type": "number",
        "default": 5.0,
        "minimum": 2.0,
        "maximum": 30.0,
    },
    "max_dismiss_attempts": {
        "title": "Số lần đóng quảng cáo tối đa",
        "description": "Số lần tối đa thử bấm đóng các popup sự kiện và thông báo",
        "type": "integer",
        "default": 5,
        "minimum": 1,
        "maximum": 15,
    },
    "max_recovery_attempts": {
        "title": "Số lần phục hồi màn hình chính",
        "description": "Số lần tối đa thử quay lại giao diện thành phố chính",
        "type": "integer",
        "default": 6,
        "minimum": 1,
        "maximum": 15,
    },
    "header_threshold": {
        "title": "Ngưỡng nhận diện tiêu đề điểm danh",
        "description": "Độ nhạy nhận diện thanh tiêu đề điểm danh hàng ngày",
        "type": "number",
        "default": 0.15,
        "minimum": 0.01,
        "maximum": 1.0,
    },
    "claim_threshold": {
        "title": "Ngưỡng nhận diện nút nhận thưởng",
        "description": "Độ nhạy nhận diện nút Nhận phần thưởng",
        "type": "number",
        "default": 0.15,
        "minimum": 0.01,
        "maximum": 1.0,
    },
    "close_x_threshold": {
        "title": "Ngưỡng nhận diện nút đóng X",
        "description": "Độ nhạy nhận diện nút X đóng các modal sự kiện",
        "type": "number",
        "default": 0.15,
        "minimum": 0.01,
        "maximum": 1.0,
    },
    # Officer Recruit
    "enable_normal_recruit": {
        "title": "Chiêu mộ thường x10",
        "description": "Thực hiện chiêu mộ thường 10 lần khi có đủ từ 9 vé trở lên",
        "type": "boolean",
        "default": True,
    },
    "enable_free_recruit": {
        "title": "Chiêu mộ miễn phí",
        "description": "Tự động nhận lượt chiêu mộ sĩ quan miễn phí hàng ngày nếu có",
        "type": "boolean",
        "default": True,
    },
    "enable_elite_recruit": {
        "title": "Chiêu mộ cao cấp x10",
        "description": "Thực hiện chiêu mộ cao cấp 10 lần khi có đủ từ 9 vé trở lên",
        "type": "boolean",
        "default": False,
    },
    "recruit_advanced": {
        "title": "Chiêu mộ cao cấp x10 (Tùy chọn phụ)",
        "description": "Tùy chọn bổ trợ cho chiêu mộ sĩ quan cao cấp",
        "type": "boolean",
        "default": False,
    },
    "ticket_threshold": {
        "title": "Ngưỡng vé tối thiểu",
        "description": "Số vé tối thiểu trong kho để thực hiện chiêu mộ 10 lần",
        "type": "integer",
        "default": 9,
        "minimum": 1,
        "maximum": 100,
    },
    # Quest
    "enable_chapter_quest": {
        "title": "Nhận nhiệm vụ chương / cốt truyện",
        "description": "Tự động nhận thưởng các nhiệm vụ chương khi hoàn thành",
        "type": "boolean",
        "default": True,
    },
    "enable_daily_quest": {
        "title": "Nhận nhiệm vụ hàng ngày",
        "description": "Tự động bấm nhận thưởng nhiệm vụ ngày và rương năng động",
        "type": "boolean",
        "default": True,
    },
    # Read Email
    "claim_all_rewards": {
        "title": "Nhận nhanh tất cả thư",
        "description": "Tự động bấm nút Nhận nhanh toàn bộ thư quà tặng",
        "type": "boolean",
        "default": True,
    },
    "green_check_threshold": {
        "title": "Ngưỡng nhận diện thư đã nhận",
        "description": "Độ chính xác nhận diện dấu tích xanh thư đã đọc",
        "type": "number",
        "default": 0.05,
        "minimum": 0.01,
        "maximum": 1.0,
    },
    # General & Diagnostics
    "pattern_dir": {
        "title": "Thư mục mẫu ảnh nhận diện",
        "description": "Đường dẫn thư mục chứa template hình ảnh nhận diện",
        "type": "string",
        "default": "patterns",
    },
    "timeout_s": {
        "title": "Thời gian chờ tối đa (giây)",
        "description": "Thời gian timeout tối đa cho toàn bộ tác vụ",
        "type": "number",
        "default": 30.0,
        "minimum": 5.0,
        "maximum": 180.0,
    },
    "screenshot_dir": {
        "title": "Thư mục lưu ảnh gỡ lỗi",
        "description": "Đường dẫn thư mục lưu ảnh chụp màn hình phục vụ phân tích gỡ lỗi",
        "type": "string",
        "default": None,
    },
    "target_account": {
        "title": "Tài khoản mục tiêu",
        "description": "Tài khoản chỉ định cần chuyển sang",
        "type": "string",
        "default": "",
    },
    "scan_detail_level": {
        "title": "Mức độ quét chi tiết",
        "description": "Mức độ chi tiết khi quét thông tin thành phố",
        "type": "string",
        "default": "BASIC",
        "enum": ["BASIC", "FULL"],
    },
    "enable_rewards_claim": {
        "title": "Tự động nhận quà",
        "description": "Tự động nhận rương phần thưởng tích lũy",
        "type": "boolean",
        "default": True,
    },
    "enable_exploration": {
        "title": "Tiến hành khám phá",
        "description": "Tự động gửi đội thám hiểm vào khu vực sinh hóa",
        "type": "boolean",
        "default": True,
    },
    "max_help_clicks": {
        "title": "Số lần bấm trợ giúp tối đa",
        "description": "Giới hạn số lần bấm nút trợ giúp bang hội mỗi chu kỳ",
        "type": "integer",
        "default": 5,
        "minimum": 1,
        "maximum": 50,
    },
    "enable_commander_skill": {
        "title": "Kích hoạt kỹ năng chỉ huy",
        "description": "Tự động kích hoạt kỹ năng thu hoạch nhanh khi sẵn sàng",
        "type": "boolean",
        "default": True,
    },
    "enable_harvest_skill": {
        "title": "Kỹ năng thu hoạch nhanh",
        "description": "Tự động kích hoạt kỹ năng thu hoạch nhanh của Chỉ huy",
        "type": "boolean",
        "default": True,
    },
    "require_red_dot": {
        "title": "Chỉ dùng khi có chấm đỏ",
        "description": "Chỉ kích hoạt kỹ năng khi phát hiện biểu tượng chấm đỏ thông báo",
        "type": "boolean",
        "default": True,
    },
    "max_swipes": {
        "title": "Số lần lắc màn hình",
        "description": "Số lượt lắc thu hoạch tài nguyên toàn thành phố",
        "type": "integer",
        "default": 3,
        "minimum": 1,
        "maximum": 10,
    },
}

# Technical/internal parameters that must be hidden from user-facing forms
INTERNAL_FIELD_KEYS: set[str] = {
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
    # Filled in by the engine
    "city_level",
    "troops_full",
}

# Authoritative business parameters whitelist for known tasks on UI
TASK_UI_EXPLICIT_FIELDS: Dict[str, List[str]] = {
    "daily_login_task": [],
    "bio_exploration_task": [],
    "read_email_task": [],
    "city_harvest_task": [],
    "alliance_help_task": [],
    "alliance_tech_task": [],
    "wounded_healing_task": [],
    "quest_task": [
        "enable_ruins_exploration",
        "ruins_max_power_ratio",
        "enable_black_market",
        "market_commander_xp",
        "market_speedup",
        "market_speedup_build",
        "market_speedup_heal",
        "enable_soldier_promotion",
        "enable_alliance_gifts",
        "enable_z_coin_shop",
        "z_sell_purple",
        "z_buy_orange",
        "z_orange_officers",
        "z_buy_equipment",
        "z_equipment",
        "enable_officer_training",
        "officer_type",
        "officer_name",
        "officer_exp_per_day",
        "enable_tech_research",
        "research_branch",
        "research_use_speedups",
    ],
    "monster_task": [
        "auto_level",
        "configured_level",
        "fleet_count",
        "max_minutes",
        "enable_event_boss",
        "enable_iron_fist",
        "enable_elite_monster",
    ],
    "officer_recruit_task": [
        "enable_normal_recruit",
        "enable_elite_recruit",
    ],
    "commander_skill_task": [
        "enable_harvest_skill",
    ],
    "army_task": [
        "target_level",
        "troop_slot",
        "auto_level_4",
        "use_resources",
        "stop_when_full",
    ],
    "gather_task": [
        "resource_type",
        "random_resource",
        "max_level",
        "estimated_gather_time",
        "fleet_count",
        "use_preset",
    ],
    "building_upgrade_task": ["target_building", "use_resources", "main_hall_max_level", "workshop_max_level", "camp_max_level",
                              "filler_buildings"],
    "building_upgrade": ["target_building", "use_resources", "main_hall_max_level", "workshop_max_level", "camp_max_level",
                         "filler_buildings"],
    "city_expansion_task": ["filler_buildings"],
    "city_development_task": ["harvest_bubbles"],
    "revival_plan_task": [],
    "seven_day_plan_task": [],
}


# What the idle build team may upgrade while the main upgrade waits for resources (side_upgrade.GROUPS, same order).
FILLER_BUILDINGS: Dict[str, Any] = {
    "widget": "checklist",
    "title": "Thiếu tài nguyên thì nâng thay",
    "type": "array",
    "default": ["mines", "troops"],
    "enum": ["mines", "troops", "garage", "houses"],
    "enum_titles": {"mines": "Mỏ tài nguyên", "troops": "Doanh trại / Xưởng cơ giới", "garage": "Xưởng xe",
                    "houses": "Khu dân cư"},
    "description": "Ưu tiên từ mỏ tài nguyên đến khu dân cư, nâng bản cấp thấp nhất, xây tối đa 2 giờ, chừa đủ tài nguyên "
                   "cho công trình chính. Bỏ hết thì đội xây chờ.",
}


def _condition(title: str, maximum: int, description: str) -> Dict[str, Any]:
    return {"title": title, "type": "integer", "default": 0, "minimum": 0, "maximum": maximum,
            "description": description, "group": "conditions"}


# When a task may run. Kept in the config of the task, so account > phone > script holds for them, too.
# 0 or missing = no condition. They are read by the engine (runtime/run_conditions.py), never by the task itself.
CONDITION_FIELDS: Dict[str, Dict[str, Any]] = {
    "cond_from_level": _condition("Từ cấp", 40, "Chỉ chạy khi thành phố đạt cấp này."),
    "cond_to_level": _condition("Đến cấp", 40, "Thành phố cao hơn cấp này thì không chạy nữa."),
    "cond_max_runs": _condition("Lượt mỗi ngày", 99, "Số lượt thành công tối đa trong ngày, ngày mới bắt đầu lúc 7 giờ sáng."),
    "cond_min_hours": _condition("Cách nhau (giờ)", 168, "Số giờ tối thiểu tính từ lần thành công trước."),
    "cond_rest_hours": _condition("Hỏng 3 lần, nghỉ (giờ)", 168, "Hỏng 3 lần liền thì nghỉ bấy nhiêu giờ rồi mới thử lại."),
}


def get_condition_schema(task_key: str) -> Dict[str, Any]:
    """The run conditions of a task the user can put into a script; empty for the others."""
    if normalize_task_key(task_key) not in GAMEPLAY_TASK_KEYS:
        return {}
    return {key: dict(spec) for key, spec in CONDITION_FIELDS.items()}


def enrich_task_schema(raw_schema: Dict[str, Any]) -> Dict[str, Any]:
    """
    Enrich raw schema dict to ensure every configurable parameter has:
    - title: User-friendly Vietnamese label
    - description: User-friendly Vietnamese help text
    - type: 'string', 'integer', 'number', 'boolean'
    - default: sensible default value
    - enum: allowed options if applicable
    - minimum / maximum: bounds for numeric fields
    """
    if not raw_schema or not isinstance(raw_schema, dict):
        return {}

    enriched: Dict[str, Any] = {}
    for key, spec in raw_schema.items():
        if not isinstance(spec, dict):
            continue

        item = spec.copy()
        meta = GLOBAL_PARAMETER_METADATA.get(key, {})

        # 1. Title (Vietnamese)
        if "title" not in item or not item["title"]:
            item["title"] = meta.get("title", key.replace("_", " ").title())

        # 2. Description (Vietnamese)
        cur_desc = item.get("description", "")
        if not cur_desc or any(cur_desc.startswith(w) for w in ("Maximum", "Seconds", "Timeout", "Template", "Directory", "Level", "Su dung", "Match", "Troop")):
            if "description" in meta:
                item["description"] = meta["description"]
            elif not cur_desc:
                item["description"] = f"Cấu hình {item['title'].lower()}"

        # 3. Type inference
        if "type" not in item:
            if "type" in meta:
                item["type"] = meta["type"]
            elif isinstance(item.get("default"), bool):
                item["type"] = "boolean"
            elif isinstance(item.get("default"), int):
                item["type"] = "integer"
            elif isinstance(item.get("default"), float):
                item["type"] = "number"
            elif isinstance(item.get("default"), str):
                item["type"] = "string"
            else:
                item["type"] = "string"

        # 4. Enum
        if "enum" not in item and "enum" in meta:
            item["enum"] = list(meta["enum"])
        if "enum_titles" not in item and "enum_titles" in meta:
            item["enum_titles"] = dict(meta["enum_titles"])

        # 4b. Disabled flag
        if "disabled" not in item and "disabled" in meta:
            item["disabled"] = meta["disabled"]

        # 5. Minimum / Maximum
        if item.get("type") in ("integer", "number"):
            if "minimum" not in item and "minimum" in meta:
                item["minimum"] = meta["minimum"]
            if "maximum" not in item and "maximum" in meta:
                item["maximum"] = meta["maximum"]

        # 6. Default
        if "default" not in item:
            if "default" in meta:
                item["default"] = meta["default"]
            else:
                t = item.get("type")
                if t == "boolean":
                    item["default"] = False
                elif t in ("integer", "number"):
                    item["default"] = item.get("minimum", 0)
                elif t == "string":
                    item["default"] = ""
                else:
                    item["default"] = None

        enriched[key] = item

    return enriched


# Authoritative fallback configuration schemas with complete Vietnamese UI metadata
FALLBACK_SCHEMAS: Dict[str, Dict[str, Any]] = {
    "gather_task": {
        "resource_type": {
            "title": "Loại tài nguyên thu gom",
            "type": "string",
            "default": "food",
            "description": "Chọn loại tài nguyên cần xuất quân thu gom trên bản đồ thế giới",
            "enum": ["food", "oil", "iron", "mineral"],
            "enum_titles": {
                "food": "Lương thực",
                "oil": "Dầu mỏ",
                "iron": "Quặng sắt",
                "mineral": "Khoáng sản",
            },
            "disabled_by": "random_resource",
        },
        "random_resource": {
            "title": "Ngẫu nhiên",
            "type": "boolean",
            "default": False,
            "description": "Mỗi đội xe đi thu thập một loại tài nguyên ngẫu nhiên; loại nào không tìm thấy mỏ thì đổi sang loại khác",
        },
        "min_level": {
            "title": "Cấp mỏ tối thiểu",
            "type": "integer",
            "default": 1,
            "minimum": 1,
            "maximum": 6,
            "description": "Cấp bậc mỏ tài nguyên thấp nhất tìm kiếm trên bản đồ",
        },
        "max_level": {
            "title": "Cấp mỏ tối đa",
            "type": "integer",
            "default": 6,
            "minimum": 1,
            "maximum": 6,
            "description": "Cấp bậc mỏ tài nguyên cao nhất tìm kiếm trên bản đồ",
        },
        "estimated_gather_time": {
            "title": "Thời gian khai thác dự kiến (HH:MM:SS)",
            "type": "string",
            "default": "",
            "description": "",
        },
        "fleet_count": {
            "title": "Số xe tối đa (Fleets)",
            "type": "integer",
            "default": 2,
            "minimum": 1,
            "maximum": 10,
            "description": "Số xe/đạo quân tối đa hoạt động đồng thời trên bản đồ (1 - 10, mặc định 2). Chia quân đều theo số xe. Khi xe về tiếp tục đánh.",
        },
        "max_dispatches": {
            "title": "Số đạo quân tối đa",
            "type": "integer",
            "default": 0,
            "minimum": 0,
            "maximum": 10,
            "description": "Số đạo quân tối đa phái đi (0 = phái toàn bộ quân sẵn sàng)",
        },
        "use_preset": {
            "title": "Tổng số quân các xe bằng nhau",
            "type": "boolean",
            "default": True,
            "description": "",
        },
        "override_preset": {
            "title": "Tối ưu hóa tỷ lệ lính",
            "type": "boolean",
            "default": True,
            "description": "Tự động phân bổ lại tỷ lệ các loại lính tối ưu khi xuất trận",
        },
        "max_scan_passes": {
            "title": "Số lượt quét tìm kiếm",
            "type": "integer",
            "default": 2,
            "minimum": 1,
            "maximum": 10,
            "description": "Số lần quét khu vực xung quanh trước khi kết thúc tác vụ",
        },
        "poll_interval": {
            "title": "Khoảng thời gian kiểm tra (giây)",
            "type": "number",
            "default": 0.5,
            "minimum": 0.1,
            "maximum": 5.0,
            "description": "Thời gian chờ giữa các lần kiểm tra chuyển cảnh màn hình",
        },
        "transition_timeout": {
            "title": "Thời gian chờ chuyển cảnh (giây)",
            "type": "number",
            "default": 10.0,
            "minimum": 1.0,
            "maximum": 60.0,
            "description": "Thời gian timeout tối đa khi chuyển đổi màn hình game",
        },
        "screenshot_dir": {
            "title": "Thư mục lưu ảnh gỡ lỗi",
            "type": "string",
            "default": None,
            "description": "Đường dẫn thư mục lưu ảnh chụp màn hình phục vụ phân tích gỡ lỗi",
        },
    },
    "monster_task": {
        "auto_level": dict(GLOBAL_PARAMETER_METADATA["auto_level"]),
        "max_minutes": dict(GLOBAL_PARAMETER_METADATA["max_minutes"]),
        "configured_level": {
            "title": "Cấp độ quái mục tiêu",
            "type": "integer",
            "default": 8,
            "minimum": 1,
            "maximum": 30,
            "description": "Cấp bậc quái vật trên bản đồ thế giới cần tấn công (1 - 30)",
        },
        "fleet_count": {
            "title": "Số xe tối đa (Fleets)",
            "type": "integer",
            "default": 2,
            "minimum": 1,
            "maximum": 10,
            "description": "Số xe/đạo quân tối đa hoạt động đồng thời trên bản đồ (1 - 10, mặc định 2). Chia quân đều theo số xe. Khi xe về tiếp tục đánh.",
        },
        "max_dispatches": {
            "title": "Giới hạn tổng số lượt đánh",
            "type": "integer",
            "default": 0,
            "minimum": 0,
            "maximum": 50,
            "description": "Tổng số lượt xuất quân tối đa (0 = Không giới hạn, đánh đến khi hết thể lực/xăng)",
        },
        "search_only": {
            "title": "Chỉ tìm kiếm (Không đánh)",
            "type": "boolean",
            "default": False,
            "description": "Chỉ tìm vị trí quái và định vị mục tiêu, không gửi quân tấn công",
        },
        "enable_event_boss": {
            "title": "Đánh Mạt thế chủ mẫu",
            "type": "boolean",
            "default": True,
            "description": "Sự kiện khoảng 7 ngày một lần, 10 lượt. Đánh trước quái siêu cấp và quái thường; tự dùng kỹ năng Triệu hồi toàn quân để gọi hết quân về. Ngày không có sự kiện thì bỏ qua.",
        },
        "enable_iron_fist": {
            "title": "Thiết quyền tận thế",
            "type": "boolean",
            "default": True,
            "description": "Sự kiện khoảng 7 ngày một lần, 10 lượt, đánh bằng toàn bộ quân ngay lần chạy đầu trong ngày. Tự triệu hồi quân về trước; xe nào chưa về được thì vẫn đánh với quân trong thành. Ngày không có sự kiện thì bỏ qua.",
        },
        "enable_elite_monster": {
            "title": "Đánh quái siêu cấp",
            "type": "boolean",
            "default": True,
            "description": "Đánh hết 2 lượt Khiêu chiến Zombie siêu cấp của liên minh trước khi đánh quái thường. Mỗi ngày một lần, lượt mới lúc 7 giờ sáng.",
        },
        "use_preset": {
            "title": "Dùng đội hình mặc định",
            "type": "boolean",
            "default": True,
            "description": "Sử dụng đội hình quân đã được thiết lập sẵn trong game",
        },
        "override_preset": {
            "title": "Tối ưu hóa tỷ lệ lính",
            "type": "boolean",
            "default": True,
            "description": "Phân bổ lại tỷ lệ quân thay vì dùng mặc định",
        },
        "march_timeout": {
            "title": "Thời gian hành quân tối đa (giây)",
            "type": "number",
            "default": 600.0,
            "minimum": 10.0,
            "maximum": 600.0,
            "description": "Thời gian tối đa chờ đoàn quân di chuyển và đánh quái xong",
        },
        "poll_interval": {
            "title": "Khoảng thời gian kiểm tra (giây)",
            "type": "number",
            "default": 5.0,
            "minimum": 1.0,
            "maximum": 30.0,
            "description": "Thời gian chờ giữa các lần kiểm tra trạng thái hành quân",
        },
        "screenshot_dir": {
            "title": "Thư mục lưu ảnh gỡ lỗi",
            "type": "string",
            "default": None,
            "description": "Đường dẫn thư mục lưu ảnh chụp màn hình phục vụ phân tích gỡ lỗi",
        },
    },
    "army_task": {
        "target_level": {
            "title": "Cấp độ quân huấn luyện",
            "type": "integer",
            "default": 1,
            "minimum": 0,
            "maximum": 6,
            "enum": [0, 1, 2, 3, 4, 5, 6],
            "enum_titles": TROOP_LEVEL_TITLES,
            "description": "",
        },
        "troop_slot": {
            "title": "Loại quân huấn luyện",
            "type": "integer",
            "default": 1,
            "minimum": 1,
            "maximum": 2,
            "enum": [1, 2],
            "description": "",
        },
        "use_resources": {
            "title": "Sử dụng túi tài nguyên",
            "type": "boolean",
            "default": False,
            "description": "",
        },
        "auto_level_4": {
            "title": "Tự lên lính cấp 4 khi nhà lính đã mở",
            "type": "boolean",
            "default": False,
            "description": "Doanh trại hay Xưởng cơ giới nào đã mở lính cấp 4 (nhà Lv.10) thì tuyển cấp 4, nhà chưa mở vẫn tuyển cấp đã chọn. Thiếu tài nguyên cho cấp 4 thì tuyển cấp đã chọn.",
        },
        "stop_when_full": {
            "title": "Dừng tuyển khi đủ quân cho các xe",
            "type": "boolean",
            "default": True,
            "description": "Bot vào Xưởng xe đọc tổng quân số, số xe và sức chứa một xe. Tổng quân đủ đầy mọi xe thì chỉ thu lính đã huấn luyện xong, không tuyển thêm. Chưa đủ thì xem lại sau mỗi lần thu lính; đủ rồi thì xem lại sau 7 ngày hoặc khi Xưởng xe lên cấp.",
        },
    },
    "city_development_task": {
        "harvest_bubbles": {
            "title": "Thu hoạch bong bóng trên đường quét",
            "type": "boolean",
            "default": True,
            "description": "Đang quét thành phố mà thấy bong bóng tài nguyên thì chạm để thu luôn.",
        },
    },
    "officer_recruit_task": {
        "enable_normal_recruit": {
            "title": "Chiêu mộ thường x10",
            "type": "boolean",
            "default": True,
            "description": "Thực hiện chiêu mộ thường 10 lần khi có đủ từ 9 vé trở lên",
        },
        "enable_elite_recruit": {
            "title": "Chiêu mộ cao cấp x10",
            "type": "boolean",
            "default": False,
            "description": "Thực hiện chiêu mộ cao cấp 10 lần khi có đủ từ 9 vé trở lên",
        },
        "enable_free_recruit": {
            "title": "Chiêu mộ miễn phí",
            "type": "boolean",
            "default": True,
            "description": "Tự động nhận lượt chiêu mộ sĩ quan miễn phí hàng ngày nếu có",
        },
        "ticket_threshold": {
            "title": "Ngưỡng vé tối thiểu",
            "type": "integer",
            "default": 9,
            "minimum": 1,
            "maximum": 100,
            "description": "Số vé tối thiểu trong kho để thực hiện chiêu mộ 10 lần",
        },
    },
    "commander_skill_task": {
        "enable_harvest_skill": {
            "title": "Kỹ năng thu hoạch nhanh",
            "type": "boolean",
            "default": True,
            "description": "Tự động kích hoạt kỹ năng thu hoạch nhanh của Chỉ huy",
        },
        "require_red_dot": {
            "title": "Chỉ dùng khi có chấm đỏ",
            "type": "boolean",
            "default": True,
            "description": "Chỉ kích hoạt kỹ năng khi phát hiện biểu tượng chấm đỏ thông báo",
        },
        "ready_threshold": {
            "title": "Ngưỡng nhận diện kỹ năng sẵn sàng",
            "type": "number",
            "default": 0.38,
            "minimum": 0.01,
            "maximum": 1.0,
            "description": "Độ nhạy nhận diện nút kỹ năng đã hồi chiêu",
        },
        "max_wait_drawer_s": {
            "title": "Thời gian chờ mở danh sách kỹ năng (giây)",
            "type": "number",
            "default": 4.0,
            "minimum": 1.0,
            "maximum": 15.0,
            "description": "Thời gian tối đa chờ ngăn kéo danh sách kỹ năng trượt ra",
        },
    },
    "alliance_tech_task": {
        "accept_quick_donate": {
            "title": "Tự động cống hiến nhanh",
            "type": "boolean",
            "default": True,
            "description": "Tự động đồng ý popup hoàn thành nhanh khi xuất hiện",
        },
        "max_individual_donations": {
            "title": "Số lần cống hiến đơn tối đa",
            "type": "integer",
            "default": 4,
            "minimum": 1,
            "maximum": 25,
            "description": "Số lần bấm cống hiến đơn tối đa trước khi kiểm tra popup",
        },
        "match_threshold": {
            "title": "Ngưỡng nhận diện hình ảnh",
            "type": "number",
            "default": 0.80,
            "minimum": 0.1,
            "maximum": 1.0,
            "description": "Độ chính xác nhận diện template cống hiến công nghệ",
        },
    },
    "bio_exploration_task": {
        "max_exploration_rounds": {
            "title": "Số lượt thám hiểm tối đa",
            "type": "integer",
            "default": 3,
            "minimum": 1,
            "maximum": 10,
            "description": "Số vòng thám hiểm mỏ sinh hóa tối đa mỗi lần chạy",
        },
        "max_refresh_attempts": {
            "title": "Số lần làm mới miễn phí",
            "type": "integer",
            "default": 3,
            "minimum": 0,
            "maximum": 10,
            "description": "Số lần làm mới tối đa để tìm mỏ phẩm cấp cao nhất",
        },
        "mining_animation_delay_s": {
            "title": "Thời gian chờ khai thác (giây)",
            "type": "number",
            "default": 2.0,
            "minimum": 0.5,
            "maximum": 10.0,
            "description": "Thời gian chờ hiệu ứng khai thác hoàn tất",
        },
        "threshold": {
            "title": "Ngưỡng nhận diện nút bấm",
            "type": "number",
            "default": 0.15,
            "minimum": 0.01,
            "maximum": 1.0,
            "description": "Độ nhạy nhận diện template nút và mốc giao diện",
        },
        "tier_threshold": {
            "title": "Ngưỡng nhận diện phẩm cấp",
            "type": "number",
            "default": 0.25,
            "minimum": 0.01,
            "maximum": 1.0,
            "description": "Độ nhạy nhận diện huy hiệu phẩm chất mỏ",
        },
    },
    "daily_login_task": {
        "modal_timeout_s": {
            "title": "Thời gian chờ bảng điểm danh (giây)",
            "type": "number",
            "default": 5.0,
            "minimum": 2.0,
            "maximum": 30.0,
            "description": "Thời gian chờ modal điểm danh xuất hiện trước khi bỏ qua",
        },
        "max_dismiss_attempts": {
            "title": "Số lần đóng quảng cáo tối đa",
            "type": "integer",
            "default": 5,
            "minimum": 1,
            "maximum": 15,
            "description": "Số lần tối đa thử bấm đóng các popup sự kiện và thông báo",
        },
        "max_recovery_attempts": {
            "title": "Số lần phục hồi màn hình chính",
            "type": "integer",
            "default": 6,
            "minimum": 1,
            "maximum": 15,
            "description": "Số lần tối đa thử quay lại giao diện thành phố chính",
        },
        "header_threshold": {
            "title": "Ngưỡng nhận diện tiêu đề điểm danh",
            "type": "number",
            "default": 0.15,
            "minimum": 0.01,
            "maximum": 1.0,
            "description": "Độ nhạy nhận diện thanh tiêu đề điểm danh hàng ngày",
        },
        "claim_threshold": {
            "title": "Ngưỡng nhận diện nút nhận thưởng",
            "type": "number",
            "default": 0.15,
            "minimum": 0.01,
            "maximum": 1.0,
            "description": "Độ nhạy nhận diện nút Nhận phần thưởng",
        },
        "close_x_threshold": {
            "title": "Ngưỡng nhận diện nút đóng X",
            "type": "number",
            "default": 0.15,
            "minimum": 0.01,
            "maximum": 1.0,
            "description": "Độ nhạy nhận diện nút X đóng các modal sự kiện",
        },
    },
    "city_harvest_task": {
        "post_shake_delay_s": {
            "title": "Thời gian chờ sau khi lắc (giây)",
            "type": "number",
            "default": 2.5,
            "minimum": 0.5,
            "maximum": 10.0,
            "description": "Thời gian chờ hiệu ứng thu hoạch sau khi lắc màn hình",
        },
        "max_stabilize_attempts": {
            "title": "Số lần ổn định màn hình tối đa",
            "type": "integer",
            "default": 6,
            "minimum": 1,
            "maximum": 20,
            "description": "Số lần thử kiểm tra ổn định giao diện trước khi hủy tác vụ",
        },
        "timeout_s": {
            "title": "Thời gian chờ tối đa (giây)",
            "type": "number",
            "default": 30.0,
            "minimum": 5.0,
            "maximum": 180.0,
            "description": "Thời gian timeout tối đa cho toàn bộ tác vụ",
        },
        "max_swipes": {
            "title": "Số lần lắc màn hình",
            "type": "integer",
            "default": 3,
            "minimum": 1,
            "maximum": 10,
            "description": "Số lượt lắc thu hoạch tài nguyên toàn thành phố",
        },
    },
    "alliance_help_task": {
        "post_click_delay_s": {
            "title": "Độ trễ sau khi thao tác (giây)",
            "type": "number",
            "default": 1.2,
            "minimum": 0.1,
            "maximum": 5.0,
            "description": "Thời gian chờ sau thao tác bấm trước khi xác minh hoặc thao tác tiếp",
        },
        "max_verify_attempts": {
            "title": "Số lần kiểm tra xác minh",
            "type": "integer",
            "default": 3,
            "minimum": 1,
            "maximum": 10,
            "description": "Số lần kiểm tra biểu tượng trợ giúp đã biến mất",
        },
        "verify_poll_interval_s": {
            "title": "Khoảng thời gian kiểm tra (giây)",
            "type": "number",
            "default": 0.4,
            "minimum": 0.1,
            "maximum": 2.0,
            "description": "Thời gian chờ giữa các lần kiểm tra xác minh",
        },
        "max_click_retries": {
            "title": "Số lần thử bấm lại",
            "type": "integer",
            "default": 2,
            "minimum": 0,
            "maximum": 5,
            "description": "Số lần bấm lại nếu biểu tượng trợ giúp vẫn còn xuất hiện",
        },
        "fail_closed_on_unresponsive": {
            "title": "Dừng an toàn khi không phản hồi",
            "type": "boolean",
            "default": True,
            "description": "Báo lỗi và dừng an toàn nếu nút trợ giúp không phản hồi",
        },
        "max_help_clicks": {
            "title": "Số lần bấm trợ giúp tối đa",
            "type": "integer",
            "default": 5,
            "minimum": 1,
            "maximum": 50,
            "description": "Giới hạn số lần bấm nút trợ giúp bang hội mỗi chu kỳ",
        },
    },
    "quest_task": {
        "enable_ruins_exploration": {
            "title": "Thăm dò phế tích",
            "type": "boolean",
            "default": False,
            "description": "Mỗi ngày một lần, chạy trước khi đánh quái và thu thập. Gửi toàn bộ quân, chờ quân về rồi mới gửi lượt tiếp. Tự dò tầng cao nhất đánh được ở từng khu vực. Mỗi lượt tốn 5 xăng.",
        },
        "ruins_max_power_ratio": {
            "visible_if": "enable_ruins_exploration",
            "title": "Phế tích: thử tầng mới khi quái mạnh tối đa (lần)",
            "type": "number",
            "default": 1.5,
            "minimum": 0.5,
            "maximum": 5.0,
            "step": 0.1,
            "description": "Chỉ thử tầng chưa qua khi lực chiến quái không quá số lần này so với lực chiến quân gửi đi. Mặc định 1.5.",
        },
        "enable_black_market": {
            "title": "Giao dịch chợ đen",
            "type": "boolean",
            "default": False,
            "description": "Bán tài nguyên, đổi và mua các món được chọn bên dưới. Hàng làm mới sau 8 giờ, chạy ở lần thức dậy kế tiếp theo lịch. Không bao giờ dùng vàng.",
        },
        "market_commander_xp": {
            "visible_if": "enable_black_market",
            "title": "Chợ đen: mua Kinh nghiệm nhân vật",
            "type": "boolean",
            "default": True,
            "description": "Ưu tiên mua đầu tiên.",
        },
        "market_speedup": {
            "visible_if": "enable_black_market",
            "title": "Chợ đen: lấy Tăng tốc dùng chung",
            "type": "boolean",
            "default": True,
            "description": "Mua và đổi lấy, ưu tiên thứ hai.",
        },
        "market_speedup_build": {
            "visible_if": "enable_black_market",
            "title": "Chợ đen: lấy Tăng tốc xây dựng",
            "type": "boolean",
            "default": True,
            "description": "Mua và đổi lấy, ưu tiên thứ ba.",
        },
        "market_speedup_heal": {
            "visible_if": "enable_black_market",
            "title": "Chợ đen: lấy Tăng tốc chữa trị",
            "type": "boolean",
            "default": True,
            "description": "Mua và đổi lấy, ưu tiên cuối.",
        },
        "enable_soldier_promotion": {
            "title": "Thăng chức binh sĩ",
            "type": "boolean",
            "default": False,
            "description": "Nhận lính đã thăng chức xong rồi gửi đợt mới: chỉ lính cấp I và II, cấp thấp trước, giữ nguyên số lượng game điền sẵn. Không có lính phù hợp thì bỏ qua. Không dùng vàng, không tăng tốc.",
        },
        "enable_alliance_gifts": {
            "title": "Lễ vật liên minh",
            "type": "boolean",
            "default": False,
            "description": "Nhận nhiệm vụ liên minh hàng ngày, lễ vật liên minh và rương bảng xếp hạng. Tòa nhà không có hộp quà thì bỏ qua. Thành phố còn khai phá thì để sau.",
        },
        "enable_z_coin_shop": {
            "title": "Giao dịch xu Z",
            "type": "boolean",
            "default": False,
            "description": "Bán hết mảnh sĩ quan màu xanh lấy xu Z, dùng xu Z mua tăng tốc dùng chung và tăng tốc xây dựng. Không bán mảnh cam, không dùng vàng làm mới.",
        },
        "z_sell_purple": {
            "visible_if": "enable_z_coin_shop",
            "title": "Bán cả mảnh sĩ quan màu tím",
            "type": "boolean",
            "default": False,
            "description": "Bỏ chọn thì chỉ bán mảnh màu xanh.",
        },
        "z_buy_orange": {
            "visible_if": "enable_z_coin_shop",
            "title": "Mua mảnh sĩ quan màu cam",
            "type": "boolean",
            "default": False,
            "description": "Chỉ mua mảnh của các sĩ quan được chọn. Thứ tự mua: mảnh sĩ quan cam, mảnh thiết bị, rồi tăng tốc. Không đủ xu cho món ưu tiên thì mua món tiếp theo.",
        },
        "z_orange_officers": {
            "visible_if": "z_buy_orange",
            "widget": "checklist",
            "title": "Mua mảnh của sĩ quan",
            "type": "array",
            "default": [],
            "description": "Danh sách sẽ được bổ sung khi gặp thêm sĩ quan trong cửa hàng.",
        },
        "z_buy_equipment": {
            "visible_if": "enable_z_coin_shop",
            "title": "Mua mảnh thiết bị",
            "type": "boolean",
            "default": False,
            "description": "Chỉ mua mảnh của các thiết bị được chọn.",
        },
        "z_equipment": {
            "visible_if": "z_buy_equipment",
            "widget": "checklist",
            "title": "Mảnh thiết bị muốn mua",
            "type": "array",
            "default": [],
            "description": "Danh sách sẽ được bổ sung khi gặp thêm thiết bị trong cửa hàng.",
        },
        "enable_officer_training": {
            "title": "Bồi dưỡng sĩ quan",
            "type": "boolean",
            "default": False,
            "description": "Mỗi ngày một lần, dùng thẻ kinh nghiệm bồi dưỡng một sĩ quan đúng số kinh nghiệm đã đặt.",
        },
        "officer_type": {
            "visible_if": "enable_officer_training",
            "title": "Loại sĩ quan",
            "type": "string",
            "default": "",
            "description": "Chọn loại trước, danh sách sĩ quan bên cạnh đổi theo.",
        },
        "officer_name": {
            "visible_if": "enable_officer_training",
            "title": "Sĩ quan được bồi dưỡng",
            "type": "string",
            "default": "",
            "description": "Tài khoản chưa có sĩ quan này thì bỏ qua.",
        },
        "officer_exp_per_day": {
            "visible_if": "enable_officer_training",
            "title": "Kinh nghiệm mỗi ngày",
            "type": "integer",
            "default": 1000,
            "minimum": 500,
            "maximum": 100000,
            "step": 500,
            "description": "Bội số của 500. Ưu tiên thẻ lớn trước: 4000 = 1 thẻ 3000 + 1 thẻ 1000.",
        },
        "enable_tech_research": {
            "title": "Nghiên cứu công nghệ",
            "type": "boolean",
            "default": False,
            "description": "Nghiên cứu mỗi khi Trung tâm khoa học trống, ở các lần thức dậy theo lịch. Chọn công nghệ đủ điều kiện đầu tiên từ trái sang phải rồi xuống dưới. Không dùng vàng.",
        },
        "research_branch": {
            "visible_if": "enable_tech_research",
            "widget": "radio",
            "title": "Nhánh xem trước tiên",
            "type": "string",
            "default": "resources",
            "enum": ["resources", "development", "defense", "military"],
            "enum_titles": {
                "resources": "Tài nguyên",
                "development": "Phát triển",
                "defense": "Phòng ngự thành phố",
                "military": "Quân sự",
            },
            "description": "Nhánh này không có công nghệ nào đủ điều kiện thì xem tiếp các nhánh còn lại.",
        },
        "research_use_speedups": {
            "visible_if": "enable_tech_research",
            "title": "Sử dụng tăng tốc",
            "type": "boolean",
            "default": False,
            "description": "Chỉ dùng tăng tốc nghiên cứu (màu cam), không dùng tăng tốc dùng chung.",
        },
        "enable_chapter_quest": {
            "title": "Nhận nhiệm vụ chương / cốt truyện",
            "type": "boolean",
            "default": True,
            "description": "Tự động nhận thưởng các nhiệm vụ chương khi hoàn thành",
        },
        "enable_daily_quest": {
            "title": "Nhận nhiệm vụ hàng ngày",
            "type": "boolean",
            "default": True,
            "description": "Tự động bấm nhận thưởng nhiệm vụ ngày và rương năng động",
        },
        "timeout_s": {
            "title": "Thời gian chờ tối đa (giây)",
            "type": "number",
            "default": 30.0,
            "minimum": 5.0,
            "maximum": 120.0,
            "description": "Thời gian timeout tối đa cho toàn bộ chu trình nhiệm vụ",
        },
        "screenshot_dir": {
            "title": "Thư mục lưu ảnh gỡ lỗi",
            "type": "string",
            "default": None,
            "description": "Đường dẫn thư mục lưu ảnh chụp màn hình phục vụ phân tích gỡ lỗi",
        },
    },
    "read_email_task": {
        "claim_all_rewards": {
            "title": "Nhận nhanh tất cả thư",
            "type": "boolean",
            "default": True,
            "description": "Tự động bấm nút Nhận nhanh toàn bộ thư quà tặng",
        },
        "transition_timeout": {
            "title": "Thời gian chờ chuyển cảnh (giây)",
            "type": "number",
            "default": 8.0,
            "minimum": 1.0,
            "maximum": 30.0,
            "description": "Thời gian tối đa chờ mở và đóng giao diện hòm thư",
        },
        "poll_interval": {
            "title": "Khoảng thời gian kiểm tra (giây)",
            "type": "number",
            "default": 0.5,
            "minimum": 0.1,
            "maximum": 5.0,
            "description": "Thời gian chờ giữa các lần kiểm tra trạng thái thư",
        },
        "green_check_threshold": {
            "title": "Ngưỡng nhận diện thư đã nhận",
            "type": "number",
            "default": 0.05,
            "minimum": 0.01,
            "maximum": 1.0,
            "description": "Độ chính xác nhận diện dấu tích xanh thư đã đọc",
        },
        "screenshot_dir": {
            "title": "Thư mục lưu ảnh gỡ lỗi",
            "type": "string",
            "default": None,
            "description": "Đường dẫn thư mục lưu ảnh chụp màn hình phục vụ phân tích gỡ lỗi",
        },
    },
    "wounded_healing_task": {
        "enable_collect": {
            "title": "Thu nhận lính đã khỏi",
            "type": "boolean",
            "default": True,
            "description": "Tự động thu nhận thương binh đã điều trị xong từ trung tâm hậu cần",
        },
        "enable_heal": {
            "title": "Chữa trị thương binh mới",
            "type": "boolean",
            "default": True,
            "description": "Bắt đầu điều trị thương binh đang nằm viện",
        },
        "enable_alliance_help": {
            "title": "Yêu cầu bang hội giúp đỡ",
            "type": "boolean",
            "default": True,
            "description": "Gửi yêu cầu trợ giúp tới liên minh ngay sau khi bấm chữa trị",
        },
        "floating_help_threshold": {
            "title": "Ngưỡng nhận diện nút giúp nổi",
            "type": "number",
            "default": 0.85,
            "minimum": 0.1,
            "maximum": 1.0,
            "description": "Độ chính xác nhận diện biểu tượng trợ giúp lơ lửng trên bệnh viện",
        },
        "timeout_s": {
            "title": "Thời gian chờ tối đa (giây)",
            "type": "number",
            "default": 40.0,
            "minimum": 10.0,
            "maximum": 180.0,
            "description": "Thời gian timeout tối đa cho toàn bộ tác vụ chữa trị",
        },
        "screenshot_dir": {
            "title": "Thư mục lưu ảnh gỡ lỗi",
            "type": "string",
            "default": None,
            "description": "Đường dẫn thư mục lưu ảnh chụp màn hình phục vụ phân tích gỡ lỗi",
        },
    },
    "switch_account": {
        "target_account": {
            "title": "Tài khoản mục tiêu",
            "type": "string",
            "default": "",
            "description": "Định danh tài khoản mục tiêu cần chuyển sang",
        }
    },
    "main_city_scan": {
        "scan_detail_level": {
            "title": "Mức độ quét chi tiết",
            "type": "string",
            "default": "BASIC",
            "enum": ["BASIC", "FULL"],
            "description": "Mức độ chi tiết khi quét thông tin thành phố (BASIC, FULL)",
        }
    },
    "city_expansion_task": {"filler_buildings": dict(FILLER_BUILDINGS)},
    "building_upgrade_task": {
        "filler_buildings": dict(FILLER_BUILDINGS),
        "target_building": {
            "type": "string",
            "title": "Công trình mục tiêu",
            "description": "Chọn loại công trình cần nâng cấp trong Main City (19 công trình)",
            "default": "building_main_hall",
            "enum": [
                "building_main_hall",
                "building_garage",
                "building_depot",
                "building_hospital",
                "building_academy",
                "building_embassy",
                "building_recon_center",
                "building_city_wall",
                "building_farm",
                "building_oil_refinery",
                "building_steel_mill",
                "building_training_grounds",
                "building_mineral_mine",
                "building_medic_station",
                "building_camp",
                "building_factory",
                "building_workshop",
                "building_dispatch_center",
                "building_house"
            ],
            "enum_titles": {
                "building_main_hall": "Chủ thành",
                "building_garage": "Xưởng xe",
                "building_depot": "Kho tài nguyên",
                "building_hospital": "Bệnh viện",
                "building_academy": "Trung tâm khoa học",
                "building_embassy": "Đại sứ quán",
                "building_recon_center": "Trung tâm trinh sát",
                "building_city_wall": "Tường thành",
                "building_farm": "Nông trại",
                "building_oil_refinery": "Mỏ dầu",
                "building_steel_mill": "Mỏ thép",
                "building_training_grounds": "Bãi tập binh",
                "building_mineral_mine": "Mỏ khoáng sản",
                "building_medic_station": "Căn cứ phục hồi",
                "building_camp": "Doanh trại Dũng sĩ",
                "building_factory": "Xưởng công nghệ",
                "building_workshop": "Xưởng cơ giới",
                "building_dispatch_center": "Trung tâm điều hành",
                "building_house": "Nhà dân"
            }
        },
        "use_resources": {
            "type": "boolean",
            "default": False
        },
        "max_scan_passes": {
            "type": "integer",
            "default": 4
        },
        "max_dependency_depth": {
            "type": "integer",
            "default": 3
        },
        "main_hall_max_level": {
            "type": "integer",
            "title": "Giới hạn cấp Chủ thành",
            "description": "Chủ thành đạt cấp này thì không nâng thêm, kể cả khi công trình khác cần",
            "default": 20,
            "minimum": 1,
            "maximum": 30
        },
        "workshop_max_level": {
            "type": "integer",
            "title": "Giới hạn cấp Xưởng cơ giới",
            "description": "Xưởng cơ giới đạt cấp này thì không nâng thêm, kể cả khi công trình khác cần",
            "default": 10,
            "minimum": 1,
            "maximum": 30
        },
        "camp_max_level": {
            "type": "integer",
            "title": "Giới hạn cấp Doanh trại Dũng sĩ",
            "description": "Doanh trại Dũng sĩ đạt cấp này thì không nâng thêm, kể cả khi công trình khác cần",
            "default": 10,
            "minimum": 1,
            "maximum": 30
        },
        "dependency_policy": {
            "type": "string",
            "title": "Chính sách công trình phụ thuộc",
            "description": "Tự động nâng cấp công trình phụ thuộc hoặc dừng chờ xác nhận",
            "default": "AUTO_UPGRADE_DEPENDENCY",
            "enum": ["AUTO_UPGRADE_DEPENDENCY", "STOP_AT_DEPENDENCY"],
            "enum_titles": {
                "AUTO_UPGRADE_DEPENDENCY": "Tự động nâng cấp phụ thuộc",
                "STOP_AT_DEPENDENCY": "Dừng chờ xác nhận"
            }
        }
    },
}

# Aliases for the internal task configuration schemas. These deliberately retain
# execution-only fields even when the corresponding UI schema is empty.
TASK_CONFIG_SCHEMAS: Dict[str, Dict[str, Any]] = FALLBACK_SCHEMAS
STATIC_TASK_CONFIG_SCHEMAS: Dict[str, Dict[str, Any]] = TASK_CONFIG_SCHEMAS

# Unapproved parameter conflicts preserved pending explicit User decision
PARAMETER_CONFLICTS_USER_DECISION_REQUIRED: Dict[str, Dict[str, str]] = {
    "quest_task": {
        "enable_chapter_quest": "USER_DECISION_REQUIRED",
        "enable_daily_quest": "USER_DECISION_REQUIRED",
    },
    "city_harvest_task": {
        "max_swipes": "USER_DECISION_REQUIRED",
    },
    "alliance_help_task": {
        "max_help_clicks": "USER_DECISION_REQUIRED",
    },
    "commander_skill_task": {
        "enable_harvest_skill": "USER_DECISION_REQUIRED",
    },
}

# Master metadata catalog
TASK_METADATA_CATALOG: List[TaskMetadata] = [
    TaskMetadata(
        key="city_harvest_task",
        name_vi="Thu hoạch tài nguyên thành phố",
        name_en="City Harvest",
        category="CITY",
        description_vi="Thu hoạch lương thực, dầu, thép trong thành phố: lắc màn hình trên giả lập, chạm bong bóng tài nguyên trên điện thoại.",
        description_en="Collect city resources (food, oil, steel): screen shake on emulators, tapping resource bubbles on phones.",
        icon="wheat",
        supports_dynamic_wake=False,
        phone_supported=True,
        is_available=True,
        is_gather_march=False,
    ),
    TaskMetadata(
        key="alliance_help_task",
        name_vi="Trợ giúp liên minh",
        name_en="Alliance Help",
        category="ALLIANCE",
        description_vi="Tự động bấm trợ giúp đồng đội trong liên minh khi có thông báo trợ giúp.",
        description_en="Automatically assist alliance members with build and research requests.",
        icon="hands-helping",
        supports_dynamic_wake=False,
        phone_supported=True,
        is_available=True,
        is_gather_march=False,
    ),
    TaskMetadata(
        key="alliance_tech_task",
        name_vi="Đóng góp khoa học liên minh",
        name_en="Alliance Tech Donation",
        category="ALLIANCE",
        description_vi="Đóng góp tài nguyên vào công nghệ liên minh đang được đề xuất.",
        description_en="Donate resources to currently recommended alliance technology.",
        icon="atom",
        supports_dynamic_wake=True,
        phone_supported=True,
        is_available=True,
        is_gather_march=False,
    ),
    TaskMetadata(
        key="bio_exploration_task",
        name_vi="Khám phá sinh hóa",
        name_en="Biochemical Exploration",
        category="CITY",
        description_vi="Tự động khám phá mỏ hóa sinh trong Trung tâm sinh hóa, quét và khai thác tài nguyên.",
        description_en="Explore biochemical mines, detect veins, and gather biochemical material.",
        icon="dna",
        supports_dynamic_wake=False,
        phone_supported=True,
        is_available=True,
        is_gather_march=False,
    ),
    TaskMetadata(
        key="commander_skill_task",
        name_vi="Kỹ năng chỉ huy",
        name_en="Commander Skill",
        category="COMMANDER",
        description_vi="Kích hoạt kỹ năng chỉ huy (thu hoạch nhanh hoặc kỹ năng chiến đấu) khi hồi chiêu.",
        description_en="Activate commander skills upon cooldown completion.",
        icon="shield-halved",
        supports_dynamic_wake=True,
        phone_supported=True,
        is_available=True,
        is_gather_march=False,
    ),
    TaskMetadata(
        key="daily_login_task",
        name_vi="Phần thưởng đăng nhập",
        name_en="Daily Login",
        category="DAILY",
        description_vi="Nhận phần thưởng đăng nhập mỗi ngày và an toàn đóng các popup sự kiện / quảng cáo.",
        description_en="Claim daily login rewards and safely dismiss popups/promotions.",
        icon="calendar-check",
        supports_dynamic_wake=False,
        phone_supported=True,
        is_available=True,
        user_addable=False,
        is_gather_march=False,
    ),
    TaskMetadata(
        key="officer_recruit_task",
        name_vi="Chiêu mộ sĩ quan",
        name_en="Officer Recruit",
        category="MILITARY",
        description_vi="Chiêu mộ sĩ quan miễn phí (Thường và Cao cấp) theo thời gian hồi.",
        description_en="Perform free normal and elite officer recruitments on cooldown.",
        icon="user-astronaut",
        supports_dynamic_wake=True,
        phone_supported=True,
        is_available=True,
        is_gather_march=False,
    ),
    TaskMetadata(
        key="wounded_healing_task",
        name_vi="Chữa trị thương binh",
        name_en="Hospital Healing",
        category="MILITARY",
        description_vi="Thu thập quân đã hồi phục và bắt đầu chữa trị thương binh trong bệnh viện.",
        description_en="Collect recovered troops and start healing wounded troops in hospital.",
        icon="heart-pulse",
        supports_dynamic_wake=True,
        phone_supported=True,
        is_available=True,
        is_gather_march=False,
    ),
    TaskMetadata(
        key="army_task",
        name_vi="Huấn luyện quân đội",
        name_en="Army Recruitment",
        category="MILITARY",
        description_vi="Tự động thu hoạch và huấn luyện bộ binh, cơ giới, xạ thủ trong các trại lính.",
        description_en="Collect trained troops and recruit infantry, vehicles, gunners.",
        icon="crosshairs",
        supports_dynamic_wake=True,
        phone_supported=True,
        is_available=True,
        is_gather_march=False,
    ),
    TaskMetadata(
        key="gather_task",
        name_vi="Thu thập tài nguyên",
        name_en="Resource Gathering",
        category="EXPEDITION",
        description_vi="Tìm kiếm và xuất quân thu thập quặng, dầu, lương thực trên bản đồ thế giới.",
        description_en="Search and dispatch march fleets to gather resources on the world map.",
        icon="pickaxe",
        supports_dynamic_wake=True,
        phone_supported=True,
        is_available=True,
        is_gather_march=True,
    ),
    TaskMetadata(
        key="monster_task",
        name_vi="Đánh quái dã ngoại",
        name_en="Monster Hunting",
        category="EXPEDITION",
        description_vi="Tìm kiếm quái vật dã ngoại theo cấp độ chỉ định và xuất quân tiêu diệt.",
        description_en="Search designated level monsters and dispatch fleets to attack.",
        icon="dragon",
        supports_dynamic_wake=True,
        phone_supported=True,
        is_available=True,
        is_gather_march=False,
        self_navigating_entry=False,
    ),
    TaskMetadata(
        key="quest_task",
        name_vi="Nhiệm vụ hàng ngày",
        name_en="Daily Quests",
        category="DAILY",
        description_vi="Nhận thưởng hoàn thành các nhiệm vụ cốt truyện, nhiệm vụ ngày và rương năng động.",
        description_en="Claim main quest, daily quest rewards, and daily activity chests.",
        icon="list-check",
        supports_dynamic_wake=False,
        phone_supported=True,
        is_available=True,
    ),
    TaskMetadata(
        key="read_email_task",
        name_vi="Đọc thư & nhận quà",
        name_en="Read & Claim Mail",
        category="DAILY",
        description_vi="Mở hộp thư, đọc thư hệ thống và nhận nhanh các phần thưởng đính kèm.",
        description_en="Open mailbox, read system emails, and claim attached rewards.",
        icon="envelope-open",
        supports_dynamic_wake=False,
        phone_supported=True,
        is_available=True,
    ),
    TaskMetadata(
        key="switch_account_task",
        name_vi="Chuyển tài khoản",
        name_en="Switch Account",
        category="SYSTEM",
        description_vi="Dịch vụ hệ thống chuyển đổi giữa các tài khoản farm trên cùng thiết bị.",
        description_en="Core system service for switching farm accounts on the same device.",
        icon="users",
        supports_dynamic_wake=False,
        phone_supported=True,
        is_available=True,
        user_addable=False,
    ),
    TaskMetadata(
        key="building_upgrade_task",
        name_vi="Nâng cấp công trình",
        name_en="Building Upgrade",
        category="DEVELOPMENT",
        description_vi="Điều kiện sử dụng: Tài khoản phải khai phá hết toàn bộ vùng đất hoang. Khi vào Main City và đóng các cửa sổ thông báo, Chủ thành phải xuất hiện tại vị trí Main Zone chuẩn. Task chỉ bắt đầu tối đa một lượt nâng cấp. Tự động điều hướng và nâng cấp 19 loại công trình.",
        description_en="Precondition: All wasteland must be cleared. Main Hall must align with standard Main Zone upon entering Main City. Upgrades at most one building per run across 19 building types.",
        icon="wrench",
        supports_dynamic_wake=False,
        phone_supported=True,
        is_available=True,
        user_addable=True,
    ),
    TaskMetadata(
        key="city_expansion_task",
        name_vi="Khai phá thành phố",
        name_en="City Expansion",
        category="DEVELOPMENT",
        description_vi="Dành cho tài khoản mới: làm theo Kế hoạch giải cứu để chiếm ô đất và nâng Chủ thành cùng công trình phụ thuộc. Dùng vật phẩm tăng tốc nhưng không dùng lãng phí, không tiêu vàng. Hết tăng tốc phù hợp thì kết thúc và hẹn giờ quay lại khi công trình sắp xong.",
        description_en="For new accounts: follows the Rescue Plan to clear plots and upgrade the Main Hall with its dependencies. Uses speed-up items without waste and never spends gold. Ends when no suitable speed-up is left; the next run continues.",
        icon="wrench",
        supports_dynamic_wake=True,
        phone_supported=True,
        is_available=True,
        user_addable=True,
        provides_dynamic_eta=True,
    ),
    TaskMetadata(
        key="city_development_task",
        name_vi="Xây dựng khu khai phá",
        name_en="City Development",
        category="DEVELOPMENT",
        description_vi="Dành cho tài khoản mới: quét thành phố, tu sửa công trình hỏng (biểu tượng cờ lê), chiếm đất (biểu tượng súng), xây công trình mặc định trên ô trống rồi nâng cấp đến khi hết lượt miễn phí. Thiếu tài nguyên thì dùng rương trong túi, không tiêu vàng. Xong thì hẹn giờ quay lại theo đội xây dựng.",
        description_en="For new accounts: scans the city, repairs ruins, clears occupied plots, builds the default building on empty plots and upgrades while it is free. Uses resource chests from the bag, never gold. Schedules the next run from the build team timer.",
        icon="wrench",
        supports_dynamic_wake=True,
        phone_supported=True,
        is_available=True,
        user_addable=True,
        provides_dynamic_eta=True,
    ),
    TaskMetadata(
        key="revival_plan_task",
        name_vi="Kế hoạch phục hưng tận thế",
        name_en="Revival Plan",
        category="DAILY_EVENTS",
        description_vi="Dành cho tài khoản mới: làm các nhiệm vụ trong bảng màu xanh (chiêu mộ, nâng cấp, bổ nhiệm sĩ quan, chiêu mộ lính, nghiên cứu, nâng cấp miễn phí) rồi nhận thưởng từng chương. Khi Sự kiện Hot có huy hiệu đỏ thì vào Con Đường Phục Hưng nhận thưởng cấp Chủ thành. Không tiêu vàng.",
        description_en="For new accounts: completes the quests of the blue tablet and claims each chapter, then claims the Main Hall level rewards in the Hot Event when it shows a red badge. Never spends gold.",
        icon="gift",
        supports_dynamic_wake=False,
        phone_supported=True,
        is_available=True,
        user_addable=True,
    ),
    TaskMetadata(
        key="seven_day_plan_task",
        name_vi="Kế hoạch 7 ngày",
        name_en="Seven-Day Plan",
        category="DAILY_EVENTS",
        description_vi="Dành cho tài khoản mới, chỉ có trong 7 ngày đầu: khi biểu tượng 7 ngày có hộp quà đỏ thì vào nhận mọi phần quà đã đủ điều kiện, nhận quà điểm tích lũy và đánh lần lượt các cấp Nhiệm vụ khiêu chiến (tối đa khoảng 15 phút). Hết 7 ngày thì tự bỏ qua.",
        description_en="For new accounts during their first seven days: claims every finished reward and the point gifts when the event icon shows a red gift, and fights the challenge levels in turn (up to about 15 minutes). Does nothing once the event is over.",
        icon="gift",
        supports_dynamic_wake=False,
        phone_supported=True,
        is_available=True,
        user_addable=True,
    ),
]


def get_available_tasks() -> List[TaskMetadata]:
    """
    Return the 17 user-addable gameplay tasks in their canonical UI order.

    Runtime services such as account switching and daily-login recovery remain
    in ``TASK_METADATA_CATALOG`` for lookup, but are deliberately excluded here.
    """
    by_key = {task.key: task for task in TASK_METADATA_CATALOG}
    return [
        by_key[key].model_copy(
            update={"has_user_parameters": has_user_parameters(key)}
        )
        for key in GAMEPLAY_TASK_KEYS
    ]


def register_task(
    task_key: str,
    metadata: TaskMetadata | Dict[str, Any],
    schema_fn: Optional[Any] = None,
    task_class: Optional[tuple[str, str]] = None,
) -> None:
    """
    Register a new task or update an existing task definition dynamically.
    Allows future tasks to be auto-discovered by get_available_tasks() and
    get_task_config_schema(key) without touching frontend or core code.
    """
    canon_key = normalize_task_key(task_key)

    if isinstance(metadata, dict):
        meta_dict = {
            "key": canon_key,
            "name_vi": metadata.get("name_vi", canon_key.replace("_", " ").title()),
            "name_en": metadata.get("name_en", canon_key.replace("_", " ").title()),
            "category": metadata.get("category", "CUSTOM"),
            "description_vi": metadata.get("description_vi", f"Tác vụ tự động hóa {canon_key}"),
            "description_en": metadata.get("description_en", f"Automated task for {canon_key}"),
            "icon": metadata.get("icon", "cog"),
            "supports_dynamic_wake": metadata.get("supports_dynamic_wake", False),
            "phone_supported": metadata.get("phone_supported", True),
            "is_available": metadata.get("is_available", True),
            "is_gather_march": metadata.get("is_gather_march", False),
            "self_navigating_entry": metadata.get("self_navigating_entry", False),
        }
        task_meta = TaskMetadata(**meta_dict)
    else:
        task_meta = metadata

    # Update existing or append
    found = False
    for idx, t in enumerate(TASK_METADATA_CATALOG):
        if t.key == canon_key:
            TASK_METADATA_CATALOG[idx] = task_meta
            found = True
            break
    if not found:
        TASK_METADATA_CATALOG.append(task_meta)

    # Register task class mapping if provided
    if task_class is not None:
        TASK_CLASS_MAPPING[canon_key] = task_class

    # Register schema provider if provided
    if schema_fn is not None:
        if callable(schema_fn):
            DYNAMIC_SCHEMA_PROVIDERS[canon_key] = schema_fn
        elif isinstance(schema_fn, dict):
            FALLBACK_SCHEMAS[canon_key] = schema_fn


def get_task_config_schema(task_key: str) -> Dict[str, Any]:
    """
    Retrieve dynamic config_schema() from registered provider or task class,
    or supply deterministic fallback schema for legacy tasks.
    Enriches all returned parameters with Vietnamese titles, descriptions, and bounds.
    """
    canon_key = normalize_task_key(task_key)
    raw_schema: Dict[str, Any] = {}

    # 1. Dynamically registered provider function or dict
    if canon_key in DYNAMIC_SCHEMA_PROVIDERS:
        try:
            provider = DYNAMIC_SCHEMA_PROVIDERS[canon_key]
            raw_schema = provider() if callable(provider) else provider.copy()
        except Exception as e:
            logger.debug("DYNAMIC_SCHEMA_PROVIDERS lookup failed for %s: %s", canon_key, e)

    # 2. Dynamic config_schema() staticmethod on domain task class
    if not raw_schema and canon_key in TASK_CLASS_MAPPING:
        mod_name, cls_name = TASK_CLASS_MAPPING[canon_key]
        try:
            mod = importlib.import_module(mod_name)
            cls_obj = getattr(mod, cls_name, None)
            if (
                cls_obj is not None
                and hasattr(cls_obj, "config_schema")
                and callable(getattr(cls_obj, "config_schema"))
            ):
                raw_schema = cls_obj.config_schema()
        except Exception as e:
            logger.debug("Dynamic config_schema lookup failed for %s (%s): %s", canon_key, cls_name, e)

    # 3. Deterministic fallback schema
    if not raw_schema and canon_key in FALLBACK_SCHEMAS:
        raw_schema = FALLBACK_SCHEMAS[canon_key].copy()
    elif canon_key in FALLBACK_SCHEMAS:
        # Merge missing fallback fields (e.g. enable_harvest_skill for commander_skill_task)
        fallback = FALLBACK_SCHEMAS[canon_key]
        for field_k, field_v in fallback.items():
            if field_k not in raw_schema:
                raw_schema[field_k] = field_v.copy() if isinstance(field_v, dict) else field_v

    # 4. Enrich every property to ensure complete Vietnamese UI metadata
    schema = enrich_task_schema(raw_schema)
    # Domain config_schema() may still supply legacy English display labels.
    # Keep its canonical values; apply the desktop label catalog at the boundary.
    if canon_key == 'building_upgrade_task' and 'target_building' in schema:
        schema['target_building']['enum_titles'] = dict(
            FALLBACK_SCHEMAS['building_upgrade_task']['target_building']['enum_titles']
        )
    if canon_key == 'quest_task':
        _add_officer_choices(schema)
    # A field that has no meaning while another one has this value: the form hides it and keeps its number.
    if canon_key == 'monster_task' and 'configured_level' in schema:
        schema['configured_level']['hidden_if'] = ["auto_level", True]
    if canon_key == 'army_task' and 'target_level' in schema:
        schema['target_level'].update(minimum=0, enum=[0, 1, 2, 3, 4, 5, 6], enum_titles=dict(TROOP_LEVEL_TITLES))
        if 'auto_level_4' in schema:
            schema['auto_level_4']['hidden_if'] = ["target_level", 0]
    return schema


def _add_officer_choices(schema: Dict[str, Any]) -> None:
    """Officer and equipment lists of the daily jobs come from data files; a missing file leaves an empty list."""
    from daily_config import load_json

    def choices(rows: Any) -> Dict[str, str]:
        rows = rows if isinstance(rows, list) else []
        return {str(r["id"]): str(r.get("name") or r["id"]) for r in rows if isinstance(r, dict) and r.get("id")}

    data = load_json("officers.json", {})
    types, officers = choices(data.get("types")), choices(data.get("officers"))
    orange, equipment = (choices(load_json(name, [])) for name in ("z_orange_officers.json", "z_equipment.json"))
    for key, options in (("z_orange_officers", orange), ("z_equipment", equipment), ("officer_type", types), ("officer_name", officers)):
        if key in schema:
            schema[key].update(enum=list(options), enum_titles=options)
    by_type = {t: [str(o["id"]) for o in data.get("officers") or [] if isinstance(o, dict) and o.get("id") and o.get("type") == t]
               for t in types}
    first = next((t for t in types if by_type[t]), "")
    if "officer_type" in schema and "officer_name" in schema:
        schema["officer_type"]["default"] = first
        schema["officer_name"].update(default=by_type[first][0] if first else "",
                                      options_by_parent={"field": "officer_type", "values": by_type})


def get_task_ui_schema(task_key: str) -> Dict[str, Any]:
    """
    Retrieve user-friendly UI schema filtered strictly of technical and internal parameters.
    Returns only business parameters appropriate for end-user configuration forms.
    Tasks with no business parameters return empty dictionary (UI will display automatic notice).
    """
    canon_key = normalize_task_key(task_key)
    full_schema = get_task_config_schema(canon_key)

    if canon_key in TASK_UI_EXPLICIT_FIELDS:
        return {k: full_schema[k] for k in TASK_UI_EXPLICIT_FIELDS[canon_key] if k in full_schema}

    # For dynamic or custom registered tasks: filter out known internal technical keys
    filtered: Dict[str, Any] = {}
    for k, v in full_schema.items():
        if k in INTERNAL_FIELD_KEYS:
            continue
        filtered[k] = v
    return filtered


def has_user_parameters(task_key: str) -> bool:
    """Return whether a task exposes at least one end-user configuration field."""
    canon_key = normalize_task_key(task_key)
    ui_schema = get_task_ui_schema(canon_key)
    return bool(ui_schema and len(ui_schema) > 0)


TASK_AUTHORITATIVE_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "gather_task": {
        "resource_type": "food",
        "random_resource": False,
        "min_level": 1,
        "max_level": 6,
        "estimated_gather_time": "",
        "fleet_count": 2,
        "max_dispatches": 0,
        "use_preset": True,
        "override_preset": True,
    },
    "monster_task": {
        "auto_level": False,
        "configured_level": 8,
        "max_dispatches": 0,
        "fleet_count": 2,
        "max_minutes": 0,
        "enable_event_boss": True,
        "enable_iron_fist": True,
        "enable_elite_monster": True,
        "search_only": False,
        "use_preset": True,
        "override_preset": True,
    },
    "bio_exploration_task": {
        "max_exploration_rounds": 3,
        "max_refresh_attempts": 3,
    },
    "officer_recruit_task": {
        "enable_normal_recruit": True,
        "enable_elite_recruit": False,
        "enable_free_recruit": True,
        "ticket_threshold": 9,
    },
    "alliance_tech_task": {
        "accept_quick_donate": True,
        "max_individual_donations": 4,
    },
    "wounded_healing_task": {
        "enable_collect": True,
        "enable_heal": True,
        "enable_alliance_help": True,
    },
    "read_email_task": {
        "claim_all_rewards": True,
    },
    "quest_task": {
        "enable_ruins_exploration": False,
        "ruins_max_power_ratio": 1.5,
        "enable_black_market": False,
        "market_commander_xp": True,
        "market_speedup": True,
        "market_speedup_build": True,
        "market_speedup_heal": True,
        "enable_soldier_promotion": False,
        "enable_alliance_gifts": False,
        "enable_z_coin_shop": False,
        "z_sell_purple": False,
        "z_buy_orange": False,
        "z_buy_equipment": False,
        "enable_officer_training": False,
        "officer_exp_per_day": 1000,
        "enable_tech_research": False,
        "research_branch": "resources",
        "research_use_speedups": False,
        "enable_chapter_quest": True,
        "enable_daily_quest": True,
    },
    "commander_skill_task": {
        "enable_harvest_skill": True,
        "require_red_dot": True,
    },
    "army_task": {
        "target_level": 1,
        "use_resources": False,
        "troop_slot": 1,
        "auto_level_4": False,
        "stop_when_full": True,
    },
    "daily_login_task": {
        "modal_timeout_s": 5.0,
    },
    "city_harvest_task": {
        "post_shake_delay_s": 2.5,
        "max_stabilize_attempts": 6,
        "timeout_s": 30.0,
    },
    "alliance_help_task": {
        "post_click_delay_s": 1.2,
        "max_verify_attempts": 3,
    },
}


def get_default_config(task_key: str) -> Dict[str, Any]:
    """
    Generate default configuration values dictionary from task schema.
    Ensures all authoritative business and hidden parameters retain standard defaults.
    """
    canon_key = normalize_task_key(task_key)
    schema = get_task_config_schema(canon_key)
    defaults: Dict[str, Any] = {}
    for prop_name, prop_meta in schema.items():
        if isinstance(prop_meta, dict) and "default" in prop_meta:
            defaults[prop_name] = prop_meta["default"]
        else:
            t = prop_meta.get("type") if isinstance(prop_meta, dict) else None
            if t == "boolean":
                defaults[prop_name] = False
            elif t in ("integer", "number"):
                defaults[prop_name] = 0
            elif t == "string":
                defaults[prop_name] = ""
            elif t == "array":
                defaults[prop_name] = []
            elif t == "object":
                defaults[prop_name] = {}
            else:
                defaults[prop_name] = None

    if canon_key in TASK_AUTHORITATIVE_DEFAULTS:
        defaults.update(TASK_AUTHORITATIVE_DEFAULTS[canon_key])

    return defaults


TASK_ALIASES: Dict[str, str] = {
    # PascalCase aliases
    "GatherResources": "gather_task",
    "DailyActivities": "daily_login_task",
    "TrainTroops": "army_task",
    "AttackMonster": "monster_task",
    "OfficerRecruit": "officer_recruit_task",
    "AllianceHelp": "alliance_help_task",
    "AllianceTech": "alliance_tech_task",
    "BioExploration": "bio_exploration_task",
    "CommanderSkill": "commander_skill_task",
    "HospitalHealing": "wounded_healing_task",
    "CityHarvest": "city_harvest_task",
    "Quest": "quest_task",
    "ReadEmail": "read_email_task",
    "SwitchAccount": "switch_account_task",
    # Shorthand & legacy aliases
    "gather": "gather_task",
    "army": "army_task",
    "email": "read_email_task",
    "read_email": "read_email_task",
    "harvest": "city_harvest_task",
    "city_harvest": "city_harvest_task",
    "monster": "monster_task",
    "quest": "quest_task",
    "tech": "alliance_tech_task",
    "alliance_tech": "alliance_tech_task",
    "help": "alliance_help_task",
    "alliance_help": "alliance_help_task",
    "bio": "bio_exploration_task",
    "bio_exploration": "bio_exploration_task",
    "healing": "wounded_healing_task",
    "heal": "wounded_healing_task",
    "wounded_healing": "wounded_healing_task",
    "officer": "officer_recruit_task",
    "officer_recruit": "officer_recruit_task",
    "daily": "daily_login_task",
    "daily_login": "daily_login_task",
    "skill": "commander_skill_task",
    "commander_skill": "commander_skill_task",
    "BuildingUpgrade": "building_upgrade_task",
    "building_upgrade": "building_upgrade_task",
    "city_expansion": "city_expansion_task",
    "city_development": "city_development_task",
    "revival_plan": "revival_plan_task",
    "seven_day_plan": "seven_day_plan_task",
    "switch_account": "switch_account_task",
}


def normalize_task_key(task_key: str) -> str:
    """Normalize camelCase or snake_case key to canonical task_key."""
    return TASK_ALIASES.get(task_key, task_key)


class TaskRegistry:
    """Object-oriented interface for Desktop Application Task Discovery."""

    def __init__(self):
        self._aliases = TASK_ALIASES

    def normalize_key(self, task_key: str) -> str:
        return normalize_task_key(task_key)

    def get_available_tasks(self) -> List[TaskMetadata]:
        return get_available_tasks()

    def get_task_metadata(self, task_key: str) -> Optional[TaskMetadata]:
        canon = self.normalize_key(task_key)
        for t in TASK_METADATA_CATALOG:
            if t.key == canon:
                return t.model_copy(
                    update={"has_user_parameters": has_user_parameters(t.key)}
                )
        return None

    def get_task(self, task_key: str) -> Optional[TaskMetadata]:
        return self.get_task_metadata(task_key)

    def get_task_config_schema(self, task_key: str) -> Dict[str, Any]:
        return get_task_config_schema(self.normalize_key(task_key))

    def get_task_ui_schema(self, task_key: str) -> Dict[str, Any]:
        return get_task_ui_schema(self.normalize_key(task_key))

    def get_condition_schema(self, task_key: str) -> Dict[str, Any]:
        return get_condition_schema(task_key)

    def has_user_parameters(self, task_key: str) -> bool:
        return has_user_parameters(self.normalize_key(task_key))

    def get_default_config(self, task_key: str) -> Dict[str, Any]:
        return get_default_config(self.normalize_key(task_key))

    def register_task(
        self,
        task_key: str,
        metadata: TaskMetadata | Dict[str, Any],
        schema_fn: Optional[Any] = None,
        task_class: Optional[tuple[str, str]] = None,
    ) -> None:
        register_task(task_key, metadata, schema_fn, task_class)

    def is_task_self_navigating(self, task_key: str) -> bool:
        """Check if task owns its entry contract and self-navigates."""
        meta = self.get_task_metadata(task_key)
        return bool(meta and getattr(meta, "self_navigating_entry", False))


