"""
AOZ WebEngine Bridge Layer

Provides bidirectional Python <-> JavaScript communication via QWebChannel.
Exposes ProfileBridge, ScriptBridge, TaskBridge, ExecutionBridge, and DeviceBridge.
"""
from __future__ import annotations

import json
import logging
import base64
import threading
import time
import math
import re
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    from PySide6.QtCore import QObject, Signal, Slot, QThread
except ImportError:
    try:
        from PyQt6.QtCore import QObject, pyqtSignal as Signal, pyqtSlot as Slot, QThread
    except ImportError:
        # Fallback dummy QObject for offline testing without Qt installed
        class QObject:
            def __init__(self, *args, **kwargs):
                pass
        def Slot(*args, **kwargs):
            def decorator(f):
                return f
            return decorator
        class Signal:
            def __init__(self, *args, **kwargs):
                pass
            def emit(self, *args, **kwargs):
                pass
            def connect(self, *args, **kwargs):
                pass
        class QThread(QObject):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, **kwargs)
            def start(self):
                if hasattr(self, 'run'):
                    t = threading.Thread(target=self.run, daemon=True)
                    t.start()

from aoz_desktop.core.models import Profile, FarmAccount, SavedScript, ScriptTaskItem
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.services.script_service import ScriptService
from aoz_desktop.runtime.scheduler import PriorityScheduler
from aoz_desktop.core.task_registry import TaskRegistry
import wifi_devices
from aoz_desktop.services.device_discovery_service import DeviceDiscoveryService
from aoz_desktop.services.device_factory import DeviceAdapterFactory
from aoz_desktop.bridge.device_viewer import DeviceViewer
from aoz_desktop.bridge import account_bulk
from aoz_desktop.bridge.wall_data import CityMap, LookSettings, ScreenThumbs, app_version
from aoz_desktop.core.logger import export_logs_archive
from aoz_desktop.services.journal import LOG_DIR, Journal
from aoz_desktop.services.journal_text import reason_text
from aoz_desktop.services.phone_network import PhoneNetwork

logger = logging.getLogger(__name__)


class CloneWorkerThread(QThread):
    """
    Asynchronous worker thread for cloning LDPlayer instances.
    Emits signals through Qt's event loop to guarantee safe QWebChannel delivery.
    """
    progress = Signal(int, str)
    finished = Signal(str)

    def __init__(
        self,
        profile_service: ProfileService,
        discovery_service: DeviceDiscoveryService,
        profile: Profile,
        new_name: str,
        parent: Optional[QObject] = None,
    ):
        super().__init__(parent)
        self.profile_service = profile_service
        self.discovery_service = discovery_service
        self.profile = profile
        self.new_name = new_name

    def run(self):
        try:
            self.progress.emit(15, f"Bắt đầu sao chép máy ảo '{self.new_name}'...")

            # 1. Resolve real instance_name or index from DeviceDiscoveryService
            source_instance = None
            try:
                descriptors = self.discovery_service.discover_ldplayer_instances()
                for d in descriptors:
                    if (d.serial == self.profile.device_id or d.device_id == self.profile.device_id or
                            d.instance_name == self.profile.name or d.display_name == self.profile.name):
                        source_instance = d.instance_name
                        break
            except Exception as e:
                logger.warning("discover_ldplayer_instances error during clone: %s", e)

            if not source_instance:
                source_instance = self.profile.device_id if self.profile and self.profile.device_id else self.profile.name

            self.progress.emit(35, f"Đang sao chép đĩa máy ảo '{self.new_name}' qua ldconsole...")

            def _on_progress(pct: int, msg: str):
                self.progress.emit(pct, msg)

            res = DeviceAdapterFactory.clone_ldplayer_instance(
                source_instance, self.new_name, progress_callback=_on_progress
            )
            res["new_name"] = self.new_name
            is_successful = res.get("success")

            # Double-check ground-truth: did the instance get created in LDPlayer?
            if not is_successful:
                try:
                    new_descriptors = self.discovery_service.discover_ldplayer_instances()
                    if any(d.instance_name == self.new_name for d in new_descriptors):
                        logger.info("Instance '%s' discovered in LDPlayer after clone. Promoting to SUCCESS.", self.new_name)
                        is_successful = True
                        res["success"] = True
                        res["status"] = "READY"
                        res["message"] = f"Nhân bản thành công instance '{self.new_name}'."
                except Exception as chk_e:
                    logger.debug("Bridge discover check exception: %s", chk_e)

            if is_successful:
                self.progress.emit(92, f"Hoàn tất sao chép đĩa, đang khởi tạo Profile '{self.new_name}'...")
                try:
                    new_descriptors = self.discovery_service.discover_ldplayer_instances()
                    matched = next((d for d in new_descriptors if d.instance_name == self.new_name), None)
                    new_dev_id = matched.serial if matched else f"ldplayer:{self.new_name}"
                    res_norm = matched.resolution if (matched and matched.resolution) else self.profile.resolution
                    dpi_norm = matched.dpi if (matched and matched.dpi) else self.profile.dpi

                    self.progress.emit(96, f"Đang lưu cấu hình Profile '{self.new_name}'...")
                    new_profile = self.profile_service.create_profile(
                        name=self.new_name,
                        device_type="LDPLAYER",
                        device_id=new_dev_id,
                        resolution=res_norm,
                        dpi=dpi_norm,
                    )
                    res["new_profile_id"] = new_profile.id
                    self.progress.emit(100, f"Đã nhân bản và tạo Profile '{self.new_name}' thành công!")
                except Exception as e:
                    logger.error("Error creating profile after clone: %s", e)
                    self.progress.emit(100, f"Đã nhân bản máy ảo nhưng gặp lỗi khi lưu Profile: {e}")
            else:
                self.progress.emit(-1, res.get("message", "Nhân bản LDPlayer thất bại."))

            self.finished.emit(json.dumps(res, ensure_ascii=False))
        except Exception as exc:
            logger.error("CloneWorkerThread exception: %s", exc)
            err_res = {
                "success": False,
                "status": "ERROR",
                "message": f"Lỗi khi nhân bản máy ảo: {str(exc)}",
                "new_name": self.new_name,
            }
            self.progress.emit(-1, f"Lỗi khi nhân bản máy ảo: {str(exc)}")
            self.finished.emit(json.dumps(err_res, ensure_ascii=False))


TASK_TITLE_MAP: Dict[str, str] = {
    "gather_task": "Thu gom tài nguyên",
    "gather": "Thu gom tài nguyên",
    "monster_task": "Tiêu diệt quái vật",
    "monster": "Tiêu diệt quái vật",
    "army_task": "Huấn luyện quân đội",
    "army": "Huấn luyện quân đội",
    "officer_recruit_task": "Chiêu mộ sĩ quan",
    "officer_recruit": "Chiêu mộ sĩ quan",
    "alliance_tech_task": "Cống hiến khoa học LM",
    "alliance_tech": "Cống hiến khoa học LM",
    "alliance_help_task": "Trợ giúp liên minh",
    "alliance_help": "Trợ giúp liên minh",
    "bio_exploration_task": "Thám hiểm mỏ sinh hóa",
    "bio_exploration": "Thám hiểm mỏ sinh hóa",
    "wounded_healing_task": "Chữa trị thương binh",
    "wounded_healing": "Chữa trị thương binh",
    "city_harvest_task": "Thu hoạch tài nguyên nội thành",
    "city_harvest": "Thu hoạch tài nguyên nội thành",
    "daily_login_task": "Nhận thưởng hàng ngày",
    "daily_login": "Nhận thưởng hàng ngày",
    "commander_skill_task": "Kỹ năng chỉ huy",
    "commander_skill": "Kỹ năng chỉ huy",
    "quest_task": "Nhiệm vụ chính & Hàng ngày",
    "quest": "Nhiệm vụ chính & Hàng ngày",
    "read_email_task": "Đọc thư & Nhận quà",
    "read_email": "Đọc thư & Nhận quà",
    "switch_account": "Chuyển đổi tài khoản",
    "account_creation": "Chơi phần mở đầu của tài khoản mới",
    "switch_account_task": "Chuyển đổi tài khoản",
    "main_city_scan": "Quét thành phố",
    "building_upgrade_task": "Nâng cấp công trình",
    "building_upgrade": "Nâng cấp công trình",
    "city_expansion_task": "Khai phá thành phố",
    "city_expansion": "Khai phá thành phố",
    "city_development_task": "Xây dựng khu khai phá",
    "revival_plan_task": "Kế hoạch phục hưng tận thế",
    "seven_day_plan_task": "Kế hoạch 7 ngày",
    "city_development": "Xây dựng khu khai phá",
}


