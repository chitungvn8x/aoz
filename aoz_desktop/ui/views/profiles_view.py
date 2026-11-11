"""
Profiles View — Device discovery, Profile management, Farm Account management.

Device discovery flow (pre-approved UI landmarks):
  [ Quét thiết bị ] -> DeviceDiscoveryService.discover_all() (background thread)
  -> ScanResultDialog -> select device
  -> AddProfileManualDialog (confirm name) -> create Profile
  -> [ Kiểm tra kết nối ] -> Health Check -> READY / NEEDS_FIX
"""
from __future__ import annotations

import sys
import os
from typing import Optional, List

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QLineEdit, QListWidget, QListWidgetItem, QFrame, QComboBox,
    QMessageBox, QDialog, QFormLayout, QDialogButtonBox, QScrollArea,
    QSizePolicy, QCheckBox,
)
from PyQt6.QtCore import Qt, pyqtSignal, QThread, pyqtSlot

from aoz_desktop.core.localization import tr
from aoz_desktop.core.models import Profile
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.core.device_descriptor import DeviceDescriptor, ConnectionState, DeviceKind
from aoz_desktop.services.device_discovery_service import DeviceDiscoveryService


# ── Helpers ──────────────────────────────────────────────────────────────────

def _parse_resolution(res: str) -> str:
    """Safely parse '540x960' -> '540 × 960'. Never indexes string by character."""
    if not res or not res.strip():
        return "Chưa rõ"
    try:
        if 'x' in res.lower():
            parts = res.lower().split('x')
            w = parts[0].strip()
            h = parts[1].strip() if len(parts) > 1 else '?'
            return f"{w} × {h}"
    except Exception:
        pass
    return res


def _status_color(status: str) -> str:
    return {
        "READY": "#10b981", "RUNNING": "#3b82f6",
        "BLOCKED": "#ef4444", "IDLE": "#6b7280",
    }.get(status, "#6b7280")


def _status_label(status: str) -> str:
    return {
        "READY": "Sẵn sàng", "RUNNING": "Đang chạy",
        "BLOCKED": "Bị khóa", "IDLE": "Chờ",
    }.get(status, status)


# ── Background discovery worker ───────────────────────────────────────────────

class _DiscoveryThread(QThread):
    """Background thread for device scanning (keeps UI responsive)."""
    discovered = pyqtSignal(list)
    error = pyqtSignal(str)

    def run(self):
        try:
            svc = DeviceDiscoveryService()
            self.discovered.emit(svc.discover_all())
        except Exception as exc:
            self.error.emit(str(exc))


# ── Dialogs ───────────────────────────────────────────────────────────────────

