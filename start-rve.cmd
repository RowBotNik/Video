@echo off
cd /d "%~dp0"
set "RVE_PYTHON=%~dp0venv\Scripts\python.exe"
set "RVE_FFMPEG=ffmpeg"
set "PYTHONIOENCODING=utf-8"
"%RVE_PYTHON%" "REAL-Video-Enhancer.py"
if errorlevel 1 pause
