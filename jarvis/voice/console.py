"""Terminal-Befehle für die Sprachsteuerung: jarvis voice [run|devices|setup|say|test]."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from typing import Any

from ..config import Settings, load_settings
from ..security import ActionRequest

C = {"cyan": "\033[96m", "dim": "\033[2m", "yellow": "\033[93m", "red": "\033[91m", "green": "\033[92m",
     "bold": "\033[1m", "reset": "\033[0m"}


def c(color: str, text: str) -> str:
    return f"{C[color]}{text}{C['reset']}"


def _check_ready(s: Settings, need_models: bool = True) -> bool:
    from .models import VOICE_PACKAGES, missing_packages, status

    miss = missing_packages()
    if miss:
        print(c("red", "Für die Sprachsteuerung fehlen Pakete: ") + ", ".join(f"{m} ({VOICE_PACKAGES[m]})" for m in miss))
        print("Installieren mit:  .venv\\Scripts\\python -m pip install -e \".[voice]\"")
        return False
    if need_models:
        absent = [m for m in status(s) if not m.present]
        if absent:
            print(c("red", "Es fehlen Sprachmodelle: ") + ", ".join(f"{m.name} ({m.kind})" for m in absent))
            print("Herunterladen mit:  jarvis voice setup")
            return False
    return True


# ---------------------------------------------------------------------- Geräte
def devices(all_apis: bool = False) -> int:
    from .audio import list_devices, resolve_device

    s = load_settings()
    try:
        chosen_in = resolve_device(s.voice_input_device, "input")
        chosen_out = resolve_device(s.voice_output_device, "output")
    except ValueError as e:
        print(c("red", str(e)))
        chosen_in = chosen_out = None
    devs = list_devices(all_apis)
    for kind, key, chosen, env in (("Mikrofone", "inputs", chosen_in, "JARVIS_VOICE_INPUT_DEVICE"),
                                   ("Wiedergabegeräte", "outputs", chosen_out, "JARVIS_VOICE_OUTPUT_DEVICE")):
        print(c("cyan", f"\n{kind}") + c("dim", f"  (Auswahl in .env: {env}=<Nummer oder Namensteil>)"))
        for d in devs:
            if d[key] <= 0:
                continue
            default = d["default_input" if key == "inputs" else "default_output"]
            mark = "►" if (chosen == d["index"]) or (chosen is None and default) else " "
            tag = c("dim", " [Windows-Standard]") if default else ""
            print(f"  {mark} {d['index']:>3}  {d['name']}{tag}" + c("dim", f"  ({d['api']}, {d['samplerate']} Hz)"))
    return 0


# ---------------------------------------------------------------------- Einrichtung
def setup() -> int:
    from .models import download, status

    s = load_settings()
    if not _check_ready(s, need_models=False):
        return 1
    absent = [m for m in status(s) if not m.present]
    if not absent:
        print(c("green", "Alle Sprachmodelle sind vorhanden."))
        return 0
    print("Folgende Modelle werden heruntergeladen (nach data/models/):")
    for m in absent:
        print(f"  • {m.name} ({m.kind})")
    if input(c("yellow", "Jetzt herunterladen? [j/N] ")).strip().lower() not in {"j", "ja", "y"}:
        return 1
    errors = download(s)
    for e in errors:
        print(c("red", "  " + e))
    print(c("green", "Fertig.") if not errors else c("red", "Nicht alles konnte geladen werden."))
    return 0 if not errors else 1


# ---------------------------------------------------------------------- Sprachausgabe testen
async def say(text: str, lang: str = "de") -> int:
    from .audio import Speaker, resolve_device
    from .speech_text import clean_for_speech
    from .tts import make_tts

    s = load_settings()
    if not _check_ready(s):
        return 1
    tts = make_tts(s)
    spoken = clean_for_speech(text or "Guten Tag, Sir. Alle Systeme sind bereit.", lang)
    t = time.perf_counter()
    audio, rate = await asyncio.to_thread(tts.synthesize, spoken, lang)
    print(c("dim", f"  Stimme {tts.voice_name(lang)}: {len(audio) / rate:.1f} s Audio in "
                   f"{(time.perf_counter() - t) * 1000:.0f} ms erzeugt (inkl. Laden)"))
    sp = Speaker(resolve_device(s.voice_output_device, "output"))
    await sp.play(audio, rate)
    await sp.finish()
    return 0


# ---------------------------------------------------------------------- Mikrofontest
async def mic_test() -> int:
    from .audio import Microphone, device_name, resolve_device
    from .stt import FasterWhisperSTT
    from .vad import VAD_CHUNK, Rechunker, RecorderConfig, SileroVAD, UtteranceRecorder

    s = load_settings()
    if not _check_ready(s):
        return 1
    dev = resolve_device(s.voice_input_device, "input")
    print(c("cyan", "Mikrofontest") + c("dim", f" – {device_name(dev, 'input')}"))
    print(c("dim", "  Lade Spracherkennung …"))
    stt = FasterWhisperSTT(s)
    await asyncio.to_thread(stt.load)
    vad, chunker = SileroVAD(), Rechunker(VAD_CHUNK)
    rec = UtteranceRecorder(RecorderConfig(start_timeout_s=8, end_silence_ms=s.voice_end_silence_ms, max_s=15))
    mic = Microphone(dev)
    print(c("yellow", "  Bitte jetzt einen Satz sprechen (bis 15 s). Es wird nichts gespeichert."))
    mic.open()
    peak = -120.0
    try:
        status = rec.status
        while status not in (rec.DONE, rec.TIMEOUT):
            frame = await mic.read(timeout=2)
            if frame is None:
                print(c("red", "\n  Vom Mikrofon kommen keine Daten."))
                return 1
            peak = max(peak, mic.level_db)
            bar = "█" * max(0, int((mic.level_db + 60) / 2))
            print(f"\r  Pegel {mic.level_db:6.1f} dB {bar:<30} {status:<10}", end="", flush=True)
            for chunk in chunker.push(frame):
                status = rec.push(chunk, vad(chunk))
                if status in (rec.DONE, rec.TIMEOUT):
                    break
    finally:
        mic.close()
    print()
    if mic.native_rate != 16000:
        print(c("dim", f"  Gerät nimmt mit {mic.native_rate} Hz auf, wird auf 16 kHz umgerechnet."))
    if peak < -45:
        print(c("yellow", f"  Sehr leise (Spitze {peak:.0f} dB). Richtiges Mikrofon? `jarvis voice devices`"))
    if status == rec.TIMEOUT:
        print(c("yellow", "  Keine Sprache erkannt."))
        return 1
    tr = await asyncio.to_thread(stt.transcribe, rec.audio())
    print(c("green", "  Erkannt: ") + (tr.text or "(nichts)") + c("dim", f"  [{tr.language}, {tr.audio_s:.1f} s Audio, "
                                                                      f"{tr.elapsed_ms:.0f} ms, Modell {tr.model}]"))
    return 0


# ---------------------------------------------------------------------- Sprachmodus
class ConsolePrinter:
    LABELS = {"standby": "Bereit – Wake Word „Hey Jarvis“", "listening": "Höre zu …", "muted": "Mikrofon AUS",
              "transcribing": "Erkenne …"}

    def __init__(self, verbose: bool):
        self.verbose = verbose
        self.header = False

    def handle(self, ev: dict[str, Any]) -> None:
        t = ev.get("type")
        if t == "voice_state":
            st = ev["state"]
            if st in self.LABELS and not (st == "listening" and ev.get("followup")):
                self._end_line()
                print(c("dim" if st != "muted" else "red", f"  ● {self.LABELS[st]}"))
            elif st == "listening":
                self._end_line()
                print(c("dim", "  ● Folgefrage möglich …"))
        elif t == "voice_mic":
            print(c("green" if ev["open"] else "red", "  Mikrofon " + ("AN" if ev["open"] else "AUS")))
        elif t == "voice_transcript":
            if ev["usable"]:
                print(c("bold", "\nSie (gesprochen) › ") + ev["text"])
            else:
                print(c("dim", f"  (nicht verstanden{': ' + ev['text'] if ev['text'] else ''})"))
        elif t == "text":
            if not self.header:
                print(c("cyan", "JARVIS › "), end="", flush=True)
                self.header = True
            print(ev["delta"], end="", flush=True)
        elif t == "tool_start":
            self._end_line()
            print(c("dim", f"  ▸ {ev['name']} {json.dumps(ev['arguments'], ensure_ascii=False)[:120]}"))
        elif t == "tool_end":
            mark = c("green", "✓") if ev["ok"] else c("red", "✗")
            print(c("dim", f"  {mark} {ev['name']}") + (c("dim", " – " + ev["error"][:160]) if ev.get("error") else ""))
        elif t in ("error", "notice"):
            self._end_line()
            print(c("red" if t == "error" else "dim", f"  {ev['message']}"))
        elif t == "done":
            self._end_line()
        elif t == "voice_metrics" and self.verbose:
            print(c("dim", f"  [{ev.get('audio_s')} s gesprochen · Erkennung {ev.get('stt_ms')} ms · erstes Wort "
                           f"des Modells {ev.get('ttft_ms')} ms · erste Sprachausgabe {ev.get('first_audio_ms')} ms "
                           f"nach Pausenerkennung (+{ev.get('end_silence_ms')} ms Pause) · {ev.get('model')}]"))

    def _end_line(self) -> None:
        if self.header:
            print()
            self.header = False


async def run(verbose: bool = False) -> int:
    from ..core import Jarvis
    from ..version import build_label
    from .audio import device_name
    from .service import VoiceService, build_components

    s = load_settings()
    if not _check_ready(s):
        return 1
    print(c("cyan", "J.A.R.V.I.S. – Sprachmodus") + c("dim", f" {build_label()}"))
    jarvis = Jarvis(s)
    warm = asyncio.create_task(jarvis.warmup())  # Sprachmodell lädt parallel zu den Sprachbausteinen
    try:
        comps = await asyncio.to_thread(build_components, s, lambda m: print(c("dim", m)))
    except Exception as e:
        print(c("red", f"Sprachbausteine konnten nicht geladen werden: {e}"))
        warm.cancel()
        await jarvis.aclose()
        return 1
    print(c("dim", "  Sprachmodell wird vorbereitet …"))
    res = await warm
    if res["ok"]:
        print(c("dim", f"  Sprachmodell {res['model']} bereit"
                       + (f" (geladen in {res['load_s']:.1f} s)" if res.get("load_s") else "")
                       + (" – Ollama wurde gestartet" if res.get("started") else "")))
    else:
        print(c("yellow", f"  Sprachmodell nicht bereit: {res['message']}"))
    print(c("dim", f"  Mikrofon: {device_name(comps.mic.device, 'input')} · Ausgabe: "
                   f"{device_name(comps.speaker.device, 'output')}"))
    print(c("dim", f"  Erkennung: Whisper {s.voice_stt_model} ({s.voice_stt_compute}, Prozessor) · Sprache: "
                   f"{s.voice_language} · Stimmen: {s.voice_tts_de} / {s.voice_tts_en}"))
    print(c("dim", "  Mikrofon aus: `jarvis mic off` in einem anderen Fenster · Beenden: Strg+C\n"))

    printer = ConsolePrinter(verbose)

    async def confirmer(req: ActionRequest) -> bool:
        printer._end_line()
        print(c("yellow", f"  ⚠ Bestätigung erforderlich (Stufe {int(req.level)}): ") + req.summary)
        ans = await asyncio.to_thread(input, c("yellow", "  Ausführen? [j/N] "))
        return ans.strip().lower() in {"j", "ja", "y", "yes"}

    svc = VoiceService(jarvis, comps, emit=printer.handle, confirmer=confirmer)
    try:
        await svc.run()
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        svc.stop()
        await jarvis.aclose()
        print(c("dim", "\n  Sprachmodus beendet, Mikrofon geschlossen."))
    return 0


def main(action: str, rest: list[str], verbose: bool = False, all_apis: bool = False) -> int:
    if sys.platform == "win32":
        import os

        os.system("")
    if action == "devices":
        return devices(all_apis)
    if action == "setup":
        return setup()
    if action == "say":
        lang = "en" if rest and rest[0] in {"--en", "-en"} else "de"
        words = [w for w in rest if w not in {"--en", "-en"}]
        return asyncio.run(say(" ".join(words), lang))
    if action == "test":
        return asyncio.run(mic_test())
    try:
        return asyncio.run(run(verbose))
    except KeyboardInterrupt:
        return 0
