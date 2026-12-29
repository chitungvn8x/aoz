"""The log screen: lines of the log file become steps in plain words, failures keep their picture."""
import json
import re
import time
from types import SimpleNamespace

import numpy as np
import pytest

from aoz_desktop.services.journal import Journal
from aoz_desktop.services.journal_text import reason_text

DAY = time.strftime("%Y-%m-%d")
P = "[profile_1]"


def line(clock, tag, text, level="INFO"):
    return f"{DAY} {clock} [{level}] [aoz_desktop.runtime.engine] {P}[{tag}] {text}\n"


@pytest.fixture
def log(tmp_path):
    journal = Journal(tmp_path, lambda a: {"acc1": "Lime"}.get(a, ""), lambda k: {"read_email_task": "Đọc thư"}.get(k, k))

    def write(*lines):
        with (tmp_path / "aoz_desktop.log").open("a", encoding="utf-8", newline="") as file:
            file.write("".join(lines))
        journal.update()
        return [(r["kind"], r["title"], r["note"]) for r in journal.rows]

    return SimpleNamespace(write=write, journal=journal, dir=tmp_path)


def picture(log, name):
    import cv2
    folder = log.dir / "debug_frames" / DAY.replace("-", "")
    folder.mkdir(parents=True, exist_ok=True)
    cv2.imencode(".png", np.zeros((1110, 540, 3), np.uint8))[1].tofile(str(folder / name))
    return f"{folder.name}/{name}"


FAILED = [line("10:00:00", "SCRIPT", "Starting script 'Hằng ngày' for account 'acc1'"),
          line("10:00:01", "TASK", "Running 'read_email_task' (Task 4/6)..."),
          line("10:00:20", "RECOVERY", "Task 'read_email_task' failed (FAILED; error_code=MAIL_SCREEN_NOT_DETECTED; "
                                       "summary=MAIL_SCREEN_NOT_DETECTED). Executing safe skip", "WARNING")]


def test_a_failed_step_is_one_row_in_words(log):
    rows = log.write(*FAILED)
    assert rows[0][:2] == ("head", "Hằng ngày")
    kind, title, note = rows[1]
    assert (kind, title, len(rows)) == ("error", "Đọc thư", 2)
    assert "hòm thư" in note and "_" not in note and "MAIL" not in note
    row = log.journal.rows[1]
    assert (row["city"], row["step"]) == ("Lime", "4/6") and row["code"]
    assert any("MAIL_SCREEN_NOT_DETECTED" in x for x in log.journal.detail(row["id"])["raw"])     # kept for debugging


def test_the_most_telling_picture_comes_first(log):
    picture(log, "100005000_profile_1_read_email_task_entry_MAIN_CITY.png")
    best = picture(log, "100018000_profile_1_read_email_task_fail2_FAILED.png")
    picture(log, "100018000_profile_2_read_email_task_fail2_FAILED.png")            # another phone
    picture(log, "100500000_profile_1_read_email_task_fail2_FAILED.png")            # a later turn
    log.write(*FAILED, line("10:00:30", "TASK", "Running 'quest_task' (Task 5/6)..."))
    sent = {r["title"]: r["image"] for r in log.journal.since(0)["rows"]}
    assert sent["Đọc thư"] is True
    images = log.journal.detail(log.journal.rows[1]["id"])["images"]
    assert len(images) == 2 and images[0]["path"] == best
    assert log.journal.picture(best).startswith("data:image/jpeg;base64,")


@pytest.mark.parametrize("name", ["", "../aoz_desktop.log", "20260101/../../x.png", "C:/x.png", "20260101/none.png"])
def test_only_pictures_of_the_folder_are_read(log, name):
    assert log.journal.picture(name) is None


def test_a_stop_is_one_row_with_its_reason_and_picture(log):
    shot = picture(log, "110010000_profile_1__blocked.png")
    rows = log.write(line("11:00:05", "SCRIPT", "Profile 'x' stopped execution for account 'acc1' due to account switch failure.", "ERROR"),
                     line("11:00:06", "BLOCKED", "[ERR_ACCOUNT_SWITCH_FAILED] Không thấy tài khoản trong danh sách", "ERROR"))
    assert len(rows) == 1 and rows[0][0] == "block"
    assert "Chuyển tài khoản thất bại" in rows[0][2] and "ERR" not in rows[0][2]
    assert log.journal.detail(log.journal.rows[0]["id"])["images"][0]["path"] == shot


