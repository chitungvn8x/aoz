@echo off
setlocal
cd /d "%~dp0"

where git >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Git is not installed or not found in PATH.
    echo Please install Git for Windows and ensure git.exe is in PATH.
    pause
    exit /b 1
)

if not exist "%~dp0.git" (
    echo [ERROR] .git directory not found in "%~dp0".
    echo Please run this script inside a valid AOZ Git repository/worktree.
    pause
    exit /b 1
)

echo [AOZ Update] Pulling latest changes from origin integration/aoz-phone-farm...
git pull origin integration/aoz-phone-farm
if errorlevel 1 (
    echo [ERROR] git pull failed. Please resolve any conflicts or check your network connection.
    pause
    exit /b 1
)

if exist "%~dp0.venv\Scripts\python.exe" (
    echo [AOZ Update] Updating Python dependencies...
    "%~dp0.venv\Scripts\python.exe" -m pip install -r "%~dp0requirements.txt"
    if errorlevel 1 (
        echo [ERROR] Failed to install updated dependencies from requirements.txt.
        pause
        exit /b 1
    )
)

echo.
echo [AOZ Update] Update complete!
pause