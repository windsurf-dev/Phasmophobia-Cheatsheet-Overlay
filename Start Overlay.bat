@echo off
cd /d "%~dp0"
python -c "import keyboard" 2>nul || python -m pip install keyboard
start "" pythonw overlay.py
