"""Ollama-Anbindung (lokal, kostenlos). Läuft unter Windows auch mit AMD-GPUs."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx

from .base import LLMProvider, Message, ProviderError, StreamEvent, ToolCall, ToolSpec


class OllamaProvider(LLMProvider):
    name = "ollama"
    is_cloud = False

    def __init__(self, base_url: str = "http://127.0.0.1:11434", think: bool = False,
                 keep_alive: str = "30m", transport: httpx.AsyncBaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self.think = think
        self.keep_alive = keep_alive
        self._client = httpx.AsyncClient(base_url=self.base_url, timeout=httpx.Timeout(300, connect=3),
                                         transport=transport)

    @staticmethod
    def _to_wire(m: Message) -> dict[str, Any]:
        d: dict[str, Any] = {"role": m.role, "content": m.content}
        if m.tool_calls:
            d["tool_calls"] = [{"function": {"name": tc.name, "arguments": tc.arguments}} for tc in m.tool_calls]
        if m.role == "tool" and m.name:
            d["tool_name"] = m.name
        if m.images:
            d["images"] = m.images
        return d

    async def chat(self, model: str, messages: list[Message], tools: list[ToolSpec] | None = None,
                   temperature: float = 0.6) -> AsyncIterator[StreamEvent]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": [self._to_wire(m) for m in messages],
            "stream": True,
            "keep_alive": self.keep_alive,
            "options": {"temperature": temperature},
        }
        # "think" nur mitsenden, wenn ausdrücklich gewünscht oder abgeschaltet werden soll;
        # ältere Ollama-Versionen ignorieren unbekannte Felder.
        payload["think"] = self.think
        if tools:
            payload["tools"] = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                                  "parameters": t.parameters}} for t in tools]
        calls: list[ToolCall] = []
        try:
            async with self._client.stream("POST", "/api/chat", json=payload) as resp:
                if resp.status_code != 200:
                    body = (await resp.aread()).decode(errors="replace")
                    raise ProviderError(f"Ollama HTTP {resp.status_code}: {body[:300]}")
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    chunk = json.loads(line)
                    if "error" in chunk:
                        raise ProviderError(f"Ollama: {chunk['error']}")
                    msg = chunk.get("message") or {}
                    if msg.get("content"):
                        yield StreamEvent("text", text=msg["content"])
                    for tc in msg.get("tool_calls") or []:
                        fn = tc.get("function", {})
                        args = fn.get("arguments") or {}
                        if isinstance(args, str):
                            try:
                                args = json.loads(args)
                            except json.JSONDecodeError:
                                args = {"_raw": args}
                        calls.append(ToolCall(name=fn.get("name", ""), arguments=args))
                    if chunk.get("done"):
                        if calls:
                            yield StreamEvent("tool_calls", tool_calls=calls)
                        yield StreamEvent("done", usage={
                            "prompt_tokens": chunk.get("prompt_eval_count"),
                            "completion_tokens": chunk.get("eval_count"),
                            "total_ms": (chunk.get("total_duration") or 0) / 1e6,
                        })
                        return
        except httpx.HTTPError as e:
            raise ProviderError(f"Ollama nicht erreichbar ({self.base_url}): {e}") from e

    async def list_models(self) -> list[str]:
        try:
            r = await self._client.get("/api/tags", timeout=3)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise ProviderError(f"Ollama nicht erreichbar: {e}") from e
        return [m["name"] for m in r.json().get("models", [])]

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        try:
            r = await self._client.post("/api/embed", json={"model": model, "input": texts,
                                                            "keep_alive": self.keep_alive})
        except httpx.HTTPError as e:
            raise ProviderError(f"Ollama nicht erreichbar: {e}") from e
        if r.status_code != 200:
            raise ProviderError(f"Ollama-Embedding HTTP {r.status_code}: {r.text[:200]}")
        return r.json()["embeddings"]

    async def aclose(self) -> None:
        await self._client.aclose()
