"""
AOZ WebEngine Shell Main Window

Hosts AOZWebEngineView inside a native desktop shell.
"""
import sys
import os
import logging
from typing import Optional

from aoz_desktop.qt_runtime import ensure_qt_runtime

# Register the Qt / QtWebEngine runtime of the running interpreter (see qt_runtime).
ensure_qt_runtime()

try:
    from PySide6.QtWidgets import QMainWindow, QWidget, QVBoxLayout
    from PySide6.QtGui import QIcon
    from PySide6.QtCore import Qt
except ImportError:
    try:
        from PyQt6.QtWidgets import QMainWindow, QWidget, QVBoxLayout
        from PyQt6.QtGui import QIcon
        from PyQt6.QtCore import Qt
    except ImportError:
        class QMainWindow:
            def __init__(self, *args, **kwargs):
                pass
            def setWindowTitle(self, *args):
                pass
            def resize(self, *args):
                pass
            def setMinimumSize(self, *args):
                pass
            def setCentralWidget(self, *args):
                pass

from aoz_desktop.shell.webview import AOZWebEngineView
from aoz_desktop.core.storage import EncryptedLocalStorage

logger = logging.getLogger(__name__)


class AOZMainWindow(QMainWindow):
    """Main desktop window hosting WebEngine view."""

    def __init__(self, storage: Optional[EncryptedLocalStorage] = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("AOZ Automation Pro Desktop")
        self.resize(1440, 900)
        self.setMinimumSize(1280, 720)

        self.storage = storage or EncryptedLocalStorage()
        self.webview = AOZWebEngineView(storage=self.storage, parent=self)
        self.setCentralWidget(self.webview)

        logger.info("AOZMainWindow initialized with WebEngine presentation layer.")
