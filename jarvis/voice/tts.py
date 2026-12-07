"""Sprachausgabe, lokal auf dem Prozessor.

- Pocket TTS (Kyutai): natürlicher Klang, fertige Stimmen aus dem Katalog von Kyutai (Code MIT, Gewichte
  CC BY 4.0; Stimmvorlagen CC0/CC BY – keine Kopie eines Schauspielers). Ein Modell je Sprache, dieselbe Stimme.
  Weil die Vorlagen aus Hörbüchern stammen, atmen manche Stimmen hörbar: Atemgeräusche und lange Pausen lassen
  sich nachträglich kürzen (standardmäßig aus – die Schnitte klangen dem Nutzer unsauber), das Tempo lässt sich
  ohne Tonhöhenänderung erhöhen.
- Piper (Rückfall): Deutsch „thorsten“ (CC0), Englisch „alan“ (britisch).
Die Sprache der Antwort folgt der erkannten Sprache des Nutzers.
"""

from __future__ import annotations

import re
import threading
import time

import numpy as np

from ..config import Settings
from .models import piper_voice_path, pocket_config_path, tts_engine
from .speech_text import spell_out


# Aussprachehilfen als Lautschrift (Piper versteht [[ … ]] als Laute). Die deutsche Stimme liest englische
# Wörter nach deutschen Regeln: aus „Sir“ wird „Sier“, aus „Jarvis“ „Jarwis“. Hier steht, wie man sie im
# Deutschen tatsächlich ausspricht („Sör“, „Dschaawis“). Nur Laute, die im Deutschen vorkommen – die Stimme
# wurde mit deutscher Sprache trainiert. „sˈœːɾ“ wurde per Gegenprobe gewählt: Whisper erkannte es in allen
# Testsätzen als „Sir“, die Variante ohne r („Söa“) nur selten.
LEXICON: dict[str, dict[str, str]] = {
    "de": {"sir": "sˈœːɾ", "jarvis": "dʒˈɑːvɪs", "j.a.r.v.i.s.": "dʒˈɑːvɪs", "j.a.r.v.i.s": "dʒˈɑːvɪs"},
}
_WORD = re.compile(r"(?<![\w.])(J\.A\.R\.V\.I\.S\.?|Jarvis|Sir)(?!\w)([,.;:!?]*)", re.IGNORECASE)


def apply_lexicon(text: str, lang: str) -> str:
    """Ersetzt bekannte Problemwörter durch Lautschrift für die Stimme der Sprache `lang`.

    Satzzeichen direkt dahinter gehören mit in den Lautblock: Piper hängt den folgenden Text sonst ohne
    Pause an und verschluckt das Komma.
    """
    entries = LEXICON.get(lang)
    if not entries:
        return text

    def sub(m: re.Match) -> str:
        sounds = entries.get(m.group(1).lower())
        return f"[[{sounds}{m.group(2)}]]" if sounds else m.group(0)

    return _WORD.sub(sub, text)


class PiperTTS:
    def __init__(self, settings: Settings, voices: dict[str, str] | None = None, speed: float | None = None):
        self.settings = settings
        self.voices = voices or {"de": settings.voice_tts_de, "en": settings.voice_tts_en}
        self.speed = speed or settings.voice_tts_speed
        self._loaded: dict[str, object] = {}
        self._lock = threading.Lock()

    def voice_name(self, lang: str) -> str:
        return self.voices.get(lang) or self.voices.get("de") or next(iter(self.voices.values()))

    def _voice(self, lang: str):
        name = self.voice_name(lang)
        with self._lock:
            if name not in self._loaded:
                from piper_tts import PiperVoice

                path = piper_voice_path(self.settings, name)
                if not path.is_file():
                    raise FileNotFoundError(f"Stimme „{name}“ fehlt – `jarvis voice setup` ausführen")
                self._loaded[name] = PiperVoice.load(path)
            return self._loaded[name]

    def sample_rate(self, lang: str) -> int:
        return int(self._voice(lang).config.sample_rate)

    def synthesize(self, text: str, lang: str = "de") -> tuple[np.ndarray, int]:
        """Gibt (float32-Audio −1…1, Abtastrate) zurück."""
        from piper_tts import SynthesisConfig

        voice = self._voice(lang)
        cfg = SynthesisConfig(length_scale=1.0 / self.speed)
        text = apply_lexicon(text, lang)
        chunks = [c.audio_float_array.astype(np.float32) for c in voice.synthesize(text, syn_config=cfg)]
        sr = int(voice.config.sample_rate)
        if not chunks:
            return np.zeros(0, dtype=np.float32), sr
        # kurze Pause zwischen Sätzen innerhalb eines Abschnitts
        gap = np.zeros(int(sr * 0.12), dtype=np.float32)
        out = [chunks[0]]
        for c in chunks[1:]:
            out += [gap, c]
        return np.concatenate(out), sr

    def warmup(self, lang: str = "de") -> float:
        t = time.perf_counter()
        self.synthesize("Bereit.", lang)
        return (time.perf_counter() - t) * 1000