def test_locking_a_phone_by_hand_is_no_error(log):
    assert log.write(line("11:00:05", "BLOCKED", "[MANUAL_LOCK] Người dùng tạm khóa", "ERROR"))[0][0] == "info"


def test_result_of_the_monsters_goes_to_the_monster_row(log):
    rows = log.write(line("12:00:00", "TASK", "Running 'monster_task' (Task 1/6)..."),
                     line("12:01:00", "TASK", "Running 'building_task' (chờ xe diệt quái)..."),
                     line("12:09:00", "EVENT", "COMPLETED: Monster attack result=SUCCESS"))
    assert len(rows) == 2 and any("Monster" in x for x in log.journal.rows[0]["raw"])
    assert not any("Monster" in x for x in log.journal.rows[1]["raw"])


def test_only_what_changed_is_sent_and_half_a_line_waits(log):
    log.write(*FAILED[:2])
    first = log.journal.since(0)
    assert log.journal.since(first["rev"])["rows"] == []
    log.write(FAILED[2][:60])
    assert log.journal.since(first["rev"])["rows"] == []
    log.write(FAILED[2][60:])
    assert [r["kind"] for r in log.journal.since(first["rev"])["rows"]] == ["error"]


def test_a_new_file_at_midnight_keeps_the_rows(log):
    log.write(*FAILED)
    (log.dir / "aoz_desktop.log").unlink()
    assert len(log.write(line("10:30:00", "RUNNER", "Profile 'x' worker started."))) == 3


def test_reason_without_code_is_kept():
    assert reason_text("Game tắt 2 lần") == ("", "Game tắt 2 lần.")
    assert "_" not in reason_text("[ERR_SOMETHING_NEW] profile halted")[1]


def test_the_runner_says_why_it_stopped_and_keeps_the_screen(monkeypatch):
    from aoz_desktop.runtime import engine
    said, saved = [], []
    monkeypatch.setattr(engine, "save_debug_frame", lambda *a: saved.append(a[1:]))
    monkeypatch.setattr(engine, "set_profile_blocked_reason", lambda *_: None)
    runner = SimpleNamespace(profile_id="p", _game_problem="", profile_service=None, engine=None, _current_task_key="quest_task",
                             _device_adapter=SimpleNamespace(capture_screenshot=lambda: "frame"),
                             _emit=lambda *a: said.append(a), request_stop=lambda: said.append("stop"))
    runner._save_blocked_frame = lambda code: engine.ProfileRunner._save_blocked_frame(runner, code)
    profile = SimpleNamespace(id="p", status="RUNNING", metadata={})
    engine.ProfileRunner._mark_profile_blocked(runner, profile, "vì sao", "ERR_X")
    assert ("log_emitted", "ERROR", "BLOCKED", "[ERR_X] vì sao") in said and said[-1] == "stop"
    assert saved == [("p", "quest_task", "blocked")]
    engine.ProfileRunner._mark_profile_blocked(runner, profile, "mất", "ERR_DEVICE_CONNECT_RETRY_EXHAUSTED")
    assert len(saved) == 1                         # a lost phone is not asked for its screen
    runner._device_adapter.capture_screenshot = lambda: 1 / 0
    engine.ProfileRunner._mark_profile_blocked(runner, profile, "vì sao", "ERR_X")
    assert said[-1] == "stop"


def test_bridge_gives_rows_and_a_real_zip(log, tmp_path, monkeypatch):
    from aoz_desktop.bridge import aoz_bridge
    from aoz_desktop.core.storage import EncryptedLocalStorage
    from aoz_desktop.services.profile_service import ProfileService
    from PyQt6.QtWidgets import QFileDialog
    monkeypatch.setattr(aoz_bridge, "LOG_DIR", log.dir)
    bridge = aoz_bridge.DashboardBridge(ProfileService(EncryptedLocalStorage(storage_path=str(tmp_path / "s.enc"))))
    log.write(*FAILED)
    got = json.loads(bridge.getJournal(0))
    assert [r["kind"] for r in got["rows"]] == ["head", "error"]
    assert not re.search(r"[A-Z]{3,}_[A-Z]", got["rows"][1]["note"])
    assert json.loads(bridge.getJournalDetail(got["rows"][1]["id"]))["raw"]
    assert bridge.getJournalPicture("../x") == ""
    target = tmp_path / "out" / "log.zip"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a: (str(target), "")))
    assert json.loads(bridge.exportLogs())["success"] and target.exists()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(lambda *a: ("", "")))
    assert json.loads(bridge.exportLogs()) == {"success": False, "cancelled": True}
