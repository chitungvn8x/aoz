"""
Adapter Android Shell Tests - Instance-safe ADB operations.

Tests that LDPlayerAdapter correctly resolves instance index via HWND
(top-level window handle from list2 parts[2]), executes android shell
commands through ldconsole, and exposes android_long_press, android_input_text,
android_keyevent.

All tests mock subprocess/ldconsole. No real ADB commands are sent.
"""

import sys
import os
import subprocess
import unittest
from contextlib import contextmanager
from unittest.mock import patch, MagicMock

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ldplayer_adapter import LDPlayerAdapter


def _make_adapter(hwnd=0x12345):
    """Create an adapter with mocked HWND."""
    adapter = LDPlayerAdapter()
    adapter._hwnd = hwnd
    return adapter


def _list2_stdout(*rows):
    """Build mock ldconsole list2 stdout from row tuples.

    list2 schema:
        index,title,top_hwnd,bind_hwnd,running,pid,vbox_pid,[width,height,dpi]
    """
    return "\n".join(",".join(str(v) for v in row) for row in rows)


def _subprocess_result(stdout="", stderr="", returncode=0):
    """Create a mock subprocess.CompletedProcess-like object."""
    m = MagicMock()
    m.stdout = stdout
    m.stderr = stderr
    m.returncode = returncode
    return m


@contextmanager
def _patch_adapter(hwnd=0x12345, list2_rows=None):
    """Context manager that patches subprocess.run and os.path.isfile for adapter tests.

    Yields (adapter, mock_run) where mock_run is the patched subprocess.run.
    """
    adapter = _make_adapter(hwnd=hwnd)
    adapter._ldconsole_path = "C:\\mock\\ldconsole.exe"

    if list2_rows is None:
        # Default: single instance where top_hwnd (parts[2]) matches adapter hwnd
        list2_rows = [(0, "Farm_1", hwnd, 22222, 1, 7456, 3500, 400, 652, 120)]

    list2_out = _list2_stdout(*list2_rows)

    mock_run = MagicMock()
    mock_run.return_value = _subprocess_result(stdout=list2_out)

    patched_run = patch("subprocess.run", mock_run)
    patched_isfile = patch("os.path.isfile", return_value=True)

    patched_isfile.start()
    patched_run.start()

    try:
        yield adapter, mock_run
    finally:
        patched_run.stop()
        patched_isfile.stop()


# ============================================================
# A. Resolve unique HWND — matches non-first row top HWND
# ============================================================

class TestAResolveUniqueHWND(unittest.TestCase):
    """Test A: list2 contains multiple instances, current HWND matches second row top HWND."""

    def test_matches_second_row(self):
        hwnd_target = 99999
        rows = [
            (0, "Farm_1", 11111, 22222, 1, 7456, 3500, 400, 652, 120),
            (1, "Farm_2", hwnd_target, 77777, 1, 7556, 3600, 400, 652, 120),
            (2, "Farm_3", 33333, 44444, 1, 7656, 3700, 400, 652, 120),
        ]

        with _patch_adapter(hwnd=hwnd_target, list2_rows=rows) as (adapter, mock_run):
            index = adapter._resolve_instance_index()
            self.assertEqual(index, 1)

            # Verify subprocess was called with list2
            args = mock_run.call_args[0][0]
            self.assertIn("list2", args)


# ============================================================
# B. No matching HWND — raises, no ADB command
# ============================================================

class TestBNoMatchingHWND(unittest.TestCase):
    """Test B: no matching top HWND raises, no ADB command executed."""

    def test_no_match_raises(self):
        rows = [
            (0, "Farm_1", 11111, 22222, 1, 7456, 3500, 400, 652, 120),
            (1, "Farm_2", 88888, 77777, 1, 7556, 3600, 400, 652, 120),
        ]

        with _patch_adapter(hwnd=99999, list2_rows=rows) as (adapter, mock_run):
            with self.assertRaises(RuntimeError) as ctx:
                adapter._resolve_instance_index()

            self.assertIn("No LDPlayer instance found", str(ctx.exception))

            # Verify no adb command was attempted
            for c in mock_run.call_args_list:
                args = c[0][0]
                self.assertNotIn("adb", args)


