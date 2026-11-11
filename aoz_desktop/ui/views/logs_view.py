"""
Logs View: Real-time telemetry, diagnostic events and log exporter.
"""

from datetime import datetime
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QPlainTextEdit, QFileDialog, QMessageBox
)
from aoz_desktop.core.localization import tr


class LogsView(QWidget):
    """Activity logs and diagnostic event viewer."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setup_ui()
        self.seed_demo_logs()

    def setup_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(20, 20, 20, 20)
        main_layout.setSpacing(12)

        # Toolbar
        tb_layout = QHBoxLayout()
        tb_layout.setSpacing(10)

        self.profile_combo = QComboBox()
        self.profile_combo.addItem(tr("filter_all_profiles"))
        tb_layout.addWidget(self.profile_combo)

        self.level_combo = QComboBox()
        self.level_combo.addItems([tr("filter_all_levels"), "INFO", "WARNING", "ERROR"])
        tb_layout.addWidget(self.level_combo)

        tb_layout.addStretch()

        self.btn_clear = QPushButton("Xóa màn hình")
        self.btn_clear.clicked.connect(self.clear_logs)
        tb_layout.addWidget(self.btn_clear)

        self.btn_export = QPushButton(tr("btn_export_logs"))
        self.btn_export.setProperty("class", "btn-primary")
        self.btn_export.clicked.connect(self.export_logs)
        tb_layout.addWidget(self.btn_export)

        main_layout.addLayout(tb_layout)

        # Log Viewer
        self.log_text = QPlainTextEdit()
        self.log_text.setReadOnly(True)
        main_layout.addWidget(self.log_text)

    def append_log(self, level: str, tag: str, message: str):
        now = datetime.now().strftime("%H:%M:%S")
        line = f"[{now}] [{level.upper()}] [{tag}] {message}"
        self.log_text.appendPlainText(line)

    def clear_logs(self):
        self.log_text.clear()

    def export_logs(self):
        filename, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Xuất nhật ký chẩn đoán",
            f"aoz_logs_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip",
            "Zip Archive (*.zip);;Text Files (*.txt)"
        )
        if filename:
            try:
                if filename.endswith(".zip"):
                    from aoz_desktop.core.logger import export_logs_archive
                    count = export_logs_archive(filename)
                    QMessageBox.information(
                        self, "Thành công",
                        f"Đã đóng gói {count} tệp nhật ký thành công vào kho lưu trữ:\n{filename}"
                    )
                else:
                    with open(filename, "w", encoding="utf-8") as f:
                        f.write(self.log_text.toPlainText())
                    QMessageBox.information(self, "Thành công", f"Đã xuất nhật ký ra:\n{filename}")
            except Exception as e:
                QMessageBox.critical(self, "Lỗi", f"Không thể lưu file: {e}")

    def seed_demo_logs(self):
        self.append_log("INFO", "ENGINE", "AOZ Desktop Pro initialized successfully.")
        self.append_log("INFO", "STORAGE", "Encrypted local storage loaded. Machine GUID verified.")
        self.append_log("INFO", "DEVICE", "Ready for device binding.")
