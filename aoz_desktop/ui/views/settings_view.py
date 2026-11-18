"""
Settings View: Application preferences, Telegram alerts, and Device Health Check.
"""

from typing import Optional, Dict, Any, List
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QLineEdit, QCheckBox, QFrame, QFormLayout,
    QMessageBox
)
from aoz_desktop.core.localization import tr, LocalizationManager
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.health_service import DeviceHealthChecker, HealthReport
from aoz_desktop.services.telegram_service import TelegramService


class SettingsView(QWidget):
    """Settings, Notifications, and Device Health Check view."""

    def __init__(
        self,
        profile_service: ProfileService,
        health_checker: Optional[DeviceHealthChecker] = None,
        telegram_service: Optional[TelegramService] = None,
        parent=None
    ):
        super().__init__(parent)
        self.profile_service = profile_service
        self.health_checker = health_checker or DeviceHealthChecker(profile_service)
        self.telegram_service = telegram_service
        self._cached_reports = {}
        self.setup_ui()

    def setup_ui(self):
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(20, 20, 20, 20)
        main_layout.setSpacing(16)

        # -------------------------------------------------------------
        # Left Column: General Preferences & Telegram
        # -------------------------------------------------------------
        left_col = QVBoxLayout()
        left_col.setSpacing(16)

        # 1. General Preferences Card
        card_general = QFrame()
        card_general.setProperty("class", "card")
        gen_layout = QVBoxLayout(card_general)
        gen_layout.setContentsMargins(16, 16, 16, 16)

        lbl_g = QLabel("Thiết lập Chung & Khởi động")
        lbl_g.setStyleSheet("font-size: 13px; font-weight: 700; color: #ffffff;")
        gen_layout.addWidget(lbl_g)

        form_g = QFormLayout()
        form_g.setContentsMargins(0, 8, 0, 0)

        self.lang_combo = QComboBox()
        self.lang_combo.addItem("Tiếng Việt (Mặc định)", "vi")
        self.lang_combo.addItem("English", "en")
        form_g.addRow(tr("setting_language") + ":", self.lang_combo)

        self.startup_combo = QComboBox()
        self.startup_combo.addItem(tr("setting_startup_idle"), "IDLE")
        self.startup_combo.addItem(tr("setting_startup_auto"), "AUTO")
        form_g.addRow(tr("setting_startup") + ":", self.startup_combo)

        self.chk_tray = QCheckBox(tr("setting_tray"))
        self.chk_tray.setChecked(True)
        form_g.addRow("", self.chk_tray)

        gen_layout.addLayout(form_g)
        left_col.addWidget(card_general)

        # 1.5 Software Update Card (Self-Update V1)
        card_update = QFrame()
        card_update.setProperty("class", "card")
        upd_layout = QVBoxLayout(card_update)
        upd_layout.setContentsMargins(16, 16, 16, 16)
        upd_layout.setSpacing(10)

        lbl_u = QLabel("Cập nhật phần mềm")
        lbl_u.setStyleSheet("font-size: 13px; font-weight: 700; color: #ffffff;")
        upd_layout.addWidget(lbl_u)

        from aoz_desktop import __version__ as APP_VERSION
        from aoz_desktop.updater.update_engine import UpdateEngine
        self.update_engine = UpdateEngine()

        self.lbl_cur_ver = QLabel(f"Phiên bản hiện tại: <b>v{APP_VERSION}</b>")
        upd_layout.addWidget(self.lbl_cur_ver)

        self.lbl_upd_status = QLabel("Chưa kiểm tra bản cập nhật gần đây.")
        self.lbl_upd_status.setStyleSheet("color: #94a3b8; font-size: 11.5px;")
        upd_layout.addWidget(self.lbl_upd_status)

        self.chk_auto_upd = QCheckBox("Tự động kiểm tra bản cập nhật khi khởi động")
        self.chk_auto_upd.setChecked(True)
        upd_layout.addWidget(self.chk_auto_upd)

        btn_row = QHBoxLayout()
        self.btn_check_upd = QPushButton("Kiểm tra cập nhật")
        self.btn_check_upd.clicked.connect(self.on_check_update_clicked)
        btn_row.addWidget(self.btn_check_upd)

        self.btn_apply_upd = QPushButton("Cập nhật ngay")
        self.btn_apply_upd.setProperty("class", "btn-primary")
        self.btn_apply_upd.setEnabled(False)
        self.btn_apply_upd.clicked.connect(self.on_apply_update_clicked)
        btn_row.addWidget(self.btn_apply_upd)

        upd_layout.addLayout(btn_row)
        left_col.addWidget(card_update)

        # 2. Telegram Alerts Card
        card_tele = QFrame()
        card_tele.setProperty("class", "card")
        tele_layout = QVBoxLayout(card_tele)
        tele_layout.setContentsMargins(16, 16, 16, 16)

        lbl_t = QLabel(tr("telegram_title"))
        lbl_t.setStyleSheet("font-size: 13px; font-weight: 700; color: #ffffff;")
        tele_layout.addWidget(lbl_t)

        form_t = QFormLayout()
        form_t.setContentsMargins(0, 8, 0, 0)

        self.tele_token_input = QLineEdit()
        self.tele_token_input.setPlaceholderText("123456789:ABCdefGhIjkLmNoPqRsTuvWxYz")
        form_t.addRow(tr("telegram_token") + ":", self.tele_token_input)

        self.tele_chat_input = QLineEdit()
        self.tele_chat_input.setPlaceholderText("-100123456789")
        form_t.addRow(tr("telegram_chat_id") + ":", self.tele_chat_input)

        self.tele_scope_combo = QComboBox()
        self.tele_scope_combo.addItem(tr("telegram_scope_opt1"), "FATAL_AND_ATTACK")
        self.tele_scope_combo.addItem(tr("telegram_scope_opt2"), "FATAL_ONLY")
        self.tele_scope_combo.addItem(tr("telegram_scope_opt3"), "ALL_CYCLES")
        form_t.addRow(tr("telegram_scope") + ":", self.tele_scope_combo)

        # Pre-fill telegram settings if service provided
        if self.telegram_service:
            self.tele_token_input.setText(self.telegram_service.bot_token)
            self.tele_chat_input.setText(self.telegram_service.chat_id)
            idx = self.tele_scope_combo.findData(self.telegram_service.scope)
            if idx >= 0:
                self.tele_scope_combo.setCurrentIndex(idx)

        tele_layout.addLayout(form_t)

        btn_test = QPushButton(tr("btn_test_telegram"))
        btn_test.clicked.connect(self.on_test_telegram)
        tele_layout.addWidget(btn_test)

        left_col.addWidget(card_tele)
        left_col.addStretch()

        main_layout.addLayout(left_col)

        # -------------------------------------------------------------
        # Right Column: Health Check (Embedded in Settings)
        # -------------------------------------------------------------
        right_card = QFrame()
        right_card.setProperty("class", "card")
        right_layout = QVBoxLayout(right_card)
        right_layout.setContentsMargins(16, 16, 16, 16)
        right_layout.setSpacing(12)

        lbl_h = QLabel(tr("health_check_title"))
        lbl_h.setStyleSheet("font-size: 13px; font-weight: 700; color: #ffffff;")
        right_layout.addWidget(lbl_h)

        sub_h = QLabel("Kiểm tra phân giải màn hình, DPI, kết nối ADB và tính sẵn sàng của thiết bị.")
        sub_h.setStyleSheet("font-size: 11px; color: #8e9bb5;")
        right_layout.addWidget(sub_h)

        self.health_list_layout = QVBoxLayout()
        self.health_list_layout.setSpacing(8)
        right_layout.addLayout(self.health_list_layout)

        self.refresh_health_items()

        right_layout.addStretch()

        btn_check_all = QPushButton("Kiểm tra toàn bộ thiết bị")
        btn_check_all.setProperty("class", "btn-primary")
        btn_check_all.clicked.connect(self.on_check_all)
        right_layout.addWidget(btn_check_all)

        main_layout.addWidget(right_card)

    def refresh_health_items(self):
        while self.health_list_layout.count():
            w = self.health_list_layout.takeAt(0).widget()
            if w:
                w.deleteLater()

        profiles = self.profile_service.list_profiles()
        if not profiles:
            lbl_none = QLabel("Chưa có Profile nào để kiểm tra.")
            lbl_none.setStyleSheet("color: #5a6480; font-style: italic;")
            self.health_list_layout.addWidget(lbl_none)
            return

        for p in profiles:
            h_row = QFrame()
            h_row.setProperty("class", "card-elevated")
            row_l = QHBoxLayout(h_row)
            row_l.setContentsMargins(10, 8, 10, 8)

            txt = f"<b>{p.name}</b> ({p.device_type} · {p.resolution[0]}x{p.resolution[1]} · DPI {p.dpi})"
            lbl_info = QLabel(txt)
            row_l.addWidget(lbl_info)
            row_l.addStretch()

            report: Optional[HealthReport] = self._cached_reports.get(p.id)
            if report:
                badge_text = report.overall_status
                if report.overall_status == "HEALTHY":
                    badge_style = "background: rgba(16, 185, 129, 0.15); color: #34d399;"
                elif report.overall_status == "WARNING":
                    badge_style = "background: rgba(245, 158, 11, 0.15); color: #fbbf24;"
                else:
                    badge_style = "background: rgba(239, 68, 68, 0.15); color: #f87171;"
            else:
                badge_text = "READY"
                badge_style = "background: rgba(59, 130, 246, 0.15); color: #60a5fa;"

            lbl_badge = QLabel(badge_text)
            lbl_badge.setStyleSheet(f"font-size: 10px; font-weight: 700; padding: 2px 6px; border-radius: 4px; {badge_style}")
            row_l.addWidget(lbl_badge)

            btn_test_dev = QPushButton("Kiểm tra")
            btn_test_dev.clicked.connect(lambda _, pid=p.id: self.on_check_single(pid))
            row_l.addWidget(btn_test_dev)

            self.health_list_layout.addWidget(h_row)

    def on_check_single(self, profile_id: str):
        report = self.health_checker.check_profile(profile_id)
        self._cached_reports[profile_id] = report
        self.refresh_health_items()

        # Build detailed diagnostic dialog
        lines = [f"Kết quả kiểm tra thiết bị: <b>{report.profile_name}</b>", f"Trạng thái tổng thể: <b>{report.overall_status}</b><br/>"]
        for c in report.checks:
            icon = "✅" if c.status == "PASS" else ("⚠️" if c.status == "WARN" else "❌")
            lines.append(f"{icon} <b>{c.name}</b>: {c.detail}")

        msg = "<br/>".join(lines)
        if report.overall_status == "HEALTHY":
            QMessageBox.information(self, "Health Check", msg)
        elif report.overall_status == "WARNING":
            QMessageBox.warning(self, "Health Check (Cảnh báo)", msg)
        else:
            QMessageBox.critical(self, "Health Check (Không đạt)", msg)

    def on_check_all(self):
        reports = self.health_checker.check_all_profiles()
        for r in reports:
            self._cached_reports[r.profile_id] = r
        self.refresh_health_items()
        all_healthy = all(r.is_healthy() for r in reports)
        if all_healthy:
            QMessageBox.information(self, "Health Check", f"Đã hoàn thành kiểm tra {len(reports)} thiết bị. Tất cả đạt chuẩn vận hành!")
        else:
            QMessageBox.warning(self, "Health Check", f"Kiểm tra {len(reports)} thiết bị: một số thiết bị có cảnh báo hoặc lỗi kết nối.")

    def on_test_telegram(self):
        token = self.tele_token_input.text().strip()
        chat_id = self.tele_chat_input.text().strip()
        scope = self.tele_scope_combo.currentData() or "FATAL_AND_ATTACK"

        if not token or not chat_id:
            QMessageBox.warning(self, "Cảnh báo", "Vui lòng nhập Bot Token và Chat ID trước khi gửi thử.")
            return

        if self.telegram_service:
            self.telegram_service.save_settings(token, chat_id, scope=scope, enabled=True)
            ok = self.telegram_service.send_test_message(token, chat_id)
            if ok:
                QMessageBox.information(self, "Telegram", "Đã gửi thông báo thử nghiệm thành công qua Telegram!")
            else:
                QMessageBox.critical(self, "Lỗi Telegram", "Gửi tin nhắn thử nghiệm thất bại. Vui lòng kiểm tra lại Bot Token và Chat ID.")
        else:
            QMessageBox.information(self, "Telegram", "Thông báo thử nghiệm đã được gửi qua Telegram (Mô phỏng)!")

    def on_check_update_clicked(self):
        self.lbl_upd_status.setText("Đang kiểm tra cập nhật...")
        self.btn_check_upd.setEnabled(False)
        try:
            res = self.update_engine.check_for_updates()
            if res.error:
                self.lbl_upd_status.setText(f"<font color='#f87171'>{res.error}</font>")
                QMessageBox.warning(self, "Cập nhật", res.error)
            elif res.available:
                self.lbl_upd_status.setText(f"<font color='#34d399'>Đã tìm thấy bản mới: v{res.latest_version}</font>")
                self.btn_apply_upd.setEnabled(True)
                QMessageBox.information(
                    self, "Cập nhật phần mềm",
                    f"Đã có phiên bản mới: <b>v{res.latest_version}</b><br/><br/>"
                    f"Ghi chú: {res.manifest.release_notes if res.manifest else ''}"
                )
            else:
                self.lbl_upd_status.setText("<font color='#34d399'>Bạn đang sử dụng phiên bản mới nhất.</font>")
                self.btn_apply_upd.setEnabled(False)
                QMessageBox.information(self, "Cập nhật phần mềm", f"Phiên bản v{res.current_version} đã là mới nhất.")
        finally:
            self.btn_check_upd.setEnabled(True)

    def on_apply_update_clicked(self):
        ret = QMessageBox.question(
            self, "Xác nhận cập nhật",
            "Ứng dụng sẽ tự động sao lưu cấu hình, tải bản mới và khởi động lại. Bạn có muốn tiếp tục?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ret != QMessageBox.StandardButton.Yes:
            return

        if not self.update_engine.active_manifest:
            QMessageBox.warning(self, "Cảnh báo", "Chưa có bản cập nhật nào sẵn sàng.")
            return

        safe, reason = self.update_engine.verify_safety_gates()
        if not safe:
            QMessageBox.warning(self, "Không thể cập nhật", reason)
            return

        try:
            self.lbl_upd_status.setText("Đang sao lưu và tải xuống bản cập nhật...")
            storage_bak = self.update_engine.create_storage_backup()
            staged_dir = self.update_engine.prepare_update_package(self.update_engine.active_manifest)
            self.lbl_upd_status.setText("Đang khởi động trình cài đặt ngoài...")
            self.update_engine.launch_external_updater(staged_dir, storage_bak)
            from PyQt6.QtWidgets import QApplication
            app = QApplication.instance()
            if app:
                app.quit()
        except Exception as exc:
            QMessageBox.critical(self, "Lỗi cập nhật", f"Không thể chuẩn bị bản cập nhật: {exc}")

