"""
Offline Unit Test Suite for OfficerRecruitTask (OFFICER-RECRUITMENT-001)

Verifies state machine transitions, safety guards, edge cases, lifecycle,
and ADR-0005 programmatic application contract compliance without a live emulator.
"""

import os
import time
import pytest
import numpy as np
from unittest.mock import MagicMock, patch

from officer_recruit_task import (
    OfficerRecruitTask,
    OfficerRecruitConfig,
    OfficerRecruitState,
    OfficerRecruitResult,
    OfficerRecruitErrorCode,
    OfficerRecruitEventType,
    OfficerRecruitTaskResult,
    CancellationToken,
)
from entry_recovery import EntryState


class MockLDPlayerAdapter:
    """Mock adapter recording clicks and keypresses."""
    def __init__(self):
        self.clicks = []
        self.keys = []
        self.mock_screen = np.zeros((652, 400, 3), dtype=np.uint8)

    def click(self, x: int, y: int):
        self.clicks.append((x, y))

    def press_key(self, key: str):
        self.keys.append(key)

    def press_esc(self):
        self.keys.append("esc")

    def capture_game_area(self):
        return self.mock_screen.copy()


class MockEntryRecovery:
    """Mock EntryRecovery simulating state detection and entry stabilization."""
    def __init__(self, initial_state=EntryState.MAIN_CITY, can_recover=True):
        self.current_state = initial_state
        self.can_recover = can_recover

    def detect_state(self, screenshot):
        return self.current_state, 0.05

    def ensure_entry_state(self, target_state, max_attempts=4):
        if self.can_recover:
            self.current_state = target_state
            return True, target_state
        return False, EntryState.UNKNOWN


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    """Speed up tests by mocking time.sleep."""
    monkeypatch.setattr(time, "sleep", lambda s: None)


@pytest.fixture
def adapter():
    return MockLDPlayerAdapter()


@pytest.fixture
def recovery():
    return MockEntryRecovery(initial_state=EntryState.MAIN_CITY, can_recover=True)


def test_happy_path_daily_free_recruit_only(adapter, recovery):
    """
    Main city clean -> open panel -> select officer center ->
    daily free recruit present -> click -> confirm congrats ->
    landmark back navigation & drawer retraction to MAIN_CITY.
    """
    config = OfficerRecruitConfig(
        enable_normal_recruit=True,
        enable_free_recruit=True,
        enable_elite_recruit=False,
        ticket_threshold=9,
    )
    task = OfficerRecruitTask(adapter, config=config, entry_recovery=recovery)
    task.initialize()
    task.set_mock_tickets(normal=10, elite=0)

    def mock_detect(name, ss, threshold=None):
        if name in (
            "frame_quick_menu_arrow",
            "slot_officer_recruit_center",
            "header_officer_recruit",
            "badge_officer_recruit_normal_order",
            "btn_officer_recruit_10_normal",
            "btn_officer_recruit_free",
            "header_congrats_vi",
            "btn_congrats_confirm_green",
            "frame_detail_back_button",
            "frame_main_city_island",
        ):
            return True, 0.95
        return False, 0.10

    with patch.object(task, "_detect_frame", side_effect=mock_detect):
        result = task.run()

    assert result == OfficerRecruitResult.SUCCESS
    assert result.result_type == OfficerRecruitResult.SUCCESS
    assert result.success is True
    assert result.normal_recruited is False
    assert result.free_recruited is True
    assert result.elite_recruited is False
    assert task.normal_recruit_called == 0
    assert task.free_recruit_called == 1
    assert task.elite_recruit_called == 0
    assert task.skip_animation_called == 0
    assert task.confirm_popup_called == 1
    assert adapter.keys == []


def test_no_tickets_and_no_free_available(adapter, recovery):
    """
    Normal tickets < 9, no free summon available, no elite tickets.
    Cleanly exits to MAIN_CITY with NO_RECRUIT_AVAILABLE.
    """
    config = OfficerRecruitConfig(
        enable_normal_recruit=True,
        enable_free_recruit=True,
        enable_elite_recruit=False,
        ticket_threshold=9,
    )
    task = OfficerRecruitTask(adapter, config=config, entry_recovery=recovery)
    task.initialize()
    task.set_mock_tickets(normal=3, elite=0)

    def mock_detect(name, ss, threshold=None):
        if name in (
            "frame_quick_menu_arrow",
            "slot_officer_recruit_center",
            "header_officer_recruit",
            "frame_detail_back_button",
            "frame_main_city_island",
        ):
            return True, 0.95
        # Free button not present (cooldown ongoing)
        return False, 0.10

    with patch.object(task, "_detect_frame", side_effect=mock_detect):
        result = task.run()

    assert result == OfficerRecruitResult.NO_RECRUIT_AVAILABLE
    assert result.success is True
    assert result.normal_recruited is False
    assert result.free_recruited is False
    assert result.elite_recruited is False
    assert task.normal_recruit_called == 0
    assert task.free_recruit_called == 0
    assert adapter.keys == []


