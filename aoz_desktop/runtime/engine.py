"""
AOZ Desktop Runtime Execution Engine.
Coordinates ProfileRunners, Device Adapters, Priority Scheduler, and Task Adapters.
Guarantees:
- Background QThread execution (keeps UI responsive).
- Failure Policy: Retry 1 -> Safe-Skip via EntryRecovery.
- Disconnect Policy: Retry 2 times -> BLOCKED status.
- Non-preemptive execution.
"""

from __future__ import annotations

import importlib
import os
import time
import logging
import re
import threading
from typing import Dict, List, Optional, Any, Callable, Tuple
from PyQt6.QtCore import pyqtSignal, QObject

import wifi_devices
from aoz_desktop.core.models import Profile, FarmAccount, SavedScript
from aoz_desktop.core.task_adapter import UnifiedTaskAdapter, TaskExecutionResult
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler, synchronized
from aoz_desktop.runtime import timing
from aoz_desktop.runtime.run_conditions import without_conditions
from aoz_desktop.runtime.run_flow import RunFlow, waiting_note
from aoz_desktop.services.stages import is_ranged
from aoz_desktop.core.debug_frames import save_debug_frame
from device_adapter import GameClosedError

logger = logging.getLogger(__name__)

_AOZ_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_PATTERNS_DIR = os.path.join(_AOZ_ROOT, "patterns")

_PROFILE_BLOCKED_REASONS: Dict[str, str] = {}

IDENTITY_MATCH = "MATCH"
IDENTITY_MISMATCH = "MISMATCH"
IDENTITY_UNAVAILABLE = "UNAVAILABLE"

def get_profile_blocked_reason(profile_id: str) -> Optional[str]:
    """Retrieve explicit audit reason why a profile was marked BLOCKED."""
    return _PROFILE_BLOCKED_REASONS.get(profile_id)

def set_profile_blocked_reason(profile_id: str, reason: Optional[str]) -> None:
    """Record or clear the explicit audit reason for a BLOCKED profile."""
    if reason:
        _PROFILE_BLOCKED_REASONS[profile_id] = reason
    else:
        _PROFILE_BLOCKED_REASONS.pop(profile_id, None)

def clear_profile_blocked_reason(profile_id: str) -> None:
    """Clear explicit audit reason for a profile."""
    _PROFILE_BLOCKED_REASONS.pop(profile_id, None)


def city_name_shown(info_screen: Any, name: str, siblings: List[str]) -> bool:
    """Second reading of the name line in Player Info, for names EasyOCR cannot read (Vietnamese accents).

    Accents are dropped on both sides and the rest must be equal, so a sibling that differs only by accents rules it out.
    """
    try:
        import numpy as np
        from account_creation_task import shows_city_name
        from roi_adapter import ReferenceFrame, get_viewport_insets
        from screen_text import fold

        if not fold(name) or any(fold(name) == fold(other) for other in siblings):
            return False
        height = info_screen.shape[0]
        top, bottom = get_viewport_insets(height)
        content = info_screen[top:height - bottom]
        if len(content) not in ReferenceFrame.CONTENT:
            return False
        framed = np.zeros((ReferenceFrame.TOP + len(content), *info_screen.shape[1:]), info_screen.dtype)
        framed[ReferenceFrame.TOP:] = content
        return shows_city_name(framed, name)
    except Exception as exc:
        logger.debug("Second reading of the city name failed: %s", exc)
        return False


