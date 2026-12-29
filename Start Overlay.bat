@echo off
cd /d "%~dp0"
python -c "import keyboard, PIL" 2>nul || python -m pip install keyboard pillow
start "" pythonw overlay.py
