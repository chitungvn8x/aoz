"""account_creation_task: choi thu tren game gia lap bang anh that; tai khoan/mat khau deu la gia tri gia."""
import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import cv2
import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
pytest.importorskip("winrt.windows.media.ocr")

import account_creation_task as ac  # noqa: E402
import city_expansion_task as ce  # noqa: E402
from screen_text import read_text  # noqa: E402

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "account_creation")
N, S, R = ac.NewScreen, ce.Screen, ac.CreationResult
FAKE_PASSWORD = "gia-lap-1"


def frame(name):
    img = cv2.imread(os.path.join(FIX, name + ".png"))
    assert img is not None, name
    return img


@pytest.mark.parametrize("name,screen", [
    ("city", S.CITY), ("info", N.PLAYER_INFO), ("page", N.ACCOUNT_PAGE), ("page_unlinked", N.ACCOUNT_PAGE),
    ("world", N.CHOOSE_WORLD), ("confirm", N.CONFIRM_NEW), ("warn_loss", N.WARN_LOSS), ("limit", N.LIMIT),
    ("register", N.REGISTER), ("register_filled", N.REGISTER), ("login", N.LOGIN), ("personal", N.PERSONAL_FORM),
    ("battle", S.UNKNOWN), ("won", S.BATTLE_WON), ("map1", N.OPENING_MAP), ("boss", N.OPENING_MAP),
    ("dialog", S.DIALOG), ("officer", N.OFFICER), ("lost", S.BATTLE_LOST), ("repair", N.TUTORIAL_CITY),
    ("plaza", N.TUTORIAL_CITY), ("titan_icon", N.TUTORIAL_CITY), ("titan_plan", S.RESCUE_PLAN),
    ("titan_plot", N.TUTORIAL_CITY), ("titan_locked", S.CITY), ("titan_done", S.RESCUE_PLAN),
    ("wake", N.TITAN_WAKE), ("waking", N.TITAN_WAKING), ("rename_paid", N.RENAME)])
def test_screens(name, screen):
    task = ac.AccountCreationTask(None, ac.AccountCreationConfig(resume=True))
    assert task._recognise(frame(name))[1] == screen


def test_only_an_explicitly_safe_character_may_be_left():
    assert ac.character_is_safe(frame("page"))
    assert not ac.character_is_safe(frame("page_unlinked"))
    assert not ac.character_is_safe(np.zeros((844, 400, 3), np.uint8))      # khong doc duoc = khong an toan


class Game:
    """states: ten -> (anh, [(x, y, ban kinh, trang thai moi)], trang thai sau ESC)."""

    def __init__(self, states, start):
        self.states, self.now, self.log, self.typed = states, start, [], []

    def capture(self):
        return frame(self.states[self.now][0])

    def click(self, x, y):
        for tx, ty, radius, target in self.states[self.now][1]:
            if abs(x - tx) <= radius and abs(y - ty) <= radius:
                self.log.append(f"{self.now}>{target}")
                self.now = target
                return
        self.log.append(f"{self.now}:miss({x},{y})")

    def android_keyevent(self, code):
        target = self.states[self.now][2]
        assert target, f"ESC khong mong doi o {self.now}"
        self.log.append(f"{self.now}>ESC>{target}")
        self.now = target

    def android_input_text(self, value):
        self.typed.append((self.now, value))

    def clear_field(self):
        pass

    confirm_ime = clear_field


def play(states, start, **cfg):
    game, seen = Game(states, start), []
    base = dict(username="tester22", password=FAKE_PASSWORD, city_name="TestCity", max_runtime_s=100)
    recovery = SimpleNamespace(press_esc=lambda: game.android_keyevent(4))
    task = ac.AccountCreationTask(game, ac.AccountCreationConfig(**{**base, **cfg}), on_state=seen.append,
                                  sleep_fn=lambda s: None, entry_recovery=recovery)
    result = task.run()
    return game, task, result, seen


TO_ACCOUNT = {
    "city": ("city", [(370, 806, 20, "info")], None),
    "info": ("info", [(348, 806, 25, "page")], "city"),
}


def test_unlinked_character_is_never_put_at_risk():
    game, task, result, seen = play({**TO_ACCOUNT, "page": ("page_unlinked", [(200, 578, 60, "BAD")], "info")},
                                    "city", username="tester23")
    assert result == R.UNLINKED_CHARACTER and not task.last_result().success
    assert game.now == "page" and seen == [] and game.typed == []


