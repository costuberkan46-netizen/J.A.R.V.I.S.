# Fortschritt

Stand: 07.12.2026 · Version 0.1.0 + unveröffentlichte Änderungen · Phase 1 fertig und auf dem Zielsystem
validiert (Windows 11, RX 9060 XT) · Phase 2 (Sprache) als erste Fassung gebaut, gemessen und vom Nutzer erstmals
getestet – Latenzziel verfehlt; neue Stimme (Pocket TTS, „stuart_bell“) gewählt und eingebaut, im echten Gespräch
noch nicht angehört

## Phase 2 – Sprache (erste Fassung, 06.12.2026)
**Gebaut:** Wake Word „Hey Jarvis“ (openWakeWord), Sprachaktivitätserkennung (Silero-VAD) mit Nachlauf,
Spracherkennung faster-whisper (Prozessor, int8, Modell `small`), Sprachausgabe Piper (Thorsten medium für Deutsch,
Alan medium für britisches Englisch), satzweises Sprechen, während das Modell noch schreibt, Unterbrechen per Wake Word,
Mikrofon stumm während der Wiedergabe, Mikrofon-Schalter (`data/MIC_OFF`, `jarvis mic`, HUD), Sprachzustände im HUD,
`jarvis voice …`, `serve --voice`, `jarvis_voice.bat`, Messskript `scripts/bench_voice.py`.

**Automatisch getestet:** 72 Tests, alle bestanden (Windows), davon 23 für Sprache mit Test-Doubles für Mikrofon,
Wake Word, VAD, Erkennung, Stimme und Lautsprecher: kompletter Ablauf Wake Word → Aufnahme → Erkennung → Antwort →
Sprechen → Nachlauf → Bereitschaft, englische Stimme, unbrauchbare Erkennung, Unterbrechen, Bestätigung nie per
Sprache, MIC_OFF schließt das Mikrofon, Satzzerlegung, Textbereinigung, Server-Endpunkte, Bestätigung ohne offenes
HUD wird abgelehnt, Wortfehlerrate.

**HUD mit Sprache:** im Browser geprüft (echte App und WebSocket, Sprachbausteine als Test-Doubles): Standby →
Höre zu → Antwort → Nachlauf → Standby, Kennzeichnung „GESPROCHEN“, MIC-Schalter aus und wieder ein, keine
Konsolenfehler.

**Mit echten Modellen auf dem Zielsystem gemessen** (`scripts/bench_voice.py`, Rohdaten in `data/bench/`). Als
Testsprecher dienen Piper-Stimmen, nicht echte Menschen – die Werte sind Richtwerte.

| Sprachausgabe | je Satz | Echtzeitfaktor |
|---|---|---|
| de_DE-thorsten-medium (Standard) | Ø 80 ms | 0,03 |
| de_DE-thorsten-high | Ø 465 ms | 0,17 (klingt besser, ~6× langsamer) |
| en_GB-alan-medium | Ø 102 ms | 0,03 |

| Spracherkennung (18 Sätze, Ø 2,8 s) | Wortfehler sauber | mit Rauschen (20 dB) | Dauer je Satz |
|---|---|---|---|
| small (Standard) | 5,9 % | 11,1 % | Ø 1,4 s |
| medium | 4,4 % | 8,1 % | Ø 5,1 s |
| large-v3-turbo | 3,7 % | 4,4 % | Ø 7,3 s |

Automatische Spracherkennung (de/en) traf 18/18, braucht aber einen zweiten Durchlauf (small Ø 3,6 s) – Standard
bleibt deshalb `de`. Mehr Prozessor-Threads machen die Erkennung nicht schneller.

- **Wake Word:** 22 von 36 synthetischen Varianten erkannt – englische Stimme 18/18, deutsche Stimme nur 4/18
  (spricht „Jarvis“ deutsch aus). 0 Fehlauslösungen in 0,9 min synthetischer Sprache; das ist viel zu wenig, um das
  Ziel „< 1 pro Stunde“ zu belegen.
- **VAD:** 96,7 % der Sprachblöcke erkannt, 0 % Fehlalarm bei Stille/Rauschen, 0,13 ms Rechenzeit je 32-ms-Block.

