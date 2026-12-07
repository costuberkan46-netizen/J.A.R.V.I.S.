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

## Mikrofon und Sprache (Phase 2)

- **Mikrofon-Schalter:** Datei `data/MIC_OFF`. Solange sie existiert, ist der Audiostrom geschlossen – nicht
  nur stummgeschaltet. Wirkt prozessübergreifend und über Neustarts hinweg (wie der Not-Aus). Schalten über
  den MIC-Knopf im HUD-Kopf, `jarvis mic off|on`, `POST /api/voice/mic?on=false` oder die Datei selbst.
  Jede Änderung steht im Aktionsprotokoll (`mic_off`/`mic_on`).
- **Sichtbar:** Das HUD zeigt „MIC LIVE“ (grün, blinkend) nur, wenn der Sprachmodus das Mikrofon tatsächlich
  geöffnet hat; zusätzlich zeigt Windows sein eigenes Mikrofonsymbol in der Taskleiste.
- **Keine Aufzeichnung:** Audio wird nur im Arbeitsspeicher verarbeitet und nie auf die Festplatte
  geschrieben. Gespeichert wird nur der erkannte Text der Anfrage – wie bei einer Texteingabe (im Verlauf
  als „gesprochen“ markiert).
- **Alles lokal:** Wake Word, Sprachaktivitätserkennung, Spracherkennung und Sprachausgabe laufen auf diesem
  PC. Ins Internet geht nur, was die Cloud-Richtlinie für das Sprachmodell ohnehin erlaubt.
- **Keine Freigabe per Zuruf:** Aktionen der Stufe 3 werden im Sprachmodus nie per Sprache bestätigt – ein
  verhörtes „Ja“ darf nichts auslösen. J.A.R.V.I.S. sagt, dass eine Bestätigung nötig ist; freigegeben wird
  im HUD-Dialog bzw. im Terminal. Ist kein HUD offen, wird abgelehnt.
- **Unterbrechen:** Wake Word während einer Antwort, Stopp-Knopf im HUD oder Not-Aus brechen die laufende
  Antwort sofort ab.
- Die Spracherkennung kann sich verhören. Der Charakter-Prompt weist das Modell im Sprachmodus an, bei
  unklaren Anfragen nachzufragen; die eigentliche Schutzschicht bleiben die Berechtigungsstufen.

## Selbstveränderung

J.A.R.V.I.S. hat in Phase 1 kein Werkzeug, um seinen eigenen Code oder diese Regeln zu ändern.
Spätere Selbstverbesserung (Phase 11) erfolgt nur als Vorschlag in einem separaten Git-Branch mit
Tests und ausdrücklicher Freigabe.

## Noch nicht umgesetzt (ehrlich)

- Kamera-Abschaltung: entfällt, solange es keine Kamerafunktion gibt (Phase 6). Mikrofon-Schalter siehe oben.
- Sprecherkennung (nur die Stimme des Nutzers akzeptieren): nicht vorhanden. Wer im Raum „Hey Jarvis“ sagt,
  kann Fragen stellen und Aktionen der Stufen 1–2 auslösen; Stufe 3 braucht weiterhin die Bestätigung am Bildschirm.
- Zusätzliche Authentifizierung für Stufe 4 (z. B. Windows Hello) – Stufe 4 ist bis dahin blockiert.
- Begrenzung autonomer Aktionen pro Zeitraum – relevant ab Phase 7 (Eigeninitiative).
