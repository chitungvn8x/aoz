@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

echo [AOZ Setup] Checking Python installation...
where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python is not installed or not found in PATH.
    echo [LOI] May tinh chua cai Python hoac chua them Python vao PATH.
    echo Please install Python 3.10+ and check "Add Python to PATH".
    pause
    exit /b 1
)

if not exist "%~dp0.venv\Scripts\python.exe" (
    echo [AOZ Setup] Creating virtual environment ^(.venv^)...
    python -m venv "%~dp0.venv"
    if errorlevel 1 (
        echo [ERROR] Failed to create virtual environment .venv.
        pause
        exit /b 1
    )
) else (
    echo [AOZ Setup] Virtual environment .venv already exists.
)

echo [AOZ Setup] Upgrading pip...
"%~dp0.venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 (
    echo [WARNING] Could not upgrade pip. Continuing with existing pip...
)

echo [AOZ Setup] Installing dependencies from requirements.txt...
"%~dp0.venv\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 (
    echo [ERROR] Failed to install dependencies from requirements.txt.
    pause
    exit /b 1
)

echo [AOZ Setup] Installing the app's own ADB ^(platform-tools^)...
"%~dp0.venv\Scripts\python.exe" "%~dp0adb_tools.py"

echo [AOZ Setup] Creating Desktop shortcut...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $ws = New-Object -ComObject WScript.Shell; $sc = $ws.CreateShortcut([Environment]::GetFolderPath('Desktop') + '\AOZ Desktop.lnk'); $sc.TargetPath = '%~dp0run_desktop.bat'; $sc.WorkingDirectory = '%~dp0'; $sc.Save() } catch { }" >nul 2>nul

echo.
echo [AOZ Setup] Setup complete!
echo You can now launch the application via run_desktop.bat or the "AOZ Desktop" shortcut on your Desktop.
pause