"""EIDOL server: the HUD, the agent, the Mirror, and the ESP32 body — on Windows, macOS or Linux.

Ports:
  PORT (7777, http)        this computer's own browser, and the ESP32 body (token-protected)
  SECURE_PORT (7778, https) iPads / phones / other laptops on your Wi-Fi, after pairing with a code
"""
import json
import queue
import re
from pathlib import Path
import secrets
import threading
import time
import webbrowser

from flask import Flask, Response, abort, jsonify, redirect, request, send_from_directory
from werkzeug.utils import secure_filename

from eidol import brain, builds, chats, devices, ears, system
from eidol.config import DATA, DAYS, ROOT, env, env_bool, env_int, name, state, update_state, user_name
from eidol.live import body, bus, clients, presence, proactive, set_muted, voice
from eidol.live import muted as is_muted
from eidol.live import start as start_live
from eidol.mirror import activity, dataset, journal, recall, reflect, twin

app = Flask(__name__, static_folder=str(ROOT / "ui"))
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024      # 20 MB: enough for a long voice clip, nothing more
MAX_TEXT = 8000                                          # longest message / correction accepted


def clean_text(v, limit: int = MAX_TEXT) -> str:
    return str(v or "").replace("\x00", "").strip()[:limit]
PORT = env_int("PORT", 7777)
SECURE_PORT = env_int("SECURE_PORT", 7778)
COOKIE = "eidol_device"

try:
    from eidol.agent import BUSY_TEXT, Agent
    agent = Agent()
    agent.brain.messages = chats.history_for_brain("main")   # the main chat picks up where it left off
    BOOT_ERROR = None
    body.agent_busy = agent.busy
except Exception as e:  # noqa: BLE001
    agent, BOOT_ERROR, BUSY_TEXT = None, str(e), ""

TOKEN_FILE = DATA / "body_token.txt"
if not TOKEN_FILE.exists():
    TOKEN_FILE.write_text(secrets.token_hex(8), encoding="utf-8")
BODY_TOKEN = TOKEN_FILE.read_text(encoding="utf-8").strip()


# ---------------- security ----------------
#  * this computer: full access
#  * ESP32 body: only /api/body*, with its token
#  * other devices: only over HTTPS, only after pairing with the code shown on this computer
PUBLIC = {"/pair", "/pair.js", "/api/pair", "/fonts.css", "/manifest.webmanifest", "/icon-192.png", "/icon-512.png",
          "/apple-touch-icon.png", "/favicon.ico"}
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "font-src 'self'; connect-src 'self'; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; "
       "form-action 'self'")


def allowed_hosts() -> set[str]:
    import socket as _s
    h = _s.gethostname().lower()
    return {"localhost", "127.0.0.1", "[::1]", "::1", devices.lan_ip(), h, h.split(".")[0] + ".local"}


_pair_fails: dict[str, list[float]] = {}
_hits: dict[str, list[float]] = {}
RATE_LIMITED = {"/api/chat": 30, "/api/build/run": 20, "/api/build/open": 20, "/api/twin": 30, "/api/transcribe": 60, "/api/speak": 60,
                "/api/mirror/reflect": 6, "/api/proactive/test": 6}   # requests per minute, per device


def rate_limited() -> bool:
    lim = RATE_LIMITED.get(request.path)
    if not lim:
        return False
    key, now = f"{request.remote_addr}{request.path}", time.time()
    recent = [t for t in _hits.get(key, []) if now - t < 60]
    _hits[key] = recent + [now]
    return len(recent) >= lim
REMOTE_ACTIVITY = ("/api/chat", "/api/build/run", "/api/twin", "/api/transcribe", "/api/ui_state", "/api/speak")


def is_local() -> bool:
    return request.remote_addr in ("127.0.0.1", "::1")


