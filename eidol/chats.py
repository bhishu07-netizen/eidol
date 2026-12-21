"""Saved chats. Each chat is one JSON file in data/chats/, so every chat survives a restart.

Only what you and EIDOL said is kept (not the tool steps). That's enough for EIDOL to pick the chat back up.
"""
import json
import os
import threading
import time
from pathlib import Path

from .config import DATA

DIR = DATA / "chats"
_lock = threading.Lock()
MAX_MESSAGES = 200            # per chat, oldest dropped first
RESTORE_MESSAGES = 40         # how much of a chat EIDOL reloads into its memory


def _path(chat_id: str) -> Path:
    return DIR / f"{chat_id}.json"


def load(chat_id: str) -> dict:
    try:
        return json.loads(_path(chat_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"id": chat_id, "title": "", "updated": 0, "messages": []}


def _write(chat: dict) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = _path(chat["id"]).with_suffix(".tmp")
    tmp.write_text(json.dumps(chat, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, _path(chat["id"]))      # atomic: a crash never leaves half a file


def append(chat_id: str, user_text: str, reply: str, turn_id: str = "", build_id: str = "") -> None:
    with _lock:
        c = load(chat_id)
        if not c["title"]:
            c["title"] = user_text.split("\n")[0][:32]
        now = int(time.time() * 1000)
        c["messages"] += [{"role": "user", "text": user_text, "t": now},
                          {"role": "assistant", "text": reply, "t": now, "turn": turn_id}]
        if build_id:                         # a build-mode turn: the app shows its live plan card again
            c["messages"][-1]["build"] = build_id
        c["messages"] = c["messages"][-MAX_MESSAGES:]
        c["updated"] = time.time()
        _write(c)


def history_for_brain(chat_id: str) -> list[dict]:
    c = load(chat_id)
    return [{"role": m["role"], "content": m["text"]} for m in c["messages"][-RESTORE_MESSAGES:]]


def list_chats() -> list[dict]:
    out = []
    if DIR.exists():
        for f in DIR.glob("*.json"):
            c = load(f.stem)
            if c["messages"]:
                out.append({"id": c["id"], "title": c["title"] or "Chat", "updated": c["updated"],
                            "count": len(c["messages"])})
    return sorted(out, key=lambda x: x["updated"])


def delete(chat_id: str) -> None:
    with _lock:
        try:
            _path(chat_id).unlink()
        except OSError:
            pass
