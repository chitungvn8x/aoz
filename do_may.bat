@echo off
cd /d "%~dp0"
chcp 65001 >nul
if exist ".venv\Scripts\python.exe" (".venv\Scripts\python.exe" do_may.py) else (python do_may.py)
pause
