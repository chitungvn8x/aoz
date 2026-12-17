@echo off
setlocal
cd /d "%~dp0"

set "AOZ_REMOTE=https://github.com/chitungvn8x/aoz.git"
set "AOZ_BRANCH=integration/aoz-phone-farm"

where git >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Git is not installed or not found in PATH.
    echo Please install Git for Windows and ensure git.exe is in PATH.
    pause
    exit /b 1
)

rem --- Locate the repository -------------------------------------------------
rem 1) This folder is the repo (normal case: script inside the repo).
rem 2) Repo is in the "aoz" subfolder (script copied next to it, e.g. D:\AOZ\).
rem 3) No repo yet: clone it into the "aoz" subfolder and run first-time setup.
set "AOZ_REPO="
if exist "%~dp0.git" set "AOZ_REPO=%~dp0"
if not defined AOZ_REPO if exist "%~dp0aoz\.git" set "AOZ_REPO=%~dp0aoz\"

if not defined AOZ_REPO goto :clone
goto :update

:clone
if exist "%~dp0aoz\" (
    dir /b /a "%~dp0aoz" | findstr . >nul && (
        echo [ERROR] Folder "%~dp0aoz" exists but is not a Git repository.
        echo Rename or move that folder, then run this script again.
        pause
        exit /b 1
    )
)
echo [AOZ Update] No AOZ repository found. Cloning %AOZ_BRANCH% into "%~dp0aoz"...
git clone --branch %AOZ_BRANCH% "%AOZ_REMOTE%" "%~dp0aoz"
if errorlevel 1 (
    echo [ERROR] git clone failed. Check network access and GitHub login.
    pause
    exit /b 1
)
echo [AOZ Update] Clone complete. Running first-time setup...
call "%~dp0aoz\setup_windows.bat"
exit /b %errorlevel%

:update
cd /d "%AOZ_REPO%"
echo [AOZ Update] Repository: "%AOZ_REPO%"

echo [AOZ Update] Fetching origin...
git fetch origin
if errorlevel 1 (
    echo [ERROR] git fetch failed. Check network access and GitHub login.
    pause
    exit /b 1
)

git checkout %AOZ_BRANCH%
if errorlevel 1 (
    echo [ERROR] Could not switch to branch %AOZ_BRANCH%.
    echo Local changes may be blocking the switch. Run "git status" in "%AOZ_REPO%".
    pause
    exit /b 1
)

echo [AOZ Update] Pulling latest changes from origin %AOZ_BRANCH%...
git pull --ff-only origin %AOZ_BRANCH%
if errorlevel 1 (
    echo [ERROR] git pull failed. Local commits or changes conflict with origin.
    echo Run "git status" in "%AOZ_REPO%" to inspect.
    pause
    exit /b 1
)

if exist "%AOZ_REPO%.venv\Scripts\python.exe" (
    echo [AOZ Update] Updating Python dependencies...
    "%AOZ_REPO%.venv\Scripts\python.exe" -m pip install -r "%AOZ_REPO%requirements.txt"
    if errorlevel 1 (
        echo [ERROR] Failed to install updated dependencies from requirements.txt.
        pause
        exit /b 1
    )
) else (
    echo [AOZ Update] No .venv found. Running first-time setup...
    call "%AOZ_REPO%setup_windows.bat"
    exit /b %errorlevel%
)

echo.
echo [AOZ Update] Update complete! Current version:
git log --oneline -1
pause
