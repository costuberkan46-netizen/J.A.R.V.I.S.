"""Spracherkennung mit faster-whisper (CTranslate2, Prozessor, int8).

Warum Prozessor: CTranslate2 unterstützt AMD-Grafikkarten unter Windows nicht. Der GPU-Weg für die
RX 9060 XT wäre whisper.cpp mit Vulkan (selbst übersetzt) – erst sinnvoll, wenn die Messung zeigt,
dass der Prozessor nicht reicht (siehe PROGRESS.md, Messwerte Phase 2).
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

import numpy as np
import psutil

from ..config import Settings
from .models import whisper_local_path

# Typische Whisper-Halluzinationen bei Stille/Rauschen (aus Untertitel-Trainingsdaten).
_HALLUCINATIONS = [
    r"untertitel", r"amara\.org", r"\bzdf\b", r"copyright", r"swr \d{4}", r"vielen dank fürs zuschauen",
    r"thanks? (you )?for watching", r"subtitles? by", r"^\W*(musik|music|applaus|applause)\W*$",
]
# Kann echt gesagt worden sein – nur verwerfen, wenn Whisper selbst an Sprache zweifelt.
_WEAK = [r"^\W*(vielen dank|danke|thank you|tschüss|bye)\W*$"]


def is_probable_hallucination(text: str, no_speech_prob: float = 0.0) -> bool:
    t = text.strip().lower()
    if not t or not re.search(r"\w", t):
        return True
    if any(re.search(p, t) for p in _HALLUCINATIONS):
        return True
    return no_speech_prob > 0.3 and any(re.search(p, t) for p in _WEAK)


@dataclass
class Transcript:
    text: str
    language: str
    language_probability: float
    audio_s: float
    elapsed_ms: float
    model: str
    no_speech_prob: float = 0.0
    avg_logprob: float = 0.0
    segments: list[str] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        """Leer, Halluzination oder offensichtlich keine Sprache → nicht an das Modell geben."""
        if is_probable_hallucination(self.text, self.no_speech_prob):
            return False
        return not (self.no_speech_prob > 0.6 and self.avg_logprob < -1.0)


class FasterWhisperSTT:
    def __init__(self, settings: Settings, model: str | None = None, beam_size: int | None = None,
                 compute_type: str | None = None, threads: int | None = None, language: str | None = None):
        self.settings = settings
        self.model_name = model or settings.voice_stt_model
        self.beam_size = beam_size or settings.voice_stt_beam_size
        self.compute_type = compute_type or settings.voice_stt_compute
        self.threads = threads if threads is not None else settings.voice_stt_threads
        self.language = (language or settings.voice_language).lower()
        self._model = None
        self.load_ms: float | None = None

    def load(self) -> None:
        if self._model is not None:
            return
        from faster_whisper import WhisperModel

        path = whisper_local_path(self.settings, self.model_name)
        if path is None:
            raise FileNotFoundError(f"Whisper-Modell „{self.model_name}“ fehlt – `jarvis voice setup` ausführen")
        t = time.perf_counter()
        threads = self.threads or psutil.cpu_count(logical=False) or 4
        self._model = WhisperModel(path, device="cpu", compute_type=self.compute_type, cpu_threads=threads)
        self.load_ms = (time.perf_counter() - t) * 1000

    def transcribe(self, audio: np.ndarray, language: str | None = None) -> Transcript:
        """audio: float32, 16 kHz, mono."""
        self.load()
        lang = (language or self.language).lower()
        t = time.perf_counter()
        segments, info = self._model.transcribe(
            audio, language=None if lang == "auto" else lang, beam_size=self.beam_size, temperature=0.0,
            condition_on_previous_text=False, without_timestamps=True, vad_filter=False)
        segs = list(segments)  # Generator: erst hier wird wirklich dekodiert
        detected = info.language
        if lang == "auto" and detected not in ("de", "en"):
            # Kurze Äußerungen werden manchmal einer falschen Sprache zugeordnet – auf Deutsch zurückfallen.
            segments, info = self._model.transcribe(
                audio, language="de", beam_size=self.beam_size, temperature=0.0,
                condition_on_previous_text=False, without_timestamps=True, vad_filter=False)
            segs, detected = list(segments), "de"
        text = " ".join(s.text.strip() for s in segs).strip()
        return Transcript(
            text=text, language=detected, language_probability=float(info.language_probability or 0.0),
            audio_s=len(audio) / 16000, elapsed_ms=(time.perf_counter() - t) * 1000, model=self.model_name,
            no_speech_prob=max((s.no_speech_prob for s in segs), default=0.0),
            avg_logprob=min((s.avg_logprob for s in segs), default=0.0),
            segments=[s.text.strip() for s in segs])
