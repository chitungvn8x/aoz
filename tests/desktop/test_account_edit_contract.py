"""
Contract Test Suite: Account Edit Functionality in Profile Management UI.

Verifies:
- ProfileBridge.updateFarmAccount with valid name, username, and new password.
- ProfileBridge.updateFarmAccount with empty password retaining old encrypted password.
- ProfileBridge.updateFarmAccount validation errors (empty name, non-existent account ID, empty username, empty ID).
- UI elements presence (Edit button in renderFarmAccountsTable, modal inputs in index.html, app.js methods).
- 'Tùy biến' (Override) button and modal presence preserved.
- Signal emission on update.
"""
import json
import os
import tempfile
import pytest
from unittest.mock import MagicMock

from aoz_desktop.core.storage import EncryptedLocalStorage
from aoz_desktop.services.profile_service import ProfileService
from aoz_desktop.bridge.aoz_bridge import ProfileBridge


@pytest.fixture
def storage():
    with tempfile.TemporaryDirectory() as tmpdir:
        storage_path = os.path.join(tmpdir, "account_edit_test.enc")
        store = EncryptedLocalStorage(storage_path, machine_id="test-machine-id")
        yield store


@pytest.fixture
def profile_service(storage):
    return ProfileService(storage)


@pytest.fixture
def profile_bridge(profile_service):
    return ProfileBridge(profile_service)


class TestAccountEditBridgeContract:
    """Tests covering ProfileBridge.updateFarmAccount programmatic contract."""

    def test_update_farm_account_success_with_new_password(self, profile_service, profile_bridge):
        prof = profile_service.create_profile("Test Profile", "LDPLAYER", "127.0.0.1:5555")
        acc = profile_service.add_farm_account(
            profile_id=prof.id,
            account_name="Old Farm",
            username="olduser@aoz.local",
            password_plain="InitialSecret123"
        )
        assert acc.id is not None
        initial_enc_pw = acc.encrypted_password

        signal_mock = MagicMock()
        profile_bridge.profilesChanged.connect(signal_mock)

        res_json = profile_bridge.updateFarmAccount(
            account_id=acc.id,
            account_name="New Farm Name",
            username="newuser@aoz.local",
            password_plain="NewSecret456"
        )
        res = json.loads(res_json)
        assert res["success"] is True
        assert "account" in res
        assert res["account"]["account_name"] == "New Farm Name"
        assert res["account"]["username"] == "newuser@aoz.local"
        assert signal_mock.call_count == 1

        updated_acc = profile_service.storage.get_account(acc.id)
        assert updated_acc is not None
        assert updated_acc.account_name == "New Farm Name"
        assert updated_acc.username == "newuser@aoz.local"
        assert updated_acc.encrypted_password != initial_enc_pw

        decrypted = profile_service.storage.decrypt_password(updated_acc.encrypted_password)
        assert decrypted == "NewSecret456"

    def test_update_farm_account_preserves_existing_password_when_blank(self, profile_service, profile_bridge):
        prof = profile_service.create_profile("Preserve Pass Profile", "LDPLAYER", "emulator-5554")
        acc = profile_service.add_farm_account(
            profile_id=prof.id,
            account_name="Farm Kept",
            username="kept@aoz.local",
            password_plain="OriginalSecret789"
        )
        initial_enc_pw = acc.encrypted_password

        # 1. Update with empty string password
        res_json = profile_bridge.updateFarmAccount(
            account_id=acc.id,
            account_name="Farm Name Changed",
            username="kept_v2@aoz.local",
            password_plain=""
        )
        res = json.loads(res_json)
        assert res["success"] is True

        updated_acc = profile_service.storage.get_account(acc.id)
        assert updated_acc.account_name == "Farm Name Changed"
        assert updated_acc.username == "kept_v2@aoz.local"
        assert updated_acc.encrypted_password == initial_enc_pw
        assert profile_service.storage.decrypt_password(updated_acc.encrypted_password) == "OriginalSecret789"

        # 2. Update with whitespace password
        res_json2 = profile_bridge.updateFarmAccount(
            account_id=acc.id,
            account_name="Farm Name Changed Again",
            username="kept_v3@aoz.local",
            password_plain="   \t  "
        )
        res2 = json.loads(res_json2)
        assert res2["success"] is True

        updated_acc2 = profile_service.storage.get_account(acc.id)
        assert updated_acc2.encrypted_password == initial_enc_pw
        assert profile_service.storage.decrypt_password(updated_acc2.encrypted_password) == "OriginalSecret789"

    def test_update_farm_account_validation_errors(self, profile_service, profile_bridge):
        prof = profile_service.create_profile("Validation Prof", "LDPLAYER", "emulator-5556")
        acc = profile_service.add_farm_account(prof.id, "Valid Name", "user@aoz.local", "pwd")

        res1 = json.loads(profile_bridge.updateFarmAccount("", "New Name", "user@aoz.local", ""))
        assert res1["success"] is False
        assert "error" in res1

        res2 = json.loads(profile_bridge.updateFarmAccount("non-existent-id-999", "New Name", "user@aoz.local", ""))
        assert res2["success"] is False
        assert "error" in res2

        res3 = json.loads(profile_bridge.updateFarmAccount(acc.id, "   ", "user@aoz.local", ""))
        assert res3["success"] is False
        assert "error" in res3

        res4 = json.loads(profile_bridge.updateFarmAccount(acc.id, "Valid Name", "   ", ""))
        assert res4["success"] is False
        assert "error" in res4


