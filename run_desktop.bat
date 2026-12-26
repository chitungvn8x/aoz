@echo off
setlocal
cd /d "%~dp0"

if exist "%~dp0.venv\Scripts\python.exe" (
    if not exist "%~dp0platform-tools\adb.exe" "%~dp0.venv\Scripts\python.exe" "%~dp0adb_tools.py"
    "%~dp0.venv\Scripts\python.exe" "%~dp0app_desktop.py" %*
) else (
    echo [.venv not found. Please run setup_windows.bat first.]
    pause
    exit /b 1
)