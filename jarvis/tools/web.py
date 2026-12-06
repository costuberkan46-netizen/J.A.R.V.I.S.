"""Webseiten abrufen. Inhalte gelten grundsätzlich als nicht vertrauenswürdig.

Eine Websuche folgt in Phase 7/16 (geplant: selbst gehostetes SearXNG, optional Brave Search API).
"""

from __future__ import annotations

import html
import ipaddress
import re
import socket
from typing import Any
from urllib.parse import urlparse

import httpx

from ..security import Level, untrusted
from .base import ToolContext, ToolRegistry, ToolResult, schema


def _is_private(url: str) -> bool:
    host = urlparse(url).hostname or ""
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return True
    return False


def _fetch_level(ctx: ToolContext, args: dict[str, Any]) -> Level:
    # Lokale Netzwerkadressen (Router, NAS, …) nur mit Bestätigung – Schutz vor Prompt-Injection.
    return Level.CONFIRM if _is_private(args["url"]) else Level.READ


def html_to_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|noscript|svg|head)[^>]*>.*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h[1-6]|tr)>", "\n", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    text = html.unescape(raw)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def register(reg: ToolRegistry) -> None:

    @reg.tool("fetch_url", "Ruft eine Webseite ab und liefert ihren Textinhalt (z.B. Dokumentation, Artikel).",
              schema(["url"], url={"type": "string"}, max_chars={"type": "integer"}),
              _fetch_level, summary=lambda a: f"Webseite abrufen: {a.get('url')}", category="web")
    async def fetch_url(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
        url = args["url"]
        if not url.lower().startswith(("http://", "https://")):
            url = "https://" + url
        async with httpx.AsyncClient(follow_redirects=True, timeout=20,
                                     headers={"User-Agent": "Mozilla/5.0 (JARVIS local assistant)"}) as c:
            r = await c.get(url)
        ctype = r.headers.get("content-type", "")
        if "html" in ctype:
            text = html_to_text(r.text)
        elif ctype.startswith("text/") or "json" in ctype:
            text = r.text
        else:
            return ToolResult(False, error=f"Inhaltstyp {ctype} wird noch nicht ausgewertet (PDF folgt später)")
        limit = min(int(args.get("max_chars", 15000)), 60000)
        return ToolResult(r.status_code < 400, untrusted(f"web:{r.url}", text[:limit]),
                          error=None if r.status_code < 400 else f"HTTP {r.status_code}",
                          meta={"status": r.status_code, "chars": len(text)})
