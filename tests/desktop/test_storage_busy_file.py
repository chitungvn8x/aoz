"""Saving while another program holds the data file for a moment."""
import os
from unittest.mock import patch

import pytest

from aoz_desktop.core import storage as st


def failing(times):
    real, calls = os.replace, []

    def replace(src, dst):
        calls.append(src)
        if len(calls) <= times:
            raise PermissionError(5, "Access is denied")
        return real(src, dst)
    return replace, calls


def test_a_short_lock_is_waited_out(tmp_path):
    store = st.EncryptedLocalStorage(tmp_path / "a.enc")
    replace, calls = failing(4)
    with patch.object(st.os, "replace", replace), patch.object(st.time, "sleep"):
        store.save()
    assert len(calls) == 5 and [p.name for p in tmp_path.iterdir() if p.suffix != ".enc" and p.name.startswith("tmp")] == []
    st.EncryptedLocalStorage(tmp_path / "a.enc")


def test_a_lasting_lock_is_still_an_error(tmp_path):
    store = st.EncryptedLocalStorage(tmp_path / "a.enc")
    replace, _ = failing(1000)
    with patch.object(st.os, "replace", replace), patch.object(st.time, "sleep"), pytest.raises(PermissionError):
        store.save()
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("tmp")]
