"""
Adapter Coordinate Normalization Tests - Verify numpy int handling.

Tests that the LDPlayer adapter correctly handles numpy integer types
in click(), scroll(), and swipe() methods without ctypes conversion errors.
"""

import sys
import os
import unittest
from unittest.mock import patch, MagicMock, PropertyMock

import numpy as np

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ldplayer_adapter import LDPlayerAdapter


class TestCoordinateNormalization(unittest.TestCase):
    """Test that adapter accepts numpy integer coordinates."""

    def setUp(self):
        """Create adapter with mocked Win32 handles."""
        self.adapter = LDPlayerAdapter()
        self.adapter._hwnd = 12345  # Mock window handle
        self.adapter._render_offset_x = 2
        self.adapter._render_offset_y = 34

    def _mock_get_window_rect(self):
        """Helper to mock GetWindowRect to return fixed values."""
        mock_rect = MagicMock()
        mock_rect.left = 100
        mock_rect.top = 200
        mock_rect.right = 500
        mock_rect.bottom = 900
        return mock_rect

    def test_click_with_python_int(self):
        """click() accepts normal Python int coordinates without crash."""
        mock_rect = self._mock_get_window_rect()

        with patch('ctypes.windll.user32.GetWindowRect', return_value=mock_rect):
            with patch('ctypes.windll.user32.SetCursorPos') as mock_set_cursor:
                with patch('ctypes.windll.user32.mouse_event'):
                    self.adapter.click(329, 525)

                    # Should not crash - that's the main assertion
                    self.assertTrue(mock_set_cursor.called)
                    # Coordinates should be native Python int
                    args = mock_set_cursor.call_args[0]
                    self.assertIsInstance(args[0], int)
                    self.assertIsInstance(args[1], int)

    def test_click_with_numpy_int64(self):
        """click() accepts numpy.int64 coordinates without ctypes error."""
        mock_rect = self._mock_get_window_rect()

        with patch('ctypes.windll.user32.GetWindowRect', return_value=mock_rect):
            with patch('ctypes.windll.user32.SetCursorPos') as mock_set_cursor:
                with patch('ctypes.windll.user32.mouse_event'):
                    # This would crash before the fix with:
                    # TypeError: Don't know how to convert parameter 1
                    self.adapter.click(np.int64(329), np.int64(525))

                    self.assertTrue(mock_set_cursor.called)
                    args = mock_set_cursor.call_args[0]
                    self.assertIsInstance(args[0], int)
                    self.assertIsInstance(args[1], int)

    def test_click_with_numpy_int32(self):
        """click() accepts numpy.int32 coordinates without ctypes error."""
        mock_rect = self._mock_get_window_rect()

        with patch('ctypes.windll.user32.GetWindowRect', return_value=mock_rect):
            with patch('ctypes.windll.user32.SetCursorPos') as mock_set_cursor:
                with patch('ctypes.windll.user32.mouse_event'):
                    self.adapter.click(np.int32(329), np.int32(525))

                    self.assertTrue(mock_set_cursor.called)
                    args = mock_set_cursor.call_args[0]
                    self.assertIsInstance(args[0], int)
                    self.assertIsInstance(args[1], int)

    def test_game_to_screen_returns_native_int(self):
        """game_to_screen() always returns native Python int."""
        mock_rect = self._mock_get_window_rect()

        with patch('ctypes.windll.user32.GetWindowRect', return_value=mock_rect):
            sx, sy = self.adapter.game_to_screen(np.int64(329), np.int64(525))
            self.assertIsInstance(sx, int)
            self.assertIsInstance(sy, int)

    def test_swipe_with_numpy_int64(self):
        """swipe() accepts numpy.int64 start/end coordinates."""
        mock_rect = self._mock_get_window_rect()

        with patch('ctypes.windll.user32.GetWindowRect', return_value=mock_rect):
            with patch('ctypes.windll.user32.SetCursorPos') as mock_set_cursor:
                with patch('ctypes.windll.user32.mouse_event'):
                    with patch('time.sleep'):
                        self.adapter.swipe(
                            np.int64(340), np.int64(528),
                            np.int64(60), np.int64(528),
                            duration_ms=100
                        )

                        # First SetCursorPos call should receive native int
                        self.assertTrue(mock_set_cursor.called)
                        first_call = mock_set_cursor.call_args_list[0][0]
                        self.assertIsInstance(first_call[0], int)
                        self.assertIsInstance(first_call[1], int)

    def test_scroll_with_numpy_int64(self):
        """scroll() accepts numpy.int64 coordinates."""
        mock_rect = self._mock_get_window_rect()

        with patch('ctypes.windll.user32.GetWindowRect', return_value=mock_rect):
            with patch('ctypes.windll.user32.SetCursorPos') as mock_set_cursor:
                with patch('ctypes.windll.user32.mouse_event'):
                    self.adapter.scroll(np.int64(200), np.int64(300), 120)

                    self.assertTrue(mock_set_cursor.called)
                    args = mock_set_cursor.call_args[0]
                    self.assertIsInstance(args[0], int)
                    self.assertIsInstance(args[1], int)

    def test_click_mixed_types(self):
        """click() accepts mixed int/numpy types."""
        mock_rect = self._mock_get_window_rect()

        with patch('ctypes.windll.user32.GetWindowRect', return_value=mock_rect):
            with patch('ctypes.windll.user32.SetCursorPos') as mock_set_cursor:
                with patch('ctypes.windll.user32.mouse_event'):
                    # Mixed: Python int x, numpy int64 y
                    self.adapter.click(329, np.int64(525))

                    self.assertTrue(mock_set_cursor.called)
                    args = mock_set_cursor.call_args[0]
                    self.assertIsInstance(args[0], int)
                    self.assertIsInstance(args[1], int)

    def test_swipe_intermediate_coordinates_are_native_int(self):
        """Swipe intermediate cursor positions are native Python ints."""
        mock_rect = self._mock_get_window_rect()

        with patch('ctypes.windll.user32.GetWindowRect', return_value=mock_rect):
            with patch('ctypes.windll.user32.SetCursorPos') as mock_set_cursor:
                with patch('ctypes.windll.user32.mouse_event'):
                    with patch('time.sleep'):
                        self.adapter.swipe(
                            np.int64(0), np.int64(0),
                            np.int64(100), np.int64(0),
                            duration_ms=100
                        )

                        # Check all SetCursorPos calls receive native int
                        for call in mock_set_cursor.call_args_list:
                            args = call[0]
                            self.assertIsInstance(args[0], int,
                                f"SetCursorPos x={args[0]} is not native int")
                            self.assertIsInstance(args[1], int,
                                f"SetCursorPos y={args[1]} is not native int")


if __name__ == '__main__':
    unittest.main()