| Gesamtlatenz (qwen3:8b, Stufe fast) | Pausen-erkennung | Erkennung | erster Satz | Stimme | Ende der Rede → erstes Audio |
|---|---|---|---|---|---|
| „Wie geht es dir heute?“ | 0,7 s | 1,4 s | 0,6 s | 0,1 s | **≈ 2,8 s** |
| „Wie spät ist es?“ (Werkzeug) | 0,7 s | 1,4 s | 1,3 s | 0,3 s | **≈ 3,7 s** |
| „Wie sieht mein System aus?“ (Werkzeug) | 0,7 s | 1,6 s | 5,5 s | 0,2 s | **≈ 7,9 s** |

**Ziel < 1,5 s verfehlt.** Größter fester Block ist die Spracherkennung auf dem Prozessor (~1,4 s); bei
Statusberichten kommen das Werkzeug `system_status` (PowerShell-Abfrage) und ein zweiter Modelldurchlauf hinzu.

### Erster Test mit echtem Mikrofon durch den Nutzer (07.12.2026)
Sprachmodus im HUD mit dem ISY-Mikrofon: Wake Word, Erkennung, Antwort und Nachlauf funktionieren. Rückmeldung
und Ursachen (aus HUD-Protokoll, Gesprächsdatenbank und Ollama-Log):
- **Erste Antwort ~1 min:** Ollama lief beim Start nicht (vom Nutzer erst nach der ersten Frage gestartet →
  „kein Sprachmodell“), dann lud Ollama `qwen3:8b` **29,6 s** lang von Laufwerk H:. Behoben: J.A.R.V.I.S. startet
  Ollama bei Bedarf selbst (`JARVIS_OLLAMA_AUTOSTART`) und lädt das Modell beim Start vor; ein kurzzeitiges
  „nicht verfügbar“ bleibt nur 3 s statt 30 s gemerkt; die Modellliste übersteht ein beschäftigtes Ollama.
- **Persönlichkeit ging verloren:** Ollama arbeitete mit 4096 Token Kontext und schnitt Anfragen mit
  Werkzeugergebnis (≈ 4250 Token) vorne ab – samt Systemanweisung. Behoben: `JARVIS_OLLAMA_NUM_CTX=8192`
  (VRAM 6,3 statt 5,6 GB); nach der Änderung keine Abschneide-Warnung mehr im Ollama-Log.
- **Gespräch ließ sich nicht beenden:** „Nein“, „Nix mehr“, „Ciao“ wurden jeweils beantwortet und der Nachlauf
  begann neu. Behoben: reine Schluss-Äußerungen beenden das Gespräch (ohne Antwort bzw. nach kurzer
  Verabschiedung).
- **„Sier“ statt „Sir“:** die deutsche Stimme las englische Wörter deutsch. Behoben mit Lautschrift für „Sir“ und
  „Jarvis“ („Sör“, „Dschaawis“); Gegenprobe: Whisper erkennt „Sir“ jetzt in 4/4 Testsätzen (vorher 0/4 bzw. 1/4).
