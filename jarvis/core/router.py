"""Model-Routing: wählt pro Anfrage das passende Modell und eine Ausweichkette.

Stufen:
  fast  – kleines lokales Modell, niedrige Latenz (Smalltalk, einfache Befehle, Systemabfragen)
  smart – größeres lokales Modell (Erklärungen, mehrstufige Aufgaben, Code mittlerer Größe)
  cloud – optionales Cloud-Modell (schwierige Programmierung, Wissenschaft, lange Analysen)

Die Einstufung ist eine transparente Heuristik (Schlüsselwörter, Länge, Codeanteil,
Mehrschrittigkeit). Sie ist bewusst billig, weil sie vor jeder Anfrage läuft und keine
zusätzliche Modelllatenz erzeugen soll. Jede Entscheidung trägt eine Begründung.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

from ..config import Settings
from ..llm import LLMProvider, split_model_ref

COMPLEX_PATTERNS = [
    r"\b(programmier|implementier|refactor|debug|algorithm|architektur|datenstruktur|kompilier)\w*",
    r"\b(beweis|herleit|deriv|prove|integral|differential|gleichung|matrix|eigenwert|fourier|laplace)\w*",
    r"\b(physik|quanten|relativit|thermodynam|astrophys|orbit|schwarzschild|navier|strömung)\w*",
    r"\b(analysier|vergleich|bewert|optimier|entwirf|konzipier|design|simulier|berechne)\w*",
    r"\b(code|funktion|klasse|python|rust|typescript|javascript|c\+\+|sql|regex|api)\b",
    r"\b(turbolader|motor|getriebe|schaltung|transistor|elektrotechnik|mechanik|statik)\w*",
]
# Erklärfragen profitieren deutlich vom größeren Modell.
EXPLAIN_PATTERNS = [r"\b(warum|wieso|weshalb|why|explain|erklär|wie funktioniert)\w*"]
HARD_PATTERNS = [
    r"\b(gründlich|ausführlich|tiefgehend|im detail|schritt für schritt|step by step|komplex|schwierig)\b",
    r"```", r"\btraceback\b", r"\bexception\b", r"\bstack ?trace\b",
]
MULTISTEP_PATTERNS = [r"\b(und dann|danach|anschließend|außerdem|zuerst|then|after that)\b"]
FORCE_CLOUD = re.compile(r"\b(frag|nutze|benutze|verwende|use|ask)\s+(claude|gpt|openai|die cloud|cloud)\b", re.I)
FORCE_FAST = re.compile(r"\b(kurz|schnell|quick)\b", re.I)

TIERS = ("fast", "smart", "cloud")


@dataclass
class RouteCandidate:
    tier: str
    ref: str
    provider: LLMProvider
    model: str

    @property
    def is_cloud(self) -> bool:
        return self.provider.is_cloud


@dataclass
class RouteDecision:
    tier: str
    score: int
    reasons: list[str]
    candidates: list[RouteCandidate] = field(default_factory=list)


def classify(text: str) -> tuple[str, int, list[str]]:
    t = text.lower()
    score, reasons = 0, []
    if FORCE_CLOUD.search(text):
        return "cloud", 99, ["ausdrücklich Cloud-Modell verlangt"]
    complex_hits = sum(1 for p in COMPLEX_PATTERNS if re.search(p, t))
    if complex_hits:
        score += 2 * complex_hits
        reasons.append(f"{complex_hits} Fachthemen-Signal(e)")
    if any(re.search(p, t) for p in EXPLAIN_PATTERNS):
        score += 3
        reasons.append("Erklärung gewünscht")
    hard_hits = sum(1 for p in HARD_PATTERNS if re.search(p, t))
    if hard_hits:
        score += 3 * hard_hits
        reasons.append("Code/Fehlerlog oder Wunsch nach Gründlichkeit")
    if any(re.search(p, t) for p in MULTISTEP_PATTERNS):
        score += 2
        reasons.append("mehrstufiger Auftrag")
    n = len(text)
    if n > 1500:
        score += 5
        reasons.append("sehr lange Eingabe")
    elif n > 400:
        score += 2
        reasons.append("längere Eingabe")
    if FORCE_FAST.search(text) and score < 8:
        score = min(score, 1)
        reasons.append("kurze Antwort gewünscht")
    tier = "cloud" if score >= 9 else "smart" if score >= 3 else "fast"
    return tier, score, reasons or ["einfache Anfrage"]


class ModelRouter:
    def __init__(self, settings: Settings, providers: dict[str, LLMProvider], availability_ttl: float = 30.0):
        self.settings = settings
        self.providers = providers
        self.ttl = availability_ttl
        self._avail: dict[str, tuple[float, bool]] = {}

    def tier_ref(self, tier: str) -> str:
        return {"fast": self.settings.model_fast, "smart": self.settings.model_smart,
                "cloud": self.settings.model_cloud}.get(tier, "")

    def _candidate(self, tier: str) -> RouteCandidate | None:
        ref = self.tier_ref(tier)
        if not ref:
            return None
        try:
            pname, model = split_model_ref(ref)
        except ValueError:
            return None
        provider = self.providers.get(pname)
        if provider is None:
            return None
        if provider.is_cloud and self.settings.cloud_policy == "never":
            return None
        return RouteCandidate(tier, ref, provider, model)

    async def is_available(self, c: RouteCandidate) -> bool:
        now = time.monotonic()
        cached = self._avail.get(c.ref)
        # „nicht verfügbar“ nur kurz merken: startet Ollama gerade, soll die nächste Frage es wieder versuchen
        if cached and now - cached[0] < (self.ttl if cached[1] else min(self.ttl, 3.0)):
            return cached[1]
        ok = await c.provider.has_model(c.model)
        self._avail[c.ref] = (now, ok)
        return ok

    def candidate(self, tier: str) -> RouteCandidate | None:
        return self._candidate(tier)

    def reset(self) -> None:
        """Verfügbarkeit neu prüfen (z. B. nachdem Ollama gestartet wurde)."""
        self._avail.clear()

    def mark_failed(self, c: RouteCandidate) -> None:
        self._avail[c.ref] = (time.monotonic(), False)

    async def route(self, text: str, force_tier: str | None = None) -> RouteDecision:
        if force_tier in TIERS:
            tier, score, reasons = force_tier, 0, [f"Stufe '{force_tier}' manuell gewählt"]
        else:
            tier, score, reasons = classify(text)
        order = {"fast": ["fast", "smart", "cloud"], "smart": ["smart", "cloud", "fast"],
                 "cloud": ["cloud", "smart", "fast"]}[tier]
        cands: list[RouteCandidate] = []
        seen: set[str] = set()
        for t in order:
            c = self._candidate(t)
            if c is None or c.ref in seen:
                continue
            # Cloud nur dann als Ausweichziel für lokale Anfragen, wenn die Richtlinie es automatisch erlaubt.
            if c.is_cloud and tier != "cloud" and self.settings.cloud_policy != "auto":
                continue
            seen.add(c.ref)
            if await self.is_available(c):
                cands.append(c)
        if tier == "cloud" and (not cands or not cands[0].is_cloud):
            reasons.append("kein Cloud-Modell verfügbar/erlaubt – lokal beantwortet")
        return RouteDecision(cands[0].tier if cands else tier, score, reasons, cands)

    async def status(self) -> dict[str, dict[str, object]]:
        out = {}
        for t in TIERS:
            c = self._candidate(t)
            out[t] = {"model": self.tier_ref(t) or None, "available": bool(c and await self.is_available(c))}
        return out
