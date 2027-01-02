"""The guard in conftest.py: no test starts, closes or reaches the real LDPlayer or a phone (user, 2027-01-02)."""
import subprocess
import sys
import threading

import pytest

LD = r"D:\LDPlayer\LDPlayer9\ldconsole.exe"


@pytest.mark.parametrize("args", [[LD, "launch", "--index", "0"], ["ldconsole", "list2"], [r"C:\x\adb.exe", "devices"],
                                  f'"{LD}" launch', ["taskkill", "/IM", "dnplayer.exe"]])
def test_emulator_and_adb_answer_nothing(args):
    done = subprocess.run(args, capture_output=True, text=True)
    assert done.returncode == 1 and done.stdout == ""
    with pytest.raises(FileNotFoundError, match="offline tests"):
        subprocess.Popen(args)
    with pytest.raises(FileNotFoundError, match="offline tests"):
        subprocess.check_call(args)


@pytest.fixture
def outlives_the_test():
    seen, go = [], threading.Event()
    thread = threading.Thread(target=lambda: (go.wait(5), seen.append(subprocess.run([LD, "launch"]).returncode)))
    thread.start()
    yield
    go.set()                      # monkeypatch of the test is undone here, the guard must still hold
    thread.join(5)
    assert seen == [1]


def test_a_thread_left_behind_is_held_back_too(outlives_the_test, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: None)


def test_other_programs_still_run():
    assert subprocess.run([sys.executable, "-c", "print(5)"], capture_output=True, text=True).stdout.strip() == "5"
