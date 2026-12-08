@echo off
rem Starts the personal Wingman AI Core build. Close this window (or Ctrl+C) to stop it.
cd /d "%~dp0"

rem Everything Wingman puts on a graphics card (speech recognition, the helper
rem model for memory and summaries) goes to the RTX 3060 only, so the
rem RTX 4080 SUPER stays free for the game. Same hardware ID as in
rem start-local-model.cmd. Remove this line to let Wingman pick a card itself.
set "CUDA_VISIBLE_DEVICES=GPU-a27afe8f-2809-710e-7ef4-1af68b3e4834"

"%~dp0venv\Scripts\python.exe" main.py
pause
