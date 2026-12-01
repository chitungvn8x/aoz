"""Offline safety tests for Task 10 officer recruitment."""

import ast
import inspect
import textwrap
import time

import numpy as np
import pytest

from officer_recruit_task import (
    OfficerRecruitConfig,
    OfficerRecruitResult,
    OfficerRecruitState,
    OfficerRecruitTask,
)
from entry_recovery import EntryState
from roi_adapter import AnchorType, FRAME_ANCHOR_MAP


class MockAdapter:
    def __init__(self):
        self.clicks, self.keys = [], []
        self.clicked_frames = []
        self.screen = np.zeros((652, 400, 3), dtype=np.uint8)

    @property
    def click_count(self):
        return len(self.clicks)

    def click(self, x, y):
        self.clicks.append((x, y))

    def press_key(self, key):
        self.keys.append(key)

    def capture_game_area(self):
        return self.screen.copy()


class FakeOCR:
    def __init__(self, text, confidence=0.99):
        self.text, self.confidence = text, confidence

    def readtext(self, _image, **_kwargs):
        return [([0, 0, 1, 1], self.text, self.confidence)]


class RecordingOCR(FakeOCR):
    def __init__(self, text, confidence=0.99):
        super().__init__(text, confidence)
        self.calls = []

    def readtext(self, image, **kwargs):
        self.calls.append((image.shape, kwargs))
        return super().readtext(image, **kwargs)


class MultiOCR:
    def __init__(self, texts, confidence=0.99):
        self.texts, self.confidence = texts, confidence

    def readtext(self, _image, **_kwargs):
        return [
            ([0, 0, 1, 1], text, self.confidence)
            for text in self.texts
        ]


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda _seconds: None)


def make_task(**config_values):
    adapter = MockAdapter()
    config = OfficerRecruitConfig(
        enable_normal_recruit=config_values.pop("enable_normal_recruit", True),
        enable_free_recruit=config_values.pop("enable_free_recruit", False),
        enable_elite_recruit=config_values.pop("enable_elite_recruit", False),
        **config_values,
    )
    task = OfficerRecruitTask(adapter, config=config)
    task._ocr_reader = FakeOCR("x9")
    def enter_main_city():
        task._transition_state(OfficerRecruitState.MAIN_CITY)
        return True
    def open_quick_menu():
        task._transition_state(OfficerRecruitState.QUICK_MENU_OPEN)
        return True
    def select_officer_center():
        task._transition_state(OfficerRecruitState.OFFICER_RECRUIT_SCREEN)
        return True
    task._ensure_entry_state = enter_main_city
    task._open_quick_menu = open_quick_menu
    task._select_officer_center = select_officer_center
    def close_to_main_city():
        task._transition_state(OfficerRecruitState.MAIN_CITY)
        return True
    task._close_quick_menu = close_to_main_city
    task._capture = lambda: adapter.screen.copy()
    task._confirm_congrats_popup = lambda: True
    visible = {
        "header_officer_recruit", "btn_officer_recruit_10_normal",
        "btn_officer_recruit_10_elite", "btn_officer_recruit_free",
        "btn_congrats_confirm_green", "badge_officer_recruit_normal_order",
        "badge_officer_recruit_elite_order",
    }
    task._detect_frame = lambda name, _ss, threshold=None: (name in visible, 0.99)
    clicked_frames = adapter.clicked_frames
    task._click_frame = lambda name, _ss: clicked_frames.append(name) or True
    return task, adapter, clicked_frames


def sequence_reader(values_by_kind):
    values = {kind: iter(items) for kind, items in values_by_kind.items()}
    return lambda _screenshot, kind: next(values[kind])


def test_threshold_defaults_to_nine():
    assert OfficerRecruitConfig().ticket_threshold == 9
    assert OfficerRecruitConfig.from_dict({}).ticket_threshold == 9
    assert OfficerRecruitTask.config_schema()["ticket_threshold"]["default"] == 9


def test_phone_button_thresholds_match_live_scores():
    task_thresholds = OfficerRecruitTask(MockAdapter()).frames
    assert task_thresholds["btn_officer_recruit_10_normal"].threshold == 0.45
    assert task_thresholds["btn_officer_recruit_10_elite"].threshold == 0.45
    assert task_thresholds["btn_officer_recruit_free"].threshold == 0.50
    assert task_thresholds["slot_subtext_free_green"].threshold == 0.45
    assert task_thresholds["slot_subtext_unavailable_white"].threshold == 0.45


