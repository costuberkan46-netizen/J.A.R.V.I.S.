"""Werkzeuge, mit denen J.A.R.V.I.S. sein Langzeitgedächtnis selbst pflegt."""

from __future__ import annotations

from typing import Any

from ..memory import KINDS
from ..security import Level
from .base import ToolContext, ToolRegistry, ToolResult, schema


def register(reg: ToolRegistry) -> None:

    @reg.tool("remember", "Speichert eine dauerhaft relevante Information über den Nutzer, seine Projekte, "
              "Vorlieben, Hardware, Entscheidungen oder offene Aufgaben. Nur Dinge speichern, die auch in "
              "Wochen noch nützlich sind; einen vollständigen, eigenständig verständlichen Satz formulieren.",
              schema(["content"], content={"type": "string"},
                     kind={"type": "string", "enum": list(KINDS)},
                     importance={"type": "integer", "description": "1 (gering) bis 5 (sehr wichtig)"}),
              Level.SAFE, summary=lambda a: f"Merken: {a.get('content')}", category="memory")
    async def remember(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        mid, new = await ctx.memory.add(args["content"], args.get("kind", "fact"), args.get("importance", 3),
                                        source=f"conversation:{ctx.conversation_id}")
        return ToolResult(True, {"id": mid, "status": "neu gespeichert" if new else "bestehende Erinnerung aktualisiert"})

    @reg.tool("recall", "Durchsucht das Langzeitgedächtnis nach Erinnerungen zu einem Thema.",
              schema(["query"], query={"type": "string"}, kind={"type": "string", "enum": list(KINDS)}),
              Level.READ, category="memory")
    async def recall(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        hits = await ctx.memory.search(args["query"], k=8, min_score=0.3, kind=args.get("kind"))
        return ToolResult(True, [{"id": h.id, "kind": h.kind, "content": h.content, "score": round(h.score, 2)}
                                 for h in hits] or "Keine passenden Erinnerungen gefunden.")

    @reg.tool("update_memory", "Korrigiert eine bestehende Erinnerung (z.B. wenn sich etwas geändert hat).",
              schema(["memory_id", "content"], memory_id={"type": "integer"}, content={"type": "string"}),
              Level.SAFE, summary=lambda a: f"Erinnerung {a.get('memory_id')} ändern: {a.get('content')}",
              category="memory")
    async def update_memory(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        ok = await ctx.memory.update(int(args["memory_id"]), content=args["content"])
        return ToolResult(ok, {"id": args["memory_id"]}, error=None if ok else "Erinnerung nicht gefunden")

    @reg.tool("forget", "Löscht eine Erinnerung dauerhaft. Erfordert Bestätigung.",
              schema(["memory_id"], memory_id={"type": "integer"}),
              Level.CONFIRM, summary=lambda a: f"Erinnerung {a.get('memory_id')} löschen", category="memory")
    async def forget(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        item = ctx.memory.get(int(args["memory_id"]))
        if item is None:
            return ToolResult(False, error="Erinnerung nicht gefunden")
        ctx.memory.delete(item.id)
        return ToolResult(ctx.memory.get(item.id) is None, {"deleted": item.content})
