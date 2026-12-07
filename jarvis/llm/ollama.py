"""Ollama-Anbindung (lokal, kostenlos). Läuft unter Windows auch mit AMD-GPUs."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, AsyncIterator

import httpx

from .base import LLMProvider, Message, ProviderError, StreamEvent, ToolCall, ToolSpec


class OllamaProvider(LLMProvider):
    name = "ollama"
    is_cloud = False

    def __init__(self, base_url: str = "http://127.0.0.1:11434", think: bool = False,
                 keep_alive: str = "30m", transport: httpx.AsyncBaseTransport | None = None, num_ctx: int = 0):
        self.base_url = base_url.rstrip("/")
        self.think = think
        self.keep_alive = keep_alive
        self.num_ctx = num_ctx  # 0 = Ollama-Standard
        self._known_models: list[str] | None = None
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
            "options": self._options(temperature=temperature),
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

    def _options(self, **extra: Any) -> dict[str, Any]:
        # num_ctx muss bei jeder Anfrage gleich sein – sonst lädt Ollama das Modell neu.
        return ({"num_ctx": self.num_ctx} if self.num_ctx else {}) | extra

    async def list_models(self) -> list[str]:
        try:
            r = await self._client.get("/api/tags", timeout=3)
            r.raise_for_status()
        except (httpx.TimeoutException, httpx.HTTPStatusError) as e:
            # Während Ollama ein Modell lädt, antwortet /api/tags teils erst nach Sekunden oder mit Fehler 500.
            # Der Dienst läuft aber – dann gilt die zuletzt gesehene Liste.
            if self._known_models is not None:
                return self._known_models
            raise ProviderError(f"Ollama nicht erreichbar: {e}") from e
        except httpx.HTTPError as e:
            raise ProviderError(f"Ollama nicht erreichbar: {e}") from e
        self._known_models = [m["name"] for m in r.json().get("models", [])]
        return self._known_models

    async def load(self, model: str) -> float:
        """Lädt ein Modell in den Grafikspeicher, ohne etwas zu erzeugen. Gibt die Dauer in Sekunden zurück."""
        t = time.perf_counter()
        try:
            r = await self._client.post("/api/generate", json={"model": model, "keep_alive": self.keep_alive,
                                                                "options": self._options(), "stream": False})
        except httpx.HTTPError as e:
            raise ProviderError(f"Ollama nicht erreichbar: {e}") from e
        if r.status_code != 200:
            raise ProviderError(f"Ollama konnte {model} nicht laden (HTTP {r.status_code}): {r.text[:200]}")
        return time.perf_counter() - t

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


def find_ollama() -> list[str] | None:
    """Startbefehl für Ollama: unter Windows die normale Ollama-App (übernimmt deren Einstellungen),
    sonst `ollama serve`. None, wenn Ollama nicht installiert ist."""
    if sys.platform == "win32":
        app = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama app.exe"
        if app.is_file():
            return [str(app)]
    exe = shutil.which("ollama")
    return [exe, "serve"] if exe else None


async def ensure_running(provider: OllamaProvider, autostart: bool = True, wait_s: float = 30.0) -> str:
    """Prüft, ob Ollama antwortet, und startet es bei Bedarf. Rückgabe: 'running' | 'started' | Fehlertext.

    Das Ergebnis wird geprüft: 'started' heißt, Ollama hat danach tatsächlich geantwortet.
    """
    try:
        await provider.list_models()
        return "running"
    except ProviderError:
        pass
    cmd = find_ollama() if autostart else None
    if cmd is None:
        return "Ollama läuft nicht" + ("" if autostart else " (automatischer Start ist abgeschaltet)") + \
               " – bitte Ollama starten."
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    try:
        subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=flags, close_fds=True)
    except OSError as e:
        return f"Ollama konnte nicht gestartet werden: {e}"
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        await asyncio.sleep(0.5)
        try:
            await provider.list_models()
            return "started"
        except ProviderError:
            continue
    return f"Ollama wurde gestartet, antwortet aber nach {wait_s:.0f} s noch nicht."
