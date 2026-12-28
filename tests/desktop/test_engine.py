"""
Unit tests for ProfileRunner and ExecutionEngine.
Verifies failure policies, disconnect handling, and thread isolation.
"""

from unittest.mock import MagicMock, patch
import time
import tempfile
import os
import pytest
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.core.task_registry import TaskRegistry
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.runtime.engine import ProfileRunner, ExecutionEngine


@pytest.fixture
def engine_environment(qapp):
    with tempfile.TemporaryDirectory() as tmpdir:
        storage_path = os.path.join(tmpdir, "test_engine.enc")
        storage = EncryptedLocalStorage(storage_path, machine_id="test-engine-machine")
        p_service = ProfileService(storage)
        s_service = ScriptService(storage, TaskRegistry())
        scheduler = PriorityScheduler()

        # Seed profile & account
        p = p_service.create_profile(name="Test LD 1", device_type="LDPLAYER", device_id="emu-1")
        acc = p_service.add_farm_account(p.id, "Acc 1", "acc1@aoz.local", "pass")
        script = s_service.create_script("Fast Script")
        s_service.append_task_to_script(script.id, "DailyActivities")

        yield storage, p_service, s_service, scheduler, p, acc, script


def test_profile_runner_disconnect_policy_blocked(engine_environment):
    storage, p_service, s_service, scheduler, p, acc, script = engine_environment

    # Mock adapter factory that always raises connection error
    def failing_factory(prof):
        raise ConnectionError("Emulator unreachable")

    runner = ProfileRunner(
        profile_id=p.id,
        profile_service=p_service,
        script_service=s_service,
        scheduler=scheduler,
        device_adapter_factory=failing_factory
    )

    blocked_reasons = []
    runner.profile_blocked.connect(lambda pid, reason: blocked_reasons.append(reason))

    # Run connection check directly
    ok = runner._connect_device_with_retry(p)

    assert ok is False
    assert len(blocked_reasons) == 1
    assert "Mất kết nối" in blocked_reasons[0]
    # Verify profile status updated to BLOCKED
    updated_p = p_service.get_profile(p.id)
    assert updated_p.status == "BLOCKED"


def test_execution_engine_lifecycle(engine_environment):
    storage, p_service, s_service, scheduler, p, acc, script = engine_environment

    mock_adapter = MagicMock()
    engine = ExecutionEngine(
        profile_service=p_service,
        script_service=s_service,
        scheduler=scheduler,
        device_adapter_factory=lambda prof: mock_adapter
    )

    assert engine.is_profile_running(p.id) is False

    # Start profile
    started = engine.start_profile(p.id)
    assert started is True
    assert engine.is_profile_running(p.id) is True

    # Stop profile
    engine.stop_profile(p.id)
    assert engine.is_profile_running(p.id) is False


