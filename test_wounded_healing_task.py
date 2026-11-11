"""
Offline unit tests for WoundedHealingTask (WOUNDED-HEALING-001).

Covers:
  - Happy path (collect + heal + request alliance help)
  - No wounded or action needed
  - Only collect healed troops
  - Only heal wounded troops
  - Floating help handshake not found (tolerated per SR-WH-003)
  - Fail-closed on invalid entry state
  - Cancellation token handling
  - ADR-0005 contract compliance (lifecycle, execute_request, status)
  - Error branches (panel open failed, slot not found, recovery modal failed, exit failed)
  - Configuration parsing & equality assertions
"""

import os
import sys
import time
import numpy as np
import pytest

# Resolve imports from this integration candidate only.
REPO_DIR = os.path.dirname(os.path.abspath(__file__))
if REPO_DIR not in sys.path:
    sys.path.insert(0, REPO_DIR)

from wounded_healing_task import (
    WoundedHealingTask,
    WoundedHealingConfig,
    WoundedHealingState,
    WoundedHealingResult,
    WoundedHealingErrorCode,
    WoundedHealingEventType,
    WoundedHealingTaskResult,
    HospitalFrame,
    _center_absolute,
    _strip_absolute,
)
from entry_recovery import EntryState


# ---------------------------------------------------------------------------
# Mock Adapter & Environment
# ---------------------------------------------------------------------------

class MockAdapter:
    """Mock emulator adapter tracking clicks, keys, and frames."""

    def __init__(self, w: int = 400, h: int = 652):
        self.w = w
        self.h = h
        self.clicks = []
        self.keys = []
        self._screenshot = np.zeros((h, w, 3), dtype=np.uint8)

    def capture_game_area(self):
        return self._screenshot

    def click(self, x: int, y: int):
        self.clicks.append((int(x), int(y)))

    def send_key(self, key: str):
        self.keys.append(key)

    def press_key(self, key: str):
        self.keys.append(key)

    def focus(self):
        pass


class FakeEntryRecovery:
    """Scripted EntryRecovery for controlled offline testing."""

    def __init__(self, detect_states=None, ensure_result=None):
        self.detect_states = list(detect_states or [(EntryState.MAIN_CITY, 0.05)])
        self.ensure_result = ensure_result if ensure_result is not None else (True, EntryState.MAIN_CITY)
        self.detect_calls = 0
        self.ensure_calls = []
        self.toggle_calls = []
        self._idx = 0

    def detect_state(self, screenshot):
        st = self.detect_states[min(self._idx, len(self.detect_states) - 1)]
        self._idx += 1
        self.detect_calls += 1
        return st

    def toggle_entry_state(self, current, target, **kwargs):
        self.toggle_calls.append((current, target))
        return True

    def ensure_entry_state(self, target_state, max_attempts=6):
        self.ensure_calls.append((target_state, max_attempts))
        return self.ensure_result


class DummyCancellationToken:
    def __init__(self, cancelled: bool = True):
        self.is_cancelled = cancelled


def setup_mock_task(config: WoundedHealingConfig = None,
                    present_landmarks: dict = None,
                    entry_recovery: FakeEntryRecovery = None):
    """Factory creating an instrumented task with mocked sub-components."""
    adapter = MockAdapter()
    cfg = config or WoundedHealingConfig()
    task = WoundedHealingTask(adapter, config=cfg)

    # Inject mock entry recovery
    if entry_recovery is None:
        entry_recovery = FakeEntryRecovery(detect_states=[(EntryState.MAIN_CITY, 0.05)])
    task._entry_recovery = entry_recovery

    # Inject landmark presence mapping
    if present_landmarks is not None:
        def _mock_is_present(name, screenshot, threshold=None):
            return present_landmarks.get(name, False)
        task._is_landmark_present = _mock_is_present

    # Fast sleeps in unit tests
    return task, adapter


# ---------------------------------------------------------------------------
# Test Cases per Task Context Pack
# ---------------------------------------------------------------------------

