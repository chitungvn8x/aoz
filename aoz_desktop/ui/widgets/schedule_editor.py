"""
ScheduleEditor -- Authoritative reusable Qt widget for AOZ 3-mode schedule management.

Shared across:
- Script Studio (Default script schedule)
- Duplicate Script modal
- Profile Schedule Override modal
- Account Schedule Override panel

Matches 100% of the visual baseline in AOZ_DESKTOP_REDESIGN_V4_6_PROTOTYPE.html.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QRadioButton,
    QButtonGroup, QSpinBox, QPushButton, QFrame, QTimeEdit,
    QSizePolicy
)
from PyQt6.QtCore import Qt, pyqtSignal, QTime

logger = logging.getLogger(__name__)


class CronPill(QFrame):
    """Visual time badge matching prototype .cron-pill."""
    removed = pyqtSignal(str)

    def __init__(self, time_str: str, parent=None):
        super().__init__(parent)
        self.time_str = time_str
        self.setStyleSheet(
            "background-color: #243249; border: 1px solid #253347; border-radius: 12px; padding: 2px 8px;"
        )

        layout = QHBoxLayout(self)
        layout.setContentsMargins(6, 2, 6, 2)
        layout.setSpacing(6)

        lbl = QLabel(time_str)
        lbl.setStyleSheet(
            "font-family: 'JetBrains Mono', Consolas, monospace; "
            "font-size: 11.5px; font-weight: 600; color: #f1f5f9;"
        )
        layout.addWidget(lbl)

        btn_del = QPushButton("✕")
        btn_del.setFixedSize(14, 14)
        btn_del.setStyleSheet(
            "border: none; background: transparent; color: #64748b; font-size: 10px; font-weight: 700; padding: 0;"
        )
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.clicked.connect(lambda: self.removed.emit(self.time_str))
        layout.addWidget(btn_del)


class ScheduleEditor(QWidget):
    """Reusable 3-mode Schedule Editor accordion widget."""

    schedule_changed = pyqtSignal(dict)

    def __init__(
        self,
        initial_schedule: Optional[Dict[str, Any]] = None,
        has_gather_task: bool = False,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.has_gather_task = has_gather_task
        self.cron_times: List[str] = ["07:05", "12:00", "18:30"]

        self.setup_ui()
        if initial_schedule:
            self.set_schedule(initial_schedule)
        else:
            self.set_schedule({"mode": "INTERVAL", "interval": 29, "jitter": 5, "fallback_wait": 60})

    def setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(8)

        self.mode_group = QButtonGroup(self)

        # =============================================================
        # 1. CHU KỲ (INTERVAL)
        # =============================================================
        self.card_interval = QFrame()
        self.card_interval.setObjectName("card_interval")
        l_int = QVBoxLayout(self.card_interval)
        l_int.setContentsMargins(10, 10, 10, 10)
        l_int.setSpacing(4)

        self.radio_interval = QRadioButton("1. Chu kỳ")
        self.radio_interval.setStyleSheet("font-weight: 600; font-size: 12.5px; color: #f1f5f9;")
        self.mode_group.addButton(self.radio_interval, 1)
        l_int.addWidget(self.radio_interval)

        sub_int = QLabel("Lặp lại đều đặn theo khoảng thời gian cố định")
        sub_int.setStyleSheet("font-size: 11px; color: #64748b; margin-left: 24px;")
        l_int.addWidget(sub_int)

        self.fields_interval = QFrame()
        self.fields_interval.setStyleSheet(
            "background-color: rgba(12, 17, 26, 0.6); border-top: 1px solid rgba(37, 51, 71, 0.4); "
            "border-radius: 4px; padding: 8px 10px; margin-top: 4px;"
        )
        f_int_layout = QHBoxLayout(self.fields_interval)
        f_int_layout.setContentsMargins(6, 6, 6, 6)
        f_int_layout.setSpacing(10)

        # Repeat interval column
        col_rep = QVBoxLayout()
        col_rep.setSpacing(2)
        lbl_rep = QLabel("Lặp lại sau mỗi:")
        lbl_rep.setStyleSheet("font-size: 11px; color: #64748b;")
        col_rep.addWidget(lbl_rep)
        row_rep = QHBoxLayout()
        row_rep.setSpacing(4)
        self.spin_interval = QSpinBox()
        self.spin_interval.setMinimumHeight(30)
        self.spin_interval.setRange(1, 1440)
        self.spin_interval.setValue(29)
        self.spin_interval.valueChanged.connect(self._on_changed)
        row_rep.addWidget(self.spin_interval)
        lbl_min1 = QLabel("phút")
        lbl_min1.setStyleSheet("font-size: 12px; color: #f1f5f9;")
        row_rep.addWidget(lbl_min1)
        col_rep.addLayout(row_rep)
        f_int_layout.addLayout(col_rep)

        # Jitter column
        col_jit = QVBoxLayout()
        col_jit.setSpacing(2)
        lbl_jit = QLabel("Sai số ngẫu nhiên:")
        lbl_jit.setStyleSheet("font-size: 11px; color: #64748b;")
        col_jit.addWidget(lbl_jit)
        row_jit = QHBoxLayout()
        row_jit.setSpacing(4)
        lbl_plus = QLabel("±")
        lbl_plus.setStyleSheet("font-weight: 700; font-size: 13px; color: #f1f5f9;")
        row_jit.addWidget(lbl_plus)
        self.spin_jitter = QSpinBox()
        self.spin_jitter.setMinimumHeight(30)
        self.spin_jitter.setRange(0, 60)
        self.spin_jitter.setValue(5)
        self.spin_jitter.valueChanged.connect(self._on_changed)
        row_jit.addWidget(self.spin_jitter)
        lbl_min2 = QLabel("phút")
        lbl_min2.setStyleSheet("font-size: 12px; color: #f1f5f9;")
        row_jit.addWidget(lbl_min2)
        col_jit.addLayout(row_jit)
        f_int_layout.addLayout(col_jit)

        l_int.addWidget(self.fields_interval)
        main_layout.addWidget(self.card_interval)

        # =============================================================
        # 2. THEO ĐOÀN QUÂN THU GOM (GATHER)
        # =============================================================
        self.card_gather = QFrame()
        self.card_gather.setObjectName("card_gather")
        l_gat = QVBoxLayout(self.card_gather)
        l_gat.setContentsMargins(10, 10, 10, 10)
        l_gat.setSpacing(4)

        self.radio_gather = QRadioButton("2. Lập lịch tự động")
        self.radio_gather.setStyleSheet("font-weight: 600; font-size: 12.5px; color: #f1f5f9;")
        self.mode_group.addButton(self.radio_gather, 2)
        l_gat.addWidget(self.radio_gather)

        self.sub_gather = QLabel(
            "Tự động tính toán thời hạn theo đoàn quân thu gom và tiến độ nâng cấp công trình "
            "(chọn mốc thời gian sớm nhất)"
        )
        self.sub_gather.setStyleSheet("font-size: 11px; color: #64748b; margin-left: 24px;")
        l_gat.addWidget(self.sub_gather)

        self.fields_gather = QFrame()
        self.fields_gather.setStyleSheet(
            "background-color: rgba(12, 17, 26, 0.6); border-top: 1px solid rgba(37, 51, 71, 0.4); "
            "border-radius: 4px; padding: 8px 10px; margin-top: 4px;"
        )
        f_gat_layout = QVBoxLayout(self.fields_gather)
        f_gat_layout.setContentsMargins(6, 6, 6, 6)
        f_gat_layout.setSpacing(6)

        lbl_fall = QLabel("Thời gian chờ dự phòng: <span style='color: #38bdf8;'>ⓘ</span>")
        lbl_fall.setTextFormat(Qt.TextFormat.RichText)
        lbl_fall.setStyleSheet("font-size: 11px; color: #64748b;")
        f_gat_layout.addWidget(lbl_fall)

        row_wait = QHBoxLayout()
        row_wait.setSpacing(6)
        self.spin_fallback = QSpinBox()
        self.spin_fallback.setMinimumHeight(30)
        self.spin_fallback.setRange(5, 720)
        self.spin_fallback.setValue(60)
        self.spin_fallback.valueChanged.connect(self._on_changed)
        row_wait.addWidget(self.spin_fallback)
        lbl_fall_unit = QLabel("phút")
        lbl_fall_unit.setStyleSheet("font-size: 12px; color: #f1f5f9;")
        row_wait.addWidget(lbl_fall_unit)
        row_wait.addStretch()
        f_gat_layout.addLayout(row_wait)

        lbl_info1 = QLabel("Dùng khi không xác định được thời gian đoàn quân trở về.")
        lbl_info1.setStyleSheet("font-size: 11px; color: #64748b;")
        f_gat_layout.addWidget(lbl_info1)

        tip_gat = QLabel("⚡ Nếu có thời gian trở về: chạy lại ngay khi quân về thành. Nếu không: chạy lại sau 60 phút dự phòng.")
        tip_gat.setStyleSheet("font-size: 10.5px; color: #38bdf8;")
        tip_gat.setWordWrap(True)
        f_gat_layout.addWidget(tip_gat)

        l_gat.addWidget(self.fields_gather)
        main_layout.addWidget(self.card_gather)

        # =============================================================
        # 3. KHUNG GIỜ CỐ ĐỊNH (CRON)
        # =============================================================
        self.card_cron = QFrame()
        self.card_cron.setObjectName("card_cron")
        l_cro = QVBoxLayout(self.card_cron)
        l_cro.setContentsMargins(10, 10, 10, 10)
        l_cro.setSpacing(4)

        self.radio_cron = QRadioButton("3. Khung giờ cố định")
        self.radio_cron.setStyleSheet("font-weight: 600; font-size: 12.5px; color: #f1f5f9;")
        self.mode_group.addButton(self.radio_cron, 3)
        l_cro.addWidget(self.radio_cron)

        sub_cro = QLabel("Thực thi vào các mốc thời gian chỉ định trong ngày")
        sub_cro.setStyleSheet("font-size: 11px; color: #64748b; margin-left: 24px;")
        l_cro.addWidget(sub_cro)

        self.fields_cron = QFrame()
        self.fields_cron.setStyleSheet(
            "background-color: rgba(12, 17, 26, 0.6); border-top: 1px solid rgba(37, 51, 71, 0.4); "
            "border-radius: 4px; padding: 8px 10px; margin-top: 4px;"
        )
        f_cro_layout = QVBoxLayout(self.fields_cron)
        f_cro_layout.setContentsMargins(6, 6, 6, 6)
        f_cro_layout.setSpacing(8)

        # Time pills container
        self.pills_container = QHBoxLayout()
        self.pills_container.setSpacing(6)
        self.pills_container.setAlignment(Qt.AlignmentFlag.AlignLeft)
        f_cro_layout.addLayout(self.pills_container)

        # Inline Add Time Row
        row_add = QHBoxLayout()
        row_add.setSpacing(6)
        self.time_input = QTimeEdit()
        self.time_input.setMinimumHeight(28)
        self.time_input.setDisplayFormat("HH:mm")
        self.time_input.setTime(QTime(21, 0))
        self.time_input.setStyleSheet("width: 80px;")
        row_add.addWidget(self.time_input)

        self.btn_add_time = QPushButton("+ Thêm giờ")
        self.btn_add_time.setMinimumHeight(28)
        self.btn_add_time.setProperty("class", "btn-secondary btn-sm")
        self.btn_add_time.clicked.connect(self._on_add_time_clicked)
        row_add.addWidget(self.btn_add_time)
        row_add.addStretch()
        f_cro_layout.addLayout(row_add)

        tip_cro = QLabel("Nếu chỉ cần chạy 1 lần/ngày, hãy giữ 1 mốc giờ duy nhất.")
        tip_cro.setStyleSheet("font-size: 10.5px; color: #64748b;")
        f_cro_layout.addWidget(tip_cro)

        l_cro.addWidget(self.fields_cron)
        main_layout.addWidget(self.card_cron)

        # Connect radio switches
        self.radio_interval.toggled.connect(self._on_mode_toggled)
        self.radio_gather.toggled.connect(self._on_mode_toggled)
        self.radio_cron.toggled.connect(self._on_mode_toggled)

        self.radio_interval.setChecked(True)
        self._update_gather_availability()
        self._render_cron_pills()
        self._apply_accordion_styles()

    def set_has_gather(self, has_gather: bool):
        """Backward-compatible alias for unified Auto Schedule eligibility."""
        self.set_has_auto_task(has_gather)

    def set_has_auto_task(self, has_auto: bool):
        """Enable Mode 2 when Gather or Building Upgrade can provide an ETA."""
        self.has_gather_task = has_auto
        self._update_gather_availability()

    def _update_gather_availability(self):
        if self.has_gather_task:
            self.radio_gather.setEnabled(True)
            self.sub_gather.setText("Đánh thức và chạy lại toàn bộ kịch bản khi lính về hoặc công trình hoàn thành.")
            self.sub_gather.setStyleSheet("font-size: 11px; color: #64748b; margin-left: 24px;")
        else:
            self.radio_gather.setEnabled(False)
            self.sub_gather.setText("Chỉ cho phép khi kịch bản chứa tác vụ Thu gom hoặc Nâng cấp công trình.")
            self.sub_gather.setStyleSheet("font-size: 11px; color: #ef4444; margin-left: 24px;")
            if self.radio_gather.isChecked():
                self.radio_interval.setChecked(True)
        self._apply_accordion_styles()

    def _apply_accordion_styles(self):
        """Update active/inactive accordion card borders and backgrounds."""
        active_style = (
            "background-color: rgba(22, 31, 46, 0.9); "
            "border: 1px solid rgba(59, 130, 246, 0.4); "
            "border-radius: 6px;"
        )
        inactive_style = (
            "background-color: #1c273a; "
            "border: 1px solid #253347; "
            "border-radius: 6px;"
        )
        disabled_style = (
            "background-color: #161f2e; "
            "border: 1px solid #253347; "
            "border-radius: 6px; "
            "opacity: 0.5;"
        )

        is_int = self.radio_interval.isChecked()
        is_gat = self.radio_gather.isChecked()
        is_cro = self.radio_cron.isChecked()

        self.card_interval.setStyleSheet(active_style if is_int else inactive_style)

        if not self.has_gather_task:
            self.card_gather.setStyleSheet(disabled_style)
        else:
            self.card_gather.setStyleSheet(active_style if is_gat else inactive_style)

        self.card_cron.setStyleSheet(active_style if is_cro else inactive_style)

    def _on_mode_toggled(self):
        is_int = self.radio_interval.isChecked()
        is_gat = self.radio_gather.isChecked()
        is_cro = self.radio_cron.isChecked()

        self.fields_interval.setVisible(is_int)
        self.fields_gather.setVisible(is_gat)
        self.fields_cron.setVisible(is_cro)

        self._apply_accordion_styles()
        self._on_changed()

    def _render_cron_pills(self):
        while self.pills_container.count():
            item = self.pills_container.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        for t_str in sorted(list(set(self.cron_times))):
            pill = CronPill(t_str)
            pill.removed.connect(self._on_remove_time)
            self.pills_container.addWidget(pill)

    def _on_add_time_clicked(self):
        new_time = self.time_input.time().toString("HH:mm")
        if new_time not in self.cron_times:
            self.cron_times.append(new_time)
            self._render_cron_pills()
            self._on_changed()

    def _on_remove_time(self, time_str: str):
        if time_str in self.cron_times:
            self.cron_times.remove(time_str)
            self._render_cron_pills()
            self._on_changed()

    def _on_changed(self):
        self.schedule_changed.emit(self.get_schedule())

    def get_schedule(self) -> Dict[str, Any]:
        """Returns normalized schedule dictionary."""
        if self.radio_gather.isChecked() and self.has_gather_task:
            mode = "GATHER"
        elif self.radio_cron.isChecked():
            mode = "CRON"
        else:
            mode = "INTERVAL"

        return {
            "mode": mode,
            "interval": self.spin_interval.value(),
            "jitter": self.spin_jitter.value(),
            "fallback_wait": self.spin_fallback.value(),
            "cron_times": sorted(list(set(self.cron_times))),
        }

    def set_schedule(self, sched: Dict[str, Any]):
        """Populate schedule controls from dict."""
        mode = str(sched.get("mode", "INTERVAL")).upper()
        interval = sched.get("interval", 29)
        jitter = sched.get("jitter", 5)
        fallback = sched.get("fallback_wait", 60)
        crons = sched.get("cron_times", ["07:05", "12:00", "18:30"])

        self.blockSignals(True)
        self.spin_interval.setValue(int(interval))
        self.spin_jitter.setValue(int(jitter))
        self.spin_fallback.setValue(int(fallback))
        self.cron_times = list(crons) if isinstance(crons, list) else ["07:05"]
        self._render_cron_pills()

        if mode in {"GATHER", "AUTO", "AUTO_SCHEDULE"} and self.has_gather_task:
            self.radio_gather.setChecked(True)
        elif mode == "CRON":
            self.radio_cron.setChecked(True)
        else:
            self.radio_interval.setChecked(True)

        self._on_mode_toggled()
        self.blockSignals(False)

    def get_summary_text(self) -> str:
        """Formats concise Vietnamese schedule summary for badges/tooltips."""
        sched = self.get_schedule()
        mode = sched["mode"]
        if mode == "GATHER":
            return f"Lập lịch tự động (dự phòng {sched['fallback_wait']}m)"
        elif mode == "CRON":
            times = ", ".join(sched["cron_times"]) if sched["cron_times"] else "Chưa chọn giờ"
            return f"Khung giờ: {times}"
        else:
            return f"Chu kỳ {sched['interval']} phút ±{sched['jitter']}m"

    def validate(self) -> Tuple[bool, str]:
        """Validates schedule consistency."""
        if self.radio_gather.isChecked() and not self.has_gather_task:
            return False, "Chế độ Thu gom yêu cầu kịch bản phải chứa tác vụ Thu gom tài nguyên."
        sched = self.get_schedule()
        if sched["mode"] == "CRON" and not sched["cron_times"]:
            return False, "Vui lòng thêm ít nhất một mốc giờ thực thi."
        return True, ""
