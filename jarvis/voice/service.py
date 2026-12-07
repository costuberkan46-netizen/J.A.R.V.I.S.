"""Gesprächsablauf per Sprache.

    Bereitschaft ──„Hey Jarvis“──► Zuhören ──Stille──► Erkennen ──► Denken/Sprechen ──► Nachlauf
         ▲                            │ Zeitüberschreitung                              │ (Folgefrage ohne
         └────────────────────────────┴─────────────────────────────────────────────────┘  Wake Word)

- Das Mikrofon läuft nur, solange es nicht abgeschaltet ist (Datei data/MIC_OFF, prozessübergreifend
  wie der Not-Aus). Abgeschaltet = Audiostrom geschlossen.
- Während J.A.R.V.I.S. spricht, wird nicht aufgenommen (Schutz vor der eigenen Stimme). Unterbrechen
  geht mit dem Wake Word (Barge-in) oder dem Stopp-Knopf.
- Antworten werden satzweise gesprochen, während das Modell noch schreibt.
- Audio wird nie gespeichert; ins Gedächtnis kommt nur der erkannte Text – wie bei einer Texteingabe.

Die Bausteine (Mikrofon, Wake Word, VAD, STT, TTS, Lautsprecher) werden übergeben; dadurch ist der
Ablauf mit Test-Doubles prüfbar (tests/test_voice.py).
"""

from __future__ import annotations

import asyncio
import inspect
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from ..security import ActionRequest, Confirmer
from .speech_text import SentenceChunker, clean_for_speech, closing_kind
from .vad import VAD_CHUNK, Rechunker, RecorderConfig, UtteranceRecorder

STANDBY, LISTENING, TRANSCRIBING, THINKING, SPEAKING, MUTED, OFF = (
    "standby", "listening", "transcribing", "thinking", "speaking", "muted", "off")

Emit = Callable[[dict[str, Any]], Awaitable[None] | None]

_CONFIRM_NOTICE = {"de": "Dafür brauche ich Ihre Bestätigung.", "en": "I need your confirmation for that."}


@dataclass
class VoiceComponents:
    mic: Any       # open(), close(), is_open, async read(timeout) -> int16-Block | None
    speaker: Any   # async play(audio, rate) -> bool, async finish(), abort(), reset()
    wake: Any      # process(block) -> float, reset(), threshold
    vad: Any       # __call__(512er-Block) -> float, reset()
    stt: Any       # transcribe(float32-Audio) -> Transcript
    tts: Any       # synthesize(text, lang) -> (audio, rate)
    earcon: Callable[..., Any] | None = None  # earcon(kind, rate) -> float32-Audio
    earcon_rate: int = 22050  # gleiche Rate wie die Stimme: sonst muss das Ausgabegerät neu geöffnet werden