def test_officer_subtext_frames_are_center_anchored():
    assert FRAME_ANCHOR_MAP["slot_subtext_free_green"] is AnchorType.CENTER
    assert FRAME_ANCHOR_MAP["slot_subtext_unavailable_white"] is AnchorType.CENTER


def test_open_quick_menu_returns_immediately_when_drawer_is_already_open():
    task, adapter, _clicked = make_task()
    task._open_quick_menu = OfficerRecruitTask._open_quick_menu.__get__(task)
    task._detect_frame = lambda name, _ss, threshold=None: (
        name == "slot_subtext_unavailable_white",
        0.99 if name == "slot_subtext_unavailable_white" else 0.0,
    )

    assert task._open_quick_menu() is True
    assert adapter.clicks == []
    assert task.state == OfficerRecruitState.QUICK_MENU_OPEN


def test_ensure_main_city_closes_drawer_if_already_open():
    task, _adapter, _clicked = make_task()
    task._ensure_entry_state = OfficerRecruitTask._ensure_entry_state.__get__(task)
    task._is_quick_menu_open = lambda _screenshot: True
    close_calls = []
    task._close_quick_menu = lambda: close_calls.append(True) or True

    class Recovery:
        def detect_state(self, _screenshot):
            assert close_calls == [True]
            return EntryState.MAIN_CITY

    task._get_entry_recovery = lambda: Recovery()

    assert task._ensure_entry_state() is True
    assert close_calls == [True]
    assert task.state == OfficerRecruitState.MAIN_CITY


def test_open_quick_menu_does_not_retry_click_after_first_click_opens_drawer():
    task, adapter, _clicked = make_task()
    task._open_quick_menu = OfficerRecruitTask._open_quick_menu.__get__(task)
    drawer_open = False

    class ArrowFrame:
        last_detected_center = (20, 326)

        def detect(self, _screenshot, threshold=None):
            return True, 0.99

        def click_strip_offset(self, *_args, **_kwargs):
            raise AssertionError("detected arrow must be clicked at its center")

    task.frames["frame_quick_menu_arrow"] = ArrowFrame()
    task._detect_frame = lambda name, _ss, threshold=None: (
        drawer_open and name == "slot_subtext_free_green",
        0.99 if drawer_open and name == "slot_subtext_free_green" else 0.0,
    )
    original_click = adapter.click

    def click_and_open_drawer(x, y):
        nonlocal drawer_open
        original_click(x, y)
        drawer_open = True

    adapter.click = click_and_open_drawer

    assert task._open_quick_menu() is True
    assert adapter.clicks == [(20, 326)]
    assert task.state == OfficerRecruitState.QUICK_MENU_OPEN


def test_select_officer_center_unavailable_white_exits_early():
    task, _adapter, clicked = make_task(
        enable_normal_recruit=False,
        enable_free_recruit=False,
    )
    task._select_officer_center = OfficerRecruitTask._select_officer_center.__get__(task)
    closed = []
    task._close_quick_menu = lambda: closed.append(True) or True
    task._detect_frame = lambda name, _ss, threshold=None: (
        name == "slot_subtext_unavailable_white",
        0.99 if name == "slot_subtext_unavailable_white" else 0.0,
    )

    result = task.run()

    assert result.success is True
    assert result.result_type == OfficerRecruitResult.NO_FREE_RECRUIT_AVAILABLE
    assert task.last_skip_reason == "COOLDOWN_NO_FREE_RECRUIT"
    assert task.state == OfficerRecruitState.MAIN_CITY
    assert closed == [True]
    assert "slot_subtext_free_green" not in clicked
    assert "slot_officer_recruit_center" not in clicked


def test_select_officer_center_free_green_proceeds():
    task, _adapter, clicked = make_task()
    task._select_officer_center = OfficerRecruitTask._select_officer_center.__get__(task)
    task._detect_frame = lambda name, _ss, threshold=None: (
        name in {"slot_subtext_free_green", "header_officer_recruit"},
        0.99 if name in {"slot_subtext_free_green", "header_officer_recruit"} else 0.0,
    )

    assert task._select_officer_center() is True
    assert clicked == ["slot_subtext_free_green"]
    assert task.state == OfficerRecruitState.OFFICER_RECRUIT_SCREEN


