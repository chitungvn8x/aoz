"""Farm PC 2026-12-26: Xiaowei's adb.exe was deleted and every phone died at start."""
import os
import zipfile
from types import SimpleNamespace

import pytest

import adb_tools
from phone_farm_adapter import PhoneFarmAdapter
from tests.desktop.test_game_closed_and_switch_retry import farm, no_waiting  # noqa: F401
from tests.desktop.test_scheduler_e2e_mock import orchestration_environment  # noqa: F401
from aoz_desktop.runtime.engine import get_profile_blocked_reason


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """A PC without any adb."""
    own = tmp_path / "platform-tools"
    monkeypatch.setattr(adb_tools, "ROOT", str(tmp_path))
    monkeypatch.setattr(adb_tools, "OWN_DIR", str(own))
    monkeypatch.setattr(adb_tools, "OWN_ADB", str(own / "adb.exe"))
    places = [str(tmp_path / f"place{i}" / "adb.exe") for i in range(6)]
    monkeypatch.setattr(adb_tools, "_known_places", lambda: places)
    monkeypatch.setattr(adb_tools.shutil, "which", lambda _n: None)
    monkeypatch.setattr(adb_tools, "_runs", lambda _p: True)
    monkeypatch.delenv("AOZ_ADB_PATH", raising=False)

    def put(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        open(path, "wb").close()
        return path
    return SimpleNamespace(dir=tmp_path, own=str(own / "adb.exe"), places=places, put=put, monkeypatch=monkeypatch)


def package(pc, files):
    path = pc.dir / "p.zip"
    with zipfile.ZipFile(path, "w") as z:
        for name in files:
            z.writestr(name, "x")
    return path.as_uri()


ALL = [f"platform-tools/{n}" for n in adb_tools.FILES]


def test_order(pc):
    assert adb_tools.find_adb() is None
    last = pc.put(pc.places[4])
    assert adb_tools.find_adb() == last
    first = pc.put(pc.places[0])
    assert adb_tools.find_adb() == first
    pc.put(pc.own)
    assert adb_tools.find_adb() == pc.own
    chosen = pc.put(str(pc.dir / "mine" / "adb.exe"))
    pc.monkeypatch.setenv("AOZ_ADB_PATH", os.path.dirname(chosen))
    assert adb_tools.find_adb() == chosen


def test_install_takes_only_the_needed_files(pc):
    url = package(pc, ALL + ["platform-tools/fastboot.exe", "platform-tools/../../evil.exe"])
    assert adb_tools.install(url) == pc.own
    assert sorted(os.listdir(pc.dir / "platform-tools")) == sorted(adb_tools.FILES)
    assert sorted(os.listdir(pc.dir)) == ["p.zip", "platform-tools"]


def test_an_installed_adb_is_not_downloaded_again(pc):
    pc.put(pc.own)
    pc.monkeypatch.setattr(adb_tools.urllib.request, "urlopen", lambda *a, **k: pytest.fail("download"))
    assert adb_tools.install() == pc.own and adb_tools.main() == 0


@pytest.mark.parametrize("bad", ["incomplete", "does not run", "no network"])
def test_a_failed_install_leaves_nothing_and_uses_another_adb(pc, bad, capsys):
    url = package(pc, ALL[:1] if bad == "incomplete" else ALL)
    if bad == "does not run":
        pc.monkeypatch.setattr(adb_tools, "_runs", lambda _p: False)
    if bad == "no network":
        url = (pc.dir / "none.zip").as_uri()
    pc.monkeypatch.setattr(adb_tools.install, "__defaults__", (url,))
    assert adb_tools.main() == 1
    assert not [n for n in os.listdir(pc.dir) if n.startswith("platform-tools")]
    pc.put(pc.places[0])
    assert adb_tools.main() == 0


def test_phone_adapter_needs_no_fixed_path(pc):
    with pytest.raises(FileNotFoundError, match="setup_windows.bat"):
        PhoneFarmAdapter(serial="x")
    pc.put(pc.own)
    assert PhoneFarmAdapter(serial="x").adb_path == pc.own


@pytest.mark.parametrize("stopped", [False, True])
def test_a_start_that_crashes_blocks_the_phone_with_the_reason(farm, stopped):  # noqa: F811
    def startup(**_k):
        farm.stop.on = stopped
        raise FileNotFoundError("Máy tính không có adb.")
    farm.runner._startup_orchestrator.orchestrate_startup.side_effect = startup
    farm.runner._run_loop()
    assert (farm.status() == "BLOCKED") is not stopped
    if not stopped:
        assert "không có adb" in get_profile_blocked_reason(farm.profile.id)
