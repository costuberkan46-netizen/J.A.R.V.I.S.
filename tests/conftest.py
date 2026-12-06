"""Test-Hilfen. ScriptedProvider ist ein reines Test-Double und wird nie im Produktivcode verwendet."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import AsyncIterator

import numpy as np
import pytest

from jarvis.config import load_settings
from jarvis.llm.base import LLMProvider, Message, ProviderError, StreamEvent, ToolCall, ToolSpec


class ScriptedProvider(LLMProvider):
    """Spielt vorgegebene Antworten ab und zeichnet die empfangenen Nachrichten auf."""

    def __init__(self, script: list, name: str = "ollama", models: list[str] | None = None, cloud: bool = False):
        self.script = list(script)
        self.name = name
        self.is_cloud = cloud
        self.models = models if models is not None else ["fast-model", "smart-model"]
        self.calls: list[tuple[str, list[Message], list[ToolSpec] | None]] = []
        self.fail = False

    async def chat(self, model, messages, tools=None, temperature=0.6) -> AsyncIterator[StreamEvent]:
        self.calls.append((model, list(messages), tools))
        if self.fail:
            raise ProviderError("simulierter Ausfall")
        step = self.script.pop(0) if self.script else "…"
        if isinstance(step, str):
            for i in range(0, len(step), 7):
                yield StreamEvent("text", text=step[i:i + 7])
        else:  # Liste von ToolCalls
            yield StreamEvent("tool_calls", tool_calls=step)
        yield StreamEvent("done")

    async def list_models(self) -> list[str]:
        if self.fail:
            raise ProviderError("down")
        return self.models

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        return [fake_embedding(t) for t in texts]


def fake_embedding(text: str, dim: int = 64) -> list[float]:
    """Deterministisches Bag-of-Words-Embedding – ähnliche Wörter ergeben ähnliche Vektoren."""
    v = np.zeros(dim, dtype=np.float32)
    for w in text.lower().replace(".", " ").replace(",", " ").split():
        h = int(hashlib.md5(w.encode()).hexdigest(), 16)
        v[h % dim] += 1.0
    return v.tolist()


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    d = tmp_path / "work"
    d.mkdir()
    return d


@pytest.fixture
def settings(tmp_path: Path, workdir: Path):
    return load_settings(env_file=tmp_path / "none.env", overrides={
        "JARVIS_DATA_DIR": str(tmp_path / "data"),
        "JARVIS_ALLOWED_ROOTS": str(workdir),
        "JARVIS_MODEL_FAST": "ollama:fast-model",
        "JARVIS_MODEL_SMART": "ollama:smart-model",
        "JARVIS_MODEL_CLOUD": "",
        "JARVIS_EMBED_MODEL": "ollama:embed",
        "JARVIS_CLOUD_POLICY": "ask",
        "JARVIS_CONFIRM_TIMEOUT": "2",
    })


def call(name: str, **args) -> ToolCall:
    return ToolCall(name=name, arguments=args)