def test_paid_and_elite_recruit_configuration_is_forced_off(adapter, recovery):
    """
    Legacy paid/card flags cannot enable normal or elite recruitment.
    """
    config = OfficerRecruitConfig(
        enable_normal_recruit=True,
        enable_free_recruit=False,
        recruit_advanced=True,
        ticket_threshold=9,
    )
    task = OfficerRecruitTask(adapter, config=config, entry_recovery=recovery)
    task.initialize()
    task.set_mock_tickets(normal=10, elite=12)

    def mock_detect(name, ss, threshold=None):
        if name in (
            "frame_quick_menu_arrow",
            "slot_officer_recruit_center",
            "header_officer_recruit",
            "badge_officer_recruit_normal_order",
            "btn_officer_recruit_10_normal",
            "badge_officer_recruit_elite_order",
            "btn_officer_recruit_10_elite",
            "btn_congrats_confirm_green",
            "frame_detail_back_button",
            "frame_main_city_island",
        ):
            return True, 0.95
        return False, 0.10

    with patch.object(task, "_detect_frame", side_effect=mock_detect):
        result = task.run()

    assert config.enable_normal_recruit is False
    assert config.enable_elite_recruit is False
    assert config.recruit_advanced is False
    assert result == OfficerRecruitResult.NO_RECRUIT_AVAILABLE
    assert result.normal_recruited is False
    assert result.elite_recruited is False
    assert task.normal_recruit_called == 0
    assert task.elite_recruit_called == 0
    assert task.free_recruit_called == 0


def test_fail_closed_invalid_entry_state(adapter):
    """
    UI cannot reach MAIN_CITY -> Fails closed with ENTRY_STATE_INVALID,
    without clicking the quick menu.
    """
    recovery = MockEntryRecovery(initial_state=EntryState.UNKNOWN, can_recover=False)
    task = OfficerRecruitTask(adapter, entry_recovery=recovery)
    task.initialize()

    result = task.run()

    assert result == OfficerRecruitResult.ENTRY_STATE_INVALID
    assert result.success is False
    assert result.error_code == OfficerRecruitErrorCode.ERR_ENTRY_STATE_INVALID
    assert task.open_menu_called == 0


def test_cancellation_token_handling(adapter, recovery):
    """
    Cancellation token cancelled prior to or during execution -> Stops and exits with CANCELLED.
    """
    token = CancellationToken()
    token.cancel()

    task = OfficerRecruitTask(adapter, entry_recovery=recovery)
    task.initialize()

    result = task.run(cancellation_token=token)

    assert result == OfficerRecruitResult.CANCELLED
    assert result.success is False
    assert result.error_code == OfficerRecruitErrorCode.ERR_CANCELLED
    assert task.open_menu_called == 0


def test_guard_zero_tickets(adapter, recovery):
    """
    Normal ticket count is 0 -> Normal 10x recruit is skipped.
    """
    config = OfficerRecruitConfig(enable_normal_recruit=True, enable_free_recruit=False)
    task = OfficerRecruitTask(adapter, config=config, entry_recovery=recovery)
    task.initialize()
    task.set_mock_tickets(normal=0, elite=0)

    def mock_detect(name, ss, threshold=None):
        if name in ("frame_quick_menu_arrow", "slot_officer_recruit_center", "header_officer_recruit", "frame_detail_back_button", "frame_main_city_island"):
            return True, 0.90
        return False, 0.10

    with patch.object(task, "_detect_frame", side_effect=mock_detect):
        result = task.run()

    assert result == OfficerRecruitResult.NO_RECRUIT_AVAILABLE
    assert task.normal_recruit_called == 0


def test_guard_eight_tickets_threshold(adapter, recovery):
    """
    Normal ticket count is 8 (< threshold 9) -> Guard prevents clicking 10x button to prevent gold spending.
    """
    config = OfficerRecruitConfig(ticket_threshold=9)
    task = OfficerRecruitTask(adapter, config=config, entry_recovery=recovery)
    task.initialize()
    task.set_mock_tickets(normal=8, elite=0)

    def mock_detect(name, ss, threshold=None):
        if name in ("frame_quick_menu_arrow", "slot_officer_recruit_center", "header_officer_recruit", "frame_detail_back_button", "frame_main_city_island"):
            return True, 0.90
        return False, 0.10

    with patch.object(task, "_detect_frame", side_effect=mock_detect):
        result = task.run()

    assert result == OfficerRecruitResult.NO_RECRUIT_AVAILABLE
    assert task.normal_recruit_called == 0


