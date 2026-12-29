@echo off
cd /d "%~dp0"
python -c "import keyboard, mouse, PIL, numpy" 2>nul || python -m pip install keyboard mouse pillow numpy
start "" pythonw overlay.py
