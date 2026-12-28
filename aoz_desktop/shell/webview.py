"""
AOZ WebEngine View: Hosts the approved HTML/CSS/JS frontend and bridges to Python.
"""
from __future__ import annotations

import os
import sys
import logging
from pathlib import Path
from typing import Optional

from aoz_desktop.qt_runtime import ensure_qt_runtime

# Register the Qt / QtWebEngine runtime of the running interpreter (see qt_runtime).
ensure_qt_runtime()

try:
    from PySide6.QtCore import QCoreApplication, QUrl
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWebEngineCore import QWebEngineSettings, QWebEngineProfile
    from PySide6.QtWebChannel import QWebChannel
except ImportError:
    try:
        from PyQt6.QtCore import QCoreApplication, QUrl
        from PyQt6.QtWebEngineWidgets import QWebEngineView
        from PyQt6.QtWebEngineCore import QWebEngineSettings, QWebEngineProfile
        from PyQt6.QtWebChannel import QWebChannel
    except ImportError:
        # Fallback dummy class if QtWebEngine is not yet installed
        class QWebEngineView:
            def __init__(self, *args, **kwargs):
                pass
            def setPage(self, *args, **kwargs):
                pass
            def load(self, *args, **kwargs):
                pass
        class QWebChannel:
            def __init__(self, *args, **kwargs):
                pass
            def registerObject(self, *args, **kwargs):
                pass
        class QUrl:
            @staticmethod
            def fromLocalFile(path):
                return path

from aoz_desktop.bridge.aoz_bridge import (
    ProfileBridge,
    ScriptBridge,
    TaskBridge,
    ExecutionBridge,
    DeviceBridge,
    DashboardBridge,
    AlertBridge,
)
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.phone_alert_service import PhoneAlertService
from aoz_desktop.services.default_scripts import seed_default_scripts
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.runtime.engine import ExecutionEngine
from aoz_desktop.runtime.schedule_store import ScheduleStore
from aoz_desktop.runtime.scheduler import PriorityScheduler

logger = logging.getLogger(__name__)


class AOZWebEngineView(QWebEngineView):
    """Encapsulates WebEngine configuration, security settings, and QWebChannel bridge."""

    def __init__(
        self,
        storage: Optional[EncryptedLocalStorage] = None,
        parent=None
    ):
        super().__init__(parent)
        self.storage = storage or EncryptedLocalStorage()
        self.registry = TaskRegistry()
        self.profile_service = ProfileService(self.storage)
        self.script_service = ScriptService(self.storage, registry=self.registry)
        seed_default_scripts(self.script_service)
        self.scheduler = PriorityScheduler()
        self.scheduler.attach_store(ScheduleStore(Path(self.storage.storage_path).parent / "schedule_state.json"))
        self.phone_alerts = PhoneAlertService(self.storage)
        self.engine = ExecutionEngine(
            profile_service=self.profile_service,
            script_service=self.script_service,
            scheduler=self.scheduler,
            telegram_service=self.phone_alerts,
        )
        self.engine.reset_stale_run_states()

        self._init_bridges()
        self._configure_settings()
        self._load_frontend()

    def _init_bridges(self):
        """Instantiate bridge objects and register with QWebChannel."""
        self.channel = QWebChannel(self)

        self.profile_bridge = ProfileBridge(self.profile_service, script_service=self.script_service, engine=self.engine)
        self.script_bridge = ScriptBridge(self.script_service)
        self.task_bridge = TaskBridge(self.registry)
        self.execution_bridge = ExecutionBridge(engine=self.engine)
        self.device_bridge = DeviceBridge(self.profile_service, engine=self.engine)
        self.dashboard_bridge = DashboardBridge(self.profile_service, script_service=self.script_service, engine=self.engine)
        self.alert_bridge = AlertBridge(self.phone_alerts, self.profile_service, engine=self.engine)

        if hasattr(self.channel, 'registerObject'):
            self.channel.registerObject("profile_bridge", self.profile_bridge)
            self.channel.registerObject("script_bridge", self.script_bridge)
            self.channel.registerObject("task_bridge", self.task_bridge)
            self.channel.registerObject("execution_bridge", self.execution_bridge)
            self.channel.registerObject("device_bridge", self.device_bridge)
            self.channel.registerObject("dashboard_bridge", self.dashboard_bridge)
            self.channel.registerObject("alert_bridge", self.alert_bridge)

        if hasattr(self, 'page') and self.page():
            self.page().setWebChannel(self.channel)
        self._stop_viewer_with_the_page()

    def _stop_viewer_with_the_page(self):
        """The live screen view must not outlive the page or the app."""
        if not hasattr(self, "loadStarted"):
            return
        self.loadStarted.connect(self.device_bridge.viewer.close)
        self.renderProcessTerminated.connect(lambda *_: self.device_bridge.viewer.close())
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.device_bridge.viewer.shutdown)

    def _configure_settings(self):
        """Enforce offline security settings on webengine."""
        if hasattr(self, 'settings') and self.settings():
            s = self.settings()
            try:
                # Enable JS, Local file access
                s.setAttribute(QWebEngineSettings.WebAttribute.JavascriptEnabled, True)
                s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
                s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, False)
                s.setAttribute(QWebEngineSettings.WebAttribute.LocalStorageEnabled, True)
            except Exception as e:
                logger.debug("Configuring settings attribute exception: %s", e)

    def _load_frontend(self):
        """Load bundled index.html directly from local file path."""
        web_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "web"))
        index_file = os.path.join(web_dir, "index.html")
        logger.info("Loading AOZ Desktop Frontend from: %s", index_file)
        if hasattr(self, 'load'):
            self.load(QUrl.fromLocalFile(index_file))
