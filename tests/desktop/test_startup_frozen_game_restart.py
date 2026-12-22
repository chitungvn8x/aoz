"""
Startup frozen-game recovery: when the screen/entry stages fail, the
orchestrator probes for a hung game (still frames that ignore ESC), saves a
debug frame, force-stops + relaunches the game once, and retries. A second
failure still blocks the profile.
"""

from __future__ import annotations

from typing import List
from unittest.mock import MagicMock, patch

import numpy as np

from aoz_desktop.core.models import Profile
from aoz_desktop.runtime.profile_startup_orchestrator import (
    ProfileStartupOrchestrator,
    StartupResult,
)


def _frame(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(40, 220, size=(80, 60, 3), dtype=np.uint8)


class FrameAdapter:
    """Returns queued frames; records ESC presses and shell commands."""

    def __init__(self, frames: List[np.ndarray], after_esc: np.ndarray = None):
        self.frames = list(frames)
        self.after_esc = after_esc
        self.esc = 0
        self.shell: List[str] = []
        self.serial = "SERIAL1"

    def capture_screenshot(self):
        if self.esc and self.after_esc is not None:
            return self.after_esc
        return self.frames.pop(0) if len(self.frames) > 1 else self.frames[0]

    def send_key(self, key):
        if key == "{ESC}":
            self.esc += 1

    def run_shell(self, cmd):
        self.shell.append(cmd)
        return ""


def _orch() -> ProfileStartupOrchestrator:
    return ProfileStartupOrchestrator(discovery_service=MagicMock(), sleep_fn=lambda _: None, poll_interval=0.0)


def _profile() -> Profile:
    return Profile(name="phone_01", device_type="PHONE", device_id="SERIAL1", resolution="400x822", dpi=320)


# ---- detect_game_frozen -------------------------------------------------

def test_still_frames_ignoring_esc_are_frozen():
    f = _frame(1)
    adapter = FrameAdapter([f, f.copy(), f.copy()])
    frozen, reason, _ = _orch().detect_game_frozen(adapter)
    assert frozen and reason == "STILL_FRAMES_NO_INPUT_RESPONSE"
    assert adapter.esc == 1


def test_animating_screen_is_not_frozen():
    adapter = FrameAdapter([_frame(1), _frame(2)])
    frozen, reason, _ = _orch().detect_game_frozen(adapter)
    assert not frozen and reason.startswith("ANIMATING")
    assert adapter.esc == 0


def test_screen_reacting_to_esc_is_not_frozen():
    f = _frame(1)
    adapter = FrameAdapter([f, f.copy(), f.copy()], after_esc=_frame(3))
    frozen, reason, _ = _orch().detect_game_frozen(adapter)
    assert not frozen and reason.startswith("RESPONDS_TO_ESC")


def test_small_noise_still_counts_as_frozen():
    f = _frame(1)
    g = f.copy()
    g[0:2, 0:2] = 255  # 4 px of 4800 < 0.2 %
    adapter = FrameAdapter([f, g, f.copy()])
    frozen, _, _ = _orch().detect_game_frozen(adapter)
    assert frozen


def test_black_screen_is_frozen():
    adapter = FrameAdapter([np.zeros((80, 60, 3), dtype=np.uint8)])
    frozen, reason, _ = _orch().detect_game_frozen(adapter)
    assert frozen and reason == "BLACK_SCREEN"


def test_no_screenshot_is_not_frozen_and_never_raises():
    adapter = MagicMock(spec=["send_key"])
    frozen, reason, _ = _orch().detect_game_frozen(adapter)
    assert not frozen and reason == "NO_SCREENSHOT"


# ---- restart_game -------------------------------------------------------

def test_restart_game_force_stops_then_relaunches():
    orch = _orch()
    adapter = FrameAdapter([_frame(1)])
    orch._active_package = "com.camelgames.aoz.vn"
    with patch.object(orch, "is_game_running", return_value=None), \
         patch.object(orch, "ensure_game_running", return_value=True) as egr:
        assert orch.restart_game(adapter, serial="SERIAL1")
    assert adapter.shell == ["am force-stop com.camelgames.aoz.vn"]
    egr.assert_called_once()


# ---- orchestrate_startup retry ------------------------------------------

def _fail(code="ERR_ENTRY_RECOVERY_FAILED"):
    return StartupResult(success=False, stage="ENTRY_RECOVERY", message="x", error_code=code)


def _run(stage_results, restart_ok=True):
    orch = _orch()
    adapter = FrameAdapter([_frame(1)])
    with patch.object(orch, "ensure_ldplayer_running", return_value=True), \
         patch.object(orch, "ensure_game_running", return_value=True), \
         patch.object(orch, "_run_screen_and_entry_stages", side_effect=stage_results) as stages, \
         patch.object(orch, "detect_game_frozen", return_value=(True, "STILL_FRAMES_NO_INPUT_RESPONSE", _frame(1))), \
         patch.object(orch, "restart_game", return_value=restart_ok) as restart, \
         patch("aoz_desktop.core.debug_frames.save_debug_frame") as save:
        res = orch.orchestrate_startup(_profile(), adapter=adapter)
    return res, stages, restart, save


def test_entry_failure_restarts_game_once_then_succeeds():
    res, stages, restart, save = _run([_fail(), None])
    assert res.success
    assert stages.call_count == 2
    restart.assert_called_once()
    save.assert_called_once()
    assert "GAME_FROZEN" in save.call_args.args[3]


def test_second_failure_still_blocks_and_restarts_only_once():
    res, stages, restart, _ = _run([_fail(), _fail()])
    assert not res.success and res.error_code == "ERR_ENTRY_RECOVERY_FAILED"
    assert stages.call_count == 2
    restart.assert_called_once()


def test_screen_not_ready_also_triggers_restart():
    res, _, restart, _ = _run([_fail("ERR_SCREEN_NOT_READY"), None])
    assert res.success
    restart.assert_called_once()


def test_failed_restart_returns_original_failure():
    res, stages, restart, _ = _run([_fail()], restart_ok=False)
    assert not res.success and res.error_code == "ERR_ENTRY_RECOVERY_FAILED"
    assert stages.call_count == 1


def test_login_failure_does_not_restart():
    res, _, restart, _ = _run([_fail("ERR_INITIAL_LOGIN_FAILED")])
    assert res.error_code == "ERR_INITIAL_LOGIN_FAILED"
    restart.assert_not_called()


def test_cancel_does_not_restart():
    res, _, restart, _ = _run([_fail("ERR_CANCELLED")])
    assert res.error_code == "ERR_CANCELLED"
    restart.assert_not_called()