def extract_account_resources(snap: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Helper to extract normalized resource values from snapshot."""
    if not isinstance(snap, dict):
        snap = {}
    
    city = snap.get("city_resources") if isinstance(snap.get("city_resources"), dict) else snap
    food = city.get("food")
    oil = city.get("oil")
    steel = city.get("steel", city.get("iron"))
    mineral = city.get("mineral")
    gold = city.get("gold")
    metadata = snap.get("metadata", {})
    ts = metadata.get("scanned_at") or snap.get("timestamp") or snap.get("updated_at") or snap.get("at")

    def _to_num(v: Any) -> Optional[Union[int, float]]:
        if v is None:
            return None
        try:
            val = float(v)
            if not math.isfinite(val):
                return None
            return int(val) if val.is_integer() else val
        except (ValueError, TypeError):
            return None

    return {
        "food": _to_num(food),
        "oil": _to_num(oil),
        "steel": _to_num(steel),
        "mineral": _to_num(mineral),
        "gold": _to_num(gold),
        "timestamp": str(ts) if ts else None,
        "field_status": snap.get("field_status", {}),
        "metadata": metadata,
    }


def refresh_account_resources(profile_id, account_id, *, engine, storage):
    account = storage.get_account(account_id)
    if not account or account.profile_id != profile_id:
        return {"status": "ERROR", "message": "Không tìm thấy tài khoản"}
    profile = storage.get_profile(profile_id)
    if not profile:
        return {"status": "ERROR", "message": "Không tìm thấy hồ sơ thiết bị"}
    runner = getattr(engine, "_runners", {}).get(profile_id) if engine else None
    if runner and runner.isRunning():
        return runner.request_resource_refresh(account_id, force=True)
    if len(storage.list_accounts(profile_id)) > 1:       # nobody checked which of them is logged in
        return {"status": "NOT_READY", "message": "Hãy chạy thiết bị để bot xác nhận đúng tài khoản trước khi làm mới"}

    try:
        from entry_recovery import EntryRecovery, EntryState
        from aoz_desktop.core.resource_scanner import scan_resources

        device = storage.get_device_by_profile_id(profile_id)
        if device:
            profile = profile.model_copy(update={"device_id": device.serial or device.device_id})
        adapter = DeviceAdapterFactory.create_for_profile(profile)
        if adapter.connect() is False:
            return {"status": "OFFLINE", "message": "Thiết bị chưa sẵn sàng"}
        capture = getattr(adapter, "capture_screenshot", None)
        if not callable(capture):
            capture = adapter.capture
        frame = capture()
        if frame is None:
            return {"status": "OFFLINE", "message": "Không thể chụp màn hình thiết bị"}
        recovery = EntryRecovery(pattern_dir=str(Path(__file__).resolve().parents[2] / "patterns"))
        state, _ = recovery.detect_state(frame)
        if state not in (EntryState.MAIN_CITY, EntryState.WORLD_MAP_READY):
            return {"status": "NOT_READY", "message": f"Game chưa ở màn hình chính ({getattr(state, 'value', state)})"}
        result = scan_resources(screenshot=frame, account_id=account.id,
                                profile_id=profile_id, device_type=profile.device_type,
                                recovery=recovery, timeout_s=6.0)
        if result is None:
            return {"status": "TIMEOUT", "message": "Quá thời gian quét tài nguyên (6.0s)"}
        saved = storage.update_account_resources(account.id, result)
        if saved is None:
            return {"status": "ERROR", "message": "Không thể lưu tài nguyên tài khoản"}
        return {"status": "SUCCESS", "message": "Đã làm mới tài nguyên thành công", "resources": saved.resource_snapshot}
    except Exception:
        logger.exception("Standalone resource refresh failed profile_id=%s account_id=%s", profile_id, account_id)
        return {"status": "OFFLINE", "message": "Thiết bị chưa sẵn sàng"}


def profile_blocked_reason(profile: Any) -> Optional[str]:
    from aoz_desktop.runtime.engine import get_profile_blocked_reason
    metadata = getattr(profile, "metadata", None)
    return (get_profile_blocked_reason(profile.id) or getattr(profile, "blocked_reason", None)
            or (metadata.get("blocked_reason") if isinstance(metadata, dict) else None))


def ask_service(service: Any, name: str, *args: Any, kind: type = str) -> Any:
    """What the service says, or None: it may not know this question, and a failure must not hide the whole page."""
    ask = getattr(service, name, None)
    if not callable(ask):
        return None
    try:
        answer = ask(*args)
    except Exception as exc:
        logger.warning("%s failed: %s", name, exc)
        return None
    return answer if isinstance(answer, kind) and answer else None


def script_rules(s: Any) -> Dict[str, Any]:
    """City levels the script is for (0 = no limit) and whether the monster task goes first."""
    def level(key: str) -> int:
        value = getattr(s, key, 0)
        return value if isinstance(value, int) else 0
    return {"level_from": level("level_from"), "level_to": level("level_to"),
            "monster_first": getattr(s, "monster_first", True) is not False}


def monster_note(storage: Any, account_id: str) -> str:
    """The monster level the bot found for this account, in one line; empty when there is none yet."""
    try:
        from monster_auto import MonsterLedger
        return str(MonsterLedger(storage, account_id).describe() or "")
    except Exception as exc:
        logger.debug("monster note not read (%s)", type(exc).__name__)
        return ""


def skipped_steps(runner: Any) -> Dict[str, List[Dict[str, str]]]:
    """account id -> tasks its newest turn left out, with the reason. A task the user switched off is not one."""
    history = getattr(runner, "task_history", None)
    if not isinstance(history, list):
        return {}
    turns = getattr(runner, "script_history", None)
    turns = [t for t in turns if isinstance(t, dict)] if isinstance(turns, list) else []
    now_on = getattr(runner, "_run_account_id", None) or getattr(runner, "_current_account_id", None)
    found: Dict[str, List[Dict[str, str]]] = {}
    turn_of: Dict[str, Any] = {}
    ended = iter(turns)
    turn = next(ended, None)
    for item in history[-300:]:
        # The steps carry no account: they belong to the first turn that ended after them, or to the one still on.
        while turn and (turn.get("timestamp") or 0) < (item.get("timestamp") or 0):
            turn = next(ended, None)
        account = item.get("account_id") or (turn.get("account_id") if turn else now_on)
        if not isinstance(account, str):
            continue
        key = turn.get("timestamp") if turn else "now"
        if turn_of.get(account) != key:
            turn_of[account], found[account] = key, []
        reason = str(item.get("reason") or "")
        if item.get("status") in ("SKIPPED", "WAITING") and reason and not reason.startswith("Task disabled"):
            found[account].append({"task_key": str(item.get("task_key") or ""), "name": str(item.get("task_name") or ""),
                                   "reason": re.sub(r"^Bỏ qua:\s*", "", reason)})
    return found


def build_dashboard_data(
    profile_service: ProfileService,
    script_service: Optional[ScriptService] = None,
    engine: Optional[Any] = None,
) -> Dict[str, Any]:
    """Everything the dashboard shows, see _build_dashboard_data."""
    with script_service.reading_once() if isinstance(script_service, ScriptService) else nullcontext():
        return _build_dashboard_data(profile_service, script_service, engine)


def _build_dashboard_data(
    profile_service: ProfileService,
    script_service: Optional[ScriptService] = None,
    engine: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Build authoritative consolidated farm monitoring dashboard payload.
    Provides summary KPIs, per-profile dense status, active runners, next run schedules,
    and account resource snapshots conforming to Dashboard V6 specification.
    """
    profiles = profile_service.list_profiles()
    storage = getattr(profile_service, "storage", None)

    devices_by_profile: Dict[str, Any] = {}
    devices_by_id: Dict[str, Any] = {}
    if storage and hasattr(storage, "list_devices"):
        for d in storage.list_devices():
            if d.profile_id:
                devices_by_profile[d.profile_id] = d
            if d.device_id:
                devices_by_id[d.device_id.lower()] = d
            if d.serial:
                devices_by_id[d.serial.lower()] = d

    sched_queue: List[Any] = []
    if engine and hasattr(engine, "scheduler"):
        sch = engine.scheduler
        if hasattr(sch, "_queue"):
            sched_queue = list(sch._queue)
        elif hasattr(sch, "get_queue") and callable(sch.get_queue):
            sched_queue = sch.get_queue()

    runners: Dict[str, Any] = getattr(engine, "_runners", {}) if engine else {}

    now_ts = time.time()
    rows = []
    total_devices = len(profiles)
    online_devices = 0
    running_devices = 0
    attention_devices = 0

    total_farms = 0
    resource_totals = dict.fromkeys(("food", "oil", "steel", "mineral", "gold"), 0)
    resource_counts = dict.fromkeys(resource_totals, 0)

    for p in profiles:
        accounts = profile_service.list_accounts_for_profile(p.id)
        dev = devices_by_profile.get(p.id)
        if not dev and p.device_id:
            dev = devices_by_id.get(p.device_id.lower())

        if p.status == "OFFLINE":
            is_connected = False
        elif dev:
            is_connected = (dev.status == "ONLINE")
        else:
            is_connected = bool(p.is_connected)

        if is_connected:
            online_devices += 1

        is_armed = bool(engine.is_armed(p.id)) if (engine and hasattr(engine, "is_armed")) else False

        acc_dict = {a.id: a for a in accounts}

        prof_queue: List[Any] = []
        for it in sched_queue:
            p_id = it.profile_id if hasattr(it, "profile_id") else (it.get("profile_id") if isinstance(it, dict) else None)
            if p_id == p.id:
                prof_queue.append(it)

        def get_due_ts(item: Any) -> float:
            if hasattr(item, "due_timestamp"):
                return float(item.due_timestamp)
            if isinstance(item, dict):
                return float(item.get("due_timestamp", item.get("scheduled_timestamp", 0.0)))
            return 0.0

        # By time for the queue list; what runs next comes from PriorityScheduler.run_order below.
        prof_queue.sort(key=lambda it: (
            get_due_ts(it),
            getattr(it, "priority_index", 0) if not isinstance(it, dict) else it.get("priority_index", 0),
        ))

        auto_sched_prof_queue = []
        for it in prof_queue:
            it_acc_id = getattr(it, "account_id", None) or (it.get("account_id") if isinstance(it, dict) else "")
            it_sc_id = getattr(it, "script_id", None) or (it.get("script_id") if isinstance(it, dict) else "")
            if script_service and hasattr(script_service, "is_script_assigned_enabled"):
                if not script_service.is_script_assigned_enabled(p.id, it_acc_id, it_sc_id):
                    continue
            is_auto = True
            if script_service and hasattr(script_service, "resolve_effective_schedule"):
                try:
                    eff = script_service.resolve_effective_schedule(p.id, it_acc_id, it_sc_id)
                    is_auto = eff.get("auto_schedule_enabled", True)
                except Exception:
                    is_auto = True
            # "Chạy ngay" runs once even where the schedule is off.
            if is_auto or getattr(it, "source", None) == "MANUAL":
                auto_sched_prof_queue.append(it)
        if isinstance(getattr(engine, "scheduler", None), PriorityScheduler):
            auto_sched_prof_queue = engine.scheduler.run_order(auto_sched_prof_queue, now_ts)
        turn_of: Dict[str, int] = {}             # account -> 1 = runs next, 2 = after that...
        for it in auto_sched_prof_queue:
            turn_of.setdefault(getattr(it, "account_id", None) or (it.get("account_id") if isinstance(it, dict) else ""),
                               len(turn_of) + 1)

        has_schedule = len(prof_queue) > 0

        runner = runners.get(p.id)
        # Set for the whole turn: logging in and the opening of a new character come before the script itself.
        run_account_id = getattr(runner, "_run_account_id", None)
        run_account_id = run_account_id if isinstance(run_account_id, str) else None
        is_runner_active = False
        if runner:
            is_runner_active = bool(
                run_account_id or
                getattr(runner, "_is_executing_script", False) is True
                or getattr(runner, "_is_starting_up", False) is True
            )

        bot_status = "IDLE"
        current_script_name = "—"
        current_task_name = "—"
        active_account_name = "—"
        runner_account_id = run_account_id or (getattr(runner, "_current_account_id", None) if runner else None)

        if is_runner_active or (p.status == "RUNNING" and not runner):
            bot_status = "RUNNING"
            running_devices += 1
            if runner:
                r_script_id = getattr(runner, "_current_script_id", None) or getattr(runner, "current_script", None)
                if run_account_id and not isinstance(r_script_id, str):
                    r_script_id = getattr(runner, "_run_script_id", None)
                if r_script_id and script_service:
                    s_obj = script_service.get_script(r_script_id)
                    current_script_name = s_obj.name if s_obj else r_script_id
                elif r_script_id:
                    current_script_name = str(r_script_id)
                r_task_status = getattr(runner, "_task_status", None)
                r_task_key = getattr(runner, "_current_task_key", None) or getattr(runner, "current_task", None)
                r_task_name = getattr(runner, "_current_task_name", None)
                if not r_task_name and r_task_key:
                    r_task_name = TASK_TITLE_MAP.get(r_task_key, r_task_key)

                reopen_at = getattr(runner, "_maintenance_until", None)
                if isinstance(reopen_at, (int, float)):
                    current_task_name = f"Máy chủ bảo trì, mở lại game lúc {time.strftime('%H:%M', time.localtime(reopen_at))}"
                elif getattr(runner, "_is_starting_up", False) is True and not r_task_name:
                    current_task_name = "Đang kiểm tra tài khoản & kết nối"
                elif r_task_status == "FAILED":
                    task_display = r_task_name or "Task"
                    err_display = getattr(runner, "_last_task_error", None) or "Lỗi không xác định"
                    current_task_name = f"{task_display} (Lỗi: {err_display})"
                elif r_task_name:
                    current_task_name = r_task_name
                elif run_account_id and not r_task_key and getattr(runner, "_is_executing_script", False) is not True:
                    current_task_name = "Đang vào tài khoản"
                elif r_task_key:
                    current_task_name = TASK_TITLE_MAP.get(r_task_key, r_task_key)
                else:
                    step_txt = getattr(runner, "_current_step_text", None)
                    current_task_name = step_txt or "Đang chuyển task"
        elif p.status == "STOPPING" or (engine and p.id in getattr(engine, "_stopping_profiles", set())):
            bot_status = "STOPPING"
        elif p.status == "STOP_FAILED":
            bot_status = "STOP_FAILED"
            attention_devices += 1
        elif p.status in ("BLOCKED", "ERROR"):
            bot_status = "ERROR"
            attention_devices += 1
            if runner:
                r_task_status = getattr(runner, "_task_status", None)
                r_task_name = getattr(runner, "_current_task_name", None)
                if not r_task_name and getattr(runner, "_current_task_key", None):
                    r_task_name = TASK_TITLE_MAP.get(runner._current_task_key, runner._current_task_key)
                if not r_task_name and getattr(runner, "task_history", None):
                    r_task_name = runner.task_history[-1].get("task_name")
                err_display = getattr(runner, "_last_task_error", None) or (runner.task_history[-1].get("error") if getattr(runner, "task_history", None) else None)
                if (r_task_status == "FAILED" or p.status in ("BLOCKED", "ERROR")) and (r_task_name or err_display):
                    task_display = r_task_name or "Task"
                    err_text = err_display or "Lỗi không xác định"
                    current_task_name = f"{task_display} (Lỗi: {err_text})"
                elif r_task_name:
                    current_task_name = r_task_name
        elif (is_armed or p.status == "WAITING") and len(auto_sched_prof_queue) > 0:
            bot_status = "WAITING"
        elif not is_connected:
            attention_devices += 1
            if accounts:
                bot_status = "ERROR"
            else:
                bot_status = "IDLE"
        else:
            bot_status = "IDLE"

        next_script_name = "—"
        next_task_name = "—"
        next_account_name = "—"
        next_run_at: Optional[float] = None
        next_account_id: Optional[str] = None
        if auto_sched_prof_queue:
            earliest_item = auto_sched_prof_queue[0]
            next_run_at = get_due_ts(earliest_item)
            next_account_id = getattr(earliest_item, "account_id", None) or (earliest_item.get("account_id") if isinstance(earliest_item, dict) else None)
            if next_account_id and next_account_id in acc_dict:
                next_account_name = acc_dict[next_account_id].account_name
            elif next_account_id:
                next_account_name = str(next_account_id)

            s_id = earliest_item.script_id if hasattr(earliest_item, "script_id") else (earliest_item.get("script_id") if isinstance(earliest_item, dict) else "")
            if script_service and s_id:
                s_obj = script_service.get_script(s_id)
                if s_obj:
                    next_script_name = s_obj.name
                    # Resolve first enabled task in next script
                    if s_obj.tasks:
                        for t in s_obj.tasks:
                            is_t_enabled = getattr(t, "enabled", True)
                            if next_account_id and hasattr(script_service, "resolve_effective_task_state"):
                                try:
                                    t_st = script_service.resolve_effective_task_state(
                                        account_id=next_account_id,
                                        script_id=s_id,
                                        task_key=t.task_key,
                                        profile_id=p.id,
                                    )
                                    is_t_enabled = t_st.get("enabled", True)
                                except Exception:
                                    is_t_enabled = getattr(t, "enabled", True)
                            if is_t_enabled:
                                next_task_name = TASK_TITLE_MAP.get(t.task_key, t.task_key)
                                break
                        if next_task_name == "—" and s_obj.tasks:
                            next_task_name = TASK_TITLE_MAP.get(s_obj.tasks[0].task_key, s_obj.tasks[0].task_key)
                else:
                    next_script_name = str(s_id)
            elif s_id:
                next_script_name = str(s_id)
        else:
            next_script_name = "Chưa có lịch tiếp theo"
            next_task_name = "—"
            next_account_name = "—"
            next_run_at = None

        # Helper to resolve effective script, task, and config for a given FarmAccount on this Profile
        def _resolve_for_account(acc_obj: Optional[Any]) -> Dict[str, Any]:
            a_eff_script_id = None
            a_script_source = "PROFILE"
            a_is_inherited = True
            a_has_script = False
            a_script_name = None
            a_task_key = None
            a_task_name = None
            a_eff_config: Dict[str, Any] = {}
            a_auto_sched = True

            if acc_obj is not None:
                # 1. Direct assigned_script_id on FarmAccount
                if getattr(acc_obj, "assigned_script_id", None):
                    s_cand = acc_obj.assigned_script_id
                    if not script_service or not hasattr(script_service, "is_script_assigned_enabled") or script_service.is_script_assigned_enabled(p.id, acc_obj.id, s_cand):
                        a_eff_script_id = s_cand
                        a_script_source = "ACCOUNT"
                        a_is_inherited = False

                # 2. Iterate through profile-assigned scripts in priority order
                if not a_eff_script_id:
                    prof_default_scripts = []
                    if hasattr(profile_service, "get_profile_default_scripts") and callable(profile_service.get_profile_default_scripts):
                        prof_default_scripts = profile_service.get_profile_default_scripts(p.id)
                    elif storage and hasattr(storage, "list_profile_overrides"):
                        prof_ovrs = storage.list_profile_overrides(profile_id=p.id)
                        prof_default_scripts = [o for o in prof_ovrs if o.profile_id == p.id]
                        prof_default_scripts.sort(key=lambda o: getattr(o, "priority_index", 0))

                    held = None                      # the first script, when all of them wait for another city level
                    for p_item in prof_default_scripts:
                        s_cand = getattr(p_item, "script_id", None) or (p_item.get("script_id") if isinstance(p_item, dict) else None)
                        if not s_cand:
                            continue
                        if script_service and hasattr(script_service, "is_script_assigned_enabled"):
                            if script_service.is_script_assigned_enabled(p.id, acc_obj.id, s_cand):
                                if ask_service(profile_service, "script_wait_reason", p.id, acc_obj.id, s_cand):
                                    held = held or s_cand
                                    continue
                                a_eff_script_id = s_cand
                                acc_ovr = storage.get_account_override(acc_obj.id, s_cand) if (storage and hasattr(storage, "get_account_override")) else None
                                if acc_ovr is not None and getattr(acc_ovr, "enabled", None) is not None:
                                    a_script_source = "ACCOUNT"
                                    a_is_inherited = False
                                else:
                                    a_script_source = "PROFILE"
                                    a_is_inherited = True
                                break
                        else:
                            if getattr(p_item, "is_enabled", getattr(p_item, "enabled", True)):
                                a_eff_script_id = s_cand
                                a_script_source = "PROFILE"
                                a_is_inherited = True
                                break

                    a_eff_script_id = a_eff_script_id or held

                    # 3. Fallback to profile default_script_id
                    if not a_eff_script_id and getattr(p, "default_script_id", None):
                        s_cand = p.default_script_id
                        if not script_service or not hasattr(script_service, "is_script_assigned_enabled") or script_service.is_script_assigned_enabled(p.id, acc_obj.id, s_cand):
                            a_eff_script_id = s_cand
                            a_script_source = "PROFILE"
                            a_is_inherited = True

            if a_eff_script_id:
                s_obj = None
                if script_service and hasattr(script_service, "get_script"):
                    s_obj = script_service.get_script(a_eff_script_id)
                elif storage and hasattr(storage, "get_script"):
                    s_obj = storage.get_script(a_eff_script_id)

                if s_obj:
                    a_script_name = s_obj.name
                    a_has_script = True
                    tasks = getattr(s_obj, "tasks", [])
                    enabled_tasks = []
                    for t in tasks:
                        if script_service and acc_obj is not None and hasattr(script_service, "resolve_effective_task_state"):
                            try:
                                t_st = script_service.resolve_effective_task_state(
                                    account_id=acc_obj.id,
                                    script_id=a_eff_script_id,
                                    task_key=t.task_key,
                                    profile_id=p.id,
                                )
                                if t_st.get("enabled", True):
                                    enabled_tasks.append((t, t_st.get("config", {})))
                            except Exception:
                                if getattr(t, "enabled", True):
                                    enabled_tasks.append((t, dict(getattr(t, "config", {}) or {})))
                        elif getattr(t, "enabled", True):
                            enabled_tasks.append((t, dict(getattr(t, "config", {}) or {})))

                    if enabled_tasks:
                        first_t, first_cfg = enabled_tasks[0]
                        a_task_key = first_t.task_key
                        a_task_name = TASK_TITLE_MAP.get(a_task_key, a_task_key)
                        a_eff_config = dict(first_cfg) if isinstance(first_cfg, dict) else {}
                    else:
                        a_task_name = "Không có Task hiện tại"
                else:
                    a_script_name = str(a_eff_script_id)
                    a_has_script = True
                    a_task_name = "Không có Task hiện tại"

            if script_service and hasattr(script_service, "resolve_effective_schedule"):
                try:
                    eff_sch = script_service.resolve_effective_schedule(
                        p.id,
                        acc_obj.id if acc_obj is not None else "",
                        a_eff_script_id or "",
                    )
                    a_auto_sched = eff_sch.get("auto_schedule_enabled", True)
                except Exception:
                    a_auto_sched = True

            return {
                "script_id": a_eff_script_id,
                "script": a_script_name,
                "has_script": bool(a_has_script),
                "is_inherited": bool(a_is_inherited),
                "script_source": a_script_source,
                "task_key": a_task_key,
                "task": a_task_name,
                "effective_config": a_eff_config,
                "auto_schedule_enabled": a_auto_sched,
            }

        # Target Account object for V6 display:
        # - If RUNNING: show the active executing Account (locked to runner/queue)
        # - WAITING follows the queue head. Manual session selection is owned by
        #   selectedDashboardAccounts in the frontend, not the persisted Profile.
        # - Otherwise use the persisted selected_account_id if valid.
        #   3. First active account (accounts[0]) — NEVER force last_known_account_id as mandatory default when IDLE!
        target_acc = None
        selected_acc_id = getattr(p, "selected_account_id", None)
        if bot_status == "RUNNING":
            run_target_id = runner_account_id or next_account_id or selected_acc_id or getattr(p, "last_known_account_id", None)
            if run_target_id and run_target_id in acc_dict:
                target_acc = acc_dict[run_target_id]
            elif accounts:
                target_acc = next((a for a in accounts if getattr(a, "is_active", False)), accounts[0])
        elif selected_acc_id and selected_acc_id in acc_dict:
            target_acc = acc_dict[selected_acc_id]
        elif bot_status == "WAITING" and next_account_id and next_account_id in acc_dict:
            target_acc = acc_dict[next_account_id]
        elif accounts:
            target_acc = next((a for a in accounts if getattr(a, "is_active", False)), accounts[0])

        if target_acc:
            active_account_id = target_acc.id
            active_account_name = target_acc.account_name
        else:
            active_account_id = None
            active_account_name = "—"

        accounts_data = []
        aside = getattr(runner, "_set_aside", None)              # accounts the bot gave up on for now
        aside = dict(aside) if isinstance(aside, dict) else {}
        skipped = skipped_steps(runner)
        for acc in accounts:
            total_farms += 1
            if acc.resource_snapshot:
                parsed_res = extract_account_resources(acc.resource_snapshot)
                for key in resource_totals:
                    if parsed_res[key] is not None:
                        resource_totals[key] += parsed_res[key]
                        resource_counts[key] += 1

            acc_queue = [it for it in prof_queue if (getattr(it, "account_id", None) == acc.id or (isinstance(it, dict) and it.get("account_id") == acc.id))]
            acc_next_run = get_due_ts(acc_queue[0]) if acc_queue else None
            acc_eff = _resolve_for_account(acc)
            acc_scripts = account_bulk.configured_scripts(profile_service, script_service, acc) if script_service else []
            waits = {s.id: ask_service(profile_service, "script_wait_reason", p.id, acc.id, s.id) for s in acc_scripts}
            acc_scripts = sorted(acc_scripts, key=lambda s: bool(waits[s.id]))     # first: the one that runs at this city level
            accounts_data.append({
                "id": acc.id,
                "name": acc.account_name,
                "account_name": acc.account_name,
                "username": acc.username,
                "avatar_initial": (acc.account_name[:1].upper() if acc.account_name else "?"),
                "server": getattr(acc, "server", None) or "",
                "city_level": getattr(acc, "city_level", None),
                "city_level_at": getattr(acc, "city_level_at", None) or None,
                "coord_x": getattr(acc, "coord_x", None) or "",
                "coord_y": getattr(acc, "coord_y", None) or "",
                "x": getattr(acc, "coord_x", None) or "",
                "y": getattr(acc, "coord_y", None) or "",
                "coords_at": getattr(acc, "coords_at", None) or None,
                "alliance": getattr(acc, "alliance", None),
                "alliance_at": getattr(acc, "alliance_at", None) or None,
                "alliance_join": getattr(acc, "alliance_join", None),
                "is_active": acc.is_active,
                "is_selected": bool(target_acc and acc.id == target_acc.id),
                "script_id": acc_eff["script_id"],
                "script": acc_eff["script"],
                "script_name": acc_eff["script"],
                "has_script": acc_eff["has_script"],
                "is_inherited": acc_eff["is_inherited"],
                "script_source": acc_eff["script_source"],
                "task_key": acc_eff["task_key"],
                "task": acc_eff["task"],
                "effective_config": acc_eff["effective_config"],
                "auto_schedule_enabled": acc_eff["auto_schedule_enabled"],
                "script_names": [s.name for s in acc_scripts],
                "stage": (ask_service(profile_service, "stage_view", acc.id, kind=dict) or {}).get("text") or "",
                "waits": [{"script": s.name, "reason": waits[s.id]} for s in acc_scripts if waits[s.id]],
                "skipped": skipped.get(acc.id, []),
                "schedule": script_service.resolve_effective_schedule(p.id, acc.id, acc_scripts[0].id) if acc_scripts else None,
                "resources": extract_account_resources(acc.resource_snapshot),
                "resource_snapshot": acc.resource_snapshot,
                "next_run_at": acc_next_run,
                "turn": turn_of.get(acc.id),
                "aside": aside.get(acc.id),
            })

        target_eff = _resolve_for_account(target_acc)
        auto_schedule_enabled = bool(auto_sched_prof_queue) or target_eff["auto_schedule_enabled"]

        v6_account_obj = None
        row_res = None
        if target_acc:
            row_res = target_acc.resource_snapshot
            v6_account_obj = {
                "id": target_acc.id,
                "name": target_acc.account_name,
                "avatar_initial": (target_acc.account_name[:1].upper() if target_acc.account_name else "?"),
                "server": getattr(target_acc, "server", None) or "",
                "city_level": getattr(target_acc, "city_level", None),
                "city_level_at": getattr(target_acc, "city_level_at", None) or None,
                "coord_x": getattr(target_acc, "coord_x", None) or "",
                "coord_y": getattr(target_acc, "coord_y", None) or "",
                "x": getattr(target_acc, "coord_x", None) or "",
                "y": getattr(target_acc, "coord_y", None) or "",
                "coords_at": getattr(target_acc, "coords_at", None) or None,
                "alliance": getattr(target_acc, "alliance", None),
                "alliance_at": getattr(target_acc, "alliance_at", None) or None,
                "alliance_join": getattr(target_acc, "alliance_join", None),
                "script_id": target_eff["script_id"],
                "script": target_eff["script"],
                "has_script": target_eff["has_script"],
                "is_inherited": target_eff["is_inherited"],
                "script_source": target_eff["script_source"],
                "task_key": target_eff["task_key"],
                "task": target_eff["task"],
                "effective_config": target_eff["effective_config"],
                "resources": extract_account_resources(target_acc.resource_snapshot),
                "resource_snapshot": target_acc.resource_snapshot,
            }

        queue_data = []
        for it in prof_queue:
            acc_id = it.account_id if hasattr(it, "account_id") else (it.get("account_id") if isinstance(it, dict) else "")
            acc_name = acc_dict[acc_id].account_name if acc_id in acc_dict else "Tất cả"
            sc_id = it.script_id if hasattr(it, "script_id") else (it.get("script_id") if isinstance(it, dict) else "")
            sc_name = sc_id
            if script_service and sc_id:
                s_obj = script_service.get_script(sc_id)
                if s_obj:
                    sc_name = s_obj.name
            due_t = get_due_ts(it)
            dt_str = time.strftime("%H:%M:%S", time.localtime(due_t)) if due_t > 0 else "—"
            mode = getattr(it, "source", None) or (it.get("source") if isinstance(it, dict) else "USER")
            queue_data.append({
                "account_id": acc_id,
                "account_name": acc_name,
                "script_id": sc_id,
                "script_name": sc_name,
                "scheduled_time": dt_str,
                "due_timestamp": due_t,
                "mode": mode,
            })

        is_stopping = bool(p.id in getattr(engine, "_stopping_profiles", set())) if engine else False
        is_armed = bool(engine.is_armed(p.id)) if (engine and hasattr(engine, "is_armed")) else False

        # Determine V6 state
        if is_stopping:
            v6_state = "stopping"
            bot_status = "STOPPING"
        elif not is_connected or p.status == "OFFLINE":
            v6_state = "offline"
        elif p.status == "BLOCKED" or bot_status in ("BLOCKED", "ERROR"):
            v6_state = "blocked"
        elif bot_status == "RUNNING":
            v6_state = "running"
        elif bot_status == "WAITING":
            v6_state = "waiting"
        else:
            v6_state = "idle"

        v6_step = getattr(runner, "_current_step_text", "Task 1/…") if v6_state == "running" else None
        v6_progress = getattr(runner, "_task_progress_pct", 0) if v6_state == "running" else None
        v6_start_ms = int(getattr(runner, "_started_ts", 0) * 1000) if (v6_state == "running" and getattr(runner, "_started_ts", None)) else None
        v6_next_ms = int(next_run_at * 1000) if (next_run_at and next_run_at > 0) else None

        # Determine effective script and task (preserves assignment even when DISARMED / IDLE)
        eff_script_id = target_eff["script_id"]
        eff_script_source = target_eff["script_source"]
        is_inherited = target_eff["is_inherited"]
        has_script = target_eff["has_script"]
        resolved_script_name = target_eff["script"]
        resolved_task_name = target_eff["task"]
        resolved_effective_config = target_eff["effective_config"]

        if v6_state == "running":
            if current_script_name and current_script_name != "—":
                resolved_script_name = current_script_name
            if current_task_name and current_task_name != "—":
                resolved_task_name = current_task_name
            else:
                step_text = getattr(runner, "_current_step_text", None) if runner else None
                resolved_task_name = step_text or "Đang chuyển task"
            has_script = True
            eff_script_source = "RUNNING"
            is_inherited = False
        elif v6_state == "waiting":
            if next_script_name and next_script_name != "—" and next_script_name != "Chưa có lịch tiếp theo":
                resolved_script_name = next_script_name
                resolved_task_name = next_task_name
                has_script = True
                eff_script_source = "SCHEDULE"
                is_inherited = False
            else:
                resolved_script_name = "Chưa có lịch tiếp theo"
                resolved_task_name = "—"
                has_script = False
                eff_script_source = "NONE"
                is_inherited = False

        v6_script = resolved_script_name if has_script else None
        v6_task = resolved_task_name if has_script else None
        display_script = v6_script or "—"
        display_task = v6_task or "—"

        has_active_gather_wake = False
        if engine and hasattr(engine, "scheduler"):
            sch = engine.scheduler
            for it in prof_queue:
                src = getattr(it, "source", None) or (it.get("source") if isinstance(it, dict) else None)
                if src == "GATHER":
                    has_active_gather_wake = True
                    break
            if not has_active_gather_wake and hasattr(sch, "_dynamic_wakes"):
                wakes = getattr(sch, "_dynamic_wakes", {})
                for (w_pid, _w_acc, _w_sc), w_ts in wakes.items():
                    if w_pid == p.id and w_ts > now_ts:
                        has_active_gather_wake = True
                        break
        elif prof_queue:
            for it in prof_queue:
                src = getattr(it, "source", None) or (it.get("source") if isinstance(it, dict) else None)
                if src == "GATHER":
                    has_active_gather_wake = True
                    break

        rows.append({
            "id": p.id,
            "profile_id": p.id,
            "profile_name": p.name,
            "device_name": p.name,
            "device_type": str(p.device_type).upper(),
            "type": str(p.device_type).upper(),
            "device_id": p.device_id,
            "model": getattr(dev, "model", None) or "",
            "enabled": p.enabled,
            "is_connected": is_connected,
            "online": bool(is_connected),
            "connection_status": "ONLINE" if is_connected else "OFFLINE",
            "bot_status": bot_status,
            "state": v6_state,
            # Also set while the phone is offline: a lost connection is a common reason for the lock.
            "is_blocked": p.status == "BLOCKED",
            "blocked_reason": profile_blocked_reason(p) if p.status == "BLOCKED" else None,
            "blocked_text": reason_text(profile_blocked_reason(p))[1] if p.status == "BLOCKED" else None,
            "armed": is_armed,
            "queue_count": len(accounts),
            "queue": queue_data,
            "account": v6_account_obj,
            "selected_account_id": target_acc.id if target_acc else None,
            "last_known_account_id": getattr(p, "last_known_account_id", None),
            "running_account_id": active_account_id if v6_state == "running" else None,
            "active_account_id": active_account_id,
            "active_account_name": active_account_name,
            "current_script": current_script_name if current_script_name != "—" else display_script,
            "current_script_name": current_script_name if current_script_name != "—" else display_script,
            "current_task": current_task_name if current_task_name != "—" else (resolved_task_name if v6_state == "running" else display_task),
            "current_task_name": current_task_name if current_task_name != "—" else (resolved_task_name if v6_state == "running" else display_task),
            "script": v6_script,
            "has_script": bool(has_script),
            "is_inherited": bool(is_inherited),
            "script_source": eff_script_source,
            "script_id": eff_script_id,
            "task_key": target_eff["task_key"],
            "task": v6_task,
            "effective_config": resolved_effective_config,
            "step": v6_step,
            "progress": v6_progress,
            "start": v6_start_ms,
            "next": v6_next_ms,
            "next_account_id": next_account_id,
            "next_account_name": next_account_name,
            "next_script": next_script_name,
            "next_script_name": next_script_name,
            "next_task_name": next_task_name,
            "next_run_at": next_run_at,
            "auto_schedule_enabled": auto_schedule_enabled,
            "is_auto_scheduled": auto_schedule_enabled,
            "gather_active": has_active_gather_wake,
            "troops_outside": True if has_active_gather_wake else None,
            "wake_reason": "gather" if has_active_gather_wake else None,
            "dynamic_wake_reason": "gather" if has_active_gather_wake else None,
            "resource_snapshot": row_res,
            "accounts": accounts_data,
        })

    metrics_dict = {
        "total_devices": total_devices,
        "total_profiles": total_devices,
        "online_devices": online_devices,
        "running_devices": running_devices,
        "attention_devices": attention_devices,
        "offline_devices": max(0, total_devices - online_devices),
        "total_farms": total_farms,
        "total_resources": {
            "has_data": any(resource_counts.values()),
            **{key: value if resource_counts[key] else None for key, value in resource_totals.items()},
        }
    }

    return {
        "summary": metrics_dict,
        "metrics": metrics_dict,
        "total_farms": total_farms,
        "total_resources": metrics_dict["total_resources"],
        "rows": rows,
    }


class ProfileBridge(QObject):
    """Bridge for profile and account management."""
    profilesChanged = Signal()
    devicesChanged = Signal()
    cloneFinished = Signal(str)
    wifiFinished = Signal(str)
    cloneProgress = Signal(int, str)

    def __init__(
        self,
        profile_service: ProfileService,
        script_service: Optional[ScriptService] = None,
        parent: Optional[QObject] = None,
        engine: Optional[Any] = None,
    ):
        super().__init__(parent)
        self.profile_service = profile_service
        self.script_service = script_service or ScriptService(profile_service.storage)
        self.engine = engine
        if engine and hasattr(engine, "resources_updated"):
            engine.resources_updated.connect(lambda *_: self.profilesChanged.emit())
        if engine and hasattr(engine, "profile_status_updated"):
            engine.profile_status_updated.connect(lambda *_: self.profilesChanged.emit())
        self.discovery_service = DeviceDiscoveryService()
        self.phone_network = PhoneNetwork(self.discovery_service)
        self._active_clones: Dict[str, Dict[str, Any]] = {}
        self._clone_workers: List[Any] = []

    @staticmethod
    def _get_account_assigned_script_ids(account) -> set:
        val = getattr(account, "assigned_script_id", None)
        if not val or not isinstance(val, str):
            return set()
        return {s.strip() for s in val.split(",") if s.strip()}

    @Slot(str, result=str)
    def getPhoneNetwork(self, profile_id: str) -> str:
        """IP, port and proxy of a phone: what is known now, a newer reading follows in the background."""
        profile = self.profile_service.get_profile(profile_id)
        is_phone = profile and str(getattr(profile.device_type, "value", profile.device_type)).upper() == "PHONE"
        return json.dumps(self.phone_network.get(profile.device_id) if is_phone else {}, ensure_ascii=False)

    @Slot(result=str)
    def getProfiles(self) -> str:
        """Return all profiles as JSON list."""
        profiles = self.profile_service.list_profiles()
        storage = getattr(self.profile_service, "storage", None)
        devices_by_profile = {}
        devices_by_id = {}
        if storage and hasattr(storage, "list_devices"):
            for d in storage.list_devices():
                if d.profile_id:
                    devices_by_profile[d.profile_id] = d
                if d.device_id:
                    devices_by_id[d.device_id.lower()] = d
                if d.serial:
                    devices_by_id[d.serial.lower()] = d

        res = []
        for p in profiles:
            accounts = self.profile_service.list_accounts_for_profile(p.id)
            is_connected = p.is_connected
            status = p.status
            dev = devices_by_profile.get(p.id)
            if not dev and p.device_id:
                dev = devices_by_id.get(p.device_id.lower())
            if dev:
                if dev.status == "ONLINE":
                    is_connected = True
                    if status in ("IDLE", "OFFLINE"):
                        status = "READY"
                else:
                    is_connected = False
                    if status not in ("RUNNING", "BUSY"):
                        status = "OFFLINE"
            else:
                is_connected = False
                if status not in ("RUNNING", "BUSY"):
                    status = "OFFLINE"

            is_orphan = False
            if str(p.device_type).upper() == "LDPLAYER":
                if dev and dev.metadata.get("is_orphan"):
                    is_orphan = True
                elif not dev:
                    is_orphan = True

            classification = (
                "ORPHAN_PROFILE" if is_orphan
                else ("VALID_INSTANCE" if is_connected
                      else "TEMPORARILY_OFFLINE")
            )

            res.append({
                "id": p.id,
                "name": p.name,
                "device_type": p.device_type,
                "device_id": p.device_id,
                "resolution": p.resolution,
                "dpi": p.dpi,
                "enabled": p.enabled,
                "is_connected": is_connected,
                "connection_status": "ONLINE" if is_connected else "OFFLINE",
                "status": status,
                "blocked_reason": profile_blocked_reason(p),
                "is_orphan": is_orphan,
                "classification": classification,
                "account_count": len(accounts),
                "accounts": [
                    {
                        "id": acc.id,
                        "account_name": acc.account_name,
                        "username": acc.username,
                        "is_active": acc.is_active,
                        "resource_snapshot": acc.resource_snapshot,
                    }
                    for acc in accounts
                ],
            })
        return json.dumps(res, ensure_ascii=False)

    @Slot(str, str, result=str)
    def refresh_account_resources(self, profile_id: str, account_id: str) -> str:
        result = refresh_account_resources(profile_id, account_id, engine=self.engine,
                                           storage=self.profile_service.storage)
        if result.get("status") == "SUCCESS":
            self.profilesChanged.emit()
        return json.dumps(result, ensure_ascii=False)

    @Slot(str, result=str)
    def getAccountResources(self, account_id: str) -> str:
        """Return resource snapshot for specific account as JSON."""
        res = self.profile_service.get_account_resources(account_id)
        if res is not None:
            return json.dumps({"success": True, "resources": res}, ensure_ascii=False)
        return json.dumps({"success": False, "error": "Account not found or no resources", "resources": {}}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def updateAccountResources(self, account_id: str, data_json: str) -> str:
        """Persist structured resource snapshot for specific account."""
        try:
            data = json.loads(data_json)
            updated = self.profile_service.update_account_resources(account_id, data)
            if updated:
                self.profilesChanged.emit()
                return json.dumps({"success": True, "account_id": account_id}, ensure_ascii=False)
            return json.dumps({"success": False, "error": "Account not found"}, ensure_ascii=False)
        except Exception as e:
            logger.error("updateAccountResources error: %s", e)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot(result=str)
    def getDashboardData(self) -> str:
        """Return consolidated real-time farm monitoring dashboard payload."""
        data = build_dashboard_data(self.profile_service, self.script_service, self.engine)
        return json.dumps(data, ensure_ascii=False)

    @Slot(result=str)
    def syncDiscoveredClones(self) -> str:
        """Scan LDPlayer instances and auto-import any unmapped clones into ProfileService."""
        try:
            profiles = self.profile_service.list_profiles()
            existing_names = {p.name.strip().lower() for p in profiles}
            existing_devices = {p.device_id.strip().lower() for p in profiles if p.device_id}
            ld_instances = self.discovery_service.discover_ldplayer_instances()
            imported = []
            for d in ld_instances:
                d_name = d.instance_name.strip()
                if "_clone" in d_name.lower():
                    if d_name.lower() not in existing_names and (not d.serial or d.serial.strip().lower() not in existing_devices):
                        logger.info("Auto-importing unmapped LDPlayer clone profile: %s (%s)", d_name, d.serial)
                        self.profile_service.create_profile(
                            name=d_name,
                            device_type="LDPLAYER",
                            device_id=d.serial or "",
                            resolution=d.resolution or "540x960",
                            dpi=d.dpi or 240,
                        )
                        existing_names.add(d_name.lower())
                        if d.serial:
                            existing_devices.add(d.serial.strip().lower())
                        imported.append(d_name)
            if imported:
                self.profilesChanged.emit()
            return json.dumps({"success": True, "imported": imported}, ensure_ascii=False)
        except Exception as exc:
            logger.warning("Error checking unmapped LDPlayer clone instances: %s", exc)
            return json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False)

    @Slot(result=str)
    def getDeviceInventory(self) -> str:
        """Return list of devices from persistent inventory enriched with profile info."""
        try:
            devices = self.profile_service.storage.list_devices()
            profiles = {p.id: p for p in self.profile_service.list_profiles()}

            # Auto-seed inventory from existing profiles if inventory is empty
            if not devices and profiles:
                from aoz_desktop.core.models import Device
                for p in profiles.values():
                    if p.device_id:
                        d = Device(
                            device_id=p.device_id,
                            device_type=p.device_type,
                            display_name=p.name,
                            resolution=p.resolution,
                            dpi=p.dpi,
                            status="ONLINE" if p.is_connected else "OFFLINE",
                            profile_id=p.id,
                            serial=p.device_id if p.device_id.startswith("emulator-") else None,
                        )
                        self.profile_service.storage.save_device(d)
                devices = self.profile_service.storage.list_devices()

            res = []
            for d in devices:
                d_dict = d.to_dict()
                bound_profile = profiles.get(d.profile_id) if d.profile_id else None
                d_dict["profile_name"] = bound_profile.name if bound_profile else None
                d_dict["is_assigned"] = bound_profile is not None
                res.append(d_dict)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            logger.error("getDeviceInventory error: %s", e)
            return json.dumps([], ensure_ascii=False)

    @Slot(result=str)
    def scanNewDevices(self) -> str:
        """
        Scan all connected devices and emulators.
        Adds newly discovered devices to Inventory (status=ONLINE, profile_id=None).
        Updates existing devices to status=ONLINE, last_seen.
        Marks missing devices as status=OFFLINE without deleting them.
        """
        try:
            from datetime import datetime, timezone
            now_iso = datetime.now(timezone.utc).isoformat()
            discovered = self.discovery_service.discover_all()
            self._last_discovered = discovered
            inventory = {d.device_id: d for d in self.profile_service.storage.list_devices()}
            profiles = self.profile_service.list_profiles()
            profiles_by_device = {p.device_id.lower(): p.id for p in profiles if p.device_id}
            profiles_by_name = {p.name.lower(): p.id for p in profiles if p.name}

            active_profile_ids = {p.id for p in profiles}
            seen_ids = set()
            new_count = 0
            updated_count = 0

            from aoz_desktop.core.models import Device
            from aoz_desktop.core.device_descriptor import ConnectionState
            for disc in discovered:
                # 1. Resolve matching existing device in inventory
                existing_dev = None
                disc_candidates = [
                    disc.device_id,
                    disc.serial,
                    getattr(disc, "instance_name", None),
                    f"ldplayer:{getattr(disc, 'instance_name', '')}" if getattr(disc, "instance_name", None) else None,
                ]
                for cand in disc_candidates:
                    if cand and cand in inventory:
                        existing_dev = inventory[cand]
                        break

                canonical_id = existing_dev.device_id if existing_dev else (disc.serial or disc.device_id)
                if not canonical_id and getattr(disc, "instance_name", None):
                    canonical_id = f"ldplayer:{disc.instance_name}"
                if not canonical_id:
                    continue

                seen_ids.add(canonical_id.lower())
                if existing_dev:
                    seen_ids.add(existing_dev.device_id.lower())
                    if existing_dev.serial:
                        seen_ids.add(existing_dev.serial.lower())
                    if existing_dev.display_name:
                        seen_ids.add(existing_dev.display_name.lower())
                if disc.device_id:
                    seen_ids.add(disc.device_id.lower())
                if disc.serial:
                    seen_ids.add(disc.serial.lower())
                if getattr(disc, "instance_name", None):
                    seen_ids.add(disc.instance_name.lower())
                    seen_ids.add(f"ldplayer:{disc.instance_name.lower()}")

                # 2. Check profile binding (Strict identity: device_id/serial, or instance_name for LDPlayer)
                bound_pid = None
                for cand in [disc.device_id, disc.serial]:
                    if cand and cand.lower() in profiles_by_device:
                        bound_pid = profiles_by_device[cand.lower()]
                        break
                dev_kind_val = getattr(disc.device_kind, "value", str(disc.device_kind)) if getattr(disc, "device_kind", None) else ""
                if not bound_pid and dev_kind_val == "LDPLAYER":
                    inst = getattr(disc, "instance_name", None)
                    if inst and inst.lower() in profiles_by_device:
                        bound_pid = profiles_by_device[inst.lower()]
                    elif inst and inst.lower() in profiles_by_name:
                        bound_pid = profiles_by_name[inst.lower()]

                # 3. Model extraction without touching disc.model
                model_val = None
                if hasattr(disc, "metadata") and isinstance(disc.metadata, dict) and disc.metadata.get("model"):
                    model_val = disc.metadata.get("model")
                elif dev_kind_val == "PHONE":
                    model_val = disc.display_name

                # 4. Determine authoritative online status
                if dev_kind_val == "LDPLAYER":
                    is_online = bool(getattr(disc, "is_running", False))
                else:
                    is_online = bool(disc.adb_state == "device" or (hasattr(disc, "connection_state") and getattr(disc.connection_state, "value", "") == "CONNECTED"))
                dev_status = "ONLINE" if is_online else "OFFLINE"

                # Synchronize bound profile status if present
                if bound_pid and bound_pid in active_profile_ids:
                    p_bound = self.profile_service.get_profile(bound_pid)
                    if p_bound:
                        if not is_online and p_bound.status not in ("RUNNING", "BUSY"):
                            p_bound.status = "OFFLINE"
                            p_bound.is_connected = False
                            self.profile_service.update_profile(p_bound)
                        elif is_online:
                            p_bound.is_connected = True
                            if p_bound.status in ("OFFLINE", "IDLE"):
                                p_bound.status = "READY"
                                self.profile_service.update_profile(p_bound)
                            elif p_bound.status == "BLOCKED":
                                self.profile_service.update_profile(p_bound)
                                logger.info(
                                    "[Bridge] Scan Devices: Profile '%s' is connected (ONLINE), but remains BLOCKED (%s). "
                                    "Transport refreshed; safety block preserved until explicit verification.",
                                    p_bound.name, getattr(p_bound, "blocked_reason", "Safety lock")
                                )

                if existing_dev:
                    existing_dev.status = dev_status
                    existing_dev.last_seen = now_iso
                    if model_val:
                        existing_dev.model = model_val
                    if disc.resolution:
                        existing_dev.resolution = disc.resolution
                    if disc.dpi:
                        existing_dev.dpi = disc.dpi
                    if bound_pid and bound_pid in active_profile_ids:
                        existing_dev.profile_id = bound_pid
                    elif existing_dev.profile_id and existing_dev.profile_id not in active_profile_ids:
                        existing_dev.profile_id = None
                    if existing_dev.metadata and existing_dev.metadata.get("is_orphan"):
                        existing_dev.metadata["is_orphan"] = False
                        existing_dev.metadata.pop("classification", None)
                    self.profile_service.storage.save_device(existing_dev)
                    updated_count += 1
                else:
                    dev_type = "LDPLAYER" if dev_kind_val == "LDPLAYER" else "PHONE"
                    disp_name = getattr(disc, "instance_name", None) or disc.display_name or canonical_id
                    new_dev = Device(
                        device_id=canonical_id,
                        device_type=dev_type,
                        display_name=disp_name,
                        model=model_val,
                        serial=disc.serial,
                        resolution=disc.resolution,
                        dpi=disc.dpi,
                        status=dev_status,
                        profile_id=bound_pid if (bound_pid and bound_pid in active_profile_ids) else None,
                        last_seen=now_iso,
                    )
                    self.profile_service.storage.save_device(new_dev)
                    inventory[canonical_id] = new_dev
                    new_count += 1

            # Reconcile missing devices against ground truth discovery
            current_devices = list(self.profile_service.storage.list_devices())
            for dev in current_devices:
                dev_matched = (
                    (dev.device_id and dev.device_id.lower() in seen_ids) or
                    (dev.serial and dev.serial.lower() in seen_ids) or
                    (dev.display_name and dev.display_name.lower() in seen_ids) or
                    (dev.display_name and f"ldplayer:{dev.display_name.lower()}" in seen_ids)
                )
                if not dev_matched:
                    has_bound_profile = bool(dev.profile_id and dev.profile_id in active_profile_ids)
                    if has_bound_profile:
                        # ORPHAN_PROFILE (if LDPlayer) or UNPLUGGED PHONE:
                        # NEVER delete profile, accounts, scripts, or device record!
                        if dev.status != "OFFLINE":
                            dev.status = "OFFLINE"
                        if dev.device_type == "LDPLAYER":
                            dev.metadata["is_orphan"] = True
                            dev.metadata["classification"] = "ORPHAN_PROFILE"
                        self.profile_service.storage.save_device(dev)

                        p_bound = self.profile_service.get_profile(dev.profile_id)
                        if p_bound and p_bound.status not in ("RUNNING", "BUSY"):
                            if p_bound.status != "OFFLINE" or p_bound.is_connected:
                                p_bound.status = "OFFLINE"
                                p_bound.is_connected = False
                                self.profile_service.update_profile(p_bound)
                    else:
                        # UNASSIGNED missing device:
                        if dev.device_type == "LDPLAYER":
                            # DISCOVERY_GHOST: VM deleted from LDPlayer.
                            # Purge from inventory storage to avoid ghost profile discovery.
                            logger.info(
                                "Purged unassigned LDPlayer ghost device from inventory: %s (%s)",
                                dev.device_id, dev.display_name
                            )
                            self.profile_service.storage.delete_device(dev.device_id)
                        else:
                            # PHONE USB: Simply unplugged (TEMPORARILY_OFFLINE), preserve record!
                            if dev.status != "OFFLINE":
                                dev.status = "OFFLINE"
                                self.profile_service.storage.save_device(dev)

            self.devicesChanged.emit()
            self.profilesChanged.emit()
            return json.dumps({
                "success": True,
                "new_count": new_count,
                "updated_count": updated_count,
                "total_count": len(inventory),
            }, ensure_ascii=False)
        except Exception as e:
            logger.error("scanNewDevices error: %s", e)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot(result=str)
    def refreshDeviceStatus(self) -> str:
        """Background refresh of device inventory online/offline status."""
        return self.scanNewDevices()

    @Slot(str, str, result=str)
    def renameProfile(self, profile_id: str, new_name: str) -> str:
        """Rename an existing profile."""
        try:
            if hasattr(self.profile_service, "rename_profile"):
                p = self.profile_service.rename_profile(profile_id, new_name)
            else:
                p = self.profile_service.get_profile(profile_id)
                if not p:
                    return json.dumps({"success": False, "error": "Profile not found"})
                p.name = new_name.strip()
                self.profile_service.update_profile(p)
            self.profilesChanged.emit()
            self.devicesChanged.emit()
            return json.dumps({"success": True, "id": p.id, "name": p.name}, ensure_ascii=False)
        except Exception as e:
            logger.error("renameProfile error: %s", e)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, result=str)
    def batchCreateProfiles(self, items_json: str) -> str:
        """Batch create profiles from list of items: [{'device_id': ..., 'name': ..., 'resolution': ..., 'dpi': ...}]."""
        try:
            items = json.loads(items_json)
            if hasattr(self.profile_service, "batch_create_profiles"):
                batch_res = self.profile_service.batch_create_profiles(items)
                if isinstance(batch_res, dict):
                    created_ids = [
                        r.get("profile_id")
                        for r in batch_res.get("results", [])
                        if r.get("profile_id")
                    ]
                else:
                    created_ids = [getattr(p, "id", str(p)) for p in batch_res]
            else:
                created_ids = []
                for item in items:
                    p = self.profile_service.create_profile(
                        name=item.get("name", "New Profile"),
                        device_type=item.get("device_type", "LDPLAYER"),
                        device_id=item.get("device_id", ""),
                        resolution=item.get("resolution", "540x960"),
                        dpi=item.get("dpi", 240),
                    )
                    created_ids.append(p.id)
                    dev = self.profile_service.storage.get_device(item.get("device_id"))
                    if dev:
                        dev.profile_id = p.id
                        self.profile_service.storage.save_device(dev)
            self.profilesChanged.emit()
            self.devicesChanged.emit()
            return json.dumps({"success": True, "created_ids": created_ids, "count": len(created_ids)}, ensure_ascii=False)
        except Exception as e:
            logger.error("batchCreateProfiles error: %s", e)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, bool, result=str)
    def deleteProfileWithDeviceOption(self, profile_id: str, delete_ldplayer_instance: bool) -> str:
        """Delete profile, optionally deleting physical LDPlayer instance if requested."""
        try:
            p = self.profile_service.get_profile(profile_id)
            if not p:
                return json.dumps({"success": True, "status": "ALREADY_ABSENT"})
            if getattr(p, 'status', '') == "RUNNING" or getattr(p, 'is_running', False):
                return json.dumps({"success": False, "status": "BLOCKED", "reason": "Không thể xóa Profile đang chạy."})

            dev = self.profile_service.storage.get_device_by_profile_id(profile_id)
            if not dev and p.device_id:
                dev = self.profile_service.storage.get_device(p.device_id)

            if delete_ldplayer_instance and str(p.device_type).upper() == "LDPLAYER":
                if hasattr(DeviceAdapterFactory, "safe_delete_ldplayer_instance"):
                    DeviceAdapterFactory.safe_delete_ldplayer_instance(p.device_id or p.name)
                else:
                    from aoz_desktop.services.device_discovery_service import _find_ldconsole
                    ldconsole = _find_ldconsole()
                    if ldconsole and os.path.isfile(ldconsole):
                        import subprocess
                        target_name = dev.display_name if dev else (p.name if not p.device_id.startswith("emulator-") else None)
                        if target_name:
                            subprocess.run([ldconsole, "quit", "--name", target_name], capture_output=True, timeout=10)
                            subprocess.run([ldconsole, "remove", "--name", target_name], capture_output=True, timeout=30)
                if dev:
                    self.profile_service.storage.delete_device(dev.device_id)
            else:
                if dev:
                    dev.profile_id = None
                    self.profile_service.storage.save_device(dev)

            self.profile_service.delete_profile(profile_id)
            self.profilesChanged.emit()
            self.devicesChanged.emit()
            return json.dumps({"success": True, "status": "DELETED"}, ensure_ascii=False)
        except Exception as e:
            logger.error("deleteProfileWithDeviceOption error: %s", e)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, result=str)
    def getProfile(self, profile_id: str) -> str:
        """Return single profile details and its farm accounts."""
        p = self.profile_service.get_profile(profile_id)
        if not p:
            return json.dumps({"error": "Profile not found"})
        accounts = self.profile_service.list_accounts_for_profile(profile_id)
        acc_list = []
        for acc in accounts:
            has_pw = bool(acc.encrypted_password)
            acc_list.append({
                "id": acc.id,
                "profile_id": acc.profile_id,
                "account_name": acc.account_name,
                "username": acc.username,
                "has_password": has_pw,
                "credentialConfigured": has_pw,
                "is_active": acc.is_active,
                "creation_state": acc.creation_state,
                "creation_lockable": not acc.resource_snapshot,
            })
        overrides = self.profile_service.storage.list_profile_overrides(profile_id=profile_id)
        prof_overrides = [o for o in overrides if o.profile_id == profile_id]
        prof_overrides.sort(key=lambda o: getattr(o, "priority_index", 0))
        running = [{x.id for x in account_bulk.configured_scripts(self.profile_service, self.script_service, acc)}
                   for acc in self.profile_service.list_accounts_for_profile(profile_id)]
        prof_scripts = []
        for ovr in prof_overrides:
            s = self.profile_service.storage.get_script(ovr.script_id)
            if s:
                sched_res = self.script_service.resolve_effective_schedule(
                    profile_id=profile_id, account_id=None, script_id=s.id
                )
                is_custom_sched = (ovr.schedule_mode is not None or ovr.schedule_config is not None)
                sched_source_badge = "Tùy chỉnh Profile" if is_custom_sched else "Kế thừa Kịch bản"
                prof_tasks_data = []
                for t in (s.tasks or []):
                    t_state = self.script_service.resolve_effective_task_state(
                        account_id=None, script_id=s.id, task_key=t.task_key, profile_id=profile_id
                    )
                    task_display_name = t.task_key
                    try:
                        from aoz_desktop.core.task_registry import TaskRegistry
                        reg_task = TaskRegistry().get_task(t.task_key)
                        if reg_task and reg_task.name_vi:
                            task_display_name = reg_task.name_vi
                    except Exception:
                        pass
                    prof_tasks_data.append({
                        "task_key": t.task_key,
                        "display_name": task_display_name,
                        "name_vi": task_display_name,
                        "enabled": t_state["enabled"],
                        "has_config_override": t_state["has_profile_config_override"],
                        "config": t_state["config"],
                        "base_config": t_state["global_config"],
                        "override_config": t_state["profile_override_config"],
                        "source": t_state["source"],
                        "badge_source": "Tùy chỉnh Profile" if t_state["has_profile_config_override"] else "Kế thừa Kịch bản",
                    })
                prof_scripts.append({
                    "script_id": s.id,
                    "name": s.name,
                    "enabled": getattr(ovr, "enabled", True),
                    "auto_schedule_enabled": sched_res.get("auto_schedule_enabled", True),
                    "schedule_mode": sched_res.get("schedule_mode", s.schedule_mode),
                    "schedule_config": sched_res.get("schedule_config", s.schedule_config),
                    "schedule_source": sched_res.get("source", "SCRIPT"),
                    "schedule_source_badge": sched_source_badge,
                    "is_custom_schedule": is_custom_sched,
                    "task_count": len(s.tasks) if s.tasks else 0,
                    **script_rules(s),
                    "on_accounts": sum(s.id in ids for ids in running),
                    "priority_index": getattr(ovr, "priority_index", 0),
                    "tasks": prof_tasks_data,
                })

        data = {
            "id": p.id,
            "name": p.name,
            "device_type": p.device_type,
            "device_id": p.device_id,
            "resolution": p.resolution,
            "dpi": p.dpi,
            "enabled": p.enabled,
            "is_connected": p.is_connected,
            "status": p.status,
            "accounts": acc_list,
            "profile_scripts": prof_scripts,
        }
        return json.dumps(data, ensure_ascii=False)

    @Slot(str, str, result=str)
    def cloneLdplayerInstance(self, profile_id: str, new_name: str) -> str:
        """Clone LDPlayer instance asynchronously using QThread with safe GUI signal dispatch."""
        p = self.profile_service.get_profile(profile_id)
        if not p:
            return json.dumps({
                "success": False,
                "status": "NOT_FOUND",
                "message": f"Không tìm thấy Profile '{profile_id}' để nhân bản.",
            }, ensure_ascii=False)

        self._active_clones[new_name] = {
            "source_profile_id": profile_id,
            "new_name": new_name,
            "percent": 15,
            "status": "CLONING",
            "message": f"Bắt đầu sao chép máy ảo '{new_name}'...",
            "success": False,
            "done": False,
        }

        worker = CloneWorkerThread(
            profile_service=self.profile_service,
            discovery_service=self.discovery_service,
            profile=p,
            new_name=new_name,
            parent=self,
        )

        def _on_worker_progress(pct: int, msg: str):
            if new_name in self._active_clones:
                self._active_clones[new_name]["percent"] = pct
                self._active_clones[new_name]["message"] = msg
                if pct < 0:
                    self._active_clones[new_name]["status"] = "ERROR"
                    self._active_clones[new_name]["done"] = True
                elif pct >= 100:
                    self._active_clones[new_name]["status"] = "READY"
                    self._active_clones[new_name]["success"] = True
                    self._active_clones[new_name]["done"] = True
            self.cloneProgress.emit(pct, msg)

        def _on_worker_finished(res_json: str):
            try:
                res_data = json.loads(res_json)
                if new_name in self._active_clones:
                    self._active_clones[new_name]["done"] = True
                    self._active_clones[new_name]["success"] = res_data.get("success", False)
                    self._active_clones[new_name]["status"] = res_data.get("status", "READY" if res_data.get("success") else "ERROR")
                    self._active_clones[new_name]["message"] = res_data.get("message", "")
                    if "new_profile_id" in res_data:
                        self._active_clones[new_name]["new_profile_id"] = res_data["new_profile_id"]
                if res_data.get("success"):
                    self.profilesChanged.emit()
            except Exception:
                pass
            self.cloneFinished.emit(res_json)
            if worker in self._clone_workers:
                try:
                    self._clone_workers.remove(worker)
                except ValueError:
                    pass

        worker.progress.connect(_on_worker_progress)
        worker.finished.connect(_on_worker_finished)
        self._clone_workers.append(worker)
        worker.start()

        return json.dumps({
            "success": True,
            "status": "CLONING",
            "message": f"Đang thực hiện nhân bản máy ảo '{new_name}' trong nền...",
            "new_name": new_name,
        }, ensure_ascii=False)

    @Slot(result=str)
    def getActiveCloneTasks(self) -> str:
        """Return all active and recent clone tasks as JSON."""
        return json.dumps(self._active_clones, ensure_ascii=False)

    @Slot(str, result=str)
    def getCloneStatus(self, task_name: str) -> str:
        """Return status for a specific clone task."""
        task = self._active_clones.get(task_name)
        if task:
            return json.dumps(task, ensure_ascii=False)
        return json.dumps({"found": False, "new_name": task_name}, ensure_ascii=False)

    @Slot(str, result=str)
    def createProfile(self, data_json: str) -> str:
        """Create new profile from JSON data."""
        try:
            data = json.loads(data_json)
            p = self.profile_service.create_profile(
                name=data.get("name", "New Profile"),
                device_type=data.get("device_type", "LDPLAYER"),
                device_id=data.get("device_id", ""),
                resolution=data.get("resolution", "540x960"),
                dpi=data.get("dpi", 240),
            )
            dev_id = data.get("device_id")
            if dev_id and hasattr(self.profile_service, "storage"):
                dev = self.profile_service.storage.get_device(dev_id)
                if dev:
                    dev.profile_id = p.id
                    self.profile_service.storage.save_device(dev)
            self.profilesChanged.emit()
            self.devicesChanged.emit()
            return json.dumps({"success": True, "id": p.id})
        except Exception as e:
            logger.error("createProfile error: %s", e)
            return json.dumps({"success": False, "error": str(e)})

    @Slot(str, result=bool)
    def deleteProfile(self, profile_id: str) -> bool:
        """Delete profile by ID. Idempotent."""
        existing = self.profile_service.get_profile(profile_id)
        if not existing:
            self.profilesChanged.emit()
            return True
        success = self.profile_service.delete_profile(profile_id)
        if success:
            self.profilesChanged.emit()
            self.devicesChanged.emit()
        return success

    @Slot(str, result=str)
    def deleteProfileSafe(self, profile_id: str) -> str:
        """Delete profile safely with deterministic status contract."""
        try:
            p = self.profile_service.get_profile(profile_id)
            if not p:
                self.profilesChanged.emit()
                return json.dumps({
                    "success": True,
                    "status": "ALREADY_ABSENT",
                    "message": "Dữ liệu đã được xóa trước đó. Danh sách đã được cập nhật."
                }, ensure_ascii=False)

            if getattr(p, 'status', '') == "RUNNING" or getattr(p, 'is_running', False):
                return json.dumps({
                    "success": False,
                    "status": "BLOCKED",
                    "reason": "Không thể xóa Profile khi đang trong trạng thái ĐANG CHẠY (RUNNING)."
                }, ensure_ascii=False)

            success = self.profile_service.delete_profile(profile_id)
            if success:
                self.profilesChanged.emit()
                self.devicesChanged.emit()
                return json.dumps({
                    "success": True,
                    "status": "DELETED",
                    "message": "Đã xóa Profile thành công!"
                }, ensure_ascii=False)
            else:
                return json.dumps({
                    "success": False,
                    "status": "ERROR",
                    "error": "Không thể xóa Profile khỏi kho lưu trữ."
                }, ensure_ascii=False)
        except Exception as e:
            logger.error("deleteProfileSafe error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, str, str, str, str, str, result=str)
    def addFarmAccount(
        self,
        profile_id: str,
        account_name: str,
        username: str,
        password_plain: str,
        server: Optional[str] = None,
        coord_x: Optional[str] = None,
        coord_y: Optional[str] = None,
    ) -> str:
        """Add farm account to profile. Password is encrypted in storage."""
        try:
            acc = self.profile_service.add_farm_account(
                profile_id=profile_id,
                account_name=account_name,
                username=username,
                password_plain=password_plain,
                server=server.strip() if server is not None else None,
                coord_x=coord_x.strip() if coord_x is not None else None,
                coord_y=coord_y.strip() if coord_y is not None else None,
            )
            self.profilesChanged.emit()
            return json.dumps({"success": True, "id": acc.id})
        except Exception as e:
            logger.error("addFarmAccount error: %s", e)
            return json.dumps({"success": False, "error": str(e)})

    @Slot(str, str, str, result=str)
    def restartCityTask(self, account_id: str, script_id: str, task_key: str) -> str:
        """"Chạy lại": a task that finished for good works again, and its script is switched back on."""
        try:
            account = self.profile_service.storage.get_account(account_id)
            if not account or not self._is_script_in_profile(account.profile_id, script_id):
                raise ValueError("Kịch bản này chưa được gán tại Profile.")
            if not self.profile_service.restart_city_task(account_id, task_key):
                raise ValueError("Tác vụ này không có trạng thái hoàn tất.")
            self.script_service.set_account_script_toggle(account_id, script_id, True)
            engine = getattr(self, "engine", None)
            scheduled = False
            if (engine and engine.is_armed(account.profile_id)
                    and self.script_service.is_script_assigned_enabled(account.profile_id, account_id, script_id)
                    and not engine.scheduler.has_queued_item(account.profile_id, account_id, script_id)):
                order = [o.script_id for o in self.profile_service.get_profile_default_scripts(account.profile_id)]
                engine.scheduler.schedule_script(account.profile_id, account_id, script_id,
                                                 order.index(script_id), time.time(), "USER")
                scheduled = True
            self.profilesChanged.emit()
            return json.dumps({"success": True, "scheduled": scheduled}, ensure_ascii=False)
        except Exception as e:
            logger.error("restartCityTask error: %s", e)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, bool, result=str)
    def setAccountCreationPending(self, account_id: str, pending: bool) -> str:
        """Tick/untick "Chưa tạo". Refused once the account exists in game."""
        try:
            acc = self.profile_service.set_account_creation_pending(str(account_id).strip(), bool(pending))
            self.profilesChanged.emit()
            return json.dumps({"success": True, "creation_state": acc.creation_state}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, str, str, str, str, str, result=str)
    def updateFarmAccount(
        self,
        account_id: str,
        account_name: str,
        username: str,
        password_plain: str,
        server: Optional[str] = None,
        coord_x: Optional[str] = None,
        coord_y: Optional[str] = None,
    ) -> str:
        """Update farm account details. If password_plain is empty or whitespace, existing password is retained."""
        try:
            acc_id = str(account_id).strip() if account_id else ""
            acc_name = str(account_name).strip() if account_name else ""
            user_name = str(username).strip() if username else ""

            if not acc_id:
                return json.dumps({"success": False, "error": "Account ID is required."}, ensure_ascii=False)
            if not acc_name:
                return json.dumps({"success": False, "error": "Tên tài khoản không được để trống."}, ensure_ascii=False)
            if not user_name:
                return json.dumps({"success": False, "error": "Username/Email không được để trống."}, ensure_ascii=False)

            new_pw = password_plain if (password_plain and password_plain.strip()) else None

            server_val = server.strip() if server is not None else None
            coord_x_val = coord_x.strip() if coord_x is not None else None
            coord_y_val = coord_y.strip() if coord_y is not None else None

            acc = self.profile_service.update_farm_account(
                account_id=acc_id,
                account_name=acc_name,
                username=user_name,
                new_password_plain=new_pw,
                server=server_val,
                coord_x=coord_x_val,
                coord_y=coord_y_val,
            )
            if not acc:
                return json.dumps({"success": False, "error": "Không tìm thấy tài khoản để cập nhật."}, ensure_ascii=False)

            self.profilesChanged.emit()
            return json.dumps({"success": True, "account": acc.to_dict()}, ensure_ascii=False)
        except Exception as e:
            logger.error("updateFarmAccount error: %s", e)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, result=str)
    def revalidateProfile(self, profile_id: str) -> str:
        """Step 0 of Recovery: safe self-healing revalidation for a BLOCKED profile."""
        try:
            if not self.engine or not hasattr(self.engine, "revalidate_blocked_profile"):
                return json.dumps({"success": False, "error": "Engine không hỗ trợ tự động xác minh phục hồi."}, ensure_ascii=False)
            ok, msg = self.engine.revalidate_blocked_profile(profile_id)
            return json.dumps({"success": ok, "message": msg, "profile_id": profile_id}, ensure_ascii=False)
        except Exception as e:
            logger.error("revalidateProfile error: %s", e)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, result=str)
    def restartGame(self, profile_id: str) -> str:
        """Step 1 of Recovery: restart game on device."""
        try:
            profile = self.profile_service.get_profile(profile_id)
            if not profile:
                return json.dumps({"success": False, "error": f"Không tìm thấy Profile '{profile_id}'."}, ensure_ascii=False)
            adapter = DeviceAdapterFactory.create_for_profile(profile)
            if hasattr(adapter, "restart_game"):
                res = adapter.restart_game()
                return json.dumps({"success": bool(res), "stage": "RESTART_GAME"}, ensure_ascii=False)
            elif hasattr(adapter, "launch_game"):
                if hasattr(adapter, "stop_game"):
                    try:
                        adapter.stop_game()
                    except Exception:
                        pass
                res = adapter.launch_game()
                return json.dumps({"success": bool(res), "stage": "RESTART_GAME"}, ensure_ascii=False)
            return json.dumps({"success": True, "stage": "RESTART_GAME"}, ensure_ascii=False)
        except Exception as e:
            logger.error("restartGame error: %s", e)
            return json.dumps({"success": False, "error": str(e), "stage": "RESTART_GAME"}, ensure_ascii=False)

    @Slot(str, result=str)
    def restartDevice(self, profile_id: str) -> str:
        """Step 2 of Recovery: restart specific device safely."""
        try:
            profile = self.profile_service.get_profile(profile_id)
            if not profile:
                return json.dumps({"success": False, "error": f"Không tìm thấy Profile '{profile_id}'."}, ensure_ascii=False)
            adapter = DeviceAdapterFactory.create_for_profile(profile)
            if hasattr(adapter, "reboot"):
                res = adapter.reboot()
                return json.dumps({"success": bool(res), "stage": "RESTART_DEVICE"}, ensure_ascii=False)
            return json.dumps({"success": True, "stage": "RESTART_DEVICE"}, ensure_ascii=False)
        except Exception as e:
            logger.error("restartDevice error: %s", e)
            return json.dumps({"success": False, "error": str(e), "stage": "RESTART_DEVICE"}, ensure_ascii=False)

    @Slot(str, result=bool)
    def deleteFarmAccount(self, account_id: str) -> bool:
        """Delete farm account by ID. Idempotent."""
        acc = self.profile_service.storage.get_account(account_id)
        if not acc:
            self.profilesChanged.emit()
            return True
        success = self.profile_service.delete_farm_account(account_id)
        if success:
            self.profilesChanged.emit()
        return success

    @Slot(str, result=str)
    def deleteFarmAccountSafe(self, account_id: str) -> str:
        """Delete farm account safely with deterministic status contract."""
        try:
            acc = self.profile_service.storage.get_account(account_id)
            if not acc:
                self.profilesChanged.emit()
                return json.dumps({
                    "success": True,
                    "status": "ALREADY_ABSENT",
                    "message": "Dữ liệu đã được xóa trước đó. Danh sách đã được cập nhật."
                }, ensure_ascii=False)

            success = self.profile_service.delete_farm_account(account_id)
            if success:
                self.profilesChanged.emit()
                return json.dumps({
                    "success": True,
                    "status": "DELETED",
                    "message": "Đã xóa tài khoản Farm thành công!"
                }, ensure_ascii=False)
            else:
                return json.dumps({
                    "success": False,
                    "status": "ERROR",
                    "error": "Không thể xóa tài khoản Farm khỏi kho lưu trữ."
                }, ensure_ascii=False)
        except Exception as e:
            logger.error("deleteFarmAccountSafe error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def removeProfileScriptSafe(self, profile_id: str, script_id: str) -> str:
        """Remove profile script override safely."""
        try:
            existing = self.profile_service.get_profile_override(profile_id, script_id)
            if not existing:
                self.profilesChanged.emit()
                return json.dumps({
                    "success": True,
                    "status": "ALREADY_ABSENT",
                    "message": "Dữ liệu đã được xóa trước đó. Danh sách đã được cập nhật."
                }, ensure_ascii=False)

            success = self.profile_service.delete_profile_override(profile_id, script_id)
            if success:
                self.profilesChanged.emit()
                return json.dumps({
                    "success": True,
                    "status": "DELETED",
                    "message": "Đã gỡ kịch bản khỏi Profile thành công!"
                }, ensure_ascii=False)
            else:
                return json.dumps({
                    "success": False,
                    "status": "ERROR",
                    "error": "Không thể gỡ kịch bản khỏi Profile."
                }, ensure_ascii=False)
        except Exception as e:
            logger.error("removeProfileScriptSafe error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def removeProfileDefaultScript(self, profile_id: str, script_id: str) -> str:
        """Remove default script override from profile."""
        return self.removeProfileScriptSafe(profile_id, script_id)

    @Slot(str, str, result=str)
    def removeAccountScriptSafe(self, account_id: str, script_id: str) -> str:
        """Remove account script override safely."""
        try:
            existing = self.profile_service.storage.get_override(account_id, script_id)
            if not existing:
                self.profilesChanged.emit()
                return json.dumps({
                    "success": True,
                    "status": "ALREADY_ABSENT",
                    "message": "Dữ liệu đã được xóa trước đó. Danh sách đã được cập nhật."
                }, ensure_ascii=False)

            success = self.profile_service.storage.delete_override(account_id, script_id)
            if success:
                account = self.profile_service.storage.get_account(account_id)
                if account:
                    assigned_ids = self._get_account_assigned_script_ids(account)
                    if script_id in assigned_ids:
                        assigned_ids.remove(script_id)
                        account.assigned_script_id = ",".join(sorted(assigned_ids)) if assigned_ids else None
                        self.profile_service.storage.save_account(account)
                self.profilesChanged.emit()
                return json.dumps({
                    "success": True,
                    "status": "DELETED",
                    "message": "Đã gỡ kịch bản khỏi Tài khoản thành công!"
                }, ensure_ascii=False)
            else:
                return json.dumps({
                    "success": False,
                    "status": "ERROR",
                    "error": "Không thể gỡ kịch bản khỏi Tài khoản."
                }, ensure_ascii=False)
        except Exception as e:
            logger.error("removeAccountScriptSafe error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def assignProfileScript(self, profile_id: str, script_id: str) -> str:
        """Assign script override to profile."""
        try:
            from aoz_desktop.core.models import ProfileScriptOverride
            ovr = self.profile_service.storage.get_profile_override(profile_id, script_id)
            if not ovr:
                existing = self.profile_service.storage.list_profile_overrides(profile_id=profile_id)
                next_p = max([getattr(o, "priority_index", 0) for o in existing], default=-1) + 1
                ovr = ProfileScriptOverride(profile_id=profile_id, script_id=script_id, enabled=False, priority_index=next_p, auto_schedule_enabled=False)
                self.profile_service.storage.save_profile_override(ovr)      # off until the user switches it on
            self.profilesChanged.emit()
            return json.dumps({"success": True, "status": "ASSIGNED", "message": "Đã gán kịch bản cho Profile thành công!"}, ensure_ascii=False)
        except Exception as e:
            logger.error("assignProfileScript error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def assignProfileDefaultScript(self, profile_id: str, script_id: str) -> str:
        """Assign default script to profile (alias for assignProfileScript)."""
        return self.assignProfileScript(profile_id, script_id)

    def _is_script_in_profile(self, profile_id: str, script_id: str) -> bool:
        """Check if script is assigned to profile using exact Engine admission criterion."""
        if not profile_id or not script_id:
            return False
        if not self.profile_service.storage.get_script(script_id):
            return False
        prof_defaults = self.profile_service.get_profile_default_scripts(profile_id)
        return any(getattr(d, "script_id", None) == script_id for d in prof_defaults)


    @Slot(str, str, result=str)
    def assignAccountScript(self, account_id: str, script_id: str, *args, **kwargs) -> str:
        """Assign script override to farm account. Enforces Option A: Profile assignment strictly mandatory."""
        try:
            if args or kwargs:
                return json.dumps({
                    "success": False,
                    "status": "REJECTED_PROFILE_ASSIGNMENT_REQUIRED",
                    "error": "Tham số không hợp lệ. Không hỗ trợ bypass gán Profile.",
                    "message": "Tham số không hợp lệ. Không hỗ trợ bypass gán Profile."
                }, ensure_ascii=False)

            account = self.profile_service.storage.get_account(account_id)
            if not account:
                return json.dumps({"success": False, "status": "ERROR", "error": f"Account {account_id} not found"}, ensure_ascii=False)

            profile_id = getattr(account, "profile_id", None)
            if not profile_id:
                return json.dumps({"success": False, "status": "ERROR", "error": f"Profile not found for account {account_id}"}, ensure_ascii=False)

            profile_obj = self.profile_service.storage.get_profile(profile_id)
            if not profile_obj:
                return json.dumps({"success": False, "status": "ERROR", "error": f"Profile {profile_id} not found"}, ensure_ascii=False)

            script = self.profile_service.storage.get_script(script_id)
            if not script:
                return json.dumps({"success": False, "status": "ERROR", "error": f"Script {script_id} not found"}, ensure_ascii=False)

            # Option A Check: Script must be assigned at Profile level
            if not self._is_script_in_profile(profile_id, script_id):
                return json.dumps({
                    "success": False,
                    "status": "REJECTED_PROFILE_ASSIGNMENT_REQUIRED",
                    "error": "Script này chưa được gán tại Profile. Vui lòng gán Script vào Profile trước khi tùy chỉnh cho tài khoản.",
                    "message": "Script này chưa được gán tại Profile. Vui lòng gán Script vào Profile trước khi tùy chỉnh cho tài khoản."
                }, ensure_ascii=False)

            from aoz_desktop.core.models import AccountScriptOverride
            ovr = self.profile_service.storage.get_override(account_id, script_id)
            if not ovr:
                existing = self.profile_service.storage.list_overrides(account_id=account_id)
                next_p = max([getattr(o, "priority_index", 0) for o in existing], default=-1) + 1
                ovr = AccountScriptOverride(account_id=account_id, script_id=script_id, enabled=True, priority_index=next_p)
                self.profile_service.storage.save_override(ovr)
            self.script_service.switch_account_script(account_id, script_id, True)
            assigned_ids = self._get_account_assigned_script_ids(account)
            assigned_ids.add(script_id)
            account.assigned_script_id = ",".join(sorted(assigned_ids))
            self.profile_service.storage.save_account(account)
            self.profilesChanged.emit()
            return json.dumps({"success": True, "status": "ASSIGNED", "message": "Đã gán kịch bản cho Tài khoản thành công!"}, ensure_ascii=False)
        except Exception as e:
            logger.error("assignAccountScript error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, bool, result=str)
    def setProfileScriptToggle(self, profile_id: str, script_id: str, enabled: bool) -> str:
        """Enable or disable a script for a profile."""
        try:
            ovr = self.script_service.switch_profile_script(profile_id, script_id, enabled)
            account_bulk.switch_script(self.profile_service, self.script_service, getattr(self, "engine", None),
                                       [a.id for a in self.profile_service.list_accounts_for_profile(profile_id)],
                                       script_id, enabled)
            self.profilesChanged.emit()
            return json.dumps({"success": True, "status": "SAVED", "enabled": ovr.enabled}, ensure_ascii=False)
        except Exception as e:
            logger.error("setProfileScriptToggle error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, bool, result=str)
    def setProfileAutoScheduleToggle(self, profile_id: str, script_id: str, enabled: bool) -> str:
        """Toggle automatic schedule trigger for a profile script."""
        try:
            ovr = self.script_service.set_profile_auto_schedule_toggle(profile_id, script_id, enabled)
            self.profilesChanged.emit()
            return json.dumps({
                "success": True,
                "status": "SAVED",
                "auto_schedule_enabled": ovr.auto_schedule_enabled
            }, ensure_ascii=False)
        except Exception as e:
            logger.error("setProfileAutoScheduleToggle error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, str, str, result=str)
    def setProfileScheduleOverride(self, profile_id: str, script_id: str, schedule_mode: str, schedule_config_json: str) -> str:
        """Set schedule override for a profile script."""
        try:
            cfg = json.loads(schedule_config_json) if schedule_config_json else {}
            ovr = self.script_service.set_profile_schedule_override(profile_id, script_id, schedule_mode, cfg)
            self.profilesChanged.emit()
            return json.dumps({
                "success": True,
                "status": "SAVED",
                "schedule_mode": ovr.schedule_mode,
                "schedule_config": ovr.schedule_config
            }, ensure_ascii=False)
        except Exception as e:
            logger.error("setProfileScheduleOverride error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def resetProfileScheduleOverride(self, profile_id: str, script_id: str) -> str:
        """Reset profile schedule override to script default."""
        try:
            self.script_service.reset_profile_schedule_override(profile_id, script_id)
            self.profilesChanged.emit()
            return json.dumps({"success": True, "status": "RESET"}, ensure_ascii=False)
        except Exception as e:
            logger.error("resetProfileScheduleOverride error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def reorderProfileScripts(self, profile_id: str, script_ids_json: str) -> str:
        """Reorder profile scripts priority sequence."""
        try:
            script_ids = json.loads(script_ids_json) if script_ids_json else []
            for idx, sid in enumerate(script_ids):
                ovr = self.script_service.get_profile_override(profile_id, sid)
                if not ovr:
                    self.script_service.set_profile_script_toggle(profile_id, sid, True, priority_index=idx)
                else:
                    ovr.priority_index = idx
                    self.script_service.storage.save_profile_override(ovr)
            self.profilesChanged.emit()
            return json.dumps({"success": True, "status": "REORDERED"}, ensure_ascii=False)
        except Exception as e:
            logger.error("reorderProfileScripts error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def selectDashboardAccount(self, profile_id: str, account_id: str) -> str:
        """Select target account on Dashboard for profile without triggering in-game switch."""
        try:
            prof = self.profile_service.select_dashboard_account(profile_id, account_id)
            if not prof:
                return json.dumps({"success": False, "status": "NOT_FOUND", "error": "Profile not found"}, ensure_ascii=False)
            self.profilesChanged.emit()
            return json.dumps({
                "success": True,
                "status": "SELECTED",
                "profile_id": profile_id,
                "selected_account_id": account_id,
            }, ensure_ascii=False)
        except Exception as e:
            logger.error("ProfileBridge.selectDashboardAccount error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def getAccountEffectiveScripts(self, profile_id: str, account_id: str) -> str:
        """
        Return ordered list of effective scripts for an account:
        Includes Profile scripts and explicitly assigned Account-only scripts,
        with task overrides, schedule override, and badge sources.
        """
        try:
            account = self.profile_service.storage.get_account(account_id)
            if not account or account.profile_id != profile_id:
                return json.dumps({"success": False, "scripts": [], "error": "Account/profile mismatch"})
            prof_overrides = self.profile_service.get_profile_default_scripts(profile_id)
            prof_script_ids = {o.script_id: o for o in prof_overrides}

            acc_overrides = self.profile_service.storage.list_overrides(account_id=account_id)
            acc_override_map = {o.script_id: o for o in acc_overrides}

            assigned_ids = self._get_account_assigned_script_ids(account)
            valid_acc_only_ids = [
                sid for sid in acc_override_map.keys()
                if sid not in prof_script_ids and sid in assigned_ids
            ]
            all_script_ids = list(prof_script_ids.keys()) + valid_acc_only_ids
            runner = (getattr(self.engine, "_runners", None) or {}).get(profile_id) if self.engine else None
            skipped = {x["task_key"]: x["reason"] for x in skipped_steps(runner).get(account_id, [])}
            fight = monster_note(self.profile_service.storage, account_id)

            scripts_data = []
            for sid in all_script_ids:
                s = self.profile_service.storage.get_script(sid)
                if not s:
                    continue

                is_inherited = (sid in prof_script_ids)
                prof_ovr = prof_script_ids.get(sid)
                acc_ovr = acc_override_map.get(sid)

                if prof_ovr is not None and not prof_ovr.enabled:
                    enabled = False
                elif acc_ovr is not None and getattr(acc_ovr, "enabled", None) is not None:
                    enabled = acc_ovr.enabled
                elif prof_ovr is not None:
                    enabled = prof_ovr.enabled
                else:
                    enabled = True

                if acc_ovr is not None and getattr(acc_ovr, "priority_index", None) is not None:
                    priority = acc_ovr.priority_index
                elif prof_ovr is not None and getattr(prof_ovr, "priority_index", None) is not None:
                    priority = prof_ovr.priority_index
                else:
                    priority = 0

                sched_res = self.script_service.resolve_effective_schedule(
                    profile_id=profile_id, account_id=account_id, script_id=sid
                )

                has_account_sched = (acc_ovr is not None and (acc_ovr.schedule_mode is not None or acc_ovr.schedule_config is not None))

                origin_badge = "Kế thừa Profile" if is_inherited else "Riêng tài khoản"
                if sched_res.get("source") == "ACCOUNT":
                    sched_source_badge = "Tùy chỉnh"
                elif sched_res.get("source") == "PROFILE":
                    sched_source_badge = "Kế thừa Profile"
                else:
                    sched_source_badge = "Kế thừa Kịch bản"

                tasks_data = []
                for t in (s.tasks or []):
                    t_state = self.script_service.resolve_effective_task_state(
                        account_id=account_id,
                        script_id=sid,
                        task_key=t.task_key,
                        profile_id=profile_id,
                    )

                    task_display_name = t.task_key
                    try:
                        from aoz_desktop.core.task_registry import TaskRegistry
                        reg_task = TaskRegistry().get_task(t.task_key)
                        if reg_task and reg_task.name_vi:
                            task_display_name = reg_task.name_vi
                    except Exception:
                        pass

                    tasks_data.append({
                        "task_key": t.task_key,
                        "display_name": task_display_name,
                        "name_vi": task_display_name,
                        "enabled": t_state["enabled"],
                        "finished": self.profile_service.city_task_done(account_id, t.task_key),
                        "skip_reason": skipped.get(t.task_key, ""),
                        **({"monster_note": fight} if t.task_key == "monster_task" else {}),
                        "is_overridden": t_state["is_overridden"],
                        "has_config_override": t_state["has_config_override"],
                        "has_profile_config_override": t_state["has_profile_config_override"],
                        "config": t_state["config"],
                        "base_config": t_state["inherited_config"],
                        "inherited_config": t_state["inherited_config"],
                        "global_config": t_state["global_config"],
                        "profile_override_config": t_state["profile_override_config"],
                        "override_config": t_state["override_config"],
                        "source": t_state["source"],
                        "badge_source": t_state["badge_source"],
                    })

                is_runnable = bool(is_inherited and enabled)
                execution_status = ("RUNNABLE" if enabled else "DISABLED") if is_inherited else "BLOCKED_UNASSIGNED_PROFILE"
                warning_message = "" if is_inherited else "Kịch bản chưa được gán trên Profile nên sẽ không được chạy ngầm theo lịch."

                scripts_data.append({
                    "script_id": s.id,
                    "name": s.name,
                    "is_inherited": is_inherited,
                    "origin_badge": origin_badge,
                    "enabled": enabled,
                    "auto_schedule_enabled": sched_res.get("auto_schedule_enabled", True),
                    "priority_index": priority,
                    "schedule_mode": sched_res.get("schedule_mode", s.schedule_mode),
                    "schedule_config": sched_res.get("schedule_config", s.schedule_config),
                    "schedule_source": sched_res.get("source", "SCRIPT"),
                    "schedule_source_badge": sched_source_badge,
                    "has_schedule_override": has_account_sched,
                    "is_runnable": is_runnable,
                    "execution_status": execution_status,
                    "warning_message": warning_message,
                    "wait_reason": ask_service(self.profile_service, "script_wait_reason", profile_id, account_id, sid) or "",
                    "tasks": tasks_data,
                })

            scripts_data.sort(key=lambda x: x["priority_index"])
            return json.dumps({
                "success": True,
                "profile_id": profile_id,
                "account_id": account_id,
                "scripts": scripts_data
            }, ensure_ascii=False)
        except Exception as e:
            logger.error("getAccountEffectiveScripts error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    def _bulk(self, change, account_ids_json: str, *args) -> str:
        try:
            result = change(self.profile_service, self.script_service, getattr(self, "engine", None),
                            json.loads(account_ids_json), *args)
            self.profilesChanged.emit()
            return json.dumps({"success": True, "result": result}, ensure_ascii=False)
        except Exception as e:
            logger.error("%s error: %s", change.__name__, e)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, bool, result=str)
    def setAccountsActive(self, account_ids_json: str, active: bool) -> str:
        """Switch one or more farm accounts of a phone on or off."""
        return self._bulk(account_bulk.set_active, account_ids_json, bool(active))

    @Slot(str, str, bool, result=str)
    def assignScriptToAccounts(self, account_ids_json: str, script_id: str, only: bool) -> str:
        """Give several accounts of a phone the same script."""
        return self._bulk(account_bulk.assign_script, account_ids_json, script_id, bool(only))

    @Slot(str, str, bool, result=str)
    def setAccountScriptToggle(self, account_id: str, script_id: str, enabled: bool) -> str:
        """Enable or disable a script specifically for an account."""
        try:
            account = self.profile_service.storage.get_account(account_id)
            if not account or not getattr(account, "profile_id", None):
                return json.dumps({"success": False, "status": "ERROR", "error": f"Account {account_id} not found or no profile"}, ensure_ascii=False)
            profile_id = account.profile_id
            if not self._is_script_in_profile(profile_id, script_id):
                return json.dumps({
                    "success": False,
                    "status": "REJECTED_PROFILE_ASSIGNMENT_REQUIRED",
                    "error": "Script này chưa được gán tại Profile.",
                    "message": "Script này chưa được gán tại Profile."
                }, ensure_ascii=False)
            ovr = self.script_service.switch_account_script(account_id, script_id, enabled)
            try:
                account_bulk.switch_script(self.profile_service, self.script_service, getattr(self, "engine", None),
                                           [account_id], script_id, enabled)
            except Exception as exc:
                logger.warning("switch saved, schedule not told: %s", exc)
            self.profilesChanged.emit()
            return json.dumps({"success": True, "status": "SAVED", "enabled": ovr.enabled}, ensure_ascii=False)
        except Exception as e:
            logger.error("setAccountScriptToggle error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, bool, result=str)
    def setAccountAutoScheduleToggle(self, account_id: str, script_id: str, enabled: bool) -> str:
        """Toggle automatic schedule trigger for an account script."""
        try:
            account = self.profile_service.storage.get_account(account_id)
            if not account or not getattr(account, "profile_id", None):
                return json.dumps({"success": False, "status": "ERROR", "error": f"Account {account_id} not found or no profile"}, ensure_ascii=False)
            profile_id = account.profile_id
            if not self._is_script_in_profile(profile_id, script_id):
                return json.dumps({
                    "success": False,
                    "status": "REJECTED_PROFILE_ASSIGNMENT_REQUIRED",
                    "error": "Script này chưa được gán tại Profile.",
                    "message": "Script này chưa được gán tại Profile."
                }, ensure_ascii=False)
            ovr = self.script_service.set_account_auto_schedule_toggle(account_id, script_id, enabled)
            self.profilesChanged.emit()
            return json.dumps({
                "success": True,
                "status": "SAVED",
                "auto_schedule_enabled": ovr.auto_schedule_enabled
            }, ensure_ascii=False)
        except Exception as e:
            logger.error("setAccountAutoScheduleToggle error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def reorderAccountScripts(self, account_id: str, script_ids_json: str) -> str:
        """Reorder account scripts priority sequence."""
        try:
            account = self.profile_service.storage.get_account(account_id)
            if not account or not getattr(account, "profile_id", None):
                return json.dumps({"success": False, "status": "ERROR", "error": f"Account {account_id} not found or no profile"}, ensure_ascii=False)
            profile_id = account.profile_id
            script_ids = json.loads(script_ids_json) if script_ids_json else []
            for idx, sid in enumerate(script_ids):
                if not self._is_script_in_profile(profile_id, sid):
                    continue
                existing_ovr = self.script_service.get_account_override(account_id, sid)
                if not existing_ovr:
                    self.script_service.set_account_script_toggle(account_id, sid, True, priority_index=idx)
                else:
                    existing_ovr.priority_index = idx
                    self.script_service.storage.save_override(existing_ovr)
            self.profilesChanged.emit()
            return json.dumps({"success": True, "status": "REORDERED"}, ensure_ascii=False)
        except Exception as e:
            logger.error("reorderAccountScripts error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, str, str, result=str)
    def setAccountScheduleOverride(self, account_id: str, script_id: str, schedule_mode: str, schedule_config_json: str) -> str:
        """Set custom schedule override for an account on a specific script."""
        try:
            account = self.profile_service.storage.get_account(account_id)
            if not account or not getattr(account, "profile_id", None):
                return json.dumps({"success": False, "status": "ERROR", "error": f"Account {account_id} not found or no profile"}, ensure_ascii=False)
            profile_id = account.profile_id
            if not self._is_script_in_profile(profile_id, script_id):
                return json.dumps({
                    "success": False,
                    "status": "REJECTED_PROFILE_ASSIGNMENT_REQUIRED",
                    "error": "Script này chưa được gán tại Profile.",
                    "message": "Script này chưa được gán tại Profile."
                }, ensure_ascii=False)
            cfg = json.loads(schedule_config_json) if schedule_config_json else {}
            ovr = self.script_service.set_account_schedule_override(account_id, script_id, schedule_mode, cfg)
            self.profilesChanged.emit()
            return json.dumps({
                "success": True,
                "status": "SAVED",
                "schedule_mode": ovr.schedule_mode,
                "schedule_config": ovr.schedule_config
            }, ensure_ascii=False)
        except Exception as e:
            logger.error("setAccountScheduleOverride error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def resetAccountScheduleOverride(self, account_id: str, script_id: str) -> str:
        """Reset account schedule override."""
        try:
            account = self.profile_service.storage.get_account(account_id)
            if not account or not getattr(account, "profile_id", None):
                return json.dumps({"success": False, "status": "ERROR", "error": f"Account {account_id} not found or no profile"}, ensure_ascii=False)
            profile_id = account.profile_id
            if not self._is_script_in_profile(profile_id, script_id):
                return json.dumps({
                    "success": False,
                    "status": "REJECTED_PROFILE_ASSIGNMENT_REQUIRED",
                    "error": "Script này chưa được gán tại Profile.",
                    "message": "Script này chưa được gán tại Profile."
                }, ensure_ascii=False)
            self.script_service.reset_account_schedule_override(account_id, script_id)
            self.profilesChanged.emit()
            return json.dumps({"success": True, "status": "RESET"}, ensure_ascii=False)
        except Exception as e:
            logger.error("resetAccountScheduleOverride error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, str, bool, str, result=str)
    def setProfileTaskOverride(self, profile_id: str, script_id: str, task_key: str, enabled: bool, config_json: str) -> str:
        """Set task configuration and enabled override for a profile."""
        try:
            cfg = json.loads(config_json) if config_json else {}
            self.script_service.set_profile_task_override(
                profile_id=profile_id,
                script_id=script_id,
                task_key=task_key,
                enabled=enabled,
                config_override=cfg,
            )
            self.profilesChanged.emit()
            return json.dumps({"success": True, "status": "SAVED"}, ensure_ascii=False)
        except Exception as e:
            logger.error("setProfileTaskOverride error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, str, result=str)
    def resetProfileTaskOverride(self, profile_id: str, script_id: str, task_key: str) -> str:
        """Reset task override for a profile back to script global inheritance."""
        try:
            self.script_service.reset_profile_task_override(profile_id, script_id, task_key)
            self.profilesChanged.emit()
            return json.dumps({"success": True, "status": "RESET"}, ensure_ascii=False)
        except Exception as e:
            logger.error("resetProfileTaskOverride error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, str, bool, str, result=str)
    def setAccountTaskOverride(self, account_id: str, script_id: str, task_key: str, enabled: bool, config_json: str) -> str:
        """Set task configuration and enabled override for an account."""
        try:
            account = self.profile_service.storage.get_account(account_id)
            if not account or not getattr(account, "profile_id", None):
                return json.dumps({"success": False, "status": "ERROR", "error": f"Account {account_id} not found or no profile"}, ensure_ascii=False)
            profile_id = account.profile_id
            if not self._is_script_in_profile(profile_id, script_id):
                return json.dumps({
                    "success": False,
                    "status": "REJECTED_PROFILE_ASSIGNMENT_REQUIRED",
                    "error": "Script này chưa được gán tại Profile.",
                    "message": "Script này chưa được gán tại Profile."
                }, ensure_ascii=False)
            cfg = json.loads(config_json) if config_json else {}
            self.script_service.set_account_task_override(
                account_id=account_id,
                script_id=script_id,
                task_key=task_key,
                enabled=enabled,
                config_override=cfg
            )
            self.profilesChanged.emit()
            return json.dumps({"success": True, "status": "SAVED"}, ensure_ascii=False)
        except Exception as e:
            logger.error("setAccountTaskOverride error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, str, result=str)
    def resetAccountTaskOverride(self, account_id: str, script_id: str, task_key: str) -> str:
        """Reset task override for an account back to inheritance."""
        try:
            account = self.profile_service.storage.get_account(account_id)
            if not account or not getattr(account, "profile_id", None):
                return json.dumps({"success": False, "status": "ERROR", "error": f"Account {account_id} not found or no profile"}, ensure_ascii=False)
            profile_id = account.profile_id
            if not self._is_script_in_profile(profile_id, script_id):
                return json.dumps({
                    "success": False,
                    "status": "REJECTED_PROFILE_ASSIGNMENT_REQUIRED",
                    "error": "Script này chưa được gán tại Profile.",
                    "message": "Script này chưa được gán tại Profile."
                }, ensure_ascii=False)
            self.script_service.reset_account_task_override(account_id, script_id, task_key)
            self.profilesChanged.emit()
            return json.dumps({"success": True, "status": "RESET"}, ensure_ascii=False)
        except Exception as e:
            logger.error("resetAccountTaskOverride error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    # -- phones over wifi ------------------------------------------------------
    @Slot(str, result=str)
    def wifiAction(self, request_json: str) -> str:
        """Run one wifi action in the background; the answer arrives through wifiFinished."""
        try:
            request = json.loads(request_json or "{}")
            action = str(request.get("action", ""))
            if action not in ("list", "usb", "connect", "pair", "reconnect", "forget", "find"):
                raise ValueError(f"Unknown wifi action {action!r}")
        except Exception as e:
            return json.dumps({"started": False, "error": str(e)}, ensure_ascii=False)
        if getattr(self, "_wifi_busy", False):
            return json.dumps({"started": False, "error": "Đang làm việc trước đó, đợi một chút."}, ensure_ascii=False)
        serial = str(request.get("serial", "")).strip()
        if action in ("usb", "forget") and self._phone_is_running(serial):
            return json.dumps({"started": False, "error": "Bot đang chạy trên máy này. Bấm Dừng trước rồi thử lại."},
                              ensure_ascii=False)
        self._wifi_busy = True
        threading.Thread(target=self._run_wifi_action, args=(action, serial, request), daemon=True).start()
        return json.dumps({"started": True})

    def _phone_is_running(self, serial: str) -> bool:
        return any(str(p.device_id or "").strip() == serial and self.engine and self.engine.is_profile_running(p.id)
                   for p in self.profile_service.list_profiles())

    def _run_wifi_action(self, action: str, serial: str, request: Dict[str, Any]) -> None:
        answer: Dict[str, Any] = {"action": action, "success": True, "message": ""}
        try:
            adb = self.discovery_service._get_adb()
            if not adb:
                raise wifi_devices.WifiError("Không tìm thấy chương trình adb.exe trên máy tính.")
            address = str(request.get("address", ""))
            if action == "usb":
                answer.update(wifi_devices.enable_from_usb(adb, serial))
                answer["message"] = "Đã chuyển sang wifi. Giờ có thể rút cáp."
            elif action == "connect":
                answer.update(wifi_devices.connect(adb, address, expect=serial))
                answer["message"] = "Đã kết nối qua wifi."
            elif action == "pair":
                wifi_devices.pair(adb, address, str(request.get("code", "")))
                answer["message"] = "Đã ghép nối. Giờ nhập địa chỉ và cổng ở mục Kết nối."
            elif action == "reconnect":
                back = wifi_devices.reconnect_missing(adb, {serial} if serial else None)
                answer["message"] = f"Đã nối lại {len(back)} máy." if back else ""
                if serial and not back:
                    raise wifi_devices.WifiError("Chưa nối lại được. Kiểm tra điện thoại đang bật và cùng mạng wifi; "
                                                 "nếu điện thoại vừa khởi động lại thì cắm cáp để bật lại wifi.")
            elif action == "forget":
                gone = wifi_devices.forget(serial)
                if gone:
                    for port in wifi_devices.PORTS:
                        wifi_devices._adb(adb, port, "disconnect", gone)
                answer["message"] = "Đã quên địa chỉ wifi của máy này."
            elif action == "find":
                answer["found"] = wifi_devices.find_in_network(adb)
            answer.update(wifi_devices.overview(adb))
        except (wifi_devices.WifiError, ValueError) as e:
            answer.update(success=False, message=str(e))
        except Exception as e:
            logger.exception("wifiAction %s failed", action)
            answer.update(success=False, message=f"Lỗi: {e}")
        finally:
            self._wifi_busy = False
        self.wifiFinished.emit(json.dumps(answer, ensure_ascii=False))

    @Slot(result=str)
    def scanDevices(self) -> str:
        """
        Scan connected devices, sync status into Inventory, and return ONLY unassigned devices
        that are physically discovered in the current scan session (Ground Truth from Discovery).
        Devices that already have a profile bound or are ghosts of deleted instances are excluded.
        """
        try:
            self.scanNewDevices()
            discovered = getattr(self, "_last_discovered", None)
            if discovered is None:
                discovered = self.discovery_service.discover_all()

            profiles = self.profile_service.list_profiles()
            active_profile_ids = {p.id for p in profiles}
            profiles_by_device_id = {
                p.device_id.strip().lower(): p.id for p in profiles if p.device_id and p.device_id.strip()
            }
            profiles_by_name = {
                p.name.strip().lower(): p.id for p in profiles if p.name and p.name.strip()
            }

            inv = {d.device_id: d for d in self.profile_service.storage.list_devices()}

            res = []
            seen_cand_keys = set()

            for disc in discovered:
                dev_kind_val = getattr(disc.device_kind, "value", str(disc.device_kind)) if getattr(disc, "device_kind", None) else ""
                is_ld = (dev_kind_val == "LDPLAYER")

                # Exclude if device is actively bound to an existing profile
                is_bound = False
                for cand in [disc.device_id, disc.serial, getattr(disc, "instance_name", None)]:
                    if cand and cand.strip().lower() in profiles_by_device_id:
                        is_bound = True
                        break

                if not is_bound and is_ld:
                    inst = getattr(disc, "instance_name", None)
                    if inst and inst.strip().lower() in profiles_by_name:
                        is_bound = True

                if not is_bound:
                    for cand in [disc.device_id, disc.serial, getattr(disc, "instance_name", None)]:
                        if cand and cand in inv:
                            inv_d = inv[cand]
                            if inv_d.profile_id and inv_d.profile_id in active_profile_ids:
                                is_bound = True
                                break

                if is_bound:
                    continue

                # Deduplication key in results
                cand_key = disc.serial or disc.device_id
                if getattr(disc, "instance_name", None):
                    cand_key = disc.instance_name
                if not cand_key or cand_key.lower() in seen_cand_keys:
                    continue
                seen_cand_keys.add(cand_key.lower())
                if disc.serial:
                    seen_cand_keys.add(disc.serial.lower())
                if disc.device_id:
                    seen_cand_keys.add(disc.device_id.lower())

                if is_ld:
                    is_online = bool(getattr(disc, "is_running", False))
                else:
                    is_online = bool(disc.adb_state == "device" or (hasattr(disc, "connection_state") and getattr(disc.connection_state, "value", "") == "CONNECTED"))

                default_res = "540x960" if is_ld else "540x1110"
                default_dpi = 240 if is_ld else 160
                model_val = None
                if hasattr(disc, "metadata") and isinstance(disc.metadata, dict) and disc.metadata.get("model"):
                    model_val = disc.metadata.get("model")
                elif not is_ld:
                    model_val = disc.display_name

                display_name = getattr(disc, "instance_name", None) or disc.display_name or disc.device_id or disc.serial
                dev_id = disc.device_id or disc.serial

                res.append({
                    "device_id": dev_id,
                    "device_kind": dev_kind_val,
                    "device_type": dev_kind_val,
                    "display_name": display_name,
                    "instance_name": getattr(disc, "instance_name", None) if is_ld else None,
                    "model": model_val,
                    "serial": disc.serial or dev_id,
                    "resolution": disc.resolution or default_res,
                    "dpi": disc.dpi or default_dpi,
                    "status": "ONLINE" if is_online else "OFFLINE",
                    "is_running": is_online,
                    "connection_state": "READY" if is_online else "OFFLINE",
                })

            # Sort online devices first so active phones and emulators are prominently displayed
            res.sort(key=lambda x: (0 if x["is_running"] else 1, x["device_kind"], x["device_id"]))
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            logger.error("scanDevices error: %s", e)
            return json.dumps([], ensure_ascii=False)

    @Slot(str, result=str)
    def checkConnection(self, profile_id: str) -> str:
        """Check connection for profile."""
        p = self.profile_service.get_profile(profile_id)
        if not p:
            return json.dumps({"success": False, "error": "Profile not found"})
        try:
            from datetime import datetime, timezone
            now_iso = datetime.now(timezone.utc).isoformat()
            res = DeviceAdapterFactory.test_connection(p)
            if res.get("success"):
                p.status = "READY"
                p.is_connected = True
                dev_status = "ONLINE"
            else:
                p.status = "BLOCKED"
                p.is_connected = False
                dev_status = "OFFLINE"
            self.profile_service.update_profile(p)

            # Synchronize Device inventory record to ensure consistency
            storage = getattr(self.profile_service, "storage", None)
            if storage and hasattr(storage, "list_devices"):
                for d in storage.list_devices():
                    if (d.profile_id and d.profile_id == p.id) or \
                       (p.device_id and d.device_id and d.device_id.lower() == p.device_id.lower()) or \
                       (p.device_id and d.serial and d.serial.lower() == p.device_id.lower()):
                        d.status = dev_status
                        d.last_seen = now_iso
                        storage.save_device(d)
                        break

            self.profilesChanged.emit()
            self.devicesChanged.emit()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            p.status = "BLOCKED"
            p.is_connected = False
            self.profile_service.update_profile(p)
            self.profilesChanged.emit()
            self.devicesChanged.emit()
            return json.dumps({"success": False, "status": "BLOCKED", "error": str(e), "message": str(e)})

    @Slot(str, result=str)
    def manualUnlockProfile(self, profile_id: str) -> str:
        """
        Manually unlock a BLOCKED profile to IDLE without calling revalidate,
        without requiring DeviceAdapter, without screenshots, and without auto-running scripts.
        """
        try:
            if self.engine and hasattr(self.engine, "manual_unlock_profile"):
                ok = self.engine.manual_unlock_profile(profile_id)
            else:
                p = self.profile_service.get_profile(profile_id)
                if not p:
                    return json.dumps({"success": False, "error": f"Không tìm thấy profile '{profile_id}'"}, ensure_ascii=False)
                from aoz_desktop.runtime.engine import clear_profile_blocked_reason
                clear_profile_blocked_reason(profile_id)
                if hasattr(p, "metadata") and isinstance(p.metadata, dict):
                    p.metadata.pop("blocked_reason", None)
                p.status = "IDLE"
                self.profile_service.update_profile(p)
                ok = True

            self.profilesChanged.emit()
            return json.dumps({
                "success": ok,
                "status": "IDLE",
                "message": "Đã mở khóa profile thành công.",
                "profile_id": profile_id
            }, ensure_ascii=False)
        except Exception as e:
            logger.error("ProfileBridge.manualUnlockProfile error: %s", e)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, bool, result=str)
    def toggleProfileExecution(self, profile_id: str, allow_run: bool) -> str:
        """
        Unified Toggle: Cho phép chạy (allow_run=True) / Tạm khóa (allow_run=False).
        Transitions profile, persists to storage, emits signals, and returns JSON.
        """
        try:
            if self.engine and hasattr(self.engine, "toggle_profile_execution"):
                success, msg, details = self.engine.toggle_profile_execution(profile_id, allow_run)
                payload = {
                    "success": success,
                    "profile_id": profile_id,
                    "message": msg,
                    **details
                }
            else:
                p = self.profile_service.get_profile(profile_id)
                if not p:
                    return json.dumps({"success": False, "error": f"Không tìm thấy profile '{profile_id}'"}, ensure_ascii=False)
                from aoz_desktop.runtime.engine import clear_profile_blocked_reason, set_profile_blocked_reason
                if allow_run:
                    clear_profile_blocked_reason(profile_id)
                    p.enabled = True
                    p.status = "IDLE"
                    msg = "Đã mở khóa và cho phép chạy."
                else:
                    set_profile_blocked_reason(profile_id, "Người dùng tạm khóa")
                    p.enabled = False
                    p.status = "BLOCKED"
                    msg = "Đã tạm khóa profile."
                self.profile_service.update_profile(p)
                payload = {
                    "success": True,
                    "profile_id": profile_id,
                    "enabled": p.enabled,
                    "status": p.status,
                    "message": msg
                }
            self.profilesChanged.emit()
            self.devicesChanged.emit()
            return json.dumps(payload, ensure_ascii=False)
        except Exception as e:
            logger.error("ProfileBridge.toggleProfileExecution error: %s", e)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, result=str)
    def revalidateProfile(self, profile_id: str) -> str:
        """Trigger revalidation via ProfileBridge."""
        try:
            if self.engine and hasattr(self.engine, "revalidate_blocked_profile"):
                ok, msg = self.engine.revalidate_blocked_profile(profile_id)
                self.profilesChanged.emit()
                return json.dumps({"success": ok, "message": msg, "profile_id": profile_id}, ensure_ascii=False)
            return json.dumps({"success": False, "error": "Engine không khả dụng."}, ensure_ascii=False)
        except Exception as e:
            logger.error("ProfileBridge.revalidateProfile error: %s", e)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)


def _normalize_schedule_mode(mode: str) -> str:
    m = (mode or "").strip().upper()
    if m in {"GATHER", "AUTO", "AUTO_SCHEDULE"}:
        return "GATHER"
    return "USER"


class ScriptBridge(QObject):
    """Bridge for Script Studio and Account Overrides."""
    scriptsChanged = Signal()

    def __init__(self, script_service: ScriptService, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.script_service = script_service
        self.profile_service = ProfileService(script_service.storage)

    @staticmethod
    def _get_account_assigned_script_ids(account) -> set:
        val = getattr(account, "assigned_script_id", None)
        if not val or not isinstance(val, str):
            return set()
        return {s.strip() for s in val.split(",") if s.strip()}

    @Slot(result=str)
    def getScripts(self) -> str:
        """Return all saved scripts as JSON."""
        scripts = self.script_service.list_scripts()
        res = []
        for s in scripts:
            res.append({
                "id": s.id,
                "name": s.name,
                "schedule_mode": s.schedule_mode,
                "schedule_config": s.schedule_config,
                "task_count": len(s.tasks),
                **script_rules(s),
            })
        return json.dumps(res, ensure_ascii=False)

    @Slot(str, result=str)
    def getScript(self, script_id: str) -> str:
        """Return full script detail including tasks (Tier 4 defaults merged with Tier 3 global config)."""
        s = self.script_service.get_script(script_id)
        if not s:
            return json.dumps({"error": "Script not found"})
        tasks = []
        for t in s.tasks:
            full_cfg = dict(self.script_service.registry.get_default_config(t.task_key) or {})
            if t.config and isinstance(t.config, dict):
                full_cfg.update(t.config)
            tasks.append({
                "task_key": t.task_key,
                "enabled": t.enabled,
                "custom_schedule": t.custom_schedule,
                "config": full_cfg,
            })
        data = {
            "id": s.id,
            "name": s.name,
            "schedule_mode": s.schedule_mode,
            "schedule_config": s.schedule_config,
            **script_rules(s),
            "tasks": tasks,
        }
        return json.dumps(data, ensure_ascii=False)

    @Slot(str, str, str, result=str)
    def createScript(self, name: str, schedule_mode: str, schedule_config_json: str = "") -> str:
        """Create new script with authoritative Gather schedule validation."""
        try:
            norm_mode = _normalize_schedule_mode(schedule_mode)
            if norm_mode == "GATHER":
                return json.dumps({
                    "success": False,
                    "error": "Chế độ Theo đoàn quân yêu cầu kịch bản phải có ít nhất một tác vụ Thu gom tài nguyên."
                })
            sched_cfg = None
            if schedule_config_json and schedule_config_json.strip():
                try:
                    sched_cfg = json.loads(schedule_config_json)
                except Exception as e:
                    logger.warning("Failed to parse schedule_config_json in createScript: %s", e)
            s = self.script_service.create_script(name=name, schedule_mode=norm_mode, schedule_config=sched_cfg)
            self.scriptsChanged.emit()
            return json.dumps({"success": True, "id": s.id})
        except Exception as e:
            return json.dumps({"success": False, "error": str(e)})

    @Slot(str, result=str)
    def saveScript(self, script_json: str) -> str:
        """Save/update entire script from JSON with authoritative validation."""
        try:
            data = json.loads(script_json)
            script_id = data.get("id")
            s = self.script_service.get_script(script_id)
            if not s:
                return json.dumps({"success": False, "error": "Script not found"})

            target_mode = _normalize_schedule_mode(data["schedule_mode"]) if "schedule_mode" in data else s.schedule_mode
            raw_tasks = data.get("tasks", [])
            if not isinstance(raw_tasks, list):
                raw_tasks = []

            # Authoritative write-gate check for GATHER mode
            if target_mode == "GATHER" and not self.script_service.has_auto_schedule_task(raw_tasks):
                return json.dumps({
                    "success": False,
                    "error": "Chế độ Theo đoàn quân yêu cầu kịch bản phải có ít nhất một tác vụ Thu gom tài nguyên."
                })

            s.name = data.get("name", s.name)
            s.schedule_mode = target_mode
            s.schedule_config = data.get("schedule_config", s.schedule_config)
            for key in ("level_from", "level_to"):
                if key in data and hasattr(s, key):
                    setattr(s, key, min(40, max(0, int(data[key] or 0))))
            if "monster_first" in data and hasattr(s, "monster_first"):
                s.monster_first = data["monster_first"] is not False

            task_items = []
            for t in raw_tasks:
                t_key = t.get("task_key")
                full_cfg = self.script_service.registry.get_default_config(t_key)
                if t.get("config") and isinstance(t.get("config"), dict):
                    full_cfg.update(t.get("config"))
                task_items.append(ScriptTaskItem(
                    task_key=t_key,
                    enabled=t.get("enabled", True),
                    custom_schedule=t.get("custom_schedule"),
                    config=full_cfg,
                ))
            s.tasks = task_items
            self.script_service.update_script(s)
            self.scriptsChanged.emit()
            return json.dumps({"success": True, "id": s.id})
        except Exception as e:
            return json.dumps({"success": False, "error": str(e)})

    @Slot(str, str, str, result=str)
    def resolveEffectiveSchedule(self, profile_id: str, account_id: str, script_id: str) -> str:
        """Resolve effective schedule for profile/account and script."""
        try:
            res = self.script_service.resolve_effective_schedule(profile_id, account_id, script_id)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            logger.error("resolveEffectiveSchedule error: %s", e)
            return json.dumps({"schedule_mode": "USER", "schedule_config": {"interval": 30}, "source": "SCRIPT"})

    @Slot(str, result=str)
    def getScriptUsage(self, script_id: str) -> str:
        """Return script usage info (profiles, accounts, in_use)."""
        try:
            res = self.script_service.get_script_usage(script_id)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            logger.error("getScriptUsage error: %s", e)
            return json.dumps({"in_use": False, "profiles": [], "accounts": []}, ensure_ascii=False)

    @Slot(str, result=bool)
    def deleteScript(self, script_id: str) -> bool:
        """Delete script by ID. Checks if script is in use."""
        usage = self.script_service.get_script_usage(script_id)
        if usage.get("in_use", False) or usage.get("profile_count", 0) > 0 or usage.get("account_count", 0) > 0:
            logger.warning("Cannot delete script %s: script is currently in use", script_id)
            return False
        success = self.script_service.delete_script(script_id)
        if success:
            self.scriptsChanged.emit()
        return success

    @Slot(str, result=str)
    def deleteScriptSafe(self, script_id: str) -> str:
        """Safe and idempotent deletion slot returning structured JSON."""
        try:
            existing = self.script_service.get_script(script_id)
            if not existing:
                self.scriptsChanged.emit()
                return json.dumps({
                    "success": True,
                    "status": "ALREADY_ABSENT",
                    "script_id": script_id,
                    "message": "Kịch bản đã được xóa trước đó. Danh sách đã được cập nhật."
                }, ensure_ascii=False)

            success = self.script_service.delete_script(script_id)
            if success:
                self.scriptsChanged.emit()
                return json.dumps({
                    "success": True,
                    "status": "DELETED",
                    "script_id": script_id,
                    "message": "Đã xóa vĩnh viễn Kịch bản!"
                }, ensure_ascii=False)
            else:
                return json.dumps({
                    "success": False,
                    "status": "ERROR",
                    "script_id": script_id,
                    "error": "Không thể xóa Kịch bản từ kho lưu trữ."
                }, ensure_ascii=False)
        except Exception as e:
            logger.error("deleteScriptSafe error: %s", e)
            return json.dumps({
                "success": False,
                "status": "ERROR",
                "script_id": script_id,
                "error": str(e)
            }, ensure_ascii=False)

    @Slot(str, result=bool)
    def forceDeleteScript(self, script_id: str) -> bool:
        """Force delete script even if in use (cascades overrides). Idempotent."""
        if not self.script_service.get_script(script_id):
            self.scriptsChanged.emit()
            return True
        success = self.script_service.delete_script(script_id)
        if success:
            self.scriptsChanged.emit()
        return success

    @Slot(str, str, str, result=str)
    def duplicateScript(self, source_script_id: str, new_name: str, tasks_json: str) -> str:
        """Duplicate a script with selected tasks."""
        try:
            src = self.script_service.get_script(source_script_id)
            if not src:
                return json.dumps({"success": False, "error": "Source script not found"})
            
            selected_tasks = json.loads(tasks_json) if tasks_json else None
            dup = self.script_service.duplicate_script(source_script_id, new_name=new_name)
            if dup and selected_tasks is not None:
                # Filter tasks to only selected ones
                dup.tasks = [t for t in dup.tasks if t.task_key in selected_tasks]
                self.script_service.update_script(dup)

            self.scriptsChanged.emit()
            return json.dumps({"success": True, "id": dup.id if dup else None})
        except Exception as e:
            return json.dumps({"success": False, "error": str(e)})

    @Slot(str, str, bool, result=str)
    def setProfileScriptToggle(self, profile_id: str, script_id: str, enabled: bool) -> str:
        """Enable or disable a script for a profile."""
        try:
            ovr = self.script_service.switch_profile_script(profile_id, script_id, enabled)
            account_bulk.switch_script(self.profile_service, self.script_service, getattr(self, "engine", None),
                                       [a.id for a in self.profile_service.list_accounts_for_profile(profile_id)],
                                       script_id, enabled)
            self.scriptsChanged.emit()
            return json.dumps({"success": True, "status": "SAVED", "enabled": ovr.enabled}, ensure_ascii=False)
        except Exception as e:
            logger.error("ScriptBridge.setProfileScriptToggle error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, str, str, result=str)
    def setProfileScheduleOverride(self, profile_id: str, script_id: str, schedule_mode: str, schedule_config_json: str) -> str:
        """Set schedule override for a profile script."""
        try:
            cfg = json.loads(schedule_config_json) if schedule_config_json else {}
            ovr = self.script_service.set_profile_schedule_override(profile_id, script_id, schedule_mode, cfg)
            self.scriptsChanged.emit()
            return json.dumps({
                "success": True,
                "status": "SAVED",
                "schedule_mode": ovr.schedule_mode,
                "schedule_config": ovr.schedule_config
            }, ensure_ascii=False)
        except Exception as e:
            logger.error("ScriptBridge.setProfileScheduleOverride error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def resetProfileScheduleOverride(self, profile_id: str, script_id: str) -> str:
        """Reset profile schedule override to script default."""
        try:
            self.script_service.reset_profile_schedule_override(profile_id, script_id)
            self.scriptsChanged.emit()
            return json.dumps({"success": True, "status": "RESET"}, ensure_ascii=False)
        except Exception as e:
            logger.error("ScriptBridge.resetProfileScheduleOverride error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def reorderProfileScripts(self, profile_id: str, script_ids_json: str) -> str:
        """Reorder profile scripts priority sequence."""
        try:
            script_ids = json.loads(script_ids_json) if script_ids_json else []
            for idx, sid in enumerate(script_ids):
                ovr = self.script_service.get_profile_override(profile_id, sid)
                if not ovr:
                    self.script_service.set_profile_script_toggle(profile_id, sid, True, priority_index=idx)
                else:
                    ovr.priority_index = idx
                    self.script_service.storage.save_profile_override(ovr)
            self.scriptsChanged.emit()
            return json.dumps({"success": True, "status": "REORDERED"}, ensure_ascii=False)
        except Exception as e:
            logger.error("ScriptBridge.reorderProfileScripts error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    def _is_script_in_profile(self, profile_id: str, script_id: str) -> bool:
        """Check if script is assigned to profile using exact Engine admission criterion."""
        if not profile_id or not script_id:
            return False
        if not self.profile_service.storage.get_script(script_id):
            return False
        prof_defaults = self.profile_service.get_profile_default_scripts(profile_id)
        return any(getattr(d, "script_id", None) == script_id for d in prof_defaults)


    @Slot(str, str, result=str)
    def assignAccountScript(self, account_id: str, script_id: str, *args, **kwargs) -> str:
        """Assign script override to farm account. Enforces Option A: Profile assignment strictly mandatory."""
        try:
            if args or kwargs:
                return json.dumps({
                    "success": False,
                    "status": "REJECTED_PROFILE_ASSIGNMENT_REQUIRED",
                    "error": "Tham số không hợp lệ. Không hỗ trợ bypass gán Profile.",
                    "message": "Tham số không hợp lệ. Không hỗ trợ bypass gán Profile."
                }, ensure_ascii=False)

            account = self.profile_service.storage.get_account(account_id)
            if not account:
                return json.dumps({"success": False, "status": "ERROR", "error": f"Account {account_id} not found"}, ensure_ascii=False)

            profile_id = getattr(account, "profile_id", None)
            if not profile_id:
                return json.dumps({"success": False, "status": "ERROR", "error": f"Profile not found for account {account_id}"}, ensure_ascii=False)

            profile_obj = self.profile_service.storage.get_profile(profile_id)
            if not profile_obj:
                return json.dumps({"success": False, "status": "ERROR", "error": f"Profile {profile_id} not found"}, ensure_ascii=False)

            script = self.profile_service.storage.get_script(script_id)
            if not script:
                return json.dumps({"success": False, "status": "ERROR", "error": f"Script {script_id} not found"}, ensure_ascii=False)

            # Option A Check: Script must be assigned at Profile level
            if not self._is_script_in_profile(profile_id, script_id):
                return json.dumps({
                    "success": False,
                    "status": "REJECTED_PROFILE_ASSIGNMENT_REQUIRED",
                    "error": "Script này chưa được gán tại Profile. Vui lòng gán Script vào Profile trước khi tùy chỉnh cho tài khoản.",
                    "message": "Script này chưa được gán tại Profile. Vui lòng gán Script vào Profile trước khi tùy chỉnh cho tài khoản."
                }, ensure_ascii=False)

            from aoz_desktop.core.models import AccountScriptOverride
            ovr = self.profile_service.storage.get_override(account_id, script_id)
            if not ovr:
                existing = self.profile_service.storage.list_overrides(account_id=account_id)
                next_p = max([getattr(o, "priority_index", 0) for o in existing], default=-1) + 1
                ovr = AccountScriptOverride(account_id=account_id, script_id=script_id, enabled=True, priority_index=next_p)
                self.profile_service.storage.save_override(ovr)
            self.script_service.switch_account_script(account_id, script_id, True)
            assigned_ids = self._get_account_assigned_script_ids(account)
            assigned_ids.add(script_id)
            account.assigned_script_id = ",".join(sorted(assigned_ids))
            self.profile_service.storage.save_account(account)
            self.scriptsChanged.emit()
            return json.dumps({"success": True, "status": "ASSIGNED", "message": "Đã gán kịch bản cho Tài khoản thành công!"}, ensure_ascii=False)
        except Exception as e:
            logger.error("assignAccountScript error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def removeAccountScriptSafe(self, account_id: str, script_id: str) -> str:
        """Remove account script override safely."""
        try:
            existing = self.profile_service.storage.get_override(account_id, script_id)
            if not existing:
                self.scriptsChanged.emit()
                return json.dumps({
                    "success": True,
                    "status": "ALREADY_ABSENT",
                    "message": "Dữ liệu đã được xóa trước đó. Danh sách đã được cập nhật."
                }, ensure_ascii=False)

            success = self.profile_service.storage.delete_override(account_id, script_id)
            if success:
                account = self.profile_service.storage.get_account(account_id)
                if account:
                    assigned_ids = self._get_account_assigned_script_ids(account)
                    if script_id in assigned_ids:
                        assigned_ids.remove(script_id)
                        account.assigned_script_id = ",".join(sorted(assigned_ids)) if assigned_ids else None
                        self.profile_service.storage.save_account(account)
                self.scriptsChanged.emit()
                return json.dumps({
                    "success": True,
                    "status": "DELETED",
                    "message": "Đã gỡ kịch bản khỏi Tài khoản thành công!"
                }, ensure_ascii=False)
            else:
                return json.dumps({
                    "success": False,
                    "status": "ERROR",
                    "error": "Không thể gỡ kịch bản khỏi Tài khoản."
                }, ensure_ascii=False)
        except Exception as e:
            logger.error("removeAccountScriptSafe error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def getAccountEffectiveScripts(self, profile_id: str, account_id: str) -> str:
        """
        Return ordered list of effective scripts for an account:
        Includes Profile scripts and explicitly assigned Account-only scripts,
        with task overrides, schedule override, and badge sources.
        """
        try:
            account = self.profile_service.storage.get_account(account_id)
            if not account or account.profile_id != profile_id:
                return json.dumps({"success": False, "scripts": [], "error": "Account/profile mismatch"})
            prof_overrides = self.profile_service.get_profile_default_scripts(profile_id)
            prof_script_ids = {o.script_id: o for o in prof_overrides}

            acc_overrides = self.profile_service.storage.list_overrides(account_id=account_id)
            acc_override_map = {o.script_id: o for o in acc_overrides}

            assigned_ids = self._get_account_assigned_script_ids(account)
            valid_acc_only_ids = [
                sid for sid in acc_override_map.keys()
                if sid not in prof_script_ids and sid in assigned_ids
            ]
            all_script_ids = list(prof_script_ids.keys()) + valid_acc_only_ids

            scripts_data = []
            for sid in all_script_ids:
                s = self.profile_service.storage.get_script(sid)
                if not s:
                    continue

                is_inherited = (sid in prof_script_ids)
                prof_ovr = prof_script_ids.get(sid)
                acc_ovr = acc_override_map.get(sid)

                if prof_ovr is not None and not prof_ovr.enabled:
                    enabled = False
                elif acc_ovr is not None and getattr(acc_ovr, "enabled", None) is not None:
                    enabled = acc_ovr.enabled
                elif prof_ovr is not None:
                    enabled = prof_ovr.enabled
                else:
                    enabled = True

                if acc_ovr is not None and getattr(acc_ovr, "priority_index", None) is not None:
                    priority = acc_ovr.priority_index
                elif prof_ovr is not None and getattr(prof_ovr, "priority_index", None) is not None:
                    priority = prof_ovr.priority_index
                else:
                    priority = 0

                sched_res = self.script_service.resolve_effective_schedule(
                    profile_id=profile_id, account_id=account_id, script_id=sid
                )

                has_account_sched = (acc_ovr is not None and (acc_ovr.schedule_mode is not None or acc_ovr.schedule_config is not None))

                origin_badge = "Kế thừa Profile" if is_inherited else "Riêng tài khoản"
                if sched_res.get("source") == "ACCOUNT":
                    sched_source_badge = "Tùy chỉnh"
                elif sched_res.get("source") == "PROFILE":
                    sched_source_badge = "Kế thừa Profile"
                else:
                    sched_source_badge = "Kế thừa Kịch bản"

                tasks_data = []
                for t in (s.tasks or []):
                    t_state = self.script_service.resolve_effective_task_state(
                        account_id=account_id,
                        script_id=sid,
                        task_key=t.task_key,
                        profile_id=profile_id,
                    )

                    task_display_name = t.task_key
                    try:
                        from aoz_desktop.core.task_registry import TaskRegistry
                        reg_task = TaskRegistry().get_task(t.task_key)
                        if reg_task and reg_task.name_vi:
                            task_display_name = reg_task.name_vi
                    except Exception:
                        pass

                    tasks_data.append({
                        "task_key": t.task_key,
                        "display_name": task_display_name,
                        "name_vi": task_display_name,
                        "enabled": t_state["enabled"],
                        "finished": self.profile_service.city_task_done(account_id, t.task_key),
                        "is_overridden": t_state["is_overridden"],
                        "has_config_override": t_state["has_config_override"],
                        "has_profile_config_override": t_state["has_profile_config_override"],
                        "config": t_state["config"],
                        "base_config": t_state["inherited_config"],
                        "inherited_config": t_state["inherited_config"],
                        "global_config": t_state["global_config"],
                        "profile_override_config": t_state["profile_override_config"],
                        "override_config": t_state["override_config"],
                        "source": t_state["source"],
                        "badge_source": t_state["badge_source"],
                    })

                is_runnable = bool(is_inherited and enabled)
                execution_status = ("RUNNABLE" if enabled else "DISABLED") if is_inherited else "BLOCKED_UNASSIGNED_PROFILE"
                warning_message = "" if is_inherited else "Kịch bản chưa được gán trên Profile nên sẽ không được chạy ngầm theo lịch."

                scripts_data.append({
                    "script_id": s.id,
                    "name": s.name,
                    "is_inherited": is_inherited,
                    "origin_badge": origin_badge,
                    "enabled": enabled,
                    "auto_schedule_enabled": sched_res.get("auto_schedule_enabled", True),
                    "priority_index": priority,
                    "schedule_mode": sched_res.get("schedule_mode", s.schedule_mode),
                    "schedule_config": sched_res.get("schedule_config", s.schedule_config),
                    "schedule_source": sched_res.get("source", "SCRIPT"),
                    "schedule_source_badge": sched_source_badge,
                    "has_schedule_override": has_account_sched,
                    "is_runnable": is_runnable,
                    "execution_status": execution_status,
                    "warning_message": warning_message,
                    "tasks": tasks_data,
                })

            scripts_data.sort(key=lambda x: x["priority_index"])
            return json.dumps({
                "success": True,
                "profile_id": profile_id,
                "account_id": account_id,
                "scripts": scripts_data
            }, ensure_ascii=False)
        except Exception as e:
            logger.error("ScriptBridge.getAccountEffectiveScripts error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, bool, result=str)
    def setAccountScriptToggle(self, account_id: str, script_id: str, enabled: bool) -> str:
        """Enable or disable a script specifically for an account."""
        try:
            account = self.profile_service.storage.get_account(account_id)
            if not account or not getattr(account, "profile_id", None):
                return json.dumps({"success": False, "status": "ERROR", "error": f"Account {account_id} not found or no profile"}, ensure_ascii=False)
            profile_id = account.profile_id
            if not self._is_script_in_profile(profile_id, script_id):
                return json.dumps({
                    "success": False,
                    "status": "REJECTED_PROFILE_ASSIGNMENT_REQUIRED",
                    "error": "Script này chưa được gán tại Profile.",
                    "message": "Script này chưa được gán tại Profile."
                }, ensure_ascii=False)
            ovr = self.script_service.switch_account_script(account_id, script_id, enabled)
            try:
                account_bulk.switch_script(self.profile_service, self.script_service, getattr(self, "engine", None),
                                           [account_id], script_id, enabled)
            except Exception as exc:
                logger.warning("switch saved, schedule not told: %s", exc)
            self.scriptsChanged.emit()
            return json.dumps({"success": True, "status": "SAVED", "enabled": ovr.enabled}, ensure_ascii=False)
        except Exception as e:
            logger.error("ScriptBridge.setAccountScriptToggle error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def reorderAccountScripts(self, account_id: str, script_ids_json: str) -> str:
        """Reorder account scripts priority sequence."""
        try:
            account = self.profile_service.storage.get_account(account_id)
            if not account or not getattr(account, "profile_id", None):
                return json.dumps({"success": False, "status": "ERROR", "error": f"Account {account_id} not found or no profile"}, ensure_ascii=False)
            profile_id = account.profile_id
            script_ids = json.loads(script_ids_json) if script_ids_json else []
            for idx, sid in enumerate(script_ids):
                if not self._is_script_in_profile(profile_id, sid):
                    continue
                existing_ovr = self.script_service.get_account_override(account_id, sid)
                if not existing_ovr:
                    self.script_service.set_account_script_toggle(account_id, sid, True, priority_index=idx)
                else:
                    existing_ovr.priority_index = idx
                    self.script_service.storage.save_override(existing_ovr)
            self.scriptsChanged.emit()
            return json.dumps({"success": True, "status": "REORDERED"}, ensure_ascii=False)
        except Exception as e:
            logger.error("ScriptBridge.reorderAccountScripts error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, str, str, result=str)
    def setAccountScheduleOverride(self, account_id: str, script_id: str, schedule_mode: str, schedule_config_json: str) -> str:
        """Set custom schedule override for an account on a specific script."""
        try:
            account = self.profile_service.storage.get_account(account_id)
            if not account or not getattr(account, "profile_id", None):
                return json.dumps({"success": False, "status": "ERROR", "error": f"Account {account_id} not found or no profile"}, ensure_ascii=False)
            profile_id = account.profile_id
            if not self._is_script_in_profile(profile_id, script_id):
                return json.dumps({
                    "success": False,
                    "status": "REJECTED_PROFILE_ASSIGNMENT_REQUIRED",
                    "error": "Script này chưa được gán tại Profile.",
                    "message": "Script này chưa được gán tại Profile."
                }, ensure_ascii=False)
            cfg = json.loads(schedule_config_json) if schedule_config_json else {}
            ovr = self.script_service.set_account_schedule_override(account_id, script_id, schedule_mode, cfg)
            self.scriptsChanged.emit()
            return json.dumps({
                "success": True,
                "status": "SAVED",
                "schedule_mode": ovr.schedule_mode,
                "schedule_config": ovr.schedule_config
            }, ensure_ascii=False)
        except Exception as e:
            logger.error("ScriptBridge.setAccountScheduleOverride error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def resetAccountScheduleOverride(self, account_id: str, script_id: str) -> str:
        """Reset account schedule override."""
        try:
            account = self.profile_service.storage.get_account(account_id)
            if not account or not getattr(account, "profile_id", None):
                return json.dumps({"success": False, "status": "ERROR", "error": f"Account {account_id} not found or no profile"}, ensure_ascii=False)
            profile_id = account.profile_id
            if not self._is_script_in_profile(profile_id, script_id):
                return json.dumps({
                    "success": False,
                    "status": "REJECTED_PROFILE_ASSIGNMENT_REQUIRED",
                    "error": "Script này chưa được gán tại Profile.",
                    "message": "Script này chưa được gán tại Profile."
                }, ensure_ascii=False)
            self.script_service.reset_account_schedule_override(account_id, script_id)
            self.scriptsChanged.emit()
            return json.dumps({"success": True, "status": "RESET"}, ensure_ascii=False)
        except Exception as e:
            logger.error("ScriptBridge.resetAccountScheduleOverride error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, str, bool, str, result=str)
    def setProfileTaskOverride(self, profile_id: str, script_id: str, task_key: str, enabled: bool, config_json: str) -> str:
        """Set task configuration and enabled override for a profile."""
        try:
            cfg = json.loads(config_json) if config_json else {}
            self.script_service.set_profile_task_override(
                profile_id=profile_id,
                script_id=script_id,
                task_key=task_key,
                enabled=enabled,
                config_override=cfg,
            )
            self.scriptsChanged.emit()
            return json.dumps({"success": True, "status": "SAVED"}, ensure_ascii=False)
        except Exception as e:
            logger.error("ScriptBridge.setProfileTaskOverride error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, str, result=str)
    def resetProfileTaskOverride(self, profile_id: str, script_id: str, task_key: str) -> str:
        """Reset task override for a profile back to script global inheritance."""
        try:
            self.script_service.reset_profile_task_override(profile_id, script_id, task_key)
            self.scriptsChanged.emit()
            return json.dumps({"success": True, "status": "RESET"}, ensure_ascii=False)
        except Exception as e:
            logger.error("ScriptBridge.resetProfileTaskOverride error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, str, bool, str, result=str)
    def setAccountTaskOverride(self, account_id: str, script_id: str, task_key: str, enabled: bool, config_json: str) -> str:
        """Set task configuration and enabled override for an account."""
        try:
            account = self.profile_service.storage.get_account(account_id)
            if not account or not getattr(account, "profile_id", None):
                return json.dumps({"success": False, "status": "ERROR", "error": f"Account {account_id} not found or no profile"}, ensure_ascii=False)
            profile_id = account.profile_id
            if not self._is_script_in_profile(profile_id, script_id):
                return json.dumps({
                    "success": False,
                    "status": "REJECTED_PROFILE_ASSIGNMENT_REQUIRED",
                    "error": "Script này chưa được gán tại Profile.",
                    "message": "Script này chưa được gán tại Profile."
                }, ensure_ascii=False)
            cfg = json.loads(config_json) if config_json else {}
            self.script_service.set_account_task_override(
                account_id=account_id,
                script_id=script_id,
                task_key=task_key,
                enabled=enabled,
                config_override=cfg
            )
            self.scriptsChanged.emit()
            return json.dumps({"success": True, "status": "SAVED"}, ensure_ascii=False)
        except Exception as e:
            logger.error("ScriptBridge.setAccountTaskOverride error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, str, result=str)
    def resetAccountTaskOverride(self, account_id: str, script_id: str, task_key: str) -> str:
        """Reset task override for an account back to inheritance."""
        try:
            account = self.profile_service.storage.get_account(account_id)
            if not account or not getattr(account, "profile_id", None):
                return json.dumps({"success": False, "status": "ERROR", "error": f"Account {account_id} not found or no profile"}, ensure_ascii=False)
            profile_id = account.profile_id
            if not self._is_script_in_profile(profile_id, script_id):
                return json.dumps({
                    "success": False,
                    "status": "REJECTED_PROFILE_ASSIGNMENT_REQUIRED",
                    "error": "Script này chưa được gán tại Profile.",
                    "message": "Script này chưa được gán tại Profile."
                }, ensure_ascii=False)
            self.script_service.reset_account_task_override(account_id, script_id, task_key)
            self.scriptsChanged.emit()
            return json.dumps({"success": True, "status": "RESET"}, ensure_ascii=False)
        except Exception as e:
            logger.error("ScriptBridge.resetAccountTaskOverride error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)


class TaskBridge(QObject):
    """Bridge for dynamic Task Registry auto-discovery and schemas."""

    def __init__(self, registry: Optional[TaskRegistry] = None, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.registry = registry or TaskRegistry()

    @Slot(result=str)
    def getAvailableTasks(self) -> str:
        """Return metadata for all available tasks in registry."""
        tasks = self.registry.get_available_tasks()
        res = []
        for t in tasks:
            res.append({
                "key": t.key,
                "name_vi": t.name_vi,
                "name_en": t.name_en,
                "category": t.category,
                "description_vi": t.description_vi,
                "description_en": t.description_en,
                "icon": t.icon,
                "supports_dynamic_wake": t.supports_dynamic_wake,
                "provides_dynamic_eta": t.provides_dynamic_eta,
                "phone_supported": t.phone_supported,
                "is_available": t.is_available,
                "user_addable": getattr(t, "user_addable", True),
                "is_gather_march": getattr(t, "is_gather_march", False),
                "has_user_parameters": getattr(t, "has_user_parameters", True),
            })
        return json.dumps(res, ensure_ascii=False)

    @Slot(str, result=str)
    def getTaskSchema(self, task_key: str) -> str:
        """Return user-facing JSON configuration schema for task (filtered of technical params)."""
        schema = {**self.registry.get_task_ui_schema(task_key), **self.registry.get_condition_schema(task_key)}
        return json.dumps(schema, ensure_ascii=False)

    @Slot(str, result=bool)
    def hasUserParameters(self, task_key: str) -> bool:
        """Return whether a task exposes any end-user configurable parameters."""
        return self.registry.has_user_parameters(task_key)

    @Slot(str, result=str)
    def getDefaultConfig(self, task_key: str) -> str:
        """Return default configuration dictionary for task."""
        cfg = self.registry.get_default_config(task_key)
        return json.dumps(cfg, ensure_ascii=False)


class ExecutionBridge(QObject):
    """Bridge for runtime execution control, scheduler, and logs."""
    statusChanged = Signal(str)
    logEmitted = Signal(str, str, str)  # level, message, timestamp

    def __init__(self, engine: Any = None, parent: Optional[QObject] = None):
        super().__init__(parent)
        self.engine = engine
        self._is_running = False
        if self.engine is not None and hasattr(self.engine, "engine_log"):
            try:
                self.engine.engine_log.connect(self._on_engine_log)
            except Exception as exc:
                logger.warning("ExecutionBridge failed to connect engine_log: %s", exc)

    def _on_engine_log(self, level: str, tag: str, message: str):
        from datetime import datetime

        ts = datetime.now().strftime("%H:%M:%S")
        self.logEmitted.emit(level, f"[{tag}] {message}", ts)

    @Slot()
    def startRunAll(self):
        """Trigger global execution (Chạy tất cả sẵn sàng). Runs ready profiles without next_run delay."""
        self._is_running = True
        logger.info("ExecutionBridge: startRunAll triggered")
        if self.engine and hasattr(self.engine, "start_all_ready"):
            self.engine.start_all_ready()
        self.logEmitted.emit("INFO", "Bắt đầu chu trình chạy toàn bộ hệ thống...", "")
        self.statusChanged.emit(json.dumps({"is_running": True, "state": "RUNNING"}))

    @Slot(str, result=str)
    def getSavedSchedule(self, device_type: str) -> str:
        """Schedule of idle profiles that the user can continue ("" = every device type).

        Accounts without any schedule follow, marked `unscheduled`: the user picks which ones run now.
        """
        try:
            rows = self.engine.saved_schedule(device_type or None)
            if rows:
                rows += self.engine.unscheduled_accounts(device_type or None)
            return json.dumps(rows, ensure_ascii=False)
        except Exception as e:
            logger.error("ExecutionBridge getSavedSchedule error: %s", e)
            return "[]"

    @Slot(str, str, result=str)
    def resumeSchedule(self, device_type: str, extra_accounts_json: str = "[]") -> str:
        """Continue the old schedule, plus the picked accounts that had none."""
        try:
            result = self.engine.resume_schedule(device_type or None, set(json.loads(extra_accounts_json or "[]")))
        except Exception as e:
            logger.exception("ExecutionBridge resumeSchedule failed")
            return json.dumps({"error": str(e)}, ensure_ascii=False)
        if result["started"]:
            self._is_running = True
            self.statusChanged.emit(json.dumps({"is_running": True, "state": "RUNNING"}))
        return json.dumps(result, ensure_ascii=False)

    @Slot(str)
    def startNewSchedule(self, device_type: str):
        """Forget the old schedule and run everything now."""
        self._is_running = True
        logger.info("ExecutionBridge: startNewSchedule device_type=%s", device_type or "ALL")
        self.engine.start_new_schedule(device_type or None)
        self.logEmitted.emit("INFO", "Bắt đầu lịch mới...", "")
        self.statusChanged.emit(json.dumps({"is_running": True, "state": "RUNNING"}))

    @Slot(str)
    def startRunAllScoped(self, device_type: str):
        """Trigger scoped execution for specific device type."""
        self._is_running = True
        logger.info("ExecutionBridge: startRunAllScoped triggered for device_type=%s", device_type)
        if self.engine and hasattr(self.engine, "start_all_ready"):
            self.engine.start_all_ready(force_run=True, device_type=device_type)
        self.logEmitted.emit("INFO", f"Bắt đầu chu trình chạy cho thiết bị {device_type}...", "")
        self.statusChanged.emit(json.dumps({"is_running": True, "state": "RUNNING"}))

    @Slot()
    def startRunAllPhone(self):
        """Trigger execution for all ready phone profiles."""
        self.startRunAllScoped("PHONE")

    @Slot()
    def stopAll(self):
        """Stop global execution."""
        logger.info("ExecutionBridge: stopAll triggered")
        all_stopped = True
        if self.engine and hasattr(self.engine, "stop_all"):
            all_stopped = bool(self.engine.stop_all())
        still_running = []
        if self.engine and hasattr(self.engine, "_runners"):
            still_running = [
                pid for pid, runner in self.engine._runners.items()
                if hasattr(runner, "isRunning") and runner.isRunning()
            ]
        if all_stopped and not still_running:
            self._is_running = False
            self.logEmitted.emit("WARNING", "Đã dừng chu trình chạy an toàn.", "")
            self.statusChanged.emit(json.dumps({
                "is_running": False,
                "state": "IDLE",
                "active_runners": [],
            }))
        else:
            self._is_running = True
            self.logEmitted.emit(
                "WARNING",
                f"Cảnh báo: Còn {len(still_running)} runner chưa dừng hoàn toàn ({still_running}).",
                "",
            )
            self.statusChanged.emit(json.dumps({
                "is_running": True,
                "state": "STOP_FAILED",
                "active_runners": still_running,
            }))

    @Slot(str, result=str)
    def revalidateProfile(self, profile_id: str) -> str:
        """Trigger revalidation via ExecutionBridge."""
        try:
            if self.engine and hasattr(self.engine, "revalidate_blocked_profile"):
                ok, msg = self.engine.revalidate_blocked_profile(profile_id)
                return json.dumps({"success": ok, "message": msg, "profile_id": profile_id}, ensure_ascii=False)
            return json.dumps({"success": False, "error": "Engine không khả dụng."}, ensure_ascii=False)
        except Exception as e:
            logger.error("ExecutionBridge.revalidateProfile error: %s", e)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, result=str)
    def manualUnlockProfile(self, profile_id: str) -> str:
        """Manually unlock a BLOCKED profile to IDLE via ExecutionBridge."""
        try:
            if self.engine and hasattr(self.engine, "manual_unlock_profile"):
                ok = self.engine.manual_unlock_profile(profile_id)
                return json.dumps({"success": ok, "status": "IDLE", "message": "Đã mở khóa profile thành công.", "profile_id": profile_id}, ensure_ascii=False)
            return json.dumps({"success": False, "error": "Engine không khả dụng."}, ensure_ascii=False)
        except Exception as e:
            logger.error("ExecutionBridge.manualUnlockProfile error: %s", e)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, bool, result=str)
    def toggleProfileExecution(self, profile_id: str, allow_run: bool) -> str:
        """Unified Toggle: Cho phép chạy (True) / Tạm khóa (False) via ExecutionBridge."""
        try:
            if self.engine and hasattr(self.engine, "toggle_profile_execution"):
                ok, msg, details = self.engine.toggle_profile_execution(profile_id, allow_run)
                return json.dumps({"success": ok, "message": msg, "profile_id": profile_id, **details}, ensure_ascii=False)
            return json.dumps({"success": False, "error": "Engine không khả dụng."}, ensure_ascii=False)
        except Exception as e:
            logger.error("ExecutionBridge.toggleProfileExecution error: %s", e)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, str, result=str)
    def runNow(self, profile_id: str, script_id: str, account_id: str = "") -> str:
        """
        Execute a single script immediately for profile/account.
        Does not disrupt recurring next due times.
        """
        try:
            logger.info("ExecutionBridge: runNow called profile='%s', script='%s', account='%s'", profile_id, script_id, account_id)
            if self.engine and hasattr(self.engine, "run_now"):
                acc = account_id if account_id else None
                res = self.engine.run_now(profile_id=profile_id, script_id=script_id, account_id=acc)
                return json.dumps({"success": res, "status": "QUEUED_NOW"}, ensure_ascii=False)
            return json.dumps({"success": True, "status": "QUEUED_NOW"}, ensure_ascii=False)
        except Exception as e:
            logger.error("ExecutionBridge runNow error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, result=str)
    def runProfile(self, profile_id: str) -> str:
        """Execute profile immediately bypassing schedule countdown."""
        try:
            logger.info("ExecutionBridge: runProfile called profile='%s'", profile_id)
            if self.engine and hasattr(self.engine, "start_profile"):
                res = self.engine.start_profile(profile_id, force_run=True)
                return json.dumps({"success": bool(res), "status": "STARTED"}, ensure_ascii=False)
            return json.dumps({"success": True, "status": "STARTED"}, ensure_ascii=False)
        except Exception as e:
            logger.error("ExecutionBridge runProfile error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot()
    def runAllReady(self):
        """Authoritative alias for startRunAll (Chạy tất cả sẵn sàng)."""
        self.startRunAll()

    @Slot(str, result=str)
    def stopProfile(self, profile_id: str) -> str:
        """Safely stop profile and disarm it, verifying worker stopped."""
        try:
            logger.info("ExecutionBridge: stopProfile called profile='%s'", profile_id)
            if self.engine:
                success = False
                if hasattr(self.engine, "stop_profile"):
                    success = bool(self.engine.stop_profile(profile_id))
                elif hasattr(self.engine, "disarm_profile"):
                    self.engine.disarm_profile(profile_id)
                    success = True
                status_str = "STOPPED" if success else "STOPPING"
                return json.dumps({"success": success, "status": status_str}, ensure_ascii=False)
            return json.dumps({"success": True, "status": "STOPPED"}, ensure_ascii=False)
        except Exception as e:
            logger.error("ExecutionBridge stopProfile error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, result=bool)
    def isArmed(self, profile_id: str) -> bool:
        """Query if profile is execution-armed in current runtime session."""
        if self.engine and hasattr(self.engine, "is_armed"):
            return bool(self.engine.is_armed(profile_id))
        return False

    @Slot(str, result=str)
    def armProfile(self, profile_id: str) -> str:
        """Arm profile for execution."""
        try:
            if self.engine and hasattr(self.engine, "arm_profile"):
                self.engine.arm_profile(profile_id)
            return json.dumps({"success": True, "status": "ARMED"}, ensure_ascii=False)
        except Exception as e:
            logger.error("ExecutionBridge armProfile error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, result=str)
    def disarmProfile(self, profile_id: str) -> str:
        """Disarm profile from execution."""
        try:
            if self.engine and hasattr(self.engine, "disarm_profile"):
                self.engine.disarm_profile(profile_id)
            return json.dumps({"success": True, "status": "DISARMED"}, ensure_ascii=False)
        except Exception as e:
            logger.error("ExecutionBridge disarmProfile error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(result=str)
    def getEngineStatus(self) -> str:
        return json.dumps({"is_running": self._is_running})

    @Slot(result=str)
    def getQueue(self) -> str:
        """Return execution queue or scheduler entries."""
        if hasattr(self.engine, "get_queue"):
            return json.dumps(self.engine.get_queue(), ensure_ascii=False)
        if hasattr(self.engine, "scheduler") and hasattr(self.engine.scheduler, "get_queue"):
            return json.dumps(self.engine.scheduler.get_queue(), ensure_ascii=False)
        return json.dumps([], ensure_ascii=False)

    @Slot(result=str)
    def getSchedulerEntries(self) -> str:
        """Return scheduler entries."""
        if hasattr(self.engine, "get_scheduler_entries"):
            return json.dumps(self.engine.get_scheduler_entries(), ensure_ascii=False)
        if hasattr(self.engine, "scheduler") and hasattr(self.engine.scheduler, "get_entries"):
            return json.dumps(self.engine.scheduler.get_entries(), ensure_ascii=False)
        return json.dumps([], ensure_ascii=False)

    @Slot(result=str)
    def getDashboardData(self) -> str:
        """Return consolidated real-time farm monitoring dashboard payload."""
        if self.engine and hasattr(self.engine, "profile_service"):
            p_svc = self.engine.profile_service
            s_svc = getattr(self.engine, "script_service", None)
            data = build_dashboard_data(p_svc, s_svc, self.engine)
            return json.dumps(data, ensure_ascii=False)
        return json.dumps({"summary": {"total_devices": 0, "online_devices": 0, "running_devices": 0, "attention_devices": 0}, "rows": []}, ensure_ascii=False)


class DeviceBridge(QObject):
    """Bridge for the live device screen (one device at a time) and device inventory."""
    devicesChanged = Signal()
    viewerFrame = Signal(str)
    viewerState = Signal(str)

    def __init__(self, profile_service: ProfileService, parent: Optional[QObject] = None, engine: Optional[Any] = None):
        super().__init__(parent)
        self.profile_service = profile_service
        self.engine = engine
        self.viewer = DeviceViewer(
            get_profile=profile_service.get_profile if profile_service else lambda _pid: None,
            make_adapter=lambda profile: DeviceAdapterFactory.create_for_profile(profile),
            get_runner=lambda pid: (getattr(self.engine, "_runners", None) or {}).get(pid),
            on_frame=lambda data: self._emit(self.viewerFrame, data),
            on_state=lambda data: self._emit(self.viewerState, data),
        )

    @staticmethod
    def _emit(signal: Any, data: Dict[str, Any]) -> None:
        try:
            signal.emit(json.dumps(data, ensure_ascii=False))
        except RuntimeError:                      # the window is already gone
            pass

    @Slot(str, result=str)
    def openViewer(self, profile_id: str) -> str:
        """Start the live view, always view-only. Pictures arrive through viewerFrame."""
        try:
            return json.dumps(self.viewer.open(profile_id), ensure_ascii=False)
        except Exception as e:
            logger.error("openViewer failed (%s)", type(e).__name__)
            return json.dumps({"success": False, "error": "Không mở được màn hình thiết bị."}, ensure_ascii=False)

    @Slot(int)
    def closeViewer(self, session: int) -> None:
        """0 = whatever is open."""
        self.viewer.close(session or None)

    @Slot(int, bool, bool, result=str)
    def setViewerControl(self, session: int, unlocked: bool, confirmed: bool) -> str:
        return json.dumps(self.viewer.set_control(session, unlocked, confirmed), ensure_ascii=False)

    @Slot(int, float, float, int, result=str)
    def viewerTap(self, session: int, fx: float, fy: float, hold_ms: int) -> str:
        return json.dumps(self.viewer.tap(session, fx, fy, hold_ms), ensure_ascii=False)

    @Slot(int, float, float, float, float, int, result=str)
    def viewerSwipe(self, session: int, fx1: float, fy1: float, fx2: float, fy2: float, ms: int) -> str:
        return json.dumps(self.viewer.drag(session, fx1, fy1, fx2, fy2, ms), ensure_ascii=False)

    @Slot(int, result=str)
    def viewerBack(self, session: int) -> str:
        return json.dumps(self.viewer.back(session), ensure_ascii=False)

    @Slot(str, result=str)
    def restartGame(self, profile_id: str) -> str:
        """Step 1 of Recovery: restart game on device."""
        bridge = ProfileBridge(self.profile_service)
        return bridge.restartGame(profile_id)

    @Slot(str, result=str)
    def restartDevice(self, profile_id: str) -> str:
        """Step 2 of Recovery: restart specific device safely."""
        bridge = ProfileBridge(self.profile_service)
        return bridge.restartDevice(profile_id)

    @Slot(result=str)
    def getDeviceInventory(self) -> str:
        bridge = ProfileBridge(self.profile_service)
        return bridge.getDeviceInventory()

    @Slot(result=str)
    def scanNewDevices(self) -> str:
        bridge = ProfileBridge(self.profile_service)
        res = bridge.scanNewDevices()
        self.devicesChanged.emit()
        return res

    @Slot(result=str)
    def scanDevices(self) -> str:
        bridge = ProfileBridge(self.profile_service)
        return bridge.scanDevices()

    @Slot(result=str)
    def refreshDeviceStatus(self) -> str:
        return self.scanNewDevices()


class DashboardBridge(QObject):
    """Authoritative bridge dedicated to the Real-Time Farm Monitoring Dashboard."""
    dashboardUpdated = Signal()

    def __init__(
        self,
        profile_service: ProfileService,
        script_service: Optional[ScriptService] = None,
        engine: Optional[Any] = None,
        parent: Optional[QObject] = None,
    ):
        super().__init__(parent)
        self.profile_service = profile_service
        self.script_service = script_service or ScriptService(profile_service.storage)
        self.engine = engine
        self.look_settings = LookSettings(profile_service.storage)
        folder = Path(profile_service.storage.storage_path).parent       # next to the farm data
        self.screen_thumbs = ScreenThumbs(lambda: getattr(self.engine, "_runners", None), folder / "screens")
        self.city_map = CityMap(folder / "city_map.db")
        self.journal = Journal(LOG_DIR, self._account_name, lambda key: TASK_TITLE_MAP.get(key, key))
        if engine and hasattr(engine, "resources_updated"):
            engine.resources_updated.connect(lambda *_: self.dashboardUpdated.emit())
        if engine and hasattr(engine, "profile_status_updated"):
            engine.profile_status_updated.connect(lambda *_: self.dashboardUpdated.emit())
        if engine and hasattr(engine, "activity_changed"):
            engine.activity_changed.connect(lambda *_: self.dashboardUpdated.emit())

    @Slot(result=str)
    def getDashboardData(self) -> str:
        """Return complete dashboard metrics, statuses, and account snapshots."""
        data = build_dashboard_data(self.profile_service, self.script_service, self.engine)
        return json.dumps(self.city_map.fill(data), ensure_ascii=False)

    @Slot(str, str, str, result=str)
    def setCityCoords(self, account_id: str, x: str, y: str) -> str:
        """Two numbers, or both empty to forget them."""
        x, y = x.strip(), y.strip()
        if (x or y) and not (re.fullmatch(r"\d{1,4}", x) and re.fullmatch(r"\d{1,4}", y)):
            return json.dumps({"success": False, "error": "Tọa độ X và Y là hai số, ví dụ 512 và 748."}, ensure_ascii=False)
        saved = self.profile_service.update_farm_account(account_id, coord_x=x, coord_y=y)
        return json.dumps({"success": bool(saved), "error": "" if saved else "Không tìm thấy tài khoản."}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def joinAlliance(self, account_id: str, tag: str) -> str:
        """Join an alliance at the next login; tag '' = quick join."""
        error = self.profile_service.request_alliance_join(account_id, tag)
        return json.dumps({"success": not error, "error": error}, ensure_ascii=False)

    @Slot(str, result=str)
    def cancelJoinAlliance(self, account_id: str) -> str:
        done = self.profile_service.cancel_alliance_join(account_id)
        return json.dumps({"success": done, "error": "" if done else "Không tìm thấy tài khoản."}, ensure_ascii=False)

    @Slot(result=str)
    def getWallSettings(self) -> str:
        """Theme, layout, look of each phone and the version of the app."""
        return json.dumps({**self.look_settings.read(), "version": app_version()}, ensure_ascii=False)

    @Slot(str, str)
    def chooseWallSetting(self, key: str, value: str) -> None:
        self.look_settings.choose(key, value)

    @Slot(str, str)
    def setDeviceLook(self, profile_id: str, look_json: str) -> None:
        try:
            self.look_settings.set_look(profile_id, json.loads(look_json))
        except ValueError:
            logger.warning("setDeviceLook: unreadable look")

    @Slot(int, result=str)
    def getScreenThumbs(self, number: int) -> str:
        """Small pictures newer than the given number; the page keeps the older ones."""
        return json.dumps(self.screen_thumbs.newer_than(number))

    def _account_name(self, account_id: str) -> str:
        account = self.profile_service.storage.get_account(account_id)
        return account.account_name if account else ""

    @Slot(int, result=str)
    def getJournal(self, rev: int) -> str:
        """Steps of the bot in plain words, only those that are new or changed since the given number."""
        return json.dumps(self.journal.since(rev), ensure_ascii=False)

    @Slot(int, result=str)
    def getJournalDetail(self, row_id: int) -> str:
        return json.dumps(self.journal.detail(row_id), ensure_ascii=False)

    @Slot(str, result=str)
    def getJournalPicture(self, name: str) -> str:
        """The picture the bot saved at a failure, or nothing when it was cleaned up since."""
        return self.journal.picture(name) or ""

    @Slot(result=str)
    def exportLogs(self) -> str:
        """Ask where to, then pack the whole log for support."""
        from PyQt6.QtWidgets import QFileDialog

        name = f"nhat-ky-AOZ-{time.strftime('%Y%m%d-%H%M')}.zip"
        path, _ = QFileDialog.getSaveFileName(None, "Lưu nhật ký", str(Path.home() / "Desktop" / name), "ZIP (*.zip)")
        if not path:
            return json.dumps({"success": False, "cancelled": True})
        try:
            count = export_logs_archive(path, str(LOG_DIR))
        except OSError as exc:
            logger.error("exportLogs failed: %s", exc)
            return json.dumps({"success": False, "error": str(exc)}, ensure_ascii=False)
        return json.dumps({"success": True, "count": count, "path": path}, ensure_ascii=False)

    @Slot()
    def notifyDashboardUpdated(self) -> None:
        """Emit dashboard updated signal to connected WebEngine listeners."""
        self.dashboardUpdated.emit()

    @Slot(str, str, result=str)
    def refresh_account_resources(self, profile_id: str, account_id: str) -> str:
        result = refresh_account_resources(profile_id, account_id, engine=self.engine,
                                           storage=self.profile_service.storage)
        if result.get("status") == "SUCCESS":
            self.notifyDashboardUpdated()
        return json.dumps(result, ensure_ascii=False)

    @Slot(str, result=str)
    def getAccountResources(self, account_id: str) -> str:
        """Retrieve resource snapshot for account."""
        res = self.profile_service.get_account_resources(account_id)
        if res is not None:
            return json.dumps({"success": True, "resources": res}, ensure_ascii=False)
        return json.dumps({"success": False, "error": "Account not found or no resources", "resources": {}}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def updateAccountResources(self, account_id: str, data_json: str) -> str:
        """Persist updated resource snapshot for account."""
        try:
            data = json.loads(data_json)
            updated = self.profile_service.update_account_resources(account_id, data)
            if updated:
                self.dashboardUpdated.emit()
                return json.dumps({"success": True, "account_id": account_id}, ensure_ascii=False)
            return json.dumps({"success": False, "error": "Account not found"}, ensure_ascii=False)
        except Exception as e:
            logger.error("updateAccountResources error: %s", e)
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def selectAccount(self, profile_id: str, account_id: str) -> str:
        """
        Select target account on Dashboard for profile when IDLE/WAITING.
        Locked when profile is actively RUNNING.
        Does NOT trigger game launch or SwitchAccountTask.
        """
        try:
            if self.engine and hasattr(self.engine, "is_profile_running") and self.engine.is_profile_running(profile_id):
                return json.dumps({
                    "success": False,
                    "status": "LOCKED_WHILE_RUNNING",
                    "error": "Không thể đổi Account khi Profile đang thực thi."
                }, ensure_ascii=False)

            prof = self.profile_service.select_dashboard_account(profile_id, account_id)
            if not prof:
                return json.dumps({"success": False, "status": "NOT_FOUND", "error": "Profile not found"}, ensure_ascii=False)

            data = build_dashboard_data(self.profile_service, self.script_service, self.engine)
            row = next((r for r in data.get("rows", []) if r.get("id") == profile_id), None)
            self.dashboardUpdated.emit()
            return json.dumps({
                "success": True,
                "status": "SELECTED",
                "profile_id": profile_id,
                "selected_account_id": account_id,
                "row": row,
            }, ensure_ascii=False)
        except Exception as e:
            logger.error("DashboardBridge.selectAccount error: %s", e)
            return json.dumps({"success": False, "status": "ERROR", "error": str(e)}, ensure_ascii=False)

    @Slot(str, str, result=str)
    def selectDashboardAccount(self, profile_id: str, account_id: str) -> str:
        """Alias for selectAccount."""
        return self.selectAccount(profile_id, account_id)


class AlertBridge(QObject):
    """Phone alert settings, and the link from blocked profiles to the user's phone."""
    testFinished = Signal(str)

    def __init__(self, alerts: Any, profile_service: ProfileService, engine: Optional[Any] = None,
                 parent: Optional[QObject] = None):
        super().__init__(parent)
        self.alerts = alerts
        self.profile_service = profile_service
        if engine and hasattr(engine, "profile_blocked_alert"):
            engine.profile_blocked_alert.connect(self._on_profile_blocked)

    def _on_profile_blocked(self, profile_id: str, reason: str) -> None:
        try:
            profile = self.profile_service.get_profile(profile_id)
            self.alerts.profile_blocked(profile_id, profile.name if profile else profile_id, reason)
        except Exception:
            logger.exception("Phone alert failed for profile %s", profile_id)

    def _state(self) -> Dict[str, Any]:
        qr = ""
        if self.alerts.enabled:
            try:
                qr = self.alerts.qr_data_uri()
            except Exception:
                logger.exception("Could not draw the phone alert QR code")   # the channel name still works
        return {"success": True, "enabled": self.alerts.enabled, "on_cycle": self.alerts.on_cycle,
                "topic": self.alerts.topic, "qr": qr}

    @Slot(result=str)
    def getAlertSettings(self) -> str:
        return json.dumps(self._state(), ensure_ascii=False)

    @Slot(bool, bool, result=str)
    def saveAlertSettings(self, enabled: bool, on_cycle: bool) -> str:
        try:
            self.alerts.update(enabled, on_cycle)
            return json.dumps(self._state(), ensure_ascii=False)
        except Exception as e:
            logger.exception("saveAlertSettings failed")
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    @Slot()
    def sendTestAlert(self) -> None:
        """Answer comes through testFinished: the network call must not freeze the window."""
        def work():
            try:
                ok, error = self.alerts.send_test()
            except Exception as e:
                logger.exception("sendTestAlert failed")
                ok, error = False, str(e)
            self.testFinished.emit(json.dumps({"success": ok, "error": error}, ensure_ascii=False))
        threading.Thread(target=work, name="phone-alert-test", daemon=True).start()


# Authoritative Alias
SchedulerBridge = ExecutionBridge
