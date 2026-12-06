"""Optionale Claude-Anbindung über die Anthropic Messages API (ohne SDK-Abhängigkeit)."""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx

from .base import LLMProvider, Message, ProviderError, StreamEvent, ToolCall, ToolSpec

API_URL = "https://api.anthropic.com"
API_VERSION = "2023-06-01"


class AnthropicProvider(LLMProvider):
    name = "anthropic"
    is_cloud = True

    def __init__(self, api_key: str, max_tokens: int = 4096, transport: httpx.AsyncBaseTransport | None = None):
        if not api_key:
            raise ProviderError("ANTHROPIC_API_KEY fehlt")
        self.max_tokens = max_tokens
        self._client = httpx.AsyncClient(
            base_url=API_URL, timeout=httpx.Timeout(300, connect=10), transport=transport,
            headers={"x-api-key": api_key, "anthropic-version": API_VERSION, "content-type": "application/json"})

    @staticmethod
    def _convert(messages: list[Message]) -> tuple[str, list[dict[str, Any]]]:
        system = "\n\n".join(m.content for m in messages if m.role == "system")
        out: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "system":
                continue
            if m.role == "tool":
                block = {"type": "tool_result", "tool_use_id": m.tool_call_id, "content": m.content}
                # Mehrere Tool-Ergebnisse gehören in eine gemeinsame user-Nachricht.
                if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list) \
                        and out[-1]["content"] and out[-1]["content"][0].get("type") == "tool_result":
                    out[-1]["content"].append(block)
                else:
                    out.append({"role": "user", "content": [block]})
                continue
            if m.role == "assistant" and m.tool_calls:
                content: list[dict[str, Any]] = []
                if m.content:
                    content.append({"type": "text", "text": m.content})
                content += [{"type": "tool_use", "id": tc.id, "name": tc.name, "input": tc.arguments}
                            for tc in m.tool_calls]
                out.append({"role": "assistant", "content": content})
                continue
            if m.images:
                content = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": img}}
                           for img in m.images]
                content.append({"type": "text", "text": m.content})
                out.append({"role": m.role, "content": content})
                continue
            out.append({"role": m.role, "content": m.content})
        return system, out

    async def chat(self, model: str, messages: list[Message], tools: list[ToolSpec] | None = None,
                   temperature: float = 0.6) -> AsyncIterator[StreamEvent]:
        system, msgs = self._convert(messages)
        payload: dict[str, Any] = {"model": model, "max_tokens": self.max_tokens, "messages": msgs,
                                   "stream": True, "temperature": temperature}
        if system:
            payload["system"] = system
        if tools:
            payload["tools"] = [{"name": t.name, "description": t.description, "input_schema": t.parameters}
                                for t in tools]
        blocks: dict[int, dict[str, Any]] = {}
        usage: dict[str, Any] = {}
        try:
            async with self._client.stream("POST", "/v1/messages", json=payload) as resp:
                if resp.status_code != 200:
                    body = (await resp.aread()).decode(errors="replace")
                    raise ProviderError(f"Anthropic HTTP {resp.status_code}: {body[:300]}")
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    ev = json.loads(line[5:].strip())
                    t = ev.get("type")
                    if t == "content_block_start":
                        cb = ev["content_block"]
                        blocks[ev["index"]] = {"type": cb["type"], "id": cb.get("id"), "name": cb.get("name"),
                                               "json": ""}
                    elif t == "content_block_delta":
                        d = ev["delta"]
                        if d.get("type") == "text_delta":
                            yield StreamEvent("text", text=d["text"])
                        elif d.get("type") == "input_json_delta":
                            blocks[ev["index"]]["json"] += d.get("partial_json", "")
                    elif t == "message_start":
                        usage["prompt_tokens"] = ev.get("message", {}).get("usage", {}).get("input_tokens")
                    elif t == "message_delta":
                        usage["completion_tokens"] = ev.get("usage", {}).get("output_tokens")
                    elif t == "error":
                        raise ProviderError(f"Anthropic: {ev.get('error')}")
        except httpx.HTTPError as e:
            raise ProviderError(f"Anthropic nicht erreichbar: {e}") from e
        calls = []
        for idx in sorted(blocks):
            b = blocks[idx]
            if b["type"] == "tool_use":
                try:
                    args = json.loads(b["json"]) if b["json"] else {}
                except json.JSONDecodeError:
                    args = {"_raw": b["json"]}
                calls.append(ToolCall(id=b["id"], name=b["name"], arguments=args))
        if calls:
            yield StreamEvent("tool_calls", tool_calls=calls)
        yield StreamEvent("done", usage=usage)

    async def list_models(self) -> list[str]:
        # Die Modellliste ist für das Routing nicht nötig; ein leeres Ergebnis heißt "nicht prüfen".
        return []

    async def aclose(self) -> None:
        await self._client.aclose()
