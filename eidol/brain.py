"""EIDOL's brain. By default an open-source model running locally through Ollama (no keys, nothing leaves
your computer). Optionally, free cloud models (see cloud.py) when you pick "Auto" or one of them in the Model menu.

Two local brains can exist:
  base   = the stock open model (EIDOL_MODEL, e.g. qwen3:4b-instruct)
  mirror = the version fine-tuned on YOU (eidol-me:vN), created by train.command

Speed rules (v16.1), because a 4 GB GPU is tight:
  * every request to the chat model uses the SAME num_ctx, so Ollama never reloads it between calls
  * the system prompt + tool list never change between messages, so Ollama reuses its cache of them
  * replies stream word by word (on_token), so you see and hear the start within seconds
  * the memory search model runs on the CPU, so it never pushes the chat model off the GPU
"""
import json
import re
import threading
from dataclasses import dataclass, field

import requests

from . import cloud
from .config import env, env_bool, env_int, state

THINK_RE = re.compile(r"<think>.*?</think>", re.S)


def ollama_url() -> str:
    return env("OLLAMA_URL", "http://localhost:11434").rstrip("/")


class BrainOffline(Exception):
    pass


def base_model() -> str:
    return env("EIDOL_MODEL", "qwen3:4b-instruct")


def ctx() -> int:
    """Context window for the chat model. One value everywhere: a different num_ctx makes Ollama reload."""
    return max(2048, env_int("CONTEXT", 6144))


def keep_alive() -> str:
    """How long Ollama keeps the brain loaded after the last message (reloading costs seconds)."""
    return env("KEEP_ALIVE", "2h")


def chat_options(temperature: float = 0.5, **extra) -> dict:
    return {"temperature": temperature, "num_ctx": ctx(), **extra}


AUTO = "auto"           # Model menu: free cloud models first, then the local one
LAST_VIA = {"name": ""} # which brain answered last (shown in the app)


def is_cloud(model: str) -> bool:
    return model == AUTO or model.startswith("cloud:")


def active_model() -> str:
    s = state()
    if s.get("use_mirror") and s.get("mirror_model"):
        return s["mirror_model"]
    if s.get("chat_model"):          # picked in the Model menu
        return s["chat_model"]
    return base_model()


# The models you can pick from in the app. Sizes are approximate downloads.
CHAT_CHOICES = [
    {"model": "qwen3:4b-instruct", "label": "Quick", "size": "2.5 GB",
     "note": "Fastest. Fits a 4 GB NVIDIA GPU, so replies come in seconds."},
    {"model": "qwen3:8b", "label": "Balanced", "size": "5.2 GB",
     "note": "Smarter and a bit slower. On a 4 GB GPU part of it runs on the CPU."},
    {"model": "qwen3:14b", "label": "Smart", "size": "9.3 GB",
     "note": "Much smarter, but slow on a 4 GB GPU. Mostly runs on the CPU."},
    {"model": "qwen3:30b-instruct", "label": "Biggest", "size": "18 GB",
     "note": "Best answers, slowest. Needs about 32 GB RAM and runs mostly from RAM."},
]
_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,79}")
_pull = {"model": None, "running": False, "status": "", "pct": 0, "error": None}
_pull_lock = threading.Lock()


def chat_choices(installed: list[str]) -> list[dict]:
    out = []
    for c in CHAT_CHOICES:
        want = c["model"] if ":" in c["model"] else c["model"] + ":latest"
        out.append({**c, "installed": want in installed or want + ":latest" in installed or c["model"] in installed})
    return out


def pull_state() -> dict:
    with _pull_lock:
        return dict(_pull)


def start_pull(model: str) -> tuple[bool, str | None]:
    """Download a model through Ollama in the background. Progress is in pull_state()."""
    if not _MODEL_NAME.fullmatch(model or "") or ".." in (model or ""):
        return False, "That isn't a valid model name."
    with _pull_lock:
        if _pull["running"]:
            return False, f"Already downloading {_pull['model']}. Wait for it to finish."
        _pull.update(model=model, running=True, status="starting", pct=0, error=None)
    threading.Thread(target=_pull_worker, args=(model,), daemon=True).start()
    return True, None


