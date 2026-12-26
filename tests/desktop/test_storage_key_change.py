"""Farm PC 2026-12-26: after a restart the network card number differed and the data could not be opened."""
import uuid

import pytest
from cryptography.fernet import InvalidToken

from aoz_desktop.core import machine_key, storage as st
from aoz_desktop.core.storage import EncryptedLocalStorage, StorageKeyError

OLD, NEW = 0x0A1B2C3D4E5F, 0x112233445566


@pytest.fixture
def pc(tmp_path, monkeypatch):
    """A file saved by the old version with card OLD; the PC now reports card NEW."""
    ident = lambda node: f"GUID-1:{node}:FARM:AMD64"
    path = tmp_path / "desktop_storage.enc"
    old = EncryptedLocalStorage(path, machine_id=ident(OLD))
    old.create_account("p1", "Hermes", "user", "secret", account_id="a1")
    old.save_raw_setting("x", 1)
    now = {"node": NEW, "guid": "GUID-1"}
    monkeypatch.setattr(st, "get_hardware_machine_id",
                        lambda: ident(now["node"]).replace("GUID-1", now["guid"]))
    monkeypatch.setattr(machine_key, "possible_old_nodes", lambda: [NEW, 5, OLD])
    return path, now, monkeypatch


def check(storage):
    assert storage.get_account_password("a1") == "secret" and storage.load_raw_setting("x") == 1


def test_old_card_is_found_and_the_key_no_longer_depends_on_it(pc):
    path, now, monkeypatch = pc
    before = path.read_bytes()
    check(EncryptedLocalStorage(path))
    assert path.with_name(path.name + ".bak_old_key").read_bytes() == before
    now["node"] = 777                        # the card changes again
    monkeypatch.setattr(machine_key, "possible_old_nodes", lambda: pytest.fail("not needed any more"))
    check(EncryptedLocalStorage(path))


def test_unchanged_card_is_moved_to_the_new_key_too(pc):
    path, now, monkeypatch = pc
    now["node"] = OLD
    monkeypatch.setattr(machine_key, "possible_old_nodes", lambda: pytest.fail("not needed"))
    check(EncryptedLocalStorage(path))
    now["node"] = NEW
    check(EncryptedLocalStorage(path))


@pytest.mark.parametrize("why", ["card not found", "other pc"])
def test_a_file_that_cannot_be_opened_is_left_alone(pc, why):
    path, now, monkeypatch = pc
    if why == "other pc":
        now["guid"] = "GUID-2"
    else:
        monkeypatch.setattr(machine_key, "possible_old_nodes", lambda: [NEW])
    before = path.read_bytes()
    with pytest.raises(StorageKeyError) as error:
        EncryptedLocalStorage(path)
    assert str(path) in str(error.value) and isinstance(error.value, InvalidToken)
    assert path.read_bytes() == before and len(list(path.parent.iterdir())) == 1


def test_without_auto_save_nothing_is_written(pc):
    path, _now, _m = pc
    before = path.read_bytes()
    check(EncryptedLocalStorage(path, auto_save=False))
    assert path.read_bytes() == before and len(list(path.parent.iterdir())) == 1


def test_node_inside_a_shortcut():
    guid = uuid.UUID(fields=(1, 2, 0x11EE, 0x80, 1, OLD)).bytes_le
    block = b"\x60\0\0\0\x03\0\0\xa0" + b"\x58\0\0\0" + bytes(4) + b"farm".ljust(16, b"\0") + (bytes(16) + guid) * 2
    assert list(machine_key.nodes_in_shortcut(b"junk" + block + b"tail")) == [OLD, OLD]
    assert list(machine_key.nodes_in_shortcut(block[:60])) == []


def test_nodes_of_this_pc_start_with_the_current_one():
    nodes = machine_key.possible_old_nodes()
    assert nodes[0] == uuid.getnode() and len(nodes) == len(set(nodes)) <= machine_key.MAX_NODES