- **Stimme klingt schlecht:** Piper „Thorsten medium“ gefiel nicht. Ersetzt durch **Kyutai Pocket TTS** (lokal,
  Prozessor, deutsches Modell, fertige Stimmen; Code MIT, Gewichte CC BY 4.0, Stimmvorlagen frei lizenziert – keine
  Schauspielerkopie). Mit Freigabe des Nutzers installiert (`pocket-tts` 4.0.1, PyTorch 2.15 CPU). Gemessen mit
  10 männlichen Stimmen: erstes Audio nach **≈ 140 ms**, Echtzeitfaktor **0,24** (ein Prozessorkern), Laden
  ≈ 5 s (offline, aus dem Zwischenspeicher). Der Nutzer hat nach zwei Hörrunden **„stuart_bell“** gewählt, mit
  dem Wunsch: etwas schneller, weniger Atmen, kürzere Antworten.
  - **Tempo:** Proben mit 1,1 / 1,2 / 1,3 – dem Nutzer alle zu schnell; eingestellt ist **1,05** (Zeitdehnung
    ohne Tonhöhenänderung, WSOLA). Nach dieser Wahl nicht mehr angehört.
  - **Atmen/Pausen:** ein Kürzen von Atemgeräuschen und langen Pausen ist eingebaut und spart 0,9–1,6 s je Satz,
    klang dem Nutzer aber **unsauber** (hörbare Schnitte). Deshalb standardmäßig **aus**
    (`JARVIS_VOICE_POCKET_MAX_PAUSE_MS=0`); Stuart atmet also wieder hörbar.
  - **Ziffern:** Pocket TTS liest keine Ziffern (aus „96 Prozent“ wurde „mehr Prozent“). Behoben: Zahlen,
    Uhrzeiten, Datumsangaben, Jahreszahlen, Versionsnummern, Minus und einzelne Buchstaben („Laufwerk Ze“) werden
    vorher ausgeschrieben (`spell_out`, mit Tests).
  - **Aussprache:** per Whisper-Gegenprobe (je drei Durchläufe) gefunden: „RAM“ klingt wie „Rahm“ → wird als
    „Arbeitsspeicher“ gesprochen; „Gigabyte“ klingt wie „Gigabiete“ → „Gigabaits“. „Sir“, „CPU“, „GPU“, „SSD“
    und „Windows“ spricht die Stimme ohne Hilfe richtig. Danach versteht Whisper alle Schlüsselwörter der
    Testsätze.
  - **Noch nicht geprüft:** Klang und Tempo 1,05 im echten Gespräch; Englisch mit derselben Stimme.
- **Antworten zu lang zum Zuhören:** die Gesprächsform für Sprache verlangt jetzt in der Regel ein, höchstens
  zwei kurze Sätze, auch bei Wissensfragen, und kein Angebot zum Weitererzählen am Ende. Stichprobe mit qwen3:8b
  (7 Fragen): Systemfragen 1–2 Sätze, keine Rückfrage mehr am Ende; Wissensfragen („Warum ist der Himmel blau?“,
  „schwarzes Loch“) bleiben mit 3–5 Sätzen zu lang – das kleine Modell hält sich nur teilweise daran.
