"""
Unit tests for live_validation_formation_ratio.py safety limits and logic.
All tests run purely offline with mocks (no emulator required).
"""

import pytest
from unittest.mock import MagicMock

from live_validation_formation_ratio import (
    SafetyAuditedFormationAdapter,
    FormationRatioSafetyViolation,
    FormationRatioLiveReport,
)


class MockBaseAdapter:
    def __init__(self):
        self.clicks = []
        self.escs = []
        self.text_inputs = []

    def capture_game_area(self):
        import numpy as np
        return np.zeros((652, 400, 3), dtype=np.uint8)

    def click(self, x, y):
        self.clicks.append((x, y))

    def swipe(self, x1, y1, x2, y2):
        pass

    def send_key(self, key):
        if key.upper() == "ESC":
            self.escs.append(key)

    def android_long_press(self, x, y, duration_ms=1800):
        pass

    def android_input_text(self, text):
        self.text_inputs.append(text)

    def android_keyevent(self, keycode):
        pass


def test_safety_click_limit():
    """Verify SafetyAuditor raises exception when exceeding MAX_CLICKS (8)."""
    base = MockBaseAdapter()
    audited = SafetyAuditedFormationAdapter(base)

    for i in range(audited.MAX_CLICKS):
        audited.click(100, 200)

    assert len(audited.clicks) == audited.MAX_CLICKS

    with pytest.raises(FormationRatioSafetyViolation) as exc_info:
        audited.click(100, 200)
    assert "Exceeded maximum allowed clicks" in str(exc_info.value)


def test_safety_swipe_disallowed():
    """Verify exceeding MAX_SWIPES (1) raises safety violation."""
    base = MockBaseAdapter()
    audited = SafetyAuditedFormationAdapter(base)

    for _ in range(audited.MAX_SWIPES):
        audited.swipe(100, 100, 200, 200)

    assert len(audited.swipes) == audited.MAX_SWIPES

    with pytest.raises(FormationRatioSafetyViolation) as exc_info:
        audited.swipe(100, 100, 200, 200)
    assert "Exceeded maximum allowed swipes" in str(exc_info.value)


def test_safety_esc_limit():
    """Verify SafetyAuditor raises exception when exceeding MAX_ESCS (3)."""
    base = MockBaseAdapter()
    audited = SafetyAuditedFormationAdapter(base)

    for i in range(audited.MAX_ESCS):
        audited.send_key("ESC")

    assert len(audited.escs) == audited.MAX_ESCS

    with pytest.raises(FormationRatioSafetyViolation) as exc_info:
        audited.send_key("ESC")
    assert "Exceeded maximum allowed ESCs" in str(exc_info.value)


def test_safety_text_input_tracking():
    """Verify text inputs are properly tracked by auditor."""
    base = MockBaseAdapter()
    audited = SafetyAuditedFormationAdapter(base)

    audited.android_input_text("33")
    audited.android_input_text("50")

    assert audited.text_inputs == ["33", "50"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
