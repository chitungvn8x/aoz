@echo off
setlocal
cd /d "%~dp0"
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" app_desktop.py %*
) else (
    echo [.venv not found. Please run install_aoz.bat first.]
    pause
)