class ProfileRunner(QObject, RunFlow):
    """
    Dedicated background worker executing automation pipeline for one Profile.
    Runs inside a native Python background thread to isolate crashes and preserve GUI responsiveness.
    """

    # Signals to UI
    log_emitted = pyqtSignal(str, str, str)          # level, tag, message
    status_changed = pyqtSignal(str, str)            # profile_id, status ("RUNNING", "IDLE", "BLOCKED")
    task_started = pyqtSignal(str, str, str)         # profile_id, account_id, task_key
    task_finished = pyqtSignal(str, str, str, bool)  # profile_id, account_id, task_key, success
    profile_blocked = pyqtSignal(str, str)           # profile_id, reason
    resources_updated = pyqtSignal(str, str)         # profile_id, account_id
    activity_changed = pyqtSignal(str)               # profile_id: another account, script or step is running now

    def __init__(
        self,
        profile_id: str,
        profile_service: ProfileService,
        script_service: ScriptService,
        scheduler: PriorityScheduler,
        device_adapter_factory: Optional[Callable[[Profile], Any]] = None,
        telegram_service: Optional[Any] = None,
        startup_orchestrator: Optional[Any] = None,
        wait_screen_ready_timeout_s: Optional[float] = None,
        engine: Optional[Any] = None,
        parent=None
    ):
        super().__init__(parent)
        self.profile_id = profile_id
        self.profile_service = profile_service
        self.script_service = script_service
        self.scheduler = scheduler
        self.device_adapter_factory = device_adapter_factory
        self.telegram_service = telegram_service
        self.engine = engine or (parent if hasattr(parent, "is_armed") else None)

        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._device_adapter: Optional[Any] = None
        self._current_account_id: Optional[str] = None
        self._current_script_id: Optional[str] = None
        self._current_task_key: Optional[str] = None
        self._current_task_name: Optional[str] = None
        self._current_step_index: int = 0
        self._total_steps: int = 0
        self._current_step_text: str = ""
        self._task_progress_pct: int = 0
        self._task_status: str = "IDLE"
        self._last_task_error: Optional[str] = None
        self._started_ts: Optional[float] = time.time()
        self._task_started_ts: Optional[float] = None
        self._is_executing_script: bool = False
        self._is_starting_up: bool = False
        self._verified_account_id: Optional[str] = None
        self.task_history: List[Dict[str, Any]] = []
        self.script_history: List[Dict[str, Any]] = []
        self._script_errors: List[Dict[str, Any]] = []
        # Per (account, script): refill tries in a row and the gather fleets that are out.
        self._gather_memory: Dict[Tuple[str, str], Dict[str, Any]] = {}
        self._game_reopens: List[float] = []         # when the game was reopened in the last hour
        self._switch_retry: Dict[str, Dict[str, float]] = {}  # account -> failed rounds, time of the next one
        self._set_aside: Dict[str, Dict[str, Any]] = {}  # account that cannot be used now -> reason, next try
        self._failed_in_row: set = set()             # accounts given up on since the last good login
        self._resource_control_lock = threading.RLock()
        self._resource_requests_lock = threading.Lock()
        self._resource_refresh_pending = set()
        self._resource_last_scan = {}

        if startup_orchestrator is not None:
            self._startup_orchestrator = startup_orchestrator
        else:
            from aoz_desktop.runtime.profile_startup_orchestrator import ProfileStartupOrchestrator
            orch_kwargs = {
                "storage": self.profile_service.storage,
                "profile_service": self.profile_service,
                "device_adapter_factory": self.device_adapter_factory,
                "stop_event": self._stop_event,
                "event_callback": self._on_startup_event,
            }
            if wait_screen_ready_timeout_s is not None:
                orch_kwargs["wait_screen_ready_timeout_s"] = wait_screen_ready_timeout_s
            self._startup_orchestrator = ProfileStartupOrchestrator(**orch_kwargs)

    def start(self):
        """Start runner in a daemon background thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop,
            name=f"ProfileRunner-{self.profile_id}",
            daemon=True
        )
        self._thread.start()

    def request_resource_refresh(self, account_id, force=True):
        account = self.profile_service.storage.get_account(account_id)
        if not account or account.profile_id != self.profile_id or not self.isRunning() or self._device_adapter is None:
            return {"status": "OFFLINE", "message": "Thiết bị chưa sẵn sàng"}
        if (self._is_starting_up or self._is_executing_script or self._current_task_key is not None
                or not self._resource_control_lock.acquire(blocking=False)):
            with self._resource_requests_lock:
                self._resource_refresh_pending.add(account_id)
            self.wake()
            return {"status": "QUEUED", "message": "Đang chạy tác vụ, sẽ làm mới khi hoàn thành"}
        try:
            if not self._city_name_confirmed(account_id):
                with self._resource_requests_lock:
                    self._resource_refresh_pending.add(account_id)
                return {"status": "QUEUED", "message": "Sẽ làm mới khi bot vào và xác nhận đúng tài khoản này"}
            snapshot = self._scan_resources_safe(account_id, force=force)
            return ({"status": snapshot["metadata"]["status"], "resources": snapshot} if snapshot else
                    {"status": "OFFLINE", "message": "Thiết bị chưa sẵn sàng"})
        finally:
            self._resource_control_lock.release()

    # What the phone works on from the moment a turn starts, logging in and the opening included.
    _run_account_id: Optional[str] = None
    _run_script_id: Optional[str] = None

    def _begin_run(self, account_id: str, script_id: Optional[str]) -> None:
        self._run_account_id, self._run_script_id = account_id, script_id
        self._started_ts = time.time()
        self._current_task_key = self._current_task_name = self._current_step_text = self._last_task_error = None
        self._task_progress_pct = 0
        self._task_status = "RUNNING"
        self._emit("activity_changed", self.profile_id)

    def _end_run(self) -> None:
        self._run_account_id = self._run_script_id = self._started_ts = None
        self._emit("activity_changed", self.profile_id)

    def _city_name_confirmed(self, account_id) -> bool:
        """The city name on screen was read and belongs to this account: only then are the numbers its own."""
        return bool(account_id) and self._current_account_id == self._verified_account_id == self._name_read == account_id

    def _scan_resources_safe(self, account_id, force=False):
        try:
            if self._stop_event.is_set() or self._device_adapter is None or not self._city_name_confirmed(account_id):
                return None
            storage = self.profile_service.storage
            account = storage.get_account(account_id)
            profile = self.profile_service.get_profile(self.profile_id)
            if not account or account.profile_id != self.profile_id or not profile:
                return None
            now = time.monotonic()
            if not force and now - self._resource_last_scan.get(account_id, float('-inf')) < 60:
                return None
            capture = getattr(self._device_adapter, "capture_screenshot", None)
            if not callable(capture):
                capture = getattr(self._device_adapter, "capture", None)
            if not callable(capture):
                return None
            from aoz_desktop.core.resource_scanner import scan_resources
            self._resource_last_scan[account_id] = now
            frame = capture()
            if frame is None:
                return None
            _t_scan = time.perf_counter()
            snapshot = scan_resources(screenshot=frame, account_id=account_id,
                                      profile_id=self.profile_id, device_type=profile.device_type,
                                      recovery=self._startup_orchestrator._recovery, timeout_s=6.0)
            timing.record("resource_scan", time.perf_counter() - _t_scan)
            if snapshot is None:
                return None
            saved = storage.update_account_resources(account_id, snapshot)
            if saved:
                self._emit("log_emitted", "INFO", "RESOURCES", f"Resource scan {account_id}: {snapshot['metadata']['status']}")
                self._emit("resources_updated", self.profile_id, account_id)
                return saved.resource_snapshot
        except Exception as exc:
            logger.warning("RESOURCE_SCAN_FAILED account_id=%s profile_id=%s error=%s", account_id, self.profile_id, exc)
        return None

    LEVEL_EVERY_S = 1800.0
    _level_seen_at = None                    # account -> when its city level was last read on the map

    def _note_city_level(self, account_id, level) -> None:
        """Save a Main Hall level read in game, only while the city name on screen is confirmed."""
        if level is None or not self._city_name_confirmed(account_id):
            return
        if self.profile_service.record_city_level(account_id, level):
            self._emit("log_emitted", "INFO", "RESOURCES", f"City level {account_id}: {level}")
            self._emit("resources_updated", self.profile_id, account_id)

    def _troop_ledger(self, account_id):
        """What the garage said about this account's troops (total, fleets, capacity) and when to look again."""
        from troop_check import TroopLedger
        return TroopLedger(self.profile_service.storage, account_id, lambda: self._city_name_confirmed(account_id))

    def _note_garage_upgrade(self, account_id, city_key: str, res) -> None:
        """The bot upgraded the garage: a fleet holds more once it is built, so the troops are counted again then."""
        payload = dict(getattr(res, "telemetry", None) or {})
        garage = payload.get("garage_upgraded")
        if city_key == "building_upgrade_task" and res.success:
            garage = "building_garage" in [payload.get("upgraded_building"), *(payload.get("dependency_chain") or [])]
        if garage:
            self._troop_ledger(account_id).garage_upgraded(getattr(res, "next_wake_at", None))

    def _read_city_level_on_map(self, account_id, capture) -> None:
        """Just arrived on the World Map: the camera is on the own city, whose label shows its level. No taps.
        Two pictures must agree; a failure only means that the old value stays."""
        try:
            now, seen = time.monotonic(), self._level_seen_at or {}
            if not self._city_name_confirmed(account_id) or now - seen.get(account_id, float("-inf")) < self.LEVEL_EVERY_S:
                return
            from city_level import read_own_city_level
            level = read_own_city_level(capture())
            if level is not None and level == read_own_city_level(capture()):
                self._level_seen_at = {**seen, account_id: now}
                self._note_city_level(account_id, level)
        except InterruptedError:
            raise
        except Exception as exc:
            logger.warning("CITY_LEVEL_READ_FAILED account_id=%s error=%s", account_id, exc)

    _place_seen_at = None                    # account -> when its coordinates were last read on the map

    def _read_city_position_on_map(self, account_id, capture) -> None:
        """Same moment as the city level: the coordinate bar shows the tile in the middle of the screen, which is the
        own city while its label stands there. No taps; a failure only means that the old value stays."""
        try:
            now, seen = time.monotonic(), self._place_seen_at or {}
            if not self._city_name_confirmed(account_id) or now - seen.get(account_id, float("-inf")) < self.LEVEL_EVERY_S:
                return
            import own_city
            img = capture()
            raw = getattr(self._device_adapter, "_last_raw_screenshot", None)
            if not own_city.over_own_city(img):
                return
            coords = own_city.read_coords(img if raw is None else raw)
            if coords is not None and self.profile_service.record_city_place(account_id, coords=coords):
                self._place_seen_at = {**seen, account_id: now}
                self._emit("log_emitted", "INFO", "RESOURCES", f"City position {account_id}: {coords[0]}:{coords[1]}")
                self._emit("resources_updated", self.profile_id, account_id)
        except InterruptedError:
            raise
        except Exception as exc:
            logger.warning("CITY_POSITION_READ_FAILED account_id=%s error=%s", account_id, exc)

    def _note_alliance(self, account_id, info_screen, rows, name) -> None:
        """The player page is open for the name check and writes the alliance before the name."""
        try:
            import own_city
            raw = getattr(self._device_adapter, "_last_raw_screenshot", None)
            tag = own_city.read_alliance(info_screen if raw is None else raw, rows, name)
            if tag is not None and self.profile_service.record_city_place(account_id, alliance=tag):
                self._emit("resources_updated", self.profile_id, account_id)
        except InterruptedError:
            raise
        except Exception as exc:
            logger.warning("ALLIANCE_READ_FAILED account_id=%s error=%s", account_id, exc)

    def _resource_safe_point(self, account_id, automatic=False):
        if not self._city_name_confirmed(account_id):
            return None                          # a queued refresh waits for the name check
        with self._resource_requests_lock:
            forced = account_id in self._resource_refresh_pending
            self._resource_refresh_pending.discard(account_id)
        if forced or automatic:
            return self._scan_resources_safe(account_id, force=forced)

    def request_stop(self):
        """Signal cooperative stop to runner loop and device adapter."""
        self._stop_event.set()
        self._wake_event.set()
        if self._device_adapter is not None and hasattr(self._device_adapter, "set_stop_event"):
            try:
                self._device_adapter.set_stop_event(self._stop_event)
            except Exception:
                pass

    def wake(self):
        """Wake an idle/disarmed runner after new work has been armed."""
        self._wake_event.set()

    def _wait_for_work(self, timeout: float = 1.0):
        """Wait interruptibly for newly scheduled work or a stop request."""
        self._wake_event.wait(timeout=timeout)
        self._wake_event.clear()

    def isRunning(self) -> bool:
        """Check if background worker thread is actively executing."""
        return self._thread is not None and self._thread.is_alive()

    def wait(self, timeout_ms: int = 3000) -> bool:
        """Wait for worker thread to exit."""
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout_ms / 1000.0)
            return not self._thread.is_alive()
        return True

    def terminate(self):
        """Request cooperative termination."""
        self.request_stop()

    _maintenance_until = None                # the game is closed until then: the server is under maintenance

    def _on_startup_event(self, event: str, data: Any) -> None:
        if event != "MAINTENANCE":
            self._emit("log_emitted", "INFO", "STARTUP", f"{event}: {data}")
            return
        until = self._maintenance_until = (data or {}).get("until")
        self._emit("activity_changed", self.profile_id)
        self._emit("log_emitted", "WARNING" if until else "INFO", "GAME",
                   f"Máy chủ đang bảo trì. Đã thoát game, mở lại lúc {time.strftime('%H:%M:%S', time.localtime(until))}."
                   if until else "Hết giờ chờ bảo trì, mở lại game.")

    def _wait_out_maintenance(self) -> bool:
        """True = the server was under maintenance; the wait is over and the game was opened again."""
        boot = self._startup_orchestrator
        if self._device_adapter is None or self._stop_event.is_set():
            return False
        try:
            if boot.wait_out_maintenance(self._device_adapter) is not True:
                return False
            boot.wait_for_game_screen_ready(self._device_adapter)
        except InterruptedError:             # stopped by the user
            return False
        self._verified_account_id = self._name_read = self._ahead_confirmed = None
        return not self._stop_event.is_set()

    def _emit(self, signal_name: str, *args):
        """Safely emit signal by name, catching underlying C++ object deletion during shutdown."""
        if signal_name == "log_emitted" and len(args) >= 3:
            level, tag, message = args[0], args[1], args[2]
            lvl_upper = str(level).upper()
            log_msg = f"[{self.profile_id}][{tag}] {message}"
            if lvl_upper == "ERROR":
                logger.error(log_msg)
            elif lvl_upper in ("WARN", "WARNING"):
                logger.warning(log_msg)
            else:
                logger.info(log_msg)
        try:
            signal = getattr(self, signal_name, None)
            if signal is not None:
                signal.emit(*args)
        except (RuntimeError, AttributeError):
            pass

    def _run_loop(self):
        """Thread main execution loop."""
        profile = self.profile_service.get_profile(self.profile_id)
        if not profile:
            logger.error("Runner failed: Profile '%s' not found.", self.profile_id)
            return

        self._emit("log_emitted", "INFO", "RUNNER", f"Profile '{profile.name}' worker started.")
        self._emit("status_changed", self.profile_id, "RUNNING")
        profile.status = "RUNNING"
        self.profile_service.update_profile(profile)

        # 1. Startup Orchestration (LDPlayer start -> ADB online -> Connect -> Game Launch -> Login -> Entry Ready)
        accounts = self.profile_service.list_accounts_for_profile(self.profile_id)
        known_account_ids = {a.id for a in accounts}
        scheduled_account_id = self._resolve_first_scheduled_account_id(profile.id)
        first_account_id = (
            scheduled_account_id
            or getattr(profile, "selected_account_id", None)
            or profile.last_known_account_id
            or (accounts[0].id if accounts else None)
        )

        first_task_key = self._resolve_first_scheduled_task_key(profile.id)

        startup_kwargs = {
            "profile": profile,
            "adapter": self._device_adapter,
            "target_account_id": first_account_id,
        }
        if first_task_key:
            try:
                import inspect
                sig = inspect.signature(self._startup_orchestrator.orchestrate_startup)
                if "first_task_key" in sig.parameters:
                    startup_kwargs["first_task_key"] = first_task_key
            except Exception:
                pass

        self._is_starting_up = True
        try:
            with timing.timed("startup", profile=self.profile_id) as t_extra:
                startup_res = self._startup_orchestrator.orchestrate_startup(**startup_kwargs)
                t_extra["result"] = "OK" if getattr(startup_res, "success", False) else f"FAIL:{getattr(startup_res, 'stage', '?')}"
        except Exception as exc:             # e.g. no adb: say why instead of a silently dead worker
            if self._stop_event.is_set():
                return
            logger.exception("Startup of %s failed", profile.name)
            self._mark_profile_blocked(profile, f"Không khởi động được: {exc}", error_code="ERR_STARTUP_FAILED")
            return
        finally:
            self._is_starting_up = False

        if not startup_res.success:
            self._emit("log_emitted", "ERROR", "STARTUP", f"Startup orchestration failed for {profile.name}: {startup_res.message}")
            self._mark_profile_blocked(
                profile,
                f"Startup failed ({getattr(startup_res, 'stage', 'UNKNOWN')}): {startup_res.message}",
                error_code=getattr(startup_res, "error_code", None) or "ERR_STARTUP_FAILED",
            )
            return

        # Account mismatch verification at startup:
        # Block immediately if startup_res reports a foreign account not belonging to this profile.
        # If startup_res reports another sibling account of this profile (e.g. Hermes when target is Aphrodite),
        # preserve startup_res.account_id as _current_account_id so _switch_to_account_if_needed switches cleanly.
        res_account_id = getattr(startup_res, "account_id", None)
        if res_account_id and first_account_id and res_account_id != first_account_id:
            if res_account_id not in known_account_ids:
                self._emit("log_emitted", "ERROR", "STARTUP", f"Startup account mismatch for {profile.name}: expected {first_account_id}, got {res_account_id}")
                self._mark_profile_blocked(
                    profile,
                    "Startup reported an account outside this profile.",
                    error_code="ERR_STARTUP_ACCOUNT_MISMATCH",
                )
                return

        if startup_res.adapter is not None:
            self._device_adapter = startup_res.adapter
        elif self._device_adapter is None:
            if not self._connect_device_with_retry(profile):
                return

        if self._device_adapter is not None and hasattr(self._device_adapter, "set_stop_event"):
            try:
                self._device_adapter.set_stop_event(self._stop_event)
            except Exception:
                pass

        self._current_account_id = startup_res.account_id
        due_immediately = bool(
            self.scheduler.peek_next_script(self.profile_id)
            and self.scheduler.peek_next_script(self.profile_id).due_timestamp <= time.time()
        )
        if not due_immediately:
            with self._resource_control_lock:
                self._resource_safe_point(self._current_account_id, automatic=True)

        # 2. Main Execution Loop
        while not self._stop_event.is_set():
            with self._resource_control_lock:
                self._resource_safe_point(self._current_account_id)
            # Execution Arming check (Design A):
            if self.engine and hasattr(self.engine, "is_armed") and not self.engine.is_armed(self.profile_id):
                # When DISARMED: do not pop or dispatch tasks automatically
                self._ahead_confirmed = self._ahead_seen = self._ahead_tried = None   # the user may change account
                self._verified_account_id = self._name_read = self._screen_owner = None
                self._wait_for_work(timeout=1.0)
                continue

            # Check for due scripts
            due_item = self.scheduler.pop_due_script(self.profile_id)
            if not due_item:
                self._log_in_ahead(profile)
                self._publish_schedule_status(profile)
                # Interruptible wait up to 1.0s
                self._wait_for_work(timeout=1.0)
                continue

            if not self.script_service.is_script_assigned_enabled(self.profile_id, due_item.account_id, due_item.script_id):
                logger.info(
                    "[Runner] Popped item (%s, %s) is disabled for account '%s'. Dropping without execution.",
                    due_item.account_id, due_item.script_id, due_item.account_id
                )
                continue

            timing.log_event(
                "dispatch_delay", max(0.0, time.time() - due_item.due_timestamp),
                profile=self.profile_id, account=due_item.account_id,
                script=due_item.script_id, source=due_item.source,
            )
            # Execute the scheduled script
            self._begin_run(due_item.account_id, due_item.script_id)
            profile.status = "RUNNING"
            self.profile_service.update_profile(profile)
            self._emit("status_changed", self.profile_id, "RUNNING")
            completed = False
            self._cycle_deferred = False
            self._ahead_seen = self._ahead_tried = None
            try:
                completed = self._execute_script_pipeline(profile, due_item.account_id, due_item.script_id, due_item.priority_index)
            except Exception as exc:
                logger.exception("Script dispatch failed; preserving pending execution")
                self._mark_profile_blocked(
                    profile,
                    f"Script dispatch exception: {exc}",
                    error_code="ERR_SCRIPT_DISPATCH_EXCEPTION",
                )
            finally:
                if not completed and not self._cycle_deferred and self.script_service.is_script_assigned_enabled(
                        profile.id, due_item.account_id, due_item.script_id):
                    self.scheduler.schedule_script(self.profile_id, due_item.account_id, due_item.script_id,
                                                   due_item.priority_index, due_item.due_timestamp, due_item.source)
                self.scheduler.finish(self.profile_id)
                self._end_run()

        self._emit("log_emitted", "INFO", "RUNNER", f"Profile '{profile.name}' worker stopped safely.")
        if profile.status != "BLOCKED":
            self._emit("status_changed", self.profile_id, "IDLE")
            profile.status = "IDLE"
            self.profile_service.update_profile(profile)

    def _connect_device_with_retry(self, profile: Profile) -> bool:
        """Connect device adapter with max 2 retries (Option C)."""
        max_retries = 2
        for attempt in range(1, max_retries + 1):
            if self._stop_event.is_set():
                return False
            try:
                if self.device_adapter_factory:
                    self._device_adapter = self.device_adapter_factory(profile)
                else:
                    self._device_adapter = self._default_device_adapter_factory(profile)

                if hasattr(self._device_adapter, "connect") and callable(self._device_adapter.connect):
                    self._device_adapter.connect()

                self._emit(
                    "log_emitted",
                    "INFO", "DEVICE",
                    f"Connected to {profile.device_type} ({profile.device_id}) on attempt {attempt}."
                )
                return True
            except Exception as e:
                self._emit(
                    "log_emitted",
                    "WARNING", "DEVICE",
                    f"Connection attempt {attempt}/{max_retries} failed for {profile.name}: {e}"
                )
                time.sleep(2.0)

        # Connection failed after 2 retries -> Mark BLOCKED & Emit Alert
        self._emit("log_emitted", "ERROR", "DEVICE", f"Connection permanently lost for {profile.name}. Marking BLOCKED.")
        if self.telegram_service:
            self.telegram_service.send_alert(
                "FATAL",
                f"Thiết bị '{profile.name}' BỊ KHÓA (BLOCKED)",
                "Mất kết nối thiết bị sau 2 lần thử lại liên tiếp. Hệ thống đã tạm dừng tự động hóa."
            )
        self._mark_profile_blocked(
            profile,
            "Mất kết nối thiết bị sau 2 lần thử lại (device connection retry exhausted).",
            error_code="ERR_DEVICE_CONNECT_RETRY_EXHAUSTED",
        )
        return False

    def _default_device_adapter_factory(self, profile: Profile) -> Any:
        """Create DeviceAdapter via authoritative DeviceAdapterFactory.

        Delegates to DeviceAdapterFactory to ensure correct constructor args:
        - LDPlayerAdapter does NOT accept instance_name — uses window_title.
        - PhoneFarmAdapter uses serial= not device_serial=.
        """
        from aoz_desktop.services.device_factory import DeviceAdapterFactory
        return DeviceAdapterFactory.create_for_profile(profile)

    def _resolve_first_scheduled_account_id(self, profile_id: str) -> Optional[str]:
        """Inspect scheduled scripts to identify the first target account_id to run."""
        try:
            if hasattr(self.scheduler, "_queue") and self.scheduler._queue:
                items = [
                    it for it in self.scheduler._queue
                    if getattr(it, "profile_id", None) == profile_id
                    and self.script_service.is_script_assigned_enabled(profile_id, getattr(it, "account_id", ""), getattr(it, "script_id", ""))
                ]
                if items:
                    next_item = min(items, key=lambda x: (x.due_timestamp, x.priority_index))
                    if next_item and getattr(next_item, "account_id", None):
                        return next_item.account_id
            elif hasattr(self.scheduler, "peek_next_script"):
                next_item = self.scheduler.peek_next_script(profile_id)
                if next_item and getattr(next_item, "account_id", None):
                    if self.script_service.is_script_assigned_enabled(profile_id, next_item.account_id, next_item.script_id):
                        return next_item.account_id
        except Exception as e:
            logger.debug("Failed to resolve first scheduled account id: %s", e)
        return None

    def _resolve_first_scheduled_task_key(self, profile_id: str) -> Optional[str]:
        """Inspect scheduled scripts to identify the first task to run."""
        try:
            next_item = None
            if hasattr(self.scheduler, "_queue") and self.scheduler._queue:
                items = [
                    it for it in self.scheduler._queue
                    if getattr(it, "profile_id", None) == profile_id
                    and self.script_service.is_script_assigned_enabled(profile_id, getattr(it, "account_id", ""), getattr(it, "script_id", ""))
                ]
                if items:
                    next_item = min(items, key=lambda x: (x.due_timestamp, x.priority_index))
            elif hasattr(self.scheduler, "peek_next_script"):
                it = self.scheduler.peek_next_script(profile_id)
                if it and self.script_service.is_script_assigned_enabled(profile_id, it.account_id, it.script_id):
                    next_item = it

            if next_item:
                script = self.script_service.get_script(next_item.script_id)
                if script and script.tasks:
                    override = self.script_service.get_account_override(next_item.account_id, next_item.script_id)
                    for t_item in script.tasks:
                        if override and t_item.task_key in override.task_overrides:
                            if not override.task_overrides[t_item.task_key].enabled:
                                continue
                        return t_item.task_key

            profile = self.profile_service.get_profile(profile_id)
            accounts = self.profile_service.list_accounts_for_profile(profile_id) if self.profile_service else []
            target_account = getattr(profile, "selected_account_id", None) or getattr(profile, "last_known_account_id", None) or (accounts[0].id if accounts else None)
            assigned = self.profile_service.get_profile_default_scripts(profile_id) if self.profile_service else []
            for ps in assigned:
                if getattr(ps, "enabled", True) and (not target_account or self.script_service.is_script_assigned_enabled(profile_id, target_account, ps.script_id)):
                    script = self.script_service.get_script(ps.script_id)
                    if script and script.tasks:
                        return script.tasks[0].task_key
        except Exception as e:
            logger.debug("Failed to resolve first scheduled task key: %s", e)
        return None

    def _clear_verified_account_block(self, profile: Profile) -> None:
        """Release only an account-state block after the caller verified MATCH."""
        if profile.status != "BLOCKED":
            return
        metadata = getattr(profile, "metadata", None)
        metadata = metadata if isinstance(metadata, dict) else {}
        reasons = [
            getattr(profile, "blocked_reason", None),
            metadata.get("blocked_reason"),
            metadata.get("blocked_error_code"),
            get_profile_blocked_reason(profile.id),
        ]
        reasons = [str(reason).strip() for reason in reasons if reason]
        # Missing cached identity alone is never evidence that a block is safe to clear.
        def is_account_state_reason(reason: str) -> bool:
            return bool(re.fullmatch(
                r"(?:\[ERR_ACCOUNT_SWITCH_FAILED\](?:\s+[^\[\]]*)?"
                r"|ERR_ACCOUNT_SWITCH_FAILED"
                r"|(?:stale|missing) last_known_account_id"
                r"|last_known_account_id (?:is )?(?:stale|missing))",
                reason, flags=re.IGNORECASE,
            ))

        if not reasons or not all(is_account_state_reason(reason) for reason in reasons):
            return
        profile.status = "READY"
        if hasattr(profile, "blocked_reason"):
            profile.blocked_reason = None
        metadata.pop("blocked_reason", None)
        metadata.pop("blocked_error_code", None)
        clear_profile_blocked_reason(profile.id)
        self._emit("status_changed", profile.id, "READY")

    def _switch_to_account_if_needed(self, profile: Profile, target_account_id: str) -> bool:
        """
        Multi-Account Orchestration:
        Checks if current/last_known account matches target_account_id.
        If different, executes SwitchAccountTask.
        Returns True if target account is active or switch succeeded; False if switch failed.
        _switch_retryable then tells whether trying again can help.
        """
        self._wait_out_maintenance()
        self._switch_retryable = False
        self._login_not_sent = self._landed_in_opening = False
        self._login_problem = ""
        self._name_read = None
        current_active = getattr(self, "_current_account_id", None) or profile.last_known_account_id
        if not current_active:
            try:
                accs = self.profile_service.list_accounts_for_profile(profile.id) if self.profile_service else []
                if len(accs) == 1 and accs[0].id == target_account_id:
                    current_active = target_account_id
            except Exception:
                pass

        self._emit(
            "log_emitted",
            "INFO", "ACCOUNT",
            f"Verifying in-game identity for account '{target_account_id}' on '{profile.name}' before bypassing switch..."
        )
        identity_result = self._verify_in_game_account_identity(profile, target_account_id)
        if identity_result == IDENTITY_MATCH:
            self._screen_owner = target_account_id
            self._login_unsure = False
            self._clear_verified_account_block(profile)
            self._verified_account_id = self._name_read = target_account_id
            self._current_account_id = target_account_id
            profile.last_known_account_id = target_account_id
            if self.profile_service:
                self.profile_service.update_profile(profile)
            return profile.status != "BLOCKED"
        if identity_result in (IDENTITY_MISMATCH, IDENTITY_UNAVAILABLE):
            self._emit(
                "log_emitted",
                "WARNING", "ACCOUNT",
                f"In-game identity for '{target_account_id}' is {identity_result}. Executing SwitchAccountTask..."
            )
            if current_active == target_account_id:
                current_active = None
            self._verified_account_id = None

        self._emit(
            "log_emitted",
            "INFO", "ACCOUNT",
            f"Switching account on '{profile.name}': from '{current_active}' to '{target_account_id}'..."
        )

        acc = self.profile_service.storage.get_account(target_account_id)
        if not acc:
            self._emit(
                "log_emitted",
                "ERROR", "ACCOUNT",
                f"Target account '{target_account_id}' not found in storage. Aborting execution."
            )
            return False

        # Decrypt password at the exact point of execution via storage
        try:
            plain_pwd = self.profile_service.storage.get_account_password(target_account_id)
            if not plain_pwd:
                raise ValueError("Password is empty")
        except Exception as e:
            self._emit(
                "log_emitted",
                "ERROR", "ACCOUNT",
                f"Failed to decrypt credentials for account '{acc.account_name}': {e}"
            )
            return False

        from switch_account_task import SwitchAccountTask, SwitchAccountConfig

        sw_config = SwitchAccountConfig(
            target_account_id=target_account_id,
            current_account_id=current_active,
            username=acc.username,
            password=plain_pwd,
        )

        sw_task = SwitchAccountTask(
            adapter=self._device_adapter,
            config=sw_config,
            event_callback=lambda evt, data: self._emit("log_emitted", "INFO", "SWITCH", f"{evt}: {data.get('data', '')}"),
        )

        self._current_task_key = "switch_account"
        self._emit("task_started", self.profile_id, target_account_id, "switch_account")
        try:
            with timing.timed("switch_account", profile=self.profile_id, account=target_account_id,
                              from_account=current_active) as t_extra:
                res = sw_task.run()
                t_extra["result"] = "OK" if getattr(res, "success", False) else getattr(res, "error_code", "FAIL")
        finally:
            self._current_task_key = None
        self._emit("task_finished", self.profile_id, target_account_id, "switch_account", res.success)

        # Only after the login form was sent does the character on screen belong to this account.
        self._login_not_sent = not res.success and getattr(res, "result_type", "") != "LOGIN_FAILED"
        if not self._login_not_sent:
            self._screen_owner = target_account_id
        if not res.success:
            self._landed_in_opening = getattr(sw_task, "landed_in_opening", False) is True
            self._switch_retryable = getattr(res, "result_type", "") != "CREDENTIAL_ERROR"
            self._emit(
                "log_emitted",
                "ERROR", "ACCOUNT",
                f"Account switch to '{acc.account_name}' FAILED: {res.summary} ({res.error_code})."
            )
            return False

        # Switch succeeded -> re-verify actual in-game commander identity before certifying
        post_identity = self._verify_in_game_account_identity(profile, target_account_id)
        for retry in range(2):
            if post_identity != IDENTITY_UNAVAILABLE or self._stop_event.is_set():
                break
            # The opening battles of a character never played have no Player Info: the caller plays them.
            if retry and (self._opening_shown(dialog_counts=False) or self._stop_event.wait(self.NAME_RETRY_S)):
                break
            try:
                from entry_recovery import EntryRecovery, EntryState

                patterns_root = os.path.join(os.path.dirname(__file__), "..", "..", "patterns")
                rec = EntryRecovery(adapter=self._device_adapter, pattern_dir=patterns_root)
                rec.safe_return_to_target(
                    target_state=EntryState.MAIN_CITY,
                    navigation_context={"phase": "ENTRY", "task_key": "switch_account"},
                    max_steps=4,
                    stop_event=self._stop_event,
                )
            except Exception as exc:
                logger.warning("Post-switch EntryRecovery failed for '%s': %s", acc.account_name, exc)
            post_identity = self._verify_in_game_account_identity(profile, target_account_id)

        # A new city still called "Commander<number>" has no name to compare: the login itself is the only proof.
        # Its name was never read before; otherwise a default name means that another character is open.
        unnamed = (post_identity == IDENTITY_UNAVAILABLE and self._unnamed_city
                   and not getattr(acc, "resource_snapshot", None))
        if post_identity in (IDENTITY_MISMATCH, IDENTITY_UNAVAILABLE) and not unnamed:
            self._switch_retryable = True
            self._login_problem = (
                f"Game đang mở một tài khoản khác, không phải '{acc.account_name}'."
                if post_identity == IDENTITY_MISMATCH else
                f"Đã đăng nhập '{acc.account_name}' nhưng không đọc được đúng tên thành phố này trong game. "
                "Hãy kiểm tra tên tài khoản trong app có giống tên thành phố trong game không.")
            self._emit(
                "log_emitted",
                "ERROR", "ACCOUNT",
                f"Post-switch identity verification failed for '{acc.account_name}' (result={post_identity}). "
                f"{self._login_problem}"
            )
            return False
        if unnamed:
            self._emit(
                "log_emitted",
                "WARNING", "ACCOUNT",
                f"Thành phố của '{acc.account_name}' còn tên mặc định của game nên không đối chiếu được. "
                "Chạy tiếp vì vừa đăng nhập đúng tài khoản. Hãy đổi tên thành phố trong game."
            )

        self._login_unsure = False
        self._clear_verified_account_block(profile)
        self._current_account_id = target_account_id
        self._verified_account_id = target_account_id
        self._name_read = target_account_id if post_identity == IDENTITY_MATCH else None
        profile.last_known_account_id = target_account_id
        self.profile_service.update_profile(profile)
        if profile.status == "BLOCKED":
            return False

        self._emit(
            "log_emitted",
            "INFO", "ACCOUNT",
            f"Successfully switched to account '{acc.account_name}' ({target_account_id})."
        )
        self._resource_safe_point(target_account_id, automatic=True)
        return True

    # A game that closed itself is reopened this many times per hour, then the profile is blocked.
    GAME_REOPENS_PER_HOUR = 3
    _safe_skip_reason = ""                   # why the last return to the city ended
    _game_problem = ""                       # why the game could not be reopened, for the block message
    _step_restarted = False                  # the current step already had its one restart of a stuck game
    # Failed account switch: tried again at once, then twice more after these pauses, then blocked.
    SWITCH_ROUNDS = 3
    SWITCH_RETRY_S = 300.0
    NAME_RETRY_S = 5.0                       # before the last look at a city name that could not be read
    _switch_retryable = False
    _login_problem = ""                      # why the login could not be trusted, for the block message
    _login_unsure = False                    # the game was reopened but the right account was not confirmed: run nothing
    _unnamed_city = False                    # Player Info showed the game's default name "Commander<number>"

    def _restart_stuck_game(self, profile: Profile, account_id: str, reason: str) -> bool:
        """The current step cannot go on: restart the game, once per step, before giving the phone up.

        User decision 2026-12-26: the phone is blocked only when the same step is stuck again after that restart.
        """
        if (self._stop_event.is_set() or str(reason) == "USER_STOP_REQUESTED"
                or not callable(getattr(self._device_adapter, "game_closed", None))):
            return False
        if self._game_problem:               # it was closed and could not be reopened just now
            return False
        if self._step_restarted and not self._wait_out_maintenance():
            self._game_problem = "Đã khởi động lại game 1 lần mà vẫn không qua được bước này."
            return False
        self._step_restarted = True
        self._emit("log_emitted", "WARNING", "GAME",
                   f"Bước '{self._current_task_name or self._current_task_key}' bị kẹt ({reason}). "
                   "Khởi động lại game 1 lần rồi làm lại bước này.")
        return self._reopen_game_if_closed(profile, account_id, stuck=True)

    def _reopen_game_if_closed(self, profile: Profile, account_id: str, switch: bool = True,
                               stuck: bool = False) -> bool:
        """True = the game had closed and is open again on the city, with the right account when *switch*.
        *stuck*: the game is open but does not leave its screen, so it is restarted."""
        check = getattr(self._device_adapter, "game_closed", None)
        try:
            front = check() if callable(check) else None
        except InterruptedError:             # stopped by the user
            return False
        self._game_problem = ""
        closed = isinstance(front, str) and bool(front)
        if not (closed or stuck) or self._stop_event.is_set():
            return False
        what = f"Game đã bị tắt (đang hiện {front})" if closed else "Game kẹt ở màn hình bot không thoát ra được"
        if closed:                           # a stuck game is limited by its step instead
            now = time.time()
            self._game_reopens = [t for t in self._game_reopens if now - t < 3600]
            if len(self._game_reopens) >= self.GAME_REOPENS_PER_HOUR:
                self._game_problem = f"Game bị tắt liên tục, đã mở lại {len(self._game_reopens)} lần trong 1 giờ."
                self._emit("log_emitted", "ERROR", "GAME", f"{what}. {self._game_problem} Không mở nữa.")
                return False
            self._game_reopens.append(now)
            what += f". Mở lại, lần {len(self._game_reopens)}/{self.GAME_REOPENS_PER_HOUR} trong 1 giờ"
        self._emit("log_emitted", "WARNING", "GAME", f"{what}.")
        shown = ("_current_task_key", "_current_task_name")
        saved = {name: getattr(self, name, None) for name in shown}
        self._verified_account_id = self._name_read = None
        self._login_unsure = switch
        ok, started_ok, problem = False, False, "không vào được tài khoản."
        try:
            if front == "android" or not closed:   # Android's "app has stopped" box or stuck: the process is alive
                self._startup_orchestrator.restart_game(
                    self._device_adapter, serial=getattr(self._device_adapter, "serial", None))
            started = self._startup_orchestrator.orchestrate_startup(
                profile=profile, adapter=self._device_adapter, target_account_id=account_id)
            if started.success:
                started_ok = True
                ok = not switch or self._switch_to_account_if_needed(profile, account_id)
                if ok:
                    self._login_unsure = False
                elif self._login_problem:
                    problem = self._login_problem
            else:
                problem = str(started.message)
        except Exception as exc:
            if self._stop_event.is_set():
                return False
            logger.exception("Reopening the game failed")
            problem = str(exc)
        finally:
            for name, value in saved.items():
                setattr(self, name, value)
        if (not ok and started_ok and closed and not stuck and self._switch_retryable
                and not self._step_restarted and not self._stop_event.is_set()):
            self._step_restarted = True      # the one restart this step may have
            self._emit("log_emitted", "WARNING", "GAME", f"{problem} Khởi động lại game 1 lần rồi đăng nhập lại.")
            return self._reopen_game_if_closed(profile, account_id, switch, stuck=True)
        if ok:
            self._emit("log_emitted", "INFO", "GAME", "Đã mở lại game, chạy tiếp.")
        else:
            self._game_problem = f"Game bị {'tắt' if closed else 'kẹt'} và mở lại không được: {problem}"
            self._emit("log_emitted", "ERROR", "GAME", self._game_problem)
        return ok and not self._stop_event.is_set()

    def _run_task_watched(self, adapter_wrapper, cfg: Dict[str, Any]) -> TaskExecutionResult:
        """Run a task body; it is cut short as soon as the game is no longer on screen."""
        if self._login_unsure:               # never play on an account that may be the wrong one
            return TaskExecutionResult(
                task_key=getattr(adapter_wrapper, "task_key", ""), success=False, status="BLOCKED",
                error_code="BLOCKED", result_type="BLOCKED", elapsed_seconds=0.0,
                summary="Chưa xác nhận được đúng tài khoản sau khi mở lại game")
        device = self._device_adapter
        started = time.monotonic()
        watch = callable(getattr(device, "game_closed", None))
        if watch:
            device.watch_game = True
        try:
            return adapter_wrapper.execute(cfg)
        except GameClosedError as closed:
            return TaskExecutionResult(
                task_key=getattr(adapter_wrapper, "task_key", ""), success=False, status="FAILED",
                error_code="GAME_CLOSED", result_type="GAME_CLOSED",
                summary=f"Game bị tắt giữa chừng (đang hiện {closed})",
                elapsed_seconds=time.monotonic() - started)
        finally:
            if watch:
                device.watch_game = False

    def _opening_shown(self, dialog_counts: bool, tries: int = 2) -> bool:
        if self._device_adapter is None or self._stop_event.is_set():
            return False
        try:
            from account_creation_task import opening_on_screen
            return opening_on_screen(self._device_adapter, dialog_counts, tries, wait=self._stop_event.wait)
        except Exception as exc:
            logger.warning("Opening check failed: %s", exc)
            return False

    def _restart_game_for_login(self) -> None:
        self._emit("log_emitted", "WARNING", "ACCOUNT", "Khởi động lại game trước khi thử đổi tài khoản lần nữa.")
        self._startup_orchestrator.restart_game(
            self._device_adapter, serial=getattr(self._device_adapter, "serial", None))
        self._startup_orchestrator.wait_for_game_screen_ready(self._device_adapter)

    _screen_owner = None                     # account whose login was sent last on this phone
    _login_not_sent = False                  # the last switch gave up before the login form
    _landed_in_opening = False               # the last login was accepted and ended in the opening

    def _opening_is_of(self, account_id: str) -> bool:
        """May an opening on screen be played as this account? Phone 2, 2026-12-30: the opening of 'Longan' was
        played as 'Mangosteen', because the game had never left 'Longan'."""
        if self._screen_owner:
            return self._screen_owner == account_id
        accounts = self.profile_service.list_accounts_for_profile(self.profile_id) if self.profile_service else []
        return not any(a.id != account_id and (
            getattr(a, "creation_state", "") == "OPENING"
            or (getattr(a, "creation_state", "") != "PENDING" and not getattr(a, "resource_snapshot", None)))
            for a in accounts)

    def _log_in_and_play_opening(self, profile: Profile, account_id: str, script_id: str,
                                 priority_index: int, first_try: bool = False) -> Optional[bool]:
        """Log in. A character registered elsewhere and never played lands in the opening battles, where no menu
        exists: play them like for an account created here. None: the opening paused or blocked this script."""
        storage = getattr(self.profile_service, "storage", None)
        acc = storage.get_account(account_id) if storage else None
        never_ran = bool(acc) and not getattr(acc, "resource_snapshot", None)
        if not (never_ran and self._opening_is_of(account_id) and self._opening_shown(dialog_counts=False)):
            if self._switch_to_account_if_needed(profile, account_id):
                return True
            if not acc or not self._switch_retryable:
                return False
            if self._login_not_sent:             # still the character of another account
                return False
            if first_try and not never_ran:      # it has a city: more likely a stuck screen than the opening
                return False
            if not (never_ran and self._landed_in_opening) and not self._opening_shown(dialog_counts=True, tries=4):
                return False
        self._emit("log_emitted", "INFO", "CREATE",
                   f"'{acc.account_name}' chưa chơi phần mở đầu. Bot chơi phần này trước rồi mới chạy kịch bản.")
        if never_ran:                            # after a restart of the app: carry on without logging in again
            self.profile_service.advance_account_creation(account_id, "OPENING")
        if not self._create_account(profile, acc, "OPENING", script_id, priority_index, None):
            return None
        return self._switch_to_account_if_needed(profile, account_id)

    def _ensure_account(self, profile: Profile, account_id: str, script_id: str, priority_index: int) -> bool:
        """Log into the account of the script. False = the script waits for a later try, or the profile is blocked."""
        confirmed, self._ahead_confirmed = self._ahead_confirmed == account_id, None
        retry = self._switch_retry.get(account_id)
        if retry and retry["at"] > time.time() and priority_index >= 0:
            self._postpone_script(account_id, script_id, priority_index, retry["at"])
            return False
        try:
            if retry and retry["rounds"]:
                self._restart_game_for_login()
            else:
                reopened = self._reopen_game_if_closed(profile, account_id, switch=False)
                if (confirmed and not reopened and not self._game_problem and profile.status != "BLOCKED"
                        and not self._wait_out_maintenance() and not self._stop_event.is_set()):
                    self._switch_retry.pop(account_id, None)
                    self._set_aside.pop(account_id, None)
                    self._failed_in_row.clear()
                    self._emit("log_emitted", "INFO", "ACCOUNT",
                               "Đã xác nhận đúng tài khoản trước khi ngủ, không kiểm tra lại tên thành phố.")
                    return True
        except InterruptedError:
            return False
        except Exception as exc:
            logger.warning("Game restart before the account switch failed: %s", exc)

        ok = self._log_in_and_play_opening(profile, account_id, script_id, priority_index, first_try=not retry)
        if ok is False and self._switch_retryable and not retry and not self._stop_event.wait(3.0):
            self._emit("log_emitted", "WARNING", "ACCOUNT", "Đổi tài khoản chưa được, thử lại ngay một lần.")
            try:
                self._restart_game_for_login()
            except InterruptedError:
                return False
            except Exception as exc:
                logger.warning("Game restart before the account switch failed: %s", exc)
            if self._stop_event.is_set():
                return False
            ok = self._log_in_and_play_opening(profile, account_id, script_id, priority_index)
        if ok is None:
            return False
        if not ok and self._wait_out_maintenance():      # not the account's fault: start over at once
            self._switch_retry.pop(account_id, None)
            self._postpone_script(account_id, script_id, priority_index, time.time())
            return False
        if ok:
            self._switch_retry.pop(account_id, None)
            self._set_aside.pop(account_id, None)
            self._failed_in_row.clear()
            return True

        reason = f"Account switch failed for account: {account_id}"
        if self._switch_retryable:
            if self._stop_event.is_set():
                return False
            rounds = int(retry["rounds"] if retry else 0) + 1
            if rounds < self.SWITCH_ROUNDS:
                at = time.time() + self.SWITCH_RETRY_S
                self._switch_retry[account_id] = {"rounds": rounds, "at": at}
                self._emit("log_emitted", "WARNING", "ACCOUNT",
                           f"Chưa vào được tài khoản (lần {rounds}/{self.SWITCH_ROUNDS}). Thử lại lúc "
                           f"{time.strftime('%H:%M:%S', time.localtime(at))}, trong lúc đó chạy tài khoản khác nếu có.")
                self._postpone_script(account_id, script_id, priority_index, at)
                return False
            self._switch_retry.pop(account_id, None)
            reason += f" ({rounds} lần liền)"
        if self._login_problem:
            reason += f". {self._login_problem}"
        if self._put_aside(profile, account_id, script_id, priority_index,
                           self._login_problem or "Bot đăng nhập nhiều lần mà không vào được thành phố."):
            return False
        self._emit("log_emitted", "ERROR", "SCRIPT",
                   f"Profile '{profile.name}' stopped execution for account '{account_id}' due to account switch failure.")
        self._mark_profile_blocked(profile, reason, error_code="ERR_ACCOUNT_SWITCH_FAILED")
        return False

    ASIDE_RETRY_S = 3 * 3600.0               # an account given up on is tried again after this pause
    ASIDE_LIMIT = 3                          # that many accounts in a row: the phone is the problem

    def _put_aside(self, profile: Profile, account_id: str, script_id: str, priority_index: int, reason: str) -> bool:
        """Leave out an account that cannot be used and go on with the others (user decision 2026-12-31).

        False: the phone itself looks broken, or no other account is left. The caller blocks the phone.
        """
        if self._game_problem or profile.status == "BLOCKED" or self._stop_event.is_set():
            return False
        self._failed_in_row.add(account_id)
        others = {it.account_id for it in self.scheduler.queued_items(self.profile_id)
                  if it.account_id != account_id and it.account_id not in self._set_aside
                  and self.script_service.is_script_assigned_enabled(self.profile_id, it.account_id, it.script_id)}
        if not others or len(self._failed_in_row) >= self.ASIDE_LIMIT:
            return False
        at = time.time() + self.ASIDE_RETRY_S
        again = account_id in self._set_aside
        self._set_aside[account_id] = {"reason": reason, "at": at}
        self._switch_retry[account_id] = {"rounds": self.SWITCH_ROUNDS - 1, "at": at}
        self._postpone_script(account_id, script_id, priority_index, at)
        name = self._account_name(account_id)
        text = (f"{reason} Máy vẫn chạy các tài khoản khác, thử lại '{name}' lúc "
                f"{time.strftime('%H:%M', time.localtime(at))}.")
        self._save_blocked_frame("ERR_ACCOUNT_SWITCH_FAILED")
        if again:                            # the user already knows
            self._emit("log_emitted", "WARNING", "ACCOUNT", f"Vẫn chưa dùng được tài khoản '{name}'. {text}")
        else:
            self._tell_user(f"{profile.name}: tạm bỏ qua tài khoản '{name}'", text)
        return True

    _ahead_seen = None                       # head of the queue at the last look
    _ahead_tried = None                      # account of the last early login; tried once per wait
    _name_read = None                        # account whose city name was really read at the last login check
    _ahead_confirmed = None                  # that account while the phone sleeps: not read again on waking

    def _log_in_ahead(self, profile: Profile) -> None:
        """Nothing is due: log into the account that runs next, so it starts at once and the user sees who is next.

        Never blocks the phone. A failed early login is left to _ensure_account at the due time.
        """
        try:
            head = self.scheduler.peek_next_script(self.profile_id)
            seen = head and (head.account_id, head.script_id, head.due_timestamp)
            if not head or seen == self._ahead_seen or profile.status == "BLOCKED" or self._stop_event.is_set():
                return
            self._ahead_seen = seen
            item = self.scheduler.peek_next_account(
                self.profile_id, lambda it: self.script_service.is_script_assigned_enabled(
                    self.profile_id, it.account_id, it.script_id) and not self._is_put_off(it.account_id, it.script_id))
            if not item or item.due_timestamp <= time.time() or item.account_id == self._ahead_tried:
                return
            account_id = item.account_id
            self._ahead_tried = account_id
            acc = self.profile_service.storage.get_account(account_id)
            if not acc:
                return
            label = (f"Lượt kế tiếp: '{acc.account_name}' lúc "
                     f"{time.strftime('%H:%M:%S', time.localtime(item.due_timestamp))}")
            if account_id == self._verified_account_id:
                self._ahead_confirmed = self._name_read
                self._emit("log_emitted", "INFO", "SCHEDULER", f"{label}, đang ở sẵn tài khoản này.")
                return
            # Not created or never played: logging in would start the opening battles.
            if (getattr(acc, "creation_state", "") in ("PENDING", "OPENING") or not getattr(acc, "resource_snapshot", None)
                    or account_id in self._switch_retry):
                self._emit("log_emitted", "INFO", "SCHEDULER", f"{label}, tới giờ mới đăng nhập.")
                return
        except Exception as exc:
            logger.warning("Looking up the next account failed: %s", exc)
            return

        self._emit("log_emitted", "INFO", "SCHEDULER", f"{label}. Đăng nhập sẵn trước khi ngủ.")
        profile.status = "RUNNING"
        self.profile_service.update_profile(profile)
        self._emit("status_changed", self.profile_id, "RUNNING")
        shown = ("_is_starting_up", "_current_task_key", "_current_task_name", "_task_status")
        saved = {name: getattr(self, name, None) for name in shown}
        self._is_starting_up = True          # the dashboard shows the phone as busy
        self._current_task_name, self._task_status = "Đăng nhập sẵn tài khoản kế tiếp", "RUNNING"
        ok, self._ahead_confirmed = False, None
        self._begin_run(account_id, item.script_id)
        self._current_task_name = "Đăng nhập sẵn tài khoản kế tiếp"
        try:
            with self._resource_control_lock:
                self._reopen_game_if_closed(profile, account_id, switch=False)
                if not self._game_problem and not self._stop_event.is_set():
                    ok = self._switch_to_account_if_needed(profile, account_id)
        except InterruptedError:             # stopped by the user
            pass
        except Exception as exc:
            logger.warning("Early login failed: %s", exc)
        finally:
            for name, value in saved.items():
                setattr(self, name, value)
            self._game_problem = ""
            self._end_run()
        if self._stop_event.is_set():
            return
        if ok:
            self._ahead_confirmed = self._name_read
            self._emit("log_emitted", "INFO", "SCHEDULER", f"{label}, đã đăng nhập sẵn.")
        else:
            self._verified_account_id = None
            self._emit("log_emitted", "WARNING", "SCHEDULER", f"{label}, chưa đăng nhập sẵn được. Tới giờ sẽ thử lại.")

    def _postpone_script(self, account_id: str, script_id: str, priority_index: int, at: float) -> None:
        """Same script again at *at*, leaving the known fleet and construction times alone."""
        self._cycle_deferred = True
        self.scheduler.schedule_script(self.profile_id, account_id, script_id, priority_index, at,
                                       "MANUAL" if priority_index < 0 else "USER")

    def _run_account_creation_if_needed(
        self, profile: Profile, account_id: str, script_id: str, priority_index: int
    ) -> Optional[bool]:
        """None: nothing to create. True: account is ready. False: paused or blocked, do not run the script."""
        storage = getattr(self.profile_service, "storage", None)
        acc = storage.get_account(account_id) if storage else None
        state = getattr(acc, "creation_state", "")
        if state not in ("PENDING", "OPENING"):
            return None

        # Every phone shares one gate; an account already registered (OPENING) creates nothing and skips it.
        guard = None
        if state == "PENDING":
            from aoz_desktop.runtime.creation_guard import guard_for
            guard = guard_for(storage)
            retry_at = guard.acquire(self.profile_id)
            if retry_at is not None:
                self._emit("log_emitted", "WARNING", "CREATE",
                           f"Chưa tạo tài khoản '{acc.account_name}': game đang chặn tạo mới hoặc máy khác đang tạo. "
                           f"Thử lại lúc {time.strftime('%H:%M %d/%m', time.localtime(retry_at))}.")
                self._defer_cycle(account_id, script_id, priority_index, retry_at)
                return False
        try:
            if state == "OPENING" and not self._opening_is_of(account_id) and self._opening_shown(dialog_counts=True):
                self._emit("log_emitted", "WARNING", "CREATE",
                           f"Game đang mở phần mở đầu của tài khoản khác. Mở lại game để đăng nhập '{acc.account_name}'.")
                try:
                    self._restart_game_for_login()
                except InterruptedError:     # stopped by the user
                    return False
                except Exception as exc:
                    logger.warning("Game restart before the opening failed: %s", exc)
                    self._defer_cycle(account_id, script_id, priority_index, time.time() + self.SWITCH_RETRY_S)
                    return False
            return self._create_account(profile, acc, state, script_id, priority_index, guard)
        finally:
            if guard is not None:
                guard.release(self.profile_id)

    def _remember_gather(self, account_id: str, script_id: str, sent: Dict[str, Any]) -> None:
        """Carry the refill tries and the fleets over to the next gather run."""
        if "fleets_out" not in sent:
            return
        memory = self._gather_memory.setdefault((account_id, script_id), {})
        if sent.get("refill_retry"):
            memory["refills"] = memory.get("refills", 0) + 1
        elif sent["fleets_out"] >= int(sent.get("fleet_count") or 0):
            memory["refills"] = 0
        memory["fleets"] = list(sent.get("fleets") or [])

    def _void_gather_times(self, account_id: str, script_id: str, gathers_again: bool) -> None:
        """All troops were called home: every gather return time of this account is void."""
        memory = getattr(self, "_gather_memory", {})
        for key in [k for k in memory if k[0] == account_id]:
            memory.pop(key)
        for other in self.scheduler.forget_gather_wakes(self.profile_id, account_id):
            if other == script_id and gathers_again:
                continue                     # gathers again later in this very run
            if self._follows_dynamic_schedule(account_id, other):
                self.scheduler.record_event_wake(self.profile_id, account_id, other, 0, time.time())
        self._emit("log_emitted", "INFO", "SCHEDULER",
                   "Đã triệu hồi toàn quân: bỏ giờ thu thập cũ, sẽ tính lại sau lần thu thập mới.")

    def _gathers_later(self, account_id: str, script_id: str) -> bool:
        """An enabled Gather step is still to come in the running script."""
        done = 0 if getattr(self, "_daily_jobs_phase", None) == "_jobs_only" else self._current_step_index
        normalize = self.script_service.registry.normalize_key
        return any(
            normalize(t.task_key) == "gather_task" and self.script_service.resolve_effective_task_state(
                account_id=account_id, script_id=script_id, task_key=t.task_key,
                profile_id=self.profile_id).get("enabled", True)
            and not self._condition_skip(account_id, script_id, t.task_key)
            for t in (getattr(self, "_script_tasks", None) or [])[done:])

    def _event_boss_hooks(self, account_id: str, script_id: str, priority_index: int,
                          ledger_class=None) -> Dict[str, Any]:
        from event_boss import EventBossLedger
        ledger_class = ledger_class or EventBossLedger

        def on_recall():
            self._void_gather_times(account_id, script_id, getattr(self, "_gather_follows", False))

        def on_wait(at: float):
            self.scheduler.record_event_wake(self.profile_id, account_id, script_id, priority_index, at)

        return {"ledger": ledger_class(self.profile_service.storage, account_id),
                "on_recall": on_recall, "on_wait": on_wait}

    def _follows_dynamic_schedule(self, account_id: str, script_id: str) -> bool:
        """True for "Lập lịch tự động"; fixed times and disabled schedules ignore the construction."""
        eff = self.script_service.resolve_effective_schedule(
            profile_id=self.profile_id, account_id=account_id, script_id=script_id)
        return bool(eff.get("auto_schedule_enabled", True)) and str(
            eff.get("schedule_mode") or "").upper() in ("GATHER", "AUTO", "AUTO_SCHEDULE")

    def _defer_cycle(self, account_id: str, script_id: str, priority_index: int, next_wake_at: float) -> None:
        """Run this script again at next_wake_at; the dispatch loop must not queue it again for right now."""
        self._cycle_deferred = True
        self.scheduler.record_building_wake(
            profile_id=self.profile_id, account_id=account_id, script_id=script_id,
            priority_index=max(0, priority_index), next_wake_at=next_wake_at)

    def _create_account(self, profile: Profile, acc, state: str, script_id: str, priority_index: int, guard,
                        restarted: bool = False) -> bool:
        account_id, storage = acc.id, self.profile_service.storage
        if self._device_adapter is None and self.device_adapter_factory:
            self._device_adapter = self.device_adapter_factory(profile)

        from account_creation_task import AccountCreationConfig, AccountCreationTask, OPENING

        def on_state(new_state):
            self.profile_service.advance_account_creation(account_id, new_state or "CREATED")
            if guard is not None:                # registered: the next phone need not wait for the tutorial
                guard.release(self.profile_id)

        task = AccountCreationTask(
            self._device_adapter,
            AccountCreationConfig(
                username=acc.username,
                password=storage.get_account_password(account_id) or "",
                city_name=acc.account_name,
                resume=state == OPENING,
                leave_unlinked=True,         # user decision 2026-12-23: new accounts start from the previous one
            ),
            on_state=on_state,
            on_progress=lambda step, msg: (
                self._emit("log_emitted", "INFO", "CREATE", f"{step}: {msg}"),
                task.cancel() if self._stop_event.is_set() else None,
            ),
        )
        self._current_task_key = "account_creation"
        self._emit("task_started", self.profile_id, account_id, "account_creation")
        try:
            task.run()
        finally:
            self._current_task_key = None
        res = task.last_result()
        self._emit("task_finished", self.profile_id, account_id, "account_creation", res.success)
        saved = storage.get_account(account_id)
        self._screen_owner = account_id if (res.success or "OPENING" in (
            state, getattr(saved, "creation_state", ""))) else None
        self._current_account_id = None          # the game changed character: force a fresh identity check
        self._verified_account_id = None

        if res.result_type == "CREATION_LIMIT" and guard is not None:
            guard.refused(res.next_wake_at)
        if res.result_type in ("CREATED", "ALREADY_CREATED"):
            return True
        if res.next_wake_at:
            self._emit("log_emitted", "WARNING", "CREATE", f"Tạo tài khoản '{acc.account_name}' tạm dừng: {res.summary}")
            self._defer_cycle(account_id, script_id, priority_index, res.next_wake_at)
            return False
        if res.result_type != "CANCELLED":
            # Only once registered: before that a restart could open yet another guest character.
            opening = OPENING in (state, getattr(saved, "creation_state", ""))
            if (res.result_type == "STUCK" and not restarted and not self._stop_event.is_set()
                    and opening):
                self._emit("log_emitted", "WARNING", "GAME",
                           f"Phần mở đầu của '{acc.account_name}' bị kẹt ({res.summary}). Khởi động lại game 1 lần rồi làm tiếp.")
                try:
                    self._startup_orchestrator.restart_game(
                        self._device_adapter, serial=getattr(self._device_adapter, "serial", None))
                    self._startup_orchestrator.wait_for_game_screen_ready(self._device_adapter)
                except Exception as exc:
                    logger.warning("Game restart during the opening failed: %s", exc)
                if self._stop_event.is_set():
                    return False
                return self._create_account(profile, acc, OPENING, script_id, priority_index, guard, restarted=True)
            if opening and res.result_type in ("STUCK", "LOGIN_FAILED") and self._put_aside(
                    profile, account_id, script_id, priority_index, f"Phần mở đầu bị kẹt: {res.summary}."):
                return False
            self._mark_profile_blocked(
                profile, f"Tạo tài khoản '{acc.account_name}' dừng: {res.summary}", error_code=res.error_code)
        return False

    def _verify_in_game_account_identity(self, profile: Profile, expected_account_id: str) -> str:
        """Return MATCH, MISMATCH, or UNAVAILABLE from the Player Info dialog (timed)."""
        with timing.timed("identity_verify", profile=self.profile_id, account=expected_account_id) as t_extra:
            result = self._verify_in_game_account_identity_impl(profile, expected_account_id)
            t_extra["result"] = result
            return result

    def _verify_in_game_account_identity_impl(self, profile: Profile, expected_account_id: str) -> str:
        """Return MATCH, MISMATCH, or UNAVAILABLE from the Player Info dialog."""
        if not self._device_adapter and self.device_adapter_factory:
            try:
                self._device_adapter = self.device_adapter_factory(profile)
            except Exception:
                pass
        if not self._device_adapter or not self.profile_service:
            return IDENTITY_UNAVAILABLE
        acc = self.profile_service.storage.get_account(expected_account_id)
        if not acc:
            return IDENTITY_UNAVAILABLE

        dialog_opened = False
        self._unnamed_city = False
        try:
            from switch_account_task import LandmarkPattern
            from entry_recovery import EntryRecovery, EntryState

            pdir = os.path.join(os.path.dirname(__file__), "..", "..", "patterns", "Switch_account")
            if not os.path.exists(pdir):
                return IDENTITY_UNAVAILABLE
            btn_info = LandmarkPattern("btn_open_player_info", pdir)
            capture_fn = (
                getattr(self._device_adapter, "capture", None)
                or getattr(self._device_adapter, "take_screenshot", None)
            )
            if not callable(capture_fn):
                if type(self._device_adapter).__name__.startswith("Mock"):
                    return IDENTITY_MATCH
                return IDENTITY_UNAVAILABLE
            screen = capture_fn()
            if screen is None:
                return IDENTITY_UNAVAILABLE

            patterns_root = os.path.join(os.path.dirname(__file__), "..", "..", "patterns")
            rec = EntryRecovery(adapter=self._device_adapter, pattern_dir=patterns_root)
            state, _ = rec.detect_state(screen)
            if state != EntryState.MAIN_CITY:
                # A popup can open a few seconds after login: clear it instead of logging in again.
                recovered, _state, _reason = rec.safe_return_to_target(
                    target_state=EntryState.MAIN_CITY,
                    navigation_context={"phase": "ENTRY", "task_key": "account_identity"},
                    max_steps=3,
                    stop_event=self._stop_event,
                )
                screen = capture_fn() if recovered is True else None
                if screen is None or rec.detect_state(screen)[0] != EntryState.MAIN_CITY:
                    return IDENTITY_UNAVAILABLE
            matched, _score, coords = btn_info.match(screen)
            if not matched or not coords:
                return IDENTITY_UNAVAILABLE

            self._device_adapter.click(coords[0], coords[1])
            dialog_opened = True
            identity_result = IDENTITY_UNAVAILABLE
            try:
                time.sleep(1.0)
                # Invalidate the previous capture so fallback cannot use stale pixels.
                if hasattr(self._device_adapter, "_last_raw_screenshot"):
                    self._device_adapter._last_raw_screenshot = None
                info_screen = capture_fn()
                if info_screen is not None:
                    from gather_scheduler import get_easyocr_reader

                    reader = get_easyocr_reader()

                    def normalize(value: Any) -> str:
                        return re.sub(r"\W+", "", str(value).casefold(), flags=re.UNICODE)

                    def extract_candidate_names(raw_text: str) -> List[str]:
                        candidates = []
                        norm_full = normalize(raw_text)
                        if norm_full:
                            candidates.append(norm_full)
                        stripped = re.sub(r"^\s*[\(\[\<\{][^\)\]\}\>]+[\)\]\}\>]\s*", "", str(raw_text))
                        norm_stripped = normalize(stripped)
                        if norm_stripped and norm_stripped not in candidates:
                            candidates.append(norm_stripped)
                        tokens = [normalize(t) for t in re.split(r"[\s\(\)\[\]\<\>\{\}]+", str(raw_text)) if normalize(t)]
                        for tok in tokens:
                            if tok not in candidates:
                                candidates.append(tok)
                        return candidates

                    target_name = normalize(acc.account_name or "")
                    if reader and target_name:
                        results = reader.readtext(info_screen)
                        confident_candidates = {
                            candidate
                            for _, text, conf in results
                            if float(conf) >= 0.35
                            for candidate in extract_candidate_names(text)
                        }
                        if target_name not in confident_candidates:
                            raw_info = getattr(self._device_adapter, "_last_raw_screenshot", None)
                            raw_shape = getattr(raw_info, "shape", ())
                            if (isinstance(raw_shape, tuple) and len(raw_shape) >= 2
                                    and (raw_shape[:2] == (1110, 540)
                                         or raw_shape[0] > info_screen.shape[0])):
                                import cv2

                                h, w = raw_shape[:2]
                                name_roi = raw_info[
                                    int(h * 0.075):int(h * 0.105),
                                    int(w * 0.30):int(w * 0.80),
                                ]
                                if name_roi.size:
                                    enlarged = cv2.resize(
                                        name_roi, None, fx=3, fy=3,
                                        interpolation=cv2.INTER_CUBIC,
                                    )
                                    confident_candidates.update(
                                        candidate
                                        for _, text, conf in reader.readtext(enlarged)
                                        if float(conf) >= 0.35
                                        for candidate in extract_candidate_names(text)
                                    )
                        if target_name in confident_candidates:
                            identity_result = IDENTITY_MATCH
                        else:
                            siblings = [
                                item.account_name or ""
                                for item in self.profile_service.list_accounts_for_profile(profile.id)
                                if item.id != expected_account_id
                            ]
                            if any(normalize(name) and normalize(name) in confident_candidates for name in siblings):
                                identity_result = IDENTITY_MISMATCH
                            elif city_name_shown(info_screen, acc.account_name, siblings):
                                identity_result = IDENTITY_MATCH
                            else:
                                self._unnamed_city = any(
                                    re.search(r"commander\d{6,}$", name) for name in confident_candidates)
                        if identity_result == IDENTITY_MATCH:
                            self._note_alliance(expected_account_id, info_screen, results, acc.account_name)
            finally:
                # This method opened Player Info, so it owns closing it. Always
                # send BACK, then prove MAIN_CITY or invoke bounded recovery.
                if dialog_opened:
                    if hasattr(self._device_adapter, "android_keyevent"):
                        self._device_adapter.android_keyevent(4)
                    elif hasattr(self._device_adapter, "send_key"):
                        self._device_adapter.send_key("KEYCODE_BACK")
                    time.sleep(1.0)

                post_screen = capture_fn()
                post_state = EntryState.UNKNOWN
                if post_screen is not None:
                    post_state, _ = rec.detect_state(post_screen)
                if post_state != EntryState.MAIN_CITY:
                    recovered, final_state, reason = rec.safe_return_to_target(
                        target_state=EntryState.MAIN_CITY,
                        navigation_context={"phase": "ENTRY", "task_key": "account_identity"},
                        max_steps=3,
                        stop_event=self._stop_event,
                    )
                    if not recovered or final_state != EntryState.MAIN_CITY:
                        logger.warning("Player Info cleanup failed: %s", reason)
                        identity_result = IDENTITY_UNAVAILABLE
            return identity_result
        except Exception as e:
            logger.debug("Identity verification check failed with exception: %s", e)
            return IDENTITY_UNAVAILABLE

    def _execute_script_pipeline(self, profile: Profile, account_id: str, script_id: str, priority_index: int):
        with self._resource_control_lock:
            with timing.timed("script", profile=self.profile_id, account=account_id, script=script_id) as t_extra:
                completed = self._execute_script_pipeline_locked(profile, account_id, script_id, priority_index)
                t_extra["result"] = "COMPLETED" if completed else (self._task_status or "NOT_COMPLETED")
                return completed

    def _execute_script_pipeline_locked(self, profile: Profile, account_id: str, script_id: str, priority_index: int):
        """Execute all tasks in the scheduled script sequentially."""
        script = self.script_service.get_script(script_id)
        if not script or not self.script_service.is_script_assigned_enabled(profile.id, account_id, script_id):
            self.scheduler._task_offsets.pop((profile.id, account_id, script_id), None)
            return

        self._run_from, self._cond_skips = time.time(), []
        if not self._script_may_start(profile, account_id, script, priority_index, logged_in=False) \
                or self._let_builders_go_first(account_id, script, priority_index):
            return

        # 0. Account ticked "Chua tao": create it in game first (or resume its tutorial)
        created = self._run_account_creation_if_needed(profile, account_id, script_id, priority_index)
        if created is False:
            return

        # 1. Multi-Account Orchestration: Ensure target account is active
        if not self._ensure_account(profile, account_id, script_id, priority_index):
            return
        if not self._script_may_start(profile, account_id, script, priority_index, logged_in=True):
            return

        self._current_account_id = account_id
        self._current_script_id = script_id
        if self._device_adapter is None and self.device_adapter_factory and profile:
            try:
                self._device_adapter = self.device_adapter_factory(profile)
            except Exception:
                pass
        self._is_executing_script = True
        if not self._started_ts:
            self._started_ts = time.time()
        self._current_task_key = None
        self._current_task_name = None
        self._last_task_error = None

        self._emit(
            "log_emitted",
            "INFO", "SCRIPT",
            f"Starting script '{script.name}' for account '{account_id}'."
        )
        history_start = len(self.task_history)
        self._script_errors = []

        try:
            override = self.script_service.get_account_override(account_id, script_id)
            prof_override = self.script_service.get_profile_override(profile.id, script_id) if profile else None
            if override is not None and getattr(override, "enabled", None) is not None:
                script_enabled = override.enabled
            elif prof_override is not None and getattr(prof_override, "enabled", None) is not None:
                script_enabled = prof_override.enabled
            else:
                script_enabled = True

            if not script_enabled:
                self._emit("log_emitted", "INFO", "SCRIPT", f"Script '{script.name}' is disabled for account. Skipping.")
                return

            self._total_steps = len(script.tasks)
            self._current_step_index = 0

            # Execute tasks sequentially with live tracking and cancellation checks
            from aoz_desktop.bridge.aoz_bridge import TASK_TITLE_MAP

            cycle_key = (profile.id, account_id, script_id)
            offset = self.scheduler._task_offsets.get(cycle_key, 0)
            from aoz_desktop.services.script_service import has_monster_and_gather
            self._monster_plan_size = self._vehicles_seen = None
            self._run_while_waiting = None
            self._gather_follows = has_monster_and_gather(script.tasks, self.script_service.registry.normalize_key)
            done_early = set()  # steps already run while monster fleets were out
            expansion_step, last_reward_step = self._speedup_reward_steps(profile, account_id, script_id, script.tasks)
            out_of_speedups = got_rewards = False
            self._daily_jobs_phase = None
            self._challenge_tried = False
            self._script_tasks = list(script.tasks)
            carried = False                      # the 7-day plan of the previous template had its turn
            self._run_alliance_join(profile, account_id)
            if not offset and not self._stop_event.is_set():
                self._run_challenge_first(profile, account_id, script_id, priority_index)
                self._run_daily_jobs_first(profile, account_id, script_id, priority_index, script.tasks)
            for step_idx, t_item in enumerate(script.tasks, 1):
                if step_idx <= offset:
                    continue
                if step_idx in done_early:
                    self.scheduler._task_offsets[cycle_key] = step_idx
                    continue
                task_key = t_item.task_key
                if self._stop_event.is_set():
                    self._emit("log_emitted", "WARNING", "SCRIPT", "Script execution halted by user stop request.")
                    break

                if profile.status == "BLOCKED":
                    self._emit("log_emitted", "ERROR", "SCRIPT", f"Script execution stopped: Profile '{profile.name}' is BLOCKED.")
                    break

                t_state = self.script_service.resolve_effective_task_state(
                    account_id=account_id,
                    script_id=script_id,
                    task_key=task_key,
                    profile_id=profile.id if profile else None,
                )
                is_enabled = t_state.get("enabled", True)

                self._current_step_index = step_idx
                self._current_task_key = task_key
                self._current_task_name = TASK_TITLE_MAP.get(task_key, task_key)

                if not is_enabled:
                    self._current_step_text = f"Task {step_idx}/{self._total_steps} (Bỏ qua)"
                    self._task_progress_pct = int((step_idx / max(1, self._total_steps)) * 100)
                    self._task_status = "SKIPPED"
                    self._emit("log_emitted", "INFO", "SCRIPT", f"Task '{task_key}' is disabled. Skipping ({self._current_step_text}).")
                    self.task_history.append({
                        "task_key": task_key,
                        "task_name": self._current_task_name,
                        "status": "SKIPPED",
                        "error": None,
                        "reason": "Task disabled by effective configuration",
                        "elapsed_s": 0.0,
                        "timestamp": time.time(),
                    })
                    continue

                self._current_step_text = f"Task {step_idx}/{self._total_steps}"
                self._task_progress_pct = int(((step_idx - 1) / max(1, self._total_steps)) * 100)
                self._task_status = "RUNNING"
                self._task_started_ts = time.time()
                self._last_task_error = None

                if not carried and self.script_service.registry.normalize_key(task_key) == "gather_task":
                    carried = True
                    step_text = self._current_step_text
                    self._run_carried_plan(profile, account_id, script, priority_index)
                    if self._stop_event.is_set() or profile.status == "BLOCKED":
                        break
                    self._current_step_text, self._task_status = step_text, "RUNNING"
                    self._task_started_ts = time.time()

                if self._gather_follows and task_key == "monster_task":
                    self._run_while_waiting = lambda seconds, first=step_idx + 1: self._run_steps_while_waiting(
                        profile, account_id, script_id, priority_index, script.tasks, first, done_early, seconds)

                # Run task with Failure Policy (Retry 1 -> SafeSkip)
                task_success = self._execute_single_task_with_recovery(profile, account_id, script_id, priority_index, task_key)
                self._task_progress_pct = int((step_idx / max(1, self._total_steps)) * 100)

                if self._stop_event.is_set() or profile.status == "BLOCKED":
                    break
                if step_idx == expansion_step:
                    last = self.task_history[-1] if self.task_history else {}
                    out_of_speedups = last.get("result_type") == "OUT_OF_SPEEDUPS"
                elif expansion_step and self._is_speedup_reward_task(task_key):
                    got_rewards = got_rewards or bool(task_success and not (self.task_history or [{}])[-1].get("left_out"))
                if step_idx == last_reward_step and out_of_speedups and got_rewards:
                    # Mail and quests may have brought speed-ups: use them now, once per cycle.
                    out_of_speedups = False
                    self._emit("log_emitted", "INFO", "SCRIPT", "Rewards collected: running City Expansion once more.")
                    self._current_step_text = f"Task {expansion_step}/{self._total_steps} (sau khi nhận thưởng)"
                    self._task_status = "RUNNING"
                    self._task_started_ts = time.time()
                    self._last_task_error = None
                    self._execute_single_task_with_recovery(
                        profile, account_id, script_id, priority_index, script.tasks[expansion_step - 1].task_key)
                    if self._stop_event.is_set() or profile.status == "BLOCKED":
                        break
                self.scheduler._task_offsets[cycle_key] = step_idx

            if not carried and not self._stop_event.is_set() and profile.status != "BLOCKED":
                self._run_carried_plan(profile, account_id, script, priority_index)
            if not self._short_run and not self._stop_event.is_set() and profile.status != "BLOCKED":
                self._run_filler_build(profile, account_id, script_id, priority_index, script.tasks, history_start)

            if profile.status == "BLOCKED":
                self._emit("log_emitted", "ERROR", "SCRIPT", f"Script '{script.name}' halted: Profile '{profile.name}' is BLOCKED.")
                self._current_task_key = None
                self._current_task_name = None
                self._current_script_id = None
                self._task_status = "BLOCKED"
                return

            if self._stop_event.is_set():
                self._emit("log_emitted", "INFO", "SCRIPT", f"Script '{script.name}' execution stopped by user request.")
                self._current_task_key = None
                self._current_task_name = None
                self._current_script_id = None
                self._task_status = "CANCELLED"
                return

            self._note_visit(account_id, script)
            finished_for_good = self._script_finished_for_good(profile, account_id, script_id)
            gave_way = self._stage_after_run(profile, account_id, script)

            # Resolve effective schedule for requeue
            eff_sched = self.script_service.resolve_effective_schedule(
                profile_id=self.profile_id,
                account_id=account_id,
                script_id=script_id
            )
            auto_sched_enabled = eff_sched.get("auto_schedule_enabled", True)

            self.scheduler._task_offsets.pop(cycle_key, None)

            # Requeue script after completion, or switch it off once everything it was made for is done
            if finished_for_good:
                self._retire_script(profile, account_id, script_id)
            elif gave_way:
                self._put_off(profile, account_id, script, priority_index)
            else:
                self.scheduler.requeue_after_completion(
                    profile_id=self.profile_id,
                    account_id=account_id,
                    script_id=script_id,
                    priority_index=max(0, priority_index),
                    source="MANUAL" if priority_index < 0 else "USER",
                    schedule_mode=eff_sched.get("schedule_mode", script.schedule_mode),
                    auto_schedule_enabled=auto_sched_enabled,
                    schedule_config=eff_sched.get("schedule_config"),
                )
                self._plan_growing_wake(account_id, script, priority_index, eff_sched)
                self._wake_for_conditions(account_id, script, priority_index, self.task_history[history_start:], eff_sched)
            self._emit("log_emitted", "INFO", "SCRIPT", f"Script '{script.name}' cycle finished for account '{account_id}'.")
            self._current_task_key = None
            self._current_task_name = None
            self._current_script_id = None
            self._current_step_text = "Hoàn tất"
            self._task_progress_pct = 100
            self._script_errors = [dict(item) for item in self.task_history[history_start:]
                                   if item["status"] == "FAILED"]
            self._task_status = "COMPLETED_WITH_ERRORS" if self._script_errors else "COMPLETED"
            self.script_history.append({"account_id": account_id, "script_id": script_id,
                                        "status": self._task_status, "errors": self._script_errors,
                                        "timestamp": time.time()})
            self._emit("log_emitted", "WARNING" if self._script_errors else "INFO", "SCRIPT",
                       f"Script '{script.name}': {self._task_status}; errors={self._script_errors}")

            self._publish_schedule_status(profile)

            if self.telegram_service and hasattr(self.telegram_service, "should_alert") and self.telegram_service.should_alert("CYCLE_COMPLETE"):
                account = self.profile_service.storage.get_account(account_id)
                text = f"Tài khoản '{account.account_name if account else account_id}' đã chạy xong kịch bản '{script.name}'."
                if self._script_errors:
                    failed = ", ".join(dict.fromkeys(str(e.get("task_name") or e.get("task_key")) for e in self._script_errors))
                    text += f"\nTác vụ bị lỗi: {failed}"
                self.telegram_service.send_alert("CYCLE_COMPLETE", f"Chu kỳ hoàn tất: {profile.name}", text)
            return True
        finally:
            self._is_executing_script = False
            self._started_ts = None
            self._current_step_text = None
            self._task_progress_pct = 0

    def _daily_job_ledgers(self, account_id: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
        """What the account already did today, for the daily jobs that are switched on."""
        ledgers: Dict[str, Any] = {}
        if cfg.get("enable_ruins_exploration"):
            from ruins_exploration import RuinsLedger
            ledgers["_ruins_ledger"] = RuinsLedger(self.profile_service.storage, account_id)
        if cfg.get("enable_black_market"):
            from black_market import MarketLedger
            ledgers["_market_ledger"] = MarketLedger(self.profile_service.storage, account_id)
        if cfg.get("enable_soldier_promotion"):
            from soldier_promotion import PromotionLedger
            ledgers["_promotion_ledger"] = PromotionLedger(self.profile_service.storage, account_id)
        for enabled, name, module, ledger_class in (
                ("enable_alliance_gifts", "_alliance_ledger", "alliance_gifts", "AllianceLedger"),
                ("enable_z_coin_shop", "_z_coin_ledger", "z_coin_shop", "ZCoinLedger"),
                ("enable_officer_training", "_officer_ledger", "officer_training", "OfficerTrainingLedger"),
                ("enable_tech_research", "_research_ledger", "tech_research", "ResearchLedger")):
            if not cfg.get(enabled) or (enabled == "enable_alliance_gifts" and self._still_expanding(account_id)):
                continue
            try:
                ledgers[name] = getattr(importlib.import_module(module), ledger_class)(self.profile_service.storage, account_id)
            except Exception as e:
                logger.error("[RUNTIME] Daily job %s is not available: %s", module, e)
        return ledgers

    @staticmethod
    def _daily_job_due(ledgers: Dict[str, Any], cfg: Dict[str, Any]) -> bool:
        """Is there anything to do? Reads the ledgers only."""
        ruins = ledgers.get("_ruins_ledger")
        if ruins and not ruins.is_done():
            return True
        if any(ledgers[k].is_due() for k in ("_market_ledger", "_promotion_ledger", "_alliance_ledger") if ledgers.get(k)):
            return True
        return any(ledgers[k].is_due(cfg) for k in ("_z_coin_ledger", "_officer_ledger", "_research_ledger") if ledgers.get(k))

    def _run_daily_jobs_first(self, profile, account_id, script_id, priority_index, tasks) -> None:
        """The daily jobs (ruins, black market, soldier promotion...) run before every other step: monsters use the same fuel, gathering the same army.

        The quest step itself keeps its place in the script and only claims the rewards afterwards.
        """
        normalize = self.script_service.registry.normalize_key
        step = next((i for i, t in enumerate(tasks, 1) if normalize(t.task_key) == "quest_task"), 0)
        if step <= 1 or self._stop_event.is_set() or profile.status == "BLOCKED":
            return                               # not in the script, or already the first step
        task_key = tasks[step - 1].task_key
        state = self.script_service.resolve_effective_task_state(
            account_id=account_id, script_id=script_id, task_key=task_key, profile_id=profile.id)
        if not state.get("enabled", True) or self._condition_skip(account_id, script_id, task_key):
            return
        cfg = self.script_service.get_effective_task_config(
            account_id=account_id, script_id=script_id, task_key=task_key, profile_id=profile.id) or {}
        ledgers = self._daily_job_ledgers(account_id, cfg)
        if not self._daily_job_due(ledgers, cfg):
            return
        self._current_step_index = step
        self._current_step_text = f"Task {step}/{self._total_steps} (việc hàng ngày làm trước)"
        self._task_status = "RUNNING"
        self._task_started_ts = time.time()
        self._last_task_error = None
        self._daily_jobs_phase = "_jobs_only"
        try:
            self._execute_single_task_with_recovery(profile, account_id, script_id, priority_index, task_key)
        finally:
            self._daily_jobs_phase = "_skip_jobs"    # for the rest of this cycle

    def _run_alliance_join(self, profile, account_id: str) -> None:
        """Right after the login: join the alliance the user asked for on the dashboard. Never stops the script."""
        try:
            wish = self.profile_service.alliance_join_due(account_id)
        except Exception:
            logger.exception("[RUNTIME] The wish to join an alliance could not be read")
            return
        if not isinstance(wish, dict) or self._stop_event.is_set() or profile.status == "BLOCKED" or self._device_adapter is None:
            return
        from alliance_join import FAILED, STOPPED, AllianceJoin, JoinResult
        from entry_recovery import EntryRecovery, EntryState
        tag = wish.get("tag") or ""
        self._current_step_text = f"Gia nhập liên minh {tag}" if tag else "Gia nhập nhanh một liên minh"
        self._task_status, self._task_started_ts, self._last_task_error = "RUNNING", time.time(), None
        self._emit("log_emitted", "INFO", "ALLIANCE", f"{self._account_name(account_id)}: {self._current_step_text}")

        def to_city() -> bool:
            # Also plays the guide that follows joining, without moving the city (alliance_guide).
            return EntryRecovery(self._device_adapter, pattern_dir=_PATTERNS_DIR).safe_return_to_target(
                target_state=EntryState.MAIN_CITY, navigation_context={"phase": "ENTRY", "task_key": "alliance_join"},
                max_steps=6, stop_event=self._stop_event)[0]

        try:
            if to_city():
                result = AllianceJoin(self._device_adapter, tag, finish=to_city, should_stop=self._stop_event.is_set).run()
            else:
                result = JoinResult(FAILED, "Không về được thành phố")
        except InterruptedError:
            return
        except Exception as exc:
            logger.exception("[RUNTIME] Joining an alliance failed")
            result = JoinResult(FAILED, f"Lỗi: {exc}")
        if result.state == STOPPED or self._stop_event.is_set() and result.state == FAILED:
            return                               # the wish stays for the next login
        state = self.profile_service.note_alliance_join(account_id, wish, result.state, result.summary)
        again = " Bot thử lại ở lượt đăng nhập sau." if state == "PENDING" else ""
        self._emit("log_emitted", "WARNING" if state in ("PENDING", "FAILED", "NOT_FOUND") else "INFO", "ALLIANCE",
                   f"{self._account_name(account_id)}: {result.summary}.{again}")
        self._emit("resources_updated", self.profile_id, account_id)

    def _challenge_first(self, account_id: str, script_id: str) -> Optional[Dict[str, Any]]:
        """What the early challenge fights of the 7-day plan need; None when there is nothing to fight in this run."""
        if getattr(self, "_challenge_tried", False):
            return None
        normalize = self.script_service.registry.normalize_key
        task_key = next((t.task_key for t in (getattr(self, "_script_tasks", None) or [])
                         if normalize(t.task_key) == "seven_day_plan_task"), None)
        if task_key is None or not self.script_service.resolve_effective_task_state(
                account_id=account_id, script_id=script_id, task_key=task_key,
                profile_id=self.profile_id).get("enabled", True) or self._condition_skip(account_id, script_id, task_key):
            return None
        from ruins_exploration import RuinsLedger
        from seven_day_plan_task import ChallengeLedger
        storage = self.profile_service.storage
        ledger = ChallengeLedger(storage, account_id)
        if not ledger.early_due():
            return None
        # The recall skill is used once a day: the ruins and these fights share one record.
        first = {"task_key": task_key, "challenge_ledger": ledger, "_ruins_ledger": RuinsLedger(storage, account_id)}
        if self._gathers_later(account_id, script_id):
            first["_on_recall"] = lambda: self._void_gather_times(account_id, script_id, True)
        return first

    def _jobs_will_run(self, profile, account_id: str, script_id: str) -> bool:
        """The daily jobs start this run and fight the challenge themselves, right after the ruins."""
        normalize = self.script_service.registry.normalize_key
        for step, item in enumerate(self._script_tasks, 1):
            if normalize(item.task_key) != "quest_task":
                continue
            where = dict(account_id=account_id, script_id=script_id, task_key=item.task_key, profile_id=profile.id)
            if not self.script_service.resolve_effective_task_state(**where).get("enabled", True) \
                    or self._condition_skip(account_id, script_id, item.task_key):
                return False
            cfg = self.script_service.get_effective_task_config(**where) or {}
            return step == 1 or self._daily_job_due(self._daily_job_ledgers(account_id, cfg), cfg)
        return False

    def _run_challenge_first(self, profile, account_id, script_id, priority_index) -> None:
        """7-day challenge fights before anything that sends an army away, unless the daily jobs do them."""
        if self._stop_event.is_set() or profile.status == "BLOCKED":
            return
        try:
            from seven_day_plan_task import worth_a_visit
            first = self._challenge_first(account_id, script_id)
            if not worth_a_visit(first) or self._jobs_will_run(profile, account_id, script_id):
                return
        except Exception as e:
            logger.error("[RUNTIME] Early challenge fights skipped: %s", e)
            return
        self._current_step_text = "Khiêu chiến 7 ngày (đánh trước)"
        self._task_status = "RUNNING"
        self._task_started_ts = time.time()
        self._last_task_error = None
        self._challenge_now = first
        try:
            self._execute_single_task_with_recovery(profile, account_id, script_id, priority_index, first["task_key"])
        finally:
            self._challenge_now = None
            self._challenge_tried = True             # once in this cycle; the quest step does not repeat it

    _filler_now = None                       # what the filler build of this moment must leave alone; None = no filler

    def _filler_reason(self, profile, account_id: str, script_id: str, tasks, history) -> Optional[Dict[str, Any]]:
        """Why an idle build team may take filler work at the end of this script; None when it may not.

        * The script's own upgrade lacks resources: filler work must leave it what it needs.
        * City Expansion is over and no script of the account upgrades buildings: mines, barracks and workshop go on.
        """
        normalize = self.script_service.registry.normalize_key
        progress = self.profile_service.city_progress(account_id)
        now = time.time()

        def enabled(sid, wanted) -> bool:
            script = self.script_service.get_script(sid)
            return any(normalize(t.task_key) in wanted and self.script_service.resolve_effective_task_state(
                account_id=account_id, script_id=sid, task_key=t.task_key, profile_id=profile.id).get("enabled", True)
                and not getattr(self._condition_skip(account_id, sid, t.task_key), "over", False)
                for t in (script.tasks if script else []))

        def chosen(task_key) -> Dict[str, Any]:
            """The buildings ticked in the settings of that task; nothing when they were never set."""
            from side_upgrade import wanted_groups
            cfg = self.script_service.get_effective_task_config(
                account_id=account_id, script_id=script_id, task_key=task_key, profile_id=profile.id) or {}
            return {"filler_buildings": list(wanted_groups(cfg.get("filler_buildings")))}

        if now < float(progress.get("side_wait_until") or 0):
            return None
        need: Dict[str, int] = {}
        short: List[str] = []
        lacking = False
        for item in history:
            if normalize(item.get("task_key") or "") != "building_upgrade_task" or item.get("result_type") not in (
                    "INSUFFICIENT_RESOURCES", "GOLD_CONFIRMATION_BLOCKED"):
                continue
            seen = item.get("telemetry") or {}
            if not seen.get("main_short"):
                return None                          # panel not read for certain: nothing may be spent
            lacking = item.get("task_key")
            for kind, amount in seen["main_need"].items():
                need[kind] = max(need.get(kind, 0), amount)
            short += [kind for kind in seen["main_short"] if kind not in short]
        if lacking:
            picked = chosen(lacking)
            return {"need": need, "short": short, **picked} if picked["filler_buildings"] else None
        if not self.profile_service.expansion_over(progress) or now < float(progress.get("hall_done_at") or 0) \
                or not enabled(script_id, self.LIFECYCLE_TASKS):
            return None
        for script in self.script_service.list_scripts():
            if self.script_service.is_script_assigned_enabled(profile.id, account_id, script.id) \
                    and enabled(script.id, ("building_upgrade_task",)) and not self._is_put_off(account_id, script.id):
                return None                          # that script decides what is built
        picked = chosen("city_expansion_task")
        return {"need": {}, "short": [], **picked} if picked["filler_buildings"] else None

    def _run_filler_build(self, profile, account_id, script_id, priority_index, tasks, history_start) -> None:
        """Last step of a script: do not leave the build team idle (one building, see side_upgrade)."""
        try:
            self._filler_now = self._filler_reason(profile, account_id, script_id, tasks, self.task_history[history_start:])
        except Exception as e:
            logger.exception("[RUNTIME] Filler build skipped: %s", e)
            self._filler_now = None
        if self._filler_now is None:
            return
        self._current_step_text = "Việc xây thay thế (đội xây đang rảnh)"
        self._task_status = "RUNNING"
        self._task_started_ts = time.time()
        self._last_task_error = None
        try:
            self._execute_single_task_with_recovery(profile, account_id, script_id, priority_index, "city_expansion_task")
        finally:
            self._filler_now = None

    def _run_steps_while_waiting(self, profile, account_id, script_id, priority_index,
                                 tasks, first_step, done, seconds) -> Optional[bool]:
        """Run the next tasks of the script, in order, while monster fleets are out.

        Starts no further task once *seconds* have passed and never starts
        Gather. True = ran something, False = nothing left, None = stop.
        """
        shown = ("_current_step_index", "_current_step_text", "_current_task_key", "_current_task_name",
                 "_task_progress_pct", "_task_status", "_task_started_ts", "_last_task_error")
        saved = {name: getattr(self, name, None) for name in shown}
        deadline = time.monotonic() + seconds
        ran = False
        try:
            for step_idx, item in enumerate(tasks, 1):
                task_key = item.task_key
                if (step_idx < first_step or step_idx in done or
                        self.script_service.registry.normalize_key(task_key) in ("monster_task", "gather_task")):
                    continue
                if ran and time.monotonic() >= deadline:
                    break
                state = self.script_service.resolve_effective_task_state(
                    account_id=account_id, script_id=script_id, task_key=task_key, profile_id=profile.id)
                if not state.get("enabled", True) or self._condition_skip(account_id, script_id, task_key):
                    continue  # reported as skipped when the script gets there
                self._current_step_index = step_idx
                self._current_step_text = f"Task {step_idx}/{self._total_steps} (chờ xe diệt quái)"
                self._task_status = "RUNNING"
                self._task_started_ts = time.time()
                self._last_task_error = None
                self._execute_single_task_with_recovery(profile, account_id, script_id, priority_index, task_key)
                if self._stop_event.is_set() or profile.status == "BLOCKED":
                    return None
                done.add(step_idx)
                ran = True
            return ran
        finally:
            for name, value in saved.items():
                setattr(self, name, value)

    def _publish_schedule_status(self, profile: Profile):
        if profile.status == "BLOCKED":
            return
        next_item = self.scheduler.peek_next_script(self.profile_id)
        armed = bool(self.engine and self.engine.is_armed(self.profile_id))
        status = ("RUNNING" if next_item.due_timestamp <= time.time() else "WAITING") if armed and next_item else "IDLE"
        if profile.status != status:
            profile.status = status
            self.profile_service.update_profile(profile)
            self._emit("status_changed", self.profile_id, status)

    def _execute_single_task_with_recovery(
        self,
        profile: Profile,
        account_id: str,
        script_id: str,
        priority_index: int,
        task_key: str
    ) -> bool:
        """Timed wrapper around the task failure policy (measurement only)."""
        # Also called from inside a running monster task: its own watch is paused and set again.
        device = self._device_adapter
        watched = getattr(device, "watch_game", False) is True
        if watched:
            device.watch_game = False
        outer, self._step_restarted = self._step_restarted, False
        try:
            with timing.timed("task", profile=self.profile_id, account=account_id, task=task_key) as t_extra:
                result = self._execute_single_task_with_recovery_impl(
                    profile, account_id, script_id, priority_index, task_key
                )
                t_extra["result"] = self._task_status
                return result
        finally:
            self._step_restarted = outer
            if watched:
                device.watch_game = True

    # Tasks whose rewards include speed-ups; they feed City Expansion.
    SPEEDUP_REWARD_TASKS = frozenset({"read_email_task", "quest_task", "revival_plan_task", "seven_day_plan_task"})

    def _is_speedup_reward_task(self, task_key: str) -> bool:
        return self.script_service.registry.normalize_key(task_key) in self.SPEEDUP_REWARD_TASKS

    def _speedup_reward_steps(self, profile, account_id: str, script_id: str, tasks) -> tuple:
        """(step of City Expansion, last reward step after it); 0 when missing or disabled."""
        expansion = last_reward = 0
        for step, item in enumerate(tasks, 1):
            is_expansion = self.script_service.registry.normalize_key(item.task_key) == "city_expansion_task"
            if not (is_expansion and not expansion) and not (expansion and self._is_speedup_reward_task(item.task_key)):
                continue
            state = self.script_service.resolve_effective_task_state(
                account_id=account_id, script_id=script_id, task_key=item.task_key,
                profile_id=profile.id if profile else None)
            if not state.get("enabled", True):
                continue
            if is_expansion:
                expansion = step
            else:
                last_reward = step
        return expansion, last_reward

    def _development_has_nothing_new(self, account_id: str, script_id: str, profile) -> bool:
        """City Development placed after City Expansion only runs when the expansion opened something."""
        script = self.script_service.get_script(script_id)
        normalize = self.script_service.registry.normalize_key
        keys = [normalize(t.task_key) for t in (script.tasks if script else [])]
        if "city_development_task" not in keys:
            return False
        before = keys[:keys.index("city_development_task")]
        if "city_expansion_task" not in before:
            return False
        if self.profile_service.city_task_done(account_id, "city_expansion_task"):
            return not self.profile_service.city_development_due(account_id)
        expansion = script.tasks[before.index("city_expansion_task")].task_key
        state = self.script_service.resolve_effective_task_state(
            account_id=account_id, script_id=script_id, task_key=expansion,
            profile_id=profile.id if profile else None)
        if getattr(self._condition_skip(account_id, script_id, expansion), "over", False):
            return False                     # the city outgrew that step: it opens nothing any more
        return state.get("enabled", True) and not self.profile_service.city_development_due(account_id)

    # A script made only of these tasks exists to start a new account; any other script is never switched off.
    STARTER_TASKS = ("city_expansion_task", "city_development_task", "seven_day_plan_task", "revival_plan_task",
                     "read_email_task", "quest_task")
    LIFECYCLE_TASKS = ("city_expansion_task", "city_development_task")

    def _tell_user(self, title: str, message: str) -> None:
        self._emit("log_emitted", "INFO", "MILESTONE", f"{title}: {message}")
        try:
            if self.telegram_service and hasattr(self.telegram_service, "milestone"):
                self.telegram_service.milestone(title, message)
        except Exception:
            logger.exception("Milestone alert failed")

    def _account_name(self, account_id: str) -> str:
        account = self.profile_service.storage.get_account(account_id)
        return account.account_name if account else account_id

    def _tell_city_milestones(self, account_id: str, script_id: str, events: List[str], summary: str) -> None:
        name = self._account_name(account_id)
        script = self.script_service.get_script(script_id)
        develops = any(self.script_service.registry.normalize_key(t.task_key) == "city_development_task"
                       for t in (script.tasks if script else []))
        for event in events:
            if event == "expansion_done":
                self._tell_user(f"{name}: khai phá xong", summary + (
                    "\nChuyển sang xây dựng khu khai phá." if develops else "\nBot sẽ không chạy khai phá cho tài khoản này nữa."))
            elif event == "no_plan":
                self._tell_user(f"{name}: khai phá không tìm được đường đi tiếp",
                                "Chủ thành chưa lên cấp đích mà không còn Kế hoạch giải cứu hay ô đất nào để đi. "
                                "Bot vẫn thử lại ở các lượt sau, bạn nên mở game xem.")
            elif event == "development_done":
                self._tell_user(f"{name}: xây dựng khu khai phá xong", "Không còn biểu tượng tu sửa, chiếm đất hay ô trống nào.")
            elif event == "development_stalled":
                self._tell_user(f"{name}: xây dựng 3 ngày không tiến triển",
                                "Vẫn còn việc nhưng bot không làm được (thường là quân yếu hơn địch). "
                                "Bot vẫn thử tiếp. Nếu muốn bỏ qua, hãy tắt kịch bản này cho tài khoản.")

    def _script_finished_for_good(self, profile: Profile, account_id: str, script_id: str) -> bool:
        """Every City Expansion / Development step the account uses in this starter script is over."""
        script = self.script_service.get_script(script_id)
        if not script or script_id in self.profile_service.city_progress(account_id).get("retired_scripts", []):
            return False                     # switched on again by the user: leave it alone
        if is_ranged(script):
            return False                     # the city level decides when it ends (services/stages.py)
        normalize = self.script_service.registry.normalize_key
        finite = []
        for item in script.tasks:
            key = normalize(item.task_key)
            state = self.script_service.resolve_effective_task_state(
                account_id=account_id, script_id=script_id, task_key=item.task_key, profile_id=profile.id)
            if not state.get("enabled", True):
                continue
            if key not in self.STARTER_TASKS:
                return False
            if key in self.LIFECYCLE_TASKS:
                finite.append(key)
        return bool(finite) and all(self.profile_service.city_task_done(account_id, key) for key in finite)

    def _retire_script(self, profile: Profile, account_id: str, script_id: str) -> None:
        """Switch a finished starter script off for this account only, and make sure its next script runs."""
        self.script_service.set_account_script_toggle(account_id, script_id, False)
        self.profile_service.mark_script_retired(account_id, script_id)
        self.scheduler.remove_queued_item(profile.id, account_id, script_id)
        following = [(index, o.script_id) for index, o in enumerate(self.profile_service.get_profile_default_scripts(profile.id))
                     if o.script_id != script_id
                     and self.script_service.is_script_assigned_enabled(profile.id, account_id, o.script_id)]
        names, idle = [], []
        for index, other in following:
            automatic = self.script_service.resolve_effective_schedule(
                profile_id=profile.id, account_id=account_id, script_id=other).get("auto_schedule_enabled", True)
            queued = self.scheduler.has_queued_item(profile.id, account_id, other)
            if automatic and not queued:
                self.scheduler.schedule_script(profile.id, account_id, other, index, time.time(), "USER")
            (names if automatic or queued else idle).append(self.script_service.get_script(other).name)
        done = self.script_service.get_script(script_id)
        self._tell_user(
            f"{self._account_name(account_id)}: đã xong {done.name if done else script_id}",
            "Đã tắt kịch bản này cho riêng tài khoản. " + (
                f"Chuyển sang: {', '.join(names)}." if names
                else f"Kịch bản {', '.join(idle)} đang tắt lịch tự động nên tài khoản sẽ nghỉ. Hãy vào app bật lịch." if idle
                else "Tài khoản chưa có kịch bản nào khác nên sẽ nghỉ. Hãy vào app gán kịch bản tiếp theo."))

    def _execute_single_task_with_recovery_impl(
        self,
        profile: Profile,
        account_id: str,
        script_id: str,
        priority_index: int,
        task_key: str
    ) -> bool:
        """Execute a task with Failure Policy: Retry 1 -> Safe-Skip via EntryRecovery."""
        self._current_task_key = task_key
        from aoz_desktop.bridge.aoz_bridge import TASK_TITLE_MAP
        self._current_task_name = TASK_TITLE_MAP.get(task_key, task_key)
        city_key = self.script_service.registry.normalize_key(task_key)
        reason = ""
        stuck_result = False                 # the task itself reported that it could not reach its first screen
        filler = self._filler_now
        if filler is not None:
            self._current_task_name = "Việc xây thay thế"
        elif city_key in self.LIFECYCLE_TASKS and self.profile_service.city_task_done(account_id, city_key):
            reason = "Bỏ qua: tài khoản này đã làm xong hẳn tác vụ"
        elif city_key == "city_development_task" and self._development_has_nothing_new(account_id, script_id, profile):
            reason = ("Bỏ qua: lượt trước không thấy việc gì, chờ vài giờ để kiểm tra lại"
                      if self.profile_service.city_progress(account_id).get("empty_last_at")
                      else "Bỏ qua: Chủ thành chưa lên cấp và chưa có khu đất mới từ lần xây dựng trước")
        left_out = None
        if filler is None and not reason:
            left_out = self._condition_skip(account_id, script_id, task_key)
            if left_out:
                reason = left_out.reason
                self._cond_skips = [*self._cond_skips, left_out.until]
        if reason:
            self._task_status = "SKIPPED"
            self._emit("log_emitted", "INFO", "TASK", f"Task '{task_key}' skipped: {reason}")
            self.task_history.append({
                "task_key": task_key, "task_name": self._current_task_name, "status": "SKIPPED", "error": None,
                "reason": reason, "elapsed_s": 0.0, "timestamp": time.time(), "left_out": left_out is not None,
            })
            return True
        try:
            effective_cfg = self.script_service.get_effective_task_config(
                account_id=account_id,
                script_id=script_id,
                task_key=task_key,
                profile_id=profile.id if profile else None,
            )
            cfg_copy = without_conditions(dict(effective_cfg or {}))
            if task_key == "gather_task":
                cfg_copy["_existing_gather_due_at"] = self.scheduler.get_gather_wake(
                    self.profile_id, account_id, script_id
                )
                memory = self._gather_memory.get((account_id, script_id), {})
                cfg_copy["_refill_retries"] = memory.get("refills", 0)
                cfg_copy["_gather_fleets"] = memory.get("fleets")
                cfg_copy["_vehicles"] = getattr(self, "_vehicles_seen", None)
                if getattr(self, "_gather_follows", False):
                    cfg_copy["_monster_plan_size"] = getattr(self, "_monster_plan_size", None)
            elif task_key == "monster_task":
                if cfg_copy.get("auto_level"):
                    cfg_copy["_monster_ledger"] = self._monster_ledger(account_id)
                if cfg_copy.get("enable_event_boss"):
                    cfg_copy["_event_boss"] = self._event_boss_hooks(account_id, script_id, priority_index)
                if cfg_copy.get("enable_iron_fist"):
                    from iron_fist import IronFistLedger
                    cfg_copy["_iron_fist"] = self._event_boss_hooks(account_id, script_id, priority_index,
                                                                    IronFistLedger)
                if cfg_copy.get("enable_elite_monster"):
                    from elite_monster import EliteLedger
                    cfg_copy["_elite_ledger"] = EliteLedger(self.profile_service.storage, account_id)
                if getattr(self, "_gather_follows", False):
                    cfg_copy["_run_while_waiting"] = getattr(self, "_run_while_waiting", None)
                    cfg_copy["_wait_home_at_end"] = False
            elif city_key == "quest_task":
                if cfg_copy.get("enable_alliance_gifts") and self._still_expanding(account_id):
                    cfg_copy["enable_alliance_gifts"] = False
                    self._emit("log_emitted", "INFO", "SCRIPT", "Lễ vật liên minh: để sau, thành phố chưa khai phá xong.")
                cfg_copy.update(self._daily_job_ledgers(account_id, cfg_copy))
                if "_ruins_ledger" in cfg_copy and self._gathers_later(account_id, script_id):
                    cfg_copy["_on_recall"] = lambda: self._void_gather_times(account_id, script_id, True)
                phase = getattr(self, "_daily_jobs_phase", None)
                if phase:
                    cfg_copy[phase] = True
                first = self._challenge_first(account_id, script_id) if phase != "_skip_jobs" else None
                if first:
                    cfg_copy["_challenge_first"] = first
            if city_key == "seven_day_plan_task":
                from seven_day_plan_task import ChallengeLedger      # without it the task never fights
                cfg_copy["challenge_ledger"] = ChallengeLedger(self.profile_service.storage, account_id)
                if getattr(self, "_challenge_now", None):
                    cfg_copy["_challenge_first"] = self._challenge_now
            if city_key == "army_task":
                ledger = self._troop_ledger(account_id)
                cfg_copy["_troop_ledger"], cfg_copy["troops_full"] = ledger, ledger.enough()
            if city_key in ("city_harvest_task", "gather_task"):
                cfg_copy["city_level"] = getattr(self.profile_service.storage.get_account(account_id), "city_level", None)
            if city_key == "city_expansion_task":
                # target_pressed: pressed last time, but the app stopped before it was confirmed
                progress = self.profile_service.city_progress(account_id)
                cfg_copy.update({k: progress[k] for k in ("target_pressed", "side_job_until", "side_wait_until", "side_memory", "tap_points") if progress.get(k)})
                cfg_copy["save_frames"] = True
                if filler is not None:
                    cfg_copy.update(side_only=filler, max_runtime_s=900.0)
                    cfg_copy["filler_buildings"] = filler.get("filler_buildings", cfg_copy.get("filler_buildings"))
            if city_key == "building_upgrade_task":
                cfg_copy["copy_floors"] = self.profile_service.city_progress(account_id).get("copy_floors")
            adapter_wrapper = UnifiedTaskAdapter(
                task_key=task_key,
                adapter=self._device_adapter,
                registry=self.script_service.registry,
                event_callback=lambda evt, data: self._emit("log_emitted", "INFO", "EVENT", f"{evt}: {data.get('summary', '')}"),
            )

            self._emit("task_started", self.profile_id, account_id, task_key)
            self._emit("log_emitted", "INFO", "TASK", f"Running '{task_key}' ({self._current_step_text})...")

            # Boundary Verification Step 1: VERIFY TASK ENTRY
            _t_entry = time.perf_counter()
            from entry_recovery import EntryRecovery, EntryState
            from aoz_desktop.runtime.quality_gate_evaluator import DEFAULT_TASK_ENTRY_REQUIREMENTS
            req_entries = DEFAULT_TASK_ENTRY_REQUIREMENTS.get(task_key, ["MAIN_CITY"])
            target_entry = EntryState.WORLD_MAP_READY if any("WORLD_MAP" in str(x).upper() for x in req_entries) else EntryState.MAIN_CITY

            self._reopen_game_if_closed(profile, account_id)
            recovery = EntryRecovery(self._device_adapter, pattern_dir=_PATTERNS_DIR)
            entry_sc = recovery.capture_screenshot()
            cur_entry_st, _ = recovery.detect_state(entry_sc) if entry_sc is not None else (EntryState.UNKNOWN, 0.0)
            is_entry_modal, entry_modal_reason = recovery.is_modal_container_confirmed(entry_sc) if entry_sc is not None else (False, "")

            if cur_entry_st != target_entry or is_entry_modal:
                self._emit("log_emitted", "INFO", "BOUNDARY",
                           f"Task '{task_key}' requires ENTRY {target_entry.value}; current is {cur_entry_st.value} (modal={is_entry_modal}, modal_reason={entry_modal_reason}). Recovering boundary...")
                save_debug_frame(entry_sc, self.profile_id, task_key, f"entry_{cur_entry_st.value}")
                rec_ok, actual_entry_st, rec_reason = recovery.safe_return_to_target(
                    target_state=target_entry,
                    navigation_context={"task_key": task_key, "phase": "ENTRY"},
                    max_steps=4,
                    stop_event=self._stop_event
                )
                self._emit("log_emitted", "INFO", "BOUNDARY",
                           f"Task '{task_key}' ENTRY recovery: ok={rec_ok}, state={actual_entry_st.value}, reason={rec_reason}")
                if not rec_ok and rec_reason in (
                    "UNKNOWN_SCREEN_WITHOUT_DISMISSAL_EVIDENCE",
                    "LOADING_OR_SPLASH",
                    "PROTECTED_STATE: LOADING_OR_SPLASH",
                    "PROTECTED_STATE: EXIT_GAME_MODAL",
                    "NO_VISUAL_PROGRESS",
                ):
                    # Give transient animation / loading screen a bounded opportunity to settle
                    time.sleep(1.5)
                    retry_sc = recovery.capture_screenshot()
                    retry_st, _ = recovery.detect_state(retry_sc) if retry_sc is not None else (EntryState.UNKNOWN, 0.0)
                    retry_modal, _ = recovery.is_modal_container_confirmed(retry_sc) if retry_sc is not None else (False, "")
                    if retry_st == target_entry and not retry_modal:
                        rec_ok = True
                        actual_entry_st = target_entry
                    else:
                        rec_ok, actual_entry_st, rec_reason = recovery.safe_return_to_target(
                            target_state=target_entry,
                            navigation_context={"task_key": task_key, "phase": "ENTRY"},
                            max_steps=2,
                            stop_event=self._stop_event
                        )
                if (not rec_ok or actual_entry_st != target_entry) and not (
                    rec_reason == "USER_STOP_REQUESTED"
                    or "LOGIN_SCREEN" in str(rec_reason)
                    or "PURCHASE" in str(rec_reason)
                    or "RESOURCE" in str(rec_reason)
                ):
                    # Bounded full entry-recovery fallback before locking the device
                    ensured_ok, ensured_st = recovery.ensure_entry_state(
                        target_state=target_entry,
                        max_attempts=3,
                        allow_esc=False,
                        allow_task_esc_fallback=True,
                        navigation_context={"task_key": task_key, "phase": "ENTRY"},
                    )
                    if ensured_ok and ensured_st == target_entry:
                        rec_ok = True
                        actual_entry_st = ensured_st
                if (not rec_ok or actual_entry_st != target_entry) and (
                        self._reopen_game_if_closed(profile, account_id)
                        or self._restart_stuck_game(profile, account_id, rec_reason)):
                    rec_ok, actual_entry_st, rec_reason = recovery.safe_return_to_target(
                        target_state=target_entry,
                        navigation_context={"task_key": task_key, "phase": "ENTRY"},
                        max_steps=4,
                        stop_event=self._stop_event
                    )
                if not rec_ok or actual_entry_st != target_entry:
                    # Entry contract violated and unrecoverable -> CANNOT DISPATCH TASK!
                    err_msg = f"Entry contract violation for '{task_key}': expected {target_entry.value}, got {actual_entry_st.value} ({rec_reason})"
                    self._emit("log_emitted", "ERROR", "BOUNDARY", err_msg)
                    self._mark_profile_blocked(profile, err_msg)
                    self._task_status = "BLOCKED"
                    self._last_task_error = err_msg
                    self.task_history.append({
                        "task_key": task_key,
                        "task_name": self._current_task_name,
                        "status": "BLOCKED",
                        "error": err_msg,
                        "reason": "ENTRY_CONTRACT_VIOLATION",
                        "elapsed_s": 0.0,
                        "timestamp": time.time(),
                    })
                    self._emit("task_finished", self.profile_id, account_id, task_key, False)
                    return None


            if target_entry == EntryState.WORLD_MAP_READY:
                self._read_city_level_on_map(account_id, recovery.capture_screenshot)
                self._read_city_position_on_map(account_id, recovery.capture_screenshot)
            timing.record("entry_boundary", time.perf_counter() - _t_entry)

            # Attempt 1
            _t_body = time.perf_counter()
            res = self._run_task_watched(adapter_wrapper, cfg_copy)
            timing.record("task_body", time.perf_counter() - _t_body)

            if self._stop_event.is_set():
                self._task_status = "CANCELLED"
                self._emit("task_finished", self.profile_id, account_id, task_key, False)
                return False
            if task_key == "monster_task" and profile.status == "BLOCKED":
                # A task that ran while the fleets were out blocked the profile.
                self._emit("task_finished", self.profile_id, account_id, task_key, False)
                return False

            terminal_non_retryable = {
                "NO_TROOPS_AVAILABLE",
                "QUEUE_FULL",
                "CAPACITY_EXHAUSTED",
            }
            result_type = str(getattr(res, "result_type", "") or "").upper()
            # Building safe stops describe the account (queue occupied, not
            # enough resources), so an immediate retry cannot change them.
            # An ambiguous queue read is still retried: that one may be a glitch.
            if (task_key == "building_upgrade_task"
                    and "ambiguous" not in str(getattr(res, "summary", "") or "").lower()):
                terminal_non_retryable |= {
                    "QUEUE_BUSY",
                    "INSUFFICIENT_RESOURCES",
                    "GOLD_CONFIRMATION_BLOCKED",
                    "PLAZA_NOT_LIBERATED",
                }
            if task_key == "monster_task" and (getattr(res, "telemetry", None) or {}).get("dispatched_fleets"):
                # The fights are fought and only the last fleet was not seen coming home:
                # a second run would start the events and the super monster all over.
                terminal_non_retryable |= {"TIMEOUT"}
            status_str = str(getattr(res, "status", "") or "").upper()
            error_code_str = str(getattr(res, "error_code", "") or "").upper()
            skipped = "SKIPPED" in result_type or status_str == "SKIPPED"
            safety_codes = {"SAFETY_VIOLATION", "BLOCKED", "UNSAFE_ENTRY", "ENTRY_RECOVERY_FAILED"}
            if result_type in safety_codes or status_str == "BLOCKED" or error_code_str in safety_codes:
                stuck_result = bool({result_type, error_code_str} & {"UNSAFE_ENTRY", "ENTRY_RECOVERY_FAILED"})
                raise RuntimeError(f"Safety violation: {getattr(res, 'summary', '') or error_code_str or result_type}")

            if skipped:
                self._emit("log_emitted", "INFO", "TASK", f"Task '{task_key}' skipped: {res.summary or result_type}")
            elif not res.success and result_type in terminal_non_retryable:
                self._emit(
                    "log_emitted",
                    "INFO", "TASK",
                    f"Task '{task_key}' reached terminal result {result_type}; Retry 1 is suppressed."
                )
            elif not res.success:
                if self._stop_event.is_set():
                    return False
                self._emit(
                    "log_emitted",
                    "WARNING", "TASK",
                    f"Task '{task_key}' failed on attempt 1 ({result_type}; error_code={error_code_str or '-'}; summary={getattr(res, 'summary', '') or '-'}). Checking screen state before Retry 1..."
                )
                # Verify and restore ENTRY boundary before Retry 1
                self._reopen_game_if_closed(profile, account_id)
                retry_sc = recovery.capture_screenshot()
                save_debug_frame(retry_sc, self.profile_id, task_key, f"fail1_{result_type}")
                retry_st, _ = recovery.detect_state(retry_sc) if retry_sc is not None else (EntryState.UNKNOWN, 0.0)
                is_retry_modal, retry_modal_reason = recovery.is_modal_container_confirmed(retry_sc) if retry_sc is not None else (False, "")

                if retry_st != target_entry or is_retry_modal:
                    self._emit("log_emitted", "INFO", "BOUNDARY",
                               f"Before Retry 1: Screen is {retry_st.value} (modal={is_retry_modal}, modal_reason={retry_modal_reason}), target is {target_entry.value}. Recovering boundary...")
                    rec_ok, actual_retry_st, rec_reason = recovery.safe_return_to_target(
                        target_state=target_entry,
                        navigation_context={"task_key": task_key, "phase": "ENTRY"},
                        max_steps=8,
                        stop_event=self._stop_event
                    )
                    if (not rec_ok or actual_retry_st != target_entry) and self._restart_stuck_game(
                            profile, account_id, rec_reason):
                        rec_ok, actual_retry_st, rec_reason = recovery.safe_return_to_target(
                            target_state=target_entry,
                            navigation_context={"task_key": task_key, "phase": "ENTRY"},
                            max_steps=4,
                            stop_event=self._stop_event
                        )
                    if not rec_ok or actual_retry_st != target_entry:
                        self._emit("log_emitted", "WARNING", "BOUNDARY",
                                   f"Could not restore ENTRY for Retry 1 ({rec_reason}). Skipping blind retry.")
                        res = TaskExecutionResult(
                            task_key=task_key,
                            success=False,
                            status="FAILED",
                            error_code="UNSAFE_ENTRY_FOR_RETRY",
                            summary=f"Entry boundary unrecoverable for Retry 1: {rec_reason}",
                            result_type="FAILED",
                            elapsed_seconds=0.0
                        )
                    else:
                        time.sleep(1.0)
                        if self._stop_event.is_set():
                            return False
                        _t_retry = time.perf_counter()
                        res = self._run_task_watched(adapter_wrapper, cfg_copy)
                        timing.record("retry_body", time.perf_counter() - _t_retry)
                else:
                    # Attempt 2 (Retry 1)
                    time.sleep(1.0)
                    if self._stop_event.is_set():
                        return False
                    _t_retry = time.perf_counter()
                    res = self._run_task_watched(adapter_wrapper, cfg_copy)
                    timing.record("retry_body", time.perf_counter() - _t_retry)
                result_type = str(getattr(res, "result_type", "") or "").upper()
                status_str = str(getattr(res, "status", "") or "").upper()
                error_code_str = str(getattr(res, "error_code", "") or "").upper()
                skipped = "SKIPPED" in result_type or status_str == "SKIPPED"
                if result_type in safety_codes or status_str == "BLOCKED" or error_code_str in safety_codes:
                    stuck_result = bool({result_type, error_code_str} & {"UNSAFE_ENTRY", "ENTRY_RECOVERY_FAILED"})
                    raise RuntimeError(f"Safety violation: {getattr(res, 'summary', '') or error_code_str or result_type}")

            if self._stop_event.is_set():
                return False
            waits = "" if skipped else waiting_note(city_key, res)      # no fault: nothing can be built at the moment
            if waits:
                self._emit("log_emitted", "INFO", "TASK", f"Task '{task_key}' skipped: {waits}")
            if not res.success and not skipped:
                # Failure Policy: Safe-Skip via EntryRecovery to neutral Main City
                if not waits:
                    self._emit(
                        "log_emitted",
                        "ERROR", "RECOVERY",
                        f"Task '{task_key}' failed ({result_type}; error_code={error_code_str or '-'}; summary={getattr(res, 'summary', '') or '-'}). Executing Safe-Skip to Main City..."
                    )
                    save_debug_frame(recovery.capture_screenshot(), self.profile_id, task_key, f"fail2_{result_type}")
                _t_skip = time.perf_counter()
                self._reopen_game_if_closed(profile, account_id)
                safe_ok = self._safe_skip_to_main_city()
                if not safe_ok and (
                        self._reopen_game_if_closed(profile, account_id)
                        or self._restart_stuck_game(profile, account_id, self._safe_skip_reason)):
                    safe_ok = self._safe_skip_to_main_city()
                timing.record("safe_skip", time.perf_counter() - _t_skip)
                if not safe_ok:
                    # Recovery FAILED / NOT SAFE -> Mark Profile BLOCKED, alert, disarm, stop script immediately
                    reason = f"Safe-skip về Main City thất bại sau khi task '{task_key}' lỗi: {getattr(res, 'summary', '') or getattr(res, 'error_code', '') or getattr(res, 'result_type', '')}"
                    self._emit("log_emitted", "ERROR", "RECOVERY", f"Safe-recovery FAILED. Marking profile BLOCKED: {reason}")
                    self._mark_profile_blocked(profile, reason)
                    if self.telegram_service and hasattr(self.telegram_service, "should_alert") and self.telegram_service.should_alert("FATAL"):
                        self.telegram_service.send_alert(
                            "FATAL",
                            f"Thiết bị '{profile.name}' BỊ KHÓA (BLOCKED)",
                            reason
                        )
                    self._task_status = "FAILED"
                    self._last_task_error = getattr(res, 'summary', '') or getattr(res, 'error_code', '') or getattr(res, 'result_type', '') or "Safe-recovery failed"
                    self.task_history.append({
                        "task_key": task_key,
                        "task_name": self._current_task_name,
                        "status": "FAILED",
                        "error": self._last_task_error,
                        "elapsed_s": getattr(res, "elapsed_seconds", 0.0),
                        "timestamp": time.time(),
                    })
                    self._emit("task_finished", self.profile_id, account_id, task_key, False)
                    self.request_stop()
                    return False

            # Boundary Verification Step 2: VERIFY TASK EXIT
            if task_key in ("gather_task", "monster_task"):
                expected_exit = EntryState.WORLD_MAP_READY
            else:
                expected_exit = EntryState.MAIN_CITY

            _t_exit = time.perf_counter()
            if res.success and not skipped:
                post_sc = recovery.capture_screenshot()
                post_st, _ = recovery.detect_state(post_sc) if post_sc is not None else (EntryState.UNKNOWN, 0.0)
                is_post_modal, post_modal_reason = recovery.is_modal_container_confirmed(post_sc) if post_sc is not None else (False, "")

                exit_valid = (post_st == expected_exit) and not is_post_modal

                if not exit_valid:
                    self._emit("log_emitted", "WARNING", "BOUNDARY",
                               f"Task '{task_key}' returned SUCCESS, but EXIT state is {post_st.value} (expected {expected_exit.value}, modal={is_post_modal}, modal_reason={post_modal_reason}). Attempting safe return...")
                    save_debug_frame(post_sc, self.profile_id, task_key, f"exit_{post_st.value}")
                    self._reopen_game_if_closed(profile, account_id)
                    exit_rec_ok, final_exit_st, exit_rec_reason = recovery.safe_return_to_target(
                        target_state=expected_exit,
                        navigation_context={"task_key": task_key, "phase": "EXIT"},
                        max_steps=4,
                        stop_event=self._stop_event
                    )
                    recovered_clean = exit_rec_ok and (final_exit_st == expected_exit)
                    if not recovered_clean and self._restart_stuck_game(profile, account_id, exit_rec_reason):
                        exit_rec_ok, final_exit_st, exit_rec_reason = recovery.safe_return_to_target(
                            target_state=expected_exit,
                            navigation_context={"task_key": task_key, "phase": "EXIT"},
                            max_steps=4,
                            stop_event=self._stop_event
                        )
                        recovered_clean = exit_rec_ok and (final_exit_st == expected_exit)
                    if self._stop_event.is_set():
                        return False
                    if recovered_clean:
                        self._emit("log_emitted", "INFO", "BOUNDARY",
                                   f"Task '{task_key}' EXIT successfully recovered to {final_exit_st.value} (reason={exit_rec_reason}).")
                    else:
                        err_msg = f"Task '{task_key}' completed work but failed EXIT contract: screen is {final_exit_st.value} (expected {expected_exit.value}, reason={exit_rec_reason})"
                        self._emit("log_emitted", "ERROR", "BOUNDARY", err_msg)
                        self._mark_profile_blocked(profile, err_msg)
                        self._task_status = "FAILED"
                        self._last_task_error = err_msg
                        self.task_history.append({
                            "task_key": task_key,
                            "task_name": self._current_task_name,
                            "status": "FAILED",
                            "error": err_msg,
                            "reason": "EXIT_CONTRACT_VIOLATION",
                            "elapsed_s": getattr(res, "elapsed_seconds", 0.0),
                            "timestamp": time.time(),
                        })
                        self._emit("task_finished", self.profile_id, account_id, task_key, False)
                        return False

            timing.record("exit_boundary", time.perf_counter() - _t_exit)

            # If we reach here:
            # - either res.success is True
            # - OR Attempt 2 failed and safe_ok is True (Safe-Skip succeeded -> continue next enabled task)
            self._task_status = "SKIPPED" if skipped or waits else ("SUCCESS" if res.success else "FAILED")
            if city_key in ("city_expansion_task", "city_development_task") and not skipped:
                self._tell_city_milestones(account_id, script_id, self.profile_service.record_city_progress(
                    account_id, city_key, bool(res.success), str(getattr(res, "result_type", "") or ""),
                    dict(getattr(res, "telemetry", None) or {}), getattr(res, "next_wake_at", None)),
                    str(getattr(res, "summary", "") or ""))
            if not skipped:
                self._note_task_run(account_id, city_key, res)
            self._note_garage_upgrade(account_id, city_key, res)
            if city_key == "building_upgrade_task":
                self.profile_service.note_copy_floors(
                    account_id, dict(getattr(res, "telemetry", None) or {}).get("copy_floors") or {})
            # A task that read the Main Hall panel reports it as "hall_level".
            self._note_city_level(account_id, dict(getattr(res, "telemetry", None) or {}).get("hall_level"))
            if not res.success:
                self._last_task_error = None if waits else \
                    getattr(res, "summary", "") or getattr(res, "error_code", "") or getattr(res, "result_type", "")

            self.task_history.append({
                "task_key": task_key,
                "task_name": self._current_task_name,
                "status": "WAITING" if waits else self._task_status,      # it ran, so it is not one of the SKIPPED
                "error": self._last_task_error,
                "reason": waits or getattr(res, "summary", None) or getattr(res, "error_code", None) or getattr(res, "result_type", None) or "Completed",
                "result_type": getattr(res, "result_type", None),
                "error_code": getattr(res, "error_code", None),
                "telemetry": dict(getattr(res, "telemetry", None) or {}),
                "next_wake_at": getattr(res, "next_wake_at", None),
                "elapsed_s": getattr(res, "elapsed_seconds", 0.0),
                "timestamp": time.time(),
            })

            if task_key == "gather_task":
                self._remember_gather(account_id, script_id, dict(getattr(res, "telemetry", None) or {}))

            # Register task-specific dynamic deadlines without overwriting the
            # other source (gather return versus building completion).
            if (res.next_wake_at is not None and res.next_wake_at > time.time()
                    and ((task_key != "building_upgrade_task" and filler is None)
                         or self._follows_dynamic_schedule(account_id, script_id))):
                record_wake = (
                    self.scheduler.record_building_wake
                    if task_key in ("building_upgrade_task", "city_expansion_task", "city_development_task")
                    else self.scheduler.record_gather_wake
                )
                record_wake(
                    profile_id=self.profile_id,
                    account_id=account_id,
                    script_id=script_id,
                    priority_index=priority_index,
                    next_wake_at=res.next_wake_at
                )
                self._emit(
                    "log_emitted",
                    "INFO", "SCHEDULER",
                    f"{task_key} wake registered for '{script_id}' at timestamp {res.next_wake_at:.1f}."
                )

            if task_key == "monster_task":
                sent = dict(getattr(res, "telemetry", None) or {})
                self._vehicles_seen = sent.get("vehicles", getattr(self, "_vehicles_seen", None))
                if sent.get("dispatched_fleets"):
                    self._monster_plan_size = sent.get("plan_size")

            self._emit("task_finished", self.profile_id, account_id, task_key, res.success)
            self._current_task_key = None
            self._resource_safe_point(account_id, automatic=res.success)
            return bool(res.success or skipped)
        except Exception as e:
            logger.exception("Error executing single task %s: %s", task_key, e)
            if self._stop_event.is_set():
                self._task_status = "CANCELLED"
                self._emit("task_finished", self.profile_id, account_id, task_key, False)
                self._current_task_key = None
                return False
            # A refused tap (purchase and the like) is never tried again.
            if (not str(e).startswith("Safety violation") or stuck_result) and profile.status != "BLOCKED" \
                    and self._restart_stuck_game(profile, account_id, str(e)):
                return self._execute_single_task_with_recovery_impl(
                    profile, account_id, script_id, priority_index, task_key)
            # Unexpected dispatch/adapter exceptions cannot establish a safe ENTRY.
            self._mark_profile_blocked(
                profile,
                f"Task '{task_key}' dispatch/adapter exception: {e}",
                error_code="ERR_TASK_EXECUTION_EXCEPTION",
            )
            self._task_status = "FAILED"
            self._last_task_error = str(e)
            self.task_history.append({
                "task_key": task_key,
                "task_name": self._current_task_name,
                "status": "FAILED",
                "error": self._last_task_error,
                "elapsed_s": 0.0,
                "timestamp": time.time(),
            })
            self._emit("task_finished", self.profile_id, account_id, task_key, False)
            self._current_task_key = None
            return False

    def _safe_skip_to_target(self, profile=None, target_state=None, task_key: str = "") -> bool:
        """Bring game back to neutral target state safely. Returns True if successful, False otherwise."""
        self._safe_skip_reason = ""
        if self._stop_event.is_set():
            logger.info("Safe-skip bypassed because stop is requested.")
            return False
        try:
            from entry_recovery import EntryRecovery, EntryState
            if target_state is None:
                target_state = EntryState.MAIN_CITY
            recovery = EntryRecovery(self._device_adapter, pattern_dir=_PATTERNS_DIR)
            nav_ctx = {"phase": "SAFE_SKIP"}
            if task_key:
                nav_ctx["task_key"] = task_key
            rec_ok, final_st, rec_reason = recovery.safe_return_to_target(
                target_state=target_state,
                navigation_context=nav_ctx,
                max_steps=8,
                stop_event=self._stop_event
            )
            self._emit(
                "log_emitted",
                "INFO", "RECOVERY",
                f"Safe-skip return to {target_state.value}: {'SUCCESS' if rec_ok else 'FAILED'} (final={final_st.value}, reason={rec_reason})"
            )
            self._safe_skip_reason = str(rec_reason)
            return bool(rec_ok)
        except Exception as e:
            self._emit("log_emitted", "WARNING", "RECOVERY", f"EntryRecovery safe-skip exception: {e}")
            return False

    def _safe_skip_to_main_city(self) -> bool:
        """Bring game back to neutral Main City state safely. Returns True if successful, False otherwise."""
        from entry_recovery import EntryState
        return self._safe_skip_to_target(target_state=EntryState.MAIN_CITY)

    def _mark_profile_blocked(
        self,
        profile: Profile,
        reason: str,
        error_code: Optional[str] = None,
    ):
        """Mark a profile BLOCKED with an explicit audit reason and notify supervisor."""
        reason = str(reason).strip() or "Profile blocked without a supplied detail."
        reason = " ".join(filter(None, (self._game_problem, reason)))
        audit_reason = f"[{error_code}] {reason}" if error_code else reason
        profile.status = "BLOCKED"
        set_profile_blocked_reason(profile.id, audit_reason)
        if hasattr(profile, "metadata") and isinstance(profile.metadata, dict):
            profile.metadata["blocked_reason"] = audit_reason
            if error_code:
                profile.metadata["blocked_error_code"] = error_code
        if self.profile_service and hasattr(self.profile_service, "update_profile"):
            self.profile_service.update_profile(profile)
        self._emit("log_emitted", "ERROR", "BLOCKED", audit_reason)
        self._emit("status_changed", self.profile_id, "BLOCKED")
        self._emit("profile_blocked", self.profile_id, audit_reason)
        if self.engine and hasattr(self.engine, "disarm_profile"):
            self.engine.disarm_profile(self.profile_id)
        self._save_blocked_frame(error_code)
        self.request_stop()

    def _save_blocked_frame(self, error_code: Optional[str]) -> None:
        """Keep the screen the phone stopped on; the log view shows it to the user."""
        if "DEVICE" in str(error_code):
            return                                   # a lost phone has no screen to show
        try:
            save_debug_frame(self._device_adapter.capture_screenshot(), self.profile_id,
                             self._current_task_key or "", "blocked")
        except Exception as exc:                     # the picture must never keep the phone from stopping
            logger.debug("No picture of the blocked screen: %s", exc)


class ExecutionEngine(QObject):
    """
    Central Automation Engine Supervisor.
    Orchestrates multiple ProfileRunner threads concurrently.
    """

    engine_log = pyqtSignal(str, str, str)  # level, tag, msg
    resources_updated = pyqtSignal(str, str)
    activity_changed = pyqtSignal(str)
    profile_status_updated = pyqtSignal(str, str)
    profile_blocked_alert = pyqtSignal(str, str)

    # States that only mean something while a worker of this session is alive.
    RUN_STATES = ("RUNNING", "WAITING", "STOPPING", "STOP_FAILED")

    def __init__(
        self,
        profile_service: ProfileService,
        script_service: ScriptService,
        scheduler: Optional[PriorityScheduler] = None,
        device_adapter_factory: Optional[Callable[[Profile], Any]] = None,
        telegram_service: Optional[Any] = None,
        wait_screen_ready_timeout_s: Optional[float] = None,
        parent=None
    ):
        super().__init__(parent)
        self.profile_service = profile_service
        self.script_service = script_service
        self.scheduler = scheduler or PriorityScheduler()
        if device_adapter_factory is None:
            try:
                from aoz_desktop.services.device_factory import DeviceAdapterFactory
                self.device_adapter_factory = DeviceAdapterFactory.create_for_profile
            except Exception:
                self.device_adapter_factory = None
        else:
            self.device_adapter_factory = device_adapter_factory
        self.telegram_service = telegram_service
        self.wait_screen_ready_timeout_s = wait_screen_ready_timeout_s

        self._lock = threading.RLock()
        self._runners: Dict[str, ProfileRunner] = {}
        self._armed_profiles: set[str] = set()
        self._stopping_profiles: set[str] = set()

    def reset_stale_run_states(self) -> List[str]:
        """Clear run states left on disk by the previous app session.

        Workers live in memory only and the saved schedule waits for the user's choice, so a profile that was
        waiting or running when the app closed has nothing behind that state.
        Call once at app start. BLOCKED is kept: the user has to look at it.
        """
        reset = []
        for p in self.profile_service.list_profiles():
            if p.status in self.RUN_STATES and not self.is_profile_running(p.id):
                logger.info("[Engine] Profile '%s' was %s when the app closed; reset to IDLE.", p.name, p.status)
                p.status = "IDLE"
                self.profile_service.update_profile(p)
                reset.append(p.id)
        return reset

    def _mark_profile_blocked(
        self,
        profile: Profile,
        reason: str,
        error_code: Optional[str] = None,
    ) -> None:
        """Persist a supervisor-level BLOCKED transition through one contract."""
        reason = str(reason).strip() or "Profile blocked without a supplied detail."
        audit_reason = f"[{error_code}] {reason}" if error_code else reason
        profile.status = "BLOCKED"
        set_profile_blocked_reason(profile.id, audit_reason)
        if hasattr(profile, "metadata") and isinstance(profile.metadata, dict):
            profile.metadata["blocked_reason"] = audit_reason
            if error_code:
                profile.metadata["blocked_error_code"] = error_code
        self.profile_service.update_profile(profile)
        logger.error("[%s][BLOCKED] %s", profile.id, audit_reason)
        self.profile_status_updated.emit(profile.id, "BLOCKED")
        self.profile_blocked_alert.emit(profile.id, audit_reason)
        self.disarm_profile(profile.id)

    def is_armed(self, profile_id: str) -> bool:
        """Check if profile is currently armed for execution in this session."""
        return profile_id in self._armed_profiles

    def arm_profile(self, profile_id: str):
        """Arm profile for execution (enable dispatching)."""
        self._armed_profiles.add(profile_id)

    def disarm_profile(self, profile_id: str):
        """Disarm profile (disable future automatic dispatching)."""
        self._armed_profiles.discard(profile_id)

    def disarm_all(self):
        """Disarm all profiles."""
        self._armed_profiles.clear()

    def is_profile_running(self, profile_id: str) -> bool:
        runner = self._runners.get(profile_id)
        return runner is not None and runner.isRunning()

    def trigger_attack_alert(self, profile_id: str):
        """Dispatches emergency Red-Border Attack notification via Telegram."""
        profile = self.profile_service.get_profile(profile_id)
        name = profile.name if profile else profile_id
        if self.telegram_service:
            self.telegram_service.send_alert(
                "ATTACK",
                f"BÁO ĐỘNG ĐỎ: Thành trì '{name}' đang bị tấn công!",
                "Cảm biến Sentry phát hiện viền màn hình chớp đỏ rực. Kích hoạt quy trình phòng thủ."
            )

    def _device_available(self, profile: Profile) -> bool:
        for pid, runner in self._runners.items():
            other = self.profile_service.get_profile(pid)
            if pid != profile.id and other and other.device_id == profile.device_id and runner.isRunning():
                return False
        return True

    @synchronized
    def start_profile(self, profile_id: str, force_run: bool = False) -> bool:
        """Launch background worker for a profile.
        
        Args:
            profile_id: Target profile ID to start.
            force_run: When True (Manual Run or Run All Ready), bypasses auto_schedule_enabled
                       check to enqueue an immediate execution cycle. All other validations
                       (account active, credential, enabled tasks) remain strictly preserved.
                       When False (Background scheduler), honors auto_schedule_enabled.
        """
        if profile_id in self._stopping_profiles:
            return False
        if self.is_profile_running(profile_id):
            self.arm_profile(profile_id)
            self._runners[profile_id].wake()
            return True

        self.arm_profile(profile_id)

        profile = self.profile_service.get_profile(profile_id)
        if not profile or not profile.enabled:
            self.disarm_profile(profile_id)
            return False

        # Schedule enabled scripts for all accounts in this profile
        accounts = self.profile_service.list_accounts_for_profile(profile_id)
        if not self._device_available(profile):
            self.disarm_profile(profile_id)
            return False
        scripts = self._profile_scripts(profile_id)
        if not scripts:
            self.disarm_profile(profile_id)
            return False

        selected_id = getattr(profile, "selected_account_id", None)
        if selected_id and accounts:
            matched = [a for a in accounts if getattr(a, "id", None) == selected_id]
            if matched:
                others = [a for a in accounts if getattr(a, "id", None) != selected_id]
                accounts = matched + others

        for acc in accounts:
            for priority_idx, s in enumerate(scripts):
                if not s or not self.script_service.is_script_assigned_enabled(profile_id, acc.id, s.id):
                    continue

                # Check effective schedule: if auto_schedule is OFF, do not auto-enqueue in background schedule
                # Unless explicit force_run is requested (Manual Run / Run All Ready)
                if not force_run:
                    eff = self.script_service.resolve_effective_schedule(
                        profile_id=profile_id,
                        account_id=acc.id,
                        script_id=s.id
                    )
                    if not eff.get("auto_schedule_enabled", True):
                        continue

                if self.scheduler.has_queued_item(profile_id, acc.id, s.id):
                    continue
                eff = self.script_service.resolve_effective_schedule(profile_id, acc.id, s.id)
                cfg = eff.get("schedule_config") or {}
                if not force_run and cfg.get("cron_times"):
                    self.scheduler.requeue_after_completion(
                        profile_id, acc.id, s.id, priority_idx,
                        schedule_mode=eff["schedule_mode"], schedule_config=cfg)
                    continue
                # Initial schedule
                self.scheduler.schedule_script(
                    profile_id=profile_id,
                    account_id=acc.id,
                    script_id=s.id,
                    priority_index=priority_idx,
                    due_timestamp=time.time(),
                    source="MANUAL" if force_run else "USER"
                )

        return self._launch_runner(profile_id)

    def _profile_scripts(self, profile_id: str) -> List[Any]:
        """Scripts of a profile in priority order."""
        profile_assignments = self.profile_service.get_profile_default_scripts(profile_id)
        assigned_scripts = [
            self.script_service.get_script(o.script_id)
            for o in profile_assignments
            if getattr(o, "enabled", True)
        ]
        # Backward-compatible legacy mode: before profiles had explicit script
        # assignments, every saved script was eligible. Once any profile
        # assignment exists, only those explicit assignments are considered.
        if not profile_assignments:
            assigned_scripts = self.script_service.list_scripts()
        return [s for s in assigned_scripts if s]

    def _follow_activity(self, runner: Any) -> None:
        """The dashboard is redrawn at once when a phone changes account or step."""
        runner.activity_changed.connect(self.activity_changed)
        runner.task_started.connect(lambda profile_id, *_: self.activity_changed.emit(profile_id))

    def _launch_runner(self, profile_id: str) -> bool:
        """Start the worker of an armed profile; the scheduler already holds its work."""
        runner = ProfileRunner(
            profile_id=profile_id,
            profile_service=self.profile_service,
            script_service=self.script_service,
            scheduler=self.scheduler,
            device_adapter_factory=self.device_adapter_factory,
            telegram_service=self.telegram_service,
            wait_screen_ready_timeout_s=self.wait_screen_ready_timeout_s,
            engine=self,
            parent=self
        )

        runner.log_emitted.connect(self.engine_log)
        runner.resources_updated.connect(self.resources_updated)
        runner.status_changed.connect(self.profile_status_updated)
        runner.profile_blocked.connect(self.profile_blocked_alert)
        self._follow_activity(runner)

        self._runners[profile_id] = runner
        runner._is_starting_up = True
        runner.start()
        return True

    # -- schedule left by the last session, or by profiles stopped in this one --------------------------------
    def _is_idle_profile(self, profile: Any, device_type: Optional[str]) -> bool:
        if not profile or not profile.enabled or profile.id in self._stopping_profiles \
                or self.is_profile_running(profile.id):
            return False
        kind = getattr(profile.device_type, "value", profile.device_type)
        return not device_type or str(kind).upper() == str(device_type).upper()

    def _unscheduled_work(self, device_type: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
        """Per profile, a run-now entry for each account with nothing in the schedule: the old schedule skips it."""
        planned = {(e["profile_id"], e["account_id"])
                   for entries in self._idle_schedule(device_type).values() for e in entries}
        found: Dict[str, List[Dict[str, Any]]] = {}
        for profile in self.profile_service.list_profiles():
            if not self._is_idle_profile(profile, device_type):
                continue
            for account in self.profile_service.list_accounts_for_profile(profile.id):
                if not account.is_active or (profile.id, account.id) in planned:
                    continue
                for index, script in enumerate(self._profile_scripts(profile.id)):
                    if self.script_service.is_script_assigned_enabled(profile.id, account.id, script.id):
                        found.setdefault(profile.id, []).append({
                            "profile_id": profile.id, "account_id": account.id, "script_id": script.id,
                            "priority": index, "due": time.time(), "source": "MANUAL"})
        return found

    @synchronized
    def unscheduled_accounts(self, device_type: Optional[str] = None) -> List[Dict[str, Any]]:
        """Accounts the old schedule would not run. `never_ran` ones were most likely just added."""
        rows: Dict[str, Dict[str, Any]] = {}
        for pid, entries in self._unscheduled_work(device_type).items():
            for e in entries:
                account = self.profile_service.storage.get_account(e["account_id"])
                script = self.script_service.get_script(e["script_id"])
                row = rows.setdefault(account.id, {
                    "account_id": account.id, "account": account.account_name,
                    "profile": self.profile_service.get_profile(pid).name, "script": script.name, "unscheduled": True,
                    "never_ran": account.creation_state == "PENDING" or (
                        not account.resource_snapshot and account.creation_state != "CREATED"),
                    "to_create": account.creation_state == "PENDING"})
                if script.name not in row["script"].split(", "):
                    row["script"] += ", " + script.name
        return list(rows.values())

    def _idle_schedule(self, device_type: Optional[str] = None) -> Dict[str, List[Dict[str, Any]]]:
        """Entries that wait for the user's choice, per profile. Entries that no longer match the setup are left out."""
        store = self.scheduler._store
        found: Dict[str, List[Dict[str, Any]]] = {}
        for entry in (list(store.previous) if store else []) + self.scheduler.snapshot():
            pid = entry["profile_id"]
            if not self._is_idle_profile(self.profile_service.get_profile(pid), device_type):
                continue
            account = self.profile_service.storage.get_account(entry["account_id"])
            if not account or account.profile_id != pid or not account.is_active:
                continue
            if not self.script_service.is_script_assigned_enabled(pid, entry["account_id"], entry["script_id"]):
                continue
            found.setdefault(pid, []).append(entry)
        return found

    @synchronized
    def saved_schedule(self, device_type: Optional[str] = None) -> List[Dict[str, Any]]:
        """What "continue the old schedule" would run, soonest first."""
        rows: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        for pid, entries in self._idle_schedule(device_type).items():
            for e in entries:
                key = (pid, e["account_id"], e["script_id"])
                if key in rows and rows[key]["due"] <= e["due"]:
                    continue
                script = self.script_service.get_script(e["script_id"])
                rows[key] = {"profile_id": pid, "profile": self.profile_service.get_profile(pid).name,
                             "account": self.profile_service.storage.get_account(e["account_id"]).account_name,
                             "script": script.name if script else e["script_id"],
                             "due": e["due"], "overdue": e["due"] <= time.time()}
        return sorted(rows.values(), key=lambda r: r["due"])

    def _online_serials(self) -> set:
        from aoz_desktop.services.device_discovery_service import DeviceDiscoveryService
        discovery = DeviceDiscoveryService()
        adb = discovery._get_adb()
        if adb and wifi_devices.saved():
            wanted = {str(p.device_id).strip() for p in self.profile_service.list_profiles() if p.device_id}
            wifi_devices.reconnect_missing(adb, wanted)      # adb forgets wifi phones when the PC restarts
        return {serial for port in (5037, 5038)
                for serial, state in discovery._get_all_adb_states(port=port).items() if state == "device"}

    @synchronized
    def resume_schedule(self, device_type: Optional[str] = None,
                        extra_accounts: Any = ()) -> Dict[str, List[str]]:
        """Continue the old schedule and run `extra_accounts` (ids without a schedule) now.

        An unplugged phone keeps its entries: starting it would only block it.
        """
        result: Dict[str, List[str]] = {"started": [], "offline": [], "blocked": []}
        waiting = self._idle_schedule(device_type)
        if extra_accounts:
            for pid, entries in self._unscheduled_work(device_type).items():
                picked = [e for e in entries if e["account_id"] in extra_accounts]
                if picked:
                    waiting.setdefault(pid, []).extend(picked)
        online = self._online_serials() if waiting else set()
        for pid, entries in waiting.items():
            profile = self.profile_service.get_profile(pid)
            kind = str(getattr(profile.device_type, "value", profile.device_type)).upper()
            if (kind == "PHONE" and str(profile.device_id).strip() not in online) or not self._device_available(profile):
                result["offline"].append(profile.name)
                continue
            if profile.status == "BLOCKED" and not self.revalidate_blocked_profile(pid)[0]:
                result["blocked"].append(profile.name)
                continue
            self.scheduler.restore(entries)
            self.arm_profile(pid)
            self._launch_runner(pid)
            result["started"].append(profile.name)
        logger.info("[Engine] Old schedule continued: %s", result)
        return result

    @synchronized
    def start_new_schedule(self, device_type: Optional[str] = None) -> None:
        """Drop the old schedule of idle profiles, then run every ready profile now."""
        dropped = self._idle_schedule(device_type)
        store = self.scheduler._store
        if store:
            store.previous = [e for e in store.previous if e["profile_id"] not in dropped]
        for pid in dropped:
            self.scheduler.cancel_profile_items(pid)
        logger.info("[Engine] New schedule: old entries dropped for %d profile(s)", len(dropped))
        self.start_all_ready(force_run=True, device_type=device_type or None)

    def _resolve_effective_script_for_account(self, profile: Profile, account_id: str) -> str:
        """Resolve effective script_id for account (Account override > Profile override > Profile default)."""
        assignments = self.profile_service.get_profile_default_scripts(profile.id)
        if assignments:
            for assignment in assignments:
                if self.script_service.is_script_assigned_enabled(profile.id, account_id, assignment.script_id):
                    return assignment.script_id
        return ""

    @synchronized
    def run_now(
        self,
        profile_id: str,
        script_id: str,
        account_id: Optional[str] = None
    ) -> bool:
        """
        Manual Run Mode ("Chạy ngay"):
        - Executes exactly the currently selected Script / Profile / Account once.
        - Arms the profile for execution.
        - Does NOT modify configured next schedule for recurring cycles.
        - Does NOT create duplicate if profile is already RUNNING and this item is already queued.
        """
        profile = self.profile_service.get_profile(profile_id)
        if not profile:
            logger.error("run_now failed: Profile '%s' not found.", profile_id)
            return False

        accounts = self.profile_service.list_accounts_for_profile(profile_id)
        if not accounts:
            logger.warning("run_now warning: No farm accounts for profile '%s'.", profile_id)
            return False

        acc_ids = {a.id for a in accounts}
        if not account_id:
            sel_id = getattr(profile, "selected_account_id", None)
            if sel_id and sel_id in acc_ids:
                account_id = sel_id
            else:
                logger.error(
                    "run_now failed (FAIL-CLOSED): No account_id provided and profile '%s' has no valid selected_account_id in accounts (%s).",
                    profile_id,
                    acc_ids,
                )
                return False
        elif account_id not in acc_ids:
            logger.error("run_now failed: Account '%s' does not belong to profile '%s'.", account_id, profile_id)
            return False

        # Keep selected_account_id in sync with explicit manual run target (without touching last_known_account_id)
        if getattr(profile, "selected_account_id", None) != account_id:
            profile.selected_account_id = account_id
            self.profile_service.update_profile(profile)

        if not script_id:
            script_id = self._resolve_effective_script_for_account(profile, account_id)
        if not script_id or not self._device_available(profile) or not self.script_service.is_script_assigned_enabled(profile_id, account_id, script_id):
            return False

        runner = self._runners.get(profile_id)
        runner_is_active = bool(runner and runner.isRunning())
        runner_is_executing = bool(runner_is_active and getattr(runner, "_is_executing_script", False))
        if runner_is_executing and runner._current_account_id == account_id and runner._current_script_id == script_id:
            return True

        # Recover stale persisted RUNNING state before accepting a new manual
        # run. A live runner that is merely waiting while disarmed is idle too.
        if profile.status == "RUNNING" and not runner_is_executing:
            profile.status = "IDLE"
            self.profile_service.update_profile(profile)
            self.profile_status_updated.emit(profile_id, "IDLE")

        # Arm only after the request has passed profile/account validation.
        self.arm_profile(profile_id)

        # Decision 2A: Preserve existing AUTO items in queue; do not delete or alter next_run.
        # PriorityScheduler.schedule_script now safely handles MANUAL items with priority -1.

        # Enqueue manual one-off item with immediate due timestamp and high priority (-1)
        self.scheduler.schedule_script(
            profile_id=profile_id,
            account_id=account_id,
            script_id=script_id,
            priority_index=-1,
            due_timestamp=time.time(),
            source="MANUAL"
        )
        logger.info(
            "run_now: Enqueued manual run for profile='%s', account='%s', script='%s'",
            profile_id, account_id, script_id
        )

        # Safely handle BLOCKED profile
        if profile.status == "BLOCKED":
            reval_ok, reval_msg = self.revalidate_blocked_profile(profile_id)
            if not reval_ok:
                logger.error(
                    "run_now failed: Profile '%s' is BLOCKED and cannot be safely revalidated (%s).",
                    profile_id, reval_msg
                )
                return False
            profile = self.profile_service.get_profile(profile_id)
        elif profile.status == "ERROR":
            profile.status = "READY"
            self.profile_service.update_profile(profile)

        # If profile runner is not active, start it up to execute the manual item
        if not self.is_profile_running(profile_id):
            runner = ProfileRunner(
                profile_id=profile_id,
                profile_service=self.profile_service,
                script_service=self.script_service,
                scheduler=self.scheduler,
                device_adapter_factory=self.device_adapter_factory,
                telegram_service=self.telegram_service,
                wait_screen_ready_timeout_s=self.wait_screen_ready_timeout_s,
                engine=self,
                parent=self
            )
            runner.log_emitted.connect(self.engine_log)
            runner.resources_updated.connect(self.resources_updated)
            runner.status_changed.connect(self.profile_status_updated)
            runner.profile_blocked.connect(self.profile_blocked_alert)
            self._follow_activity(runner)
            self._runners[profile_id] = runner
            runner._is_starting_up = True
            runner.start()
        elif hasattr(runner, "wake"):
            # A persistent runner may be sleeping in the DISARMED branch.
            # Wake it immediately so the newly armed MANUAL item is dispatched.
            runner.wake()

        return True

    @synchronized
    def stop_profile(self, profile_id: str) -> bool:
        """Gracefully stop and disarm a profile while preserving pending schedules for resume."""
        self.disarm_profile(profile_id)
        self._stopping_profiles.add(profile_id)

        p = self.profile_service.get_profile(profile_id)
        if p and p.status != "BLOCKED":
            p.status = "STOPPING"
            self.profile_service.update_profile(p)
            self.profile_status_updated.emit(profile_id, "STOPPING")

        runner = self._runners.get(profile_id)
        stopped = True
        if runner:
            runner.request_stop()
            stopped = runner.wait(5000)
            if stopped:
                try:
                    runner.log_emitted.disconnect()
                    runner.status_changed.disconnect()
                    runner.profile_blocked.disconnect()
                except Exception:
                    pass
                self._runners.pop(profile_id, None)
            else:
                logger.warning("Runner for profile '%s' did not stop within 5000ms timeout.", profile_id)

        self._stopping_profiles.discard(profile_id)

        p = self.profile_service.get_profile(profile_id)
        if stopped:
            if p and p.status != "BLOCKED":
                p.status = "IDLE"
                self.profile_service.update_profile(p)
                self.profile_status_updated.emit(profile_id, "IDLE")
            return True
        else:
            if p and p.status != "BLOCKED":
                p.status = "STOP_FAILED"
                self.profile_service.update_profile(p)
                self.profile_status_updated.emit(profile_id, "STOP_FAILED")
            return False

    def revalidate_blocked_profile(self, profile_id: str) -> Tuple[bool, str]:
        """
        Self-healing revalidation for a BLOCKED profile.
        Safely inspects physical connection, game foreground state, and UI entry readiness.
        If healthy or safely dismissible, releases BLOCKED -> READY.
        Otherwise retains BLOCKED with updated audit reason.
        """
        profile = self.profile_service.get_profile(profile_id)
        if not profile:
            return (False, "PROFILE_NOT_FOUND")

        # 1. Device physically connected (is_connected)
        if not getattr(profile, "is_connected", False):
            reason = "Thiết bị không kết nối (OFFLINE)"
            set_profile_blocked_reason(profile_id, reason)
            return (False, "DEVICE_NOT_CONNECTED")

        # 2. No active runner on this profile/device
        if profile_id in self._stopping_profiles:
            return (False, "STOP_IN_PROGRESS")
        if self.is_profile_running(profile_id):
            return (False, "RUNNER_ALREADY_ACTIVE")
        if not self._device_available(profile):
            return (False, "DEVICE_BUSY")

        # 3. Obtain or create device adapter
        adapter = None
        if self.device_adapter_factory:
            try:
                adapter = self.device_adapter_factory(profile)
            except Exception as e:
                logger.warning("[Engine] Adapter factory failed during revalidation: %s", e)
        if adapter is None:
            try:
                from aoz_desktop.services.device_factory import DeviceAdapterFactory
                adapter = DeviceAdapterFactory.create_for_profile(profile)
            except Exception as e:
                logger.warning("[Engine] DeviceAdapterFactory failed during revalidation: %s", e)
        if adapter is None:
            reason = "Không tạo được device adapter"
            set_profile_blocked_reason(profile_id, reason)
            return (False, "NO_DEVICE_ADAPTER")

        # Connect adapter if needed
        if hasattr(adapter, "is_connected"):
            conn = adapter.is_connected if not callable(adapter.is_connected) else adapter.is_connected()
            if not conn and hasattr(adapter, "connect"):
                try:
                    res = adapter.connect()
                    if res is False:
                        reason = "Kết nối thiết bị thất bại"
                        set_profile_blocked_reason(profile_id, reason)
                        return (False, "ADAPTER_CONNECT_FAILED")
                except Exception as e:
                    reason = f"Lỗi kết nối thiết bị: {e}"
                    set_profile_blocked_reason(profile_id, reason)
                    return (False, f"ADAPTER_CONNECT_ERROR: {e}")

        # 4. Check app foreground / game running
        is_game_running = True
        if hasattr(adapter, "is_game_running"):
            try:
                is_game_running = adapter.is_game_running()
            except Exception:
                pass
        elif hasattr(adapter, "is_app_running"):
            try:
                is_game_running = any(adapter.is_app_running(pkg) for pkg in ("com.camelgames.aoz.vn", "com.camelgames.aoz"))
            except Exception:
                pass
        if not is_game_running:
            reason = "Game AOZ chưa chạy"
            set_profile_blocked_reason(profile_id, reason)
            return (False, "GAME_NOT_RUNNING")

        # 5. Check screen using EntryRecovery
        from entry_recovery import EntryRecovery, EntryState
        recovery = EntryRecovery(adapter=adapter, pattern_dir=_PATTERNS_DIR)
        is_clean, current_state = recovery.ensure_entry_state(
            target_state=EntryState.MAIN_CITY,
            max_attempts=1,
            allow_esc=False,
            navigation_context={"phase": "REVALIDATION_CHECK"}
        )
        if is_clean and current_state == EntryState.MAIN_CITY:
            clear_profile_blocked_reason(profile_id)
            profile.status = "READY"
            if hasattr(profile, "metadata") and isinstance(profile.metadata, dict):
                profile.metadata.pop("blocked_reason", None)
            self.profile_service.update_profile(profile)
            self.profile_status_updated.emit(profile_id, "READY")
            self.engine_log.emit("INFO", "RECOVERY", f"Profile '{profile.name}' revalidated: CLEAN_ENTRY_RESTORED at MAIN_CITY")
            return (True, "CLEAN_ENTRY_RESTORED")

        # 6. Screen is not at MAIN_CITY; check for tangible dismissal evidence
        sc = recovery.capture_screenshot()
        if sc is None:
            reason = "Không thể chụp màn hình thiết bị"
            set_profile_blocked_reason(profile_id, reason)
            return (False, "SCREENSHOT_FAILED")

        is_modal, modal_type = recovery.is_modal_container_confirmed(sc)
        has_close_x = (recovery.find_contextual_close_x(sc) is not None)
        has_overlay = recovery.has_overlay_evidence(sc)

        if is_modal or has_close_x or has_overlay:
            safe_ok, final_state, detail = recovery.safe_return_to_target(
                target_state=EntryState.MAIN_CITY,
                navigation_context={"phase": "REVALIDATION_RECOVERY", "has_overlay_evidence": True},
                max_steps=2
            )
            if safe_ok and final_state == EntryState.MAIN_CITY:
                clear_profile_blocked_reason(profile_id)
                profile.status = "READY"
                if hasattr(profile, "metadata") and isinstance(profile.metadata, dict):
                    profile.metadata.pop("blocked_reason", None)
                self.profile_service.update_profile(profile)
                self.profile_status_updated.emit(profile_id, "READY")
                self.engine_log.emit("INFO", "RECOVERY", f"Profile '{profile.name}' revalidated via safe return: {detail}")
                return (True, "CLEAN_ENTRY_RESTORED")
            else:
                failure_reason = f"Phục hồi an toàn thất bại ({detail})"
                set_profile_blocked_reason(profile_id, failure_reason)
                if hasattr(profile, "metadata") and isinstance(profile.metadata, dict):
                    profile.metadata["blocked_reason"] = failure_reason
                self.profile_service.update_profile(profile)
                self.profile_blocked_alert.emit(profile_id, failure_reason)
                return (False, detail)
        else:
            st_val = current_state.value if hasattr(current_state, "value") else str(current_state)
            failure_reason = f"Màn hình UNKNOWN không có bằng chứng đóng an toàn ({st_val})"
            set_profile_blocked_reason(profile_id, failure_reason)
            if hasattr(profile, "metadata") and isinstance(profile.metadata, dict):
                profile.metadata["blocked_reason"] = failure_reason
            self.profile_service.update_profile(profile)
            self.profile_blocked_alert.emit(profile_id, failure_reason)
            return (False, "NO_DISMISSAL_EVIDENCE")

    def toggle_profile_execution(self, profile_id: str, allow_run: bool) -> Tuple[bool, str, Dict[str, Any]]:
        """
        Unified Toggle: Cho phép chạy (ON) / Tạm khóa (OFF).
        - ON (allow_run=True): Enables profile (enabled=True), transitions BLOCKED -> IDLE,
          clears active blocked reason, disarms profile (no auto-dispatch), preserves audit logs.
        - OFF (allow_run=False): Disables profile (enabled=False), transitions to BLOCKED
          with reason 'Người dùng tạm khóa', safely stops active runner if running, disarms profile.
        Returns: (success, message, detail_dict)
        """
        profile = self.profile_service.get_profile(profile_id)
        if not profile:
            logger.error("[Engine] toggle_profile_execution failed: Profile '%s' not found.", profile_id)
            return (False, f"Không tìm thấy Profile '{profile_id}'", {})

        if allow_run:
            old_reason = get_profile_blocked_reason(profile_id) or (
                profile.metadata.get("blocked_reason") if hasattr(profile, "metadata") and isinstance(profile.metadata, dict) else "Chưa rõ"
            )
            logger.info("[Engine] Toggle ON (Cho phép chạy) for profile '%s'. Previous blocked reason: %s", profile.name, old_reason)
            self.engine_log.emit(
                "INFO", "MANUAL_UNLOCK",
                f"Profile '{profile.name}' được người dùng bật Cho phép chạy (Mở khóa). (Lý do trước: {old_reason})"
            )
            # Clear active blocked reason
            clear_profile_blocked_reason(profile_id)
            if hasattr(profile, "metadata") and isinstance(profile.metadata, dict):
                profile.metadata.pop("blocked_reason", None)

            # Ensure profile is enabled and in IDLE/READY state
            profile.enabled = True
            if profile.status == "BLOCKED" or profile.status == "STOP_FAILED":
                profile.status = "IDLE"

            # Strictly disarm profile (zero auto-dispatch)
            self.disarm_profile(profile_id)

            self.profile_service.update_profile(profile)
            self.profile_status_updated.emit(profile_id, profile.status)
            logger.info("[Engine] Profile '%s' toggled ON (enabled=True, status=%s).", profile.name, profile.status)
            return (True, f"Đã mở khóa và cho phép Profile '{profile.name}' chạy.", {
                "profile_id": profile_id,
                "enabled": True,
                "status": profile.status,
            })
        else:
            logger.info("[Engine] Toggle OFF (Tạm khóa) for profile '%s'.", profile.name)
            self.engine_log.emit(
                "INFO", "MANUAL_LOCK",
                f"Profile '{profile.name}' được người dùng Tạm khóa (Dừng cho phép chạy)."
            )
            # If running, safely stop runner
            if self.is_profile_running(profile_id):
                logger.info("[Engine] Stopping active runner for profile '%s' due to Toggle OFF.", profile.name)
                self.stop_profile(profile_id)

            # Disarm profile
            self.disarm_profile(profile_id)

            # Set blocked reason and status to BLOCKED, enabled to False
            reason = "Người dùng tạm khóa"
            set_profile_blocked_reason(profile_id, reason)
            if hasattr(profile, "metadata") and isinstance(profile.metadata, dict):
                profile.metadata["blocked_reason"] = reason

            profile.enabled = False
            self._mark_profile_blocked(profile, reason, error_code="MANUAL_LOCK")
            logger.info("[Engine] Profile '%s' toggled OFF (enabled=False, status=BLOCKED).", profile.name)
            return (True, f"Đã tạm khóa Profile '{profile.name}'.", {
                "profile_id": profile_id,
                "enabled": False,
                "status": "BLOCKED",
            })

    def manual_unlock_profile(self, profile_id: str) -> bool:
        """
        Manual state reset: Unlocks a BLOCKED profile to IDLE without requiring
        DeviceAdapter, screenshot, EntryRecovery, or auto-dispatching script.
        Preserves blocked reason history in audit log.
        Delegates to toggle_profile_execution(profile_id, True).
        """
        ok, _, _ = self.toggle_profile_execution(profile_id, True)
        return ok

    def start_all_ready(self, force_run: bool = True, device_type: Optional[str] = None):
        """
        Start all profiles in READY or IDLE state immediately (Manual Run Mode).
        Acts as manual run for all ready profiles, independent of future next_run.
        Arms eligible profiles and triggers immediate execution.
        """
        profiles = self.profile_service.list_profiles()
        target_type = (device_type.value if hasattr(device_type, "value") else str(device_type)).upper() if device_type is not None else None
        for p in profiles:
            if target_type is not None:
                p_raw = getattr(p, "device_type", "")
                p_type = (p_raw.value if hasattr(p_raw, "value") else str(p_raw)).upper()
                if p_type != target_type:
                    continue
            if p.id in self._stopping_profiles or self.is_profile_running(p.id):
                continue
            # No worker is alive here, so a run state is only a leftover.
            if p.status in ("READY", "IDLE") + self.RUN_STATES:
                accounts = self.profile_service.list_accounts_for_profile(p.id)
                if not accounts:
                    # Skip unconfigured profiles (e.g. phone profiles with no accounts)
                    continue
                self.arm_profile(p.id)
                self.start_profile(p.id, force_run=force_run)
            elif p.status == "BLOCKED":
                if force_run:
                    reval_ok, reval_msg = self.revalidate_blocked_profile(p.id)
                    if reval_ok:
                        accounts = self.profile_service.list_accounts_for_profile(p.id)
                        if accounts:
                            self.arm_profile(p.id)
                            self.start_profile(p.id, force_run=force_run)
                    else:
                        logger.warning(
                            "[Engine] start_all_ready: Profile '%s' is BLOCKED and revalidation failed (%s). Remaining BLOCKED.",
                            p.name, reval_msg
                        )
                else:
                    reason = get_profile_blocked_reason(p.id) or getattr(p, "blocked_reason", None) or (p.metadata.get("blocked_reason") if hasattr(p, "metadata") and isinstance(p.metadata, dict) else "Safety locked")
                    logger.warning(
                        "[Engine] start_all_ready: Profile '%s' is BLOCKED (%s). Skipped from automatic start. Use Scan/Recover to re-validate.",
                        p.name, reason
                    )

    def stop_all(self) -> bool:
        """Stop and disarm every profile, reporting whether all runners exited."""
        all_stopped = True
        self.disarm_all()
        for pid in list(self._runners.keys()):
            stopped = self.stop_profile(pid)
            if not stopped:
                all_stopped = False
        for p in self.profile_service.list_profiles():
            if p.id not in self._runners and p.status in ("RUNNING", "WAITING", "STOPPING"):
                p.status = "IDLE"
                self.profile_service.update_profile(p)
                self.profile_status_updated.emit(p.id, "IDLE")
        still_running = [
            pid for pid, runner in self._runners.items()
            if hasattr(runner, "isRunning") and runner.isRunning()
        ]
        if still_running:
            return False
        return all_stopped