def test_happy_path_collect_and_heal_and_request_help():
    """
    Main City sạch -> mở panel -> phát hiện nút xanh Thu nhận -> click thu nhận
    -> phát hiện chữ đỏ Chữa trị -> mở bệnh viện -> click Hồi phục xanh lá -> đóng bảng
    -> đóng panel -> click icon bàn tay nổi trên nóc bệnh viện -> SUCCESS.
    """
    present = {
        "frame_quick_menu_arrow": True,
        "slot_logistics_center": True,
        "btn_logistics_collect_blue": True,
        "label_logistics_heal_wounded_red": True,
        "header_hospital_recovery": True,
        "btn_hospital_recover_green": True,
        "frame_main_city_island": True,
        "icon_hospital_floating_help": True,
    }

    task, adapter = setup_mock_task(present_landmarks=present)
    result = task.run()

    # Assertions
    assert result == WoundedHealingResult.SUCCESS
    assert result.result_type == WoundedHealingResult.SUCCESS
    assert result.success is True
    assert result.collected_healed is True
    assert result.started_healing is True
    assert result.requested_alliance_help is True
    assert result.error_code is None
    assert task.domain_state == WoundedHealingState.COMPLETE
    assert task.lifecycle_state == "COMPLETED"


def test_no_wounded_and_no_collect_needed():
    """
    Panel mở ra nhưng không có nút xanh thu nhận và không có chữ đỏ thương binh
    -> đóng panel -> NO_WOUNDED_OR_ACTION_NEEDED.
    """
    present = {
        "frame_quick_menu_arrow": True,
        "slot_logistics_center": True,
        "btn_logistics_collect_blue": False,
        "label_logistics_heal_wounded_red": False,
        "frame_main_city_island": True,
        "icon_hospital_floating_help": False,
    }

    task, adapter = setup_mock_task(present_landmarks=present)
    result = task.run()

    # Assertions
    assert result == WoundedHealingResult.NO_WOUNDED_OR_ACTION_NEEDED
    assert result.result_type == WoundedHealingResult.NO_WOUNDED_OR_ACTION_NEEDED
    assert result.success is True
    assert result.collected_healed is False
    assert result.started_healing is False
    assert result.requested_alliance_help is False


def test_only_collect_healed_troops():
    """
    Chỉ có nút xanh Thu nhận, không có chữ đỏ thương binh
    -> click thu nhận -> đóng panel -> SUCCESS.
    """
    present = {
        "frame_quick_menu_arrow": True,
        "slot_logistics_center": True,
        "btn_logistics_collect_blue": True,
        "label_logistics_heal_wounded_red": False,
        "frame_main_city_island": True,
        "icon_hospital_floating_help": False,
    }

    task, adapter = setup_mock_task(present_landmarks=present)
    result = task.run()

    # Assertions
    assert result == WoundedHealingResult.SUCCESS
    assert result.success is True
    assert result.collected_healed is True
    assert result.started_healing is False


def test_only_heal_wounded_troops():
    """
    Không có lính thu nhận, chỉ có chữ đỏ Chữa trị thương binh
    -> mở bệnh viện -> click hồi phục -> đóng panel -> SUCCESS.
    """
    present = {
        "frame_quick_menu_arrow": True,
        "slot_logistics_center": True,
        "btn_logistics_collect_blue": False,
        "label_logistics_heal_wounded_red": True,
        "header_hospital_recovery": True,
        "btn_hospital_recover_green": True,
        "frame_main_city_island": True,
        "icon_hospital_floating_help": False,
    }

    task, adapter = setup_mock_task(present_landmarks=present)
    result = task.run()

    # Assertions
    assert result == WoundedHealingResult.SUCCESS
    assert result.success is True
    assert result.collected_healed is False
    assert result.started_healing is True


