"""Commands of the account table that change several farm accounts of a phone at once."""
from __future__ import annotations

import time
from typing import Any, Dict, List


def configured_scripts(profile_service: Any, script_service: Any, account: Any) -> List[Any]:
    """The scripts this account runs, also while the account itself is switched off."""
    found = []
    for item in profile_service.get_profile_default_scripts(account.profile_id) or []:
        own = script_service.get_account_override(account.id, item.script_id)
        script = script_service.get_script(item.script_id)
        if script and item.enabled is not False and (own is None or own.enabled is not False):
            found.append(script)
    return found


def _find(profile_service: Any, account_ids: List[str]) -> List[Any]:
    found = [profile_service.storage.get_account(str(x)) for x in account_ids]
    if not found or not all(found):
        raise ValueError("Có tài khoản không còn tồn tại, hãy làm mới danh sách.")
    if len({a.profile_id for a in found}) != 1:
        raise ValueError("Các tài khoản phải cùng một máy.")
    return found


def _queue(profile_service: Any, script_service: Any, engine: Any, account: Any, only: str = "") -> None:
    """A phone that is already working picks the scripts (or only this one) up now, as it does when it is started."""
    pid = account.profile_id
    if not engine or not engine.is_armed(pid):
        return
    for order, item in enumerate(profile_service.get_profile_default_scripts(pid)):
        sid = item.script_id
        if (only and sid != only) or not script_service.is_script_assigned_enabled(pid, account.id, sid) \
                or engine.scheduler.has_queued_item(pid, account.id, sid):
            continue
        plan = script_service.resolve_effective_schedule(profile_id=pid, account_id=account.id, script_id=sid)
        config = plan.get("schedule_config") or {}
        if not plan.get("auto_schedule_enabled", True):
            continue
        if config.get("cron_times"):
            engine.scheduler.requeue_after_completion(pid, account.id, sid, order,
                                                      schedule_mode=plan["schedule_mode"], schedule_config=config)
        else:
            engine.scheduler.schedule_script(pid, account.id, sid, order, time.time(), "USER")


def _drop(engine: Any, account: Any, script_ids: List[str]) -> None:
    for sid in script_ids if engine else []:
        engine.scheduler.remove_queued_item(account.profile_id, account.id, sid)


def switch_script(profile_service: Any, script_service: Any, engine: Any, account_ids: List[str],
                  script_id: str, enabled: bool) -> None:
    """The switch of a script was pressed, for one account or for the whole phone: tell the running schedule."""
    for account in map(profile_service.storage.get_account, account_ids):
        if enabled:
            _queue(profile_service, script_service, engine, account, script_id)
        else:
            _drop(engine, account, [script_id])


def set_active(profile_service: Any, script_service: Any, engine: Any, account_ids: List[str], active: bool) -> int:
    """Switch accounts on or off. The script that is running right now still finishes."""
    accounts = _find(profile_service, account_ids)
    scripts = [o.script_id for o in profile_service.get_profile_default_scripts(accounts[0].profile_id)]
    for account in accounts:
        profile_service.update_farm_account(account.id, is_active=active)
        if active:
            _queue(profile_service, script_service, engine, account)
        else:
            _drop(engine, account, scripts)
    return len(accounts)


def assign_script(profile_service: Any, script_service: Any, engine: Any, account_ids: List[str],
                  script_id: str, only: bool) -> Dict[str, Any]:
    """Give the accounts one script of their phone; with "only" the other scripts are switched off for them."""
    accounts = _find(profile_service, account_ids)
    defaults = profile_service.get_profile_default_scripts(accounts[0].profile_id)
    chosen = next((o for o in defaults if o.script_id == script_id), None)
    if chosen is None:
        raise ValueError("Kịch bản này chưa có trong Kịch bản mặc định của máy.")
    others = [o.script_id for o in defaults if o.script_id != script_id] if only else []
    for account in accounts:
        script_service.switch_account_script(account.id, script_id, True)
        for sid in others:
            script_service.switch_account_script(account.id, sid, False)
        _drop(engine, account, others)
        _queue(profile_service, script_service, engine, account)
    return {"count": len(accounts), "name": script_service.get_script(script_id).name}
