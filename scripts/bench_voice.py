"""Messungen der Sprachbausteine auf diesem Rechner (ROADMAP Phase 2, Punkt 1 und 7).

    python scripts/bench_voice.py                 # alles mit synthetischer Sprache
    python scripts/bench_voice.py --models small large-v3-turbo
    python scripts/bench_voice.py --mic           # zusätzlich: eigene Stimme (Sätze vorlesen)

Gemessen wird:
  - Sprachausgabe (Piper): Erzeugungszeit je Satz, Echtzeitfaktor, je Stimme
  - Spracherkennung (faster-whisper, Prozessor, int8): Wortfehlerrate (WER) und Dauer je Modell,
    sauber und mit Rauschen (20 dB Signal-Rausch-Abstand)
  - Wake Word: Erkennung von „Hey Jarvis“ in verschiedenen Stimmen/Tempi, Fehlauslösungen auf
    normalen Sätzen
  - VAD: Trennung Sprache/Stille
  - Gesamtlatenz mit dem echten Sprachmodell: Erkennung + erstes Wort + erste Sprachausgabe

WICHTIG: Ohne --mic ist die Testsprache synthetisch (Piper-Stimmen). Das ist reproduzierbar, aber
optimistischer als echte Sprache im Raum. Echte Werte liefert --mic.
Ergebnisse: data/bench/voice-<zeitstempel>.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis.config import load_settings  # noqa: E402
from jarvis.voice.audio import resample  # noqa: E402
from jarvis.voice.evaluate import word_error_rate  # noqa: E402

DE = [
    "Wie sieht mein System gerade aus?",
    "Öffne bitte den Ordner Downloads.",
    "Wie warm ist meine Grafikkarte im Moment?",
    "Erinnere mich morgen um 9 Uhr an den Zahnarzttermin.",
    "Was ist der Unterschied zwischen einem Turbolader und einem Kompressor?",
    "Starte Visual Studio Code und öffne mein Projekt.",
    "Wie viel Speicherplatz ist auf Laufwerk C noch frei?",
    "Erkläre mir kurz, wie ein schwarzes Loch entsteht.",
    "Schreib eine Notiz, dass ich am Freitag die Steuererklärung abgeben muss.",
    "Welche Prozesse verbrauchen gerade am meisten Arbeitsspeicher?",
    "Prüfe bitte, ob meine Internetverbindung stabil ist.",
    "Mach die Lautstärke auf 30 Prozent.",
    "Jarvis, wie spät ist es eigentlich?",
    "Such mir die neueste Version von Python heraus.",
]
EN = [
    "What is the current GPU temperature?",
    "Open the downloads folder, please.",
    "Explain how a jet engine works in two sentences.",
    "Remind me to call my mother tomorrow evening.",
]
WAKE_PHRASES = ["Hey Jarvis", "Hey Jarvis!", "Hey, Jarvis."]


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))]


def add_noise(x: np.ndarray, snr_db: float, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    p = float(np.mean(x ** 2)) or 1e-9
    return (x + rng.normal(0, np.sqrt(p / 10 ** (snr_db / 10)), x.shape)).astype(np.float32)


def synth16(tts, text: str, lang: str) -> np.ndarray:
    a, sr = tts.synthesize(text, lang)
    return resample(a, sr, 16000)


# ---------------------------------------------------------------------- Sprachausgabe
def bench_tts(s, voices: list[tuple[str, str]]) -> dict:
    from jarvis.voice.tts import PiperTTS

    out = {}
    for lang, voice in voices:
        tts = PiperTTS(s, voices={lang: voice})
        t = time.perf_counter()
        tts.synthesize("Bereit.", lang)
        load_ms = (time.perf_counter() - t) * 1000
        times, rtf = [], []
        for text in (DE if lang == "de" else EN):
            t = time.perf_counter()
            a, sr = tts.synthesize(text, lang)
            el = time.perf_counter() - t
            times.append(el * 1000)
            rtf.append(el / (len(a) / sr))
        out[voice] = {"load_ms": round(load_ms), "mean_ms": round(statistics.mean(times)),
                      "p90_ms": round(pct(times, 90)), "rtf": round(statistics.mean(rtf), 3)}
        print(f"  TTS {voice:<24} Laden {load_ms:6.0f} ms · je Satz Ø {statistics.mean(times):5.0f} ms "
              f"(p90 {pct(times, 90):4.0f}) · Echtzeitfaktor {statistics.mean(rtf):.3f}")
    return out


# ---------------------------------------------------------------------- Spracherkennung
def bench_stt(s, models: list[str], samples: list[tuple[str, str, np.ndarray]], beams: list[int]) -> dict:
    from jarvis.voice.stt import FasterWhisperSTT

    out = {}
    for model in models:
        for beam in beams:
            stt = FasterWhisperSTT(s, model=model, beam_size=beam)
            try:
                stt.load()
            except FileNotFoundError as e:
                print(f"  {e}")
                continue
            stt.transcribe(np.zeros(16000, np.float32), language="de")  # Aufwärmen
            res = {}
            for cond in ("clean", "noise20"):
                wers, times, rtfs, errs = [], [], [], []
                for i, (ref, lang, audio) in enumerate(samples):
                    a = audio if cond == "clean" else add_noise(audio, 20, seed=i)
                    tr = stt.transcribe(a, language=lang)
                    w = word_error_rate(ref, tr.text)
                    wers.append(w)
                    times.append(tr.elapsed_ms)
                    rtfs.append(tr.elapsed_ms / 1000 / tr.audio_s)
                    if w > 0:
                        errs.append({"ref": ref, "hyp": tr.text, "wer": round(w, 3)})
                # WER über alle Wörter (gewichtet), nicht Mittel der Sätze
                total_words = sum(len(r.split()) for r, _, _ in samples)
                wer = sum(w * len(r.split()) for w, (r, _, _) in zip(wers, samples)) / total_words
                res[cond] = {"wer": round(wer, 4), "mean_ms": round(statistics.mean(times)),
                             "p90_ms": round(pct(times, 90)), "rtf": round(statistics.mean(rtfs), 3), "errors": errs}
                print(f"  STT {model:<15} beam {beam} {cond:<8} WER {wer * 100:5.1f} % · Ø {statistics.mean(times):5.0f} ms "
                      f"(p90 {pct(times, 90):5.0f}) · Echtzeitfaktor {statistics.mean(rtfs):.2f}")
            # Spracherkennung automatisch (de/en) – Zusatzkosten und Trefferquote
            t_auto, correct = [], 0
            for ref, lang, audio in samples:
                tr = stt.transcribe(audio, language="auto")
                t_auto.append(tr.elapsed_ms)
                correct += tr.language == lang
            res["auto_language"] = {"accuracy": round(correct / len(samples), 3), "mean_ms": round(statistics.mean(t_auto))}
            print(f"  STT {model:<15} beam {beam} auto     Sprache richtig {correct}/{len(samples)} · Ø "
                  f"{statistics.mean(t_auto):5.0f} ms")
            res["load_ms"] = round(stt.load_ms or 0)
            out[f"{model}/beam{beam}"] = res
    return out


# ---------------------------------------------------------------------- Wake Word + VAD
def bench_wake(s, tts_de, tts_en, negatives: list[np.ndarray]) -> dict:
    from jarvis.voice.wakeword import WakeWordDetector

    ww = WakeWordDetector(s)
    pad = np.zeros(8000, np.float32)

    def max_score(audio: np.ndarray) -> float:
        ww.reset()
        x = np.concatenate([np.zeros(16000, np.float32), audio, pad])
        pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
        return max(ww.process(pcm[i:i + 1280]) for i in range(0, len(pcm) - 1279, 1280))

    hits, total, scores = 0, 0, []
    for tts, lang in ((tts_en, "en"), (tts_de, "de")):
        for speed in (0.85, 1.0, 1.2):
            tts.speed = speed
            for phrase in WAKE_PHRASES:
                a = synth16(tts, phrase, lang)
                for cond, audio in (("clean", a), ("noise20", add_noise(a, 20, seed=total))):
                    sc = max_score(audio)
                    scores.append({"voice": tts.voice_name(lang), "speed": speed, "phrase": phrase, "cond": cond,
                                   "score": round(sc, 3)})
                    hits += sc >= s.voice_wake_threshold
                    total += 1
        tts.speed = 1.0
    # Fehlauslösungen: Wake-Detektor über alle normalen Testsätze (am Stück)
    ww.reset()
    stream = np.concatenate([np.concatenate([a, np.zeros(4000, np.float32)]) for a in negatives])
    pcm = (np.clip(stream, -1, 1) * 32767).astype(np.int16)
    false, cooldown = 0, 0
    for i in range(0, len(pcm) - 1279, 1280):
        sc = ww.process(pcm[i:i + 1280])
        cooldown = max(0, cooldown - 1)
        if sc >= s.voice_wake_threshold and cooldown == 0:
            false += 1
            cooldown = 25  # 2 s nicht doppelt zählen
    minutes = len(pcm) / 16000 / 60
    print(f"  Wake Word „{s.voice_wake_word}“: erkannt {hits}/{total} (Schwelle {s.voice_wake_threshold}) · "
          f"Fehlauslösungen {false} in {minutes:.1f} min synthetischer Sprache")
    weak = [x for x in scores if x["score"] < s.voice_wake_threshold]
    for x in weak:
        print(f"    verpasst: {x['voice']} Tempo {x['speed']} „{x['phrase']}“ {x['cond']} → {x['score']}")
    return {"detected": hits, "total": total, "false_triggers": false, "negative_minutes": round(minutes, 2),
            "scores": scores}


def bench_vad(samples: list[np.ndarray]) -> dict:
    from jarvis.voice.vad import VAD_CHUNK, SileroVAD

    vad = SileroVAD()
    t, speech_hits, speech_n, sil_false, sil_n = [], 0, 0, 0, 0
    rng = np.random.default_rng(1)
    for a in samples:
        vad.reset()
        x = np.concatenate([np.zeros(16000, np.float32), rng.normal(0, 0.003, 16000).astype(np.float32), a])
        pcm = (np.clip(x, -1, 1) * 32767).astype(np.int16)
        probs = []
        for i in range(0, len(pcm) - VAD_CHUNK + 1, VAD_CHUNK):
            t0 = time.perf_counter()
            probs.append(vad(pcm[i:i + VAD_CHUNK]))
            t.append((time.perf_counter() - t0) * 1000)
        n_sil = 32000 // VAD_CHUNK
        sil_false += sum(p >= 0.5 for p in probs[:n_sil])
        sil_n += n_sil
        # Sprachteil: Anteil der Blöcke mit Energie, die als Sprache erkannt wurden
        for k, p in enumerate(probs[n_sil:]):
            blk = a[k * VAD_CHUNK:(k + 1) * VAD_CHUNK]
            if len(blk) and np.sqrt(np.mean(blk ** 2)) > 0.02:
                speech_n += 1
                speech_hits += p >= 0.5
    res = {"speech_recall": round(speech_hits / max(1, speech_n), 3), "silence_false_rate": round(sil_false / max(1, sil_n), 4),
           "ms_per_chunk": round(statistics.mean(t), 3)}
    print(f"  VAD: Sprachblöcke erkannt {res['speech_recall'] * 100:.1f} % · Stille/Rauschen fälschlich "
          f"{res['silence_false_rate'] * 100:.2f} % · {res['ms_per_chunk']} ms je 32-ms-Block")
    return res


# ---------------------------------------------------------------------- Gesamtlatenz mit echtem Modell
async def bench_pipeline(s, stt_model: str, sample: np.ndarray, questions: list[str]) -> dict:
    from jarvis.core import Jarvis
    from jarvis.voice.speech_text import SentenceChunker, clean_for_speech
    from jarvis.voice.stt import FasterWhisperSTT
    from jarvis.voice.tts import make_tts

    stt = FasterWhisperSTT(s, model=stt_model)
    stt.load()
    stt.transcribe(np.zeros(16000, np.float32))
    tts = make_tts(s)
    tts.warmup("de")
    tmp = tempfile.mkdtemp(prefix="jarvis-bench-voice-")
    js = load_settings(overrides={"JARVIS_DATA_DIR": tmp})  # eigenes Gedächtnis – das echte bleibt unberührt
    j = Jarvis(js)
    rows = []
    try:
        async for _ in j.ask("Hallo.", force_tier="fast", channel="voice"):  # Modell laden
            pass
        for q in questions:
            t0 = time.perf_counter()
            tr = await asyncio.to_thread(stt.transcribe, sample)
            stt_ms = (time.perf_counter() - t0) * 1000
            t1 = time.perf_counter()
            ch, first_chunk_ms, first_text, ttft, text = SentenceChunker(), None, "", None, ""
            async for ev in j.ask(q, force_tier="fast", channel="voice"):
                if ev.type == "text":
                    text += ev.data["delta"]
                    if ttft is None:
                        ttft = (time.perf_counter() - t1) * 1000
                    if first_chunk_ms is None:
                        got = ch.feed(ev.data["delta"])
                        if got:
                            first_chunk_ms, first_text = (time.perf_counter() - t1) * 1000, got[0]
            if first_chunk_ms is None:
                got = ch.flush()
                first_chunk_ms, first_text = (time.perf_counter() - t1) * 1000, (got[0] if got else "")
            t2 = time.perf_counter()
            await asyncio.to_thread(tts.synthesize, clean_for_speech(first_text), "de")
            tts_ms = (time.perf_counter() - t2) * 1000
            total = stt_ms + first_chunk_ms + tts_ms
            rows.append({"question": q, "stt_ms": round(stt_ms), "ttft_ms": round(ttft or 0),
                         "first_sentence_ms": round(first_chunk_ms), "tts_first_ms": round(tts_ms),
                         "pipeline_ms": round(total), "perceived_ms": round(total + s.voice_end_silence_ms),
                         "answer": text.strip()[:300]})
            print(f"  „{q}“ → Erkennung {stt_ms:4.0f} + erster Satz {first_chunk_ms:5.0f} (erstes Wort {ttft or 0:4.0f}) "
                  f"+ Stimme {tts_ms:4.0f} = {total:5.0f} ms  (+{s.voice_end_silence_ms} ms Pausenerkennung)")
            print(f"     Antwort: {text.strip()[:160]!r}")
    finally:
        await j.aclose()
    return {"stt_model": stt_model, "rows": rows,
            "median_pipeline_ms": round(statistics.median(r["pipeline_ms"] for r in rows)),
            "median_perceived_ms": round(statistics.median(r["perceived_ms"] for r in rows))}


# ---------------------------------------------------------------------- eigene Stimme
async def record_own_voice(s) -> list[tuple[str, str, np.ndarray]]:
    from jarvis.voice.audio import Microphone, resolve_device
    from jarvis.voice.vad import VAD_CHUNK, Rechunker, RecorderConfig, SileroVAD, UtteranceRecorder

    mic = Microphone(resolve_device(s.voice_input_device, "input"))
    vad = SileroVAD()
    out = []
    print("\nBitte die folgenden Sätze nacheinander vorlesen (nichts wird gespeichert außer der Messung):")
    mic.open()
    try:
        for ref in DE:
            input(f"\n  [Enter] und dann sprechen: „{ref}“")
            while not mic.queue.empty():
                mic.queue.get_nowait()
            vad.reset()
            ch = Rechunker(VAD_CHUNK)
            rec = UtteranceRecorder(RecorderConfig(start_timeout_s=6, end_silence_ms=800, max_s=12))
            st = rec.status
            while st not in (rec.DONE, rec.TIMEOUT):
                f = await mic.read(timeout=2)
                if f is None:
                    break
                for c in ch.push(f):
                    st = rec.push(c, vad(c))
            print("   ✓" if st == rec.DONE else "   – nichts gehört, übersprungen")
            if st == rec.DONE:
                out.append((ref, "de", rec.audio()))
    finally:
        mic.close()
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="+", default=["small", "medium", "large-v3-turbo"])
    ap.add_argument("--beams", nargs="+", type=int, default=[1])
    ap.add_argument("--mic", action="store_true", help="zusätzlich eigene Stimme messen")
    ap.add_argument("--skip-llm", action="store_true", help="Gesamtlatenz mit Sprachmodell überspringen")
    ap.add_argument("--pipeline-model", default=None, help="Whisper-Modell für die Gesamtlatenz")
    ap.add_argument("--pipeline-only", action="store_true", help="nur die Gesamtlatenz messen")
    args = ap.parse_args()
    try:  # Ausgabe in Datei/Pipe läuft unter Windows sonst in cp1252 und scheitert an „→“
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass

    from jarvis.voice.tts import PiperTTS

    s = load_settings()
    result: dict = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "synthetic": True}
    tts = PiperTTS(s)
    if args.pipeline_only:
        samples = [(r, "de", synth16(tts, r, "de")) for r in DE if r.startswith("Jarvis, wie spät")]
    else:
        print("Sprachausgabe")
        voices = [("de", s.voice_tts_de), ("de", "de_DE-thorsten-high"), ("de", "de_DE-thorsten-medium"),
                  ("en", s.voice_tts_en)]
        result["tts"] = bench_tts(s, list(dict.fromkeys(voices)))

        print("\nTestsprache erzeugen …")
        samples = [(r, "de", synth16(tts, r, "de")) for r in DE] + [(r, "en", synth16(tts, r, "en")) for r in EN]
        print(f"  {len(samples)} Sätze, Ø {statistics.mean(len(a) / 16000 for *_, a in samples):.1f} s")

        print("\nSpracherkennung (synthetische Stimme)")
        result["stt"] = bench_stt(s, args.models, samples, args.beams)
        print("\nWake Word")
        result["wake"] = bench_wake(s, PiperTTS(s), PiperTTS(s), [a for *_, a in samples])
        print("\nSprachaktivität (VAD)")
        result["vad"] = bench_vad([a for *_, a in samples])

    if args.mic and not args.pipeline_only:
        own = asyncio.run(record_own_voice(s))
        if own:
            print("\nSpracherkennung (eigene Stimme)")
            result["stt_own_voice"] = bench_stt(s, args.models, own, args.beams)

    if not args.skip_llm:
        print("\nGesamtlatenz (echtes Sprachmodell, Stufe fast)")
        model = args.pipeline_model or s.voice_stt_model
        q_audio = next(a for r, _, a in samples if r.startswith("Jarvis, wie spät"))
        try:
            result["pipeline"] = asyncio.run(bench_pipeline(
                s, model, q_audio, ["Wie spät ist es?", "Wie geht es dir heute?", "Wie sieht mein System aus?"]))
            print(f"  Median: {result['pipeline']['median_pipeline_ms']} ms Verarbeitung, "
                  f"≈ {result['pipeline']['median_perceived_ms']} ms gefühlt ab Sprechende")
        except Exception as e:
            print(f"  nicht möglich: {type(e).__name__}: {e}")
            result["pipeline"] = {"error": str(e)}

    out = s.data_dir / "bench" / f"voice-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nGespeichert: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