class TestExplicitRunIntentSemantics:
    """
    Authoritative test suite for force_run semantics in ExecutionEngine (Tests A -> L).
    Verifies that explicit run intent bypasses ONLY auto_schedule_enabled,
    preserving all other validation policies and backwards compatibility.
    """

    def test_A_default_force_run_is_false(self, engine_environment):
        """Test A: ExecutionEngine.start_profile defaults force_run to False (backward-compatible)."""
        storage, p_service, s_service, scheduler, p, acc, script = engine_environment
        engine = ExecutionEngine(profile_service=p_service, script_service=s_service, scheduler=scheduler)
        import inspect
        sig = inspect.signature(engine.start_profile)
        assert "force_run" in sig.parameters
        assert sig.parameters["force_run"].default is False

    def test_B_start_profile_force_run_false_honors_auto_schedule_enabled(self, engine_environment):
        """Test B: When force_run=False and auto_schedule_enabled=False, script is NOT enqueued."""
        storage, p_service, s_service, scheduler, p, acc, script = engine_environment
        # Turn auto_schedule OFF
        override = s_service.set_account_script_toggle(acc.id, script.id, enabled=True)
        override.auto_schedule_enabled = False
        storage.save_override(override)

        engine = ExecutionEngine(profile_service=p_service, script_service=s_service, scheduler=scheduler)
        # Mock ProfileRunner to not spawn background thread
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            engine.start_profile(p.id, force_run=False)

        assert scheduler.has_queued_item(p.id, acc.id, script.id) is False

    def test_C_start_profile_force_run_true_bypasses_auto_schedule_and_enqueues(self, engine_environment):
        """Test C: When force_run=True, auto_schedule_enabled=False is bypassed and script IS enqueued."""
        storage, p_service, s_service, scheduler, p, acc, script = engine_environment
        # Turn auto_schedule OFF
        override = s_service.set_account_script_toggle(acc.id, script.id, enabled=True)
        override.auto_schedule_enabled = False
        storage.save_override(override)

        engine = ExecutionEngine(profile_service=p_service, script_service=s_service, scheduler=scheduler)
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            engine.start_profile(p.id, force_run=True)

        assert scheduler.has_queued_item(p.id, acc.id, script.id) is True

    def test_D_start_profile_force_run_true_source_is_manual(self, engine_environment):
        """Test D: When force_run=True, enqueued item source is tagged 'MANUAL'."""
        storage, p_service, s_service, scheduler, p, acc, script = engine_environment
        engine = ExecutionEngine(profile_service=p_service, script_service=s_service, scheduler=scheduler)
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            engine.start_profile(p.id, force_run=True)

        item = scheduler.pop_due_script(p.id)
        assert item is not None
        assert item.source == "MANUAL"

    def test_E_start_profile_force_run_false_source_is_user(self, engine_environment):
        """Test E: When force_run=False, enqueued item source is tagged 'USER'."""
        storage, p_service, s_service, scheduler, p, acc, script = engine_environment
        engine = ExecutionEngine(profile_service=p_service, script_service=s_service, scheduler=scheduler)
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            engine.start_profile(p.id, force_run=False)

        item = scheduler.pop_due_script(p.id)
        assert item is not None
        assert item.source == "USER"

    def test_F_start_profile_force_run_true_preserves_override_disabled(self, engine_environment):
        """Test F: When script override enabled=False, force_run=True does NOT enqueue."""
        storage, p_service, s_service, scheduler, p, acc, script = engine_environment
        override = s_service.set_account_script_toggle(acc.id, script.id, enabled=False)
        storage.save_override(override)

        engine = ExecutionEngine(profile_service=p_service, script_service=s_service, scheduler=scheduler)
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            engine.start_profile(p.id, force_run=True)

        assert scheduler.has_queued_item(p.id, acc.id, script.id) is False

    def test_G_start_profile_force_run_true_preserves_no_accounts(self, engine_environment):
        """Test G: Profile with zero accounts enqueues nothing even if force_run=True."""
        storage, p_service, s_service, scheduler, p, acc, script = engine_environment
        p_empty = p_service.create_profile(name="Empty Profile", device_type="LDPLAYER", device_id="emu-empty")
        engine = ExecutionEngine(profile_service=p_service, script_service=s_service, scheduler=scheduler)
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            engine.start_profile(p_empty.id, force_run=True)

        assert len(scheduler._queue) == 0

    def test_H_start_all_ready_default_force_run_is_true(self, engine_environment):
        """Test H: ExecutionEngine.start_all_ready defaults force_run to True."""
        storage, p_service, s_service, scheduler, p, acc, script = engine_environment
        engine = ExecutionEngine(profile_service=p_service, script_service=s_service, scheduler=scheduler)
        import inspect
        sig = inspect.signature(engine.start_all_ready)
        assert "force_run" in sig.parameters
        assert sig.parameters["force_run"].default is True

    def test_I_start_all_ready_propagates_force_run_and_skips_empty_profiles(self, engine_environment):
        """Test I: start_all_ready launches ready profile with accounts and skips profiles with 0 accounts."""
        storage, p_service, s_service, scheduler, p, acc, script = engine_environment
        # p is READY
        p.status = "READY"
        p_service.update_profile(p)
        # Empty phone profile is READY
        p_phone = p_service.create_profile(name="Phone 1", device_type="PHONE", device_id="phone-ser-1")
        p_phone.status = "READY"
        p_service.update_profile(p_phone)

        # Turn auto_schedule OFF on p
        override = s_service.set_account_script_toggle(acc.id, script.id, enabled=True)
        override.auto_schedule_enabled = False
        storage.save_override(override)

        engine = ExecutionEngine(profile_service=p_service, script_service=s_service, scheduler=scheduler)
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            engine.start_all_ready(force_run=True)

        # p should be registered and enqueued
        assert p.id in engine._runners
        assert scheduler.has_queued_item(p.id, acc.id, script.id) is True
        # p_phone should NOT be registered
        assert p_phone.id not in engine._runners

    def test_J_start_all_ready_honors_force_run_false(self, engine_environment):
        """Test J: start_all_ready(force_run=False) respects auto_schedule_enabled=False."""
        storage, p_service, s_service, scheduler, p, acc, script = engine_environment
        p.status = "READY"
        p_service.update_profile(p)
        override = s_service.set_account_script_toggle(acc.id, script.id, enabled=True)
        override.auto_schedule_enabled = False
        storage.save_override(override)

        engine = ExecutionEngine(profile_service=p_service, script_service=s_service, scheduler=scheduler)
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            engine.start_all_ready(force_run=False)

        assert p.id in engine._runners
        assert scheduler.has_queued_item(p.id, acc.id, script.id) is False

    def test_K_multiple_accounts_in_profile_enqueued_on_force_run(self, engine_environment):
        """Test K: Profile with 2 accounts enqueues both accounts on force_run=True."""
        storage, p_service, s_service, scheduler, p, acc1, script = engine_environment
        acc2 = p_service.add_farm_account(p.id, "Acc 2", "acc2@aoz.local", "pass2")
        for a in (acc1, acc2):
            override = s_service.set_account_script_toggle(a.id, script.id, enabled=True)
            override.auto_schedule_enabled = False
            storage.save_override(override)

        engine = ExecutionEngine(profile_service=p_service, script_service=s_service, scheduler=scheduler)
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            engine.start_profile(p.id, force_run=True)

        assert scheduler.has_queued_item(p.id, acc1.id, script.id) is True
        assert scheduler.has_queued_item(p.id, acc2.id, script.id) is True

    def test_L_anti_duplicate_guard_when_already_running(self, engine_environment):
        """Test L: Calling start_profile on already running profile returns True without duplicate runner."""
        storage, p_service, s_service, scheduler, p, acc, script = engine_environment
        engine = ExecutionEngine(profile_service=p_service, script_service=s_service, scheduler=scheduler)
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            assert engine.start_profile(p.id, force_run=True) is True
            runners_count = len(engine._runners)
            assert engine.start_profile(p.id, force_run=True) is True
            assert len(engine._runners) == runners_count