@pytest.mark.parametrize(
    "phone, visible_subtext, expected, expected_state, expected_click",
    [
        ("Phone 03", "slot_subtext_free_green", True,
         OfficerRecruitState.OFFICER_RECRUIT_SCREEN, "slot_subtext_free_green"),
        ("Phone 01", "slot_subtext_unavailable_white", False,
         OfficerRecruitState.MAIN_CITY, None),
        ("Phone 02", "slot_subtext_unavailable_white", False,
         OfficerRecruitState.MAIN_CITY, None),
    ],
)
def test_phone_subtext_template_drives_officer_center_selection(
    phone, visible_subtext, expected, expected_state, expected_click
):
    task, _adapter, clicked = make_task()
    task._select_officer_center = OfficerRecruitTask._select_officer_center.__get__(task)
    closed = []
    thresholds = []
    task._close_quick_menu = lambda: closed.append(True) or True

    def detect_frame(name, _screenshot, threshold=None):
        thresholds.append((name, threshold))
        detected = name == visible_subtext or (
            expected and name == "header_officer_recruit"
        )
        return detected, 0.99 if detected else 0.0

    task._detect_frame = detect_frame

    assert task._select_officer_center() is expected, phone
    assert task.state == expected_state
    assert (visible_subtext, 0.40) in thresholds
    assert clicked == ([expected_click] if expected_click else [])
    assert closed == ([] if expected else [True])


def test_hsv_fallback_detects_green_and_white():
    task, adapter, _clicked = make_task()
    green_roi = np.full((30, 80, 3), (0, 200, 0), dtype=np.uint8)
    white_roi = np.full((30, 80, 3), (230, 230, 230), dtype=np.uint8)

    task._frame_roi = lambda _ss, _name: green_roi
    assert task._detect_slot_subtext_color(adapter.screen) == "green"

    task._frame_roi = lambda _ss, _name: white_roi
    assert task._detect_slot_subtext_color(adapter.screen) == "white"


@pytest.mark.parametrize("height, scale", [(25, 3), (36, 3), (40, 2), (79, 2), (80, 1)])
def test_small_ocr_crops_are_upscaled_for_phone(height, scale):
    task, _adapter, _clicked = make_task()
    reader = RecordingOCR("x9")
    task._ocr_reader = reader
    roi = np.zeros((height, 20, 3), dtype=np.uint8)
    assert task._ocr_items(roi) == [("x9", 0.99)]
    assert reader.calls[0][0][:2] == (height * scale, 20 * scale)


@pytest.mark.parametrize("ocr_text, expected", [("x0", 0), ("Có: x1", 1),
                                                  ("Có: x8", 8), ("x9", 9),
                                                  ("Có: x51", 51)])
def test_live_ticket_badge_tokens_are_parsed(ocr_text, expected):
    task, adapter, _clicked = make_task()
    reader = RecordingOCR(ocr_text)
    task._ocr_reader = reader
    assert task._read_ticket_count(adapter.screen, "normal") == expected
    assert reader.calls[0][1]["allowlist"] == "xX0123456789"


@pytest.mark.parametrize("ocr_text", ["52", "5", "49", "51", "751"])
def test_standalone_badge_numbers_are_never_ticket_counts(ocr_text):
    task, adapter, _clicked = make_task()
    task._ocr_reader = FakeOCR(ocr_text)

    assert task._read_ticket_count(adapter.screen, "normal") is None


def test_split_badge_text_extracts_only_x_prefixed_quantity():
    task, adapter, _clicked = make_task()
    task._ocr_reader = MultiOCR(["5:", "x0"])

    assert task._read_ticket_count(adapter.screen, "normal") == 0


@pytest.mark.parametrize(
    "kind,ocr_text,expected_count,expected_clicks,expected_reason",
    [
        ("normal", "Có: x0", 0, 0, "INSUFFICIENT_TICKETS"),
        ("normal", "Có: x1", 1, 0, "INSUFFICIENT_TICKETS"),
        ("normal", "Có: x8", 8, 0, "INSUFFICIENT_TICKETS"),
        ("normal", "Có: x9", 9, 1, None),
        ("elite", "Có: x51", 51, 1, None),
        ("normal", "52", None, 0, "TICKET_COUNT_UNVERIFIED"),
    ],
)
def test_strict_badge_count_controls_x10_dispatch(
    kind, ocr_text, expected_count, expected_clicks, expected_reason,
):
    task, adapter, clicked = make_task(
        enable_normal_recruit=kind == "normal",
        enable_elite_recruit=kind == "elite",
    )
    task._ocr_reader = FakeOCR(ocr_text)

    assert task._read_ticket_count(adapter.screen, kind) == expected_count
    result = task.run()

    assert result.success is True
    assert clicked.count(f"btn_officer_recruit_10_{kind}") == expected_clicks
    assert task.last_skip_reason == expected_reason


