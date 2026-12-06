"""Tool-Schnittstelle: Registrierung, Schema, Berechtigungsprüfung, Ausführung, Protokoll."""

from __future__ import annotations

import asyncio
import json
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Awaitable, Callable

from ..llm.base import ToolCall, ToolSpec
from ..security import ActionRequest, Confirmer, Guard, Level

if TYPE_CHECKING:
    from ..config import Settings
    from ..memory import MemoryStore


@dataclass
class ToolResult:
    ok: bool
    output: Any = None
    error: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_text(self, limit: int = 12000) -> str:
        if self.ok:
            body = self.output if isinstance(self.output, str) else json.dumps(self.output, ensure_ascii=False,
                                                                                 indent=1, default=str)
            text = f"OK\n{body}"
        else:
            text = f"FEHLER: {self.error}"
        if len(text) > limit:
            text = text[:limit] + f"\n… [gekürzt, {len(text) - limit} Zeichen ausgelassen]"
        return text


@dataclass
class ToolContext:
    settings: "Settings"
    memory: "MemoryStore"
    guard: Guard
    conversation_id: int | None = None


ToolFunc = Callable[[ToolContext, dict[str, Any]], Awaitable[ToolResult]]
LevelSpec = Level | Callable[[ToolContext, dict[str, Any]], Level]


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict[str, Any]
    level: LevelSpec
    func: ToolFunc
    summary: Callable[[dict[str, Any]], str] | None = None
    category: str = "general"

    def spec(self) -> ToolSpec:
        return ToolSpec(self.name, self.description, self.parameters)

    def resolve_level(self, ctx: ToolContext, args: dict[str, Any]) -> Level:
        return self.level(ctx, args) if callable(self.level) else self.level


def schema(required: list[str] | None = None, **props: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": required or []}


def _check_args(tool: Tool, args: dict[str, Any]) -> str | None:
    if not isinstance(args, dict):
        return "Argumente müssen ein Objekt sein"
    if "_raw" in args:
        return f"Argumente waren kein gültiges JSON: {args['_raw'][:200]}"
    missing = [r for r in tool.parameters.get("required", []) if r not in args]
    if missing:
        return f"Fehlende Pflichtparameter: {', '.join(missing)}"
    props = tool.parameters.get("properties", {})
    types = {"string": str, "integer": int, "number": (int, float), "boolean": bool, "array": list, "object": dict}
    for k, v in args.items():
        expected = props.get(k, {}).get("type")
        if expected in types and not isinstance(v, types[expected]):
            # Lokale Modelle liefern Zahlen gern als String – tolerant umwandeln.
            if expected == "integer" and isinstance(v, str) and v.strip().lstrip("-").isdigit():
                args[k] = int(v)
            elif expected == "number" and isinstance(v, str):
                try:
                    args[k] = float(v)
                except ValueError:
                    return f"Parameter '{k}' muss eine Zahl sein"
            elif expected == "boolean" and isinstance(v, str) and v.lower() in {"true", "false"}:
                args[k] = v.lower() == "true"
            else:
                return f"Parameter '{k}' hat falschen Typ (erwartet {expected})"
    return None


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> Tool:
        if tool.name in self._tools:
            raise ValueError(f"Tool '{tool.name}' doppelt registriert")
        self._tools[tool.name] = tool
        return tool

    def tool(self, name: str, description: str, parameters: dict[str, Any], level: LevelSpec,
             summary: Callable[[dict[str, Any]], str] | None = None, category: str = "general"):
        def deco(fn: ToolFunc) -> ToolFunc:
            self.register(Tool(name, description, parameters, level, fn, summary, category))
            return fn
        return deco

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def all(self) -> list[Tool]:
        return list(self._tools.values())

    def specs(self) -> list[ToolSpec]:
        return [t.spec() for t in self._tools.values()]

    async def execute(self, call: ToolCall, ctx: ToolContext, confirmer: Confirmer | None) -> ToolResult:
        tool = self._tools.get(call.name)
        if tool is None:
            return ToolResult(False, error=f"Unbekanntes Tool '{call.name}'. Verfügbar: {', '.join(self._tools)}")
        err = _check_args(tool, call.arguments)
        if err:
            return ToolResult(False, error=err)
        try:
            level = tool.resolve_level(ctx, call.arguments)
        except Exception as e:  # z.B. ungültiger Pfad
            return ToolResult(False, error=str(e))
        summary = tool.summary(call.arguments) if tool.summary else f"{tool.name}({json.dumps(call.arguments, ensure_ascii=False)[:200]})"
        decision = await ctx.guard.authorize(ActionRequest(tool.name, call.arguments, level, summary), confirmer)
        if not decision.allowed:
            return ToolResult(False, error=f"Nicht ausgeführt: {decision.reason}", meta={"denied": True,
                                                                                            "level": int(level)})
        t0 = time.perf_counter()
        try:
            result = await tool.func(ctx, call.arguments)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            result = ToolResult(False, error=f"{type(e).__name__}: {e}",
                                meta={"trace": traceback.format_exc(limit=3)})
        result.meta.setdefault("level", int(level))
        result.meta["duration_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        ctx.guard.audit.write("tool_result", tool=tool.name, ok=result.ok, error=result.error,
                              duration_ms=result.meta["duration_ms"])
        return result


# ---------------------------------------------------------------------- Pfad-Hilfen
def expand(p: str) -> Path:
    import os
    return Path(os.path.expandvars(p.strip().strip('"'))).expanduser().resolve()


def inside_roots(path: Path, roots: list[Path]) -> bool:
    for r in roots:
        try:
            path.relative_to(r.expanduser().resolve())
            return True
        except ValueError:
            continue
    return False
