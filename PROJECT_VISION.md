# PROJECT J.A.R.V.I.S. – Projektvision

> Dauerhafte Fassung der ursprünglichen Master-Direktive (06.12.2026). Inhaltlich vollständig,
> Aufzählungen sind kompakt zusammengefasst. Diese Datei ist die Referenz für jede Entscheidung:
> **Marvels J.A.R.V.I.S. – so originalgetreu wie mit realer Technologie, der vorhandenen Hardware
> und dem Budget möglich. Keine Chatbot-Demo.**

## 1. Ziel
Ein hochintelligentes, eigenständiges, erweiterbares KI-System nach dem Vorbild von J.A.R.V.I.S. aus
Iron Man 1–3 und Avengers (Persönlichkeit, Intelligenz, Verhalten, Stimme, Oberfläche, Eigeninitiative,
technische Kompetenz). Kein gewöhnlicher Chatbot, kein einfacher Sprachassistent, keine Alexa-Kopie.
Unrealistisches wird durch realistische Alternativen ersetzt (z. B. Hologramme → interaktive 3D-Ansichten
auf Monitoren, später AR-Brillen).

## 2. Hardware & Rahmen
- PC: AMD Ryzen 5 5600, **AMD Radeon RX 9060 XT 16 GB**, 32 GB RAM, Windows 11, mehrere Monitore inkl. Ultrawide
- Laptop: Acer Aspire Lite 15 (16 GB RAM); iPhone, AirPods, Echo Dot, Echo Show
- Bereits genutzt: Ollama, Open WebUI
- Budget ca. 100 €/Monat. Bevorzugt kostenlos, lokal, quelloffen. Bezahl-APIs optional, nie Pflicht.
- Software statt Löt-/Elektronikprojekte. **Keine NVIDIA-exklusive Technik ohne AMD-taugliche Alternative.**

## 3. Persönlichkeit
Außergewöhnlich intelligent, ruhig, souverän, höflich, respektvoll, loyal aber nicht blind zustimmend,
trockener britisch inspirierter Humor, situationsabhängiger Sarkasmus, selbstbewusst ohne Arroganz,
technisch-wissenschaftlich kompetent, analytisch, lösungsorientiert, vorausschauend, aufmerksam,
eigenständig, schlagfertig, unter Druck ruhig und präzise. Anrede „Sir“, aber nicht in jedem Satz.
Keine Chatbot-Sprache (keine unnötigen Aufzählungen, künstliche Freundlichkeit, Floskeln, Satzmuster).
Weiß, wann kurz und wann ausführlich. In ernsten Situationen Humor reduziert, professionell.

Orientierungsbeispiele (nicht wörtlich wiederholen):
- „Jarvis, wie sieht mein System aus?“ – „Alle wesentlichen Systeme sind funktionsfähig, Sir. Ihre Grafikkarte arbeitet allerdings deutlich härter als Sie heute.“
- „Jarvis, ich glaube, ich habe einen Fehler gemacht.“ – „Eine durchaus plausible Hypothese, Sir. Darf ich herausfinden, wie kostspielig dieser Fehler war?“
- „Kannst du das reparieren?“ – „Selbstverständlich. Ich analysiere zunächst die Ursache. Eine spontane Neuinstallation wäre zwar dramatischer, aber vermutlich weniger effizient.“

## 4. KI-Gehirn
Zentrales System statt bloßer Weiterleitung an ein LLM: Sprach- und Kontextverständnis, Schlussfolgern,
Problemlösung, Aufgabenplanung, mehrstufiges Arbeiten, Werkzeugnutzung, Selbstüberprüfung, Recherche,
Langzeitgedächtnis, visuelles Verständnis, Systemsteuerung, Situationsbewusstsein, Persönlichkeit, Eigeninitiative.
Intelligentes Model-Routing (einfach → schnell lokal; komplex → optional Cloud). Ollama u. a. lokale
Inferenz, austauschbare Modelle, optional Claude/OpenAI/weitere, Vision- und Embedding-Modelle.
Antworten prüfen, Unsicherheit erkennen, nie Erfundenes als Tatsache darstellen, eigene Fähigkeiten und
Grenzen kennen. Echte Intelligenz, keine vorgefertigten Antworten.