def test_ticket_count_fails_closed_when_badge_ocr_is_noisy():
    task, adapter, _clicked = make_task()
    task._ocr_reader = FakeOCR("")
    seen = []
    original_detect = task._detect_frame
    task._detect_frame = lambda name, ss, threshold=None: (
        seen.append((name, threshold)) or original_detect(name, ss, threshold)
    )
    assert task._read_ticket_count(adapter.screen, "normal") is None
    assert ("btn_officer_recruit_10_normal", 0.45) not in seen


def test_unverified_ticket_count_skips_without_x10_click():
    task, _adapter, clicked = make_task()
    task._ticket_reader = lambda _ss, _kind: None

    result = task.run()

    assert result.result_type == OfficerRecruitResult.NO_RECRUIT_AVAILABLE
    assert task.last_skip_reason == "TICKET_COUNT_UNVERIFIED"
    assert clicked.count("btn_officer_recruit_10_normal") == 0
    assert task.state == OfficerRecruitState.MAIN_CITY


def test_ticket_count_fallback_rejects_paid_indicator():
    task, adapter, _clicked = make_task()
    task._ocr_reader = FakeOCR("")
    task._paid_indicator_reader = lambda _ss, name: name == "btn_officer_recruit_10_normal"
    assert task._read_ticket_count(adapter.screen, "normal") is None


def test_eight_tickets_skips_as_insufficient():
    task, _adapter, clicked = make_task()
    task._ticket_reader = lambda _ss, _kind: 8
    result = task.run()
    assert result.result_type == OfficerRecruitResult.INSUFFICIENT_TICKETS
    assert result.success is True
    assert task.last_skip_reason == "INSUFFICIENT_TICKETS"
    assert task.normal_10x_executed_count == 0
    assert "btn_officer_recruit_10_normal" not in clicked


def test_nine_tickets_dispatches_one_normal_x10():
    task, _adapter, clicked = make_task()
    task._ticket_reader = sequence_reader({"normal": [9, 0]})
    result = task.run()
    assert result.result_type == OfficerRecruitResult.SUCCESS
    assert task.normal_10x_executed_count == 1
    assert clicked.count("btn_officer_recruit_10_normal") == 1


@pytest.mark.parametrize(
    "ticket_count,enable_normal,reason",
    [
        (0, True, "INSUFFICIENT_TICKETS"),
        (1, True, "INSUFFICIENT_TICKETS"),
        (3, True, "INSUFFICIENT_TICKETS"),
        (8, True, "INSUFFICIENT_TICKETS"),
        (None, True, "TICKET_COUNT_UNVERIFIED"),
        (9, False, "CONFIG_DISABLED"),
    ],
)
def test_normal_x10_negative_matrix_has_zero_device_clicks(
    ticket_count, enable_normal, reason, caplog,
):
    task, adapter, clicked = make_task(enable_normal_recruit=enable_normal)
    task._ticket_reader = lambda _ss, _kind: ticket_count
    task._transition_state(OfficerRecruitState.OFFICER_RECRUIT_SCREEN)

    with caplog.at_level("INFO"):
        dispatched, outcome = task._attempt_ticketed_10x(
            "normal", adapter.screen, time.time()
        )

    assert dispatched is False
    assert outcome is adapter.screen
    assert task.last_skip_reason == reason
    assert task.normal_10x_executed_count == 0
    assert clicked.count("btn_officer_recruit_10_normal") == 0
    assert adapter.clicked_frames == []
    assert adapter.click_count == 0
    assert (
        f"[OfficerRecruit] NORMAL_X10_ALLOWED=False, REASON={reason}, "
        f"TICKET_COUNT={ticket_count if enable_normal else None}, DEVICE_CLICK_COUNT=0"
    ) in caplog.messages


@pytest.mark.parametrize("ticket_count", [9, 18])
def test_normal_x10_positive_boundary_dispatches_exactly_once(ticket_count):
    task, adapter, clicked = make_task()
    task._ticket_reader = sequence_reader({"normal": [ticket_count, ticket_count - 9]})

    result = task.run()

    assert result.success is True
    assert task.normal_10x_executed_count == 1
    assert clicked.count("btn_officer_recruit_10_normal") == 1
    assert adapter.clicked_frames.count("btn_officer_recruit_10_normal") == 1


