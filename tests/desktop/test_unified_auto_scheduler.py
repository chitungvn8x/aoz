from unittest.mock import patch

import pytest

from aoz_desktop.runtime.scheduler import PriorityScheduler


NOW = 1_800_000_000.0
KEY = ("profile", "account", "script")


def _scheduler(gather=None, building=None):
    scheduler = PriorityScheduler()
    with patch("aoz_desktop.runtime.scheduler.time.time", return_value=NOW):
        if gather is not None:
            scheduler.record_gather_wake(*KEY, 0, gather)
        if building is not None:
            scheduler.record_building_wake(*KEY, 0, building)
    return scheduler


def test_s1_building_due_first_preserves_later_gather():
    building, gather = NOW + 1800, NOW + 3600
    scheduler = _scheduler(gather=gather, building=building)
    assert scheduler.peek_next_script().due_timestamp == building
    assert scheduler.pop_due_script("profile", building + 1).source == "BUILDING_UPGRADE"

    with patch("aoz_desktop.runtime.scheduler.time.time", return_value=building + 1):
        scheduler.requeue_after_completion(*KEY, schedule_mode="AUTO")
    item = scheduler.peek_next_script()
    assert item.due_timestamp == gather
    assert item.source == "GATHER"


def test_s2_gather_due_first_preserves_later_building():
    gather, building = NOW + 900, NOW + 2400
    scheduler = _scheduler(gather=gather, building=building)
    assert scheduler.pop_due_script("profile", gather + 1).due_timestamp == gather
    with patch("aoz_desktop.runtime.scheduler.time.time", return_value=gather + 1):
        scheduler.requeue_after_completion(*KEY, schedule_mode="AUTO_SCHEDULE")
    item = scheduler.peek_next_script()
    assert item.due_timestamp == building
    assert item.source == "BUILDING_UPGRADE"


def test_s3_simultaneous_deadlines_create_one_execution():
    due = NOW + 600
    scheduler = _scheduler(gather=due, building=due)
    matching = [item for item in scheduler._queue if (item.profile_id, item.account_id, item.script_id) == KEY]
    assert len(matching) == 1
    assert scheduler.pop_due_script("profile", due + 1) is not None
    assert scheduler.pop_due_script("profile", due + 1) is None


def test_s4_manual_run_does_not_wipe_recurring_eta():
    due = NOW + 1200
    scheduler = _scheduler(gather=due)
    scheduler.schedule_script(*KEY, priority_index=-1, due_timestamp=NOW, source="MANUAL")
    manual = scheduler.pop_due_script("profile", NOW + 1)
    assert manual.source == "MANUAL"
    with patch("aoz_desktop.runtime.scheduler.time.time", return_value=NOW + 1):
        scheduler.requeue_after_completion(*KEY, priority_index=-1, schedule_mode="AUTO", source="MANUAL")
    assert scheduler.peek_next_script().due_timestamp == due


def test_s5_queue_busy_adds_no_fake_deadline_and_preserves_existing():
    gather = NOW + 1000
    scheduler = _scheduler(gather=gather)
    # A QUEUE_BUSY/SKIPPED task never calls record_building_wake.
    with patch("aoz_desktop.runtime.scheduler.time.time", return_value=NOW + 10):
        scheduler.requeue_after_completion(*KEY, schedule_mode="GATHER")
    assert KEY not in scheduler._building_wakes
    assert scheduler._gather_wakes[KEY] == gather
    assert scheduler.peek_next_script().due_timestamp == gather


def test_s6_wake_state_can_be_restored_without_source_loss():
    original = _scheduler(gather=NOW + 1000, building=NOW + 2000)
    persisted = (dict(original._gather_wakes), dict(original._building_wakes))
    restored = PriorityScheduler()
    restored._gather_wakes.update(persisted[0])
    restored._building_wakes.update(persisted[1])
    with patch("aoz_desktop.runtime.scheduler.time.time", return_value=NOW):
        restored.requeue_after_completion(*KEY, schedule_mode="AUTO")
    assert restored.peek_next_script().due_timestamp == NOW + 1000


def test_s7_accounts_and_scripts_are_isolated():
    scheduler = PriorityScheduler()
    with patch("aoz_desktop.runtime.scheduler.time.time", return_value=NOW):
        scheduler.record_gather_wake("p", "a1", "s1", 0, NOW + 100)
        scheduler.record_building_wake("p", "a2", "s1", 0, NOW + 200)
        scheduler.record_gather_wake("p", "a1", "s2", 0, NOW + 300)
    assert len(scheduler._gather_wakes) == 2
    assert len(scheduler._building_wakes) == 1
    assert len(scheduler._queue) == 3

