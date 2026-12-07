@echo off
title J.A.R.V.I.S.
rem Startet J.A.R.V.I.S. mit Sprachsteuerung (Wake Word "Hey Jarvis") und oeffnet das HUD im Browser.
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Bitte zuerst scripts\setup_windows.ps1 ausfuehren.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m jarvis serve --open --voice
pause
