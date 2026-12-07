"""Dateien und Ordner. Innerhalb der freigegebenen Ordner (JARVIS_ALLOWED_ROOTS) sind
Lesen und Anlegen neuer Dateien vorab erlaubt; alles außerhalb, Überschreiben und
Verschieben erfordert eine Bestätigung. Löschen ist in dieser Version nicht vorgesehen."""

from __future__ import annotations

import asyncio
import fnmatch
import hashlib
import os
import shutil
import time
from pathlib import Path
from typing import Any

from ..security import Level, untrusted
from .base import ToolContext, ToolRegistry, ToolResult, expand, inside_roots, schema

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "$Recycle.Bin", "AppData", ".cache",
             "System Volume Information"}
TEXT_LIMIT = 40_000


def _in_roots(ctx: ToolContext, p: Path) -> bool:
    return inside_roots(p, ctx.settings.allowed_roots)


def _read_level(ctx: ToolContext, args: dict[str, Any]) -> Level:
    target = args.get("path") or args.get("root")
    if not target:  # ohne Pfad wird nur in den freigegebenen Ordnern gesucht
        return Level.READ
    return Level.READ if _in_roots(ctx, expand(target)) else Level.CONFIRM


def _write_level(ctx: ToolContext, args: dict[str, Any]) -> Level:
    p = expand(args["path"])
    if not _in_roots(ctx, p) or p.exists():
        return Level.CONFIRM
    return Level.SAFE


def _looks_binary(sample: bytes) -> bool:
    return b"\x00" in sample[:4096]