# ============================================================
# C. Duplicate top HWND across rows — raises
# ============================================================

class TestCMultipleMatchingRows(unittest.TestCase):
    """Test C: duplicate top HWND across rows raises."""

    def test_multiple_matches_raises(self):
        rows = [
            (0, "Farm_1", 99999, 22222, 1, 7456, 3500, 400, 652, 120),
            (1, "Farm_2", 99999, 77777, 1, 7556, 3600, 400, 652, 120),
        ]

        with _patch_adapter(hwnd=99999, list2_rows=rows) as (adapter, mock_run):
            with self.assertRaises(RuntimeError) as ctx:
                adapter._resolve_instance_index()

            self.assertIn("Multiple", str(ctx.exception))


# ============================================================
# D. No self._hwnd — raises
# ============================================================

class TestDAdapterNotConnected(unittest.TestCase):
    """Test D: adapter not connected / no HWND raises."""

    def test_no_hwnd_raises(self):
        adapter = LDPlayerAdapter()
        adapter._hwnd = None

        with self.assertRaises(RuntimeError) as ctx:
            adapter._resolve_instance_index()

        self.assertIn("not connected", str(ctx.exception))


# ============================================================
# E. list2 process failure / timeout — raises
# ============================================================

class TestEList2ProcessFailure(unittest.TestCase):
    """Test E: list2 process failure raises."""

    def test_nonzero_return_raises(self):
        with _patch_adapter() as (adapter, mock_run):
            mock_run.return_value = _subprocess_result(
                returncode=1, stderr="error msg"
            )

            with self.assertRaises(RuntimeError) as ctx:
                adapter._resolve_instance_index()

            self.assertIn("failed with return code 1", str(ctx.exception))

    def test_timeout_raises(self):
        with _patch_adapter() as (adapter, mock_run):
            mock_run.side_effect = subprocess.TimeoutExpired(
                cmd="ldconsole", timeout=10
            )

            with self.assertRaises(RuntimeError) as ctx:
                adapter._resolve_instance_index()

            self.assertIn("timed out", str(ctx.exception))


# ============================================================
# F. Malformed / unusable list2 — fail closed
# ============================================================

class TestFMalformedList2(unittest.TestCase):
    """Test F: malformed/unusable list2 fails closed."""

    def test_empty_output_raises(self):
        with _patch_adapter() as (adapter, mock_run):
            mock_run.return_value = _subprocess_result(stdout="")

            with self.assertRaises(RuntimeError) as ctx:
                adapter._resolve_instance_index()

            self.assertIn("empty output", str(ctx.exception))

    def test_too_few_columns_skipped(self):
        # Rows with only 2 columns (less than 3 required)
        rows_str = "0,Farm_1\n1,Farm_2"

        with _patch_adapter() as (adapter, mock_run):
            mock_run.return_value = _subprocess_result(stdout=rows_str)

            with self.assertRaises(RuntimeError) as ctx:
                adapter._resolve_instance_index()

            self.assertIn("No LDPlayer instance found", str(ctx.exception))


# ============================================================
# NEW: PID-as-HWND regression — parts[5] == self._hwnd but parts[2] != self._hwnd
# ============================================================

class TestPIDAsHWNDNoMatch(unittest.TestCase):
    """Regression: process PID equals self._hwnd but top HWND does not match."""

    def test_pid_equals_hwnd_no_match(self):
        """parts[5] (PID) == self._hwnd but parts[2] (top HWND) != self._hwnd."""
        hwnd_target = 7456
        rows = [
            (0, "Farm_1", 11111, 22222, 1, hwnd_target, 3500, 400, 652, 120),
        ]

        with _patch_adapter(hwnd=hwnd_target, list2_rows=rows) as (adapter, mock_run):
            with self.assertRaises(RuntimeError) as ctx:
                adapter._resolve_instance_index()

            self.assertIn("No LDPlayer instance found", str(ctx.exception))

    def test_pid_at_col5_matches_hwnd_no_match(self):
        """Specific regression: self._hwnd = 7456, parts[5] = 7456, parts[2] = 11111."""
        rows = [
            (0, "Farm_1", 11111, 22222, 1, 7456, 3500, 400, 652, 120),
        ]

        with _patch_adapter(hwnd=7456, list2_rows=rows) as (adapter, mock_run):
            with self.assertRaises(RuntimeError) as ctx:
                adapter._resolve_instance_index()

            self.assertIn("No LDPlayer instance found", str(ctx.exception))