def _pull_worker(model: str) -> None:
    try:
        with requests.post(f"{ollama_url()}/api/pull", json={"name": model, "stream": True},
                           stream=True, timeout=(5, 900)) as r:   # read timeout = silence between progress lines
            r.raise_for_status()
            for line in r.iter_lines():
                if not line:
                    continue
                d = json.loads(line)
                if d.get("error"):
                    raise RuntimeError(str(d["error"]))
                total, done = d.get("total"), d.get("completed")
                with _pull_lock:
                    _pull["status"] = str(d.get("status", ""))
                    if total and done:
                        _pull["pct"] = int(100 * done / total)
        with _pull_lock:
            _pull.update(status="done", pct=100)
    except requests.ConnectionError:
        with _pull_lock:
            _pull["error"] = "Ollama isn't running. Open the Ollama app and try again."
    except Exception as e:  # noqa: BLE001
        with _pull_lock:
            _pull["error"] = str(e)[:200]
    finally:
        with _pull_lock:
            _pull["running"] = False


def models() -> list[str]:
    r = requests.get(f"{ollama_url()}/api/tags", timeout=3)
    r.raise_for_status()
    return [m["name"] for m in r.json().get("models", [])]


def has_model(name: str, available: list[str] | None = None) -> bool:
    try:
        available = available if available is not None else models()
    except Exception:  # noqa: BLE001
        return False
    want = name if ":" in name else name + ":latest"
    return want in available


def _post_ollama(payload: dict, timeout, stream: bool = False):
    try:
        r = requests.post(f"{ollama_url()}/api/chat", json=payload, timeout=timeout, stream=stream)
    except requests.ConnectionError as e:
        raise BrainOffline("My brain (Ollama) isn't running. Open the Ollama app, then try again.") from e
    if r.status_code == 404:
        raise BrainOffline(f"The model {payload['model']} isn't downloaded. Run: ollama pull {payload['model']}")
    if r.status_code >= 400:
        raise RuntimeError(f"Ollama error {r.status_code}: {r.text[:300]}")
    return r


def chat_raw(payload: dict, timeout: int = 600) -> dict:
    return _post_ollama({**payload, "stream": False}, (5, timeout)).json()


class _ThinkFilter:
    """Hides <think>…</think> while streaming (in case a thinking model is picked)."""

    def __init__(self, on_token):
        self.on_token, self.buf, self.inside = on_token, "", False

    def feed(self, piece: str):
        if not self.on_token:
            return
        self.buf += piece
        while self.buf:
            if self.inside:
                end = self.buf.find("</think>")
                if end < 0:
                    self.buf = self.buf[-8:]
                    return
                self.buf, self.inside = self.buf[end + 8:].lstrip(), False
            else:
                start = self.buf.find("<think>")
                if start < 0:
                    keep = 0          # hold back a possible half-written "<think" at the end
                    for k in range(1, 7):
                        if self.buf.endswith("<think>"[:k]):
                            keep = k
                    out, self.buf = self.buf[:len(self.buf) - keep], self.buf[len(self.buf) - keep:]
                    if out:
                        self.on_token(out)
                    return
                if start:
                    self.on_token(self.buf[:start])
                self.buf, self.inside = self.buf[start + 7:], True

    def flush(self):
        if self.on_token and self.buf and not self.inside:
            self.on_token(self.buf)
        self.buf = ""


