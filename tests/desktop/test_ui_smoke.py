"""
UI Smoke Tests for AOZ Desktop Application using pytest-qt.
Verifies MainWindow instantiation, navigation switching, views rendering, and dialogs.
"""

import os
import tempfile
import pytest
from PyQt6.QtCore import Qt
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.ui.main_window import MainWindow
from aoz_desktop.ui.dialogs.account_override_dialog import AccountOverrideDialog


class MockUiDeviceAdapter:
    def capture_game_area(self):
        import numpy as np
        return np.zeros((652, 400, 3), dtype=np.uint8)
    def click(self, x, y):
        pass


@pytest.fixture
def desktop_app(qtbot, monkeypatch):
    """Fixture providing an isolated MainWindow instance backed by temporary encrypted storage."""
    monkeypatch.setenv("AOZ_DEV_MODE", "1")
    with tempfile.TemporaryDirectory() as tmpdir:
        storage_path = os.path.join(tmpdir, "test_ui.enc")
        storage = EncryptedLocalStorage(storage_path, machine_id="test-ui-machine")
        registry = TaskRegistry()
        p_service = ProfileService(storage)
        s_service = ScriptService(storage, registry)

        window = MainWindow(
            storage=storage,
            profile_service=p_service,
            script_service=s_service,
            device_adapter_factory=lambda prof: MockUiDeviceAdapter()
        )
        qtbot.addWidget(window)
        yield window
        window.engine.stop_all()


def test_main_window_init_and_title(desktop_app):
    assert "AOZ" in desktop_app.windowTitle()
    assert desktop_app.stack.count() == 5
    assert desktop_app.stack.currentIndex() == 0
    assert desktop_app.page_title.text() == "Tổng quan vận hành"


def test_navigation_switching(desktop_app, qtbot):
    # Switch to Profiles (index 1)
    qtbot.mouseClick(desktop_app.btn_nav_profiles, Qt.MouseButton.LeftButton)
    assert desktop_app.stack.currentIndex() == 1
    assert desktop_app.btn_nav_profiles.isChecked()
    assert not desktop_app.btn_nav_overview.isChecked()

    # Switch to Scripts (index 2)
    qtbot.mouseClick(desktop_app.btn_nav_scripts, Qt.MouseButton.LeftButton)
    assert desktop_app.stack.currentIndex() == 2
    assert desktop_app.btn_nav_scripts.isChecked()

    # Switch to Logs (index 3)
    qtbot.mouseClick(desktop_app.btn_nav_logs, Qt.MouseButton.LeftButton)
    assert desktop_app.stack.currentIndex() == 3

    # Switch to Settings (index 4)
    qtbot.mouseClick(desktop_app.btn_nav_settings, Qt.MouseButton.LeftButton)
    assert desktop_app.stack.currentIndex() == 4


def test_overview_batch_actions(desktop_app, qtbot):
    # Test Run All Ready
    qtbot.mouseClick(desktop_app.btn_run_all, Qt.MouseButton.LeftButton)
    profiles = desktop_app.profile_service.list_profiles()
    for p in profiles:
        assert p.status == "RUNNING"

    # Test Stop All
    qtbot.mouseClick(desktop_app.btn_stop_all, Qt.MouseButton.LeftButton)
    profiles = desktop_app.profile_service.list_profiles()
    for p in profiles:
        assert p.status == "IDLE"


def test_overview_phone_only_batch_action(desktop_app, qtbot):
    # Add a phone profile with an account
    phone_p = desktop_app.profile_service.create_profile(
        name="Test Phone 1", device_type="PHONE", device_id="phone-serial-01"
    )
    desktop_app.profile_service.add_farm_account(phone_p.id, "Phone Acc 1", "phone1@aoz.local", "pass")
    phone_p.status = "READY"
    desktop_app.profile_service.update_profile(phone_p)

    # Make sure LDPlayer profiles are IDLE
    ld_profiles = [p for p in desktop_app.profile_service.list_profiles() if p.device_type == "LDPLAYER"]
    for lp in ld_profiles:
        lp.status = "IDLE"
        desktop_app.profile_service.update_profile(lp)

    # Click Run All Phone
    qtbot.mouseClick(desktop_app.btn_run_all_phone, Qt.MouseButton.LeftButton)

    # Verify Phone profile is RUNNING
    updated_phone = desktop_app.profile_service.get_profile(phone_p.id)
    assert updated_phone.status == "RUNNING"

    # Verify LDPlayer profiles were NOT started (still IDLE)
    for lp in ld_profiles:
        updated_lp = desktop_app.profile_service.get_profile(lp.id)
        assert updated_lp.status == "IDLE"

    # Clean up stop
    qtbot.mouseClick(desktop_app.btn_stop_all, Qt.MouseButton.LeftButton)


def test_script_studio_task_interaction(desktop_app, qtbot):
    # Switch to Scripts view
    qtbot.mouseClick(desktop_app.btn_nav_scripts, Qt.MouseButton.LeftButton)
    scripts_view = desktop_app.view_scripts

    assert scripts_view.script_list.count() >= 1
    assert scripts_view.task_flow_list.count() >= 1

    # Select first task in flow
    scripts_view.task_flow_list.setCurrentRow(0)
    assert scripts_view.selected_task_index == 0
    assert scripts_view.config_form.count() > 0


def test_account_override_dialog_load(desktop_app, qtbot):
    profiles = desktop_app.profile_service.list_profiles()
    assert len(profiles) > 0
    p1 = profiles[0]

    dlg = AccountOverrideDialog(
        profile_id=p1.id,
        profile_service=desktop_app.profile_service,
        script_service=desktop_app.script_service,
        registry=desktop_app.registry,
        parent=desktop_app
    )
    qtbot.addWidget(dlg)

    assert dlg.account_list.count() >= 1
    assert dlg.script_queue_list.count() >= 1
