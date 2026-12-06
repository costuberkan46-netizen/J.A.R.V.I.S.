# Architektur

## Überblick

```
                ┌──────────────────────── Clients ─────────────────────────┐
                │ CLI (jarvis chat) │ HUD (Browser) │ später: Voice, iPhone,│
                │                   │               │ Laptop, Smart Glasses │
                └─────────┬─────────┴───────┬───────┴──────────┬────────────┘
                          │ in-process      │ WebSocket/REST (Token)
                          ▼                 ▼
┌──────────────────────────────── jarvis.core.Jarvis ─────────────────────────────────┐
│  ask(text) ─► Router ─► Persona/Kontext ─► Agentenschleife ─► BrainEvents (Stream)    │
│                │             │                 │    ▲                                 │
│                ▼             ▼                 ▼    │ Tool-Ergebnisse                 │
│         llm.* Provider   memory.Store     tools.Registry ─► security.Guard            │
│   (Ollama / local /      (SQLite + FTS5    (system, files,   (Stufen 1–4, Not-Aus,    │
│    Anthropic / OpenAI)    + Embeddings)     apps, execute,    Bestätigung, Audit)      │
│                                             memory, web)                               │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

Ein einzelner Python-Prozess. Kein Multi-Agent-Framework, keine Message-Queue – das ist für einen
Einzelnutzer-Assistenten unnötige Komplexität. Spätere Dienste (Voice, Monitoring, Vision) werden als
eigene asyncio-Tasks oder Subprozesse angebunden und kommunizieren über dieselben BrainEvents.

## Module

| Modul | Aufgabe | Austauschbar durch |
|---|---|---|
| `jarvis/config.py` | Einstellungen aus `.env`/Umgebung, API-Token-Erzeugung | – |
| `jarvis/llm/` | Einheitliche Schnittstelle `LLMProvider.chat()` (Streaming + Tool-Calls), `embed()` | jeden Anbieter mit eigener Klasse |
| `jarvis/core/router.py` | Einstufung fast/smart/cloud, Verfügbarkeitsprüfung, Ausweichkette | LLM-basierter Klassifikator (später) |
| `jarvis/core/persona.py` | Charakter, Arbeitsregeln, Live-Zustand, Einschränkungen | – |
| `jarvis/core/brain.py` | Orchestrierung, Agentenschleife, Cloud-Freigabe, Messwerte | – |
| `jarvis/memory/` | Gespräche, Langzeit-Erinnerungen, hybride Suche, Export/Import | sqlite-vec, LanceDB |
| `jarvis/tools/` | Werkzeuge mit Schema, Berechtigungsstufe, Prüfung des Ergebnisses | Plug-in-Module mit `register()` |
| `jarvis/security/` | Stufen, Bestätigung, Not-Aus, Audit-Log, Untrusted-Markierung | – |
| `jarvis/server/` | FastAPI: REST, WebSocket, HUD-Auslieferung | – |
| `jarvis/cli.py` | Chat, Server, Diagnose (`doctor`), Gedächtnis, Not-Aus | – |

## Datenfluss einer Anfrage

1. Nutzertext wird gespeichert (`messages`).
2. Parallel: Routing-Entscheidung, Gedächtnissuche (RAG), Online-Check.
3. Cloud-Modelle nur nach Richtlinie (`never/ask/auto`); bei `ask` einmal pro Gespräch Bestätigung.
4. Systemprompt = Charakter + aktueller Zustand (Zeit, Modell, Online, Werkzeuge, Not-Aus) + bekannte
   Einschränkungen + relevante Erinnerungen. Dazu Gesprächsverlauf (Standard 20 Nachrichten).
5. Agentenschleife (max. 8 Schritte): Modell streamt Text oder fordert Werkzeuge an. Jeder Aufruf:
   Argumentprüfung → Stufenbestimmung (teils dynamisch, z. B. Pfad innerhalb/außerhalb freigegebener
   Ordner) → `Guard.authorize` → Ausführung → strukturiertes Ergebnis (`OK …` / `FEHLER: …`) zurück ans Modell.
6. Fällt ein Anbieter aus, bevor Text gestreamt wurde, übernimmt das nächste Modell der Kette.
7. Antwort + Messwerte (TTFT, Gesamtzeit, Tools, Tokens) werden gespeichert.

## Model-Routing

Heuristik (`classify`): Fachbegriffe, Erklärfragen, Code/Tracebacks, Gründlichkeitswunsch,
Mehrschrittigkeit und Länge ergeben einen Score. `<3` → fast, `3–8` → smart, `≥9` → cloud.
„Frag Claude …“ erzwingt Cloud, „kurz/schnell“ drückt auf fast. Jede Entscheidung hat Begründungen,
die im HUD/CLI (`-v`) sichtbar sind. Ausweichreihenfolge: fast→smart→cloud, smart→cloud→fast,
cloud→smart→fast; Cloud als Ausweichziel nur bei Richtlinie `auto`.

### Modellwahl für RX 9060 XT (16 GB VRAM)

| Stufe | Standard | Größe (Q4) | Begründung |
|---|---|---|---|
| fast | `qwen3:8b` | ≈5 GB | gutes natives Tool-Calling, Deutsch solide, schnell |
| smart | `qwen3:14b` | ≈9 GB | deutlich stärker, passt noch komplett in 16 GB |
| vision | `gemma3:12b` | ≈8 GB | multimodal (Phase 6) |
| embed | `bge-m3` | ≈1,2 GB | mehrsprachig, gut für Deutsch |

Beide Chat-Modelle gleichzeitig im VRAM sind knapp (≈14 GB + Kontext). Ollama entlädt bei Bedarf
automatisch; `JARVIS_OLLAMA_KEEP_ALIVE` steuert das. Die tatsächlichen Werte misst `scripts/bench.py`.

### AMD-Kompatibilität (Stand Recherche 12/2026 – auf dem Zielsystem verifizieren)

- Ollamas Windows-ROCm-Unterstützung für RDNA 4 (RX 9060/9070) ist unzuverlässig; es gibt Berichte,
  dass Modelle trotz Anzeige „100 % GPU“ auf der CPU laufen. Empfohlener Weg: **Vulkan-Backend**
  (`OLLAMA_VULKAN=1`). `python -m jarvis doctor` misst über `/api/ps` (`size_vram`), ob ein Modell
  wirklich im VRAM liegt.
- Alternative ohne Ollama: **LM Studio** (llama.cpp mit Vulkan) über den Anbieter `local`
  (`JARVIS_OPENAI_COMPAT_URL`).
- Für Phase 2 (Spracherkennung) ist **whisper.cpp mit Vulkan** der wahrscheinlichste AMD-taugliche
  Weg; faster-whisper (CTranslate2) läuft auf AMD unter Windows nicht offiziell. Wird zu Beginn von
  Phase 2 gemessen.

## Gedächtnis

SQLite (`data/jarvis.db`, WAL):
- `conversations`, `messages` – vollständiger Verlauf mit Metadaten
- `memories` – Inhalt, Kategorie (`fact, preference, project, task, decision, problem, routine,
  hardware, note`), Wichtigkeit 1–5, Quelle, Nutzung, Embedding (float32), Embedding-Modell
- `memories_fts` – FTS5-Volltextindex, per Trigger synchron

Suche: Cosinus-Ähnlichkeit (numpy) über alle Embeddings des aktuellen Modells + BM25-Volltext;
Zusammenführung mit leichter Gewichtung nach Wichtigkeit. Ohne Embedding-Modell läuft die Suche
automatisch rein über Volltext. Nahezu identische Erinnerungen (Cosinus ≥ 0,93) werden aktualisiert
statt doppelt gespeichert. Modellwechsel: `python -m jarvis memory reindex`.

Warum keine separate Vektordatenbank: Bei einigen tausend Einträgen ist numpy im Millisekundenbereich
und spart eine Abhängigkeit. Die Schnittstelle `MemoryStore.search` erlaubt späteren Austausch.

## Sicherheit
Siehe [SECURITY.md](SECURITY.md).

## Erweiterung: neues Werkzeug

```python
# jarvis/tools/beispiel.py
from ..security import Level
from .base import ToolResult, schema