@pytest.fixture
def scoped_engine_env(qapp):
    with tempfile.TemporaryDirectory() as tmpdir:
        storage_path = os.path.join(tmpdir, "test_scoped_engine.enc")
        storage = EncryptedLocalStorage(storage_path, machine_id="test-scoped-machine")
        p_service = ProfileService(storage)
        s_service = ScriptService(storage, TaskRegistry())
        scheduler = PriorityScheduler()

        script = s_service.create_script("Scoped Test Script")
        s_service.append_task_to_script(script.id, "DailyActivities")

        # Setup 2 LDPlayer profiles with accounts & READY status
        ld1 = p_service.create_profile(name="Farm_LD_01", device_type="LDPLAYER", device_id="emulator-5554")
        ld1.status = "READY"
        p_service.update_profile(ld1)
        acc_ld1 = p_service.add_farm_account(ld1.id, "Acc LD 1", "accld1@aoz.local", "pass")
        s_service.set_account_script_toggle(acc_ld1.id, script.id, enabled=True)

        ld2 = p_service.create_profile(name="Farm_LD_02", device_type="LDPLAYER", device_id="emulator-5556")
        ld2.status = "READY"
        p_service.update_profile(ld2)
        acc_ld2 = p_service.add_farm_account(ld2.id, "Acc LD 2", "accld2@aoz.local", "pass")
        s_service.set_account_script_toggle(acc_ld2.id, script.id, enabled=True)

        # Setup 5 Phone profiles:
        # Phone 01 & 02: have accounts + READY
        ph1 = p_service.create_profile(name="Farm_Phone_01", device_type="PHONE", device_id="serial-01")
        ph1.status = "READY"
        p_service.update_profile(ph1)
        acc_ph1 = p_service.add_farm_account(ph1.id, "Acc Ph 1", "accph1@aoz.local", "pass")
        s_service.set_account_script_toggle(acc_ph1.id, script.id, enabled=True)

        ph2 = p_service.create_profile(name="Farm_Phone_02", device_type="PHONE", device_id="serial-02")
        ph2.status = "READY"
        p_service.update_profile(ph2)
        acc_ph2 = p_service.add_farm_account(ph2.id, "Acc Ph 2", "accph2@aoz.local", "pass")
        s_service.set_account_script_toggle(acc_ph2.id, script.id, enabled=True)

        # Phone 03-05: NO accounts
        ph3 = p_service.create_profile(name="Farm_Phone_03", device_type="PHONE", device_id="serial-03")
        ph3.status = "READY"
        p_service.update_profile(ph3)

        ph4 = p_service.create_profile(name="Farm_Phone_04", device_type="PHONE", device_id="serial-04")
        ph4.status = "READY"
        p_service.update_profile(ph4)

        ph5 = p_service.create_profile(name="Farm_Phone_05", device_type="PHONE", device_id="serial-05")
        ph5.status = "READY"
        p_service.update_profile(ph5)

        yield {
            "storage": storage,
            "p_service": p_service,
            "s_service": s_service,
            "scheduler": scheduler,
            "ld_profiles": [ld1, ld2],
            "phone_with_accounts": [ph1, ph2],
            "phone_without_accounts": [ph3, ph4, ph5],
            "script": script,
        }


