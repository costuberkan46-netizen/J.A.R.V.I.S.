"""Dauerhaftes Gedächtnis auf Basis von SQLite.

- Gespräche und Nachrichten (Kurzzeit- und Gesprächsgedächtnis)
- Langzeit-Erinnerungen mit Kategorie, Wichtigkeit und Embedding
- Hybride Suche: semantisch (Cosinus über Embeddings, numpy) + Volltext (SQLite FTS5)

Eine separate Vektordatenbank ist bei der erwarteten Größe (einige tausend Einträge)
nicht nötig: numpy durchsucht 10.000 Vektoren in wenigen Millisekunden. Sollte das
Gedächtnis deutlich wachsen, kann `search` gegen sqlite-vec oder LanceDB getauscht werden.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

import numpy as np

Embedder = Callable[[list[str]], Awaitable[list[list[float]]]]

KINDS = ("fact", "preference", "project", "task", "decision", "problem", "routine", "hardware", "note")

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at REAL NOT NULL,
    title TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    meta TEXT DEFAULT '{}',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, id);
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'fact',
    content TEXT NOT NULL,
    importance INTEGER NOT NULL DEFAULT 3,
    source TEXT DEFAULT '',
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    last_used_at REAL,
    use_count INTEGER NOT NULL DEFAULT 0,
    embedding BLOB,
    embed_model TEXT
);
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(content, content='memories', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
    INSERT INTO memories_fts(rowid, content) VALUES (new.id, new.content);
END;
CREATE TRIGGER IF NOT EXISTS memories_ad AFTER DELETE ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, content) VALUES ('delete', old.id, old.content);
END;
CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE OF content ON memories BEGIN
    INSERT INTO memories_fts(memories_fts, rowid, content) VALUES ('delete', old.id, old.content);
    INSERT INTO memories_fts(rowid, content) VALUES (new.id, new.content);
END;
"""


@dataclass
class MemoryItem:
    id: int
    kind: str
    content: str
    importance: int
    source: str
    created_at: float
    updated_at: float
    score: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _fts_query(text: str) -> str:
    words = [w for w in re.findall(r"\w{3,}", text.lower())][:12]
    return " OR ".join(f'"{w}"' for w in words)


