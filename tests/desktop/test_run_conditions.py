"""Conditions of a task: city level, runs per day, distance between runs, rest after failures; and their record."""
import time

import pytest

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.runtime import run_conditions as rc

HOUR = 3600.0
NOON = 1_800_000_000.0 // 86400 * 86400 + 5 * HOUR          # 12:00 in Viet Nam: the game day is 5 hours old


def clock(at, now=NOON):
    return rc._clock(at, now)


@pytest.mark.parametrize("config,level,record,expected", [
    ({}, None, None, None),
    ({"cond_from_level": 0, "cond_max_runs": "", "cond_min_hours": None}, None, None, None),
    ({"cond_from_level": 8}, 7, None, "Chờ cấp 8, hiện cấp 7"),
    ({"cond_from_level": 8}, 8, None, None),
    ({"cond_from_level": "8"}, None, None, "Chờ đọc được cấp thành phố"),
    ({"cond_to_level": 12}, None, None, "Chờ đọc được cấp thành phố"),
    ({"cond_to_level": 12}, 12, None, None),
    ({"cond_to_level": 12}, 13, None, "Chỉ chạy đến cấp 12, hiện cấp 13"),
    ({"cond_max_runs": 2}, None, {"day": rc.run_day(NOON), "runs": 1}, None),
    ({"cond_max_runs": 2}, None, {"day": rc.run_day(NOON), "runs": 2}, "Đã đủ 2/2 lượt hôm nay"),
    ({"cond_max_runs": 2}, None, {"day": rc.run_day(NOON - 86400), "runs": 2}, None),
    ({"cond_min_hours": 6}, None, {"last_ok": NOON - 6 * HOUR}, None),
    ({"cond_min_hours": 6}, None, {"last_ok": NOON - HOUR}, f"Chờ đến {clock(NOON + 5 * HOUR)} (cách nhau 6 giờ)"),
    ({"cond_min_hours": 6}, None, {"last_ok": NOON + HOUR}, None),          # the clock of the PC was set back
    ({"cond_rest_hours": 4}, None, {"fails": 2, "last_fail": NOON}, None),
    ({"cond_rest_hours": 4}, None, {"fails": 3, "last_fail": NOON}, f"Nghỉ đến {clock(NOON + 4 * HOUR)} sau 3 lần hỏng"),
    ({"cond_rest_hours": 4}, None, {"fails": 3, "last_fail": NOON - 4 * HOUR}, None),
])
def test_reasons(config, level, record, expected):
    assert rc.describe_skip(config, level, record, NOON) == expected


def test_the_latest_time_counts_and_levels_have_none():
    record = {"day": rc.run_day(NOON), "runs": 2, "last_ok": NOON - HOUR}
    assert rc.check({"cond_max_runs": 2, "cond_min_hours": 6}, None, record, NOON).until == rc.next_day(NOON) == NOON + 19 * HOUR
    assert rc.check({"cond_from_level": 8}, 7, None, NOON).until is None
    assert rc.check({"cond_to_level": 8}, 9, None, NOON).over and not rc.check({"cond_from_level": 10}, 9, None, NOON).over


def test_the_day_begins_at_seven_in_viet_nam():
    seven = NOON - 5 * HOUR
    assert time.gmtime(seven + 7 * HOUR).tm_hour == 7            # Viet Nam is UTC+7
    assert rc.run_day(seven - 1) != rc.run_day(seven) == rc.run_day(seven + 86399)


def test_a_time_on_another_day_is_shown_with_its_date():
    local_midnight = time.mktime((2027, 1, 15, 0, 0, 0, 0, 0, -1))
    assert rc._clock(local_midnight - 60, local_midnight - 120) == "23:59"
    assert rc._clock(local_midnight + 60, local_midnight - 120) == "00:01 ngày 15/01"


def test_ledger_counts_good_runs_and_survives_a_restart(tmp_path):
    now = [NOON]

    def ledger(account="a"):
        return rc.RunLedger(EncryptedLocalStorage(str(tmp_path / "s.enc"), machine_id="m"), account, lambda: now[0])

    book = ledger()
    book.failure("monster_task")
    book.failure("monster_task")
    book.success("monster_task")
    assert ledger().record("monster_task") == {"day": rc.run_day(NOON), "runs": 1, "last_ok": NOON}
    book = ledger()
    book.success("monster_task")
    book.failure("monster_task")
    seen = book.record("monster_task")
    assert (seen["runs"], seen["fails"], seen["last_ok"]) == (2, 1, NOON)
    assert ledger("b").record("monster_task") == {} == ledger().record("army_task")
    now[0] += 86400
    book.success("monster_task")
    assert book.record("monster_task")["runs"] == 1
    book.clear()
    assert ledger().record("monster_task") == {}


def test_broken_records_and_configs_do_not_stop_anything():
    class Storage:
        def load_raw_setting(self, _key):
            return {"army_task": "x", "monster_task": {"runs": "two", "fails": 1}}
    book = rc.RunLedger(Storage(), "a")
    assert book.record("army_task") == {} and book.record("monster_task") == {"fails": 1}
    assert rc.rules(None) == rc.rules({"cond_max_runs": True, "cond_min_hours": "x", "cond_rest_hours": -2}) == {}
    assert rc.without_conditions({"cond_max_runs": 2, "target_level": 1}) == {"target_level": 1}
