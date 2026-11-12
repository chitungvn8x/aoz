"""Real first-run desktop acceptance coverage for the Windows installer."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from pathlib import Path

from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import GAMEPLAY_TASK_KEYS, TASK_CLASS_MAPPING, TaskRegistry
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.ui.main_window import MainWindow
from entry_recovery import EntryRecovery
from switch_account_task import SwitchAccountTask


REPO_ROOT = Path(__file__).resolve().parents[2]
SCREENSHOT_PATH = REPO_ROOT / "screenshots" / "real_first_run_gui.png"
EXPECTED_GAMEPLAY_TASKS = {
    "gather_task",
    "monster_task",
    "quest_task",
    "city_harvest_task",
    "alliance_help_task",
    "commander_skill_task",
    "army_task",
    "read_email_task",
    "officer_recruit_task",
    "bio_exploration_task",
    "alliance_tech_task",
    "building_upgrade_task",
    "wounded_healing_task",
}


def test_real_first_run_gui_registry_storage_and_clean_shutdown(qapp, tmp_path, monkeypatch):
    assert isinstance(qapp, QApplication)
    storage_path = tmp_path / "first-run-storage.enc"
    monkeypatch.setenv("AOZ_STORAGE_PATH", str(storage_path))
    monkeypatch.delenv("AOZ_DEV_MODE", raising=False)

    registry = TaskRegistry()
    # ``get_available_tasks`` is the current TaskRegistry all-gameplay API.
    registered = {task.key for task in registry.get_available_tasks()}
    assert set(GAMEPLAY_TASK_KEYS) == EXPECTED_GAMEPLAY_TASKS
    assert registered == EXPECTED_GAMEPLAY_TASKS

    # Load all three installer-critical core services through their production
    # classes/contracts. Only switch-account is task-registry addressable.
    assert TASK_CLASS_MAPPING["switch_account_task"] == (
        "switch_account_task",
        "SwitchAccountTask",
    )
    assert SwitchAccountTask.__name__ == "SwitchAccountTask"
    assert EntryRecovery.__name__ == "EntryRecovery"
    assert PriorityScheduler.__name__ == "PriorityScheduler"

    storage = EncryptedLocalStorage(machine_id="real-first-run-test-machine")
    profiles = ProfileService(storage)
    scripts = ScriptService(storage, registry)
    profile = profiles.create_profile(
        name="First Run Phone", device_type="PHONE", device_id="first-run-device"
    )
    profile.status = "READY"
    profiles.update_profile(profile)
    account = profiles.add_farm_account(
        profile.id, "First Run Account", "first-run@example.test", "test-secret"
    )
    script = scripts.create_script("First Run Cycle", schedule_config={"interval_minutes": 30})
    scripts.append_task_to_script(script.id, "quest_task")
    assert storage_path.is_file()

    reloaded = EncryptedLocalStorage(machine_id="real-first-run-test-machine")
    assert reloaded.get_profile(profile.id).name == "First Run Phone"
    assert reloaded.get_account(account.id).account_name == "First Run Account"
    assert reloaded.get_script(script.id).name == "First Run Cycle"

    baseline_threads = {thread.ident for thread in threading.enumerate() if thread.is_alive()}
    window = MainWindow(
        storage=storage,
        profile_service=profiles,
        script_service=scripts,
        device_adapter_factory=lambda _profile: object(),
    )
    window.resize(1200, 780)
    window.show()
    qapp.processEvents()
    render_wait = QEventLoop()
    QTimer.singleShot(250, render_wait.quit)
    render_wait.exec()

    SCREENSHOT_PATH.parent.mkdir(parents=True, exist_ok=True)
    pixmap = window.grab()
    assert not pixmap.isNull()
    assert pixmap.save(str(SCREENSHOT_PATH), "PNG")
    assert SCREENSHOT_PATH.stat().st_size > 10_000

    if hasattr(window, "view_settings"):
        window.view_settings.chk_tray.setChecked(False)
    if hasattr(window, "tray_icon"):
        window.tray_icon.hide()
    window.close()
    window.deleteLater()
    qapp.processEvents()
    assert not window.isVisible()
    leaked = [
        thread
        for thread in threading.enumerate()
        if thread.is_alive() and not thread.daemon and thread.ident not in baseline_threads
    ]
    assert leaked == []


def test_scheduler_engine_mock_e2e_exits_cleanly(tmp_path):
    basetemp = tmp_path / "scheduler-e2e-pytest"
    env = os.environ.copy()
    env["AOZ_STORAGE_PATH"] = str(tmp_path / "scheduler-parent-storage.enc")
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(REPO_ROOT / "tests" / "desktop" / "test_scheduler_e2e_mock.py"),
            "-q",
            f"--basetemp={basetemp}",
        ],
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode == 0, output
    assert "3 passed" in output
