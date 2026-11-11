"""
Apply Script Dialog: Apply a saved script to chosen Profiles and Farm Accounts.
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional, Set
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTreeWidget, QTreeWidgetItem, QFrame, QMessageBox
)
from PyQt6.QtCore import Qt

from aoz_desktop.core.models import SavedScript
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.services.profile_service import ProfileService

logger = logging.getLogger(__name__)


class ApplyScriptDialog(QDialog):
    """Dialog to apply a script across multiple profiles and accounts."""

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
        self.applied_count = 0

        self.setWindowTitle("Áp dụng Kịch bản")
        self.setMinimumSize(520, 460)
        self.resize(560, 500)
        self.setup_ui()
        self._load_targets()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(14)

        lbl_head = QLabel(f"Áp dụng Kịch bản: <b>{self.script.name}</b>")
        lbl_head.setStyleSheet("font-size: 15px; font-weight: 700; color: #f8fafc;")
        layout.addWidget(lbl_head)

        lbl_sub = QLabel("Chọn các Profile và Tài khoản Farm mục tiêu để kích hoạt kịch bản này:")
        lbl_sub.setStyleSheet("font-size: 12px; color: #94a3b8;")
        layout.addWidget(lbl_sub)

        # Tree View for Profile -> Accounts
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Mục tiêu áp dụng", "Loại thiết bị"])
        self.tree.setStyleSheet(
            "background-color: #0f172a; border: 1px solid #334155; border-radius: 6px; font-size: 12.5px;"
        )
        self.tree.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self.tree)

        # Quick select buttons
        btn_row = QHBoxLayout()
        btn_sel_all = QPushButton("Chọn tất cả")
        btn_sel_all.setFixedHeight(28)
        btn_sel_all.clicked.connect(self._select_all)
        btn_row.addWidget(btn_sel_all)

        btn_desel_all = QPushButton("Bỏ chọn")
        btn_desel_all.setFixedHeight(28)
        btn_desel_all.clicked.connect(self._deselect_all)
        btn_row.addWidget(btn_desel_all)
        btn_row.addStretch()

        self.lbl_selected_stat = QLabel("Đã chọn: 0 tài khoản")
        self.lbl_selected_stat.setStyleSheet("font-size: 11.5px; color: #94a3b8;")
        btn_row.addWidget(self.lbl_selected_stat)
        layout.addLayout(btn_row)

        # Bottom buttons
        footer_layout = QHBoxLayout()
        footer_layout.setContentsMargins(0, 10, 0, 0)
        footer_layout.addStretch()

        btn_cancel = QPushButton("Hủy bỏ")
        btn_cancel.setMinimumHeight(36)
        btn_cancel.setFixedWidth(100)
        btn_cancel.clicked.connect(self.reject)
        footer_layout.addWidget(btn_cancel)

        self.btn_apply = QPushButton("Áp dụng ngay")
        self.btn_apply.setMinimumHeight(36)
        self.btn_apply.setFixedWidth(130)
        self.btn_apply.setProperty("class", "btn-primary")
        self.btn_apply.clicked.connect(self._on_apply)
        footer_layout.addWidget(self.btn_apply)

        layout.addLayout(footer_layout)

    def _load_targets(self):
        self.tree.clear()
        profiles = self.profile_service.list_profiles()

        for p in profiles:
            p_item = QTreeWidgetItem(self.tree)
            p_item.setText(0, f"Hồ sơ: {p.name}")
            p_item.setText(1, p.device_type)
            p_item.setFlags(p_item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
            p_item.setCheckState(0, Qt.CheckState.Unchecked)
            p_item.setData(0, Qt.ItemDataRole.UserRole, ("profile", p.id))

            accounts = self.profile_service.list_accounts_for_profile(p.id)
            for acc in accounts:
                a_item = QTreeWidgetItem(p_item)
                a_item.setText(0, f"Tài khoản: {acc.account_name} ({acc.username})")
                a_item.setText(1, "")
                a_item.setFlags(a_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)

                # Check if already enabled
                ovr = self.script_service.get_account_override(acc.id, self.script.id)
                is_active = ovr.enabled if ovr else False
                a_item.setCheckState(0, Qt.CheckState.Checked if is_active else Qt.CheckState.Unchecked)
                a_item.setData(0, Qt.ItemDataRole.UserRole, ("account", acc.id, p.id))

        self.tree.expandAll()
        self._update_stat()

    def _on_item_changed(self, item: QTreeWidgetItem, column: int):
        self._update_stat()

    def _update_stat(self):
        selected_accounts = self._get_selected_account_ids()
        self.lbl_selected_stat.setText(f"Đã chọn: {len(selected_accounts)} tài khoản")

    def _get_selected_account_ids(self) -> List[str]:
        selected: List[str] = []
        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()):
            p_item = root.child(i)
            for j in range(p_item.childCount()):
                a_item = p_item.child(j)
                if a_item.checkState(0) == Qt.CheckState.Checked:
                    data = a_item.data(0, Qt.ItemDataRole.UserRole)
                    if data and data[0] == "account":
                        selected.append(data[1])
        return selected

    def _select_all(self):
        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()):
            root.child(i).setCheckState(0, Qt.CheckState.Checked)

    def _deselect_all(self):
        root = self.tree.invisibleRootItem()
        for i in range(root.childCount()):
            root.child(i).setCheckState(0, Qt.CheckState.Unchecked)

    def _on_apply(self):
        selected_account_ids = set(self._get_selected_account_ids())
        root = self.tree.invisibleRootItem()

        applied = 0
        for i in range(root.childCount()):
            p_item = root.child(i)
            for j in range(p_item.childCount()):
                a_item = p_item.child(j)
                data = a_item.data(0, Qt.ItemDataRole.UserRole)
                if data and data[0] == "account":
                    acc_id = data[1]
                    should_enable = acc_id in selected_account_ids
                    self.script_service.set_account_script_toggle(
                        account_id=acc_id,
                        script_id=self.script.id,
                        enabled=should_enable
                    )
                    if should_enable:
                        applied += 1

        self.applied_count = applied
        QMessageBox.information(
            self,
            "Thành công",
            f"Đã áp dụng kịch bản '{self.script.name}' cho {applied} tài khoản."
        )
        self.accept()