class TestScopedPhoneRunReady:
    """
    Authoritative test suite for Scoped Phone-only Run All Ready (Tests A -> H).
    Verifies backward compatibility, filtering precision, and exclusion guarantees.
    """

    def test_A_device_type_none_preserves_global_behavior(self, scoped_engine_env):
        """TEST A: device_type=None preserves existing global behavior across all device types."""
        env = scoped_engine_env
        engine = ExecutionEngine(
            profile_service=env["p_service"],
            script_service=env["s_service"],
            scheduler=env["scheduler"],
        )
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            engine.start_all_ready(force_run=True, device_type=None)

        # Both LDPlayer profiles and both Phone profiles with accounts should be running (total 4)
        for ld in env["ld_profiles"]:
            assert ld.id in engine._runners, f"LDPlayer {ld.name} should run in global mode"
        for ph in env["phone_with_accounts"]:
            assert ph.id in engine._runners, f"Phone {ph.name} should run in global mode"
        assert len(engine._runners) == 4

    def test_B_device_type_phone_evaluates_only_phone_candidates(self, scoped_engine_env):
        """TEST B: device_type='PHONE' scopes candidate evaluation strictly to PHONE devices."""
        env = scoped_engine_env
        engine = ExecutionEngine(
            profile_service=env["p_service"],
            script_service=env["s_service"],
            scheduler=env["scheduler"],
        )
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            engine.start_all_ready(force_run=True, device_type="PHONE")

        # None of the LDPlayer profiles should be started
        for ld in env["ld_profiles"]:
            assert ld.id not in engine._runners, f"LDPlayer {ld.name} must not be evaluated under PHONE scope"

        # Active runners must only be PHONE
        for runner_pid in engine._runners:
            p = env["p_service"].get_profile(runner_pid)
            assert p.device_type == "PHONE"

    def test_C_phone_01_and_02_with_accounts_ready_count_is_two(self, scoped_engine_env):
        """TEST C: Phone 01 and Phone 02 with accounts result in exactly ready count = 2."""
        env = scoped_engine_env
        engine = ExecutionEngine(
            profile_service=env["p_service"],
            script_service=env["s_service"],
            scheduler=env["scheduler"],
        )
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            engine.start_all_ready(force_run=True, device_type="PHONE")

        ready_pids = [p.id for p in env["phone_with_accounts"]]
        assert len(engine._runners) == 2
        for pid in ready_pids:
            assert pid in engine._runners

    def test_D_phone_03_to_05_without_accounts_are_skipped(self, scoped_engine_env):
        """TEST D: Phone 03, 04, 05 without accounts are skipped even though status is READY."""
        env = scoped_engine_env
        engine = ExecutionEngine(
            profile_service=env["p_service"],
            script_service=env["s_service"],
            scheduler=env["scheduler"],
        )
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            engine.start_all_ready(force_run=True, device_type="PHONE")

        for ph in env["phone_without_accounts"]:
            assert ph.id not in engine._runners, f"Phone without accounts {ph.name} must be skipped"

    def test_E_ldplayer_ready_with_accounts_strictly_excluded_from_phone_scope(self, scoped_engine_env):
        """TEST E: LDPlayer status=READY with accounts is strictly excluded from PHONE scope."""
        env = scoped_engine_env
        engine = ExecutionEngine(
            profile_service=env["p_service"],
            script_service=env["s_service"],
            scheduler=env["scheduler"],
        )
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            engine.start_all_ready(force_run=True, device_type="PHONE")

        for ld in env["ld_profiles"]:
            assert ld.id not in engine._runners, f"LDPlayer {ld.name} with READY status must be excluded"

    def test_F_unknown_device_type_returns_empty_and_runs_nothing(self, scoped_engine_env):
        """TEST F: Unknown device_type returns empty and launches no profiles."""
        env = scoped_engine_env
        engine = ExecutionEngine(
            profile_service=env["p_service"],
            script_service=env["s_service"],
            scheduler=env["scheduler"],
        )
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            engine.start_all_ready(force_run=True, device_type="UNKNOWN_HARDWARE")

        assert len(engine._runners) == 0

    def test_G_force_run_parameter_passed_accurately(self, scoped_engine_env):
        """TEST G: force_run=True (and False) is passed down accurately to start_profile."""
        env = scoped_engine_env
        engine = ExecutionEngine(
            profile_service=env["p_service"],
            script_service=env["s_service"],
            scheduler=env["scheduler"],
        )
        with patch.object(engine, "start_profile", return_value=True) as mock_start_profile:
            engine.start_all_ready(force_run=True, device_type="PHONE")

            assert mock_start_profile.call_count == 2
            expected_pids = {p.id for p in env["phone_with_accounts"]}
            called_pids = {call.args[0] for call in mock_start_profile.call_args_list}
            assert called_pids == expected_pids
            for call in mock_start_profile.call_args_list:
                assert call.kwargs.get("force_run") is True

    def test_H_backward_compatible_caller_without_device_type_argument(self, scoped_engine_env):
        """TEST H: Backward-compatible callers calling start_all_ready() without device_type work normally."""
        env = scoped_engine_env
        engine = ExecutionEngine(
            profile_service=env["p_service"],
            script_service=env["s_service"],
            scheduler=env["scheduler"],
        )
        with patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
            # Call with no arguments at all (defaults: force_run=True, device_type=None)
            engine.start_all_ready()

        assert len(engine._runners) == 4
        for ld in env["ld_profiles"]:
            assert ld.id in engine._runners
        for ph in env["phone_with_accounts"]:
            assert ph.id in engine._runners