def test_normal_rejection_still_allows_elite_gate_to_dispatch():
    task, adapter, clicked = make_task(enable_elite_recruit=True)
    task._ticket_reader = sequence_reader({
        "normal": [3],
        "elite": [9, 0],
    })

    result = task.run()

    assert result.success is True
    assert task.normal_10x_executed_count == 0
    assert task.elite_10x_executed_count == 1
    assert clicked.count("btn_officer_recruit_10_normal") == 0
    assert clicked.count("btn_officer_recruit_10_elite") == 1


def test_normal_paid_indicator_still_allows_safe_elite_evaluation():
    task, _adapter, clicked = make_task(enable_elite_recruit=True)
    task._ticket_reader = sequence_reader({
        "normal": [9],
        "elite": [9, 0],
    })
    task._paid_indicator_reader = (
        lambda _ss, frame_name: frame_name == "btn_officer_recruit_10_normal"
    )

    result = task.run()

    assert result.success is True
    assert task.normal_10x_executed_count == 0
    assert task.elite_10x_executed_count == 1
    assert clicked.count("btn_officer_recruit_10_normal") == 0
    assert clicked.count("btn_officer_recruit_10_elite") == 1


def test_normal_purchase_dialog_is_cancelled_before_elite_evaluation():
    task, adapter, clicked = make_task(enable_elite_recruit=True)
    task._ticket_reader = sequence_reader({
        "normal": [9],
        "elite": [9, 0],
    })
    dialog_checks = iter((True, False, False))
    task._purchase_dialog_present = lambda _ss: next(dialog_checks, False)

    result = task.run()

    assert result.success is True
    assert "esc" in adapter.keys
    assert task.normal_10x_executed_count == 0
    assert task.elite_10x_executed_count == 1
    assert clicked.count("btn_officer_recruit_10_normal") == 0
    assert clicked.count("btn_officer_recruit_10_elite") == 1


@pytest.mark.parametrize("before, after", [(18, 9), (27, 18)])
def test_multiple_ticket_bundles_still_dispatch_exactly_once(before, after):
    task, _adapter, clicked = make_task()
    task._ticket_reader = sequence_reader({"normal": [before, after]})
    result = task.run()
    assert result.success is True
    assert task.normal_10x_executed_count == 1
    assert task.normal_tickets_after == after
    assert clicked.count("btn_officer_recruit_10_normal") == 1


def test_elite_has_independent_single_dispatch_gate():
    task, _adapter, clicked = make_task(enable_normal_recruit=False, enable_elite_recruit=True)
    task._ticket_reader = sequence_reader({"elite": [9, 0]})
    result = task.run()
    assert result.success is True
    assert task.elite_10x_executed_count == 1
    assert clicked.count("btn_officer_recruit_10_elite") == 1


def test_free_verified_by_explicit_text_clicks_once():
    task, _adapter, clicked = make_task(enable_normal_recruit=False, enable_free_recruit=True)
    task._ocr_reader = FakeOCR("Chiêu mộ Miễn phí")
    verify_calls = []
    original_verify = task._verify_free_recruit
    task._verify_free_recruit = lambda screenshot: (
        verify_calls.append(screenshot) or original_verify(screenshot)
    )
    result = task.run()
    assert result.success is True
    assert task.free_recruit_called == 1
    assert clicked.count("btn_officer_recruit_free") == 1
    assert len(verify_calls) == 1


@pytest.mark.parametrize("text", ["Chiêu mộ miễn phí", "FREE", "phí", "[icon] x0"])
def test_live_free_recruit_text_variants_are_accepted(text):
    task, adapter, _clicked = make_task(enable_normal_recruit=False, enable_free_recruit=True)
    task._ocr_reader = FakeOCR(text)
    assert task._verify_free_recruit(adapter.screen) is True


@pytest.mark.parametrize("text", ["", "2700 Gold", "2980 Vàng", "Kim cương 50"])
def test_free_unverified_or_paid_never_clicks(text):
    task, _adapter, clicked = make_task(enable_normal_recruit=False, enable_free_recruit=True)
    task._ocr_reader = FakeOCR(text)
    task.run()
    assert task.free_recruit_called == 0
    assert "btn_officer_recruit_free" not in clicked


