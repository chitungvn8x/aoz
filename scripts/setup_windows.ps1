[CmdletBinding()]
param(
    [switch]$SkipVenv,
    [switch]$SkipAdbDownload,
    [switch]$RunVerification = $true,
    [switch]$RunSmokeTest = $true,
    [switch]$LaunchApp,
    [string]$PythonExe
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$env:PYTHONUTF8 = "1"
$env:PIP_DISABLE_PIP_VERSION_CHECK = "1"
$env:PIP_NO_INPUT = "1"

try {
    $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
} catch {
    # Encoding setup is best-effort on older PowerShell hosts.
}

$RepoRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$VenvRoot = Join-Path $RepoRoot ".venv"
$VenvPython = Join-Path $VenvRoot "Scripts\python.exe"
$Requirements = @(
    (Join-Path $RepoRoot "requirements.txt"),
    (Join-Path $RepoRoot "requirements_desktop.txt")
)
$PytestTemp = Join-Path $RepoRoot ".tmp_pytest"

function Write-Step([string]$Message) { Write-Host "`n==> $Message" -ForegroundColor Cyan }
function Write-Pass([string]$Message) { Write-Host "[PASS] $Message" -ForegroundColor Green }
function Write-Warn([string]$Message) { Write-Host "[WARN] $Message" -ForegroundColor Yellow }

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string[]]$ArgumentList,
        [Parameter(Mandatory = $true)][string]$Description
    )
    & $FilePath @ArgumentList
    if ($LASTEXITCODE -ne 0) {
        throw "$Description failed with exit code $LASTEXITCODE."
    }
}

function Get-CompatiblePython {
    param([string]$RequestedPython)

    $candidates = [System.Collections.Generic.List[object]]::new()
    if ($RequestedPython) {
        $candidates.Add([pscustomobject]@{ Exe = $RequestedPython; Prefix = @(); Label = "-PythonExe" })
    } else {
        if ($env:VIRTUAL_ENV) {
            $candidates.Add([pscustomobject]@{
                Exe = (Join-Path $env:VIRTUAL_ENV "Scripts\python.exe"); Prefix = @(); Label = "active virtual environment"
            })
        }
        $candidates.Add([pscustomobject]@{ Exe = "python.exe"; Prefix = @(); Label = "PATH python.exe" })
        foreach ($minor in 13..10) {
            $candidates.Add([pscustomobject]@{ Exe = "py.exe"; Prefix = @("-3.$minor"); Label = "py.exe -3.$minor" })
        }
        $candidates.Add([pscustomobject]@{ Exe = "py.exe"; Prefix = @("-3"); Label = "py.exe -3" })
        foreach ($minor in 13..10) {
            $candidates.Add([pscustomobject]@{
                Exe = (Join-Path $env:LOCALAPPDATA "Programs\Python\Python3$minor\python.exe")
                Prefix = @()
                Label = "per-user Python 3.$minor"
            })
            $candidates.Add([pscustomobject]@{
                Exe = "C:\Program Files\Python3$minor\python.exe"
                Prefix = @()
                Label = "system Python 3.$minor"
            })
        }
    }

    $probe = "import sys; print(str(sys.version_info.major)+'.'+str(sys.version_info.minor)+'|'+str(64 if sys.maxsize > 2**32 else 32)+'|'+sys.executable)"
    foreach ($candidate in $candidates) {
        try {
            $result = & $candidate.Exe @($candidate.Prefix) -c $probe 2>$null
            if ($LASTEXITCODE -ne 0 -or -not $result) { continue }
            $parts = ([string]($result | Select-Object -Last 1)).Trim().Split("|", 3)
            if ($parts.Count -ne 3) { continue }
            $version = [version]$parts[0]
            if ($version.Major -eq 3 -and $version.Minor -ge 10 -and $version.Minor -le 13 -and $parts[1] -eq "64") {
                return [pscustomobject]@{
                    Path = [IO.Path]::GetFullPath($parts[2])
                    Version = $parts[0]
                    Label = $candidate.Label
                }
            }
        } catch {
            continue
        }
    }

    if ($RequestedPython) {
        throw "The interpreter supplied with -PythonExe is unavailable or is not 64-bit Python 3.10-3.13: $RequestedPython"
    }
    throw @"
No compatible 64-bit Python was found. Install Python 3.10-3.13 from:
  https://www.python.org/downloads/windows/
During installation, select 'Add python.exe to PATH', then run install_aoz.bat again.
"@
}

