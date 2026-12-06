# Fortschritt

Stand: 06.12.2026 · Version 0.1.0 · Phase 1 implementiert, auf dem Zielsystem validiert (Windows 11, RX 9060 XT)

## Wie getestet wurde
Entwickelt in einer Linux-Cloud-Umgebung von Claude Code. Der Windows-PC des Nutzers war dabei nicht
verbunden, und Ollama ließ sich dort nicht installieren. Deshalb:
- **40 automatische Tests** (`pytest`): Router, Gedächtnis, Werkzeuge und Sicherheit (echte Datei-, Shell-
  und Python-Ausführung), Agentenschleife, Anbieter-Protokolle (gegen nachgebildete Ollama-, Anthropic- und
  OpenAI-Antwortformate), Server inkl. WebSocket mit Bestätigungsdialog. Alle bestanden.
- **End-to-End über HTTP** gegen einen nachgebauten Ollama-Server: `doctor` (inkl. VRAM-Prüfung in beiden
  Fällen), CLI-Chat mit echtem Tool-Aufruf (`get_datetime`) und gestreamter Antwort, Rückfall auf
  Volltextsuche bei fehlendem Embedding-Modell.
- **HUD im echten Browser** (Chromium/Playwright): lädt ohne Konsolenfehler, Live-CPU/RAM/Datenträger,
  WebSocket verbunden, ehrliche Fehlermeldung ohne Modell.

**Noch nicht geprüft:** Antwortqualität und Persönlichkeit mit echten Modellen (qwen3), Tool-Calling-
Zuverlässigkeit von qwen3:8b auf Deutsch, Latenz auf der RX 9060 XT, Windows-spezifische Pfade
(`os.startfile`, PowerShell, `setup_windows.ps1`, `.bat`-Dateien), Claude/OpenAI mit echten Schlüsseln.

## Auf dem Zielsystem bestätigt (Windows 11, RX 9060 XT, 06.12.2026)
- `setup_windows.ps1`: Python 3.12 gefunden, `.venv` angelegt, Abhängigkeiten installiert, `.env` angelegt.
- **Alle 40 Tests bestehen unter Windows.**
- `doctor`: GPU als „AMD Radeon RX 9060 XT“ erkannt; Ollama erreichbar (Nutzer hatte bereits `qwen3:8b`,
  `qwen2.5:7b`, `llama3`); `qwen3:14b` und `bge-m3` per `--pull` installiert; `qwen3:8b` laut Ollama 100 % im VRAM.
- `jarvis_chat.bat` startet den Chat; **HUD läuft unter Windows** (Brave), Live-Daten, WebSocket, Tool-Aufruf.
- **GPU bestätigt:** `qwen3:8b` erzeugt 49,7 Token/s (≈ 260 GB/s effektiv) → rechnet auf der RX 9060 XT, ohne
  Vulkan-Umstellung.
- Erster echter Statusbericht (qwen3:8b) zeigte Mängel: Laufzeit als „Auslastung“ gedeutet, Leerlaufprozess mit
  1067 % CPU, Listenstil mit Rückfrage am Ende, das volle Laufwerk C: (98 %) nicht hervorgehoben → behoben bzw.
  Persona verschärft; Wirkung der Persona-Änderung muss am Zielsystem erneut geprüft werden.
- **GPU-Telemetrie unter Windows bestätigt:** HUD zeigt Auslastung (z. B. „4 % 3D“) und VRAM (9,2 / 15,9 GB).
- **Statusbericht nach Persona-Überarbeitung bestätigt (qwen3:8b):** nennt zuerst das volle Laufwerk C: mit Zahl,
  fasst den Rest in Fließtext zusammen, keine Liste, keine Rückfrage. Noch etwas nüchtern (kaum Humor, keine
  Empfehlung zum vollen Laufwerk) – weiter beobachten.
