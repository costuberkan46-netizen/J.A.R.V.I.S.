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
    )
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