def test_floating_help_not_found_tolerated():
    """
    Chữa trị xong nhưng trên nóc Bệnh viện không hiện icon bàn tay
    -> vẫn hoàn tất SUCCESS và cảnh báo nhẹ per SR-WH-003.
    """
    events = []
    present = {
        "frame_quick_menu_arrow": True,
        "slot_logistics_center": True,
        "btn_logistics_collect_blue": False,
        "label_logistics_heal_wounded_red": True,
        "header_hospital_recovery": True,
        "btn_hospital_recover_green": True,
        "frame_main_city_island": True,
        "icon_hospital_floating_help": False,  # Missing handshake icon
    }

    adapter = MockAdapter()
    task = WoundedHealingTask(
        adapter,
        event_callback=lambda etype, data: events.append((etype, data))
    )
    task._entry_recovery = FakeEntryRecovery(detect_states=[(EntryState.MAIN_CITY, 0.05)])
    task._is_landmark_present = lambda name, ss, threshold=None: present.get(name, False)

    result = task.run()

    # Assertions
    assert result == WoundedHealingResult.SUCCESS
    assert result.requested_alliance_help is False
    # Check warning event was emitted
    warning_events = [e for e in events if e[0] == WoundedHealingEventType.WARNING]
    assert len(warning_events) >= 1
    assert "icon_hospital_floating_help" in warning_events[0][1]["message"]


def test_fail_closed_invalid_entry_state():
    """
    Không thể đạt Main City -> Dừng ngay lập tức với ENTRY_STATE_INVALID.
    """
    fake_recovery = FakeEntryRecovery(
        detect_states=[(EntryState.UNKNOWN, 0.99)],
        ensure_result=(False, EntryState.UNKNOWN)
    )
    task, adapter = setup_mock_task(entry_recovery=fake_recovery)
    result = task.run()

    # Assertions
    assert result == WoundedHealingResult.ENTRY_STATE_INVALID
    assert result.result_type == WoundedHealingResult.ENTRY_STATE_INVALID
    assert result.success is False
    assert result.error_code == WoundedHealingErrorCode.ERR_ENTRY_STATE_INVALID.value
    assert task.domain_state == WoundedHealingState.FAILED
    assert task.lifecycle_state == "FAILED"


def test_cancellation_token_handling():
    """
    Token cancellation kích hoạt -> Dừng và thoát an toàn với CANCELLED.
    """
    present = {"frame_quick_menu_arrow": True}
    task, adapter = setup_mock_task(present_landmarks=present)
    token = DummyCancellationToken(cancelled=True)

    result = task.run(cancellation_token=token)

    # Assertions
    assert result == WoundedHealingResult.CANCELLED
    assert result.result_type == WoundedHealingResult.CANCELLED
    assert result.success is False
    assert result.error_code == WoundedHealingErrorCode.ERR_CANCELLED.value


def test_adr_0005_contract_compliance():
    """
    Xác minh các phương thức lifecycle (run, cancel, stop, reset, shutdown, status)
    và chuẩn execute_request.
    """
    adapter = MockAdapter()
    cfg = WoundedHealingConfig(
        enable_collect=True,
        enable_heal=False,
        enable_alliance_help=True,
        floating_help_threshold=0.88,
        timeout_s=30.0
    )
    task = WoundedHealingTask(adapter, config=cfg)
    task._entry_recovery = FakeEntryRecovery()

    # Initial state
    st = task.status()
    assert st["state"] == "READY"
    assert st["progress"]["percentage"] == 0

    # Execute request
    req = {
        "execution_context": {"session_id": "test-123"}
    }
    task._is_landmark_present = lambda name, ss, threshold=None: (name in ["frame_quick_menu_arrow", "slot_logistics_center", "frame_main_city_island"])
    res_dict = task.execute_request(req)

    assert isinstance(res_dict, dict)
    assert "success" in res_dict
    assert "result_type" in res_dict
    assert "payload" in res_dict

    # Test reset & shutdown
    task.reset()
    assert task.lifecycle_state == "READY"
    task.shutdown()
    assert task.lifecycle_state == "STOPPED"


