"""Free cloud brains. Used only when you pick "Auto" or a cloud model in the Model menu.

Each provider needs its own free API key in .env (for example GROQ_API_KEY).
Providers without a key are simply not offered. Keys are never sent to the browser.
Daily caps are conservative guesses from the free-tier limits. Change them in .env
with <NAME>_DAILY_CAP (for example GROQ_DAILY_CAP=800) if the provider's limits change.
Providers rename their free models now and then: set <NAME>_MODEL in .env (for example
CEREBRAS_MODEL=qwen-3-32b) to use another one without touching the code.

v16.1: replies stream word by word, a provider that is slow to start is skipped after a few
seconds, and one that failed is rested for a while so the next message doesn't wait on it again.
"""
import datetime as dt
import json
import threading
import time

import requests

from .config import DATA, env, env_int

PROVIDERS = [
    {"id": "groq", "label": "Groq", "url": "https://api.groq.com/openai/v1", "key": "GROQ_API_KEY",
     "model": "llama-3.3-70b-versatile", "cap": 900},
    {"id": "gemini", "label": "Gemini (Google)", "url": "https://generativelanguage.googleapis.com/v1beta/openai",
     "key": "GEMINI_API_KEY", "model": "gemini-2.5-flash", "cap": 18},
    {"id": "cerebras", "label": "Cerebras", "url": "https://api.cerebras.ai/v1", "key": "CEREBRAS_API_KEY",
     "model": "llama-3.3-70b", "cap": 900},
    {"id": "openrouter", "label": "OpenRouter", "url": "https://openrouter.ai/api/v1", "key": "OPENROUTER_API_KEY",
     "model": "meta-llama/llama-3.3-70b-instruct:free", "cap": 45},
    {"id": "mistral", "label": "Mistral", "url": "https://api.mistral.ai/v1", "key": "MISTRAL_API_KEY",
     "model": "mistral-small-latest", "cap": 400},
    {"id": "nvidia", "label": "NVIDIA NIM", "url": "https://integrate.api.nvidia.com/v1", "key": "NVIDIA_API_KEY",
     "model": "meta/llama-3.3-70b-instruct", "cap": 400},
]
# Fastest first: Groq and Cerebras usually start answering in well under a second.
DEFAULT_ORDER = ["groq", "cerebras", "gemini", "nvidia", "mistral", "openrouter"]
USAGE_FILE = DATA / "cloud_usage.json"
_lock = threading.Lock()
_rest: dict[str, float] = {}       # provider id -> time until which it's skipped (after a failure)
CONNECT_SECS = 4                   # give up on a provider that can't even be reached in this time
FIRST_WORD_SECS = 15               # ...or that hasn't started answering in this time


class CloudSkip(Exception):
    """This provider can't answer right now (limit, bad key, server error). Try the next one."""


def _model(p: dict) -> str:
    return env(p["key"].replace("_API_KEY", "_MODEL"), p["model"])


def enabled() -> list[dict]:
    order = [x.strip().lower() for x in env("CLOUD_ORDER", ",".join(DEFAULT_ORDER)).split(",") if x.strip()]
    rank = {pid: i for i, pid in enumerate(order)}
    on = [{**p, "model": _model(p)} for p in PROVIDERS if env(p["key"])]
    return sorted(on, key=lambda p: rank.get(p["id"], len(rank)))


def chain(choice: str) -> list[dict]:
    """Providers to try, in order, for a Model menu choice ("auto" or "cloud:<id>")."""
    if choice == "auto":
        return enabled()
    pid = choice.split(":", 1)[-1]
    return [p for p in enabled() if p["id"] == pid]


def cap(p: dict) -> int:
    return env_int(p["key"].replace("_API_KEY", "_DAILY_CAP"), p["cap"])