@app.before_request
def guard():
    # DNS-rebinding / cross-site protection: only answer to names that really mean this computer
    host = (request.host or "").rsplit(":", 1)[0].lower() if not (request.host or "").startswith("[") else "[::1]"
    if host not in allowed_hosts():
        abort(403)
    origin = request.headers.get("Origin")
    if origin and request.method != "GET":
        from urllib.parse import urlparse
        if (urlparse(origin).hostname or "").lower() not in allowed_hosts() | {"::1"}:
            abort(403)
    if rate_limited():
        return jsonify({"error": "Slow down a little — too many requests."}), 429
    if request.path.startswith("/api/body"):
        tok = request.args.get("token") or request.headers.get("X-Eidol-Token")
        if tok != BODY_TOKEN:
            abort(403)
        body.last_seen = time.time()
        return None
    if is_local():
        return None
    if not request.is_secure:   # another device on plain http: send it to the secure port
        host = (request.host or devices.lan_ip()).split(":")[0]
        return redirect(f"https://{host}:{SECURE_PORT}{request.full_path.rstrip('?')}")
    if request.path in PUBLIC or request.path.startswith("/fonts/"):
        return None
    if not devices.check(request.cookies.get(COOKIE)):
        if request.path.startswith("/api/"):
            return jsonify({"error": "This device isn't paired with EIDOL."}), 401
        return redirect("/pair")
    if request.path.startswith(REMOTE_ACTIVITY):
        clients.remote_at = time.time()
    return None


@app.after_request
def security_headers(resp):
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Permissions-Policy"] = "camera=(), geolocation=(), microphone=(self)"
    if request.is_secure:
        resp.headers["Strict-Transport-Security"] = "max-age=31536000"
    return resp


@app.get("/pair")
def pair_page():
    return send_from_directory(app.static_folder, "pair.html")


@app.post("/api/pair")
def pair():
    ip, now = request.remote_addr or "?", time.time()
    recent = [t for t in _pair_fails.get(ip, []) if now - t < 600]
    if len(recent) >= 5:                         # 5 wrong codes from one device -> wait 10 minutes
        return jsonify({"ok": False, "error": "Too many wrong codes. Try again in 10 minutes."}), 429
    d = request.json or {}
    token = devices.pair(str(d.get("code", "")), str(d.get("name", "")))
    if not token:
        _pair_fails[ip] = recent + [now]
        return jsonify({"ok": False, "error": "That code didn't match. Check the code on your computer."}), 403
    resp = jsonify({"ok": True})
    resp.set_cookie(COOKIE, token, max_age=60 * 60 * 24 * 400, httponly=True, secure=True, samesite="Lax")
    bus.emit("devices")
    return resp


@app.get("/api/devices")
def devices_list():
    out = {"devices": devices.listing(), "local": is_local()}
    if is_local():
        out.update(code=devices.pairing_code(), url=f"https://{devices.lan_ip()}:{SECURE_PORT}")
    return jsonify(out)


@app.post("/api/devices/revoke")
def devices_revoke():
    if not is_local():
        abort(403)
    return jsonify({"ok": devices.revoke((request.json or {}).get("id", ""))})


@app.post("/api/devices/new_code")
def devices_new_code():
    if not is_local():
        abort(403)
    return jsonify({"code": devices.pairing_code(new=True)})


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/<path:p>")
def static_files(p):
    return send_from_directory(app.static_folder, p)


_chat_agents: dict = {}          # one Agent (own memory of this conversation) per open chat
_chat_agents_lock = threading.Lock()


def _chat_key(conv) -> str:
    return re.sub(r"[^A-Za-z0-9_-]", "", str(conv or ""))[:40] or "main"


def agent_for(conv) -> "Agent":
    """Each chat gets its own conversation memory and its own running state. Chats don't block each other.
    A chat that was saved earlier is loaded back into its memory the first time it's used."""
    key = _chat_key(conv)
    if key == "main" or agent is None:
        return agent
    with _chat_agents_lock:
        if key not in _chat_agents:
            from eidol.agent import Agent as _Agent
            a = _Agent()
            a.brain.messages = chats.history_for_brain(key)
            _chat_agents[key] = a
        return _chat_agents[key]


@app.get("/api/chats")
def chats_list():
    return jsonify({"chats": chats.list_chats()})


@app.get("/api/chats/<cid>")
def chat_get(cid):
    c = chats.load(_chat_key(cid))
    return jsonify({"id": c["id"], "title": c["title"], "messages": c["messages"]})


@app.post("/api/chats/<cid>/delete")
def chat_delete(cid):
    key = _chat_key(cid)
    if key == "main" and agent is not None:
        agent.reset()
    with _chat_agents_lock:
        _chat_agents.pop(key, None)
    chats.delete(key)
    return jsonify({"ok": True})


