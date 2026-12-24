"""Khoa chung: moi luc mot may tao tai khoan; game chan mot may thi moi may cung cho, ke ca sau khi mo lai app."""
import os
import sys
import time
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import account_creation_task as ac  # noqa: E402
import city_expansion_task as ce  # noqa: E402
from aoz_desktop.core.models import FarmAccount, Profile  # noqa: E402
from aoz_desktop.core.storage import EncryptedLocalStorage  # noqa: E402
from aoz_desktop.runtime import creation_guard as cg  # noqa: E402
from aoz_desktop.runtime.engine import ProfileRunner  # noqa: E402
from aoz_desktop.services.profile_service import ProfileService  # noqa: E402


@pytest.fixture
def farm(tmp_path, monkeypatch):
    storage = EncryptedLocalStorage(storage_path=str(tmp_path / "s.enc"), machine_id="test-guard")
    service = ProfileService(storage)
    for phone in ("p1", "p2"):
        storage.save_profile(Profile(id=phone, name=phone, device_type="PHONE", device_id=phone,
                                     resolution="1080x2280", dpi=420))
        for n in ("a", "b"):
            storage.save_account(FarmAccount(
                id=phone + n, profile_id=phone, account_name=phone + n, username=phone + n,
                encrypted_password=storage.encrypt_password("x"), creation_state="PENDING"))
    state = SimpleNamespace(tried=[], result="CREATION_LIMIT", during=None, wakes={}, storage=storage)

    class Stub:
        def __init__(self, adapter, config, on_state=None, on_progress=None):
            self.name, self.on_state = config.username, on_state

        def run(self):
            state.tried.append(self.name)
            if state.during:
                state.during(self)
            if state.result == "ERROR":
                raise RuntimeError("phone unplugged")

        def last_result(self):
            wake = time.time() + ac.LIMIT_RETRY_S if state.result == "CREATION_LIMIT" else None
            return ce.CityExpansionTaskResult(state.result == "CREATED", state.result, "x", next_wake_at=wake)

    monkeypatch.setattr(ac, "AccountCreationTask", Stub)

    def run(account):
        phone = account[:2]
        me = MagicMock(profile_service=service, profile_id=phone, _device_adapter=object())
        me._create_account = lambda *a: ProfileRunner._create_account(me, *a)
        me._defer_cycle = lambda *a: ProfileRunner._defer_cycle(me, *a)
        out = ProfileRunner._run_account_creation_if_needed(me, storage.get_profile(phone), account, "s", 0)
        call = me.scheduler.record_building_wake.call_args
        state.wakes[account] = call.kwargs["next_wake_at"] if call else None
        assert not (state.result == "CREATION_LIMIT" and me._mark_profile_blocked.called)
        return out

    state.run = run
    return state


def test_a_refusal_stops_every_account_on_every_phone(farm):
    assert [farm.run(a) for a in ("p1a", "p1b", "p2a")] == [False] * 3
    assert farm.tried == ["p1a"]
    assert farm.wakes["p1b"] == farm.wakes["p2a"] == pytest.approx(time.time() + ac.LIMIT_RETRY_S, abs=30)


def test_the_refusal_survives_an_app_restart_then_expires(farm, monkeypatch):
    farm.run("p1a")
    monkeypatch.setattr(cg, "_guards", {})                      # app dong roi mo lai
    assert farm.run("p2a") is False and farm.tried == ["p1a"]
    later = time.time() + ac.LIMIT_RETRY_S + 1
    monkeypatch.setattr(cg.time, "time", lambda: later)
    farm.result = "CREATED"
    assert farm.run("p2a") is True and farm.tried == ["p1a", "p2a"]


def test_only_one_phone_creates_until_it_has_registered(farm):
    farm.result = "CREATED"

    def during(task):
        if task.name != "p1a":
            return
        assert farm.run("p2a") is False and farm.tried == ["p1a"]
        assert farm.wakes["p2a"] == pytest.approx(time.time() + cg.BUSY_RETRY_S, abs=5)
        task.on_state("OPENING")                                # da dang ky xong, con choi phan mo dau
        assert farm.run("p2a") is True

    farm.during = during
    assert farm.run("p1a") is True and farm.tried == ["p1a", "p2a"]


@pytest.mark.parametrize("result", ["ERROR", "REGISTER_FAILED"])
def test_a_failed_phone_does_not_keep_the_gate(farm, result):
    farm.result = result
    if result == "ERROR":
        with pytest.raises(RuntimeError):
            farm.run("p1a")
    else:
        assert farm.run("p1a") is False
    farm.result = "CREATED"
    assert farm.run("p2a") is True


def test_registered_and_existing_accounts_ignore_the_refusal(farm):
    farm.run("p1a")
    farm.result = "CREATED"
    for account, value in (("p1b", "OPENING"), ("p2a", "")):
        acc = farm.storage.get_account(account)
        acc.creation_state = value
        farm.storage.save_account(acc)
    assert farm.run("p1b") is True and farm.run("p2a") is None
    assert farm.tried == ["p1a", "p1b"]


@pytest.mark.parametrize("content", ["", "{}", "not json", '{"retry_at": 99999999999}'])
def test_a_bad_file_never_blocks_forever(tmp_path, content):
    path = tmp_path / "g.json"
    path.write_text(content)
    assert cg.CreationGuard(path).acquire("p1") is None
