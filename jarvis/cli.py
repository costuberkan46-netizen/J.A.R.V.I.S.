"""Kommandozeile: Chat, Server, Diagnose, Gedächtnisverwaltung, Not-Aus."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import subprocess
import sys
import webbrowser
from pathlib import Path

from . import __version__
from .config import PROJECT_ROOT, load_settings
from .security import ActionRequest

if sys.platform == "win32":
    os.system("")  # ANSI-Farben im Windows-Terminal aktivieren
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        sys.stdin.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:
        pass

C = {"cyan": "\033[96m", "dim": "\033[2m", "yellow": "\033[93m", "red": "\033[91m", "green": "\033[92m",
     "bold": "\033[1m", "reset": "\033[0m"}


def c(color: str, text: str) -> str:
    return f"{C[color]}{text}{C['reset']}"


# ---------------------------------------------------------------------- Chat
async def chat(args: argparse.Namespace) -> None:
    from .core import Jarvis

    jarvis = Jarvis()
    warm = asyncio.create_task(jarvis.warmup())  # Modell vorab laden, während der Nutzer tippt
    conv: int | None = None
    from .version import build_label

    print(c("cyan", "J.A.R.V.I.S.") + c("dim", f" {build_label()} – /hilfe für Befehle, /ende zum Beenden"))

    async def confirmer(req: ActionRequest) -> bool:
        print()
        print(c("yellow", f"  ⚠ Bestätigung erforderlich (Stufe {int(req.level)}): ") + req.summary)
        ans = await asyncio.to_thread(input, c("yellow", "  Ausführen? [j/N] "))
        return ans.strip().lower() in {"j", "ja", "y", "yes"}

    tier: str | None = None
    try:
        while True:
            try:
                text = (await asyncio.to_thread(input, c("bold", "\nSie › "))).strip()
            except EOFError:
                break
            if not text:
                continue
            if text.startswith("/"):
                cmd, _, rest = text[1:].partition(" ")
                if cmd in {"ende", "exit", "quit"}:
                    break
                if cmd in {"hilfe", "help"}:
                    print(c("dim", "  /status  /neu  /stufe fast|smart|cloud|auto  /merken <text>  /gedächtnis [suche]\n"
                                   "  /vergessen <id>  /notaus  /notaus aus  /ende"))
                elif cmd == "status":
                    print(json.dumps(await jarvis.health(), indent=2, ensure_ascii=False))
                elif cmd == "neu":
                    conv = None
                    print(c("dim", "  Neues Gespräch."))
                elif cmd == "stufe":
                    tier = None if rest in {"", "auto"} else rest
                    print(c("dim", f"  Modellstufe: {tier or 'automatisch'}"))
                elif cmd == "merken" and rest:
                    mid, new = await jarvis.memory.add(rest, "note", 3, "cli")
                    print(c("dim", f"  Gespeichert (#{mid}{'' if new else ', aktualisiert'})."))
                elif cmd in {"gedächtnis", "gedaechtnis", "memory"}:
                    items = await jarvis.memory.search(rest, k=20, min_score=0.25) if rest else jarvis.memory.list(limit=30)
                    for m in items:
                        print(f"  #{m.id:<4} [{m.kind}] {m.content}")
                    if not items:
                        print(c("dim", "  (leer)"))
                elif cmd == "vergessen" and rest.isdigit():
                    print(c("dim", "  Gelöscht." if jarvis.memory.delete(int(rest)) else "  Nicht gefunden."))
                elif cmd == "notaus":
                    if rest == "aus":
                        jarvis.guard.release_killswitch()
                        print(c("green", "  Not-Aus aufgehoben."))
                    else:
                        jarvis.guard.engage_killswitch("CLI")
                        print(c("red", "  NOT-AUS AKTIV. Nur lesende Aktionen."))
                else:
                    print(c("dim", "  Unbekannter Befehl. /hilfe"))
                continue

            printed_header = False
            task_text = ""
            try:
                async for ev in jarvis.ask(text, conv, confirmer, force_tier=tier):
                    if ev.type == "route" and args.verbose:
                        print(c("dim", f"  [{ev.data['model']} · {', '.join(ev.data['reasons'])}]"))
                    elif ev.type == "text":
                        if not printed_header:
                            print(c("cyan", "\nJARVIS › "), end="", flush=True)
                            printed_header = True
                        print(ev.data["delta"], end="", flush=True)
                        task_text += ev.data["delta"]
                    elif ev.type == "tool_start":
                        printed_header = False
                        print(c("dim", f"\n  ▸ {ev.data['name']} {json.dumps(ev.data['arguments'], ensure_ascii=False)[:120]}"))
                    elif ev.type == "tool_end":
                        mark = c("green", "✓") if ev.data["ok"] else c("red", "✗")
                        err = f" – {ev.data['error'][:160]}" if ev.data.get("error") else ""
                        print(c("dim", f"  {mark} {ev.data['name']}{err}"))
                    elif ev.type in {"error", "notice"}:
                        print(c("red" if ev.type == "error" else "dim", f"\n  {ev.data['message']}"))
                    elif ev.type == "done":
                        conv = ev.data["conversation_id"]
                        m = ev.data.get("metrics") or {}
                        if args.verbose and m:
                            print(c("dim", f"\n  [{m.get('ttft_ms')} ms bis erstes Wort · {m.get('total_ms')} ms gesamt]"))
                print()
            except KeyboardInterrupt:
                print(c("dim", "\n  Unterbrochen."))
    finally:
        warm.cancel()
        await jarvis.aclose()


# ---------------------------------------------------------------------- Server
def _port_in_use(host: str, port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex(("127.0.0.1" if host in {"0.0.0.0", "localhost"} else host, port)) == 0


def _open_when_ready(url: str, host: str, port: int) -> None:
    """Öffnet den Browser erst, wenn der Server wirklich antwortet."""
    import threading
    import time

    def wait() -> None:
        for _ in range(60):
            if _port_in_use(host, port):
                webbrowser.open(url)
                return
            time.sleep(0.25)
    threading.Thread(target=wait, daemon=True).start()


def serve(args: argparse.Namespace) -> int:
    import uvicorn

    from .server.app import create_app

    s = load_settings()
    host = args.host or s.host
    port = args.port or s.port
    if _port_in_use(host, port):
        print(c("red", f"Anschluss {port} ist bereits belegt – vermutlich läuft J.A.R.V.I.S. schon in einem anderen "
                       "Fenster (z.B. aus einem anderen Projektordner)."))
        print("Bitte das andere J.A.R.V.I.S.-Fenster schließen und erneut starten, oder in der .env einen anderen "
              "JARVIS_PORT eintragen.")
        return 1
    if host not in {"127.0.0.1", "localhost", "::1"}:
        print(c("yellow", f"Achtung: Server lauscht auf {host} – im Netzwerk erreichbar. Nur in vertrauenswürdigen "
                          "Netzen bzw. über VPN (z.B. Tailscale) verwenden."))
    url = f"http://{'127.0.0.1' if host in {'0.0.0.0', '::'} else host}:{port}/?token={s.api_token}"
    from .version import build_label

    print(c("cyan", "J.A.R.V.I.S. ") + c("dim", build_label()))
    print(c("cyan", "HUD: ") + url)
    print(c("dim", "Dieses Fenster offen lassen. Beenden mit Strg+C oder Fenster schließen."))
    if args.open:
        _open_when_ready(url, host, port)
    if args.voice:
        print(c("dim", "Sprachmodus wird geladen (einige Sekunden) – Wake Word „Hey Jarvis“. Mikrofon-Schalter im HUD."))
    uvicorn.run(create_app(voice=args.voice), host=host, port=port, log_level="warning")
    return 0


# ---------------------------------------------------------------------- Diagnose
async def doctor(args: argparse.Namespace) -> int:
    from .llm import ProviderError, build_providers, split_model_ref

    s = load_settings()
    problems = 0

    def line(ok: bool | None, label: str, detail: str = "") -> None:
        nonlocal problems
        mark = c("green", "OK  ") if ok else c("yellow", "INFO") if ok is None else c("red", "FEHLT")
        if ok is False:
            problems += 1
        print(f"  {mark} {label}" + (c("dim", f" – {detail}") if detail else ""))

    print(c("cyan", "J.A.R.V.I.S. Systemdiagnose\n"))
    line(sys.version_info >= (3, 11), f"Python {platform.python_version()}", "3.11 oder neuer nötig")
    line(True, f"Betriebssystem {platform.system()} {platform.release()}")
    gpu = _detect_gpu()
    line(None, "Grafikkarte", gpu or "nicht ermittelt")
    line(os.access(s.data_dir, os.W_OK), f"Datenordner {s.data_dir}")
    line(None, "Freigegebene Ordner", "; ".join(str(p) for p in s.allowed_roots) or "keine")

    providers = build_providers(s)
    ollama = providers["ollama"]
    try:
        installed = await ollama.list_models()
        line(True, f"Ollama erreichbar ({s.ollama_url})", f"{len(installed)} Modell(e) installiert")
    except ProviderError as e:
        installed = None
        line(False, "Ollama", f"{e}. Installation: https://ollama.com/download/windows")

    missing: list[tuple[str, bool]] = []  # (modell, zählt als offener Punkt)
    for label, ref in (("Schnelles Modell", s.model_fast), ("Starkes Modell", s.model_smart),
                       ("Vision-Modell (ab Phase 6)", s.model_vision), ("Embedding-Modell", s.embed_model),
                       ("Cloud-Modell", s.model_cloud)):
        if not ref:
            line(None, label, "nicht konfiguriert (optional)")
            continue
        try:
            pname, model = split_model_ref(ref)
        except ValueError as e:
            line(False, label, str(e))
            continue
        p = providers.get(pname)
        if p is None:
            line(False, f"{label}: {ref}", f"Anbieter '{pname}' nicht eingerichtet (API-Schlüssel/URL in .env?)")
        elif pname == "ollama":
            ok = installed is not None and await p.has_model(model)
            later = "Phase 6" in label  # wird erst später gebraucht
            line(True if ok else (None if later else False), f"{label}: {ref}",
                 "" if ok else f"ollama pull {model}")
            if not ok and installed is not None:
                missing.append((model, not later))
        else:
            line(True if p.is_cloud else await p.has_model(model), f"{label}: {ref}",
                 f"Cloud, Richtlinie: {s.cloud_policy}" if p.is_cloud else "")

    if missing and args.pull:
        for model, counted in missing:
            if not counted:  # erst in einer späteren Phase nötig -> nicht nachfragen
                continue
            ans = input(c("yellow", f"  Modell '{model}' jetzt herunterladen? [j/N] ")).strip().lower()
            if ans in {"j", "ja", "y"} and await _pull(s.ollama_url, model) and counted:
                problems -= 1
    elif missing:
        print(c("dim", "\n  Tipp: `python -m jarvis doctor --pull` lädt fehlende Modelle nach Rückfrage herunter."))

    if installed is not None:
        await _check_gpu(s.ollama_url, s.model_fast, line)

    _doctor_voice(s, line)
    line(None, "Not-Aus", "AKTIV" if s.killswitch_path.exists() else "bereit")
    line(None, "HUD-Zugang", f"http://{s.host}:{s.port}/?token=…  (Token in {s.data_dir / 'api_token'})")
    for p in providers.values():
        await p.aclose()
    print()
    print(c("green", "Alles bereit.") if problems == 0 else c("yellow", f"{problems} Punkt(e) offen – siehe oben."))
    return 0 if problems == 0 else 1


def _doctor_voice(s, line) -> None:
    """Sprachsteuerung ist optional: Fehlendes wird als Hinweis gezeigt, nicht als Fehler gezählt."""
    from .voice.models import missing_packages, status

    miss = missing_packages()
    if miss:
        line(None, "Sprachsteuerung", f"Pakete fehlen ({', '.join(miss)}) – optional: "
             "python -m pip install -e \".[voice]\"")
        return
    for m in status(s):
        line(True if m.present else None, f"Sprache {m.kind}: {m.name}", "" if m.present else "jarvis voice setup")
    try:
        from .voice.audio import device_name, resolve_device

        dev = resolve_device(s.voice_input_device, "input")
        line(True, "Mikrofon", device_name(dev, "input") + ("" if s.voice_input_device else " (Windows-Standard)"))
    except Exception as e:
        line(False, "Mikrofon", str(e))
    line(None, "Mikrofon-Schalter", "AUS (jarvis mic on)" if s.mic_off_path.exists() else "freigegeben")


def _detect_gpu() -> str:
    try:
        if sys.platform == "win32":
            out = subprocess.run(["powershell", "-NoProfile", "-Command",
                                  "(Get-CimInstance Win32_VideoController).Name"],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace",
                                 timeout=10).stdout
        else:
            out = subprocess.run(["sh", "-c", "lspci 2>/dev/null | grep -iE 'vga|3d|display'"],
                                 capture_output=True, text=True, timeout=5).stdout
        return " | ".join(x.strip() for x in out.splitlines() if x.strip())
    except Exception:
        return ""


async def _check_gpu(base_url: str, fast_ref: str, line) -> None:
    """Prüft, ob das schnelle Modell wirklich auf der Grafikkarte rechnet.

    1. VRAM-Anteil laut Ollama (/api/ps, size_vram).
    2. Gemessene Geschwindigkeit. Der VRAM-Wert allein reicht nicht: Bei RX-9000-Karten unter
       Windows meldet Ollama teils "100 % GPU", rechnet aber auf der CPU. Die Messung ist dagegen
       physikalisch eindeutig: Pro erzeugtem Token muss das ganze Modell einmal gelesen werden,
       also gilt effektive Speicherbandbreite ≈ Token/s × Modellgröße. Dual-Channel-DDR4 schafft
       höchstens ~50 GB/s, die RX 9060 XT ~320 GB/s. Ab 80 GB/s rechnet sicher die GPU.
    """
    import httpx

    from .llm import split_model_ref

    try:
        _, model = split_model_ref(fast_ref)
        async with httpx.AsyncClient(base_url=base_url, timeout=180) as client:
            r = await client.post("/api/generate", json={
                "model": model, "prompt": "Zähle von 1 bis 60, nur die Zahlen mit Kommas.", "stream": False,
                "think": False, "keep_alive": "5m", "options": {"num_predict": 96, "temperature": 0}})
            r.raise_for_status()
            gen = r.json()
            ps = (await client.get("/api/ps")).json().get("models", [])
    except Exception as e:
        line(None, "GPU-Prüfung", f"nicht möglich: {e}")
        return
    entry = next((m for m in ps if m.get("name", "").split(":")[0] == model.split(":")[0]), ps[0] if ps else {})
    size, vram = entry.get("size") or 0, entry.get("size_vram") or 0
    pct = round(100 * vram / size) if size else 0
    line(None if pct >= 90 else False, f"VRAM-Anteil {model}", f"{pct}% laut Ollama"
         + ("" if pct >= 90 else " – Modell liegt (teilweise) im Arbeitsspeicher"))

    count, dur = gen.get("eval_count") or 0, gen.get("eval_duration") or 0
    if not count or not dur or not size:
        line(None, "Geschwindigkeit", "keine Messwerte von Ollama erhalten")
        return
    tps = count / (dur / 1e9)
    bw = tps * size / 1e9
    detail = f"{tps:.1f} Token/s (≈ {bw:.0f} GB/s effektiv)"
    if bw >= 80:
        line(True, "Grafikkarte rechnet", detail)
    elif bw < 50:
        line(False, "Grafikkarte rechnet nicht", detail + " – das ist Prozessor-Tempo. Abhilfe: "
             "OLLAMA_VULKAN=1 setzen und Ollama neu starten (siehe README)")
    else:
        line(None, "Grafikkarte unklar", detail + " – langsamer als erwartet, evtl. teilweise auf der CPU")


async def _pull(base_url: str, model: str) -> bool:
    import httpx

    async with httpx.AsyncClient(timeout=None) as client:
        async with client.stream("POST", f"{base_url}/api/pull", json={"model": model}) as r:
            last = ""
            async for ln in r.aiter_lines():
                if not ln:
                    continue
                d = json.loads(ln)
                if "error" in d:
                    print(c("red", f"    {d['error']}"))
                    return False
                status = d.get("status", "")
                if d.get("total") and d.get("completed"):
                    status += f" {d['completed'] * 100 // d['total']}%"
                if status != last:
                    print(f"\r    {status[:70]:<70}", end="", flush=True)
                    last = status
    print(c("green", f"\n    {model} installiert."))
    return True


# ---------------------------------------------------------------------- Gedächtnis
async def memory_cmd(args: argparse.Namespace) -> None:
    from .core import Jarvis

    j = Jarvis()
    try:
        if args.action == "list":
            for m in j.memory.list(limit=500):
                print(f"#{m.id:<5} [{m.kind:<10}] (★{m.importance}) {m.content}")
        elif args.action == "search":
            for m in await j.memory.search(" ".join(args.rest), k=20, min_score=0.25):
                print(f"#{m.id:<5} {m.score:.2f} [{m.kind}] {m.content}")
        elif args.action == "export":
            out = Path(args.rest[0]) if args.rest else PROJECT_ROOT / "jarvis-memory-export.json"
            out.write_text(json.dumps(j.memory.export(), ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"Exportiert nach {out}")
        elif args.action == "import":
            n = await j.memory.import_memories(json.loads(Path(args.rest[0]).read_text(encoding="utf-8")))
            print(f"{n} neue Erinnerungen importiert")
        elif args.action == "delete":
            for mid in args.rest:
                print(f"#{mid}: {'gelöscht' if j.memory.delete(int(mid)) else 'nicht gefunden'}")
        elif args.action == "reindex":
            print(f"{await j.memory.reindex()} Embeddings neu berechnet")
        elif args.action == "wipe":
            if input("Wirklich das GESAMTE Gedächtnis inkl. Gesprächen löschen? Tippen Sie LÖSCHEN: ") == "LÖSCHEN":
                j.memory.wipe()
                print("Gedächtnis gelöscht.")
    finally:
        await j.aclose()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="jarvis", description="J.A.R.V.I.S. – Just A Rather Very Intelligent System")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd")
    p_chat = sub.add_parser("chat", help="Textgespräch im Terminal (Standard)")
    p_chat.add_argument("-v", "--verbose", action="store_true", help="Routing und Latenz anzeigen")
    p_srv = sub.add_parser("serve", help="Server + HUD im Browser starten")
    p_srv.add_argument("--host")
    p_srv.add_argument("--port", type=int)
    p_srv.add_argument("--open", action="store_true", help="HUD im Browser öffnen")
    p_srv.add_argument("--voice", action="store_true", help="Sprachmodus im Server starten (Mikrofon dieses PCs)")
    p_doc = sub.add_parser("doctor", help="Systemvoraussetzungen prüfen")
    p_doc.add_argument("--pull", action="store_true", help="Fehlende Ollama-Modelle nach Rückfrage laden")
    p_mem = sub.add_parser("memory", help="Gedächtnis verwalten")
    p_mem.add_argument("action", choices=["list", "search", "export", "import", "delete", "reindex", "wipe"])
    p_mem.add_argument("rest", nargs="*")
    p_kill = sub.add_parser("killswitch", help="Not-Aus an/aus")
    p_kill.add_argument("state", choices=["on", "off", "status"])
    p_voice = sub.add_parser("voice", help="Sprachmodus (Wake Word „Hey Jarvis“) und Sprach-Hilfsbefehle")
    p_voice.add_argument("action", nargs="?", default="run", choices=["run", "devices", "setup", "say", "test"],
                         help="run = Sprachmodus (Standard), devices = Audiogeräte, setup = Modelle laden, "
                              "say <text> = Stimme testen, test = Mikrofontest")
    p_voice.add_argument("rest", nargs="*")
    p_voice.add_argument("-v", "--verbose", action="store_true", help="Latenzen anzeigen")
    p_voice.add_argument("--all", action="store_true", help="devices: alle Audio-Schnittstellen zeigen")
    p_mic = sub.add_parser("mic", help="Mikrofon an/aus (wirkt sofort, auch auf laufende Sprachmodi)")
    p_mic.add_argument("state", choices=["on", "off", "status"])

    args = ap.parse_args(argv)
    if args.cmd in (None, "chat"):
        if args.cmd is None:
            args.verbose = False
        asyncio.run(chat(args))
    elif args.cmd == "serve":
        return serve(args)
    elif args.cmd == "doctor":
        return asyncio.run(doctor(args))
    elif args.cmd == "memory":
        asyncio.run(memory_cmd(args))
    elif args.cmd == "killswitch":
        s = load_settings()
        if args.state == "on":
            s.killswitch_path.write_text("CLI\n", encoding="utf-8")
        elif args.state == "off" and s.killswitch_path.exists():
            s.killswitch_path.unlink()
        print("Not-Aus:", "AKTIV" if s.killswitch_path.exists() else "aus")
    elif args.cmd == "voice":
        from .voice.console import main as voice_main

        return voice_main(args.action, args.rest, args.verbose, args.all)
    elif args.cmd == "mic":
        from .security import AuditLog

        s = load_settings()
        if args.state == "off":
            s.mic_off_path.write_text("CLI\n", encoding="utf-8")
            AuditLog(s.audit_path).write("mic_off", via="CLI")
        elif args.state == "on" and s.mic_off_path.exists():
            s.mic_off_path.unlink()
            AuditLog(s.audit_path).write("mic_on", via="CLI")
        print("Mikrofon:", "AUS" if s.mic_off_path.exists() else "freigegeben (aktiv, solange ein Sprachmodus läuft)")
    return 0
