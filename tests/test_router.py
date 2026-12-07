import asyncio

from jarvis.core.router import ModelRouter, classify

from .conftest import ScriptedProvider


def test_simple_requests_go_fast():
    for t in ["Jarvis, wie sieht mein System aus?", "Guten Morgen", "Öffne Notepad", "Wie spät ist es?"]:
        assert classify(t)[0] == "fast", t


def test_technical_requests_go_smart_or_higher():
    assert classify("Erklär mir, wie ein Turbolader funktioniert")[0] in {"smart", "cloud"}
    assert classify("Warum ist der Himmel blau?")[0] == "smart"


def test_hard_requests_go_cloud():
    t = ("Analysiere diesen Traceback gründlich und implementiere eine Lösung in Python:\n```\n"
         "Traceback (most recent call last): ...\n```")
    assert classify(t)[0] == "cloud"
    assert classify("Frag Claude, was er davon hält")[0] == "cloud"


def test_router_falls_back_when_cloud_missing(settings):
    p = ScriptedProvider([])
    r = ModelRouter(settings, {"ollama": p})
    d = asyncio.run(r.route("Frag Claude nach dem Wetter"))
    assert d.candidates and d.candidates[0].ref == "ollama:smart-model"
    assert any("kein Cloud-Modell" in x for x in d.reasons)


def test_router_skips_unavailable_models(settings):
    p = ScriptedProvider([], models=["smart-model"])
    r = ModelRouter(settings, {"ollama": p})
    d = asyncio.run(r.route("Hallo"))
    assert [c.ref for c in d.candidates] == ["ollama:smart-model"]


def test_cloud_never_policy_excludes_cloud(settings):
    settings.model_cloud = "anthropic:claude-sonnet-5-5"
    settings.cloud_policy = "never"
    r = ModelRouter(settings, {"ollama": ScriptedProvider([]), "anthropic": ScriptedProvider([], cloud=True, models=[])})
    d = asyncio.run(r.route("Frag Claude"))
    assert all(not c.is_cloud for c in d.candidates)


def test_unavailable_model_is_rechecked_soon(settings, monkeypatch):
    # Startet Ollama gerade, darf „nicht verfügbar“ nicht 30 s lang hängen bleiben
    import jarvis.core.router as rmod
    now = {"t": 1000.0}
    monkeypatch.setattr(rmod.time, "monotonic", lambda: now["t"])
    p = ScriptedProvider([], models=[])
    r = ModelRouter(settings, {"ollama": p})
    c = r.candidate("fast")
    p.fail = True
    assert not asyncio.run(r.is_available(c))
    p.fail, p.models = False, ["fast-model"]
    now["t"] += 1
    assert not asyncio.run(r.is_available(c))  # kurz gemerkt
    now["t"] += 3
    assert asyncio.run(r.is_available(c))      # danach neu geprüft
    p.models = []
    now["t"] += 10
    assert asyncio.run(r.is_available(c))      # „verfügbar“ gilt länger


def test_warmup_without_ollama_provider(settings):
    from jarvis.core import Jarvis
    j = Jarvis(settings, providers={"ollama": ScriptedProvider([])})
    res = asyncio.run(j.warmup())
    assert res["ok"] and res["model"] == "ollama:fast-model" and res["load_s"] is None
