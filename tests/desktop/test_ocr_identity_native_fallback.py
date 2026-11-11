"""Offline identity checks: saved Phone 4 evidence and fake device adapters only."""
import ast
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from aoz_desktop.runtime import engine
from entry_recovery import EntryState

ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = ROOT / "artifacts/codex_review_20261105/live_016_input_019_before.png"


@pytest.fixture(scope="module")
def phone4_image():
    image = cv2.imread(str(EVIDENCE))
    assert image is not None, "Saved Phone 4 evidence is required"
    assert image.shape[:2] == (1110, 540)
    return image


@pytest.fixture(scope="module")
def offline_reader():
    import easyocr
    # Require installed weights; never download models during offline validation.
    return easyocr.Reader(["en"], gpu=False, verbose=False, download_enabled=False)


@pytest.fixture
def verify(monkeypatch):
    import entry_recovery
    import gather_scheduler
    import switch_account_task

    monkeypatch.setattr(engine.time, "sleep", lambda _: None)
    landmark = Mock()
    landmark.match.return_value = (True, 1.0, (20, 20))
    monkeypatch.setattr(switch_account_task, "LandmarkPattern", lambda *a: landmark)
    recovery = Mock()
    recovery.detect_state.return_value = (EntryState.MAIN_CITY, {})
    monkeypatch.setattr(entry_recovery, "EntryRecovery", lambda **kw: recovery)

    def run(reader, target="lime", raw=None, normalized=None, stale=None,
            refresh=True, method=None):
        if normalized is None:
            normalized = (cv2.resize(raw, (400, round(raw.shape[0] * 400 / raw.shape[1])),
                                     interpolation=cv2.INTER_AREA)
                          if raw is not None else np.zeros((652, 400, 3), np.uint8))
        profile = SimpleNamespace(id="phone4")
        account = SimpleNamespace(id="target", account_name=target)
        siblings = [SimpleNamespace(id="lime", account_name="Lime"),
                    SimpleNamespace(id="peach", account_name="Peach")]
        service = SimpleNamespace(storage=SimpleNamespace(get_account=lambda _: account),
                                  list_accounts_for_profile=lambda _: siblings)
        adapter = SimpleNamespace(click=Mock(), android_keyevent=Mock())
        if stale is not None:
            adapter._last_raw_screenshot = stale
        captures = []

        def capture():
            captures.append(True)
            if refresh and raw is not None:
                adapter._last_raw_screenshot = raw
            return normalized

        adapter.capture = capture
        runner = SimpleNamespace(_device_adapter=adapter, profile_service=service,
                                 device_adapter_factory=None, _stop_event=None)
        monkeypatch.setattr(gather_scheduler, "get_easyocr_reader", lambda: reader)
        result = (method or engine.ProfileRunner._verify_in_game_account_identity)(
            runner, profile, "target")
        assert len(captures) == 3
        adapter.click.assert_called_once_with(20, 20)
        adapter.android_keyevent.assert_called_once_with(4)
        recovery.safe_return_to_target.assert_not_called()
        return result

    return run


def ocr(text, confidence=0.9):
    return [(None, text, confidence)]