class TestPostSwitchIdentityVerification:
    """Verify post-switch EntryRecovery retry and MISMATCH-only blocking."""

    def _make_runner(self, scoped_engine_env):
        from aoz_desktop.runtime.engine import ProfileRunner

        env = scoped_engine_env
        ph = env["phone_with_accounts"][0]
        acc = env["p_service"].list_accounts_for_profile(ph.id)[0]
        runner = ProfileRunner(
            profile_id=ph.id,
            profile_service=env["p_service"],
            script_service=env["s_service"],
            scheduler=env["scheduler"],
            device_adapter_factory=lambda _: MagicMock(),
        )
        runner._device_adapter = MagicMock()
        return runner, ph, acc

    def test_post_switch_unavailable_recovers_via_entry_recovery_and_proceeds(self, scoped_engine_env):
        from aoz_desktop.runtime.engine import IDENTITY_MATCH, IDENTITY_UNAVAILABLE

        runner, ph, acc = self._make_runner(scoped_engine_env)
        with patch.object(
            runner,
            "_verify_in_game_account_identity",
            side_effect=[IDENTITY_UNAVAILABLE, IDENTITY_UNAVAILABLE, IDENTITY_MATCH],
        ) as mock_verify, \
             patch("switch_account_task.SwitchAccountTask") as MockSwitchTask, \
             patch("entry_recovery.EntryRecovery") as MockRecovery:
            MockSwitchTask.return_value.run.return_value = MagicMock(success=True, summary="OK", error_code="")
            MockRecovery.return_value.safe_return_to_target.return_value = (True, None, "REACHED_TARGET")

            ok = runner._switch_to_account_if_needed(ph, acc.id)

        assert ok is True
        assert mock_verify.call_count == 3
        MockRecovery.return_value.safe_return_to_target.assert_called_once()
        assert ph.status != "BLOCKED"

    def test_post_switch_still_unavailable_after_recovery_is_a_retryable_failure(self, scoped_engine_env):
        from aoz_desktop.runtime.engine import IDENTITY_UNAVAILABLE

        runner, ph, acc = self._make_runner(scoped_engine_env)
        runner.NAME_RETRY_S = 0
        logs = []
        runner.log_emitted.connect(lambda lvl, cat, msg: logs.append((lvl, cat, msg)))

        with patch.object(
            runner,
            "_verify_in_game_account_identity",
            side_effect=[IDENTITY_UNAVAILABLE] * 4,
        ) as mock_verify, \
             patch("switch_account_task.SwitchAccountTask") as MockSwitchTask, \
             patch("entry_recovery.EntryRecovery") as MockRecovery:
            MockSwitchTask.return_value.run.return_value = MagicMock(success=True, summary="OK", error_code="")
            MockRecovery.return_value.safe_return_to_target.return_value = (False, None, "MAX_STEPS")

            ok = runner._switch_to_account_if_needed(ph, acc.id)

        assert ok is False and runner._switch_retryable
        assert mock_verify.call_count == 4
        assert MockRecovery.return_value.safe_return_to_target.call_count == 2
        assert any(lvl == "ERROR" and "unavailable" in msg.lower() for lvl, _, msg in logs)
        assert ph.status != "BLOCKED"

    def test_post_switch_explicit_mismatch_fails(self, scoped_engine_env):
        from aoz_desktop.runtime.engine import IDENTITY_MISMATCH, IDENTITY_UNAVAILABLE

        runner, ph, acc = self._make_runner(scoped_engine_env)
        with patch.object(
            runner,
            "_verify_in_game_account_identity",
            side_effect=[IDENTITY_UNAVAILABLE, IDENTITY_MISMATCH],
        ) as mock_verify, \
             patch("switch_account_task.SwitchAccountTask") as MockSwitchTask, \
             patch("entry_recovery.EntryRecovery") as MockRecovery:
            MockSwitchTask.return_value.run.return_value = MagicMock(success=True, summary="OK", error_code="")

            ok = runner._switch_to_account_if_needed(ph, acc.id)

        assert ok is False
        assert mock_verify.call_count == 2
        MockRecovery.return_value.safe_return_to_target.assert_not_called()


