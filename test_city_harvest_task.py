"""
test_city_harvest_task.py - Unit test suite for CityHarvestTask.

Tests offline functionality, ADR-0005 contract compliance, safety rules,
and fail-closed behavior using mock adapters and mock entry recovery.
"""

from dataclasses import dataclass
import threading
import time
import unittest
from unittest.mock import MagicMock, call

import numpy as np

from city_harvest_task import (
    CityHarvestConfig,
    CityHarvestErrorCode,
    CityHarvestEventType,
    CityHarvestResult,
    CityHarvestState,
    CityHarvestTask,
    CityHarvestTaskResult,
)
from entry_recovery import EntryState


class MockAdapter:
    """Mock LDPlayer adapter simulating shake, key combinations, and clicks."""

    def __init__(self, support_shake_method: bool = True, raise_on_shake: bool = False):
        self.clicks = []
        self.key_combos = []
        self.shake_calls = 0
        self.support_shake_method = support_shake_method
        self.raise_on_shake = raise_on_shake

    def click(self, x: int, y: int) -> None:
        self.clicks.append((x, y))

    def shake(self) -> None:
        if not self.support_shake_method:
            raise AttributeError("shake method not supported")
        if self.raise_on_shake:
            raise RuntimeError("LDPlayer console failed to trigger shake")
        self.shake_calls += 1

    def press_key_combo(self, modifier: str, key: str) -> None:
        if self.raise_on_shake:
            raise RuntimeError("Win32 SendInput failed")
        self.key_combos.append((modifier, key))


