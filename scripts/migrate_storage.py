"""Securely migrate AOZ encrypted local storage between machines.

The transit bundle contains only a salt, authenticated Fernet ciphertext, and a
checksum of that ciphertext. Decrypted storage data exists in memory only.
"""

from __future__ import annotations

import argparse
import base64
import copy
import getpass
import hashlib
import hmac
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import types
from pathlib import Path
from typing import Any, Mapping, Sequence

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

try:
    from aoz_desktop.core.models import (
        AccountScriptOverride,
        Device,
        FarmAccount,
        Profile,
        ProfileScriptOverride,
        SavedScript,
    )
    from aoz_desktop.core.storage import EncryptedLocalStorage
except ModuleNotFoundError as exc:
    # Some development worktrees contain the storage slice without the optional
    # task-registry slice imported by aoz_desktop.core.__init__. Load only the
    # two concrete storage modules in that case; complete installations use the
    # ordinary package imports above.
    if exc.name != "aoz_desktop.core.task_registry":
        raise
    core_path = Path(__file__).resolve().parents[1] / "aoz_desktop" / "core"
    core_package = types.ModuleType("aoz_desktop.core")
    core_package.__path__ = [str(core_path)]
    sys.modules["aoz_desktop.core"] = core_package

    def _load_core_module(module_name: str, filename: str):
        existing = sys.modules.get(module_name)
        if existing is not None:
            return existing
        spec = importlib.util.spec_from_file_location(module_name, core_path / filename)
        if spec is None or spec.loader is None:
            raise ImportError(f"Unable to load required module {module_name}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        return module

    _models = _load_core_module("aoz_desktop.core.models", "models.py")
    _storage = _load_core_module("aoz_desktop.core.storage", "storage.py")
    AccountScriptOverride = _models.AccountScriptOverride
    Device = _models.Device
    FarmAccount = _models.FarmAccount
    Profile = _models.Profile
    ProfileScriptOverride = _models.ProfileScriptOverride
    SavedScript = _models.SavedScript
    EncryptedLocalStorage = _storage.EncryptedLocalStorage


BUNDLE_FORMAT = "AOZ_TRANSIT_BUNDLE_V1"
PAYLOAD_FORMAT = "AOZ_STORAGE_PAYLOAD"
PAYLOAD_VERSION = 1
PBKDF2_ITERATIONS = 100_000
SALT_LENGTH = 16


class MigrationError(Exception):
    """Base class for safe, non-sensitive migration errors."""


class AuthenticationFailed(MigrationError):
    """Raised when a transit bundle cannot be authenticated/decrypted."""


class TamperError(MigrationError):
    """Raised when the bundle checksum or encoding has been altered."""


class SchemaError(MigrationError):
    """Raised when a bundle or decrypted payload has an unsupported schema."""


def _derive_transit_key(passphrase: str, salt: bytes) -> bytes:
    if not isinstance(passphrase, str) or not passphrase:
        raise ValueError("A non-empty migration passphrase is required")
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=PBKDF2_ITERATIONS,
    )
    return base64.urlsafe_b64encode(kdf.derive(passphrase.encode("utf-8")))


def _storage_payload(storage: EncryptedLocalStorage) -> dict[str, Any]:
    accounts: dict[str, dict[str, Any]] = {}
    for account_id, account in storage._accounts.items():
        account_data = account.to_dict()
        encrypted_password = account_data.pop("encrypted_password")
        account_data["password"] = storage.decrypt_password(encrypted_password)
        accounts[account_id] = account_data

    return {
        "format": PAYLOAD_FORMAT,
        "version": PAYLOAD_VERSION,
        "storage": {
            "version": 1,
            "devices": {
                key: value.to_dict() for key, value in storage._devices.items()
            },
            "profiles": {
                key: value.to_dict() for key, value in storage._profiles.items()
            },
            "accounts": accounts,
            "scripts": {
                key: value.to_dict() for key, value in storage._scripts.items()
            },
            "overrides": {
                key: value.to_dict() for key, value in storage._overrides.items()
            },
            "profile_overrides": {
                key: value.to_dict()
                for key, value in storage._profile_overrides.items()
            },
            "settings": copy.deepcopy(storage._settings),
        },
    }


def _atomic_write(path: Path, data: bytes) -> None:
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=f".{path.name}.", delete=False
        ) as temporary:
            temporary.write(data)
            temporary.flush()
            os.fsync(temporary.fileno())
            temporary_name = temporary.name
        os.replace(temporary_name, path)
    except Exception:
        if temporary_name:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass
        raise