def test_emit_log_emitted_writes_to_python_logger(scoped_engine_env, caplog):
    import logging
    from aoz_desktop.runtime.engine import ProfileRunner

    env = scoped_engine_env
    ph = env["phone_with_accounts"][0]
    runner = ProfileRunner(
        profile_id=ph.id,
        profile_service=env["p_service"],
        script_service=env["s_service"],
        scheduler=env["scheduler"],
        device_adapter_factory=lambda _: MagicMock(),
    )

    with caplog.at_level(logging.INFO, logger="aoz_desktop.runtime.engine"):
        runner._emit("log_emitted", "INFO", "TASK", "Task started")
        runner._emit("log_emitted", "WARNING", "ACCOUNT", "Identity unavailable")
        runner._emit("log_emitted", "ERROR", "SCRIPT", "Account switch failed")

    assert any(r.levelno == logging.INFO and f"[{ph.id}][TASK] Task started" in r.message for r in caplog.records)
    assert any(r.levelno == logging.WARNING and f"[{ph.id}][ACCOUNT] Identity unavailable" in r.message for r in caplog.records)
    assert any(r.levelno == logging.ERROR and f"[{ph.id}][SCRIPT] Account switch failed" in r.message for r in caplog.records)


def test_execution_bridge_wires_engine_log_to_log_emitted(scoped_engine_env):
    from aoz_desktop.runtime.engine import ExecutionEngine
    from aoz_desktop.bridge.aoz_bridge import ExecutionBridge

    env = scoped_engine_env
    engine = ExecutionEngine(
        profile_service=env["p_service"],
        script_service=env["s_service"],
        scheduler=env["scheduler"],
    )
    bridge = ExecutionBridge(engine=engine)
    received = []
    bridge.logEmitted.connect(lambda lvl, msg, ts: received.append((lvl, msg, ts)))

    engine.engine_log.emit("ERROR", "ACCOUNT", "Post-switch mismatch")

    assert len(received) == 1
    lvl, msg, ts = received[0]
    assert lvl == "ERROR"
    assert msg == "[ACCOUNT] Post-switch mismatch"
    assert isinstance(ts, str) and len(ts) == 8


