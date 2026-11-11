import time
import pytest
from aoz_desktop.runtime.scheduler import PriorityScheduler, ScheduledItem


def test_decision_1a_completion_based_interval():
    """Decision 1A: next_due must be calculated from completion time (now) + interval."""
    scheduler = PriorityScheduler()
    prof_id = "prof_01"
    acc_id = "acc_01"
    script_id = "script_01"

    # Start run at T = 1000.0
    start_time = 1000.0
    scheduler.schedule_script(prof_id, acc_id, script_id, priority_index=0, due_timestamp=start_time)

    # Pop at start_time
    popped = scheduler.pop_due_script(prof_id, current_time=start_time)
    assert popped is not None
    assert popped.account_id == acc_id

    # Script completes 50 seconds later, at T = 1050.0
    # Interval = 2 minutes (120 seconds), jitter = 0
    completion_time = 1050.0
    scheduler.requeue_after_completion(
        profile_id=prof_id,
        account_id=acc_id,
        script_id=script_id,
        priority_index=0,
        schedule_mode="USER",
        schedule_config={"interval": 2, "jitter": 0, "ui_mode": "INTERVAL"},
    )

    # Peek next script
    next_item = scheduler.peek_next_script(prof_id)
    assert next_item is not None
    # Under Decision 1A, next_due should be approx completion_time + 120s = 1170.0
    # NOT start_time + 120s = 1120.0 (which would leave only 70s)
    # Note that requeue_after_completion calls time.time() for now; so next_due >= time.time() + 120s
    # We verify it was scheduled with interval >= 120s from invocation time
    assert next_item.due_timestamp >= time.time() + 119.0


def test_manual_item_immediate_priority():
    """Manual run item (priority -1) takes immediate priority over routine auto items."""
    scheduler = PriorityScheduler()
    prof_id = "prof_01"

    now = 2000.0
    # Routine item on acc_01
    scheduler.schedule_script(prof_id, "acc_01", "script_routine", priority_index=0, due_timestamp=now, source="USER")
    # Manual item on acc_03
    scheduler.schedule_script(prof_id, "acc_03", "script_manual", priority_index=-1, due_timestamp=now, source="MANUAL")

    # Set active account to acc_01 (simulating previous execution on acc_01)
    scheduler._active_accounts[prof_id] = "acc_01"

    # pop_due_script must pop the manual item for acc_03, NOT routine acc_01!
    popped = scheduler.pop_due_script(prof_id, current_time=now)
    assert popped is not None
    assert popped.account_id == "acc_03"
    assert popped.script_id == "script_manual"
    assert popped.source == "MANUAL"


def test_manual_item_preserves_recurring_schedule():
    """Manual run does NOT erase or overwrite existing recurring schedule."""
    scheduler = PriorityScheduler()
    prof_id = "prof_01"
    acc_id = "acc_01"
    script_id = "script_01"

    future_due = 5000.0
    # Existing recurring schedule at future_due
    scheduler.schedule_script(prof_id, acc_id, script_id, priority_index=0, due_timestamp=future_due, source="USER")

    # User clicks "Chạy ngay" at now = 2000.0
    now = 2000.0
    scheduler.schedule_script(prof_id, acc_id, script_id, priority_index=-1, due_timestamp=now, source="MANUAL")

    # Both items should be present: the manual item and the recurring item!
    queue_items = [it for it in scheduler._queue if it.profile_id == prof_id and it.account_id == acc_id and it.script_id == script_id]
    assert len(queue_items) == 2

    # Pop due script should return the manual item
    popped = scheduler.pop_due_script(prof_id, current_time=now)
    assert popped is not None
    assert popped.source == "MANUAL"

    # Remaining item in queue must be the original recurring item at future_due
    remaining = scheduler.peek_next_script(prof_id)
    assert remaining is not None
    assert remaining.due_timestamp == future_due
    assert remaining.source == "USER"


def test_manual_item_does_not_duplicate():
    """Clicking 'Chạy ngay' twice does not duplicate manual job in queue."""
    scheduler = PriorityScheduler()
    prof_id = "prof_01"
    acc_id = "acc_01"
    script_id = "script_01"

    now = 2000.0
    scheduler.schedule_script(prof_id, acc_id, script_id, priority_index=-1, due_timestamp=now, source="MANUAL")
    scheduler.schedule_script(prof_id, acc_id, script_id, priority_index=-1, due_timestamp=now + 1.0, source="MANUAL")

    manual_items = [it for it in scheduler._queue if it.source == "MANUAL"]
    assert len(manual_items) == 1
