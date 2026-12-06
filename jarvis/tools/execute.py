"""Befehle und Skripte ausführen (PowerShell unter Windows, bash sonst). Immer Stufe 3."""

from __future__ import annotations

import asyncio
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from ..security import Level, untrusted
from .base import ToolContext, ToolRegistry, ToolResult, schema

IS_WIN = sys.platform == "win32"
OUT_LIMIT = 8000


async def run_process(argv: list[str], timeout: float, cwd: str | None = None) -> dict[str, Any]:
    flags = subprocess.CREATE_NO_WINDOW if IS_WIN else 0  # type: ignore[attr-defined]
    proc = await asyncio.create_subprocess_exec(*argv, stdout=asyncio.subprocess.PIPE,
                                                stderr=asyncio.subprocess.PIPE, cwd=cwd, creationflags=flags)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        return {"exit_code": None, "timed_out": True, "stdout": "", "stderr": f"Abbruch nach {timeout:.0f}s"}

    def dec(b: bytes) -> str:
        s = b.decode("utf-8", errors="replace")
        return s if len(s) <= OUT_LIMIT else s[:OUT_LIMIT // 2] + "\n…[gekürzt]…\n" + s[-OUT_LIMIT // 2:]
    return {"exit_code": proc.returncode, "timed_out": False, "stdout": dec(out), "stderr": dec(err)}


def _format(res: dict[str, Any], source: str) -> ToolResult:
    ok = res["exit_code"] == 0
    body = f"exit_code={res['exit_code']}\n--- stdout ---\n{res['stdout']}\n--- stderr ---\n{res['stderr']}"
    return ToolResult(ok, untrusted(source, body), error=None if ok else
                      f"Exit-Code {res['exit_code']}{' (Timeout)' if res['timed_out'] else ''}\n"
                      + untrusted(source, body))


def register(reg: ToolRegistry) -> None:

    shell_name = "PowerShell" if IS_WIN else "bash"

    @reg.tool("run_shell", f"Führt einen {shell_name}-Befehl aus und liefert stdout, stderr und Exit-Code. "
              "Für Systemdiagnose, Installationen (winget), Einstellungen. Erfordert immer Bestätigung.",
              schema(["command"], command={"type": "string"},
                     cwd={"type": "string", "description": "Optional: Arbeitsordner"}),
              Level.CONFIRM, summary=lambda a: f"{shell_name}: {a.get('command')}", category="execute")
    async def run_shell(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        if IS_WIN:
            argv = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                    "-Command", "[Console]::OutputEncoding=[Text.Encoding]::UTF8; " + args["command"]]
        else:
            argv = ["bash", "-c", args["command"]]
        res = await run_process(argv, ctx.settings.shell_timeout_s, args.get("cwd"))
        return _format(res, "shell")

    @reg.tool("run_python", "Führt Python-Code in einem separaten Prozess aus (Berechnungen, Datenanalyse, "
              "Simulationen). Ergebnisse mit print() ausgeben. Erfordert Bestätigung.",
              schema(["code"], code={"type": "string"}),
              Level.CONFIRM, summary=lambda a: "Python ausführen:\n" + a.get("code", "")[:600], category="execute")
    async def run_python(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        work = ctx.settings.data_dir / "sandbox"
        work.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", suffix=".py", dir=work, delete=False, encoding="utf-8") as f:
            f.write(args["code"])
            script = Path(f.name)
        try:
            res = await run_process([sys.executable, "-I", str(script)], ctx.settings.shell_timeout_s, str(work))
        finally:
            script.unlink(missing_ok=True)
        return _format(res, "python")
