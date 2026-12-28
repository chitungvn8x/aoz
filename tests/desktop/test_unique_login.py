"""One login may be used by one account only; duplicates saved earlier keep working."""
import pytest

from aoz_desktop.core.models import FarmAccount
from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService


@pytest.fixture
def service(tmp_path):
    svc = ProfileService(EncryptedLocalStorage(str(tmp_path / "s.enc"), machine_id="test"))
    svc.p1 = svc.create_profile("P1", "PHONE", "serial-1").id
    svc.p2 = svc.create_profile("P2", "PHONE", "serial-2").id
    return svc


def test_second_account_with_the_same_login_is_refused_on_every_phone(service):
    service.add_farm_account(service.p1, "A", "tester22", "x")
    for profile, login, server in ((service.p1, "tester22", None), (service.p2, " tester22 ", "S-9")):
        with pytest.raises(ValueError) as err:
            service.add_farm_account(profile, "B", login, "y", server=server)
        assert "đăng nhập" in str(err.value) and "tester22" not in str(err.value)
    assert len(service.storage.list_accounts()) == 1


def test_case_counts_for_names_but_not_for_mail_addresses(service):
    service.add_farm_account(service.p1, "A", "tester", "x")
    service.add_farm_account(service.p1, "B", "Tester", "x")
    service.add_farm_account(service.p1, "C", "a@mail.com", "x")
    with pytest.raises(ValueError):
        service.add_farm_account(service.p1, "D", "A@Mail.com", "x")


def test_edit_to_a_used_login_is_refused_and_changes_nothing(service):
    service.add_farm_account(service.p1, "A", "one", "x")
    b = service.add_farm_account(service.p1, "B", "two", "x")
    with pytest.raises(ValueError):
        service.update_farm_account(b.id, account_name="New", username="one")
    saved = service.storage.get_account(b.id)
    assert (saved.account_name, saved.username) == ("B", "two")
    assert service.update_farm_account(b.id, username="three").username == "three"


def test_old_duplicates_load_and_can_be_edited(service, tmp_path):
    for i in ("1", "2"):
        service.storage.save_account(FarmAccount(id=i, profile_id=service.p1, account_name=i, username="same",
                                                 encrypted_password=service.storage.encrypt_password("x")))
    again = ProfileService(EncryptedLocalStorage(str(tmp_path / "s.enc"), machine_id="test"))
    assert len(again.storage.list_accounts()) == 2
    assert again.update_farm_account("1", account_name="N", username="same", server="S-1").account_name == "N"
    assert again.update_farm_account("2", username="own").username == "own"
