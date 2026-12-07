"""Zentrale Konfiguration.

Werte kommen aus Umgebungsvariablen bzw. einer `.env`-Datei im Projektordner.
Es gibt bewusst keine Abhängigkeit zu python-dotenv: der Parser unten versteht
das einfache KEY=VALUE-Format, Kommentare mit # und optionale Anführungszeichen.
"""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def load_dotenv(path: Path) -> dict[str, str]:
    """Liest eine .env-Datei. Bereits gesetzte Umgebungsvariablen haben Vorrang."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        values[key] = value
    return values


def _bool(v: str | None, default: bool) -> bool:
    if v is None or v == "":
        return default
    return v.strip().lower() in {"1", "true", "yes", "ja", "on"}


def _int(v: str | None, default: int) -> int:
    try:
        return int(v) if v not in (None, "") else default
    except ValueError:
        return default


def _float(v: str | None, default: float) -> float:
    try:
        return float(v) if v not in (None, "") else default
    except ValueError:
        return default


def _paths(v: str | None, default: list[Path]) -> list[Path]:
    if not v:
        return default
    # Trennzeichen ist immer ";" – Windows-Pfade enthalten selbst ":".
    return [Path(os.path.expandvars(p.strip())).expanduser() for p in v.split(";") if p.strip()]


@dataclass
class Settings:
    data_dir: Path
    user_name: str = "Sir"
    language: str = "de"

    # Modelle im Format "provider:modell", z.B. "ollama:qwen3:8b"
    model_fast: str = "ollama:qwen3:8b"
    model_smart: str = "ollama:qwen3:14b"
    model_cloud: str = ""
    model_vision: str = "ollama:gemma3:12b"
    embed_model: str = "ollama:bge-m3"

    ollama_url: str = "http://127.0.0.1:11434"
    ollama_think: bool = False
    ollama_keep_alive: str = "30m"
    # Kontextlänge in Token. Ollama nimmt sonst je nach VRAM nur 4096 und schneidet längere Anfragen vorne ab –
    # dabei gingen Persönlichkeit und Regeln verloren (Systemanweisung + Werkzeuge + Ergebnis ≈ 4–5 k Token).
    ollama_num_ctx: int = 8192
    ollama_autostart: bool = True  # Ollama beim Start von J.A.R.V.I.S. starten, falls installiert und nicht aktiv
    openai_compat_url: str = ""
    openai_compat_key: str = ""
    anthropic_api_key: str = ""
    openai_api_key: str = ""

    # never | ask | auto – ob Inhalte an Cloud-Modelle übertragen werden dürfen
    cloud_policy: str = "ask"

    # Sicherheit
    auto_approve_level: int = 2  # 1 oder 2; Stufe 3 wird immer bestätigt
    allowed_roots: list[Path] = field(default_factory=list)
    max_agent_steps: int = 8
    shell_timeout_s: float = 60.0
    confirm_timeout_s: float = 120.0

    # Server
    host: str = "127.0.0.1"
    port: int = 8765
    api_token: str = ""

    history_messages: int = 20
    memory_results: int = 5

    # Sprache (Phase 2)
    voice_input_device: str = ""   # leer = Windows-Standard; sonst Nummer oder Teil des Gerätenamens
    voice_output_device: str = ""
    voice_wake_word: str = "hey_jarvis"  # vortrainiertes openWakeWord-Modell oder Pfad zu einer .onnx-Datei
    voice_wake_threshold: float = 0.5
    voice_stt_model: str = "small"
    voice_stt_compute: str = "int8"
    voice_stt_beam_size: int = 1
    voice_stt_threads: int = 0     # 0 = Anzahl physischer Kerne
    voice_language: str = "de"     # de | en | auto
    voice_tts_engine: str = "auto"  # auto (Pocket TTS, falls installiert) | pocket | piper
    voice_pocket_voice: str = "stuart_bell"  # Stimme aus dem Pocket-TTS-Katalog, vom Nutzer gewählt
    voice_pocket_speed: float = 1.05  # Tempo ohne Tonhöhenänderung; vom Nutzer gewählt (1,1 war zu schnell)
    voice_pocket_max_pause_ms: int = 0  # Atemgeräusche/Pausen auf diese Länge kürzen; 0 = aus (Schnitte klangen unsauber)
    voice_tts_de: str = "de_DE-thorsten-medium"  # Piper; high klingt besser, braucht aber ~6× länger
    voice_tts_en: str = "en_GB-alan-medium"
    voice_tts_speed: float = 1.0
    voice_end_silence_ms: int = 700
    voice_followup_s: float = 6.0
    voice_listen_timeout_s: float = 6.0
    voice_max_utterance_s: float = 20.0
    voice_barge_in: bool = True
    voice_earcons: bool = True

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def mic_off_path(self) -> Path:
        return self.data_dir / "MIC_OFF"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "jarvis.db"

    @property
    def audit_path(self) -> Path:
        return self.data_dir / "audit.jsonl"

    @property
    def killswitch_path(self) -> Path:
        return self.data_dir / "KILLSWITCH"


def load_settings(env_file: Path | None = None, overrides: dict[str, str] | None = None) -> Settings:
    env = load_dotenv(env_file or PROJECT_ROOT / ".env")
    env.update({k: v for k, v in os.environ.items() if k.startswith(("JARVIS_", "ANTHROPIC_", "OPENAI_"))})
    if overrides:
        env.update(overrides)
    g = env.get

    data_dir = Path(g("JARVIS_DATA_DIR") or PROJECT_ROOT / "data").expanduser()
    data_dir.mkdir(parents=True, exist_ok=True)

    home = Path.home()
    default_roots = [p for p in (home / "Desktop", home / "Documents", home / "Downloads", home / "Projects", PROJECT_ROOT) if p.exists()]

    s = Settings(
        data_dir=data_dir,
        user_name=g("JARVIS_USER_TITLE") or "Sir",
        language=g("JARVIS_LANGUAGE") or "de",
        model_fast=g("JARVIS_MODEL_FAST") or Settings.model_fast,
        model_smart=g("JARVIS_MODEL_SMART") or Settings.model_smart,
        model_cloud=g("JARVIS_MODEL_CLOUD") or "",
        model_vision=g("JARVIS_MODEL_VISION") or Settings.model_vision,
        embed_model=g("JARVIS_EMBED_MODEL") if g("JARVIS_EMBED_MODEL") is not None else Settings.embed_model,
        ollama_url=(g("JARVIS_OLLAMA_URL") or Settings.ollama_url).rstrip("/"),
        ollama_think=_bool(g("JARVIS_OLLAMA_THINK"), False),
        ollama_keep_alive=g("JARVIS_OLLAMA_KEEP_ALIVE") or "30m",
        ollama_num_ctx=max(2048, _int(g("JARVIS_OLLAMA_NUM_CTX"), Settings.ollama_num_ctx)),
        ollama_autostart=_bool(g("JARVIS_OLLAMA_AUTOSTART"), True),
        openai_compat_url=(g("JARVIS_OPENAI_COMPAT_URL") or "").rstrip("/"),
        openai_compat_key=g("JARVIS_OPENAI_COMPAT_KEY") or "",
        anthropic_api_key=g("ANTHROPIC_API_KEY") or "",
        openai_api_key=g("OPENAI_API_KEY") or "",
        cloud_policy=(g("JARVIS_CLOUD_POLICY") or "ask").lower(),
        auto_approve_level=max(1, min(2, _int(g("JARVIS_AUTO_APPROVE_LEVEL"), 2))),
        allowed_roots=_paths(g("JARVIS_ALLOWED_ROOTS"), default_roots),
        max_agent_steps=_int(g("JARVIS_MAX_AGENT_STEPS"), 8),
        shell_timeout_s=_float(g("JARVIS_SHELL_TIMEOUT"), 60.0),
        confirm_timeout_s=_float(g("JARVIS_CONFIRM_TIMEOUT"), 120.0),
        host=g("JARVIS_HOST") or "127.0.0.1",
        port=_int(g("JARVIS_PORT"), 8765),
        api_token=g("JARVIS_API_TOKEN") or "",
        history_messages=_int(g("JARVIS_HISTORY_MESSAGES"), 20),
        memory_results=_int(g("JARVIS_MEMORY_RESULTS"), 5),
        voice_input_device=g("JARVIS_VOICE_INPUT_DEVICE") or "",
        voice_output_device=g("JARVIS_VOICE_OUTPUT_DEVICE") or "",
        voice_wake_word=g("JARVIS_VOICE_WAKE_WORD") or Settings.voice_wake_word,
        voice_wake_threshold=_float(g("JARVIS_VOICE_WAKE_THRESHOLD"), Settings.voice_wake_threshold),
        voice_stt_model=g("JARVIS_VOICE_STT_MODEL") or Settings.voice_stt_model,
        voice_stt_compute=g("JARVIS_VOICE_STT_COMPUTE") or Settings.voice_stt_compute,
        voice_stt_beam_size=max(1, _int(g("JARVIS_VOICE_STT_BEAM_SIZE"), Settings.voice_stt_beam_size)),
        voice_stt_threads=max(0, _int(g("JARVIS_VOICE_STT_THREADS"), 0)),
        voice_language=(g("JARVIS_VOICE_LANGUAGE") or "de").lower(),
        voice_tts_engine=(g("JARVIS_VOICE_TTS_ENGINE") or "auto").lower(),
        voice_pocket_voice=g("JARVIS_VOICE_POCKET_VOICE") or Settings.voice_pocket_voice,
        voice_pocket_speed=min(1.6, max(0.7, _float(g("JARVIS_VOICE_POCKET_SPEED"), Settings.voice_pocket_speed))),
        voice_pocket_max_pause_ms=max(0, _int(g("JARVIS_VOICE_POCKET_MAX_PAUSE_MS"),
                                              Settings.voice_pocket_max_pause_ms)),
        voice_tts_de=g("JARVIS_VOICE_TTS_DE") or Settings.voice_tts_de,
        voice_tts_en=g("JARVIS_VOICE_TTS_EN") or Settings.voice_tts_en,
        voice_tts_speed=min(2.0, max(0.5, _float(g("JARVIS_VOICE_TTS_SPEED"), 1.0))),
        voice_end_silence_ms=max(200, _int(g("JARVIS_VOICE_END_SILENCE_MS"), Settings.voice_end_silence_ms)),
        voice_followup_s=max(0.0, _float(g("JARVIS_VOICE_FOLLOWUP_S"), Settings.voice_followup_s)),
        voice_listen_timeout_s=max(1.0, _float(g("JARVIS_VOICE_LISTEN_TIMEOUT_S"), Settings.voice_listen_timeout_s)),
        voice_max_utterance_s=max(3.0, _float(g("JARVIS_VOICE_MAX_UTTERANCE_S"), Settings.voice_max_utterance_s)),
        voice_barge_in=_bool(g("JARVIS_VOICE_BARGE_IN"), True),
        voice_earcons=_bool(g("JARVIS_VOICE_EARCONS"), True),
    )
    if s.voice_language not in {"de", "en", "auto"}:
        s.voice_language = "de"
    if s.voice_tts_engine not in {"auto", "pocket", "piper"}:
        s.voice_tts_engine = "auto"
    if s.cloud_policy not in {"never", "ask", "auto"}:
        s.cloud_policy = "ask"
    if not s.api_token:
        s.api_token = _persistent_token(data_dir)
    return s


def _persistent_token(data_dir: Path) -> str:
    """Erzeugt beim ersten Start ein zufälliges API-Token und speichert es lokal."""
    f = data_dir / "api_token"
    if f.is_file():
        tok = f.read_text(encoding="utf-8").strip()
        if tok:
            return tok
    tok = secrets.token_urlsafe(32)
    f.write_text(tok, encoding="utf-8")
    try:
        os.chmod(f, 0o600)
    except OSError:
        pass
    return tok
