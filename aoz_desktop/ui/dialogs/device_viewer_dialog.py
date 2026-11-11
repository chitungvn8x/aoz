"""
Device Viewer Dialog: Clean device screen viewer modal for LDPlayer and Phone Farm.
"""

from __future__ import annotations

import logging
from typing import Optional
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QFrame, QMessageBox, QSizePolicy
)
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap, QImage

from aoz_desktop.core.models import Profile

logger = logging.getLogger(__name__)


class DeviceViewerDialog(QDialog):
    """Device screen viewer dialog."""

    def __init__(self, profile: Profile, parent: Optional[QWidget] = None):
        super().__init__(parent)
        self.profile = profile
        self.setWindowTitle(f"Màn hình thiết bị: {profile.name}")
        self.setMinimumSize(420, 680)
        self.resize(460, 750)
        self.setup_ui()
        self.refresh_screenshot()

    def setup_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        # Header Info
        head_box = QHBoxLayout()
        info_col = QVBoxLayout()
        lbl_title = QLabel(f"<b>{self.profile.name}</b>")
        lbl_title.setStyleSheet("font-size: 15px; font-weight: 700; color: #f8fafc;")
        lbl_meta = QLabel(f"{self.profile.device_type} · {self.profile.device_id} · {self.profile.resolution}")
        lbl_meta.setStyleSheet("font-size: 12px; color: #94a3b8;")
        info_col.addWidget(lbl_title)
        info_col.addWidget(lbl_meta)
        head_box.addLayout(info_col)
        head_box.addStretch()

        self.btn_refresh = QPushButton("↻ Chụp lại")
        self.btn_refresh.setFixedHeight(32)
        self.btn_refresh.clicked.connect(self.refresh_screenshot)
        head_box.addWidget(self.btn_refresh)

        btn_close = QPushButton("✕")
        btn_close.setFixedSize(28, 28)
        btn_close.clicked.connect(self.close)
        head_box.addWidget(btn_close)
        layout.addLayout(head_box)

        # Screen View Canvas
        self.screen_frame = QFrame()
        self.screen_frame.setStyleSheet(
            "background-color: #020617; border: 2px solid #1e293b; border-radius: 8px;"
        )
        self.screen_frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        frame_layout = QVBoxLayout(self.screen_frame)
        frame_layout.setContentsMargins(8, 8, 8, 8)
        frame_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.lbl_screen = QLabel()
        self.lbl_screen.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_screen.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        frame_layout.addWidget(self.lbl_screen)

        layout.addWidget(self.screen_frame)

        # Status text
        self.lbl_status = QLabel("Đang kết nối thiết bị...")
        self.lbl_status.setStyleSheet("font-size: 11.5px; color: #94a3b8; text-align: center;")
        self.lbl_status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.lbl_status)

    def refresh_screenshot(self):
        self.lbl_status.setText("Đang chụp màn hình...")
        try:
            from aoz_desktop.services.device_factory import DeviceAdapterFactory
            adapter = DeviceAdapterFactory.create_for_profile(self.profile)
            adapter.connect()
            img_arr = adapter.capture_screenshot()

            # img_arr is RGB or BGR numpy array
            import numpy as np
            h, w, ch = img_arr.shape
            bytes_per_line = ch * w
            qimg = QImage(img_arr.data, w, h, bytes_per_line, QImage.Format.Format_BGR888)
            pix = QPixmap.fromImage(qimg)

            # Scale to fit window while preserving aspect ratio
            scaled_pix = pix.scaled(
                self.screen_frame.width() - 20,
                self.screen_frame.height() - 20,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation
            )
            self.lbl_screen.setPixmap(scaled_pix)
            self.lbl_status.setText(f"Cập nhật thành công ({w}x{h}).")

        except Exception as e:
            logger.warning("Device viewer capture failed: %s", e)
            self.lbl_screen.setText(
                f"🖥\n\nKhông thể kết nối trực tiếp đến màn hình:\n{e}\n\n"
                f"Kiểm tra xem thiết bị {self.profile.name} đã bật chưa."
            )
            self.lbl_screen.setStyleSheet("color: #94a3b8; font-size: 12px; text-align: center;")
            self.lbl_status.setText("Chưa kết nối được màn hình.")
