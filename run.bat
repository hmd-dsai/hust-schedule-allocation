@echo off
REM Double-click this file (Windows) to run the HUST Schedule Allocator.
REM Safe to move/copy the whole project folder anywhere - this always finds its
REM own files regardless of where it's launched from.

cd /d "%~dp0"

if not exist ".venv" (
    echo First-time setup: creating virtual environment...
    python -m venv .venv
    if errorlevel 1 (
        echo Failed to create a virtual environment. Is Python 3.11+ installed and on PATH?
        pause
        exit /b 1
    )
)

call .venv\Scripts\activate.bat

REM Let pip itself check requirements.txt - it reads the package list and version
REM pins directly (nothing hardcoded here), and correctly handles version
REM mismatches too. This is a fast, fully local no-op (no network needed) when
REM everything's already satisfied, so it's safe to run on every launch.
echo Checking dependencies ^(installs/updates anything missing - may take a minute the first time^)...
pip install -r requirements.txt --disable-pip-version-check
if errorlevel 1 (
    echo Failed to install dependencies. Check your internet connection and try again.
    pause
    exit /b 1
)

echo.
echo Running the schedule allocator...
echo.
python script\main.py %*

echo.
pause