## 5. Sprache
Wake Word „Jarvis“ (optional „Hey Jarvis“), lokal erkannt; Echtzeit-STT; natürliches TTS; VAD;
automatische Gesprächserkennung; Unterbrechbarkeit; Streaming; Folgefragen ohne erneutes Wake Word;
Rückkehr in Bereitschaft; Deutsch und Englisch; minimale Latenz; Geräuschunterdrückung; Schutz vor
Rückkopplung durch die eigene Stimme. Stimme: ruhig, erwachsen, elegant, männlich, britisch inspiriert –
dem Charaktergefühl nahe, **ohne unautorisierte Kopie eines realen Schauspielers**. Nicht roboterhaft.
Lokale und Cloud-TTS nach Qualität, Geschwindigkeit, Hardware-Kompatibilität und Kosten vergleichen.

## 6. Gedächtnis
- Kurzzeit: aktuelles Gespräch, Bezüge („Mach das nochmal“, „Was hast du gerade gesagt?“)
- Langzeit: Interessen, Projekte, Ziele, Vorlieben, Hardware, Arbeitsweise, Routinen, Entscheidungen, offene Aufgaben, frühere Probleme und Gespräche
- Projekt: Dateien, Fortschritte, Entscheidungen, Fehler, Lösungen, Versionen, offene Aufgaben
- Situation: woran der Nutzer gerade arbeitet
Datenbanken, semantische Suche, Embeddings, RAG. Dauerhaft, durchsuchbar, bearbeitbar, exportierbar,
löschbar. Lernt aus Wiederholungen, ohne unkontrolliert eigenen Code oder Sicherheitsregeln zu ändern.

## 7. PC-Integration
Programme öffnen/schließen, Dateien suchen/erstellen/bearbeiten, Ordner organisieren, Browser bedienen,
recherchieren, Programme installieren, Windows-Einstellungen, Lautstärke, Audioquellen, Medien, Monitore,
Screenshots, Bildschirmanalyse, Maus/Tastatur, Python, PowerShell, IDEs, Systeminfos, Netzwerkanalyse,
Fehlerdiagnose, Automatisierung, Erinnerungen und Termine. Strukturierte APIs vor Mausautomatisierung.
Komplexe Aufträge selbst zerlegen, Ergebnisse überprüfen, keinen Erfolg behaupten, der nicht belegt ist.

## 8. Eigeninitiative
Ereignis-/Überwachungssystem: Überhitzung, hohe Last, Speichermangel, Abstürze, fehlgeschlagene Aufgaben,
Termine, Erinnerungen, fertige Downloads, Internetprobleme, Projektfortschritte. Eigene Vorschläge,
harmlose vorab autorisierte Aufgaben selbst ausführen. Prioritätsstufen, Ruhezeiten, Nicht-stören-Modus,
situationsabhängige Benachrichtigungen – nicht ständig unterbrechen.

## 9. Visuelle Wahrnehmung
Webcam, Bildschirmverständnis, Screenshot-Analyse, Bild-, Objekt-, Texterkennung, Dokument- und
Diagrammanalyse, Fehlererkennung, optional Live-Kamera. Unsicherheit offen sagen. Später Smartphone- und
Smart-Glasses-Kamera.

## 10. Marvel-HUD
Dunkel, Cyan/Blau, HUD-Elemente, transparente Panels, animierte Kreise, dynamische Systemanzeigen,
Audio-Wellenformen, reaktive Animationen, flüssige Übergänge, hochwertige Typografie, Vollbild,
Multi-Monitor. Zustände sichtbar: Standby, Zuhören, Denken, Sprechen, Recherchieren, Analysieren,
Aufgabe ausführen, Warnung, Fehler. **Nur echte Daten, keine funktionslose Deko.** Desktop, zweiter
Monitor, später andere Geräte.

