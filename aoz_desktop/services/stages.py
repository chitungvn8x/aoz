"""Which script template does an account use now? Scripts with a level range (level_from / level_to) take turns.

The decision follows a confirmed city level that only rises: a level counts once it was seen in two different runs,
so one bad picture never moves a city on. Scripts without a range are not concerned at all.
"""
from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

RUN, LATE, WAIT, OVER = "RUN", "LATE", "WAIT", "OVER"
# RUN: the script covers the level.   LATE: the city outgrew it, but nothing else covers the level, so it goes on.
# WAIT: the city is still too small.  OVER: the city outgrew it and another script took over.
HOLD_S = 3 * 86400.0                         # the last plot of City Expansion holds the first template at most this long
EXPANSION = "city_expansion_task"
HOLD_TEXT = "Chờ khai phá xong khu đất cuối"
CARRY_S = 8 * 86400.0                        # the 7-day plan of the first template is followed at most this long


def _level(script: Any, name: str) -> int:
    value = getattr(script, name, 0)
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def is_ranged(script: Any) -> bool:
    return bool(_level(script, "level_from") or _level(script, "level_to"))


def is_growing(script: Any) -> bool:
    """A script for the time until a certain level: building decides when it runs."""
    return _level(script, "level_to") > 0


def covers(script: Any, level: int) -> bool:
    high = _level(script, "level_to")
    return _level(script, "level_from") <= level and (not high or level <= high)


