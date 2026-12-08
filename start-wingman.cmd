@echo off
rem Starts the personal Wingman AI Core build. Close this window (or Ctrl+C) to stop it.
cd /d "%~dp0"
"%~dp0venv\Scripts\python.exe" main.py
pause