class TestCityHarvestTask(unittest.TestCase):
    """Test suite for CityHarvestTask covering all 8 required scenarios and edge cases."""

    def setUp(self):
        self.adapter = MockAdapter()
        self.mock_recovery = MagicMock()
        self.dummy_screen = np.zeros((652, 400, 3), dtype=np.uint8)

        # Default recovery behavior: already at clean MAIN_CITY
        self.mock_recovery.capture_screenshot.return_value = self.dummy_screen
        self.mock_recovery.ensure_entry_state.return_value = (True, EntryState.MAIN_CITY)
        self.mock_recovery.detect_state.return_value = (EntryState.MAIN_CITY, 0.05)
        self.mock_recovery.find_close_x_button.return_value = None
        self.mock_recovery.handle_login_reward_or_modal.return_value = False

        self.config = CityHarvestConfig(
            max_stabilize_attempts=4,
            post_shake_delay_s=0.01,
            timeout_s=5.0,
            close_threshold=0.12,
        )

    def test_harvest_happy_path_from_main_city(self):
        """Scenario 1: Happy path execution starting directly from MAIN_CITY."""
        task = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, CityHarvestResult.SUCCESS)
        self.assertEqual(self.adapter.shake_calls, 1)
        self.assertEqual(task.status()["state"], CityHarvestState.COMPLETE.value)
        self.assertEqual(task.status()["result"], CityHarvestResult.SUCCESS.value)
        self.assertFalse(task.is_running())

    def test_harvest_recovery_from_world_map(self):
        """Scenario 2: Recovery path starting at WORLD_MAP_READY and successfully transitioning to MAIN_CITY."""
        # ensure_entry_state simulates successful toggle from WORLD_MAP to MAIN_CITY
        self.mock_recovery.ensure_entry_state.return_value = (True, EntryState.MAIN_CITY)

        task = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, CityHarvestResult.SUCCESS)
        self.mock_recovery.ensure_entry_state.assert_called_once_with(
            target_state=EntryState.MAIN_CITY,
            max_attempts=self.config.max_stabilize_attempts,
            allow_esc=False,
        )
        self.assertEqual(self.adapter.shake_calls, 1)

    def test_harvest_dismiss_promotion_modals(self):
        """Scenario 3: Dismisses promotional popups with Close X before executing device shake."""
        # First check finds Close X at (350, 120), second check finds clean screen
        self.mock_recovery.find_close_x_button.side_effect = [(350, 120), None, None, None]
        self.mock_recovery.detect_state.side_effect = [
            (EntryState.MAIN_CITY, 0.05),
            (EntryState.MAIN_CITY, 0.05),
            (EntryState.MAIN_CITY, 0.05),
        ]

        task = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, CityHarvestResult.SUCCESS)
        self.mock_recovery.click.assert_called_with(350, 120)
        self.assertEqual(self.adapter.shake_calls, 1)

    def test_harvest_fail_closed_on_sticky_modal(self):
        """Scenario 4: Fails closed when an unclosable/sticky modal persists after max attempts."""
        # find_close_x_button repeatedly detects close X without clearing
        self.mock_recovery.find_close_x_button.return_value = (350, 120)
        self.mock_recovery.detect_state.return_value = (EntryState.UNKNOWN, 0.99)

        task = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, CityHarvestResult.SCREEN_STABILIZATION_FAILED)
        self.assertEqual(self.adapter.shake_calls, 0)  # Never shake on unstable screen
        self.assertEqual(task.status()["state"], CityHarvestState.FAILED.value)

    def test_harvest_fail_closed_on_unreachable_city(self):
        """Scenario 5: Fails closed immediately if ensure_entry_state cannot reach MAIN_CITY."""
        self.mock_recovery.ensure_entry_state.return_value = (False, EntryState.UNKNOWN)

        task = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, CityHarvestResult.ENTRY_STATE_INVALID)
        self.assertEqual(self.adapter.shake_calls, 0)
        self.assertEqual(task.status()["state"], CityHarvestState.FAILED.value)
        # Verify no screen clicks attempted for stabilization
        self.mock_recovery.click.assert_not_called()

    def test_harvest_shake_failure(self):
        """Scenario 6: Gracefully catches and handles adapter shake failure without crashing."""
        failing_adapter = MockAdapter(support_shake_method=True, raise_on_shake=True)

        task = CityHarvestTask(
            adapter=failing_adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, CityHarvestResult.SHAKE_EXECUTION_FAILED)
        self.assertEqual(task.status()["state"], CityHarvestState.FAILED.value)
        self.assertIn("LDPlayer console failed", task.status()["error"])

    def test_harvest_cancellation(self):
        """Scenario 7: Gracefully halts when cancellation token or task.cancel() is triggered."""
        # 7a: Pre-cancelled token via callable
        task_a = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        res_a = task_a.run(cancel_token=lambda: True)
        self.assertEqual(res_a, CityHarvestResult.CANCELLED)
        self.assertEqual(self.adapter.shake_calls, 0)

        # 7b: Task cancel() called before run
        task_b = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        task_b.cancel()
        res_b = task_b.run()
        self.assertEqual(res_b, CityHarvestResult.CANCELLED)
        self.assertTrue(task_b.status()["cancelled"])

        # 7c: threading.Event cancellation token
        stop_event = threading.Event()
        stop_event.set()
        task_c = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        res_c = task_c.run(cancel_token=stop_event)
        self.assertEqual(res_c, CityHarvestResult.CANCELLED)

    def test_adr0005_contract_compliance(self):
        """Scenario 8: Validates full adherence to ADR-0005 programmatic integration contract."""
        state_changes = []
        progress_updates = []

        def on_state(old_st, new_st):
            state_changes.append((old_st, new_st))

        def on_prog(step, msg):
            progress_updates.append((step, msg))

        custom_cfg = CityHarvestConfig(
            max_stabilize_attempts=2,
            post_shake_delay_s=0.01,
            timeout_s=10.0,
            close_threshold=0.10,
        )

        task = CityHarvestTask(
            adapter=self.adapter,
            config=custom_cfg,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
            on_state_change=on_state,
            on_progress=on_prog,
        )

        # Initial contract state
        self.assertFalse(task.is_running())
        init_status = task.status()
        self.assertIn("state", init_status)
        self.assertIn("result", init_status)
        self.assertIn("is_running", init_status)
        self.assertIn("cancelled", init_status)
        self.assertIn("error", init_status)
        self.assertIn("elapsed_time", init_status)
        self.assertFalse(init_status["is_running"])
        self.assertIsNone(init_status["result"])

        # Execute run
        res = task.run()
        self.assertEqual(res, CityHarvestResult.SUCCESS)
        self.assertFalse(task.is_running())

        # Verify callbacks fired in logical progression
        self.assertTrue(len(state_changes) >= 4)
        states_traversed = [new_st for _, new_st in state_changes]
        self.assertIn(CityHarvestState.ENTRY, states_traversed)
        self.assertIn(CityHarvestState.MAIN_CITY, states_traversed)
        self.assertIn(CityHarvestState.STABILIZING_SCREEN, states_traversed)
        self.assertIn(CityHarvestState.SHAKING_DEVICE, states_traversed)
        self.assertIn(CityHarvestState.COMPLETE, states_traversed)

        self.assertTrue(len(progress_updates) >= 4)

        # Final status contract
        final_status = task.status()
        self.assertEqual(final_status["state"], CityHarvestState.COMPLETE.value)
        self.assertEqual(final_status["result"], CityHarvestResult.SUCCESS.value)
        self.assertFalse(final_status["is_running"])
        self.assertFalse(final_status["cancelled"])
        self.assertIsNone(final_status["error"])
        self.assertGreaterEqual(final_status["elapsed_time"], 0.0)

    def test_shake_fallback_to_key_combo(self):
        """Verifies fallback to Win32 Ctrl+6 hotkey when adapter lacks explicit shake() method."""
        class MockAdapterNoShake:
            def __init__(self):
                self.clicks = []
                self.key_combos = []

            def click(self, x: int, y: int):
                self.clicks.append((x, y))

            def press_key_combo(self, modifier: str, key: str):
                self.key_combos.append((modifier, key))

            def _resolve_ldconsole_path(self):
                return r"X:\nonexistent\ldconsole.exe"

        adapter_no_shake = MockAdapterNoShake()

        task = CityHarvestTask(
            adapter=adapter_no_shake,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, CityHarvestResult.SUCCESS)
        self.assertIn(("ctrl", "6"), adapter_no_shake.key_combos)

    def test_post_shake_state_invalid_fails_closed(self):
        """Verifies fail-closed behavior if screen leaves MAIN_CITY after device shake."""
        # Initial is MAIN_CITY, but post-shake screenshot detects UNKNOWN (e.g. crash or popup)
        self.mock_recovery.detect_state.side_effect = [
            (EntryState.MAIN_CITY, 0.05),  # stabilization check
            (EntryState.UNKNOWN, 0.95),    # post-shake check
        ]

        task = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, CityHarvestResult.SCREEN_STABILIZATION_FAILED)
        self.assertEqual(task.status()["state"], CityHarvestState.FAILED.value)

    def test_stabilization_login_reward_call_suppresses_esc(self):
        """CITY :324 call site must pass allow_esc=False (D3) so no ESC can be emitted."""
        task = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        result = task.run()

        self.assertEqual(result, CityHarvestResult.SUCCESS)
        self.mock_recovery.handle_login_reward_or_modal.assert_called_once_with(
            self.dummy_screen, allow_esc=False
        )

    def test_handle_login_reward_signature_accepts_allow_esc(self):
        """Contract check: real EntryRecovery API accepts allow_esc (no silent drift)."""
        import inspect

        from entry_recovery import EntryRecovery

        sig = inspect.signature(EntryRecovery.handle_login_reward_or_modal)
        self.assertIn("allow_esc", sig.parameters)
        self.assertIs(sig.parameters["allow_esc"].default, True)


    # ------------------------------------------------------------------
    # Application-contract substance facets (additive)
    # ------------------------------------------------------------------

    def test_config_schema_exposes_city_harvest_config(self):
        """configuration facet: config_schema() returns a typed property mapping."""
        schema = CityHarvestTask.config_schema()
        self.assertIsInstance(schema, dict)
        expected_keys = [
            "max_stabilize_attempts",
            "post_shake_delay_s",
            "timeout_s",
            "close_threshold",
            "pattern_dir",
        ]
        defaults = CityHarvestConfig()
        for key in expected_keys:
            self.assertIn(key, schema)
            self.assertIn("type", schema[key])
            self.assertIn("default", schema[key])
            self.assertIn("description", schema[key])
            self.assertEqual(schema[key]["default"], getattr(defaults, key))
        self.assertEqual(schema["max_stabilize_attempts"]["type"], "integer")
        self.assertEqual(schema["pattern_dir"]["type"], "string")

    def test_lifecycle_tracking_on_trivial_run(self):
        """lifecycle facet: CREATED -> ... -> RUNNING -> COMPLETED with legal history."""
        task = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )

        self.assertEqual(task.lifecycle_state, "CREATED")
        self.assertEqual(task.status()["lifecycle"], "CREATED")

        result = task.run()

        self.assertEqual(result, CityHarvestResult.SUCCESS)
        status = task.status()
        self.assertEqual(status["lifecycle"], "COMPLETED")
        # domain state key must still be the CityHarvestState value
        self.assertEqual(status["state"], CityHarvestState.COMPLETE.value)

        history = status["lifecycle_history"]
        traversed = [entry["to_state"] for entry in history]
        self.assertIn("RUNNING", traversed)
        self.assertEqual(traversed[-1], "COMPLETED")
        for entry in history:
            self.assertIn(entry["to_state"], CityHarvestTask._LIFECYCLE)
            self.assertIn(
                entry["to_state"],
                CityHarvestTask._ALLOWED_TRANSITIONS[entry["from_state"]],
                f"illegal lifecycle transition {entry}",
            )
            self.assertIn("timestamp", entry)
            self.assertIn("trigger", entry)

    def test_lifecycle_terminal_state_on_failure_and_cancel(self):
        """lifecycle facet: FAILED on fail-closed, CANCELLED on cancellation."""
        # Failure path: sticky modal
        self.mock_recovery.find_close_x_button.return_value = (350, 120)
        self.mock_recovery.detect_state.return_value = (EntryState.UNKNOWN, 0.99)
        failing_task = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self.assertEqual(failing_task.run(), CityHarvestResult.SCREEN_STABILIZATION_FAILED)
        self.assertEqual(failing_task.status()["lifecycle"], "FAILED")

        # Cancel path
        cancelled_task = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        cancelled_task.cancel()
        self.assertEqual(cancelled_task.run(), CityHarvestResult.CANCELLED)
        self.assertEqual(cancelled_task.status()["lifecycle"], "CANCELLED")

    def test_structured_result_fields_after_run(self):
        """result facet: success/result_type/payload/summary exposed additively."""
        task = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        self.assertIsNone(task.last_result())

        result = task.run()
        self.assertEqual(result, CityHarvestResult.SUCCESS)

        structured = task.last_result()
        self.assertIsInstance(structured, CityHarvestTaskResult)
        self.assertTrue(structured.success)
        self.assertEqual(structured.result_type, CityHarvestResult.SUCCESS.value)
        self.assertIsInstance(structured.payload, dict)
        self.assertIn("state", structured.payload)
        self.assertIn("elapsed_time", structured.payload)
        self.assertGreaterEqual(len(structured.summary), 5)
        self.assertIsNone(structured.error_code)

        # status() mirror (status["result"] keeps the legacy enum value)
        status = task.status()
        self.assertEqual(status["result"], CityHarvestResult.SUCCESS.value)
        self.assertIsInstance(status["last_result"], dict)
        self.assertEqual(status["last_result"]["result_type"], CityHarvestResult.SUCCESS.value)
        self.assertEqual(status["last_result"]["success"], True)
        self.assertIn("payload", status["last_result"])
        self.assertIn("summary", status["last_result"])

    def test_error_code_set_on_forced_failure(self):
        """error facet: ERR-* code + recoverable + recovery_action on forced failure."""
        self.mock_recovery.find_close_x_button.return_value = (350, 120)
        self.mock_recovery.detect_state.return_value = (EntryState.UNKNOWN, 0.99)

        task = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
        )
        result = task.run()

        self.assertEqual(result, CityHarvestResult.SCREEN_STABILIZATION_FAILED)
        status = task.status()
        self.assertEqual(
            status["error_code"],
            CityHarvestErrorCode.ERR_SCREEN_STABILIZATION_FAILED.value,
        )
        self.assertRegex(status["error_code"], r"^ERR-[A-Z0-9_-]+$")
        self.assertTrue(status["recoverable"])
        self.assertTrue(status["recovery_action"])
        # legacy string error key unchanged
        self.assertEqual(status["error"], task._error)

        structured = task.last_result()
        self.assertFalse(structured.success)
        self.assertEqual(structured.error_code, status["error_code"])
        self.assertEqual(structured.recoverable, True)
        self.assertTrue(structured.recovery_action)

    def test_typed_events_emitted_with_event_type(self):
        """events facet: STATE_CHANGED / PROGRESS_UPDATED / COMPLETED carry event_type."""
        emitted = []
        task = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
            on_event=emitted.append,
        )
        result = task.run()
        self.assertEqual(result, CityHarvestResult.SUCCESS)

        self.assertTrue(emitted)
        for event in emitted:
            self.assertIn("event_type", event)
        event_types = {event["event_type"] for event in emitted}
        self.assertIn(CityHarvestEventType.STATE_CHANGED.value, event_types)
        self.assertIn(CityHarvestEventType.PROGRESS_UPDATED.value, event_types)
        self.assertIn(CityHarvestEventType.COMPLETED.value, event_types)

        domain_states = [
            event
            for event in emitted
            if event["event_type"] == CityHarvestEventType.STATE_CHANGED.value
            and event.get("scope") == "DOMAIN"
        ]
        self.assertTrue(
            any(event["to_state"] == CityHarvestState.COMPLETE.value for event in domain_states)
        )
        lifecycle_states = [
            event
            for event in emitted
            if event["event_type"] == CityHarvestEventType.STATE_CHANGED.value
            and event.get("scope") == "LIFECYCLE"
        ]
        self.assertTrue(any(event["to_state"] == "COMPLETED" for event in lifecycle_states))

        progress_events = [
            event for event in emitted if event["event_type"] == CityHarvestEventType.PROGRESS_UPDATED.value
        ]
        self.assertTrue(progress_events)
        for event in progress_events:
            self.assertIn("percentage", event)
            self.assertIn("operation", event)

        completed = [event for event in emitted if event["event_type"] == CityHarvestEventType.COMPLETED.value]
        self.assertEqual(completed[-1]["success"], True)

    def test_error_event_emitted_on_failure(self):
        """events facet: ERROR event carries error_code + recoverable."""
        self.mock_recovery.find_close_x_button.return_value = (350, 120)
        self.mock_recovery.detect_state.return_value = (EntryState.UNKNOWN, 0.99)

        emitted = []
        task = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
            on_event=emitted.append,
        )
        task.run()

        error_events = [e for e in emitted if e["event_type"] == CityHarvestEventType.ERROR.value]
        self.assertEqual(len(error_events), 1)
        self.assertEqual(
            error_events[0]["error_code"],
            CityHarvestErrorCode.ERR_SCREEN_STABILIZATION_FAILED.value,
        )
        self.assertIn("recoverable", error_events[0])
        self.assertIn("message", error_events[0])
        completed = [e for e in emitted if e["event_type"] == CityHarvestEventType.COMPLETED.value]
        self.assertEqual(completed[-1]["success"], False)

    def test_warning_event_emitted_on_missing_screenshot(self):
        """events facet: WARNING emitted for non-fatal anomalies (None screenshot)."""
        self.mock_recovery.capture_screenshot.return_value = None

        emitted = []
        task = CityHarvestTask(
            adapter=self.adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
            on_event=emitted.append,
        )
        result = task.run()

        self.assertEqual(result, CityHarvestResult.SUCCESS)
        warnings = [e for e in emitted if e["event_type"] == CityHarvestEventType.WARNING.value]
        self.assertTrue(warnings)
        for event in warnings:
            self.assertIn("message", event)

    def test_unsupported_on_device_terminates_cleanly(self):
        """Forced shake strategy on a device without shake support fails safe.

        (With the default "auto" strategy such devices use tap_bubbles instead,
        see test_city_harvest_bubbles.py.)
        """
        class MockPhoneAdapter:
            supports_shake = False
            def click(self, x, y): pass
            def shake(self): return False

        phone_adapter = MockPhoneAdapter()
        self.config.harvest_strategy = "shake"
        emitted = []
        task = CityHarvestTask(
            adapter=phone_adapter,
            config=self.config,
            entry_recovery=self.mock_recovery,
            sleep_fn=lambda _: None,
            on_event=emitted.append,
        )

        result = task.run()

        self.assertEqual(result, CityHarvestResult.UNSUPPORTED_ON_DEVICE)
        self.assertEqual(task.status()["state"], CityHarvestState.FAILED.value)
        self.assertEqual(task.status()["result"], CityHarvestResult.UNSUPPORTED_ON_DEVICE.value)
        self.assertEqual(task._error_code, CityHarvestErrorCode.ERR_UNSUPPORTED_ON_DEVICE.value)
        self.assertFalse(task.is_running())

        # Verify completed event reports success=False and correct error_code
        completed_events = [e for e in emitted if e["event_type"] == CityHarvestEventType.COMPLETED.value]
        self.assertTrue(completed_events)
        self.assertFalse(completed_events[-1]["success"])
        self.assertEqual(completed_events[-1]["error_code"], CityHarvestErrorCode.ERR_UNSUPPORTED_ON_DEVICE.value)


if __name__ == "__main__":
    unittest.main()