def test_guard_free_recruit_absent(adapter, recovery):
    """
    Cooldown timer active (btn_officer_recruit_free absent) -> Free recruit is not clicked.
    """
    config = OfficerRecruitConfig(enable_normal_recruit=False, enable_free_recruit=True)
    task = OfficerRecruitTask(adapter, config=config, entry_recovery=recovery)
    task.initialize()

    def mock_detect(name, ss, threshold=None):
        if name in ("frame_quick_menu_arrow", "slot_officer_recruit_center", "header_officer_recruit", "frame_detail_back_button", "frame_main_city_island"):
            return True, 0.90
        return False, 0.10

    with patch.object(task, "_detect_frame", side_effect=mock_detect):
        result = task.run()

    assert result == OfficerRecruitResult.NO_RECRUIT_AVAILABLE
    assert task.free_recruit_called == 0


def test_elite_recruit_disabled_by_default(adapter, recovery):
    """
    Default config has enable_elite_recruit=False -> Even if elite tickets >= 9, elite recruit is not called.
    """
    config = OfficerRecruitConfig(enable_normal_recruit=False, enable_free_recruit=False)
    assert config.enable_elite_recruit is False

    task = OfficerRecruitTask(adapter, config=config, entry_recovery=recovery)
    task.initialize()
    task.set_mock_tickets(normal=0, elite=15)

    def mock_detect(name, ss, threshold=None):
        if name in ("frame_quick_menu_arrow", "slot_officer_recruit_center", "header_officer_recruit", "frame_detail_back_button", "frame_main_city_island"):
            return True, 0.90
        return False, 0.10

    with patch.object(task, "_detect_frame", side_effect=mock_detect):
        result = task.run()

    assert result == OfficerRecruitResult.NO_RECRUIT_AVAILABLE
    assert task.elite_recruit_called == 0


def test_panel_open_failed(adapter, recovery):
    """
    Arrow landmark not found -> Task fails with PANEL_OPEN_FAILED.
    """
    task = OfficerRecruitTask(adapter, entry_recovery=recovery)
    task.initialize()

    def mock_detect(name, ss, threshold=None):
        return False, 0.10

    with patch.object(task, "_detect_frame", side_effect=mock_detect):
        result = task.run()

    assert result == OfficerRecruitResult.PANEL_OPEN_FAILED
    assert result.error_code == OfficerRecruitErrorCode.ERR_PANEL_OPEN_FAILED


def test_recruit_center_not_found(adapter, recovery):
    """
    Quick menu opens but slot_officer_recruit_center is missing -> Fails with RECRUIT_CENTER_NOT_FOUND.
    """
    task = OfficerRecruitTask(adapter, entry_recovery=recovery)
    task.initialize()

    def mock_detect(name, ss, threshold=None):
        if name == "frame_quick_menu_arrow":
            return True, 0.90
        return False, 0.10

    with patch.object(task, "_open_quick_menu", return_value=True):
        with patch.object(task, "_detect_frame", side_effect=mock_detect):
            result = task.run()

    assert result == OfficerRecruitResult.RECRUIT_CENTER_NOT_FOUND
    assert result.error_code == OfficerRecruitErrorCode.ERR_RECRUIT_CENTER_NOT_FOUND


def test_recruit_screen_load_failed(adapter, recovery):
    """
    Slot clicked but recruitment header does not appear -> Fails with RECRUIT_SCREEN_LOAD_FAILED.
    """
    task = OfficerRecruitTask(adapter, entry_recovery=recovery)
    task.initialize()

    def mock_detect(name, ss, threshold=None):
        if name in ("frame_quick_menu_arrow", "slot_officer_recruit_center"):
            return True, 0.90
        return False, 0.10

    with patch.object(task, "_open_quick_menu", return_value=True):
        with patch.object(task, "_select_officer_center", return_value=False):
            with patch.object(task, "_detect_frame", side_effect=mock_detect):
                result = task.run()

    assert result == OfficerRecruitResult.RECRUIT_SCREEN_LOAD_FAILED
    assert result.error_code == OfficerRecruitErrorCode.ERR_RECRUIT_SCREEN_LOAD_FAILED


def test_popup_dismiss_failure(adapter, recovery):
    """
    Congrats popup confirmation fails -> Task returns POPUP_DISMISS_FAILED.
    """
    config = OfficerRecruitConfig(enable_free_recruit=True)
    task = OfficerRecruitTask(adapter, config=config, entry_recovery=recovery)
    task.initialize()
    task.set_mock_tickets(normal=10)

    def mock_detect(name, ss, threshold=None):
        if name in ("frame_quick_menu_arrow", "slot_officer_recruit_center", "header_officer_recruit", "btn_officer_recruit_free"):
            return True, 0.90
        return False, 0.10

    with patch.object(task, "_detect_frame", side_effect=mock_detect):
        with patch.object(task, "_confirm_congrats_popup", return_value=False):
            result = task.run()

    assert result == OfficerRecruitResult.POPUP_DISMISS_FAILED
    assert result.error_code == OfficerRecruitErrorCode.ERR_POPUP_DISMISS


