"""
AOZ Desktop Encrypted Local Storage.

Provides AES-256 (Fernet) encrypted persistence for Profiles, Farm Accounts,
Saved Scripts, and Account Overrides. Encryption keys are bound to machine
hardware characteristics (MachineGuid, MAC node, node name) or custom keys.
Ensures zero plaintext credentials on disk.
"""

from __future__ import annotations

import base64
import copy
import json
import logging
import os
import platform
import shutil
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Union

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from .models import (
    AccountScriptOverride,
    Device,
    DeviceStatus,
    FarmAccount,
    Profile,
    ProfileScriptOverride,
    SavedScript,
    TaskConfigOverride,
)

logger = logging.getLogger(__name__)

DEFAULT_SALT = b"aoz_desktop_secure_storage_salt_v1"


def get_canonical_storage_path() -> Path:
    """
    Resolve the canonical path to the desktop encrypted storage file.

    Precedence:
    1. AOZ_STORAGE_PATH environment variable if set in os.environ.
    2. Path.home() / "data" / "desktop_storage.enc" if it exists.
    3. Fallback to <repo_root> / "data" / "desktop_storage.enc".
    """
    if "AOZ_STORAGE_PATH" in os.environ:
        return Path(os.environ["AOZ_STORAGE_PATH"]).resolve()

    user_home_storage = Path.home() / "data" / "desktop_storage.enc"
    try:
        if user_home_storage.exists():
            with open(user_home_storage, "rb") as _:
                pass
            return user_home_storage.resolve()
    except (PermissionError, OSError) as e:
        logger.debug("Could not access user home storage: %s", e)

    repo_storage = (
        Path(__file__).resolve().parent.parent.parent / "data" / "desktop_storage.enc"
    )
    return repo_storage.resolve()


DEFAULT_STORAGE_FILE: Path = get_canonical_storage_path()


def get_hardware_machine_id() -> str:
    """
    Generate a stable, unique machine identifier based on hardware characteristics.
    On Windows, queries the Cryptography MachineGuid registry entry.
    Falls back to combining MAC address node and hostname.
    """
    guid: Optional[str] = None
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography"
            ) as key:
                guid, _ = winreg.QueryValueEx(key, "MachineGuid")
        except Exception as e:
            logger.debug("Could not read Windows MachineGuid: %s", e)

    node_mac = str(uuid.getnode())
    host_name = platform.node()
    arch = platform.machine()

    components = [guid or "NO_WIN_GUID", node_mac, host_name, arch]
    return ":".join(components)


def get_stable_machine_id() -> Optional[str]:
    """Id of this Windows install. Unlike the hardware id it survives restarts and network changes."""
    guid = get_hardware_machine_id().split(":", 1)[0]
    return None if guid == "NO_WIN_GUID" else f"v2:{guid}"


class StorageKeyError(InvalidToken):
    """The saved data cannot be opened on this PC. The file is left untouched."""

    def __init__(self, path: Path):
        super().__init__(
            f"Không mở được file dữ liệu {path}. File được lưu bằng khóa của máy khác, hoặc khóa cũ của máy này "
            "không tìm lại được. File vẫn còn nguyên, đừng xóa.")


def derive_encryption_key(
    machine_id: Optional[str] = None, salt: bytes = DEFAULT_SALT
) -> bytes:
    """
    Derive a 32-byte urlsafe base64-encoded Fernet key via PBKDF2HMAC (SHA256).
    """
    effective_id = machine_id if machine_id else get_hardware_machine_id()
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=100_000,
    )
    derived_bytes = kdf.derive(effective_id.encode("utf-8"))
    return base64.urlsafe_b64encode(derived_bytes)