# ============================================================
# NEW: Bind HWND regression — parts[3] == self._hwnd but parts[2] != self._hwnd
# ============================================================

class TestBindHWNDNoMatch(unittest.TestCase):
    """Regression: bind HWND equals self._hwnd but top HWND does not match."""

    def test_bind_hwnd_equals_hwnd_no_match(self):
        """parts[3] (bind HWND) == self._hwnd but parts[2] (top HWND) != self._hwnd."""
        hwnd_target = 22222
        rows = [
            (0, "Farm_1", 11111, hwnd_target, 1, 7456, 3500, 400, 652, 120),
        ]

        with _patch_adapter(hwnd=hwnd_target, list2_rows=rows) as (adapter, mock_run):
            with self.assertRaises(RuntimeError) as ctx:
                adapter._resolve_instance_index()

            self.assertIn("No LDPlayer instance found", str(ctx.exception))


# ============================================================
# G. _run_android_shell — exact instance targeting
# ============================================================

class TestGRunAndroidShellExactInstance(unittest.TestCase):
    """Test G: _run_android_shell uses resolved --index, not emulator-5554."""

    def test_args_contain_resolved_index(self):
        with _patch_adapter(hwnd=0x12345) as (adapter, mock_run):
            list2_out = mock_run.return_value
            adb_out = _subprocess_result(stdout="OK")
            mock_run.side_effect = [list2_out, adb_out]

            adapter._run_android_shell("input keyevent 66")

            calls = mock_run.call_args_list
            self.assertEqual(len(calls), 2)

            adb_call = calls[1][0][0]
            self.assertIn("--index", adb_call)
            idx_pos = adb_call.index("--index")
            self.assertEqual(adb_call[idx_pos + 1], "0")

            full_args_str = " ".join(adb_call)
            self.assertNotIn("emulator-5554", full_args_str)
            self.assertNotIn("emulator", full_args_str)

    def test_no_default_index_0(self):
        """Verify we don't fall back to index 0 when HWND matches index 2."""
        hwnd_target = 0xABCDE
        rows = [
            (0, "Farm_1", 11111, 22222, 1, 7456, 3500, 400, 652, 120),
            (1, "Farm_2", 33333, 44444, 1, 7556, 3600, 400, 652, 120),
            (2, "Farm_3", hwnd_target, 66666, 1, 7656, 3700, 400, 652, 120),
        ]

        with _patch_adapter(hwnd=hwnd_target, list2_rows=rows) as (adapter, mock_run):
            list2_out = mock_run.return_value
            adb_out = _subprocess_result(stdout="OK")
            mock_run.side_effect = [list2_out, adb_out]

            adapter._run_android_shell("input keyevent 66")

            calls = mock_run.call_args_list
            adb_call = calls[1][0][0]
            idx_pos = adb_call.index("--index")
            self.assertEqual(adb_call[idx_pos + 1], "2")


# ============================================================
# H. Subprocess safety
# ============================================================

class TestHSubprocessSafety(unittest.TestCase):
    """Test H: shell=False, finite timeout, non-zero raises."""

    def test_shell_false(self):
        with _patch_adapter() as (adapter, mock_run):
            list2_out = mock_run.return_value
            adb_out = _subprocess_result(stdout="OK")
            mock_run.side_effect = [list2_out, adb_out]

            adapter._run_android_shell("input keyevent 66")

            calls = mock_run.call_args_list
            kwargs = calls[1][1]
            self.assertFalse(kwargs.get("shell", True))

    def test_finite_timeout(self):
        with _patch_adapter() as (adapter, mock_run):
            list2_out = mock_run.return_value
            adb_out = _subprocess_result(stdout="OK")
            mock_run.side_effect = [list2_out, adb_out]

            adapter._run_android_shell("input keyevent 66")

            calls = mock_run.call_args_list
            kwargs = calls[1][1]
            self.assertIn("timeout", kwargs)
            self.assertGreater(kwargs["timeout"], 0)
            self.assertLessEqual(kwargs["timeout"], 60)

    def test_nonzero_returncode_raises(self):
        with _patch_adapter() as (adapter, mock_run):
            list2_out = mock_run.return_value
            adb_fail = _subprocess_result(returncode=1, stderr="device not found")
            mock_run.side_effect = [list2_out, adb_fail]

            with self.assertRaises(RuntimeError) as ctx:
                adapter._run_android_shell("input keyevent 66")

            self.assertIn("failed", str(ctx.exception).lower())


