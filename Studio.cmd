@echo off
setlocal
cd /d "%~dp0"
if not exist ".runtime\studio-ready" (
    call Installer.cmd
    if errorlevel 1 exit /b 1
)
"venv\Scripts\python.exe" -B rve_studio.py
if errorlevel 1 pause
