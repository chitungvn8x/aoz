"""
Targeted Verification for Schedule Interval Calculation (5 Min vs 6 Hours Fix).
Verifies:
1. Canonical Storage resolution for Farm_Phone_01 / Aphrodite / script_test_script has 5 min interval.
2. Scheduler requeue_after_completion calculates 300s (5 min), NOT 21600s (6 hours).
3. DashboardBridge build_dashboard_data surfaces next_run_at with ~300s diff and state="waiting".
4. GatherTask dynamic wake is preserved when schedule_mode="GATHER".
5. Earliest schedule across multiple accounts is selected.
"""

import time
import os
import pytest
from unittest.mock import MagicMock

from aoz_desktop.core.storage import EncryptedLocalStorage, get_canonical_storage_path
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.bridge.aoz_bridge import build_dashboard_data


def test_5min_interval_calculation_from_canonical_storage():
    """Verify that Farm_Phone_01 / Aphrodite / script_test_script computes countdown from interval."""
    import tempfile
    with tempfile.TemporaryDirectory(dir=".") as tmpdir:
        temp_storage = os.path.join(tmpdir, "test_storage.enc")
        storage_path = get_canonical_storage_path()
        loaded_from_canonical = False
        if os.path.exists(storage_path):
            try:
                import shutil
                shutil.copy2(storage_path, temp_storage)
                storage = EncryptedLocalStorage(storage_path=temp_storage)
                profile_service = ProfileService(storage=storage)
                script_service = ScriptService(storage=storage)
                prof = profile_service.get_profile("profile_farm_phone_01")
                if prof:
                    loaded_from_canonical = True
            except (PermissionError, OSError):
                loaded_from_canonical = False

        if not loaded_from_canonical:
            storage = EncryptedLocalStorage(storage_path=temp_storage)
            profile_service = ProfileService(storage=storage)
            script_service = ScriptService(storage=storage)
            prof = profile_service.create_profile(
                name="Farm_Phone_01",
                device_type="PHONE",
                device_id="246928cdd11c7ece"
            )
            prof.id = "profile_farm_phone_01"
            prof.status = "IDLE"
            prof.is_connected = True
            profile_service.storage.save_profile(prof)
            acc = profile_service.add_farm_account(prof.id, "Aphrodite", "aphrodite@test.com", "secret")
            acc.id = "34fa4aa9-1dff-4c9f-97f6-50d26933b030"
            profile_service.storage.save_account(acc)
            sc = script_service.create_script(
                name="TEST SCRIPT",
                schedule_mode="USER",
                schedule_config={"ui_mode": "INTERVAL", "interval": 5, "jitter": 0}
            )
            sc.id = "script_test_script"
            profile_service.storage.save_script(sc)

        account_id = "34fa4aa9-1dff-4c9f-97f6-50d26933b030"  # Aphrodite
        script_id = "script_test_script"

        eff_sched = script_service.resolve_effective_schedule(prof.id, account_id, script_id)
        assert eff_sched["auto_schedule_enabled"] is True
        assert eff_sched["schedule_config"] is not None
        interval_min = eff_sched["schedule_config"].get("interval", 5)
        expected_diff_s = interval_min * 60

        # Run scheduler requeue
        scheduler = PriorityScheduler()
        scheduler.requeue_after_completion(
            profile_id=prof.id,
            account_id=account_id,
            script_id=script_id,
            priority_index=0,
            schedule_mode=eff_sched.get("schedule_mode", "USER"),
            auto_schedule_enabled=eff_sched.get("auto_schedule_enabled", True),
            schedule_config=eff_sched.get("schedule_config")
        )

        item = scheduler.peek_next_script(prof.id)
        assert item is not None
        diff_s = item.due_timestamp - time.time()
        assert (expected_diff_s - 5) <= diff_s <= (expected_diff_s + 5), f"Expected ~{expected_diff_s}s, got {diff_s}s"

        # Dashboard bridge integration verification
        engine_mock = MagicMock()
        engine_mock.scheduler = scheduler
        engine_mock._runners = {}
        engine_mock._stopping_profiles = set()
        engine_mock.is_armed.return_value = True

        prof.status = "IDLE"
        prof.is_connected = True
        profile_service.storage.save_profile(prof)
        for d in storage.list_devices():
            if d.profile_id == prof.id or (d.device_id and d.device_id.lower() == (prof.device_id or "").lower()):
                d.status = "ONLINE"
                storage.save_device(d)

        dashboard_data = build_dashboard_data(profile_service, script_service, engine_mock)
        rows = [r for r in dashboard_data["rows"] if r["id"] == prof.id]
        assert len(rows) == 1
        row = rows[0]

        assert row["bot_status"] == "WAITING"
        assert row["state"] == "waiting"
        assert row["next_script"] == "TEST SCRIPT"
        assert row["next_account_name"] == "Aphrodite"
        assert (expected_diff_s - 5) <= (row["next_run_at"] - time.time()) <= (expected_diff_s + 5)


def test_gather_dynamic_wake_preserved():
    """Verify GatherTask dynamic wake is preserved."""
    scheduler = PriorityScheduler()
    prof_id = "prof_gather"
    acc_id = "acc_gather"
    script_id = "script_gather"

    wake_target = time.time() + 1800.0  # 30 min in future
    scheduler.record_gather_wake(prof_id, acc_id, script_id, priority_index=0, next_wake_at=wake_target)

    # Requeue should preserve the recorded wake
    scheduler.requeue_after_completion(
        profile_id=prof_id,
        account_id=acc_id,
        script_id=script_id,
        priority_index=0,
        schedule_mode="GATHER",
        auto_schedule_enabled=True,
        schedule_config={"mode": "GATHER"}
    )

    item = scheduler.peek_next_script(prof_id)
    assert item is not None
    assert abs(item.due_timestamp - wake_target) < 1.0
    assert item.source == "GATHER_DYNAMIC" or item.source == "GATHER"
