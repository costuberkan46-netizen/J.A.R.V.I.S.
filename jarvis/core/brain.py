"""Das zentrale System: koordiniert Routing, Gedächtnis, Persönlichkeit, Werkzeuge und Modelle.

Ablauf einer Anfrage (`Jarvis.ask`):
  1. Nachricht speichern, relevante Erinnerungen suchen (RAG)
  2. Modell wählen (Router) – inkl. Ausweichkette und Cloud-Freigabe
  3. Agentenschleife: Modell streamt Text oder fordert Werkzeuge an; Werkzeuge laufen durch die
     Berechtigungsprüfung; Ergebnisse gehen zurück an das Modell – bis eine Antwort steht
  4. Antwort speichern, Messwerte ausgeben

Alle Zwischenschritte werden als BrainEvent gestreamt; CLI, Server/HUD und später die
Sprachausgabe hängen sich daran.
"""

from __future__ import annotations

import asyncio
import sys
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

from ..config import Settings, load_settings
from ..llm import LLMProvider, Message, ProviderError, build_providers, split_model_ref
from ..memory import MemoryStore
from ..security import ActionRequest, AuditLog, Confirmer, Guard, Level
from ..tools import ToolContext, ToolRegistry, build_registry
from ..tools.system import internet_check
from .persona import RuntimeContext, build_system_prompt
from .router import ModelRouter, RouteCandidate


@dataclass
class BrainEvent:
    type: str  # state | route | text | tool_start | tool_end | notice | error | done
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, **self.data}


class ThinkFilter:
    """Entfernt <think>…</think>-Abschnitte von Reasoning-Modellen aus dem Textstrom."""

    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self) -> None:
        self.buf = ""
        self.inside = False

    def feed(self, chunk: str) -> str:
        self.buf += chunk
        out = []
        while self.buf:
            if self.inside:
                i = self.buf.find(self.CLOSE)
                if i < 0:
                    self.buf = self.buf[-(len(self.CLOSE) - 1):]
                    break
                self.buf = self.buf[i + len(self.CLOSE):].lstrip()
                self.inside = False
            else:
                i = self.buf.find(self.OPEN)
                if i < 0:
                    # Mögliches angeschnittenes Tag am Ende zurückhalten.
                    keep = next((k for k in range(len(self.OPEN) - 1, 0, -1)
                                 if self.buf.endswith(self.OPEN[:k])), 0)
                    out.append(self.buf[:len(self.buf) - keep])
                    self.buf = self.buf[len(self.buf) - keep:]
                    break
                out.append(self.buf[:i])
                self.buf = self.buf[i + len(self.OPEN):]
                self.inside = True
        return "".join(out)

    def flush(self) -> str:
        rest = "" if self.inside else self.buf
        self.buf = ""
        return rest