def brain_check():
    if agent is None:
        return False, BOOT_ERROR
    try:
        available = brain.models()
    except Exception:  # noqa: BLE001
        return False, "Ollama isn't running. Open the Ollama app (or run start.command again)."
    m = brain.active_model()
    if brain.is_cloud(m):
        from eidol import cloud
        if not cloud.chain(m):
            return False, "That cloud brain has no key in .env. Pick another brain in the Model menu."
        m = brain.base_model()          # the local fallback
    if not brain.has_model(m, available):
        return False, f"Model {m} isn't downloaded yet. In Terminal run: ollama pull {m}"
    return True, None


@app.get("/api/status")
def status():
    ok, err = brain_check()
    s = state()
    return jsonify({
        "ok": ok, "error": err, "name": name(), "user": user_name(),
        "wake_word": (env("WAKE_WORD") or name()).lower(),
        "wake_aliases": [a.strip().lower() for a in env("WAKE_ALIASES", "idol,eye doll,i doll,aidol,eidolon,idle").split(",")
                         if a.strip()],
        "brain": brain.active_model(), "mirror_active": bool(s.get("use_mirror") and s.get("mirror_model")),
        "ears": ears.status(), "auto_approve": bool(agent and agent.auto_approve),
        "muted": is_muted(), "paused": journal.paused(), "present": presence.present,
        "present_since": presence.since, "presence_source": presence.source, "body": body.connected(),
        "local": is_local(), "home_os": system.os_label(), "notice_ok": bool(state().get("notice_ok")),
    })


