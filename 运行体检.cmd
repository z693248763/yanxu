@echo off
cd /d "%~dp0"
".venv-rag\Scripts\python.exe" -X utf8 scripts\run_harness.py
pause
