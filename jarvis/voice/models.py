"""Modelldateien für Sprache: Ablageorte, Prüfung, Download.

Alles liegt unter data/models/ (nicht im Git). Heruntergeladen wird nur auf ausdrücklichen Befehl
(`jarvis voice setup`), nie stillschweigend beim Start.

Quellen:
- Wake Word: openWakeWord-Releases auf GitHub (Apache-2.0; vortrainierte Modelle CC BY-NC-SA 4.0)
- Spracherkennung: CTranslate2-Whisper-Modelle auf Hugging Face (Systran bzw. mobiuslabsgmbh, MIT)
- Sprachausgabe: kyutai/pocket-tts-without-voice-cloning (Gewichte CC BY 4.0, Stimmen CC0/CC BY) im
  Hugging-Face-Zwischenspeicher; rhasspy/piper-voices (Lizenz je Stimme, siehe MODEL_CARD) unter data/models/
"""

from __future__ import annotations

import importlib.util
import os
import re
from dataclasses import dataclass
from pathlib import Path

from ..config import Settings

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")  # Windows ohne Entwicklermodus: nur ein Hinweis

VOICE_PACKAGES = {
    "sounddevice": "Mikrofon/Lautsprecher",
    "onnxruntime": "Wake Word, VAD, Sprachausgabe",
    "openwakeword": "Wake Word",
    "faster_whisper": "Spracherkennung",
    "piper_tts": "Sprachausgabe",
}


def missing_packages() -> list[str]:
    return [p for p in VOICE_PACKAGES if importlib.util.find_spec(p) is None]


def tts_engine(s: Settings) -> str:
    """'pocket' oder 'piper'. „auto“ nimmt Pocket TTS, wenn das Paket installiert ist."""
    if s.voice_tts_engine in ("pocket", "piper"):
        return s.voice_tts_engine
    return "pocket" if importlib.util.find_spec("pocket_tts") is not None else "piper"


def pocket_config_path(s: Settings, language: str) -> Path:
    """Eigene Kopie der Pocket-TTS-Konfiguration, die direkt die frei zugänglichen Gewichte lädt.

    Das Original versucht zuerst die zugangsbeschränkte Variante mit Stimmklonen (Netzwerkanfrage, die
    ohne Hugging-Face-Konto scheitert) und weicht erst dann aus. Der Dateiname muss der Sprache entsprechen –
    Pocket TTS wählt daran die Stimmen-Einbettungen.
    """
    from pocket_tts.utils.config import CONFIGS_DIR, load_config

    target = pocket_dir(s) / f"{language}.yaml"
    original = CONFIGS_DIR / f"{language}.yaml"
    text = original.read_text(encoding="utf-8")
    free = load_config(original).weights_path_without_voice_cloning
    if free:
        text = re.sub(r"(?m)^weights_path:.*$", f"weights_path: {free}", text)
    if not target.is_file() or target.read_text(encoding="utf-8") != text:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    return target


def pocket_dir(s: Settings) -> Path:
    return s.models_dir / "pocket"


def pocket_files(s: Settings, language: str, voice: str) -> list[str]:
    """hf://-Verweise aller Dateien, die Pocket TTS für Sprache + Stimme braucht."""
    from pocket_tts.utils.config import load_config
    from pocket_tts.utils.utils import get_predefined_voice

    cfg = load_config(pocket_config_path(s, language))
    return [cfg.weights_path, cfg.flow_lm.lookup_table.tokenizer_path, get_predefined_voice(language, voice)]


def hf_cached(ref: str) -> str | None:
    """Pfad einer hf://repo/datei@revision-Datei im Zwischenspeicher, sonst None (ohne Netzwerk)."""
    from huggingface_hub import try_to_load_from_cache

    m = re.match(r"hf://([^/]+/[^/]+)/(.+?)(?:@(.+))?$", ref or "")
    if not m:
        return None
    hit = try_to_load_from_cache(m.group(1), m.group(2), revision=m.group(3))
    return hit if isinstance(hit, str) else None


@dataclass
class ModelStatus:
    kind: str
    name: str
    present: bool
    path: str
    note: str = ""


def wake_dir(s: Settings) -> Path:
    return s.models_dir / "openwakeword"


def whisper_dir(s: Settings) -> Path:
    return s.models_dir / "whisper"


def piper_dir(s: Settings) -> Path:
    return s.models_dir / "piper"


def wake_model_path(s: Settings) -> Path:
    """Pfad zum Wake-Word-Modell: eigener Pfad (.onnx) oder vortrainiertes Modell, z. B. hey_jarvis."""
    ref = s.voice_wake_word
    if ref.lower().endswith(".onnx"):
        return Path(ref).expanduser()
    hits = sorted(wake_dir(s).glob(f"{ref}_v*.onnx"))
    return hits[-1] if hits else wake_dir(s) / f"{ref}_v0.1.onnx"


