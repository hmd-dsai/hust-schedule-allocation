#!/bin/bash
# Double-click this file (Mac/Linux) to run the HUST Schedule Allocator.
# Safe to move/copy the whole project folder anywhere - this always finds its
# own files regardless of where it's launched from.

cd "$(dirname "$0")" || exit 1

if [ ! -d ".venv" ]; then
    echo "First-time setup: creating virtual environment..."
    python3 -m venv .venv || {
        echo "Failed to create a virtual environment. Is Python 3.11+ installed?"
        read -p "Press Enter to close..."
        exit 1
    }
fi

source .venv/bin/activate

# Let pip itself check requirements.txt - it reads the package list and version
# pins directly (nothing hardcoded here), and correctly handles version
# mismatches too. This is a fast, fully local no-op (no network needed) when
# everything's already satisfied, so it's safe to run on every launch.
echo "Checking dependencies (installs/updates anything missing - may take a minute the first time)..."
pip install -r requirements.txt --disable-pip-version-check || {
    echo "Failed to install dependencies. Check your internet connection and try again."
    read -p "Press Enter to close..."
    exit 1
}

echo ""
echo "Running the schedule allocator..."
echo ""
python script/main.py "$@"

echo ""
read -p "Press Enter to close this window..."
