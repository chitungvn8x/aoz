# test_device_conversion_architecture.py
"""
Offline verification for the proposed AOZ device conversion architecture.

Requirements:
    - The patched application modules and their normal Python dependencies.
    - numpy and OpenCV.
    - No emulator, phone, ADB connection, screenshot files, or template files
      are required by the test fixtures.

Run:
    python -m unittest -v test_device_conversion_architecture

Optional environment variables:
    AOZ_SOURCE_ROOT
        Directory containing device_adapter.py, phone_farm_adapter.py,
        roi_adapter.py, and formation_ratio.py. Defaults to this file's directory.

    AOZ_QA_STRICT=1
        Treat unavailable LDPlayer/Gather source checks as failures.

Scope:
    - Tests production geometry, recognition, ratio confirmation, and Formation
      workflow methods using deterministic synthetic screenshots.
    - Replaces only device I/O and waits in the runtime test adapters.
    - Never constructs a real PhoneFarmAdapter or LDPlayerAdapter.
    - Blocks subprocess and socket connection attempts during production imports
      and test execution.
    - Mathematical round-trip tests specify the supplied width-based coordinate
      contract. They are not tests of an unavailable raw input implementation.
    - Gather checks inspect production source without importing the task module.
      They verify explicit migration and failure-guard contracts, not a complete
      execution of Gather or a proof of unchanged task behavior.
    - Recognizing the percent-box template does not verify the entered number.

The supplied LDPlayer dimensions have a known aspect-ratio discrepancy:
    540x960 -> width-normalized height approximately 711, not 652.
An unknown crop, offset, or emulator input surface cannot be inferred here.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import io
import os
from contextlib import ExitStack, redirect_stdout
from dataclasses import dataclass
from pathlib import Path
import socket
import subprocess
import sys
import unittest
from unittest import mock

import cv2
import numpy as np
import numpy.testing as npt


SOURCE_ROOT = Path(
    os.environ.get("AOZ_SOURCE_ROOT", Path(__file__).resolve().parent)
).resolve()

BASELINE = (400, 652)
HEIGHTS = (652, 822)
UNCHANGED = object()

REFERENCE_PIXELS = {
    "formation_slider_plus": ((244, 611), (271, 638)),
    "formation_percent_box": ((101, 588), (176, 611)),
    "formation_save_floppy": ((135, 86), (398, 120)),
    "formation_save_slots": ((72, 324), (327, 360)),
    "formation_confirm_overwrite": ((206, 331), (344, 367)),
}

_STACK = None
device_module = None
phone_module = None
roi_module = None
formation_module = None
DeviceAdapter = None
PhoneFarmAdapter = None
LandmarkType = None
apply_ratio = None


def _blocked_io(*args, **kwargs):
    raise AssertionError(
        "Subprocess and network connections are forbidden in this offline suite."
    )


def _restore_path(original):
    sys.path[:] = original


def setUpModule():
    global _STACK
    global device_module, phone_module, roi_module, formation_module
    global DeviceAdapter, PhoneFarmAdapter, LandmarkType, apply_ratio

    stack = ExitStack()
    _STACK = stack

    try:
        original_path = sys.path[:]
        stack.callback(_restore_path, original_path)
        sys.path.insert(0, str(SOURCE_ROOT))

        for name in (
            "Popen",
            "run",
            "call",
            "check_call",
            "check_output",
        ):
            stack.enter_context(
                mock.patch.object(subprocess, name, side_effect=_blocked_io)
            )

        stack.enter_context(
            mock.patch.object(os, "system", side_effect=_blocked_io)
        )
        stack.enter_context(
            mock.patch.object(socket, "create_connection", side_effect=_blocked_io)
        )
        stack.enter_context(
            mock.patch.object(socket.socket, "connect", side_effect=_blocked_io)
        )
        stack.enter_context(
            mock.patch.object(socket.socket, "connect_ex", side_effect=_blocked_io)
        )

        roi_module = importlib.import_module("roi_adapter")
        device_module = importlib.import_module("device_adapter")
        phone_module = importlib.import_module("phone_farm_adapter")
        formation_module = importlib.import_module("formation_ratio")

        DeviceAdapter = device_module.DeviceAdapter
        PhoneFarmAdapter = phone_module.PhoneFarmAdapter
        LandmarkType = type(formation_module.default_landmarks)

        required = {
            "ui_threshold",
            "ui_box",
            "ui_point",
            "ui_center",
            "ui_search_padding",
            "find_slider_plus",
            "confirm_ratio_input",
        }
        missing = sorted(name for name in required if not hasattr(DeviceAdapter, name))
        if missing:
            raise AssertionError(
                "Apply the proposed DeviceAdapter patch first. Missing methods: "
                + ", ".join(missing)
            )

        # The supplied diff omits the ratio helper's name. Locate its concrete
        # implementation by the newly required confirmation dispatch.
        candidates = [
            fn
            for _, fn in inspect.getmembers(formation_module, inspect.isfunction)
            if fn.__module__ == formation_module.__name__
            and "confirm_ratio_input" in fn.__code__.co_names
        ]
        if len(candidates) != 1:
            raise AssertionError(
                "Expected one Formation ratio helper calling "
                f"confirm_ratio_input; found {[fn.__name__ for fn in candidates]}."
            )
        apply_ratio = candidates[0]

    except BaseException:
        stack.close()
        _STACK = None
        raise


def tearDownModule():
    global _STACK
    if _STACK is not None:
        _STACK.close()
        _STACK = None


def profiles():
    return (DeviceAdapter, PhoneFarmAdapter)


def incomplete(test_case, message):
    if os.environ.get("AOZ_QA_STRICT") == "1":
        test_case.fail(message)
    test_case.skipTest(message)


class Cancelled(RuntimeError):
    pass


class OfflineIO:
    """Only the external I/O boundary is replaced; profile methods stay real."""

    def initialize(
        self,
        frame,
        *,
        height=652,
        frame_after_enter=UNCHANGED,
        allowed_clicks=None,
    ):
        self.frame = frame
        self.frame_after_enter = frame_after_enter
        self.screen_size = (400, height)
        self.allowed_clicks = (
            None if allowed_clicks is None else set(allowed_clicks)
        )
        self.events = []
        self.forbidden_clicks = []
        self.enter_seen = False
        self.cancelled = False

    def check_cancelled(self):
        self.events.append(("check",))
        if self.cancelled:
            raise Cancelled("Cancelled by the offline test.")

    def get_normalized_dimensions(self):
        return self.screen_size

    def capture_game_area(self):
        self.events.append(("capture",))
        frame = self.frame
        if self.enter_seen and self.frame_after_enter is not UNCHANGED:
            frame = self.frame_after_enter
        return None if frame is None else frame.copy()

    def click(self, x, y):
        if not isinstance(x, (int, np.integer)):
            raise AssertionError(f"Non-integer click X: {x!r}")
        if not isinstance(y, (int, np.integer)):
            raise AssertionError(f"Non-integer click Y: {y!r}")

        point = (int(x), int(y))
        self.events.append(("click", *point))

        width, height = self.screen_size
        valid = 0 <= point[0] < width and 0 <= point[1] < height
        allowed = self.allowed_clicks is None or point in self.allowed_clicks
        if not valid or not allowed:
            self.forbidden_clicks.append(point)
            raise AssertionError(f"Unexpected screenshot-space click: {point}")

    def android_keyevent(self, code):
        code = int(code)
        self.events.append(("key", code))
        if code == 66:
            self.enter_seen = True

    def sleep(self, seconds):
        self.events.append(("sleep", float(seconds)))


def _unexpected_abstract_method(name):
    def reject(self, *args, **kwargs):
        raise AssertionError(f"Unexpected device operation: {name}")

    reject.__name__ = name
    return reject


def offline_adapter(profile, frame, **kwargs):
    """
    Bypass production constructors and satisfy unrelated abstract I/O methods.

    Geometry, thresholds, matching, and confirmation are inherited unchanged
    from the real production profile.
    """
    namespace = {
        name: _unexpected_abstract_method(name)
        for name in getattr(profile, "__abstractmethods__", ())
        if not hasattr(OfflineIO, name)
    }
    adapter_type = type(
        f"Offline{profile.__name__}",
        (OfflineIO, profile),
        namespace,
    )
    adapter = object.__new__(adapter_type)
    OfflineIO.initialize(adapter, frame, **kwargs)
    return adapter


def reference_box(name):
    return tuple(
        (x / BASELINE[0], y / BASELINE[1])
        for x, y in REFERENCE_PIXELS[name]
    )


def template(seed):
    rng = np.random.default_rng(seed)
    return rng.integers(32, 224, size=(11, 13, 3), dtype=np.uint8)


def put_template(frame, image, top_left):
    x, y = top_left
    th, tw = image.shape[:2]
    height, width = frame.shape[:2]
    if not (0 <= x <= width - tw and 0 <= y <= height - th):
        raise AssertionError("Synthetic template placement is out of bounds.")
    frame[y:y + th, x:x + tw] = image


def center(top_left, image):
    x, y = top_left
    height, width = image.shape[:2]
    return x + width // 2, y + height // 2


@dataclass
class Scene:
    frame: np.ndarray
    landmarks: object
    centers: dict


def make_scene(
    height=652,
    *,
    plus=True,
    percent=True,
    modal=False,
):
    frame = np.full((height, 400, 3), 7, dtype=np.uint8)
    delta = height - 652

    images = {
        "formation_slider_plus": template(101),
        "formation_percent_box": template(202),
        "formation_confirm_overwrite": template(303),
    }
    positions = {
        "plus": (248, 615 + delta),
        "percent": (110, 594 + delta),
        "modal": (240, 340 + delta // 2),
    }

    for enabled, short_name, landmark_name in (
        (plus, "plus", "formation_slider_plus"),
        (percent, "percent", "formation_percent_box"),
        (modal, "modal", "formation_confirm_overwrite"),
    ):
        if enabled:
            put_template(frame, images[landmark_name], positions[short_name])

    # Avoid constructor/template-file dependencies. The tested production
    # methods consume this documented landmark metadata directly.
    landmarks = object.__new__(LandmarkType)
    landmarks._landmarks = {
        name: {
            "box": reference_box(name),
            "png": images.get(name),
        }
        for name in REFERENCE_PIXELS
    }

    centers = {
        "plus": center(positions["plus"], images["formation_slider_plus"]),
        "percent": center(positions["percent"], images["formation_percent_box"]),
        "modal": center(
            positions["modal"], images["formation_confirm_overwrite"]
        ),
        "ime": (365, 625 + delta),
    }
    return Scene(frame, landmarks, centers)


def call_ratio(adapter, ratio, landmarks):
    """
    Invoke the real shared helper.

    The pasted diff omits its function name and signature header. It shows
    adapter and ratio as the workflow inputs, and sleep_fn as the wait seam.
    """
    signature = inspect.signature(apply_ratio)
    parameters = list(signature.parameters.values())
    positional = [
        p
        for p in parameters
        if p.kind in (
            inspect.Parameter.POSITIONAL_ONLY,
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
        )
    ]
    if len(positional) < 2 or positional[0].name != "adapter":
        raise AssertionError(
            f"Unsupported ratio-helper signature: {signature}. "
            "Expected adapter and percentage as the first two inputs."
        )
    if "sleep_fn" not in signature.parameters:
        raise AssertionError("The ratio helper must expose its sleep_fn seam.")

    kwargs = {"sleep_fn": adapter.sleep}
    for parameter in parameters:
        if parameter.name in (positional[0].name, positional[1].name, "sleep_fn"):
            continue
        if (
            parameter.name in ("landmarks", "lm", "formation_landmarks")
            or isinstance(parameter.default, LandmarkType)
        ):
            kwargs[parameter.name] = landmarks
        elif parameter.default is inspect.Parameter.empty and parameter.kind not in (
            inspect.Parameter.VAR_POSITIONAL,
            inspect.Parameter.VAR_KEYWORD,
        ):
            raise AssertionError(
                f"Unsupported required ratio-helper input: {parameter.name}"
            )

    signature.bind(adapter, ratio, **kwargs)
    output = io.StringIO()
    with mock.patch.object(
        formation_module, "default_landmarks", landmarks
    ), redirect_stdout(output):
        result = apply_ratio(adapter, ratio, **kwargs)
    return result, output.getvalue()


def find_landmark_method(*, literal=None, local_name=None):
    candidates = []
    for name, fn in inspect.getmembers(LandmarkType, inspect.isfunction):
        code = fn.__code__
        if literal is not None and literal not in code.co_consts:
            continue
        if local_name is not None and local_name not in code.co_varnames:
            continue
        if literal == "formation_confirm_overwrite":
            if "matchTemplate" not in code.co_names:
                continue
        candidates.append(name)

    if len(candidates) != 1:
        raise AssertionError(
            f"Expected one landmark method for {literal or local_name!r}; "
            f"found {candidates}."
        )
    return candidates[0]


def detect_overwrite(landmarks, adapter, frame):
    method_name = find_landmark_method(literal="formation_confirm_overwrite")
    method = getattr(landmarks, method_name)
    kwargs = {"adapter": adapter}
    if "screenshot" in inspect.signature(method).parameters:
        kwargs["screenshot"] = frame
    return method(**kwargs)


def click_events(adapter):
    return [event[1:] for event in adapter.events if event[0] == "click"]


def key_events(adapter):
    return [event[1] for event in adapter.events if event[0] == "key"]


@dataclass(frozen=True)
class CoordinateContract:
    """
    Mathematical oracle for the supplied width-based scale.

    No crop, viewport offset, rotation, or independent Y scale is invented.
    This oracle is not a replacement implementation for a production adapter.
    """

    normalized_size: tuple
    device_size: tuple

    @property
    def scale(self):
        return self.device_size[0] / self.normalized_size[0]

    def to_device(self, points):
        return np.rint(
            np.asarray(points, dtype=np.float64) * self.scale
        ).astype(np.int64)

    def to_normalized(self, points):
        return np.rint(
            np.asarray(points, dtype=np.float64) / self.scale
        ).astype(np.int64)


class CoordinateContractTests(unittest.TestCase):
    def test_independent_known_coordinate_examples(self):
        cases = (
            ((400, 652), (540, 960), (0, 0), (0, 0)),
            ((400, 652), (540, 960), (200, 326), (270, 440)),
            ((400, 652), (540, 960), (399, 651), (539, 879)),
            ((400, 822), (1080, 2220), (200, 411), (540, 1110)),
            ((400, 822), (1080, 2220), (399, 821), (1077, 2217)),
        )
        for normalized, device, point, expected in cases:
            with self.subTest(normalized=normalized, point=point):
                mapping = CoordinateContract(normalized, device)
                self.assertEqual(
                    tuple(mapping.to_device(point).tolist()), expected
                )

    def test_every_normalized_pixel_round_trips_within_one_pixel(self):
        for normalized, device in (
            ((400, 652), (540, 960)),
            ((400, 822), (1080, 2220)),
        ):
            with self.subTest(normalized=normalized, device=device):
                width, height = normalized
                yy, xx = np.indices((height, width))
                points = np.stack((xx, yy), axis=-1)
                mapping = CoordinateContract(normalized, device)

                raw = mapping.to_device(points)
                restored = mapping.to_normalized(raw)
                errors = np.abs(restored - points)

                self.assertLessEqual(int(errors.max()), 1)
                self.assertGreaterEqual(int(raw.min()), 0)
                self.assertLess(int(raw[..., 0].max()), device[0])
                self.assertLess(int(raw[..., 1].max()), device[1])

    def test_phone_full_frame_height_agrees_with_width_scale(self):
        projected_height = 2220 * 400 / 1080
        self.assertLessEqual(abs(projected_height - 822), 1)

    def test_ldplayer_dimensions_record_known_full_frame_mismatch(self):
        projected_height = 960 * 400 / 540
        self.assertGreater(abs(projected_height - 652), 1)
        self.assertEqual(round(projected_height), 711)

    def test_real_anchor_then_coordinate_contract_applies_anchor_once(self):
        for normalized, device in (
            ((400, 652), (540, 960)),
            ((400, 822), (1080, 2220)),
        ):
            with self.subTest(normalized=normalized):
                point = DeviceAdapter.ui_point(
                    "formation_ime_ok", (365, 625), normalized
                )
                expected = (365, 625 + normalized[1] - 652)
                self.assertEqual(point, expected)

                mapping = CoordinateContract(normalized, device)
                restored = mapping.to_normalized(mapping.to_device(point))
                np.testing.assert_allclose(
                    restored, expected, rtol=0, atol=1
                )


class ROIAnchorTests(unittest.TestCase):
    def test_top_center_bottom_boxes_at_both_heights(self):
        ref = ((0.25, 100 / 652), (0.75, 140 / 652))
        anchors = (
            (roi_module.AnchorType.TOP, 0),
            (roi_module.AnchorType.CENTER, 0.5),
            (roi_module.AnchorType.BOTTOM, 1),
        )
        for height in HEIGHTS:
            for anchor, fraction in anchors:
                with self.subTest(height=height, anchor=anchor):
                    shift = int((height - 652) * fraction)
                    actual = roi_module.adapt_box_pixel(
                        ref, 400, height, anchor=anchor, rounded=True
                    )
                    self.assertEqual(
                        actual,
                        ((100, 100 + shift), (300, 140 + shift)),
                    )

    def test_point_anchors_are_identity_at_baseline(self):
        for anchor in roi_module.AnchorType:
            for point in ((0, 0), (45, 620), (399, 651)):
                with self.subTest(anchor=anchor, point=point):
                    self.assertEqual(
                        roi_module.adapt_point_pixel(
                            point, 400, 652, anchor=anchor
                        ),
                        point,
                    )

    def test_point_anchor_offsets_on_tall_screenshot(self):
        for anchor, shift in (
            (roi_module.AnchorType.TOP, 0),
            (roi_module.AnchorType.CENTER, 85),
            (roi_module.AnchorType.BOTTOM, 170),
        ):
            with self.subTest(anchor=anchor):
                self.assertEqual(
                    roi_module.adapt_point_pixel(
                        (45, 620), 400, 822, anchor=anchor
                    ),
                    (45, 620 + shift),
                )

    def test_legacy_box_quantization_still_truncates_by_default(self):
        ref = ((10.9 / 400, 100.9 / 652), (99.9 / 400, 140.9 / 652))
        self.assertEqual(
            roi_module.adapt_box_pixel(
                ref, 400, 652, anchor=roi_module.AnchorType.TOP
            ),
            ((10, 100), (99, 140)),
        )
        self.assertEqual(
            roi_module.adapt_box_pixel(
                ref, 400, 652,
                anchor=roi_module.AnchorType.TOP,
                rounded=True,
            ),
            ((11, 101), (100, 141)),
        )

    def test_named_formation_boxes_follow_declared_anchors(self):
        fractions = {
            "formation_slider_plus": 1,
            "formation_percent_box": 1,
            "formation_save_floppy": 0,
            "formation_save_slots": 0.5,
            "formation_confirm_overwrite": 0.5,
        }
        for profile in profiles():
            for height in HEIGHTS:
                for name, fraction in fractions.items():
                    with self.subTest(
                        profile=profile.__name__, height=height, name=name
                    ):
                        shift = int((height - 652) * fraction)
                        expected = tuple(
                            (x, y + shift)
                            for x, y in REFERENCE_PIXELS[name]
                        )
                        self.assertEqual(
                            profile.ui_box(
                                name, reference_box(name), (400, height),
                                rounded=True,
                            ),
                            expected,
                        )

    def test_formation_padded_roi_preserves_baseline_rounding(self):
        ref = reference_box("formation_save_slots")
        padding = 0.12
        expected = (
            (
                max(0, round((ref[0][0] - padding) * 400)),
                max(0, round((ref[0][1] - padding) * 652)),
            ),
            (
                min(400, round((ref[1][0] + padding) * 400)),
                min(652, round((ref[1][1] + padding) * 652)),
            ),
        )
        self.assertEqual(
            DeviceAdapter.ui_box(
                "formation_save_slots", ref, BASELINE,
                ref_padding=padding, rounded=True,
            ),
            expected,
        )

    def test_padding_clips_to_screenshot(self):
        self.assertEqual(
            roi_module.pad_box_pixel(
                ((1, 2), (399, 820)), 400, 822, 20, 25
            ),
            ((0, 0), (400, 822)),
        )


class ProfileContractTests(unittest.TestCase):
    def test_new_methods_do_not_add_abstract_requirements(self):
        methods = {
            "ui_threshold", "ui_box", "ui_point", "ui_center",
            "ui_search_padding", "find_slider_plus", "confirm_ratio_input",
        }
        self.assertFalse(
            methods.intersection(DeviceAdapter.__abstractmethods__)
        )

    def test_phone_inherits_device_adapter(self):
        self.assertTrue(issubclass(PhoneFarmAdapter, DeviceAdapter))

    def test_ldplayer_inherits_device_adapter_when_source_is_available(self):
        source = SOURCE_ROOT / "ldplayer_adapter.py"
        if not source.is_file():
            incomplete(
                self,
                "ldplayer_adapter.py unavailable: production inheritance "
                "and raw capture/input behavior are not verified.",
            )
        module = importlib.import_module("ldplayer_adapter")
        self.assertTrue(issubclass(module.LDPlayerAdapter, DeviceAdapter))

    def test_thresholds_are_selected_by_profile(self):
        expected = {
            DeviceAdapter: (0.20, 0.10, 0.15, 0.20),
            PhoneFarmAdapter: (0.38, 0.10, 0.29, 0.30),
        }
        names = (
            "formation_landmark", "slider_plus", "action_menu", "gather_button"
        )
        for profile, values in expected.items():
            with self.subTest(profile=profile.__name__):
                self.assertEqual(
                    tuple(profile.ui_threshold(name) for name in names),
                    values,
                )
                self.assertEqual(profile.ui_threshold("unknown"), 0.15)
                self.assertEqual(profile.ui_threshold("unknown", 0.27), 0.27)

    def test_search_padding_policies(self):
        for name in ("formation_slider_plus", "formation_save_slots"):
            with self.subTest(name=name):
                ref = reference_box(name)
                self.assertEqual(
                    DeviceAdapter.ui_search_padding(name, ref), (0, 0)
                )
                self.assertEqual(
                    PhoneFarmAdapter.ui_search_padding(name, ref), (15, 25)
                )

        self.assertEqual(
            PhoneFarmAdapter.ui_search_padding(
                "resource_search_base_vn", reference_box("formation_save_slots")
            ),
            (10, 10),
        )
        self.assertEqual(
            PhoneFarmAdapter.ui_search_padding(
                "formation_save_floppy", reference_box("formation_save_floppy")
            ),
            (0, 0),
        )

    def test_search_flag_applies_profile_padding(self):
        name = "formation_save_slots"
        ref = reference_box(name)
        plain = PhoneFarmAdapter.ui_box(
            name, ref, (400, 822), rounded=True
        )
        searched = PhoneFarmAdapter.ui_box(
            name, ref, (400, 822), search=True, rounded=True
        )
        (x1, y1), (x2, y2) = plain
        self.assertEqual(
            searched,
            (
                (max(0, x1 - 15), max(0, y1 - 25)),
                (min(400, x2 + 15), min(822, y2 + 25)),
            ),
        )

    def test_preset_y_correction_belongs_to_phone_profile(self):
        matched_box = ((140, 90), (390, 124))
        ref = reference_box("formation_save_floppy")
        self.assertEqual(
            DeviceAdapter.ui_center(
                "formation_preset_slot", matched_box, (400, 822), ref_box=ref
            ),
            (265, 107),
        )
        self.assertEqual(
            PhoneFarmAdapter.ui_center(
                "formation_preset_slot", matched_box, (400, 822), ref_box=ref
            ),
            (265, round(103 * 822 / 652)),
        )


class SliderRecognitionTests(unittest.TestCase):
    def test_duplicate_plus_outside_cluster_is_ignored(self):
        for profile in profiles():
            for height in HEIGHTS:
                with self.subTest(profile=profile.__name__, height=height):
                    scene = make_scene(height)
                    image = scene.landmarks._landmarks[
                        "formation_slider_plus"
                    ]["png"]
                    decoy_position = (32, height - 92)
                    put_template(scene.frame, image, decoy_position)

                    # Establish that this fixture really defeats the old search:
                    # the earlier exact match lies in its bottom-100-pixel ROI.
                    old_top = height - 100
                    old_roi = scene.frame[old_top:height, :300]
                    result = cv2.matchTemplate(
                        old_roi, image, cv2.TM_SQDIFF_NORMED
                    )
                    score, _, location, _ = cv2.minMaxLoc(result)
                    self.assertLessEqual(score, 1e-5)
                    self.assertEqual(
                        (location[0], old_top + location[1]), decoy_position
                    )

                    self.assertEqual(
                        profile.find_slider_plus(
                            scene.frame,
                            image,
                            reference_box("formation_slider_plus"),
                            reference_box("formation_percent_box"),
                        ),
                        scene.centers["plus"],
                    )

    def test_decoy_only_does_not_become_static_fallback_click(self):
        for profile in profiles():
            for height in HEIGHTS:
                with self.subTest(profile=profile.__name__, height=height):
                    scene = make_scene(height, plus=False)
                    image = scene.landmarks._landmarks[
                        "formation_slider_plus"
                    ]["png"]
                    put_template(scene.frame, image, (20, height - 92))
                    adapter = offline_adapter(
                        profile, scene.frame, height=height
                    )

                    point = scene.landmarks.get_slider_plus_coord(
                        adapter=adapter, screenshot=scene.frame
                    )
                    self.assertIsNone(point)
                    self.assertEqual(click_events(adapter), [])

    def test_unavailable_screenshot_or_template_returns_none(self):
        scene = make_scene()
        image = scene.landmarks._landmarks["formation_slider_plus"]["png"]
        for profile in profiles():
            for screenshot, candidate in (
                (None, image),
                (scene.frame, None),
            ):
                with self.subTest(
                    profile=profile.__name__,
                    screenshot_missing=screenshot is None,
                ):
                    self.assertIsNone(
                        profile.find_slider_plus(
                            screenshot,
                            candidate,
                            reference_box("formation_slider_plus"),
                            reference_box("formation_percent_box"),
                        )
                    )

    def test_adapter_capture_failure_does_not_use_static_plus(self):
        for profile in profiles():
            with self.subTest(profile=profile.__name__):
                scene = make_scene()
                adapter = offline_adapter(profile, None)
                self.assertIsNone(
                    scene.landmarks.get_slider_plus_coord(adapter=adapter)
                )

    def test_slider_threshold_is_point_one_for_both_profiles(self):
        scene = make_scene()
        image = scene.landmarks._landmarks["formation_slider_plus"]["png"]
        for profile in profiles():
            with self.subTest(profile=profile.__name__):
                with mock.patch.object(
                    cv2, "minMaxLoc", return_value=(0.11, 1.0, (0, 0), (0, 0))
                ):
                    self.assertIsNone(
                        profile.find_slider_plus(
                            scene.frame,
                            image,
                            reference_box("formation_slider_plus"),
                            reference_box("formation_percent_box"),
                        )
                    )


class LandmarkRecognitionTests(unittest.TestCase):
    def test_formation_match_policy_is_independent_of_height(self):
        for profile in profiles():
            for height in HEIGHTS:
                with self.subTest(profile=profile.__name__, height=height):
                    scene = make_scene(height)
                    adapter = offline_adapter(
                        profile, scene.frame, height=height
                    )
                    with mock.patch.object(
                        cv2,
                        "minMaxLoc",
                        return_value=(0.30, 1.0, (0, 0), (0, 0)),
                    ):
                        _, score = scene.landmarks.get_bounding_box(
                            "formation_percent_box",
                            adapter=adapter,
                            screenshot=scene.frame,
                        )

                    if profile is PhoneFarmAdapter:
                        self.assertEqual(score, 0.30)
                    else:
                        self.assertIsNone(score)

    def test_overwrite_modal_is_detected_in_anchored_region(self):
        for profile in profiles():
            for height in HEIGHTS:
                with self.subTest(profile=profile.__name__, height=height):
                    scene = make_scene(height, modal=True)
                    adapter = offline_adapter(
                        profile, scene.frame, height=height
                    )
                    found = detect_overwrite(
                        scene.landmarks, adapter, scene.frame
                    )
                    # Support either a boolean detector or coordinate detector;
                    # the pasted diff does not supply its signature header.
                    if isinstance(found, (bool, np.bool_)):
                        self.assertTrue(found)
                    else:
                        self.assertEqual(tuple(found), scene.centers["modal"])
                    self.assertEqual(click_events(adapter), [])

    def test_absent_overwrite_modal_does_not_use_reference_fallback(self):
        for profile in profiles():
            for height in HEIGHTS:
                with self.subTest(profile=profile.__name__, height=height):
                    scene = make_scene(height, modal=False)
                    adapter = offline_adapter(
                        profile, scene.frame, height=height
                    )
                    self.assertFalse(
                        detect_overwrite(scene.landmarks, adapter, scene.frame)
                    )
                    self.assertEqual(click_events(adapter), [])

    def test_overwrite_lookalike_outside_modal_region_is_rejected(self):
        for profile in profiles():
            with self.subTest(profile=profile.__name__):
                scene = make_scene(822, modal=False)
                image = scene.landmarks._landmarks[
                    "formation_confirm_overwrite"
                ]["png"]
                put_template(scene.frame, image, (240, 10))
                adapter = offline_adapter(profile, scene.frame, height=822)
                self.assertFalse(
                    detect_overwrite(scene.landmarks, adapter, scene.frame)
                )

    def test_missing_overwrite_template_is_not_positive_detection(self):
        scene = make_scene(822, modal=True)
        scene.landmarks._landmarks["formation_confirm_overwrite"]["png"] = None
        adapter = offline_adapter(
            PhoneFarmAdapter, scene.frame, height=822
        )
        self.assertFalse(
            detect_overwrite(scene.landmarks, adapter, scene.frame)
        )

    def test_preset_index_arithmetic_and_profile_y(self):
        method_name = find_landmark_method(local_name="preset_index")
        for profile in profiles():
            for height in HEIGHTS:
                for index in (1, 3, 7):
                    with self.subTest(
                        profile=profile.__name__, height=height, index=index
                    ):
                        scene = make_scene(height)
                        adapter = offline_adapter(
                            profile, scene.frame, height=height
                        )
                        point = getattr(scene.landmarks, method_name)(
                            index, adapter=adapter, screenshot=scene.frame
                        )
                        expected_x = 135 + round(
                            263 * (15 + (index - 1) * 36) / 263
                        )
                        expected_y = (
                            round(103 * height / 652)
                            if profile is PhoneFarmAdapter
                            else 103
                        )
                        self.assertEqual(point, (expected_x, expected_y))


class ConfirmationSequenceTests(unittest.TestCase):
    def test_ldplayer_profile_adapts_ok_then_sends_enter(self):
        for height in HEIGHTS:
            with self.subTest(height=height):
                adapter = offline_adapter(
                    DeviceAdapter, None, height=height
                )
                adapter.confirm_ratio_input(sleep_fn=adapter.sleep)
                self.assertEqual(
                    adapter.events,
                    [
                        ("check",),
                        ("click", 365, 625 + height - 652),
                        ("sleep", 0.2),
                        ("check",),
                        ("key", 66),
                        ("sleep", 0.5),
                    ],
                )

    def test_phone_profile_sends_enter_without_ok_click(self):
        for height in HEIGHTS:
            with self.subTest(height=height):
                adapter = offline_adapter(
                    PhoneFarmAdapter, None, height=height
                )
                adapter.confirm_ratio_input(sleep_fn=adapter.sleep)
                self.assertEqual(
                    adapter.events,
                    [
                        ("sleep", 0.2),
                        ("check",),
                        ("key", 66),
                        ("sleep", 0.5),
                    ],
                )

    def test_cancellation_prevents_confirmation_input(self):
        for profile in profiles():
            with self.subTest(profile=profile.__name__):
                adapter = offline_adapter(profile, None)
                adapter.cancelled = True
                with self.assertRaises(Cancelled):
                    adapter.confirm_ratio_input(sleep_fn=adapter.sleep)
                self.assertEqual(click_events(adapter), [])
                self.assertEqual(key_events(adapter), [])


class FormationFlowContractTests(unittest.TestCase):
    def test_remaining_fleet_business_rule(self):
        expected = (None, 50, 33, 25, 20, 17, 14, 12, 11, 10)
        for remaining, percentage in enumerate(expected, start=1):
            with self.subTest(remaining=remaining):
                self.assertEqual(
                    formation_module.calculate_fleet_ratio(
                        fleet_count=remaining, current_fleet_index=1
                    ),
                    percentage,
                )

    def test_current_index_uses_remaining_fleet_count(self):
        expected = (10, 11, 12, 14, 17, 20, 25, 33, 50, None)
        for index, percentage in enumerate(expected, start=1):
            with self.subTest(index=index):
                self.assertEqual(
                    formation_module.calculate_fleet_ratio(
                        fleet_count=10, current_fleet_index=index
                    ),
                    percentage,
                )

    def test_success_preserves_shared_click_and_key_sequence(self):
        for profile in profiles():
            for height in HEIGHTS:
                for percentage in (25, 33, 100):
                    with self.subTest(
                        profile=profile.__name__,
                        height=height,
                        percentage=percentage,
                    ):
                        scene = make_scene(height)
                        expected_clicks = [
                            scene.centers["plus"], scene.centers["percent"]
                        ]
                        if profile is DeviceAdapter:
                            expected_clicks.append(scene.centers["ime"])

                        adapter = offline_adapter(
                            profile,
                            scene.frame,
                            height=height,
                            allowed_clicks=expected_clicks,
                        )
                        result, output = call_ratio(
                            adapter, percentage, scene.landmarks
                        )

                        self.assertIs(result, True, output)
                        self.assertEqual(adapter.forbidden_clicks, [])
                        self.assertEqual(click_events(adapter), expected_clicks)
                        self.assertEqual(
                            key_events(adapter),
                            [67] * 4
                            + [7 + int(digit) for digit in str(percentage)]
                            + [66],
                        )

                        plus_index = adapter.events.index(
                            ("click", *scene.centers["plus"])
                        )
                        percent_index = adapter.events.index(
                            ("click", *scene.centers["percent"])
                        )
                        first_delete = adapter.events.index(("key", 67))
                        enter_index = adapter.events.index(("key", 66))

                        self.assertLess(plus_index, percent_index)
                        self.assertLess(percent_index, first_delete)
                        self.assertLess(first_delete, enter_index)
                        self.assertTrue(
                            any(
                                event[0] == "capture"
                                for event in adapter.events[enter_index + 1:]
                            ),
                            "Successful input must retain post-input capture.",
                        )

    def test_missing_percent_returns_false_before_non_slider_click(self):
        for profile in profiles():
            for height in HEIGHTS:
                with self.subTest(profile=profile.__name__, height=height):
                    scene = make_scene(height, percent=False)
                    adapter = offline_adapter(
                        profile,
                        scene.frame,
                        height=height,
                        allowed_clicks={scene.centers["plus"]},
                    )
                    result, output = call_ratio(
                        adapter, 33, scene.landmarks
                    )

                    self.assertIs(result, False, output)
                    self.assertEqual(adapter.forbidden_clicks, [])
                    self.assertEqual(
                        click_events(adapter), [scene.centers["plus"]]
                    )
                    self.assertEqual(key_events(adapter), [])
                    self.assertFalse(adapter.enter_seen)

    def test_missing_percent_template_is_fail_closed(self):
        for profile in profiles():
            with self.subTest(profile=profile.__name__):
                scene = make_scene()
                scene.landmarks._landmarks["formation_percent_box"]["png"] = None
                adapter = offline_adapter(
                    profile,
                    scene.frame,
                    allowed_clicks={scene.centers["plus"]},
                )
                result, output = call_ratio(adapter, 33, scene.landmarks)
                self.assertIs(result, False, output)
                self.assertEqual(adapter.forbidden_clicks, [])
                self.assertEqual(key_events(adapter), [])

    def test_initial_capture_failure_returns_false_without_input(self):
        for profile in profiles():
            with self.subTest(profile=profile.__name__):
                scene = make_scene()
                adapter = offline_adapter(
                    profile, None, allowed_clicks=set()
                )
                result, output = call_ratio(adapter, 33, scene.landmarks)
                self.assertIs(result, False, output)
                self.assertEqual(click_events(adapter), [])
                self.assertEqual(key_events(adapter), [])

    def test_post_confirmation_capture_failure_returns_false(self):
        for profile in profiles():
            with self.subTest(profile=profile.__name__):
                scene = make_scene()
                adapter = offline_adapter(
                    profile, scene.frame, frame_after_enter=None
                )
                result, output = call_ratio(adapter, 33, scene.landmarks)
                self.assertIs(result, False, output)
                self.assertTrue(adapter.enter_seen)

    def test_post_confirmation_missing_percent_returns_false(self):
        for profile in profiles():
            with self.subTest(profile=profile.__name__):
                before = make_scene(822)
                after = make_scene(822, percent=False)
                allowed = {
                    before.centers["plus"],
                    before.centers["percent"],
                    before.centers["ime"],
                }
                adapter = offline_adapter(
                    profile,
                    before.frame,
                    height=822,
                    frame_after_enter=after.frame,
                    allowed_clicks=allowed,
                )
                result, output = call_ratio(
                    adapter, 33, before.landmarks
                )
                self.assertIs(result, False, output)
                self.assertTrue(adapter.enter_seen)
                self.assertEqual(adapter.forbidden_clicks, [])


def call_name(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def same_expression(left, right):
    return ast.dump(left, include_attributes=False) == ast.dump(
        right, include_attributes=False
    )


def failure_side(test, value):
    """Return the branch taken when value is false, for explicit guard forms."""
    if (
        isinstance(test, ast.UnaryOp)
        and isinstance(test.op, ast.Not)
        and same_expression(test.operand, value)
    ):
        return "body"

    if same_expression(test, value):
        return "orelse"

    if (
        isinstance(test, ast.Compare)
        and len(test.ops) == 1
        and len(test.comparators) == 1
        and same_expression(test.left, value)
        and isinstance(test.comparators[0], ast.Constant)
    ):
        constant = test.comparators[0].value
        operator = test.ops[0]
        if constant is False and isinstance(operator, (ast.Is, ast.Eq)):
            return "body"
        if constant is True and isinstance(operator, (ast.IsNot, ast.NotEq)):
            return "body"
    return None


def block_exits(block):
    """
    Recognize a direct return/raise guard.

    Reject input dispatch before the exit. This is deliberately a conservative
    source contract, not a general Python control-flow proof.
    """
    input_methods = {"click", "click_box", "tap", "set_out", "dispatch"}
    for statement in block:
        if isinstance(statement, (ast.Return, ast.Raise)):
            return True
        if any(
            isinstance(node, ast.Call)
            and call_name(node.func) in input_methods
            for node in ast.walk(statement)
        ):
            return False
    return False


def statement_lists(tree):
    for node in ast.walk(tree):
        for _, value in ast.iter_fields(node):
            if isinstance(value, list) and value:
                if all(isinstance(item, ast.stmt) for item in value):
                    yield value


def guarded_call_ids(tree, calls):
    guarded = set()

    for node in ast.walk(tree):
        if not isinstance(node, ast.If):
            continue
        for call in calls:
            side = failure_side(node.test, call)
            if side and block_exits(getattr(node, side)):
                guarded.add(id(call))

    for statements in statement_lists(tree):
        for index, statement in enumerate(statements[:-1]):
            target = None
            value = None
            if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
                target, value = statement.targets[0], statement.value
            elif isinstance(statement, ast.AnnAssign):
                target, value = statement.target, statement.value

            if not isinstance(target, ast.Name):
                continue

            call = next((item for item in calls if item is value), None)
            following = statements[index + 1]
            if call is None or not isinstance(following, ast.If):
                continue

            side = failure_side(following.test, target)
            if side and block_exits(getattr(following, side)):
                guarded.add(id(call))

    return guarded


class GatherSourceContractTests(unittest.TestCase):
    def setUp(self):
        source = SOURCE_ROOT / "gather_task.py"
        if not source.is_file():
            incomplete(
                self,
                "gather_task.py unavailable: Gather migration and the actual "
                "ratio-failure guard before Set Out cannot be verified.",
            )
        self.tree = ast.parse(
            source.read_text(encoding="utf-8-sig"), filename=str(source)
        )

    def test_required_gather_profile_calls_exist(self):
        pairs = set()
        calls = [
            node for node in ast.walk(self.tree)
            if isinstance(node, ast.Call)
        ]
        for call in calls:
            if call.args and isinstance(call.args[0], ast.Constant):
                pairs.add((call_name(call.func), call.args[0].value))

        for required in (
            ("ui_box", "resource_search_base_vn"),
            ("ui_threshold", "action_menu"),
            ("ui_threshold", "gather_button"),
            ("ui_point", "world_map_castle"),
        ):
            with self.subTest(required=required):
                self.assertIn(required, pairs)

        world_calls = [
            call for call in calls
            if call_name(call.func) == "ui_point"
            and call.args
            and isinstance(call.args[0], ast.Constant)
            and call.args[0].value == "world_map_castle"
        ]
        self.assertTrue(
            any(
                len(call.args) >= 2
                and ast.literal_eval(call.args[1]) == (45, 620)
                for call in world_calls
            ),
            "World-map navigation must adapt baseline point (45, 620).",
        )

    def test_gather_frame_uses_shared_geometry(self):
        frames = [
            node for node in ast.walk(self.tree)
            if isinstance(node, ast.ClassDef) and node.name == "GatherFrame"
        ]
        self.assertEqual(len(frames), 1, "Expected one GatherFrame class.")
        methods = {
            node.name: node
            for node in frames[0].body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        }

        for name in ("detect", "click_box"):
            with self.subTest(method=name):
                self.assertIn(name, methods)
                calls = [
                    node for node in ast.walk(methods[name])
                    if isinstance(node, ast.Call)
                ]
                self.assertTrue(
                    any(call_name(call.func) == "ui_box" for call in calls)
                )
                if name == "detect":
                    self.assertTrue(
                        any(
                            call_name(call.func) == "ui_box"
                            and any(
                                keyword.arg == "search"
                                and isinstance(keyword.value, ast.Constant)
                                and keyword.value.value is True
                                for keyword in call.keywords
                            )
                            for call in calls
                        ),
                        "GatherFrame.detect must request profile search padding.",
                    )
                else:
                    self.assertTrue(
                        any(call_name(call.func) == "ui_center" for call in calls),
                        "GatherFrame.click_box must resolve screenshot-space center.",
                    )

    def test_legacy_652_height_policy_comparisons_are_removed(self):
        legacy = [
            node.lineno
            for node in ast.walk(self.tree)
            if isinstance(node, ast.Compare)
            and any(
                isinstance(child, ast.Constant)
                and child.value == 652
                for child in ast.walk(node)
            )
        ]
        self.assertEqual(
            legacy, [],
            f"Remaining baseline-height policy comparisons at lines {legacy}.",
        )

    def test_ratio_failure_has_explicit_exit_guard_at_every_callsite(self):
        helper_names = {apply_ratio.__name__}
        for node in ast.walk(self.tree):
            if (
                isinstance(node, ast.ImportFrom)
                and node.module
                and node.module.split(".")[-1] == "formation_ratio"
            ):
                for alias in node.names:
                    if alias.name == apply_ratio.__name__:
                        helper_names.add(alias.asname or alias.name)

        calls = [
            node for node in ast.walk(self.tree)
            if isinstance(node, ast.Call)
            and call_name(node.func) in helper_names
        ]
        self.assertTrue(
            calls,
            "Gather must call the shared Formation ratio helper. "
            "If a wrapper owns this call, verify that wrapper and its caller "
            "with a dedicated runtime integration test.",
        )

        guarded = guarded_call_ids(self.tree, calls)
        unguarded = [
            node.lineno for node in calls if id(node) not in guarded
        ]
        self.assertEqual(
            unguarded, [],
            "Ratio False must trigger an explicit return/raise before subsequent "
            f"dispatch. Unverified callsites: {unguarded}. "
            "Accepted forms include 'if not helper(...): return ...' and "
            "'ok = helper(...); if not ok: return ...'.",
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