def test_account_already_open_is_recognised_and_nothing_new_is_started():
    """Trang Tai khoan dang hien dung ten dang nhap -> khong tao them; bang doi ten doi 200 vang -> khong bam."""
    game, task, result, seen = play({
        **TO_ACCOUNT, "page": ("page_unlinked", [(200, 578, 60, "BAD")], "info2"),
        "info2": ("info", [(356, 113, 15, "rename")], "city"),
        "rename": ("rename_paid", [(200, 545, 60, "BAD")], "info2")}, "city")
    assert result == R.RENAME_NOT_FREE and seen == ["OPENING"] and game.typed == []
    assert not any("BAD" in x for x in game.log)


def from_previous(after_warning):
    return {**TO_ACCOUNT, "page": ("page_unlinked", [(200, 578, 60, "world")], "info"),
            "world": ("world", [(120, 402, 40, "warn")], None),
            "warn": ("warn_loss", [(115, 550, 45, after_warning), (267, 550, 50, "page")], None),
            "limit": ("limit", [(200, 578, 60, "BAD")], None), "register": ("register", [], None)}


def test_leaves_previous_character_when_the_user_accepted_the_warning():
    game, _, result, _ = play(from_previous("register"), "city", username="tester23", password="",
                              leave_unlinked=True, wait_user_s=2)
    assert game.now == "register" and result == R.WAIT_USER_TIMEOUT, game.log
    assert game.log.count("warn>register") == 1


@pytest.mark.parametrize("after", ["limit", "page"])
def test_accepting_the_warning_never_retries(after):
    game, _, result, _ = play(from_previous(after), "city", username="tester23", leave_unlinked=True)
    assert result == R.CREATION_LIMIT and game.log.count(f"warn>{after}") == 1


def test_character_without_a_login_is_never_left():
    img = frame("page_unlinked")
    assert ac.shown_login(img) == "tester22"
    img[370:415, 130:270] = 90
    assert ac.shown_login(img) == ""


def new_account(confirm_target):
    return {
        **TO_ACCOUNT, "page": ("page", [(200, 578, 60, "world")], "info"),
        "world": ("world", [(120, 402, 40, "confirm")], None),
        "confirm": ("confirm", [(125, 463, 50, confirm_target)], None),
        "warn": ("warn_loss", [(115, 550, 40, "BAD"), (267, 550, 50, "page")], None),
        "limit": ("limit", [(200, 578, 60, "BAD")], None),
    }


@pytest.mark.parametrize("target,result_type", [("limit", R.CREATION_LIMIT), ("page", R.CREATION_LIMIT),
                                                 ("warn", R.UNLINKED_CHARACTER)])
def test_blocked_creation_stops_after_one_attempt(target, result_type):
    game, task, result, seen = play(new_account(target), "city")
    assert result == result_type, game.log
    assert sum(x.startswith("confirm>") for x in game.log) == 1 and seen == []
    assert "BAD" not in game.now
    if result == R.CREATION_LIMIT:
        assert task.last_result().next_wake_at


def test_registers_logs_in_and_plays_the_opening():
    states = {
        **new_account("register"),
        # Khung 32/33 la form da dien: o dong y roi moi bat nut Dang ky
        "register": ("register_filled", [(180, 363, 12, "register"), (180, 405, 12, "register"), (180, 447, 12, "register"),
                                         (84, 595, 12, "register"), (200, 650, 20, "login")], None),
        "login": ("login", [(180, 557, 12, "login"), (180, 599, 12, "login"), (200, 641, 20, "personal")], None),
        "personal": ("personal", [(308, 253, 20, "map1")], None),
        "map1": ("map1", [(175, 485, 40, "won")], None),
        "won": ("won", [(200, 593, 30, "dialog")], None),
        "dialog": ("dialog", [(356, 76, 20, "officer")], None),
        "officer": ("officer", [(200, 793, 30, "boss")], None),
        "boss": ("boss", [(204, 492, 80, "lost")], None),
        "lost": ("lost", [(120, 473, 40, "repair")], None),
        "repair": ("repair", [(271, 474, 25, "titan_icon")], None),
        "titan_icon": ("titan_icon", [(32, 156, 15, "titan_plan")], None),
        "titan_plan": ("titan_plan", [(324, 743, 25, "titan_plot")], None),
        "titan_plot": ("titan_plot", [(198, 429, 40, "end")], None),
        "end": ("info", [(348, 806, 25, "own_page")], "end"),
        "own_page": ("page_unlinked", [], "own_info"),
        "own_info": ("info", [(356, 113, 15, "rename")], "city"),
        "rename": ("rename_paid", [(200, 545, 60, "BAD")], "own_info"),
    }
    game, task, result, seen = play(states, "city")
    assert not any("BAD" in x for x in game.log)
    assert "titan_plot>end" in game.log and game.now in ("own_info", "rename"), (result, game.log)
    assert result == R.RENAME_NOT_FREE and seen == ["OPENING"]
    assert [v for _, v in game.typed] == ["tester22", FAKE_PASSWORD, FAKE_PASSWORD, "tester22", FAKE_PASSWORD]


