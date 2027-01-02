"""The part of ProfileRunner that decides whether a script and its tasks run now.

* conditions of a task (run_conditions) and the record of its runs,
* the two script templates of a city: which one is on turn, and the change between them (services/stages.py),
* when a city that is still growing wakes up: building decides, gathering joins it.

Scripts without a level range and tasks without conditions pass through unchanged.
"""
from __future__ import annotations

import logging
import os
import time
from typing import Any, Dict, List, Optional

from aoz_desktop.runtime import run_conditions
from aoz_desktop.runtime.run_conditions import RunLedger, Skip
from aoz_desktop.runtime.scheduler import JOIN_BUILDING_S, growing_wake
from aoz_desktop.services.stages import LATE, OVER, RUN, WAIT, is_growing, is_ranged

logger = logging.getLogger(__name__)

_PATTERNS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "patterns"))
SHORT_OF_RESOURCES = ("INSUFFICIENT_RESOURCES", "GOLD_CONFIRMATION_BLOCKED")
BUILD_VISIT_NOTE = "Lượt ghé ngắn: chỉ xây và thu thập"
BUILD_VISIT_TASKS = ("city_expansion_task", "building_upgrade_task", "gather_task")
SHORT_RUN_NOTE = "Lượt ngắn: công trình đang xây, chỉ làm việc đến hạn và thu thập"
SEVEN_DAY = "seven_day_plan_task"


def waiting_note(task_key: str, res: Any) -> str:
    """Nothing went wrong, the city just cannot build now: the reason in words for the user. "" = a real result."""
    result = str(getattr(res, "result_type", "") or "").upper()
    if task_key != "building_upgrade_task" or getattr(res, "success", False) is True \
            or result not in ("QUEUE_BUSY", *SHORT_OF_RESOURCES) \
            or "ambiguous" in str(getattr(res, "summary", "") or "").lower():       # the team could not be seen
        return ""
    at = getattr(res, "next_wake_at", None)
    left = (at - time.time()) / 60 if isinstance(at, (int, float)) and not isinstance(at, bool) else 0
    if result == "QUEUE_BUSY" and left >= 1:
        return f"Đội xây đang bận, còn khoảng {int(left)} phút"
    from aoz_desktop.services.journal_text import SKIP
    return SKIP[result]


