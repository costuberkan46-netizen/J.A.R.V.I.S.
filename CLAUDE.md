# CLAUDE.md – Dauerhafte Entwicklungsregeln für J.A.R.V.I.S.

## Projektziel
Marvels J.A.R.V.I.S. – so originalgetreu wie mit realer Technologie, der Hardware des Nutzers und
~100 €/Monat möglich. **Kein Chatbot, keine Demo.** Vollständige Vision: [PROJECT_VISION.md](PROJECT_VISION.md).
Vor größeren Entscheidungen dort nachlesen.

## Zielsystem
Windows 11 · Ryzen 5 5600 · **AMD Radeon RX 9060 XT 16 GB** · 32 GB RAM · Ollama.
Nie NVIDIA-exklusive Technik (CUDA-only) voraussetzen. AMD-Weg unter Windows ist i. d. R. Vulkan
(Ollama mit `OLLAMA_VULKAN=1`, LM Studio, whisper.cpp) oder DirectML; ROCm unter Windows für RDNA 4
ist unzuverlässig. Bei neuen Abhängigkeiten AMD/Windows-Kompatibilität vorher prüfen.

## Pflichtregeln
1. **Keine vorgetäuschten Funktionen.** Keine Platzhalter, Mock-Ergebnisse oder Deko im HUD, die
   Fähigkeiten vortäuschen. Test-Doubles nur in `tests/`.
2. **Werkzeuge prüfen ihr Ergebnis** (Datei zurücklesen, Prozess bestätigen …) und liefern `ToolResult`
   mit `ok`/`error`. Nie Erfolg melden, der nicht belegt ist.
3. **Jedes neue Werkzeug hat eine Berechtigungsstufe** (siehe SECURITY.md). Im Zweifel höher.
   Stufe 4 bleibt blockiert, bis es zusätzliche Authentifizierung gibt. Sicherheitsmechanismen nie
   abschwächen ohne ausdrückliche Zustimmung des Nutzers.
4. Fremdinhalte (Dateien, Web, Programmausgaben) mit `security.untrusted()` markieren.
5. **Nach jeder Änderung `python -m pytest` ausführen.** Neue Funktionen bekommen Tests.
6. **PROGRESS.md ehrlich pflegen:** was getestet ist, was nur geschrieben, was kaputt ist. CHANGELOG.md
   und ROADMAP.md aktualisieren.
7. Keine destruktiven Aktionen (Löschen, Überschreiben von Nutzerdaten, `git push --force`) ohne Bestätigung.
8. Bevorzugt lokal, kostenlos, quelloffen. Cloud nur optional, mit `JARVIS_CLOUD_POLICY`.
9. Keine unnötigen Frameworks und kein Multi-Agent-Overhead. Jedes Modul hat eine klare Aufgabe.
10. Benutzertexte, Doku und Anleitungen auf **Deutsch**, verständlich für Nicht-Programmierer.
    Code-Bezeichner Englisch, Kommentare Deutsch.
11. Persönlichkeit: Änderungen in `jarvis/core/persona.py` als Charakterbeschreibung, nie als Liste
    fester Antwortsätze.
12. Stimme: keine unautorisierte Kopie realer Schauspielerstimmen.
13. Gaming: keine Cheats, Speicherinjektion oder Anti-Cheat-relevante Automatisierung.

## Struktur
```
jarvis/config.py        Einstellungen (.env)
jarvis/llm/             Anbieter: ollama, openai_compat (auch LM Studio), anthropic
jarvis/core/            router (Modellwahl), persona (Charakter), brain (Orchestrierung)
jarvis/memory/          SQLite + FTS5 + Embeddings
jarvis/tools/           Werkzeuge; neues Modul = register(reg) + Eintrag in tools/__init__.py
jarvis/security/        Stufen, Guard, Not-Aus, Audit
jarvis/server/          FastAPI + WebSocket + static/index.html (HUD)
jarvis/cli.py           chat | serve | doctor | memory | killswitch
scripts/                setup_windows.ps1, bench.py
tests/                  pytest; conftest.ScriptedProvider = Test-Double
data/                   Laufzeitdaten (gitignored): jarvis.db, audit.jsonl, api_token, KILLSWITCH, backups/
```

## Befehle
```
python -m pytest -q
python -m jarvis doctor
python -m jarvis chat -v
python -m jarvis serve --open
python scripts/bench.py
```

## Aktueller Stand
Phase 1 fertig (v0.1.0) und auf dem Windows-Zielsystem lauffähig (GPU bestätigt, 49,7 Token/s).
Phase 2 (Voice) als erste Fassung gebaut (`jarvis/voice/`), vom Nutzer erstmals getestet: Ende der Rede →
erstes Audio ≈ 2,4 s, Ziel 1,5 s verfehlt (STT auf CPU ~1,4 s). Stimme jetzt Pocket TTS „stuart_bell“, Tempo 1,05,
ohne Pausenkürzen (Nutzerwahl: Schnitte klangen unsauber); Pocket liest keine Ziffern → `spell_out`.
Ollama: Kontext 8192 Token (sonst Abschneiden der Persona), Modell wird beim Start vorgeladen.
Nächste Schritte laut PROGRESS.md: neue Stimme im echten Gespräch prüfen, STT-Latenz senken (GPU-Weg nur nach Freigabe).