# ---------------- conversation ----------------
def _sse(gen):
    return Response(gen, mimetype="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def _stream_turn(key: str, user_text: str, job):
    """Run one agent job in the background and stream its events to the app. The finished turn is saved
    to the chat on disk (with its build id, if it was a build), so it survives a restart."""
    q: queue.Queue = queue.Queue()
    replies: list = []

    def emit(kind, data):
        if kind == "final":
            replies.append(data)
        q.put({"type": kind, **data})

    def work():
        try:
            job(emit)
        finally:
            last = replies[-1] if replies else {}
            reply = last.get("text", "")
            if reply and reply != BUSY_TEXT:
                chats.append(key, user_text, reply, last.get("turn_id") or "", last.get("build_id") or "")
            q.put(None)

    threading.Thread(target=work, daemon=True).start()

    def stream():
        while True:
            try:
                item = q.get(timeout=15)
            except queue.Empty:
                yield ": keepalive\n\n"
                continue
            if item is None:
                break
            yield "data: " + json.dumps(item) + "\n\n"
    return _sse(stream())


@app.post("/api/chat")
def chat():
    if agent is None:
        return jsonify({"error": BOOT_ERROR}), 500
    d = request.json or {}
    text = clean_text(d.get("text"))
    if not text:
        return jsonify({"error": "Empty message."}), 400
    key = _chat_key(d.get("conv"))
    a = agent_for(key)
    build = d.get("mode") == "build"            # the Build switch in the app; "/build …" and "let's build …" work too
    return _stream_turn(key, text, lambda emit: a.run(text, emit, build=build))


# ---------------- build mode ----------------
def _build_or_404(build_id) -> dict:
    try:
        b = builds.load(str(build_id or ""))
    except ValueError:
        b = None
    if not b:
        abort(404)
    return b


@app.post("/api/build/run")
def build_run():
    """Build mode, part 2: do the plan's steps, streaming each file, command and result."""
    if agent is None:
        return jsonify({"error": BOOT_ERROR}), 500
    d = request.json or {}
    b = _build_or_404(d.get("id"))
    key = _chat_key(d.get("conv"))
    a = agent_for(key)
    label = ("Continue building " if any(s["status"] == "done" for s in b["steps"]) else "Start building ") + b["title"]
    return _stream_turn(key, label, lambda emit: a.run_build(b["id"], emit))


@app.get("/api/builds/<build_id>")
def build_get(build_id):
    return jsonify({"build": builds.public(_build_or_404(build_id))})


@app.post("/api/build/open")
def build_open():
    if not is_local():
        return jsonify({"error": "Open the folder from the home computer."}), 403
    b = _build_or_404((request.json or {}).get("id"))
    folder = Path(b["folder"])
    if not folder.is_dir():
        return jsonify({"error": "That folder isn't there any more."}), 404
    system.open_path(folder)
    return jsonify({"ok": True})


@app.post("/api/twin")
def twin_chat():
    raw = (request.json or {}).get("history", [])
    history = [{"role": "assistant" if m.get("role") == "assistant" else "user", "content": clean_text(m.get("content"))}
               for m in (raw if isinstance(raw, list) else [])[-20:] if isinstance(m, dict) and m.get("content")]
    if not history:
        return jsonify({"error": "Empty message."}), 400
    try:
        reply = twin.chat(history)
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": str(e)}), 500
    tid = journal.log_turn("twin", history[-1]["content"] if history else "", "", history[-9:-1], reply, mode="twin")
    return jsonify({"reply": reply, "turn_id": tid})


@app.post("/api/notice")
def notice():
    d = request.json or {}
    if not d.get("adult"):
        update_state(mirror_paused=True)
        return jsonify({"ok": False, "paused": True})
    update_state(notice_ok=True, notice_at=time.strftime("%Y-%m-%d %H:%M"))
    return jsonify({"ok": True})


@app.post("/api/feedback")
def feedback():
    d = request.json or {}
    try:
        rating = max(-1, min(1, int(d.get("rating", 0))))
    except (TypeError, ValueError):
        rating = 0
    journal.log_feedback(clean_text(d.get("turn_id"), 32), rating, clean_text(d.get("correction")))
    _counts_cache.clear()
    return jsonify({"ok": True})


@app.post("/api/transcribe")
def transcribe():
    if is_muted():
        return jsonify({"text": ""})
    if not ears.available():
        return jsonify({"error": "Local speech recognition isn't installed. Run start.command again."}), 500
    if (request.content_length or 0) > app.config["MAX_CONTENT_LENGTH"]:
        return jsonify({"error": "That recording is too long."}), 413
    try:
        return jsonify({"text": ears.transcribe(request.get_data())})
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": f"Transcription failed: {e}"}), 500


@app.post("/api/speak")
def speak():
    if is_local():
        voice.say(clean_text((request.json or {}).get("text"), 2000))
    return jsonify({"ok": True})


@app.post("/api/speak/stop")
def speak_stop():
    voice.stop()
    return jsonify({"ok": True})


@app.post("/api/approve")
def approve():
    d = request.json or {}
    for a in [agent, *_chat_agents.values()]:
        if a is not None:
            a.resolve(d.get("id", ""), bool(d.get("ok")))
    return jsonify({"ok": True})


@app.post("/api/stop")
def stop():
    d = request.json or {}
    if d.get("conv"):
        agent_for(d.get("conv")).stop()
    elif agent:
        agent.stop()
    voice.stop()
    return jsonify({"ok": True})


@app.post("/api/reset")
def reset():
    if agent:
        agent.reset()
    return jsonify({"ok": True})


@app.post("/api/ui_state")
def ui_state():
    mode = (request.json or {}).get("mode", "idle")
    body.set_ui(mode if mode in ("idle", "listening", "speaking") else "idle")
    return jsonify({"ok": True})


@app.post("/api/mute")
def mute():
    set_muted(bool((request.json or {}).get("on")))
    return jsonify({"muted": is_muted()})


@app.post("/api/proactive/feedback")
def proactive_feedback():
    d = request.json or {}
    proactive.feedback(d.get("id", ""), bool(d.get("welcome")))
    return jsonify({"ok": True})


@app.post("/api/proactive/test")
def proactive_test():
    proactive.fire("manual", "They pressed a button asking you to say whatever you think is most useful right now.",
                   force=True)
    return jsonify({"ok": True})


@app.get("/api/events")
def events():
    q = bus.subscribe()

    def stream():
        try:
            yield "data: " + json.dumps({"type": "hello"}) + "\n\n"
            while True:
                try:
                    item = q.get(timeout=15)
                    yield "data: " + json.dumps(item) + "\n\n"
                except queue.Empty:
                    yield ": keepalive\n\n"
        finally:
            bus.unsubscribe(q)
    return _sse(stream())


# ---------------- the Mirror ----------------
_counts_cache: dict = {}


def _counts():
    if not _counts_cache or time.time() - _counts_cache.get("_at", 0) > 30:
        try:
            _counts_cache.update(dataset.counts(), _at=time.time())
        except Exception as e:  # noqa: BLE001
            _counts_cache.update(total=0, min=dataset.MIN_EXAMPLES, ready=False, error=str(e), _at=time.time())
    return {k: v for k, v in _counts_cache.items() if k != "_at"}


@app.get("/api/mirror")
def mirror():
    s = state()
    today = reflect.day_stats()
    days_ = journal.days()
    latest = sorted(DAYS.glob("*.md"))
    try:
        rc = recall.count()
    except Exception:  # noqa: BLE001
        rc = 0
    return jsonify({
        "days_observed": len(days_), "since": days_[0] if days_ else None,
        "today": {"active": today["active_secs"], "apps": today["apps"][:6], "first": today["first"],
                  "conversations": len(today["conversations"])},
        "routine": reflect.routine(), "observations": reflect.observations(),
        "reflection": {"day": latest[-1].stem, "text": latest[-1].read_text(encoding="utf-8")} if latest else None,
        "training": _counts(), "recall_items": rc,
        "brain": {"active": brain.active_model(), "base": brain.base_model(), "mirror": s.get("mirror_model"),
                  "use_mirror": bool(s.get("use_mirror")), "history": s.get("mirror_history", [])},
        "paused": journal.paused(), "activity_tracking": env_bool("ACTIVITY_TRACKING", True),
    })


@app.post("/api/mirror/reflect")
def mirror_reflect():
    try:
        text = reflect.reflect_day()
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": str(e)}), 500
    return jsonify({"text": text or "Not enough happened today to reflect on yet."})


@app.post("/api/mirror/observation/delete")
def obs_delete():
    try:
        idx = int((request.json or {}).get("index", -1))
    except (TypeError, ValueError):
        idx = -1
    return jsonify({"ok": reflect.delete_observation(idx)})


@app.post("/api/mirror/pause")
def mirror_pause():
    on = bool((request.json or {}).get("on"))
    update_state(mirror_paused=on)
    bus.emit("paused", on=on)
    return jsonify({"paused": on})


@app.post("/api/mirror/forget_day")
def forget_day():
    try:
        day = journal.valid_day((request.json or {}).get("day") or journal.today())
    except ValueError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    ok = journal.forget_day(day)
    f = DAYS / f"{day}.md"
    if f.exists():
        f.unlink()
    try:
        import sqlite3
        con = sqlite3.connect(recall.DB)
        con.execute("DELETE FROM chunks WHERE day=?", (day,))
        con.commit()
        con.close()
    except Exception:  # noqa: BLE001
        pass
    _counts_cache.clear()
    return jsonify({"ok": ok})


@app.post("/api/mirror/brain")
def mirror_brain():
    d = request.json or {}
    kw = {"use_mirror": bool(d.get("use_mirror"))}
    if d.get("model"):
        if not brain.has_model(str(d["model"])):
            return jsonify({"error": "That brain isn't installed."}), 400
        kw["mirror_model"] = str(d["model"])
    update_state(**kw)
    return jsonify({"active": brain.active_model()})


MEMORY_LINE = "- "


def _memory_items() -> list[str]:
    from eidol.tools import MEMORY_FILE
    if not MEMORY_FILE.exists():
        return []
    return [l for l in MEMORY_FILE.read_text(encoding="utf-8").splitlines() if l.startswith(MEMORY_LINE)]


@app.get("/api/memory")
def memory_list():
    return jsonify({"items": [l[len(MEMORY_LINE):] for l in _memory_items()]})


@app.post("/api/memory/add")
def memory_add():
    from eidol.tools import remember
    text = str((request.json or {}).get("text", "")).strip()
    if not text:
        return jsonify({"error": "Write something to remember."}), 400
    if len(text) > 400:
        return jsonify({"error": "Keep it under 400 characters."}), 400
    remember(text)
    return jsonify({"ok": True})


@app.post("/api/memory/delete")
def memory_delete():
    from eidol.tools import MEMORY_FILE
    import sqlite3
    try:
        idx = int((request.json or {}).get("index", -1))
    except (TypeError, ValueError):
        idx = -1
    items = _memory_items()
    if not (0 <= idx < len(items)):
        return jsonify({"ok": False}), 404
    gone = items[idx]
    lines = MEMORY_FILE.read_text(encoding="utf-8").splitlines()
    lines.remove(gone)                       # removes the first identical line
    MEMORY_FILE.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    try:                                     # and its search index entry, so EIDOL stops recalling it
        con = sqlite3.connect(recall.DB)
        con.execute("DELETE FROM chunks WHERE source='memory' AND text=?", (gone,))
        con.commit()
        con.close()
    except Exception:  # noqa: BLE001
        pass
    return jsonify({"ok": True})


UPLOAD_TYPES = {".txt", ".md", ".py", ".js", ".ts", ".json", ".csv", ".html", ".css", ".pdf", ".docx",
                ".png", ".jpg", ".jpeg", ".webp", ".gif"}
UPLOAD_MAX = 20 * 1024 * 1024


@app.post("/api/upload")
def upload():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "No file received."}), 400
    ext = Path(f.filename).suffix.lower()
    if ext not in UPLOAD_TYPES:
        return jsonify({"error": f"EIDOL can read text, code, PDF, Word and images. {ext or 'This type'} isn't supported."}), 400
    data = f.read(UPLOAD_MAX + 1)
    if len(data) > UPLOAD_MAX:
        return jsonify({"error": "Files over 20 MB are too big."}), 413
    folder = DATA / "uploads"
    folder.mkdir(parents=True, exist_ok=True)
    safe = secure_filename(f.filename) or ("file" + ext)
    dest = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}-{safe}"
    dest.write_bytes(data)
    return jsonify({"path": str(dest), "name": f.filename})


