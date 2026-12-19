"""Paths and settings. Everything EIDOL knows lives under data/ on its home computer."""
import json
import os
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env", override=True)
except ImportError:
    pass
DATA = ROOT / "data"
JOURNAL = DATA / "journal"          # one .jsonl per day: conversations, activity, presence, feedback
DAYS = DATA / "days"                # one reflection .md per day
MIRROR = DATA / "mirror"            # memory.md, observations.md, proactive.json
TRAINING = DATA / "training"        # datasets, adapters, model builds
KNOWLEDGE = ROOT / "knowledge"      # drop your notes / PDFs / code here
IMPORTS = ROOT / "imports"          # WhatsApp exports etc. for the twin
STATE_FILE = DATA / "state.json"

for d in (DATA, JOURNAL, DAYS, MIRROR, TRAINING, KNOWLEDGE, IMPORTS / "whatsapp"):
    d.mkdir(parents=True, exist_ok=True)


def env(name: str, default: str = "") -> str:
    v = os.getenv(name)
    return v.strip() if v and v.strip() else default


def env_bool(name: str, default: bool) -> bool:
    return env(name, "true" if default else "false").lower() in ("1", "true", "yes", "on")


def env_int(name: str, default: int) -> int:
    try:
        return int(env(name, str(default)))
    except ValueError:
        return default


def name() -> str:
    return env("ASSISTANT_NAME", "EIDOL")


def user_name() -> str:
    return env("USER_NAME", "")


# ---------- small persistent state (which brain is active, mute, etc.) ----------
_state_lock = threading.Lock()


def state() -> dict:
    with _state_lock:
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}


def update_state(**kw) -> dict:
    with _state_lock:
        try:
            s = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            s = {}
        s.update(kw)
        STATE_FILE.write_text(json.dumps(s, indent=2), encoding="utf-8")
        return s