def wake_feature_paths(s: Settings) -> tuple[Path, Path]:
    d = wake_dir(s)
    return d / "melspectrogram.onnx", d / "embedding_model.onnx"


def piper_voice_path(s: Settings, voice: str) -> Path:
    return piper_dir(s) / f"{voice}.onnx"


def whisper_local_path(s: Settings, model: str) -> str | None:
    """Lokaler Pfad eines heruntergeladenen Whisper-Modells oder None."""
    if Path(model).is_dir():
        return model
    try:
        from faster_whisper.utils import download_model
    except ImportError:
        return None
    try:
        return download_model(model, cache_dir=str(whisper_dir(s)), local_files_only=True)
    except Exception:
        return None


def status(s: Settings) -> list[ModelStatus]:
    out = []
    wp = wake_model_path(s)
    mel, emb = wake_feature_paths(s)
    out.append(ModelStatus("wake", s.voice_wake_word, wp.is_file() and mel.is_file() and emb.is_file(), str(wp)))
    wl = whisper_local_path(s, s.voice_stt_model)
    out.append(ModelStatus("stt", s.voice_stt_model, wl is not None, wl or str(whisper_dir(s))))
    if tts_engine(s) == "pocket":
        for lang, language in (("de", "german"), ("en", "english")):
            try:
                hits = [hf_cached(r) for r in pocket_files(s, language, s.voice_pocket_voice)]
                out.append(ModelStatus(f"tts-{lang}", f"pocket:{s.voice_pocket_voice}", all(hits),
                                       hits[0] or "Hugging-Face-Zwischenspeicher"))
            except Exception as e:  # z. B. unbekannte Stimme
                out.append(ModelStatus(f"tts-{lang}", f"pocket:{s.voice_pocket_voice}", False, "", f"{e}"))
        return out
    for lang, voice in (("de", s.voice_tts_de), ("en", s.voice_tts_en)):
        if voice:
            p = piper_voice_path(s, voice)
            out.append(ModelStatus(f"tts-{lang}", voice, p.is_file() and Path(f"{p}.json").is_file(), str(p)))
    return out


def download(s: Settings, log=print) -> list[str]:
    """Lädt alle konfigurierten, noch fehlenden Modelle. Gibt Fehlermeldungen zurück (leer = alles da)."""
    errors: list[str] = []
    for st in status(s):
        if st.present:
            continue
        try:
            if st.kind == "wake":
                if s.voice_wake_word.lower().endswith(".onnx"):
                    raise FileNotFoundError(f"eigenes Wake-Word-Modell fehlt: {st.path}")
                from openwakeword.utils import download_models

                log(f"  Wake Word „{s.voice_wake_word}“ (openWakeWord, wenige MB) …")
                wake_dir(s).mkdir(parents=True, exist_ok=True)
                download_models([s.voice_wake_word], target_directory=str(wake_dir(s)))
            elif st.kind == "stt":
                from faster_whisper.utils import download_model

                log(f"  Spracherkennung „{s.voice_stt_model}“ (Whisper, 0,5–1,6 GB) …")
                whisper_dir(s).mkdir(parents=True, exist_ok=True)
                download_model(s.voice_stt_model, cache_dir=str(whisper_dir(s)))
            elif st.kind.startswith("tts") and st.name.startswith("pocket:"):
                from pocket_tts import TTSModel
                from pocket_tts.utils.utils import get_predefined_voice

                language = "german" if st.kind == "tts-de" else "english"
                log(f"  Stimme „{s.voice_pocket_voice}“ ({language}, Pocket TTS, ~250 MB) …")
                model = TTSModel.load_model(config=str(pocket_config_path(s, language)))
                model.get_state_for_audio_prompt(get_predefined_voice(language, s.voice_pocket_voice))
            elif st.kind.startswith("tts"):
                from piper_tts.download_voices import download_voice

                log(f"  Stimme „{st.name}“ (Piper, 60–120 MB) …")
                piper_dir(s).mkdir(parents=True, exist_ok=True)
                download_voice(st.name, piper_dir(s))
        except Exception as e:  # Netzwerk, falscher Name …
            errors.append(f"{st.kind} {st.name}: {type(e).__name__}: {e}")
    for st in status(s):
        if not st.present and not any(e.startswith(f"{st.kind} ") for e in errors):
            errors.append(f"{st.kind} {st.name}: nach dem Download nicht auffindbar ({st.path})")
    return errors
