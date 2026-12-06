@echo off
title J.A.R.V.I.S.
rem Textgespräch mit J.A.R.V.I.S. im Terminal.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Bitte zuerst scripts\setup_windows.ps1 ausfuehren.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m jarvis chat -v