class RunFlow:
    """Mixin of ProfileRunner."""

    LEVEL_RECHECK_S = 3 * 3600.0             # a script that waits for the city level looks again after this
    SECOND_LOOK_S = 35 * 60.0                # ... after this when one more reading is all that is missing
    LEVEL_RETRY_S = 1800.0                   # an unreadable level is not looked for in every run
    FULL_VISIT_S = 4 * 3600.0                # a growing city gets the whole script this often, in between only building
    YIELD_S = 600.0                          # a gather-only run lets a build run of another account go first

    _run_from = 0.0                          # start of the running script; also names the run for the city level
    _short_run = False                       # only what is due, and gathering: the buildings are not ready yet
    _build_visit = False                     # building is due, but the whole script ran not long ago
    _cond_skips: List[Optional[float]] = []  # when the tasks left out in this run could run; None = not known
    _main_short: Optional[Dict[str, bool]] = None      # account -> its main building lacked resources last time
    _level_tried: Optional[Dict[str, float]] = None

    # -- conditions of one task ---------------------------------------------------------------------------------
    def _condition_skip(self, account_id: str, script_id: str, task_key: str) -> Optional[Skip]:
        """Why this task is left out of the running script; None = it may run."""
        try:
            config = self.script_service.get_effective_task_config(
                account_id=account_id, script_id=script_id, task_key=task_key, profile_id=self.profile_id)
            want = run_conditions.rules(config)
            key = self.script_service.registry.normalize_key(task_key)
            if self._build_visit and key not in BUILD_VISIT_TASKS:
                return Skip(BUILD_VISIT_NOTE, self._full_visit_at(account_id, script_id))
            if want:
                storage = self.profile_service.storage
                skip = run_conditions.check(config, getattr(storage.get_account(account_id), "city_level", None),
                                            RunLedger(storage, account_id).record(key))
                if skip:
                    return skip
            if self._short_run and key != "gather_task" and not any(name in want for name in run_conditions.TIME_KEYS):
                return Skip(SHORT_RUN_NOTE, self.scheduler.get_building_wake(self.profile_id, account_id, script_id))
            if key == "army_task" and (self._main_short or {}).get(account_id) \
                    and is_growing(self.script_service.get_script(script_id)):
                return Skip("Hoãn tuyển lính: công trình chính đang thiếu tài nguyên")
        except Exception:
            logger.exception("Conditions of %s could not be checked; the task runs", task_key)
        return None

    def _still_expanding(self, account_id: str) -> bool:
        """City Expansion is part of the running script and has plots left. Until then the game opens the city on the
        next plot, where the alliance building is out of sight (2027-01-01: 61 of 103 visits, none in finished cities)."""
        try:
            script_id = self._current_script_id
            script = self.script_service.get_script(script_id) if script_id else None
            normalize = self.script_service.registry.normalize_key
            return any(normalize(t.task_key) == "city_expansion_task" and self.script_service.resolve_effective_task_state(
                account_id=account_id, script_id=script_id, task_key=t.task_key, profile_id=self.profile_id).get("enabled", True)
                for t in (script.tasks if script else [])) \
                and not self.profile_service.expansion_over(self.profile_service.city_progress(account_id))
        except Exception:
            logger.exception("Whether the city is still expanding could not be told")
            return False

    def _note_task_run(self, account_id: str, key: str, res: Any) -> None:
        """Enter a finished task in the run record. Partial runs (daily jobs, early fights, filler) do not count."""
        if self._filler_now is not None or getattr(self, "_challenge_now", None) \
                or getattr(self, "_daily_jobs_phase", None) == "_jobs_only":
            return
        try:
            telemetry = dict(getattr(res, "telemetry", None) or {})
            result = str(getattr(res, "result_type", "") or "").upper()
            if key in ("city_expansion_task", "building_upgrade_task"):
                # A plot lost for want of soldiers waits for the army task; putting that off locks the city for good
                # (Longan, 2027-01-02).
                short = (result in SHORT_OF_RESOURCES and not telemetry.get("needs_troops")) \
                    or bool(telemetry.get("main_short"))
                if short or res.success:
                    self._main_short = {**(self._main_short or {}), account_id: short}
            ledger = RunLedger(self.profile_service.storage, account_id)
            if waiting_note(key, res):
                pass                         # neither a good run nor a failure
            elif res.success is not True:
                ledger.failure(key)
            elif not (key == "monster_task" and telemetry.get("dispatched_fleets") == 0):
                ledger.success(key)          # no fleet sent (all slots taken, no fuel): not one of today's runs
            if key == "city_development_task" and telemetry.get("harvested") is True:
                ledger.success("city_harvest_task")
        except Exception:
            logger.exception("Run of %s could not be recorded", key)

    def _monster_ledger(self, account_id: str) -> Any:
        try:
            from monster_auto import MonsterLedger
            return MonsterLedger(self.profile_service.storage, account_id)
        except Exception as exc:
            logger.error("[RUNTIME] Automatic monster level is not available: %s", exc)
            return None

    def _wake_for_conditions(self, account_id: str, script: Any, priority_index: int, history: List[Dict[str, Any]],
                             schedule: Dict[str, Any]) -> None:
        """Every step was left out: come back when the first of them may run, not at the next ordinary time."""
        if not self._cond_skips or any(item.get("status") != "SKIPPED" for item in history) \
                or (schedule.get("schedule_config") or {}).get("cron_times"):
            return
        now = time.time()
        at = min(until or now + self.LEVEL_RECHECK_S for until in self._cond_skips)
        queued = [q for q in self.scheduler.queued_items(self.profile_id)
                  if (q.account_id, q.script_id) == (account_id, script.id) and q.priority_index >= 0]
        if queued and queued[0].due_timestamp < at:
            self.scheduler.schedule_script(self.profile_id, account_id, script.id, max(0, priority_index), at, "USER")
            self._emit("log_emitted", "INFO", "SCHEDULER",
                       f"Mọi bước của '{script.name}' đều chưa đến lượt, chạy lại lúc "
                       f"{time.strftime('%H:%M %d/%m', time.localtime(at))}.")

    # -- city level -----------------------------------------------------------------------------------------------
    def _read_level_at_start(self, account_id: str, urgent: bool = False) -> None:
        """Go to the World Map and read the city level. A failure changes nothing: the first task finds its own way."""
        tried, now = self._level_tried or {}, time.monotonic()
        if not self._city_name_confirmed(account_id) or self._stop_event.is_set() \
                or (not urgent and now - tried.get(account_id, float("-inf")) < self.LEVEL_RETRY_S):
            return
        self._level_tried = {**tried, account_id: now}
        try:
            from entry_recovery import EntryRecovery, EntryState
            recovery = EntryRecovery(self._device_adapter, pattern_dir=_PATTERNS_DIR)
            ok, _, why = recovery.safe_return_to_target(
                target_state=EntryState.WORLD_MAP_READY, navigation_context={"task_key": "city_level", "phase": "ENTRY"},
                max_steps=4, stop_event=self._stop_event)
            if not ok:
                self._emit("log_emitted", "INFO", "RESOURCES", f"Chưa ra được bản đồ để đọc cấp thành phố ({why}).")
                return
            self._level_seen_at = {k: v for k, v in (self._level_seen_at or {}).items() if k != account_id}
            self._read_city_level_on_map(account_id, recovery.capture_screenshot)
        except InterruptedError:
            raise
        except Exception as exc:
            logger.warning("City level could not be read at the start: %s", exc)

    # -- which template is on turn ---------------------------------------------------------------------------------
    def _script_may_start(self, profile: Any, account_id: str, script: Any, priority_index: int, logged_in: bool) -> bool:
        """False = another template is on turn, or the city is still too small: the script was put off."""
        try:
            if logged_in and getattr(self.profile_service.storage.get_account(account_id), "city_level", 0) is None:
                self._read_level_at_start(account_id)
            return not is_ranged(script) or self._stage_allows(profile, account_id, script, priority_index, logged_in)
        except InterruptedError:             # stopped by the user
            return False
        except Exception:
            logger.exception("Template of account %s could not be worked out; the script runs", account_id)
            return True

    def _stage_allows(self, profile: Any, account_id: str, script: Any, priority_index: int, logged_in: bool) -> bool:
        stages, storage = self.profile_service.stages, self.profile_service.storage
        stages.seen_before(account_id, self._run_from)
        released = stages.released(profile.id, account_id)
        if released:
            self._stage_moved(profile, account_id, released, starting=script.id)
        choice = stages.choice(profile.id, account_id, script)
        known = stages.confirmed_level(account_id) is not None
        if known and choice == LATE:
            self._tell_late(account_id, script)
        if known and choice in (RUN, LATE):
            return True
        others = stages.current(profile.id, account_id, but=script.id)
        looks = not known or (choice == WAIT and not others and not stages.being_created(storage.get_account(account_id)))
        if looks and not logged_in:
            return True                      # the level has to be read first
        if looks:
            self._read_level_at_start(account_id, urgent=True)
            before = stages.choices(profile.id, account_id)
            if stages.see_level(account_id, self._run_from):
                self._stage_moved(profile, account_id, before, first=not known, starting=script.id)
            choice = stages.choice(profile.id, account_id, script)
            if choice in (RUN, LATE):
                return True
        self._put_off(profile, account_id, script, priority_index)
        return False

    def _tell_late(self, account_id: str, script: Any) -> None:
        if self.profile_service.stages.tell_late_once(account_id):
            self._tell_user(f"{self._account_name(account_id)}: thành phố đã qua cấp {script.level_to}",
                            f"Tài khoản chưa có kịch bản nào cho cấp này nên bot vẫn chạy phần còn lại của "
                            f"'{script.name}'. Hãy gán thêm Mẫu sau cho tài khoản.")

    def _put_off(self, profile: Any, account_id: str, script: Any, priority_index: int) -> None:
        """Not on turn. It stays in the schedule and is looked at again now and then, so that nothing gets lost when
        the user switches the other script off."""
        stages, now = self.profile_service.stages, time.time()
        reason = stages.wait_reason(profile.id, account_id, script.id) or "Chưa đến lượt"
        others = stages.current(profile.id, account_id, but=script.id)
        level = getattr(self.profile_service.storage.get_account(account_id), "city_level", None) or 0
        at = now + (self.SECOND_LOOK_S if not others and level >= script.level_from else self.LEVEL_RECHECK_S)
        self._cycle_deferred = True
        self.scheduler._task_offsets.pop((profile.id, account_id, script.id), None)
        automatic = self.script_service.resolve_effective_schedule(
            profile_id=profile.id, account_id=account_id, script_id=script.id).get("auto_schedule_enabled", True)
        if automatic:
            self.scheduler.schedule_script(profile.id, account_id, script.id, max(0, priority_index), at, "USER")
        else:
            self.scheduler.remove_queued_item(profile.id, account_id, script.id)
        for other in others:
            if not self.scheduler.has_queued_item(profile.id, account_id, other.id):
                self.scheduler.schedule_script(profile.id, account_id, other.id, self._script_order(profile.id, other.id), now)
        self._emit("log_emitted", "INFO", "SCRIPT", f"Chưa chạy '{script.name}': {reason}." + (
            f" Đang dùng '{others[0].name}'." if others else ""))

    def _script_order(self, profile_id: str, script_id: str) -> int:
        order = [o.script_id for o in self.profile_service.get_profile_default_scripts(profile_id)]
        return order.index(script_id) if script_id in order else 0

    def _is_put_off(self, account_id: str, script_id: str) -> bool:
        """This entry of the schedule only keeps a template's place while another one is on turn."""
        script = self.script_service.get_script(script_id)
        if not is_ranged(script):
            return False
        stages = self.profile_service.stages
        return stages.choice(self.profile_id, account_id, script) in (WAIT, OVER) \
            and bool(stages.current(self.profile_id, account_id, but=script_id))

    def _stage_moved(self, profile: Any, account_id: str, before: Dict[str, str], first: bool = False,
                     starting: str = "") -> None:
        """The confirmed level rose: hand the account over to the script that covers it now."""
        stages, now = self.profile_service.stages, time.time()
        after = stages.choices(profile.id, account_id)
        old = [sid for sid, choice in after.items() if choice == OVER and before.get(sid) in (RUN, LATE)]
        new = [s for s in stages.current(profile.id, account_id) if before.get(s.id) == WAIT]
        if not new:
            return
        for sid in old:
            self.scheduler.move_wakes(profile.id, account_id, sid, new[0].id)
            memory = self._gather_memory.pop((account_id, sid), None)
            if memory:
                self._gather_memory[(account_id, new[0].id)] = memory
        for script in (s for s in new if s.id != starting):
            self.scheduler.schedule_script(profile.id, account_id, script.id, self._script_order(profile.id, script.id), now)
        names = " và ".join(f"'{s.name}'" for s in new)
        if first or not old:                 # the first look at a grown city is no news
            self._emit("log_emitted", "INFO", "SCRIPT", f"Tài khoản '{self._account_name(account_id)}' dùng {names}.")
            return
        stages.carry(account_id, old[0], now)
        self._tell_user(f"{self._account_name(account_id)}: chuyển sang {names}",
                        f"Thành phố đã lên cấp {stages.confirmed_level(account_id)}.")

    def _stage_after_run(self, profile: Any, account_id: str, script: Any) -> bool:
        """End of a script, the only moment a running template may give way. True = this one is not on turn any more."""
        try:
            stages = self.profile_service.stages
            before = stages.choices(profile.id, account_id)
            if not before:
                return False
            rose = stages.see_level(account_id, self._run_from)
            released = stages.released(profile.id, account_id)      # City Expansion took the last plot in this run
            if rose or released:
                self._stage_moved(profile, account_id, before if rose else released)
            choice = stages.choice(profile.id, account_id, script)
            if choice == LATE:
                self._tell_late(account_id, script)
            return choice == OVER
        except Exception:
            logger.exception("Template of account %s could not be updated", account_id)
            return False

    # -- the 7-day plan of the first template goes on after the change ------------------------------------------------
    def _carried_plan(self, profile: Any, account_id: str, script: Any) -> Optional[str]:
        """Task key of the unfinished 7-day plan that the previous template of this account had; None = nothing to do."""
        try:
            stages, now = self.profile_service.stages, time.time()
            if not is_ranged(script):
                return None
            old = stages.carried_script(account_id, now)
            normalize = self.script_service.registry.normalize_key
            if not old or old == script.id or any(normalize(t.task_key) == SEVEN_DAY for t in script.tasks) \
                    or not self.script_service.is_script_assigned_enabled(profile.id, account_id, old):
                return None
            task_key = next((t.task_key for t in self.script_service.get_script(old).tasks
                             if normalize(t.task_key) == SEVEN_DAY), None)
            if task_key is None or not self.script_service.resolve_effective_task_state(
                    account_id=account_id, script_id=old, task_key=task_key, profile_id=profile.id).get("enabled", True):
                return None
            from seven_day_plan_task import GONE_DAYS, ChallengeLedger
            seen = self.profile_service.storage.load_raw_setting(f"{ChallengeLedger.PREFIX}{account_id}")
            if isinstance(seen, dict) and int(seen.get("gone_days") or 0) >= GONE_DAYS:
                return None                  # the event is over
            return None if self._condition_skip(account_id, old, task_key) else task_key
        except Exception:
            logger.exception("The 7-day plan of the previous template was left out")
            return None

    def _run_carried_plan(self, profile: Any, account_id: str, script: Any, priority_index: int) -> None:
        task_key = self._carried_plan(profile, account_id, script)
        if task_key is None:
            return
        self._current_step_text = "Kế hoạch 7 ngày (làm nốt từ mẫu trước)"
        self._task_status = "RUNNING"
        self._task_started_ts = time.time()
        self._last_task_error = None
        self._execute_single_task_with_recovery(profile, account_id, script.id, priority_index, task_key)

    # -- a growing city: building decides when it wakes up ---------------------------------------------------------------
    def _is_short_run(self, account_id: str, script: Any, priority_index: int) -> bool:
        """Only the gather fleets brought us here, and the next building is still more than an hour away."""
        if priority_index < 0 or not is_growing(script):
            return False
        now = time.time()
        building = self.scheduler.get_building_wake(self.profile_id, account_id, script.id)
        gather = self.scheduler.get_gather_wake(self.profile_id, account_id, script.id)
        return bool(building and gather and gather <= now and building - now > JOIN_BUILDING_S
                    and self._follows_dynamic_schedule(account_id, script.id))

    def _full_visit_at(self, account_id: str, script_id: str) -> float:
        """From when on the whole script runs again. 0 = it never ran to its end."""
        last = float(RunLedger(self.profile_service.storage, account_id).record(f"full_visit:{script_id}").get("last_ok") or 0)
        return last + self.FULL_VISIT_S if 0 < last <= time.time() else 0.0

    def _is_build_visit(self, account_id: str, script: Any, priority_index: int) -> bool:
        """The schedule brought us here for the building; everything else had its turn a short while ago."""
        return priority_index >= 0 and is_growing(script) and self._follows_dynamic_schedule(account_id, script.id) \
            and time.time() < self._full_visit_at(account_id, script.id)

    def _note_visit(self, account_id: str, script: Any) -> None:
        """The script came to its end."""
        try:
            if is_growing(script) and not self._short_run and not self._build_visit:
                RunLedger(self.profile_service.storage, account_id).success(f"full_visit:{script.id}")
        except Exception:
            logger.exception("The full visit could not be recorded")

    def _let_builders_go_first(self, account_id: str, script: Any, priority_index: int) -> bool:
        """Settle whether this is a short run. True = it was put off, because another account is due with real work."""
        self._short_run = self._build_visit = False
        try:
            if not self._is_short_run(account_id, script, priority_index):
                self._build_visit = self._is_build_visit(account_id, script, priority_index)
                if self._build_visit:
                    at = time.strftime("%H:%M", time.localtime(self._full_visit_at(account_id, script.id)))
                    self._emit("log_emitted", "INFO", "SCRIPT", f"{BUILD_VISIT_NOTE}; lượt đầy đủ từ {at}.")
                return False
            now = time.time()
            for item in self.scheduler.queued_items(self.profile_id):
                if item.account_id == account_id or item.due_timestamp > now \
                        or not self.script_service.is_script_assigned_enabled(self.profile_id, item.account_id, item.script_id) \
                        or self._is_put_off(item.account_id, item.script_id) \
                        or self._is_short_run(item.account_id, self.script_service.get_script(item.script_id), item.priority_index):
                    continue
                at = now + self.YIELD_S
                building = self.scheduler.get_building_wake(self.profile_id, account_id, script.id)
                self._postpone_script(account_id, script.id, priority_index,
                                      at if building - at > JOIN_BUILDING_S else building)
                self._emit("log_emitted", "INFO", "SCHEDULER",
                           "Lùi lượt thu thập của tài khoản này: tài khoản khác đang đến giờ xây.")
                return True
            self._short_run = True
            self._emit("log_emitted", "INFO", "SCRIPT", f"{SHORT_RUN_NOTE}.")
        except Exception:
            logger.exception("Kind of run could not be settled; the whole script runs")
        return False

    def _plan_growing_wake(self, account_id: str, script: Any, priority_index: int, schedule: Dict[str, Any]) -> None:
        """After the ordinary requeue: put the next run where building needs it."""
        if not is_growing(script) or not self._follows_dynamic_schedule(account_id, script.id):
            return
        now, key = time.time(), (self.profile_id, account_id, script.id)
        building, gather = (at if at and at > now else None for at in (
            self.scheduler.get_building_wake(*key), self.scheduler.get_gather_wake(*key)))
        due = growing_wake(building, gather)
        if building is None and not self.profile_service.city_task_done(account_id, "city_expansion_task"):
            # The build team may be idle for want of resources: do not wait hours for a fleet.
            minutes = float((schedule.get("schedule_config") or {}).get("fallback_minutes") or 60)
            due = min(due or float("inf"), now + max(60.0, minutes * 60))
        if due is not None:
            self.scheduler.schedule_script(*key, max(0, priority_index), due,
                                           "GATHER" if due == gather else "BUILDING_UPGRADE" if due == building
                                           else "GATHER_FALLBACK")