def export_storage(
    source: EncryptedLocalStorage,
    bundle_path: str | Path,
    passphrase: str,
) -> Path:
    """Export an open storage instance to an authenticated transit bundle."""
    salt = os.urandom(SALT_LENGTH)
    key = _derive_transit_key(passphrase, salt)
    plaintext = json.dumps(
        _storage_payload(source), ensure_ascii=False, separators=(",", ":")
    ).encode("utf-8")
    ciphertext = Fernet(key).encrypt(plaintext)

    bundle = {
        "format": BUNDLE_FORMAT,
        "salt": base64.b64encode(salt).decode("ascii"),
        "payload": base64.b64encode(ciphertext).decode("ascii"),
        "checksum": hashlib.sha256(ciphertext).hexdigest(),
    }
    output_path = Path(bundle_path).resolve()
    _atomic_write(
        output_path,
        json.dumps(bundle, separators=(",", ":")).encode("utf-8"),
    )
    return output_path


def _read_bundle(bundle_path: str | Path) -> tuple[bytes, bytes]:
    try:
        raw_bundle = Path(bundle_path).read_bytes()
        bundle = json.loads(raw_bundle.decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SchemaError("Transit bundle is not valid JSON") from exc

    if not isinstance(bundle, dict) or bundle.get("format") != BUNDLE_FORMAT:
        raise SchemaError("Unsupported transit bundle format")
    if set(bundle) != {"format", "salt", "payload", "checksum"}:
        raise SchemaError("Transit bundle fields are invalid")

    try:
        salt = base64.b64decode(bundle["salt"], validate=True)
        ciphertext = base64.b64decode(bundle["payload"], validate=True)
    except (KeyError, TypeError, ValueError) as exc:
        raise TamperError("Transit bundle encoding is invalid") from exc

    if len(salt) != SALT_LENGTH:
        raise TamperError("Transit bundle salt is invalid")
    checksum = bundle.get("checksum")
    actual_checksum = hashlib.sha256(ciphertext).hexdigest()
    if not isinstance(checksum, str) or not hmac.compare_digest(
        checksum, actual_checksum
    ):
        raise TamperError("Transit bundle checksum verification failed")
    return salt, ciphertext


def _decrypt_payload(
    salt: bytes, ciphertext: bytes, passphrase: str
) -> Mapping[str, Any]:
    try:
        plaintext = Fernet(_derive_transit_key(passphrase, salt)).decrypt(ciphertext)
    except InvalidToken as exc:
        raise AuthenticationFailed("Migration passphrase is incorrect") from exc
    try:
        payload = json.loads(plaintext.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SchemaError("Decrypted migration payload is invalid") from exc

    if not isinstance(payload, dict) or payload.get("format") != PAYLOAD_FORMAT:
        raise SchemaError("Unsupported migration payload format")
    if payload.get("version") != PAYLOAD_VERSION:
        raise SchemaError("Unsupported migration payload version")
    storage_data = payload.get("storage")
    if not isinstance(storage_data, dict) or storage_data.get("version") != 1:
        raise SchemaError("Unsupported storage schema version")
    return storage_data


def _validate_mapping(value: Any, field: str) -> Mapping[str, Any]:
    if not isinstance(value, dict):
        raise SchemaError(f"Migration payload field '{field}' must be an object")
    return value


def _materialize_state(
    storage_data: Mapping[str, Any], target: EncryptedLocalStorage
) -> dict[str, dict[str, Any]]:
    required = {
        "version",
        "devices",
        "profiles",
        "accounts",
        "scripts",
        "overrides",
        "profile_overrides",
        "settings",
    }
    if set(storage_data) != required:
        raise SchemaError("Migration storage schema fields are invalid")

    try:
        devices = {
            key: Device.from_dict(value)
            for key, value in _validate_mapping(
                storage_data["devices"], "devices"
            ).items()
        }
        profiles = {
            key: Profile.from_dict(value)
            for key, value in _validate_mapping(
                storage_data["profiles"], "profiles"
            ).items()
        }
        accounts: dict[str, FarmAccount] = {}
        for key, value in _validate_mapping(
            storage_data["accounts"], "accounts"
        ).items():
            if not isinstance(value, dict) or "password" not in value:
                raise SchemaError("Migration account schema is invalid")
            account_data = dict(value)
            password = account_data.pop("password")
            if not isinstance(password, str):
                raise SchemaError("Migration account password schema is invalid")
            account_data["encrypted_password"] = target.encrypt_password(password)
            accounts[key] = FarmAccount.from_dict(account_data)
        scripts = {
            key: SavedScript.from_dict(value)
            for key, value in _validate_mapping(
                storage_data["scripts"], "scripts"
            ).items()
        }
        overrides = {
            key: AccountScriptOverride.from_dict(value)
            for key, value in _validate_mapping(
                storage_data["overrides"], "overrides"
            ).items()
        }
        profile_overrides = {
            key: ProfileScriptOverride.from_dict(value)
            for key, value in _validate_mapping(
                storage_data["profile_overrides"], "profile_overrides"
            ).items()
        }
        settings = copy.deepcopy(
            dict(_validate_mapping(storage_data["settings"], "settings"))
        )
    except SchemaError:
        raise
    except Exception as exc:
        raise SchemaError("Migration payload contains invalid storage data") from exc

    return {
        "_devices": devices,
        "_profiles": profiles,
        "_accounts": accounts,
        "_scripts": scripts,
        "_overrides": overrides,
        "_profile_overrides": profile_overrides,
        "_settings": settings,
    }


def _backup_file(path: Path) -> Path | None:
    if not path.exists():
        return None
    backup_path = path.with_name(f"{path.name}.migration.bak")
    temporary_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=path.parent, prefix=f".{path.name}.backup.", delete=False
        ) as temporary:
            temporary_name = temporary.name
            with path.open("rb") as source:
                shutil.copyfileobj(source, temporary)
            temporary.flush()
            os.fsync(temporary.fileno())
        os.replace(temporary_name, backup_path)
    except Exception:
        if temporary_name:
            try:
                os.unlink(temporary_name)
            except FileNotFoundError:
                pass
        raise
    return backup_path


def import_storage(
    bundle_path: str | Path,
    target: EncryptedLocalStorage,
    passphrase: str,
) -> EncryptedLocalStorage:
    """Import a bundle transactionally into storage encrypted by its own key."""
    salt, ciphertext = _read_bundle(bundle_path)
    storage_data = _decrypt_payload(salt, ciphertext, passphrase)
    new_state = _materialize_state(storage_data, target)

    original_state = {
        name: copy.deepcopy(getattr(target, name)) for name in new_state
    }
    target_path = target.storage_path.resolve()
    target_path.parent.mkdir(parents=True, exist_ok=True)
    backup_path = _backup_file(target_path)
    original_auto_save = target.auto_save

    try:
        target.auto_save = False
        for name, value in new_state.items():
            setattr(target, name, value)
        target.save()
    except Exception:
        for name, value in original_state.items():
            setattr(target, name, value)
        if backup_path is not None:
            os.replace(backup_path, target_path)
        else:
            try:
                target_path.unlink()
            except FileNotFoundError:
                pass
        raise
    finally:
        target.auto_save = original_auto_save

    if backup_path is not None:
        try:
            backup_path.unlink()
        except FileNotFoundError:
            pass
    return target


def _passphrase_from_args(environment_name: str | None, *, confirm: bool) -> str:
    if environment_name:
        try:
            passphrase = os.environ[environment_name]
        except KeyError as exc:
            raise MigrationError(
                f"Passphrase environment variable '{environment_name}' is not set"
            ) from exc
    else:
        passphrase = getpass.getpass("Migration passphrase: ")
        if confirm and passphrase != getpass.getpass("Confirm passphrase: "):
            raise MigrationError("Passphrases do not match")
    if not passphrase:
        raise MigrationError("Migration passphrase must not be empty")
    return passphrase


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Export or import AOZ storage using an encrypted transit bundle"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    export_parser = subparsers.add_parser("export", help="Create a transit bundle")
    export_parser.add_argument("--source", type=Path, required=True)
    export_parser.add_argument("--output", type=Path, required=True)
    export_parser.add_argument(
        "--passphrase-env", metavar="VARIABLE", help="Read passphrase from VARIABLE"
    )

    import_parser = subparsers.add_parser("import", help="Import a transit bundle")
    import_parser.add_argument("--bundle", type=Path, required=True)
    import_parser.add_argument("--target", type=Path, required=True)
    import_parser.add_argument(
        "--passphrase-env", metavar="VARIABLE", help="Read passphrase from VARIABLE"
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        passphrase = _passphrase_from_args(
            args.passphrase_env, confirm=args.command == "export"
        )
        if args.command == "export":
            source = EncryptedLocalStorage(storage_path=args.source)
            export_storage(source, args.output, passphrase)
            print(f"Transit bundle written to {args.output.resolve()}")
        else:
            target = EncryptedLocalStorage(storage_path=args.target)
            import_storage(args.bundle, target, passphrase)
            print(f"Storage imported to {args.target.resolve()}")
    except MigrationError as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