# ============================================================
# I. android_long_press
# ============================================================

class TestILongPress(unittest.TestCase):
    """Test I: android_long_press generates correct Android command."""

    def test_long_press_command(self):
        with _patch_adapter() as (adapter, mock_run):
            list2_out = mock_run.return_value
            adb_out = _subprocess_result(stdout="OK")
            mock_run.side_effect = [list2_out, adb_out]

            adapter.android_long_press(20, 618, 1800)

            calls = mock_run.call_args_list
            adb_call = calls[1][0][0]
            cmd_pos = adb_call.index("--command")
            command = adb_call[cmd_pos + 1]
            self.assertEqual(command, "shell input swipe 20 618 20 618 1800")

    def test_invalid_duration_raises(self):
        adapter = _make_adapter(hwnd=0x12345)
        with self.assertRaises(ValueError):
            adapter.android_long_press(20, 618, 0)
        with self.assertRaises(ValueError):
            adapter.android_long_press(20, 618, -100)

    def test_numpy_coords_normalized(self):
        """Verify numpy int coords are normalized to native int."""
        with _patch_adapter() as (adapter, mock_run):
            list2_out = mock_run.return_value
            adb_out = _subprocess_result(stdout="OK")
            mock_run.side_effect = [list2_out, adb_out]

            adapter.android_long_press(np.int64(20), np.int64(618), np.int64(1800))

            calls = mock_run.call_args_list
            adb_call = calls[1][0][0]
            cmd_pos = adb_call.index("--command")
            command = adb_call[cmd_pos + 1]
            self.assertEqual(command, "shell input swipe 20 618 20 618 1800")


# ============================================================
# J. android_input_text
# ============================================================

class TestJInputText(unittest.TestCase):
    """Test J: android_input_text handles numeric level input correctly."""

    def test_numeric_level(self):
        for text in ["8", "18", "35"]:
            with _patch_adapter() as (adapter, mock_run):
                list2_out = mock_run.return_value
                adb_out = _subprocess_result(stdout="OK")
                mock_run.side_effect = [list2_out, adb_out]

                adapter.android_input_text(text)

                calls = mock_run.call_args_list
                adb_call = calls[1][0][0]
                cmd_pos = adb_call.index("--command")
                command = adb_call[cmd_pos + 1]
                self.assertEqual(command, f"shell input text {text}")

    def test_empty_text_raises(self):
        adapter = _make_adapter(hwnd=0x12345)
        with self.assertRaises(ValueError):
            adapter.android_input_text("")

    def test_unsafe_chars_raises(self):
        adapter = _make_adapter(hwnd=0x12345)
        with self.assertRaises(ValueError):
            adapter.android_input_text("hello; rm -rf /")
        with self.assertRaises(ValueError):
            adapter.android_input_text("test$(whoami)")


# ============================================================
# K. android_keyevent
# ============================================================

class TestKKeyevent(unittest.TestCase):
    """Test K: android_keyevent produces correct command."""

    def test_keyevent_enter(self):
        with _patch_adapter() as (adapter, mock_run):
            list2_out = mock_run.return_value
            adb_out = _subprocess_result(stdout="OK")
            mock_run.side_effect = [list2_out, adb_out]

            adapter.android_keyevent(66)

            calls = mock_run.call_args_list
            adb_call = calls[1][0][0]
            cmd_pos = adb_call.index("--command")
            command = adb_call[cmd_pos + 1]
            self.assertEqual(command, "shell input keyevent 66")

    def test_keyevent_string_input(self):
        with _patch_adapter() as (adapter, mock_run):
            list2_out = mock_run.return_value
            adb_out = _subprocess_result(stdout="OK")
            mock_run.side_effect = [list2_out, adb_out]

            adapter.android_keyevent("66")

            calls = mock_run.call_args_list
            adb_call = calls[1][0][0]
            cmd_pos = adb_call.index("--command")
            command = adb_call[cmd_pos + 1]
            self.assertEqual(command, "shell input keyevent 66")