def chat_stream(payload: dict, on_token=None, timeout: int = 300) -> dict:
    """Ollama chat, streamed. on_token(text) gets each new piece of the reply as it's written.
    Returns {"message": {"content", "tool_calls"}, "stats": {...}} like the non-streamed call."""
    r = _post_ollama({**payload, "stream": True}, (5, timeout), stream=True)
    text, calls, stats = [], [], {}
    filt = _ThinkFilter(on_token)
    try:
        for line in r.iter_lines():
            if not line:
                continue
            d = json.loads(line)
            if d.get("error"):
                raise RuntimeError(f"Ollama error: {str(d['error'])[:300]}")
            msg = d.get("message") or {}
            piece = msg.get("content") or ""
            if piece:
                text.append(piece)
                filt.feed(piece)
            calls.extend(msg.get("tool_calls") or [])
            if d.get("done"):
                stats = {k: d.get(k) for k in ("load_duration", "prompt_eval_count", "prompt_eval_duration",
                                                "eval_count", "eval_duration", "total_duration")}
                break
    finally:
        r.close()
    filt.flush()
    return {"message": {"content": "".join(text), "tool_calls": calls}, "stats": stats}


def warm_up(system: str = "", tools: list | None = None) -> bool:
    """Load the local brain onto the GPU and pre-read the system prompt + tools, so the first real
    message doesn't pay for either. Safe to call any time; does nothing if Ollama isn't running."""
    model = active_model()
    if is_cloud(model):
        model = base_model()       # the local brain is the fallback, so keep it ready too
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": "hi"}]
    try:
        chat_raw({"model": model, "messages": msgs, "tools": tools or [], "think": False,
                  "keep_alive": keep_alive(), "options": chat_options(num_predict=1)}, timeout=180)
        return True
    except Exception:  # noqa: BLE001
        return False


def complete(messages: list, model: str | None = None, temperature: float = 0.6, max_tokens: int = 600,
             timeout: int = 300) -> str:
    """One-shot generation (reflections, proactive lines, twin replies). No tools."""
    model = model or active_model()
    if is_cloud(model):
        model = base_model()
    data = chat_raw({
        "model": model, "messages": messages, "think": False,
        "keep_alive": keep_alive(), "options": chat_options(temperature, num_predict=max_tokens),
    }, timeout=timeout)
    return THINK_RE.sub("", data.get("message", {}).get("content", "")).strip()


def embed(texts: list[str], timeout: float = 120) -> list[list[float]]:
    """Memory-search vectors. Runs on the CPU by default (EMBED_ON_GPU=false): it's a tiny model and plenty
    fast there, and on a small GPU loading it would push the chat model off and cost a reload every message."""
    body = {"model": env("EMBED_MODEL", "nomic-embed-text"), "input": texts, "keep_alive": keep_alive()}
    if not env_bool("EMBED_ON_GPU", False):
        body["options"] = {"num_gpu": 0}
    r = requests.post(f"{ollama_url()}/api/embed", json=body, timeout=(3, timeout))
    r.raise_for_status()
    return r.json()["embeddings"]


# ======================= the agent's conversation brain =======================

@dataclass
class Call:
    id: str
    name: str
    args: dict


@dataclass
class Turn:
    text: str = ""
    calls: list = field(default_factory=list)


@dataclass
class Result:
    call: Call
    text: str


def cloud_chat(choice: str, system: str, messages: list, tools: list, on_token=None) -> dict:
    """Try the free cloud providers in order, skipping any that are out of quota, slow or failing.
    Then fall back to the local brain. If a provider breaks mid-reply, on_token(None) tells the UI
    to clear what it showed so the next brain's reply doesn't get glued onto half of the old one."""
    for p in cloud.chain(choice):
        if not cloud.has_room(p):
            continue
        sent = {"any": False}

        def tok(t, sent=sent):
            sent["any"] = True
            if on_token:
                on_token(t)
        try:
            data = cloud.call_stream(p, system, messages, tools, tok)
            LAST_VIA["name"] = p["label"]
            return data
        except cloud.CloudSkip as e:
            LAST_VIA["skipped"] = str(e)
            if sent["any"] and on_token:
                on_token(None)
            continue
    local = base_model()
    LAST_VIA["name"] = f"local ({local})"
    return chat_stream({
        "model": local, "messages": [{"role": "system", "content": system}] + messages,
        "tools": tools, "think": False, "keep_alive": keep_alive(), "options": chat_options(),
    }, on_token)


