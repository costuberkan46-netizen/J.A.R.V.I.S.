"""Messungen gegen die echten Modelle auf diesem Rechner.

    python scripts/bench.py            # Latenz je Stufe + Gedächtnis-Trefferquote
    python scripts/bench.py --runs 5

Ergebnisse landen in data/bench/<zeitstempel>.json, damit Optimierungen belegbar sind.
Gemessen wird:
  - ttft_ms   Zeit bis zum ersten sichtbaren Wort (wichtig für Sprache, Ziel < 800 ms bei 'fast')
  - total_ms  Gesamtdauer der Antwort
  - tool_ok   ob ein einfacher Tool-Auftrag mit echtem Tool-Aufruf beantwortet wurde
  - recall@1  Anteil der Gedächtnisfragen, bei denen die richtige Erinnerung an erster Stelle steht
  - rss_mb    Speicherbedarf des J.A.R.V.I.S.-Prozesses (ohne Ollama)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

import psutil

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from jarvis.config import load_settings  # noqa: E402
from jarvis.core import Jarvis  # noqa: E402
from jarvis.memory import MemoryStore  # noqa: E402

PROMPTS = {
    "fast": "Guten Morgen, Jarvis. Kurz: Wie geht's?",
    "smart": "Erklär mir in drei Sätzen, wie ein Turbolader funktioniert.",
}
TOOL_PROMPT = "Wie spät ist es gerade?"

MEMORY_SET = [
    ("Der Nutzer besitzt eine AMD Radeon RX 9060 XT mit 16 GB VRAM.", "Welche Grafikkarte habe ich?"),
    ("Der Nutzer arbeitet an einem Projekt namens J.A.R.V.I.S.", "Woran arbeite ich gerade?"),
    ("Der Nutzer bevorzugt kurze, präzise Antworten ohne Floskeln.", "Wie soll ich dir antworten?"),
    ("Der Nutzer interessiert sich für Astrophysik und schwarze Löcher.", "Was sind meine wissenschaftlichen Interessen?"),
    ("Das monatliche Projektbudget liegt bei etwa 100 Euro.", "Wie viel Geld habe ich für das Projekt?"),
    ("Der Nutzer hat einen Acer Aspire Lite 15 Laptop mit 16 GB RAM.", "Was für einen Laptop besitze ich?"),
]


async def bench_latency(j: Jarvis, runs: int) -> dict:
    out = {}
    for tier, prompt in PROMPTS.items():
        ttft, total = [], []
        for _ in range(runs):
            async for ev in j.ask(prompt, force_tier=tier):
                if ev.type == "done":
                    m = ev.data.get("metrics") or {}
                    if m.get("ttft_ms"):
                        ttft.append(m["ttft_ms"])
                    total.append(m.get("total_ms", 0))
        out[tier] = {"model": j.router.tier_ref(tier), "runs": runs,
                     "ttft_ms_median": statistics.median(ttft) if ttft else None,
                     "total_ms_median": statistics.median(total) if total else None}
        print(f"  {tier:<6} {out[tier]}")
    return out


async def bench_tool(j: Jarvis) -> dict:
    used = []
    async for ev in j.ask(TOOL_PROMPT, force_tier="fast"):
        if ev.type == "tool_end":
            used.append(ev.data["name"])
    res = {"tool_ok": "get_datetime" in used, "tools_used": used}
    print(f"  tool   {res}")
    return res


async def bench_memory(j: Jarvis) -> dict:
    with tempfile.TemporaryDirectory() as d:
        m = MemoryStore(Path(d) / "bench.db", j.memory.embedder, j.memory.embed_model)
        ids = [(await m.add(fact))[0] for fact, _ in MEMORY_SET]
        t0 = time.perf_counter()
        hits = 0
        for (fact, q), mid in zip(MEMORY_SET, ids):
            res = await m.search(q, k=1, min_score=0.0)
            hits += int(bool(res) and res[0].id == mid)
        ms = (time.perf_counter() - t0) * 1000 / len(MEMORY_SET)
        res = {"recall_at_1": hits / len(MEMORY_SET), "search_ms_avg": round(ms, 1),
               "semantic": bool(m.embeddings_ok)}
        m.close()
    print(f"  memory {res}")
    return res


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    args = ap.parse_args()
    s = load_settings()
    j = Jarvis(s)
    print("J.A.R.V.I.S. Benchmark")
    result = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "latency": await bench_latency(j, args.runs),
              "tool": await bench_tool(j), "memory": await bench_memory(j),
              "rss_mb": round(psutil.Process().memory_info().rss / 1024 ** 2, 1)}
    await j.aclose()
    out = s.data_dir / "bench" / f"{time.strftime('%Y%m%d_%H%M%S')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nGespeichert: {out}")


if __name__ == "__main__":
    asyncio.run(main())