def test_start_profile_prioritizes_selected_account_id_first(scoped_engine_env):
    from aoz_desktop.runtime.engine import ExecutionEngine

    env = scoped_engine_env
    p_service = env["p_service"]
    s_service = env["s_service"]
    scheduler = env["scheduler"]

    p = p_service.create_profile("OrderedPhone", "LDPLAYER", "emulator-5599")
    acc1 = p_service.add_farm_account(p.id, "AccFirst", "u1@example.com", "pw1")
    acc2 = p_service.add_farm_account(p.id, "AccSecond", "u2@example.com", "pw2")
    p.selected_account_id = acc2.id
    p_service.update_profile(p)

    engine = ExecutionEngine(
        profile_service=p_service,
        script_service=s_service,
        scheduler=scheduler,
        device_adapter_factory=lambda _: MagicMock(),
    )
    scheduled_accounts = []
    orig_schedule = scheduler.schedule_script

    def capture_schedule(*args, **kwargs):
        acc_id = kwargs.get("account_id") if "account_id" in kwargs else args[1]
        scheduled_accounts.append(acc_id)
        return orig_schedule(*args, **kwargs)

    with patch.object(engine, "_device_available", return_value=True), \
         patch.object(scheduler, "schedule_script", side_effect=capture_schedule), \
         patch("aoz_desktop.runtime.engine.ProfileRunner.start"):
        ok = engine.start_profile(p.id, force_run=True)

    assert ok is True
    assert scheduled_accounts == [acc2.id, acc1.id]


def test_boundary_entry_recovers_via_ensure_entry_state_without_locking_phone(scoped_engine_env):
    from aoz_desktop.runtime.engine import ProfileRunner
    from entry_recovery import EntryState

    env = scoped_engine_env
    ph = env["phone_with_accounts"][0]
    acc = env["p_service"].list_accounts_for_profile(ph.id)[0]
    script = env["s_service"].list_scripts()[0]

    runner = ProfileRunner(
        profile_id=ph.id,
        profile_service=env["p_service"],
        script_service=env["s_service"],
        scheduler=env["scheduler"],
        device_adapter_factory=lambda _: MagicMock(),
    )
    runner._device_adapter = MagicMock()

    mock_res = MagicMock(success=True, status="COMPLETED", result_type="SUCCESS", summary="OK", error_code="", next_wake_at=None)
    with patch("entry_recovery.EntryRecovery") as MockRecovery, \
         patch("aoz_desktop.runtime.engine.UnifiedTaskAdapter") as MockAdapter:
        rec = MockRecovery.return_value
        rec.capture_screenshot.return_value = MagicMock()
        rec.detect_state.side_effect = [(EntryState.UNKNOWN, 0.0), (EntryState.MAIN_CITY, 0.02)]
        rec.is_modal_container_confirmed.return_value = (False, "none")
        rec.safe_return_to_target.return_value = (False, EntryState.UNKNOWN, "MAX_STEPS_EXCEEDED")
        rec.ensure_entry_state.return_value = (True, EntryState.MAIN_CITY)
        MockAdapter.return_value.execute.return_value = mock_res

        ok = runner._execute_single_task_with_recovery(ph, acc.id, script.id, 0, "quest_task")

    assert ok is True
    assert ph.status != "BLOCKED"
    rec.ensure_entry_state.assert_called_once()
    MockAdapter.return_value.execute.assert_called_once()


def test_safe_skip_and_retry_recovery_use_max_steps_8(scoped_engine_env):
    from aoz_desktop.runtime.engine import ProfileRunner
    from entry_recovery import EntryState

    env = scoped_engine_env
    ph = env["phone_with_accounts"][0]
    acc = env["p_service"].list_accounts_for_profile(ph.id)[0]
    script = env["s_service"].list_scripts()[0]

    runner = ProfileRunner(
        profile_id=ph.id,
        profile_service=env["p_service"],
        script_service=env["s_service"],
        scheduler=env["scheduler"],
        device_adapter_factory=lambda _: MagicMock(),
    )
    runner._device_adapter = MagicMock()

    fail_res = MagicMock(success=False, status="FAILED", result_type="FAILED", summary="Nested popup", error_code="ERR", next_wake_at=None)
    with patch("entry_recovery.EntryRecovery") as MockRecovery, \
         patch("aoz_desktop.runtime.engine.UnifiedTaskAdapter") as MockAdapter, \
         patch("time.sleep"):
        rec = MockRecovery.return_value
        rec.capture_screenshot.return_value = MagicMock()
        # Attempt 1 entry OK (MAIN_CITY), Retry 1 entry UNKNOWN -> recovers with max_steps=8, Retry 1 still fails -> safe_skip with max_steps=8
        rec.detect_state.side_effect = [
            (EntryState.MAIN_CITY, 0.99),
            (EntryState.UNKNOWN, 0.0),
        ]
        rec.is_modal_container_confirmed.return_value = (False, "none")
        rec.safe_return_to_target.return_value = (True, EntryState.MAIN_CITY, "REACHED_TARGET")
        MockAdapter.return_value.execute.return_value = fail_res

        ok = runner._execute_single_task_with_recovery(ph, acc.id, script.id, 0, "building_upgrade_task")

    assert ok is False
    assert ph.status != "BLOCKED"
    assert rec.safe_return_to_target.call_count == 2
    for call in rec.safe_return_to_target.call_args_list:
        assert call.kwargs["max_steps"] == 8