class VoiceService:
    def __init__(self, jarvis, components: VoiceComponents, emit: Emit | None = None,
                 confirmer: Confirmer | None = None):
        self.jarvis = jarvis
        self.s = jarvis.settings
        self.c = components
        self._emit_cb = emit
        self.confirmer = confirmer
        self.state = OFF
        self.conversation_id: int | None = None
        self.last_metrics: dict[str, Any] = {}
        self._stop = asyncio.Event()
        self._turn: asyncio.Task | None = None
        self._recorder: UtteranceRecorder | None = None
        self._followup = False
        self._rechunk = Rechunker(VAD_CHUNK)
        self._speech_q: asyncio.Queue | None = None
        self._lang = "de"
        self._speaker_lock = asyncio.Lock()
        self._bg: set[asyncio.Task] = set()

    # ------------------------------------------------------------------ Steuerung von außen
    @property
    def muted(self) -> bool:
        return self.s.mic_off_path.exists()

    def set_muted(self, muted: bool, via: str = "") -> None:
        if muted:
            self.s.mic_off_path.write_text(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} {via}\n", encoding="utf-8")
        elif self.s.mic_off_path.exists():
            self.s.mic_off_path.unlink()
        self.jarvis.audit.write("mic_off" if muted else "mic_on", via=via)

    def stop(self) -> None:
        self._stop.set()

    async def interrupt(self, to_standby: bool = True) -> None:
        """Laufende Antwort abbrechen (Sprechen und Denken)."""
        self.c.speaker.abort()
        if self._turn and not self._turn.done():
            self._turn.cancel()
            try:
                await self._turn
            except (asyncio.CancelledError, Exception):
                pass
        self._turn = None
        self.c.speaker.reset()
        if to_standby:
            await self._enter_standby()

    def status(self) -> dict[str, Any]:
        return {"state": self.state, "muted": self.muted, "mic_open": bool(self.c.mic.is_open),
                "wake_word": self.s.voice_wake_word, "stt_model": self.s.voice_stt_model,
                "language": self.s.voice_language, "last_metrics": self.last_metrics}

    # ------------------------------------------------------------------ Hauptschleife
    async def run(self) -> None:
        self._stop.clear()
        await self._set_state(MUTED if self.muted else STANDBY)
        try:
            while not self._stop.is_set():
                if self.muted:
                    if self.c.mic.is_open:
                        self.c.mic.close()
                        self._recorder = None
                        await self._emit({"type": "voice_mic", "open": False, "muted": True})
                    if self.state in (STANDBY, LISTENING):
                        await self._set_state(MUTED)
                    await self._sleep(0.25)
                    continue
                if not self.c.mic.is_open:
                    try:
                        self.c.mic.open()
                    except Exception as e:
                        await self._emit({"type": "error", "source": "voice",
                                          "message": f"Mikrofon lässt sich nicht öffnen: {e}"})
                        await self._sleep(5)
                        continue
                    self.c.wake.reset()
                    await self._emit({"type": "voice_mic", "open": True, "muted": False})
                    if self.state == MUTED:
                        await self._set_state(STANDBY)
                frame = await self.c.mic.read(timeout=0.5)
                if frame is not None:
                    await self.on_frame(frame)
        finally:
            await self.interrupt(to_standby=False)
            self.c.mic.close()
            await self._set_state(OFF)

    async def _sleep(self, s: float) -> None:
        try:
            await asyncio.wait_for(self._stop.wait(), s)
        except asyncio.TimeoutError:
            pass

    async def on_frame(self, frame) -> None:
        """Verarbeitet einen 80-ms-Block je nach Zustand (öffentlich für Tests und Messungen)."""
        if self.state in (STANDBY, MUTED):
            if self.c.wake.process(frame) >= self.c.wake.threshold:
                self.c.wake.reset()
                await self._emit({"type": "voice_wake"})
                await self._start_listening(self.s.voice_listen_timeout_s, followup=False)
        elif self.state == LISTENING and self._recorder is not None:
            for chunk in self._rechunk.push(frame):
                status = self._recorder.push(chunk, self.c.vad(chunk))
                if status == UtteranceRecorder.DONE:
                    audio = self._recorder.audio()
                    self._recorder = None
                    t_end = time.perf_counter()
                    await self._set_state(TRANSCRIBING)
                    self._turn = asyncio.create_task(self._handle(audio, t_end))
                    break
                if status == UtteranceRecorder.TIMEOUT:
                    self._recorder = None
                    await self._earcon("standby")
                    await self._enter_standby()
                    break
        elif self.s.voice_barge_in and self.state in (TRANSCRIBING, THINKING, SPEAKING):
            # Barge-in: Wake Word unterbricht die laufende Antwort. Andere Geräusche nicht –
            # ohne Echounterdrückung würde sonst die eigene Stimme aus den Lautsprechern unterbrechen.
            if self.c.wake.process(frame) >= self.c.wake.threshold:
                self.c.wake.reset()
                await self._emit({"type": "voice_wake", "barge_in": True})
                await self.interrupt(to_standby=False)
                await self._start_listening(self.s.voice_listen_timeout_s, followup=False)

    # ------------------------------------------------------------------ Zustände
    async def _start_listening(self, timeout_s: float, followup: bool, ignore_ms: int = 0) -> None:
        self.c.vad.reset()
        self._rechunk.reset()
        self._followup = followup
        self._recorder = UtteranceRecorder(RecorderConfig(
            start_timeout_s=timeout_s, end_silence_ms=self.s.voice_end_silence_ms,
            max_s=self.s.voice_max_utterance_s, ignore_initial_ms=ignore_ms))
        await self._set_state(LISTENING)
        if not followup:
            await self._earcon("listen")

    async def _enter_standby(self) -> None:
        self._recorder = None
        self.c.wake.reset()
        await self._set_state(MUTED if self.muted else STANDBY)

    async def _set_state(self, state: str) -> None:
        if state != self.state:
            self.state = state
            await self._emit({"type": "voice_state", "state": state, "followup": self._followup})

    async def _emit(self, ev: dict[str, Any]) -> None:
        if self._emit_cb is None:
            return
        r = self._emit_cb(ev)
        if inspect.isawaitable(r):
            await r

    async def _earcon(self, kind: str) -> None:
        if not self.s.voice_earcons or self.c.earcon is None:
            return

        async def play() -> None:
            async with self._speaker_lock:
                await self.c.speaker.play(self.c.earcon(kind, self.c.earcon_rate), self.c.earcon_rate)
                if kind == "standby":
                    await self.c.speaker.finish()
        task = asyncio.create_task(play())  # nicht blockieren – das Mikrofon läuft weiter
        self._bg.add(task)
        task.add_done_callback(self._bg.discard)

    # ------------------------------------------------------------------ ein Gesprächszug
    async def _handle(self, audio, t_end: float) -> None:
        m: dict[str, Any] = {"audio_s": round(len(audio) / 16000, 2), "end_silence_ms": self.s.voice_end_silence_ms}
        try:
            tr = await asyncio.to_thread(self.c.stt.transcribe, audio)
            m["stt_ms"] = round(tr.elapsed_ms)
            await self._emit({"type": "voice_transcript", "text": tr.text, "language": tr.language,
                              "usable": tr.usable, "stt_ms": m["stt_ms"]})
            if not tr.usable:
                if self._followup:  # im Nachlauf war es vermutlich nur ein Geräusch
                    await self._earcon("standby")
                    await self._enter_standby()
                else:
                    await self._start_listening(self.s.voice_listen_timeout_s, followup=True)
                return
            self._lang = tr.language if tr.language in ("de", "en") else "de"
            closing = closing_kind(tr.text)
            if closing == "dismiss":  # „Nein, nix mehr.“ – ohne Antwort zurück in Bereitschaft
                await self._emit({"type": "voice_end", "text": tr.text})
                await self._earcon("standby")
                await self._enter_standby()
                return
            await self._set_state(THINKING)
            completed = await self._answer(tr.text, t_end, m)
            m["total_ms"] = round((time.perf_counter() - t_end) * 1000)
            self.last_metrics = m
            await self._emit({"type": "voice_metrics", **m})
            if closing == "farewell":  # Verabschiedung beantwortet – kein Nachlauf
                await self._emit({"type": "voice_end", "text": tr.text})
                await self._enter_standby()
            elif completed and self.s.voice_followup_s > 0:
                await self._start_listening(self.s.voice_followup_s, followup=True, ignore_ms=250)
            else:
                await self._enter_standby()
        except asyncio.CancelledError:
            self.c.speaker.abort()
            raise
        except Exception as e:
            await self._emit({"type": "error", "source": "voice", "message": f"Sprachverarbeitung: {type(e).__name__}: {e}"})
            await self._enter_standby()

    async def _answer(self, text: str, t_end: float, m: dict[str, Any]) -> bool:
        q: asyncio.Queue = asyncio.Queue()
        self._speech_q = q
        speaking = asyncio.create_task(self._speak(q, t_end, m))
        chunker = SentenceChunker()
        try:
            async for ev in self.jarvis.ask(text, self.conversation_id, self._confirm, channel="voice"):
                await self._emit({**ev.to_dict(), "source": "voice"})
                if ev.type == "text":
                    for s in chunker.feed(ev.data["delta"]):
                        q.put_nowait(s)
                elif ev.type == "tool_start":
                    for s in chunker.flush():
                        q.put_nowait(s)
                elif ev.type == "error":
                    q.put_nowait(ev.data["message"])
                elif ev.type == "done":
                    self.conversation_id = ev.data["conversation_id"]
                    met = ev.data.get("metrics") or {}
                    m.update(model=met.get("model"), ttft_ms=met.get("ttft_ms"))
            for s in chunker.flush():
                q.put_nowait(s)
            q.put_nowait(None)
            return await speaking
        finally:
            self._speech_q = None
            if not speaking.done():
                speaking.cancel()

    async def _speak(self, q: asyncio.Queue, t_end: float, m: dict[str, Any]) -> bool:
        """Zwei Stufen: Synthese des nächsten Satzes läuft, während der aktuelle abgespielt wird."""
        audio_q: asyncio.Queue = asyncio.Queue(maxsize=2)

        async def synth() -> None:
            while True:
                s = await q.get()
                if s is None:
                    await audio_q.put(None)
                    return
                text = clean_for_speech(s, self._lang)
                if not text:
                    continue
                t = time.perf_counter()
                audio, rate = await asyncio.to_thread(self.c.tts.synthesize, text, self._lang)
                m.setdefault("tts_first_ms", round((time.perf_counter() - t) * 1000))
                await audio_q.put((audio, rate, text))

        producer = asyncio.create_task(synth())
        completed = True
        try:
            while True:
                item = await audio_q.get()
                if item is None:
                    break
                audio, rate, text = item
                if "first_audio_ms" not in m:
                    m["first_audio_ms"] = round((time.perf_counter() - t_end) * 1000)
                    await self._set_state(SPEAKING)
                async with self._speaker_lock:
                    if not await self.c.speaker.play(audio, rate):
                        completed = False
                        break
        finally:
            producer.cancel()
            await self.c.speaker.finish()
        return completed

    async def _confirm(self, req: ActionRequest) -> bool:
        """Bestätigung bleibt beim Bildschirm/Terminal – ein verhörtes „Ja“ darf nichts freigeben."""
        if self._speech_q is not None:
            self._speech_q.put_nowait(_CONFIRM_NOTICE.get(self._lang, _CONFIRM_NOTICE["de"]))
        await self._emit({"type": "voice_confirm_pending", "tool": req.tool, "summary": req.summary})
        if self.confirmer is None:
            return False
        return await self.confirmer(req)


def build_components(settings, log=print) -> VoiceComponents:
    """Lädt die echten Bausteine (dauert einige Sekunden) und wärmt sie auf."""
    import numpy as np

    from .audio import Microphone, Speaker, earcon, resolve_device
    from .stt import FasterWhisperSTT
    from .tts import make_tts
    from .vad import SileroVAD
    from .wakeword import WakeWordDetector

    mic = Microphone(resolve_device(settings.voice_input_device, "input"))
    speaker = Speaker(resolve_device(settings.voice_output_device, "output"))
    wake = WakeWordDetector(settings)
    vad = SileroVAD()
    stt = FasterWhisperSTT(settings)
    tts = make_tts(settings)
    t = time.perf_counter()
    stt.load()
    stt.transcribe(np.zeros(16000, dtype=np.float32))  # erster Aufruf ist sonst langsamer
    tts.warmup("de")
    log(f"  Sprachmodelle geladen in {time.perf_counter() - t:.1f} s · Stimme {tts.voice_name('de')}")
    return VoiceComponents(mic=mic, speaker=speaker, wake=wake, vad=vad, stt=stt, tts=tts, earcon=earcon,
                           earcon_rate=tts.sample_rate("de"))
