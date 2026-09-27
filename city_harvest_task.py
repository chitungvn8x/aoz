"""
city_harvest_task.py - City Resource Harvest Automation Task for AOZ.

Automates the collection of in-city produced resources (Food, Oil, Steel, Minerals)
by stabilizing the screen at MAIN_CITY and triggering LDPlayer device shake.

Adheres to ADR-0005 Programmatic Application Integration Contract:
  - Strongly typed CityHarvestConfig dataclass
  - Standard CityHarvestState and CityHarvestResult enums
  - Public contract methods: __init__, run, cancel, status, is_running
  - Fail-closed error handling and safety rules (no blind ESC at MAIN_CITY)
"""

from dataclasses import dataclass, field
from enum import Enum
import os
import subprocess
import time
from typing import Callable, Optional, Tuple, Dict, Any

import numpy as np

from entry_recovery import EntryRecovery, EntryState


class CityHarvestState(Enum):
    """Execution states for the City Resource Harvest task."""
    ENTRY = "ENTRY"
    MAIN_CITY = "MAIN_CITY"
    STABILIZING_SCREEN = "STABILIZING_SCREEN"
    SHAKING_DEVICE = "SHAKING_DEVICE"
    HARVEST_VERIFY = "HARVEST_VERIFY"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"


class CityHarvestResult(Enum):
    """Terminal outcomes for the City Resource Harvest task."""
    SUCCESS = "SUCCESS"
    ENTRY_STATE_INVALID = "ENTRY_STATE_INVALID"
    SCREEN_STABILIZATION_FAILED = "SCREEN_STABILIZATION_FAILED"
    SHAKE_EXECUTION_FAILED = "SHAKE_EXECUTION_FAILED"
    CANCELLED = "CANCELLED"
    TECHNICAL_FAILURE = "TECHNICAL_FAILURE"


@dataclass
class CityHarvestConfig:
    """Strongly-typed configuration for City Resource Harvest."""
    max_stabilize_attempts: int = 6
    post_shake_delay_s: float = 2.0
    timeout_s: float = 30.0
    close_threshold: float = 0.12
    pattern_dir: str = "patterns"


