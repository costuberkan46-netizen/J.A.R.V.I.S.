"""OpenAI-kompatible Chat-Completions-API.

Deckt OpenAI selbst ab, aber auch lokale Server wie LM Studio (Vulkan, gut für AMD),
llama.cpp-server oder vLLM. Damit ist J.A.R.V.I.S. nicht an Ollama gebunden.
"""

from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx

from .base import LLMProvider, Message, ProviderError, StreamEvent, ToolCall, ToolSpec


class OpenAICompatProvider(LLMProvider):
    def __init__(self, base_url: str, api_key: str = "", name: str = "openai", is_cloud: bool = True,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.name = name
        self.is_cloud = is_cloud
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(base_url=base_url.rstrip("/"), headers=headers,
                                         timeout=httpx.Timeout(300, connect=5), transport=transport)

    @staticmethod
    def _to_wire(m: Message) -> dict[str, Any]:
        if m.role == "tool":
            return {"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content}
        d: dict[str, Any] = {"role": m.role, "content": m.content}
        if m.images:
            d["content"] = [{"type": "text", "text": m.content}] + [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img}"}} for img in m.images]
        if m.tool_calls:
            d["tool_calls"] = [{"id": tc.id, "type": "function",
                                "function": {"name": tc.name, "arguments": json.dumps(tc.arguments)}}
                               for tc in m.tool_calls]
        return d

    async def chat(self, model: str, messages: list[Message], tools: list[ToolSpec] | None = None,
                   temperature: float = 0.6) -> AsyncIterator[StreamEvent]:
        payload: dict[str, Any] = {"model": model, "messages": [self._to_wire(m) for m in messages],
                                   "stream": True, "temperature": temperature}
        if tools:
            payload["tools"] = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                                  "parameters": t.parameters}} for t in tools]
        partial: dict[int, dict[str, str]] = {}
        try:
            async with self._client.stream("POST", "/chat/completions", json=payload) as resp:
                if resp.status_code != 200:
                    body = (await resp.aread()).decode(errors="replace")
                    raise ProviderError(f"{self.name} HTTP {resp.status_code}: {body[:300]}")
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    chunk = json.loads(data)
                    for choice in chunk.get("choices", []):
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            yield StreamEvent("text", text=delta["content"])
                        for tc in delta.get("tool_calls") or []:
                            slot = partial.setdefault(tc.get("index", 0), {"id": "", "name": "", "args": ""})
                            slot["id"] = tc.get("id") or slot["id"]
                            fn = tc.get("function") or {}
                            slot["name"] += fn.get("name") or ""
                            slot["args"] += fn.get("arguments") or ""
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.name} nicht erreichbar: {e}") from e
        calls = []
        for idx in sorted(partial):
            p = partial[idx]
            try:
                args = json.loads(p["args"]) if p["args"] else {}
            except json.JSONDecodeError:
                args = {"_raw": p["args"]}
            calls.append(ToolCall(id=p["id"] or f"call_{idx}", name=p["name"], arguments=args))
        if calls:
            yield StreamEvent("tool_calls", tool_calls=calls)
        yield StreamEvent("done")

    async def list_models(self) -> list[str]:
        try:
            r = await self._client.get("/models", timeout=5)
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.name} nicht erreichbar: {e}") from e
        return [m["id"] for m in r.json().get("data", [])]

    async def embed(self, model: str, texts: list[str]) -> list[list[float]]:
        try:
            r = await self._client.post("/embeddings", json={"model": model, "input": texts})
            r.raise_for_status()
        except httpx.HTTPError as e:
            raise ProviderError(f"{self.name}-Embedding fehlgeschlagen: {e}") from e
        return [d["embedding"] for d in r.json()["data"]]

    async def aclose(self) -> None:
        await self._client.aclose()
