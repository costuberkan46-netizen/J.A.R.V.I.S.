@echo off
title J.A.R.V.I.S.
rem Startet den J.A.R.V.I.S.-Server und öffnet das HUD im Browser.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Bitte zuerst scripts\setup_windows.ps1 ausfuehren.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m jarvis serve --open
pause
