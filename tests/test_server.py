from fastapi.testclient import TestClient

from jarvis.core import Jarvis
from jarvis.server import create_app

from .conftest import ScriptedProvider, call


def make(settings, script):
    j = Jarvis(settings, providers={"ollama": ScriptedProvider(script)})
    return TestClient(create_app(j)), settings.api_token


def test_auth_required(settings):
    client, token = make(settings, [])
    with client:
        assert client.get("/health").status_code == 200
        assert client.get("/api/system").status_code == 401
        r = client.get("/api/system", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200 and "cpu" in r.json()


def test_memory_api(settings):
    client, token = make(settings, [])
    h = {"Authorization": f"Bearer {token}"}
    with client:
        mid = client.post("/api/memories", json={"content": "Testerinnerung", "kind": "fact"}, headers=h).json()["id"]
        assert client.get("/api/memories", headers=h).json()[0]["content"] == "Testerinnerung"
        assert client.patch(f"/api/memories/{mid}", json={"content": "Geändert"}, headers=h).status_code == 200
        assert client.get("/api/memories/export", headers=h).json()["memories"][0]["content"] == "Geändert"
        assert client.delete(f"/api/memories/{mid}", headers=h).status_code == 200


def test_websocket_chat_with_confirmation(settings):
    client, token = make(settings, [[call("run_shell", command="echo hud")], "Ausgeführt, Sir."])
    with client, client.websocket_connect(f"/ws?token={token}") as ws:
        assert ws.receive_json()["type"] == "hello"
        ws.send_json({"type": "message", "text": "Führe echo hud aus"})
        events = []
        while True:
            ev = ws.receive_json()
            events.append(ev)
            if ev["type"] == "confirm_request":
                ws.send_json({"type": "confirm", "id": ev["id"], "approve": True})
            if ev["type"] == "done":
                break
        end = next(e for e in events if e["type"] == "tool_end")
        assert end["ok"]
        assert events[-1]["text"] == "Ausgeführt, Sir."


def test_websocket_rejects_bad_token(settings):
    client, _ = make(settings, [])
    with client:
        try:
            with client.websocket_connect("/ws?token=falsch") as ws:
                ws.receive_json()
            assert False, "Verbindung hätte abgelehnt werden müssen"
        except Exception:
            pass
