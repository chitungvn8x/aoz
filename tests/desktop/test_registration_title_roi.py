"""
The 'Dang ky tai khoan' title must only count in the upper half of the screen.
On phones the threshold is loose (0.35) and the green quest-tip text near the
bottom of the city HUD matched at ~0.335, making MAIN_CITY look like a modal
(Farm_Phone_02, 2026-12-22: ESC -> exit dialog -> 'Khong' loop until BLOCKED).
"""

from __future__ import annotations

import os

import cv2
import numpy as np

from entry_recovery import EntryRecovery

_PATTERNS = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "patterns"))


class _PhoneAdapter:
    device_type = "PHONE"
    supports_shake = False


def _recovery() -> EntryRecovery:
    return EntryRecovery(adapter=_PhoneAdapter(), pattern_dir=_PATTERNS, sleep_fn=lambda _: None)


def _screen_with_title(y: int) -> tuple:
    rec = _recovery()
    title = rec.registration_modal_patterns["title_dang_ky_tai_khoan.png"]
    sc = np.full((822, 400, 3), 90, dtype=np.uint8)
    th, tw = title.shape[:2]
    sc[y:y + th, 55:55 + tw] = title
    return rec, sc


def test_title_near_bottom_is_not_a_registration_modal():
    rec, sc = _screen_with_title(633)
    ok, reason = rec.is_modal_container_confirmed(sc)
    assert reason != "ACCOUNT_REGISTRATION_MODAL"
    present, _ = rec.is_account_registration_modal_present(sc)
    assert not present


def test_title_in_dialog_header_is_still_detected():
    rec, sc = _screen_with_title(150)
    ok, reason = rec.is_modal_container_confirmed(sc)
    assert ok and reason == "ACCOUNT_REGISTRATION_MODAL"


def test_score_helper_ignores_lower_half():
    rec, sc = _screen_with_title(633)
    title = rec.registration_modal_patterns["title_dang_ky_tai_khoan.png"]
    assert rec._registration_title_score(sc, title) > 0.35
    rec2, sc2 = _screen_with_title(150)
    assert rec2._registration_title_score(sc2, title) < 0.05


def test_march_bar_text_is_not_a_registration_modal():
    """'Thu thap (Tien hanh)' passed the loose phone threshold (Farm_Phone_04, 2026-12-22)."""
    rec = _recovery()
    bar = cv2.imread(os.path.join(os.path.dirname(__file__), "fixtures", "march_bar_gathering.png"))
    sc = np.full((822, 400, 3), 90, dtype=np.uint8)
    sc[85:85 + bar.shape[0], :bar.shape[1]] = bar
    title = rec.registration_modal_patterns["title_dang_ky_tai_khoan.png"]
    assert rec._registration_title_score(sc, title) <= 0.35  # the old check alone is fooled
    assert not rec._registration_title_matches(sc, title, 0.35)
    _, reason = rec.is_modal_container_confirmed(sc)
    assert reason != "ACCOUNT_REGISTRATION_MODAL"
    assert not rec.is_account_registration_modal_present(sc)[0]


def test_blurred_title_is_still_detected():
    rec, sc = _screen_with_title(150)
    sc = cv2.GaussianBlur(sc, (5, 5), 0)
    ok, reason = rec.is_modal_container_confirmed(sc)
    assert ok and reason == "ACCOUNT_REGISTRATION_MODAL"
