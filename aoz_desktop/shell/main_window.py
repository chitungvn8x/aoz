"""
AOZ WebEngine Shell Main Window

Hosts AOZWebEngineView inside a native desktop shell.
"""
import sys
import os
import logging
from typing import Optional

# Ensure PyQt6 and QtWebEngine binaries and resources are registered on Windows
if sys.platform == "win32":
    _user_pyqt6 = os.path.expanduser(r"~\AppData\Roaming\Python\Python313\site-packages\PyQt6\Qt6")
    _sys_pyqt6 = r"C:\Program Files\Python313\Lib\site-packages\PyQt6\Qt6"
    for _base in [_user_pyqt6, _sys_pyqt6]:
        _proc = os.path.join(_base, "bin", "QtWebEngineProcess.exe")
        _res = os.path.join(_base, "resources")
        _loc = os.path.join(_base, "translations", "qtwebengine_locales")
        if os.path.isfile(_proc):
            os.environ.setdefault("QTWEBENGINEPROCESS_PATH", _proc)
        if os.path.isdir(_res):
            os.environ.setdefault("QTWEBENGINE_RESOURCES_PATH", _res)
        if os.path.isdir(_loc):
            os.environ.setdefault("QTWEBENGINE_LOCALES_PATH", _loc)

    for _d in [
        os.path.join(_user_pyqt6, "bin"),
        os.path.join(_sys_pyqt6, "bin"),
    ]:
        if os.path.isdir(_d):
            if hasattr(os, "add_dll_directory"):
                try:
                    os.add_dll_directory(_d)
                except Exception:
                    pass
            os.environ["PATH"] = _d + os.path.pathsep + os.environ.get("PATH", "")

from PyQt6.QtWidgets import QMainWindow, QWidget, QVBoxLayout
from PyQt6.QtGui import QIcon
from PyQt6.QtCore import Qt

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