def register(reg):
    @reg.tool("set_volume", "Systemlautstärke setzen (0–100).",
              schema(["percent"], percent={"type": "integer"}), Level.SAFE, category="audio")
    async def set_volume(ctx, args):
        ...  # ausführen
        ...  # Ergebnis prüfen (z. B. Lautstärke zurücklesen)
        return ToolResult(True, {"percent": args["percent"], "verified": True})
```
Danach in `jarvis/tools/__init__.py` eintragen und einen Test in `tests/` ergänzen.

## Geplante Ergänzungen der Architektur
- **Voice-Dienst** (Phase 2): Mikrofon → VAD → Wake Word → STT → `Jarvis.ask` → Satz-Chunking → TTS →
  Lautsprecher; Barge-in über Abbruch des laufenden `ask`-Tasks (bereits im WebSocket umgesetzt).
- **Monitor-Dienst** (Phase 7): periodische Sensorik → Ereignisse mit Priorität → Benachrichtigungs-
  Richtlinie (Ruhezeiten, Nicht-stören) → HUD/Voice.
- **Desktop-Hülle** (Phase 4): Tauri oder Browser im App-/Kiosk-Modus um das bestehende HUD.
- **Fernzugriff** (Phase 9): Tailscale (WireGuard) statt offener Ports; Token bleibt Pflicht.
