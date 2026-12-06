# Roadmap

Reihenfolge leicht angepasst: Das HUD ist bereits in einer ersten Form vorhanden (es wird für
Bestätigungen und Live-Daten ohnehin gebraucht); Phase 4 baut es zur vollständigen Oberfläche aus.

Legende: ✅ fertig und getestet · 🟡 teilweise · ⬜ offen

## Phase 1 – Core Intelligence ✅ (v0.1.0)
- ✅ Anbieter-Schicht: Ollama, OpenAI-kompatibel (LM Studio/llama.cpp/OpenAI), Anthropic – Streaming + Tool-Calls
- ✅ Model-Router mit Begründung, Verfügbarkeitsprüfung, Ausweichkette, Cloud-Richtlinie
- ✅ Persönlichkeit + Live-Kontext + ehrliche Einschränkungen
- ✅ Agentenschleife mit Werkzeugen, Ergebnisprüfung, Schrittlimit
- ✅ 19 Werkzeuge: System, Dateien, Programme, Shell/Python, Gedächtnis, Web-Abruf
- ✅ Berechtigungsstufen, Bestätigung, Not-Aus, Audit-Log, Untrusted-Markierung
- ✅ Gedächtnis: Gespräche, Langzeit, hybride Suche, Export/Import/Löschen
- ✅ CLI, Server (REST + WebSocket), erstes HUD mit Live-Systemdaten
- ✅ `doctor` inkl. Modell-Download und GPU-Auslagerungsprüfung; Windows-Setup-Skript; Benchmark-Skript
- ⬜ Validierung auf dem echten Windows-PC (siehe PROGRESS.md)

## Phase 2 – Voice ⬜
1. Messung STT-Kandidaten auf RX 9060 XT: whisper.cpp (Vulkan), faster-whisper (CPU int8), Whisper über
   ONNX/DirectML. Kriterien: deutsche Wortfehlerrate, Latenz für 5-s-Äußerung.
2. Wake Word: openWakeWord (onnxruntime, enthält „hey jarvis“); eigenes „Jarvis“-Modell trainieren.
3. VAD (Silero), Gesprächsmodus mit Nachlaufzeit, Rückkehr in Standby.
4. TTS-Vergleich: Piper (lokal, sehr schnell), Kokoro, XTTS/F5 mit eigener *lizenzierter* britischer
   Stimme; optional ElevenLabs/OpenAI-TTS. Satzweises Streaming.
5. Barge-in: Sprecherkennung während TTS → laufende Antwort abbrechen (Mechanismus existiert bereits).
6. Echo-Schutz: WebRTC-AEC bzw. Mikrofon-Gating während Wiedergabe.
7. Messziele: Wake-Word-Fehlauslösungen < 1/h, Ende-der-Rede→erstes Audio < 1,5 s (fast-Stufe).

## Phase 3 – Windows Integration ⬜
Lautstärke/Audio-Geräte (pycaw/Core Audio), Mediensteuerung, Monitore/Display-Profile, Screenshots,
Fenster-Management (pywinauto/UI Automation statt Mausklicks), winget-Installationen, Windows-Einstellungen,
GPU-/Temperatursensoren über LibreHardwareMonitor, Ereignisanzeige/Absturzdiagnose, Erinnerungen und
Termine (lokal + optional Outlook/Google), Autostart mit Begrüßung.

## Phase 4 – Marvel HUD ⬜
Desktop-Hülle (Tauri oder Edge im App-Modus), Vollbild/Zweitmonitor, Audio-Wellenform (echt, aus Mikrofon/TTS),
Zustände Zuhören/Recherchieren/Analysieren, Panels für Gedächtnis, Aufgaben, Protokoll, Prozesse, Netzwerk.

## Phase 5 – Advanced Memory ⬜
Automatische Extraktion von Fakten nach Gesprächen (lokales Modell, mit Prüfliste im HUD),
Projektgedächtnis (Repos/Ordner indexieren), Gesprächszusammenfassungen, Situationsgedächtnis
(aktives Fenster/Projekt), Vergessenskurve/Bereinigung, Gedächtnis-Editor im HUD.

## Phase 6 – Vision ⬜
Screenshot-/Bildschirmanalyse mit Vision-Modell, OCR (Tesseract/PaddleOCR), Webcam (OpenCV, nur auf
ausdrücklichen Befehl, sichtbare Anzeige), Objekterkennung, Dokument-/PDF-/Diagrammanalyse.

## Phase 7 – Proactive Intelligence ⬜
Monitor-Dienst (Temperaturen, Last, Speicher, Abstürze, Downloads, Internet), Prioritäten, Ruhezeiten,
Nicht-stören, Aufgabenplaner, autorisierte Routineaufgaben, Websuche (SearXNG selbst gehostet / Brave API).

## Phase 8 – Engineering Lab ⬜
Three.js-Szene im HUD, GLTF/GLB/OBJ/STL-Import, Teilebaum, Sprachbefehle (drehen, zoomen, ausblenden,
markieren, Explosionsansicht, Schnitt, Drahtgitter), Modellbibliothek mit Lizenzangaben, prozedurale
Modelle, Simulationen mit klarer Kennzeichnung schematisch/physikalisch.

## Phase 9 – Remote Access ⬜
Tailscale, PWA für iPhone (Sprache über AirPods), Laptop-Client, Wake-on-LAN (falls Hardware/BIOS/Netz es
erlauben), Push-Benachrichtigungen, Geräte-Token pro Client.

## Phase 10 – Smart Glasses ⬜
Herstellerunabhängige Client-Schnittstelle (Audio, Kamera-Frames, HUD-Text). Marktvergleich im Budget
400–500 € zum Zeitpunkt der Phase (Kamera-Zugriff, SDK, Korrekturgläser).

## Phase 11 – Optimization ⬜
Messgetriebene Optimierung (Latenz, VRAM, Qualität), Selbstverbesserungs-Workflow über Git-Branches mit
Freigabe, Backups/Wiederherstellung, Windows-Dienst mit Watchdog.