@app.get("/api/instructions")
def instructions_get():
    from eidol.agent import instructions_text
    return jsonify({"text": instructions_text()})


@app.post("/api/instructions")
def instructions_set():
    text = str((request.json or {}).get("text", "")).strip()[:2000]
    f = DATA / "instructions.txt"
    f.write_text(text, encoding="utf-8")
    return jsonify({"ok": True, "text": text})


@app.get("/api/images/<name>")
def image_file(name):
    if not re.fullmatch(r"[\w.-]{1,80}\.png", name):
        abort(404)
    return send_from_directory(DATA / "images", name, mimetype="image/png")


def cloud_choices() -> list[dict]:
    from eidol import cloud
    opts = []
    if cloud.enabled():
        opts.append({"model": "auto", "label": "Auto", "size": "free cloud", "installed": True,
                     "note": "Free cloud models in order, then the local one when a limit runs out."})
    for p in cloud.enabled():
        opts.append({"model": f"cloud:{p['id']}", "label": p["label"], "size": "free cloud",
                     "installed": True, "note": f"Free tier, about {cloud.cap(p)} requests a day."})
    return opts


@app.get("/api/models")
def models_list():
    try:
        installed = brain.models()
    except Exception:  # noqa: BLE001
        installed = []
    s = state()
    return jsonify({
        "current": brain.active_model(), "chat_model": s.get("chat_model"),
        "mirror_active": bool(s.get("use_mirror") and s.get("mirror_model")),
        "options": cloud_choices() + brain.chat_choices(installed),
        "via": brain.LAST_VIA["name"],
        "installed": installed, "pull": brain.pull_state(), "local": is_local(),
    })


