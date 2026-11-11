"""
Delete Script Dialog: Safe script deletion modal with cascading impact warning.

Displays exact impact metrics:
- Number of affected Profiles
- Number of affected Accounts
- Clear reassurance that Profiles and Accounts will NOT be deleted, only the script assignment is removed.
- Danger-styled confirmation button.
"""

from __future__ import annotations

import logging
from typing import List, Optional, Set, Tuple
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QListWidget, QListWidgetItem, QFrame, QMessageBox
)
from PyQt6.QtCore import Qt

from aoz_desktop.core.models import SavedScript
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.services.profile_service import ProfileService

logger = logging.getLogger(__name__)


class DeleteScriptDialog(QDialog):
    """Confirmation dialog for script deletion with clear impact evaluation."""

    def __init__(
        self,
        script: SavedScript,
        script_service: ScriptService,
        profile_service: ProfileService,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.script = script
        self.script_service = script_service
        self.profile_service = profile_service
        self.was_deleted = False

        self.setWindowTitle("Xác nhận Xóa Kịch bản")
        self.setMinimumWidth(480)
        self.resize(520, 380)

        self._calculate_impact()
        self.setup_ui()

    def _calculate_impact(self):
        """Find all profiles and accounts assigned or overriding this script."""
        usage = self.script_service.get_script_usage(self.script.id)
        self.affected_profiles: List[Tuple[str, str]] = [
            (p["id"], p["name"]) for p in usage["profiles"]
        ]
        self.affected_accounts: List[Tuple[str, str, str]] = [
            (a["id"], a["name"], a.get("profile_name", "Chưa rõ")) for a in usage["accounts"]
        ]

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        # Danger Banner / Title
        head_box = QHBoxLayout()
        lbl_icon = QLabel("⚠️")
        lbl_icon.setStyleSheet("font-size: 24px;")
        head_box.addWidget(lbl_icon)

        title_col = QVBoxLayout()
        lbl_title = QLabel(f"Xóa Kịch bản: {self.script.name}")
        lbl_title.setStyleSheet("font-size: 15px; font-weight: 700; color: #f87171;")
        lbl_sub = QLabel("Hành động này sẽ xóa vĩnh viễn kịch bản và không thể hoàn tác.")
        lbl_sub.setStyleSheet("font-size: 12px; color: #94a3b8;")
        title_col.addWidget(lbl_title)
        title_col.addWidget(lbl_sub)
        head_box.addLayout(title_col)
        head_box.addStretch()
        layout.addLayout(head_box)

        # Impact Warning Card
        card = QFrame()
        card.setProperty("class", "card-elevated")
        card.setStyleSheet(
            "background-color: #1e293b; border: 1px solid #334155; border-radius: 8px; padding: 12px;"
        )
        c_layout = QVBoxLayout(card)
        c_layout.setSpacing(8)

        num_p = len(self.affected_profiles)
        num_a = len(self.affected_accounts)

        if num_p > 0 or num_a > 0:
            lbl_stat = QLabel(
                f"<b>Ảnh hưởng liên kết:</b> Kịch bản đang được cấu hình cho "
                f"<span style='color: #f59e0b; font-weight: 700;'>{num_p} Hồ sơ</span> "
                f"và <span style='color: #f59e0b; font-weight: 700;'>{num_a} Tài khoản</span>."
            )
            lbl_stat.setStyleSheet("font-size: 12.5px; color: #e2e8f0;")
            lbl_stat.setWordWrap(True)
            c_layout.addWidget(lbl_stat)

            lbl_reassurance = QLabel(
                "ℹ️ <i>Lưu ý:</i> Việc xóa chỉ gỡ bỏ kịch bản khỏi lịch trình tự động. "
                "<b>Các Hồ sơ thiết bị và Tài khoản game của bạn sẽ KHÔNG bị xóa.</b>"
            )
            lbl_reassurance.setStyleSheet("font-size: 11.5px; color: #38bdf8;")
            lbl_reassurance.setWordWrap(True)
            c_layout.addWidget(lbl_reassurance)

            # Details list
            list_impact = QListWidget()
            list_impact.setStyleSheet("background: #0f172a; border-radius: 4px; font-size: 11.5px;")
            list_impact.setMaximumHeight(100)
            for _, acc_name, pname in self.affected_accounts:
                item = QListWidgetItem(f"• Tài khoản '{acc_name}' (Hồ sơ: {pname})")
                list_impact.addItem(item)
            c_layout.addWidget(list_impact)

        else:
            lbl_no_impact = QLabel(
                "Kịch bản này hiện chưa được liên kết với hồ sơ hay tài khoản nào. "
                "Có thể xóa an toàn mà không ảnh hưởng đến lịch chạy hiện tại."
            )
            lbl_no_impact.setStyleSheet("font-size: 12.5px; color: #94a3b8;")
            lbl_no_impact.setWordWrap(True)
            c_layout.addWidget(lbl_no_impact)

        layout.addWidget(card)

        # Buttons Row
        btn_layout = QHBoxLayout()
        btn_layout.setContentsMargins(0, 10, 0, 0)
        btn_layout.setSpacing(10)
        btn_layout.addStretch()

        btn_cancel = QPushButton("Hủy bỏ")
        btn_cancel.setMinimumHeight(36)
        btn_cancel.setFixedWidth(100)
        btn_cancel.clicked.connect(self.reject)
        btn_layout.addWidget(btn_cancel)

        btn_delete = QPushButton("🗑 Xóa Kịch bản")
        btn_delete.setMinimumHeight(36)
        btn_delete.setFixedWidth(130)
        btn_delete.setProperty("class", "btn-danger")
        btn_delete.setStyleSheet(
            "background-color: #ef4444; color: white; font-weight: 700; border-radius: 6px;"
        )
        btn_delete.clicked.connect(self._on_confirm_delete)
        btn_layout.addWidget(btn_delete)

        layout.addLayout(btn_layout)

    def _on_confirm_delete(self):
        try:
            success = self.script_service.delete_script(self.script.id)
            if success:
                self.was_deleted = True
                self.accept()
            else:
                QMessageBox.warning(self, "Lỗi", "Không tìm thấy kịch bản để xóa.")
        except Exception as e:
            logger.error("Failed to delete script %s: %s", self.script.id, e)
            QMessageBox.critical(self, "Lỗi xóa kịch bản", f"Không thể xóa kịch bản:\n{e}")
