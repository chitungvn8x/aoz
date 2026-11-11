"""
Localization Module for AOZ Desktop Application.
Defaults to Vietnamese ('vi') with English ('en') mapping.
"""

from typing import Dict, Any

TRANSLATIONS: Dict[str, Dict[str, str]] = {
    "vi": {
        # App
        "app_title": "AOZ Automation Desktop Pro",
        "app_subtitle": "Tự động hóa Farm & Điều khiển Đa thiết bị",
        
        # Navigation
        "nav_overview": "Tổng quan",
        "nav_profiles": "Hồ sơ",
        "nav_scripts": "Kịch bản",
        "nav_logs": "Nhật ký",
        "nav_settings": "Cài đặt & Health",
        "nav_main_group": "VẬN HÀNH",
        "nav_system_group": "HỆ THỐNG",
        
        # Status
        "status_ready": "SẴN SÀNG",
        "status_running": "ĐANG CHẠY",
        "status_blocked": "CẦN KIỂM TRA",
        "status_idle": "NGHỈ",
        "status_engine_ready": "Runtime Engine: Sẵn sàng",
        "status_adb_ready": "ADB Server: Sẵn sàng",
        
        # Overview
        "overview_title": "Tổng quan vận hành",
        "overview_desc": "Giám sát các instance giả lập và điện thoại Farm đang kết nối",
        "btn_run_ready": "▶ Chạy tất cả hồ sơ sẵn sàng",
        "btn_run_ready_phone": "▶ Chạy tất cả Phone sẵn sàng",
        "btn_stop_all": "■ Dừng an toàn tất cả",
        "metric_profiles": "Hồ sơ thiết bị",
        "metric_ready": "Sẵn sàng",
        "metric_running": "Đang chạy",
        "metric_blocked": "Cần can thiệp",
        "search_profiles": "Tìm kiếm Profile hoặc Farm ID...",
        
        # Table
        "col_profile": "Tên Hồ sơ",
        "col_device": "Thiết bị / Nền tảng",
        "col_account": "Tài khoản hiện hành",
        "col_status": "Trạng thái",
        "col_queue": "Hàng chờ Kịch bản",
        "col_actions": "Thao tác",
        
        # Scripts
        "scripts_title": "Kịch bản Studio",
        "scripts_desc": "Thiết lập quy trình tự động hóa và thứ tự nhiệm vụ",
        "saved_scripts": "Kịch bản đã lưu",
        "btn_new_script": "Tạo kịch bản mới",
        "btn_duplicate": "Nhân bản",
        "btn_save_script": "Lưu kịch bản",
        "field_script_name": "Tên kịch bản",
        "task_catalog_prompt": "Bấm vào Task bên dưới để thêm vào chuỗi thực thi:",
        "task_flow_title": "Thứ tự thực hiện (Kéo thả để sắp xếp)",
        "task_flow_subtitle": "Chạy tuần tự Non-preemptive",
        "sched_mode_label": "Chế độ đánh thức",
        "sched_mode_user": "Theo lịch người dùng cố định",
        "sched_mode_gather": "Theo Gather Task (Dynamic Wake)",
        "sched_gather_tip": "⚡ Kịch bản sẽ tự động thức dậy ngay khi xe đào về thành (sử dụng EasyOCR đọc countdown trên march bar).",
        "task_schedule_title": "Lịch riêng của Task",
        "task_config_title": "Cấu hình Task",
        
        # Profile & Account
        "profiles_title": "Quản lý Hồ sơ & Tài khoản",
        "profiles_desc": "Quản lý liên kết thiết bị LDPlayer, Phone Farm và danh sách tài khoản",
        "btn_add_profile": "＋ Thêm Hồ sơ",
        "btn_add_account": "＋ Thêm tài khoản Farm",
        "account_name": "Tên gợi nhớ",
        "account_username": "Tên đăng nhập / Email",
        "account_password": "Mật khẩu",
        
        # Account Override Dialog
        "override_title": "Cấu hình Tài khoản & Kịch bản riêng",
        "override_desc": "Mọi tùy chỉnh tại đây sẽ ghi đè lên cấu hình mặc định của Script",
        "override_alert": "ℹ Đang áp dụng cho tài khoản: {account_name}. Các tài khoản khác vẫn dùng mặc định từ Script gốc.",
        "btn_reset_default": "Khôi phục về mặc định của Script",
        "btn_save_override": "Lưu tùy chỉnh riêng",
        
        # Settings
        "settings_title": "Cài đặt Hệ thống & Kiểm tra Thiết bị",
        "settings_desc": "Ngôn ngữ, chế độ khởi động, cảnh báo Telegram và kiểm tra an toàn",
        "setting_language": "Ngôn ngữ giao diện",
        "setting_startup": "Hành vi khi mở ứng dụng",
        "setting_startup_idle": "Chỉ mở giao diện (Trạng thái IDLE / Fail-Closed)",
        "setting_startup_auto": "Tự động chạy các Profile đã bật trước đó",
        "setting_tray": "Thu nhỏ xuống Khay hệ thống (System Tray) khi đóng",
        "telegram_title": "Cảnh báo Telegram",
        "telegram_token": "Bot Token",
        "telegram_chat_id": "Chat ID",
        "telegram_scope": "Phạm vi gửi tin nhắn cảnh báo",
        "telegram_scope_opt1": "Lỗi nghiêm trọng (Blocked/ADB Lost) + Báo động tấn công viền đỏ (Sentry)",
        "telegram_scope_opt2": "Chỉ lỗi nghiêm trọng",
        "telegram_scope_opt3": "Toàn bộ chu kỳ hoàn tất + Lỗi",
        "btn_test_telegram": "Gửi thử nghiệm",
        "health_check_title": "Kiểm tra thiết bị (Health Check)",
        
        # Logs
        "logs_title": "Nhật ký Hoạt động",
        "logs_desc": "Theo dõi tiến trình thực thi của các worker trong thời gian thực",
        "btn_export_logs": "Xuất nhật ký (.zip)",
        "filter_all_profiles": "Tất cả Hồ sơ",
        "filter_all_levels": "Tất cả Mức",
        
        # Actions & Common
        "btn_edit": "Sửa",
        "btn_delete": "Xóa",
        "btn_cancel": "Hủy",
        "btn_apply": "Áp dụng",
        "btn_close": "Đóng",
        "btn_save": "Lưu",
        "confirm_delete": "Bạn có chắc chắn muốn xóa?",
        "success_saved": "Đã lưu thành công!",
    },
    "en": {
        "app_title": "AOZ Automation Desktop Pro",
        "app_subtitle": "Farm Automation & Multi-Device Control Suite",
        "nav_overview": "Overview",
        "nav_profiles": "Profiles",
        "nav_scripts": "Scripts",
        "nav_logs": "Logs",
        "nav_settings": "Settings & Health",
        "nav_main_group": "OPERATIONS",
        "nav_system_group": "SYSTEM",
        "status_ready": "READY",
        "status_running": "RUNNING",
        "status_blocked": "BLOCKED",
        "status_idle": "IDLE",
        "status_engine_ready": "Runtime Engine: Ready",
        "status_adb_ready": "ADB Server: Ready",
        "overview_title": "Operations Overview",
        "overview_desc": "Monitor connected emulator instances and physical farm devices",
        "btn_run_ready": "▶ Run Ready Profiles",
        "btn_run_ready_phone": "▶ Run Ready Phones",
        "btn_stop_all": "■ Safe Stop All",
        "metric_profiles": "Device Profiles",
        "metric_ready": "Ready",
        "metric_running": "Running",
        "metric_blocked": "Need Attention",
        "search_profiles": "Search Profiles or Farm IDs...",
        "col_profile": "Profile Name",
        "col_device": "Device / Platform",
        "col_account": "Active Account",
        "col_status": "Status",
        "col_queue": "Script Queue",
        "col_actions": "Actions",
        "scripts_title": "Script Studio",
        "scripts_desc": "Configure automation workflows and task execution sequence",
        "saved_scripts": "Saved Scripts",
        "btn_new_script": "New Script",
        "btn_duplicate": "Duplicate",
        "btn_save_script": "Save Script",
        "field_script_name": "Script Name",
        "task_catalog_prompt": "Click any task below to append to execution pipeline:",
        "task_flow_title": "Execution Pipeline (Drag to reorder)",
        "task_flow_subtitle": "Non-preemptive sequential execution",
        "sched_mode_label": "Wakeup Mode",
        "sched_mode_user": "User Fixed Schedule",
        "sched_mode_gather": "Gather-Driven Dynamic Wake",
        "sched_gather_tip": "⚡ Script will wake automatically when gather troops return (parsed via EasyOCR on march bar).",
        "task_schedule_title": "Individual Task Schedule",
        "task_config_title": "Task Configuration",
        "profiles_title": "Profile & Account Management",
        "profiles_desc": "Manage LDPlayer emulator bindings, phone farm USB devices and accounts",
        "btn_add_profile": "＋ Add Profile",
        "btn_add_account": "＋ Add Farm Account",
        "account_name": "Account Nickname",
        "account_username": "Username / Email",
        "account_password": "Password",
        "override_title": "Account & Script Override",
        "override_desc": "Custom configurations here override the script default settings",
        "override_alert": "ℹ Currently configuring account: {account_name}. Other accounts continue using script defaults.",
        "btn_reset_default": "Reset to Script Default",
        "btn_save_override": "Save Custom Override",
        "settings_title": "System Settings & Health Check",
        "settings_desc": "Language, startup behavior, Telegram notifications and safety audits",
        "setting_language": "Interface Language",
        "setting_startup": "Startup Behavior",
        "setting_startup_idle": "Open UI Only (IDLE / Fail-Closed)",
        "setting_startup_auto": "Auto-resume previously active profiles",
        "setting_tray": "Minimize to System Tray on close",
        "telegram_title": "Telegram Alerts",
        "telegram_token": "Bot Token",
        "telegram_chat_id": "Chat ID",
        "telegram_scope": "Alert Trigger Scope",
        "telegram_scope_opt1": "Fatal Errors (Blocked/ADB Lost) + Red Border Sentry Attacks",
        "telegram_scope_opt2": "Fatal Errors Only",
        "telegram_scope_opt3": "Every Completed Cycle + Errors",
        "btn_test_telegram": "Send Test Message",
        "health_check_title": "Device Health Check",
        "logs_title": "Activity Logs",
        "logs_desc": "Real-time task execution telemetry and diagnostic events",
        "btn_export_logs": "Export Logs (.zip)",
        "filter_all_profiles": "All Profiles",
        "filter_all_levels": "All Levels",
        "btn_edit": "Edit",
        "btn_delete": "Delete",
        "btn_cancel": "Cancel",
        "btn_apply": "Apply",
        "btn_close": "Close",
        "btn_save": "Save",
        "confirm_delete": "Are you sure you want to delete?",
        "success_saved": "Saved successfully!",
    }
}


class LocalizationManager:
    """Manages application language localization."""
    
    _current_lang: str = "vi"
    
    @classmethod
    def set_language(cls, lang: str):
        if lang in TRANSLATIONS:
            cls._current_lang = lang
    
    @classmethod
    def get_language(cls) -> str:
        return cls._current_lang
    
    @classmethod
    def tr(cls, key: str, **kwargs) -> str:
        """Get translated text by key."""
        lang_dict = TRANSLATIONS.get(cls._current_lang, TRANSLATIONS["vi"])
        text = lang_dict.get(key)
        if text is None:
            # Fallback to English
            text = TRANSLATIONS["en"].get(key, key)
        if kwargs:
            try:
                return text.format(**kwargs)
            except Exception:
                return text
        return text


# Helper shortcut
tr = LocalizationManager.tr