class MemoryStore:
    def __init__(self, db_path: Path | str, embedder: Embedder | None = None, embed_model: str = ""):
        self.db_path = str(db_path)
        self.embedder = embedder
        self.embed_model = embed_model
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.db_path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript(SCHEMA)
        self._db.commit()
        self.embeddings_ok: bool | None = None  # None = noch nicht getestet

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _exec(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._db.execute(sql, params)
            self._db.commit()
            return cur

    def _query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, params).fetchall()

    # ------------------------------------------------------------------ Gespräche
    def new_conversation(self, title: str = "") -> int:
        return int(self._exec("INSERT INTO conversations(started_at, title) VALUES (?, ?)",
                              (time.time(), title)).lastrowid)

    def add_message(self, conversation_id: int, role: str, content: str, meta: dict | None = None) -> int:
        return int(self._exec(
            "INSERT INTO messages(conversation_id, role, content, meta, created_at) VALUES (?,?,?,?,?)",
            (conversation_id, role, content, json.dumps(meta or {}, ensure_ascii=False), time.time())).lastrowid)

    def recent_messages(self, conversation_id: int, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._query("SELECT role, content, meta, created_at FROM messages WHERE conversation_id=? "
                           "ORDER BY id DESC LIMIT ?", (conversation_id, limit))
        return [dict(r) for r in reversed(rows)]

    def list_conversations(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._query(
            "SELECT c.id, c.started_at, c.title, COUNT(m.id) AS messages FROM conversations c "
            "LEFT JOIN messages m ON m.conversation_id = c.id GROUP BY c.id ORDER BY c.id DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows]

    def latest_conversation_id(self) -> int | None:
        rows = self._query("SELECT id FROM conversations ORDER BY id DESC LIMIT 1")
        return int(rows[0]["id"]) if rows else None

    # ------------------------------------------------------------------ Embeddings
    async def _embed(self, texts: list[str]) -> list[np.ndarray] | None:
        if not self.embedder or self.embeddings_ok is False:
            return None
        try:
            vecs = await self.embedder(texts)
            self.embeddings_ok = True
        except Exception:
            # Einmal fehlgeschlagen -> für diese Sitzung auf Volltextsuche zurückfallen.
            self.embeddings_ok = False
            return None
        out = []
        for v in vecs:
            a = np.asarray(v, dtype=np.float32)
            n = float(np.linalg.norm(a))
            out.append(a / n if n else a)
        return out

    # ------------------------------------------------------------------ Erinnerungen
    def _row(self, r: sqlite3.Row, score: float = 0.0) -> MemoryItem:
        return MemoryItem(r["id"], r["kind"], r["content"], r["importance"], r["source"] or "",
                          r["created_at"], r["updated_at"], score)

    async def add(self, content: str, kind: str = "fact", importance: int = 3, source: str = "") -> tuple[int, bool]:
        """Speichert eine Erinnerung. Gibt (id, neu_angelegt) zurück; Duplikate werden aktualisiert."""
        content = content.strip()
        if not content:
            raise ValueError("Leere Erinnerung")
        kind = kind if kind in KINDS else "note"
        importance = max(1, min(5, int(importance)))
        exact = self._query("SELECT id FROM memories WHERE lower(content)=lower(?)", (content,))
        if exact:
            mid = int(exact[0]["id"])
            self._exec("UPDATE memories SET importance=MAX(importance, ?), updated_at=? WHERE id=?",
                       (importance, time.time(), mid))
            return mid, False
        vec = await self._embed([content])
        if vec is not None:
            # Fast identische Erinnerung (z.B. umformuliert) -> ersetzen statt doppelt speichern.
            for item in await self.search(content, k=1, min_score=0.93, _vec=vec[0], touch=False):
                if item.kind == kind:
                    await self.update(item.id, content=content, importance=max(importance, item.importance))
                    return item.id, False
        now = time.time()
        mid = int(self._exec(
            "INSERT INTO memories(kind, content, importance, source, created_at, updated_at, embedding, embed_model)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (kind, content, importance, source, now, now,
             vec[0].tobytes() if vec is not None else None, self.embed_model if vec is not None else None)
        ).lastrowid)
        return mid, True

    async def update(self, memory_id: int, content: str | None = None, kind: str | None = None,
                     importance: int | None = None) -> bool:
        row = self.get(memory_id)
        if row is None:
            return False
        new_content = content.strip() if content else row.content
        new_kind = kind if kind in KINDS else row.kind
        new_imp = max(1, min(5, importance)) if importance else row.importance
        self._exec("UPDATE memories SET content=?, kind=?, importance=?, updated_at=? WHERE id=?",
                   (new_content, new_kind, new_imp, time.time(), memory_id))
        if new_content != row.content:
            vec = await self._embed([new_content])
            self._exec("UPDATE memories SET embedding=?, embed_model=? WHERE id=?",
                       (vec[0].tobytes() if vec is not None else None,
                        self.embed_model if vec is not None else None, memory_id))
        return True

    def get(self, memory_id: int) -> MemoryItem | None:
        rows = self._query("SELECT * FROM memories WHERE id=?", (memory_id,))
        return self._row(rows[0]) if rows else None

    def delete(self, memory_id: int) -> bool:
        return self._exec("DELETE FROM memories WHERE id=?", (memory_id,)).rowcount > 0

    def list(self, kind: str | None = None, limit: int = 100) -> list[MemoryItem]:
        if kind:
            rows = self._query("SELECT * FROM memories WHERE kind=? ORDER BY updated_at DESC LIMIT ?", (kind, limit))
        else:
            rows = self._query("SELECT * FROM memories ORDER BY updated_at DESC LIMIT ?", (limit,))
        return [self._row(r) for r in rows]

    def count(self) -> int:
        return int(self._query("SELECT COUNT(*) AS n FROM memories")[0]["n"])

    async def search(self, query: str, k: int = 5, min_score: float = 0.35, kind: str | None = None,
                     _vec: np.ndarray | None = None, touch: bool = True) -> list[MemoryItem]:
        """Hybride Suche. Ergebnis-Score: semantisch 0..1; reine Volltexttreffer erhalten 0.3..0.5."""
        scores: dict[int, float] = {}
        rows_by_id: dict[int, sqlite3.Row] = {}

        qvec = _vec
        if qvec is None:
            v = await self._embed([query])
            qvec = v[0] if v is not None else None
        if qvec is not None:
            rows = self._query("SELECT * FROM memories WHERE embedding IS NOT NULL AND embed_model=?"
                               + (" AND kind=?" if kind else ""),
                               (self.embed_model, kind) if kind else (self.embed_model,))
            if rows:
                mat = np.stack([np.frombuffer(r["embedding"], dtype=np.float32) for r in rows])
                if mat.shape[1] == qvec.shape[0]:
                    sims = mat @ qvec
                    for r, s in zip(rows, sims):
                        if s >= min_score:
                            scores[r["id"]] = float(s)
                            rows_by_id[r["id"]] = r

        fq = _fts_query(query)
        if fq:
            sql = ("SELECT m.*, bm25(memories_fts) AS rank FROM memories_fts JOIN memories m ON m.id = memories_fts.rowid "
                   "WHERE memories_fts MATCH ?" + (" AND m.kind=?" if kind else "") + " ORDER BY rank LIMIT ?")
            try:
                rows = self._query(sql, (fq, kind, k * 2) if kind else (fq, k * 2))
            except sqlite3.OperationalError:
                rows = []
            for i, r in enumerate(rows):
                fts_score = 0.5 - 0.2 * i / max(1, len(rows))
                if fts_score >= min_score or qvec is None:
                    scores[r["id"]] = max(scores.get(r["id"], 0.0), fts_score)
                    rows_by_id[r["id"]] = r

        # Wichtigkeit leicht einrechnen (±5 %).
        ranked = sorted(scores, key=lambda i: scores[i] * (0.95 + 0.025 * (rows_by_id[i]["importance"] - 3)),
                        reverse=True)[:k]
        if touch and ranked:
            with self._lock:
                self._db.executemany("UPDATE memories SET last_used_at=?, use_count=use_count+1 WHERE id=?",
                                     [(time.time(), i) for i in ranked])
                self._db.commit()
        return [self._row(rows_by_id[i], scores[i]) for i in ranked]

    async def reindex(self) -> int:
        """Berechnet fehlende/veraltete Embeddings neu (z.B. nach Wechsel des Embedding-Modells)."""
        rows = self._query("SELECT id, content FROM memories WHERE embedding IS NULL OR embed_model IS NOT ?",
                           (self.embed_model,))
        done = 0
        for i in range(0, len(rows), 32):
            batch = rows[i:i + 32]
            vecs = await self._embed([r["content"] for r in batch])
            if vecs is None:
                break
            with self._lock:
                self._db.executemany("UPDATE memories SET embedding=?, embed_model=? WHERE id=?",
                                     [(v.tobytes(), self.embed_model, r["id"]) for r, v in zip(batch, vecs)])
                self._db.commit()
            done += len(batch)
        return done

    # ------------------------------------------------------------------ Export / Import
    def export(self) -> dict[str, Any]:
        mems = [dict(r) for r in self._query(
            "SELECT id, kind, content, importance, source, created_at, updated_at, use_count FROM memories")]
        convs = []
        for c in self._query("SELECT * FROM conversations ORDER BY id"):
            msgs = [dict(m) for m in self._query(
                "SELECT role, content, created_at FROM messages WHERE conversation_id=? ORDER BY id", (c["id"],))]
            convs.append({**dict(c), "messages": msgs})
        return {"format": "jarvis-memory-v1", "exported_at": time.time(), "memories": mems, "conversations": convs}

    async def import_memories(self, data: dict[str, Any]) -> int:
        n = 0
        for m in data.get("memories", []):
            _, new = await self.add(m["content"], m.get("kind", "fact"), m.get("importance", 3),
                                    m.get("source", "import"))
            n += int(new)
        return n

    def wipe(self) -> None:
        with self._lock:
            self._db.executescript("DELETE FROM memories; DELETE FROM messages; DELETE FROM conversations;")
            self._db.commit()