def test_wrong_name_on_the_form_is_not_submitted():
    states = new_account("register")
    states["register"] = ("register_filled", [(200, 650, 20, "BAD")], None)
    game, task, result, seen = play(states, "city", username="tester23")
    assert result == R.REGISTER_FAILED and "BAD" not in game.now and seen == []


def test_waits_for_the_user_when_there_is_no_password(capsys):
    states = new_account("register")
    states["register"] = ("register", [(200, 650, 200, "BAD")], None)
    game, task, result, seen = play(states, "city", password="", wait_user_s=2)
    assert result == R.WAIT_USER_TIMEOUT and game.typed == [] and game.now == "register"


def test_does_not_touch_the_phone_while_the_user_types():
    states = {"register": ("register", [], None)}
    game = Game(states, "register")
    shots = iter([frame("register")] + [np.zeros((844, 400, 3), np.uint8)] * 200)     # ban phim che form
    game.capture = lambda: next(shots)
    recovery = SimpleNamespace(press_esc=lambda: pytest.fail("ESC khi nguoi dung dang go"))
    task = ac.AccountCreationTask(game, ac.AccountCreationConfig(username="u", city_name="C", wait_user_s=1.5),
                                  sleep_fn=lambda s: __import__("time").sleep(.02), entry_recovery=recovery)
    assert task.run() == R.WAIT_USER_TIMEOUT and game.log == []


def test_titan_reward_is_claimed_on_the_row_of_gifts():
    game, _, _, _ = play({"plan": ("titan_done", [(200, 665, 22, "wake")], None),
                          "wake": ("wake", [(200, 808, 25, "end")], None), "end": ("login", [], None)},
                         "plan", resume=True, password="", wait_user_s=1)
    assert game.log[:2] == ["plan>wake", "wake>end"]


def test_only_the_rename_card_counts_as_free():
    assert ac.rename_is_free(frame("rename_free")) is True
    assert ac.rename_is_free(frame("rename_paid")) is False
    assert ac.rename_is_free(np.zeros((844, 400, 3), np.uint8)) is None


def typed(name):
    """Bang doi ten that, trong o la 'name' (ve bang phong chu hep gan giong phong cua game)."""
    from PIL import Image, ImageDraw, ImageFont
    img = frame("rename_free")
    img[388:412, 155:338] = img[390, 300]
    if name:
        big = Image.new("RGB", (183 * 4, 24 * 4), tuple(int(v) for v in img[400, 300][::-1]))
        font = ImageFont.truetype("C:/Windows/Fonts/bahnschrift.ttf", 50)
        font.set_variation_by_name("SemiBold Condensed")
        ImageDraw.Draw(big).text((32, 18), name, font=font, fill=(235, 235, 235))
        small = cv2.resize(np.array(big)[:, :, ::-1], (247, 32), interpolation=cv2.INTER_AREA)
        img[388:412, 155:338] = cv2.resize(small, (183, 24), interpolation=cv2.INTER_AREA)
    return img


@pytest.mark.parametrize("name", ["Fig", "Lime", "Kiwi", "Pear", "Plum", "Coconut", "Pomegranate"])
def test_a_short_name_in_the_rename_box_is_read(name):
    """Farm 27/12 phone 1: khong doc lai duoc 'Fig' nen ca phone bi khoa hon 4 gio."""
    assert ac.shows_typed_name(typed(name), name)


