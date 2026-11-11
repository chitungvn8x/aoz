"""Targeted acceptance tests for bounded Entry/Recovery popup handling."""

from __future__ import annotations

import os
import re
from unittest.mock import MagicMock, patch

import numpy as np

from entry_recovery import EntryRecovery, EntryState


class RecordingAdapter:
    def __init__(self):
        self.actions = []

    def android_keyevent(self, keycode):
        self.actions.append(("esc", keycode))

    def click(self, x, y):
        self.actions.append(("click", x, y))

    def get_current_package(self):
        return "com.camelgames.aoz.vn"


def _screen(value):
    return np.full((652, 400, 3), value, dtype=np.uint8)


def _recovery(captures, states):
    adapter = RecordingAdapter()
    sleeps = []
    recovery = EntryRecovery(
        adapter=adapter,
        pattern_dir="__missing_patterns__",
        sleep_fn=sleeps.append,
    )
    recovery.capture_screenshot = MagicMock(side_effect=captures)
    recovery.detect_state = MagicMock(
        side_effect=[(state, 1.0 if state == EntryState.UNKNOWN else 0.01) for state in states]
    )
    recovery.handle_account_registration_modal = MagicMock(return_value=False)
    recovery.handle_login_reward_or_modal = MagicMock(return_value=False)
    recovery._is_protected_state = MagicMock(return_value=(False, "NOT_PROTECTED"))
    recovery._is_aoz_foreground = MagicMock(return_value=True)
    recovery.is_exit_game_modal_present = MagicMock(return_value=(False, None))
    recovery.find_contextual_close_x = MagicMock(return_value=None)
    return recovery, adapter, sleeps


def test_unknown_without_known_x_still_uses_esc_first_and_recovers():
    unknown = _screen(90)
    city = _screen(160)
    recovery, adapter, sleeps = _recovery(
        [unknown, city],
        [EntryState.UNKNOWN, EntryState.MAIN_CITY],
    )
    recovery.find_close_x_button = MagicMock(return_value=None)

    ok, state = recovery.ensure_entry_state(EntryState.MAIN_CITY, allow_esc=False)

    assert (ok, state) == (True, EntryState.MAIN_CITY)
    assert adapter.actions == [("esc", 4)]
    assert sleeps == [1.5]
    recovery.find_close_x_button.assert_not_called()


def test_close_x_is_resolved_only_after_esc_fails_then_verified():
    unknown = _screen(90)
    persisted = _screen(91)
    city = _screen(160)
    recovery, adapter, sleeps = _recovery(
        [unknown, persisted, city],
        [EntryState.UNKNOWN, EntryState.UNKNOWN, EntryState.MAIN_CITY],
    )
    recovery.find_close_x_button = MagicMock(return_value=(350, 120))

    ok, state = recovery.ensure_entry_state(EntryState.MAIN_CITY)

    assert (ok, state) == (True, EntryState.MAIN_CITY)
    assert adapter.actions == [("esc", 4), ("click", 350, 120)]
    assert sleeps == [1.5, 1.5]
    assert recovery.find_close_x_button.call_args.args[0] is persisted


def test_exit_game_modal_triggered_by_esc_is_intercepted_with_khong():
    unknown = _screen(90)
    exit_modal = _screen(70)
    city = _screen(160)
    recovery, adapter, _ = _recovery(
        [unknown, exit_modal, city],
        [EntryState.UNKNOWN, EntryState.MAIN_CITY],
    )

    def detect_exit(frame):
        if frame is exit_modal:
            return True, (170, 370)
        return False, None

    recovery.is_exit_game_modal_present = MagicMock(side_effect=detect_exit)
    recovery.find_close_x_button = MagicMock(return_value=None)

    ok, state = recovery.ensure_entry_state(EntryState.MAIN_CITY)

    assert (ok, state) == (True, EntryState.MAIN_CITY)
    assert adapter.actions == [("esc", 4), ("click", 170, 370)]
    recovery.find_close_x_button.assert_not_called()


def test_protected_unknown_state_never_receives_generic_esc_or_x():
    login = _screen(110)
    recovery, adapter, _ = _recovery(
        [login, login],
        [EntryState.UNKNOWN, EntryState.UNKNOWN],
    )
    recovery._is_protected_state = MagicMock(return_value=(True, "LOGIN_SCREEN"))
    recovery.find_close_x_button = MagicMock(return_value=(350, 120))

    ok, state = recovery.ensure_entry_state(EntryState.MAIN_CITY, max_attempts=1)

    assert (ok, state) == (False, EntryState.UNKNOWN)
    assert adapter.actions == []
    recovery.find_close_x_button.assert_not_called()


def test_persistent_popup_is_blocked_after_exactly_one_esc_and_one_x():
    unknown = _screen(90)
    persisted = _screen(91)
    still_blocked = _screen(92)
    recovery, adapter, sleeps = _recovery(
        [unknown, persisted, still_blocked],
        [EntryState.UNKNOWN, EntryState.UNKNOWN, EntryState.UNKNOWN],
    )
    recovery.find_close_x_button = MagicMock(return_value=(350, 120))
    recovery._save_popup_blocked_evidence = MagicMock(
        return_value=os.path.join("scratch", "popup_blocked_test.png")
    )

    ok, state = recovery.ensure_entry_state(EntryState.MAIN_CITY, max_attempts=8)

    assert (ok, state) == (False, EntryState.UNKNOWN)
    assert adapter.actions == [("esc", 4), ("click", 350, 120)]
    assert sleeps == [1.5, 1.5]
    recovery._save_popup_blocked_evidence.assert_called_once_with(still_blocked)


def test_no_reliable_x_fails_closed_and_evidence_filename_is_standardized():
    unknown = _screen(90)
    persisted = _screen(91)
    recovery, adapter, _ = _recovery(
        [unknown, persisted],
        [EntryState.UNKNOWN, EntryState.UNKNOWN],
    )
    recovery.find_close_x_button = MagicMock(return_value=None)
    recovery.find_contextual_close_x = MagicMock(return_value=None)

    with patch("entry_recovery.cv2.imwrite", return_value=True) as imwrite:
        ok, state = recovery.ensure_entry_state(EntryState.MAIN_CITY)

    assert (ok, state) == (False, EntryState.UNKNOWN)
    assert adapter.actions == [("esc", 4)]
    evidence_path = imwrite.call_args.args[0].replace("\\", "/")
    assert re.search(r"scratch/popup_blocked_\d{8}_\d{6}_\d{3}\.png$", evidence_path)


def test_dismiss_all_popups_uses_same_esc_first_policy_without_known_x():
    unknown = _screen(90)
    world = _screen(160)
    recovery, adapter, sleeps = _recovery(
        [unknown, world],
        [EntryState.UNKNOWN, EntryState.WORLD_MAP_READY],
    )
    recovery.find_close_x_button = MagicMock(return_value=None)

    ok, state = recovery.dismiss_all_popups(max_attempts=4)

    assert (ok, state) == (True, EntryState.WORLD_MAP_READY)
    assert adapter.actions == [("esc", 4)]
    assert sleeps == [1.5]
    recovery.find_close_x_button.assert_not_called()

