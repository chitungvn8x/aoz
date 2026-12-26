@echo off
setlocal
cd /d "%~dp0"

set "AOZ_REMOTE=https://github.com/chitungvn8x/aoz.git"
set "AOZ_BRANCH=integration/aoz-phone-farm"
set "AOZ_ROOT=%~dp0"

where git >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Git is not installed or not found in PATH.
    echo Please install Git for Windows and ensure git.exe is in PATH.
    pause
    exit /b 1
)

if exist "%AOZ_ROOT%.git" goto :update

rem ---------------------------------------------------------------------------
rem No .git here (code was copied/unzipped instead of cloned).
rem Turn this folder into a Git checkout in place. Files tracked by Git are
rem replaced with the version from GitHub; ignored/untracked files such as
rem data\, logs\, *.enc and .venv\ are left untouched.
rem Everything runs inside one ( ) block because the checkout may rewrite
rem this .bat file while it is running.
rem ---------------------------------------------------------------------------
echo [AOZ Update] "%AOZ_ROOT%" is not a Git repository yet.
echo It will be linked to %AOZ_REMOTE% (branch %AOZ_BRANCH%).
echo Code files will be replaced by the GitHub version.
echo data\, logs\, .venv\ and *.enc files are kept.
choice /C YN /M "Continue"
if errorlevel 2 exit /b 1

(
    git init -q "%AOZ_ROOT%."
    git remote remove origin >nul 2>nul
    git remote add origin "%AOZ_REMOTE%"
    echo [AOZ Update] Fetching origin...
    git fetch origin
    if errorlevel 1 (
        echo [ERROR] git fetch failed. Check network access and GitHub login.
        pause
        exit /b 1
    )
    git checkout -f -B %AOZ_BRANCH% --track origin/%AOZ_BRANCH%
    if errorlevel 1 (
        echo [ERROR] git checkout of %AOZ_BRANCH% failed.
        pause
        exit /b 1
    )
    echo [AOZ Update] Folder is now a Git checkout of %AOZ_BRANCH%.
    if exist "%AOZ_ROOT%.venv\Scripts\python.exe" (
        echo [AOZ Update] Updating Python dependencies...
        "%AOZ_ROOT%.venv\Scripts\python.exe" -m pip install -r "%AOZ_ROOT%requirements.txt"
        "%AOZ_ROOT%.venv\Scripts\python.exe" "%AOZ_ROOT%adb_tools.py"
        git log --oneline -1
        pause
        exit /b 0
    )
    echo [AOZ Update] No .venv found. Running first-time setup...
    call "%AOZ_ROOT%setup_windows.bat"
    exit /b
)

:update
rem Single ( ) block: "git pull" may rewrite this .bat file while it runs.
(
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
        echo Local changes may be blocking the switch. Run "git status" in "%AOZ_ROOT%".
        pause
        exit /b 1
    )
    echo [AOZ Update] Pulling latest changes from origin %AOZ_BRANCH%...
    git pull --ff-only origin %AOZ_BRANCH%
    if errorlevel 1 (
        echo [ERROR] git pull failed. Local commits or changes conflict with origin.
        echo Run "git status" in "%AOZ_ROOT%" to inspect.
        pause
        exit /b 1
    )
    if exist "%AOZ_ROOT%.venv\Scripts\python.exe" (
        echo [AOZ Update] Updating Python dependencies...
        "%AOZ_ROOT%.venv\Scripts\python.exe" -m pip install -r "%AOZ_ROOT%requirements.txt"
        if errorlevel 1 (
            echo [ERROR] Failed to install updated dependencies from requirements.txt.
            pause
            exit /b 1
        )
        echo.
        echo [AOZ Update] Update complete! Current version:
        "%AOZ_ROOT%.venv\Scripts\python.exe" "%AOZ_ROOT%adb_tools.py"
        git log --oneline -1
        pause
        exit /b 0
    )
    echo [AOZ Update] No .venv found. Running first-time setup...
    call "%AOZ_ROOT%setup_windows.bat"
    exit /b
)