class Jarvis:
    def __init__(self, settings: Settings | None = None, providers: dict[str, LLMProvider] | None = None,
                 registry: ToolRegistry | None = None, memory: MemoryStore | None = None):
        self.settings = settings or load_settings()
        self.providers = providers if providers is not None else build_providers(self.settings)
        self.router = ModelRouter(self.settings, self.providers)
        self.registry = registry or build_registry()
        self.audit = AuditLog(self.settings.audit_path)
        self.guard = Guard(self.settings.killswitch_path, self.audit, self.settings.auto_approve_level,
                           self.settings.confirm_timeout_s)
        self.memory = memory or MemoryStore(self.settings.db_path, self._embedder(), self.settings.embed_model)
        self._online: tuple[float, bool | None] = (0.0, None)
        self._cloud_consent: dict[int, bool] = {}

    # ------------------------------------------------------------------ Hilfen
    def _embedder(self):
        ref = self.settings.embed_model
        if not ref:
            return None
        try:
            pname, model = split_model_ref(ref)
        except ValueError:
            return None
        provider = self.providers.get(pname)
        if provider is None:
            return None

        async def embed(texts: list[str]) -> list[list[float]]:
            return await provider.embed(model, texts)
        return embed

    async def online(self) -> bool | None:
        ts, val = self._online
        if time.monotonic() - ts > 60:
            val = (await internet_check(1.5))["online"]
            self._online = (time.monotonic(), val)
        return val

    async def warmup(self) -> dict[str, Any]:
        """Bereitet das Modell der Stufe fast vor: startet Ollama bei Bedarf und lädt das Modell vorab.

        Ohne das lädt Ollama es erst bei der ersten Frage – von einer Festplatte bis zu 30 s.
        """
        from ..llm.ollama import OllamaProvider, ensure_running

        c = self.router.candidate("fast")
        if c is None:
            return {"ok": False, "message": "Für die Stufe fast ist kein Modell eingestellt."}
        started = False
        if isinstance(c.provider, OllamaProvider):
            res = await ensure_running(c.provider, self.settings.ollama_autostart)
            if res not in ("running", "started"):
                return {"ok": False, "message": res}
            started = res == "started"
        load = getattr(c.provider, "load", None)
        if load is None:
            return {"ok": True, "model": c.ref, "started": started, "load_s": None}
        if not await c.provider.has_model(c.model):
            return {"ok": False, "message": f"Modell {c.model} ist nicht installiert – `jarvis doctor --pull`."}
        try:
            secs = await load(c.model)
        except ProviderError as e:
            return {"ok": False, "message": str(e)}
        self.router.reset()
        return {"ok": True, "model": c.ref, "started": started, "load_s": round(secs, 1)}

    async def aclose(self) -> None:
        for p in self.providers.values():
            await p.aclose()
        self.memory.close()

    def _history(self, conversation_id: int) -> list[Message]:
        rows = self.memory.recent_messages(conversation_id, self.settings.history_messages + 1)[:-1]
        return [Message(r["role"], r["content"]) for r in rows if r["role"] in ("user", "assistant") and r["content"]]

    async def _cloud_allowed(self, cand: RouteCandidate, conversation_id: int, confirmer: Confirmer | None) -> bool:
        if not cand.is_cloud or self.settings.cloud_policy == "auto":
            return True
        if self.settings.cloud_policy == "never":
            return False
        if conversation_id in self._cloud_consent:
            return self._cloud_consent[conversation_id]
        req = ActionRequest("cloud_transfer", {"model": cand.ref}, Level.CONFIRM,
                            f"Diese Anfrage samt Gesprächsverlauf an {cand.ref} senden (Cloud)?")
        decision = await self.guard.authorize(req, confirmer)
        self._cloud_consent[conversation_id] = decision.allowed
        return decision.allowed

    # ------------------------------------------------------------------ Hauptablauf
    async def ask(self, text: str, conversation_id: int | None = None, confirmer: Confirmer | None = None,
                  force_tier: str | None = None, images: list[str] | None = None,
                  channel: str = "text") -> AsyncIterator[BrainEvent]:
        """channel: „text“ (getippt) oder „voice“ (gesprochen, Antwort wird vorgelesen)."""
        t_start = time.perf_counter()
        if conversation_id is None:
            conversation_id = self.memory.new_conversation(text[:60])
        self.memory.add_message(conversation_id, "user", text, {"channel": channel} if channel != "text" else None)
        yield BrainEvent("state", {"state": "thinking", "conversation_id": conversation_id})

        decision, hits, online = await asyncio.gather(
            self.router.route(text, force_tier),
            self.memory.search(text, k=self.settings.memory_results),
            self.online(),
        )
        candidates = list(decision.candidates)
        while candidates and not await self._cloud_allowed(candidates[0], conversation_id, confirmer):
            candidates.pop(0)
        if not candidates:
            doctor = "jarvis.cmd doctor" if sys.platform == "win32" else "python -m jarvis doctor"
            msg = ("Ich erreiche derzeit kein Sprachmodell. Läuft Ollama, und sind die konfigurierten Modelle "
                   f"installiert? `{doctor}` im Projektordner zeigt die Details.")
            self.memory.add_message(conversation_id, "assistant", msg, {"error": "no_model"})
            yield BrainEvent("error", {"message": msg, "code": "no_model"})
            yield BrainEvent("done", {"text": msg, "conversation_id": conversation_id})
            return

        cand = candidates[0]
        yield BrainEvent("route", {"tier": cand.tier, "model": cand.ref, "score": decision.score,
                                   "reasons": decision.reasons})

        tool_specs = self.registry.specs()
        system = build_system_prompt(self.settings.user_name, RuntimeContext(
            model=cand.ref, tier=cand.tier, online=online, tool_names=[t.name for t in tool_specs],
            memories=[f"[{h.kind}, #{h.id}] {h.content}" for h in hits], killswitch=self.guard.killswitch,
            channel=channel))
        messages = [Message("system", system), *self._history(conversation_id),
                    Message("user", text, images=images or [])]
        ctx = ToolContext(self.settings, self.memory, self.guard, conversation_id)

        final_text, tools_used, ttft = "", [], None
        usage: dict[str, Any] = {}
        for step in range(self.settings.max_agent_steps + 1):
            last_step = step == self.settings.max_agent_steps
            if last_step:
                messages.append(Message("user", "(System: Maximale Anzahl an Arbeitsschritten erreicht. Fasse "
                                                "den bisherigen Stand ehrlich zusammen, ohne weitere Werkzeuge.)"))
            step_text, calls = "", []
            while True:
                think = ThinkFilter()
                try:
                    async for ev in cand.provider.chat(cand.model, messages, None if last_step else tool_specs):
                        if ev.kind == "text":
                            piece = think.feed(ev.text)
                            if piece:
                                if ttft is None:
                                    ttft = (time.perf_counter() - t_start) * 1000
                                    yield BrainEvent("state", {"state": "speaking"})
                                step_text += piece
                                yield BrainEvent("text", {"delta": piece})
                        elif ev.kind == "tool_calls":
                            calls = ev.tool_calls
                        elif ev.kind == "done":
                            usage = ev.usage
                    rest = think.flush()
                    if rest:
                        step_text += rest
                        yield BrainEvent("text", {"delta": rest})
                    break
                except ProviderError as e:
                    self.router.mark_failed(cand)
                    if step_text or not candidates[1:]:
                        yield BrainEvent("error", {"message": f"Modellfehler: {e}", "code": "provider"})
                        calls = []
                        break
                    candidates.pop(0)
                    # Ausweichmodell, ggf. mit Cloud-Freigabe
                    while candidates and not await self._cloud_allowed(candidates[0], conversation_id, confirmer):
                        candidates.pop(0)
                    if not candidates:
                        yield BrainEvent("error", {"message": f"Modellfehler: {e}", "code": "provider"})
                        break
                    cand = candidates[0]
                    yield BrainEvent("notice", {"message": f"Ausweichmodell: {cand.ref}", "reason": str(e)})
                    yield BrainEvent("route", {"tier": cand.tier, "model": cand.ref, "score": decision.score,
                                               "reasons": decision.reasons + ["Ausweichmodell"]})

            final_text += step_text
            if not calls:
                break
            messages.append(Message("assistant", step_text, tool_calls=calls))
            for call in calls:
                yield BrainEvent("state", {"state": "executing"})
                yield BrainEvent("tool_start", {"id": call.id, "name": call.name, "arguments": call.arguments})
                result = await self.registry.execute(call, ctx, confirmer)
                tools_used.append({"name": call.name, "ok": result.ok})
                yield BrainEvent("tool_end", {"id": call.id, "name": call.name, "ok": result.ok,
                                              "error": result.error, "denied": result.meta.get("denied", False),
                                              "duration_ms": result.meta.get("duration_ms")})
                messages.append(Message("tool", result.to_text(), tool_call_id=call.id, name=call.name))
            yield BrainEvent("state", {"state": "thinking"})
            if step_text and not step_text.endswith(("\n", " ")):
                final_text += "\n"

        final_text = final_text.strip()
        total_ms = (time.perf_counter() - t_start) * 1000
        metrics = {"model": cand.ref, "tier": cand.tier, "ttft_ms": round(ttft, 1) if ttft else None,
                   "total_ms": round(total_ms, 1), "tools": tools_used, "usage": usage}
        self.memory.add_message(conversation_id, "assistant", final_text, metrics)
        yield BrainEvent("state", {"state": "standby"})
        yield BrainEvent("done", {"text": final_text, "conversation_id": conversation_id, "metrics": metrics})

    async def reply(self, text: str, **kw: Any) -> str:
        """Bequemer Nicht-Streaming-Aufruf (für Tests und Skripte)."""
        out = ""
        async for ev in self.ask(text, **kw):
            if ev.type == "done":
                out = ev.data["text"]
        return out

    async def health(self) -> dict[str, Any]:
        providers = {}
        for name, p in self.providers.items():
            try:
                models = await p.list_models()
                providers[name] = {"ok": True, "models": models[:30], "cloud": p.is_cloud}
            except ProviderError as e:
                providers[name] = {"ok": False, "error": str(e), "cloud": p.is_cloud}
        return {
            "providers": providers,
            "tiers": await self.router.status(),
            "memory": {"count": self.memory.count(), "embeddings": self.memory.embeddings_ok},
            "killswitch": self.guard.killswitch,
            "online": await self.online(),
            "tools": len(self.registry.all()),
        }