def register(reg: ToolRegistry) -> None:

    @reg.tool("list_directory", "Inhalt eines Ordners auflisten (Name, Typ, Größe, Änderungsdatum). Nicht für "
              "freien oder belegten Speicherplatz von Laufwerken – den liefert system_status.",
              schema(["path"], path={"type": "string", "description": "Ordnerpfad, ~ und %VARIABLEN% erlaubt"}),
              _read_level, category="files")
    async def list_directory(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        p = expand(args["path"])
        if not p.is_dir():
            return ToolResult(False, error=f"Kein Ordner: {p}")
        entries = []
        for e in sorted(p.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))[:300]:
            try:
                st = e.stat()
                entries.append({"name": e.name, "dir": e.is_dir(), "size": None if e.is_dir() else st.st_size,
                                "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))})
            except OSError:
                continue
        return ToolResult(True, {"path": str(p), "entries": entries})

    @reg.tool("find_files", "Dateien nach Name oder Muster suchen (z.B. '*.pdf', 'rechnung'). Durchsucht "
              "standardmäßig alle freigegebenen Ordner.",
              schema(["pattern"], pattern={"type": "string"},
                     root={"type": "string", "description": "Optional: Startordner"},
                     max_results={"type": "integer"}),
              _read_level, category="files")
    async def find_files(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        pat = args["pattern"].lower()
        glob = any(c in pat for c in "*?[")
        roots = [expand(args["root"])] if args.get("root") else ctx.settings.allowed_roots
        limit = min(200, int(args.get("max_results", 50)))
        deadline = time.monotonic() + 15

        def walk() -> tuple[list[dict[str, Any]], bool]:
            found: list[dict[str, Any]] = []
            for root in roots:
                for dirpath, dirnames, filenames in os.walk(root):
                    dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
                    for fn in filenames:
                        name = fn.lower()
                        if (fnmatch.fnmatch(name, pat) if glob else pat in name):
                            fp = Path(dirpath) / fn
                            try:
                                st = fp.stat()
                            except OSError:
                                continue
                            found.append({"path": str(fp), "size": st.st_size,
                                          "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))})
                            if len(found) >= limit:
                                return found, True
                    if time.monotonic() > deadline:
                        return found, True
            return found, False

        found, truncated = await asyncio.to_thread(walk)
        found.sort(key=lambda d: d["modified"], reverse=True)
        return ToolResult(True, {"results": found, "truncated": truncated,
                                 "searched": [str(r) for r in roots]})

    @reg.tool("read_file", "Textdatei lesen (Code, Notizen, Logs, Konfigurationen).",
              schema(["path"], path={"type": "string"},
                     max_chars={"type": "integer", "description": f"Standard {TEXT_LIMIT}"}),
              _read_level, category="files")
    async def read_file(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        p = expand(args["path"])
        if not p.is_file():
            return ToolResult(False, error=f"Datei nicht gefunden: {p}")
        raw = p.read_bytes()
        if _looks_binary(raw):
            return ToolResult(False, error=f"{p.name} ist keine Textdatei ({len(raw)} Bytes). "
                                           "PDF- und Bildanalyse folgen in einer späteren Phase.")
        text = raw.decode("utf-8", errors="replace")
        limit = min(int(args.get("max_chars", TEXT_LIMIT)), 100_000)
        note = f"\n… [gekürzt: {len(text)} Zeichen gesamt]" if len(text) > limit else ""
        return ToolResult(True, untrusted(f"file:{p}", text[:limit] + note), meta={"chars": len(text)})

    @reg.tool("write_file", "Textdatei erstellen oder ändern. mode: 'create' (nur neue Datei), "
              "'overwrite' oder 'append'. Überschreiben erfordert eine Bestätigung.",
              schema(["path", "content"], path={"type": "string"}, content={"type": "string"},
                     mode={"type": "string", "enum": ["create", "overwrite", "append"]}),
              _write_level, summary=lambda a: f"Datei schreiben ({a.get('mode', 'create')}): {a.get('path')}",
              category="files")
    async def write_file(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        p = expand(args["path"])
        mode = args.get("mode", "create")
        if mode == "create" and p.exists():
            return ToolResult(False, error=f"{p} existiert bereits. Mit mode='overwrite' oder 'append' erneut "
                                           "versuchen (erfordert Bestätigung).")
        backup = None
        if p.exists() and mode == "overwrite":
            backup = ctx.settings.data_dir / "backups" / f"{int(time.time())}_{p.name}"
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, backup)
        p.parent.mkdir(parents=True, exist_ok=True)
        content: str = args["content"]
        if mode == "append":
            with p.open("a", encoding="utf-8") as f:
                f.write(content)
        else:
            p.write_text(content, encoding="utf-8")
        # Überprüfung: Datei zurücklesen statt Erfolg zu behaupten.
        data = p.read_text(encoding="utf-8")
        verified = data.endswith(content) if mode == "append" else data == content
        return ToolResult(verified, {"path": str(p), "bytes": p.stat().st_size, "verified": verified,
                                     "sha256": hashlib.sha256(data.encode()).hexdigest()[:16],
                                     "backup": str(backup) if backup else None},
                          error=None if verified else "Rücklesen ergab abweichenden Inhalt")

    @reg.tool("create_directory", "Ordner anlegen.", schema(["path"], path={"type": "string"}),
              lambda ctx, a: Level.SAFE if _in_roots(ctx, expand(a["path"])) else Level.CONFIRM,
              category="files")
    async def create_directory(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        p = expand(args["path"])
        p.mkdir(parents=True, exist_ok=True)
        return ToolResult(p.is_dir(), {"path": str(p)}, error=None if p.is_dir() else "Ordner fehlt danach")

    @reg.tool("move_path", "Datei oder Ordner verschieben bzw. umbenennen. Überschreibt nie bestehende Ziele.",
              schema(["source", "destination"], source={"type": "string"}, destination={"type": "string"}),
              Level.CONFIRM, summary=lambda a: f"Verschieben: {a.get('source')} → {a.get('destination')}",
              category="files")
    async def move_path(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        src, dst = expand(args["source"]), expand(args["destination"])
        if not src.exists():
            return ToolResult(False, error=f"Quelle nicht gefunden: {src}")
        if dst.is_dir():
            dst = dst / src.name
        if dst.exists():
            return ToolResult(False, error=f"Ziel existiert bereits: {dst}")
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        ok = dst.exists() and not src.exists()
        return ToolResult(ok, {"from": str(src), "to": str(dst)}, error=None if ok else "Verschieben nicht bestätigt")
