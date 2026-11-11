from __future__ import annotations

import base64
import hashlib
import json

import pytest
from cryptography.fernet import Fernet

from scripts.migrate_storage import (
    PAYLOAD_FORMAT,
    AuthenticationFailed,
    SchemaError,
    TamperError,
    _derive_transit_key,
    export_storage,
    import_storage,
)
from aoz_desktop.core.models import (
    AccountScriptOverride,
    Profile,
    ProfileScriptOverride,
    SavedScript,
    ScriptTaskItem,
    TaskConfigOverride,
)
from aoz_desktop.core.storage import EncryptedLocalStorage, derive_encryption_key


PASSPHRASE = "synthetic migration passphrase"
SECRET_PASSWORD = "synthetic-only-password-4831"
SECRET_SETTING = "synthetic-private-setting-2907"


def _make_source(tmp_path):
    source = EncryptedLocalStorage(
        tmp_path / "synthetic-source.enc",
        custom_key=derive_encryption_key("synthetic-machine-alpha"),
        auto_save=False,
    )
    profile = Profile(
        id="profile-1",
        name="Synthetic Farm",
        device_type="LDPLAYER",
        device_id="ldplayer:synthetic",
        resolution="540x960",
        dpi=240,
        default_script_id="script-1",
    )
    script = SavedScript(
        id="script-1",
        name="Synthetic Routine",
        schedule_mode="GATHER",
        schedule_config={"interval_minutes": 17},
        tasks=[
            ScriptTaskItem(
                task_key="synthetic_task",
                config={"cycles": 3, "label": "test-only"},
            )
        ],
    )
    source.save_profile(profile)
    source.save_script(script)
    source.create_account(
        profile_id=profile.id,
        account_name="Synthetic Account",
        username="synthetic-user@example.invalid",
        plain_password=SECRET_PASSWORD,
        account_id="account-1",
        server="TEST-7",
        coord_x="123",
        coord_y="456",
    )
    source.save_override(
        AccountScriptOverride(
            account_id="account-1",
            script_id="script-1",
            priority_index=2,
            task_overrides={
                "synthetic_task": TaskConfigOverride(config={"cycles": 9})
            },
        )
    )
    source.save_profile_override(
        ProfileScriptOverride(
            profile_id="profile-1", script_id="script-1", enabled=False
        )
    )
    source.save_raw_setting("private_test_value", SECRET_SETTING)
    source.save()
    return source


def _account_semantics(storage, account_id):
    account = storage.get_account(account_id)
    data = account.to_dict()
    data["encrypted_password"] = storage.get_account_password(account_id)
    return data


def _rewrite_encrypted_payload(bundle_path, passphrase, mutate):
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    salt = base64.b64decode(bundle["salt"])
    ciphertext = base64.b64decode(bundle["payload"])
    cipher = Fernet(_derive_transit_key(passphrase, salt))
    payload = json.loads(cipher.decrypt(ciphertext).decode("utf-8"))
    mutate(payload)
    new_ciphertext = cipher.encrypt(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    )
    bundle["payload"] = base64.b64encode(new_ciphertext).decode("ascii")
    bundle["checksum"] = hashlib.sha256(new_ciphertext).hexdigest()
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")


def test_roundtrip_reencrypts_all_storage_data_for_new_machine(tmp_path):
    source = _make_source(tmp_path)
    bundle_path = tmp_path / "synthetic-transit.json"
    export_storage(source, bundle_path, PASSPHRASE)

    target = EncryptedLocalStorage(
        tmp_path / "synthetic-target.enc",
        custom_key=derive_encryption_key("synthetic-machine-beta"),
        auto_save=False,
    )
    import_storage(bundle_path, target, PASSPHRASE)

    reloaded = EncryptedLocalStorage(
        target.storage_path,
        custom_key=derive_encryption_key("synthetic-machine-beta"),
        auto_save=False,
    )
    assert [item.to_dict() for item in reloaded.list_profiles()] == [
        item.to_dict() for item in source.list_profiles()
    ]
    assert [item.to_dict() for item in reloaded.list_scripts()] == [
        item.to_dict() for item in source.list_scripts()
    ]
    assert _account_semantics(reloaded, "account-1") == _account_semantics(
        source, "account-1"
    )
    assert [item.to_dict() for item in reloaded.list_overrides()] == [
        item.to_dict() for item in source.list_overrides()
    ]
    assert [item.to_dict() for item in reloaded.list_profile_overrides()] == [
        item.to_dict() for item in source.list_profile_overrides()
    ]
    assert reloaded.load_raw_setting("private_test_value") == SECRET_SETTING
    assert (
        reloaded.get_account("account-1").encrypted_password
        != source.get_account("account-1").encrypted_password
    )


