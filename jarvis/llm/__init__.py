"""Modellanbieter. Neue Anbieter: LLMProvider implementieren und in build_providers eintragen."""

from __future__ import annotations

from ..config import Settings
from .base import LLMProvider, Message, ProviderError, StreamEvent, ToolCall, ToolSpec, split_model_ref

__all__ = ["LLMProvider", "Message", "ProviderError", "StreamEvent", "ToolCall", "ToolSpec",
           "split_model_ref", "build_providers"]


def build_providers(settings: Settings) -> dict[str, LLMProvider]:
    from .ollama import OllamaProvider
    from .openai_compat import OpenAICompatProvider

    providers: dict[str, LLMProvider] = {
        "ollama": OllamaProvider(settings.ollama_url, think=settings.ollama_think,
                                 keep_alive=settings.ollama_keep_alive, num_ctx=settings.ollama_num_ctx),
    }
    if settings.openai_compat_url:  # z.B. LM Studio: http://127.0.0.1:1234/v1
        providers["local"] = OpenAICompatProvider(settings.openai_compat_url, settings.openai_compat_key,
                                                  name="local", is_cloud=False)
    if settings.anthropic_api_key:
        from .anthropic import AnthropicProvider
        providers["anthropic"] = AnthropicProvider(settings.anthropic_api_key)
    if settings.openai_api_key:
        providers["openai"] = OpenAICompatProvider("https://api.openai.com/v1", settings.openai_api_key,
                                                   name="openai", is_cloud=True)
    return providers
