@echo off
setlocal
cd /d "%~dp0"

if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" "%~dp0app_desktop.py" %*
) else (
    echo [.venv not found. Please run setup_windows.bat first.]
    pause
    exit /b 1
)