def test_ticket_reader_uses_injected_reader_and_fails_closed():
    task, adapter, _clicked = make_task()
    task._ticket_reader = lambda _ss, kind: 19 if kind == "normal" else None
    assert task._read_ticket_count(adapter.screen, "normal") == 19
    assert task._read_ticket_count(adapter.screen, "elite") is None
    task._ticket_reader = lambda _ss, _kind: (_ for _ in ()).throw(RuntimeError("ocr"))
    assert task._read_ticket_count(adapter.screen, "normal") is None


def test_paid_gold_indicator_on_x10_aborts_without_click():
    task, _adapter, clicked = make_task()
    task._ticket_reader = lambda _ss, _kind: 9
    task._paid_indicator_reader = lambda _ss, name: name == "btn_officer_recruit_10_normal"
    result = task.run()
    assert result.result_type == OfficerRecruitResult.PAID_RESOURCE_DETECTED
    assert result.success is True
    assert task.normal_10x_executed_count == 0
    assert "btn_officer_recruit_10_normal" not in clicked


def test_purchase_dialog_after_x10_click_is_dismissed_and_returns_to_city():
    task, adapter, clicked = make_task()

    class PurchaseAfterClickOCR:
        def __init__(self):
            self.full_screen_reads = 0

        def readtext(self, image, **_kwargs):
            if image.shape[0] > 200 and image.shape[1] > 200:
                self.full_screen_reads += 1
                text = (
                    "x9" if self.full_screen_reads == 1
                    else "Không đủ Vé Chiêu Mộ. Dùng 1800 Vàng"
                )
            else:
                text = "x9"
            return [([0, 0, 1, 1], text, 0.99)]

    task._ocr_reader = PurchaseAfterClickOCR()

    result = task.run()

    assert result.result_type == OfficerRecruitResult.PAID_RESOURCE_DETECTED
    assert clicked.count("btn_officer_recruit_10_normal") == 1
    assert task._safety_abort is True
    assert task.last_skip_reason == "PAID_RESOURCE_DETECTED"
    assert "esc" in adapter.keys
    assert task.state == OfficerRecruitState.MAIN_CITY


def test_elite_native_gold_roi_is_not_a_paid_indicator():
    task, adapter, _clicked = make_task(enable_normal_recruit=False, enable_elite_recruit=True)
    orange_roi = np.full((40, 100, 3), (0, 165, 255), dtype=np.uint8)
    task._frame_roi = lambda _ss, _name: orange_roi
    task._ocr_reader = FakeOCR("")
    seen = []
    original_detect = task._detect_frame
    task._detect_frame = lambda name, ss, threshold=None: (
        seen.append((name, threshold)) or original_detect(name, ss, threshold)
    )

    assert task._paid_indicator_present(
        adapter.screen, "btn_officer_recruit_10_elite", ""
    ) is False
    assert task._verify_ticket_only_10x(adapter.screen, "elite") is True
    assert ("btn_officer_recruit_10_elite", 0.45) in seen


def test_non_elite_gold_roi_remains_a_paid_indicator():
    task, adapter, _clicked = make_task()
    orange_roi = np.full((40, 100, 3), (0, 165, 255), dtype=np.uint8)
    task._frame_roi = lambda _ss, _name: orange_roi

    assert task._paid_indicator_present(
        adapter.screen, "btn_officer_recruit_10_normal", ""
    ) is True


@pytest.mark.parametrize("text", ["2700 Gold", "2980 Vàng", "50 Diamond", "Kim cương 50", "1000"])
def test_elite_paid_ocr_still_blocks_ticket_verification(text):
    task, adapter, _clicked = make_task(enable_normal_recruit=False, enable_elite_recruit=True)
    task._ocr_reader = FakeOCR(text)

    assert task._verify_ticket_only_10x(adapter.screen, "elite") is False
    assert task.last_skip_reason == "PAID_RESOURCE_DETECTED"
    assert task._safety_abort is True


def test_unproven_ticket_button_has_no_coordinate_fallback():
    task, adapter, clicked = make_task()
    task._ticket_reader = lambda _ss, _kind: 9
    original_detect = task._detect_frame
    task._detect_frame = lambda name, ss, threshold=None: (
        (False, 0.0) if name == "btn_officer_recruit_10_normal"
        else original_detect(name, ss, threshold)
    )
    task.run()
    assert task.normal_10x_executed_count == 0
    assert "btn_officer_recruit_10_normal" not in clicked
    assert (81, 594) not in adapter.clicks