# ============================================================
# L. Native int normalization
# ============================================================

class TestLNativeIntNormalization(unittest.TestCase):
    """Test L: numpy integer values do not cause ctypes/subprocess problems."""

    def test_hwnd_as_numpy_int(self):
        """If HWND is stored as numpy int, resolution still works."""
        rows = [
            (0, "Farm_1", 74565, 22222, 1, 7456, 3500, 400, 652, 120),
        ]

        with _patch_adapter(hwnd=np.int64(0x12345), list2_rows=rows) as (adapter, mock_run):
            index = adapter._resolve_instance_index()
            self.assertEqual(index, 0)
            self.assertIsInstance(index, int)

    def test_index_returned_as_native_int(self):
        with _patch_adapter(hwnd=0x12345) as (adapter, mock_run):
            index = adapter._resolve_instance_index()
            self.assertIsInstance(index, int)
            self.assertEqual(type(index), int)


# ============================================================
# M. ldconsole path resolution
# ============================================================

class TestMResolveLdconsolePath(unittest.TestCase):
    """Test M: portable ldconsole resolution without machine-specific paths."""

    def test_env_var_wins(self):
        """LDPLAYER_CONSOLE env var is used when valid."""
        adapter = LDPlayerAdapter()
        with patch.dict(os.environ, {"LDPLAYER_CONSOLE": "C:\\custom\\ldconsole.exe"}):
            with patch("os.path.isfile", return_value=True):
                result = adapter._resolve_ldconsole_path()
                self.assertEqual(result, "C:\\custom\\ldconsole.exe")

    def test_env_var_invalid_not_used(self):
        """Invalid env var path is skipped, not treated as valid."""
        adapter = LDPlayerAdapter()
        with patch.dict(os.environ, {"LDPLAYER_CONSOLE": "C:\\nonexistent\\ldconsole.exe"}):
            with patch("os.path.isfile", return_value=False):
                with self.assertRaises(FileNotFoundError):
                    adapter._resolve_ldconsole_path()

    def test_shutil_which_fallback(self):
        """shutil.which is used when no env var or local file."""
        adapter = LDPlayerAdapter()
        with patch.dict(os.environ, {}, clear=True):
            with patch("os.path.isfile", return_value=False):
                with patch("shutil.which", return_value="C:\\path\\ldconsole.exe"):
                    result = adapter._resolve_ldconsole_path()
                    self.assertEqual(result, "C:\\path\\ldconsole.exe")

    def test_nothing_available_raises(self):
        """Nothing found => FileNotFoundError."""
        adapter = LDPlayerAdapter()
        with patch.dict(os.environ, {}, clear=True):
            with patch("os.path.isfile", return_value=False):
                with patch("shutil.which", return_value=None):
                    with self.assertRaises(FileNotFoundError):
                        adapter._resolve_ldconsole_path()

    def test_no_machine_specific_paths_in_source(self):
        """Production code contains no D:\\LDPlayer or C:\\LDPlayer absolute paths."""
        adapter_src = os.path.join(
            os.path.dirname(os.path.abspath(__file__)), "ldplayer_adapter.py"
        )
        with open(adapter_src, "r") as f:
            source = f.read()

        self.assertNotIn("D:\\LDPlayer", source)
        self.assertNotIn("C:\\LDPlayer", source)
        self.assertNotIn("D:/LDPlayer", source)
        self.assertNotIn("C:/LDPlayer", source)
        self.assertNotIn(r"D:\LDPlayer", source)
        self.assertNotIn(r"C:\LDPlayer", source)


if __name__ == "__main__":
    unittest.main()
