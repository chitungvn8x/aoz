"""
Overview View: Fast operational dashboard.
Displays metrics, profile status table, quick start/stop controls.
"""

from typing import Optional, Callable
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QTableWidget, QTableWidgetItem, QHeaderView,
    QFrame
)
from PyQt6.QtCore import Qt, pyqtSignal
from aoz_desktop.core.localization import tr
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService


class MetricCard(QFrame):
    """Compact metric summary card."""

    def __init__(self, value: str, label: str, val_color: str = "#ffffff"):
        super().__init__()
        self.setProperty("class", "card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(4)

        self.val_lbl = QLabel(value)
        self.val_lbl.setStyleSheet(f"font-size: 22px; font-weight: 800; color: {val_color};")
        layout.addWidget(self.val_lbl)

        self.desc_lbl = QLabel(label)
        self.desc_lbl.setStyleSheet("font-size: 10px; color: #8e9bb5; text-transform: uppercase; font-weight: 600;")
        layout.addWidget(self.desc_lbl)

    def set_value(self, val: str):
        self.val_lbl.setText(val)


class OverviewView(QWidget):
    """Overview dashboard view."""

    open_profile_config_requested = pyqtSignal(str)  # profile_id
    run_profile_requested = pyqtSignal(str)          # profile_id
    stop_profile_requested = pyqtSignal(str)         # profile_id

    def __init__(self, profile_service: ProfileService, script_service: ScriptService, parent=None):
        super().__init__(parent)
        self.profile_service = profile_service
        self.script_service = script_service

        self.setup_ui()
        self.refresh_data()

    def setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 20, 20, 20)
        main_layout.setSpacing(16)

        # 1. Metrics Row
        metrics_layout = QHBoxLayout()
        metrics_layout.setSpacing(12)

        self.card_total = MetricCard("0", tr("metric_profiles"))
        self.card_ready = MetricCard("0", tr("metric_ready"), val_color="#10b981")
        self.card_running = MetricCard("0", tr("metric_running"), val_color="#3b82f6")
        self.card_blocked = MetricCard("0", tr("metric_blocked"), val_color="#ef4444")

        metrics_layout.addWidget(self.card_total)
        metrics_layout.addWidget(self.card_ready)
        metrics_layout.addWidget(self.card_running)
        metrics_layout.addWidget(self.card_blocked)
        main_layout.addLayout(metrics_layout)

        # 2. Table Card & Toolbar
        table_card = QFrame()
        table_card.setProperty("class", "card")
        table_layout = QVBoxLayout(table_card)
        table_layout.setContentsMargins(0, 0, 0, 0)
        table_layout.setSpacing(0)

        # Toolbar
        toolbar = QWidget()
        toolbar.setStyleSheet("background-color: #161f2e; border-bottom: 1px solid #253347;")
        tb_layout = QHBoxLayout(toolbar)
        tb_layout.setContentsMargins(14, 10, 14, 10)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(tr("search_profiles"))
        self.search_input.setFixedWidth(280)
        self.search_input.textChanged.connect(self.filter_table)
        tb_layout.addWidget(self.search_input)

        tb_layout.addStretch()

        self.btn_refresh = QPushButton("⟳ Làm mới")
        self.btn_refresh.clicked.connect(self.refresh_data)
        tb_layout.addWidget(self.btn_refresh)

        table_layout.addWidget(toolbar)

        # Profiles Table
        self.table = QTableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels([
            tr("col_profile"),
            tr("col_device"),
            tr("col_account"),
            tr("col_status"),
            tr("col_queue"),
            tr("col_actions")
        ])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(5, 120)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setShowGrid(False)

        table_layout.addWidget(self.table)
        main_layout.addWidget(table_card)

    def refresh_data(self):
        """Fetch profiles and populate overview dashboard."""
        profiles = self.profile_service.list_profiles()

        # Update metrics
        total = len(profiles)
        ready = sum(1 for p in profiles if p.status in ("READY", "IDLE"))
        running = sum(1 for p in profiles if p.status == "RUNNING")
        blocked = sum(1 for p in profiles if p.status == "BLOCKED")

        self.card_total.set_value(str(total))
        self.card_ready.set_value(str(ready))
        self.card_running.set_value(str(running))
        self.card_blocked.set_value(str(blocked))

        # Populate table
        self.table.setRowCount(len(profiles))
        for row, p in enumerate(profiles):
            accounts = self.profile_service.list_accounts_for_profile(p.id)
            active_acc = next((a.account_name for a in accounts if a.is_active), (accounts[0].account_name if accounts else "Chưa gán"))

            # 1. Profile Name
            item_p = QTableWidgetItem(f"{p.name}\n({p.device_id})")
            item_p.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            self.table.setItem(row, 0, item_p)

            # 2. Device Type
            res_val = str(p.resolution)
            if 'x' in res_val.lower():
                parts = res_val.lower().split('x')
                res_display = f"{parts[0].strip()} × {parts[1].strip()}"
            else:
                res_display = res_val
            dev_badge = f"[{p.device_type}] {res_display}"
            item_d = QTableWidgetItem(dev_badge)
            item_d.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            self.table.setItem(row, 1, item_d)

            # 3. Active Account
            item_a = QTableWidgetItem(active_acc)
            item_a.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            self.table.setItem(row, 2, item_a)

            # 4. Status Badge
            item_s = QTableWidgetItem(p.status)
            item_s.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if p.status == "RUNNING":
                item_s.setForeground(Qt.GlobalColor.green)
            elif p.status == "BLOCKED":
                item_s.setForeground(Qt.GlobalColor.red)
            else:
                item_s.setForeground(Qt.GlobalColor.lightGray)
            self.table.setItem(row, 3, item_s)

            # 5. Queue summary
            item_q = QTableWidgetItem(f"{len(self.script_service.list_scripts())} kịch bản khả dụng")
            item_q.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            self.table.setItem(row, 4, item_q)

            # 6. Action buttons (Run/Stop, Config ⚙)
            action_widget = QWidget()
            act_layout = QHBoxLayout(action_widget)
            act_layout.setContentsMargins(4, 4, 4, 4)
            act_layout.setSpacing(6)

            btn_toggle = QPushButton("■" if p.status == "RUNNING" else "▶")
            if p.status == "RUNNING":
                btn_toggle.setProperty("class", "btn-danger")
                btn_toggle.clicked.connect(lambda _, pid=p.id: self.stop_profile_requested.emit(pid))
            else:
                btn_toggle.setProperty("class", "btn-primary")
                btn_toggle.clicked.connect(lambda _, pid=p.id: self.run_profile_requested.emit(pid))
            btn_toggle.setFixedSize(30, 28)
            act_layout.addWidget(btn_toggle)

            btn_cfg = QPushButton("⚙")
            btn_cfg.setFixedSize(30, 28)
            btn_cfg.clicked.connect(lambda _, pid=p.id: self.open_profile_config_requested.emit(pid))
            act_layout.addWidget(btn_cfg)

            self.table.setCellWidget(row, 5, action_widget)

    def filter_table(self, query: str):
        query = query.strip().lower()
        for row in range(self.table.rowCount()):
            match = False
            for col in range(3):
                item = self.table.item(row, col)
                if item and query in item.text().lower():
                    match = True
                    break
            self.table.setRowHidden(row, not match)