def test_exit_recovery_failed(adapter, recovery):
    """
    Failed to return to MAIN_CITY during exit -> Returns EXIT_RECOVERY_FAILED.
    """
    task = OfficerRecruitTask(adapter, entry_recovery=recovery)
    task.initialize()
    task.set_mock_tickets(normal=0)

    def mock_detect(name, ss, threshold=None):
        if name in ("frame_quick_menu_arrow", "slot_officer_recruit_center", "header_officer_recruit"):
            return True, 0.90
        return False, 0.10

    with patch.object(task, "_detect_frame", side_effect=mock_detect):
        with patch.object(task, "_close_quick_menu", return_value=False):
            result = task.run()

    assert result == OfficerRecruitResult.EXIT_RECOVERY_FAILED
    assert result.error_code == OfficerRecruitErrorCode.ERR_EXIT_FAILED


def test_adr_0005_contract_compliance(adapter, recovery):
    """
    Verify ADR-0005 lifecycle methods (initialize, stop, cancel, reset, shutdown),
    telemetry status dictionary, events emission, and config schema.
    """
    events = []
    task = OfficerRecruitTask(adapter, entry_recovery=recovery)
    task.add_event_listener(lambda ev: events.append(ev))

    # Initialize
    assert task.initialize() is True
    assert task.lifecycle_state == "READY"

    # ADR-0005 status method
    status = task.status()
    assert "lifecycle_state" in status
    assert "domain_state" in status
    assert task.is_running() is False
    assert task.last_result() is None
    assert status["normal_recruited"] is False

    # Reset
    task.normal_recruit_called = 5
    task.reset()
    assert task.normal_recruit_called == 0
    assert task.lifecycle_state == "READY"

    # Stop / Cancel / Shutdown
    task.stop()
    assert task.lifecycle_state == "STOPPING"
    task.cancel()
    assert task.lifecycle_state == "CANCELLED"
    task.shutdown()
    assert task.lifecycle_state == "STOPPED"

    # Config schema exposure
    schema = OfficerRecruitTask.config_schema()
    assert "enable_normal_recruit" in schema
    assert "enable_free_recruit" in schema
    assert "enable_elite_recruit" in schema
    assert "ticket_threshold" in schema

    # Events emitted during run
    task.reset()
    task.initialize()
    with patch.object(task, "_ensure_entry_state", return_value=True):
        with patch.object(task, "_open_quick_menu", return_value=True):
            with patch.object(task, "_select_officer_center", return_value=True):
                with patch.object(task, "_close_quick_menu", return_value=True):
                    with patch.object(task, "_detect_frame", return_value=(False, 0.0)):
                        task.run()

    event_types = [ev.event_type for ev in events]
    assert OfficerRecruitEventType.PROGRESS_UPDATED in event_types
    assert OfficerRecruitEventType.STATE_CHANGED in event_types
    assert OfficerRecruitEventType.COMPLETED in event_types


def test_spend_prompt_aborts_without_confirmation_or_esc(adapter, recovery):
    """A diamond/card prompt causes an immediate fail-closed safety result."""
    task = OfficerRecruitTask(adapter, entry_recovery=recovery)
    task.initialize()

    def mock_detect(name, ss, threshold=None):
        if name in (
            "frame_quick_menu_arrow",
            "slot_officer_recruit_center",
            "header_officer_recruit",
            "prompt_recruit_diamond_spend",
            "frame_detail_back_button",
            "frame_main_city_island",
        ):
            return True, 0.95
        return False, 0.10

    with patch.object(task, "_detect_frame", side_effect=mock_detect):
        result = task.run()

    assert result == OfficerRecruitResult.SPEND_PROMPT_DETECTED
    assert result.error_code == OfficerRecruitErrorCode.ERR_SPEND_PROMPT
    assert task.free_recruit_called == 0
    assert task.confirm_popup_called == 0
    assert adapter.keys == []


def test_only_landmark_centers_are_clicked(adapter, recovery):
    """No fallback click occurs when a required UI landmark is absent."""
    task = OfficerRecruitTask(adapter, entry_recovery=recovery)
    task.initialize()
    with patch.object(task, "_detect_frame", return_value=(False, 0.0)):
        result = task.run()

    assert result == OfficerRecruitResult.PANEL_OPEN_FAILED
    assert adapter.clicks == []
    assert adapter.keys == []
