"""
Duplicate Script Dialog: Compact, schema-driven script cloning modal.

Features:
- New script name input (defaults to '{source_name} (Bản sao)')
- Compact 48px horizontal task rows: [✓ Checkbox] [⋮⋮ Drag Handle] [Task Name] [Category Tag]
- No red-X delete buttons (exclusion handled cleanly via checkbox selection)
- Catalog search and inline addition of remaining available tasks
- Shared reusable ScheduleEditor with 3 modes (Interval, Gather, Cron)
- Draft exclusion: unchecked tasks are excluded from the newly cloned script
- Sticky footer: [Hủy] and [Tạo bản sao]
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QListWidget, QListWidgetItem, QFrame, QScrollArea,
    QCheckBox, QComboBox, QMessageBox, QDialogButtonBox, QSizePolicy
)
from PyQt6.QtCore import Qt, pyqtSignal

from aoz_desktop.core.models import SavedScript, ScriptTaskItem
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.ui.widgets.schedule_editor import ScheduleEditor

logger = logging.getLogger(__name__)


class CompactTaskRowWidget(QFrame):
    """Compact horizontal task row (48px fixed height) for task selection & ordering."""

    toggled = pyqtSignal(bool)

    def __init__(
        self,
        task_key: str,
        name: str,
        category: str,
        checked: bool = True,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.task_key = task_key
        self.setFixedHeight(48)
        self.setProperty("class", "card-elevated")
        self.setStyleSheet(
            "background-color: #1e293b; border: 1px solid #334155; border-radius: 6px; padding: 0 10px;"
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 0, 8, 0)
        layout.setSpacing(10)

        # Checkbox
        self.chk = QCheckBox()
        self.chk.setChecked(checked)
        self.chk.toggled.connect(self.toggled.emit)
        layout.addWidget(self.chk)

        # Drag handle icon
        lbl_drag = QLabel("⋮⋮")
        lbl_drag.setStyleSheet("color: #64748b; font-size: 14px; font-weight: bold;")
        lbl_drag.setFixedWidth(16)
        layout.addWidget(lbl_drag)

        # Task Name
        self.lbl_name = QLabel(name)
        self.lbl_name.setStyleSheet("font-size: 13px; font-weight: 600; color: #f8fafc;")
        layout.addWidget(self.lbl_name)

        layout.addStretch()

        # Category tag
        lbl_cat = QLabel(category.upper() if category else "CHUNG")
        lbl_cat.setStyleSheet(
            "font-size: 10px; font-weight: 700; color: #94a3b8; background-color: #0f172a; "
            "padding: 2px 8px; border-radius: 4px; border: 1px solid #334155;"
        )
        layout.addWidget(lbl_cat)

    def is_task_checked(self) -> bool:
        return self.chk.isChecked()

    def set_task_checked(self, checked: bool):
        self.chk.setChecked(checked)


class DuplicateScriptDialog(QDialog):
    """Compact, professional duplicate script dialog."""

    script_duplicated = pyqtSignal(SavedScript)

    def __init__(
        self,
        source_script: SavedScript,
        script_service: ScriptService,
        registry: Optional[TaskRegistry] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.source_script = source_script
        self.script_service = script_service
        self.registry = registry or TaskRegistry()
        self.result_script: Optional[SavedScript] = None

        # Internal list of task items being configured: list of (task_key, config, is_checked)
        self.task_entries: List[Dict[str, Any]] = []
        for t in self.source_script.tasks:
            self.task_entries.append({
                "task_key": t.task_key,
                "config": dict(t.config),
                "checked": t.enabled,
            })

        self.setWindowTitle("Sao chép Kịch bản")
        self.setMinimumSize(680, 640)
        self.resize(720, 700)
        self.setup_ui()

    def setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 20, 20, 20)
        main_layout.setSpacing(14)

        # Header Title
        lbl_head = QLabel("Sao chép Kịch bản")
        lbl_head.setStyleSheet("font-size: 16px; font-weight: 700; color: #f8fafc;")
        main_layout.addWidget(lbl_head)

        lbl_sub = QLabel(f"Tạo bản sao từ '{self.source_script.name}' với danh sách tác vụ và lịch trình tùy biến.")
        lbl_sub.setStyleSheet("font-size: 12px; color: #94a3b8;")
        main_layout.addWidget(lbl_sub)

        # Scrollable Form Content
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("background: transparent;")

        content_widget = QWidget()
        self.content_layout = QVBoxLayout(content_widget)
        self.content_layout.setContentsMargins(0, 0, 8, 0)
        self.content_layout.setSpacing(16)

        # 1. Script Name Input
        name_card = QFrame()
        name_card.setProperty("class", "card")
        name_card.setStyleSheet("background-color: #0f172a; border: 1px solid #334155; border-radius: 8px; padding: 12px;")
        l_name = QVBoxLayout(name_card)
        l_name.setSpacing(6)

        lbl_name_tag = QLabel("TÊN KỊCH BẢN MỚI:")
        lbl_name_tag.setStyleSheet("font-size: 11px; font-weight: 700; color: #cbd5e1;")
        l_name.addWidget(lbl_name_tag)

        self.name_input = QLineEdit()
        self.name_input.setMinimumHeight(36)
        self.name_input.setText(f"{self.source_script.name} (Bản sao)")
        self.name_input.setStyleSheet("font-size: 13px; padding: 0 10px;")
        l_name.addWidget(self.name_input)

        self.content_layout.addWidget(name_card)

        # 2. Task Sequence & Selection Card
        tasks_card = QFrame()
        tasks_card.setProperty("class", "card")
        tasks_card.setStyleSheet("background-color: #0f172a; border: 1px solid #334155; border-radius: 8px; padding: 12px;")
        l_tasks = QVBoxLayout(tasks_card)
        l_tasks.setSpacing(10)

        # Task header + Select all / Deselect all
        th_layout = QHBoxLayout()
        lbl_tasks_tag = QLabel("DANH SÁCH TÁC VỤ (CHỌN ĐỂ SAO CHÉP):")
        lbl_tasks_tag.setStyleSheet("font-size: 11px; font-weight: 700; color: #cbd5e1;")
        th_layout.addWidget(lbl_tasks_tag)
        th_layout.addStretch()

        btn_select_all = QPushButton("Chọn tất cả")
        btn_select_all.setFixedHeight(26)
        btn_select_all.setStyleSheet("font-size: 11px; padding: 2px 8px;")
        btn_select_all.clicked.connect(self._select_all_tasks)
        th_layout.addWidget(btn_select_all)

        btn_deselect_all = QPushButton("Bỏ chọn tất cả")
        btn_deselect_all.setFixedHeight(26)
        btn_deselect_all.setStyleSheet("font-size: 11px; padding: 2px 8px;")
        btn_deselect_all.clicked.connect(self._deselect_all_tasks)
        th_layout.addWidget(btn_deselect_all)

        l_tasks.addLayout(th_layout)

        # Search & Add Task from Catalog Row
        add_row = QHBoxLayout()
        add_row.setSpacing(8)

        self.catalog_combo = QComboBox()
        self.catalog_combo.setMinimumHeight(34)
        self.catalog_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._populate_catalog_combo()
        add_row.addWidget(self.catalog_combo)

        btn_add_task = QPushButton("＋ Thêm tác vụ")
        btn_add_task.setMinimumHeight(34)
        btn_add_task.setProperty("class", "btn-secondary")
        btn_add_task.clicked.connect(self._on_add_task_from_catalog)
        add_row.addWidget(btn_add_task)

        l_tasks.addLayout(add_row)

        # List of Compact Task Rows
        self.task_list_widget = QListWidget()
        self.task_list_widget.setDragDropMode(QListWidget.DragDropMode.InternalMove)
        self.task_list_widget.setStyleSheet(
            "background: transparent; border: 1px solid #1e293b; border-radius: 6px;"
        )
        self.task_list_widget.setMinimumHeight(180)
        self.task_list_widget.setMaximumHeight(260)
        l_tasks.addWidget(self.task_list_widget)

        self._refresh_task_list_ui()

        # Reorder Buttons
        reorder_row = QHBoxLayout()
        btn_up = QPushButton("▲ Di chuyển lên")
        btn_up.setFixedHeight(28)
        btn_up.clicked.connect(self._move_task_up)
        reorder_row.addWidget(btn_up)

        btn_down = QPushButton("▼ Di chuyển xuống")
        btn_down.setFixedHeight(28)
        btn_down.clicked.connect(self._move_task_down)
        reorder_row.addWidget(btn_down)
        reorder_row.addStretch()

        self.lbl_task_summary = QLabel("")
        self.lbl_task_summary.setStyleSheet("font-size: 11px; color: #94a3b8;")
        reorder_row.addWidget(self.lbl_task_summary)

        l_tasks.addLayout(reorder_row)
        self.content_layout.addWidget(tasks_card)

        # 3. Schedule Card
        sched_card = QFrame()
        sched_card.setProperty("class", "card")
        sched_card.setStyleSheet("background-color: #0f172a; border: 1px solid #334155; border-radius: 8px; padding: 12px;")
        l_sched = QVBoxLayout(sched_card)
        l_sched.setSpacing(8)

        lbl_sched_tag = QLabel("CẤU HÌNH LỊCH TRÌNH CHUẨN:")
        lbl_sched_tag.setStyleSheet("font-size: 11px; font-weight: 700; color: #cbd5e1;")
        l_sched.addWidget(lbl_sched_tag)

        has_gather = any(t.get("task_key") in ("gather_task", "GatherResources") for t in self.task_entries)
        initial_sched = dict(self.source_script.schedule_config or {})
        mode = initial_sched.get("mode") or ("GATHER" if self.source_script.schedule_mode == "GATHER" else "INTERVAL")
        initial_sched["mode"] = mode

        self.schedule_editor = ScheduleEditor(
            initial_schedule=initial_sched,
            has_gather_task=has_gather,
            parent=self
        )
        l_sched.addWidget(self.schedule_editor)
        self.content_layout.addWidget(sched_card)

        scroll.setWidget(content_widget)
        main_layout.addWidget(scroll)

        # Sticky Footer
        footer_line = QFrame()
        footer_line.setFrameShape(QFrame.Shape.HLine)
        footer_line.setStyleSheet("color: #334155;")
        main_layout.addWidget(footer_line)

        footer_layout = QHBoxLayout()
        footer_layout.setContentsMargins(0, 4, 0, 0)
        footer_layout.setSpacing(12)

        footer_layout.addStretch()

        btn_cancel = QPushButton("Hủy bỏ")
        btn_cancel.setMinimumHeight(38)
        btn_cancel.setFixedWidth(110)
        btn_cancel.clicked.connect(self.reject)
        footer_layout.addWidget(btn_cancel)

        self.btn_confirm = QPushButton("Tạo bản sao")
        self.btn_confirm.setMinimumHeight(38)
        self.btn_confirm.setFixedWidth(140)
        self.btn_confirm.setProperty("class", "btn-primary")
        self.btn_confirm.clicked.connect(self._on_confirm_duplicate)
        footer_layout.addWidget(self.btn_confirm)

        main_layout.addLayout(footer_layout)
        self._update_task_summary()

    def _populate_catalog_combo(self):
        self.catalog_combo.clear()
        available_tasks = self.registry.get_available_tasks()
        existing_keys = {e["task_key"] for e in self.task_entries}

        for meta in available_tasks:
            if not meta.is_available:
                continue
            is_present = meta.key in existing_keys
            tag = " (Đã có)" if is_present else ""
            self.catalog_combo.addItem(f"{meta.name_vi} ({meta.name_en}){tag}", meta.key)

    def _refresh_task_list_ui(self):
        self.task_list_widget.clear()
        for idx, entry in enumerate(self.task_entries):
            task_key = entry["task_key"]
            meta = self.registry.get_task_metadata(task_key)
            name = f"{idx + 1}. {meta.name_vi if meta else task_key}"
            cat = meta.category if meta else "TASK"

            row_widget = CompactTaskRowWidget(
                task_key=task_key,
                name=name,
                category=cat,
                checked=entry["checked"]
            )
            # Bind check event
            row_widget.toggled.connect(lambda chk, e=entry: self._on_entry_toggled(e, chk))

            item = QListWidgetItem()
            item.setSizeHint(row_widget.sizeHint())
            self.task_list_widget.addItem(item)
            self.task_list_widget.setItemWidget(item, row_widget)

    def _on_entry_toggled(self, entry: Dict[str, Any], checked: bool):
        entry["checked"] = checked
        self._update_task_summary()
        self._update_gather_eligibility()

    def _update_gather_eligibility(self):
        has_active_gather = any(
            e["task_key"] in ("gather_task", "GatherResources") and e["checked"]
            for e in self.task_entries
        )
        self.schedule_editor.set_has_gather(has_active_gather)

    def _update_task_summary(self):
        total = len(self.task_entries)
        active = sum(1 for e in self.task_entries if e["checked"])
        self.lbl_task_summary.setText(f"Đã chọn {active}/{total} tác vụ cho kịch bản mới")

    def _select_all_tasks(self):
        for e in self.task_entries:
            e["checked"] = True
        self._refresh_task_list_ui()
        self._update_task_summary()
        self._update_gather_eligibility()

    def _deselect_all_tasks(self):
        for e in self.task_entries:
            e["checked"] = False
        self._refresh_task_list_ui()
        self._update_task_summary()
        self._update_gather_eligibility()

    def _on_add_task_from_catalog(self):
        task_key = self.catalog_combo.currentData()
        if not task_key:
            return
        default_cfg = self.registry.get_default_config(task_key)
        self.task_entries.append({
            "task_key": task_key,
            "config": default_cfg,
            "checked": True,
        })
        self._refresh_task_list_ui()
        self._populate_catalog_combo()
        self._update_task_summary()
        self._update_gather_eligibility()

    def _move_task_up(self):
        row = self.task_list_widget.currentRow()
        if row <= 0:
            return
        self.task_entries[row - 1], self.task_entries[row] = (
            self.task_entries[row],
            self.task_entries[row - 1],
        )
        self._refresh_task_list_ui()
        self.task_list_widget.setCurrentRow(row - 1)

    def _move_task_down(self):
        row = self.task_list_widget.currentRow()
        if row < 0 or row >= len(self.task_entries) - 1:
            return
        self.task_entries[row], self.task_entries[row + 1] = (
            self.task_entries[row + 1],
            self.task_entries[row],
        )
        self._refresh_task_list_ui()
        self.task_list_widget.setCurrentRow(row + 1)

    def _on_confirm_duplicate(self):
        new_name = self.name_input.text().strip()
        if not new_name:
            QMessageBox.warning(self, "Thiếu thông tin", "Vui lòng nhập tên cho kịch bản mới.")
            return

        is_valid, err_msg = self.schedule_editor.validate()
        if not is_valid:
            QMessageBox.warning(self, "Lịch trình không hợp lệ", err_msg)
            return

        sched_data = self.schedule_editor.get_schedule()
        editor_mode = sched_data.get("mode", "INTERVAL")
        sched_mode = "GATHER" if editor_mode == "GATHER" else "USER"
        sched_config = dict(sched_data)

        # Filter only checked tasks (draft exclusion)
        final_tasks: List[ScriptTaskItem] = []
        for e in self.task_entries:
            if e["checked"]:
                final_tasks.append(
                    ScriptTaskItem(
                        task_key=e["task_key"],
                        enabled=True,
                        config=e["config"]
                    )
                )

        if not final_tasks:
            QMessageBox.warning(
                self,
                "Chưa chọn tác vụ",
                "Kịch bản phải có ít nhất một tác vụ được chọn."
            )
            return

        try:
            new_script = self.script_service.create_script(
                name=new_name,
                schedule_mode=sched_mode,
                schedule_config=sched_config,
                tasks=final_tasks
            )
            self.result_script = new_script
            self.script_duplicated.emit(new_script)
            self.accept()
        except Exception as e:
            logger.error("Failed to duplicate script: %s", e)
            QMessageBox.critical(self, "Lỗi sao chép", f"Không thể tạo kịch bản mới:\n{e}")
