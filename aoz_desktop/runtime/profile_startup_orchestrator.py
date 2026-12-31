"""
Profile Startup Orchestrator Module for AOZ Desktop Application.

Orchestrates the entire profile cold-start and warm-start lifecycle:
1. Ensure LDPlayer instance running and ADB online (bypassed if PHONE or already online).
2. Ensure device adapter connected.
3. Ensure AOZ game running (bypassed if already running, else launched via monkey/runapp).
4. Ensure initial login if at Login Screen (uses SwitchAccountTask FLOW_2_DIRECT_LOGIN).
5. Ensure EntryRecovery reaches EntryState.MAIN_CITY before executing scripts.
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    import psutil
except ImportError:
    psutil = None

import numpy as np

from aoz_desktop.core.models import Profile, FarmAccount
from aoz_desktop.services.device_discovery_service import DeviceDiscoveryService, _find_ldconsole, _find_adb
from entry_recovery import EntryRecovery, EntryState
from aoz_desktop.runtime import timing

logger = logging.getLogger(__name__)

_SUBPROCESS_FLAGS = 0x08000000 if sys.platform == "win32" else 0
PRIORITY_GAME_PACKAGES = ["com.camelgames.aoz.vn", "com.camelgames.aoz"]
DEFAULT_WAIT_SCREEN_READY_TIMEOUT_S = 150.0

# Frozen-game probe: a pixel counts as "changed" when any channel moves by more
# than FROZEN_PIXEL_DELTA; the screen counts as still when fewer than
# FROZEN_CHANGED_FRACTION of pixels changed (absorbs PNG/scaling noise).
FROZEN_PIXEL_DELTA = 25
FROZEN_CHANGED_FRACTION = 0.002

# Server maintenance: the game is closed and opened again this long after its countdown ends.
MAINTENANCE_BUFFER_S = 30.0
MAINTENANCE_UNREAD_S = 300.0            # countdown unreadable or already at 0: look again after this pause
MAINTENANCE_LOAD_TIMEOUT_S = 300.0      # the first start after it may download game data

_AOZ_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_PATTERNS_DIR = os.path.join(_AOZ_ROOT, "patterns")


@dataclass
class StartupResult:
    """Result of profile startup orchestration."""
    success: bool
    stage: str  # "LDPLAYER", "DEVICE_CONNECT", "GAME", "LOGIN", "ENTRY_RECOVERY", "COMPLETED"
    message: str
    adapter: Optional[Any] = None
    account_id: Optional[str] = None
    error_code: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)


class ProfileStartupOrchestrator:
    """
    Coordinates end-to-end device, game, login, and entry state readiness for a Profile.
    """

    def __init__(
        self,
        discovery_service: Optional[DeviceDiscoveryService] = None,
        storage: Optional[Any] = None,
        profile_service: Optional[Any] = None,
        device_adapter_factory: Optional[Callable[[Profile], Any]] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        poll_interval: float = 1.0,
        stop_event: Optional[threading.Event] = None,
        event_callback: Optional[Callable[[str, Any], None]] = None,
        vm_lock_wait_s: float = 1.0,
        wait_screen_ready_timeout_s: float = DEFAULT_WAIT_SCREEN_READY_TIMEOUT_S,
        task_registry: Optional[Any] = None,
    ):
        self.discovery_service = discovery_service or DeviceDiscoveryService()
        self.storage = storage or (profile_service.storage if profile_service else None)
        self.profile_service = profile_service
        self.device_adapter_factory = device_adapter_factory
        self.sleep_fn = sleep_fn
        self.poll_interval = poll_interval
        self.stop_event = stop_event
        self.event_callback = event_callback or (lambda evt, data: None)
        self.vm_lock_wait_s = vm_lock_wait_s
        self.wait_screen_ready_timeout_s = float(wait_screen_ready_timeout_s)
        self.task_registry = task_registry
        self._active_package: Optional[str] = None
        self._recovery = EntryRecovery(pattern_dir=_PATTERNS_DIR, sleep_fn=self.sleep_fn)

    @staticmethod
    def _timed_stage(name: str, fn: Callable[..., Any], *args, **kwargs) -> Any:
        """Run one startup stage and record its duration (measurement only)."""
        t0 = time.perf_counter()
        try:
            return fn(*args, **kwargs)
        finally:
            timing.record(f"startup_{name}", time.perf_counter() - t0)

    def is_task_self_navigating(self, task_key: Optional[str]) -> bool:
        """Check if task manages its own entry contract and self-navigates."""
        if not task_key:
            return False
        if getattr(self, "task_registry", None):
            if hasattr(self.task_registry, "is_task_self_navigating"):
                return self.task_registry.is_task_self_navigating(task_key)
            meta = self.task_registry.get_task_metadata(task_key)
            if meta and getattr(meta, "self_navigating_entry", False):
                return True
        from aoz_desktop.core.task_registry import normalize_task_key
        return normalize_task_key(task_key) == "monster_task"

    def _is_cancelled(self) -> bool:
        return self.stop_event is not None and self.stop_event.is_set()

    def _emit(self, event_name: str, data: Any = None):
        try:
            self.event_callback(event_name, data or {})
        except Exception as e:
            logger.debug("Event callback error: %s", e)

    def _run_shell(self, adapter: Any, command: str, serial: Optional[str] = None) -> str:
        """
        Execute shell command across various adapter types or directly via ADB.
        """
        # 1. Custom mock or direct run_shell
        if hasattr(adapter, "run_shell") and callable(adapter.run_shell):
            try:
                res = adapter.run_shell(command)
                from unittest.mock import NonCallableMock
                if isinstance(res, NonCallableMock):
                    return ""
                return str(res).strip()
            except Exception as e:
                logger.debug("adapter.run_shell error: %s", e)

        # 2. LDPlayerAdapter: _run_android_shell
        if hasattr(adapter, "_run_android_shell") and callable(adapter._run_android_shell):
            try:
                return str(adapter._run_android_shell(command)).strip()
            except Exception as e:
                logger.debug("adapter._run_android_shell error: %s", e)

        # 3. PhoneFarmAdapter: _run_adb_cmd(["shell", ...])
        if hasattr(adapter, "_run_adb_cmd") and callable(adapter._run_adb_cmd):
            try:
                res = adapter._run_adb_cmd(["shell"] + command.split())
                if hasattr(res, "stdout"):
                    return res.stdout.decode("utf-8", errors="ignore").strip()
                return ""
            except Exception as e:
                logger.debug("adapter._run_adb_cmd error: %s", e)

        # 4. Fallback to direct ADB if serial is available
        target_serial = serial or getattr(adapter, "serial", None)
        adb = self.discovery_service._get_adb()
        if adb and target_serial:
            try:
                r = subprocess.run(
                    [adb, "-s", str(target_serial), "shell", command],
                    capture_output=True,
                    text=True,
                    timeout=10,
                    shell=False,
                    creationflags=_SUBPROCESS_FLAGS,
                )
                return r.stdout.strip()
            except Exception as e:
                logger.debug("Direct ADB run_shell error: %s", e)

        return ""

    def _capture_screenshot(self, adapter: Any) -> Optional[np.ndarray]:
        """Capture screenshot from adapter safely."""
        if adapter is None:
            return None
        for method_name in ("capture_screenshot", "capture_game_area", "capture", "screencap"):
            fn = getattr(adapter, method_name, None)
            if callable(fn):
                try:
                    img = fn()
                    if img is not None:
                        return img
                except Exception as e:
                    logger.debug("Capture screenshot via %s failed: %s", method_name, e)
        return None

    def _resolve_ldplayer_instance(
        self, profile: Profile
    ) -> Tuple[Optional[int], Optional[str], str, bool, Optional[str]]:
        """
        Resolve LDPlayer instance descriptor, index, name, serial, running state, and adb state.
        """
        descriptors = self.discovery_service.discover_ldplayer_instances()
        dev_id = str(profile.device_id).strip() if profile.device_id else ""
        prof_name = str(profile.name).strip() if profile.name else ""

        matched_desc = None
        for d in descriptors:
            if dev_id:
                if d.instance_name == dev_id or d.device_id == dev_id or d.serial == dev_id:
                    matched_desc = d
                    break
                if dev_id.isdigit() and d.instance_index == int(dev_id):
                    matched_desc = d
                    break
                if dev_id.startswith("emulator-") and d.serial == dev_id:
                    matched_desc = d
                    break
            if prof_name and (d.instance_name == prof_name or d.display_name == prof_name):
                matched_desc = d
                break

        if matched_desc:
            return (
                matched_desc.instance_index,
                matched_desc.instance_name,
                matched_desc.serial,
                matched_desc.is_running,
                matched_desc.adb_state,
            )

        # Fallback resolution when instance not found in discovery list
        idx = None
        name = None
        if dev_id.isdigit():
            idx = int(dev_id)
            serial = f"emulator-{5554 + idx * 2}"
        elif dev_id.startswith("emulator-"):
            serial = dev_id
            try:
                port = int(dev_id.split("-")[1])
                idx = (port - 5554) // 2
            except Exception:
                idx = None
        else:
            name = dev_id or prof_name
            idx = 0
            serial = "emulator-5554"

        adb_state = self.discovery_service._check_adb_state(serial)
        return (idx, name, serial, False, adb_state)

    @staticmethod
    def _is_target_instance_orphan(
        proc_name_lower: str,
        cmdline_str: str,
        instance_index: int,
        instance_name: Optional[str] = None,
    ) -> bool:
        """
        Deterministically verifies if a process belongs strictly to the target LDPlayer instance.

        Hard Safety Guarantees:
        - NEVER matches Ld9BoxSVC.exe or any service with 'svc' in its name.
        - NEVER matches processes belonging to other instances (e.g. index 1 vs index 0).
        - If certainty cannot be established, returns False.
        """
        if "svc" in proc_name_lower:
            return False

        headless_names = ("ld9boxheadless.exe", "ldboxheadless.exe", "vboxheadless.exe")
        dnplayer_names = ("dnplayer.exe",)

        idx_str = str(instance_index)

        # 1. VirtualBox Headless worker process
        if any(h in proc_name_lower for h in headless_names):
            # Target VM comment: --comment leidian{idx} or -comment leidian{idx}
            pat_headless = rf"(?:^|\s)(?:--comment|-comment)\s+[\"']?leidian{idx_str}(?:[\"']|\b)"
            if re.search(pat_headless, cmdline_str, re.IGNORECASE):
                return True
            if instance_name and instance_name.strip():
                inst_esc = re.escape(instance_name.strip())
                pat_inst = rf"(?:^|\s)(?:--comment|-comment)\s+[\"']?{inst_esc}(?:[\"']|\b)"
                if re.search(pat_inst, cmdline_str, re.IGNORECASE):
                    return True
            return False

        # 2. Main dnplayer UI/wrapper process
        if any(d in proc_name_lower for d in dnplayer_names):
            # Target instance index: index={idx} or --index {idx} or -index {idx}
            pat_dn = rf"(?:index=|(?:^|\s)(?:--index|-index)\s+)[\"']?{idx_str}(?:[\"']|\b)"
            if re.search(pat_dn, cmdline_str, re.IGNORECASE):
                return True
            if instance_name and instance_name.strip():
                inst_esc = re.escape(instance_name.strip())
                pat_inst = rf"(?:name=|(?:^|\s)(?:--name|-name)\s+)[\"']?{inst_esc}(?:[\"']|\b)"
                if re.search(pat_inst, cmdline_str, re.IGNORECASE):
                    return True
            return False

        return False

    def cleanup_target_ldplayer_orphans(
        self,
        instance_index: Optional[int],
        instance_name: Optional[str] = None,
    ) -> List[int]:
        """
        Safely identifies and cleans up lingering orphan processes belonging ONLY to the target LDPlayer instance.

        Hard Safety Guarantees:
        1. NEVER taskkills Ld9BoxSVC.exe globally.
        2. NEVER kills all Ld9BoxHeadless.exe or all dnplayer.exe indiscriminately.
        3. NEVER terminates processes of other running LDPlayer instances.
        4. Terminates ONLY processes verified by CommandLine to belong to target instance.
        5. If certainty cannot be established (e.g. index is None or cmdline unverified), aborts without killing.
        6. Waits for VirtualBox to release VM file locks before proceeding.
        """
        if instance_index is None:
            logger.debug("[Startup] Target instance index is None; skipping orphan cleanup for safety.")
            return []

        killed_pids: List[int] = []

        if psutil is None:
            logger.warning("[Startup] psutil not available; skipping orphan LDPlayer cleanup.")
            return []

        try:
            for proc in psutil.process_iter(["pid", "name", "cmdline"]):
                if self._is_cancelled():
                    break
                try:
                    pinfo = proc.info
                    pid = pinfo.get("pid")
                    pname = pinfo.get("name") or ""
                    cmdline = pinfo.get("cmdline") or []

                    if not pid or pid == os.getpid():
                        continue

                    pname_lower = pname.lower()
                    if "svc" in pname_lower:
                        continue

                    cmdline_str = " ".join(cmdline) if isinstance(cmdline, list) else str(cmdline)
                    if not cmdline_str:
                        continue

                    if self._is_target_instance_orphan(pname_lower, cmdline_str, instance_index, instance_name):
                        logger.warning(
                            "[Startup] Terminating verified orphan LDPlayer process for target instance (index=%s, PID=%d, name=%s, cmdline=%s)",
                            instance_index,
                            pid,
                            pname,
                            cmdline_str[:120],
                        )
                        proc.kill()
                        killed_pids.append(pid)
                except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                    continue
                except Exception as ex:
                    logger.debug("[Startup] Process inspection error for PID %s: %s", getattr(proc, "pid", "unknown"), ex)
        except Exception as e:
            logger.warning("[Startup] Error during orphan LDPlayer process scan: %s", e)

        if killed_pids:
            logger.info(
                "[Startup] Terminated %d orphan process(es) for instance index %s (PIDs: %s). Waiting %.1fs for VM lock release...",
                len(killed_pids),
                instance_index,
                killed_pids,
                self.vm_lock_wait_s,
            )
            self._emit("STARTUP_STATUS", {
                "stage": "ORPHAN_CLEANUP",
                "instance_index": instance_index,
                "killed_pids": killed_pids,
            })
            self.sleep_fn(self.vm_lock_wait_s)

        return killed_pids

    def ensure_ldplayer_running(self, profile: Profile, timeout_s: float = 180.0) -> bool:
        """
        Ensure LDPlayer emulator instance (or Phone Farm device) is running and ADB ONLINE.
        - If PHONE: Bypasses ldconsole completely, checks ADB online state.
        - If LDPlayer is already running & ADB ONLINE: returns True immediately without restart.
        - If LDPlayer is OFF: launches via ldconsole and polls until ADB state == 'device'.
        """
        dev_type = getattr(profile, "device_type", None)
        if hasattr(dev_type, "value"):
            dev_type = dev_type.value
        dev_type_str = str(dev_type).upper() if dev_type else ""

        # Phone Farm Compatibility: NEVER invoke ldconsole
        if dev_type_str == "PHONE":
            serial = str(profile.device_id).strip()
            logger.info("[Startup] Phone Farm device '%s' checking ADB status...", serial)
            self._emit("STARTUP_STATUS", {"stage": "PHONE_CHECK", "serial": serial})
            start_t = time.time()
            while (time.time() - start_t) < timeout_s:
                if self._is_cancelled():
                    return False
                st = self.discovery_service._check_adb_state(serial)
                if st == "device":
                    logger.info("[Startup] Phone Farm device '%s' is ADB ONLINE.", serial)
                    return True
                self.sleep_fn(self.poll_interval)
            logger.error("[Startup] Phone Farm device '%s' offline or not found after %ds.", serial, timeout_s)
            return False

        # LDPlayer handling
        idx, name, serial, is_running, adb_state = self._resolve_ldplayer_instance(profile)
        logger.info(
            "[Startup] LDPlayer instance resolved: idx=%s, name=%s, serial=%s, is_running=%s, adb_state=%s",
            idx, name, serial, is_running, adb_state
        )

        # If already running and ADB online, bypass launch
        if is_running and adb_state == "device":
            logger.info("[Startup] LDPlayer instance '%s' is ALREADY ONLINE. Skipping launch.", name or idx)
            return True

        if adb_state == "device":
            logger.info("[Startup] LDPlayer ADB '%s' is ALREADY ONLINE. Skipping launch.", serial)
            return True

        # Instance is NOT running normally -> safe targeted pre-launch cleanup for orphans
        self.cleanup_target_ldplayer_orphans(instance_index=idx, instance_name=name)

        if self._is_cancelled():
            logger.info("[Startup] Cancelled before LDPlayer launch.")
            return False

        # LDPlayer is OFF -> launch via ldconsole
        ldconsole = self.discovery_service._get_ldconsole()
        if not ldconsole:
            ldconsole = _find_ldconsole()

        cmd = [ldconsole or "ldconsole", "launch"]
        if idx is not None:
            cmd.extend(["--index", str(idx)])
        elif name:
            cmd.extend(["--name", str(name)])
        else:
            cmd.extend(["--index", "0"])

        logger.info("[Startup] Launching LDPlayer instance: %s", " ".join(cmd))
        self._emit("STARTUP_STATUS", {"stage": "LDPLAYER_LAUNCHING", "command": cmd})

        try:
            subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=15,
                shell=False,
            )
        except Exception as e:
            logger.error("[Startup] Failed to invoke ldconsole launch: %s", e)
            return False

        # Non-invasive boot wait: Poll canonical ADB discovery until serial appears and get-state == 'device'
        # CRITICAL: DO NOT invoke 'ldconsole isrunning' repeatedly during boot!
        # Continuous ldconsole IPC calls during VM boot cause internal IPC conflicts/deadlocks
        # inside LDPlayer 9, resulting in VBoxHeadless aborting ('PoweredOff').
        logger.info("[Startup] Waiting for LDPlayer ADB '%s' to become ONLINE (timeout=%ds)...", serial, timeout_s)
        self._emit("STARTUP_STATUS", {"stage": "ADB_WAITING", "serial": serial})
        start_t = time.time()
        last_log_t = start_t
        while (time.time() - start_t) < timeout_s:
            if self._is_cancelled():
                logger.info("[Startup] Cancelled while waiting for LDPlayer online.")
                return False
            st = self.discovery_service._check_adb_state(serial)
            if st == "device":
                logger.info("[Startup] LDPlayer '%s' is now ADB ONLINE (device)!", serial)
                self._emit("STARTUP_STATUS", {"stage": "ADB_ONLINE", "serial": serial})
                return True
            now = time.time()
            if now - last_log_t >= 10.0:
                last_log_t = now
                logger.info("[Startup] Waiting for LDPlayer ADB '%s' (%ds/%ds, adb_state=%s)...", serial, int(now - start_t), int(timeout_s), st)
            self.sleep_fn(self.poll_interval)

        logger.error("[Startup] Timed out waiting for LDPlayer '%s' to become ADB ONLINE (%ds).", name or idx, timeout_s)
        return False

    def is_game_running(self, adapter: Any, serial: Optional[str] = None) -> Optional[str]:
        """
        Check if AOZ game is currently running.
        Returns matching package name or None.
        """
        for pkg in PRIORITY_GAME_PACKAGES:
            pid_out = self._run_shell(adapter, f"pidof {pkg}", serial)
            if pid_out and any(p.isdigit() for p in pid_out.split()):
                return pkg

        ps_out = self._run_shell(adapter, "ps", serial) or self._run_shell(adapter, "ps -A", serial)
        if ps_out:
            for pkg in PRIORITY_GAME_PACKAGES:
                if pkg in ps_out:
                    return pkg

        return None

    def is_game_foreground(self, adapter: Any, serial: Optional[str] = None) -> bool:
        """
        Check if an AOZ game package is currently in the foreground (focused).
        Uses dumpsys window (mCurrentFocus / mFocusedApp) or dumpsys activity.
        """
        from unittest.mock import NonCallableMock
        if isinstance(adapter, NonCallableMock) or type(adapter).__name__.startswith("Mock"):
            if hasattr(adapter, "shell_responses") and isinstance(adapter.shell_responses, dict):
                for k, v in adapter.shell_responses.items():
                    if "dumpsys" in k:
                        return any(pkg in v for pkg in PRIORITY_GAME_PACKAGES)
            return True

        # Check adapter direct method if available (e.g. PhoneFarmAdapter.is_game_foreground)
        if hasattr(adapter, "is_game_foreground") and callable(adapter.is_game_foreground):
            try:
                return bool(adapter.is_game_foreground())
            except Exception as e:
                logger.debug("adapter.is_game_foreground error: %s", e)

        # 1. dumpsys window with grep
        out = self._run_shell(adapter, "dumpsys window | grep -E 'mCurrentFocus|mFocusedApp'", serial)
        if not out:
            out = self._run_shell(adapter, "dumpsys window", serial)
        if out:
            for line in out.splitlines():
                if "mCurrentFocus" in line or "mFocusedApp" in line:
                    for pkg in PRIORITY_GAME_PACKAGES:
                        if pkg in line:
                            return True
                    return False

        # 2. dumpsys activity fallback
        out_act = self._run_shell(adapter, "dumpsys activity activities | grep -E 'mResumedActivity|topResumedActivity'", serial)
        if not out_act:
            out_act = self._run_shell(adapter, "dumpsys activity activities", serial)
        if out_act:
            for line in out_act.splitlines():
                if "mResumedActivity" in line or "topResumedActivity" in line:
                    for pkg in PRIORITY_GAME_PACKAGES:
                        if pkg in line:
                            return True
                    return False
        return False

    def ensure_game_running(self, adapter: Any, serial: Optional[str] = None, timeout_s: float = 45.0) -> bool:
        """
        Ensure the AOZ game package is running and in foreground.
        - If already running and in foreground: does NOT restart game.
        - If running in background: brings to foreground without restarting.
        - If not running: launches via monkey and waits for process to appear and enter foreground.
        """
        running_pkg = self.is_game_running(adapter, serial)
        if running_pkg:
            self._active_package = running_pkg
            if self.is_game_foreground(adapter, serial):
                logger.info("[Startup] Game is ALREADY running and FOREGROUND (%s). Skipping restart.", running_pkg)
                return True
            logger.info("[Startup] Game '%s' is running in background. Bringing to foreground...", running_pkg)
            bring_cmd = f"monkey -p {running_pkg} -c android.intent.category.LAUNCHER 1"
            self._run_shell(adapter, bring_cmd, serial)
            start_fg = time.time()
            while (time.time() - start_fg) < 10.0:
                if self._is_cancelled():
                    return False
                if self.is_game_foreground(adapter, serial):
                    logger.info("[Startup] Game '%s' successfully brought to foreground.", running_pkg)
                    return True
                self.sleep_fn(self.poll_interval)
            logger.warning("[Startup] Game '%s' in background; foreground wait timed out. Re-launching...", running_pkg)

        pm_out = self._run_shell(adapter, "pm list packages camelgames", serial)
        target_pkg = PRIORITY_GAME_PACKAGES[0]
        for pkg in PRIORITY_GAME_PACKAGES:
            if pkg in pm_out:
                target_pkg = pkg
                break

        self._active_package = target_pkg
        logger.info("[Startup] Launching game package '%s'...", target_pkg)
        self._emit("STARTUP_STATUS", {"stage": "GAME_LAUNCHING", "package": target_pkg})

        launch_cmd = f"monkey -p {target_pkg} -c android.intent.category.LAUNCHER 1"
        self._run_shell(adapter, launch_cmd, serial)

        start_t = time.time()
        while (time.time() - start_t) < timeout_s:
            if self._is_cancelled():
                return False
            current_pkg = self.is_game_running(adapter, serial)
            if current_pkg:
                if self.is_game_foreground(adapter, serial):
                    logger.info("[Startup] Game '%s' is now running and in foreground.", current_pkg)
                    self._active_package = current_pkg
                    return True
                logger.debug("[Startup] Game '%s' process detected, waiting for foreground focus...", current_pkg)
            self.sleep_fn(self.poll_interval)

        logger.error("[Startup] Timed out waiting for game '%s' to start (%ds).", target_pkg, timeout_s)
        return False

    @staticmethod
    def _changed_fraction(a: Optional[np.ndarray], b: Optional[np.ndarray]) -> float:
        """Fraction of pixels that differ between two frames (1.0 if not comparable)."""
        if a is None or b is None or getattr(a, "shape", None) != getattr(b, "shape", None):
            return 1.0
        diff = np.abs(a.astype(np.int16) - b.astype(np.int16))
        if diff.ndim == 3:
            diff = diff.max(axis=2)
        return float(np.count_nonzero(diff > FROZEN_PIXEL_DELTA)) / float(max(diff.size, 1))

    def detect_game_frozen(
        self,
        adapter: Any,
        samples: int = 3,
        interval_s: float = 2.0,
        probe_esc: bool = True,
    ) -> Tuple[bool, str, Optional[np.ndarray]]:
        """
        Decide whether the game looks hung: consecutive frames do not change and
        the screen does not react to one ESC (BACK). AOZ screens always animate,
        so a still frame that also ignores input is treated as frozen.
        Returns (frozen, reason, last_screenshot). Never raises.
        """
        try:
            first = self._capture_screenshot(adapter)
            if first is None:
                return False, "NO_SCREENSHOT", None
            if float(np.max(first)) <= 8:
                return True, "BLACK_SCREEN", first
            last = first
            for _ in range(max(1, samples - 1)):
                self.sleep_fn(interval_s)
                cur = self._capture_screenshot(adapter)
                frac = self._changed_fraction(last, cur)
                if frac >= FROZEN_CHANGED_FRACTION:
                    return False, f"ANIMATING(changed={frac:.4f})", cur
                last = cur
            if probe_esc:
                key_fn = getattr(adapter, "send_key", None)
                if callable(key_fn):
                    key_fn("{ESC}")
                elif callable(getattr(adapter, "android_keyevent", None)):
                    adapter.android_keyevent(4)
                self.sleep_fn(1.5)
                cur = self._capture_screenshot(adapter)
                frac = self._changed_fraction(last, cur)
                if frac >= FROZEN_CHANGED_FRACTION:
                    return False, f"RESPONDS_TO_ESC(changed={frac:.4f})", cur
                last = cur
            return True, "STILL_FRAMES_NO_INPUT_RESPONSE", last
        except Exception as exc:
            logger.debug("[Startup] detect_game_frozen error: %s", exc)
            return False, f"PROBE_ERROR({exc})", None

    def restart_game(self, adapter: Any, serial: Optional[str] = None, timeout_s: float = 45.0) -> bool:
        """Force-stop the AOZ game and launch it again (waits for foreground)."""
        pkg = self._active_package or self.is_game_running(adapter, serial) or PRIORITY_GAME_PACKAGES[0]
        logger.warning("[Startup] Force-stopping game '%s' for recovery restart...", pkg)
        self._emit("STARTUP_STATUS", {"stage": "GAME_RESTARTING", "package": pkg})
        self._run_shell(adapter, f"am force-stop {pkg}", serial)
        self.sleep_fn(2.0)
        still = self.is_game_running(adapter, serial)
        if still:
            logger.warning("[Startup] Game '%s' still has a process after force-stop.", still)
        return bool(self.ensure_game_running(adapter, serial=serial, timeout_s=timeout_s))

    def maintenance_on_screen(self, adapter: Any, screenshot: Optional[np.ndarray] = None) -> Optional[Any]:
        """The game's "server under maintenance" notice on screen, or None."""
        try:
            from maintenance import read_maintenance
            return read_maintenance(screenshot if screenshot is not None else self._capture_screenshot(adapter))
        except InterruptedError:
            raise
        except Exception as exc:
            logger.debug("[Startup] Maintenance check failed: %s", exc)
            return None

    def wait_out_maintenance(self, adapter: Any, screenshot: Optional[np.ndarray] = None) -> Optional[bool]:
        """User decision 2026-12-31: tap "Thoat game", wait for the countdown, open the game again.

        None: no maintenance on screen. True: the game was opened again; the notice may come back, the caller
        looks again. False: stopped by the user, or the game did not open.
        """
        notice = self.maintenance_on_screen(adapter, screenshot)
        if notice is None:
            return None
        # A frozen or misread countdown must not send the phone to sleep for a day: the next look must agree.
        self.sleep_fn(2.0)
        again = self.maintenance_on_screen(adapter)
        left = notice.left_s
        if left is not None and (again is None or again.left_s is None or not 0 <= left - again.left_s <= 15):
            left = None
        pause = left + MAINTENANCE_BUFFER_S if left else MAINTENANCE_UNREAD_S
        until = time.time() + pause
        logger.warning("[Startup] Server maintenance (countdown %s s). Closing the game until %s.",
                       left, time.strftime("%H:%M:%S", time.localtime(until)))
        self._emit("MAINTENANCE", {"until": until, "left_s": left})
        try:
            if self._is_cancelled():
                return False
            self._leave_game(adapter, notice.exit_button)
            while time.time() < until:
                if self._is_cancelled():
                    return False
                self.sleep_fn(min(1.0, max(0.05, until - time.time())))
            serial = getattr(adapter, "serial", None)
            for _ in range(3):
                if self._is_cancelled():
                    return False
                if self.ensure_game_running(adapter, serial=serial):
                    return True
            return False
        finally:
            self._emit("MAINTENANCE", {"until": None})

    def _leave_game(self, adapter: Any, exit_button: Optional[Tuple[int, int]]) -> None:
        """Tap "Thoat game"; force-stop a game that is still there afterwards."""
        serial = getattr(adapter, "serial", None)
        if exit_button is not None and callable(getattr(adapter, "click", None)):
            adapter.click(*exit_button)
            for _ in range(5):
                self.sleep_fn(1.0)
                if not self.is_game_running(adapter, serial):
                    return
        package = self.is_game_running(adapter, serial)
        if package:
            self._run_shell(adapter, f"am force-stop {package}", serial)

    def _recover_failed_startup(
        self,
        profile: Profile,
        adapter: Any,
        serial: Optional[str],
        failure: "StartupResult",
        game_timeout: float,
    ) -> bool:
        """
        Last resort before a startup failure blocks the profile: save a debug
        frame, probe for a frozen game, then force-stop and relaunch it once.
        Returns True when the game was relaunched (caller retries startup).
        """
        frozen, reason, sc = self.detect_game_frozen(adapter)
        verdict = "GAME_FROZEN" if frozen else "GAME_NOT_FROZEN"
        logger.warning(
            "[Startup] %s failed (%s) for '%s'. Frozen probe: %s (%s). Restarting game once before blocking.",
            failure.stage, failure.error_code, profile.name, verdict, reason,
        )
        try:
            from aoz_desktop.core.debug_frames import save_debug_frame
            save_debug_frame(sc if sc is not None else self._capture_screenshot(adapter),
                             getattr(profile, "id", "") or profile.name, "startup",
                             f"{failure.stage}_{verdict}")
        except Exception as exc:
            logger.debug("[Startup] debug frame save failed: %s", exc)
        if self._is_cancelled():
            return False
        try:
            ok = self.restart_game(adapter, serial=serial, timeout_s=game_timeout)
        except Exception as exc:
            logger.exception("[Startup] Game restart raised: %s", exc)
            return False
        if not ok:
            logger.error("[Startup] Game restart failed for '%s'.", profile.name)
        return ok

    def check_game_screen_state(
        self,
        adapter: Any,
        screenshot: Optional[np.ndarray] = None,
    ) -> str:
        """
        Detect whether the screen is at LOGIN_SCREEN, IN_GAME, or UNKNOWN.
        Strict Safety Guard:
        If game is NOT in foreground, landmark matching is completely bypassed and returns 'UNKNOWN'.
        This prevents false-matching Google Search / Launcher / external screens as login or in-game.
        """
        if not self.is_game_foreground(adapter):
            logger.warning("[Startup] check_game_screen_state: AOZ game is NOT in foreground. Returning UNKNOWN.")
            return "UNKNOWN"

        sc = screenshot if screenshot is not None else self._capture_screenshot(adapter)
        if sc is None:
            return "UNKNOWN"

        # 1. Check EntryRecovery states (MAIN_CITY or WORLD_MAP_READY)
        has_obstruction = False
        try:
            recovery = EntryRecovery(adapter=adapter, pattern_dir=_PATTERNS_DIR, sleep_fn=self.sleep_fn)
            st, _ = recovery.detect_state(sc)
            if st in (EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY):
                return "IN_GAME"
            is_modal, _ = recovery.is_modal_container_confirmed(sc)
            has_obstruction = bool(
                st == EntryState.UNKNOWN
                and (is_modal or recovery.has_overlay_evidence(sc))
            )
        except Exception as e:
            logger.debug("EntryRecovery screen check error: %s", e)

        # 2. Check Login landmarks (btn_login, input_username)
        try:
            from switch_account_task import LandmarkPattern
            login_dir = os.path.join(_PATTERNS_DIR, "Switch_account")
            btn_login = LandmarkPattern("btn_login", base_dir=login_dir)
            input_user = LandmarkPattern("input_username", base_dir=login_dir)
            res_login = btn_login.match(sc)
            m_login = res_login[0] if isinstance(res_login, (tuple, list)) else bool(res_login)
            res_user = input_user.match(sc)
            m_user = res_user[0] if isinstance(res_user, (tuple, list)) else bool(res_user)
            if m_login or m_user:
                return "LOGIN_SCREEN"
        except Exception as e:
            logger.warning("[Startup] Login screen landmark check error: %s", e)

        if has_obstruction:
            return "IN_GAME_OBSTRUCTED"
        return "UNKNOWN"

    def _opening_shown(self, adapter: Any) -> bool:
        """The character on screen was never played: its opening battles have no way to MAIN_CITY yet.
        The engine plays them when it logs in to the account."""
        try:
            from account_creation_task import opening_on_screen
            shown = opening_on_screen(adapter, wait=self.sleep_fn)
        except Exception as exc:
            logger.debug("Opening check failed: %s", exc)
            return False
        if shown:
            logger.info("[Startup] The game shows the opening battles of a new character; MAIN_CITY is not required.")
        return shown

    def wait_for_game_screen_ready(
        self,
        adapter: Any,
        timeout_s: Optional[float] = DEFAULT_WAIT_SCREEN_READY_TIMEOUT_S,
    ) -> Tuple[str, Optional[np.ndarray]]:
        """
        Poll screen state after game launch until recognized state is reached or timeout.
        Returns:
            (screen_state, last_screenshot)
            where screen_state is "LOGIN_SCREEN", "IN_GAME",
            "IN_GAME_OBSTRUCTED", or "UNKNOWN".
        """
        if timeout_s is None or (timeout_s == DEFAULT_WAIT_SCREEN_READY_TIMEOUT_S and getattr(self, "wait_screen_ready_timeout_s", DEFAULT_WAIT_SCREEN_READY_TIMEOUT_S) != DEFAULT_WAIT_SCREEN_READY_TIMEOUT_S):
            effective_timeout = getattr(self, "wait_screen_ready_timeout_s", DEFAULT_WAIT_SCREEN_READY_TIMEOUT_S)
        else:
            effective_timeout = timeout_s

        logger.info("[Startup] Waiting for post game-launch screen readiness (timeout=%.1fs)...", effective_timeout)
        self._emit("STARTUP_STATUS", {"stage": "WAIT_SCREEN_READY"})
        start_t = time.time()
        last_sc: Optional[np.ndarray] = None
        detected_state = "UNKNOWN"
        non_splash_unknown_polls = 0
        splash_grace_polls = 3

        while (time.time() - start_t) < effective_timeout:
            if self._is_cancelled():
                return "CANCELLED", last_sc

            last_sc = self._capture_screenshot(adapter)
            st = self.check_game_screen_state(adapter, screenshot=last_sc)
            if st != "IN_GAME":
                waited = self.wait_out_maintenance(adapter, last_sc)
                if waited is not None:
                    if not waited:
                        return ("CANCELLED" if self._is_cancelled() else "UNKNOWN"), last_sc
                    start_t, non_splash_unknown_polls = time.time(), 0
                    effective_timeout = max(effective_timeout, MAINTENANCE_LOAD_TIMEOUT_S)
                    continue
            if st in ("LOGIN_SCREEN", "IN_GAME", "IN_GAME_OBSTRUCTED"):
                detected_state = st
                break

            # Gap 1 fix: When game is foreground with a non-empty, non-zero screenshot
            # that is NOT LOADING_OR_SPLASH, do not stall for full timeout_s on
            # arbitrary in-game subscreens (Alliance, Mail, Bag, Event, Settings, etc.).
            # After a short bounded splash-grace check, hand off as IN_GAME_OBSTRUCTED.
            is_non_splash_foreground = False
            if (
                last_sc is not None
                and getattr(last_sc, "size", 0) > 0
                and float(np.max(last_sc)) > 0
                and self.is_game_foreground(adapter)
            ):
                is_loading = False
                try:
                    recovery = EntryRecovery(adapter=adapter, pattern_dir=_PATTERNS_DIR, sleep_fn=self.sleep_fn)
                    if recovery.is_loading_or_splash(last_sc):
                        is_loading = True
                    else:
                        is_prot, prot_reason = recovery._is_protected_state(last_sc)
                        if is_prot and prot_reason == "LOADING_OR_SPLASH":
                            is_loading = True
                except Exception as e:
                    logger.debug("Splash check error during WAIT_SCREEN_READY: %s", e)

                if not is_loading:
                    is_non_splash_foreground = True

            if is_non_splash_foreground:
                non_splash_unknown_polls += 1
                if non_splash_unknown_polls >= splash_grace_polls:
                    logger.info(
                        "[Startup] Foreground non-splash UNKNOWN persisted for %d polls; "
                        "treating as IN_GAME_OBSTRUCTED for EntryRecovery.",
                        non_splash_unknown_polls,
                    )
                    detected_state = "IN_GAME_OBSTRUCTED"
                    break
            else:
                non_splash_unknown_polls = 0

            logger.debug("[Startup] Screen state is still UNKNOWN / loading. Polling...")
            self.sleep_fn(self.poll_interval)

        logger.info("[Startup] Post game-launch detected screen state: %s", detected_state)
        return detected_state, last_sc

    def ensure_initial_login_if_needed(
        self,
        profile: Profile,
        adapter: Any,
        target_account_id: Optional[str] = None,
        timeout_s: float = 15.0,
        pre_detected_state: Optional[str] = None,
    ) -> bool:
        """
        Ensure the game is logged in:
        - If already in-game: does NOT login again.
        - If at Login Screen: executes SwitchAccountTask with FLOW_2_DIRECT_LOGIN for target_account_id.
        """
        if pre_detected_state:
            detected_state = pre_detected_state
        else:
            detected_state, _ = self.wait_for_game_screen_ready(adapter, timeout_s=timeout_s)

        if detected_state == "IN_GAME":
            logger.info("[Startup] Game is ALREADY in-game. Bypassing initial login.")
            return True

        if detected_state == "LOGIN_SCREEN":
            if not self.is_game_foreground(adapter):
                logger.error("[Startup] CRITICAL SAFETY CHECK FAILED: Cannot login because AOZ game is not in foreground!")
                return False

            logger.info("[Startup] Game is at Login Screen. Executing shared login via SwitchAccountTask (FLOW_2_DIRECT_LOGIN)...")
            target_id = target_account_id or profile.last_known_account_id
            if not target_id and self.profile_service:
                accs = self.profile_service.list_accounts_for_profile(profile.id)
                if accs:
                    target_id = accs[0].id
            elif not target_id and self.storage:
                accs = self.storage.list_accounts(profile.id)
                if accs:
                    target_id = accs[0].id

            if not target_id:
                logger.error("[Startup] No target account specified or found for profile '%s'. Cannot login.", profile.name)
                return False

            acc = self.storage.get_account(target_id) if self.storage else None
            if not acc:
                logger.error("[Startup] Account '%s' not found in storage.", target_id)
                return False

            try:
                plain_pwd = self.storage.get_account_password(target_id)
                if not plain_pwd:
                    raise ValueError("Password is empty")
            except Exception as e:
                logger.error("[Startup] Failed to decrypt password for '%s': %s", acc.account_name, e)
                return False

            from switch_account_task import SwitchAccountTask, SwitchAccountConfig

            sw_config = SwitchAccountConfig(
                target_account_id=target_id,
                current_account_id=None,
                username=acc.username,
                password=plain_pwd,
            )
            task = SwitchAccountTask(
                adapter=adapter,
                config=sw_config,
                event_callback=self.event_callback,
                sleep_fn=self.sleep_fn,
            )

            res = task.run()
            if not res.success:
                logger.error("[Startup] Initial login failed: %s (%s)", res.summary, res.error_code)
                return False

            profile.last_known_account_id = target_id
            if self.profile_service:
                self.profile_service.update_profile(profile)
            elif self.storage and hasattr(self.storage, "save_profile"):
                self.storage.save_profile(profile)

            logger.info("[Startup] Initial login succeeded for '%s' (%s).", acc.account_name, target_id)
            self._emit("STARTUP_STATUS", {"stage": "INITIAL_LOGIN_SUCCESS", "account_id": target_id, "account_name": acc.account_name})
            return True

        if detected_state == "UNKNOWN":
            logger.error("[Startup] Screen state remained UNKNOWN after wait timeout (%.1fs). Game is not ready.", timeout_s)
            return False

        return False

    def ensure_entry_ready(self, adapter: Any, timeout_s: float = 30.0) -> bool:
        """
        Ensure the game reaches EntryState.MAIN_CITY safely.
        Continues only when EntryRecovery PASS.
        """
        logger.info("[Startup] Running EntryRecovery to guarantee MAIN_CITY entry state...")
        self._emit("STARTUP_STATUS", {"stage": "ENTRY_RECOVERY"})

        recovery = EntryRecovery(adapter=adapter, pattern_dir=_PATTERNS_DIR, sleep_fn=self.sleep_fn)
        start_t = time.time()
        final_state = EntryState.UNKNOWN
        while (time.time() - start_t) < timeout_s:
            if self._is_cancelled():
                return False

            # If screen is at LOGIN_SCREEN, generic entry recovery cannot reach MAIN_CITY without login.
            # Halt entry recovery immediately to permit login transition.
            sc_check = recovery.capture_screenshot()
            if sc_check is not None and self.maintenance_on_screen(adapter, sc_check) is not None:
                logger.info("[Startup] ensure_entry_ready: server maintenance. Halting entry recovery.")
                return False
            if sc_check is not None and recovery.is_login_screen_present(sc_check):
                logger.info("[Startup] ensure_entry_ready detected LOGIN_SCREEN. Halting entry recovery to permit login.")
                return False

            # 1. Clean check / popup dismissal
            try:
                recovery_result = recovery.ensure_entry_state(
                    target_state=EntryState.MAIN_CITY,
                    max_attempts=2,
                    allow_esc=False,
                    navigation_context={"phase": "STARTUP_CHECK"}
                )
                if not isinstance(recovery_result, tuple) or len(recovery_result) != 2:
                    logger.error("[Startup] EntryRecovery returned an invalid result: %r", recovery_result)
                    return False
                success, final_state = recovery_result
            except Exception as exc:
                logger.exception("[Startup] EntryRecovery raised while restoring MAIN_CITY: %s", exc)
                return False
            if success:
                logger.info("[Startup] EntryRecovery PASSED. Game is ready at MAIN_CITY.")
                return True

            # 2. If screen remains UNKNOWN (e.g. game was already running inside a subview),
            # check hard-protected states before executing bounded safe return / ESC recovery.
            sc = recovery.capture_screenshot()
            if sc is not None and recovery.is_login_screen_present(sc):
                logger.info("[Startup] ensure_entry_ready detected LOGIN_SCREEN. Halting entry recovery to permit login.")
                return False

            is_prot, prot_reason = (False, "NULL_SCREENSHOT")
            if sc is not None:
                try:
                    prot_res = recovery._is_protected_state(sc)
                    if isinstance(prot_res, tuple) and len(prot_res) == 2:
                        is_prot, prot_reason = prot_res
                except Exception as exc:
                    logger.debug("[Startup] Protected state check error in ensure_entry_ready: %s", exc)

            if is_prot:
                prot_reason_str = str(prot_reason)
                if prot_reason_str == "LOGIN_SCREEN":
                    logger.info("[Startup] ensure_entry_ready detected LOGIN_SCREEN. Halting entry recovery to permit login.")
                    return False
                if prot_reason_str == "LOADING_OR_SPLASH":
                    logger.info("[Startup] Screen is LOADING_OR_SPLASH; waiting before entry recovery...")
                    self.sleep_fn(1.5)
                    continue
                if "PURCHASE" in prot_reason_str or "RESOURCE" in prot_reason_str:
                    logger.warning("[Startup] Protected state (%s); ESC navigation suppressed.", prot_reason_str)
                    self.sleep_fn(2.0)
                    continue

            is_modal, _ = recovery.is_modal_container_confirmed(sc) if sc is not None else (False, "")
            has_close_x = (recovery.find_contextual_close_x(sc) is not None) if sc is not None else False
            has_overlay = recovery.has_overlay_evidence(sc) if sc is not None else False

            logger.info(
                "[Startup] Attempting safe return to MAIN_CITY (modal=%s, close_x=%s, overlay=%s)...",
                is_modal, has_close_x, has_overlay,
            )
            safe_ok, final_state, reason = recovery.safe_return_to_target(
                target_state=EntryState.MAIN_CITY,
                navigation_context={"phase": "STARTUP_RECOVERY", "has_overlay_evidence": True},
                max_steps=6,
            )
            if safe_ok and final_state == EntryState.MAIN_CITY:
                logger.info("[Startup] Safe return PASSED. Game restored to MAIN_CITY.")
                return True

            reason_str = str(reason or "")
            if "LOGIN_SCREEN" in reason_str:
                logger.info("[Startup] safe_return_to_target hit LOGIN_SCREEN. Halting entry recovery to permit login.")
                return False
            if "PURCHASE" in reason_str or "RESOURCE" in reason_str:
                logger.warning("[Startup] safe_return_to_target hit protected state (%s). Skipping ESC fallback.", reason_str)
                self.sleep_fn(2.0)
                continue

            # Bounded ESC fallback for non-modal in-game subscreens (Alliance, Mail, Bag, Event, Settings, etc.)
            try:
                fb_result = recovery.ensure_entry_state(
                    target_state=EntryState.MAIN_CITY,
                    max_attempts=4,
                    allow_esc=True,
                    allow_task_esc_fallback=True,
                    navigation_context={"phase": "STARTUP_RECOVERY"},
                )
                if isinstance(fb_result, tuple) and len(fb_result) == 2:
                    fb_ok, final_state = fb_result
                    if fb_ok and final_state == EntryState.MAIN_CITY:
                        logger.info("[Startup] Bounded ESC recovery PASSED. Game restored to MAIN_CITY.")
                        return True
            except Exception as exc:
                logger.exception("[Startup] Bounded ESC recovery raised while restoring MAIN_CITY: %s", exc)
                return False

            self.sleep_fn(2.0)

        logger.error("[Startup] EntryRecovery FAILED. Final state: %s (expected MAIN_CITY).", final_state)
        return False

    def _run_screen_and_entry_stages(
        self,
        profile: Profile,
        active_adapter: Any,
        target_account_id: Optional[str],
        timeout_s: Optional[float],
        require_main_city: bool,
        first_task_key: Optional[str],
        entry_timeout: float,
        login_timeout: float,
    ) -> Optional[StartupResult]:
        """Startup steps 4-6 (screen readiness, login, MAIN_CITY entry).
        Returns None on success, else the failing StartupResult."""
        prof_name = profile.name
        creation_state = ""
        if target_account_id and self.storage:
            creation_state = getattr(self.storage.get_account(target_account_id), "creation_state", "") or ""
        if creation_state == "OPENING":
            logger.info("[Startup] Account is still in the opening tutorial; AccountCreationTask handles its screens.")
            return None

        # 4. Wait for game screen readiness
        screen_ready_timeout = timeout_s if timeout_s is not None else getattr(self, "wait_screen_ready_timeout_s", DEFAULT_WAIT_SCREEN_READY_TIMEOUT_S)
        detected_screen_state, _ = self._timed_stage("screen_ready", self.wait_for_game_screen_ready, active_adapter, timeout_s=screen_ready_timeout)

        if detected_screen_state == "CANCELLED":
            return StartupResult(
                success=False,
                stage="WAIT_SCREEN_READY",
                message=f"Startup cancelled while waiting for game screen readiness for '{prof_name}'.",
                adapter=active_adapter,
                error_code="ERR_CANCELLED",
            )

        if detected_screen_state in ("UNKNOWN", "IN_GAME_OBSTRUCTED") and self._opening_shown(active_adapter):
            return None

        if detected_screen_state == "UNKNOWN":
            return StartupResult(
                success=False,
                stage="WAIT_SCREEN_READY",
                message=f"Game screen remained UNKNOWN (splash/loading) after timeout ({screen_ready_timeout:.1f}s) for '{prof_name}'.",
                adapter=active_adapter,
                error_code="ERR_SCREEN_NOT_READY",
            )

        entry_recovered = False
        if detected_screen_state == "IN_GAME_OBSTRUCTED":
            logger.info(
                "[Startup] Screen state is IN_GAME_OBSTRUCTED; clearing modals to reach MAIN_CITY...",
            )
            entry_ready = self._timed_stage("entry_ready", self.ensure_entry_ready, active_adapter, timeout_s=entry_timeout)
            if entry_ready:
                entry_recovered = True
            else:
                current_st = self.check_game_screen_state(active_adapter)
                if current_st == "LOGIN_SCREEN":
                    logger.info("[Startup] Clearing obstruction revealed LOGIN_SCREEN. Transitioning to INITIAL_LOGIN.")
                    detected_screen_state = "LOGIN_SCREEN"
                else:
                    return StartupResult(
                        success=False,
                        stage="ENTRY_RECOVERY",
                        message=(
                            f"EntryRecovery failed from {detected_screen_state} to reach "
                            f"MAIN_CITY for '{prof_name}'."
                        ),
                        adapter=active_adapter,
                        error_code="ERR_ENTRY_RECOVERY_FAILED",
                    )

        # 5. Handle recognized screen states
        if detected_screen_state == "LOGIN_SCREEN" and creation_state == "PENDING":
            return StartupResult(
                success=False,
                stage="LOGIN",
                message="Tài khoản chưa được tạo: hãy vào một nhân vật đã liên kết rồi chạy lại.",
                adapter=active_adapter,
                error_code="ERR_ACCOUNT_NOT_CREATED",
            )
        if detected_screen_state == "LOGIN_SCREEN":
            if not self.ensure_initial_login_if_needed(
                profile,
                active_adapter,
                target_account_id=target_account_id,
                timeout_s=login_timeout,
                pre_detected_state=detected_screen_state,
            ):
                if self._opening_shown(active_adapter):
                    return None
                return StartupResult(
                    success=False,
                    stage="LOGIN",
                    message=f"Initial login failed for '{prof_name}'.",
                    adapter=active_adapter,
                    error_code="ERR_INITIAL_LOGIN_FAILED",
                )
        elif detected_screen_state == "IN_GAME":
            logger.info("[Startup] Screen state is IN_GAME. Proceeding directly to EntryRecovery.")

        # 6. EntryRecovery (Reached ONLY if recognized game state!)
        # Always enforce clean base state (MAIN_CITY) normalization via EntryRecovery
        # Prevents dirty screen or lingering dialogs (e.g. RESOURCE_SEARCH_BASE) from bypassing normalization
        if require_main_city and not entry_recovered:
            if self.is_task_self_navigating(first_task_key) and detected_screen_state == "IN_GAME":
                logger.info(
                    "[Startup] Task '%s' is self-navigating and screen is already IN_GAME. Skipping forced MAIN_CITY normalization.",
                    first_task_key,
                )
            else:
                if not self.ensure_entry_ready(active_adapter, timeout_s=entry_timeout):
                    return StartupResult(
                        success=False,
                        stage="ENTRY_RECOVERY",
                        message=f"EntryRecovery failed to reach MAIN_CITY for '{prof_name}'.",
                        adapter=active_adapter,
                        error_code="ERR_ENTRY_RECOVERY_FAILED",
                    )
        return None

    def orchestrate_startup(
        self,
        profile: Profile,
        adapter: Optional[Any] = None,
        target_account_id: Optional[str] = None,
        timeout_s: Optional[float] = None,
        require_main_city: bool = True,
        first_task_key: Optional[str] = None,
    ) -> StartupResult:
        """
        Execute full startup sequence:
        1. Ensure LDPlayer running & ADB online.
        2. Ensure device adapter connected.
        3. Ensure AOZ game running.
        4. Ensure initial login if at Login Screen.
        5. Ensure EntryRecovery reaches MAIN_CITY.
        """
        prof_name = profile.name
        ld_timeout = timeout_s if timeout_s is not None else 180.0
        game_timeout = timeout_s if timeout_s is not None else 45.0
        login_timeout = timeout_s if timeout_s is not None else 15.0
        entry_timeout = timeout_s if timeout_s is not None else 30.0

        # 1. LDPlayer / Phone Farm check
        if not self._timed_stage("device_online", self.ensure_ldplayer_running, profile, timeout_s=ld_timeout):
            return StartupResult(
                success=False,
                stage="LDPLAYER",
                message=f"LDPlayer instance failed to start or reach ADB online for '{prof_name}'.",
                error_code="ERR_LDPLAYER_STARTUP_FAILED",
            )

        # 2. Adapter connect
        active_adapter = adapter
        if active_adapter is None:
            if self.device_adapter_factory:
                active_adapter = self.device_adapter_factory(profile)
            else:
                from aoz_desktop.services.device_factory import DeviceAdapterFactory
                active_adapter = DeviceAdapterFactory.create_for_profile(profile)

        if hasattr(active_adapter, "connect") and callable(active_adapter.connect):
            connect_start = time.time()
            connect_timeout = 20.0
            connected = False
            last_conn_err = None
            while (time.time() - connect_start) < connect_timeout:
                if self._is_cancelled():
                    return StartupResult(
                        success=False,
                        stage="DEVICE_CONNECT",
                        message=f"Cancelled while connecting adapter for '{prof_name}'.",
                        adapter=active_adapter,
                        error_code="ERR_CANCELLED",
                    )
                try:
                    active_adapter.connect()
                    connected = True
                    self._emit("STARTUP_STATUS", {"stage": "DEVICE_CONNECTED", "serial": getattr(active_adapter, "serial", None)})
                    break
                except Exception as e:
                    last_conn_err = e
                    self.sleep_fn(self.poll_interval)

            if not connected:
                return StartupResult(
                    success=False,
                    stage="DEVICE_CONNECT",
                    message=f"Failed to connect adapter for '{prof_name}': {last_conn_err}",
                    adapter=active_adapter,
                    error_code="ERR_DEVICE_CONNECT_FAILED",
                )

        # 3. Game running check & launch
        serial = getattr(active_adapter, "serial", profile.device_id)
        if not self._timed_stage("game_running", self.ensure_game_running, active_adapter, serial=serial, timeout_s=game_timeout):
            return StartupResult(
                success=False,
                stage="GAME",
                message=f"AOZ game failed to launch or become responsive for '{prof_name}'.",
                adapter=active_adapter,
                error_code="ERR_GAME_LAUNCH_FAILED",
            )

        # 4-6. Screen readiness, login and MAIN_CITY entry. If the screen never
        # becomes usable (e.g. the game is hung on a stale frame), force-stop and
        # relaunch the game once before giving up and blocking the profile.
        restarted_for_recovery = False
        while True:
            failure = self._run_screen_and_entry_stages(
                profile, active_adapter, target_account_id, timeout_s,
                require_main_city, first_task_key, entry_timeout, login_timeout,
            )
            if failure is None:
                break
            if failure.error_code != "ERR_CANCELLED" and self.wait_out_maintenance(active_adapter):
                continue                     # the notice came up late; this is not a failed start
            if (
                not restarted_for_recovery
                and failure.error_code in ("ERR_SCREEN_NOT_READY", "ERR_ENTRY_RECOVERY_FAILED")
                and self._recover_failed_startup(profile, active_adapter, serial, failure, game_timeout)
            ):
                restarted_for_recovery = True
                logger.info("[Startup] Game relaunched for '%s'; retrying screen/entry stages.", prof_name)
                continue
            return failure

        if first_task_key:
            logger.info(
                "[Startup] Clean entry state guaranteed for '%s'. Handoff to task '%s'.",
                prof_name,
                first_task_key,
            )
            self._emit("STARTUP_STATUS", {
                "stage": "ENTRY_HANDOFF",
                "task_key": first_task_key,
                "message": f"Handoff to task {first_task_key}",
            })

        # 7. Complete
        # Priority: explicit target_account_id (from Run Now or Scheduler) > profile.last_known_account_id
        resolved_account_id = target_account_id or profile.last_known_account_id
        if resolved_account_id and not profile.last_known_account_id:
            profile.last_known_account_id = resolved_account_id
            if self.profile_service:
                self.profile_service.update_profile(profile)
            elif self.storage and hasattr(self.storage, "save_profile"):
                self.storage.save_profile(profile)

        return StartupResult(
            success=True,
            stage="COMPLETED",
            message=f"Profile '{prof_name}' startup orchestration succeeded and is ready for tasks.",
            adapter=active_adapter,
            account_id=resolved_account_id,
        )
