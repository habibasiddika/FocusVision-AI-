#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if ! python3 -c "import tkinter" >/dev/null 2>&1; then
    echo "Python Tk support is missing. Run:  sudo apt install python3-venv python3-tk"
    exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
    echo "First run: creating the virtual environment (.venv)..."
    python3 -m venv .venv
    NEED_SETUP=1
fi

if [ "${1:-}" = "--setup" ] || [ "${NEED_SETUP:-0}" = "1" ]; then
    echo "Installing packages from requirements.txt ..."
    .venv/bin/python -m pip install --upgrade pip
    .venv/bin/python -m pip install -r requirements.txt
fi

exec .venv/bin/python main.py
