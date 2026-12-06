# Changelog

Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), Versionierung nach SemVer.

## [Unreleased]
### Neu
- Version, Commit und Projektordner werden beim Start und im HUD-Kopf angezeigt – erkennbar, welche Installation läuft.
- GPU-Auslastung (je Engine) und Grafikspeicher unter Windows über WDDM-Leistungsindikatoren – herstellerunabhängig,
  ohne Zusatzsoftware. Im HUD und im Werkzeug `system_status`.
- `system_status` liefert ausgewertete Auffälligkeiten (`findings`: volle Laufwerke, Speicher, Hitze, Akku);
  das HUD zeigt sie als Warnungen an.
- `update.cmd`: Aktualisierung per Doppelklick (Git).

### Behoben
- Server-Start bei bereits belegtem Port: verständliche Meldung statt Fehler 10048; Browser öffnet erst, wenn der
  Server wirklich läuft.
- „System Idle Process“ erschien mit über 1000 % CPU unter den Top-Prozessen; Prozess-CPU-Werte sind jetzt Anteile
  an der Gesamt-CPU.
- Mehrdeutige Felder umbenannt (`uptime_since_boot_h`, `usage_percent`), nachdem das Modell die Laufzeit als
  „Auslastung“ vorgelesen hatte.

### Geändert
- HUD bei schmalen Fenstern (< 1100 px): Systemspalte mit Warnungen bleibt sichtbar.
- `doctor --pull` fragt nicht mehr nach Modellen, die erst in späteren Phasen gebraucht werden (Vision).
- Persönlichkeit: strengere Regeln gegen Chatbot-Stil (keine Listen/Rückfragen ohne Anlass), Statusberichte nennen
  Auffälligkeiten zuerst, Stilbeispiele aus der Vision als Orientierung.
- Einrichtungsskript wartet am Ende auf Enter, damit das Fenster nicht sofort schließt.
- Terminalfenster tragen den Titel „J.A.R.V.I.S.“.
- `doctor` misst jetzt die echte Generierungsgeschwindigkeit (Token/s → effektive Speicherbandbreite), weil der
  VRAM-Anteil von Ollama bei RX-9000-Karten falsch „100 %“ melden kann. Zähler offener Punkte berücksichtigt
  erfolgreiche Downloads.
- Kurzbefehl `jarvis.cmd`; README-Befehle für PowerShell korrigiert (`.\` vor Pfaden war nötig).

## [0.1.0] – 2026-12-06 – Phase 1: Core Intelligence

### Neu
- Modellanbieter Ollama, OpenAI-kompatibel (OpenAI, LM Studio, llama.cpp) und Anthropic (Claude) mit
  Streaming und Tool-Calls, ohne SDK-Abhängigkeiten.
- Model-Router (fast/smart/cloud) mit Begründungen, Verfügbarkeitsprüfung, Ausweichkette und
  Cloud-Richtlinie (never/ask/auto).
- J.A.R.V.I.S.-Persönlichkeit mit Live-Systemkontext und ehrlicher Liste eigener Einschränkungen.
- Agentenschleife mit bis zu 8 Werkzeugschritten, Ausweichmodell bei Anbieterausfall, Filter für
  `<think>`-Abschnitte.
- 19 Werkzeuge: Systemstatus, Prozesse, Netzwerk, Zeit, Ordner auflisten, Dateien suchen/lesen/schreiben,
  Ordner anlegen, verschieben, Programme öffnen/schließen, PowerShell/bash, Python, Gedächtnis
  (merken/abrufen/ändern/vergessen), Webseite abrufen.
- Sicherheitsstufen 1–4 mit dynamischer Einstufung, Bestätigungsdialog, Timeout, Not-Aus (dateibasiert),
  Audit-Log mit Schwärzung, Markierung nicht vertrauenswürdiger Inhalte, Backups vor dem Überschreiben.
- Gedächtnis in SQLite: Gespräche, Langzeit-Erinnerungen mit Kategorien und Wichtigkeit, hybride Suche
  (Embeddings + FTS5), Duplikaterkennung, Export/Import, Reindex.
- Lokaler Server (FastAPI, Token-geschützt, nur 127.0.0.1) mit REST-API und WebSocket.
- Erstes HUD: Live-CPU/RAM/Datenträger, Zustandsanzeige, Streaming-Antworten, Aktivitätsliste,
  Bestätigungsdialog, Stopp und Not-Aus.
- CLI: `chat`, `serve`, `doctor` (inkl. Modell-Download und Prüfung, ob Modelle wirklich im VRAM liegen),
  `memory`, `killswitch`.
- Windows-Einrichtungsskript, Start-Dateien, Benchmark-Skript, 40 automatische Tests.