- **Freier Platz auf C: fragte nach Bestätigung:** das Modell wählte `list_directory` auf `C:\` (außerhalb der
  erlaubten Ordner → Stufe 3) statt `system_status`. Sicherheitsprüfung hat richtig reagiert; die
  Werkzeugbeschreibungen sagen jetzt, dass freier Speicherplatz aus `system_status` kommt – danach richtig
  beantwortet (1 von 1 Versuch).
- Eine technische Frage („Wie funktioniert eine Grafikkarte?“) dauerte 62 s: vermutlich Wechsel auf das größere
  Modell, das von der Festplatte (HDD) geladen wird – siehe bekannte Probleme.
- Ein Geräusch wurde als „10.9“ erkannt und beantwortet (Systembericht) – nicht behoben.

Nach den Korrekturen erneut gemessen (gleiches Testskript, Ende der Rede → erstes Audio): „Wie geht es dir
heute?“ ≈ 2,4 s (vorher 2,8 s), „Wie spät ist es?“ ≈ 3,5 s (vorher 3,7 s), „Wie sieht mein System aus?“ ≈ 5,6 s
(vorher 7,9 s). Der Systembericht fasst jetzt wie vorgesehen zusammen („Prozessor und Arbeitsspeicher sind
entspannt“); Plauderantworten enden weiter mit einer Rückfrage.

**Noch nicht geprüft – braucht den Nutzer:**
- Wake Word mit der eigenen Stimme; Fehlauslösungen über Stunden.
- Erkennungsqualität mit echter Stimme und Raumakustik (`python scripts\bench_voice.py --mic`).
- Unterbrechen und Echo mit Lautsprechern statt Kopfhörern (es gibt nur Mikrofon-Gating, keine Echounterdrückung).

**Beim Messen gefunden und behoben:**
- Nach dem Laden von Piper scheiterte jede Modellanfrage mit `UnicodeEncodeError`: espeak-ng stellt die C-Locale auf
  UTF-8 um, danach kam der Windows-Zeitzonenname kaputt an → Zeitzonenname wird repariert, Nachrichtentext bereinigt.
- GPU-Telemetrie lieferte unter Windows nie Werte: PowerShell schrieb Fortschrittsmeldungen in der OEM-Codepage nach
  stderr, deren Dekodierung brach ab → stderr wird verworfen, Ausgabe kommt als UTF-8.
- `bench_voice.py` scheiterte bei Ausgabe in eine Datei an „→“.

**Auffällig, nicht behoben:**
- qwen3:8b hält sich bei Plauderfragen nicht an die Persönlichkeit („ich bin eine KI und habe keine Emotionen …“,
  Rückfrage am Ende), auch im Sprachmodus.
- Windows-Standardmikrofon ist das Headset-Mikrofon des DualSense-Controllers (erster Test erkannte damit
  „Update for Jobs.“). In `.env` ist jetzt `JARVIS_VOICE_INPUT_DEVICE=ISY` gesetzt.
- Modelle liegen auf H: (laut Ladezeit vermutlich eine Festplatte): nach `JARVIS_OLLAMA_KEEP_ALIVE` (30 min)
  ohne Frage wird das Modell entladen, die nächste Antwort braucht dann wieder ~30 s. Fragen der Stufe smart
  (`qwen3:14b`, ~9 GB) passen nicht zusätzlich in den Grafikspeicher – der Wechsel lädt jedes Mal neu.
- Die vortrainierten openWakeWord-Modelle stehen unter CC BY-NC-SA 4.0 (nur nicht-kommerziell) – für den privaten
  Einsatz in Ordnung, bei Weitergabe beachten.

## Wie getestet wurde (Phase 1)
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
- **GPU-Telemetrie unter Windows bestätigt:** HUD zeigt Auslastung und VRAM (z. B. „3D 13 %, 9,0 / 15,9 GB VRAM“),
  nachdem ein Dekodierfehler behoben war (siehe Phase 2).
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
| Sprache | Ablauf Wake Word → Antwort → Nachlauf, Unterbrechen, MIC-Schalter, Satzzerlegung (Test-Doubles); Bausteine mit echten Modellen gemessen |
| CLI | chat, serve (+ --voice), doctor (+ --pull, GPU-Prüfung, Sprachbausteine), memory, killswitch, voice, mic |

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
- Sprache: Antwort beginnt erst ≈ 2,4 s nach Sprechende (Ziel 1,5 s); Spracherkennung läuft nur auf dem Prozessor.
- Sprachausgabe: Pocket TTS (Stimme „stuart_bell“) atmet hörbar, seit das Kürzen wegen unsauberer Schnitte aus ist.
- Gesprochene Antworten auf Wissensfragen sind mit qwen3:8b oft noch 3–5 Sätze lang.
- Vision, Eigeninitiative, 3D: noch nicht begonnen (Phasen 6, 7, 8).

## Nächste Schritte
1. Sprache mit echtem Mikrofon prüfen: `jarvis voice devices`, ggf. `JARVIS_VOICE_INPUT_DEVICE=ISY` in `.env`,
   `jarvis voice test`, `jarvis voice say "Guten Abend, Sir."`, dann `jarvis_voice.bat`; danach
   `python scripts\bench_voice.py --mic` → Ergebnisse hier eintragen.
2. Latenz senken: Spracherkennung auf die Grafikkarte bringen (whisper.cpp mit Vulkan, Selbstbau – braucht
   Build-Werkzeuge, Freigabe des Nutzers nötig) oder eine schnellere Erkennung prüfen; Pausenerkennung (700 ms)
   nach echten Tests verkürzen; GPU-Werte im Hintergrund vorhalten, damit Statusberichte schneller starten.
3. Eigenes Wake-Word-Modell „Jarvis“ mit deutscher Aussprache trainieren.
4. Persönlichkeit bei Plauderfragen mit qwen3:8b nachschärfen.
5. Aus Phase 1 offen: `scripts/bench.py` auf dem Zielsystem.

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
| Sprache: Ende der Rede → erstes Audio | < 1,5 s | **≈ 2,4 s** ohne Werkzeug, 3,5–5,6 s mit Werkzeug (07.12.) |
| Sprache: Wake-Word-Fehlauslösungen | < 1/h | nicht aussagekräftig gemessen |
| Sprache: Wortfehlerrate (small, synthetisch) | – | 5,9 % sauber, 11,1 % mit Rauschen |