@app.get("/api/hardware")
def hardware_check():
    from eidol import hardware
    try:
        installed = brain.models()
    except Exception:  # noqa: BLE001
        installed = []
    rec = hardware.recommend(installed=installed)
    for r in rec["rows"]:
        r["installed"] = brain.has_model(r["model"], installed)
    rec["hint"] = hardware.hint_text(rec)
    return jsonify(rec)


@app.post("/api/model")
def model_pick():
    m = str((request.json or {}).get("model", "")).strip()
    if not m:
        return jsonify({"error": "No model chosen."}), 400
    if brain.is_cloud(m):
        from eidol import cloud
        if not cloud.chain(m):
            return jsonify({"error": "Add that provider's free API key to .env first."}), 400
    elif not brain.has_model(m):
        return jsonify({"error": f"{m} isn't downloaded yet."}), 400
    update_state(chat_model=m, use_mirror=False)   # picking a model here turns the personal (mirror) brain off
    return jsonify({"active": brain.active_model()})


@app.post("/api/models/pull")
def model_pull():
    if not is_local():
        return jsonify({"error": "Downloads start from the home computer."}), 403
    m = str((request.json or {}).get("model", "")).strip()
    ok, err = brain.start_pull(m)
    return jsonify({"ok": ok, "error": err}), (200 if ok else 400)


