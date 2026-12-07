"""Sprachaktivitätserkennung (VAD) und Aufnahme einer Äußerung.

`SileroVAD` nutzt das Silero-VAD-Modell (MIT-Lizenz) als ONNX-Datei, wie es mit faster-whisper
ausgeliefert wird – keine zusätzliche Abhängigkeit, läuft auf dem Prozessor in < 1 ms pro 32-ms-Block.
`UtteranceRecorder` ist reine Logik: Er entscheidet anhand der Sprachwahrscheinlichkeiten, wann eine
Äußerung beginnt und endet. Dadurch ist er ohne Mikrofon testbar.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import numpy as np

SAMPLE_RATE = 16000
VAD_CHUNK = 512  # 32 ms bei 16 kHz – Blockgröße, die Silero erwartet
_CONTEXT = 64


def default_vad_model_path() -> str:
    from faster_whisper.utils import get_assets_path

    return os.path.join(get_assets_path(), "silero_vad_v6.onnx")


class SileroVAD:
    """Streaming-Variante von Silero VAD: ein Aufruf pro 512-Sample-Block, Zustand wird mitgeführt."""

    def __init__(self, model_path: str | None = None):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        opts.log_severity_level = 4
        self.session = ort.InferenceSession(model_path or default_vad_model_path(), sess_options=opts,
                                            providers=["CPUExecutionProvider"])
        names = {i.name for i in self.session.get_inputs()}
        if not {"input", "h", "c"} <= names:
            raise RuntimeError(f"Unbekanntes Silero-VAD-Modellformat (Eingänge: {sorted(names)})")
        self.reset()

    def reset(self) -> None:
        self.h = np.zeros((1, 1, 128), dtype=np.float32)
        self.c = np.zeros((1, 1, 128), dtype=np.float32)
        self.context = np.zeros(_CONTEXT, dtype=np.float32)

    def __call__(self, chunk: np.ndarray) -> float:
        """Sprachwahrscheinlichkeit 0…1 für einen Block von 512 Samples (int16 oder float32)."""
        x = chunk.astype(np.float32) / 32768.0 if chunk.dtype == np.int16 else chunk.astype(np.float32)
        if x.shape[0] != VAD_CHUNK:
            raise ValueError(f"VAD erwartet {VAD_CHUNK} Samples, erhalten {x.shape[0]}")
        inp = np.concatenate([self.context, x])[None, :]
        prob, self.h, self.c = self.session.run(None, {"input": inp, "h": self.h, "c": self.c})
        self.context = x[-_CONTEXT:]
        return float(np.asarray(prob).reshape(-1)[0])


class Rechunker:
    """Zerlegt beliebig große Audioblöcke in Stücke fester Länge (Rest wird aufgehoben)."""

    def __init__(self, size: int):
        self.size = size
        self.buf = np.zeros(0, dtype=np.int16)

    def push(self, block: np.ndarray) -> list[np.ndarray]:
        self.buf = np.concatenate([self.buf, block.astype(np.int16, copy=False)])
        n = len(self.buf) // self.size
        out = [self.buf[i * self.size:(i + 1) * self.size] for i in range(n)]
        self.buf = self.buf[n * self.size:]
        return out

    def reset(self) -> None:
        self.buf = np.zeros(0, dtype=np.int16)


@dataclass
class RecorderConfig:
    start_timeout_s: float = 6.0     # so lange wird auf den Sprechbeginn gewartet
    end_silence_ms: int = 700        # Stille nach Sprache, die das Ende markiert
    max_s: float = 20.0              # harte Obergrenze einer Äußerung
    pre_roll_ms: int = 300           # Audio vor dem erkannten Sprechbeginn (erste Silbe nicht abschneiden)
    min_speech_ms: int = 200         # kürzere Geräusche gelten nicht als Äußerung
    ignore_initial_ms: int = 0       # z. B. Nachhall der eigenen Sprachausgabe überspringen
    threshold: float = 0.5
    neg_threshold: float = 0.35      # Hysterese: Sprache läuft weiter, solange p über diesem Wert liegt


class UtteranceRecorder:
    """Zustandsmaschine waiting → recording → done/timeout, gesteuert über VAD-Wahrscheinlichkeiten."""

    WAITING, RECORDING, DONE, TIMEOUT = "waiting", "recording", "done", "timeout"

    def __init__(self, config: RecorderConfig | None = None, chunk: int = VAD_CHUNK, rate: int = SAMPLE_RATE):
        self.cfg = config or RecorderConfig()
        self.chunk_ms = chunk * 1000 / rate
        self.status = self.WAITING
        self.elapsed_ms = 0.0
        self.speech_ms = 0.0
        self.silence_ms = 0.0
        self.pre: list[np.ndarray] = []
        self.frames: list[np.ndarray] = []

    def push(self, chunk: np.ndarray, prob: float) -> str:
        if self.status in (self.DONE, self.TIMEOUT):
            return self.status
        self.elapsed_ms += self.chunk_ms
        if self.elapsed_ms <= self.cfg.ignore_initial_ms:
            return self.status
        if self.status == self.WAITING:
            self.pre.append(chunk)
            max_pre = max(1, int(self.cfg.pre_roll_ms / self.chunk_ms))
            if len(self.pre) > max_pre:
                self.pre.pop(0)
            if prob >= self.cfg.threshold:
                self.status = self.RECORDING
                self.frames = list(self.pre)
                self.speech_ms = self.chunk_ms
                self.silence_ms = 0.0
            elif self.elapsed_ms >= self.cfg.start_timeout_s * 1000 + self.cfg.ignore_initial_ms:
                self.status = self.TIMEOUT
            return self.status
        # RECORDING
        self.frames.append(chunk)
        if prob >= self.cfg.neg_threshold:
            self.speech_ms += self.chunk_ms
            self.silence_ms = 0.0
        else:
            self.silence_ms += self.chunk_ms
        duration = len(self.frames) * self.chunk_ms
        if self.silence_ms >= self.cfg.end_silence_ms or duration >= self.cfg.max_s * 1000:
            if self.speech_ms >= self.cfg.min_speech_ms:
                self.status = self.DONE
            else:  # nur ein Knacken/Husten → weiter warten
                self.status = self.WAITING
                self.pre, self.frames = [], []
                self.speech_ms = self.silence_ms = 0.0
        return self.status

    def audio(self) -> np.ndarray:
        """Aufgenommene Äußerung als float32 (−1…1), Nachlaufstille bis auf 200 ms gekürzt."""
        if not self.frames:
            return np.zeros(0, dtype=np.float32)
        pcm = np.concatenate(self.frames)
        trim = int(max(0.0, self.silence_ms - 200) / self.chunk_ms) * self.frames[0].shape[0]
        if trim and trim < len(pcm):
            pcm = pcm[:len(pcm) - trim]
        return pcm.astype(np.float32) / 32768.0
