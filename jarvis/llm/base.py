"""Gemeinsame Typen und Schnittstelle für alle Modellanbieter."""

from __future__ import annotations

import abc
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Literal


class ProviderError(RuntimeError):
    """Anbieter nicht erreichbar, Modell fehlt oder API-Fehler."""


@dataclass
class ToolCall:
    name: str
    arguments: dict[str, Any]
    id: str = field(default_factory=lambda: "call_" + uuid.uuid4().hex[:12])


@dataclass
class Message:
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: str | None = None  # nur bei role == "tool"
    name: str | None = None  # Toolname bei role == "tool"
    images: list[str] = field(default_factory=list)  # base64, für Vision-Modelle


@dataclass
class StreamEvent:
    kind: Literal["text", "tool_calls", "done"]
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]


class LLMProvider(abc.ABC):
    name: str = "base"
    is_cloud: bool = False

    @abc.abstractmethod
    def chat(self, model: str, messages: list[Message], tools: list[ToolSpec] | None = None,
             temperature: float = 0.6) -> AsyncIterator[StreamEvent]:
        """Streamt Textstücke; Tool-Aufrufe kommen gebündelt als ein Event am Ende."""

    @abc.abstractmethod
    async def list_models(self) -> list[str]:
        """Liste verfügbarer Modelle. Wirft ProviderError, wenn nicht erreichbar."""

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        raise ProviderError(f"{self.name} unterstützt keine Embeddings")

    async def has_model(self, model: str) -> bool:
        try:
            models = await self.list_models()
        except ProviderError:
            return False
        if not models:  # Anbieter ohne Modellliste: Erreichbarkeit genügt
            return True
        return model in models or f"{model}:latest" in models or any(m.split(":")[0] == model for m in models)

    async def aclose(self) -> None:  # pragma: no cover - optional
        pass


def split_model_ref(ref: str) -> tuple[str, str]:
    """'ollama:qwen3:8b' -> ('ollama', 'qwen3:8b')."""
    provider, sep, model = ref.partition(":")
    if not sep or not model:
        raise ValueError(f"Ungültige Modellreferenz '{ref}', erwartet 'anbieter:modell'")
    return provider.strip().lower(), model.strip()