class StageBook:
    def __init__(self, storage: Any, script_service: Any):
        self.storage, self.scripts = storage, script_service

    # -- what is known about the city ----------------------------------------------------------------------
    def _account(self, account_id: str) -> Any:
        return self.storage.get_account(account_id)

    @staticmethod
    def _state(account: Any) -> Dict[str, Any]:
        state = getattr(account, "city_stage", None)
        return dict(state) if isinstance(state, dict) else {}

    def state(self, account_id: str) -> Dict[str, Any]:
        return self._state(self._account(account_id))

    def _save(self, account_id: str, **changes: Any) -> None:
        account = self._account(account_id)
        if account:
            account.city_stage = {**self._state(account), **changes}
            self.storage.save_account(account)

    @staticmethod
    def being_created(account: Any) -> bool:
        return getattr(account, "creation_state", "") in ("PENDING", "OPENING")

    def confirmed_level(self, account_id: str) -> Optional[int]:
        """None = not known yet. A city that is still being created has no level worth asking for."""
        account = self._account(account_id)
        return 1 if self.being_created(account) else self._state(account).get("level")

    def see_level(self, account_id: str, run: float) -> bool:
        """The city level was read since *run* (the start of this run)? Take it into account. True = the
        confirmed level rose. Seeing the same level twice in one run counts once."""
        account = self._account(account_id)
        level = getattr(account, "city_level", None)
        if not isinstance(level, int) or self.being_created(account) or float(account.city_level_at or 0) < run:
            return False
        state = self._state(account)
        confirmed, seen, changes = state.get("level"), state.get("seen"), {"seen": level, "seen_run": run}
        if seen is not None and state.get("seen_run") != run and min(seen, level) > (confirmed or 0):
            changes["level"], changes["level_at"] = min(seen, level), run
        self._save(account_id, **changes)
        return "level" in changes

    def seen_before(self, account_id: str, run: float) -> None:
        """First run with a level range: the level saved by earlier runs counts as seen once."""
        account = self._account(account_id)
        level = getattr(account, "city_level", None)
        if isinstance(level, int) and self._state(account).get("seen") is None and 0 < float(account.city_level_at or 0) < run:
            self._save(account_id, seen=level, seen_run=float(account.city_level_at))

    # -- the scripts of an account ----------------------------------------------------------------------------
    def ranged_scripts(self, profile_id: str, account_id: str) -> List[Any]:
        """Scripts with a level range that are switched on for this account, in the order of the phone."""
        order = [o.script_id for o in sorted(self.storage.list_profile_overrides(profile_id=profile_id),
                                             key=lambda o: o.priority_index) if o.profile_id == profile_id]
        found = [self.scripts.get_script(sid) for sid in order] if order else self.scripts.list_scripts()
        return [s for s in found if s and is_ranged(s)
                and self.scripts.is_script_assigned_enabled(profile_id, account_id, s.id)]

    def _runs_by_itself(self, profile_id: str, account_id: str, script: Any) -> bool:
        return bool(self.scripts.resolve_effective_schedule(
            profile_id=profile_id, account_id=account_id, script_id=script.id).get("auto_schedule_enabled", True))

    def _expands(self, profile_id: str, account_id: str, script: Any) -> bool:
        key = next((t.task_key for t in script.tasks if self.scripts.registry.normalize_key(t.task_key) == EXPANSION), None)
        return key is not None and bool(self.scripts.resolve_effective_task_state(
            account_id=account_id, script_id=script.id, task_key=key, profile_id=profile_id).get("enabled", True))

    def held_level(self, profile_id: str, account_id: str) -> Optional[int]:
        """The city has just outgrown the first template, but City Expansion still has the plot to take that this very
        level opens: the last level of that template, on which the account stays. None = nothing holds it."""
        account = self._account(account_id)
        state, progress = self._state(account), getattr(account, "city_progress", None)
        level = state.get("level")
        if not level or not isinstance(progress, dict) or "hall_building" not in progress:
            return None                      # City Expansion never worked here: a city somebody else built
        if progress.get("expansion_done") and progress.get("last_plot"):
            return None
        if state.get("level_at") and time.time() - float(state["level_at"]) > HOLD_S:
            return None
        return next((level - 1 for s in self.ranged_scripts(profile_id, account_id) if _level(s, "level_to") == level - 1
                     and self._runs_by_itself(profile_id, account_id, s) and self._expands(profile_id, account_id, s)), None)

    def stage_level(self, profile_id: str, account_id: str) -> int:
        return self.held_level(profile_id, account_id) or self.confirmed_level(account_id) or 1

    def released(self, profile_id: str, account_id: str) -> Optional[Dict[str, str]]:
        """The first template was held until now and may give way: the choices as they were. Told once."""
        held, was = self.held_level(profile_id, account_id), self.state(account_id).get("held")
        if held != was:
            self._save(account_id, held=held)
        if held or not was:
            return None
        return {s.id: self.choice(profile_id, account_id, s, was) for s in self.ranged_scripts(profile_id, account_id)}

    def current(self, profile_id: str, account_id: str, but: str = "", level: Optional[int] = None) -> List[Any]:
        """The scripts that cover the level now and run by themselves; *but*: leave this one out."""
        level = level or self.stage_level(profile_id, account_id)
        return [s for s in self.ranged_scripts(profile_id, account_id)
                if s.id != but and covers(s, level) and self._runs_by_itself(profile_id, account_id, s)]

    def choice(self, profile_id: str, account_id: str, script: Any, level: Optional[int] = None) -> str:
        if not is_ranged(script):
            return RUN
        level = level or self.stage_level(profile_id, account_id)
        if covers(script, level):
            return RUN
        if level < _level(script, "level_from"):
            return WAIT
        return OVER if self.current(profile_id, account_id, but=script.id, level=level) else LATE

    def choices(self, profile_id: str, account_id: str) -> Dict[str, str]:
        return {s.id: self.choice(profile_id, account_id, s) for s in self.ranged_scripts(profile_id, account_id)}

    # -- remarks that belong to the stage ---------------------------------------------------------------------
    def tell_late_once(self, account_id: str) -> bool:
        if self.state(account_id).get("late_told"):
            return False
        self._save(account_id, late_told=True)
        return True

    def carry(self, account_id: str, script_id: str, now: float) -> None:
        """The city moved on from this script: its unfinished 7-day plan is followed for a while."""
        self._save(account_id, carry_from=script_id, carry_until=now + CARRY_S)

    def carried_script(self, account_id: str, now: float) -> str:
        state = self.state(account_id)
        return str(state.get("carry_from") or "") if now < float(state.get("carry_until") or 0) else ""

    # -- for the user ---------------------------------------------------------------------------------------------
    def wait_reason(self, profile_id: str, account_id: str, script_id: str) -> Optional[str]:
        """Why an assigned script with a level range does not run for this account now; None = it does."""
        script, account = self.scripts.get_script(script_id), self._account(account_id)
        if not account or not is_ranged(script):
            return None
        choice, low = self.choice(profile_id, account_id, script), _level(script, "level_from")
        shown = getattr(account, "city_level", None)
        if choice == OVER:
            return f"Chỉ chạy đến cấp {_level(script, 'level_to')}, hiện cấp {max(shown or 0, self.confirmed_level(account_id) or 0)}"
        if choice != WAIT:
            return None
        if self.being_created(account):
            return "Chờ tạo xong tài khoản"
        if (self.confirmed_level(account_id) or 0) >= low:
            return HOLD_TEXT
        if shown is None:
            return "Chờ đọc được cấp thành phố"
        if shown < low:
            return f"Chờ cấp {low}, hiện cấp {shown}"
        return f"Đã thấy cấp {shown}, chờ đọc lại ở một lượt nữa"

    def view(self, account_id: str) -> Dict[str, Any]:
        account = self._account(account_id)
        shown = getattr(account, "city_level", None)
        scripts = self.ranged_scripts(account.profile_id, account_id) if account else []
        if not scripts:
            return {"stage": None, "level": shown, "text": ""}
        level = self.stage_level(account.profile_id, account_id)
        starts = [_level(s, "level_from") for s in scripts if _level(s, "level_from") > 1]
        ends = [_level(s, "level_to") + 1 for s in scripts if _level(s, "level_to")]
        border = min(starts or ends)
        late = level >= border
        text = "Mẫu sau" if late and starts else "Mẫu đầu" if ends else "Chờ Mẫu sau"
        if self.being_created(account):
            text += ", đang tạo tài khoản"
        elif shown is None:
            text += ", chưa đọc được cấp"
        else:
            text += f", thành phố cấp {shown}"
            if not late and shown >= border:
                held = (self.confirmed_level(account_id) or 0) >= border
                text += f" ({HOLD_TEXT[0].lower()}{HOLD_TEXT[1:]})" if held else " (chờ đọc lại ở một lượt nữa)"
        return {"stage": "STEADY" if late else "EARLY", "level": shown, "text": text}
