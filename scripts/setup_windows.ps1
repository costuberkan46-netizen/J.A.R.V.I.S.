# J.A.R.V.I.S. – Einrichtung unter Windows 11
# Ausführen im Projektordner (Rechtsklick > "Mit PowerShell ausführen" oder):
#   powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
# Das Skript fragt vor jeder Installation nach.

$ErrorActionPreference = "Stop"
# Fenster am Ende offen lassen (z. B. wenn über die Explorer-Adresszeile gestartet)
function Done($code) { Read-Host "`nEnter drücken zum Schließen" | Out-Null; exit $code }
Set-Location (Split-Path $PSScriptRoot -Parent)

function Ask($q) { (Read-Host "$q [j/N]").Trim().ToLower() -in @("j", "ja", "y", "yes") }
function Info($t) { Write-Host "  $t" -ForegroundColor Cyan }
function Warn($t) { Write-Host "  $t" -ForegroundColor Yellow }

Write-Host "`nJ.A.R.V.I.S. Einrichtung`n" -ForegroundColor Cyan

# 1) Python
$py = $null
foreach ($candStr in @("py -3.12", "py -3.13", "py -3.11", "python")) {
    $cand = @($candStr -split " ")
    $exe = $cand[0]; $pre = @($cand | Select-Object -Skip 1)
    if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
    try {
        $v = & $exe @pre -c "import sys; print(*sys.version_info[:2], sep='.')" 2>$null
        if ($LASTEXITCODE -eq 0 -and $v -and [version]$v -ge [version]"3.11") { $py = $cand; break }
    } catch {}
}
if (-not $py) {
    Warn "Python 3.11+ nicht gefunden."
    if (Ask "Python 3.12 jetzt über winget installieren?") {
        winget install -e --id Python.Python.3.12 --accept-source-agreements --accept-package-agreements
        Warn "Bitte dieses Fenster schließen und das Skript erneut starten."
    }
    Done 1
}
$pyExe = $py[0]; $pyPre = @($py | Select-Object -Skip 1)
Info "Python gefunden: $($py -join ' ')"

# 2) Virtuelle Umgebung + Abhängigkeiten
if (-not (Test-Path ".venv")) {
    Info "Erstelle virtuelle Umgebung .venv"
    & $pyExe @pyPre -m venv .venv
}
$vpy = ".\.venv\Scripts\python.exe"
Info "Installiere Abhängigkeiten"
& $vpy -m pip install --upgrade pip --quiet
& $vpy -m pip install -e ".[dev]" --quiet

# 3) Konfiguration
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Info ".env aus .env.example angelegt (bei Bedarf anpassen)"
}

# 4) Ollama
if (-not (Get-Command ollama -ErrorAction SilentlyContinue)) {
    Warn "Ollama nicht gefunden."
    if (Ask "Ollama jetzt über winget installieren?") {
        winget install -e --id Ollama.Ollama --accept-source-agreements --accept-package-agreements
        Warn "Ollama installiert. Falls der Befehl 'ollama' noch fehlt: Fenster neu öffnen."
    }
}

# 5) Tests + Diagnose (lädt fehlende Modelle nach Rückfrage)
Info "Führe Tests aus"
& $vpy -m pytest -q
Info "Systemdiagnose"
& $vpy -m jarvis doctor --pull

# 6) Sprachsteuerung (optional): Wake Word, Spracherkennung, Sprachausgabe – alles lokal
& $vpy -c "import faster_whisper" 2>$null
if ($LASTEXITCODE -ne 0) {
    if (Ask "Sprachsteuerung einrichten? (Pakete ca. 200 MB, danach Sprachmodelle ca. 1 GB)") {
        & $vpy -m pip install -e ".[dev,voice]" --quiet
        & $vpy -m jarvis voice setup
    }
} else {
    & $vpy -m jarvis voice setup
}

Write-Host "`nFertig. Start:" -ForegroundColor Green
Write-Host "  start_jarvis.bat   (HUD im Browser)"
Write-Host "  jarvis_chat.bat    (Chat im Terminal)"
Write-Host "  jarvis_voice.bat   (HUD mit Sprachsteuerung, Wake Word `"Hey Jarvis`")`n"
Done 0