def test_wrong_passphrase_raises_authentication_failed(tmp_path):
    source = _make_source(tmp_path)
    bundle_path = tmp_path / "synthetic-transit.json"
    export_storage(source, bundle_path, PASSPHRASE)
    target = EncryptedLocalStorage(
        tmp_path / "synthetic-target.enc",
        custom_key=derive_encryption_key("synthetic-machine-beta"),
        auto_save=False,
    )

    with pytest.raises(AuthenticationFailed, match="passphrase is incorrect"):
        import_storage(bundle_path, target, "wrong synthetic passphrase")


@pytest.mark.parametrize("tamper_kind", ["ciphertext", "checksum"])
def test_tampered_bundle_raises_tamper_error(tmp_path, tamper_kind):
    source = _make_source(tmp_path)
    bundle_path = tmp_path / "synthetic-transit.json"
    export_storage(source, bundle_path, PASSPHRASE)
    bundle = json.loads(bundle_path.read_text(encoding="utf-8"))
    if tamper_kind == "ciphertext":
        ciphertext = bytearray(base64.b64decode(bundle["payload"]))
        ciphertext[len(ciphertext) // 2] ^= 1
        bundle["payload"] = base64.b64encode(ciphertext).decode("ascii")
    else:
        bundle["checksum"] = "0" * 64
    bundle_path.write_text(json.dumps(bundle), encoding="utf-8")
    target = EncryptedLocalStorage(
        tmp_path / "synthetic-target.enc",
        custom_key=derive_encryption_key("synthetic-machine-beta"),
        auto_save=False,
    )

    with pytest.raises(TamperError, match="checksum"):
        import_storage(bundle_path, target, PASSPHRASE)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda payload: payload.update(version=999),
        lambda payload: payload.update(format=f"{PAYLOAD_FORMAT}_FUTURE"),
        lambda payload: payload["storage"].update(version=999),
    ],
)
def test_schema_version_or_format_mismatch_is_rejected(tmp_path, mutate):
    source = _make_source(tmp_path)
    bundle_path = tmp_path / "synthetic-transit.json"
    export_storage(source, bundle_path, PASSPHRASE)
    _rewrite_encrypted_payload(bundle_path, PASSPHRASE, mutate)
    target = EncryptedLocalStorage(
        tmp_path / "synthetic-target.enc",
        custom_key=derive_encryption_key("synthetic-machine-beta"),
        auto_save=False,
    )

    with pytest.raises(SchemaError, match="Unsupported"):
        import_storage(bundle_path, target, PASSPHRASE)


def test_atomic_rollback_preserves_original_state_on_save_failure(
    tmp_path, monkeypatch
):
    source = _make_source(tmp_path)
    bundle_path = tmp_path / "synthetic-transit.json"
    export_storage(source, bundle_path, PASSPHRASE)

    target = EncryptedLocalStorage(
        tmp_path / "synthetic-target.enc",
        custom_key=derive_encryption_key("synthetic-machine-beta"),
        auto_save=False,
    )
    target.save_profile(
        Profile(
            id="original-profile",
            name="Original Synthetic State",
            device_type="PHONE",
            device_id="synthetic-phone",
            resolution="1080x1920",
            dpi=420,
        )
    )
    target.save()
    original_bytes = target.storage_path.read_bytes()
    original_profiles = [item.to_dict() for item in target.list_profiles()]

    def destructive_failure():
        target.storage_path.write_bytes(b"synthetic failed write")
        raise OSError("synthetic write failure")

    monkeypatch.setattr(target, "save", destructive_failure)
    with pytest.raises(OSError, match="synthetic write failure"):
        import_storage(bundle_path, target, PASSPHRASE)

    assert target.storage_path.read_bytes() == original_bytes
    assert [item.to_dict() for item in target.list_profiles()] == original_profiles
    assert not target.storage_path.with_name(
        f"{target.storage_path.name}.migration.bak"
    ).exists()


def test_no_plaintext_secrets_in_bundle_logs_or_exceptions(tmp_path, caplog):
    source = _make_source(tmp_path)
    bundle_path = tmp_path / "synthetic-transit.json"
    export_storage(source, bundle_path, PASSPHRASE)
    bundle_bytes = bundle_path.read_bytes()
    assert SECRET_PASSWORD.encode() not in bundle_bytes
    assert SECRET_SETTING.encode() not in bundle_bytes

    target = EncryptedLocalStorage(
        tmp_path / "synthetic-target.enc",
        custom_key=derive_encryption_key("synthetic-machine-beta"),
        auto_save=False,
    )
    with pytest.raises(AuthenticationFailed) as caught:
        import_storage(bundle_path, target, "wrong synthetic passphrase")
    exposed_text = str(caught.value) + caplog.text
    assert SECRET_PASSWORD not in exposed_text
    assert SECRET_SETTING not in exposed_text