# --------------------------------------------------------------------------- Nachbearbeitung (Pocket TTS)
def compress_pauses(audio: np.ndarray, sr: int, max_pause_ms: int = 150, min_run_ms: int = 200,
                    lead_ms: int = 10, tail_ms: int = 120) -> np.ndarray:
    """Kürzt Atemgeräusche und lange Pausen auf kurze Stille.

    Als „keine Sprache“ gilt, was sehr leise ist oder deutlich leiser als die Sprache und ohne Grundton
    (Einatmen ist ein stimmloses Rauschen). Abschnitte ab `min_run_ms` werden auf `max_pause_ms` gekürzt;
    an den Rändern bleiben je 30 ms Original für natürliche Ein- und Ausklänge. Kurze stimmlose Laute
    (s, sch, f) sind kürzer als `min_run_ms` und bleiben erhalten.
    """
    frame = max(1, sr // 100)  # 10 ms
    n = len(audio) // frame
    if n < 10 or max_pause_ms <= 0:
        return audio
    x = audio[: n * frame].astype(np.float32)
    frames = x.reshape(n, frame)
    db = 10 * np.log10((frames ** 2).mean(axis=1) + 1e-10)
    ref = float(np.percentile(db, 95))
    # Stimmhaftigkeit: normierte Autokorrelation über 40-ms-Fenster, Grundton 60–350 Hz
    win = 4 * frame
    padded = np.concatenate([np.zeros(win, np.float32), x, np.zeros(win, np.float32)])
    idx = np.arange(n)[:, None] * frame + np.arange(win)[None, :] + win - (win - frame) // 2
    w = padded[idx] * np.hanning(win).astype(np.float32)
    nfft = 1 << (2 * win - 1).bit_length()
    spec = np.fft.rfft(w, nfft, axis=1)
    ac = np.fft.irfft(np.abs(spec) ** 2, nfft, axis=1)[:, :win]
    lo, hi = max(1, sr // 350), min(win - 1, sr // 60)
    voicing = ac[:, lo:hi].max(axis=1) / (ac[:, 0] + 1e-10)
    silent = (db < ref - 35) | ((db < ref - 14) & (voicing < 0.45))
    # Einzelausreißer glätten (3 Blöcke)
    sm = silent.copy()
    sm[1:-1] = (silent[:-2].astype(int) + silent[1:-1] + silent[2:]) >= 2

    edge = max(1, 30 * sr // 1000)
    keep = max(2 * edge, max_pause_ms * sr // 1000)
    out: list[np.ndarray] = []
    pos = 0  # Position im Original (Samples)
    i = 0
    while i < n:
        if not sm[i]:
            i += 1
            continue
        j = i
        while j < n and sm[j]:
            j += 1
        a, b = i * frame, j * frame
        if i == 0:  # Anfang: bis kurz vor die Sprache kürzen
            pos = max(0, b - lead_ms * sr // 1000)
        elif j == n:  # Ende
            out.append(audio[pos:a + tail_ms * sr // 1000])
            pos = len(audio)
        elif (j - i) * 10 >= min_run_ms and b - a > keep:
            fade = np.linspace(1.0, 0.0, edge, dtype=np.float32)
            out.append(audio[pos:a])
            out.append(audio[a:a + edge] * fade)
            out.append(np.zeros(keep - 2 * edge, np.float32))
            out.append(audio[b - edge:b] * fade[::-1])
            pos = b
        i = j
    if pos < len(audio):
        out.append(audio[pos:])
    return np.concatenate(out).astype(np.float32) if out else audio[:0]


def time_stretch(audio: np.ndarray, rate: float, sr: int) -> np.ndarray:
    """Schneller (rate > 1) oder langsamer, ohne die Tonhöhe zu ändern (WSOLA-Verfahren)."""
    if abs(rate - 1.0) < 0.01 or len(audio) < sr // 10:
        return audio.astype(np.float32)
    win = int(sr * 0.030)
    hop_out = win // 2
    hop_in = hop_out * rate
    tol = int(sr * 0.010)
    window = np.hanning(win).astype(np.float32)
    x = np.concatenate([np.zeros(tol, np.float32), audio.astype(np.float32), np.zeros(win + 2 * tol, np.float32)])
    n_out = int(len(audio) / rate)
    out = np.zeros(n_out + 2 * win, np.float32)
    norm = np.zeros_like(out)
    natural = None  # natürliche Fortsetzung des vorigen Abschnitts
    k = 0
    while True:
        nominal = int(k * hop_in) + tol
        if nominal + win + tol > len(x) or k * hop_out + win > len(out):
            break
        if natural is None:
            best = nominal
        else:
            region = x[nominal - tol: nominal + tol + win]
            best = nominal - tol + int(np.argmax(np.correlate(region, natural, mode="valid")))
        o = k * hop_out
        out[o:o + win] += x[best:best + win] * window
        norm[o:o + win] += window
        natural = x[best + hop_out: best + hop_out + win]
        if len(natural) < win:
            break
        k += 1
    norm[norm < 1e-3] = 1.0
    return (out / norm)[:n_out]


# Wörter, die die deutsche Pocket-Stimme falsch ausspricht – per Whisper-Gegenprobe ermittelt (je drei Durchläufe):
# „Gigabyte“ klingt wie „Gigabiete“, „Gigabait“ verschluckt das folgende Wort, „Gigabaits“ klingt richtig.
# „RAM“ wird zu „Rahm“/„Rahmen“, auch als „Ramm“ oder „Räm“; „Arbeitsspeicher“ wird immer verstanden.
POCKET_FIXES: dict[str, list[tuple[str, str]]] = {
    "de": [
        (r"\b([Dd])as RAM\b", r"\1er Arbeitsspeicher"),
        (r"\bRAMs?\b", "Arbeitsspeicher"),
        (r"\b(Kilo|Mega|Giga|Tera)bytes?\b", r"\1baits"),
    ],
}


class PocketTTS:
    """Kyutai Pocket TTS (PyTorch auf dem Prozessor). Laden pro Sprache beim ersten Gebrauch."""

    LANGS = {"de": "german", "en": "english"}

    def __init__(self, settings: Settings, voice: str | None = None, speed: float | None = None,
                 max_pause_ms: int | None = None):
        self.settings = settings
        self.voice = voice or settings.voice_pocket_voice
        self.speed = speed or settings.voice_pocket_speed
        self.max_pause_ms = settings.voice_pocket_max_pause_ms if max_pause_ms is None else max_pause_ms
        self._loaded: dict[str, tuple[object, object]] = {}
        self._lock = threading.Lock()  # Pocket TTS ist nicht threadsicher

    def voice_name(self, lang: str) -> str:
        return f"pocket:{self.voice}"

    def _model(self, lang: str):
        lang = lang if lang in self.LANGS else "de"
        if lang not in self._loaded:
            from pocket_tts import TTSModel
            from pocket_tts.utils.utils import get_predefined_voice

            language = self.LANGS[lang]
            model = TTSModel.load_model(config=str(pocket_config_path(self.settings, language)))
            # Stimme als vorberechnete Einbettung laden (die Kurzform per Name verlangt die Originalkonfiguration)
            state = model.get_state_for_audio_prompt(get_predefined_voice(language, self.voice))
            self._loaded[lang] = (model, state)
        return self._loaded[lang]

    def sample_rate(self, lang: str) -> int:
        with self._lock:
            return int(self._model(lang)[0].sample_rate)

    @staticmethod
    def prepare(text: str, lang: str = "de") -> str:
        """Text so umschreiben, wie die Stimme ihn sprechen soll: Ziffern als Wörter (Pocket TTS liest keine
        Ziffern), dazu die Aussprachekorrekturen aus POCKET_FIXES."""
        text = spell_out(text, lang)
        for pat, rep in POCKET_FIXES.get(lang, []):
            text = re.sub(pat, rep, text)
        return text

    def synthesize(self, text: str, lang: str = "de") -> tuple[np.ndarray, int]:
        text = self.prepare(text, lang)
        with self._lock:
            model, state = self._model(lang)
            audio = model.generate_audio(state, text).detach().cpu().numpy().reshape(-1).astype(np.float32)
            sr = int(model.sample_rate)
        audio = compress_pauses(audio, sr, self.max_pause_ms)
        return time_stretch(audio, self.speed, sr), sr

    def warmup(self, lang: str = "de") -> float:
        t = time.perf_counter()
        self.synthesize("Bereit.", lang)
        return (time.perf_counter() - t) * 1000


def make_tts(settings: Settings):
    """Sprachausgabe nach Einstellung (`JARVIS_VOICE_TTS_ENGINE`): Pocket TTS, sonst Piper."""
    return PocketTTS(settings) if tts_engine(settings) == "pocket" else PiperTTS(settings)
