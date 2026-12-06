"""Programme, URLs und Dateien öffnen bzw. schließen – plattformübergreifend, mit Prüfung."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import sys
import webbrowser
from typing import Any

import psutil

from ..security import Level
from .base import ToolContext, ToolRegistry, ToolResult, expand, schema

IS_WIN = sys.platform == "win32"
URL_RE = re.compile(r"^(https?://|www\.)", re.I)


def _proc_names() -> set[str]:
    names = set()
    for p in psutil.process_iter(["name"]):
        try:
            names.add((p.info["name"] or "").lower())
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass
    return names


def _matches(proc_name: str, target: str) -> bool:
    t = target.lower().removesuffix(".exe")
    n = proc_name.lower().removesuffix(".exe")
    return n == t or n.startswith(t)


def _launch(target: str) -> str:
    """Startet target. Gibt die Art des Ziels zurück."""
    if URL_RE.match(target):
        url = target if target.lower().startswith("http") else "https://" + target
        if not webbrowser.open(url):
            raise RuntimeError("Kein Browser gefunden")
        return "url"
    path = expand(target)
    if path.exists():
        if IS_WIN:
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return "path"
    if IS_WIN:
        # ShellExecute löst registrierte Programmnamen (App Paths) wie "notepad", "chrome", "code" auf.
        os.startfile(target)  # type: ignore[attr-defined]
        return "app"
    exe = shutil.which(target)
    if not exe:
        raise FileNotFoundError(f"Programm '{target}' nicht gefunden")
    subprocess.Popen([exe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return "app"


def register(reg: ToolRegistry) -> None:

    @reg.tool("open", "Öffnet ein Programm (z.B. 'notepad', 'chrome', 'code', 'steam'), eine Datei, einen "
              "Ordner oder eine Webadresse.",
              schema(["target"], target={"type": "string", "description": "Programmname, Pfad oder URL"}),
              Level.SAFE, summary=lambda a: f"Öffnen: {a.get('target')}", category="apps")
    async def open_target(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        target = args["target"].strip()
        before = _proc_names()
        kind = await asyncio.to_thread(_launch, target)
        if kind != "app":
            return ToolResult(True, {"opened": target, "kind": kind})
        # Prüfen, ob tatsächlich ein passender Prozess läuft.
        name = os.path.basename(target)
        for _ in range(10):
            await asyncio.sleep(0.4)
            now = _proc_names()
            if any(_matches(n, name) for n in now - before) or any(_matches(n, name) for n in now):
                return ToolResult(True, {"opened": target, "kind": "app", "process_confirmed": True})
        return ToolResult(True, {"opened": target, "kind": "app", "process_confirmed": False,
                                 "note": "Startbefehl ausgeführt, Prozess unter diesem Namen nicht bestätigt "
                                         "(manche Programme laufen unter anderem Prozessnamen)."})

    @reg.tool("close_application", "Beendet ein laufendes Programm anhand seines Prozessnamens.",
              schema(["name"], name={"type": "string", "description": "z.B. 'notepad' oder 'chrome.exe'"},
                     force={"type": "boolean", "description": "Hart beenden, falls normales Schließen scheitert"}),
              Level.CONFIRM, summary=lambda a: f"Programm beenden: {a.get('name')}", category="apps")
    async def close_application(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        name = args["name"]
        procs = [p for p in psutil.process_iter(["name", "pid"]) if _matches(p.info["name"] or "", name)]
        own = os.getpid()
        procs = [p for p in procs if p.pid != own]
        if not procs:
            return ToolResult(False, error=f"Kein laufender Prozess '{name}' gefunden")
        for p in procs:
            try:
                p.terminate()
            except psutil.Error:
                pass
        gone, alive = await asyncio.to_thread(psutil.wait_procs, procs, 5)
        if alive and args.get("force"):
            for p in alive:
                try:
                    p.kill()
                except psutil.Error:
                    pass
            _, alive = await asyncio.to_thread(psutil.wait_procs, alive, 3)
        return ToolResult(not alive, {"terminated": len(procs) - len(alive), "still_running": len(alive)},
                          error=f"{len(alive)} Prozess(e) laufen noch" if alive else None)
