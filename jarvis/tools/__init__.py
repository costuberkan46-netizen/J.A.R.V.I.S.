"""Tool-Sammlung. Neue Module: eine register(reg)-Funktion anlegen und unten eintragen."""

from __future__ import annotations

from .base import Tool, ToolContext, ToolRegistry, ToolResult, schema

__all__ = ["Tool", "ToolContext", "ToolRegistry", "ToolResult", "schema", "build_registry"]


def build_registry() -> ToolRegistry:
    from . import apps, execute, files, memory_tools, system, web

    reg = ToolRegistry()
    for mod in (system, files, apps, execute, memory_tools, web):
        mod.register(reg)
    return reg
