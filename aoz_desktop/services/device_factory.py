"""
DeviceAdapterFactory: Single authoritative factory for DeviceAdapter creation.
Desktop UI must not instantiate adapters directly — use this factory.

LDPlayerAdapter.__init__ signature: (process_name=None, window_title=None, window_size=None)
  - NO instance_name parameter
  - When all args None, reads emulator_config.json automatically

PhoneFarmAdapter.__init__ signature: (serial, adb_path=..., ports=None, target_width=400)
  - First positional param is 'serial'
"""
from __future__ import annotations
import base64
import logging
import os
import subprocess
import sys
import threading
import time
from typing import Any, Dict, Optional, Callable

logger = logging.getLogger(__name__)

# Ensure AOZ root is on sys.path for adapter imports
_AOZ_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if _AOZ_ROOT not in sys.path:
    sys.path.insert(0, _AOZ_ROOT)


class DeviceAdapterFactory:
    """Single authoritative factory for DeviceAdapter creation."""

    @staticmethod
    def create_for_profile(profile: Any) -> Any:
        """
        Create DeviceAdapter from a Profile.
        LDPLAYER: LDPlayerAdapter(window_title=...) — never passes instance_name
        PHONE: PhoneFarmAdapter(serial=...)
        """
        device_type = getattr(profile, 'device_type', None)
        if hasattr(device_type, 'value'):
            device_type = device_type.value
        device_type_str = str(device_type).upper() if device_type else ""
        device_id = getattr(profile, 'device_id', '')

        if device_type_str == "PHONE":
            from phone_farm_adapter import PhoneFarmAdapter
            logger.info("DeviceAdapterFactory: PhoneFarmAdapter(serial=%r)", device_id)
            return PhoneFarmAdapter(serial=str(device_id))

        elif device_type_str == "LDPLAYER":
            from ldplayer_adapter import LDPlayerAdapter
            # LDPlayerAdapter connects by window title matching and/or direct ADB serial.
            # When device_id looks like an ADB serial (e.g. 'emulator-5554'), pass as serial.
            # When device_id looks like a named instance, use as window_title hint.
            # When None/empty, adapter falls back to emulator_config.json.
            window_title = None
            serial = None
            if device_id:
                if str(device_id).startswith("emulator-") or ":" in str(device_id):
                    serial = str(device_id)
                elif not str(device_id).isdigit():
                    window_title = str(device_id)
            logger.info("DeviceAdapterFactory: LDPlayerAdapter(window_title=%r, serial=%r)", window_title, serial)
            return LDPlayerAdapter(window_title=window_title, serial=serial)

        else:
            raise ValueError(f"DeviceAdapterFactory: Unknown device_type '{device_type}'")

    @staticmethod
    def create_for_descriptor(descriptor: Any) -> Any:
        """Create DeviceAdapter from a DeviceDescriptor (discovery result)."""
        from aoz_desktop.core.device_descriptor import DeviceKind
        kind = getattr(descriptor, 'device_kind', None)
        if hasattr(kind, 'value'):
            kind = kind.value
        kind_str = str(kind).upper() if kind else ""

        if kind_str == DeviceKind.PHONE.value:
            from phone_farm_adapter import PhoneFarmAdapter
            return PhoneFarmAdapter(serial=descriptor.serial or descriptor.device_id)
        elif kind_str == DeviceKind.LDPLAYER.value:
            from ldplayer_adapter import LDPlayerAdapter
            window_title = descriptor.instance_name if descriptor.instance_name else None
            return LDPlayerAdapter(window_title=window_title)
        else:
            raise ValueError(f"DeviceAdapterFactory: Unknown kind '{descriptor.device_kind}'")

    @classmethod
    def test_connection(cls, profile: Any) -> Dict[str, Any]:
        """
        Safe read-only test method for profile device connection.
        Verifies connectivity and captures device metadata without interacting with the game.

        Returns:
            {"success": bool, "status": "READY" | "BLOCKED", "message": str, "metadata": dict}
        """
        profile_name = getattr(profile, 'name', '') or getattr(profile, 'device_id', 'Unknown')
        try:
            adapter = cls.create_for_profile(profile)
            adapter.connect()

            metadata: Dict[str, Any] = {
                "device_type": getattr(profile, 'device_type', None),
                "device_id": getattr(profile, 'device_id', None),
            }
            if hasattr(adapter, "active_port"):
                metadata["active_port"] = adapter.active_port
            if hasattr(adapter, "serial"):
                metadata["serial"] = adapter.serial
            if hasattr(adapter, "raw_width") and hasattr(adapter, "raw_height"):
                metadata["raw_resolution"] = f"{adapter.raw_width}x{adapter.raw_height}"
            if hasattr(adapter, "_hwnd"):
                metadata["hwnd"] = adapter._hwnd
            if hasattr(adapter, "_render_hwnd"):
                metadata["render_hwnd"] = adapter._render_hwnd

            return {
                "success": True,
                "status": "READY",
                "message": f"Kết nối thành công tới thiết bị '{profile_name}'.",
                "metadata": metadata,
            }
        except Exception as exc:
            logger.warning("test_connection failed for profile %s: %s", profile_name, exc)
            return {
                "success": False,
                "status": "BLOCKED",
                "message": f"Không thể kết nối tới thiết bị '{profile_name}': {exc}",
                "metadata": {
                    "error": str(exc),
                    "device_type": getattr(profile, 'device_type', None),
                    "device_id": getattr(profile, 'device_id', None),
                },
            }

    @classmethod
    def reconnect(cls, profile: Any) -> Dict[str, Any]:
        """
        Re-establish connection to profile device, invalidating any cached port or handles.
        Returns connection test result dict.
        """
        device_type = getattr(profile, 'device_type', None)
        if hasattr(device_type, 'value'):
            device_type = device_type.value
        device_id = getattr(profile, 'device_id', '')

        if str(device_type).upper() == "PHONE":
            try:
                from phone_farm_adapter import PhoneFarmAdapter
                PhoneFarmAdapter._PORT_CACHE.pop(str(device_id).strip(), None)
            except Exception:
                pass
        return cls.test_connection(profile)

    @classmethod
    def capture_screenshot_base64(cls, profile: Any) -> str:
        """
        Safely capture screenshot from device and return base64 PNG data URL.
        Does NOT touch game state or send any inputs.
        """
        adapter = cls.create_for_profile(profile)
        adapter.connect()

        if hasattr(adapter, "capture_screenshot"):
            img_arr = adapter.capture_screenshot()
        elif hasattr(adapter, "capture"):
            img_arr = adapter.capture()
        else:
            raise AttributeError(f"Adapter {type(adapter).__name__} does not provide a capture method.")

        if img_arr is None:
            raise RuntimeError("Capture returned None.")

        # Fast path with OpenCV
        try:
            import cv2
            success, encoded = cv2.imencode(".png", img_arr)
            if success:
                b64 = base64.b64encode(encoded.tobytes()).decode("ascii")
                return f"data:image/png;base64,{b64}"
        except Exception:
            pass

        # Fallback to PIL
        import io
        from PIL import Image
        if hasattr(img_arr, "shape") and len(img_arr.shape) == 3 and img_arr.shape[2] == 3:
            # Convert BGR to RGB for PIL
            img_arr = img_arr[:, :, ::-1]
        img = Image.fromarray(img_arr)
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/png;base64,{b64}"

    @staticmethod
    def clone_ldplayer_instance(
        source_instance: Any,
        new_name: str,
        progress_callback: Optional[Callable[[int, str], None]] = None,
    ) -> Dict[str, Any]:
        """
        Clone an LDPlayer instance via ldconsole copy with real-time disk copy progress tracking.
        Per Section 31 requirements, fallback informs user to clone via LDMultiPlayer.

        Returns:
            {"success": bool, "status": "READY" | "BACKEND_GAP", "message": str, "metadata": dict}
        """
        from aoz_desktop.services.device_discovery_service import _find_ldconsole
        ldconsole = _find_ldconsole()
        if not ldconsole or not os.path.isfile(ldconsole):
            return {
                "success": False,
                "status": "BACKEND_GAP",
                "message": "Tính năng nhân bản LDPlayer đang được bảo trì an toàn. Vui lòng nhân bản trực tiếp từ LDMultiPlayer.",
                "metadata": {
                    "reason": "ldconsole not found",
                    "source_instance": source_instance,
                    "new_name": new_name,
                },
            }

        stop_event = threading.Event()

        def _monitor():
            vms_dir = os.path.join(os.path.dirname(ldconsole), "vms")
            source_size = 0
            existing_subdirs = set()
            if os.path.isdir(vms_dir):
                try:
                    for entry in os.scandir(vms_dir):
                        if entry.is_dir():
                            existing_subdirs.add(entry.path)
                            vmdk_path = os.path.join(entry.path, "data.vmdk")
                            if os.path.isfile(vmdk_path):
                                try:
                                    sz = os.path.getsize(vmdk_path)
                                    if str(source_instance) in entry.name:
                                        source_size = sz
                                    elif sz > source_size:
                                        source_size = sz
                                except OSError:
                                    pass
                except Exception as e:
                    logger.debug("Error scanning vms dir before clone: %s", e)

            target_vmdk_path = None
            current_pct = 15
            start_poll = time.time()

            while not stop_event.wait(0.5):
                elapsed = time.time() - start_poll

                # 1. Try finding newly created instance directory in vms
                if not target_vmdk_path and os.path.isdir(vms_dir):
                    try:
                        for entry in os.scandir(vms_dir):
                            if entry.is_dir() and entry.path not in existing_subdirs:
                                candidate = os.path.join(entry.path, "data.vmdk")
                                if os.path.isfile(candidate):
                                    target_vmdk_path = candidate
                                    break
                    except Exception:
                        pass

                disk_pct = None
                if target_vmdk_path and source_size > 0:
                    try:
                        cur_sz = os.path.getsize(target_vmdk_path)
                        ratio = min(max(cur_sz / float(source_size), 0.0), 1.0)
                        disk_pct = int(18 + ratio * 70.0)  # 18% -> 88%
                    except OSError:
                        pass

                if disk_pct is not None and disk_pct > current_pct:
                    current_pct = min(disk_pct, 89)
                else:
                    # Smooth incremental ticker
                    if current_pct < 40:
                        current_pct += 3
                    elif current_pct < 65:
                        current_pct += 2
                    elif current_pct < 85:
                        current_pct += 1
                    current_pct = min(current_pct, 88)

                if progress_callback:
                    try:
                        progress_callback(
                            current_pct,
                            f"Đang sao chép đĩa máy ảo '{new_name}' ({current_pct}%)..."
                        )
                    except Exception as cb_err:
                        logger.debug("progress_callback error: %s", cb_err)

        if progress_callback:
            try:
                progress_callback(15, f"Bắt đầu sao chép máy ảo '{new_name}'...")
            except Exception:
                pass

        monitor_thread = None
        if progress_callback:
            monitor_thread = threading.Thread(target=_monitor, daemon=True)
            monitor_thread.start()

        try:
            # ldconsole copy [--name <mnq_name>] --from <mnq_name | mnq_idx>
            args = [ldconsole, "copy", "--name", str(new_name), "--from", str(source_instance)]
            result = subprocess.run(args, capture_output=True, text=True, timeout=90, shell=False)
        except Exception as exc:
            logger.error("clone_ldplayer_instance exception: %s", exc)
            return {
                "success": False,
                "status": "BACKEND_GAP",
                "message": "Tính năng nhân bản LDPlayer đang được bảo trì an toàn. Vui lòng nhân bản trực tiếp từ LDMultiPlayer.",
                "metadata": {
                    "error": str(exc),
                    "source_instance": source_instance,
                    "new_name": new_name,
                },
            }
        finally:
            stop_event.set()
            if monitor_thread:
                monitor_thread.join(timeout=1.0)

        output_lower = (result.stdout + " " + result.stderr).lower()
        is_explicit_missing = ("don't exist" in output_lower or "not exist" in output_lower)
        success = False
        matched_desc = None

        if result.returncode == 0 and not is_explicit_missing:
            success = True
        elif not is_explicit_missing:
            # LDPlayer may return non-zero exit code (e.g. rc=4) even though clone succeeded!
            # Ground-truth fallback: check if instance was actually created in LDPlayer.
            try:
                from aoz_desktop.services.device_discovery_service import DeviceDiscoveryService
                discovery = DeviceDiscoveryService()
                instances = discovery.discover_ldplayer_instances()
                for d in instances:
                    if d.instance_name == str(new_name):
                        matched_desc = d
                        success = True
                        break
            except Exception as check_err:
                logger.debug("Ground-truth instance check error: %s", check_err)

        if success:
            logger.info("LDPlayer clone succeeded: %s -> %s (desc=%s)", source_instance, new_name, matched_desc)
            if progress_callback:
                try:
                    progress_callback(100, f"Nhân bản hoàn tất: {new_name}")
                except Exception:
                    pass
            return {
                "success": True,
                "status": "READY",
                "message": f"Nhân bản thành công instance '{new_name}' từ '{source_instance}'.",
                "metadata": {
                    "source_instance": source_instance,
                    "new_name": new_name,
                    "output": result.stdout.strip(),
                    "serial": matched_desc.serial if matched_desc else None,
                    "instance_index": matched_desc.instance_index if matched_desc else None,
                },
            }
        else:
            logger.warning("ldconsole copy failed rc=%d stdout=%s stderr=%s", result.returncode, result.stdout.strip(), result.stderr.strip())
            return {
                "success": False,
                "status": "BACKEND_GAP",
                "message": "Tính năng nhân bản LDPlayer đang được bảo trì an toàn. Vui lòng nhân bản trực tiếp từ LDMultiPlayer.",
                "metadata": {
                    "returncode": result.returncode,
                    "stderr": result.stderr.strip(),
                    "source_instance": source_instance,
                    "new_name": new_name,
                },
            }

    @staticmethod
    def clone_ldplayer_instance_with_progress(
        source_instance: Any,
        new_name: str,
        progress_callback: Optional[Callable[[int, str], None]] = None,
    ) -> Dict[str, Any]:
        """Convenience alias for clone_ldplayer_instance with progress tracking."""
        return DeviceAdapterFactory.clone_ldplayer_instance(
            source_instance, new_name, progress_callback=progress_callback
        )

    @staticmethod
    def safe_delete_ldplayer_instance(
        instance_name: Optional[str] = None,
        instance_index: Optional[int] = None,
        timeout_s: float = 20.0,
    ) -> Dict[str, Any]:
        """
        Execute official 4-step safe LDPlayer instance deletion.
        Step 1: Locate ldconsole.exe and verify instance exists via 'ldconsole list2'.
        Step 2: If instance is currently running, gracefully stop via 'ldconsole quit' and wait up to 10s.
        Step 3: Execute official deletion via 'ldconsole remove --name <name>' (or --index).
        Step 4: Post-verification via 'ldconsole list2' to confirm instance is deleted.

        SAFETY MANDATE:
          NEVER perform os.remove / rmdir / shutil.rmtree on VM disk folders!
          All deletions must be executed through ldconsole.exe.

        Returns:
            {"success": bool, "status": "SUCCESS" | "BACKEND_GAP_LDPLAYER_DELETE", "message": str, "metadata": dict}
        """
        from aoz_desktop.services.device_discovery_service import _find_ldconsole
        ldconsole = _find_ldconsole()
        if not ldconsole or not os.path.isfile(ldconsole):
            logger.warning("safe_delete_ldplayer_instance: ldconsole not found")
            return {
                "success": False,
                "status": "BACKEND_GAP_LDPLAYER_DELETE",
                "message": "Không tìm thấy ldconsole.exe trên hệ thống để thực hiện xóa máy ảo an toàn.",
                "metadata": {"error_code": "BACKEND_GAP_LDPLAYER_DELETE", "ldconsole": ldconsole},
            }

        if not instance_name and instance_index is None:
            return {
                "success": False,
                "status": "BACKEND_GAP_LDPLAYER_DELETE",
                "message": "Cần cung cấp instance_name hoặc instance_index để xóa máy ảo.",
                "metadata": {"error_code": "INVALID_ARGUMENTS"},
            }

        target_param = ["--name", str(instance_name)] if instance_name else ["--index", str(instance_index)]

        try:
            # Step 1: Check existence & running state via list2
            check_proc = subprocess.run([ldconsole, "list2"], capture_output=True, text=True, timeout=10, shell=False)
            exists = False
            is_running = False
            for line in check_proc.stdout.splitlines():
                parts = line.strip().split(",")
                if len(parts) >= 5:
                    idx_str = parts[0].strip()
                    name_str = parts[1].strip()
                    run_flag = parts[4].strip() == "1"
                    if (instance_name and name_str == instance_name) or (instance_index is not None and idx_str == str(instance_index)):
                        exists = True
                        is_running = run_flag
                        break

            if not exists:
                logger.info("LDPlayer instance '%s' (idx=%s) already non-existent in list2.", instance_name, instance_index)
                return {
                    "success": True,
                    "status": "SUCCESS",
                    "message": f"Máy ảo '{instance_name or instance_index}' không tồn tại hoặc đã được xóa trước đó.",
                    "metadata": {"instance_name": instance_name, "instance_index": instance_index},
                }

            # Step 2: Graceful quit if running
            if is_running:
                logger.info("Gracefully quitting running instance before removal: %s", target_param)
                subprocess.run([ldconsole, "quit"] + target_param, capture_output=True, timeout=10, shell=False)
                time.sleep(2.0)

            # Step 3: Invoke official ldconsole remove
            logger.info("Executing safe remove via ldconsole: %s", target_param)
            remove_res = subprocess.run(
                [ldconsole, "remove"] + target_param,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                shell=False,
            )
            if remove_res.returncode != 0:
                logger.warning("ldconsole remove rc=%d: %s", remove_res.returncode, remove_res.stderr.strip())
                return {
                    "success": False,
                    "status": "BACKEND_GAP_LDPLAYER_DELETE",
                    "message": f"ldconsole remove thất bại (rc={remove_res.returncode}): {remove_res.stderr.strip()}",
                    "metadata": {
                        "error_code": "BACKEND_GAP_LDPLAYER_DELETE",
                        "returncode": remove_res.returncode,
                        "stderr": remove_res.stderr.strip(),
                    },
                }

            # Step 4: Post-verification via list2
            time.sleep(1.0)
            verify_proc = subprocess.run([ldconsole, "list2"], capture_output=True, text=True, timeout=10, shell=False)
            for line in verify_proc.stdout.splitlines():
                parts = line.strip().split(",")
                if len(parts) >= 2:
                    idx_str = parts[0].strip()
                    name_str = parts[1].strip()
                    if (instance_name and name_str == instance_name) or (instance_index is not None and idx_str == str(instance_index)):
                        logger.error("Post-verification failed: instance still exists in list2 after remove!")
                        return {
                            "success": False,
                            "status": "BACKEND_GAP_LDPLAYER_DELETE",
                            "message": f"Hậu kiểm thất bại: Máy ảo '{instance_name or instance_index}' vẫn còn tồn tại trong danh sách sau khi gọi xóa.",
                            "metadata": {"error_code": "BACKEND_GAP_LDPLAYER_DELETE"},
                        }

            logger.info("LDPlayer safe delete succeeded: %s", target_param)
            return {
                "success": True,
                "status": "SUCCESS",
                "message": f"Máy ảo '{instance_name or instance_index}' đã được xóa an toàn qua ldconsole.",
                "metadata": {"instance_name": instance_name, "instance_index": instance_index},
            }

        except Exception as e:
            logger.error("safe_delete_ldplayer_instance exception: %s", e)
            return {
                "success": False,
                "status": "BACKEND_GAP_LDPLAYER_DELETE",
                "message": f"Lỗi ngoại lệ khi xóa máy ảo qua ldconsole: {e}",
                "metadata": {"error_code": "BACKEND_GAP_LDPLAYER_DELETE", "exception": str(e)},
            }
