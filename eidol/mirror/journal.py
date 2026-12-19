"""The journal: EIDOL's raw experience of you. Append-only, one JSONL file per day, local only.

Record types:
  turn      a conversation turn (your words, EIDOL's full reasoning trace, final reply)
  feedback  your 👍 / 👎 / correction on a turn  -> this is what teaches EIDOL to become yours
  activity  which app / page you were on, and for how long
  presence  arrived / left (from the ESP32 radar, or keyboard+mouse idle time)
  proactive something EIDOL said on its own, and whether you welcomed it
"""
import datetime as dt
import json
import re
import threading
import uuid
from pathlib import Path

from ..config import JOURNAL, env_bool

_lock = threading.Lock()


def today() -> str:
    return dt.date.today().isoformat()


def now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def valid_day(day: str) -> str:
    """Only real YYYY-MM-DD dates ever become file names (no ../ tricks)."""
    day = str(day or "").strip()
    if not DAY_RE.match(day):
        raise ValueError("day must look like 2026-10-09")
    dt.date.fromisoformat(day)
    return day


def day_file(day: str) -> Path:
    return JOURNAL / f"{valid_day(day)}.jsonl"


def paused() -> bool:
    from ..config import state
    s = state()
    return bool(s.get("mirror_paused"))


def write(rec: dict, force: bool = False) -> dict | None:
    if paused() and not force:
        return None
    rec = {"t": now_iso(), **rec}
    with _lock:
        with day_file(today()).open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def new_id() -> str:
    return uuid.uuid4().hex[:12]


def log_turn(session: str, user: str, system: str, trace: list, reply: str, mode: str = "agent") -> str:
    tid = new_id()
    write({"type": "turn", "id": tid, "session": session, "mode": mode, "user": user,
           "system": system if env_bool("STORE_SYSTEM_PROMPT", True) else "", "trace": trace, "reply": reply})
    return tid


def log_feedback(turn_id: str, rating: int = 0, correction: str = "") -> None:
    write({"type": "feedback", "id": turn_id, "rating": rating, "correction": correction.strip()}, force=True)


def read_day(day: str) -> list[dict]:
    f = day_file(day)
    if not f.exists():
        return []
    out = []
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def days() -> list[str]:
    return sorted(p.stem for p in JOURNAL.glob("*.jsonl"))


def forget_day(day: str) -> bool:
    f = day_file(day)
    if f.exists():
        f.unlink()
        return True
    return False


def all_turns() -> list[dict]:
    """Every turn ever, with the latest feedback merged in."""
    turns, fb = {}, {}
    for d in days():
        for r in read_day(d):
            if r.get("type") == "turn":
                turns[r["id"]] = {**r, "day": d}
            elif r.get("type") == "feedback":
                prev = fb.get(r["id"], {})
                fb[r["id"]] = {"rating": r.get("rating") or prev.get("rating", 0),
                               "correction": r.get("correction") or prev.get("correction", "")}
    for tid, f in fb.items():
        if tid in turns:
            turns[tid].update(f)
    return list(turns.values())
