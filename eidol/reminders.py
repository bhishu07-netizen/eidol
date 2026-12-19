"""EIDOL's own reminders: work the same on Windows, Mac and Linux.
EIDOL announces them out loud (and as a notification) when they're due."""
import datetime as dt
import json
import threading
import uuid

from .config import MIRROR

FILE = MIRROR / "reminders.json"
_lock = threading.Lock()


def _load() -> list[dict]:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []


def _save(items: list[dict]):
    FILE.write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")


def parse_due(due: str) -> dt.datetime | None:
    due = (due or "").strip()
    if not due:
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            d = dt.datetime.strptime(due, fmt)
            return d.replace(hour=9) if fmt == "%Y-%m-%d" else d
        except ValueError:
            pass
    raise ValueError("due must look like 2026-10-12 16:30")


def add(text: str, due: str = "") -> dict:
    d = parse_due(due)
    item = {"id": uuid.uuid4().hex[:8], "text": text.strip(), "due": d.isoformat(timespec="minutes") if d else "",
            "done": False, "created": dt.datetime.now().isoformat(timespec="minutes")}
    with _lock:
        items = _load()
        items.append(item)
        _save(items)
    return item


def pending() -> list[dict]:
    return [r for r in _load() if not r["done"]]


def due_soon(hours: int = 24) -> list[dict]:
    limit = dt.datetime.now() + dt.timedelta(hours=hours)
    return [r for r in pending() if r["due"] and dt.datetime.fromisoformat(r["due"]) <= limit]


def complete(match: str) -> int:
    with _lock:
        items, n = _load(), 0
        for r in items:
            if not r["done"] and (r["id"] == match or match.lower() in r["text"].lower()):
                r["done"] = True
                n += 1
        _save(items)
    return n


def pop_due() -> list[dict]:
    """Reminders whose time has come and that haven't been announced yet."""
    now = dt.datetime.now()
    out = []
    with _lock:
        items = _load()
        for r in items:
            if not r["done"] and r["due"] and not r.get("announced") and dt.datetime.fromisoformat(r["due"]) <= now:
                r["announced"] = True
                out.append(r)
        if out:
            _save(items)
    return out