function Add-LocalGitExcludes {
    if (-not (Get-Command git.exe -ErrorAction SilentlyContinue)) { return }
    $excludePath = (& git.exe -C $RepoRoot rev-parse --git-path info/exclude 2>$null | Select-Object -Last 1)
    if ($LASTEXITCODE -ne 0 -or -not $excludePath) { return }
    if (-not [IO.Path]::IsPathRooted($excludePath)) { $excludePath = Join-Path $RepoRoot $excludePath }
    $excludePath = [IO.Path]::GetFullPath($excludePath)
    $excludeDirectory = Split-Path -Parent $excludePath
    [IO.Directory]::CreateDirectory($excludeDirectory) | Out-Null
    $existing = if (Test-Path -LiteralPath $excludePath) { Get-Content -LiteralPath $excludePath } else { @() }
    foreach ($entry in @("/.venv/", "/.tmp_pytest/", "/tools/platform-tools/")) {
        if ($existing -notcontains $entry) {
            [IO.File]::AppendAllText($excludePath, "$entry`r`n", [Text.UTF8Encoding]::new($false))
        }
    }
}

function Get-RequirementsFingerprint {
    param([string]$Interpreter)
    $material = [System.Collections.Generic.List[string]]::new()
    foreach ($requirement in $Requirements) {
        $material.Add((Get-FileHash -Algorithm SHA256 -LiteralPath $requirement).Hash)
    }
    $material.Add((Get-FileHash -Algorithm SHA256 -LiteralPath $PSCommandPath).Hash)
    $identity = & $Interpreter -c "import platform,sys; print(sys.executable); print(platform.python_version())"
    if ($LASTEXITCODE -ne 0) { throw "Could not identify the selected Python interpreter." }
    $material.Add(($identity -join "|"))
    $bytes = [Text.Encoding]::UTF8.GetBytes(($material -join "|"))
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return ([BitConverter]::ToString($sha.ComputeHash($bytes))).Replace("-", "") }
    finally { $sha.Dispose() }
}

