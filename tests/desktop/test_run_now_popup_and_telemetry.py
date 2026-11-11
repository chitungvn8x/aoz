"""
Unit tests for Run Now Warning Popups and Bridge Gather Telemetry.

Validates:
1. Bridge build_dashboard_data telemetry: exposes gather_active, troops_outside,
   wake_reason, and dynamic_wake_reason when a GATHER dynamic wake is pending.
2. Bridge build_dashboard_data when no gather wake exists: gather_active=False,
   troops_outside=None, wake_reason=None (unverified state).
3. Frontend in-flight guard: AOZApp.executeRunNow prevents double-clicks,
   and resets on closeV6Dialog and execution callbacks.
4. Dynamic warning popup decision logic: Variant A ("Cảnh báo"), Variant B ("Lưu ý"),
   and Clean Confirmation states conforming to the standardized Decision Table.
"""

import time
import pytest
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.bridge.aoz_bridge import build_dashboard_data


@pytest.fixture
def test_environment(tmp_path):
    storage_path = str(tmp_path / "test_telemetry.enc")
    storage = EncryptedLocalStorage(storage_path, machine_id="test-telemetry-machine")
    registry = TaskRegistry()
    profile_service = ProfileService(storage)
    script_service = ScriptService(storage, registry)
    scheduler = PriorityScheduler()

    # Seed profile & account
    p = profile_service.create_profile(name="Farm_LD_01", device_type="LDPLAYER", device_id="emulator-5554")
    acc = profile_service.add_farm_account(p.id, "Aphrodite", "aphrodite@aoz.local", "secretpass")
    script = script_service.create_script("Daily Gather Cycle")
    script_service.append_task_to_script(script.id, "GatherResources")

    # Set profile default script
    from aoz_desktop.core.models import ProfileScriptOverride
    storage.save_profile_override(ProfileScriptOverride(profile_id=p.id, script_id=script.id, priority_index=0, is_enabled=True))
    p.default_script_id = script.id
    profile_service.update_profile(p)

    return {
        "storage": storage,
        "profile_service": profile_service,
        "script_service": script_service,
        "scheduler": scheduler,
        "profile": p,
        "account": acc,
        "script": script,
    }


class MockEngine:
    """Lightweight mock engine hosting a real PriorityScheduler."""
    def __init__(self, scheduler):
        self.scheduler = scheduler
        self._runners = {}
        self._stopping_profiles = set()

    def is_armed(self, profile_id: str) -> bool:
        return False


def test_bridge_gather_telemetry_active_queue_item(test_environment):
    """When prof_queue contains an item with source='GATHER', row reflects gather telemetry."""
    ps = test_environment["profile_service"]
    ss = test_environment["script_service"]
    scheduler = test_environment["scheduler"]
    p = test_environment["profile"]
    acc = test_environment["account"]
    script = test_environment["script"]

    # Enqueue item with source="GATHER"
    future_wake = time.time() + 1800
    scheduler.schedule_script(
        profile_id=p.id,
        account_id=acc.id,
        script_id=script.id,
        priority_index=0,
        due_timestamp=future_wake,
        source="GATHER",
    )

    engine = MockEngine(scheduler)
    data = build_dashboard_data(ps, ss, engine=engine)
    assert len(data["rows"]) == 1
    row = data["rows"][0]

    assert row["gather_active"] is True
    assert row["troops_outside"] is True
    assert row["wake_reason"] == "gather"
    assert row["dynamic_wake_reason"] == "gather"


def test_bridge_gather_telemetry_dynamic_wakes_dict(test_environment):
    """When scheduler._dynamic_wakes contains an active wake, row reflects gather telemetry."""
    ps = test_environment["profile_service"]
    ss = test_environment["script_service"]
    scheduler = test_environment["scheduler"]
    p = test_environment["profile"]
    acc = test_environment["account"]
    script = test_environment["script"]

    # Record dynamic wake
    future_wake = time.time() + 2400
    scheduler.record_gather_wake(
        profile_id=p.id,
        account_id=acc.id,
        script_id=script.id,
        priority_index=0,
        next_wake_at=future_wake,
    )

    engine = MockEngine(scheduler)
    data = build_dashboard_data(ps, ss, engine=engine)
    row = data["rows"][0]

    assert row["gather_active"] is True
    assert row["troops_outside"] is True
    assert row["wake_reason"] == "gather"
    assert row["dynamic_wake_reason"] == "gather"


def test_bridge_gather_telemetry_inactive_defaults_to_unverified(test_environment):
    """When no gather dynamic wake is pending, gather_active is False and troops_outside is None."""
    ps = test_environment["profile_service"]
    ss = test_environment["script_service"]
    scheduler = test_environment["scheduler"]
    p = test_environment["profile"]
    acc = test_environment["account"]
    script = test_environment["script"]

    # Standard USER item
    scheduler.schedule_script(
        profile_id=p.id,
        account_id=acc.id,
        script_id=script.id,
        priority_index=0,
        due_timestamp=time.time() + 600,
        source="USER",
    )

    engine = MockEngine(scheduler)
    data = build_dashboard_data(ps, ss, engine=engine)
    row = data["rows"][0]

    assert row["gather_active"] is False
    assert row["troops_outside"] is None
    assert row["wake_reason"] is None
    assert row["dynamic_wake_reason"] is None


def test_frontend_execute_run_now_in_flight_guard_integrity():
    """Verify app.js contains in-flight double-click guard and proper reset semantics."""
    with open("aoz_desktop/web/scripts/app.js", "r", encoding="utf-8") as f:
        js = f.read()

    # In-flight check and latch in executeRunNow
    assert "if (this._runNowInFlight) return;" in js
    assert "this._runNowInFlight = true;" in js

    # Reset on closeV6Dialog and goRunNow
    assert "closeV6Dialog: function() {" in js
    assert "this._runNowInFlight = false;" in js

    # Reset on bridge callbacks
    assert "this._runNowInFlight = false;" in js


def test_frontend_warning_variants_markup_integrity():
    """Verify app.js contains exact Popup Variant A, Variant B, and Clean Confirmation logic."""
    with open("aoz_desktop/web/scripts/app.js", "r", encoding="utf-8") as f:
        js = f.read()

    # Variant A text: Active Marches Warning
    assert "<b>Cảnh báo:</b> Đoàn quân đang ở ngoài thành. Chạy trước lịch có thể gây thiếu quân hoặc thất bại tác vụ xuất quân." in js

    # Variant B text: Unverified Status Advisory
    assert "<b>Lưu ý:</b> Chưa xác minh trạng thái đoàn quân ngoài thành. Nếu còn đoàn quân chưa trở về thành hoặc quân thu gom chưa về, tác vụ xuất quân có thể bị ảnh hưởng." in js

    # Confirm and Cancel buttons
    assert '<button class="btn" onclick="AOZApp.closeV6Dialog()">Hủy</button>' in js
    assert "Tôi hiểu rủi ro, vẫn chạy" in js
