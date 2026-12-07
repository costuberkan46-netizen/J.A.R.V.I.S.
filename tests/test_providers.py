"""Protokolltests der Modellanbieter gegen aufgezeichnete Antwortformate (httpx.MockTransport)."""

import asyncio
import json

import httpx

from jarvis.llm.anthropic import AnthropicProvider
from jarvis.llm.base import Message, ToolCall, ToolSpec
from jarvis.llm.ollama import OllamaProvider
from jarvis.llm.openai_compat import OpenAICompatProvider

TOOLS = [ToolSpec("get_datetime", "Zeit", {"type": "object", "properties": {}, "required": []})]


def drain(gen):
    async def go():
        return [e async for e in gen]
    return asyncio.run(go())


def test_ollama_stream_with_tool_call():
    seen = {}

    def handler(req: httpx.Request):
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:8b"}]})
        seen["body"] = json.loads(req.content)
        lines = [
            {"message": {"role": "assistant", "content": "Einen "}, "done": False},
            {"message": {"role": "assistant", "content": "Moment."}, "done": False},
            {"message": {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "get_datetime", "arguments": {}}}]}, "done": False},
            {"message": {"role": "assistant", "content": ""}, "done": True, "eval_count": 5,
             "prompt_eval_count": 10, "total_duration": 1_000_000},
        ]
        return httpx.Response(200, text="\n".join(json.dumps(l) for l in lines))

    p = OllamaProvider(transport=httpx.MockTransport(handler))
    msgs = [Message("system", "s"), Message("user", "u"),
            Message("assistant", "", tool_calls=[ToolCall("get_datetime", {}, "c1")]),
            Message("tool", "OK", tool_call_id="c1", name="get_datetime")]
    evs = drain(p.chat("qwen3:8b", msgs, TOOLS))
    assert "".join(e.text for e in evs if e.kind == "text") == "Einen Moment."
    tc = next(e for e in evs if e.kind == "tool_calls").tool_calls[0]
    assert tc.name == "get_datetime"
    assert seen["body"]["tools"][0]["function"]["name"] == "get_datetime"
    assert seen["body"]["messages"][3] == {"role": "tool", "content": "OK", "tool_name": "get_datetime"}
    assert asyncio.run(p.has_model("qwen3:8b"))
    assert asyncio.run(p.has_model("qwen3"))


def test_anthropic_sse_parsing():
    seen = {}

    def handler(req: httpx.Request):
        seen["body"] = json.loads(req.content)
        seen["headers"] = req.headers
        events = [
            {"type": "message_start", "message": {"usage": {"input_tokens": 12}}},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Sehr wohl."}},
            {"type": "content_block_stop", "index": 0},
            {"type": "content_block_start", "index": 1,
             "content_block": {"type": "tool_use", "id": "toolu_1", "name": "get_datetime", "input": {}}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": "{\"a\":"}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": " 1}"}},
            {"type": "content_block_stop", "index": 1},
            {"type": "message_delta", "usage": {"output_tokens": 7}},
            {"type": "message_stop"},
        ]
        body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
        return httpx.Response(200, text=body)

    p = AnthropicProvider("test-key", transport=httpx.MockTransport(handler))
    msgs = [Message("system", "Persona"), Message("user", "Hi"),
            Message("assistant", "", tool_calls=[ToolCall("get_datetime", {}, "t0")]),
            Message("tool", "OK1", tool_call_id="t0"), Message("tool", "OK2", tool_call_id="t0b")]
    evs = drain(p.chat("claude-sonnet-5-5", msgs, TOOLS))
    assert evs[0].text == "Sehr wohl."
    tc = next(e for e in evs if e.kind == "tool_calls").tool_calls[0]
    assert tc.id == "toolu_1" and tc.arguments == {"a": 1}
    b = seen["body"]
    assert b["system"] == "Persona" and b["tools"][0]["input_schema"]["type"] == "object"
    assert len(b["messages"]) == 3 and len(b["messages"][2]["content"]) == 2  # Tool-Ergebnisse gebündelt
    assert seen["headers"]["x-api-key"] == "test-key"


def test_openai_compat_tool_call_deltas():
    def handler(req: httpx.Request):
        chunks = [
            {"choices": [{"delta": {"content": "Okay"}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c9", "function": {"name": "get_", "arguments": "{\"x\""}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": "datetime", "arguments": ": 2}"}}]}}]},
        ]
        body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
        return httpx.Response(200, text=body)

    p = OpenAICompatProvider("http://x/v1", transport=httpx.MockTransport(handler))
    evs = drain(p.chat("m", [Message("user", "hi")], TOOLS))
    tc = next(e for e in evs if e.kind == "tool_calls").tool_calls[0]
    assert (tc.id, tc.name, tc.arguments) == ("c9", "get_datetime", {"x": 2})


def test_ollama_sends_num_ctx_and_preloads():
    seen = []

    def handler(req: httpx.Request):
        if req.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "qwen3:8b"}]})
        body = json.loads(req.content)
        seen.append((req.url.path, body))
        if req.url.path == "/api/generate":
            return httpx.Response(200, json={"model": "qwen3:8b", "done": True})
        return httpx.Response(200, content=json.dumps({"message": {"content": "Ja."}, "done": True}) + "\n")

    p = OllamaProvider(transport=httpx.MockTransport(handler), num_ctx=8192)
    assert asyncio.run(p.load("qwen3:8b")) >= 0
    drain(p.chat("qwen3:8b", [Message("user", "u")]))
    gen, chat = seen
    # Vorladen ohne Prompt, mit derselben Kontextlänge wie die Anfragen (sonst lädt Ollama neu)
    assert gen[0] == "/api/generate" and "prompt" not in gen[1] and gen[1]["options"]["num_ctx"] == 8192
    assert chat[1]["options"] == {"num_ctx": 8192, "temperature": 0.6}


def test_ollama_model_list_survives_busy_server():
    calls = {"n": 0}

    def handler(req: httpx.Request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(200, json={"models": [{"name": "qwen3:8b"}]})
        return httpx.Response(500, json={"error": "busy"})  # Ollama lädt gerade ein Modell

    p = OllamaProvider(transport=httpx.MockTransport(handler))
    assert asyncio.run(p.list_models()) == ["qwen3:8b"]
    assert asyncio.run(p.has_model("qwen3:8b"))  # zuletzt bekannte Liste statt „nicht verfügbar“

    fresh = OllamaProvider(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    assert not asyncio.run(fresh.has_model("qwen3:8b"))  # ohne frühere Liste: ehrlich nicht verfügbar


def test_ensure_running_starts_ollama_and_confirms(monkeypatch):
    from jarvis.llm import ollama as mod
    state = {"up": False, "cmd": None}

    def handler(req: httpx.Request):
        if not state["up"]:
            raise httpx.ConnectError("refused")
        return httpx.Response(200, json={"models": []})

    def fake_popen(cmd, **kw):
        state["cmd"] = cmd
        state["up"] = True

    monkeypatch.setattr(mod, "find_ollama", lambda: ["ollama", "serve"])
    monkeypatch.setattr(mod.subprocess, "Popen", fake_popen)
    p = OllamaProvider(transport=httpx.MockTransport(handler))
    assert asyncio.run(mod.ensure_running(p, autostart=False)).startswith("Ollama läuft nicht")
    assert state["cmd"] is None
    assert asyncio.run(mod.ensure_running(p, autostart=True)) == "started"
    assert state["cmd"] == ["ollama", "serve"]
    assert asyncio.run(mod.ensure_running(p)) == "running"
