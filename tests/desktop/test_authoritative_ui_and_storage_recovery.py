"""Regression coverage for the V4.6 shell and first-run storage recovery."""
from __future__ import annotations

import hashlib
import os
import sys
import types

import pytest
from cryptography.fernet import InvalidToken

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import app_desktop

# Import WebEngine before pytest creates QApplication.  The production launcher
# performs the same bootstrap in main().
app_desktop._ensure_qt_dll_directories()

from aoz_desktop.core.storage import EncryptedLocalStorage, get_hardware_machine_id
from aoz_desktop.shell.main_window import AOZMainWindow
from aoz_desktop.shell.webview import AOZWebEngineView
from aoz_desktop.ui.main_window import MainWindow


def _close_window(window, qapp) -> None:
    from PyQt6 import sip

    if hasattr(window, "tray_icon"):
        window.tray_icon.hide()
    window.close()
    webview = getattr(window, "webview", None)
    for name in (
        "profile_bridge",
        "script_bridge",
        "task_bridge",
        "execution_bridge",
        "device_bridge",
        "dashboard_bridge",
    ):
        bridge = getattr(webview, name, None)
        if bridge is None:
            continue
        shutdown = getattr(bridge, "shutdown", None)
        if shutdown is not None:
            shutdown()
        try:
            bridge.destroyed.disconnect()
        except (RuntimeError, TypeError):
            pass
        sip.delete(bridge)
    sip.delete(window)
    qapp.processEvents()


def test_authoritative_webengine_ui_default_launch(qapp, tmp_path, monkeypatch):
    storage_path = tmp_path / "authoritative.enc"
    monkeypatch.setenv("AOZ_STORAGE_PATH", str(storage_path))

    window = app_desktop._create_main_window(
        use_legacy=False,
        logger=app_desktop.logging.getLogger(__name__),
    )
    try:
        assert isinstance(window, AOZMainWindow)
        assert isinstance(window.webview, AOZWebEngineView)
        assert window.centralWidget() is window.webview
    finally:
        _close_window(window, qapp)