@pytest.mark.parametrize("shown,name", [("", "Fig"), ("Fig1", "Fig"), ("Figs", "Fig"), ("FigFig", "Fig"), ("Pig", "Fig"),
                                        ("Lime", "Fig"), ("Commander14", "Fig"), ("Pear", "Plum"), ("Fig", "")])
def test_another_name_in_the_rename_box_is_refused(shown, name):
    assert not ac.shows_typed_name(typed(shown), name)
    assert not ac.shows_typed_name(frame("rename_free"), name)            # o con trong: "2-16 ky tu"


@pytest.mark.parametrize("bad_shots,done", [(0, True), (2, True), (9, False)])
def test_the_name_is_typed_again_before_the_phone_is_blocked(monkeypatch, bad_shots, done):
    import aoz_desktop.core.debug_frames as df
    saved = []
    monkeypatch.setattr(df, "save_debug_frame", lambda *a: saved.append(a[-1]))
    game = Game({"rename": ("rename_free", [(200, 545, 30, "sent")], None), "sent": ("info", [], None)}, "rename")
    task = ac.AccountCreationTask(game, ac.AccountCreationConfig(username="u", city_name="Fig"), sleep_fn=lambda s: None)
    game.capture = lambda: typed("Fig" if len(game.typed) > bad_shots else "")
    img = frame("rename_free")
    if done:
        task._on_rename(img, ac.read_text(img))
        assert game.now == "sent" and task._rename_sent and len(game.typed) == bad_shots + 1 and saved == []
    else:
        with pytest.raises(ac._End):
            task._on_rename(img, ac.read_text(img))
        assert game.now == "rename" and not task._rename_sent and len(game.typed) == 3 and saved == ["rename_unread"]


def test_password_is_never_logged(capsys):
    states = new_account("register")
    states["register"] = ("register_filled", [], None)
    game, task, _, _ = play(states, "city", username="tester23")
    assert FAKE_PASSWORD not in capsys.readouterr().out
    assert FAKE_PASSWORD not in repr(task.config) and FAKE_PASSWORD not in repr(task.last_result())


def test_resume_never_starts_a_new_game():
    game, task, result, seen = play({
        **TO_ACCOUNT, "page": ("page", [(200, 578, 25, "BAD"), (200, 530, 20, "login")], "info"),
        "login": ("login", [(180, 557, 12, "login"), (180, 599, 12, "login"), (200, 641, 20, "login")], None)},
        "city", resume=True)
    assert result == R.LOGIN_FAILED and "BAD" not in game.now
    assert sum(v == FAKE_PASSWORD for _, v in game.typed) == 2      # toi da 2 lan, khong thu mai


# -- co "Chua tao" ----------------------------------------------------------
@pytest.fixture
def service(tmp_path):
    from aoz_desktop.core.storage import EncryptedLocalStorage
    from aoz_desktop.services.profile_service import ProfileService
    storage = EncryptedLocalStorage(storage_path=str(tmp_path / "s.enc"))
    return ProfileService(storage)


def add(service):
    return service.storage.create_account("p1", "TestCity", "user-gia", FAKE_PASSWORD)


def test_flag_locks_once_created(service):
    acc = add(service)
    assert acc.creation_state == ""
    assert service.set_account_creation_pending(acc.id, True).creation_state == "PENDING"
    assert service.set_account_creation_pending(acc.id, False).creation_state == ""
    service.set_account_creation_pending(acc.id, True)
    for state in ("OPENING", "CREATED"):
        service.advance_account_creation(acc.id, state)
        for value in (True, False):
            with pytest.raises(ValueError):
                service.set_account_creation_pending(acc.id, value)
    assert service.advance_account_creation(acc.id, "PENDING").creation_state == "CREATED"


def test_flag_refused_for_an_account_that_already_ran(service):
    acc = add(service)
    service.storage.update_account_resources(acc.id, {"city_resources": {"gold": 1}})
    with pytest.raises(ValueError):
        service.set_account_creation_pending(acc.id, True)


@pytest.mark.parametrize("state,result_type,wake,expected", [
    ("", None, None, None), ("CREATED", None, None, None), ("PENDING", "CREATED", None, True),
    ("PENDING", "CREATION_LIMIT", 9e9, False), ("OPENING", "IN_PROGRESS", 9e9, False),
    ("PENDING", "UNLINKED_CHARACTER", None, False)])
