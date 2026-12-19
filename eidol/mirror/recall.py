"""Long-term recall: semantic search over everything EIDOL has lived through with you.

Indexes past conversations, daily reflections, memory, and every file in knowledge/.
Embeddings come from a local model (nomic-embed-text via Ollama). Stored in data/recall.db.
Falls back to keyword search if the embedding model isn't installed.
"""
import hashlib
import re
import sqlite3
import threading

import numpy as np

from .. import brain
from ..config import DATA, DAYS, KNOWLEDGE, MIRROR
from . import journal

DB = DATA / "recall.db"
_lock = threading.Lock()
TEXT_EXT = {".md", ".txt", ".py", ".js", ".ts", ".html", ".css", ".json", ".csv", ".java", ".c", ".cpp", ".sql", ".ino"}
DOC_EXT = {".pdf", ".docx", ".doc", ".rtf"}


def _db():
    con = sqlite3.connect(DB, check_same_thread=False)
    con.execute("CREATE TABLE IF NOT EXISTS chunks (id TEXT PRIMARY KEY, source TEXT, day TEXT, text TEXT, vec BLOB)")
    return con


def _id(source: str, text: str) -> str:
    return hashlib.sha1((source + "\n" + text).encode(), usedforsecurity=False).hexdigest()[:20]


def _chunks(text: str, size: int = 900, overlap: int = 120) -> list[str]:
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) <= size:
        return [text] if text else []
    out, i = [], 0
    while i < len(text):
        out.append(text[i:i + size])
        i += size - overlap
    return out


def add(items: list[tuple[str, str, str]]):
    """items: (source, day, text). Skips anything already indexed."""
    items = [(s, d, t.strip()) for s, d, t in items if t and t.strip()]
    if not items:
        return 0
    with _lock:
        con = _db()
        have = {r[0] for r in con.execute("SELECT id FROM chunks")}
        new = [(_id(s, t), s, d, t) for s, d, t in items if _id(s, t) not in have]
        if not new:
            return 0
        vecs = [None] * len(new)
        try:
            for i in range(0, len(new), 32):
                batch = brain.embed([n[3][:2000] for n in new[i:i + 32]])
                for j, v in enumerate(batch):
                    vecs[i + j] = np.asarray(v, dtype=np.float32).tobytes()
        except Exception:  # noqa: BLE001  (embedding model missing: keyword search still works)
            vecs = [None] * len(new)
        con.executemany("INSERT OR IGNORE INTO chunks VALUES (?,?,?,?,?)",
                        [(n[0], n[1], n[2], n[3], v) for n, v in zip(new, vecs)])
        con.commit()
        con.close()
        return len(new)


def add_turn(turn: dict, day: str):
    text = f"[{day}] You said: {turn['user']}\nEIDOL replied: {turn['reply']}"
    add([("chat", day, text)])


def search(query: str, k: int = 5, min_score: float = 0.45) -> list[dict]:
    with _lock:
        con = _db()
        rows = con.execute("SELECT source, day, text, vec FROM chunks").fetchall()
        con.close()
    if not rows:
        return []
    with_vec = [r for r in rows if r[3]]
    if with_vec:
        try:
            q = np.asarray(brain.embed([query])[0], dtype=np.float32)
            m = np.stack([np.frombuffer(r[3], dtype=np.float32) for r in with_vec])
            sims = m @ q / (np.linalg.norm(m, axis=1) * np.linalg.norm(q) + 1e-9)
            order = np.argsort(-sims)[:k]
            return [{"source": with_vec[i][0], "day": with_vec[i][1], "text": with_vec[i][2], "score": float(sims[i])}
                    for i in order if sims[i] >= min_score]
        except Exception:  # noqa: BLE001
            pass
    words = {w for w in re.findall(r"\w{3,}", query.lower())}
    scored = []
    for s, d, t, _ in rows:
        score = sum(1 for w in words if w in t.lower())
        if score:
            scored.append((score, s, d, t))
    scored.sort(reverse=True)
    return [{"source": s, "day": d, "text": t, "score": float(sc)} for sc, s, d, t in scored[:k]]


def _file_text(p) -> str:
    if p.suffix.lower() in DOC_EXT:
        from .. import system
        return system.doc_text(p)
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return ""


def fill_missing():
    """Embed chunks that were stored before the embedding model was available."""
    with _lock:
        con = _db()
        rows = con.execute("SELECT id, text FROM chunks WHERE vec IS NULL LIMIT 2000").fetchall()
        for i in range(0, len(rows), 32):
            batch = rows[i:i + 32]
            vecs = brain.embed([t[:2000] for _, t in batch])
            con.executemany("UPDATE chunks SET vec=? WHERE id=?",
                            [(np.asarray(v, dtype=np.float32).tobytes(), cid) for (cid, _), v in zip(batch, vecs)])
        con.commit()
        con.close()


def reindex() -> int:
    """Index everything not yet indexed: chats, reflections, memory, knowledge folder."""
    try:
        fill_missing()
    except Exception:  # noqa: BLE001
        pass
    items = []
    for t in journal.all_turns():
        items.append(("chat", t["day"], f"[{t['day']}] You said: {t['user']}\nEIDOL replied: {t['reply']}"))
    for f in sorted(DAYS.glob("*.md")):
        for c in _chunks(f.read_text(encoding="utf-8")):
            items.append(("reflection", f.stem, c))
    mem = MIRROR / "memory.md"
    if mem.exists():
        for line in mem.read_text(encoding="utf-8").splitlines():
            if line.strip():
                items.append(("memory", "", line))
    for p in KNOWLEDGE.rglob("*"):
        if p.is_file() and (p.suffix.lower() in TEXT_EXT | DOC_EXT) and p.stat().st_size < 5_000_000:
            for c in _chunks(_file_text(p)):
                items.append((f"knowledge:{p.relative_to(KNOWLEDGE)}", "", c))
    return add(items)


def reindex_async():
    threading.Thread(target=lambda: _safe(reindex), daemon=True).start()


def _safe(fn):
    try:
        fn()
    except Exception:  # noqa: BLE001
        pass


def count() -> int:
    with _lock:
        con = _db()
        n = con.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
        con.close()
    return n
