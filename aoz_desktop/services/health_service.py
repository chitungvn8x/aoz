"""
Device Health Check and Capability Diagnostic Service.
Verifies:
- Connection & ADB responsiveness
- Screen resolution compliance (400x652 standard / phone native)
- DPI configuration
- Screen capture throughput & frame integrity
- Input tap capability and latency
"""

from __future__ import annotations

import time
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any, Callable

from aoz_desktop.core.models import Profile
from aoz_desktop.services.profile_service import ProfileService

logger = logging.getLogger(__name__)


@dataclass
class CheckResult:
    name: str
    status: str  # "PASS", "WARN", "FAIL"
    detail: str


@dataclass
class HealthReport:
    profile_id: str
    profile_name: str
    overall_status: str  # "HEALTHY", "WARNING", "UNHEALTHY"
    checks: List[CheckResult] = field(default_factory=list)

    def is_healthy(self) -> bool:
        return self.overall_status in ("HEALTHY", "WARNING")


class DeviceHealthChecker:
    """Enterprise Health & Capability Diagnostic Engine for AOZ Devices."""

    STANDARD_RESOLUTION = (400, 652)
    STANDARD_DPI = 160

    def __init__(
        self,
        profile_service: ProfileService,
        device_adapter_factory: Optional[Callable[[Profile], Any]] = None
    ):
        self.profile_service = profile_service
        self.device_adapter_factory = device_adapter_factory or self._default_factory

    def check_profile(self, profile_id: str) -> HealthReport:
        """Runs a comprehensive 5-point health check for a profile."""
        profile = self.profile_service.get_profile(profile_id)
        if not profile:
            return HealthReport(
                profile_id=profile_id,
                profile_name="Unknown",
                overall_status="UNHEALTHY",
                checks=[CheckResult("Existence", "FAIL", f"Profile '{profile_id}' not found")]
            )

        checks: List[CheckResult] = []

        # 1. Resolution Check
        res_ok = (profile.resolution == self.STANDARD_RESOLUTION) or (profile.device_type == "PHONE")
        checks.append(CheckResult(
            name="Độ phân giải",
            status="PASS" if res_ok else "WARN",
            detail=f"{profile.resolution[0]}x{profile.resolution[1]} " + ("(Chuẩn 400x652)" if res_ok else "(Khuyến nghị 400x652 cho LDPlayer)")
        ))

        # 2. DPI Check
        dpi_ok = (profile.dpi == self.STANDARD_DPI) or (profile.device_type == "PHONE")
        checks.append(CheckResult(
            name="Mật độ điểm ảnh (DPI)",
            status="PASS" if dpi_ok else "WARN",
            detail=f"{profile.dpi} DPI " + ("(Chuẩn 160)" if dpi_ok else "(Khuyến nghị 160 DPI)")
        ))

        # 3. Connection & Adapter Initialization
        adapter = None
        t_start = time.time()
        try:
            adapter = self.device_adapter_factory(profile)
            conn_latency_ms = (time.time() - t_start) * 1000
            checks.append(CheckResult(
                name="Kết nối thiết bị",
                status="PASS",
                detail=f"Kết nối thành công qua {profile.device_type} ({conn_latency_ms:.0f}ms)"
            ))
        except Exception as e:
            checks.append(CheckResult(
                name="Kết nối thiết bị",
                status="FAIL",
                detail=f"Không thể kết nối {profile.device_id}: {e}"
            ))
            return HealthReport(
                profile_id=profile.id,
                profile_name=profile.name,
                overall_status="UNHEALTHY",
                checks=checks
            )

        # 4. Screen Capture Capability
        try:
            if hasattr(adapter, "capture_game_area"):
                frame = adapter.capture_game_area()
                if frame is not None and frame.size > 0:
                    h, w = frame.shape[:2]
                    checks.append(CheckResult(
                        name="Chụp màn hình",
                        status="PASS",
                        detail=f"Khung hình hợp lệ: {w}x{h} px"
                    ))
                else:
                    checks.append(CheckResult(
                        name="Chụp màn hình",
                        status="FAIL",
                        detail="Khung hình rỗng hoặc None"
                    ))
            else:
                checks.append(CheckResult(
                    name="Chụp màn hình",
                    status="WARN",
                    detail="Adapter không hỗ trợ capture_game_area trực tiếp"
                ))
        except Exception as e:
            checks.append(CheckResult(
                name="Chụp màn hình",
                status="FAIL",
                detail=f"Lỗi chụp màn hình: {e}"
            ))

        # 5. Input Tap & Responsiveness Benchmark
        try:
            if hasattr(adapter, "click"):
                t_tap = time.time()
                adapter.click(10, 10)
                tap_latency_ms = (time.time() - t_tap) * 1000
                checks.append(CheckResult(
                    name="Độ phản hồi cảm ứng",
                    status="PASS" if tap_latency_ms < 500 else "WARN",
                    detail=f"Độ trễ phản hồi: {tap_latency_ms:.0f}ms"
                ))
            else:
                checks.append(CheckResult(
                    name="Độ phản hồi cảm ứng",
                    status="WARN",
                    detail="Adapter không có phương thức click"
                ))
        except Exception as e:
            checks.append(CheckResult(
                name="Độ phản hồi cảm ứng",
                status="FAIL",
                detail=f"Lỗi gửi lệnh cảm ứng: {e}"
            ))

        # Evaluate Overall Status
        has_fail = any(c.status == "FAIL" for c in checks)
        has_warn = any(c.status == "WARN" for c in checks)

        if has_fail:
            overall = "UNHEALTHY"
        elif has_warn:
            overall = "WARNING"
        else:
            overall = "HEALTHY"

        return HealthReport(
            profile_id=profile.id,
            profile_name=profile.name,
            overall_status=overall,
            checks=checks
        )

    def check_all_profiles(self) -> List[HealthReport]:
        """Runs health checks for all registered profiles."""
        profiles = self.profile_service.list_profiles()
        return [self.check_profile(p.id) for p in profiles]

    def _default_factory(self, profile: Profile) -> Any:
        if profile.device_type == "PHONE":
            from phone_farm_adapter import PhoneFarmAdapter
            return PhoneFarmAdapter(device_serial=profile.device_id)
        else:
            from ldplayer_adapter import LDPlayerAdapter
            return LDPlayerAdapter(instance_name=profile.device_id)