def _today() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def used_today(pid: str) -> int:
    with _lock:
        try:
            d = json.loads(USAGE_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
    row = d.get(pid, {})
    return int(row.get("count", 0)) if row.get("day") == _today() else 0


def _bump(pid: str) -> None:
    with _lock:
        try:
            d = json.loads(USAGE_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        row = d.get(pid, {})
        count = int(row.get("count", 0)) + 1 if row.get("day") == _today() else 1
        d[pid] = {"day": _today(), "count": count}
        DATA.mkdir(parents=True, exist_ok=True)
        tmp = USAGE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(d), encoding="utf-8")
        tmp.replace(USAGE_FILE)


def rest(p: dict, secs: float) -> None:
    """Skip this provider for a while (it's out of quota, down, or slow right now)."""
    with _lock:
        _rest[p["id"]] = time.time() + secs


def resting(p: dict) -> bool:
    with _lock:
        return _rest.get(p["id"], 0) > time.time()


def has_room(p: dict) -> bool:
    """Stop at 90% of the cap so we switch before the provider refuses us. Skip resting providers too."""
    return used_today(p["id"]) < cap(p) * 0.9 and not resting(p)


def to_openai(system: str, messages: list) -> list:
    """EIDOL's message format -> OpenAI chat format (tool results need matching ids)."""
    out = [{"role": "system", "content": system}]
    pending: list[tuple[str, str]] = []
    n = 0
    for m in messages:
        role = m.get("role")
        if role == "assistant":
            om = {"role": "assistant", "content": m.get("content") or ""}
            if m.get("tool_calls"):
                pending = []
                tcs = []
                for tc in m["tool_calls"]:
                    fn = tc.get("function", {})
                    n += 1
                    cid = f"c{n:08d}"
                    pending.append((cid, fn.get("name", "")))
                    tcs.append({"id": cid, "type": "function",
                                "function": {"name": fn.get("name", ""),
                                             "arguments": json.dumps(fn.get("arguments") or {})}})
                om["tool_calls"] = tcs
            out.append(om)
        elif role == "tool":
            name = m.get("tool_name", "")
            content = str(m.get("content") or "")
            hit = next((i for i, (_, nm) in enumerate(pending) if nm == name), None)
            if hit is None:
                out.append({"role": "user", "content": f"[{name} result] {content}"})
            else:
                cid, _ = pending.pop(hit)
                out.append({"role": "tool", "tool_call_id": cid, "content": content})
        else:
            out.append({"role": role, "content": m.get("content") or ""})
    return out


def from_openai(data: dict) -> dict:
    """OpenAI reply -> the same shape the local (Ollama) brain returns."""
    msg = ((data.get("choices") or [{}])[0]).get("message") or {}
    calls = []
    for tc in msg.get("tool_calls") or []:
        fn = tc.get("function", {})
        args = fn.get("arguments") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {}
        calls.append({"function": {"name": fn.get("name", ""), "arguments": args}})
    return {"message": {"content": msg.get("content") or "", "tool_calls": calls}}


def _request(p: dict, system: str, messages: list, tools: list, stream: bool, timeout):
    body = {"model": p["model"], "messages": to_openai(system, messages), "temperature": 0.5,
            "max_tokens": 1200, "stream": stream}
    if tools:
        body["tools"] = tools
    try:
        r = requests.post(f"{p['url']}/chat/completions", json=body, timeout=timeout, stream=stream,
                          headers={"Authorization": f"Bearer {env(p['key'])}"})
    except requests.RequestException as e:
        rest(p, 120)
        raise CloudSkip(f"{p['label']} didn't respond") from e
    if r.status_code in (401, 403):
        rest(p, 3600)
        raise CloudSkip(f"{p['label']} refused the key. Check {p['key']} in .env")
    if r.status_code == 429:
        rest(p, 600)
        raise CloudSkip(f"{p['label']} is out of free quota for now")
    if r.status_code >= 500:
        rest(p, 120)
        raise CloudSkip(f"{p['label']} is having trouble (error {r.status_code})")
    if r.status_code >= 400:
        detail = ""
        try:
            detail = str((r.json().get("error") or {}).get("message", ""))[:160]
        except (ValueError, AttributeError):
            pass
        rest(p, 600)
        raise CloudSkip(f"{p['label']} error {r.status_code} {detail}".strip())
    _bump(p["id"])
    return r


def call(p: dict, system: str, messages: list, tools: list, timeout: int = 60) -> dict:
    """One reply in one piece (used where nobody watches it being written)."""
    r = _request(p, system, messages, tools, False, (CONNECT_SECS, timeout))
    try:
        return from_openai(r.json())
    except ValueError as e:
        raise CloudSkip(f"{p['label']} sent something unreadable") from e


def call_stream(p: dict, system: str, messages: list, tools: list, on_token=None) -> dict:
    """Stream the reply word by word into on_token(text). Returns the same shape as the local brain.
    Raises CloudSkip if the provider can't answer, so the next one (or the local brain) takes over."""
    r = _request(p, system, messages, tools, True, (CONNECT_SECS, FIRST_WORD_SECS))
    text, calls = [], {}
    try:
        for raw in r.iter_lines(decode_unicode=True):
            if not raw or not raw.startswith("data:"):
                continue
            data = raw[5:].strip()
            if data == "[DONE]":
                break
            try:
                chunk = json.loads(data)
            except ValueError:
                continue
            if chunk.get("error"):
                rest(p, 300)
                raise CloudSkip(f"{p['label']} stopped: {str(chunk['error'])[:120]}")
            for ch in chunk.get("choices") or []:
                delta = ch.get("delta") or {}
                piece = delta.get("content")
                if piece:
                    text.append(piece)
                    if on_token:
                        on_token(piece)
                for tc in delta.get("tool_calls") or []:
                    slot = calls.setdefault(tc.get("index", len(calls)), {"name": "", "args": ""})
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        slot["name"] = fn["name"]
                    if fn.get("arguments"):
                        a = fn["arguments"]
                        slot["args"] += a if isinstance(a, str) else json.dumps(a)
    except requests.RequestException as e:
        rest(p, 120)
        raise CloudSkip(f"{p['label']} went quiet mid-reply") from e
    finally:
        r.close()
    out_calls = []
    for _, c in sorted(calls.items()):
        try:
            args = json.loads(c["args"]) if c["args"].strip() else {}
        except ValueError:
            args = {}
        if c["name"]:
            out_calls.append({"function": {"name": c["name"], "arguments": args}})
    return {"message": {"content": "".join(text), "tool_calls": out_calls}}
