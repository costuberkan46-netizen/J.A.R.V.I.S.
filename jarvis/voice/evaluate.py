"""Messgrößen für die Spracherkennung (für scripts/bench_voice.py und Tests)."""

from __future__ import annotations

import re
import unicodedata

_NUM_WORDS = {"%": " prozent ", "°c": " grad celsius ", "&": " und "}


def normalize(text: str) -> list[str]:
    """Kleinschreibung, Satzzeichen weg, % → prozent – damit „98 %“ und „98 Prozent“ gleich zählen."""
    t = unicodedata.normalize("NFC", text.lower())
    for k, v in _NUM_WORDS.items():
        t = t.replace(k, v)
    t = re.sub(r"(?<=\d)[.,](?=\d)", "", t)       # 1.000 / 1,000 → 1000
    t = re.sub(r"[^\w\s]", " ", t)
    return t.split()


def word_error_rate(reference: str, hypothesis: str) -> float:
    """Wortfehlerrate = (Ersetzungen + Auslassungen + Einfügungen) / Wörter der Referenz."""
    ref, hyp = normalize(reference), normalize(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h))
        prev = cur
    return prev[-1] / len(ref)