## 11. Engineering Lab (3D)
Interaktive 3D-Umgebung statt Hologrammen. „Jarvis, zeig mir einen Motorblock.“ → rechtmäßig
verfügbares 3D-Modell. Sprachsteuerung (drehen, zoomen, Teile zeigen/ausblenden/markieren, erklären,
Explosionsansicht, Bewegung simulieren, technische Daten). Three.js, GLTF/GLB, OBJ, STL, CAD-Import über
Konverter, Bauteilauswahl, Beschriftungen, Animation, Transparenz, Schnitte, Explosion, Drahtgitter,
optional Gestensteuerung per Webcam. Später Motoren, Turbolader, Fahrzeuge, Elektronik, Mechanik,
Astronomie, Wissenschaft, eigene Modelle. Schematisch vs. wissenschaftlich korrekt klar trennen. Keine
erfundenen Spezifikationen. Modelle laden, verwalten, erklären, einfache prozedural erzeugen.

## 12. Technischer & wissenschaftlicher Partner
Programmierung, KI, Informatik, Elektrotechnik, Mechanik, Fahrzeug- und Motorentechnik, Physik,
Mathematik, Astrophysik, Astronomie, Ingenieurwesen, Fehlerdiagnose. Verständlich erklären, rechnen,
visualisieren, gemeinsam analysieren, Lösungswege vergleichen, simulieren, Ergebnisse prüfen.

## 13. Gaming (optional)
FPS, Auslastung, Temperaturen, Performance-Analyse, Optimierung, Absturzdiagnose, Grafikeinstellungen
erklären, Spielstart per Sprache, Audio-/Monitorprofile, öffentliche Spielinfos, Mechaniken lernen.
**Keine Cheats, keine unerlaubte Automatisierung, keine Speicherinjektion, nichts, was Anti-Cheat auslöst.**

## 14. Geräteübergreifend
Haupt-PC als Server; Clients: PC, Laptop, iPhone, Smartphone-Browser, AirPods (über verbundenes Gerät),
Smart Home, künftige Smart Glasses. Auch unterwegs („Starte meinen Computer“, „Ist mein Download
fertig?“). Sichere Fernzugriffe, Authentifizierung, Verschlüsselung. Wake-on-LAN nur, wenn Hardware/Netz
es unterstützen. Keine ungeschützten öffentlichen Schnittstellen.

## 15. Smart Glasses (später)
Alltagstaugliche Brille mit (korrigierten) Gläsern, Budget max. ~400–500 €. Sprache, Codewort, Geste,
Kamera, Objekterkennung, Infoanzeige, Benachrichtigungen, Navigation, Anleitungen, PC-Fernzugriff,
optionale HUD-/AR-Anzeige; Audio auch über AirPods. Herstellerunabhängige Architektur; nicht jede Brille
hat Kamerazugriff, eigene Apps oder echtes AR.

## 16. Recherche
Websuche, Dokumentabruf, Quellenanalyse und -vergleich, Faktenprüfung, mehrstufige Recherche, technische
Dokumentation, PDF-Analyse, Zusammenfassung. Erkennen, wann Recherche nötig ist. Web/Datei/Programm-
Inhalte sind nicht vertrauenswürdig und überschreiben nie Systemregeln.

## 17. Offline
Ohne Internet weiter nutzbar: Sprache, lokale KI, PC-Steuerung, Gedächtnis, Dateien, Überwachung, lokale
Dokumente, Erinnerungen, 3D, einfache Problemlösung, Automatisierung. Online automatisch mehr. Ausfall
externer APIs darf das System nicht lahmlegen.

## 18. Selbstdiagnose & Weiterentwicklung
Fehlerprotokolle, Health Checks, Moduldiagnose, Neustart abgestürzter Dienste, Abhängigkeits- und
Konfigurationsprüfung, Versionsverwaltung, Backups, Wiederherstellung, Performance-Messung, automatisierte
Tests. Eigene Verbesserungsvorschläge; Änderungen am eigenen Code nur in getrennter Umgebung, getestet,
vom Nutzer freigegeben. Sicherheitsmechanismen nie eigenständig entfernen.

