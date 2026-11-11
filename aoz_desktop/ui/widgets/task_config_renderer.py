"""
TaskConfigRenderer -- Dynamic, schema-driven Qt widget for Task parameter configuration.

Inspects Task schema via TaskUiSchemaAdapter and renders standard Qt controls:
- Checkbox for booleans
- Combobox for enums
- SpinBox / DoubleSpinBox for numbers
- LineEdit for strings
Strictly prevents raw identifier leakage. Automatically adapts to future registered tasks.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QCheckBox,
    QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QFormLayout, QFrame
)
from PyQt6.QtCore import Qt, pyqtSignal

from aoz_desktop.core.task_ui_schema_adapter import (
    TaskUiSchemaAdapter, UiFieldDescriptor, UiControlType
)
from aoz_desktop.core.task_registry import TaskRegistry

logger = logging.getLogger(__name__)


class DurationPickerWidget(QWidget):
    """
    3-unit Duration Picker (Hours, Minutes, Seconds) with an explicit auto-read/empty mode.
    Outputs standard HH:MM:SS or empty string when auto mode is selected.
    """
    valueChanged = pyqtSignal(str)

    def __init__(self, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self._is_auto = True

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(4)

        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(6)

        self.spin_hh = QSpinBox()
        self.spin_hh.setRange(0, 23)
        self.spin_hh.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spin_hh.setMinimumHeight(30)
        self.spin_hh.setSuffix(" h")

        self.spin_mm = QSpinBox()
        self.spin_mm.setRange(0, 59)
        self.spin_mm.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spin_mm.setMinimumHeight(30)
        self.spin_mm.setSuffix(" m")

        self.spin_ss = QSpinBox()
        self.spin_ss.setRange(0, 59)
        self.spin_ss.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.spin_ss.setMinimumHeight(30)
        self.spin_ss.setSuffix(" s")

        row1.addWidget(self.spin_hh)
        colon1 = QLabel(":")
        colon1.setStyleSheet("font-weight: bold; color: #94a3b8;")
        row1.addWidget(colon1)
        row1.addWidget(self.spin_mm)
        colon2 = QLabel(":")
        colon2.setStyleSheet("font-weight: bold; color: #94a3b8;")
        row1.addWidget(colon2)
        row1.addWidget(self.spin_ss)

        main_layout.addLayout(row1)

        self.auto_cb = QCheckBox("Tự động đọc thời gian tại mỏ (để trống)")
        self.auto_cb.setStyleSheet("font-size: 11px; color: #94a3b8;")
        self.auto_cb.setChecked(True)
        main_layout.addWidget(self.auto_cb)

        self._update_spin_state(True)

        self.spin_hh.valueChanged.connect(self._on_spin_changed)
        self.spin_mm.valueChanged.connect(self._on_spin_changed)
        self.spin_ss.valueChanged.connect(self._on_spin_changed)
        self.auto_cb.toggled.connect(self._on_auto_toggled)

    def _update_spin_state(self, is_auto: bool):
        self._is_auto = is_auto
        self.spin_hh.setEnabled(not is_auto)
        self.spin_mm.setEnabled(not is_auto)
        self.spin_ss.setEnabled(not is_auto)

    def _on_auto_toggled(self, checked: bool):
        self._update_spin_state(checked)
        if checked:
            self.spin_hh.blockSignals(True)
            self.spin_mm.blockSignals(True)
            self.spin_ss.blockSignals(True)
            self.spin_hh.setValue(0)
            self.spin_mm.setValue(0)
            self.spin_ss.setValue(0)
            self.spin_hh.blockSignals(False)
            self.spin_mm.blockSignals(False)
            self.spin_ss.blockSignals(False)
        self.valueChanged.emit(self.get_value())

    def _on_spin_changed(self):
        if self._is_auto:
            self.auto_cb.blockSignals(True)
            self.auto_cb.setChecked(False)
            self._update_spin_state(False)
            self.auto_cb.blockSignals(False)
        self.valueChanged.emit(self.get_value())

    def get_value(self) -> str:
        if self.auto_cb.isChecked():
            return ""
        return f"{self.spin_hh.value():02d}:{self.spin_mm.value():02d}:{self.spin_ss.value():02d}"

    def set_value(self, val: Any):
        self.blockSignals(True)
        self.auto_cb.blockSignals(True)
        self.spin_hh.blockSignals(True)
        self.spin_mm.blockSignals(True)
        self.spin_ss.blockSignals(True)

        s_val = str(val or "").strip()
        if not s_val:
            self.auto_cb.setChecked(True)
            self.spin_hh.setValue(0)
            self.spin_mm.setValue(0)
            self.spin_ss.setValue(0)
            self._update_spin_state(True)
        else:
            self.auto_cb.setChecked(False)
            self._update_spin_state(False)
            parts = s_val.split(":")
            if len(parts) == 3:
                try:
                    self.spin_hh.setValue(int(parts[0]))
                    self.spin_mm.setValue(int(parts[1]))
                    self.spin_ss.setValue(int(parts[2]))
                except ValueError:
                    pass
            elif len(parts) == 2:
                try:
                    self.spin_hh.setValue(0)
                    self.spin_mm.setValue(int(parts[0]))
                    self.spin_ss.setValue(int(parts[1]))
                except ValueError:
                    pass
            else:
                try:
                    total_s = int(s_val)
                    self.spin_hh.setValue(total_s // 3600)
                    self.spin_mm.setValue((total_s % 3600) // 60)
                    self.spin_ss.setValue(total_s % 60)
                except ValueError:
                    pass

        self.spin_ss.blockSignals(False)
        self.spin_mm.blockSignals(False)
        self.spin_hh.blockSignals(False)
        self.auto_cb.blockSignals(False)
        self.blockSignals(False)

    def text(self) -> str:
        return self.get_value()

    def setText(self, val: Any):
        self.set_value(val)
        self.valueChanged.emit(self.get_value())


class TaskConfigRenderer(QWidget):
    """Reusable schema-driven configuration form for any AOZ business task."""

    config_changed = pyqtSignal(dict)

    def __init__(
        self,
        task_key: str,
        initial_config: Optional[Dict[str, Any]] = None,
        schema: Optional[Dict[str, Any]] = None,
        registry: Optional[TaskRegistry] = None,
        parent: Optional[QWidget] = None,
    ):
        super().__init__(parent)
        self.task_key = task_key
        self.initial_config = initial_config or {}
        self.registry = registry or TaskRegistry()
        self.schema = schema or self.registry.get_task_ui_schema(task_key)

        self.descriptors: List[UiFieldDescriptor] = TaskUiSchemaAdapter.adapt_schema(
            self.task_key, self.schema
        )
        self.controls: Dict[str, QWidget] = {}

        self.setup_ui()
        self.set_config(self.initial_config)

    def setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 4, 0, 4)
        main_layout.setSpacing(10)

        self.form_layout = QFormLayout()
        self.form_layout.setContentsMargins(0, 0, 0, 0)
        self.form_layout.setSpacing(8)
        self.form_layout.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)

        if not self.descriptors:
            empty_lbl = QLabel("Tác vụ chạy tự động theo thiết lập tối ưu.")
            empty_lbl.setStyleSheet("color: #9ca3af; font-size: 12px; font-style: italic; padding: 6px 0;")
            self.form_layout.addRow(empty_lbl)
            main_layout.addLayout(self.form_layout)
            return

        for desc in self.descriptors:
            lbl = QLabel(desc.label_vi + ":")
            lbl.setStyleSheet("font-size: 12px; font-weight: 500; color: #cbd5e1;")
            if desc.help_vi:
                lbl.setToolTip(desc.help_vi)

            widget = self._create_control(desc)
            if getattr(desc, "disabled", False) or "[Đang triển khai]" in desc.label_vi:
                widget.setEnabled(False)
                lbl.setStyleSheet("font-size: 12px; font-weight: 500; color: #6b7280;")
            self.controls[desc.key] = widget
            self.form_layout.addRow(lbl, widget)

        if self.task_key == "gather_task":
            self.gather_warning_lbl = QLabel(
                "Khuyến nghị nhập thời gian khai thác dự kiến để Tool lập lịch ngay sau khi xuất quân. "
                "Nếu để trống, Tool sẽ chờ xe đến mỏ và đọc thời gian thực tế."
            )
            self.gather_warning_lbl.setWordWrap(True)
            self.gather_warning_lbl.setStyleSheet(
                "color: #f59e0b; background-color: rgba(245, 158, 11, 0.1); "
                "border: 1px solid rgba(245, 158, 11, 0.25); border-radius: 4px; padding: 6px 8px; font-size: 11px;"
            )
            self.form_layout.addRow(self.gather_warning_lbl)

        main_layout.addLayout(self.form_layout)

    def _create_control(self, desc: UiFieldDescriptor) -> QWidget:
        if desc.control_type == UiControlType.CHECKBOX:
            cb = QCheckBox()
            cb.setStyleSheet("font-size: 12px;")
            if desc.help_vi:
                cb.setToolTip(desc.help_vi)
            cb.toggled.connect(self._on_control_changed)
            return cb

        elif desc.control_type == UiControlType.SELECT:
            combo = QComboBox()
            combo.setMinimumHeight(32)
            combo.setStyleSheet("font-size: 12px;")
            for raw_val, display_label in (desc.options or []):
                combo.addItem(display_label, raw_val)
            combo.currentIndexChanged.connect(self._on_control_changed)
            return combo

        elif desc.control_type == UiControlType.INTEGER:
            spin = QSpinBox()
            spin.setMinimumHeight(32)
            spin.setStyleSheet("font-size: 12px;")
            spin.setMinimum(int(desc.min_value if desc.min_value is not None else 0))
            spin.setMaximum(int(desc.max_value if desc.max_value is not None else 9999))
            spin.setSingleStep(int(desc.step if desc.step is not None else 1))
            spin.valueChanged.connect(self._on_control_changed)
            return spin

        elif desc.control_type == UiControlType.FLOAT:
            dspin = QDoubleSpinBox()
            dspin.setMinimumHeight(32)
            dspin.setStyleSheet("font-size: 12px;")
            dspin.setMinimum(float(desc.min_value if desc.min_value is not None else 0.0))
            dspin.setMaximum(float(desc.max_value if desc.max_value is not None else 999.0))
            dspin.setSingleStep(float(desc.step if desc.step is not None else 0.5))
            dspin.valueChanged.connect(self._on_control_changed)
            return dspin

        elif desc.key in ("estimated_gather_time", "estimated_harvest_time") or getattr(desc, "control_type", None) == UiControlType.TIME:
            duration_widget = DurationPickerWidget()
            duration_widget.valueChanged.connect(lambda _: self._on_control_changed())
            return duration_widget

        else:
            line = QLineEdit()
            line.setMinimumHeight(32)
            line.setStyleSheet("font-size: 12px;")
            line.textChanged.connect(self._on_control_changed)
            return line

    def _on_control_changed(self):
        current = self.get_config()
        if hasattr(self, "gather_warning_lbl") and self.gather_warning_lbl:
            val = str(current.get("estimated_gather_time", "")).strip()
            self.gather_warning_lbl.setVisible(not bool(val))
        self.config_changed.emit(current)

    def get_config(self) -> Dict[str, Any]:
        """Read all current values from UI controls."""
        cfg: Dict[str, Any] = {}
        for desc in self.descriptors:
            widget = self.controls.get(desc.key)
            if not widget:
                continue

            if isinstance(widget, DurationPickerWidget):
                cfg[desc.key] = widget.get_value()
            elif desc.control_type == UiControlType.CHECKBOX:
                cfg[desc.key] = bool(widget.isChecked())
            elif desc.control_type == UiControlType.SELECT:
                cfg[desc.key] = widget.currentData()
            elif desc.control_type in (UiControlType.INTEGER, UiControlType.FLOAT):
                cfg[desc.key] = widget.value()
            else:
                cfg[desc.key] = widget.text().strip()

        return cfg

    def set_config(self, config: Dict[str, Any]):
        """Populate controls with values, falling back to schema defaults."""
        for desc in self.descriptors:
            widget = self.controls.get(desc.key)
            if not widget:
                continue

            # Determine value: config value -> default_value
            val = config.get(desc.key)
            if val is None:
                val = desc.default_value

            widget.blockSignals(True)
            if isinstance(widget, DurationPickerWidget):
                widget.set_value(val)
            elif desc.control_type == UiControlType.CHECKBOX:
                widget.setChecked(bool(val))
            elif desc.control_type == UiControlType.SELECT:
                idx = widget.findData(val)
                if idx >= 0:
                    widget.setCurrentIndex(idx)
                else:
                    idx_text = widget.findText(str(val))
                    if idx_text >= 0:
                        widget.setCurrentIndex(idx_text)
            elif desc.control_type in (UiControlType.INTEGER, UiControlType.FLOAT):
                try:
                    widget.setValue(float(val) if desc.control_type == UiControlType.FLOAT else int(val))
                except (ValueError, TypeError):
                    pass
            else:
                widget.setText(str(val) if val is not None else "")
            widget.blockSignals(False)

        if hasattr(self, "gather_warning_lbl") and self.gather_warning_lbl:
            val = str(self.get_config().get("estimated_gather_time", "")).strip()
            self.gather_warning_lbl.setVisible(not bool(val))

    def reset_to_default(self):
        """Restore all controls to schema default values."""
        defaults = {desc.key: desc.default_value for desc in self.descriptors}
        self.set_config(defaults)
        self.config_changed.emit(self.get_config())

    def has_user_settings(self) -> bool:
        """Returns True if there is at least 1 editable parameter."""
        return len(self.descriptors) > 0
