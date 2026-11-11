"""Targeted offline gates for Daily Login ownership consolidation."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np

from aoz_desktop.core.task_adapter import UnifiedTaskAdapter
from aoz_desktop.core.task_registry import TaskRegistry
from daily_login_task import DailyLoginConfig, DailyLoginResult, DailyLoginTask
from entry_recovery import EntryRecovery, EntryState


class RecordingAdapter:
    device_type = "TEST"

    def __init__(self, frame=None):
        self.frame = frame if frame is not None else np.zeros((652, 400, 3), dtype=np.uint8)
        self.clicks = []

    def capture(self):
        return self.frame.copy()

    def capture_screenshot(self):
        return self.capture()

    def click(self, x, y):
        self.clicks.append((x, y))


def _pattern(seed, height, width):
    return np.random.default_rng(seed).integers(0, 256, (height, width, 3), dtype=np.uint8)


def _place(frame, pattern, x, y):
    height, width = pattern.shape[:2]
    frame[y:y + height, x:x + width] = pattern


def test_entry_recovery_claim_with_button():
    frame = np.zeros((652, 400, 3), dtype=np.uint8)
    post_claim = np.zeros_like(frame)
    header = _pattern(1, 20, 80)
    button = _pattern(2, 24, 60)
    congrats = _pattern(3, 18, 100)
    _place(frame, header, 100, 60)
    _place(frame, button, 170, 480)
    _place(post_claim, congrats, 120, 100)

    adapter = RecordingAdapter(post_claim)
    recovery = EntryRecovery(adapter=adapter, pattern_dir="__missing__", sleep_fn=lambda _: None)
    recovery.reward_patterns = {
        "header_daily_login_vn.png": header,
        "btn_daily_claim_green.png": button,
        "header_congrats.png": congrats,
    }

    assert recovery.handle_login_reward_or_modal(frame) is True
    assert adapter.clicks == [(200, 492), (200, int(652 * 0.76))]
    assert recovery._last_daily_login_outcome == "CLAIMED"


def test_entry_recovery_header_without_button(caplog):
    frame = np.zeros((652, 400, 3), dtype=np.uint8)
    header = _pattern(4, 20, 80)
    _place(frame, header, 100, 60)
    adapter = RecordingAdapter()
    recovery = EntryRecovery(adapter=adapter, pattern_dir="__missing__", sleep_fn=lambda _: None)
    recovery.reward_patterns = {"header_daily_login_vn.png": header}

    with caplog.at_level("WARNING"):
        assert recovery.handle_login_reward_or_modal(frame) is False
    assert adapter.clicks == []
    assert recovery._last_daily_login_outcome == "BUTTON_NOT_FOUND"
    assert "DAILY_LOGIN_BUTTON_NOT_FOUND" in caplog.text


def test_entry_recovery_header_without_button_blocks_generic_recovery():
    frame = np.zeros((652, 400, 3), dtype=np.uint8)
    header = _pattern(40, 20, 80)
    _place(frame, header, 100, 60)
    adapter = RecordingAdapter(frame)
    recovery = EntryRecovery(adapter=adapter, pattern_dir="__missing__", sleep_fn=lambda _: None)
    recovery.reward_patterns = {"header_daily_login_vn.png": header}
    recovery.detect_state = MagicMock(return_value=(EntryState.UNKNOWN, 1.0))
    recovery.handle_exit_game_modal = MagicMock(return_value=False)
    recovery.handle_account_registration_modal = MagicMock(return_value=False)
    recovery.press_esc = MagicMock()
    recovery.find_close_x_button = MagicMock(return_value=(350, 120))

    assert recovery.ensure_entry_state(EntryState.MAIN_CITY, max_attempts=1) == (
        False,
        EntryState.UNKNOWN,
    )
    assert recovery.dismiss_all_popups(max_attempts=1) == (False, EntryState.UNKNOWN)
    recovery.press_esc.assert_not_called()
    recovery.find_close_x_button.assert_not_called()
    assert adapter.clicks == []


def test_entry_recovery_no_header(caplog):
    frame = np.zeros((652, 400, 3), dtype=np.uint8)
    adapter = RecordingAdapter()
    recovery = EntryRecovery(adapter=adapter, pattern_dir="__missing__", sleep_fn=lambda _: None)
    recovery.reward_patterns = {
        "header_daily_login_vn.png": _pattern(5, 20, 80),
        "btn_daily_claim_green.png": _pattern(6, 24, 60),
    }

    with caplog.at_level("DEBUG"):
        assert recovery.handle_login_reward_or_modal(frame) is False
    assert adapter.clicks == []
    assert recovery._last_daily_login_outcome is None
    assert "DAILY_LOGIN_NOT_PRESENT" in caplog.text


def test_daily_login_task_legacy_fast_skip(monkeypatch):
    adapter = RecordingAdapter()
    recovery = MagicMock()
    recovery.capture_screenshot.return_value = adapter.frame
    config = DailyLoginConfig(modal_timeout_s=8.0, poll_interval_s=0.01, timeout_s=5.0)
    task = DailyLoginTask(adapter=adapter, config=config, entry_recovery=recovery, sleep_fn=lambda _: None)
    task.header_daily_login.match = MagicMock(return_value=(False, 1.0, None))
    task.btn_daily_claim.match = MagicMock(return_value=(False, 1.0, None))

    clock = {"value": 0.0}

    def tick():
        clock["value"] += 0.25
        return clock["value"]

    monkeypatch.setattr("daily_login_task.time.time", tick)
    assert task.run() is DailyLoginResult.ALREADY_CLAIMED
    recovery.find_close_x_button.assert_not_called()
    recovery.dismiss_all_popups.assert_not_called()
    recovery.ensure_entry_state.assert_not_called()
    recovery.click.assert_not_called()
    assert task.last_result().payload["modal_observation"] == "NO_MODAL"


def test_task_registry_user_addable():
    metadata = TaskRegistry().get_task_metadata("daily_login_task")
    assert metadata is not None
    assert metadata.user_addable is False
    assert metadata.is_available is True


def test_legacy_script_dispatch():
    adapter = RecordingAdapter()
    dispatcher = UnifiedTaskAdapter("daily_login_task", adapter)
    # Keep module identities stable for the rest of the in-process test session.
    with patch("aoz_desktop.core.task_adapter.importlib.reload", side_effect=lambda module: module):
        result = dispatcher.execute({"modal_timeout_s": 0.0, "poll_interval_s": 0.0})
    assert result.success is True
    assert result.result_type == "ALREADY_CLAIMED"
    assert adapter.clicks == []


def test_desktop_picker_enforces_user_addable_gate():
    source = Path("aoz_desktop/web/scripts/app.js").read_text(encoding="utf-8")
    assert source.count("task.user_addable === false") >= 1
    assert "taskMeta.user_addable === false" in source

