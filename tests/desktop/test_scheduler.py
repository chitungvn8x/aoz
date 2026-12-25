"""
Unit tests for PriorityScheduler.
Verifies timeline due times, priority queue ordering, and gather dynamic wake.
"""

import time
import pytest
from aoz_desktop.runtime.scheduler import PriorityScheduler, ScheduledItem


def test_priority_scheduler_queue_ordering():
    scheduler = PriorityScheduler()
    now = time.time()

    # Script A: priority 1, due now
    scheduler.schedule_script("p1", "acc_1", "script_a", priority_index=1, due_timestamp=now)
    # Script B: priority 0 (higher priority), due now
    scheduler.schedule_script("p1", "acc_1", "script_b", priority_index=0, due_timestamp=now)

    # Pop should return script_b first because priority 0 < 1
    item1 = scheduler.pop_due_script("p1", current_time=now + 1)
    assert item1 is not None
    assert item1.script_id == "script_b"

    item2 = scheduler.pop_due_script("p1", current_time=now + 1)
    assert item2 is not None
    assert item2.script_id == "script_a"


def test_priority_scheduler_timeline_and_not_due():
    scheduler = PriorityScheduler()
    now = time.time()

    # Schedule item in future (+100s)
    scheduler.schedule_script("p1", "acc_1", "future_script", priority_index=0, due_timestamp=now + 100)

    # At current time, no script is due
    assert scheduler.pop_due_script("p1", current_time=now) is None

    # At future time, script becomes due
    item = scheduler.pop_due_script("p1", current_time=now + 105)
    assert item is not None
    assert item.script_id == "future_script"


def test_priority_scheduler_gather_dynamic_wake():
    scheduler = PriorityScheduler()
    now = time.time()

    wake_time = now + 5000.0  # troops return in 5000s
    scheduler.record_gather_wake(
        profile_id="p1",
        account_id="acc_1",
        script_id="gather_loop",
        priority_index=0,
        next_wake_at=wake_time
    )

    # Effective next wake matches recorded gather wake
    assert scheduler.get_effective_next_wake("p1") == wake_time

    # Not due before wake_time
    assert scheduler.pop_due_script("p1", current_time=now + 1000) is None

    # Due at wake_time
    due_item = scheduler.pop_due_script("p1", current_time=wake_time + 1)
    assert due_item is not None
    assert due_item.script_id == "gather_loop"
    assert due_item.source == "GATHER"


def test_get_gather_wake_returns_recorded_timestamp():
    scheduler = PriorityScheduler()
    now = time.time()
    assert scheduler.get_gather_wake("p1", "acc_1", "gather_loop") is None

    wake_time = now + 3600.0
    scheduler.record_gather_wake("p1", "acc_1", "gather_loop", 0, wake_time)
    assert scheduler.get_gather_wake("p1", "acc_1", "gather_loop") == pytest.approx(wake_time)


def test_building_wake_survives_every_cycle():
    scheduler = PriorityScheduler()
    now = time.time()
    building_due, gather_due = now + 1200.0, now + 3600.0
    scheduler.record_gather_wake("p1", "acc_1", "auto_script", 0, gather_due)
    scheduler.record_building_wake("p1", "acc_1", "auto_script", 0, building_due)
    for _ in range(3):
        decision = scheduler.requeue_after_completion("p1", "acc_1", "auto_script", 0, schedule_mode="GATHER")
        assert decision["selected_trigger_source"] == "BUILDING_UPGRADE"
        assert decision["next_run_at"] == pytest.approx(building_due)


@pytest.mark.parametrize("gap,expected", [(300.0, 1500.0), (900.0, 1200.0)])
def test_deadlines_close_together_share_one_run(gap, expected):
    scheduler = PriorityScheduler()
    now = time.time()
    scheduler.record_gather_wake("p1", "acc_1", "auto_script", 0, now + 1200.0)
    scheduler.record_building_wake("p1", "acc_1", "auto_script", 0, now + 1200.0 + gap)
    decision = scheduler.requeue_after_completion("p1", "acc_1", "auto_script", 0, schedule_mode="GATHER")
    assert decision["next_run_at"] == pytest.approx(now + expected)


