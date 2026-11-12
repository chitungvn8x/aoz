"""Acceptance tests for the Windows installer's missing-ADB bootstrap.

The production ADB-discovery/download block is extracted verbatim from
``scripts/setup_windows.ps1`` and run with a temporary repository root.  This
keeps the test isolated from both a developer's installed ADB and the checkout's
``tools`` directory while still exercising the installer implementation.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[1]
SETUP_SCRIPT = REPO_ROOT / "scripts" / "setup_windows.ps1"
PLATFORM_TOOLS_URL = (
    "https://dl.google.com/android/repository/platform-tools-latest-windows.zip"
)


def _powershell() -> str:
    executable = shutil.which("powershell") or shutil.which("powershell.exe")
    if not executable:
        pytest.skip("Windows PowerShell is required for the installer acceptance test")
    return executable


def _isolated_environment(sandbox: Path) -> dict[str, str]:
    env = os.environ.copy()
    env.pop("AOZ_ADB_PATH", None)
    rejected = ("platform-tools", "adb", "ldplayer", "bluestacks", "nox", "emulator")
    env["PATH"] = os.pathsep.join(
        entry
        for entry in env.get("PATH", "").split(os.pathsep)
        if entry and not any(token in entry.casefold() for token in rejected)
    )
    env["PYTHONPATH"] = str(sandbox)
    return env


def _adb_bootstrap_source() -> str:
    source = SETUP_SCRIPT.read_text(encoding="utf-8-sig")
    assert PLATFORM_TOOLS_URL in source
    match = re.search(
        r"(?ms)^    \$adbOutput = .*?^    \$adbPath = \(Resolve-Path -LiteralPath \$adbPath\)\.Path\s*$",
        source,
    )
    assert match, "Could not locate the production ADB bootstrap block"
    block = match.group(0)
    # The final Resolve-Path belongs to the subsequent persistence/version
    # section.  Keep discovery and download, then report the selected path.
    block = block.rsplit("    $adbPath = (Resolve-Path", 1)[0]
    return block


def _write_discovery_stub(sandbox: Path) -> None:
    package = sandbox / "aooutils"
    package.mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "portability.py").write_text(
        "def discover_adb_path():\n    return None\n", encoding="utf-8"
    )


def _run_bootstrap(
    sandbox: Path,
    *,
    download_override: str = "",
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    _write_discovery_stub(sandbox)
    harness = sandbox / "bootstrap_adb_test.ps1"
    python = Path(os.environ.get("VIRTUAL_ENV", REPO_ROOT / ".venv")) / "Scripts" / "python.exe"
    if not python.is_file():
        python = Path(os.sys.executable)
    harness.write_text(
        "\n".join(
            (
                "$ErrorActionPreference = 'Stop'",
                "$ProgressPreference = 'SilentlyContinue'",
                f"$RepoRoot = '{str(sandbox).replace("'", "''")}'",
                f"$RuntimePython = '{str(python).replace("'", "''")}'",
                "$SkipAdbDownload = $false",
                "function Write-Pass([string]$Message) { Write-Output \"[PASS] $Message\" }",
                download_override,
                _adb_bootstrap_source(),
                "Write-Output \"AOZ_ADB_RESULT=$adbPath\"",
            )
        ),
        encoding="utf-8",
    )
    return subprocess.run(
        [
            _powershell(),
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(harness),
        ],
        cwd=sandbox,
        env=_isolated_environment(sandbox),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def test_missing_adb_downloads_official_platform_tools_and_is_idempotent(tmp_path: Path):
    first = _run_bootstrap(tmp_path)
    combined = first.stdout + first.stderr
    assert first.returncode == 0, combined
    assert "ADB was not found; downloading official Android SDK Platform-Tools" in combined
    assert "Official Platform-Tools downloaded" in combined

    adb = tmp_path / "tools" / "platform-tools" / "adb.exe"
    assert adb.is_file()
    version = subprocess.run(
        [str(adb), "version"], capture_output=True, text=True, timeout=20, check=False
    )
    version_output = version.stdout + version.stderr
    assert version.returncode == 0, version_output
    assert "Android Debug Bridge version" in version_output
    assert re.search(r"(?:Version\s+\d+|version\s+1\.0\.41)", version_output)

    second = _run_bootstrap(
        tmp_path,
        download_override=(
            "function Invoke-WebRequest { "
            "throw 'unexpected re-download of platform-tools' }"
        ),
    )
    second_output = second.stdout + second.stderr
    assert second.returncode == 0, second_output
    assert "unexpected re-download" not in second_output
    assert "downloading official Android SDK Platform-Tools" not in second_output
    assert f"AOZ_ADB_RESULT={adb}" in second_output


def test_http_download_error_is_clean_and_leaves_no_partial_package(tmp_path: Path):
    result = _run_bootstrap(
        tmp_path,
        download_override=(
            "function Invoke-WebRequest { param([switch]$UseBasicParsing, $Uri, $OutFile); "
            "[IO.File]::WriteAllText($OutFile, 'partial'); "
            "throw 'simulated HTTPS download failure' }"
        ),
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "simulated HTTPS download failure" in output
    assert not (tmp_path / "tools" / "platform-tools" / "adb.exe").exists()
    assert not list(tmp_path.rglob("platform-tools.zip"))


def test_corrupted_zip_is_rejected_cleanly(tmp_path: Path):
    result = _run_bootstrap(
        tmp_path,
        download_override=(
            "function Invoke-WebRequest { param([switch]$UseBasicParsing, $Uri, $OutFile); "
            "[IO.File]::WriteAllBytes($OutFile, [Text.Encoding]::UTF8.GetBytes('not a zip')) }"
        ),
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "archive" in output.casefold() or "zip" in output.casefold()
    assert not (tmp_path / "tools" / "platform-tools" / "adb.exe").exists()
    assert not list(tmp_path.rglob("platform-tools.zip"))
