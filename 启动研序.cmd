@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist ".venv-rag\Scripts\python.exe" (
  where py >nul 2>nul
  if errorlevel 1 (
    python -m venv .venv-rag
  ) else (
    py -3 -m venv .venv-rag
  )
  if errorlevel 1 goto fail
)
".venv-rag\Scripts\python.exe" -c "import requests,numpy,fitz,PIL,pptx,tokenizers,onnxruntime" 2>nul
if errorlevel 1 (
  ".venv-rag\Scripts\python.exe" -m pip install -r requirements-yanxu.txt
  if errorlevel 1 goto fail
)
".venv-rag\Scripts\python.exe" scripts\start_yanxu.py
if errorlevel 1 goto fail
exit /b 0
:fail
echo Please install Python 3.12 x64 and check your connection or port.
pause
exit /b 1
