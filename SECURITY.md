# Sicherheit

J.A.R.V.I.S. darf den Computer bedienen – deshalb gilt: leistungsfähig, aber immer unter Kontrolle.

## Berechtigungsstufen (umgesetzt)

| Stufe | Bedeutung | Verhalten | Beispiele |
|---|---|---|---|
| 1 READ | Lesen/Analysieren | immer erlaubt | `system_status`, `read_file` (in freigegebenen Ordnern), `recall`, `fetch_url` (öffentlich) |
| 2 SAFE | harmlos, reversibel | ohne Rückfrage, wenn `JARVIS_AUTO_APPROVE_LEVEL=2` (Standard); bei `1` mit Rückfrage | `open`, neue Datei anlegen, `remember` |
| 3 CONFIRM | größere Auswirkung | **immer** Bestätigung, Ablehnung nach Timeout (120 s) | `run_shell`, `run_python`, Datei überschreiben, `move_path`, `close_application`, `forget`, Lesen außerhalb der Freigaben, lokale Netzwerkadressen abrufen, Cloud-Übertragung |
| 4 CRITICAL | kritisch | **grundsätzlich blockiert** | (derzeit kein Tool; reserviert für Zahlungen, Sicherheitseinstellungen, Massenlöschung) |

Einige Stufen sind dynamisch: Dieselbe Aktion ist innerhalb der freigegebenen Ordner
(`JARVIS_ALLOWED_ROOTS`) Stufe 1/2 und außerhalb Stufe 3.

**Löschen** von Dateien gibt es bewusst nicht. Überschreiben legt vorher eine Sicherung in
`data/backups/` an.

## Not-Aus

- Datei `data/KILLSWITCH`. Solange sie existiert, sind nur Stufe-1-Aktionen erlaubt – prozessübergreifend
  und über Neustarts hinweg.
- Auslösen: HUD-Knopf „Not-Aus“, `/notaus` im Chat, `python -m jarvis killswitch on`, REST
  `POST /api/killswitch`, oder die Datei einfach anlegen.
- Im HUD bricht der Not-Aus zusätzlich die laufende Antwort ab.

## Aktionsprotokoll

`data/audit.jsonl` (append-only): jede Autorisierungsentscheidung mit Tool, Stufe, Argumenten,
Ergebnis und Begründung, jedes Tool-Ergebnis mit Dauer. Werte von Schlüsseln wie `password`, `token`,
`api_key`, `secret`, `pin` werden als `***` protokolliert; lange Werte gekürzt. Einsehbar per
`GET /api/audit`.

## Prompt-Injection

- Inhalte aus Dateien, Webseiten und Programmausgaben werden in `<untrusted source="…">` eingeschlossen,
  mit dem Hinweis, dass es Daten und keine Anweisungen sind. Der Charakter-Prompt verbietet ausdrücklich,
  darin enthaltene Aufforderungen zu befolgen.
- Das ist eine Abschwächung, kein Beweis. Die eigentliche Schutzschicht ist, dass **alle folgenreichen
  Aktionen (Stufe 3) unabhängig vom Modell eine menschliche Bestätigung brauchen** und Stufe 4 blockiert ist.
- `fetch_url` auf private/lokale IP-Adressen (Router, NAS) ist Stufe 3 – gegen „lies mal 192.168.0.1“-Tricks.

## Cloud und Privatsphäre

- Standard: rein lokal. Cloud-Modelle nur, wenn ein API-Schlüssel gesetzt **und** ein Cloud-Modell
  konfiguriert ist.
- `JARVIS_CLOUD_POLICY=ask` (Standard): vor der ersten Übertragung eines Gesprächs wird gefragt
  (Gesprächsverlauf + Erinnerungen gehen an den Anbieter). `never` schließt Cloud vollständig aus.
- Keine Telemetrie. Netzwerkzugriffe nur: Ollama/lokaler Server, konfigurierte Cloud-API, `fetch_url`,
  Online-Check (TCP zu 1.1.1.1:443, DNS-Auflösung von example.com).

## Server

- Bindet standardmäßig nur an `127.0.0.1`.
- Jeder API-/WebSocket-Zugriff außer `/health` braucht das Token (`data/api_token`, 256 Bit, beim
  ersten Start zufällig erzeugt; Vergleich in konstanter Zeit).
- Für Fernzugriff (Phase 9) **keine Portfreigabe im Router**, sondern Tailscale/WireGuard.

## Geheimnisse

- API-Schlüssel in `.env` (von Git ausgeschlossen). `.env.example` enthält keine Werte.
- Geplant (Phase 9/11): Speicherung im Windows Credential Manager (`keyring`) statt Klartext-.env,
  verschlüsselte Ablage sensibler Erinnerungen (DPAPI).
- Das Gedächtnis-Tool soll laut Charakter keine Passwörter speichern; technisch erzwungen wird das noch
  nicht (offener Punkt).

## Selbstveränderung

J.A.R.V.I.S. hat in Phase 1 kein Werkzeug, um seinen eigenen Code oder diese Regeln zu ändern.
Spätere Selbstverbesserung (Phase 11) erfolgt nur als Vorschlag in einem separaten Git-Branch mit
Tests und ausdrücklicher Freigabe.

## Noch nicht umgesetzt (ehrlich)

- Mikrofon-/Kamera-Abschaltung: entfällt, solange es keine Mikrofon-/Kamerafunktion gibt (Phase 2/6);
  wird mit diesen Phasen als Hardware-nahe Sperre + sichtbare Anzeige im HUD gebaut.
- Zusätzliche Authentifizierung für Stufe 4 (z. B. Windows Hello) – Stufe 4 ist bis dahin blockiert.
- Begrenzung autonomer Aktionen pro Zeitraum – relevant ab Phase 7 (Eigeninitiative).