- **Update-Weg per Git bestätigt:** `git clone` nach `jarvis-system`, `update.cmd`, Build-Anzeige im HUD.
- Offen: weitere echte Gespräche, `bench.py`.
- Gefundene Probleme beim Einrichten (behoben): PowerShell braucht `.\` vor relativen Pfaden (Anleitung
  korrigiert, `jarvis.cmd` ergänzt); über die Explorer-Adresszeile gestartetes Setup schloss das Fenster sofort.

## Funktioniert (getestet)
| Bereich | Stand |
|---|---|
| Anbieter Ollama / OpenAI-kompatibel / Anthropic | Streaming, Tool-Calls, Fehlerbehandlung (Protokolltests) |
| Router | Einstufung, Begründungen, Ausweichkette, Cloud-Richtlinie |
| Agentenschleife | Mehrschritt-Tools, Ergebnis zurück ans Modell, Schrittlimit, Ausweichmodell bei Ausfall, `<think>`-Filter |
| Gedächtnis | Speichern, Duplikaterkennung, semantische + Volltextsuche, Bearbeiten, Löschen, Export/Import, Persistenz |
| Werkzeuge | system_status (inkl. findings, GPU unter Windows), list_processes, network_status, get_datetime, list_directory, find_files, read_file, write_file (mit Rücklese-Prüfung + Backup), create_directory, move_path, run_shell, run_python, remember, recall, update_memory, forget |
| Sicherheit | Stufen 1–4, dynamische Stufen, Bestätigung + Timeout, Not-Aus, Audit-Log mit Schwärzung |
| Server/HUD | Token-Auth, REST, WebSocket, Bestätigungsdialog, Abbruch, Not-Aus, Live-Systemdaten |
| CLI | chat, serve, doctor (+ --pull, GPU-Prüfung), memory, killswitch |

## Implementiert, aber nur teilweise getestet
- `open` / `close_application`: ohne automatischen Test (würden echte Programme starten/beenden); Windows-Weg (`os.startfile`) ungetestet.
- `fetch_url`: HTML→Text-Umwandlung vorhanden; kein automatischer Test gegen echte Seiten.
- `start_jarvis.bat` (HUD) auf Windows noch nicht bestätigt.
- `scripts/bench.py`: lauffähig, braucht echte Modelle für sinnvolle Werte.

## Bekannte Probleme / Einschränkungen
- **AMD + Ollama unter Windows:** RDNA 4 (RX 9060 XT) wird von Ollamas ROCm-Build laut Berichten nicht
  zuverlässig genutzt → ggf. `OLLAMA_VULKAN=1` (siehe README). `doctor` erkennt CPU-Rückfall.
- Router ist eine Heuristik; Fehleinstufungen möglich (manuell: Stufenwahl im HUD bzw. `/stufe`).
- Gesprächsverlauf speichert nur Text, keine Tool-Zwischenschritte → „Mach das nochmal“ funktioniert,
  solange die Antwort beschreibt, was getan wurde.
- Lokale Modelle ohne natives Tool-Calling (z. B. manche Llama-Varianten) können keine Werkzeuge nutzen.
- Keine Websuche (nur konkrete URLs), keine PDF-Auswertung, keine Temperaturwerte unter Windows.
- Gedächtnis verhindert das Speichern von Passwörtern nur per Anweisung, nicht technisch.
- Sprache, Vision, Eigeninitiative, 3D: noch nicht begonnen (Phasen 2, 6, 7, 8).

## Nächste Schritte
1. Auf dem Windows-PC: `scripts\setup_windows.ps1` ausführen, `doctor` grün bekommen, `scripts/bench.py`
   laufen lassen → Ergebnisse hier eintragen.
2. Persönlichkeit mit echten Antworten feinjustieren (Beispiel-Dialoge prüfen).
3. Phase 2 beginnen mit STT-/TTS-Messung auf der RX 9060 XT.

## Messwerte
(erste Werte vom Zielsystem; `bench.py` steht noch aus)

| Messgröße | Ziel | Ist |
|---|---|---|
| TTFT fast (qwen3:8b) | < 800 ms | – |
| Generierung qwen3:8b | > 30 Token/s | **49,7 Token/s** (ollama --verbose) |
| TTFT smart (qwen3:14b) | < 2 s | – |
| Tool-Erfolg einfacher Auftrag | 100 % | – |
| Gedächtnis recall@1 (Testset) | ≥ 0,8 | – |
| RAM J.A.R.V.I.S.-Prozess | < 300 MB | – |
