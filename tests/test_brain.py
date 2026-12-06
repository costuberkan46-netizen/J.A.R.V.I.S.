import asyncio

from jarvis.core import Jarvis
from jarvis.core.brain import ThinkFilter

from .conftest import ScriptedProvider, call


def collect(jarvis, text, **kw):
    async def go():
        return [ev async for ev in jarvis.ask(text, **kw)]
    return asyncio.run(go())


async def yes(req):
    return True


async def no(req):
    return False


def test_plain_answer_streams_and_persists(settings):
    p = ScriptedProvider(["Alle Systeme laufen, Sir."])
    j = Jarvis(settings, providers={"ollama": p})
    evs = collect(j, "Hallo Jarvis")
    text = "".join(e.data["delta"] for e in evs if e.type == "text")
    assert text == "Alle Systeme laufen, Sir."
    done = evs[-1]
    assert done.type == "done" and done.data["metrics"]["model"] == "ollama:fast-model"
    hist = j.memory.recent_messages(done.data["conversation_id"])
    assert [h["role"] for h in hist] == ["user", "assistant"]
    # Systemprompt enthält Persönlichkeit und echten Zustand
    system = p.calls[0][1][0]
    assert system.role == "system" and "J.A.R.V.I.S." in system.content and "fast-model" in system.content


def test_tool_loop_executes_and_feeds_results_back(settings, workdir):
    target = workdir / "plan.txt"
    p = ScriptedProvider([[call("write_file", path=str(target), content="Phase 1")], "Erledigt, Sir."])
    j = Jarvis(settings, providers={"ollama": p})
    evs = collect(j, "Leg eine Datei plan.txt mit 'Phase 1' an")
    assert target.read_text() == "Phase 1"
    ends = [e for e in evs if e.type == "tool_end"]
    assert ends and ends[0].data["ok"]
    # Zweiter Modellaufruf hat das Tool-Ergebnis gesehen
    second = p.calls[1][1]
    assert second[-1].role == "tool" and second[-1].content.startswith("OK")


def test_denied_action_is_reported_to_model(settings):
    p = ScriptedProvider([[call("run_shell", command="echo hi")], "Verstanden, nicht ausgeführt."])
    j = Jarvis(settings, providers={"ollama": p})
    evs = collect(j, "Führ echo hi aus", confirmer=no)
    end = next(e for e in evs if e.type == "tool_end")
    assert not end.data["ok"] and end.data["denied"]
    assert "vom Nutzer abgelehnt" in p.calls[1][1][-1].content


def test_conversation_context_is_kept(settings):
    p = ScriptedProvider(["Erste Antwort.", "Zweite Antwort."])
    j = Jarvis(settings, providers={"ollama": p})
    cid = collect(j, "Merk dir die Zahl 7")[-1].data["conversation_id"]
    collect(j, "Welche Zahl war das?", conversation_id=cid)
    msgs = p.calls[1][1]
    contents = [m.content for m in msgs]
    assert "Merk dir die Zahl 7" in contents and "Erste Antwort." in contents


def test_memories_are_injected(settings):
    p = ScriptedProvider(["Ok."])
    j = Jarvis(settings, providers={"ollama": p})
    asyncio.run(j.memory.add("Der Nutzer besitzt eine Radeon RX 9060 XT Grafikkarte", "hardware"))
    collect(j, "Welche Grafikkarte habe ich? Radeon")
    assert "RX 9060 XT" in p.calls[0][1][0].content


def test_fallback_to_other_provider_on_failure(settings):
    broken = ScriptedProvider([])
    broken.fail = True
    settings.model_fast = "local:x"
    settings.model_smart = "ollama:smart-model"
    good = ScriptedProvider(["Ausweichmodell antwortet."])
    j = Jarvis(settings, providers={"local": broken, "ollama": good})
    evs = collect(j, "Hallo")
    assert evs[-1].data["text"] == "Ausweichmodell antwortet."


def test_no_model_gives_honest_error(settings):
    p = ScriptedProvider([])
    p.fail = True
    j = Jarvis(settings, providers={"ollama": p})
    evs = collect(j, "Hallo")
    assert any(e.type == "error" and e.data["code"] == "no_model" for e in evs)


def test_cloud_requires_consent(settings):
    settings.model_cloud = "anthropic:claude-sonnet-5-5"
    local = ScriptedProvider(["Lokal beantwortet."])
    cloud = ScriptedProvider(["Cloud beantwortet."], name="anthropic", models=[], cloud=True)
    j = Jarvis(settings, providers={"ollama": local, "anthropic": cloud})
    evs = collect(j, "Frag Claude, wie ein Stirlingmotor funktioniert", confirmer=no)
    assert evs[-1].data["text"] == "Lokal beantwortet." and not cloud.calls
    evs = collect(j, "Frag Claude, wie ein Stirlingmotor funktioniert", confirmer=yes)
    assert evs[-1].data["text"] == "Cloud beantwortet."


def test_step_limit_forces_summary(settings):
    settings.max_agent_steps = 2
    p = ScriptedProvider([[call("get_datetime")], [call("get_datetime")], "Zusammenfassung."])
    j = Jarvis(settings, providers={"ollama": p})
    evs = collect(j, "Endlosschleife")
    assert evs[-1].data["text"] == "Zusammenfassung."
    assert p.calls[-1][2] is None  # letzter Aufruf ohne Werkzeuge


def test_think_filter():
    f = ThinkFilter()
    out = "".join(f.feed(x) for x in ["Hallo <thi", "nk>geheim</th", "ink> Welt", "<", "b>"]) + f.flush()
    assert out == "Hallo Welt<b>"