try {
    Set-Location -LiteralPath $RepoRoot
    Add-LocalGitExcludes

    Write-Step "System preflight"
    if (-not [Environment]::Is64BitOperatingSystem) {
        throw "AOZ requires a 64-bit Windows operating system."
    }
    Write-Pass "64-bit Windows detected"

    $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($RepoRoot))
    $freeGB = [Math]::Round($drive.AvailableFreeSpace / 1GB, 2)
    if ($drive.AvailableFreeSpace -lt 3GB) {
        throw "At least 3 GB of free disk space is required; drive $($drive.Name) has $freeGB GB free."
    }
    Write-Pass "$freeGB GB free on drive $($drive.Name)"

    $vcRuntimeKey = "HKLM:\SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"
    $vcRuntimeDll = Join-Path $env:WINDIR "System32\vcruntime140.dll"
    if ((Test-Path $vcRuntimeKey) -or (Test-Path -LiteralPath $vcRuntimeDll)) {
        Write-Pass "Microsoft Visual C++ 2015-2022 x64 Runtime detected"
    } else {
        Write-Warn "Microsoft Visual C++ 2015-2022 x64 Runtime was not detected. Install it from https://aka.ms/vs/17/release/vc_redist.x64.exe"
    }

    $gitCommand = Get-Command git.exe -ErrorAction SilentlyContinue
    if ($gitCommand) {
        $gitVersion = (& $gitCommand.Source --version 2>$null | Select-Object -Last 1)
        Write-Pass "Git detected: $gitVersion"
    } else {
        Write-Warn "Git was not found on PATH. AOZ can run, but Git is recommended for updates."
    }

    Write-Step "Python and dependencies"
    $selected = Get-CompatiblePython -RequestedPython $PythonExe
    Write-Pass "Selected 64-bit Python $($selected.Version): $($selected.Path)"

    if ($SkipVenv) {
        $RuntimePython = $selected.Path
        $RuntimeVersion = $selected.Version
        Write-Warn "-SkipVenv selected; packages will be checked/installed in the selected Python environment."
    } else {
        if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
            if (Test-Path -LiteralPath $VenvRoot) {
                throw "The existing .venv is incomplete. Move or remove '$VenvRoot', then rerun the installer."
            }
            Write-Host "Creating virtual environment at $VenvRoot ..."
            Invoke-Checked -FilePath $selected.Path -ArgumentList @("-m", "venv", $VenvRoot) -Description "Virtual environment creation"
        } else {
            Write-Pass "Existing virtual environment found"
        }
        $venvSelected = Get-CompatiblePython -RequestedPython $VenvPython
        $RuntimePython = $venvSelected.Path
        $RuntimeVersion = $venvSelected.Version
    }

    $fingerprint = Get-RequirementsFingerprint -Interpreter $RuntimePython
    $stampPath = if ($SkipVenv) { $null } else { Join-Path $VenvRoot ".aoz-requirements.sha256" }
    $dependenciesReady = $false
    if ($stampPath -and (Test-Path -LiteralPath $stampPath)) {
        $savedFingerprint = (Get-Content -Raw -LiteralPath $stampPath).Trim()
        if ($savedFingerprint -eq $fingerprint) {
            & $RuntimePython -m pip check *> $null
            $pipCheckPassed = ($LASTEXITCODE -eq 0)
            & $RuntimePython -c "import PyQt6.QtWebEngineWidgets, cv2, easyocr, torch, torchvision, pytest, pytestqt" *> $null
            $dependenciesReady = $pipCheckPassed -and ($LASTEXITCODE -eq 0)
        }
    }

    if ($dependenciesReady) {
        Write-Pass "Python dependencies are already current"
    } else {
        Write-Host "Updating pip, setuptools, and wheel ..."
        Invoke-Checked -FilePath $RuntimePython -ArgumentList @("-m", "pip", "install", "--upgrade", "--quiet", "pip", "setuptools", "wheel") -Description "Python packaging-tool upgrade"
        $installRequirements = $Requirements
        $temporaryRequirement = $null
        if ([int]$RuntimeVersion.Split(".")[1] -eq 13) {
            # NumPy 1.26 is the final pre-2.0 release and has no CPython 3.13
            # Windows wheel. Preserve the repository pin on Python <= 3.12 and
            # use the first NumPy line with official 3.13 wheel support here.
            $temporaryRequirement = Join-Path $RepoRoot (".aoz-requirements-py313-" + [guid]::NewGuid().ToString("N") + ".txt")
            $requirementText = Get-Content -Raw -LiteralPath $Requirements[0]
            $requirementText = $requirementText.Replace(
                "numpy>=1.26.0,<2.0.0",
                "numpy>=1.26.0,<2.0.0; python_version < '3.13'`r`nnumpy>=2.1.0,<3.0.0; python_version >= '3.13'"
            )
            [IO.File]::WriteAllText($temporaryRequirement, $requirementText, [Text.UTF8Encoding]::new($false))
            $installRequirements = @($temporaryRequirement, $Requirements[1])
            Write-Warn "Python 3.13 detected; using NumPy 2.x because NumPy 1.26 does not publish Python 3.13 wheels."
        }
        try {
            foreach ($requirement in $installRequirements) {
                $requirementLabel = if ($requirement -eq $temporaryRequirement) { "requirements.txt (Python 3.13 compatible)" } else { Split-Path -Leaf $requirement }
                Write-Host "Installing $requirementLabel (PyTorch downloads can take several minutes) ..."
                Invoke-Checked -FilePath $RuntimePython -ArgumentList @("-m", "pip", "install", "--quiet", "--requirement", $requirement) -Description "Installation of $requirementLabel"
            }
        } finally {
            if ($temporaryRequirement -and (Test-Path -LiteralPath $temporaryRequirement)) {
                Remove-Item -LiteralPath $temporaryRequirement -Force
            }
        }
        Invoke-Checked -FilePath $RuntimePython -ArgumentList @("-m", "pip", "install", "--quiet", "pytest", "pytest-qt") -Description "smoke-test tooling installation"
        Invoke-Checked -FilePath $RuntimePython -ArgumentList @("-m", "pip", "check") -Description "Python dependency consistency check"
        if ($stampPath) {
            [IO.File]::WriteAllText($stampPath, "$fingerprint`r`n", [Text.UTF8Encoding]::new($false))
        }
        Write-Pass "Python dependencies installed and validated"
    }

    Write-Step "ADB discovery"
    $adbOutput = & $RuntimePython -c "from aooutils.portability import discover_adb_path; print(discover_adb_path() or '')"
    if ($LASTEXITCODE -ne 0) { throw "AOZ ADB discovery failed." }
    $adbPath = ([string]($adbOutput | Select-Object -Last 1)).Trim()
    $bundledAdb = Join-Path $RepoRoot "tools\platform-tools\adb.exe"

    if (-not $adbPath -and (Test-Path -LiteralPath $bundledAdb -PathType Leaf)) {
        $adbPath = (Resolve-Path -LiteralPath $bundledAdb).Path
    }
    if (-not $adbPath) {
        if ($SkipAdbDownload) {
            throw "ADB was not discovered and -SkipAdbDownload was selected. Install ADB or set AOZ_ADB_PATH, then rerun."
        }
        Write-Host "ADB was not found; downloading official Android SDK Platform-Tools ..."
        $downloadRoot = Join-Path ([IO.Path]::GetTempPath()) ("aoz-platform-tools-" + [guid]::NewGuid().ToString("N"))
        $zipPath = Join-Path $downloadRoot "platform-tools.zip"
        $extractPath = Join-Path $downloadRoot "extracted"
        try {
            [IO.Directory]::CreateDirectory($extractPath) | Out-Null
            [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
            Invoke-WebRequest -UseBasicParsing -Uri "https://dl.google.com/android/repository/platform-tools-latest-windows.zip" -OutFile $zipPath
            Expand-Archive -LiteralPath $zipPath -DestinationPath $extractPath -Force
            $extractedTools = Join-Path $extractPath "platform-tools"
            if (-not (Test-Path -LiteralPath (Join-Path $extractedTools "adb.exe") -PathType Leaf)) {
                throw "The downloaded Platform-Tools archive did not contain adb.exe."
            }
            $bundledDirectory = Split-Path -Parent $bundledAdb
            [IO.Directory]::CreateDirectory($bundledDirectory) | Out-Null
            foreach ($item in Get-ChildItem -Force -LiteralPath $extractedTools) {
                Copy-Item -LiteralPath $item.FullName -Destination (Join-Path $bundledDirectory $item.Name) -Recurse -Force
            }
        } finally {
            if (Test-Path -LiteralPath $downloadRoot) {
                Remove-Item -LiteralPath $downloadRoot -Recurse -Force
            }
        }
        $adbPath = (Resolve-Path -LiteralPath $bundledAdb).Path
        Write-Pass "Official Platform-Tools downloaded to $adbPath"
    }

    $adbPath = (Resolve-Path -LiteralPath $adbPath).Path
    $env:AOZ_ADB_PATH = $adbPath
    try {
        [Environment]::SetEnvironmentVariable("AOZ_ADB_PATH", $adbPath, [EnvironmentVariableTarget]::User)
        Write-Pass "AOZ_ADB_PATH persisted for the current Windows user"
    } catch {
        Write-Warn "Could not persist AOZ_ADB_PATH for the current user: $($_.Exception.Message)"
    }
    Invoke-Checked -FilePath $adbPath -ArgumentList @("version") -Description "ADB version check"
    Write-Host "Connected Android devices:"
    $deviceOutput = @(& $adbPath devices -l)
    if ($LASTEXITCODE -ne 0) { throw "ADB device enumeration failed with exit code $LASTEXITCODE." }
    $deviceOutput | ForEach-Object { Write-Host $_ }
    $attachedDevices = @($deviceOutput | Where-Object { $_.Trim() -and $_ -notmatch "^List of devices attached" })
    if ($attachedDevices.Count -eq 0) {
        Write-Warn "No physical or emulator devices are currently attached."
    }

    Write-Step "Qt WebEngine and portable runtime"
    Invoke-Checked -FilePath $RuntimePython -ArgumentList @("-c", "from aooutils.portability import setup_portable_runtime; print(setup_portable_runtime())") -Description "Portable runtime setup"
    Write-Pass "Portable runtime discovery completed"

    if ($RunVerification) {
        Write-Step "Clean-install verification"
        Invoke-Checked -FilePath $RuntimePython -ArgumentList @((Join-Path $PSScriptRoot "verify_clean_install.py")) -Description "Clean-install verification"
    } else {
        Write-Warn "Clean-install verification skipped by request"
    }

    if ($RunSmokeTest) {
        Write-Step "Installer smoke tests"
        try {
            Invoke-Checked -FilePath $RuntimePython -ArgumentList @("-m", "pytest", (Join-Path $RepoRoot "tests\test_storage_migration.py"), "--basetemp=$PytestTemp", "-q") -Description "Storage migration smoke test"
            Invoke-Checked -FilePath $RuntimePython -ArgumentList @("-m", "pytest", (Join-Path $RepoRoot "tests\desktop\test_scheduler_e2e_mock.py"), "--basetemp=$PytestTemp", "-q") -Description "Desktop scheduler smoke test"
        } finally {
            if (Test-Path -LiteralPath $PytestTemp) {
                Remove-Item -LiteralPath $PytestTemp -Recurse -Force
            }
        }
    } else {
        Write-Warn "Smoke tests skipped by request"
    }

    Write-Host "`n[PASS] AOZ INSTALL VERIFIED ON CURRENT MACHINE" -ForegroundColor Green
    Write-Host "Run AOZ with:"
    Write-Host "  run_desktop.bat"
    Write-Host "  $RuntimePython app_desktop.py"

    if ($LaunchApp) {
        Write-Step "Launching AOZ Desktop"
        Start-Process -FilePath $RuntimePython -ArgumentList @((Join-Path $RepoRoot "app_desktop.py")) -WorkingDirectory $RepoRoot
    }
} catch {
    Write-Host "`n[FAIL] AOZ setup did not complete: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
} finally {
    Set-Location -LiteralPath $RepoRoot
}