def test_post_click_failure_is_nonretryable_and_counter_not_reset():
    task, _adapter, clicked = make_task()
    task._ticket_reader = lambda _ss, _kind: 9
    task._confirm_congrats_popup = lambda: False
    result = task.run()
    assert result.result_type == OfficerRecruitResult.ACTION_OUTCOME_UNVERIFIED
    assert result.success is True
    assert task.spending_action_dispatched is True
    assert task.normal_10x_executed_count == 1
    assert clicked.count("btn_officer_recruit_10_normal") == 1


def test_exit_failure_after_ticket_click_is_nonretryable():
    task, _adapter, clicked = make_task()
    task._ticket_reader = sequence_reader({"normal": [9, 0]})
    task._close_quick_menu = lambda: False
    result = task.run()
    assert result.result_type == OfficerRecruitResult.ACTION_OUTCOME_UNVERIFIED
    assert result.success is True
    assert clicked.count("btn_officer_recruit_10_normal") == 1


def test_dispatch_logic_contains_zero_while_loops():
    tree = ast.parse(textwrap.dedent(inspect.getsource(OfficerRecruitTask._attempt_ticketed_10x)))
    assert not any(isinstance(node, ast.While) for node in ast.walk(tree))


def test_normal_dispatch_has_one_click_site_after_authoritative_gate():
    source = inspect.getsource(OfficerRecruitTask._attempt_ticketed_10x)
    assert source.count("self._click_frame(") == 1
    assert source.index("self._can_click_normal_x10(") < source.index("self._click_frame(")


def test_desktop_adapter_reloads_task_module_before_class_lookup():
    from aoz_desktop.core.task_adapter import UnifiedTaskAdapter

    source = inspect.getsource(UnifiedTaskAdapter._run_adr0005_standard_task)
    import_position = source.index("importlib.import_module(mod_name)")
    reload_position = source.index("importlib.reload(mod)")
    lookup_position = source.index("getattr(mod, cls_name)")
    assert import_position < reload_position < lookup_position


# Runtime regression matrix A-H from the two phone-farm failures.

def test_A_cooldown_white_skips_to_main_city_without_esc():
    task, adapter, clicked = make_task(
        enable_normal_recruit=False,
        enable_free_recruit=False,
    )
    task._select_officer_center = OfficerRecruitTask._select_officer_center.__get__(task)
    task._close_quick_menu = OfficerRecruitTask._close_quick_menu.__get__(task)
    drawer_open = True

    def detect_frame(name, _ss, threshold=None):
        detected = drawer_open and name == "slot_subtext_unavailable_white"
        return detected, 0.99 if detected else 0.0

    original_click = adapter.click

    def click_and_close_drawer(x, y):
        nonlocal drawer_open
        original_click(x, y)
        drawer_open = False

    adapter.click = click_and_close_drawer
    task._detect_frame = detect_frame

    class Recovery:
        def detect_state(self, _screenshot):
            # The main-city header remains visible even while the drawer is open.
            return EntryState.MAIN_CITY

        def ensure_entry_state(self, *_args, **_kwargs):
            raise AssertionError("generic entry recovery must not be used to close the drawer")

    task._get_entry_recovery = lambda: Recovery()
    result = task.run()

    assert result.result_type == OfficerRecruitResult.NO_FREE_RECRUIT_AVAILABLE
    assert task.state == OfficerRecruitState.MAIN_CITY
    assert task.last_skip_reason == "COOLDOWN_NO_FREE_RECRUIT"
    assert adapter.keys == []
    assert adapter.clicks == [(340, 326)]
    assert "slot_officer_recruit_center" not in clicked


def test_B_free_ready_executes_and_exits_to_main_city():
    task, adapter, clicked = make_task(
        enable_normal_recruit=False,
        enable_free_recruit=True,
    )
    task._ocr_reader = FakeOCR("FREE")

    result = task.run()

    assert result.result_type == OfficerRecruitResult.SUCCESS
    assert result.free_recruited is True
    assert clicked.count("btn_officer_recruit_free") == 1
    assert (35, 28) in adapter.clicks
    assert task.state == OfficerRecruitState.MAIN_CITY


def test_exit_detects_shared_back_arrow_at_exact_center():
    task, adapter, _clicked = make_task(enable_normal_recruit=False)
    screenshot = adapter.screen.copy()
    pattern = task._back_arrow_pattern
    assert pattern is not None
    ph, pw = pattern.shape[:2]
    screenshot[12:12 + ph, 15:15 + pw] = pattern

    assert task._find_top_left_back_arrow(screenshot) == (32, 27)


