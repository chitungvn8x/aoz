# -*- coding: utf-8 -*-
"""
Tests for LDPlayer capture backend: ADB primary capture with GDI fallback.
Covers requirements TEST A through TEST G.
"""
import subprocess
import numpy as np
import cv2
import pytest
from unittest.mock import patch, MagicMock

from ldplayer_adapter import LDPlayerAdapter


def create_dummy_png(color=(100, 150, 200), width=400, height=652):
    """Create in-memory PNG bytes."""
    img = np.zeros((height, width, 3), dtype=np.uint8)
    img[:, :] = color
    _, png_bytes = cv2.imencode(".png", img)
    return png_bytes.tobytes()


def test_A_target_serial_binding():
    """TEST A: capture uses correct target serial."""
    adapter = LDPlayerAdapter(serial="emulator-5554")
    assert adapter._resolve_serial() == "emulator-5554"

    png_bytes = create_dummy_png()
    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout=png_bytes, stderr=b"")
        with patch.object(adapter, "_resolve_adb_path", return_value=r"D:\LDPlayer\adb.exe"):
            img = adapter.capture_game_area()
            assert img is not None
            mock_run.assert_called_once()
            cmd_called = mock_run.call_args[0][0]
            assert cmd_called[0] == r"D:\LDPlayer\adb.exe"
            assert cmd_called[1] == "-s"
            assert cmd_called[2] == "emulator-5554"
            assert cmd_called[3:] == ["exec-out", "screencap", "-p"]


def test_B_adb_screencap_bytes_decode_contract():
    """TEST B: ADB screencap bytes decode into valid BGR numpy array contract."""
    adapter = LDPlayerAdapter(serial="emulator-5554")
    expected_color = (25, 50, 75)
    png_bytes = create_dummy_png(color=expected_color, width=400, height=652)

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout=png_bytes, stderr=b"")
        with patch.object(adapter, "_resolve_adb_path", return_value=r"adb.exe"):
            img = adapter.capture_game_area()
            assert isinstance(img, np.ndarray)
            assert img.dtype == np.uint8
            assert img.shape == (652, 400, 3)
            # Verify BGR channel matches
            assert np.all(img[0, 0] == expected_color)


def test_C_frame_freshness_no_frozen_cache():
    """TEST C: Consecutive captures return new frames without frozen caching."""
    adapter = LDPlayerAdapter(serial="emulator-5554")
    png1 = create_dummy_png(color=(10, 10, 10))
    png2 = create_dummy_png(color=(200, 200, 200))

    with patch("subprocess.run") as mock_run:
        mock_run.side_effect = [
            MagicMock(returncode=0, stdout=png1, stderr=b""),
            MagicMock(returncode=0, stdout=png2, stderr=b""),
        ]
        with patch.object(adapter, "_resolve_adb_path", return_value=r"adb.exe"):
            frame1 = adapter.capture_game_area()
            frame2 = adapter.capture_game_area()
            assert not np.array_equal(frame1, frame2)
            assert np.all(frame1[0, 0] == (10, 10, 10))
            assert np.all(frame2[0, 0] == (200, 200, 200))


def test_D_capture_error_timeout_safety():
    """TEST D: Subprocess timeout or failure handled safely without infinite hang."""
    adapter = LDPlayerAdapter(serial="emulator-5554")

    with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="adb", timeout=5.0)):
        with patch.object(adapter, "_resolve_adb_path", return_value=r"adb.exe"):
            # When ADB times out, falls back safely to GDI
            with patch.object(adapter, "_capture_printwindow_gdi", return_value=np.zeros((652, 400, 3), dtype=np.uint8)) as mock_gdi:
                img = adapter.capture_game_area()
                assert img is not None
                mock_gdi.assert_called_once()


def test_E_no_stale_cache_reuse_on_failure():
    """TEST E: Adapter does not silently return a stale previous frame when capture fails."""
    adapter = LDPlayerAdapter(serial="emulator-5554")
    png1 = create_dummy_png(color=(50, 50, 50))

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout=png1, stderr=b"")
        with patch.object(adapter, "_resolve_adb_path", return_value=r"adb.exe"):
            frame1 = adapter.capture_game_area()
            assert frame1 is not None

        # Next call: ADB fails AND GDI fails -> must raise or fail, not reuse frame1
        mock_run.side_effect = RuntimeError("ADB crashed")
        with patch.object(adapter, "_capture_printwindow_gdi", side_effect=RuntimeError("GDI failed")):
            with pytest.raises(RuntimeError):
                adapter.capture_game_area()


def test_F_printwindow_fallback_semantics():
    """TEST F: GDI PrintWindow fallback only triggers when ADB is unavailable."""
    adapter = LDPlayerAdapter(serial=None)
    # When serial cannot be resolved (e.g. ADB offline before boot)
    with patch.object(adapter, "_resolve_serial", return_value=None):
        with patch.object(adapter, "_capture_printwindow_gdi", return_value=np.ones((652, 400, 3), dtype=np.uint8)) as mock_gdi:
            img = adapter.capture_game_area()
            assert img is not None
            mock_gdi.assert_called_once()


def test_G_vision_consumer_contract_compatibility():
    """TEST G: All capture alias methods return identical format for Vision consumers."""
    adapter = LDPlayerAdapter(serial="emulator-5554")
    png = create_dummy_png(color=(30, 60, 90), width=400, height=652)

    with patch("subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0, stdout=png, stderr=b"")
        with patch.object(adapter, "_resolve_adb_path", return_value=r"adb.exe"):
            f1 = adapter.capture_game_area()
            f2 = adapter.capture_screenshot()
            f3 = adapter.screencap()

            assert np.array_equal(f1, f2)
            assert np.array_equal(f1, f3)
            assert f1.shape == (652, 400, 3)