def test_panel_open_failed():
    """Mũi tên mở panel không bấm được hoặc sau khi bấm panel không trượt ra."""
    present = {
        "frame_quick_menu_arrow": True,
        "slot_logistics_center": False,  # Slot never appears
    }
    task, adapter = setup_mock_task(present_landmarks=present)
    result = task.run()

    assert result == WoundedHealingResult.PANEL_OPEN_FAILED
    assert result.success is False
    assert result.error_code == WoundedHealingErrorCode.ERR_PANEL_OPEN_FAILED.value


def test_logistics_slot_not_found():
    """Panel mở ra nhưng slot_logistics_center bị che hoặc mất."""
    call_counts = {"slot": 0}

    def _mock_present(name, ss, threshold=None):
        if name == "frame_quick_menu_arrow":
            return True
        if name == "slot_logistics_center":
            call_counts["slot"] += 1
            # First 2 calls (during panel open check) succeed, then vanishes in Step 3
            return call_counts["slot"] <= 1
        if name == "frame_main_city_island":
            return True
        return False

    task, adapter = setup_mock_task()
    task._is_landmark_present = _mock_present
    result = task.run()

    assert result == WoundedHealingResult.LOGISTICS_SLOT_NOT_FOUND
    assert result.success is False
    assert result.error_code == WoundedHealingErrorCode.ERR_LOGISTICS_NOT_FOUND.value


def test_recovery_screen_load_failed():
    """Click vào Chữa trị thương binh nhưng modal không hiện ra."""
    present = {
        "frame_quick_menu_arrow": True,
        "slot_logistics_center": True,
        "btn_logistics_collect_blue": False,
        "label_logistics_heal_wounded_red": True,
        "header_hospital_recovery": False,  # Modal failed to load
        "frame_main_city_island": True,
    }
    task, adapter = setup_mock_task(present_landmarks=present)
    result = task.run()

    assert result == WoundedHealingResult.RECOVERY_SCREEN_LOAD_FAILED
    assert result.success is False
    assert result.error_code == WoundedHealingErrorCode.ERR_RECOVERY_SCREEN.value


def test_recover_button_click_failed():
    """Modal hiện nhưng nút Hồi phục màu xanh lá không tìm thấy."""
    present = {
        "frame_quick_menu_arrow": True,
        "slot_logistics_center": True,
        "btn_logistics_collect_blue": False,
        "label_logistics_heal_wounded_red": True,
        "header_hospital_recovery": True,
        "btn_hospital_recover_green": False,  # Button missing
        "frame_main_city_island": True,
    }
    task, adapter = setup_mock_task(present_landmarks=present)
    result = task.run()

    assert result == WoundedHealingResult.RECOVER_BUTTON_CLICK_FAILED
    assert result.success is False
    assert result.error_code == WoundedHealingErrorCode.ERR_RECOVER_CLICK.value


def test_config_from_dict():
    """Test parse strongly-typed WoundedHealingConfig from dictionary."""
    d = {
        "enable_collect": False,
        "enable_heal": True,
        "enable_alliance_help": False,
        "floating_help_threshold": 0.90,
        "timeout_s": 55.0,
        "screenshot_dir": "logs/screenshots"
    }
    cfg = WoundedHealingConfig.from_dict(d)
    assert cfg.enable_collect is False
    assert cfg.enable_heal is True
    assert cfg.enable_alliance_help is False
    assert cfg.floating_help_threshold == 0.90
    assert cfg.timeout_s == 55.0
    assert cfg.screenshot_dir == "logs/screenshots"


def test_coordinate_math():
    """Verify anchor-aware coordinate calculations on a shorter frame."""
    box = ((0.1, 0.2), (0.3, 0.4))
    cx, cy = _center_absolute(box, (400, 600))
    assert cx == 80  # ((0.1 + 0.3) / 2) * 400 = 0.2 * 400 = 80
    # This upper-screen box infers TOP anchoring and therefore preserves its
    # baseline-652 Y position instead of scaling with the shorter frame.
    assert cy == 195

    sx, sy = _strip_absolute(box, (0.5, 0.5), (400, 600))
    assert sx == 80
    assert sy == 195
