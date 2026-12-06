"""Versions- und Build-Information, damit erkennbar ist, welche Installation gerade läuft."""

from __future__ import annotations

from pathlib import Path

from . import __version__
from .config import PROJECT_ROOT


def git_commit(root: Path = PROJECT_ROOT) -> str | None:
    """Kurzer Commit-Hash aus .git, ohne dass Git installiert sein muss."""
    git = root / ".git"
    try:
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        if not head.startswith("ref:"):
            return head[:7]
        ref = head[4:].strip()
        ref_file = git / ref
        if ref_file.is_file():
            return ref_file.read_text(encoding="utf-8").strip()[:7]
        packed = git / "packed-refs"
        if packed.is_file():
            for line in packed.read_text(encoding="utf-8").splitlines():
                if line.endswith(" " + ref):
                    return line.split()[0][:7]
    except OSError:
        pass
    return None


def build_info() -> dict[str, str | None]:
    return {"version": __version__, "commit": git_commit(), "folder": PROJECT_ROOT.name,
            "path": str(PROJECT_ROOT)}


def build_label() -> str:
    b = build_info()
    return f"v{b['version']}" + (f"+{b['commit']}" if b["commit"] else "") + f" · {b['folder']}"