@app.post("/api/mirror/train")
def mirror_train():
    if not is_local():
        return jsonify({"ok": False, "error": "Start training from the home computer."})
    import subprocess
    try:
        if system.IS_WIN:
            subprocess.Popen(["cmd", "/c", "start", "EIDOL training", "cmd", "/c", str(ROOT / "train.bat")])
        elif system.IS_MAC:
            subprocess.Popen(["open", "-a", "Terminal", str(ROOT / "train.command")])
        else:
            subprocess.Popen(["x-terminal-emulator", "-e", "bash", str(ROOT / "train.sh")])
        r = 0
    except OSError:
        r = 1
    return jsonify({"ok": r == 0, "error": None if r == 0 else "Couldn't open a terminal. Run the train script yourself."})


@app.post("/api/mirror/reindex")
def mirror_reindex():
    recall.reindex_async()
    return jsonify({"ok": True})


# ---------------- the body (ESP32) ----------------
@app.get("/api/body")
def body_state():
    return Response(f"{body.mode()}|{body.line()}", mimetype="text/plain")


@app.post("/api/body/presence")
def body_presence():
    presence.report_radar(request.args.get("present", "0") == "1")
    return Response("ok", mimetype="text/plain")


@app.post("/api/body/button")
def body_button():
    set_muted(not is_muted())
    return Response("muted" if is_muted() else "unmuted", mimetype="text/plain")


def _warm():
    from eidol.agent import system_prompt
    t = time.time()
    if brain.warm_up(system_prompt(), agent.brain.tools if agent else []):
        print(f"  Brain warmed up in {time.time() - t:.1f}s. Replies should start within seconds.")


def _serve_https():
    cert = devices.certificate()
    if not cert:
        print("  (other devices disabled: the 'cryptography' package is missing)")
        return
    from werkzeug.serving import make_server
    try:
        make_server("0.0.0.0", SECURE_PORT, app, threaded=True, ssl_context=cert).serve_forever()  # nosec B104
    except OSError as e:
        print(f"  (couldn't open port {SECURE_PORT} for other devices: {e})")


if __name__ == "__main__":
    ears.preload()
    if env_bool("MIRROR_ON", False):      # off by default: no background tracking of apps or days
        activity.start()
        reflect.catch_up_async()
    start_live()
    recall.reindex_async()
    url = f"http://localhost:{PORT}"
    ok, err = brain_check()
    ip = devices.lan_ip()
    from eidol import __version__
    print(f"\n  {name()} v{__version__} is awake at {url}")
    print(f"  Home: {system.os_label()} · brain {brain.active_model()}  ({'ready' if ok else err})")
    print(f"  Build mode: say \"let's build a …\". Projects go in {builds.builds_dir()}")
    from eidol import cloud as _cloud
    if brain.is_cloud(brain.active_model()):
        print(f"  Brain: free cloud ({', '.join(c['label'] for c in _cloud.enabled()) or 'no keys yet'}),"
              f" then {brain.base_model()} on this computer if they're busy.")
        print("  Your messages go to that cloud provider; tools, files and memory stay here.")
    elif _cloud.enabled():
        print("  Everything runs on this computer. Cloud keys found: pick 'Auto' in the Model menu for faster replies.")
    else:
        print("  Everything runs on this computer. Cloud AI is off (no keys in .env), which is fine.")
    if ok:   # load the brain onto the GPU and pre-read the prompt now, so your first message is quick
        threading.Thread(target=_warm, daemon=True).start()
    lan = env_bool("LAN_ENABLED", True)
    if lan:
        threading.Thread(target=_serve_https, daemon=True).start()
        print(f"\n  iPad / phone / other laptop (same Wi-Fi):  https://{ip}:{SECURE_PORT}")
        print(f"  Pairing code: {devices.pairing_code()}   (also in the Memory tab, under Your devices)")
        print(f"  ESP32 body settings →  EIDOL_HOST \"{ip}\"   EIDOL_PORT {PORT}   EIDOL_TOKEN \"{BODY_TOKEN}\"")
    print("\n  Close this window (or Ctrl+C) to put it to sleep.\n")
    if env_bool("OPEN_BROWSER", True):
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    # LAN binding is intentional (iPad/phone/ESP32); every non-local request is gated by guard() above.
    app.run(host="0.0.0.0" if lan else "127.0.0.1", port=PORT, debug=False, threaded=True)  # nosec B104
