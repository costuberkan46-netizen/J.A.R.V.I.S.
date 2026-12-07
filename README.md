# J.A.R.V.I.S.

*Just A Rather Very Intelligent System* – ein lokales, modulares KI-System nach dem Vorbild aus dem
Marvel Cinematic Universe. Läuft auf dem eigenen PC (AMD-tauglich), kann den Computer wirklich bedienen,
merkt sich Dinge dauerhaft und fragt nach, bevor es etwas Folgenreiches tut.

**Stand:** Phase 1 (Kern) und Phase 2 (Sprache, erste Fassung) – Text und Sprache im Terminal und im HUD,
Wake Word „Hey Jarvis“, Werkzeuge, Gedächtnis, Sicherheit. Bildverständnis, Eigeninitiative und 3D folgen
(siehe [ROADMAP.md](ROADMAP.md)).
Was wirklich funktioniert und was nicht: [PROGRESS.md](PROGRESS.md).

## Einrichtung unter Windows 11 (Schritt für Schritt)

1. **Projektordner ablegen**, z. B. `C:\Users\<Name>\Projects\jarvis`.
2. **PowerShell im Projektordner öffnen:** Im Explorer in den Ordner gehen, oben in die Adresszeile
   `powershell` tippen, Enter.
3. **Einrichtung starten:**
   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
   ```
   Das Skript prüft Python und Ollama (und bietet die Installation über `winget` an), richtet eine
   eigene Python-Umgebung ein, legt die Konfiguration `.env` an, führt die Tests aus und startet die
   Diagnose. Fehlende Sprachmodelle lädt es nach Ihrer Bestätigung herunter (insgesamt ca. 16 GB).
4. **Starten:** Doppelklick auf `start_jarvis.bat` → das HUD öffnet sich im Browser.
   Alternativ `jarvis_chat.bat` für ein Gespräch im Terminal.

### Aktualisieren
Am bequemsten holt man das Projekt einmalig mit **Git**. Danach genügt für jede neue Version ein
Doppelklick auf **`update.cmd`**.

1. PowerShell öffnen und Git installieren (einmalig):
   ```powershell
   winget install --id Git.Git -e
   ```
   Danach das PowerShell-Fenster schließen und neu öffnen.
2. Projekt holen. Der Zielordnername am Ende ist wichtig, weil Windows keine Ordnernamen mit Punkt am
   Ende erlaubt:
   ```powershell
   cd $HOME\Documents\JARVIS
   git clone <Adresse des GitHub-Repositorys> jarvis-system
   cd jarvis-system
   powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
   ```
   Bereits geladene Ollama-Modelle werden weiterverwendet, die Einrichtung geht also schnell.
3. Künftig: Doppelklick auf `update.cmd` → lädt Neuerungen, installiert sie und führt die Tests aus.

### Wichtig für die Radeon RX 9060 XT
Die Diagnose (`doctor`) prüft, ob Ollama die Modelle wirklich auf der Grafikkarte ausführt. Meldet sie
**„nur 0 % im VRAM“**, läuft alles langsam auf dem Prozessor. Laut Nutzerberichten hilft bei RX-9000-Karten
das Vulkan-Backend:

1. PowerShell öffnen und eingeben:
   ```powershell
   [Environment]::SetEnvironmentVariable("OLLAMA_VULKAN", "1", "User")
   ```
2. Ollama beenden (Rechtsklick auf das Lama-Symbol unten rechts → *Quit Ollama*) und neu starten.
3. Prüfen: im Projektordner in PowerShell `.\jarvis.cmd doctor` eingeben – die Zeile „GPU-Auslagerung“ sollte jetzt grün sein.

Falls das nicht hilft: [LM Studio](https://lmstudio.ai) installieren (nutzt Vulkan), dort den lokalen
Server starten und in `.env` eintragen:
```
JARVIS_OPENAI_COMPAT_URL=http://127.0.0.1:1234/v1
JARVIS_MODEL_FAST=local:<Modellname aus LM Studio>
```

## Bedienung

**HUD** (`start_jarvis.bat` oder `.\jarvis.cmd serve --open`): Eingabe unten, Antwort wird live
gestreamt. Links echte Systemwerte, rechts Modellstatus, Gedächtnis und eine Aktivitätsliste aller
Werkzeugaufrufe. Aktionen ab Stufe 3 öffnen einen Bestätigungsdialog. „Stopp“ bricht eine Antwort ab,
„Not-Aus“ sperrt alle verändernden Aktionen.

**Sprache** (`jarvis_voice.bat` = HUD mit Sprache, oder `.\jarvis.cmd voice -v` im Terminal): „Hey Jarvis“
sagen, nach dem kurzen Ton die Frage stellen. J.A.R.V.I.S. antwortet gesprochen und hört danach noch einige
Sekunden auf eine Folgefrage, ohne dass das Wake Word nötig ist. Ins Wort fallen: einfach erneut „Hey Jarvis“.
Gespräch beenden: „Nein, danke“, „Das war's“, „Stopp“ (sofort zurück in Bereitschaft) oder „Ciao“ / „Gute
Nacht“ (kurze Antwort, dann Bereitschaft) – oder **Stopp** im HUD. Beim Start lädt J.A.R.V.I.S. das
Sprachmodell vorab und startet Ollama, falls es noch nicht läuft.
Oben im HUD zeigt **MIC LIVE** an, dass das Mikrofon offen ist; ein Klick darauf schaltet es ab (**MIC AUS**).
Aktionen, die eine Bestätigung brauchen, werden nie per Sprache freigegeben, sondern im HUD-Dialog.
Erste Schritte:
```powershell
.\jarvis.cmd voice devices     # welches Mikrofon? In .env: JARVIS_VOICE_INPUT_DEVICE=<Nummer oder Namensteil>
.\jarvis.cmd voice test        # einen Satz sprechen: Pegel + erkannter Text
.\jarvis.cmd voice say "Guten Abend, Sir."   # Stimme anhören
```
Die Stimme ist „stuart_bell“ aus Pocket TTS (Kyutai), lokal auf dem Prozessor. Tempo und Stimme lassen sich in
`.env` ändern (`JARVIS_VOICE_POCKET_SPEED`, `JARVIS_VOICE_POCKET_VOICE`); mit `JARVIS_VOICE_TTS_ENGINE=piper` gibt
es die ältere Piper-Stimme. Das erste Laden nach `update.cmd` lädt PyTorch (≈ 200 MB) und das Stimmmodell herunter.
Alles läuft lokal; Audio wird nicht gespeichert (siehe [SECURITY.md](SECURITY.md)).

**Terminal** (`jarvis_chat.bat` oder `.\jarvis.cmd chat -v`): Befehle `/status`, `/neu`, `/stufe fast|smart|cloud|auto`,
`/merken <text>`, `/gedächtnis [suche]`, `/vergessen <id>`, `/notaus`, `/notaus aus`, `/ende`.

Beispiele:
- „Jarvis, wie sieht mein System aus?“
- „Welche Programme fressen gerade am meisten Arbeitsspeicher?“
- „Such mir alle PDFs in meinen Downloads von diesem Monat.“
- „Leg auf dem Desktop eine Datei ideen.md mit drei Projektideen an.“
- „Rechne aus, wie lange Licht vom Mond zur Erde braucht.“ (nutzt Python, fragt vorher)
- „Merk dir, dass ich an einem Motorblock-Visualisierungsprojekt arbeite.“

## Weitere Befehle

PowerShell im Projektordner öffnen (im Explorer in die Adresszeile `powershell` tippen, Enter) und dort
eingeben. Wichtig ist der Punkt mit Backslash am Anfang (`.\`):

```powershell
.\jarvis.cmd doctor --pull          # Voraussetzungen prüfen, fehlende Modelle laden
.\jarvis.cmd chat -v                # Gespräch im Terminal
.\jarvis.cmd serve --open           # HUD im Browser
.\jarvis.cmd memory list            # Gedächtnis anzeigen (auch: search, export, import, delete, reindex, wipe)
.\jarvis.cmd killswitch on          # Not-Aus (off / status)
.\jarvis.cmd voice                  # Sprachmodus im Terminal (devices, setup, test, say "…")
.\jarvis.cmd mic off                # Mikrofon sperren (on / status), wirkt sofort
.\jarvis.cmd serve --open --voice   # HUD mit Sprache
.\.venv\Scripts\python.exe scripts\bench_voice.py   # Sprache messen (--mic: mit eigener Stimme)
.\.venv\Scripts\python.exe scripts\bench.py   # Latenz und Gedächtnis auf diesem PC messen
.\.venv\Scripts\python.exe -m pytest          # Tests
```

## Konfiguration
Alle Einstellungen stehen kommentiert in `.env` (Vorlage: [.env.example](.env.example)).
Die wichtigsten: Modelle je Stufe, `JARVIS_CLOUD_POLICY` (never/ask/auto), freigegebene Ordner,
automatisch erlaubte Stufe.

**Optional Claude:** `ANTHROPIC_API_KEY=…` und `JARVIS_MODEL_CLOUD=anthropic:claude-sonnet-5-5` setzen.
Komplexe Anfragen (oder „Frag Claude …“) gehen dann nach Ihrer Zustimmung in die Cloud; alles andere
bleibt lokal. Kosten entstehen nur bei Nutzung.

## Dokumentation
[PROJECT_VISION.md](PROJECT_VISION.md) · [ARCHITECTURE.md](ARCHITECTURE.md) · [ROADMAP.md](ROADMAP.md) ·
[PROGRESS.md](PROGRESS.md) · [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) · [CLAUDE.md](CLAUDE.md)

*J.A.R.V.I.S. ist ein privates Fanprojekt ohne Verbindung zu Marvel oder Disney.*
