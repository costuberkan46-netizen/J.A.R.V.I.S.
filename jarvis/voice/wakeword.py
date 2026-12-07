"""Wake-Word-Erkennung mit openWakeWord (lokal, ONNX, Prozessor).

Das vortrainierte Modell „hey_jarvis“ ist auf die englische Phrase „Hey Jarvis“ trainiert.
Ein eigenes Modell nur für „Jarvis“ ist geplant (ROADMAP Phase 2, Punkt 2) und kann über
JARVIS_VOICE_WAKE_WORD=<pfad>.onnx eingebunden werden.
"""

from __future__ import annotations

import numpy as np

from ..config import Settings
from .models import wake_feature_paths, wake_model_path

FRAME = 1280  # 80 ms bei 16 kHz – Blockgröße von openWakeWord


class WakeWordDetector:
    def __init__(self, settings: Settings, threshold: float | None = None):
        from openwakeword.model import Model

        path = wake_model_path(settings)
        mel, emb = wake_feature_paths(settings)
        for p in (path, mel, emb):
            if not p.is_file():
                raise FileNotFoundError(f"Wake-Word-Modell fehlt: {p} – `jarvis voice setup` ausführen")
        self.model = Model(wakeword_models=[str(path)], inference_framework="onnx",
                           melspec_model_path=str(mel), embedding_model_path=str(emb))
        self.threshold = settings.voice_wake_threshold if threshold is None else threshold
        self.name = settings.voice_wake_word

    def process(self, frame: np.ndarray) -> float:
        """Wahrscheinlichkeit 0…1, dass gerade das Wake Word gesprochen wurde (int16, 16 kHz)."""
        scores = self.model.predict(frame.astype(np.int16, copy=False))
        return float(max(scores.values())) if scores else 0.0

    def reset(self) -> None:
        """Puffer leeren – nach einer Erkennung, damit dieselbe Äußerung nicht erneut auslöst."""
        self.model.reset()
