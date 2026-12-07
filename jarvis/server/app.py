"""Lokaler J.A.R.V.I.S.-Server: REST + WebSocket.

Standardmäßig nur an 127.0.0.1 gebunden. Jeder Zugriff (außer /health) erfordert das
API-Token aus data/api_token (bzw. JARVIS_API_TOKEN): als Header
`Authorization: Bearer <token>` oder bei WebSocket/Browser als `?token=<token>`.
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel

from ..core import Jarvis
from ..security import ActionRequest
from ..tools.system import snapshot
from ..version import build_info

STATIC = Path(__file__).parent / "static"


class MemoryIn(BaseModel):
    content: str
    kind: str = "fact"
    importance: int = 3


class MemoryPatch(BaseModel):
    content: str | None = None
    kind: str | None = None
    importance: int | None = None


class Hub:
    """Verteilt Ereignisse des Sprachmodus an alle offenen HUD-Fenster und sammelt Bestätigungen ein."""

    def __init__(self) -> None:
        self.clients: set[Any] = set()
        self.pending: dict[str, asyncio.Future[bool]] = {}

    async def broadcast(self, ev: dict[str, Any]) -> None:
        for send in list(self.clients):
            try:
                await send(ev)
            except Exception:
                self.clients.discard(send)

    async def confirm(self, req: ActionRequest) -> bool:
        if not self.clients:
            return False  # niemand kann bestätigen → abgelehnt (Guard protokolliert)
        fut: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self.pending[req.id] = fut
        await self.broadcast({"type": "confirm_request", "id": req.id, "tool": req.tool, "level": int(req.level),
                              "summary": req.summary, "arguments": req.arguments, "source": "voice"})
        try:
            return await fut
        finally:
            self.pending.pop(req.id, None)

    def resolve(self, rid: str, approve: bool) -> bool:
        fut = self.pending.get(rid)
        if fut and not fut.done():
            fut.set_result(approve)
            return True
        return False


def create_app(jarvis: Jarvis | None = None, voice: bool = False, voice_components: Any = None) -> FastAPI:
    """voice=True startet den Sprachmodus im Serverprozess (Mikrofon dieses PCs)."""
    state: dict[str, Any] = {"jarvis": jarvis, "voice": None, "voice_error": None, "voice_task": None}
    hub = Hub()

    async def start_voice() -> None:
        from ..voice.models import missing_packages, status
        from ..voice.service import VoiceService, build_components

        j = state["jarvis"]
        try:
            comps = voice_components
            if comps is None:
                if missing_packages():
                    raise RuntimeError("Sprachpakete fehlen: " + ", ".join(missing_packages()))
                absent = [m.name for m in status(j.settings) if not m.present]
                if absent:
                    raise RuntimeError("Sprachmodelle fehlen (jarvis voice setup): " + ", ".join(absent))
                comps = await asyncio.to_thread(build_components, j.settings, lambda m: None)
            svc = VoiceService(j, comps, emit=hub.broadcast, confirmer=hub.confirm)
            state["voice"] = svc
            state["voice_task"] = asyncio.create_task(svc.run())
        except Exception as e:
            state["voice_error"] = str(e)
            await hub.broadcast({"type": "error", "source": "voice", "message": f"Sprachmodus nicht verfügbar: {e}"})

    def voice_status() -> dict[str, Any] | None:
        if state["voice"] is not None:
            return {"enabled": True, **state["voice"].status()}
        if voice:
            return {"enabled": False, "error": state["voice_error"] or "wird geladen …"}
        return None

    async def warm_model() -> None:
        # Modell vorab laden, damit die erste Frage nicht auf Ollama warten muss
        print("  Sprachmodell wird vorbereitet …", flush=True)
        res = await state["jarvis"].warmup()
        if res["ok"]:
            extra = [f"geladen in {res['load_s']:.1f} s" if res.get("load_s") else "",
                     "Ollama wurde gestartet" if res.get("started") else ""]
            extra = ", ".join(x for x in extra if x)
            print(f"  Sprachmodell {res['model']} bereit" + (f" ({extra})" if extra else ""), flush=True)
        else:
            print(f"  Sprachmodell nicht bereit: {res['message']}", flush=True)
            await hub.broadcast({"type": "notice", "message": "Sprachmodell nicht bereit: " + res["message"]})

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI):
        if state["jarvis"] is None:
            state["jarvis"] = Jarvis()
        warmer = asyncio.create_task(warm_model())
        loader = asyncio.create_task(start_voice()) if voice else None
        yield
        for task in (warmer, loader):
            if task and not task.done():
                task.cancel()
        if state["voice"] is not None:
            state["voice"].stop()
            with contextlib.suppress(Exception):
                await asyncio.wait_for(state["voice_task"], 5)
        await state["jarvis"].aclose()

    app = FastAPI(title="J.A.R.V.I.S.", version="0.1.0", lifespan=lifespan, docs_url=None, redoc_url=None)

    def J() -> Jarvis:
        return state["jarvis"]

    def token_ok(given: str | None) -> bool:
        return bool(given) and hmac.compare_digest(given, J().settings.api_token)

    def auth(request: Request) -> None:
        h = request.headers.get("authorization", "")
        given = h[7:] if h.lower().startswith("bearer ") else request.query_params.get("token")
        if not token_ok(given):
            raise HTTPException(401, "Ungültiges oder fehlendes Token")

    # ------------------------------------------------------------------ öffentlich
    @app.get("/health")
    async def health_basic() -> dict[str, Any]:
        return {"status": "ok"}

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    # ------------------------------------------------------------------ geschützt
    @app.get("/api/health", dependencies=[Depends(auth)])
    async def health() -> dict[str, Any]:
        return {**await J().health(), "build": build_info(), "voice": voice_status()}

    @app.get("/api/voice", dependencies=[Depends(auth)])
    async def voice_info() -> dict[str, Any]:
        return voice_status() or {"enabled": False, "error": "Server ohne --voice gestartet"}

    @app.post("/api/voice/mic", dependencies=[Depends(auth)])
    async def voice_mic(on: bool) -> dict[str, Any]:
        set_mic(on, "API")
        return {"muted": J().settings.mic_off_path.exists()}

    def set_mic(on: bool, via: str) -> None:
        if state["voice"] is not None:
            state["voice"].set_muted(not on, via=via)
        else:  # Datei wirkt auch auf einen Sprachmodus in einem anderen Fenster
            p = J().settings.mic_off_path
            if on:
                p.unlink(missing_ok=True)
            else:
                p.write_text(f"{via}\n", encoding="utf-8")
            J().audit.write("mic_on" if on else "mic_off", via=via)

    @app.get("/api/system", dependencies=[Depends(auth)])
    async def system() -> dict[str, Any]:
        return await asyncio.to_thread(snapshot)

    @app.get("/api/memories", dependencies=[Depends(auth)])
    async def memories(q: str | None = None, kind: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        if q:
            return [m.to_dict() for m in await J().memory.search(q, k=limit, min_score=0.25, kind=kind)]
        return [m.to_dict() for m in J().memory.list(kind, limit)]

    @app.post("/api/memories", dependencies=[Depends(auth)])
    async def add_memory(m: MemoryIn) -> dict[str, Any]:
        mid, new = await J().memory.add(m.content, m.kind, m.importance, source="api")
        return {"id": mid, "created": new}

    @app.patch("/api/memories/{mid}", dependencies=[Depends(auth)])
    async def patch_memory(mid: int, m: MemoryPatch) -> dict[str, Any]:
        if not await J().memory.update(mid, m.content, m.kind, m.importance):
            raise HTTPException(404, "Erinnerung nicht gefunden")
        return {"id": mid, "updated": True}

    @app.delete("/api/memories/{mid}", dependencies=[Depends(auth)])
    async def delete_memory(mid: int) -> dict[str, Any]:
        if not J().memory.delete(mid):
            raise HTTPException(404, "Erinnerung nicht gefunden")
        J().audit.write("memory_deleted", id=mid, via="api")
        return {"id": mid, "deleted": True}

    @app.get("/api/memories/export", dependencies=[Depends(auth)])
    async def export_memories() -> JSONResponse:
        return JSONResponse(J().memory.export(),
                            headers={"Content-Disposition": "attachment; filename=jarvis-memory.json"})

    @app.get("/api/conversations", dependencies=[Depends(auth)])
    async def conversations(limit: int = 20) -> list[dict[str, Any]]:
        return J().memory.list_conversations(limit)

    @app.get("/api/conversations/{cid}", dependencies=[Depends(auth)])
    async def conversation(cid: int, limit: int = 200) -> list[dict[str, Any]]:
        return J().memory.recent_messages(cid, limit)

    @app.get("/api/audit", dependencies=[Depends(auth)])
    async def audit(n: int = 50) -> list[dict[str, Any]]:
        return J().audit.tail(n)

    @app.get("/api/tools", dependencies=[Depends(auth)])
    async def tools() -> list[dict[str, Any]]:
        return [{"name": t.name, "description": t.description, "category": t.category,
                 "level": int(t.level) if not callable(t.level) else "dynamisch"} for t in J().registry.all()]

    @app.post("/api/killswitch", dependencies=[Depends(auth)])
    async def killswitch(engage: bool = True) -> dict[str, Any]:
        if engage:
            J().guard.engage_killswitch("API")
        else:
            J().guard.release_killswitch()
        return {"killswitch": J().guard.killswitch}

    # ------------------------------------------------------------------ WebSocket
    @app.websocket("/ws")
    async def ws(socket: WebSocket) -> None:
        if not token_ok(socket.query_params.get("token")):
            await socket.close(code=4401)
            return
        await socket.accept()
        jarvis = J()
        pending: dict[str, asyncio.Future[bool]] = {}
        send_lock = asyncio.Lock()
        current: asyncio.Task | None = None
        conversation_id: int | None = None

        async def send(obj: dict[str, Any]) -> None:
            async with send_lock:
                await socket.send_json(obj)

        async def confirmer(req: ActionRequest) -> bool:
            fut: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
            pending[req.id] = fut
            await send({"type": "confirm_request", "id": req.id, "tool": req.tool, "level": int(req.level),
                        "summary": req.summary, "arguments": req.arguments})
            try:
                return await fut
            finally:
                pending.pop(req.id, None)

        async def run(text: str, tier: str | None) -> None:
            nonlocal conversation_id
            try:
                async for ev in jarvis.ask(text, conversation_id, confirmer, force_tier=tier):
                    if ev.type == "done":
                        conversation_id = ev.data["conversation_id"]
                    await send(ev.to_dict())
            except asyncio.CancelledError:
                await send({"type": "state", "state": "standby"})
                await send({"type": "notice", "message": "Abgebrochen."})
                raise
            except Exception as e:  # pragma: no cover - Schutz gegen Abstürze der Sitzung
                await send({"type": "error", "message": f"Interner Fehler: {type(e).__name__}: {e}"})

        await send({"type": "hello", "killswitch": jarvis.guard.killswitch, "build": build_info(),
                    "voice": voice_status(), "mic_off": jarvis.settings.mic_off_path.exists()})
        hub.clients.add(send)
        try:
            while True:
                msg = await socket.receive_json()
                kind = msg.get("type")
                if kind == "message" and msg.get("text", "").strip():
                    if current and not current.done():
                        current.cancel()  # neue Eingabe unterbricht laufende Antwort
                    current = asyncio.create_task(run(msg["text"].strip(), msg.get("tier")))
                elif kind == "confirm":
                    fut = pending.get(msg.get("id", ""))
                    if fut and not fut.done():
                        fut.set_result(bool(msg.get("approve")))
                    else:
                        hub.resolve(msg.get("id", ""), bool(msg.get("approve")))
                elif kind == "stop":
                    if current and not current.done():
                        current.cancel()
                    if state["voice"] is not None:
                        await state["voice"].interrupt()
                elif kind == "mic":
                    set_mic(bool(msg.get("on")), "HUD")
                    # Schalterstellung melden; ob das Mikrofon wirklich offen ist, meldet der Sprachmodus selbst.
                    await hub.broadcast({"type": "voice_mic_switch", "muted": jarvis.settings.mic_off_path.exists()})
                elif kind == "new_conversation":
                    conversation_id = None
                    await send({"type": "notice", "message": "Neues Gespräch."})
                elif kind == "killswitch":
                    if msg.get("engage", True):
                        jarvis.guard.engage_killswitch("HUD")
                        if current and not current.done():
                            current.cancel()
                        if state["voice"] is not None:
                            await state["voice"].interrupt()
                    else:
                        jarvis.guard.release_killswitch()
                    await send({"type": "killswitch", "engaged": jarvis.guard.killswitch})
                elif kind == "ping":
                    await send({"type": "pong"})
        except WebSocketDisconnect:
            pass
        finally:
            hub.clients.discard(send)
            if current and not current.done():
                current.cancel()
            for fut in pending.values():
                if not fut.done():
                    fut.set_result(False)

    return app