class EncryptedLocalStorage:
    """
    AES-256 encrypted local storage engine.
    Persists Profiles, Farm Accounts, Saved Scripts, and Overrides securely.
    """

    def __init__(
        self,
        storage_path: Optional[Union[str, Path]] = None,
        custom_key: Optional[Union[str, bytes]] = None,
        machine_id: Optional[str] = None,
        auto_save: bool = True,
    ) -> None:
        if storage_path is not None:
            self.storage_path = Path(storage_path).resolve()
        else:
            self.storage_path = get_canonical_storage_path()
        self.auto_save = auto_save
        self._lock = threading.RLock()

        if custom_key:
            if isinstance(custom_key, str):
                custom_key = custom_key.encode("utf-8")
            self._key = custom_key
        else:
            self._key = derive_encryption_key(machine_id=machine_id or get_stable_machine_id())
        self._own_key = not custom_key and not machine_id    # only then an older key of this PC is looked for

        self._cipher = Fernet(self._key)

        # In-memory storage dictionaries
        self._devices: Dict[str, Device] = {}
        self._profiles: Dict[str, Profile] = {}
        self._accounts: Dict[str, FarmAccount] = {}
        self._scripts: Dict[str, SavedScript] = {}
        self._overrides: Dict[str, AccountScriptOverride] = {}
        self._profile_overrides: Dict[str, ProfileScriptOverride] = {}
        self._settings: Dict[str, Any] = {}

        # Load existing data if file exists
        if self.storage_path.exists():
            self.load()

    # -- Cipher & Password Helpers ---------------------------------------------

    def encrypt_string(self, plaintext: str) -> str:
        """Encrypt any plaintext string returning an opaque base64 Fernet token."""
        return self._cipher.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt_string(self, token: str) -> str:
        """Decrypt an opaque base64 Fernet token back to plaintext string."""
        return self._cipher.decrypt(token.encode("utf-8")).decode("utf-8")

    def encrypt_password(self, plain_password: str) -> str:
        """Helper to encrypt account password for secure storage."""
        return self.encrypt_string(plain_password)

    def decrypt_password(self, encrypted_password: str) -> str:
        """Helper to decrypt stored account password."""
        return self.decrypt_string(encrypted_password)

    # -- Device CRUD -----------------------------------------------------------

    def save_device(self, device: Device) -> Device:
        """Insert or update a Device in persistent inventory."""
        self._devices[device.device_id] = device
        if self.auto_save:
            self.save()
        return device

    def get_device(self, device_id: str) -> Optional[Device]:
        """Retrieve a Device by canonical device_id."""
        return self._devices.get(device_id)

    def list_devices(self) -> List[Device]:
        """Return all devices in inventory."""
        return list(self._devices.values())

    def delete_device(self, device_id: str) -> bool:
        """Delete a Device from inventory."""
        if device_id in self._devices:
            del self._devices[device_id]
            if self.auto_save:
                self.save()
            return True
        return False

    def get_device_by_profile_id(self, profile_id: str) -> Optional[Device]:
        """Find the Device currently bound to the given profile_id."""
        for dev in self._devices.values():
            if dev.profile_id == profile_id:
                return dev
        return None

    # -- Profile CRUD ----------------------------------------------------------

    def save_profile(self, profile: Profile) -> Profile:
        """Insert or update a Profile."""
        self._profiles[profile.id] = profile
        if self.auto_save:
            self.save()
        return profile

    def get_profile(self, profile_id: str) -> Optional[Profile]:
        """Retrieve a Profile by ID."""
        return self._profiles.get(profile_id)

    def list_profiles(self) -> List[Profile]:
        """Return all stored profiles."""
        return list(self._profiles.values())

    def delete_profile(self, profile_id: str) -> bool:
        """Delete a Profile and associated accounts and overrides."""
        if profile_id in self._profiles:
            del self._profiles[profile_id]
            # Cascade delete associated farm accounts
            cascade_account_ids = [
                acc.id for acc in self._accounts.values() if acc.profile_id == profile_id
            ]
            for acc_id in cascade_account_ids:
                self.delete_account(acc_id)
            # Cascade delete associated profile overrides
            stale_profile_keys = [
                k for k, ovr in self._profile_overrides.items() if ovr.profile_id == profile_id
            ]
            for k in stale_profile_keys:
                del self._profile_overrides[k]
            # Unbind any device referencing the deleted profile
            for dev in self._devices.values():
                if dev.profile_id == profile_id:
                    dev.profile_id = None
            if self.auto_save:
                self.save()
            return True
        return False

    # -- FarmAccount CRUD ------------------------------------------------------

    def save_account(self, account: FarmAccount) -> FarmAccount:
        """Insert or update a FarmAccount."""
        self._accounts[account.id] = account
        if self.auto_save:
            self.save()
        return account

    def create_account(
        self,
        profile_id: str,
        account_name: str,
        username: str,
        plain_password: str,
        is_active: bool = True,
        account_id: Optional[str] = None,
        server: Optional[str] = None,
        coord_x: Optional[str] = None,
        coord_y: Optional[str] = None,
    ) -> FarmAccount:
        """
        Convenience constructor that encrypts plaintext password before storing.
        Never stores plain password in memory model or on disk.
        """
        enc_pass = self.encrypt_password(plain_password)
        account = FarmAccount(
            id=account_id or str(uuid.uuid4()),
            profile_id=profile_id,
            account_name=account_name,
            username=username,
            encrypted_password=enc_pass,
            is_active=is_active,
            server=server,
            coord_x=coord_x,
            coord_y=coord_y,
        )
        return self.save_account(account)

    def get_account(self, account_id: str) -> Optional[FarmAccount]:
        """Retrieve a FarmAccount by ID."""
        return self._accounts.get(account_id)

    def get_account_password(self, account_id: str) -> Optional[str]:
        """Retrieve and decrypt the account password."""
        account = self.get_account(account_id)
        if account:
            return self.decrypt_password(account.encrypted_password)
        return None

    def update_account_resources(self, account_id: str, resources: Dict[str, Any]) -> Optional[FarmAccount]:
        """Update resource snapshot for an account."""
        with self._lock:
            account = self.get_account(account_id)
            if not account:
                return None
            incoming = copy.deepcopy(resources)
            metadata = incoming.setdefault("metadata", {})
            if (metadata.get("account_id", account_id) != account_id or
                    metadata.get("profile_id", account.profile_id) != account.profile_id):
                logger.warning("RESOURCE_IDENTITY_MISMATCH account_id=%s", account_id)
                return None
            metadata.update(account_id=account_id, profile_id=account.profile_id)
            old = account.resource_snapshot or {}
            merged = copy.deepcopy(old)
            merged.update(incoming)
            values = dict(old.get("city_resources", {}))
            statuses = dict(old.get("field_status", {}))
            for name in ("gold", "food", "oil", "steel", "mineral"):
                value = incoming.get("city_resources", {}).get(name)
                status = incoming.get("field_status", {}).get(name, "VALID" if value is not None else "UNKNOWN")
                if status == "VALID" and isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    values[name] = value
                elif status == "NOT_UNLOCKED":
                    values[name] = None
                else:
                    status = "UNKNOWN"
                    # Retain last valid readings through consecutive failed scans.
                    values.setdefault(name, None)
                statuses[name] = status
            merged["city_resources"], merged["field_status"] = values, statuses
            merged["metadata"] = {**old.get("metadata", {}), **metadata}
            account.resource_snapshot = merged
            return self.save_account(account)

    def get_account_resources(self, account_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve resource snapshot for an account."""
        account = self.get_account(account_id)
        return account.resource_snapshot if account else None

    def list_accounts(self, profile_id: Optional[str] = None) -> List[FarmAccount]:
        """List farm accounts, optionally filtered by profile ID."""
        if profile_id:
            return [acc for acc in self._accounts.values() if acc.profile_id == profile_id]
        return list(self._accounts.values())

    def delete_account(self, account_id: str) -> bool:
        """Delete a FarmAccount and its associated script overrides."""
        if account_id in self._accounts:
            del self._accounts[account_id]
            # Cascade delete overrides for this account
            stale_keys = [
                k for k, ovr in self._overrides.items() if ovr.account_id == account_id
            ]
            for k in stale_keys:
                del self._overrides[k]
            if self.auto_save:
                self.save()
            return True
        return False

    # -- SavedScript CRUD ------------------------------------------------------

    def save_script(self, script: SavedScript) -> SavedScript:
        """Insert or update a SavedScript."""
        self._scripts[script.id] = script
        if self.auto_save:
            self.save()
        return script

    def get_script(self, script_id: str) -> Optional[SavedScript]:
        """Retrieve a SavedScript by ID."""
        return self._scripts.get(script_id)

    def list_scripts(self) -> List[SavedScript]:
        """Return all stored scripts."""
        return list(self._scripts.values())

    def delete_script(self, script_id: str) -> bool:
        """Delete a SavedScript and associated overrides."""
        if script_id in self._scripts:
            del self._scripts[script_id]
            stale_keys = [
                k for k, ovr in self._overrides.items() if ovr.script_id == script_id
            ]
            for k in stale_keys:
                del self._overrides[k]
            stale_profile_keys = [
                k for k, ovr in self._profile_overrides.items() if ovr.script_id == script_id
            ]
            for k in stale_profile_keys:
                del self._profile_overrides[k]
            if self.auto_save:
                self.save()
            return True
        return False

    # -- AccountScriptOverride CRUD --------------------------------------------

    def _override_key(self, account_id: str, script_id: str) -> str:
        return f"{account_id}:{script_id}"

    def save_override(self, override: AccountScriptOverride) -> AccountScriptOverride:
        """Insert or update an AccountScriptOverride."""
        key = self._override_key(override.account_id, override.script_id)
        self._overrides[key] = override
        if self.auto_save:
            self.save()
        return override

    def get_override(
        self, account_id: str, script_id: str
    ) -> Optional[AccountScriptOverride]:
        """Retrieve an override for an account and script pair."""
        key = self._override_key(account_id, script_id)
        return self._overrides.get(key)

    def list_overrides(
        self, account_id: Optional[str] = None, script_id: Optional[str] = None
    ) -> List[AccountScriptOverride]:
        """List overrides, optionally filtered by account or script."""
        results = list(self._overrides.values())
        if account_id:
            results = [ovr for ovr in results if ovr.account_id == account_id]
        if script_id:
            results = [ovr for ovr in results if ovr.script_id == script_id]
        return results

    def delete_override(self, account_id: str, script_id: str) -> bool:
        """Delete an override by account ID and script ID."""
        key = self._override_key(account_id, script_id)
        if key in self._overrides:
            del self._overrides[key]
            if self.auto_save:
                self.save()
            return True
        return False

    # -- ProfileScriptOverride CRUD --------------------------------------------

    def _profile_override_key(self, profile_id: str, script_id: str) -> str:
        return f"{profile_id}:{script_id}"

    def save_profile_override(self, override: ProfileScriptOverride) -> ProfileScriptOverride:
        """Insert or update a ProfileScriptOverride."""
        key = self._profile_override_key(override.profile_id, override.script_id)
        self._profile_overrides[key] = override
        if self.auto_save:
            self.save()
        return override

    def get_profile_override(
        self, profile_id: str, script_id: str
    ) -> Optional[ProfileScriptOverride]:
        """Retrieve an override for a profile and script pair."""
        key = self._profile_override_key(profile_id, script_id)
        return self._profile_overrides.get(key)

    def list_profile_overrides(
        self, profile_id: Optional[str] = None, script_id: Optional[str] = None
    ) -> List[ProfileScriptOverride]:
        """List profile overrides, optionally filtered by profile or script."""
        results = list(self._profile_overrides.values())
        if profile_id:
            results = [ovr for ovr in results if ovr.profile_id == profile_id]
        if script_id:
            results = [ovr for ovr in results if ovr.script_id == script_id]
        return results

    def delete_profile_override(self, profile_id: str, script_id: str) -> bool:
        """Delete a profile override by profile ID and script ID."""
        key = self._profile_override_key(profile_id, script_id)
        if key in self._profile_overrides:
            del self._profile_overrides[key]
            if self.auto_save:
                self.save()
            return True
        return False

    # -- Persistence / Disk Serialization --------------------------------------

    def save(self) -> None:
        """
        Encrypt and atomically write current state to storage_path.
        """
        with self._lock:
            data = {
                "version": 1,
                "devices": {did: d.to_dict() for did, d in self._devices.items()},
                "profiles": {pid: p.to_dict() for pid, p in self._profiles.items()},
                "accounts": {aid: a.to_dict() for aid, a in self._accounts.items()},
                "scripts": {sid: s.to_dict() for sid, s in self._scripts.items()},
                "overrides": {k: o.to_dict() for k, o in self._overrides.items()},
                "profile_overrides": {k: o.to_dict() for k, o in self._profile_overrides.items()},
                "settings": self._settings,
            }
            json_bytes = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
            encrypted_data = self._cipher.encrypt(json_bytes)

            # Atomic file write
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            temp_file = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="wb", dir=self.storage_path.parent, delete=False
                ) as f:
                    f.write(encrypted_data)
                    temp_file = f.name
                self._replace_file(temp_file)
            except Exception:
                if temp_file and os.path.exists(temp_file):
                    try:
                        os.remove(temp_file)
                    except OSError:
                        pass
                raise

    def _replace_file(self, temp_file: str) -> None:
        """Windows refuses the swap while another program (antivirus, backup) reads the file: wait for it, up to 3 s."""
        for left in range(29, -1, -1):
            try:
                os.replace(temp_file, self.storage_path)
                return
            except PermissionError:
                if not left:
                    raise
                time.sleep(.1)

    def load(self) -> None:
        """
        Read and decrypt storage_path into in-memory dictionaries.
        """
        if not self.storage_path.exists():
            return

        with open(self.storage_path, "rb") as f:
            encrypted_data = f.read()

        if not encrypted_data:
            return

        old_cipher = None
        try:
            decrypted_bytes = self._cipher.decrypt(encrypted_data)
        except InvalidToken:
            if not self._own_key:
                raise
            old_cipher = self._find_old_cipher(encrypted_data)
            if old_cipher is None:
                raise StorageKeyError(self.storage_path) from None
            decrypted_bytes = old_cipher.decrypt(encrypted_data)
        data = json.loads(decrypted_bytes.decode("utf-8"))
        if old_cipher is not None:
            self._change_key(data, old_cipher)

        self._devices = {
            did: Device.from_dict(d_data)
            for did, d_data in data.get("devices", {}).items()
        }
        self._profiles = {
            pid: Profile.from_dict(p_data)
            for pid, p_data in data.get("profiles", {}).items()
        }
        self._accounts = {
            aid: FarmAccount.from_dict(a_data)
            for aid, a_data in data.get("accounts", {}).items()
        }
        self._scripts = {
            sid: SavedScript.from_dict(s_data)
            for sid, s_data in data.get("scripts", {}).items()
        }
        self._overrides = {
            k: AccountScriptOverride.from_dict(o_data)
            for k, o_data in data.get("overrides", {}).items()
        }
        self._profile_overrides = {
            k: ProfileScriptOverride.from_dict(o_data)
            for k, o_data in data.get("profile_overrides", {}).items()
        }
        self._settings = data.get("settings", {})

        # --- Safe Auto-Migration from Legacy Profiles ---
        if not self._devices and self._profiles:
            logger.info("Migrating legacy profiles into Persistent Device Inventory...")
            migrated_any = False
            for p in self._profiles.values():
                dev_id = (p.device_id or "").strip()
                if not dev_id:
                    continue

                if dev_id in self._devices:
                    # Duplicate device_id conflict in legacy data: record conflict, preserve existing profiles
                    existing_dev = self._devices[dev_id]
                    conflict_list = existing_dev.metadata.setdefault("legacy_conflict_profile_ids", [])
                    conflict_list.append(p.id)
                    logger.warning(
                        "Device ID conflict during migration: '%s' claimed by profiles %s and %s. Preserving data.",
                        dev_id, existing_dev.profile_id, p.id
                    )
                    continue

                dev = Device(
                    device_id=dev_id,
                    device_type=p.device_type,
                    display_name=p.name,
                    serial=dev_id if (p.device_type == "PHONE" or dev_id.startswith("emulator-")) else None,
                    resolution=p.resolution,
                    dpi=p.dpi,
                    status="OFFLINE",
                    profile_id=p.id,
                    metadata={"migrated_from_legacy_profile": p.id},
                )
                self._devices[dev_id] = dev
                migrated_any = True

            if migrated_any and self.auto_save:
                self.save()

        if old_cipher is not None and self.auto_save:
            self.save()
            logger.info("Storage now uses the key that does not depend on the network card.")

    @staticmethod
    def _find_old_cipher(encrypted_data: bytes) -> Optional[Fernet]:
        """The key used until 2026-12-26, also when the network card it was made from is gone."""
        from .machine_key import possible_old_nodes

        def opens(machine_id: str) -> Optional[Fernet]:
            cipher = Fernet(derive_encryption_key(machine_id=machine_id))
            try:
                cipher.decrypt(encrypted_data)
                return cipher
            except InvalidToken:
                return None

        current = get_hardware_machine_id()
        found = opens(current)
        if found:
            return found
        logger.warning("Storage key does not match this PC any more; looking for the previous network card.")
        guid, _node, host, arch = current.split(":")
        nodes = possible_old_nodes()
        for node in nodes:
            found = opens(":".join([guid, str(node), host, arch]))
            if found:
                logger.info("Previous storage key found.")
                return found
        logger.error("None of %d possible keys opens the storage file.", len(nodes))
        return None

    def _change_key(self, data: Dict[str, Any], old_cipher: Fernet) -> None:
        """Move the passwords to the current key; the file as it was stays next to the new one."""
        for account in data.get("accounts", {}).values():
            token = account.get("encrypted_password")
            if not token:
                continue
            try:
                plain = old_cipher.decrypt(token.encode("utf-8"))
            except InvalidToken:             # was unreadable before too
                logger.warning("The password of one account could not be read; enter it again.")
                continue
            account["encrypted_password"] = self._cipher.encrypt(plain).decode("utf-8")
        if self.auto_save:
            backup = self.storage_path.with_name(self.storage_path.name + ".bak_old_key")
            if not backup.exists():
                shutil.copy2(self.storage_path, backup)

    def save_raw_setting(self, key: str, value: Any) -> None:
        """Persists arbitrary key-value setting."""
        self._settings[key] = value
        if self.auto_save:
            self.save()

    def load_raw_setting(self, key: str, default: Any = None) -> Any:
        """Retrieves persisted key-value setting."""
        return self._settings.get(key, default)

    def clear(self) -> None:
        """Wipe all in-memory entities and delete disk file."""
        self._profiles.clear()
        self._accounts.clear()
        self._scripts.clear()
        self._overrides.clear()
        self._profile_overrides.clear()
        self._settings.clear()
        if self.storage_path.exists():
            self.storage_path.unlink()