def test_phone4_real_image_matches_lime(verify, phone4_image, offline_reader):
    reader = Mock(wraps=offline_reader)
    assert verify(reader, raw=phone4_image) == engine.IDENTITY_MATCH
    assert reader.readtext.call_count == 2
    roi = phone4_image[83:116, 162:432]
    expected = cv2.resize(roi, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    np.testing.assert_array_equal(reader.readtext.call_args_list[1].args[0], expected)


def test_phone4_real_image_wrong_sibling(verify, phone4_image, offline_reader):
    assert verify(offline_reader, target="Peach", raw=phone4_image) == engine.IDENTITY_MISMATCH


@pytest.mark.parametrize("target", ["Limo", "Lemon", "Lame", "Line", "Limee"])
def test_phone4_real_image_near_miss_target(verify, phone4_image, offline_reader, target):
    assert verify(offline_reader, target=target, raw=phone4_image) == engine.IDENTITY_MISMATCH


@pytest.mark.parametrize("candidate", ["Limo", "Lemon", "Lame", "Line", "Limee"])
def test_near_miss_ocr_never_matches_lime(verify, phone4_image, candidate):
    reader = Mock()
    reader.readtext.side_effect = [[], ocr(candidate)]
    assert verify(reader, raw=phone4_image) == engine.IDENTITY_UNAVAILABLE


@pytest.mark.parametrize("pixel", [0, 255])
def test_real_ocr_blank_image_unavailable(verify, offline_reader, pixel):
    blank = np.full((1110, 540, 3), pixel, dtype=np.uint8)
    assert verify(offline_reader, raw=blank) == engine.IDENTITY_UNAVAILABLE


@pytest.mark.parametrize("candidate", ["(VNM) Lime", "[VNM] Lime", "<VNM> Lime"])
def test_alliance_tag_prefix_in_native_roi(verify, phone4_image, candidate):
    reader = Mock()
    reader.readtext.side_effect = [[], ocr(candidate)]
    assert verify(reader, raw=phone4_image) == engine.IDENTITY_MATCH


@pytest.mark.parametrize("confidence,expected", [(0.3499, engine.IDENTITY_UNAVAILABLE),
                                               (0.35, engine.IDENTITY_MATCH)])
def test_native_confidence_threshold(verify, phone4_image, confidence, expected):
    reader = Mock()
    reader.readtext.side_effect = [[], ocr("Lime", confidence)]
    assert verify(reader, raw=phone4_image) == expected


def test_standard_match_skips_native_ocr(verify, phone4_image):
    reader = Mock()
    reader.readtext.return_value = ocr("Lime")
    assert verify(reader, raw=phone4_image) == engine.IDENTITY_MATCH
    reader.readtext.assert_called_once()


def test_native_match_can_resolve_standard_sibling(verify, phone4_image):
    reader = Mock()
    reader.readtext.side_effect = [ocr("Peach"), ocr("Lime")]
    assert verify(reader, raw=phone4_image) == engine.IDENTITY_MATCH


def test_stale_raw_capture_is_not_used(verify, phone4_image):
    reader = Mock()
    reader.readtext.side_effect = [[], ocr("Lime")]
    assert verify(reader, stale=phone4_image, refresh=False) == engine.IDENTITY_UNAVAILABLE
    reader.readtext.assert_called_once()


def test_current_device_frame_replaces_stale_frame(verify, phone4_image):
    current = np.zeros_like(phone4_image)
    reader = Mock()
    reader.readtext.side_effect = [[], []]
    assert verify(reader, raw=current, stale=phone4_image) == engine.IDENTITY_UNAVAILABLE
    assert not np.any(reader.readtext.call_args_list[1].args[0])


def baseline_method():
    source = (ROOT / "artifacts/codex_review_20261105/engine_before_fix_017.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "ProfileRunner")
    fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef)
              and n.name == "_verify_in_game_account_identity")
    namespace = dict(vars(engine))
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "<pre-fix-017>", "exec"), namespace)
    return namespace[fn.name]


@pytest.mark.parametrize("raw_present", [False, True])
@pytest.mark.parametrize("results,expected", [(ocr("Lime"), engine.IDENTITY_MATCH),
                                            (ocr("Peach"), engine.IDENTITY_MISMATCH),
                                            (ocr("Lime", 0.34), engine.IDENTITY_UNAVAILABLE),
                                            ([], engine.IDENTITY_UNAVAILABLE)])
def test_ldplayer_and_absent_raw_identical_to_baseline(verify, raw_present, results, expected):
    raw = np.zeros((652, 400, 3), dtype=np.uint8) if raw_present else None
    for method in (baseline_method(), engine.ProfileRunner._verify_in_game_account_identity):
        reader = Mock()
        reader.readtext.return_value = results
        assert verify(reader, raw=raw, method=method) == expected
        reader.readtext.assert_called_once()
