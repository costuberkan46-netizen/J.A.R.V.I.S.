import asyncio

from jarvis.memory import MemoryStore

from .conftest import fake_embedding


async def embedder(texts):
    return [fake_embedding(t) for t in texts]


def run(coro):
    return asyncio.run(coro)


def test_add_search_update_delete(tmp_path):
    m = MemoryStore(tmp_path / "m.db", embedder, "fake")
    mid, new = run(m.add("Der Nutzer besitzt eine AMD Radeon RX 9060 XT mit 16 GB VRAM", "hardware", 4))
    assert new
    run(m.add("Der Nutzer arbeitet an einem Projekt namens JARVIS", "project"))
    run(m.add("Der Nutzer trinkt morgens Kaffee", "preference"))

    hits = run(m.search("Welche Grafikkarte hat der Nutzer? Radeon VRAM", k=2))
    assert hits and hits[0].id == mid

    # Duplikat wird nicht doppelt angelegt
    mid2, new2 = run(m.add("der nutzer besitzt eine amd radeon rx 9060 xt mit 16 gb vram", "hardware"))
    assert mid2 == mid and not new2
    assert m.count() == 3

    assert run(m.update(mid, content="Der Nutzer besitzt eine AMD Radeon RX 9070 XT"))
    assert "9070" in m.get(mid).content
    assert m.delete(mid) and m.get(mid) is None
    m.close()


def test_fulltext_fallback_without_embeddings(tmp_path):
    async def broken(texts):
        raise RuntimeError("kein Embedding-Server")

    m = MemoryStore(tmp_path / "m.db", broken, "fake")
    run(m.add("Lieblingsprogrammiersprache ist Python", "preference"))
    run(m.add("Projekt Motorblock-Visualisierung mit Three.js", "project"))
    assert m.embeddings_ok is False
    hits = run(m.search("Welche Visualisierung mit three.js?"))
    assert hits and "Three.js" in hits[0].content
    m.close()


def test_conversation_history_and_export(tmp_path):
    m = MemoryStore(tmp_path / "m.db")
    cid = m.new_conversation("Test")
    m.add_message(cid, "user", "Hallo")
    m.add_message(cid, "assistant", "Guten Tag, Sir.")
    assert [r["role"] for r in m.recent_messages(cid)] == ["user", "assistant"]
    run(m.add("Testfakt"))
    data = m.export()
    assert data["memories"][0]["content"] == "Testfakt"
    assert data["conversations"][0]["messages"][1]["content"] == "Guten Tag, Sir."

    m2 = MemoryStore(tmp_path / "m2.db")
    assert run(m2.import_memories(data)) == 1
    m.close(); m2.close()


def test_persistence_across_instances(tmp_path):
    m = MemoryStore(tmp_path / "m.db", embedder, "fake")
    run(m.add("Persistente Erinnerung über Turbolader"))
    m.close()
    m = MemoryStore(tmp_path / "m.db", embedder, "fake")
    assert run(m.search("Turbolader"))[0].content.startswith("Persistente")
    m.close()