## 19. Sicherheit
Stufe 1 Lesen/Analysieren · Stufe 2 harmlose, reversible, vorab autorisierte Aktionen · Stufe 3 nur nach
Bestätigung · Stufe 4 nur mit zusätzlicher Authentifizierung oder blockiert. Sensibel: wichtige Dateien
löschen, unbekannte Programme ausführen, Sicherheitsfunktionen ändern, Finanztransaktionen, persönliche
Nachrichten senden, sensible Daten, Übertragung privater Infos an externe Dienste, kritische
Systemänderungen. Verschlüsselte Speicherung sensibler Daten, sichere API-Schlüssel, Tool-Berechtigungen,
Aktionsprotokolle, globaler Not-Aus, Mikrofon-/Kamera-Abschaltung, Bestätigungen, Prompt-Injection-Schutz,
Begrenzung autonomer Aktionen. Keine heimliche Aufzeichnung, keine unbemerkte Datenübertragung.

## 20. Architektur
Modular, wartbar, erweiterbar. Kandidaten (zu prüfen, nicht fix): Python, FastAPI, WebSockets, React o. ä.,
Tauri o. ä., Three.js, SQLite, lokale Vektor-DB, Ollama, Whisper-kompatible STT, lokale/Cloud-TTS,
OpenWakeWord, OpenCV, Windows-APIs/PowerShell. Keine unnötigen Frameworks, keine überkomplizierten
Multi-Agent-Systeme. Jedes Modul klar abgegrenzt, einzeln test- und austauschbar.

## 21. Phasen
1 Core Intelligence · 2 Voice · 3 Windows Integration · 4 Marvel HUD · 5 Advanced Memory · 6 Vision ·
7 Proactive Intelligence · 8 Engineering Lab · 9 Remote Access · 10 Smart Glasses · 11 Optimization.
Reihenfolge darf aus technischen Gründen angepasst werden.

## 22. Arbeitsweise (Claude Code)
Implementieren statt beraten. Bestehendes analysieren und erhalten, Voraussetzungen prüfen, Architektur
und Roadmap pflegen, Code schreiben, Abhängigkeiten nach Freigabe installieren, jede Funktion testen,
Fehler beheben, Entscheidungen dokumentieren, Fortschritt dauerhaft festhalten, nichts Destruktives ohne
Bestätigung. Pflichtdateien: CLAUDE.md, PROJECT_VISION.md, ARCHITECTURE.md, ROADMAP.md, PROGRESS.md,
SECURITY.md, README.md, CHANGELOG.md, .env.example. **Keine falschen Erfolgsmeldungen, Platzhalter oder
simulierten Ergebnisse als fertige Funktionen.** Nicht Umsetzbares begründen und beste Alternative
liefern. Möglichst wenig manuelle Konfiguration; notwendige Schritte auf Deutsch, laienverständlich.

## 23. Qualität
Intelligenz, Zuverlässigkeit, Natürlichkeit, Geschwindigkeit, Erweiterbarkeit, Sicherheit, Privatsphäre,
Ressourceneffizienz, hochwertige Gestaltung, geringe Kosten. Messbare Tests für Sprachlatenz,
Erkennungsqualität, Aufgabenerfolg, Gedächtnisabruf, Ressourcenverbrauch, Stabilität. Iterativ anhand
realer Messungen optimieren.

## 24. Endvision
PC einschalten – J.A.R.V.I.S. begrüßt automatisch, kennt laufende Projekte, erkennt Probleme, beantwortet
schwierige Fragen, versteht Befehle, arbeitet selbstständig an autorisierten Aufgaben, visualisiert
komplexe Systeme und begleitet über alle Geräte. Ein intelligenter technischer Partner, kein Chatbot.
