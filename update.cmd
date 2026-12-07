@echo off
title J.A.R.V.I.S. Update
rem Holt die neueste Version von GitHub und prueft sie mit den Tests.
cd /d "%~dp0"
where git >nul 2>nul || (echo Git ist nicht installiert. Siehe README, Abschnitt "Aktualisieren". & pause & exit /b 1)
if not exist .git (echo Dieser Ordner wurde nicht mit Git geholt. Siehe README, Abschnitt "Aktualisieren". & pause & exit /b 1)
if not exist .venv\Scripts\python.exe (echo Bitte zuerst scripts\setup_windows.ps1 ausfuehren. & pause & exit /b 1)
git pull --ff-only || (echo Update fehlgeschlagen - lokale Aenderungen? & pause & exit /b 1)
rem Sprachpakete mit aktualisieren, falls sie installiert sind
.venv\Scripts\python.exe -c "import faster_whisper" >nul 2>nul
if errorlevel 1 (set "EXTRAS=.") else (set "EXTRAS=.[voice]")
.venv\Scripts\python.exe -m pip install -e "%EXTRAS%" --quiet
.venv\Scripts\python.exe -m pytest -q
echo.
echo Update abgeschlossen. J.A.R.V.I.S. neu starten, damit es wirkt.
pause