def test_C_normal_nine_or_more_executes_and_exits_to_main_city():
    task, _adapter, clicked = make_task()
    task._ticket_reader = sequence_reader({"normal": [9, 0]})

    result = task.run()

    assert result.result_type == OfficerRecruitResult.SUCCESS
    assert result.normal_recruited is True
    assert clicked.count("btn_officer_recruit_10_normal") == 1
    assert task.confirm_popup_called == 0  # mocked confirmation returned true
    assert task.state == OfficerRecruitState.MAIN_CITY


def test_D_normal_below_nine_skips_without_x10_click_and_exits():
    task, _adapter, clicked = make_task()
    task._ticket_reader = lambda _ss, _kind: 8

    result = task.run()

    assert result.result_type == OfficerRecruitResult.INSUFFICIENT_TICKETS
    assert task.last_skip_reason == "INSUFFICIENT_TICKETS"
    assert clicked.count("btn_officer_recruit_10_normal") == 0
    assert task.state == OfficerRecruitState.MAIN_CITY


def test_E_elite_nine_or_more_executes_and_exits_to_main_city():
    task, _adapter, clicked = make_task(
        enable_normal_recruit=False,
        enable_elite_recruit=True,
    )
    task._ticket_reader = sequence_reader({"elite": [9, 0]})

    result = task.run()

    assert result.result_type == OfficerRecruitResult.SUCCESS
    assert result.elite_recruited is True
    assert clicked.count("btn_officer_recruit_10_elite") == 1
    assert task.state == OfficerRecruitState.MAIN_CITY


def test_F_elite_below_nine_skips_without_x10_click_and_exits():
    task, _adapter, clicked = make_task(
        enable_normal_recruit=False,
        enable_elite_recruit=True,
    )
    task._ticket_reader = lambda _ss, _kind: 5

    result = task.run()

    assert result.result_type == OfficerRecruitResult.INSUFFICIENT_TICKETS
    assert task.last_skip_reason == "INSUFFICIENT_TICKETS"
    assert clicked.count("btn_officer_recruit_10_elite") == 0
    assert task.state == OfficerRecruitState.MAIN_CITY


@pytest.mark.parametrize(
    "normal_values,elite_values,normal_clicks,elite_clicks",
    [
        ([8], [9, 0], 0, 1),
        ([9, 0], [8], 1, 0),
    ],
)
def test_G_normal_and_elite_branches_are_independent(
    normal_values, elite_values, normal_clicks, elite_clicks,
):
    task, _adapter, clicked = make_task(enable_elite_recruit=True)
    task._ticket_reader = sequence_reader({
        "normal": normal_values,
        "elite": elite_values,
    })

    result = task.run()

    assert result.result_type == OfficerRecruitResult.SUCCESS
    assert clicked.count("btn_officer_recruit_10_normal") == normal_clicks
    assert clicked.count("btn_officer_recruit_10_elite") == elite_clicks
    assert task.state == OfficerRecruitState.MAIN_CITY


def test_G_unverified_normal_still_allows_verified_elite():
    task, _adapter, clicked = make_task(enable_elite_recruit=True)
    reads = {
        "normal": iter((None,)),
        "elite": iter((9, 0)),
    }
    task._ticket_reader = lambda _ss, kind: next(reads[kind])

    result = task.run()

    assert result.result_type == OfficerRecruitResult.SUCCESS
    assert clicked.count("btn_officer_recruit_10_normal") == 0
    assert clicked.count("btn_officer_recruit_10_elite") == 1
    assert result.elite_recruited is True
    assert task.state == OfficerRecruitState.MAIN_CITY


@pytest.mark.parametrize(
    "kind,paid_text",
    [("normal", "2700 Gold"), ("elite", "50 Diamond")],
)
def test_H_gold_and_diamond_buttons_are_never_clicked(kind, paid_text):
    task, _adapter, clicked = make_task(
        enable_normal_recruit=kind == "normal",
        enable_elite_recruit=kind == "elite",
    )
    task._ticket_reader = lambda _ss, _kind: 9
    task._ocr_reader = FakeOCR(paid_text)

    result = task.run()

    assert result.result_type == OfficerRecruitResult.PAID_RESOURCE_DETECTED
    assert clicked.count(f"btn_officer_recruit_10_{kind}") == 0
    assert task.normal_10x_executed_count == 0
    assert task.elite_10x_executed_count == 0
