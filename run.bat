@echo off
cd /d "%~dp0"

set NEED_SETUP=0
if /i "%1"=="setup" set NEED_SETUP=1

if not exist ".venv\Scripts\python.exe" (
    echo First run: creating the virtual environment .venv ...
    py -3 -m venv .venv
    if errorlevel 1 python -m venv .venv
    if not exist ".venv\Scripts\python.exe" goto no_python
    set NEED_SETUP=1
)

if "%NEED_SETUP%"=="1" (
    echo Installing packages from requirements.txt ...
    ".venv\Scripts\python.exe" -m pip install --upgrade pip
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto install_failed
)

".venv\Scripts\python.exe" main.py
if errorlevel 1 pause
exit /b 0

:no_python
echo Python 3 was not found. Install Python from https://www.python.org/downloads/ and tick "Add python.exe to PATH", then run this file again.
pause
exit /b 1

:install_failed
echo Package installation failed. Check your internet connection and run: run.bat setup
pause
exit /b 1
