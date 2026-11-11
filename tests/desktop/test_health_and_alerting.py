"""
Unit and Integration Tests for Phase 4:
- Device Health Check & Capability Audits (DeviceHealthChecker)
- Enterprise Logging & Zip Archive Exporter (setup_desktop_logging, export_logs_archive)
- Telegram Notification & Emergency Attack Alerts (TelegramService)
"""

import os
import tempfile
import zipfile
import pytest
import numpy as np
from unittest.mock import MagicMock

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.logger import setup_desktop_logging, export_logs_archive
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.services.health_service import DeviceHealthChecker, HealthReport
from aoz_desktop.services.telegram_service import TelegramService
from aoz_desktop.runtime.engine import ExecutionEngine


class MockHealthyAdapter:
    def capture_game_area(self):
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def click(self, x, y):
        pass


class MockBrokenAdapter:
    def capture_game_area(self):
        raise RuntimeError("Capture device lost")

    def click(self, x, y):
        raise RuntimeError("Touch input device unresponsive")


@pytest.fixture
def health_environment():
    with tempfile.TemporaryDirectory() as tmpdir:
        storage_path = os.path.join(tmpdir, "test_health.enc")
        storage = EncryptedLocalStorage(storage_path, machine_id="test-health-machine")
        p_service = ProfileService(storage)

        # Standard healthy profile
        p_healthy = p_service.create_profile("LD Standard", "LDPLAYER", "emu-healthy")
        p_healthy.resolution = (400, 652)
        p_healthy.dpi = 160
        p_service.update_profile(p_healthy)

        # Non-standard profile (triggers warning)
        p_warn = p_service.create_profile("LD NonStd", "LDPLAYER", "emu-warn")
        p_warn.resolution = (720, 1280)
        p_warn.dpi = 240
        p_service.update_profile(p_warn)

        yield storage, p_service, p_healthy, p_warn


def test_device_health_checker_healthy(health_environment):
    storage, p_service, p_healthy, p_warn = health_environment

    checker = DeviceHealthChecker(
        profile_service=p_service,
        device_adapter_factory=lambda prof: MockHealthyAdapter()
    )

    report = checker.check_profile(p_healthy.id)
    assert report.overall_status == "HEALTHY"
    assert report.is_healthy() is True
    assert len(report.checks) == 5
    assert all(c.status == "PASS" for c in report.checks)


def test_device_health_checker_warning_and_failure(health_environment):
    storage, p_service, p_healthy, p_warn = health_environment

    checker = DeviceHealthChecker(
        profile_service=p_service,
        device_adapter_factory=lambda prof: MockHealthyAdapter()
    )

    report_warn = checker.check_profile(p_warn.id)
    assert report_warn.overall_status == "WARNING"
    assert report_warn.is_healthy() is True
    # Verify resolution check flagged WARN
    res_check = next(c for c in report_warn.checks if "phân giải" in c.name)
    assert res_check.status == "WARN"

    # Test with broken adapter -> UNHEALTHY
    broken_checker = DeviceHealthChecker(
        profile_service=p_service,
        device_adapter_factory=lambda prof: MockBrokenAdapter()
    )
    report_fail = broken_checker.check_profile(p_healthy.id)
    assert report_fail.overall_status == "UNHEALTHY"
    assert report_fail.is_healthy() is False


def test_logging_and_zip_archive_export():
    with tempfile.TemporaryDirectory() as tmpdir:
        logs_dir = os.path.join(tmpdir, "logs")
        os.makedirs(logs_dir, exist_ok=True)

        # Create dummy log files
        log_file1 = os.path.join(logs_dir, "aoz_desktop.log")
        log_file2 = os.path.join(logs_dir, "aoz_desktop.2026-10-01.log")
        with open(log_file1, "w", encoding="utf-8") as f:
            f.write("2026-10-01 10:00:00 [INFO] [ENGINE] Initialized.\n")
        with open(log_file2, "w", encoding="utf-8") as f:
            f.write("2026-10-01 09:00:00 [WARNING] [DEVICE] Disconnect retry.\n")

        # Export archive
        zip_path = os.path.join(tmpdir, "archive", "diagnostics.zip")
        count = export_logs_archive(zip_path, logs_dir=logs_dir)

        assert count == 2
        assert os.path.exists(zip_path)

        # Verify ZIP contains both files
        with zipfile.ZipFile(zip_path, "r") as archive:
            names = archive.namelist()
            assert "aoz_desktop.log" in names
            assert "aoz_desktop.2026-10-01.log" in names


def test_telegram_service_scope_filtering_and_persistence(health_environment):
    storage, p_service, p_healthy, p_warn = health_environment

    sent_messages = []
    def mock_poster(url, payload):
        sent_messages.append((url, payload))
        return True

    tele = TelegramService(storage=storage, http_poster=mock_poster)
    tele.save_settings(
        bot_token="test_bot_123",
        chat_id="-100998877",
        scope="FATAL_AND_ATTACK",
        enabled=True
    )

    # Verify settings persisted in EncryptedLocalStorage
    tele_loaded = TelegramService(storage=storage, http_poster=mock_poster)
    assert tele_loaded.bot_token == "test_bot_123"
    assert tele_loaded.chat_id == "-100998877"
    assert tele_loaded.scope == "FATAL_AND_ATTACK"
    assert tele_loaded.enabled is True

    # Test scope filtering: FATAL_AND_ATTACK
    assert tele_loaded.should_alert("FATAL") is True
    assert tele_loaded.should_alert("ATTACK") is True
    assert tele_loaded.should_alert("CYCLE_COMPLETE") is False

    # Send alerts
    tele_loaded.send_alert("FATAL", "Profile Blocked", "Lost ADB connection", sync=True)
    tele_loaded.send_alert("CYCLE_COMPLETE", "Cycle done", "All tasks done", sync=True)
    assert len(sent_messages) == 1
    assert "KHẨN CẤP" in sent_messages[0][1]["text"]

    # Test scope: ALL_CYCLES
    tele_loaded.save_settings("test_bot_123", "-100998877", scope="ALL_CYCLES", enabled=True)
    assert tele_loaded.should_alert("CYCLE_COMPLETE") is True
    tele_loaded.send_alert("CYCLE_COMPLETE", "Cycle done", "All tasks done", sync=True)
    assert len(sent_messages) == 2


def test_execution_engine_telegram_integration(qapp, health_environment):
    storage, p_service, p_healthy, p_warn = health_environment
    s_service = ScriptService(storage)

    sent_alerts = []
    def mock_poster(url, payload):
        sent_alerts.append(payload["text"])
        return True

    tele = TelegramService(storage=storage, http_poster=mock_poster)
    tele.save_settings("token_123", "chat_456", scope="FATAL_AND_ATTACK", enabled=True)

    engine = ExecutionEngine(
        profile_service=p_service,
        script_service=s_service,
        telegram_service=tele,
        device_adapter_factory=lambda prof: MockHealthyAdapter()
    )

    # Test Sentry red border attack dispatch
    engine.trigger_attack_alert(p_healthy.id)
    assert len(sent_alerts) == 1
    assert "BÁO ĐỘNG ĐỎ" in sent_alerts[0]