def _budget_chars(system: str, tools: list) -> int:
    """Rough room left for chat history (about 3.2 characters per token, keeping 1,200 tokens for the reply)."""
    fixed = len(system) + len(json.dumps(tools))
    return max(4000, int((ctx() - 1200) * 3.2) - fixed)


OLD_TOOL_RESULT = 1500   # characters kept from tool results of earlier turns (the current turn keeps them whole)


class LocalBrain:
    def __init__(self, tool_specs: list[dict]):
        self.tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                        "parameters": t["schema"]}} for t in tool_specs]
        self.reset()

    @property
    def model(self):
        return active_model()

    def reset(self):
        self.messages = []
        self.turn_log = []   # assistant/tool messages since the last user message (saved to the journal)
        self.n = 0

    def add_user(self, text):
        self.messages.append({"role": "user", "content": text})
        self.turn_log = []

    def _trim(self):
        if len(self.messages) <= 50:
            return
        cut = len(self.messages) - 36
        while cut < len(self.messages) and self.messages[cut]["role"] != "user":
            cut += 1
        self.messages = self.messages[cut:]

    def _request_messages(self, system: str, context: str) -> list:
        """What actually gets sent: history that fits the context window, old tool results shortened, and
        this turn's changing context (time, what you're doing, recalled memories) attached to the latest
        message instead of the system prompt, so the system prompt stays cacheable."""
        last_user = max((i for i, m in enumerate(self.messages) if m["role"] == "user"), default=-1)
        out = []
        for i, m in enumerate(self.messages):
            m = dict(m)
            if m["role"] == "tool" and i < last_user and len(m.get("content") or "") > OLD_TOOL_RESULT:
                m["content"] = m["content"][:OLD_TOOL_RESULT] + " …(shortened)"
            if i == last_user and context:
                m["content"] = f"{context}\n\n{m['content']}"
            out.append(m)
        budget = _budget_chars(system, self.tools)
        size = sum(len(str(m.get("content") or "")) + 40 for m in out)
        start = 0
        while size > budget and start < last_user:
            size -= len(str(out[start].get("content") or "")) + 40
            start += 1
            while start < last_user and out[start]["role"] != "user":   # never start in the middle of a turn
                size -= len(str(out[start].get("content") or "")) + 40
                start += 1
        return out[start:]

    def step(self, system, on_token=None, context: str = ""):
        self._trim()
        msgs = self._request_messages(system, context)
        if is_cloud(self.model):
            data = cloud_chat(self.model, system, msgs, self.tools, on_token)
        else:
            LAST_VIA["name"] = self.model
            data = chat_stream({
                "model": self.model,
                "messages": [{"role": "system", "content": system}] + msgs,
                "tools": self.tools, "think": env_bool("THINK", False), "keep_alive": keep_alive(),
                "options": chat_options(),
            }, on_token)
        self.last_stats = data.get("stats") or {}
        msg = data.get("message", {})
        text = THINK_RE.sub("", msg.get("content") or "").strip()
        turn = Turn(text=text)
        clean_calls = []
        for tc in msg.get("tool_calls") or []:
            fn = tc.get("function", {})
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            self.n += 1
            turn.calls.append(Call(f"c{self.n}", fn.get("name", ""), args))
            clean_calls.append({"function": {"name": fn.get("name", ""), "arguments": args}})
        keep = {"role": "assistant", "content": text}
        if clean_calls:
            keep["tool_calls"] = clean_calls
        self.messages.append(keep)
        self.turn_log.append(keep)
        return turn

    def add_results(self, results):
        for res in results:
            m = {"role": "tool", "tool_name": res.call.name, "content": res.text or "(empty)"}
            self.messages.append(m)
            self.turn_log.append(m)