class CityHarvestTask:
    """
    City Resource Harvest Task conforming to ADR-0005 programmatic contract.

    Lifecycle:
      1. ENTRY: verify / recover game screen to MAIN_CITY.
      2. STABILIZING_SCREEN: dismiss any promotional ads, login rewards, or modal banners.
      3. SHAKING_DEVICE: send device shake command via adapter.
      4. HARVEST_VERIFY: allow harvest animation to complete and verify clean MAIN_CITY.
      5. COMPLETE: terminal success.
    """

    def __init__(
        self,
        adapter=None,
        config: Optional[CityHarvestConfig] = None,
        entry_recovery: Optional[EntryRecovery] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        on_state_change: Optional[Callable[[CityHarvestState, CityHarvestState], None]] = None,
        on_progress: Optional[Callable[[str, str], None]] = None,
    ):
        self.adapter = adapter
        self.config = config or CityHarvestConfig()
        self.sleep_fn = sleep_fn
        self.on_state_change = on_state_change
        self.on_progress = on_progress

        if entry_recovery is not None:
            self.entry_recovery = entry_recovery
        else:
            self.entry_recovery = EntryRecovery(
                adapter=self.adapter,
                pattern_dir=self.config.pattern_dir,
                sleep_fn=self.sleep_fn,
            )

        # Internal state tracking
        self._state: CityHarvestState = CityHarvestState.UNKNOWN
        self._result: Optional[CityHarvestResult] = None
        self._is_running: bool = False
        self._cancelled: bool = False
        self._error: Optional[str] = None
        self._start_time: Optional[float] = None
        self._end_time: Optional[float] = None

    def _set_state(self, new_state: CityHarvestState) -> None:
        """Update current task state and invoke transition callback."""
        old_state = self._state
        self._state = new_state
        if self.on_state_change is not None and old_state != new_state:
            try:
                self.on_state_change(old_state, new_state)
            except Exception as e:
                print(f"[CityHarvestTask] Warning: on_state_change callback error: {e}")

    def _report_progress(self, step: str, message: str) -> None:
        """Emit progress update event."""
        if self.on_progress is not None:
            try:
                self.on_progress(step, message)
            except Exception as e:
                print(f"[CityHarvestTask] Warning: on_progress callback error: {e}")

    def _check_cancellation(self, cancel_token=None) -> bool:
        """Check if task cancellation was requested."""
        if self._cancelled:
            return True
        if cancel_token is not None:
            if callable(cancel_token):
                return bool(cancel_token())
            if hasattr(cancel_token, "is_cancelled"):
                val = cancel_token.is_cancelled
                return bool(val() if callable(val) else val)
            if hasattr(cancel_token, "is_set"):
                return bool(cancel_token.is_set())
            if isinstance(cancel_token, bool):
                return cancel_token
        return False

    def _check_timeout(self) -> bool:
        """Check if execution exceeded configured timeout_s."""
        if self._start_time is None:
            return False
        return (time.time() - self._start_time) > self.config.timeout_s

    def _trigger_shake(self) -> bool:
        """
        Execute device shake command on LDPlayer.

        Hierarchy:
        1. Custom adapter.shake() if provided (e.g. unit test mocks).
        2. Native LDPlayer CLI command: `ldconsole.exe rock --index <idx>` (official "摇一摇" Shake command).
        3. Win32 fallback: Focus LDPlayer window and send `Ctrl + 6` (default LDPlayer Shake hotkey) with scancode mapping and hold delay.
        """
        if self.adapter is None:
            self._error = "Adapter is None; cannot perform device shake"
            return False

        try:
            # 1. Custom shake method on adapter (e.g. mock or custom adapter)
            if hasattr(self.adapter, "shake") and callable(self.adapter.shake):
                self.adapter.shake()
                return True

            # 2. Primary: Native LDPlayer CLI `rock` command
            ldconsole_path = None
            if hasattr(self.adapter, "_resolve_ldconsole_path") and callable(self.adapter._resolve_ldconsole_path):
                try:
                    ldconsole_path = self.adapter._resolve_ldconsole_path()
                except Exception:
                    pass

            if not ldconsole_path:
                for candidate in [
                    getattr(self.adapter, "_ldconsole_path", None),
                    r"D:\LDPlayer\LDPlayer9\ldconsole.exe",
                    r"C:\LDPlayer\LDPlayer9\ldconsole.exe",
                ]:
                    if candidate and os.path.isfile(candidate):
                        ldconsole_path = candidate
                        break

            if ldconsole_path and os.path.isfile(ldconsole_path):
                idx = 0
                if hasattr(self.adapter, "_resolve_instance_index") and callable(self.adapter._resolve_instance_index):
                    try:
                        idx = self.adapter._resolve_instance_index()
                    except Exception:
                        idx = 0

                try:
                    res = subprocess.run(
                        [ldconsole_path, "rock", "--index", str(idx)],
                        capture_output=True,
                        text=True,
                        timeout=10,
                        shell=False,
                    )
                    if res.returncode == 0:
                        print(f"[CityHarvestTask] Native ldconsole rock dispatched to instance {idx}")
                        return True
                except Exception as e:
                    print(f"[CityHarvestTask] Warning: ldconsole rock failed ({e}), falling back to Ctrl+6")

            # 3. Fallback: Win32 focused Ctrl + 6 hotkey (strictly without F6 to avoid keymapping dialog)
            import ctypes
            user32 = ctypes.windll.user32

            hwnd = getattr(self.adapter, "_hwnd", None)
            if hwnd:
                try:
                    user32.ShowWindow(hwnd, 9)  # SW_RESTORE
                    user32.SetForegroundWindow(hwnd)
                    time.sleep(0.15)
                except Exception:
                    pass

            VK_CONTROL = 0x11
            VK_6 = 0x36
            KEYEVENTF_KEYUP = 0x0002

            scan_mod = user32.MapVirtualKeyW(VK_CONTROL, 0)
            scan_6 = user32.MapVirtualKeyW(VK_6, 0)

            # Modifier DOWN
            user32.keybd_event(VK_CONTROL, scan_mod, 0, 0)
            time.sleep(0.05)

            # Key DOWN
            user32.keybd_event(VK_6, scan_6, 0, 0)
            time.sleep(0.15)

            # Key UP
            user32.keybd_event(VK_6, scan_6, KEYEVENTF_KEYUP, 0)

            # Modifier UP
            time.sleep(0.05)
            user32.keybd_event(VK_CONTROL, scan_mod, KEYEVENTF_KEYUP, 0)

            # Redundancy: if adapter has press_key_combo, also invoke it
            if hasattr(self.adapter, "press_key_combo") and callable(self.adapter.press_key_combo):
                try:
                    self.adapter.press_key_combo("ctrl", "6")
                except Exception:
                    pass

            return True

        except Exception as e:
            self._error = f"Exception during device shake: {e}"
            return False

    def run(self, cancel_token=None) -> CityHarvestResult:
        """
        Execute the City Resource Harvest workflow.

        Args:
            cancel_token: Optional token or callable checked at every step.

        Returns:
            CityHarvestResult enum reflecting final outcome.
        """
        self._is_running = True
        self._error = None
        self._result = None
        self._start_time = time.time()
        self._end_time = None

        try:
            # Immediate pre-flight cancellation check
            if self._check_cancellation(cancel_token):
                self._set_state(CityHarvestState.FAILED)
                self._result = CityHarvestResult.CANCELLED
                return self._result
            # Step 1: Initial Entry Check & Recovery
            self._set_state(CityHarvestState.ENTRY)
            self._report_progress("ENTRY", "Checking initial game entry state")

            if self._check_cancellation(cancel_token):
                self._set_state(CityHarvestState.FAILED)
                self._result = CityHarvestResult.CANCELLED
                return self._result

            # Ensure entry state is MAIN_CITY (allow_esc=False prevents exit dialog)
            reached_entry, current_entry = self.entry_recovery.ensure_entry_state(
                target_state=EntryState.MAIN_CITY,
                max_attempts=self.config.max_stabilize_attempts,
                allow_esc=False,
            )

            if not reached_entry or current_entry != EntryState.MAIN_CITY:
                self._set_state(CityHarvestState.FAILED)
                self._error = f"Unable to reach MAIN_CITY; current state is {current_entry}"
                self._result = CityHarvestResult.ENTRY_STATE_INVALID
                return self._result

            self._set_state(CityHarvestState.MAIN_CITY)

            if self._check_cancellation(cancel_token):
                self._set_state(CityHarvestState.FAILED)
                self._result = CityHarvestResult.CANCELLED
                return self._result

            # Step 2: Screen Stabilization (dismiss popups, promotions, login rewards)
            self._set_state(CityHarvestState.STABILIZING_SCREEN)
            self._report_progress("STABILIZING_SCREEN", "Dismissing popups and promotional overlays")

            stabilized = False
            for attempt in range(self.config.max_stabilize_attempts):
                if self._check_cancellation(cancel_token):
                    self._set_state(CityHarvestState.FAILED)
                    self._result = CityHarvestResult.CANCELLED
                    return self._result

                if self._check_timeout():
                    self._set_state(CityHarvestState.FAILED)
                    self._error = f"Stabilization timed out after {self.config.timeout_s}s"
                    self._result = CityHarvestResult.TECHNICAL_FAILURE
                    return self._result

                screenshot = self.entry_recovery.capture_screenshot()
                if screenshot is None:
                    self.sleep_fn(0.5)
                    continue

                # Priority A: Check and handle login rewards / congratulations modal
                if self.entry_recovery.handle_login_reward_or_modal(screenshot, allow_esc=False):
                    self.sleep_fn(1.0)
                    continue

                # Priority B: Check for Close X button on promotional ads/banners
                close_pos = self.entry_recovery.find_close_x_button(
                    screenshot, threshold=self.config.close_threshold
                )
                if close_pos is not None:
                    self.entry_recovery.click(close_pos[0], close_pos[1])
                    self.sleep_fn(1.0)
                    continue

                # Priority C: Verify screen is clean MAIN_CITY
                st, _ = self.entry_recovery.detect_state(screenshot)
                if st == EntryState.MAIN_CITY:
                    stabilized = True
                    break

                # Unrecognized modal or overlay without Close X: tap neutral area
                # DO NOT send blind ESC at MAIN_CITY
                self.entry_recovery.click(350, 400)
                self.sleep_fn(0.8)

            if not stabilized:
                # Final check to verify if screen is indeed MAIN_CITY without close X
                sc = self.entry_recovery.capture_screenshot()
                close_pos = self.entry_recovery.find_close_x_button(
                    sc, threshold=self.config.close_threshold
                ) if sc is not None else None
                st, _ = self.entry_recovery.detect_state(sc)

                if close_pos is not None or st != EntryState.MAIN_CITY:
                    self._set_state(CityHarvestState.FAILED)
                    self._error = "Screen stabilization failed: popup persists or not in MAIN_CITY"
                    self._result = CityHarvestResult.SCREEN_STABILIZATION_FAILED
                    return self._result

            # Step 3: Trigger Device Shake
            self._set_state(CityHarvestState.SHAKING_DEVICE)
            self._report_progress("SHAKING_DEVICE", "Triggering emulator device shake to harvest resources")

            if self._check_cancellation(cancel_token):
                self._set_state(CityHarvestState.FAILED)
                self._result = CityHarvestResult.CANCELLED
                return self._result

            if self._check_timeout():
                self._set_state(CityHarvestState.FAILED)
                self._error = f"Task timed out before shake after {self.config.timeout_s}s"
                self._result = CityHarvestResult.TECHNICAL_FAILURE
                return self._result

            shake_success = self._trigger_shake()
            if not shake_success:
                self._set_state(CityHarvestState.FAILED)
                self._result = CityHarvestResult.SHAKE_EXECUTION_FAILED
                return self._result

            # Step 4: Settle & Harvest Verification
            self._set_state(CityHarvestState.HARVEST_VERIFY)
            self._report_progress("HARVEST_VERIFY", "Waiting for harvest animation to complete")

            if self._check_cancellation(cancel_token):
                self._set_state(CityHarvestState.FAILED)
                self._result = CityHarvestResult.CANCELLED
                return self._result

            self.sleep_fn(self.config.post_shake_delay_s)

            post_sc = self.entry_recovery.capture_screenshot()
            post_st, _ = self.entry_recovery.detect_state(post_sc)
            if post_st != EntryState.MAIN_CITY:
                self._set_state(CityHarvestState.FAILED)
                self._error = f"Post-shake state invalid: expected MAIN_CITY, got {post_st}"
                self._result = CityHarvestResult.SCREEN_STABILIZATION_FAILED
                return self._result

            # Step 5: Complete
            self._set_state(CityHarvestState.COMPLETE)
            self._report_progress("COMPLETE", "City Resource Harvest completed successfully")
            self._result = CityHarvestResult.SUCCESS
            return self._result

        except Exception as e:
            self._set_state(CityHarvestState.FAILED)
            self._error = f"Technical exception during harvest execution: {e}"
            self._result = CityHarvestResult.TECHNICAL_FAILURE
            return self._result

        finally:
            self._is_running = False
            self._end_time = time.time()

    def cancel(self) -> None:
        """Signal the task to gracefully cancel at the next opportunity."""
        self._cancelled = True

    def is_running(self) -> bool:
        """Return True if task is currently executing."""
        return self._is_running

    def status(self) -> Dict[str, Any]:
        """
        Return structured telemetry and execution status conforming to ADR-0005.
        """
        now = time.time()
        start = self._start_time or now
        end = self._end_time or now
        elapsed = end - start if self._start_time else 0.0

        return {
            "state": self._state.value,
            "result": self._result.value if self._result else None,
            "is_running": self._is_running,
            "cancelled": self._cancelled,
            "error": self._error,
            "elapsed_time": round(elapsed, 3),
        }


if __name__ == "__main__":
    print("[CityHarvestTask] Standalone invocation requested.")
    try:
        from ldplayer_adapter import LDPlayerAdapter
        adapter = LDPlayerAdapter()
        adapter.connect()
        task = CityHarvestTask(adapter=adapter)
        res = task.run()
        print(f"[CityHarvestTask] Finished with result: {res}")
        print(f"[CityHarvestTask] Status: {task.status()}")
    except Exception as exc:
        print(f"[CityHarvestTask] Error in standalone execution: {exc}")