class TestAccountEditUIContract:
    """Tests verifying UI DOM templates and JavaScript bindings."""

    def test_index_html_contains_modal_edit_account_and_fields(self):
        html_path = os.path.join("aoz_desktop", "web", "index.html")
        with open(html_path, "r", encoding="utf-8") as f:
            html = f.read()

        assert 'id="modal-edit-account"' in html
        assert 'id="modal-edit-account-id"' in html
        assert 'id="modal-edit-account-name"' in html
        assert 'id="modal-edit-account-username"' in html
        assert 'id="modal-edit-pass-input"' in html
        assert 'AOZApp.submitEditAccount()' in html
        assert "closeModal('modal-edit-account')" in html
        assert 'id="modal-add-account"' in html
        assert 'id="modal-override"' in html

    def test_app_js_contains_edit_account_bindings_and_preserves_overrides(self):
        js_path = os.path.join("aoz_desktop", "web", "scripts", "app.js")
        with open(js_path, "r", encoding="utf-8") as f:
            js = f.read()

        assert "AOZApp.openEditAccountModal('${acc.id}')" in js
        assert "openEditAccountModal: function(accountId)" in js
        assert "submitEditAccount: function()" in js
        assert "this.bridges.profile_bridge.updateFarmAccount" in js
        assert "AOZApp.openAccountOverrideModal('${acc.id}')" in js
        assert "AOZApp.promptDeleteAccount('${acc.id}', '${acc.account_name}')" in js
        assert "window.openEditAccountModal =" in js
        assert "window.submitEditAccount =" in js
        assert "window.openAccountOverrideModal =" in js
        assert "this.refreshDashboard(false);" in js

    def test_profile_scripts_list_does_not_contain_run_now_button(self):
        js_path = os.path.join("aoz_desktop", "web", "scripts", "app.js")
        with open(js_path, "r", encoding="utf-8") as f:
            js = f.read()

        # Locate renderProfileDefaultScripts function
        start_idx = js.find("renderProfileDefaultScripts: function")
        assert start_idx != -1
        end_idx = js.find("initProfileScriptsDragDrop: function", start_idx)
        assert end_idx != -1
        func_body = js[start_idx:end_idx]

        assert "⚡ Chạy ngay" not in func_body
        assert "AOZApp.runScriptNow" not in func_body
        assert "AOZApp.toggleProfileScript" in func_body
        assert "AOZApp.openProfileScheduleModal" in func_body
        assert "AOZApp.removeScriptFromProfile" in func_body


class TestAccountCoordinatesAndDashboardSyncContract:
    """Verifies end-to-end saving, persistence, reload, and dashboard sync of server and coordinates."""

    def test_full_saving_persistence_reload_and_dashboard_sync(self, profile_service, profile_bridge):
        from aoz_desktop.bridge.aoz_bridge import build_dashboard_data

        prof = profile_service.create_profile("Coords Prof", "PHONE", "DEV_COORDS_001")
        acc = profile_service.add_farm_account(
            profile_id=prof.id,
            account_name="Initial Farm",
            username="farm@aoz.local",
            password_plain="SecretPass123",
            server="S-101",
            coord_x="111",
            coord_y="222",
        )
        assert acc.server == "S-101"
        assert acc.coord_x == "111"
        assert acc.coord_y == "222"

        # Update via bridge
        res_json = profile_bridge.updateFarmAccount(
            account_id=acc.id,
            account_name="Updated Farm",
            username="farm_upd@aoz.local",
            password_plain="",  # Blank password: must preserve SecretPass123
            server="S-202",
            coord_x="333",
            coord_y="444",
        )
        res = json.loads(res_json)
        assert res["success"] is True
        assert res["account"]["server"] == "S-202"
        assert res["account"]["coord_x"] == "333"
        assert res["account"]["coord_y"] == "444"

        # Verify storage reload
        reloaded = profile_service.storage.get_account(acc.id)
        assert reloaded is not None
        assert reloaded.account_name == "Updated Farm"
        assert reloaded.server == "S-202"
        assert reloaded.coord_x == "333"
        assert reloaded.coord_y == "444"
        assert profile_service.storage.decrypt_password(reloaded.encrypted_password) == "SecretPass123"

        # Verify Dashboard read-model synchronization
        dash = build_dashboard_data(profile_service)
        row = next(r for r in dash["rows"] if r["id"] == prof.id)
        assert row["account"] is not None
        assert row["account"]["server"] == "S-202"
        assert row["account"]["coord_x"] == "333"
        assert row["account"]["coord_y"] == "444"
        assert row["account"]["x"] == "333"
        assert row["account"]["y"] == "444"

