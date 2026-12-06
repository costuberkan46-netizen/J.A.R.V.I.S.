@echo off
rem Kurzbefehl: in PowerShell im Projektordner z.B.  .\jarvis.cmd doctor   oder   .\jarvis.cmd chat
if not exist "%~dp0.venv\Scripts\python.exe" (
  echo Bitte zuerst scripts\setup_windows.ps1 ausfuehren.
  exit /b 1
)
"%~dp0.venv\Scripts\python.exe" -m jarvis %*