def test_gather_task_receives_existing_gather_due_at_without_mutating_saved_config(scoped_engine_env):
    from aoz_desktop.runtime.engine import ProfileRunner
    from entry_recovery import EntryState

    env = scoped_engine_env
    ph = env["phone_with_accounts"][0]
    acc = env["p_service"].list_accounts_for_profile(ph.id)[0]
    script = env["s_service"].list_scripts()[0]
    existing_due = time.time() + 3600.0
    env["scheduler"].record_gather_wake(ph.id, acc.id, script.id, 0, existing_due)

    runner = ProfileRunner(
        profile_id=ph.id,
        profile_service=env["p_service"],
        script_service=env["s_service"],
        scheduler=env["scheduler"],
        device_adapter_factory=lambda _: MagicMock(),
    )
    runner._device_adapter = MagicMock()

    ok_res = MagicMock(success=True, status="COMPLETED", result_type="QUEUE_FULL", summary="ok", error_code=None, next_wake_at=existing_due, telemetry={}, elapsed_seconds=0.1)
    with patch("entry_recovery.EntryRecovery") as MockRecovery, \
         patch("aoz_desktop.runtime.engine.UnifiedTaskAdapter") as MockAdapter:
        rec = MockRecovery.return_value
        rec.capture_screenshot.return_value = MagicMock()
        rec.detect_state.return_value = (EntryState.WORLD_MAP_READY, 0.99)
        rec.is_modal_container_confirmed.return_value = (False, "none")
        MockAdapter.return_value.execute.return_value = ok_res

        ok = runner._execute_single_task_with_recovery(ph, acc.id, script.id, 0, "gather_task")

    assert ok is True
    passed_cfg = MockAdapter.return_value.execute.call_args[0][0]
    assert passed_cfg["_existing_gather_due_at"] == pytest.approx(existing_due)
    saved_cfg = env["s_service"].get_effective_task_config(acc.id, script.id, "gather_task", profile_id=ph.id)
    assert "_existing_gather_due_at" not in saved_cfg


@pytest.mark.parametrize("mode,auto,kept", [("GATHER", True, True), ("USER", True, False), ("GATHER", False, False)])
def test_building_time_is_recorded_only_for_the_auto_schedule(scoped_engine_env, mode, auto, kept):
    from aoz_desktop.runtime.engine import ProfileRunner

    env = scoped_engine_env
    ph = env["phone_with_accounts"][0]
    runner = ProfileRunner(profile_id=ph.id, profile_service=env["p_service"], script_service=env["s_service"],
                           scheduler=env["scheduler"], device_adapter_factory=lambda _: MagicMock())
    eff = {"schedule_mode": mode, "auto_schedule_enabled": auto}
    with patch.object(env["s_service"], "resolve_effective_schedule", return_value=eff):
        assert runner._follows_dynamic_schedule("acc", "script") is kept


def test_refill_tries_are_counted_until_all_fleets_are_out(scoped_engine_env):
    from aoz_desktop.runtime.engine import ProfileRunner

    env = scoped_engine_env
    ph = env["phone_with_accounts"][0]
    runner = ProfileRunner(profile_id=ph.id, profile_service=env["p_service"], script_service=env["s_service"],
                           scheduler=env["scheduler"], device_adapter_factory=lambda _: MagicMock())

    def after(out, refill, fleets=()):
        runner._remember_gather("acc", "script", {
            "fleets_out": out, "fleet_count": 3, "refill_retry": refill, "fleets": list(fleets)})
        return runner._gather_memory[("acc", "script")]

    assert after(2, True, [{"travel": 4000}])["refills"] == 1
    assert after(2, True)["refills"] == 2
    assert after(2, False)["refills"] == 2                # still short: no third try in a row
    assert after(3, False, [{"travel": 60}]) == {"refills": 0, "fleets": [{"travel": 60}]}


