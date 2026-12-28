"""City level per account: read under "Thành phố của tôi" on the World Map, saved only for a confirmed account."""
import os
from types import SimpleNamespace
from unittest.mock import MagicMock

import cv2
import numpy as np
import pytest

from aoz_desktop.core.models import FarmAccount
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.runtime import engine as em
from aoz_desktop.services.profile_service import ProfileService
from tests.desktop.test_scheduler_e2e_mock import _make_runner, orchestration_environment  # noqa: F401

FIX = os.path.join(os.path.dirname(__file__), "fixtures")


def world_map(name, height=822):
    """Black screen with the real label at the place where the game draws it."""
    img = np.zeros((height, 400, 3), np.uint8)
    y = 439 if height == 844 else 411
    img[y - 20:y + 20, 130:290] = cv2.imread(os.path.join(FIX, "city_level", name + ".png"))
    return img


@pytest.mark.parametrize("name,height,level", [
    ("note_10", 822, 10), ("note_12", 822, 12), ("note_15", 822, 15), ("note_16", 822, 16), ("note_17", 822, 17),
    ("s10_10", 844, 10)])
def test_level_on_real_labels(name, height, level):
    pytest.importorskip("winrt.windows.media.ocr")
    from city_level import read_own_city_level
    assert read_own_city_level(world_map(name, height)) == level


def test_level_with_the_map_around_the_label():
    """Lime, 2026-12-28: plain pictures at sizes 3, 4 and 5 gave only one reading, so the card kept showing no level."""
    pytest.importorskip("winrt.windows.media.ocr")
    from city_level import read_own_city_level
    img = np.zeros((822, 400, 3), np.uint8)
    img[345:345 + 156, 100:300] = cv2.imread(os.path.join(FIX, "city_level", "scene_17.png"))
    assert read_own_city_level(img) == 17


@pytest.mark.parametrize("name", ["event_boss/map.jpg", "account_creation/info.png", "black_market/city.png"])
def test_other_screens_give_nothing(name):
    pytest.importorskip("winrt.windows.media.ocr")
    from city_level import read_own_city_level
    assert read_own_city_level(cv2.imread(os.path.join(FIX, *name.split("/")))) is None
    assert read_own_city_level(None) is None


@pytest.fixture
def service(tmp_path):
    svc = ProfileService(EncryptedLocalStorage(str(tmp_path / "s.enc"), machine_id="test"))
    pid = svc.create_profile("P", "PHONE", "serial").id
    svc.acc = svc.add_farm_account(pid, "A", "a", "x").id
    return svc


def test_old_accounts_load_without_a_level():
    old = FarmAccount.from_dict({"profile_id": "p", "account_name": "a", "username": "u", "encrypted_password": "e"})
    assert old.city_level is None and old.city_level_at == 0.0


def test_level_is_kept_on_disk(service, tmp_path):
    assert service.record_city_level(service.acc, 12, now=100.0)
    again = EncryptedLocalStorage(str(tmp_path / "s.enc"), machine_id="test").get_account(service.acc)
    assert (again.city_level, again.city_level_at) == (12, 100.0)


@pytest.mark.parametrize("bad", [None, 0, 41, True, "12", 12.0])
def test_nonsense_is_refused(service, bad):
    assert not service.record_city_level(service.acc, bad)
    assert service.storage.get_account(service.acc).city_level is None


def test_a_lower_level_needs_three_readings_some_time_apart(service):
    note = lambda level, at: service.record_city_level(service.acc, level, now=at)
    level = lambda: service.storage.get_account(service.acc).city_level
    assert note(17, 0) and not note(7, 1000) and not note(7, 1100) and not note(7, 2000)
    assert level() == 17
    assert note(17, 2500) and not note(7, 3000) and not note(7, 4000)      # a good reading clears the doubt
    assert note(7, 5000) and level() == 7
    assert note(10, 5001) and not note(20, 5002) and note(20, 6000) and level() == 20


def test_another_login_forgets_the_level(service):
    service.record_city_level(service.acc, 12)
    service.update_farm_account(service.acc, account_name="B", username="a")
    assert service.storage.get_account(service.acc).city_level == 12
    service.update_farm_account(service.acc, username="b")
    assert service.storage.get_account(service.acc).city_level is None


@pytest.fixture
def runner(orchestration_environment, monkeypatch):  # noqa: F811
    r = _make_runner(orchestration_environment)
    r.account = orchestration_environment["accounts"][0].id
    r._current_account_id = r._verified_account_id = r._name_read = r.account
    r.saved, r.told = [], []
    r.profile_service = SimpleNamespace(record_city_level=lambda a, v: r.saved.append((a, v)) or True)
    r._emit = lambda name, *a: r.told.append(name)
    return r


def test_two_equal_pictures_are_saved_and_the_dashboard_is_told(runner, monkeypatch):
    seen = iter([12, 12])
    monkeypatch.setattr("city_level.read_own_city_level", lambda img: next(seen))
    runner._read_city_level_on_map(runner.account, lambda: "img")
    assert runner.saved == [(runner.account, 12)] and "resources_updated" in runner.told
    runner._read_city_level_on_map(runner.account, lambda: pytest.fail("read again too soon"))


def test_different_pictures_or_an_unconfirmed_name_save_nothing(runner, monkeypatch):
    seen = iter([12, 13])
    monkeypatch.setattr("city_level.read_own_city_level", lambda img: next(seen))
    runner._read_city_level_on_map(runner.account, lambda: "img")
    runner._name_read = None
    runner._read_city_level_on_map(runner.account, lambda: pytest.fail("not confirmed"))
    runner._note_city_level(runner.account, 14)                           # the same rule for a level from a task
    assert runner.saved == []
