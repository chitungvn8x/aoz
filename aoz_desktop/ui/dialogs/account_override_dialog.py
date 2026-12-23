"""
Account Override Dialog: 3-column modal for account-level script & task override customization.

Col 1: Farm Accounts in Profile
Col 2: Assigned Scripts & Tasks with On/Off toggles
Col 3: Contextual Editor:
       - When a Script is selected: ScheduleEditor for account-specific scheduling
       - When a Task is selected: Schema-driven TaskConfigRenderer with live inheritance indicator
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QListWidget, QListWidgetItem, QFrame, QScrollArea, QMessageBox,
    QCheckBox, QSizePolicy
)
from PyQt6.QtCore import Qt

from aoz_desktop.core.localization import tr
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.ui.widgets.task_config_renderer import TaskConfigRenderer
from aoz_desktop.ui.widgets.schedule_editor import ScheduleEditor

logger = logging.getLogger(__name__)


class AccountOverrideDialog(QDialog):
    """Account-level script & task configuration override modal."""

    def __init__(
        self,
        profile_id: str,
        profile_service: ProfileService,
        script_service: ScriptService,
        registry: Optional[TaskRegistry] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.profile_id = profile_id
        self.profile_service = profile_service
        self.script_service = script_service
        self.registry = registry or TaskRegistry()

        self.selected_account_id: Optional[str] = None
        self.selected_script_id: Optional[str] = None
        self.selected_task_key: Optional[str] = None

        self.task_renderer: Optional[TaskConfigRenderer] = None
        self.schedule_editor: Optional[ScheduleEditor] = None

        self.setWindowTitle("Tùy biến Kịch bản & Tác vụ theo Tài khoản")
        self.setMinimumSize(980, 640)
        self.resize(1020, 680)
        self.setup_ui()
        self.load_accounts()

    def setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(12)

        # Header
        head_box = QHBoxLayout()
        profile = self.profile_service.get_profile(self.profile_id)
        pname = profile.name if profile else self.profile_id
        lbl_head = QLabel(f"<b>{pname}</b> · Tùy biến Kịch bản & Tác vụ theo Tài khoản")
        lbl_head.setStyleSheet("font-size: 15px; font-weight: 700; color: #f8fafc;")
        head_box.addWidget(lbl_head)
        head_box.addStretch()

        btn_close = QPushButton("✕")
        btn_close.setFixedSize(28, 28)
        btn_close.setStyleSheet("font-size: 12px; font-weight: bold;")
        btn_close.clicked.connect(self.close)
        head_box.addWidget(btn_close)
        main_layout.addLayout(head_box)

        # 3-Column Body Frame
        body_frame = QFrame()
        body_frame.setProperty("class", "card")
        body_frame.setStyleSheet(
            "background-color: #161f2e; border: 1px solid #253347; border-radius: 8px;"
        )
        body_layout = QHBoxLayout(body_frame)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        # --- Col 1: Accounts ---
        col1 = QFrame()
        col1.setFixedWidth(230)
        col1.setStyleSheet("border-right: 1px solid #253347; padding: 4px;")
        c1_layout = QVBoxLayout(col1)
        c1_layout.setContentsMargins(12, 12, 12, 12)
        c1_layout.setSpacing(8)

        lbl_c1 = QLabel("TÀI KHOẢN FARM")
        lbl_c1.setStyleSheet("font-size: 11px; font-weight: 700; color: #94a3b8; letter-spacing: 0.5px;")
        c1_layout.addWidget(lbl_c1)

        self.account_list = QListWidget()
        self.account_list.setStyleSheet("background: transparent; border: none; font-size: 12.5px;")
        self.account_list.currentRowChanged.connect(self.on_account_selected)
        c1_layout.addWidget(self.account_list)

        body_layout.addWidget(col1)

        # --- Col 2: Assigned Scripts & Tasks ---
        col2 = QFrame()
        col2.setFixedWidth(340)
        col2.setStyleSheet("border-right: 1px solid #253347; padding: 4px;")
        c2_layout = QVBoxLayout(col2)
        c2_layout.setContentsMargins(12, 12, 12, 12)
        c2_layout.setSpacing(8)

        lbl_c2 = QLabel("KỊCH BẢN & TÁC VỤ ÁP DỤNG")
        lbl_c2.setStyleSheet("font-size: 11px; font-weight: 700; color: #8e9bb5; letter-spacing: 0.5px;")
        c2_layout.addWidget(lbl_c2)

        self.script_queue_list = QListWidget()
        self.script_queue_list.setStyleSheet("background: transparent; border: none; font-size: 12.5px;")
        self.script_queue_list.currentRowChanged.connect(self.on_queue_item_selected)
        c2_layout.addWidget(self.script_queue_list)

        body_layout.addWidget(col2)

        # --- Col 3: Contextual Editor ---
        col3 = QFrame()
        col3.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        c3_layout = QVBoxLayout(col3)
        c3_layout.setContentsMargins(16, 16, 16, 16)
        c3_layout.setSpacing(12)

        self.lbl_c3 = QLabel("TÙY CHỈNH THÔNG SỐ")
        self.lbl_c3.setStyleSheet("font-size: 12px; font-weight: 700; color: #8e9bb5; letter-spacing: 0.5px;")
        c3_layout.addWidget(self.lbl_c3)

        self.alert_status = QLabel("Chọn một Kịch bản hoặc Tác vụ ở cột giữa để tùy biến.")
        self.alert_status.setWordWrap(True)
        self.alert_status.setStyleSheet(
            "font-size: 11.5px; color: #fde68a; background: rgba(245, 158, 11, 0.1); "
            "padding: 8px 12px; border-left: 3px solid #f59e0b; border-radius: 4px;"
        )
        c3_layout.addWidget(self.alert_status)

        # Scroll area for form
        self.editor_scroll = QScrollArea()
        self.editor_scroll.setWidgetResizable(True)
        self.editor_scroll.setStyleSheet("background: transparent; border: none;")
        self.editor_container = QWidget()
        self.editor_container_layout = QVBoxLayout(self.editor_container)
        self.editor_container_layout.setContentsMargins(0, 0, 0, 0)
        self.editor_container_layout.setSpacing(8)
        self.editor_scroll.setWidget(self.editor_container)
        c3_layout.addWidget(self.editor_scroll)

        # Bottom Action Buttons
        self.btn_box = QHBoxLayout()
        self.btn_reset_default = QPushButton("Khôi phục kế thừa Profile/Kịch bản")
        self.btn_reset_default.setFixedHeight(34)
        self.btn_reset_default.clicked.connect(self.on_reset_default)
        self.btn_box.addWidget(self.btn_reset_default)

        self.btn_box.addStretch()

        self.btn_save_override = QPushButton("Lưu tùy chỉnh tài khoản")
        self.btn_save_override.setFixedHeight(34)
        self.btn_save_override.setProperty("class", "btn-primary")
        self.btn_save_override.clicked.connect(self.on_save_override)
        self.btn_box.addWidget(self.btn_save_override)
        c3_layout.addLayout(self.btn_box)

        body_layout.addWidget(col3)
        main_layout.addWidget(body_frame)

    def load_accounts(self):
        self.account_list.clear()
        accounts = self.profile_service.list_accounts_for_profile(self.profile_id)
        for acc in accounts:
            item = QListWidgetItem(f"👤 {acc.account_name}\n({acc.username})")
            item.setData(Qt.ItemDataRole.UserRole, acc.id)
            self.account_list.addItem(item)

        if accounts:
            self.account_list.setCurrentRow(0)

    def on_account_selected(self, row: int):
        item = self.account_list.item(row)
        if not item:
            return
        self.selected_account_id = item.data(Qt.ItemDataRole.UserRole)
        self.load_scripts_for_account()

    def load_scripts_for_account(self):
        self.script_queue_list.clear()
        if not self.selected_account_id:
            return

        prof_overrides = self.profile_service.storage.list_profile_overrides(profile_id=self.profile_id)
        prof_script_ids = {o.script_id: o for o in prof_overrides}

        acc_overrides = self.profile_service.storage.list_overrides(account_id=self.selected_account_id)
        acc_override_map = {o.script_id: o for o in acc_overrides}

        all_script_ids = list(prof_script_ids.keys())
        for sid in acc_override_map.keys():
            if sid not in prof_script_ids:
                all_script_ids.append(sid)

        if not all_script_ids:
            all_script_ids = [s.id for s in self.script_service.list_scripts()]

        for sid in all_script_ids:
            s = self.script_service.get_script(sid)
            if not s:
                continue

            override = acc_override_map.get(sid)
            is_inherited = (sid in prof_script_ids)
            source_badge = "[Kế thừa Profile]" if is_inherited else "[Riêng tài khoản]"

            if override is not None and getattr(override, "enabled", None) is not None:
                is_enabled = override.enabled
            elif is_inherited:
                is_enabled = prof_script_ids[sid].enabled
            else:
                is_enabled = True

            status_tag = " [BẬT]" if is_enabled else " [TẮT]"
            s_item = QListWidgetItem(f"📁 {s.name} {source_badge}{status_tag}")
            s_item.setData(Qt.ItemDataRole.UserRole, ("SCRIPT", s.id))
            font = s_item.font()
            font.setBold(True)
            s_item.setFont(font)
            self.script_queue_list.addItem(s_item)

            for t in s.tasks:
                meta = self.registry.get_task_metadata(t.task_key)
                t_name = meta.name_vi if meta else t.task_key
                icon = meta.icon if meta else "⚡"

                t_ovr = override.task_overrides.get(t.task_key) if override else None
                t_enabled = t_ovr.enabled if t_ovr is not None else t.enabled
                is_task_overridden = (t_ovr is not None and bool(t_ovr.config))
                ovr_tag = " ★ [Tùy chỉnh]" if is_task_overridden else ""
                t_status = "" if t_enabled else " (Tắt)"

                t_item = QListWidgetItem(f"    ↳ {icon} {t_name}{t_status}{ovr_tag}")
                t_item.setData(Qt.ItemDataRole.UserRole, ("TASK", s.id, t.task_key))
                self.script_queue_list.addItem(t_item)

        if self.script_queue_list.count() > 1:
            self.script_queue_list.setCurrentRow(1)

    def on_queue_item_selected(self, row: int):
        item = self.script_queue_list.item(row)
        if not item:
            return
        data = item.data(Qt.ItemDataRole.UserRole)
        if data[0] == "SCRIPT":
            self.selected_script_id = data[1]
            self.selected_task_key = None
            self.render_script_editor()
        elif data[0] == "TASK":
            self.selected_script_id = data[1]
            self.selected_task_key = data[2]
            self.render_task_override_form()

    def render_script_editor(self):
        self.clear_editor_form()
        self.btn_reset_default.setVisible(self.selected_task_key is None)
        if not self.selected_account_id or not self.selected_script_id:
            return

        s = self.script_service.get_script(self.selected_script_id)
        if not s:
            return

        self.lbl_c3.setText(f"LỊCH TRÌNH KỊCH BẢN: {s.name.upper()}")

        acc = self.profile_service.storage.get_account(self.selected_account_id)
        acc_name = acc.account_name if acc else self.selected_account_id

        override = self.script_service.get_account_override(self.selected_account_id, self.selected_script_id)
        is_enabled = override.enabled if override else True

        # Toggle script for this account
        chk_enable = QCheckBox(f"Kích hoạt kịch bản '{s.name}' cho tài khoản {acc_name}")
        chk_enable.setChecked(is_enabled)
        chk_enable.setStyleSheet("font-size: 13px; font-weight: 600; color: #f8fafc; margin-bottom: 8px;")
        chk_enable.toggled.connect(self._on_script_toggled)
        self.editor_container_layout.addWidget(chk_enable)

        self.alert_status.setText(
            f"Kịch bản '{s.name}' trên tài khoản {acc_name}.\n"
            f"Bật hoặc tắt kịch bản, hoặc chọn các tác vụ con để tùy biến cấu hình chi tiết."
        )

        has_auto = any(
            t.task_key in (
                "gather_task", "GatherResources", "building_upgrade_task", "building_upgrade",
                "city_expansion_task", "city_development_task",
            )
            for t in s.tasks
        )
        sched = dict(s.schedule_config or {})
        sched["mode"] = s.schedule_mode

        self.schedule_editor = ScheduleEditor(
            initial_schedule=sched,
            has_gather_task=has_auto,
            parent=self.editor_container
        )
        self.editor_container_layout.addWidget(self.schedule_editor)

    def _on_script_toggled(self, checked: bool):
        if not self.selected_account_id or not self.selected_script_id:
            return
        self.script_service.set_account_script_toggle(
            account_id=self.selected_account_id,
            script_id=self.selected_script_id,
            enabled=checked
        )
        # Update text of script item in Col 2
        for i in range(self.script_queue_list.count()):
            it = self.script_queue_list.item(i)
            data = it.data(Qt.ItemDataRole.UserRole)
            if data and data[0] == "SCRIPT" and data[1] == self.selected_script_id:
                s = self.script_service.get_script(self.selected_script_id)
                tag = " [BẬT]" if checked else " [TẮT]"
                it.setText(f"📁 {s.name}{tag}")
                break

    def render_task_override_form(self):
        self.clear_editor_form()
        self.btn_reset_default.setVisible(self.selected_task_key is None)
        if not self.selected_account_id or not self.selected_script_id or not self.selected_task_key:
            return

        acc = self.profile_service.storage.get_account(self.selected_account_id)
        acc_name = acc.account_name if acc else self.selected_account_id

        meta = self.registry.get_task_metadata(self.selected_task_key)
        t_name = meta.name_vi if meta else self.selected_task_key
        self.lbl_c3.setText(f"TÙY BIẾN TÁC VỤ: {t_name.upper()}")

        t_state = self.script_service.resolve_effective_task_state(
            account_id=self.selected_account_id,
            script_id=self.selected_script_id,
            task_key=self.selected_task_key,
            profile_id=self.profile_id,
        )
        is_overridden = t_state.get("has_config_override", False)

        if is_overridden:
            self.alert_status.setText(
                f"★ [TÙY BIẾN RIÊNG CHO TÀI KHOẢN]\n"
                f"Đang áp dụng cấu hình riêng cho {acc_name}. Thay đổi tại đây không ảnh hưởng đến các tài khoản khác."
            )
        else:
            self.alert_status.setText(
                f"● [KẾ THỪA TỰ ĐỘNG TỪ KỊCH BẢN GỐC]\n"
                f"Đang đồng bộ trực tiếp từ Script. Khi nhấn 'Lưu tùy chỉnh', tài khoản {acc_name} sẽ tạo bản ghi đè riêng."
            )

        effective_cfg = t_state["config"]

        self.task_renderer = TaskConfigRenderer(
            task_key=self.selected_task_key,
            initial_config=effective_cfg,
            registry=self.registry,
            parent=self.editor_container
        )
        self.editor_container_layout.addWidget(self.task_renderer)

    def clear_editor_form(self):
        while self.editor_container_layout.count():
            item = self.editor_container_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.task_renderer = None
        self.schedule_editor = None

    def on_save_override(self):
        if not self.selected_account_id or not self.selected_script_id:
            return

        if self.selected_task_key and self.task_renderer:
            raw_form_cfg = self.task_renderer.get_config()
            t_state = self.script_service.resolve_effective_task_state(
                account_id=self.selected_account_id,
                script_id=self.selected_script_id,
                task_key=self.selected_task_key,
                profile_id=self.profile_id,
            )
            inherited_cfg = t_state.get("inherited_config", {})
            existing_ovr_cfg = t_state.get("override_config", {})
            cfg_override = {}
            for k, v in raw_form_cfg.items():
                if k in existing_ovr_cfg or inherited_cfg.get(k) != v:
                    cfg_override[k] = v
            if existing_ovr_cfg and isinstance(existing_ovr_cfg, dict):
                for k, v in existing_ovr_cfg.items():
                    if k not in cfg_override and k not in raw_form_cfg:
                        cfg_override[k] = v
            self.script_service.set_account_task_override(
                account_id=self.selected_account_id,
                script_id=self.selected_script_id,
                task_key=self.selected_task_key,
                config_override=cfg_override
            )
            self.render_task_override_form()
            QMessageBox.information(self, "Thành công", "Đã lưu tùy biến riêng cho tài khoản!")
            self.load_scripts_for_account()

        elif self.schedule_editor:
            is_valid, err = self.schedule_editor.validate()
            if not is_valid:
                QMessageBox.warning(self, "Lỗi lịch trình", err)
                return
            sched_cfg = self.schedule_editor.get_schedule()
            mode = sched_cfg.get("mode", "USER")
            self.script_service.set_account_schedule_override(
                account_id=self.selected_account_id,
                script_id=self.selected_script_id,
                schedule_mode=mode,
                schedule_config=sched_cfg
            )
            QMessageBox.information(self, "Thành công", "Đã lưu lịch trình riêng cho tài khoản!")
            self.load_scripts_for_account()

    def on_reset_default(self):
        if not self.selected_account_id or not self.selected_script_id:
            return
        if self.selected_task_key:
            self.script_service.reset_account_task_override(
                account_id=self.selected_account_id,
                script_id=self.selected_script_id,
                task_key=self.selected_task_key
            )
            self.render_task_override_form()
            QMessageBox.information(self, "Khôi phục", "Đã khôi phục về cấu hình mặc định kế thừa từ Kịch bản gốc!")
        else:
            self.script_service.reset_account_schedule_override(
                account_id=self.selected_account_id,
                script_id=self.selected_script_id
            )
            self.render_script_editor()
            QMessageBox.information(self, "Khôi phục", "Đã khôi phục lịch trình kế thừa từ Profile/Kịch bản!")
        self.load_scripts_for_account()
