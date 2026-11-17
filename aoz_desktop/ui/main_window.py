"""
AOZ Automation Desktop Pro — Main Application Window (PyQt6).
Integrates Sidebar Navigation, Topbar, 5 Central Views, and System Tray.
"""

import os
import logging
from typing import Optional, Callable, Any
from cryptography.fernet import InvalidToken
from aoz_desktop.core.models import Profile
from PyQt6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QStackedWidget, QFrame, QSystemTrayIcon,
    QMenu, QApplication, QMessageBox
)
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QIcon, QAction

from aoz_desktop.core.localization import tr
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.engine import ExecutionEngine
from aoz_desktop.ui.theme import DARK_THEME_QSS
from aoz_desktop.ui.views.overview_view import OverviewView
from aoz_desktop.ui.views.profiles_view import ProfilesView
from aoz_desktop.ui.views.scripts_view import ScriptsView
from aoz_desktop.ui.views.logs_view import LogsView
from aoz_desktop.ui.views.settings_view import SettingsView
from aoz_desktop.ui.dialogs.account_override_dialog import AccountOverrideDialog
from aoz_desktop.services.health_service import DeviceHealthChecker
from aoz_desktop.services.telegram_service import TelegramService


logger = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    """Authoritative Desktop Application Window."""

    def __init__(
        self,
        storage: Optional[EncryptedLocalStorage] = None,
        profile_service: Optional[ProfileService] = None,
        script_service: Optional[ScriptService] = None,
        device_adapter_factory: Optional[Callable[[Profile], Any]] = None,
        parent=None
    ):
        super().__init__(parent)
        self.setWindowTitle(tr("app_title"))
        self.setMinimumSize(1100, 700)
        self.resize(1200, 780)
        self.device_adapter_factory = device_adapter_factory

        # Initialize core services
        if storage is None:
            try:
                self.storage = EncryptedLocalStorage()
            except InvalidToken:
                logger.warning(
                    "Primary storage cannot be decrypted with this machine's key "
                    "(InvalidToken). Recovering safely with backup."
                )
                self.storage = EncryptedLocalStorage(
                    allow_recovery_on_invalid_token=True
                )
        else:
            self.storage = storage
        self.registry = TaskRegistry()
        self.profile_service = profile_service or ProfileService(self.storage)
        self.script_service = script_service or ScriptService(self.storage, self.registry)
        self.telegram_service = TelegramService(storage=self.storage)
        self.health_checker = DeviceHealthChecker(profile_service=self.profile_service, device_adapter_factory=self.device_adapter_factory)

        # Seed initial demo profiles if database is completely empty
        self.ensure_initial_seeds()

        self.setup_ui()
        self.setup_system_tray()
        self.setStyleSheet(DARK_THEME_QSS)

    def ensure_initial_seeds(self):
        """Seed initial baseline profile & script if brand new installation (DEV MODE only)."""
        if os.environ.get("AOZ_DEV_MODE") != "1":
            return
        if not self.profile_service.list_profiles():
            p = self.profile_service.create_profile(
                name="Farm_LD_01",
                device_type="LDPLAYER",
                device_id="emulator-5554"
            )
            self.profile_service.add_farm_account(
                profile_id=p.id,
                account_name="Farm_North_01",
                username="farm.north01@aoz.local",
                password_plain="DefaultPass123"
            )

        if not self.script_service.list_scripts():
            s = self.script_service.create_script(name="Daily Master Cycle", schedule_mode="USER")
            self.script_service.append_task_to_script(s.id, "DailyActivities")
            self.script_service.append_task_to_script(s.id, "TrainTroops")
            self.script_service.append_task_to_script(s.id, "GatherResources")

    def setup_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        root_layout = QHBoxLayout(central_widget)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # -------------------------------------------------------------
        # 1. Left Sidebar
        # -------------------------------------------------------------
        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(230)
        side_layout = QVBoxLayout(sidebar)
        side_layout.setContentsMargins(0, 0, 0, 0)
        side_layout.setSpacing(0)

        # Brand header
        brand_widget = QWidget()
        brand_widget.setObjectName("brand_header")
        brand_widget.setFixedHeight(60)
        b_layout = QHBoxLayout(brand_widget)
        b_layout.setContentsMargins(16, 0, 16, 0)
        b_layout.setSpacing(10)

        badge_box = QLabel("A")
        badge_box.setFixedSize(32, 32)
        badge_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge_box.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #2563eb, stop:1 #3b82f6); "
            "color: #ffffff; font-weight: 700; font-size: 15px; border-radius: 6px;"
        )
        b_layout.addWidget(badge_box)

        name_box = QVBoxLayout()
        name_box.setSpacing(1)
        name_box.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        lbl_brand = QLabel("AOZ PRO")
        lbl_brand.setObjectName("brand_title")
        lbl_sub = QLabel("AUTOMATION SUITE")
        lbl_sub.setObjectName("brand_sub")
        name_box.addWidget(lbl_brand)
        name_box.addWidget(lbl_sub)
        b_layout.addLayout(name_box)
        side_layout.addWidget(brand_widget)

        # Navigation Menu Buttons
        nav_container = QWidget()
        nav_layout = QVBoxLayout(nav_container)
        nav_layout.setContentsMargins(10, 12, 10, 12)
        nav_layout.setSpacing(4)

        lbl_grp_op = QLabel(tr("nav_main_group"))
        lbl_grp_op.setObjectName("nav_group_label")
        nav_layout.addWidget(lbl_grp_op)

        self.btn_nav_overview = QPushButton("⌂  " + tr("nav_overview"))
        self.btn_nav_overview.setProperty("class", "nav-item")
        self.btn_nav_overview.setCheckable(True)
        self.btn_nav_overview.setChecked(True)
        self.btn_nav_overview.clicked.connect(lambda: self.switch_view(0))
        nav_layout.addWidget(self.btn_nav_overview)

        self.btn_nav_profiles = QPushButton("▣  " + tr("nav_profiles"))
        self.btn_nav_profiles.setProperty("class", "nav-item")
        self.btn_nav_profiles.setCheckable(True)
        self.btn_nav_profiles.clicked.connect(lambda: self.switch_view(1))
        nav_layout.addWidget(self.btn_nav_profiles)

        self.btn_nav_scripts = QPushButton("≡  " + tr("nav_scripts"))
        self.btn_nav_scripts.setProperty("class", "nav-item")
        self.btn_nav_scripts.setCheckable(True)
        self.btn_nav_scripts.clicked.connect(lambda: self.switch_view(2))
        nav_layout.addWidget(self.btn_nav_scripts)

        self.btn_nav_logs = QPushButton("▤  " + tr("nav_logs"))
        self.btn_nav_logs.setProperty("class", "nav-item")
        self.btn_nav_logs.setCheckable(True)
        self.btn_nav_logs.clicked.connect(lambda: self.switch_view(3))
        nav_layout.addWidget(self.btn_nav_logs)

        lbl_grp_sys = QLabel(tr("nav_system_group"))
        lbl_grp_sys.setObjectName("nav_group_label")
        nav_layout.addWidget(lbl_grp_sys)

        self.btn_nav_settings = QPushButton("⚙  " + tr("nav_settings"))
        self.btn_nav_settings.setProperty("class", "nav-item")
        self.btn_nav_settings.setCheckable(True)
        self.btn_nav_settings.clicked.connect(lambda: self.switch_view(4))
        nav_layout.addWidget(self.btn_nav_settings)

        nav_layout.addStretch()
        side_layout.addWidget(nav_container)

        # Footer engine status indicator
        footer = QWidget()
        footer.setObjectName("sidebar_footer")
        f_layout = QHBoxLayout(footer)
        f_layout.setContentsMargins(12, 10, 12, 10)
        lbl_stat1 = QLabel("<span style='color: #10b981; font-weight: bold;'>●</span> Runtime Core")
        lbl_stat1.setStyleSheet("color: #94a3b8; font-size: 11px;")
        lbl_badge = QLabel("Sẵn sàng")
        lbl_badge.setStyleSheet(
            "background-color: rgba(16, 185, 129, 0.14); color: #10b981; "
            "font-size: 10px; font-weight: 600; padding: 2px 6px; border-radius: 8px;"
        )
        f_layout.addWidget(lbl_stat1)
        f_layout.addStretch()
        f_layout.addWidget(lbl_badge)
        side_layout.addWidget(footer)

        root_layout.addWidget(sidebar)

        # -------------------------------------------------------------
        # 2. Main Stage (Topbar + Stacked Views)
        # -------------------------------------------------------------
        stage = QWidget()
        stage_layout = QVBoxLayout(stage)
        stage_layout.setContentsMargins(0, 0, 0, 0)
        stage_layout.setSpacing(0)

        # Topbar
        topbar = QFrame()
        topbar.setObjectName("topbar")
        topbar.setFixedHeight(56)
        tb_layout = QHBoxLayout(topbar)
        tb_layout.setContentsMargins(24, 0, 24, 0)

        header_titles = QVBoxLayout()
        header_titles.setSpacing(2)
        header_titles.setAlignment(Qt.AlignmentFlag.AlignVCenter)
        self.page_title = QLabel(tr("overview_title"))
        self.page_title.setObjectName("page_title")
        self.page_sub = QLabel(tr("overview_desc"))
        self.page_sub.setObjectName("page_sub")
        header_titles.addWidget(self.page_title)
        header_titles.addWidget(self.page_sub)
        tb_layout.addLayout(header_titles)

        tb_layout.addStretch()

        self.btn_run_all = QPushButton("🚀 " + tr("btn_run_ready"))
        self.btn_run_all.setProperty("class", "btn-primary")
        self.btn_run_all.setMinimumHeight(34)
        self.btn_run_all.clicked.connect(self.on_run_all_ready)
        tb_layout.addWidget(self.btn_run_all)

        self.btn_run_all_phone = QPushButton("📱 " + tr("btn_run_ready_phone"))
        self.btn_run_all_phone.setProperty("class", "btn-secondary")
        self.btn_run_all_phone.setMinimumHeight(34)
        self.btn_run_all_phone.clicked.connect(self.on_run_all_phone_ready)
        tb_layout.addWidget(self.btn_run_all_phone)

        self.btn_stop_all = QPushButton("⏹ " + tr("btn_stop_all"))
        self.btn_stop_all.setProperty("class", "btn-danger")
        self.btn_stop_all.setMinimumHeight(34)
        self.btn_stop_all.clicked.connect(self.on_stop_all)
        tb_layout.addWidget(self.btn_stop_all)

        stage_layout.addWidget(topbar)

        # Content Stack
        self.stack = QStackedWidget()
        self.view_overview = OverviewView(self.profile_service, self.script_service)
        self.view_profiles = ProfilesView(self.profile_service, script_service=self.script_service)
        self.view_scripts = ScriptsView(self.script_service, self.registry, profile_service=self.profile_service)
        self.view_logs = LogsView()
        self.view_settings = SettingsView(
            profile_service=self.profile_service,
            health_checker=self.health_checker,
            telegram_service=self.telegram_service,
            parent=self
        )

        self.stack.addWidget(self.view_overview)
        self.stack.addWidget(self.view_profiles)
        self.stack.addWidget(self.view_scripts)
        self.stack.addWidget(self.view_logs)
        self.stack.addWidget(self.view_settings)

        stage_layout.addWidget(self.stack)
        root_layout.addWidget(stage)

        # Connect inter-view signals
        self.view_overview.open_profile_config_requested.connect(self.open_account_override_modal)
        self.view_profiles.data_changed.connect(self.view_overview.refresh_data)
        self.view_scripts.data_changed.connect(self.view_overview.refresh_data)

        # Initialize and connect ExecutionEngine
        self.engine = ExecutionEngine(
            profile_service=self.profile_service,
            script_service=self.script_service,
            device_adapter_factory=self.device_adapter_factory,
            telegram_service=self.telegram_service,
            parent=self
        )
        self.engine.engine_log.connect(self.view_logs.append_log)
        self.engine.profile_status_updated.connect(lambda pid, st: self.view_overview.refresh_data())
        self.engine.profile_blocked_alert.connect(
            lambda pid, reason: QMessageBox.critical(self, "Báo động Thiết bị", f"Profile '{pid}' bị dừng:\n{reason}")
        )
        self.view_overview.run_profile_requested.connect(lambda pid: self.engine.start_profile(pid, force_run=True))
        self.view_overview.stop_profile_requested.connect(self.engine.stop_profile)

    def switch_view(self, index: int):
        self.stack.setCurrentIndex(index)
        buttons = [
            self.btn_nav_overview,
            self.btn_nav_profiles,
            self.btn_nav_scripts,
            self.btn_nav_logs,
            self.btn_nav_settings,
        ]
        for i, b in enumerate(buttons):
            b.setChecked(i == index)

        titles = [
            (tr("overview_title"), tr("overview_desc")),
            (tr("profiles_title"), tr("profiles_desc")),
            (tr("scripts_title"), tr("scripts_desc")),
            (tr("logs_title"), tr("logs_desc")),
            (tr("settings_title"), tr("settings_desc")),
        ]
        if index < len(titles):
            self.page_title.setText(titles[index][0])
            self.page_sub.setText(titles[index][1])

    def open_account_override_modal(self, profile_id: str):
        dlg = AccountOverrideDialog(
            profile_id=profile_id,
            profile_service=self.profile_service,
            script_service=self.script_service,
            registry=self.registry,
            parent=self
        )
        dlg.exec()

    def on_run_all_ready(self):
        self.view_logs.append_log("INFO", "ORCHESTRATOR", "Executing batch run on ready profiles...")
        self.engine.start_all_ready(force_run=True)
        self.view_overview.refresh_data()

    def on_run_all_phone_ready(self):
        self.view_logs.append_log("INFO", "ORCHESTRATOR", "Executing scoped batch run on ready phone profiles...")
        self.engine.start_all_ready(force_run=True, device_type="PHONE")
        self.view_overview.refresh_data()

    def on_stop_all(self):
        self.view_logs.append_log("WARNING", "ORCHESTRATOR", "Safe stop issued to all running profiles.")
        self.engine.stop_all()
        self.view_overview.refresh_data()

    def setup_system_tray(self):
        """Setup system tray icon and background minimize support."""
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return

        self.tray_icon = QSystemTrayIcon(self)
        self.tray_icon.setToolTip("AOZ Automation Desktop Pro")

        tray_menu = QMenu()
        act_show = QAction("Mở giao diện", self)
        act_show.triggered.connect(self.showNormal)
        tray_menu.addAction(act_show)

        act_quit = QAction("Thoát", self)
        act_quit.triggered.connect(QApplication.instance().quit)
        tray_menu.addAction(act_quit)

        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.activated.connect(self.on_tray_activated)
        self.tray_icon.show()

    def on_tray_activated(self, reason):
        if reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            if self.isVisible():
                self.hide()
            else:
                self.showNormal()
                self.activateWindow()

    def closeEvent(self, event):
        """Minimize to system tray if enabled in settings."""
        if hasattr(self, "view_settings") and self.view_settings.chk_tray.isChecked():
            event.ignore()
            self.hide()
            if hasattr(self, "tray_icon") and self.tray_icon.isVisible():
                self.tray_icon.showMessage(
                    "AOZ Automation Pro",
                    "Ứng dụng đang chạy ngầm trong Khay hệ thống.",
                    QSystemTrayIcon.MessageIcon.Information,
                    2000
                )
        else:
            event.accept()