def test_legacy_ui_explicit_flag(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("AOZ_STORAGE_PATH", str(tmp_path / "legacy.enc"))

    window = app_desktop._create_main_window(
        use_legacy=True,
        logger=app_desktop.logging.getLogger(__name__),
    )
    try:
        assert isinstance(window, MainWindow)
        assert not isinstance(window, AOZMainWindow)
    finally:
        _close_window(window, qapp)


def test_first_run_storage_clean_creation(tmp_path):
    storage_path = tmp_path / "first-run.enc"
    assert not storage_path.exists()

    storage = EncryptedLocalStorage(
        storage_path=storage_path,
        machine_id="machine-first-run",
    )
    storage.save_raw_setting("created", True)

    assert storage_path.is_file()
    assert b'"created"' not in storage_path.read_bytes()
    reloaded = EncryptedLocalStorage(
        storage_path=storage_path,
        machine_id="machine-first-run",
    )
    assert reloaded.load_raw_setting("created") is True


def test_first_run_foreign_storage_backup_and_recovery(
    qapp,
    tmp_path,
    monkeypatch,
):
    storage_path = tmp_path / "foreign.enc"
    foreign_storage = EncryptedLocalStorage(
        storage_path=storage_path,
        machine_id="machine-a",
    )
    foreign_storage.save_raw_setting("foreign-secret", "preserve-me")
    foreign_bytes = storage_path.read_bytes()

    with pytest.raises(InvalidToken):
        EncryptedLocalStorage(
            storage_path=storage_path,
            machine_id="machine-b",
        )

    monkeypatch.setenv("AOZ_STORAGE_PATH", str(storage_path))
    monkeypatch.setattr(
        "aoz_desktop.core.storage.get_hardware_machine_id",
        lambda: "machine-b",
    )
    window = AOZMainWindow()
    try:
        backups = list(
            tmp_path.glob("foreign.enc.foreign_or_corrupt_*.bak")
        )
        assert len(backups) == 1
        assert backups[0].read_bytes() == foreign_bytes
        assert storage_path.is_file()
        assert storage_path.read_bytes() != foreign_bytes
        assert window.storage.load_raw_setting("foreign-secret") is None
        assert window.storage.recovery_metadata == {
            "backup_path": str(backups[0]),
            "sha256": hashlib.sha256(foreign_bytes).hexdigest(),
            "size": len(foreign_bytes),
            "reason": "",
        }
    finally:
        _close_window(window, qapp)


def test_subsequent_run_loads_recovered_storage(tmp_path):
    storage_path = tmp_path / "recovered.enc"
    foreign_storage = EncryptedLocalStorage(
        storage_path=storage_path,
        machine_id="machine-a",
    )
    foreign_storage.save_raw_setting("machine", "a")

    recovered = EncryptedLocalStorage(
        storage_path=storage_path,
        machine_id="machine-b",
        allow_recovery_on_invalid_token=True,
    )
    recovered.save_raw_setting("machine", "b")
    backups_after_recovery = list(
        tmp_path.glob("recovered.enc.foreign_or_corrupt_*.bak")
    )
    assert len(backups_after_recovery) == 1

    subsequent = EncryptedLocalStorage(
        storage_path=storage_path,
        machine_id="machine-b",
    )
    assert subsequent.load_raw_setting("machine") == "b"
    assert list(tmp_path.glob("recovered.enc.foreign_or_corrupt_*.bak")) == (
        backups_after_recovery
    )


def test_recovery_aborts_if_backup_hash_verification_fails(tmp_path, monkeypatch):
    storage_path = tmp_path / "must-survive.enc"
    foreign_storage = EncryptedLocalStorage(
        storage_path=storage_path,
        machine_id="machine-a",
    )
    foreign_storage.save_raw_setting("irreplaceable", True)
    original_bytes = storage_path.read_bytes()

    import aoz_desktop.core.storage as storage_module

    original_copyfileobj = storage_module.shutil.copyfileobj

    def corrupt_backup(source, destination):
        original_copyfileobj(source, destination)
        destination.write(b"corruption-after-copy")

    monkeypatch.setattr(storage_module.shutil, "copyfileobj", corrupt_backup)

    with pytest.raises(RuntimeError, match="^Backup verification failed$"):
        EncryptedLocalStorage(
            storage_path=storage_path,
            machine_id="machine-b",
            allow_recovery_on_invalid_token=True,
        )

    assert storage_path.read_bytes() == original_bytes


def test_hardware_machine_id_ignores_random_multicast_nodes(monkeypatch):
    registry_accesses = []

    class FakeKey:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    fake_winreg = types.SimpleNamespace(
        HKEY_LOCAL_MACHINE=object(),
        KEY_READ=0x20019,
        KEY_WOW64_64KEY=0x0100,
    )

    def open_key(root, path, reserved, access):
        registry_accesses.append((root, path, reserved, access))
        return FakeKey()

    fake_winreg.OpenKey = open_key
    fake_winreg.QueryValueEx = lambda key, name: ("stable-guid", 1)
    random_nodes = iter((0x010000000001, 0x010000000002))

    monkeypatch.setitem(sys.modules, "winreg", fake_winreg)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr("aoz_desktop.core.storage.uuid.getnode", lambda: next(random_nodes))
    monkeypatch.setattr("aoz_desktop.core.storage.platform.node", lambda: "host")
    monkeypatch.setattr("aoz_desktop.core.storage.platform.machine", lambda: "AMD64")

    first = get_hardware_machine_id()
    second = get_hardware_machine_id()

    assert first == second == "stable-guid:NO_STABLE_MAC:host:AMD64"
    assert all(
        access == fake_winreg.KEY_READ | fake_winreg.KEY_WOW64_64KEY
        for _, _, _, access in registry_accesses
    )