def test_engine_routes_by_state(service, monkeypatch, state, result_type, wake, expected):
    from aoz_desktop.runtime import engine as eng
    acc = add(service)
    acc.creation_state = state
    service.storage.save_account(acc)
    made = []

    class Stub:
        def __init__(self, adapter, config, on_state=None, on_progress=None):
            made.append(config)
            self.on_state = on_state

        def run(self):
            if result_type == "CREATED":
                self.on_state("OPENING"), self.on_state("")

        def last_result(self):
            return ce.CityExpansionTaskResult(result_type == "CREATED", result_type, "x", next_wake_at=wake)

    monkeypatch.setattr(ac, "AccountCreationTask", Stub)
    worker = next(c for c in vars(eng).values() if isinstance(c, type) and hasattr(c, "_run_account_creation_if_needed"))
    me = MagicMock(profile_service=service, profile_id="p1", _device_adapter=object())
    me._create_account = lambda *a: worker._create_account(me, *a)
    me._defer_cycle = lambda *a: worker._defer_cycle(me, *a)
    out = worker._run_account_creation_if_needed(me, SimpleNamespace(id="p1"), acc.id, "s1", 0)
    assert out is expected and len(made) == (result_type is not None)
    if made:
        assert made[0].resume is (state == "OPENING") and made[0].city_name == "TestCity"
    assert me.scheduler.record_building_wake.called is bool(wake)
    assert me._mark_profile_blocked.called is (result_type == "UNLINKED_CHARACTER")
    if result_type == "CREATED":
        assert service.storage.get_account(acc.id).creation_state == "CREATED"


@pytest.mark.parametrize("sent, expected", [(True, R.CREATED), (False, R.RENAME_NOT_FREE)])
def test_paid_dialog_after_the_free_rename_means_it_already_worked(monkeypatch, sent, expected):
    """Thong bao he thong che dong ten: cho no tat, roi bang gia vang chung to the mien phi da dung. Khong bam vang."""
    reset = ac.AccountCreationTask._reset_flow

    def after_free_rename(self):
        reset(self)
        self._renaming = self._registered = True
        self._rename_sent = sent

    monkeypatch.setattr(ac.AccountCreationTask, "_reset_flow", after_free_rename)
    game, task, result, seen = play({
        "info": ("info", [(356, 113, 15, "rename")], "city"),
        "rename": ("rename_paid", [(200, 545, 60, "BAD")], "info"),
        "city": ("city", [], None)}, "info", resume=True)
    assert result == expected, (task.last_result(), game.log)
    assert not any("BAD" in x for x in game.log)
    assert seen == ([ac.READY] if sent else [])


def test_city_name_is_found_when_only_one_scale_reads_it(monkeypatch):
    lines = {4: ["Test City", "ID 123"]}
    monkeypatch.setattr(ac, "read_text", lambda img, region, scale: SimpleNamespace(
        line_texts=lambda: [(t, None) for t in lines.get(scale, [])]))
    img = np.zeros((844, 400, 3), np.uint8)
    assert ac.shows_city_name(img, "TestCity")
    assert not ac.shows_city_name(img, "TestCit") and not ac.shows_city_name(img, "")


def test_alliance_tag_is_not_part_of_the_name(monkeypatch):
    monkeypatch.setattr(ac, "read_text", lambda img, region, scale: SimpleNamespace(
        line_texts=lambda: [("(VNM) TestCity", None)]))
    assert ac.shows_city_name(None, "TestCity") and not ac.shows_city_name(None, "Test")


def test_a_taken_name_is_reported_and_not_tapped_again(monkeypatch):
    """Phone 4, 27/12: "Rat tiec la da co nguoi su dung ten nay roi!" was missed and the task ended as STUCK."""
    assert ac.name_taken(frame("rename_taken"))
    assert not any(ac.name_taken(frame(n)) for n in ("rename_free", "rename_paid", "info"))
    game = Game({"rename": ("rename_free", [(200, 545, 30, "rename")], None)}, "rename")
    task = ac.AccountCreationTask(game, ac.AccountCreationConfig(username="u", city_name="Fig"), sleep_fn=lambda s: None)
    game.capture = lambda: frame("rename_taken") if "rename>rename" in game.log else typed("Fig")
    img = frame("rename_free")
    with pytest.raises(ac._End) as end:
        task._on_rename(img, ac.read_text(img))
    assert end.value.result == R.NAME_TAKEN and game.log.count("rename>rename") == 1 and not task._rename_sent
