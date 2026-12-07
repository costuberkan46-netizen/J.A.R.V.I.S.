# Changelog

Format nach [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), Versionierung nach SemVer.

## [Unreleased]
### Neu – Phase 2: Sprache (erste Fassung)
- Sprachmodus mit Wake Word „Hey Jarvis“ (openWakeWord), Sprachaktivitätserkennung (Silero-VAD), Spracherkennung
  (faster-whisper auf dem Prozessor, int8) und Sprachausgabe (Piper; Deutsch „Thorsten“, Englisch „Alan“, britisch).
  Alles lokal, AMD-tauglich ohne CUDA.
- Antworten werden satzweise gesprochen, während das Modell noch schreibt; Codeblöcke, Markdown und Links werden
  nicht vorgelesen, Abkürzungen und Einheiten ausgeschrieben.
- Folgefragen ohne erneutes Wake Word (Nachlauf), Unterbrechen per Wake Word (Barge-in), Hinweistöne, automatische
  Rückkehr in Bereitschaft. Stimme folgt der erkannten Sprache (Deutsch/Englisch).
- Persönlichkeit: Beschreibung der gesprochenen Gesprächsform (kurz, keine Listen, bei Hörfehlern nachfragen).
- Mikrofon-Schalter `data/MIC_OFF` (schließt den Audiostrom), `jarvis mic on|off|status`, MIC-Anzeige/-Knopf im HUD,
  Protokoll im Audit-Log. Audio wird nie gespeichert. Bestätigungen der Stufe 3 nie per Sprache.
- `jarvis voice` (Terminal), `voice devices|setup|say|test`, `serve --voice` (HUD mit Sprache), `jarvis_voice.bat`.
- `scripts/bench_voice.py`: misst Sprachausgabe, Wortfehlerrate/Dauer mehrerer Whisper-Größen, Wake Word,
  VAD und Gesamtlatenz mit dem echten Sprachmodell; `--mic` misst mit eigener Stimme.
- `doctor` zeigt den Stand der Sprachbausteine und das gewählte Mikrofon.
- Optionale Abhängigkeiten `.[voice]`; Einrichtungsskript fragt nach, `update.cmd` aktualisiert sie mit.
- Erste Messung auf dem Zielsystem (PROGRESS.md): Antwort beginnt ≈ 2,8 s nach Sprechende – Ziel 1,5 s noch verfehlt,
  vor allem wegen der Spracherkennung auf dem Prozessor. Deutsche Standardstimme ist „Thorsten medium“ (high klingt
  besser, ist aber ~6× langsamer).

### Neu
- Version, Commit und Projektordner werden beim Start und im HUD-Kopf angezeigt – erkennbar, welche Installation läuft.
- GPU-Auslastung (je Engine) und Grafikspeicher unter Windows über WDDM-Leistungsindikatoren – herstellerunabhängig,
  ohne Zusatzsoftware. Im HUD und im Werkzeug `system_status`.
- `system_status` liefert ausgewertete Auffälligkeiten (`findings`: volle Laufwerke, Speicher, Hitze, Akku);
  das HUD zeigt sie als Warnungen an.
- `update.cmd`: Aktualisierung per Doppelklick (Git).
- Neue Stimme: **Kyutai Pocket TTS** (lokal, Prozessor) mit der vom Nutzer gewählten Stimme „stuart_bell“, Tempo
  1,05 ohne Tonhöhenänderung. Piper bleibt als Rückfall (`JARVIS_VOICE_TTS_ENGINE`, `JARVIS_VOICE_POCKET_*`).
  Zahlen, Uhrzeiten und Datumsangaben werden vor dem Sprechen ausgeschrieben; „RAM“ und „Gigabyte“ mit
  Aussprachehilfe. Optionales Kürzen von Atemgeräuschen (standardmäßig aus).

### Behoben
- Ollama schnitt längere Anfragen (Werkzeugergebnisse) bei 4096 Token vorne ab – samt Persönlichkeit und
  Regeln. Kontextlänge jetzt einstellbar, Standard 8192 (`JARVIS_OLLAMA_NUM_CTX`).
- Erste Antwort dauerte bis zu einer Minute: Modell wird beim Start vorgeladen, Ollama bei Bedarf automatisch
  gestartet (`JARVIS_OLLAMA_AUTOSTART`), „Modell nicht verfügbar“ wird nur noch kurz gemerkt, und eine
  beschäftigte Ollama-Modellliste führt nicht mehr zu „kein Sprachmodell“.
- Sprachmodus: Gespräch ließ sich nicht beenden – „Nein, danke“, „Das war's“, „Stopp“ beenden es sofort,
  „Ciao“/„Gute Nacht“ nach kurzer Verabschiedung.
- Deutsche Stimme sprach „Sir“ als „Sier“ und „Jarvis“ als „Jarwis“ – jetzt mit hinterlegter Aussprache.
- Frage nach freiem Platz auf C: verlangte eine Bestätigung, weil das Modell den Ordner auflisten wollte –
  Werkzeugbeschreibungen verweisen jetzt auf `system_status`.
- Nach dem Laden der Sprachausgabe scheiterte jede Modellanfrage mit `UnicodeEncodeError` (espeak-ng stellte die
  Locale um, der Windows-Zeitzonenname kam kaputt an).
- GPU-Werte kamen unter Windows nie an: PowerShell-Fortschrittsmeldungen auf stderr ließen die Dekodierung
  scheitern. Gleiches Risiko in der GPU-Erkennung von `doctor` beseitigt.
- `bench_voice.py` scheiterte bei Ausgabe in eine Datei.
- Server-Start bei bereits belegtem Port: verständliche Meldung statt Fehler 10048; Browser öffnet erst, wenn der
  Server wirklich läuft.
- „System Idle Process“ erschien mit über 1000 % CPU unter den Top-Prozessen; Prozess-CPU-Werte sind jetzt Anteile
  an der Gesamt-CPU.
- Mehrdeutige Felder umbenannt (`uptime_since_boot_h`, `usage_percent`), nachdem das Modell die Laufzeit als
  „Auslastung“ vorgelesen hatte.

### Geändert
- Gesprochene Antworten: in der Regel ein bis zwei kurze Sätze, auch bei Wissensfragen, ohne Angebot zum
  Weitererzählen.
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