class ScanResultDialog(QDialog):
    """Shows scan results; user picks a device to create a Profile from."""

    def __init__(self, descriptors: List[DeviceDescriptor], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Kết quả Quét thiết bị")
        self.setMinimumSize(540, 400)
        self.selected: Optional[DeviceDescriptor] = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        lbl = QLabel(f"Tìm thấy {len(descriptors)} thiết bị. Chọn thiết bị để thêm Profile:")
        lbl.setStyleSheet("font-size: 13px; font-weight: 600;")
        layout.addWidget(lbl)

        if not descriptors:
            empty = QLabel(
                "Không tìm thấy thiết bị nào.\n\nKiểm tra:\n"
                "• LDPlayer đang chạy\n• Điện thoại đã kết nối USB và bật USB Debugging"
            )
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setStyleSheet("color: #9ca3af; font-size: 13px; padding: 24px;")
            layout.addWidget(empty)
        else:
            self.lst = QListWidget()
            self.lst.setStyleSheet("font-size: 13px;")
            self.lst.itemDoubleClicked.connect(self._accept_selection)
            for desc in descriptors:
                kind = "🖥" if desc.device_kind == DeviceKind.LDPLAYER else "📱"
                state_dot = (
                    "🟢" if desc.adb_state == "device"
                    else ("🔴" if desc.adb_state == "offline" else "🟡")
                )
                running = " [Đang chạy]" if desc.is_running else ""
                res_tag = f" | {_parse_resolution(desc.resolution)}" if desc.resolution else ""
                dpi_tag = f" | {desc.dpi} DPI" if desc.dpi else ""
                text = (
                    f"{kind} {state_dot} {desc.display_name}{running}"
                    f"  —  {desc.serial or desc.device_id}{res_tag}{dpi_tag}"
                )
                item = QListWidgetItem(text)
                item.setData(Qt.ItemDataRole.UserRole, desc)
                self.lst.addItem(item)
            layout.addWidget(self.lst)

        btns = QDialogButtonBox()
        self.btn_ok = btns.addButton("Thêm Profile", QDialogButtonBox.ButtonRole.AcceptRole)
        btns.addButton("Đóng", QDialogButtonBox.ButtonRole.RejectRole)
        btns.accepted.connect(self._accept_selection)
        btns.rejected.connect(self.reject)
        layout.addWidget(btns)

    def _accept_selection(self):
        if hasattr(self, 'lst'):
            item = self.lst.currentItem()
            if not item:
                QMessageBox.warning(self, "Chưa chọn", "Vui lòng chọn một thiết bị.")
                return
            self.selected = item.data(Qt.ItemDataRole.UserRole)
        self.accept()


class _ProfileNameDialog(QDialog):
    """Confirm profile name and device binding before creation."""

    def __init__(self, parent=None, descriptor: Optional[DeviceDescriptor] = None):
        super().__init__(parent)
        self.setWindowTitle(
            "Thêm Profile thủ công" if not descriptor else "Xác nhận thêm Profile"
        )
        self.setMinimumWidth(400)

        layout = QFormLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        self.name_input = QLineEdit()
        self.name_input.setMinimumHeight(34)
        self.name_input.setPlaceholderText("Ví dụ: Farm LDPlayer 1")
        if descriptor:
            self.name_input.setText(descriptor.display_name)
        layout.addRow("Tên Profile:", self.name_input)

        self.type_combo = QComboBox()
        self.type_combo.setMinimumHeight(34)
        self.type_combo.addItems(["LDPLAYER", "PHONE"])
        if descriptor:
            self.type_combo.setCurrentIndex(
                0 if descriptor.device_kind == DeviceKind.LDPLAYER else 1
            )
            self.type_combo.setEnabled(False)
        layout.addRow("Loại thiết bị:", self.type_combo)

        self.dev_input = QLineEdit()
        self.dev_input.setMinimumHeight(34)
        self.dev_input.setPlaceholderText("Instance name hoặc Serial")
        if descriptor:
            self.dev_input.setText(
                descriptor.instance_name or descriptor.serial or descriptor.device_id
            )
            self.dev_input.setEnabled(False)
        layout.addRow("Device ID / Serial:", self.dev_input)

        if descriptor and descriptor.resolution:
            layout.addRow("Độ phân giải:", QLabel(_parse_resolution(descriptor.resolution)))
        if descriptor and descriptor.dpi:
            layout.addRow("DPI:", QLabel(str(descriptor.dpi)))

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addRow(btns)
        self._descriptor = descriptor

    def get_values(self):
        return {
            "name": self.name_input.text().strip(),
            "device_type": self.type_combo.currentText(),
            "device_id": self.dev_input.text().strip(),
        }


class _AddAccountDialog(QDialog):
    """Add farm account — password masked with show/hide toggle."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Thêm tài khoản Farm")
        self.setMinimumWidth(400)

        layout = QFormLayout(self)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        self.name_input = QLineEdit()
        self.name_input.setMinimumHeight(34)
        self.name_input.setPlaceholderText("Ví dụ: Farm_North_01")
        layout.addRow("Tên tài khoản:", self.name_input)

        self.user_input = QLineEdit()
        self.user_input.setMinimumHeight(34)
        self.user_input.setPlaceholderText("user@example.com")
        layout.addRow("Username:", self.user_input)

        pw_row = QHBoxLayout()
        self.pass_input = QLineEdit()
        self.pass_input.setMinimumHeight(34)
        self.pass_input.setEchoMode(QLineEdit.EchoMode.Password)
        self.pass_input.setPlaceholderText("••••••••")
        pw_row.addWidget(self.pass_input)
        self.btn_show = QPushButton("👁")
        self.btn_show.setFixedSize(34, 34)
        self.btn_show.setCheckable(True)
        self.btn_show.toggled.connect(
            lambda on: self.pass_input.setEchoMode(
                QLineEdit.EchoMode.Normal if on else QLineEdit.EchoMode.Password
            )
        )
        pw_row.addWidget(self.btn_show)
        layout.addRow("Mật khẩu:", pw_row)

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        layout.addRow(btns)


class AddProfileScriptDialog(QDialog):
    """Dialog to select a script to assign as default to a Profile."""

    def __init__(self, script_service, parent=None):
        super().__init__(parent)
        self.script_service = script_service
        self.setWindowTitle("Gán Kịch bản Mặc định cho Profile")
        self.setMinimumWidth(380)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        lbl = QLabel("Chọn Kịch bản muốn gán mặc định cho Profile:")
        lbl.setStyleSheet("font-size: 13px; font-weight: 600;")
        layout.addWidget(lbl)

        self.combo = QComboBox()
        self.combo.setMinimumHeight(32)
        scripts = self.script_service.list_scripts()
        for s in scripts:
            self.combo.addItem(f"📁 {s.name} ({len(s.tasks)} tác vụ)", s.id)
        layout.addWidget(self.combo)

        btn_box = QHBoxLayout()
        btn_box.addStretch()
        btn_cancel = QPushButton("Hủy")
        btn_cancel.clicked.connect(self.reject)
        btn_box.addWidget(btn_cancel)
        btn_ok = QPushButton("Gán Kịch bản")
        btn_ok.setProperty("class", "btn-primary")
        btn_ok.clicked.connect(self.accept)
        btn_box.addWidget(btn_ok)
        layout.addLayout(btn_box)

    def selected_script_id(self) -> Optional[str]:
        return self.combo.currentData()


class ProfileScheduleDialog(QDialog):
    """Dialog to configure custom schedule override for a profile script."""

    def __init__(self, profile_id: str, script_id: str, script_service, parent=None):
        super().__init__(parent)
        self.profile_id = profile_id
        self.script_id = script_id
        self.script_service = script_service
        self.setWindowTitle("Lập lịch Kịch bản cho Profile")
        self.setMinimumSize(480, 360)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        s = self.script_service.get_script(script_id)
        s_name = s.name if s else script_id
        lbl = QLabel(f"<b>Cấu hình lịch Profile cho: {s_name}</b>")
        lbl.setStyleSheet("font-size: 14px; font-weight: 700;")
        layout.addWidget(lbl)

        ovr = self.script_service.get_profile_override(profile_id, script_id)
        sched = dict(ovr.schedule_config or {}) if (ovr and ovr.schedule_config) else dict(s.schedule_config or {} if s else {})
        if ovr and ovr.schedule_mode:
            sched["mode"] = ovr.schedule_mode
        elif s:
            sched["mode"] = s.schedule_mode

        has_gather = any(t.task_key in ("gather_task", "GatherResources") for t in (s.tasks if s else []))
        from aoz_desktop.ui.widgets.schedule_editor import ScheduleEditor
        self.editor = ScheduleEditor(initial_schedule=sched, has_gather_task=has_gather, parent=self)
        layout.addWidget(self.editor)

        btn_box = QHBoxLayout()
        btn_reset = QPushButton("Khôi phục mặc định Kịch bản")
        btn_reset.clicked.connect(self._on_reset)
        btn_box.addWidget(btn_reset)
        btn_box.addStretch()

        btn_cancel = QPushButton("Hủy")
        btn_cancel.clicked.connect(self.reject)
        btn_box.addWidget(btn_cancel)

        btn_save = QPushButton("Lưu cấu hình Profile")
        btn_save.setProperty("class", "btn-primary")
        btn_save.clicked.connect(self._on_save)
        btn_box.addWidget(btn_save)

        layout.addLayout(btn_box)

    def _on_save(self):
        is_valid, err = self.editor.validate()
        if not is_valid:
            QMessageBox.warning(self, "Lỗi lịch trình", err)
            return
        sched_cfg = self.editor.get_schedule()
        mode = sched_cfg.get("mode", "USER")
        self.script_service.set_profile_schedule_override(
            profile_id=self.profile_id,
            script_id=self.script_id,
            schedule_mode=mode,
            schedule_config=sched_cfg
        )
        self.accept()

    def _on_reset(self):
        self.script_service.reset_profile_schedule_override(self.profile_id, self.script_id)
        self.accept()


# ── Main View ─────────────────────────────────────────────────────────────────

class ProfilesView(QWidget):
    """Profiles and Accounts view with real device discovery."""

    data_changed = pyqtSignal()

    def __init__(self, profile_service: ProfileService, script_service=None, parent=None):
        super().__init__(parent)
        self.profile_service = profile_service
        from aoz_desktop.services.script_service import ScriptService
        self.script_service = script_service or ScriptService(profile_service.storage)
        self.selected_profile_id: Optional[str] = None
        self._scan_thread: Optional[_DiscoveryThread] = None
        self._setup_ui()
        self.refresh_profiles()

    # ── UI setup ──────────────────────────────────────────────────────────────

    def _setup_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(14)

        # ── LEFT: profile list ────────────────────────────────────────────────
        left = QFrame()
        left.setProperty("class", "card")
        left.setMinimumWidth(250)
        left.setMaximumWidth(320)
        left.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(12, 12, 12, 12)
        ll.setSpacing(8)

        # Toolbar — pre-approved landmarks
        tb = QHBoxLayout()
        tb.setSpacing(6)
        self.btn_scan = QPushButton("🔍 Quét thiết bị")
        self.btn_scan.setMinimumHeight(34)
        self.btn_scan.setProperty("class", "btn-primary")
        self.btn_scan.clicked.connect(self._on_scan)
        tb.addWidget(self.btn_scan)

        self.btn_manual = QPushButton("+")
        self.btn_manual.setMinimumHeight(34)
        self.btn_manual.setFixedWidth(36)
        self.btn_manual.setToolTip("Thêm thủ công")
        self.btn_manual.clicked.connect(self._on_add_manual)
        tb.addWidget(self.btn_manual)

        self.btn_refresh = QPushButton("↻")
        self.btn_refresh.setMinimumHeight(34)
        self.btn_refresh.setFixedWidth(36)
        self.btn_refresh.setToolTip("Làm mới")
        self.btn_refresh.clicked.connect(self.refresh_profiles)
        tb.addWidget(self.btn_refresh)
        ll.addLayout(tb)

        hdr = QLabel("Danh sách Profile")
        hdr.setStyleSheet("font-weight: 700; font-size: 13px; margin-top: 4px;")
        ll.addWidget(hdr)

        self.profile_list = QListWidget()
        self.profile_list.setStyleSheet("background: transparent; border: none; font-size: 13px;")
        self.profile_list.currentRowChanged.connect(self._on_profile_selected)
        ll.addWidget(self.profile_list)

        self.empty_lbl = QLabel("Chưa có Profile.\n\nNhấn \"Quét thiết bị\"\nđể bắt đầu.")
        self.empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_lbl.setStyleSheet("color: #9ca3af; font-size: 13px; padding: 20px;")
        self.empty_lbl.hide()
        ll.addWidget(self.empty_lbl)

        root.addWidget(left)

        # ── RIGHT: detail + accounts ──────────────────────────────────────────
        right = QFrame()
        right.setProperty("class", "card")
        right.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._rl = QVBoxLayout(right)
        self._rl.setContentsMargins(16, 16, 16, 16)
        self._rl.setSpacing(12)

        self.detail_title = QLabel("Chọn Profile để xem chi tiết")
        self.detail_title.setStyleSheet("font-size: 15px; font-weight: 700;")
        self._rl.addWidget(self.detail_title)

        # device info row
        info_box = QFrame()
        info_box.setProperty("class", "card-elevated")
        info_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        il = QHBoxLayout(info_box)
        il.setContentsMargins(14, 12, 14, 12)
        il.setSpacing(18)
        self.lbl_type   = QLabel("Loại: —")
        self.lbl_serial = QLabel("ID: —")
        self.lbl_res    = QLabel("Màn hình: —")
        self.lbl_dpi    = QLabel("DPI: —")
        self.lbl_status = QLabel("Trạng thái: —")
        for w in [self.lbl_type, self.lbl_serial, self.lbl_res, self.lbl_dpi, self.lbl_status]:
            w.setStyleSheet("font-size: 13px;")
            il.addWidget(w)
        il.addStretch()
        self._rl.addWidget(info_box)

        # action buttons row
        ab = QHBoxLayout()
        ab.setSpacing(8)
        self.btn_check = QPushButton("🔌 Kiểm tra kết nối")
        self.btn_check.setMinimumHeight(34)
        self.btn_check.clicked.connect(self._on_check_connection)
        ab.addWidget(self.btn_check)

        self.btn_shot = QPushButton("📷 Chụp màn hình thử")
        self.btn_shot.setMinimumHeight(34)
        self.btn_shot.clicked.connect(self._on_screenshot)
        ab.addWidget(self.btn_shot)

        self.btn_view_screen = QPushButton("📱 Xem màn hình")
        self.btn_view_screen.setMinimumHeight(34)
        self.btn_view_screen.clicked.connect(self._on_view_screen)
        ab.addWidget(self.btn_view_screen)

        self.btn_config_acc = QPushButton("⚙ Cấu hình tài khoản")
        self.btn_config_acc.setMinimumHeight(34)
        self.btn_config_acc.clicked.connect(self._on_config_accounts)
        ab.addWidget(self.btn_config_acc)

        self.btn_del = QPushButton("🗑 Xóa Profile")
        self.btn_del.setMinimumHeight(34)
        self.btn_del.setProperty("class", "btn-danger")
        self.btn_del.clicked.connect(self._on_delete_profile)
        ab.addWidget(self.btn_del)
        ab.addStretch()
        self._rl.addLayout(ab)

        # divider 1
        div1 = QFrame()
        div1.setFrameShape(QFrame.Shape.HLine)
        div1.setStyleSheet("color: #2d3452;")
        self._rl.addWidget(div1)

        # Profile default scripts section
        ps_h = QHBoxLayout()
        ps_hdr = QLabel("Kịch bản Mặc định của Profile")
        ps_hdr.setStyleSheet("font-weight: 700; font-size: 13px;")
        ps_h.addWidget(ps_hdr)
        ps_h.addStretch()
        self.btn_add_prof_script = QPushButton("+ Thêm Kịch bản")
        self.btn_add_prof_script.setMinimumHeight(32)
        self.btn_add_prof_script.setProperty("class", "btn-secondary")
        self.btn_add_prof_script.clicked.connect(self._on_add_profile_script)
        ps_h.addWidget(self.btn_add_prof_script)
        self._rl.addLayout(ps_h)

        sc_ps_w = QWidget()
        self._prof_scripts_layout = QVBoxLayout(sc_ps_w)
        self._prof_scripts_layout.setSpacing(6)
        self._prof_scripts_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._rl.addWidget(sc_ps_w)

        # divider 2
        div2 = QFrame()
        div2.setFrameShape(QFrame.Shape.HLine)
        div2.setStyleSheet("color: #2d3452;")
        self._rl.addWidget(div2)

        # accounts section
        ah = QHBoxLayout()
        acc_hdr = QLabel("Tài khoản Farm")
        acc_hdr.setStyleSheet("font-weight: 700; font-size: 13px;")
        ah.addWidget(acc_hdr)
        ah.addStretch()
        self.btn_add_acc = QPushButton("+ Thêm tài khoản")
        self.btn_add_acc.setMinimumHeight(32)
        self.btn_add_acc.setProperty("class", "btn-primary")
        self.btn_add_acc.clicked.connect(self._on_add_account)
        ah.addWidget(self.btn_add_acc)
        self._rl.addLayout(ah)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc_w = QWidget()
        self._acc_layout = QVBoxLayout(sc_w)
        self._acc_layout.setSpacing(8)
        self._acc_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(sc_w)
        self._rl.addWidget(scroll)

        root.addWidget(right)
        self._set_actions_enabled(False)

    def _set_actions_enabled(self, on: bool):
        for w in [self.btn_check, self.btn_shot, self.btn_view_screen, self.btn_config_acc, self.btn_del, self.btn_add_acc, self.btn_add_prof_script]:
            w.setEnabled(on)

    # ── Data ──────────────────────────────────────────────────────────────────

    def refresh_profiles(self):
        self.profile_list.clear()
        profiles = self.profile_service.list_profiles()
        if not profiles:
            self.empty_lbl.show()
            self.profile_list.hide()
            self._clear_detail()
            self._set_actions_enabled(False)
            return
        self.empty_lbl.hide()
        self.profile_list.show()
        for p in profiles:
            item = QListWidgetItem(f"{p.name}\n{p.device_type} · {p.device_id}")
            item.setData(Qt.ItemDataRole.UserRole, p.id)
            self.profile_list.addItem(item)
        # restore selection
        if self.selected_profile_id:
            for i in range(self.profile_list.count()):
                it = self.profile_list.item(i)
                if it and it.data(Qt.ItemDataRole.UserRole) == self.selected_profile_id:
                    self.profile_list.setCurrentRow(i)
                    return
        self.profile_list.setCurrentRow(0)

    def _on_profile_selected(self, row: int):
        item = self.profile_list.item(row)
        if not item:
            return
        self.selected_profile_id = item.data(Qt.ItemDataRole.UserRole)
        self._render_detail()
        self._set_actions_enabled(True)

    def _render_detail(self):
        if not self.selected_profile_id:
            self._clear_detail()
            return
        p = self.profile_service.get_profile(self.selected_profile_id)
        if not p:
            return
        self.detail_title.setText(p.name)
        self.lbl_type.setText(
            f"Loại: {'LDPlayer' if p.device_type == 'LDPLAYER' else 'Điện thoại'}"
        )
        self.lbl_serial.setText(f"ID: {p.device_id or '—'}")
        # FIXED: resolution is a string — parse with split('x'), never index chars
        res_str = p.resolution if isinstance(p.resolution, str) else str(p.resolution)
        self.lbl_res.setText(f"Màn hình: {_parse_resolution(res_str)}")
        self.lbl_dpi.setText(f"DPI: {p.dpi or '—'}")
        col = _status_color(p.status)
        lbl = _status_label(p.status)
        self.lbl_status.setText(f"<span style='color:{col};font-weight:700;'>● {lbl}</span>")
        self.lbl_status.setTextFormat(Qt.TextFormat.RichText)

        # profile default scripts
        while self._prof_scripts_layout.count():
            it = self._prof_scripts_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

        prof_overrides = self.profile_service.storage.list_profile_overrides(profile_id=p.id)
        if not prof_overrides:
            no_s = QLabel("Chưa gán kịch bản mặc định nào cho Profile này.")
            no_s.setStyleSheet("color: #9ca3af; font-size: 12px; padding: 6px;")
            self._prof_scripts_layout.addWidget(no_s)
        else:
            for ovr in prof_overrides:
                s = self.profile_service.storage.get_script(ovr.script_id)
                if not s:
                    continue
                row_f = QFrame()
                row_f.setProperty("class", "card-elevated")
                row_f.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                rl = QHBoxLayout(row_f)
                rl.setContentsMargins(10, 8, 10, 8)
                rl.setSpacing(8)

                chk = QCheckBox()
                chk.setChecked(getattr(ovr, "enabled", True))
                chk.setToolTip("Bật/Tắt Kịch bản cho Profile này")
                chk.toggled.connect(lambda chked, sid=s.id: self._on_toggle_profile_script(sid, chked))
                rl.addWidget(chk)

                info_col = QVBoxLayout()
                info_col.setSpacing(1)
                is_custom = (ovr.schedule_mode is not None or ovr.schedule_config is not None)
                badge_txt = "Tùy chỉnh Profile" if is_custom else "Kế thừa Kịch bản"
                badge_col = "#f59e0b" if is_custom else "#10b981"
                s_title = QLabel(f"<b>{s.name}</b> <span style='color:{badge_col}; font-size:11px;'>[{badge_txt}]</span>")
                s_title.setTextFormat(Qt.TextFormat.RichText)
                s_desc = QLabel(f"{len(s.tasks)} tác vụ · Chạy tuần tự trên mọi tài khoản Profile")
                s_desc.setStyleSheet("font-size: 11px; color: #9ca3af;")
                info_col.addWidget(s_title)
                info_col.addWidget(s_desc)
                rl.addLayout(info_col)

                rl.addStretch()

                btn_sched = QPushButton("⚙ Lập lịch")
                btn_sched.setFixedHeight(28)
                btn_sched.clicked.connect(lambda _, sid=s.id: self._on_config_profile_schedule(sid))
                rl.addWidget(btn_sched)

                btn_rm = QPushButton("✕ Gỡ")
                btn_rm.setFixedHeight(28)
                btn_rm.setProperty("class", "btn-danger")
                btn_rm.clicked.connect(lambda _, sid=s.id: self._on_remove_profile_script(sid))
                rl.addWidget(btn_rm)

                self._prof_scripts_layout.addWidget(row_f)

        # accounts
        while self._acc_layout.count():
            it = self._acc_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        accounts = self.profile_service.list_accounts_for_profile(p.id)
        if not accounts:
            no_acc = QLabel("Chưa có tài khoản Farm nào.")
            no_acc.setStyleSheet("color: #9ca3af; font-size: 13px; padding: 8px;")
            self._acc_layout.addWidget(no_acc)
        else:
            for acc in accounts:
                row_frame = QFrame()
                row_frame.setProperty("class", "card-elevated")
                row_frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                rl = QHBoxLayout(row_frame)
                rl.setContentsMargins(12, 10, 12, 10)
                rl.setSpacing(10)
                rl.addWidget(QLabel("👤"))
                col2 = QVBoxLayout()
                col2.setSpacing(2)
                n = QLabel(f"<b>{acc.account_name}</b>")
                n.setStyleSheet("font-size: 13px;")
                u = QLabel(acc.username)
                u.setStyleSheet("font-size: 12px; color: #9ca3af;")
                col2.addWidget(n)
                col2.addWidget(u)
                rl.addLayout(col2)
                rl.addStretch()
                btn_d = QPushButton("Xóa")
                btn_d.setFixedHeight(30)
                btn_d.setProperty("class", "btn-danger")
                btn_d.clicked.connect(lambda _, aid=acc.id: self._on_delete_account(aid))
                rl.addWidget(btn_d)
                self._acc_layout.addWidget(row_frame)

    def _clear_detail(self):
        self.detail_title.setText("Chọn hoặc thêm Profile để cấu hình")
        self.lbl_type.setText("Loại: —")
        self.lbl_serial.setText("ID: —")
        self.lbl_res.setText("Màn hình: —")
        self.lbl_dpi.setText("DPI: —")
        self.lbl_status.setText("Trạng thái: —")
        while self._prof_scripts_layout.count():
            it = self._prof_scripts_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        while self._acc_layout.count():
            it = self._acc_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()

    def _on_add_profile_script(self):
        if not self.selected_profile_id:
            return
        dlg = AddProfileScriptDialog(self.script_service, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            script_id = dlg.selected_script_id()
            if script_id:
                self.script_service.set_profile_script_toggle(self.selected_profile_id, script_id, True)
                self._render_detail()
                self.data_changed.emit()

    def _on_toggle_profile_script(self, script_id: str, enabled: bool):
        if not self.selected_profile_id:
            return
        self.script_service.set_profile_script_toggle(self.selected_profile_id, script_id, enabled)
        self._render_detail()
        self.data_changed.emit()

    def _on_config_profile_schedule(self, script_id: str):
        if not self.selected_profile_id:
            return
        dlg = ProfileScheduleDialog(self.selected_profile_id, script_id, self.script_service, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._render_detail()
            self.data_changed.emit()

    def _on_remove_profile_script(self, script_id: str):
        if not self.selected_profile_id:
            return
        self.profile_service.delete_profile_override(self.selected_profile_id, script_id)
        self._render_detail()
        self.data_changed.emit()

    # ── Actions ───────────────────────────────────────────────────────────────

    def _on_scan(self):
        self.btn_scan.setEnabled(False)
        self.btn_scan.setText("⏳ Đang quét...")
        self._scan_thread = _DiscoveryThread()
        self._scan_thread.discovered.connect(self._on_scan_done)
        self._scan_thread.error.connect(self._on_scan_error)
        self._scan_thread.start()

    @pyqtSlot(list)
    def _on_scan_done(self, descriptors: List[DeviceDescriptor]):
        self.btn_scan.setEnabled(True)
        self.btn_scan.setText("🔍 Quét thiết bị")
        dlg = ScanResultDialog(descriptors, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.selected:
            self._create_from_descriptor(dlg.selected)

    @pyqtSlot(str)
    def _on_scan_error(self, msg: str):
        self.btn_scan.setEnabled(True)
        self.btn_scan.setText("🔍 Quét thiết bị")
        QMessageBox.warning(self, "Lỗi quét thiết bị", msg)

    def _create_from_descriptor(self, desc: DeviceDescriptor):
        dlg = _ProfileNameDialog(parent=self, descriptor=desc)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = dlg.get_values()
        if not vals["name"]:
            QMessageBox.warning(self, "Thiếu tên", "Vui lòng nhập tên Profile.")
            return
        self.profile_service.create_profile(
            name=vals["name"],
            device_type=vals["device_type"],
            device_id=vals["device_id"] or desc.device_id,
            resolution=desc.resolved_resolution,
            dpi=desc.dpi or 240,
        )
        self.refresh_profiles()
        self.data_changed.emit()

    def _on_add_manual(self):
        dlg = _ProfileNameDialog(parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = dlg.get_values()
        if not vals["name"] or not vals["device_id"]:
            QMessageBox.warning(
                self, "Thiếu thông tin", "Vui lòng nhập tên Profile và Device ID."
            )
            return
        self.profile_service.create_profile(
            name=vals["name"],
            device_type=vals["device_type"],
            device_id=vals["device_id"],
        )
        self.refresh_profiles()
        self.data_changed.emit()

    def _on_check_connection(self):
        p = self._selected_profile()
        if not p:
            return
        from aoz_desktop.services.device_factory import DeviceAdapterFactory
        res = DeviceAdapterFactory.test_connection(p)
        if res.get("success"):
            p.status = "READY"
            p.is_connected = True
            self.profile_service.update_profile(p)
            self._render_detail()
            self.data_changed.emit()
            QMessageBox.information(self, "Kết nối thành công", f"Profile '{p.name}' đã kết nối!")
        else:
            p.status = "BLOCKED"
            p.is_connected = False
            self.profile_service.update_profile(p)
            self._render_detail()
            self.data_changed.emit()
            QMessageBox.critical(self, "Lỗi kết nối", res.get("message", "Lỗi kết nối"))

    def _on_screenshot(self):
        p = self._selected_profile()
        if not p:
            return
        try:
            import tempfile
            from aoz_desktop.services.device_factory import DeviceAdapterFactory
            adapter = DeviceAdapterFactory.create_for_profile(p)
            adapter.connect()
            img_arr = adapter.capture_screenshot()
            tmp = tempfile.mktemp(suffix="_aoz_test.png")
            try:
                from PIL import Image
                Image.fromarray(img_arr).save(tmp)
            except ImportError:
                import cv2
                cv2.imwrite(tmp, img_arr)
            QMessageBox.information(self, "Chụp màn hình", f"Đã lưu ảnh: {tmp}")
        except Exception as exc:
            QMessageBox.critical(self, "Lỗi chụp màn hình", str(exc))

    def _on_view_screen(self):
        p = self._selected_profile()
        if not p:
            return
        from aoz_desktop.ui.dialogs.device_viewer_dialog import DeviceViewerDialog
        dlg = DeviceViewerDialog(p, parent=self)
        dlg.exec()

    def _on_config_accounts(self):
        p = self._selected_profile()
        if not p:
            return
        from aoz_desktop.ui.dialogs.account_override_dialog import AccountOverrideDialog
        dlg = AccountOverrideDialog(
            profile_id=p.id,
            profile_service=self.profile_service,
            script_service=self.script_service,
            parent=self
        )
        dlg.exec()
        self._render_detail()
        self.data_changed.emit()

    def _on_delete_profile(self):
        p = self._selected_profile()
        if not p:
            return
        ans = QMessageBox.question(
            self, "Xác nhận xóa",
            f"Bạn có chắc muốn xóa Profile '{p.name}' và toàn bộ tài khoản liên quan?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.profile_service.delete_profile(self.selected_profile_id)
            self.selected_profile_id = None
            self.refresh_profiles()
            self.data_changed.emit()

    def _on_add_account(self):
        if not self.selected_profile_id:
            return
        dlg = _AddAccountDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        name = dlg.name_input.text().strip()
        user = dlg.user_input.text().strip()
        pw   = dlg.pass_input.text()
        if not name or not user:
            QMessageBox.warning(
                self, "Thiếu thông tin", "Vui lòng nhập tên tài khoản và username."
            )
            return
        self.profile_service.add_farm_account(
            profile_id=self.selected_profile_id,
            account_name=name,
            username=user,
            password_plain=pw,
        )
        self._render_detail()
        self.data_changed.emit()

    def _on_delete_account(self, account_id: str):
        self.profile_service.delete_farm_account(account_id)
        self._render_detail()
        self.data_changed.emit()

    def _selected_profile(self) -> Optional[Profile]:
        if not self.selected_profile_id:
            return None
        return self.profile_service.get_profile(self.selected_profile_id)


