"""
AOZ WebEngine Shell Main Window

Hosts AOZWebEngineView inside a native desktop shell.
"""
import logging
from typing import Optional

from aoz_desktop.qt_bootstrap import configure_pyqt6

configure_pyqt6(eager_webengine=True)

from cryptography.fernet import InvalidToken
from PyQt6.QtWidgets import QMainWindow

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

        if storage is None:
            try:
                self.storage = EncryptedLocalStorage()
            except InvalidToken:
                logger.warning(
                    "Primary storage cannot be decrypted with this machine's key "
                    "(InvalidToken). Recovering safely with backup."
                )
                self.storage = EncryptedLocalStorage(
                    allow_recovery_on_invalid_token=True
                )
        else:
            self.storage = storage
        self.webview = AOZWebEngineView(storage=self.storage, parent=self)
        self.setCentralWidget(self.webview)

        logger.info("AOZMainWindow initialized with WebEngine presentation layer.")
